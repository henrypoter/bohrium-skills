# litkit 引擎接口契约（v1.0）

产品：`lit-research` —— 可自我核对的深度研究与文献综述工作台（DSH 插件）。
引擎：`skills/lit-research/scripts/litkit.py`，**纯 Python 3 标准库**，零第三方依赖、零网络。

## 全局铁律（与 figkit 同源，12 月赛教训）

1. **绝不 traceback**：`main()` 外层 `try/except BaseException`，异常转 JSON 错误。任何破损输入零栈。
2. **stdout 恒为单个 JSON 信封**；退出码 `0`=通过 / `1`=违例命中 / `2`=用法或环境错误。
3. **诚实降级**：无法核对写 `unchecked[]` 带原因；缺字段 `null`+`reason`；**绝不编造**。
4. **逐字引文回原文**：所有 quote/locator 必须能在指定来源文件里逐字找到，定位到行/段落。
5. **可复跑**：计划、筛选、裁决、综合全部留痕（JSON 记录），换人能按记录重算。
6. **AI 优先**：命令失败给 `next_actions` 人工接管路径。

## 统一返回信封
`{tool:"litkit", command, version, status, summary, metrics, violations[], unchecked[], next_actions[], artifacts[], sha256, counts}`

## 需求 → 命令映射（4 道 research 赛题判据）

| 赛题判据 | 产品能力 | 命令 |
|-|-|-|
| q1 子问题拆解（对象/机制/方法/时间/比较/证据六要素 + 依赖 DAG + 可独立检索） | R1 问题结构化 | `decompose` |
| q1 检索规划（顺序/来源范围/停止条件/禁重复检索） | R1 | `plan` |
| q1 每条结论回链具体文献段落 + 冲突双向披露 + 证据强度 | R2 证据链 | `quote` / `matrix` |
| q1 整条路径按记录复跑（工具调用留痕） | R5 可复跑 | `replay` |
| q2 检索式（数据库/字段/布尔/同义词/时间语言限制 + 意图说明） | R1 | `plan --search` |
| q2 纳排标准条款化可判定 + 优先级与冲突处理 | R3 综述流程 | `screen --criteria` |
| q2 两轮筛选逐条结论/理由/判定人，纳入集可重算 | R3 | `screen` |
| q2 质量评价量表逐维判定 + 依据位置 + 等级如何影响结论 | R3 | `quality` |
| q3 趋势由可核对年度分布支撑 + 口径说明（在线/见刊/预印本） | R4 趋势分析 | `trend` |
| q3 主题演化（出现/合并/分裂/衰退 + 术语漂移 + 阶段依据） | R4 | `trend --themes` |
| q3 代表作覆盖各阶段且口径可说明；空白有排除证据非检索遗漏 | R4 | `trend --canon --gaps` |
| q4 问题拆成可检验表述（对象/变量/基线/预期结论/可证伪条件） | R6 选题评估 | `assess question` |
| q4 已有工作比较矩阵（任务/方法/数据/评价/结论 + 无法比较原因） | R6 | `assess compare` |
| q4 创新点分类（方法/数据/场景迁移/结论修正）+ 逐条是否已被覆盖 | R6 | `assess novelty` |
| q4 可行性前提逐条有来源或标为假设 + 失败风险 | R6 | `assess feasibility` |
| 横切：纳入集两人一致率 / 报告真实性 / 增益公平 | 横切 | `kappa` / `audit` / `gain` |
| 横切：引擎自检 | 横切 | `selftest` |

## 子命令清单（16 个）

### R1 问题结构化与检索规划
- `decompose --question q.txt --out plan.json`：六要素槽位识别、子问题清单（可独立检索）、依赖 DAG（拓扑序、去重、无环）、槽位覆盖核对。→ research-q1 research_tool
- `plan --plan plan.json --out search_plan.json`：检索式生成与校验（布尔语法、同义词表、字段、数据库范围、时间/语言限制、每段意图）、拓扑序调度、停止条件、禁重复检索。→ research-q1

### R2 证据链
- `quote --source FILE --claims claims.json`：每条引文逐字回原文、定位到行、幽灵文献/幽灵引文拦截。→ research-q1 evidence_tool
- `matrix --plan plan.json --evidence evidence.json --out matrix.md/json`：结论↔证据↔子问题回链表、冲突双向披露（A 说 X、B 说 ¬X 且互相引用对方）、空白挂检索缺口。→ research-q1

### R3 系统性综述流程
- `screen --corpus corpus.jsonl --criteria criteria.json --out screen_log.json`：题录级去重（DOI/标题归一）、两轮筛选（题录/全文）、逐条判定+理由+判定人、排除理由码、PRISMA 流计数闭合。→ research-q2 syn_tool
- `kappa --a a.jsonl --b b.jsonl`：Cohen's kappa 双判定一致率。→ stat.cohens_kappa（已复用）
- `quality --included included.jsonl --scale scale.json --out quality.json`：量表逐维判定+依据行定位+总等级+等级如何影响结论权重。→ research-q2/q4

### R4 趋势分析
- `trend --corpus corpus.jsonl --out trend.json`：年度分布、增长速率、拐点（区分离散波动）、口径标注；`--themes` 主题演化（术语出现/合并/分裂/衰退 + 阶段划分依据）；`--canon` 代表作覆盖核对；`--gaps` 空白必须带排除证据。→ research-q3 trend_tool

### R5 可复跑
- `replay --trace trace.jsonl --out replay_report.json`：工具调用留痕校验（参数/返回数/重试/uses 链），按记录可重放。→ research-q1

### R6 选题评估
- `assess question|compare|novelty|feasibility --input x.json --out y.json`：四子命令对应 q4 四件事，前提逐条带来源或显式标 hypothesis。→ research-q4 syn_tool

### 横切
- `audit --result result.json [--bind artifact=path]`：交付总闸（六要点：拆解/覆盖/回链/冲突/综合/空白 + 契约 + 哈希 + 状态诚实）。
- `gain --baseline B --skill S`：同 case_id+同输入 SHA-256+同 permissions/model/budget 才算 delta。
- `spec --name kind`：打印 plan/criteria/scale/corpus/result 模板。
- `selftest`：已知值守护。

## 共享内核
| 模块 | 内容 | 来源 |
|-|-|-|
| `envelope` | JSON 信封/退出码/哈希绑定 | 复用 dsh-sci-figure（仅改 TOOL 名） |
| `stat` | kappa/聚合/均值 | 复用 dsh-sci-figure |
| `evidence` | 引文逐字回查/行定位/证据矩阵/冲突 | dec-research-q1 evidence_tool.py |
| `review` | 检索式/纳排/筛选/PRISMA/质量评价 | dec-research-q2 syn_tool.py + q4 |
| `trend` | 年度分布/拐点/主题演化/代表作/空白 | dec-research-q3 trend_tool.py |
| `assess` | 问题结构化/比较矩阵/创新分类/可行性 | dec-research-q4 syn_tool.py |
| `query` | decompose/plan DAG | dec-research-q1 research_tool.py |
