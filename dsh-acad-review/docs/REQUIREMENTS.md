# 3 道 review 赛题判据 → 产品能力与命令映射

产品 `acad-review` 的需求基线。左列是赛题原文判据（12 月赛 Period 5 review 赛道），右列是产品化后的可执行命令。赛题的题面专用性已剥离。

| 赛题 | 原题 | 题面判据 | 产品能力 | 引擎命令 |
|-|-|-|:-:|-|
| q1 | 引用与事实核验 | 引用支持判定：完整/部分/不支持/无法判定，识别结论超出引文 | R1 | `verify` |
| q1 | | 证据定位：结论落到页/段/图表/数据集条目，可回查定位串 | R1 | `locate` |
| q1 | | 事实来源可靠性：等级/出版状态/版本差异/更正撤稿 | R1 | `provenance` |
| q1 | | 预印本与正式版不一致处理 | R1 | `align` |
| q1/q2 | | 数值与统计一致性：正文/表格/图注/摘要数字、样本量、显著性不矛盾 | R2 | `statcheck` |
| q2 | 方法学审查 | 研究设计审查：设计类型与问题匹配、对照/分组/盲法/偏倚、终点与假设事先明确 | R2 | `preflight` |
| q2 | | 变量定义审查：暴露/结局/协变量/分组变量定义一致、切点/单位/缺失值有依据 | R2 | `preflight` |
| q2 | | 统计方法审查：检验与数据结构/分布/独立性匹配、多重比较/重复测量/敏感性分析 | R2 | `preflight` / `statcheck --methods` |
| q2 | | 样本量与检验效能审查：估算依据/效应量来源/α与把握度/失访剔除 | R2 | `power` |
| q2 | | 结果报告审查：效应量+CI、精确 p 值、统计量与自由度、图表与正文一致 | R2 | `statcheck --report` |
| q1/q3 | | 论证链完整性：结论跳跃/循环论证/以偏概全/缺对照/相关当因果 | R3 | `logic` |
| q3 | 论证逻辑审查 | 论点主张抽取：作者主张/引用观点/假设情形三分，限定条件保留 | R3 | `claims` |
| q3 | | 证据支撑核查：证据存在、来自本文或所引、足以支撑强度 | R3 | `claims` |
| q3 | | 章节衔接一致性：引言承诺→方法交付→结果一致、摘要与正文一致 | R3 | `claims` |
| q3 | | 严重度分级：与缺陷性质匹配（影响主结论/可修正/可复现性），不一律重大 | R3 | `sevcheck` |
| q1 | | 学术规范：署名/重复发表/数据与代码可用性/伦理与利益冲突 | R3 | `compliance` |
| q1/q2 | | 覆盖核对：六类问题全覆盖 | 横切 | `coverage` |
| q1/q2 | | 交付闸门：字段契约+证据完整+可复核标记 | 横切 | `gate` |
| 横切 | | 五要点交付报告 / 使用增益 | 横切 | `audit` / `gain` |

## 五要点（audit 契约，来自 3 题合并）

`result.metrics.five_points` 必须逐项声明并带 `evidence` 指针：
citation_verified（verify_report.json）/ locator_checkable（locate_report.json）/ methodology_matched（preflight_report.json）/ logic_sound（logic_report.json）/ compliance_complete（compliance_report.json）。

## 复用来源与署名

- `envelope`/`stat`：复用自 dsh-sci-figure（改 TOOL 名）。
- `factkit`：dec-review-q1 review_tool.py（引用支持四态/定位/来源/版本）。
- `methodkit`：dec-review-q2 review_tool.py（设计/变量/统计/效能）。
- `logickit`：dec-review-q3 review_tool.py（主张/逻辑/严重度）+ dec-review-q1 的 logic/compliance。
- `deliver`：dsh-exp-design deliver.py 框架改写 + q1/q2 的 gate/coverage。

## 构建期修复的真实缺陷

1. **拉丁字母变量名相关当因果漏报**（bench 抓出）：`_correlation_vars` 正则 `[一-鿥]{2,12}` 只匹配纯中文，"A暴露与B结局呈相关"抽不出变量 → CORRELATION_AS_CAUSATION 漏报。修复：允许中英混排变量名，bench 固化回归。
2. **preflight 忽略 manifest.research_question_type**（bench 抓出）：研究问题类型只从正文正则推断，manifest 字段形同虚设。修复：并集语义（正文检出 causal 或 manifest 声明 causal 均视为 causal），bench 固化回归。
3. **deliver gain 的 measured_by 笔误**：从 lit-research 复用时残留 "litkit gain"，改 "revkit gain"。
