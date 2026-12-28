#!/usr/bin/env python3
"""方舟内存窗口雷达: Balloon 抢不回, 就把窗口用满。

2026-12-28 实锤: 名义8GB/Balloon回收约5.4-6.3GB/有效约1.7GB,
客人侧无合法开关 (mem-squeeze 已证封死清单)。缓解组合:
1. 5s 采样 avail+Balloon+PSI 双门禁, 窗口分级匹配任务大小,
   不再拿 800MB 窗口跑 1500MB 的活、也不拿 2000MB 窗口跑离线活。
2. 趋势斜率: Balloon 持续 inflate 时窗口在关, 任务要抢在关窗前;
   avail 跳升多半是自家重进程退出 (2026-12-28 09:50 实测:
   dex并行3 JVM退出 avail 127->933MB, Balloon 纹丝不动)。
3. 工作集审计: tmpfs 占用/常驻进程 RSS, 可回收量量化;
   --apply-reclaim 只清自家 /tmp 过期 .bak/.out 且未被打开的文件。

用法:
  mem-window.py                 # 单次判定 JSON
  mem-window.py --watch 120     # 5s采样120s, 窗口开到目标档即提前停
  mem-window.py --watch 300 --target fangzhou
  mem-window.py --selftest      # 合成序列验分级/斜率逻辑
档位: offline<400 / light400-799 / fangzhou800-1499 /
      vm1500-1999 / vm8g>=2000 (MB avail, 且 PSI some avg10<=5)

维持窗口 (2026-12-28 Jamie 问"能不能维持更久"):
Balloon 宿主控制、客人无开关, 保温/触碰自家页不能阻止回收
(实测触碰 sim-cache 后 Balloon 照样 +144MB/min 膨胀)。
能维持的是"窗口利用时长": 历史 406 采样 Balloon 膨胀期
avail 中位 -128MB/min, 故输出 eta: 按当前斜率/历史膨胀率
估算跌破目标档还剩几分钟, 任务背靠背排满不留空档;
--keepwarm 只触碰自家缓存文件 (<=64MB, avail>=400 才跑)
保自家页热、省重读, 不假占内存对抗回收。
PETER_MEM_KEEPWARM=0 关保温。
"""
import argparse, json, os, sys, time
from pathlib import Path

TIERS = [(2000, "vm8g", "8G分档/mem4096大窗口"),
         (1500, "vm", "线一虚拟机/4096甜点"),
         (800, "fangzhou", "方舟真跑/MuPDF/F-Droid闭环"),
         (400, "light", "轻探针/inspect/单样本预筛"),
         (0, "offline", "离线优化/备探针, 不硬启")]
PSI_MAX = 5.0
# 历史膨胀期 avail 衰减中位 (406 采样实测), ETA 兜底率
HIST_DECAY_MB_MIN = 128.0
TIER_FLOOR = {name: th for th, name, _ in TIERS}

def meminfo():
    d = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        k, _, v = line.partition(":")
        parts = v.split()
        if parts and parts[0].isdigit():
            d[k] = int(parts[0]) // 1024
    return d

def psi_some10():
    try:
        for line in Path("/proc/pressure/memory").read_text().splitlines():
            if line.startswith("some"):
                for tok in line.split():
                    if tok.startswith("avg10="):
                        return float(tok[6:])
    except Exception:
        pass
    return None

def tier(avail, psi):
    if psi is not None and psi > PSI_MAX:
        return "thrash", "PSI过高正在抖动, avail再好看也不开引擎"
    for th, name, desc in TIERS:
        if avail >= th:
            return name, desc
    return "offline", TIERS[-1][2]

def slope_mb_per_min(samples, key):
    """samples: [(t_sec, dict)]; 线性斜率 MB/min, 样本<2 返回 None"""
    if len(samples) < 2:
        return None
    t0 = samples[0][0]
    xs = [s[0] - t0 for s in samples]
    ys = [s[1][key] for s in samples]
    n = len(xs); mx = sum(xs) / n; my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return None
    return round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den * 60, 1)

