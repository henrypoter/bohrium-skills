# writekit 引擎接口契约（v1.0）

产品：`sci-writing` —— 可自我核对的学术写作工作台（DSH 插件）。
引擎：`skills/sci-writing/scripts/writekit.py`，**纯 Python 3 标准库**，零第三方依赖、零网络。

## 全局铁律（沿用同族契约）

1. **绝不 traceback**：`main()` 外层 `try/except BaseException`，异常转 JSON 错误。
2. **stdout 恒为单个 JSON 信封**；退出码 `0`=通过 / `1`=违例命中 / `2`=用法或环境错误。
3. **诚实降级**：无法核对写 `unchecked[]` 带原因；**绝不编造事实、引文或改写依据**。
4. **保真优先**：改写/校对必须保留事实、数字与引用的来源或修改记录（q1/q3/q7 判据核心）。
5. **边界保护**：必要科学限定、阴性结果、忠实翻译、授权外保留文本不自动算冗余（q5/q6/q7 判据明确保护项）。
6. **AI 优先**：命令失败给 `next_actions` 人工接管路径。

## 统一返回信封
`{tool:"writekit", command, version, status, summary, metrics, violations[], unchecked[], next_actions[], artifacts[], sha256}`

## 需求 → 命令映射（8 道 writing 赛题判据）

| 赛题判据 | 产品能力 | 命令 |
|-|-|-|
| q1 事实、数字和引用保留来源或修改记录 | W1 保真与事实核对 | `claims` / `citeaudit` |
| q1 结构完整性（摘要/引言/方法/结果/讨论） | W1 | `structure` |
| q3 事实与技术含义保真（改写前后数字/术语/论断不漂移） | W1 | `fidelity` |
| q3 证据与论断保真（引用归属、强度表述不失真） | W1 | `fidelity --evidence` |
| q5/q6/q7 引文/材料逐字回查（修改记录可核对） | W1 | `quote` |
| q7 忠实/锁定范围核对（授权外文本不擅动、关键设计边界不删） | W1 | `scope` |
| q4 AI 特征是否构成编辑问题（语境功能与依据二元判定） | W2 语境判别与冗余表达 | `context` |
| q4 编辑边界与保护（不误伤功能句） | W2 | `boundary` |
| q5/q6 冗余防御性表达检测（过度设防 vs 必要限定区分） | W2 | `defense` |
| q2 LaTeX 源核对（环境配对/括号平衡/数学定界符/宏包冲突/弃用命令） | W3 LaTeX 工程 | `texlint` |
| q2 编译错误诊断（日志解析→首个真实错误定位→修复计划） | W3 | `texdiag` |
| q2 环境与宏包一致性（命令 vs 宏包、顺序、冲突） | W3 | `texenv` |
| q8 中英术语一致性（术语表对照、全文扫描、证据回链） | W4 术语库 | `terms` |
| 横切：交付契约+哈希+状态诚实 / 增益公平 / 模板 / 自检 | 横切 | `audit` / `gain` / `spec` / `selftest` |

## 子命令清单（17 个）

### W1 保真与事实核对
- `claims --manuscript ms.txt --facts facts.json --out report.json`：稿件中的数字/事实声明与事实底稿逐一比对（NUMBER_DRIFT/FACT_UNGROUNDED/CLAIM_UNTRACEABLE）。→ q1
- `citeaudit --manuscript ms.txt --bibliography refs.json --out report.json`：正文引用标记与文献表一一对应（CITE_ORPHAN/CITE_MISSING/BIB_UNUSED）。→ q1
- `fidelity --source src.txt --rewrite rw.txt [--evidence] --out report.json`：改写前后保真比对——数字漂移（NUMBER_DRIFT）、术语替换（TERM_DRIFT）、论断强度漂移（STRENGTH_DRIFT：改写后"证明"原文只说"提示"）、否定翻转（NEGATION_FLIP）、实体丢失（ENTITY_LOST）。→ q3
- `quote --rewrite rw.txt --materials mats/ --out report.json`：修改记录中的引用逐字回查材料原文（GHOST_QUOTE/QUOTE_ALTERED 未声明）。→ q5/q6/q7
- `scope --original orig.txt --edited edit.txt --rules rules.json --out report.json`：忠实/锁定范围核对——授权外文本被改动（SCOPE_VIOLATION）、关键设计边界被删除（BOUNDARY_DELETED）、锁定段哈希不一致（LOCKED_SEGMENT_CHANGED）。→ q7

