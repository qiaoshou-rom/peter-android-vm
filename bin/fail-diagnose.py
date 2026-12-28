#!/usr/bin/env python3
"""方舟败样本自动分流诊断器（自造，2026-12-28 路B）。

痛点：每次样本失败靠人读几百行日志定死因再决定分流
（插件补丁/simulator 深测/虚拟机兜底/等窗口/重试），
慢且易漏。本工具读日志 -> 死因分类 -> 分流建议，离线
毫秒级，不启引擎、不占内存窗口。

用法：
  fail-diagnose.py <log> [<log>...]     人读结论
  fail-diagnose.py --json <log>...      JSON（给矩阵/流水线）
  fail-diagnose.py --batch logs/        整目录死因分布统计
开关：PETER_FAIL_DIAGNOSE=0 直接退出（回滚=不用它，零副作用，
本工具只读日志、从不改任何文件）。
退出码：0=全 pass/partial，1=有 fail，2=用法错误。
"""
import json
import os
import re
import sys
from collections import Counter

# (类别, 正则, 分流, 动作, 置信)
RULES = [
    ("framework-content-service-null",
     r"IContentService\.addStatusChangeListener|getContentService\(\)\"? is null",
     "apksim+插件v3", "插件 v3 stub 已落地，窗口复跑判据；不过转 simulator 深测", "high"),
    ("unsafe-security",
     r"SecurityException: Unsafe|getUnsafe\(\)[^\n]*(?:denied|Security)|Unsafe access denied",
     "虚拟机兜底", "双直跑层同死属沙箱策略，不硬补，归线一", "high"),
    ("pm-android-package-missing",
     r"NameNotFoundException: android\b|Platform signature not found",
     "apksim+插件", "插件 android 系统包预注册已救，确认插件开着复跑", "high"),
    ("ipm-uoe",
     r"UnsupportedOperationException[^\n]*(getActivityInfo|getPackageInfo|IPackageManager)|getActivityInfo[^\n]*UnsupportedOperation",
     "apksim+插件", "插件 IPM 降级已救，看 gap 日志确认复跑", "high"),
    ("native-dlopen-missing",
     r"dlopen failed: (lib[\w.+-]+\.so)",
     "simulator+shim", "guest 系统库同目录拷贝/host shim，查库名补位后复跑", "high"),
    ("native-unsatisfiedlink",
     r"UnsatisfiedLinkError: (?:no (\S+) in java\.library\.path|dlopen failed|.*\.so)",
     "arm64-bridge/simulator", "查 native 库 ABI 与 bridge 启用，arm64-only 走自动启用", "high"),
    ("gms-missing",
     r"NoClassDefFoundError:[^\n]*(gms|play\.services)|Google Play services[^\n]*(not|unavailable|missing)",
     "simulator深测", "GMS 替身层深测，apksim 只做首帧预筛", "medium"),
    ("webview-missing",
     r"WebView[^\n]*(not installed|missing|NoClassDefFound|provider)|android\.webkit[^\n]*NoClassDefFound",
     "simulator/apksim新版", "0.107+ Linux WebView 真页面判据，裸 loadUrl 专项", "medium"),
    ("ssl-cert",
     r"PKIX path validation failed|bad_certificate|CertPathValidatorException|SSLHandshakeException",
     "重试(自愈)", "egress CA 刷新快路+provider-guard，刷新后重试一次", "high"),
    ("gate-blocked",
     r"avail[^\n]*[<低于][^\n]*(800|1500|2000)|门禁[^\n]*(拦截|拒绝|未过)|拒绝启动",
     "等窗口", "mem-window.py 分级等窗口，不硬启", "high"),
    ("oom-killed",
     r"OutOfMemoryError|Cannot allocate memory|oom-kill|Killed process",
     "等窗口/升内存档", "avail 窗口或 mem 分档，工作集瘦身后复跑", "medium"),
    ("vm-service-not-ready",
     r"Can't find service: (package|activity|settings)|boot_completed[^\n]*(timeout|超时)|Lost network stack",
     "虚拟机等窗口", "线一 boot 未稳，≥1500MB 窗口复测，不设默认", "medium"),
    ("network-relay",
     r"UnknownHostException|ConnectException|SocketException: (?:Connection reset|Socket closed)",
     "重试(自愈)", "relay/代理链路抖动，查 egress 后重试一次；离线模式预期内忽略", "low"),
    ("anr-timeout",
     r"\bANR\b|Application Not Responding|timed out after|TimeoutException",
     "分流深测", "看首帧是否已出：已出记 partial，深测查主线程阻塞", "low"),
]

