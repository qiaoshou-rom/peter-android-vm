#!/bin/bash
# MuPDF pick PDF probe (2026-12-28): apksim 首帧停在 file picker
# (logs/apksim-pdf-20261228-063816.log: "file picker waiting (*/*):
# answer with `pick FILE...`"), native libmupdf_java.so 未触发。
# 本探针造样本 PDF 放 work-bind, 经 control 通道 pick 喂给 MuPDF,
# 判据: pick 后 nodes 变化/截图非黑 + 日志无 UnsatisfiedLinkError,
# 即 x86 libmupdf_java.so (11.2MB, 无 x86_64) 真加载渲染。
# 门禁: avail>=800MB (线二), --dry-run 只造 PDF+打印命令不启动。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$ROOT/runtime/apksim-spike/work-bind"
APK_SRC="$ROOT/artifacts/external/batch2/pdf-1.28.5a.apk"
STAMP="$(TZ=Asia/Shanghai date +%Y%m%d-%H%M)"
mkdir -p "$WORK"
python3 - "$WORK/peter-mupdf-probe.pdf" <<'PY'
import sys
objs = []
objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>")
stream = (b"BT /F1 36 Tf 72 700 Td (PETER-MUPDF-PROBE) Tj "
          b"0 -60 Td /F1 18 Tf (native render check 47) Tj ET")
objs.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
out = bytearray(b"%PDF-1.4\n")
offsets = []
for i, body in enumerate(objs, 1):
    offsets.append(len(out))
    out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
xref = len(out)
out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
for off in offsets:
    out += b"%010d 00000 n \n" % off
out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
        % (len(objs) + 1, xref))
open(sys.argv[1], "wb").write(out)
print("sample pdf bytes", len(out))
PY
cp -f "$APK_SRC" "$WORK/pdf-1.28.5a.apk"
CMD=(python3 "$ROOT/bin/apksim-interact.py" mupdf-pick pdf-1.28.5a.apk
     nodes "pick /work/peter-mupdf-probe.pdf" wait:4000 nodes
     "shot:apksim-mupdf-pick-$STAMP.png")
if [[ "${1:-}" == --dry-run ]]; then printf '%q ' "${CMD[@]}"; echo; exit 0; fi
AVAIL=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
echo "avail_mb=$AVAIL"
if (( AVAIL < 800 )); then echo "gate: avail<800MB, 不启动"; exit 3; fi
"${CMD[@]}"
echo "--- evidence grep (latest interact log) ---"
LOG=$(ls -t "$ROOT"/logs/apksim-interact-mupdf-pick-*.log | head -1)
grep -aiE 'file picker|mupdf|UnsatisfiedLink|first-frame|exit [0-9]' "$LOG" | cut -c1-220 || true
ls -l "$ROOT/artifacts/apksim-mupdf-pick-$STAMP.png" 2>/dev/null || echo "no screenshot"
