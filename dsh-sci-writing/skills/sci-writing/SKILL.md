---
name: sci-writing
description: 可自我核对的学术写作工作台。当需要核对稿件的事实与数字保真（改写前后不漂移）、AI 特征语境判别（功能句 vs 可编辑冗余）、冗余防御性表达检测（不误伤必要限定）、LaTeX 源与编译诊断、中英术语一致性时使用。纯标准库引擎 writekit 对全流程做可复跑的机器判定（每条判定落到原文行号、引文逐字回查、保护项不擅动），脚本无法处理时给出人工接管路径，绝不编造事实、引文或改写依据。
---

# sci-writing —— 可自我核对的学术写作工作台

## 0. 什么时候用、什么时候不用

**用**：论文改写/润色后核对事实保真、AI 生成痕迹的语境判别、讨论部分冗余表达清理、LaTeX 投稿前排错、中英术语统一。

**不用**：代写论文（本工作台只核对不生成）、查重、语言风格润色本身（交给 AI 做，本工具负责"改完核对没改坏"）。

**核心立场**：写作工具的可信度不看改得多流畅，而看——**事实和数字有没有被改丢、功能句有没有被误删、改动是否都在授权范围内、每条判定能不能指到原文行号**。一切 `measured` 来自对真实文件的重算，没有实测写 `unchecked`，**绝不编造**。

## 1. 能力地图（W1–W4 + 交付总闸）

| 能力 | 你要回答的问题 | 用哪条命令 |
|-|-|-|
| W1 保真与事实 | 改写后数字/否定/强度/引用漂移了吗？事实有来源吗？锁定段被擅动了吗？ | `writekit.py fidelity` / `claims` / `citeaudit` / `quote` / `scope` / `structure` |
| W2 语境判别与冗余 | 这句"AI 腔"在语境里有功能吗？多重设防在哪？必要限定被保护吗？ | `context` / `defense` / `boundary` |
| W3 LaTeX 工程 | 源文件环境配对吗？编译失败的首个真实错误在哪？宏包引全了吗？ | `texlint` / `texdiag` / `texenv` |
| W4 术语库 | 中英术语全文统一吗？术语条目有证据吗？ | `terms` |
| 交付总闸 | 五要点齐了吗？哈希真实吗？增益公平吗？ | `audit` / `gain` |

退出码：`0`=通过 / `1`=命中违例（见 `violations[]`）/ `2`=用法或环境错误。**stdout 恒为单个 JSON 信封**，绝不会是 traceback。

## 2. 工作流（AI 优先、脚本辅助）

1. **锁定材料**（你）：稿件/原文/改写文存成文本，事实底稿/术语表/规则存成 JSON（`spec --name` 打印模板）。
2. **AI 先做改写/判别**（你）：改写、语境判别、编辑建议由 AI 生成——这是 AI 的主场。
3. **引擎核对**（可复跑）：按 §3 序列跑引擎，核对 AI 产出的保真性与边界合规。
4. **读报告做判断**（你）：`violations` 是证据，`unchecked` 是诚实空白，`next_actions` 是接管指引。
5. **失败接管**（你）：退出 2 或大面积 `unchecked` 时按 `next_actions` 人工完成，在交付 `limits[]` 诚实记录。

## 3. 四类任务的命令序列

### 3.1 改写保真核对（fidelity → quote → scope）
```bash
python3 writekit.py selftest
python3 writekit.py fidelity --source src.txt --rewrite rw.txt --evidence --out fidelity_report.json
python3 writekit.py quote --rewrite rw.txt --materials mats/ --out quote_report.json
python3 writekit.py scope --original src.txt --edited rw.txt --rules rules.json --out scope_report.json
```

### 3.2 事实与结构核对（claims → citeaudit → structure）
```bash
python3 writekit.py claims --manuscript ms.txt --facts facts.json --out claims_report.json
python3 writekit.py citeaudit --manuscript ms.txt --bibliography refs.json --out cite_report.json
python3 writekit.py structure --manuscript ms.txt --out structure_report.json
```

### 3.3 语境判别与冗余清理（context → defense → boundary）
```bash
python3 writekit.py context --manuscript ms.txt --candidates cand.json --out context_report.json
python3 writekit.py defense --manuscript ms.txt --protect protect.json --out defense_report.json
python3 writekit.py boundary --manuscript ms.txt --edits edits.json --out boundary_report.json
```

### 3.4 LaTeX 与术语（texlint → texdiag → texenv → terms）
```bash
python3 writekit.py texlint --source main.tex --project . --out texlint_report.json
python3 writekit.py texdiag --log compile.log --source main.tex --out texdiag_report.json
python3 writekit.py texenv --source main.tex --out texenv_report.json
python3 writekit.py terms --manuscript ms.txt --termlib terms.json --out terms_report.json
```