FATAL_RE = re.compile(r"FATAL EXCEPTION|the app crashed|exit 10\b|exit 137\b|simulator exited with status (?:134|139)")
FIRST_FRAME_RE = re.compile(r"first-frame\s+(\d+)\s*ms|first_frame[\"']?\s*[:=]\s*(\d+)")
PASS_RE = re.compile(r"exit 0: --exit-after-first-frame|\"ok\"\s*:\s*true.*(?:first|frame)|PASS\b|verdict[\"']?\s*[:=]\s*[\"']?pass", re.I)
EXC_RE = re.compile(r"(?:FATAL EXCEPTION[^\n]*\n(?:[^\n]*\n){0,3}?)?\s*(?:Caused by:\s*)?([\w.$]+(?:Exception|Error))(?::\s*([^\n]{0,120}))?")


def redact(line):
    line = re.sub(r"(?i)(password|passwd|token|secret)=\S+", r"\1=***", line)
    return line.strip()[:200]


def diagnose(path):
    try:
        with open(path, errors="replace") as f:
            text = f.read()
    except OSError as e:
        return {"file": path, "verdict": "error", "category": "unreadable",
                "route": "-", "action": str(e), "confidence": "high",
                "first_frame_ms": None, "evidence": ""}
    ff = FIRST_FRAME_RE.search(text)
    first_ms = int(next(g for g in ff.groups() if g)) if ff else None
    fatal = bool(FATAL_RE.search(text))
    hits = []
    for cat, pat, route, action, conf in RULES:
        m = re.search(pat, text)
        if m:
            line = text[max(0, m.start() - 0):].split("\n", 1)[0]
            # 取命中行整行作证据（脱敏截断）
            start = text.rfind("\n", 0, m.start()) + 1
            end = text.find("\n", m.start())
            line = text[start:end if end > 0 else len(text)]
            if len(line) > 200:  # JSON 长行只截命中点附近
                off = m.start() - start
                line = "..." + line[max(0, off - 40):off + 140] + "..."
            hits.append((cat, route, action, conf, redact(line)))
    if not fatal and (first_ms is not None or PASS_RE.search(text)):
        verdict = "pass"
        cat, route, action, conf, ev = ("pass-first-frame", "方舟直跑",
                                        "首帧已出，无需分流", "high", "")
        if hits:  # pass 但有非致命缺口信号，提示不改判
            cat = "pass-with-gap:" + hits[0][0]
            action = "首帧已出；非致命信号: " + hits[0][2]
            ev = hits[0][4]
    elif fatal and first_ms is not None:
        verdict = "partial"  # 首帧出后后台死（如 todo）
        cat, route, action, conf, ev = hits[0] if hits else (
            "generic-fatal-after-frame", "simulator深测",
            "首帧后崩，提取异常类定补丁", "low", "")
    elif fatal or hits:
        verdict = "fail"
        if hits:
            cat, route, action, conf, ev = hits[0]
        else:
            m = EXC_RE.search(text)
            exc = (m.group(1) + (": " + m.group(2) if m and m.group(2) else "")) if m else "未知"
            cat, route, action, conf, ev = (
                "generic-fatal", "simulator深测",
                f"未命中已知死因，异常={exc}，深测或人工定性", "low",
                redact(m.group(0)) if m else "")
    else:
        verdict = "unknown"
        cat, route, action, conf, ev = ("no-signal", "人工看",
                                        "无首帧无崩溃信号，可能未跑完/探针日志", "low", "")
    return {"file": os.path.basename(path), "verdict": verdict,
            "category": cat, "route": route, "action": action,
            "confidence": conf, "first_frame_ms": first_ms,
            "evidence": ev,
            "also": [h[0] for h in hits[1:]]}


def main(argv):
    if os.environ.get("PETER_FAIL_DIAGNOSE") == "0":
        print("PETER_FAIL_DIAGNOSE=0 已关，跳过诊断")
        return 0
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    files = []
    if "--batch" in argv:
        for d in args:
            files += [os.path.join(d, f) for f in sorted(os.listdir(d))
                      if f.endswith(".log")]
    else:
        files = args
    results = [diagnose(f) for f in files]
    if "--json" in argv:
        print(json.dumps(results, ensure_ascii=False, indent=1))
    elif "--batch" in argv:
        vc = Counter(r["verdict"] for r in results)
        cc = Counter(r["category"] for r in results)
        print(f"共 {len(results)} 份日志 verdict={dict(vc)}")
        for cat, n in cc.most_common():
            print(f"  {n:4d}  {cat}")
    else:
        for r in results:
            ff = f" 首帧{r['first_frame_ms']}ms" if r["first_frame_ms"] else ""
            print(f"[{r['verdict']}] {r['file']}{ff}")
            print(f"  死因={r['category']} 置信={r['confidence']} 分流={r['route']}")
            print(f"  动作={r['action']}")
            if r["evidence"]:
                print(f"  证据={r['evidence']}")
            if r["also"]:
                print(f"  次要信号={','.join(r['also'])}")
    return 1 if any(r["verdict"] == "fail" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
