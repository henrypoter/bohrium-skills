# revkit 引擎接口契约（v1.0）

产品：`acad-review` —— 可自我核对的学术审查工作台（DSH 插件）。
引擎：`skills/acad-review/scripts/revkit.py`，**纯 Python 3 标准库**，零第三方依赖、零网络。

## 全局铁律（沿用 figkit/litkit/datakit/expkit 同源契约）

1. **绝不 traceback**：`main()` 外层 `try/except BaseException`，异常转 JSON 错误。
2. **stdout 恒为单个 JSON 信封**；退出码 `0`=通过 / `1`=违例命中 / `2`=用法或环境错误。
3. **诚实降级**：无法核对写 `unchecked[]` 带原因；缺字段 `null`+`reason`；**绝不编造引文、定位或判定**。
4. **每条意见可回链**：审查意见必须落到稿件原文的具体位置（页/段/句/图表条目），判定与引文语义一致。
5. **复核可重跑**：复核人按记录独立重跑能得到同一批结论（canonical 哈希一致性）。
6. **AI 优先**：命令失败给 `next_actions` 人工接管路径。

## 统一返回信封
`{tool:"revkit", command, version, status, summary, metrics, violations[], unchecked[], next_actions[], artifacts[], sha256, counts}`

## 需求 → 命令映射（3 道 review 赛题判据）

| 赛题判据 | 产品能力 | 命令 |
|-|-|-|
| q1 引用支持判定：完整支持/部分支持/不支持/无法判定，识别结论超出引文 | R1 引用与事实核验 | `verify` |
| q1 证据定位：结论落到页/段/图表/数据集条目，可回查定位串 | R1 | `locate` |
| q1 事实来源可靠性：等级/出版状态/版本差异/更正撤稿 | R1 | `provenance` |
| q1 预印本与正式版不一致处理 | R1 | `align` |
| q1 数值与统计一致性：正文/表格/图注/摘要数字、样本量、显著性不矛盾 | R2 方法学审查 | `statcheck` |
| q2 研究设计审查：设计类型与问题匹配、对照/分组/盲法/偏倚、主要终点与假设事先明确 | R2 | `preflight` |
| q2 变量定义审查：暴露/结局/协变量/分组变量定义一致、切点/单位/缺失值处理有依据 | R2 | `preflight --variables` |
| q2 统计方法审查：检验与数据结构/分布/独立性匹配、多重比较/重复测量/敏感性分析 | R2 | `statcheck --methods` |
| q2 样本量与检验效能审查：估算依据/效应量来源/α与把握度/失访剔除处理 | R2 | `power` |
| q2 结果报告审查：效应量+CI、精确 p 值、统计量与自由度、图表与正文数值一致 | R2 | `statcheck --report` |
| q1/q3 论证链完整性：结论跳跃/循环论证/以偏概全/缺对照/相关当因果 | R3 论证逻辑审查 | `logic` |
| q3 论点主张抽取：作者主张/引用观点/假设情形三分，限定条件保留 | R3 | `claims` |
| q3 证据支撑核查：主张证据存在、来自本文或所引、足以支撑强度 | R3 | `claims --evidence` |
| q3 章节衔接一致性：引言承诺→方法交付→结果一致、摘要与正文一致、图表与描述对应 | R3 | `claims --consistency` |
| q3 严重度分级：与缺陷性质匹配（影响主结论/可修正/可复现性），不一律"重大缺陷" | R3 | `sevcheck` |
| q1 学术规范：署名/重复发表/数据与代码可用性/伦理与利益冲突声明 | R3 | `compliance` |
| q1/q2 覆盖核对：六类/五类问题全覆盖 | 横切 | `coverage` |
| q1/q2 交付闸门：字段契约+证据完整+可复核 | 横切 | `gate` |
| 横切：交付契约+哈希+状态诚实 / 增益公平 / 模板 / 自检 | 横切 | `audit` / `gain` / `spec` / `selftest` |