### 3.5 交付前最后一道闸
```bash
python3 writekit.py audit --result result.json
python3 writekit.py gain --baseline baseline.json --skill result.json
```

## 4. 判据 → 机检映射（简表）

| 写作要求 | 拦截码 | 命令 |
|-|-|-|
| 改写后数字改变/丢失/新增 | `NUMBER_DRIFT` | fidelity |
| 否定表述丢失（"未观察到"→"观察到"） | `NEGATION_FLIP` | fidelity |
| 强度升级（"提示"→"证明"） | `STRENGTH_DRIFT` | fidelity |
| 引用归属被改（[3]→[5]） | `CITE_REASSIGN` | fidelity --evidence |
| 数字论断无来源 | `CLAIM_UNTRACEABLE` | claims |
| 正文引用无文献条目/文献重复 | `CITE_ORPHAN` / `BIB_DUPLICATE` | citeaudit |
| 伪引文/引用改动未声明 | `GHOST_QUOTE` / `QUOTE_ALTERED` | quote |
| 锁定段被擅动/授权范围外改动 | `LOCKED_SEGMENT_CHANGED` / `SCOPE_VIOLATION` | scope |
| 功能句被误判为冗余（误伤保护） | `FUNCTIONAL_MISJUDGED` | context |
| 判别缺依据/候选句不存在 | `JUDGMENT_NO_BASIS` / `CANDIDATE_NOT_IN_SOURCE` | context |
| 同句多重设防/无指代限定 | `MULTI_HEDGE` / `VAGUE_HEDGE` | defense |
| 编辑建议动到功能句（误伤保护） | `BOUNDARY_HIT` | boundary |
| 环境不配对/括号不平衡/数学定界符 | `ENV_UNBALANCED` / `BRACE_UNBALANCED` / `MATH_DELIMITER_MISMATCH` | texlint |
| 宏包缺失/冲突/顺序 | `PACKAGE_MISSING` / `PACKAGE_CONFLICT` / `PACKAGE_ORDER` | texenv |
| 同一中文多个英文译法/全文未按术语表 | `TERM_INCONSISTENT` / `TERM_VIOLATION` | terms |
| 五要点缺 evidence / 哈希造假 / 状态不诚实 | `FIVE_POINT_NO_EVIDENCE` / `ARTIFACT_HASH_MISMATCH` / `STATUS_DISHONEST` | audit |

**保护项（不误伤）**：必要科学限定、阴性结果声明、忠实翻译、授权保留文本——defense/context/boundary 均内置豁免，命中保护信号宁可 `unchecked` 也不拦。

## 5. 异常处置（脚本失败 ≠ 任务失败）

| 识别信号 | 原因 | 你的动作 | 交付状态 |
|-|-|-|
| 退出码 2 + `INPUT_NOT_FOUND`/`JSON_INVALID` | 材料缺失或格式错 | 补齐材料或修正后重跑 | fail |
| `unchecked` 大面积出现 | 词表覆盖不足/格式特殊 | 按 `next_actions` 人工核对，在 limits 记录 | partial |
| 语境/冗余类命中 | 启发式候选 | 人工研读该句判定，不当自动结论 | partial |
| `SCOPE_VIOLATION` | 越权改动 | 回退改动或扩大授权记录 | fail |
| `TOOL_INTERNAL_ERROR`（应罕见） | 引擎缺陷 | 人工完成该步并在 limits 记录 | partial |

原则：**部分诚实交付 > 编造通过**。

## 6. 输入边界

- 文本：纯文本（txt/md/tex，UTF-8）。docx 先转文本；PDF 先抽取。
- texdiag 只解析你提供的编译日志，不调用 LaTeX 编译器。
- 术语表/事实底稿/规则：JSON（`spec --name facts|candidates|edits|termlib|result`）。
- 不处理：图片/PDF 内嵌文字、非中英文稿件（词表覆盖有限走 unchecked）。
- 严禁：编造事实底稿、引文、术语证据；把启发式命中当最终结论。

## 7. 引擎自检与目录

```bash
python3 writekit.py selftest    # 4 项冒烟：stat 内核 + 三模块集成已知值
python3 writekit.py --list      # 全部 17 个命令
python3 writekit.py spec --name facts|candidates|edits|termlib|result
```

- `scripts/writekit.py`：CLI 入口。
- `scripts/lib/`：`envelope`/`stat`（复用）+ `fidelitykit`/`stylekit`/`texkit`/`deliver`。
- `templates/*.json`：五套规格模板。
- `examples/`：脱敏样例与最小跑通步骤。
- `bench/bench_run.py`：正向零误杀 + 变异必命中回归。
