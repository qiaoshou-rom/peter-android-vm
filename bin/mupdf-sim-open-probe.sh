#!/bin/bash
# MuPDF simulator open-PDF probe (2026-12-28, queue item after
# arm64only first-frame PASS logs/mupdf-arm64only-20261228-0856.log).
# Goal: force libmupdf_java.so (arm64, 10840488B) to actually load+render
# via Berberis bridge, not just LibraryActivity first frame.
# Route (verified offline 2026-12-28):
#  - Manifest: com.artifex.mupdf.viewer.DocumentActivity handles
#    ACTION_VIEW + application/pdf (aapt xmltree on pdf-1.28.5a.apk).
#  - simulator control channel (SimulatorMcp strings in
#    simulator-cli-1.31.0.jar): startActivity {intent:{action,data,
#    type,component}}, files {op:push,path:/sdcard/...,from},
#    hierarchy {flat}, screenshot {path}, wait {ms}.
# Gate: avail>=800MB (line2). --dry-run: make sample PDF + print the
# exact commands/JSON, start nothing. Real run: start (arm64 bridge
# auto) -> hierarchy -> files push -> startActivity VIEW pdf ->
# wait/hierarchy/screenshot/logs -> stop (trap). Verdict: hierarchy or
# logs show DocumentActivity / page nodes, screenshot differs from
# LibraryActivity shot, and no UnsatisfiedLinkError for libmupdf.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APK="artifacts/external/batch2/pdf-1.28.5a-arm64only.apk"
SESSION="peter-mupdf"
STAMP="$(TZ=Asia/Shanghai date +%Y%m%d-%H%M)"
SAMPLE="$ROOT/state/peter-mupdf-probe.pdf"
SHOT="artifacts/mupdf-sim-open-$STAMP.png"
LOG="$ROOT/logs/mupdf-sim-open-$STAMP.log"
mkdir -p "$ROOT/state" "$ROOT/logs" "$ROOT/artifacts"
python3 - "$SAMPLE" <<'PY'
import sys
objs=[b"<< /Type /Catalog /Pages 2 0 R >>",
 b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
 b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"]
stream=b"BT /F1 36 Tf 72 700 Td (PETER-MUPDF-PROBE) Tj 0 -60 Td /F1 18 Tf (native render check 47) Tj ET"
objs.append(b"<< /Length %d >>\nstream\n%s\nendstream"%(len(stream),stream))
objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
out=bytearray(b"%PDF-1.4\n"); offs=[]
for i,body in enumerate(objs,1):
    offs.append(len(out)); out+=b"%d 0 obj\n%s\nendobj\n"%(i,body)
xref=len(out); out+=b"xref\n0 %d\n0000000000 65535 f \n"%(len(objs)+1)
for o in offs: out+=b"%010d 00000 n \n"%o
out+=b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"%(len(objs)+1,xref)
open(sys.argv[1],"wb").write(out); print("sample pdf",sys.argv[1],len(out),"bytes")
PY
PUSH_JSON="{\"cmd\":\"files\",\"op\":\"push\",\"path\":\"/sdcard/peter-mupdf-probe.pdf\",\"from\":\"$SAMPLE\"}"
VIEW_JSON='{"cmd":"startActivity","intent":{"action":"android.intent.action.VIEW","data":"file:///sdcard/peter-mupdf-probe.pdf","type":"application/pdf","component":"com.artifex.mupdf.viewer.app/com.artifex.mupdf.viewer.DocumentActivity","flags":["GRANT_READ_URI_PERMISSION"]}}'
# Validate both JSON payloads offline before any engine start.
python3 -c 'import json,sys; [json.loads(a) for a in sys.argv[1:]]; print("json ok",len(sys.argv)-1)' "$PUSH_JSON" "$VIEW_JSON" || exit 2
cmds=(
 "python3 bin/peter-vm linux-apk start --session $SESSION $APK"
 "python3 bin/peter-vm linux-apk cmd --session $SESSION hierarchy --flat"
 "python3 bin/peter-vm linux-apk cmd --session $SESSION $PUSH_JSON"
 "python3 bin/peter-vm linux-apk cmd --session $SESSION $VIEW_JSON"
 "python3 bin/peter-vm linux-apk cmd --session $SESSION '{\"cmd\":\"wait\",\"ms\":8000}'"
 "python3 bin/peter-vm linux-apk cmd --session $SESSION hierarchy --flat"
 "python3 bin/peter-vm linux-apk cmd --session $SESSION screenshot --path $ROOT/$SHOT"
 "python3 bin/peter-vm linux-apk logs --session $SESSION"
 "python3 bin/peter-vm linux-apk stop --session $SESSION"
)
if [[ "${1:-}" == --dry-run ]]; then printf '%s\n' "${cmds[@]}"; echo "dry-run: nothing started, shot=$SHOT log=$LOG"; exit 0; fi
AVAIL=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
echo "avail_mb=$AVAIL gate=800"
if (( AVAIL < 800 )); then echo "gate: avail<800MB, 不启动 (use --dry-run to inspect)"; exit 3; fi
cd "$ROOT"
# 2026-12-28: host.c jnigraphics shim real-pixel mode (Bitmap
# getPixels/setPixels via JVM); default shim is -1 safe degradation.
# Env inherits through bwrap --dev-bind into the simulator daemon.
export PETER_JNIGRAPHICS_REAL=1
cleanup(){ python3 bin/peter-vm linux-apk stop --session "$SESSION" >>"$LOG" 2>&1 || true; }
trap cleanup EXIT
{
 echo "=== mupdf-sim-open $STAMP avail=${AVAIL}MB ==="
 python3 bin/peter-vm linux-apk start --session "$SESSION" "$APK"
 python3 bin/peter-vm linux-apk cmd --session "$SESSION" hierarchy --flat
 PUSH_OUT="$(python3 bin/peter-vm linux-apk cmd --session "$SESSION" "$PUSH_JSON" 2>&1)"
 echo "$PUSH_OUT"
 # 2026-12-28 09:23 实测: push 落 external-cache, file:///sdcard FNF
 # (DocumentActivity 已 resumed 但 native 未触发)。改用返回的真实
 # hostPath 作 file:// URI, app 进程同宿主文件系统可直读。
 HOSTPATH="$(printf '%s' "$PUSH_OUT" | python3 -c 'import json,sys,re
m=re.findall(r"\{.*\}",sys.stdin.read())
for s in m:
 try:
  d=json.loads(s); p=d.get("result",{}).get("hostPath")
  if p: print(p); break
 except Exception: pass')"
 echo "hostPath=$HOSTPATH"
 if [[ -n "$HOSTPATH" ]]; then
  VIEW_JSON="$(python3 -c 'import json,sys; print(json.dumps({"cmd":"startActivity","intent":{"action":"android.intent.action.VIEW","data":"file://"+sys.argv[1],"type":"application/pdf","component":"com.artifex.mupdf.viewer.app/com.artifex.mupdf.viewer.DocumentActivity","flags":["GRANT_READ_URI_PERMISSION"]}}))' "$HOSTPATH")"
 fi
 echo "view=$VIEW_JSON"
 python3 bin/peter-vm linux-apk cmd --session "$SESSION" "$VIEW_JSON"
 python3 bin/peter-vm linux-apk cmd --session "$SESSION" '{"cmd":"wait","ms":8000}'
 python3 bin/peter-vm linux-apk cmd --session "$SESSION" hierarchy --flat
 python3 bin/peter-vm linux-apk cmd --session "$SESSION" screenshot --path "$ROOT/$SHOT"
 python3 bin/peter-vm linux-apk logs --session "$SESSION"
 # Evidence preservation (2026-12-28): when the daemon aborts (exit
 # 134) the cmd response may carry no logs array and `logs` says "no
 # running session", losing the dlopen cause. Snapshot daemon log +
 # arm64-libs listing into this log before stop/cleanup.
 echo "--- daemon log snapshot ---"
 # 2026-12-28 窗口二波离线修: daemon.log 仅1479B 启动行, abort 原文
 # 不在内 (stderr 未落此文件或未 flush)。整份拷出留证 + 搜 hs_err/
 # core 痕迹 + sessions 目录清单, 下轮崩溃至少定位原文去向。
 DLOG="$ROOT/state/sim-cache/composeai/simulator/sessions/$SESSION.daemon.log"
 if [[ -f "$DLOG" ]]; then
  cp "$DLOG" "$ROOT/logs/mupdf-daemon-$STAMP.log"
  ls -l "$DLOG"; tail -n 60 "$DLOG"
 else echo "no daemon log"; fi
 echo "--- sessions dir ---"
 ls -la "$ROOT/state/sim-cache/composeai/simulator/sessions/" 2>/dev/null
 echo "--- hs_err/core search (state+root, 2h内) ---"
 find "$ROOT/state" "$ROOT" -maxdepth 3 \( -name 'hs_err*' -o -name 'core*' \) -mmin -120 2>/dev/null | head -20
 echo "--- arm64-libs listing ---"
 ls -l "$ROOT"/state/arm64-bridge/*/arm64-libs/ 2>/dev/null | head -n 30
} 2>&1 | tee "$LOG"
echo "--- verdict grep ---"
grep -aiE 'DocumentActivity|UnsatisfiedLink|libmupdf|MuPDF|PETER-MUPDF|dlopen|host-shim|error' "$LOG" | cut -c1-220 | head -n 40 || true
ls -l "$ROOT/$SHOT" 2>/dev/null || echo "no screenshot"
