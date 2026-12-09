---
name: paper-reader
description: 可自我核对的文献精读工作台。当需要核对文献解析结果（章节层级/公式编号/图表提取）、译文保真（数字/单位/否定/限定保留）、多文档比较（共同字段/可比性/冲突归因）、论文复现（清单/容差/分级）或知识单元构建（断言拆解/图谱证据/查询核对）时使用。纯标准库引擎 readkit 对全流程做可复跑的机器判定（每条判定回链原文行号、证据逐字回查），脚本无法处理时给出人工接管路径，绝不编造解析结果、证据或来源。
---

# paper-reader —— 可自我核对的文献精读工作台

## 0. 什么时候用、什么时候不用

**用**：PDF 解析后核对结构保真、文献翻译后核对译文保真、多篇论文做比较表、复现一篇论文、从文献构建断言库或知识图谱。

**不用**：直接解析 PDF 二进制（先把解析结果落成 JSON，本工具负责核对）、全文生成式摘要（AI 做摘要，本工具核对摘要里的断言有没有证据）。

**核心立场**：精读工具的可信度不看抽取了多少，而看——**每条抽取能不能回到原文、译文有没有丢数字丢否定、比较表按不按同一口径、断言和图谱边有没有证据**。一切 `measured` 来自对真实文件的重算，没有实测写 `unchecked`，**绝不编造**。

## 1. 能力地图（P1–P3 + 交付总闸）

| 能力 | 你要回答的问题 | 用哪条命令 |
|-|-|-|
| P1 解析与结构 | 章节层级完整吗？段落回链原文吗？公式编号连续吗？变量有定义吗？代入算得对吗？ | `readkit.py parse` / `formula` / `chart` |
| P2 翻译与多文档 | 译文丢数字/否定/限定了 吗？术语全篇一致吗？比较表字段带来源吗？哪些论文可比？结论冲突归因了吗？ | `translate` / `glossary` / `compare` / `align` / `conflict` |
| P3 复现与知识单元 | 复现清单带来源吗？结果比较带容差吗？分级与证据一致吗？断言单一吗？图谱边有证据吗？ | `repro` / `reprodiff` / `nanopub` / `kgcheck` / `kgquery` |
| 交付总闸 | 五要点齐了吗？哈希真实吗？ | `audit` / `gain` |

退出码：`0`=通过 / `1`=命中违例 / `2`=用法或环境错误。**stdout 恒为单个 JSON 信封**。

## 2. 工作流（AI 抽取、引擎核对）

1. **AI 先做**（你）：解析/翻译/抽取断言/建图谱——这是 AI 的主场，产出落成 JSON（`spec --name` 打印模板）。
2. **引擎核对**（可复跑）：按 §3 序列跑引擎，核对保真性、一致性与证据链。
3. **读报告做判断**（你）：`violations` 是证据，`unchecked` 是诚实空白，`next_actions` 是接管指引。
4. **失败接管**（你）：退出 2 或大面积 `unchecked` 时人工完成，在交付 `limits[]` 诚实记录。

## 3. 三类任务的命令序列

### 3.1 解析与公式核对
```bash
python3 readkit.py selftest
python3 readkit.py parse --extract extract.json --source src.txt --out parse_report.json
python3 readkit.py formula --formulas formulas.json --source src.txt --numeric --out formula_report.json
python3 readkit.py chart --chart chart.json --source src.txt --out chart_report.json
```

### 3.2 翻译与多文档比较
```bash
python3 readkit.py translate --source en.txt --translation zh.txt --out translate_report.json
python3 readkit.py glossary --translation zh.txt --glossary glossary.json --out glossary_report.json
python3 readkit.py compare --fields fields.json --papers papers/ --out compare_report.json
python3 readkit.py align --matrix matrix.json --out align_report.json
python3 readkit.py conflict --claims claims.json --papers papers/ --out conflict_report.json
```

### 3.3 复现与知识单元
```bash
python3 readkit.py repro --checklist checklist.json --paper src.txt --out repro_report.json
python3 readkit.py reprodiff --report repro_report_input.json --out reprodiff_report.json
python3 readkit.py nanopub --assertions assertions.json --source src.txt --out nanopub_report.json
python3 readkit.py kgcheck --graph graph.json --papers papers/ --out kg_report.json
python3 readkit.py kgquery --graph graph.json --query query.json --out kgquery_report.json
```

### 3.4 交付前最后一道闸
```bash
python3 readkit.py audit --result result.json
python3 readkit.py gain --baseline baseline.json --skill result.json
```

## 4. 判据 → 机检映射（简表）

