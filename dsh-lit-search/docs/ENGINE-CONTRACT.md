# seekit 引擎接口契约（v1.0）

产品：`lit-search` —— 可自我核对的文献检索与馆藏管理工作台（DSH 插件）。
引擎：`skills/lit-search/scripts/seekit.py`，**纯 Python 3 标准库**，零第三方依赖、零网络。

## 全局铁律（沿用同族契约）

1. **绝不 traceback**；stdout 恒为单个 JSON 信封；退出码 0/1/2。
2. **诚实降级**：无法核对写 `unchecked[]` 带原因；**绝不编造文献记录、判定理由或证据**。
3. **判定可复核**：每条筛选/去重/质量判定给出依据（命中哪条纳排条件、依据哪段摘要证据、置信度）——q1/q5 判据核心。
4. **幂等与可回滚**：批量操作核对强调幂等、失败可续跑、误删保护（lib q2 判据）。
5. **AI 判定、引擎核对**：相关性/质量判定由 AI 做出，引擎核对判定的结构化与证据链。

## 统一返回信封
`{tool:"seekit", command, version, status, summary, metrics, violations[], unchecked[], next_actions[], artifacts[], sha256}`

## 需求 → 命令映射（search 6 题 + library 4 题）

| 赛题判据 | 产品能力 | 命令 |
|-|-|-|
| search-q1 相关性判断：直接/间接/不相关三态、逐条理由带证据 | S1 筛选与覆盖 | `screen` |
| search-q1 排序：稳定可解释、同分处理 | S1 | `rank` |
| search-q4 覆盖率：参考集冻结、命中判定、漏检分类、闭环复核 | S1 | `coverage` |
| search-q2/q3 去重：标识符精确+标题模糊、可解释、合并优先级 | S2 多库与追踪 | `dedup` |
| search-q2 来源回溯：来源库/请求参数/原始响应/字段来源 | S2 | `provenance` |
| search-q3 增量追踪：水位/时间窗/幂等重跑/提醒抑制 | S2 | `increment` |
| search-q5 质量评价：维度条目化、证据定位、偏倚四态、分级阈值 | S3 质量与专利 | `quality` |
| search-q6 专利：号码规范化/同族归并/法律状态/风险分级 | S3 | `patent` |
| library-q1 文件入库：哈希一致/目录组织/命名规范/版本链 | S4 馆藏管理 | `archive` |
| library-q2 自动分类：归属依据/标签粒度/命名降级/幂等 | S4 | `classify` |
| library-q3 知识库问答：论断-原文对应、证据回链、不确定性分级 | S4 | `qa` |
| library-q4 批注沉淀：类型区分/来源定位/关联依据 | S4 | `notes` |
| 横切：交付契约+哈希+状态诚实 / 增益 / 模板 / 自检 | 横切 | `audit` / `gain` / `spec` / `selftest` |

## 子命令清单（16 个）

### S1 筛选与覆盖
- `screen --candidates cand.json --criteria criteria.json --out report.json`：筛选判定核对——每条候选有 verdict（include|pending|exclude 三态）→ VERDICT_MISSING；verdict 依据的纳排条件条款存在 → CRITERION_UNKNOWN；理由非空且引用摘要证据（quote 在候选摘要中回查）→ REASON_NO_EVIDENCE；冲突处理（同研究多篇报道标记）→ DUPLICATE_UNFLAGGED。→ q1
- `rank --ranking rank.json --out report.json`：排序核对——顺序稳定（同输入重排结果一致，canonical 比对）→ RANK_UNSTABLE；同分处理声明（tie_policy）→ TIE_POLICY_MISSING；每条排序键可解释（score_breakdown 非空）→ SCORE_NO_BREAKDOWN。→ q1
- `coverage --reference ref.json --results results.json --out report.json`：覆盖率核对——参考集冻结哈希（REFSET_NOT_FROZEN）；逐条命中状态（hit|miss）→ HIT_UNJUDGED；漏检分类到可操作原因（同义词/字段限制/时间窗/来源未收录/标识异常）→ MISS_UNCLASSIFIED；覆盖率/遗漏率实算复核（COVERAGE_MISMATCH）。→ q4