def open_paths():
    out = set()
    for fd_dir in Path("/proc").glob("[0-9]*/fd"):
        try:
            for fd in fd_dir.iterdir():
                try:
                    out.add(os.readlink(fd))
                except Exception:
                    pass
        except Exception:
            pass
    return out

def reclaim_audit(apply=False, min_age_min=30):
    """量化可回收: /tmp 自家过期备份/输出 (tmpfs 吃 RAM); 其余只报告。"""
    now = time.time(); opened = open_paths() if apply else set()
    cand, total = [], 0
    for p in Path("/tmp").iterdir():
        try:
            st = p.lstat()
        except Exception:
            continue
        if p.is_file() and not p.is_symlink() and \
           (".bak" in p.name or p.suffix == ".out") and \
           now - st.st_mtime >= min_age_min * 60:
            cand.append((str(p), st.st_size)); total += st.st_size
    freed = 0
    if apply:
        for path, size in cand:
            if path in opened:
                continue
            try:
                os.unlink(path); freed += size
            except Exception:
                pass
    return {"reclaimable_files": len(cand),
            "reclaimable_mb": round(total / 1048576, 2),
            "freed_mb": round(freed / 1048576, 2) if apply else None,
            "note": "tmpfs过期备份可回收量级通常<1MB; 真大头是自家重进程RSS, 靠门禁错峰"}

def snapshot():
    m = meminfo(); psi = psi_some10()
    avail = m.get("MemAvailable", 0)
    name, desc = tier(avail, psi)
    return {"avail_mb": avail, "balloon_mb": m.get("Balloon"),
            "swap_free_mb": m.get("SwapFree"), "cached_mb": m.get("Cached"),
            "zswap_pool_mb": m.get("Zswap"), "zswapped_mb": m.get("Zswapped"),
            "psi_some_avg10": psi, "tier": name, "tier_desc": desc}

def window_eta(avail, target, slope):
    """跌破目标档剩余分钟: 斜率实测优先, 无斜率用历史膨胀率兜底。
    slope>=0 表示窗口未在关 (平台/放气), eta=None 不乱报。"""
    floor = TIER_FLOOR[target]
    head = avail - floor
    if head < 0:
        return {"eta_min": 0.0, "eta_basis": "below_target",
                "headroom_mb": head}
    if slope is not None and slope >= 0:
        return {"eta_min": None, "eta_basis": "slope>=0 window stable/opening",
                "headroom_mb": head}
    rate = -slope if slope is not None else HIST_DECAY_MB_MIN
    return {"eta_min": round(head / rate, 1) if rate > 0 else None,
            "eta_basis": ("slope %.0fMB/min" % rate) if slope is not None
                         else "hist decay 128MB/min if balloon inflating",
            "headroom_mb": head}

def schedule_advice(avail, target, eta_min):
    if avail < TIER_FLOOR[target]:
        return "窗口未开: 跑离线/轻任务填缝, watch 守窗, 别空等"
    if eta_min is not None and eta_min < 5:
        return "关窗临近(<5min): 只启能背靠背跑完的短任务, 长任务别开"
    if eta_min is not None and eta_min < 15:
        return "窗口约%.0fmin: 队列背靠背排满, 重进程单跑错峰防自伤" % eta_min
    return "窗口稳: 按档匹配最大任务先跑, 空档用轻任务填缝"