| 精读要求 | 拦截码 | 命令 |
|-|-|-|
| 章节跳级/必备章节缺失 | `LEVEL_BROKEN` / `SECTION_MISSING` | parse |
| 段落回链行号越界或文本不符 | `SOURCE_LINE_MISMATCH` | parse |
| 公式缺号/重号 | `EQ_NUMBER_GAP` / `EQ_NUMBER_DUP` | formula |
| 变量无定义/定义回查失败 | `VAR_UNDEFINED` / `VAR_DEFINITION_NOT_IN_SOURCE` | formula |
| 代入计算不符/数量级错 | `NUMERIC_MISMATCH` / `MAGNITUDE_ERROR` | formula --numeric |
| 数据点超声明范围 | `POINT_OUT_OF_RANGE` | chart |
| 译文丢数字/单位/编号/否定/限定 | `NUMBER_LOST` / `UNIT_ALTERED` / `REF_LOST` / `NEGATION_LOST` / `QUALIFIER_LOST` | translate |
| 一源多译/全文未按表 | `TERM_INCONSISTENT` / `TERM_VIOLATION` | glossary |
| 字段缺来源/来源回查失败 | `FIELD_NO_PROVENANCE` / `PROVENANCE_NOT_IN_SOURCE` | compare |
| 可比性判定矛盾/缺判定 | `VERDICT_INCONSISTENT` / `PAIR_UNJUDGED` | align |
| 结论冲突无归因 | `CONFLICT_NO_ATTRIBUTION` | conflict |
| 复现项无来源/参数依据回查失败 | `ITEM_NO_SOURCE` / `PARAM_BASIS_NOT_IN_SOURCE` | repro |
| 容差缺失/within 算错/分级与证据不一致 | `TOLERANCE_MISSING` / `WITHIN_MISMATCH` / `GRADE_INCONSISTENT` | reprodiff |
| 复合断言/条件丢失/证据伪造 | `COMPOUND_ASSERTION` / `CONDITION_DROPPED` / `EVIDENCE_NOT_IN_SOURCE` | nanopub |
| 图谱边无证据/证据回查失败/重复节点 | `EDGE_NO_EVIDENCE` / `EVIDENCE_LOCATOR_INVALID` / `DUPLICATE_NODE` | kgcheck |
| 查询结果出图谱/结果无证据 | `RESULT_NOT_IN_GRAPH` / `RESULT_NO_EVIDENCE` | kgquery |
| 五要点缺 evidence / 哈希造假 | `FIVE_POINT_NO_EVIDENCE` / `ARTIFACT_HASH_MISMATCH` | audit |

## 5. 异常处置（脚本失败 ≠ 任务失败）

| 识别信号 | 原因 | 你的动作 | 交付状态 |
|-|-|-|
| 退出码 2 + `INPUT_NOT_FOUND`/`JSON_INVALID` | 材料缺失或格式错 | 补齐后重跑 | fail |
| `unchecked` 大面积出现 | 句对齐失败/论文原文缺失 | 按 `next_actions` 人工核对，在 limits 记录 | partial |
| 启发式命中（COLUMN_MIX/COMPOUND_ASSERTION/DUPLICATE_NODE） | 候选判定 | 人工研判定夺 | partial |
| `EVIDENCE_NOT_IN_SOURCE` | 证据伪造或行号错 | 回原文定位真实行号或更换证据 | fail |

原则：**部分诚实交付 > 编造通过**。

## 6. 输入边界

- 文本：纯文本（txt/md，UTF-8）；解析结果/断言/图谱：JSON（`spec --name` 打印模板）。
- 公式数值核验：formulas.json 需提供 `numeric_check.expression`（Python 表达式，受限命名空间求值）。
- 不处理：PDF/图片二进制（先用 AI 或工具落成文本/JSON）、扫描版 OCR 本身。
- 范围说明：文献数据清洗与标准化（reading-q7）由同族 dsh-data-analysis 覆盖，本产品不重复。
- 严禁：编造证据引文、来源行号、图谱边。

## 7. 引擎自检与目录

```bash
python3 readkit.py selftest    # 4 项冒烟：stat 内核 + 三模块集成已知值
python3 readkit.py --list      # 全部 17 个命令
python3 readkit.py spec --name extract|formulas|fields|assertions|graph|result
```

- `scripts/readkit.py`：CLI 入口。
- `scripts/lib/`：`envelope`/`stat`（复用）+ `parsekit`/`comparekit`/`evidkit`/`deliver`。
- `templates/*.json`：六套规格模板。
- `examples/`：脱敏样例与最小跑通步骤。
- `bench/bench_run.py`：正向零误杀 + 变异必命中回归。
