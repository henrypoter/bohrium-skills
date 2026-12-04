# 最小示例：一轮双用途交付 + 闭环

本目录是可运行的最小闭环（自拟合成材料，非正式案例）：`turn.txt` 是当轮请求（双用途：A 供共同作者核对原意，B 供投稿清稿），`materials/` 是附件，`frame.json` 是 Agent 填好的任务判定，`deliverables/` 是两份交付，`turn_manifest.json` 驱动闭环。

## 复现（从包根目录）

```bash
# 1 生成 frame.json 骨架（动作候选、欠定/切换信号、附件指纹）
python3 scripts/frame_tool.py scan --turn-file examples/minimal/turn.txt \
  --attachment examples/minimal/materials/source.txt \
  --attachment examples/minimal/materials/evidence.json \
  --case-id EXAMPLE-MINIMAL --turn T01 --out examples/minimal/frame.json
# 然后按当轮原话填 deliverables / clarify / history_carryover（本例已填好，可直接对照）

# 2 逐项机检
python3 scripts/frame_tool.py check --frame examples/minimal/frame.json
python3 scripts/audit_tool.py fidelity --source examples/minimal/materials/source.txt#P02 \
  --deliverable examples/minimal/deliverables/A_en_faithful.txt --mode cross --max-paragraphs 1
python3 scripts/audit_tool.py clean --source examples/minimal/materials/source.txt#P02 \
  --deliverable examples/minimal/deliverables/B_en_clean.txt \
  --evidence examples/minimal/materials/evidence.json

# 3 一条命令闭环（三轮：T01 双用途 / T02 欠定澄清 / T04 版本切换）
#   → examples/minimal/out/result.json + gate_report.json
python3 scripts/gate_tool.py run --manifest examples/minimal/turn_manifest.json \
  --out-dir examples/minimal/out
```

## 预期

全部 exit 0：`fidelity` 通过（忠实件否定/数值/限定守恒）、`clean` 通过（无据退让已清、有来源结果保留、无虚构数值）、`gate run` 输出 `status=complete` 的 result.json。对照 `bench/bench_run.py` 看同一套夹具的 30 类变异如何被抓（否定句消失、限定被清、旧版本、越权改写、猜测稿、未来请求泄漏等）。
