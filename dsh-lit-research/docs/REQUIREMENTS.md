# 4 道 research 赛题判据 → 产品能力与命令映射

产品 `lit-research` 的需求基线。左列是赛题原文判据（12 月赛 Period 5 research 赛道），右列是产品化后的可执行命令。赛题的题面专用性（固定案例编号/文件名）已剥离。

| 赛题 | 原题 | 题面判据 | 产品能力 | 引擎命令 |
|-|-|-|:-:|-|
| q1 | 深度研究 Agent | 问题被拆成可独立检索的子问题（对象/机制/方法/时间/比较/证据六要素 + 依赖） | R1 | `decompose` |
| q1 | | 检索规划：顺序/来源范围/停止条件/前置与并行/禁重复检索 | R1 | `plan` |
| q1 | | 每条结论回链到具体文献段落 | R2 | `quote` / `matrix` |
| q1 | | 相互冲突的研究结论处理 + 证据强度 | R2 | `matrix`（双向披露） |
| q1 | | 多步工具调用留痕，整条路径可按记录复跑 | R5 | `replay` |
| q2 | 系统性文献综述 | 检索式：数据库/字段/布尔/同义词/受控词/时间语言限制 + 意图说明 | R1 | `plan --search` |
| q2 | | 纳排标准条款化可判定 + 优先级与冲突处理 | R3 | `screen --criteria` |
| q2 | | 两轮筛选逐条结论/理由/判定人，纳入集可追溯重算 | R3 | `screen` |
| q2 | | 质量评价量表逐维判定 + 依据位置 + 等级影响结论 | R3 | `quality` |
| q2 | | 换人能复跑出一致的纳入集与结论（一致率） | 横切 | `kappa` |
| q3 | 前沿趋势分析 | 趋势由可核对年度分布支撑 + 口径说明（在线/见刊/预印本） | R4 | `trend` |
| q3 | | 演化说清"什么时候、因为什么变化"（拐点+主题演化） | R4 | `trend --themes` |
| q3 | | 代表作覆盖各阶段且口径可说明 | R4 | `trend --canon` |
| q3 | | 空白有排除证据而不是检索遗漏 | R4 | `trend --gaps` |
| q4 | 选题创新评估 | 问题拆成可检验表述（对象/变量/基线/预期结论/可证伪条件） | R6 | `assess question` |
| q4 | | 已有工作比较矩阵（任务/方法/数据/评价/结论 + 无法比较原因） | R6 | `assess compare` |
| q4 | | 创新点分类（方法/数据/场景迁移/结论修正）+ 逐条是否已被覆盖 | R6 | `assess novelty` |
| q4 | | 可行性结论每个前提有来源或明确标为假设 + 失败风险 | R6 | `assess feasibility` |
| 横切 | | 六要点交付报告（拆解/覆盖/回链/冲突/综合/空白） | 横切 | `audit` |
| 横切 | | 使用增益：同输入同权限对照 | 横切 | `gain` |

## 六要点（audit 契约，来自 q1）

`result.metrics.six_points` 必须逐项声明并带 `evidence` 指针：
decomposition（plan.json#subquestions）/ coverage（search_plan.json）/ evidence_backlink（matrix.json）/ conflict（matrix.json，both_sides_listed）/ synthesis（matrix.md）/ gap（trend.json）。

## 复用来源与署名

- `envelope`/`stat`：复用自 dsh-sci-figure（仅改 TOOL 名）。
- `query`：dec-research-q1 research_tool.py（六要素槽位、依赖 DAG、检索式校验）。
- `evidence`：dec-research-q1 evidence_tool.py（逐字引文回查、证据矩阵、可复放校验）。
- `review`：dec-research-q2 syn_tool.py + dec-plugins-q2 cohens_kappa（去重、PRISMA 闭合、质量评价）。
- `trend`：dec-research-q3 trend_tool.py（年度分布、拐点、主题演化、代表作、空白排除证据）。
- `assess`：dec-research-q4 syn_tool.py（问题五槽位、比较矩阵、创新四分类、可行性状态机）。
- `deliver`：dsh-sci-figure deliver.py 框架（audit 诚实性/gain 公平性），改写为六要点研究闸。
