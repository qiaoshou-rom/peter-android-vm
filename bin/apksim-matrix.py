#!/usr/bin/env python3
"""apksim 首帧矩阵: 逐样本 --shot --exit-after-first-frame, 记录
first-frame/总耗时/峰值RSS/截图字节, JSON 落 logs/。
用法: apksim-matrix.py [--min-avail MB] [--stamp STAMP] [--dry-run]
       name=path.apk [name=path.apk ...]
门禁: 每样本启动前宿主可用 <min-avail(默认600)MB 则跳过并记录。
证据防覆盖: JSON/log/截图名都带运行 stamp(默认当前时间到秒,
同秒重跑自动加后缀), 不再用固定名; --help 不写任何文件。"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, threading, time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "runtime/apksim-spike/work-bind"

def avail_mb():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    return 0

def unique_stamp(stamp):
    base, n = stamp, 2
    while (ROOT / f"logs/apksim-matrix-{stamp}.json").exists():
        stamp = f"{base}-{n}"; n += 1
    return stamp

def tree_rss_kb(root_pid):
    ppid, rss = {}, {}
    for p in Path("/proc").glob("[0-9]*"):
        try:
            stat = (p / "stat").read_text().rsplit(") ", 1)[-1].split()
            ppid[int(p.name)] = int(stat[1])
            for line in (p / "status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    rss[int(p.name)] = int(line.split()[1])
        except (OSError, ValueError, IndexError):
            continue
    total, frontier = 0, [root_pid]
    while frontier:
        pid = frontier.pop()
        total += rss.get(pid, 0)
        frontier += [c for c, par in ppid.items() if par == pid]
    return total

def child_env():
    """方舟速度第二刀 (2026-12-28): 矩阵子进程环境。
    1) 默认 APKSIM_APK_AOT_AUTO=0: apksim 启动器在 per-APK AOT 缓存
       miss 时 detach 后台 --build-apk-aot (--wait-pid 本进程), 本样本
       一退出就与下一样本抢 CPU/内存并写 63-100MB .aot (0638 批测
       实锤: 两构建+两失败全落在批测窗口)。矩阵是测量, 默认关;
       PETER_MATRIX_AOT_AUTO=1 恢复。AOT 缓存命中照常使用, 只不新建。
    2) -Dapksim.exitMarks=true 经 JAVA_TOOL_OPTIONS 注入 (走 --jvm 会
       置 USER_JVM 禁 per-APK AOT 命中, 故不走 --jvm): 退出时打印
       net flush/profile/class cache/scratch 分段, 解析进 JSON。
       PETER_MATRIX_EXIT_MARKS=0 关。
    3) PETER_MATRIX_CLASS_CACHE=0 时 -Dapksim.classCache=false:
       一次性预筛不存翻译类 (首跑省存类段), 代价是复跑无缓存可载;
       默认开缓存 (复跑首帧后段 0.5-0.9s vs 首跑 1.8-2.8s)。"""
    env = dict(os.environ)
    env["APKSIM_APK_AOT_AUTO"] = "1" if os.environ.get("PETER_MATRIX_AOT_AUTO") == "1" else "0"
    props = []
    if os.environ.get("PETER_MATRIX_EXIT_MARKS", "1") != "0":
        props.append("-Dapksim.exitMarks=true")
    if os.environ.get("PETER_MATRIX_CLASS_CACHE") == "0":
        props.append("-Dapksim.classCache=false")
    if props:
        env["JAVA_TOOL_OPTIONS"] = (env.get("JAVA_TOOL_OPTIONS", "") + " " + " ".join(props)).strip()
    return env

def fast_render_args():
    """方舟速度路B (2026-12-28): activity/render 段优化 opt-in。
    6 样本阶段戳: activity 段中位 575ms、render 段中位 444ms
    (filemanager 1487/calendar 1011 为长尾), 默认截图 822x1782
    = 411x891dp@2。PETER_MATRIX_FAST_RENDER=1 时 --device
    411x891@1 (同 dp 布局、像素量 1/4) + --anim-scale 0 (关动画
    等待); 两选项都在 apksim standby warm 白名单内
    (-Dapksim.device/-Dapksim.animScale), 不破预热资格。
    PETER_MATRIX_DEVICE 可覆盖档位。默认关 = 旧路 A/B, 截图证据
    分辨率不变; 开时截图 411x891, 判据看布局同/非黑/同 pass。"""
    if os.environ.get("PETER_MATRIX_FAST_RENDER") != "1":
        return [], None
    device = os.environ.get("PETER_MATRIX_DEVICE", "411x891@1")
    return ["--device", device, "--anim-scale", "0"], device

def parse_stages(out):
    """解析阶段戳并算分段 ms, 窗口 A/B 直接判 activity/render。"""
    stamps = {}
    for key in ("jvm-main", "apk-indexed", "framework-ready",
                "activity-resumed", "first-frame"):
        m = re.search(rf"{key}\s+(\d+)\s*ms", out)
        if m:
            stamps[key] = int(m.group(1))
    rec = {}
    if stamps:
        rec["stages_ms"] = stamps
    seg = {}
    pairs = [("indexed", "jvm-main", "apk-indexed"),
             ("framework", "apk-indexed", "framework-ready"),
             ("activity", "framework-ready", "activity-resumed"),
             ("render", "activity-resumed", "first-frame")]
    for name, a, b in pairs:
        if a in stamps and b in stamps:
            seg[name] = stamps[b] - stamps[a]
    if seg:
        rec["segments_ms"] = seg
    return rec

def parse_launch(out):
    """解析 standby hand-off 定性: warm / cold+原文原因。
    2026-12-28 standby A/B: warm 样本 ff670/framework222, 紧跟的
    calendar 因池龄477ms(<1s hand-off 门槛)冷启 ff2888——不解析
    这行, 批测 JSON 里看不出冷热, 只能翻 log。"""
    m = re.search(r"handoff\s+(\d+)\s*ms", out)
    if m:
        return {"launch": "warm-handoff", "handoff_ms": int(m.group(1))}
    m = re.search(r"cold launch: (.+)", out)
    if m:
        return {"launch": "cold", "cold_reason": m.group(1).strip()[:200]}
    return {}

def standby_wait_needed_ms(elapsed_ms, min_age_ms):
    """池龄门槛: hand-off 只等年龄>1s 的 standby (实测原文),
    standby-ready 约2618ms。样本间隔<1s 时启动器直接冷启不等待;
    等到池龄>=min_age(默认1100)再启动, 启动器会等到 ready 后
    hand-off。纯函数便于离线单测。"""
    if elapsed_ms is None or min_age_ms <= 0:
        return 0
    return max(0, int(min_age_ms - elapsed_ms))

def standby_sock_age_ms(now=None):
    """standby socket 文件年龄 ms (无 socket 返回 None)。
    socket 在 spawn 时创建; 若 mtime 实为 ready 时刻, 年龄被
    低估、最多多等 min_age, 不会误判已就绪。"""
    d = WORK / ".apksim-standby-tmp"
    try:
        socks = [p for p in d.glob("apksim-standby-*.sock") if p.exists()]
    except OSError:
        return None
    if not socks:
        return None
    newest = max(p.stat().st_mtime for p in socks)
    return max(0, int(((now or time.time()) - newest) * 1000))

def parse_exit(out):
    """解析首帧后段证据: saved 翻译类数 + exit marks 分段 ms。"""
    rec = {}
    m = re.search(r"saved (\d+) translated classes", out)
    rec["saved_classes"] = int(m.group(1)) if m else 0
    m = re.search(r"exit marks: net flush (\d+) ms, profile (\d+) ms, "
                  r"class cache (\d+) ms, scratch (\d+) ms", out)
    if m:
        rec["exit_marks_ms"] = {"net_flush": int(m.group(1)), "profile": int(m.group(2)),
                                "class_cache": int(m.group(3)), "scratch": int(m.group(4))}
    return rec

def psi_mem_avg10():
    try:
        for line in Path("/proc/pressure/memory").read_text().splitlines():
            if line.startswith("some"):
                return float(dict(x.split("=") for x in line.split()[1:])["avg10"])
    except Exception:
        pass
    return 0.0

def prep_next(name, apk, min_avail, out):
    """方舟变态提速路C (2026-12-28): 预测式流水线预备下一样本。
    当前样本跑首帧时后台线程做下一样本的串行准备: 拷贝 APK 进
    WORK (tmp+rename 原子, 防半成品被下一样本读到) + WILLNEED
    有界预取 (<=32MB) + sha256 预计算 (inspect/转换缓存钥匙)。
    门禁: avail>=max(400,min_avail-200) 且 PSI some avg10<=20,
    未过只记录不预备, 不跟当前样本抢内存。PETER_MATRIX_PIPELINE=1
    才启用 (默认关 A/B)。prep 本身不启动引擎, 不占常驻内存。"""
    t0 = time.time()
    rec = {"pipeline_prep": False}
    try:
        avail, psi = avail_mb(), psi_mem_avg10()
        rec["pipeline_gate"] = {"avail_mb": avail, "psi_avg10": psi}
        if avail < max(400, min_avail - 200) or psi > 20:
            rec["pipeline_skip"] = "gate"
            return
        WORK.mkdir(parents=True, exist_ok=True)
        dst = WORK / apk.name
        copied = 0
        if not dst.exists() or dst.stat().st_size != apk.stat().st_size:
            tmp = WORK / (apk.name + ".prep-tmp")
            shutil.copy2(apk, tmp)
            tmp.replace(dst)
            copied = dst.stat().st_size
        advised = 0
        try:
            fd = os.open(dst, os.O_RDONLY)
            try:
                advised = min(dst.stat().st_size, 32 << 20)
                os.posix_fadvise(fd, 0, advised, os.POSIX_FADV_WILLNEED)
            finally:
                os.close(fd)
        except OSError:
            advised = 0
        h = hashlib.sha256()
        with open(apk, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        rec.update(pipeline_prep=True, pipeline_copied_bytes=copied,
                   pipeline_advised_bytes=advised,
                   pipeline_sha256=h.hexdigest()[:24])
    except Exception as e:  # 预备失败不拖垮批测, 下一样本走旧串行路
        rec["pipeline_skip"] = f"{type(e).__name__}: {e}"
    finally:
        rec["pipeline_prep_sec"] = round(time.time() - t0, 3)
        out[name] = rec


def run_one(name, apk, stamp, min_avail, dry_run=False, standby_waited_ms=0):
    before = avail_mb()
    rec = {"name": name, "apk": str(apk), "avail_before_mb": before, "stamp": stamp,
           "standby_wait_ms": standby_waited_ms}
    if not apk.is_file():
        rec.update(result="missing-apk")
        return rec
    rec["size_mb"] = round(apk.stat().st_size/1e6, 1)
    rec["standby"] = os.environ.get("PETER_FANGZHOU_STANDBY") == "1"
    rec["warm_eligible"] = rec["standby"] and os.environ.get("APKSIM_PLUGIN", "1") == "0"
    fr_args, fr_device = fast_render_args()
    rec["fast_render"] = bool(fr_args)
    if fr_device:
        rec["device"] = fr_device
    if dry_run:
        rec.update(result="dry-run", would_run=before >= min_avail, min_avail_mb=min_avail)
        return rec
    if before < min_avail:
        rec.update(result="skipped-low-memory", min_avail_mb=min_avail)
        return rec
    WORK.mkdir(parents=True, exist_ok=True)
    dst = WORK / apk.name
    if not dst.exists() or dst.stat().st_size != apk.stat().st_size:
        shutil.copy2(apk, dst)
    # Peter framework plugin default-on (2026-12-28: fixes RetroMusic
    # android-pkg + KeePassDX IPM gaps, batch2 4/8 -> 6/8 first-frame).
    # APKSIM_PLUGIN=0 disables for A/B.
    plugin_args = []
    jar = ROOT / "runtime/apksim-plugin/peter-framework-plugin.jar"
    if os.environ.get("APKSIM_PLUGIN", "1") != "0" and jar.is_file():
        shutil.copy2(jar, WORK / jar.name)
        plugin_args = ["--plugin", f"/work/{jar.name}"]
    rec["plugin"] = bool(plugin_args)
    # standby x plugin: --plugin 恒冷启 (见 apksim-bwrap 警告),
    # warm_eligible=False 的样本不能用来判 standby 收益。
    rec["standby"] = os.environ.get("PETER_FANGZHOU_STANDBY") == "1"
    rec["warm_eligible"] = rec["standby"] and not plugin_args
    shot_work = WORK / f"apksim-{name}.png"
    shot_work.unlink(missing_ok=True)
    log = ROOT / f"logs/apksim-{name}-{stamp}.log"
    t0 = time.time()
    env = child_env()
    rec["aot_auto"] = env["APKSIM_APK_AOT_AUTO"] == "1"
    proc = subprocess.Popen(
        ["timeout", "180", str(ROOT/"bin/apksim-bwrap"), *plugin_args, *fr_args,
         "--shot", f"/work/apksim-{name}.png",
         "--exit-after-first-frame", f"/work/{apk.name}"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    peak_kb = 0
    while proc.poll() is None:
        peak_kb = max(peak_kb, tree_rss_kb(proc.pid))
        if time.time() - t0 > 200:
            proc.kill(); break
        time.sleep(0.1)
    out = proc.stdout.read() if proc.stdout else ""
    rc = proc.returncode if proc.returncode is not None else 124
    rec["wall_sec"] = round(time.time() - t0, 1)
    rec["rc"] = rc
    log.write_text(out)
    rec["log"] = str(log.relative_to(ROOT))
    m = re.search(r"first-frame\s+(\d+)\s*ms", out)
    rec["first_frame_ms"] = int(m.group(1)) if m else None
    rec.update(parse_exit(out))
    rec.update(parse_launch(out))
    rec.update(parse_stages(out))
    if rec["first_frame_ms"]:
        # 首帧后段 = 墙钟 - 首帧 (含启动前段, 第一刀后启动前约0.06s+JVM拉起)
        rec["post_first_frame_sec"] = round(rec["wall_sec"] - rec["first_frame_ms"]/1000, 2)
    rec["peak_rss_mb"] = round(peak_kb/1024) if peak_kb else None
    if shot_work.exists():
        dest = ROOT / f"artifacts/apksim-{name}-{stamp}.png"
        shutil.copy2(shot_work, dest)
        rec["shot_bytes"] = dest.stat().st_size
        rec["shot"] = str(dest.relative_to(ROOT))
    else:
        rec["shot_bytes"] = 0
    rec["avail_after_mb"] = avail_mb()
    rec["result"] = "pass" if rc == 0 and rec["first_frame_ms"] else "fail"
    rec["tail"] = [l for l in out.splitlines() if "apksim" in l or "Exception" in l or "Error" in l][-6:]
    return rec

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--min-avail", type=int, default=600, help="每样本启动门禁 MB (默认600)")
    ap.add_argument("--stamp", default=os.environ.get("APKSIM_MATRIX_STAMP"), help="证据文件名 stamp (默认当前时间)")
    ap.add_argument("--dry-run", action="store_true", help="只查样本存在+门禁, 不启动 apksim")
    ap.add_argument("samples", nargs="+", metavar="name=path.apk")
    args = ap.parse_args(argv)
    stamp = unique_stamp(args.stamp or datetime.now().strftime("%Y%m%d-%H%M%S"))
    samples = []
    for arg in args.samples:
        name, sep, path = arg.partition("=")
        if not sep or not name or not path:
            ap.error(f"样本须为 name=path.apk: {arg!r}")
        p = Path(path)
        if not p.is_absolute():
            p = ROOT / p
        samples.append((name, p))
    pipeline = os.environ.get("PETER_MATRIX_PIPELINE") == "1" and not args.dry_run
    prep_out, prep_thread = {}, None
    results = []
    prev_end = None  # 上一样本退出时刻≈新 standby spawn 时刻
    for i, (name, p) in enumerate(samples):
        # 路C流水线: 上一样本运行时启动的预备线程在此 join,
        # 保证 dst 原子落盘后下一样本才读; 预备耗时与上一样本重叠。
        if prep_thread is not None:
            prep_thread.join()
            prep_thread = None
        if pipeline and i + 1 < len(samples):
            nname, np_ = samples[i + 1]
            if np_.is_file():
                prep_thread = threading.Thread(
                    target=prep_next, args=(nname, np_, args.min_avail, prep_out),
                    daemon=True)
                prep_thread.start()
        # standby 等池 (2026-12-28): warm 资格样本启动前确保池龄
        # >=1100ms, 否则 hand-off 不等、直接冷启 (calendar 池龄
        # 477ms 冷启实锤)。等待与下一样本 pipeline 预备重叠。
        # PETER_MATRIX_STANDBY_WAIT=0 关 (A/B 旧路);
        # PETER_MATRIX_STANDBY_MIN_AGE_MS 调门槛。dry-run 不等。
        waited_ms = 0
        warm_next = (os.environ.get("PETER_FANGZHOU_STANDBY") == "1"
                     and os.environ.get("APKSIM_PLUGIN", "1") == "0"
                     and not args.dry_run
                     and os.environ.get("PETER_MATRIX_STANDBY_WAIT", "1") != "0")
        if warm_next:
            min_age = int(os.environ.get("PETER_MATRIX_STANDBY_MIN_AGE_MS", "1100"))
            needs = []
            if prev_end is not None:
                needs.append(standby_wait_needed_ms((time.time() - prev_end) * 1000, min_age))
            sock_age = standby_sock_age_ms()
            if sock_age is not None:
                needs.append(standby_wait_needed_ms(sock_age, min_age))
            waited_ms = max(needs) if needs else 0
            if waited_ms > 0:
                print(f"standby wait {waited_ms}ms before {name} (min_age {min_age}ms)",
                      flush=True)
                time.sleep(waited_ms / 1000)
        rec = run_one(name, p, stamp, args.min_avail, args.dry_run,
                      standby_waited_ms=waited_ms)
        # 只有真跑过且 warm 资格的样本退出时才 spawn 新 standby
        if rec.get("warm_eligible") and rec.get("result") in ("pass", "fail"):
            prev_end = time.time()
        if name in prep_out:
            rec.update(prep_out[name])
        rec["pipeline"] = pipeline
        results.append(rec)
    if prep_thread is not None:
        prep_thread.join()
        print(json.dumps(rec, ensure_ascii=False), flush=True)
    # standby 批末回收: 闲置约105MB/1h自退, 低配宿主批后立即停
    # 还内存给线一; PETER_STANDBY_KEEP=1 保留给紧接着的 interact。
    if (os.environ.get("PETER_FANGZHOU_STANDBY") == "1" and not args.dry_run
            and os.environ.get("PETER_STANDBY_KEEP") != "1"):
        r = subprocess.run([str(ROOT/"bin/apksim-bwrap"), "--stop-standbys"],
                           capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, PETER_FANGZHOU_STANDBY="1"))
        print(f"standby stop rc={r.returncode} {r.stdout.strip()}", flush=True)
    out = ROOT / f"logs/apksim-matrix-{stamp}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print(f"wrote {out}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
