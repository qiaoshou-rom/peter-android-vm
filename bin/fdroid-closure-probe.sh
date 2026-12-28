#!/usr/bin/env bash
# F-Droid 安装闭环续跑探针 (2026-12-28 离线备好, >=800MB 窗口一键真跑)
# 背景: flow3 已打到 "Preparing installation…" (80.4s, avail838->743,
#   logs/apksim-interact-fdroid-install-flow3-20261228-0130.json),
#   安装完成/Open 未测到。本探针复刻 flow3 前段 (tap-text 路线,
#   跳坐标 tap) + 长等 Open/Uninstall 验闭环或 PackageInstaller 边界。
# 用法: fdroid-closure-probe.sh [--dry-run]
# 门禁: 真跑 avail>=800MB 且无 apksim/simulator/qemu 重型进程, 否则 rc3。
# 判据 (跑后自动 grep 最新 json 出 verdict):
#   PASS-closure      nodes 出现 text="Open" 且 text="Uninstall"
#   preparing-stuck   只到 Preparing installation, 长等后无 Open
#   installer-boundary nodes/log 出现安装失败类原文 (见 FDROID-CLOSURE.md)
#   inconclusive      以上皆无 (看 json steps 定位死点, 不原样重跑)
set -u
cd "$(dirname "$0")/.."
DRY=0
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    *) echo "unknown arg: $a" >&2; exit 2 ;;
  esac
done
STAMP=$(TZ=Asia/Shanghai date +%Y%m%d-%H%M)
avail_mb() { awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo; }
echo "plan: fdroid-closure flow4 (cellular on, APKSIM_TIMEOUT=900) avail=$(avail_mb)MB gate=800MB stamp=$STAMP"
# 步骤说明: wait-text 超时不失败只记 found=False; tap-text-if 缺席跳过。
# 长等分段 (Preparing 120s + 静置45s + Open 120s + Uninstall 30s)
# 避免单次 wait-text 240s 每2s 轮询 nodes 把 json 撑爆。
STEPS=(
  'permission deny'
  'wait-text:60:4 My Travels'
  'tap-text 4 My Travels'
  'wait-text:15:Got it'
  'tap-text-if Got it'
  'wait:3000'
  'wait-text:20:Install'
  "shot:apksim-fdroid-detail-closure-$STAMP.png"
  'tap-text Install'
  'wait-text:30:Download'
  'tap-text-if Download'
  'wait-text:120:Preparing installation'
  'wait:45000'
  'nodes'
  "shot:apksim-fdroid-preparing-closure-$STAMP.png"
  'wait-text:120:Open'
  'nodes'
  'wait-text:30:Uninstall'
  'nodes'
  "shot:apksim-fdroid-closure-$STAMP.png"
)
if [ "$DRY" = 1 ]; then
  printf 'step: %s\n' "${STEPS[@]}"
  echo "dry-run: 未启动 apksim。真跑命令: bin/fdroid-closure-probe.sh"
  exit 0
fi
[ "$(avail_mb)" -ge 800 ] || { echo "avail=$(avail_mb)MB <800 门禁未过, 不硬启"; exit 3; }
pgrep -f 'apksim-bwrap|simulator-cli|qemu-system' >/dev/null \
  && { echo "已有重型进程在跑, 错峰退出"; exit 3; }
[ -f runtime/apksim-spike/work-bind/fdroid-2.0.3.apk ] \
  || { echo "缺 work-bind/fdroid-2.0.3.apk"; exit 1; }

APKSIM_EXTRA_ARGS='--cellular on' APKSIM_TIMEOUT=900 \
  python3 bin/apksim-interact.py fdroid-closure fdroid-2.0.3.apk "${STEPS[@]}"
RC=$?
# verdict: 读本轮 json (interact 按 name+stamp 落 logs/)
python3 - "$STAMP" <<'PY'
import json, sys
from pathlib import Path
stamp = sys.argv[1]
cands = sorted(Path("logs").glob(f"apksim-interact-fdroid-closure-{stamp[:8]}-*.json"))
if not cands:
    print("verdict=inconclusive 无本轮 json"); raise SystemExit
p = cands[-1]; rec = json.loads(p.read_text())
blob = "\n".join(s.get("reply", "") for s in rec.get("steps", []))
log = Path(rec.get("log", ""))
logtxt = log.read_text(errors="replace") if log.is_file() else ""
has_open = 'text="Open"' in blob
has_uninstall = 'text="Uninstall"' in blob
has_preparing = "Preparing installation" in blob
err = [k for k in ("Installation failed", "Failed to install",
                   "INSTALL_FAILED", "PackageInstaller")
       if k in blob or k in logtxt]
if has_open and has_uninstall:
    v = "PASS-closure"
elif err:
    v = f"installer-boundary {err}"
elif has_preparing:
    v = "preparing-stuck"
else:
    v = "inconclusive"
print(f"verdict={v} open={has_open} uninstall={has_uninstall} "
      f"preparing={has_preparing} wall={rec.get('wall_sec')}s "
      f"avail {rec.get('avail_before_mb')}->{rec.get('avail_after_mb')}MB json={p}")
PY
echo "probe_rc=$RC avail=$(avail_mb)MB"