### S2 多库与追踪
- `dedup --records records.json --out report.json`：去重核对——DOI/标识符归一化（大小写、doi.org 前缀）→ ID_NOT_NORMALIZED；精确匹配+标题模糊（归一化标题+作者+年份，相似度阈值声明）→ FUZZY_NO_THRESHOLD；重复组判定理由（MATCH_NO_BASIS）；合并优先级声明（preprint<published 等）→ MERGE_POLICY_MISSING。→ q2/q3
- `provenance --records records.json --out report.json`：来源回溯核对——每条记录带来源库（SOURCE_MISSING）、请求参数（QUERY_PARAMS_MISSING）、原始响应片段（RAW_SNIPPET_MISSING）、字段级来源（FIELD_PROVENANCE_MISSING）。→ q2
- `increment --state state.json --fetch fetch.json --out report.json`：增量追踪核对——水位/快照存在（WATERMARK_MISSING）；时间窗起止与时区声明（WINDOW_UNDECLARED）；重跑幂等（同 fetch 重放产出相同新增集 → NOT_IDEMPOTENT）；提醒抑制规则（版本更新/撤稿更正与真正新发现区分 → ALERT_KIND_UNSET）。→ q3

### S3 质量与专利
- `quality --assessment assess.json --papers papers/ --out report.json`：质量评价核对——维度条目化（设计/样本/测量/统计/报告 ≥4 维）→ DIMENSION_MISSING；每条判定带证据定位（页/章/图表+原文片段）→ JUDGMENT_NO_EVIDENCE；偏倚四态（明确存在/可能存在/未见迹象/证据不足）→ BIAS_STATE_INVALID；分级阈值声明且与维度汇总一致 → GRADE_INCONSISTENT。→ q5
- `patent --records patents.json --out report.json`：专利核对——号码格式规范化（公开号/申请号格式校验）→ NUMBER_INVALID；同族归并（同优先权号的记录须归并或说明）→ FAMILY_UNMERGED；法律状态带来源与查询日期（STATUS_NO_PROVENANCE）；风险分级（证据强度/不确定性标注）→ RISK_UNGRADED。→ q6

### S4 馆藏管理
- `archive --manifest manifest.json --root dir/ --out report.json`：入库核对——清单条目与磁盘文件哈希一致（HASH_MISMATCH）；缺失文件（FILE_MISSING）；目录组织约定（命名规范违规 → NAMING_VIOLATION）；版本链（同文档多版本按哈希+时间排序，谁替代谁明确 → VERSION_CHAIN_BROKEN）。→ lib-q1
- `classify --plan plan.json --root dir/ --out report.json`：分类核对——每文件归属依据（CLASSIFY_NO_BASIS）；标签粒度（同义标签未合并 → TAG_SYNONYM_UNMERGED）；自动命名降级规则（缺字段时 fallback 声明 → NAMING_FALLBACK_MISSING）；计划幂等（重放相同计划产生相同动作集 → NOT_IDEMPOTENT）；删除动作保护（DELETE_UNPROTECTED 必拦）。→ lib-q2
- `qa --answer answer.json --corpus dir/ --out report.json`：问答核对——关键论断带引用（CLAIM_NO_CITATION）；引用坐标（文件+段落/页码）回查原文逐字命中 → CITATION_NOT_FOUND；不确定性分级（证据不足/冲突/不可读/权限受限声明）→ UNCERTAINTY_UNGRADED。→ lib-q3
- `notes --notes notes.json --corpus dir/ --out report.json`：批注沉淀核对——批注类型区分（highlight|underline|margin|note → TYPE_INVALID）；每条笔记带来源定位（文件+页/段）→ NOTE_NO_SOURCE；关联依据（关联条目须给 basis → LINK_NO_BASIS）；同一文献重复下载的批注归并提示（unchecked）。→ lib-q4

### 横切
- `audit --result result.json`：五要点（筛选判定有依据/覆盖可复跑/多库可追溯/质量分级有阈值/馆藏哈希一致 + 契约 + 哈希 + 状态诚实）。
- `gain` / `spec` / `selftest`：同族。

## 共享内核
| 模块 | 内容 | 来源 |
|-|-|-|
| `envelope`/`stat` | 信封/统计 | 复用产品族 |
| `searchkit` | screen/rank/coverage/dedup | dec-search-q1/q4/q2 |
| `trackkit` | provenance/increment/quality/patent | dec-search-q2/q3/q5/q6 |
| `shelfkit` | archive/classify/qa/notes | dec-library-q1/q2/q3/q4 |
| `deliver` | audit/gain/spec/selftest | 产品族框架改写 |
