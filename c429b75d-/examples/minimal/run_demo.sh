#!/bin/sh
# 最小示例：mksample 合成样例 → run 全管线 → 四道机检 → audit，一条命令跑通闭环。
# 提交包只收文本文件，故样例图片现场生成，不随包携带 PNG。
set -e
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
TOOL="$HERE/../../scripts/digitize.py"
WORK=${1:-/tmp/digitize-demo}
rm -rf "$WORK"
python3 "$TOOL" mksample "$WORK/in" --case linear
python3 "$TOOL" "$WORK/in/sample.png" "$WORK/in/meta.json" "$WORK/out"
python3 "$TOOL" check-csv "$WORK/out/data.csv" "$WORK/in/meta.json"
python3 "$TOOL" check-svg "$WORK/out/figure.svg" "$WORK/in/meta.json"
python3 "$TOOL" check-fidelity "$WORK/in/sample.png" "$WORK/in/meta.json" "$WORK/out/data.csv"
python3 "$TOOL" audit "$WORK/out/result.json"
echo "demo OK: $WORK/out/{data.csv,figure.svg,result.json}"