def keepwarm(max_mb=64):
    """只触碰自家缓存保页热; 不阻止 Balloon, 不假占内存。"""
    if os.environ.get("PETER_MEM_KEEPWARM") == "0":
        return {"enabled": False, "note": "PETER_MEM_KEEPWARM=0"}
    avail = meminfo().get("MemAvailable", 0)
    if avail < 400:
        return {"enabled": True, "skipped": "avail<400 门禁", "avail_mb": avail}
    roots = [Path(__file__).resolve().parent.parent / "state" / "sim-cache",
             Path(__file__).resolve().parent.parent / "state" / "turbo-cache"]
    before = meminfo()
    t0 = time.time(); touched = 0; files = 0
    for root in roots:
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*")):
            if touched >= max_mb * 1048576:
                break
            if p.is_file():
                try:
                    with open(p, "rb") as fh:
                        while True:
                            chunk = fh.read(65536)
                            if not chunk:
                                break
                            touched += len(chunk)
                    files += 1
                except Exception:
                    pass
    after = meminfo()
    return {"enabled": True, "files": files,
            "touched_mb": round(touched / 1048576, 1),
            "sec": round(time.time() - t0, 2),
            "cached_before_mb": before.get("Cached"),
            "cached_after_mb": after.get("Cached"),
            "avail_after_mb": after.get("MemAvailable"),
            "note": "保自家页热省重读; 不阻止 Balloon 回收"}

def selftest():
    assert tier(2500, 0.1)[0] == "vm8g"
    assert tier(1600, 0.1)[0] == "vm"
    assert tier(900, 0.1)[0] == "fangzhou"
    assert tier(500, 0.1)[0] == "light"
    assert tier(100, 0.1)[0] == "offline"
    assert tier(2000, 9.9)[0] == "thrash"
    s = [(0, {"avail_mb": 100}), (60, {"avail_mb": 700})]
    assert slope_mb_per_min(s, "avail_mb") == 600.0
    # ETA: 1300 avail 目标800 历史率128 -> 3.9min; 斜率-256 -> 2.0
    assert window_eta(1300, "fangzhou", None)["eta_min"] == 3.9
    assert window_eta(1300, "fangzhou", -256.0)["eta_min"] == 2.0
    assert window_eta(1300, "fangzhou", 10.0)["eta_min"] is None
    assert window_eta(500, "fangzhou", None)["eta_min"] == 0.0
    print("selftest OK: tier 6/6, slope 600MB/min, eta 4/4")
    return 0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", type=int, default=0, help="采样秒数")
    ap.add_argument("--interval", type=int, default=5)
    ap.add_argument("--target", default="fangzhou",
                    choices=[t[1] for t in TIERS])
    ap.add_argument("--apply-reclaim", action="store_true")
    ap.add_argument("--keepwarm", action="store_true",
                    help="触碰自家缓存保页热(<=64MB,门禁守)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    order = {t[1]: i for i, t in enumerate(reversed(TIERS))}
    samples = []
    deadline = time.time() + a.watch
    while True:
        snap = snapshot()
        samples.append((time.time(), snap))
        if not a.watch or time.time() >= deadline:
            break
        if order.get(snap["tier"], -1) >= order[a.target]:
            break
        time.sleep(a.interval)
    last = samples[-1][1]
    out = dict(last)
    out["samples"] = len(samples)
    out["avail_max_mb"] = max(s[1]["avail_mb"] for s in samples)
    out["avail_slope_mb_min"] = slope_mb_per_min(samples, "avail_mb")
    out["balloon_slope_mb_min"] = slope_mb_per_min(
        [(t, {"b": s["balloon_mb"] or 0}) for t, s in samples], "b")
    out["target"] = a.target
    out["window_open"] = order.get(last["tier"], -1) >= order[a.target]
    eta = window_eta(last["avail_mb"], a.target,
                     out["avail_slope_mb_min"] if len(samples) >= 3 else None)
    out.update(eta)
    out["advice"] = schedule_advice(last["avail_mb"], a.target, eta["eta_min"])
    if a.keepwarm:
        out["keepwarm"] = keepwarm()
    out["reclaim"] = reclaim_audit(apply=a.apply_reclaim)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["window_open"] else 1

if __name__ == "__main__":
    sys.exit(main())
