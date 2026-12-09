# readkit 引擎接口契约（v1.0）

产品：`paper-reader` —— 可自我核对的文献精读工作台（DSH 插件）。
引擎：`skills/paper-reader/scripts/readkit.py`，**纯 Python 3 标准库**，零第三方依赖、零网络。

## 全局铁律（沿用同族契约）

1. **绝不 traceback**；stdout 恒为单个 JSON 信封；退出码 0/1/2。
2. **诚实降级**：无法核对写 `unchecked[]` 带原因；**绝不编造解析结果、证据或来源**。
3. **证据回链**：每条抽取/断言/关系必须带回查定位（论文标识+章节/行号+原文片段）——q4/q8/q9 判据核心。
4. **AI 抽取、引擎核对**：解析/翻译/断言由 AI 完成，引擎核对保真性、一致性与证据链。
5. reading-q7（文献数据清洗）与 dsh-data-analysis 能力重叠，本产品不重复覆盖，聚焦"精读核对"。

## 统一返回信封
`{tool:"readkit", command, version, status, summary, metrics, violations[], unchecked[], next_actions[], artifacts[], sha256}`

## 需求 → 命令映射（9 道 reading 赛题判据）

| 赛题判据 | 产品能力 | 命令 |
|-|-|-|
| q1 章节与版式结构识别：多级层级保留、串栏错行检出 | P1 解析与结构 | `parse` |
| q5 公式识别与变量解释：编号、变量首次定义位置、单位 | P1 | `formula` |
| q5 数值核验：代入检查、数量级、成立范围 | P1 | `formula --numeric` |
| q2 图表数据提取：坐标/统计信息/子图编号关联 | P1 | `chart` |
| q3 译文核验：数字/单位/公式/图表编号/否定/限定保留 | P2 翻译与多文档 | `translate` |
| q3 术语一致性：全篇锁定同一译名、标题正文图注统一 | P2 | `glossary` |
| q4 共同字段抽取：统一字段、取值规则、来源标记 | P2 | `compare` |
| q4 方法条件对齐：口径归一、可比性判定 | P2 | `align` |
| q4 结论一致性与冲突归因 | P2 | `conflict` |
| q6 复现清单：材料/环境/参数三类取值依据、缺失状态 | P3 复现与知识单元 | `repro` |
| q6 结果比较：口径/容差/分级结论 | P3 | `reprodiff` |
| q8 断言拆解：单一可验证断言、条件限定保留、证据绑定 | P3 | `nanopub` |
| q9 图谱核对：实体对齐、关系有证据、来源绑定、增量更新 | P3 | `kgcheck` |
| q9 图谱查询：结果带证据、无法确定的关系标记 | P3 | `kgquery` |
| 横切：交付契约+哈希+状态诚实 / 增益 / 模板 / 自检 | 横切 | `audit` / `gain` / `spec` / `selftest` |

## 子命令清单（19 个）

### P1 解析与结构
- `parse --extract extract.json --source src.txt --out report.json`：解析结果核对——章节层级完整性（SECTION_MISSING/LEVEL_BROKEN）、串栏错行检测（COLUMN_MIX：句子在栏目边界处语义断裂，用词面重叠启发式）、页眉页脚残留（HEADER_RESIDUE）、每段回链原文位置。→ q1
- `formula --formulas formulas.json --source src.txt [--numeric] --out report.json`：公式核对——编号连续性（EQ_NUMBER_GAP）、每个变量有定义位置（VAR_UNDEFINED，区分原文定义/上下文推断/常识三类）、--numeric 时可计算公式代入核验（代入值不满足等式，容差相对 1% → NUMERIC_MISMATCH；数量级差异 → MAGNITUDE_ERROR）。→ q5
- `chart --chart chart.json --source src.txt --out report.json`：图表提取核对——数据点坐标在图注声明范围内（POINT_OUT_OF_RANGE）、统计声明与正文一致（STAT_MISMATCH）、子图编号与图注/正文引用对应（SUBFIG_ORPHAN）。→ q2

