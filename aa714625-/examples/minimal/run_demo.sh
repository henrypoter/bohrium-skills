#!/bin/sh
# 最小示例闭环：导出 TIFF/PDF/EPS → 实测预检 → 报告核验 → 交付审计。
# 从提交包根目录运行：sh examples/minimal/run_demo.sh
set -e
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
EX="$ROOT/examples/minimal"
OUT="$(mktemp -d /tmp/export-demo-XXXX)"
echo "demo outdir: $OUT"

# 1) TIFF 全管线（按平台约定调用方式）
python3 "$ROOT/scripts/export_artwork.py" "$EX/requirements.json" "$EX/make_figure.py" "$OUT"

# 2) 同一图稿改出 PDF 与 EPS（替换要求配置中的 file_name/format/dpi 等）
python3 - "$EX/requirements.json" "$OUT/req_pdf.json" <<'EOF'
import json, sys
spec = json.load(open(sys.argv[1], encoding="utf-8"))
spec.update({"file_name": "kinetics.pdf", "format": "pdf", "keep_vector": True})
spec.pop("dpi", None); spec.pop("compression", None)
json.dump(spec, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=2)
EOF
python3 - "$EX/requirements.json" "$OUT/req_eps.json" <<'EOF'
import json, sys
spec = json.load(open(sys.argv[1], encoding="utf-8"))
spec.update({"file_name": "kinetics.eps", "format": "eps", "keep_vector": True,
             "transparency": "flatten"})
spec.pop("dpi", None); spec.pop("compression", None)
json.dump(spec, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=2)
EOF
python3 "$ROOT/scripts/export_artwork.py" "$OUT/req_pdf.json" "$EX/make_figure.py" "$OUT/pdf"
python3 "$ROOT/scripts/export_artwork.py" "$OUT/req_eps.json" "$EX/make_figure.py" "$OUT/eps"

# 3) 报告真实性核验：重跑实测对账 preflight.json
python3 "$ROOT/scripts/preflight_tool.py" verify "$OUT/preflight.json" "$OUT/kinetics.tiff" --spec "$EX/requirements.json"
python3 "$ROOT/scripts/preflight_tool.py" verify "$OUT/pdf/preflight.json" "$OUT/pdf/kinetics.pdf" --spec "$OUT/req_pdf.json"
python3 "$ROOT/scripts/preflight_tool.py" verify "$OUT/eps/preflight.json" "$OUT/eps/kinetics.eps" --spec "$OUT/req_eps.json"

# 4) 交付审计：契约字段 + 产物哈希 + result 与 preflight 对账
python3 "$ROOT/scripts/preflight_tool.py" audit "$OUT/result.json"
python3 "$ROOT/scripts/preflight_tool.py" audit "$OUT/pdf/result.json"
python3 "$ROOT/scripts/preflight_tool.py" audit "$OUT/eps/result.json"

echo "DEMO OK: 导出(TIFF/PDF/EPS)→check→verify→audit 全过闸"