## 子命令清单（17 个）

### R1 引用与事实核验
- `verify --claims claims.json --manuscript ms.txt --sources src/ --out report.json`：每条引用主张的引文支持判定（full/partial/unsupported/undeterminable 四态 + 语义比对），识别"结论超出引文范围"（OVERCLAIM）。→ q1 verify
- `locate --claims claims.json --manuscript ms.txt --sources src/ --out report.json`：每条结论生成可回查定位串（页/段/句/图表条目），验证定位真实存在（LOCATOR_INVALID）。→ q1 locate
- `provenance --claims claims.json --registry registry.json --out report.json`：来源可靠性核对（等级/出版状态/更正撤稿登记比对），预印本标记。→ q1 provenance
- `align --claims claims.json --registry registry.json --out report.json`：预印本 vs 正式版差异比对（VERSION_MISMATCH）。→ q1 align

### R2 方法学审查
- `preflight --manuscript ms.txt [--manifest manifest.json] --out report.json`：研究设计/变量定义/统计方法三段预检（设计类型与问题匹配、对照/盲法/偏倚、变量定义一致、检验与数据结构匹配）。→ q2 preflight
- `statcheck --manuscript ms.txt [--tables tables.json] [--alpha 0.05] --out report.json`：数值一致性核对（正文 vs 表格 vs 摘要的数字/样本量/显著性表述矛盾 STAT_INCONSISTENT）；`--methods` 统计方法审查；`--report` 结果报告审查。→ q2 statcheck
- `power --manuscript ms.txt [--spec power.json] --out report.json`：样本量与效能审查（估算依据/效应量来源/α/把握度报告齐全，失访剔除处理说明）。→ q2 power

### R3 论证逻辑审查
- `claims --manuscript ms.txt [--claims claims.json] --out report.json`：主张抽取核对（作者主张/引用观点/假设情形三分，限定条件保留）+ `--evidence` 证据支撑核查 + `--consistency` 章节一致性。→ q3 claims
- `logic --manuscript ms.txt [--out report.json]`：推理链完整性（结论跳跃/循环论证/以偏概全/缺对照/相关当因果）。→ q1 logic + q3
- `sevcheck --review review.json --out report.json`：严重度分级核对（每条意见严重度与缺陷性质匹配：影响主结论→major、可修正→minor、影响可复现性→major；分级依据非空）。→ q3 sevcheck
- `compliance --manuscript ms.txt --require require.json --out report.json`：学术规范核查（署名/重复发表/数据可用性/伦理/利益冲突）。→ q1 compliance

### 横切
- `coverage --result result.json [--out report.json]`：覆盖核对（六类/五类问题全覆盖，缺类 → COVERAGE_GAP）。
- `gate --result result.json [--out report.json]`：交付闸门（字段契约+证据完整+可复核标记）。
- `audit --result result.json`：交付总闸（五要点：引用核验/定位可回查/方法学匹配/逻辑一致/规范齐全 + 契约 + 哈希 + 状态诚实）。
- `gain --baseline B --skill S`：同输入同权限五元签名。
- `spec --name kind`：打印 claims/registry/review/result 模板。
- `selftest`：已知值守护。

## 共享内核
| 模块 | 内容 | 来源 |
|-|-|-|
| `envelope` | JSON 信封/退出码/哈希绑定 | 复用 dsh-sci-figure（改 TOOL 名） |
| `stat` | 统计/单位换算 | 复用 dsh-sci-figure |
| `factkit` | verify/locate/provenance/align | dec-review-q1 review_tool.py |
| `methodkit` | preflight/statcheck/power | dec-review-q2 review_tool.py |
| `logickit` | claims/logic/sevcheck/compliance | dec-review-q3 review_tool.py + q1 logic/compliance |
| `deliver` | coverage/gate/audit/gain/spec/selftest | dsh-exp-design deliver.py 框架改写 + q1/q2 gate/coverage |