### W2 语境判别与冗余表达
- `context --manuscript ms.txt --candidates cand.json --out report.json`：AI 特征候选逐条语境判别——该表达在语境中是否有功能（限定范围/披露局限/归属来源）→ FUNCTIONAL（保护）或 REDUNDANT（可编辑）；判别依据非空（JUDGMENT_NO_BASIS）；二元判定与依据一致性。→ q4
- `defense --manuscript ms.txt [--protect protect.json] --out report.json`：冗余防御性表达扫描——同句多重设防（"可能或许大概"）、无指代限定（"在某种意义上"无下文）、重复免责声明；保护项（必要科学限定/阴性结果声明/忠实翻译/授权保留段）不误伤。→ q5/q6
- `boundary --manuscript ms.txt --edits edits.json --out report.json`：编辑边界核对——每条编辑建议是否动到保护类句子（功能句/阴性结果/授权保留 → BOUNDARY_HIT）。→ q4/q7
- `structure --manuscript ms.txt --out report.json`：稿件结构完整性（必备章节缺失 SECTION_MISSING、章节顺序异常 ORDER_ANOMALY、摘要与正文结论一致性入口）。→ q1

### W3 LaTeX 工程
- `texlint --source main.tex [--project dir/] --out report.json`：LaTeX 源静态核对——环境配对（ENV_UNBALANCED）、括号平衡（BRACE_UNBALANCED）、数学定界符（MATH_DELIMITER_MISMATCH）、展示公式编号（EQ_NUMBERING）。→ q2 tex_source
- `texdiag --log compile.log --source main.tex --out report.json`：编译日志诊断——解析错误链定位首个真实错误（FIRST_ERROR）、错误分类（未定义命令/缺宏包/数学模式/溢出）、生成修复计划（fixplan 条目含行号与建议）。→ q2 latex_tool
- `texenv --source main.tex [--project dir/] --out report.json`：宏包一致性——使用的命令未引入对应宏包（PACKAGE_MISSING）、宏包冲突（PACKAGE_CONFLICT）、加载顺序问题（PACKAGE_ORDER）、弃用宏包/命令（DEPRECATED）。→ q2 tex_source
- `terms --manuscript ms.txt --termlib terms.json --out report.json`：中英术语一致性——术语表内同一中文对应多个英文（TERM_INCONSISTENT）、全文未按术语表用字（TERM_VIOLATION）、术语条目缺证据回链（TERM_NO_EVIDENCE）。→ q8

### 横切
- `audit --result result.json`：交付总闸（五要点：事实保真/语境判别/冗余不误伤/LaTeX 可编译/术语一致 + 契约 + 哈希 + 状态诚实）。
- `gain --baseline B --skill S`：同输入同权限五元签名。
- `spec --name kind`：打印 facts/candidates/edits/termlib/result 模板。
- `selftest`：已知值守护。

## 共享内核
| 模块 | 内容 | 来源 |
|-|-|-|
| `envelope` | JSON 信封/退出码/哈希绑定 | 复用 dsh-sci-figure（改 TOOL 名） |
| `stat` | 统计内核 | 复用 dsh-sci-figure |
| `fidelitykit` | claims/citeaudit/fidelity/quote/scope/structure | dec-writing-q1/q3/q5/q6/q7 |
| `stylekit` | context/defense/boundary | dec-writing-q4/q5/q6/q7 |
| `texkit` | texlint/texdiag/texenv/terms | dec-writing-q2/q8 |
| `deliver` | audit/gain/spec/selftest | dsh-acad-review deliver.py 框架改写 |
