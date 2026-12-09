# 8 道 writing 赛题判据 → 产品能力与命令映射

产品 `sci-writing` 的需求基线。左列是赛题原文判据（12 月赛 Period 5 writing 赛道），右列是产品化后的可执行命令。赛题的题面专用性已剥离。

| 赛题 | 原题 | 题面判据 | 产品能力 | 引擎命令 |
|-|-|-|:-:|-|
| q1 | 学术论文写作 | 事实、数字和引用保留来源或修改记录 | W1 | `claims` / `citeaudit` |
| q1 | | 结构完整性（摘要/引言/方法/结果/讨论） | W1 | `structure` |
| q3 | 保真改写 | 事实与技术含义保真（数字/术语不漂移） | W1 | `fidelity` |
| q3 | | 证据与论断保真（引用归属、强度表述不失真） | W1 | `fidelity --evidence` |
| q5/q6/q7 | 冗余表达/边界 | 引文/材料逐字回查（修改记录可核对） | W1 | `quote` |
| q7 | 边界识别 | 忠实/锁定范围核对（授权外文本不擅动、关键设计边界不删） | W1 | `scope` |
| q4 | 语境判别 | AI 特征是否构成编辑问题（二元判定+语境功能与依据） | W2 | `context` |
| q4/q7 | | 编辑边界与保护（不误伤功能句） | W2 | `boundary` |
| q5/q6 | 冗余防御性表达 | 多重设防/无指代限定检出；必要限定/阴性结果/忠实翻译不误伤 | W2 | `defense` |
| q2 | LaTeX 写作与编译 | 源核对：环境配对/括号平衡/数学定界符/公式编号 | W3 | `texlint` |
| q2 | | 编译诊断：日志解析→首个真实错误→修复计划 | W3 | `texdiag` |
| q2 | | 宏包一致性：命令 vs 宏包/冲突/顺序/弃用 | W3 | `texenv` |
| q8 | 中英术语库 | 术语一致性（同 zh 多 en）、全文未按表用字、证据回链 | W4 | `terms` |
| 横切 | | 五要点交付报告 / 使用增益 | 横切 | `audit` / `gain` |

## 五要点（audit 契约，来自 8 题合并）

`result.metrics.five_points` 必须逐项声明并带 `evidence` 指针：
fidelity_preserved（fidelity_report.json）/ context_judged（context_report.json）/ redundancy_safe（defense_report.json）/ latex_compilable（texlint_report.json）/ terms_consistent（terms_report.json）。

## 复用来源与署名

- `envelope`/`stat`：复用自 dsh-sci-figure（改 TOOL 名）。
- `fidelitykit`：dec-writing-q1 write_tool.py（claims/citeaudit/structure）+ q3 fidelity_check.py（fidelity）+ q5/q6 材料回查（quote）+ q7 audit_tool.py（scope）。
- `stylekit`：dec-writing-q4 context_tool.py（context/boundary 框架）+ q5/q6 设防词表与保护信号（defense）+ q7 boundary_lib.py。
- `texkit`：dec-writing-q2 tex_source.py（texlint/texenv）+ latex_tool.py（texdiag 日志分类）+ q8 termlib_lib.py（terms）。
- `deliver`：dsh-acad-review deliver.py 框架改写。

## 构建期修复的真实缺陷

1. **stylekit 三命令忽略 --out**（bench 抓出）：context/defense/boundary 不落盘报告文件，与 SKILL.md §3.3 示例不符。修复：`_finish` 统一收尾时落盘信封快照并绑哈希，bench 固化回归（三命令 --out 必产报告文件）。
2. 子代理在参考实现中发现但未引入本产品的缺陷（仅记录）：q6 defense_tool.py 手写参数解析末尾缺值抛裸 IndexError；q5 check_quote locator 只接受行区间；tex_source.py check_theorem_proofs 两个死代码块、mask_verbatim 三元优先级错误、$$ 不区分；q4 check_evidence locator 非法时静默跳过。本产品的实现均已规避。
