#!/bin/sh
# 最小示例闭环演示：plan → style → preserve → reuse → audit（全部纯标准库）。
# 用法：在 Skill 根目录执行  sh examples/minimal/run_demo.sh
# 约定：任一闸失败（退出码非 0）即停止，绝不带错交付。
set -e
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$HERE/../.." && pwd)
TOOL="$ROOT/scripts/figure_tool.py"
EX="$HERE"

echo "== 1) plan：对象/素材/数量落实审计"
python3 "$TOOL" plan "$EX/case.json" --assets "$EX/assets" --figures "$EX/figures_unified"

echo "== 2) style：系列图配色/字体/描边统一检查"
python3 "$TOOL" style "$EX/style_config.json" "$EX/figures_unified/fig1.svg" "$EX/figures_unified/fig2.svg"

echo "== 3) preserve：原图科学内容逐字保留 + 节点数/版式不变"
python3 "$TOOL" preserve "$EX/figures_original/fig1_original.svg" "$EX/figures_unified/fig1.svg"
python3 "$TOOL" preserve "$EX/figures_original/fig2_original.svg" "$EX/figures_unified/fig2.svg"

echo "== 4) reuse：新增图稿沿用已确认素材与样式规则（用 fig2 模拟新增图稿）"
python3 "$TOOL" reuse "$EX/style_config.json" "$EX/asset_map.json" "$EX/figures_unified/fig2.svg"

echo "== 5) audit：交付契约 + 哈希 + 风格/保留实算对账"
python3 "$TOOL" audit "$EX/expected_result.json" --case "$EX/case.json"

echo "ALL DEMO CHECKS PASSED"
