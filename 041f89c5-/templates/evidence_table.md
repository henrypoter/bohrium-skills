# 选题评估证据与比较模板（v2.1.0）

## A. 最近邻比较矩阵

| record_id | task | method | data | evaluation | conclusion | comparability | 不可直接比较原因 | location | 原文 quote（逐字） |
|-|-|-|-|-|-|-|-|-|-|
| R1 | 任务T | 方法M1 | 数据D1 | F1 | 原文结论 | partial | 数据划分不同 | 结果第2段 | 逐字摘录（quote_check 会回原文文件核验） |

## B. 创新差异与证据

| novelty_id | innovation_type | nearest_record_id | dimension | existing | proposed | bounded_claim | status | location | 原文 quote（逐字） |
|-|-|-|-|-|-|-|-|-|-|
| N1 | data | R1 | data | 已有数据与约束 | 拟议增量 | 仅限本次检索 | supported | 方法第1段 | 逐字摘录 |

规则：场景迁移不得冒充方法创新；`absolute_novelty_claimed=false`；每条差异都回链最近邻，不能以"未检出"代替比较。

## C. 可行性前提

| premise_id | category | statement | status | evidence.type | record_id/case路径 | location | quote/assumption_reason | validation | failure_risk | mitigation |
|-|-|-|-|-|-|-|-|-|-|-|
| P1 | compute | 单卡可运行 | assumption | case_input | /proposal/resources | /proposal/resources/gpu | 输入未给显存 | 单批次显存测试 | OOM | 缩小模型/分批 |

数据、算力、实验、时间、人员五类均须回应。verified 必须有实际来源与逐字 quote；assumption/unknown 必须有验证动作。最终建议须回链问题、创新判断和 feasibility decision。

## D. 定量结论（真算不编造）

| quantity_id | label | formula | 输入(name=value, location, quote) | value | tolerance |
|-|-|-|-|-|-|
| QN1 | R2与R1的F1差值 | (b - a) * 100 | a=0.70 / b=0.72（均带 location+逐字 quote） | 2.0 | 1e-9 |

`compute_check` 用纯标准库 AST 重算 formula，报告 value 与重算值不符即失败；每个输入数字都必须回链材料位置与逐字原文。算不出来的写 unknown，不得手填。

## E. 使用增益对照（同输入同权限）

| metric_id | name | baseline | skill | delta(=skill-baseline) | command |
|-|-|-|-|-|-|
| GM1 | 逐字引文命中率% | null/实测 | null/实测 | null/实测 | `python3 scripts/syn_tool.py gain_compare --baseline <BASE.json> --skill <SKILL.json> --source-root /input --input /input/case.json` |

规则：`gain.conditions` 四个 same_* 必须为 true 且双方 case 版本/访问权限一致；未实测填 null 并写 reason；`gain_check` 拦下手填 delta 与权限不一致的对照。
