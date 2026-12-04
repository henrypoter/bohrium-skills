# 最小示例：端到端跑通（约 2 分钟）

本示例是**接口示意**（非正式测试案例）：原图为横版 1200x800，存在两处错误（R4 箭头画反、R2 连错对象），要求重排为竖版 900x1200。

```bash
cd <skill 根目录>
mkdir -p work /tmp/g02out

# 0) 造一张演示用「横版原图」（仅演示；正式案例由平台提供）
python3 - <<'EOF'
import struct, zlib
def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
w, h = 1200, 800
raw = b"".join(b"\x00" + b"\xff\xff\xff" * w for _ in range(h))
open("work/original.png", "wb").write(b"\x89PNG\r\n\x1a\n"
    + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
EOF

# 1) 登记材料（识别横版→竖版重排需求）
python3 scripts/graph_tool.py inspect --image work/original.png \
    --case examples/minimal_case.json --text examples/minimal_description.txt \
    --out work/manifest.json

# 2) 语义闸：规格与 gold 关系核对（端点/方向/类型/完整性）
python3 scripts/graph_tool.py check examples/minimal_spec.json --case examples/minimal_case.json

# 3) 版面闸：实算重叠/交叉/遮挡/越界/朝向
python3 scripts/graph_tool.py layout examples/minimal_spec.json \
    --case examples/minimal_case.json --out work/layout_report.json

# 4) 确定性渲染实际图稿（版面不过闸会拒绝渲染）
python3 scripts/graph_tool.py render examples/minimal_spec.json \
    --out /tmp/g02out/figure.svg --report work/render_report.json

# 5) 产物闸：从实际 SVG 复核端点/标记/标签/几何
python3 scripts/graph_tool.py verify --artifact /tmp/g02out/figure.svg \
    --spec examples/minimal_spec.json --case examples/minimal_case.json

# 6) 结果闸：result.json 全项核对（引文回原文、数字=实算、状态诚实）
#    （正式运行时按 output_contract 组装 /app/output/result.json 后执行）
python3 scripts/graph_tool.py audit --result work/result.json \
    --case examples/minimal_case.json --spec examples/minimal_spec.json \
    --text examples/minimal_description.txt
```

预期：第 1–5 步全部 `ok:true`、退出码 0；`work/layout_report.json` 中
`node_overlaps/edge_crossings/label_occlusions/out_of_bounds` 均为 0，
`orientation=portrait`。渲染产物为合法 SVG（文本格式，可直接查看）。

反例演示（每条都应退出码 1 并给出中文定位）：把 spec 中 R4 的
source/target 对调（方向画反）、把 R2 的 target 改成 N4（连错对象）、
删掉一个节点（腾空间）、把画布改成 1200x900（横版冒充）、把 N5 移到
(380,700)（与 N3 重叠）。完整正/反例矩阵见 `bench/bench_run.py`（40/40）。
