# 检索协议模板（protocol.md）

> 填完后随 result.json 一并交付。协议版本号必须写死；后续任何标准改动都要升版本并在 `change_log` 记录「哪条标准、何时、为何、影响了哪些已判记录」。

## 1. 问题与范围
- 研究问题（一句话，可检验）：
- 拆解：对象 / 机制或方法 / 人群或样本 / 时间范围 / 比较关系 / 证据要求
- 边界：数据库范围、语种、文献类型、是否含预印本与灰色文献、时间窗起止

## 2. 检索式（每个库一行，逐条可复跑）
| 编号 | 数据库 | 检索式 | 字段 | 时间窗 | 语种 | 检索日期 | 命中数 |
|-|-|-|-|-|-|-|-|
| Q1 |  |  | title/abstract |  |  |  |  |

> 记录**检索日期**是复跑的前提。检索式与纳入标准的对应关系写在下一节每条标准后面。

## 3. 纳入/排除标准（逐条落到可判定判据，含版本）
| 标准编号 | 类型(纳入I/排除E) | 判据（可判定，不含"相关/合理"等模糊词） | 需要什么证据 | 对应检索式 | 版本 |
|-|-|-|-|-|-|
| I1 | 纳入 | 研究对象为 X 且 报告 Y 结局 | 标题或摘要出现 X 与 Y | Q1,Q2 | v1.0 |

## 4. 独立标注与一致性（有真实双标注才计算）
- 有 A/B 时写明人或模型；**独立标注，互不可见对方结果**。决策一致率 ≥0.80 且 Cohen's κ ≥0.60，未达标须重训标准或重标。
- 命令：`python3 scripts/search_tool.py agreement pairs.json`。
- 只有一名标注者时允许有限初筛，但 κ/一致率填 null 并披露，不虚构人工或第二模型标注。

## 5. 冲突仲裁
- 分歧类型：`decision`（纳/排相反）、`reason_code`（都纳但理由不同）、`evidence`（依据片段指向不同位置）。
- 仲裁人：______；仲裁必须写结论 + 依据，**不得用多数票或平均掩盖实质分歧**。
- 记录表：见 `worksheets.md` 仲裁表。

## 6. 计数闭合与审计
- 必须闭合：`原始 N → 去重后 M → 已判定 K（纳入+排除+待定）`，且 `M ≤ N`、`K = M`。
- 校验命令：`python3 scripts/search_tool.py audit result.json`（不闭合返回非零）。
- 审计日志逐行记录：步骤、输入数、输出数、操作人、时间、标准版本。

## 7. 增益对照（使用增益 25 分的证据）
- 同一批题录、同一标准版本，分别用**基础 Agent（不加载 Skill）**与**加载本 Skill**各跑一次。
- `result.json.gain.baseline` 嵌入基线的 `origin/case_id/snapshot_id/protocol_version/top_k/screening`；`gain.metrics.top_k_overlap/label_agreement` 必须能被 `gaincheck` 从嵌入基线**独立复算**。
- 无平台保留的同输入基线时，`baseline=null, metrics=null, note=原因`，**不手填数字**。
- 对照必须同输入、同标准；差异要能指到具体记录，不能只给总体结论。
- 校验命令：`python3 scripts/search_tool.py gaincheck result.json`（复算不符或非同输入返回非零）。

## 8. 可复算排序协议（先于结果冻结）
- 维度 JSON：`{id,name,weight,anchors:{0,1,2}}`，权重和为 1。
- 缺失：相应维度 `null`，写 `unknown_dimensions/unknown_details`；公式固定 `known_weight_renormalized`。
- 阈值与 k：`0 <= exclude_max < include_min <= 2`，`top_k` 是排序前 k 个 ID，但保留全部候选。
- 平局键固定：`unknown_last,total_desc,record_id_asc`；同组逐条写 tie_resolution，ID 不表示科学优劣。
- 引文规则：每条 evidence 的 snippet 逐字截自该记录 `title`/`abstract`，location 写 `title` 或 `abstract sentence N`。
- 硬闸：`python3 scripts/search_tool.py rankcheck result.json` 与 `python3 scripts/search_tool.py citecheck result.json`。

## 9. 适用边界与不适用
- 本 Skill 处理的是**有限快照**（给定题录集合），不声称在线数据库全覆盖、不声称全局召回率。
- 不替代同行评审、不替代研究者的最终科学判断；模型判定默认是「待复核建议」。
