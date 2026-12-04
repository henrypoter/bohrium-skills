# 最小示例说明（合成脱敏，非正式案例答案）

3 篇文献 + 1 幅图的完整闭环。输入：`alice.csv`/`bob.csv`（两名成员各自筛选记录，D03 有分歧）、`corpus.jsonl`（文献库）、`decisions.csv`（讨论后最终决定）、`figure_spec.json`（图1A↔`shared/raw/slice_001.png` 裁剪框）、`annotations.jsonl`（bob 的 1 条已闭环批注）、`dossier.json` + `notes/meeting_notes.md`（协作档案与原始材料）。

产物（全部由 `scripts/collab_tool.py` 在本目录实际跑出）：

| 产物 | 生成命令 |
|-|-|
| `merged.json` | `python3 ../../scripts/collab_tool.py screen-merge alice.csv bob.csv --corpus corpus.jsonl --out merged.json` |
| `resolved.json` | `... screen-resolve merged.json --decisions decisions.csv --out resolved.json` |
| `figcheck.json` | `... figcheck figure_spec.json --out figcheck.json` |
| `figview_fig1a.svg` | `... figview figure_spec.json --panel fig1a --out figview_fig1a.svg --annotations annotations.jsonl` |
| `ann_report.json` | `... ann-check figcheck.json --annotations annotations.jsonl --require-closed --out ann_report.json` |
| `handover.json` 核对 | `... handover handover.json` |
| `result.json` 校验 | `... schema result.json` → `... audit result.json --screen merged.json --resolved resolved.json --fig figcheck.json --ann ann_report.json` |

在 `examples/minimal/` 目录内执行上表命令应全部退出码 0。`result.json` 的 gain 字段为 null：同输入同权限的基础 Agent 对照需实测，示例不虚构数字。
