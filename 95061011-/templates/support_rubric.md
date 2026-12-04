# 支持度判定锚点（support_rubric.md）

| 支持度 | 判定 | 需要证据 |
|-|-|-|
| full | 原文明确陈述该结论 | 1+ 条逐字引文，定位到页/段，段内唯一句时补 `DOCID::pNNN::sNN` |
| partial | 原文支持一部分，其余为推断 | 1+ 条引文 + 注明哪部分是推断 |
| none | 原文与此矛盾 | 引矛盾处原文 |
| unknown | 材料未报告 | 写明"材料未报告 X"，不给引文（= 不抽卡，进 gaps） |

## 误报抑制
1. 引文必须逐字，跑 `support_check --text` 或 `validate_and_render.py validate` 核验；不在原文的条目删除或改写。
2. 同一事实不重复引。
3. 拿不准一律 `unknown`，不凑支持度。
4. **真算不编造**：metric_value 的数字必须逐字出现在自己的 quote 里；换算值标 `derived` 并写 `derivation`（输入数值 + 算式），不得伪称原文直报。
5. 定位越深越好但不得越界：`sentence_id` 必须在所标 `paragraph_id` 内，跨文档借定位是硬错误。

## 复核锚点（他人如何用本表复查）
| 复核问题 | 命令 | 判据 |
|-|-|-|
| 这格取值真在这篇论文里吗 | `validate_and_render.py verify --work W --sample 30` | `cards_failed` 应为 0；每条失败含 reasons |
| 差异结论能复现吗 | `recheck.py snapshot --work W` 后 `diff --before A --after B` | 同材料时 `cells_changed` 应只涉及新论文 |
| 重复跑口径稳不稳 | `recheck.py stability --snapshots S1 S2` | `verdict=deterministic`；漂移时先查 materials 哈希 |
| 增益是真的吗 | `gain_report.py gain --baseline B --skill S` | `state=measured` 且 `evidence_pointers` 指到具体指标；`invalid_comparison` 表示对照不公平 |