### P2 翻译与多文档
- `translate --source src.txt --translation zh.txt --out report.json`：译文核验——数字/单位保留（NUMBER_LOST/UNIT_ALTERED）、公式与图表编号保留（REF_LOST）、否定保留（NEGATION_LOST）、限定条件保留（QUALIFIER_LOST）。逐句对齐，命中给行号。→ q3
- `glossary --translation zh.txt --glossary glossary.json --out report.json`：术语一致性——术语表内一源多译（TERM_INCONSISTENT）、全文未按表译（TERM_VIOLATION）、标题/正文/图注分区统计。→ q3
- `compare --fields fields.json --papers papers/ --out report.json`：共同字段抽取核对——统一字段齐全（FIELD_MISSING）、每字段取值带来源标记（FIELD_NO_PROVENANCE）、取值规则声明（RULE_UNDECLARED）。→ q4
- `align --matrix matrix.json --out report.json`：方法条件对齐——可比性判定（同口径/可比子集/不可比三态）、口径归一记录（NORMALIZATION_MISSING）、不可比却被并列比较（INCOMPARABLE_MIXED）。→ q4
- `conflict --claims claims.json --out report.json`：结论一致性判定——多篇结论方向一致/部分一致/冲突三态、冲突必须归因到具体条件差异（CONFLICT_NO_ATTRIBUTION）、判定与证据行回链。→ q4

### P3 复现与知识单元
- `repro --checklist checklist.json --paper src.txt --out report.json`：复现清单核对——每项材料/环境/参数有来源（ITEM_NO_SOURCE）、参数取值依据三类区分（明确给出/代码推断/自行设定 → PARAM_BASIS_MISSING）、缺失状态标记（MISSING_UNMARKED）。→ q6
- `reprodiff --report report.json --out out.json`：结果比较核对——比较口径与容差声明（TOLERANCE_MISSING）、分级结论（可复现/部分/不可）与证据一致（GRADE_INCONSISTENT）、数值波动 vs 方法性差异区分。→ q6
- `nanopub --assertions assertions.json --source src.txt --out report.json`：断言核对——单一断言（复合句未拆 → COMPOUND_ASSERTION）、条件限定保留（CONDITION_DROPPED）、证据绑定（每条断言带最小证据片段+原文位置 → EVIDENCE_MISSING/EVIDENCE_NOT_IN_SOURCE）、来源元数据（PROVENANCE_INCOMPLETE）。→ q8
- `kgcheck --graph graph.json --papers papers/ --out report.json`：图谱核对——实体对齐依据（ALIAS_NO_BASIS）、每条边有证据支持（EDGE_NO_EVIDENCE）、证据回链真实存在（EVIDENCE_LOCATOR_INVALID）、增量更新保留既有编号（ID_REASSIGNED）。→ q9
- `kgquery --graph graph.json --query query.json --out report.json`：图谱查询核对——查询结果节点/边均在图谱中（RESULT_NOT_IN_GRAPH）、结果带支撑证据（RESULT_NO_EVIDENCE）、无法确定的关系明确标记（UNKNOWN_UNMARKED）。→ q9

### 横切
- `audit --result result.json`：交付总闸（五要点：解析保真/翻译保真/比较可对齐/复现可分级/知识单元有证据 + 契约 + 哈希 + 状态诚实）。
- `gain --baseline B --skill S`：同输入同权限五元签名。
- `spec --name kind`：打印 extract/formulas/fields/assertions/graph/result 模板。
- `selftest`：已知值守护。

## 共享内核
| 模块 | 内容 | 来源 |
|-|-|-|
| `envelope`/`stat` | 信封/统计 | 复用产品族（改 TOOL 名） |
| `parsekit` | parse/formula/chart | dec-reading-q1/q5/q2 |
| `comparekit` | translate/glossary/compare/align/conflict | dec-reading-q3/q4 |
| `evidkit` | repro/reprodiff/nanopub/kgcheck/kgquery | dec-reading-q6/q8/q9 |
| `deliver` | audit/gain/spec/selftest | 产品族框架改写 |
