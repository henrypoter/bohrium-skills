---
name: lit-research
description: 可自我核对的深度研究与文献综述工作台。当需要把研究问题拆成可独立检索的子问题并规划检索、对文献做两轮筛选与质量评价、把每条结论回链到具体文献段落、分析研究趋势与主题演化、评估选题创新性与可行性时使用。纯标准库引擎 litkit 对研究全流程做可复跑的机器判定（问题结构化、证据链、综述流程、趋势分析、选题评估、可复跑），每条引文逐字回原文、每个计数真算、每个判断留证据；脚本无法处理时给出人工接管路径，绝不编造引文或计数。
---

# lit-research —— 可自我核对的深度研究与文献综述工作台

## 0. 什么时候用、什么时候不用

**用**：深度研究（问题拆解→检索规划→证据综合）、系统性文献综述（检索式→纳排→两轮筛选→质量评价→综合）、趋势分析（年度分布→主题演化→代表作→空白）、选题评估（问题定义→工作比较→创新识别→可行性）。

**不用**：只需一次性快查几个事实（直接问答即可）、需要访问付费数据库全文（引擎离线，只核对你提供的材料）、需要生成新材料学/医学结论。

**核心立场**：研究结论的可信度不看你写了多少字、引了多少篇，而看三件事——**每条结论能否回链到具体文献段落、每个计数能否被重算、整条路径能否按记录复跑**。本工作台一切 `measured` 都来自对真实文件的重算，没有实测写 `unchecked`，**绝不编造引文、计数或外部验证**。

## 1. 能力地图（R1–R6 + 交付总闸）

| 能力 | 你要回答的问题 | 用哪条命令 |
|-|-|-|
| R1 问题结构化与检索规划 | 问题是否拆成可独立检索的子问题+依赖 DAG？检索式是否可执行？ | `litkit.py decompose` / `plan` |
| R2 证据链 | 每条结论是否逐字回链到文献段落？冲突是否双向披露？ | `quote` / `matrix` |
| R3 综述流程 | 纳入/排除是否逐条有理由？质量评价是否有依据？ | `screen` / `kappa` / `quality` |
| R4 趋势分析 | 趋势是否由可核对年度分布支撑？空白是否有排除证据？ | `trend` |
| R5 可复跑 | 整条工具调用路径能否按记录复跑？ | `replay` |
| R6 选题评估 | 问题是否可检验？创新是否被已有工作覆盖？前提是否有来源？ | `assess question|compare|novelty|feasibility` |
| 交付总闸 | 六要点是否齐全带证据？增益是否公平可比？ | `audit` / `gain` |

退出码：`0`=通过 / `1`=命中违例（见 `violations[]`）/ `2`=用法或环境错误（见 `metrics.error`）。**stdout 恒为单个 JSON 信封**，绝不会是 traceback。

## 2. 工作流（AI 优先、脚本辅助）

1. **锁定材料**（你）：把来源文献整理成文本文件（txt/md）与题录 JSONL。引擎离线，只核对你提供的材料。
2. **先跑引擎**（可复跑）：按 §3 序列逐条跑，`litkit.py selftest` 先确认引擎健康。
3. **读报告做判断**（你）：`violations` 是证据，`unchecked` 是诚实空白，`next_actions` 是接管指引。**不要**把 `unchecked` 当通过。
4. **失败接管**（你）：命令退出 2 或大面积 `unchecked` 时，按 `next_actions` 人工完成（你直接读原文、逐条核对），在交付 `limits[]` 诚实记录。部分诚实交付 > 编造通过。

## 3. 四类任务的命令序列

### 3.1 深度研究（decompose → plan → quote → matrix → replay）
```bash
python3 litkit.py selftest
python3 litkit.py decompose --question question.txt --out plan.json
python3 litkit.py plan --plan plan.json --out search_plan.json
# 你按 search_plan 执行检索，把来源存成文本，把证据写成 evidence.json
python3 litkit.py quote --source sources/ --claims claims.json
python3 litkit.py matrix --plan plan.json --evidence evidence.json --out matrix.md
python3 litkit.py replay --trace tool_trace.jsonl --out replay_report.json
```
核对：`decompose` 的 coverage 六要素全 true；`matrix` 的每个 claim 有 direct 证据、冲突双侧列出、空白挂检索缺口。

### 3.2 系统性文献综述（screen → kappa → quality → matrix）
```bash
python3 litkit.py screen --corpus corpus.jsonl --criteria criteria.json --out screen_log.json
python3 litkit.py kappa --a screener_A.jsonl --b screener_B.jsonl
python3 litkit.py quality --included included.jsonl --scale scale.json --out quality.json
```
核对：`screen` 的 PRISMA 计数闭合、每条排除引用存在的条款；`kappa` 分歧清单完整（κ<0.6 须裁决）；`quality` 的每条引文逐字存在于全文。

### 3.3 趋势分析（trend）
```bash
python3 litkit.py trend --corpus corpus.jsonl --out trend.json
python3 litkit.py trend --corpus corpus.jsonl --themes --canon --gaps --out trend_full.json
```
核对：每个拐点带前后年份证据；空白必须带 `search_log` 排除证据，否则 `GAP_WITHOUT_EVIDENCE`（检索遗漏而非真空白）。

### 3.4 选题评估（assess）
```bash
python3 litkit.py assess question --input idea.json --out question.json
python3 litkit.py assess compare --input compare_input.json --out compare.json
python3 litkit.py assess novelty --input novelty_input.json --out novelty.json
python3 litkit.py assess feasibility --input feasibility_input.json --out feasibility.json
```
核对：`question` 有可证伪条件；`compare` 相近工作 quote 逐字、无法比较的写明原因；`novelty` 被覆盖的创新已标记；`feasibility` 每条 verified 前提带来源、assumption 显式标记、risk 有缓解。

### 3.5 交付前最后一道闸
```bash
python3 litkit.py audit --result result.json
python3 litkit.py gain --baseline baseline.json --skill result.json
```
`audit` 核对六要点 evidence + 产物哈希 + 状态诚实；`gain` 在输入/权限不一致时拒算。

## 4. 判据 → 机检映射（简表）

| 研究要求 | 拦截码 | 命令 |
|-|-|-|
| 引文找不到/指向不存在文件 | `GHOST_QUOTE` / `GHOST_SOURCE` | quote |
| 结论无直接证据 / 子问题无证据覆盖 | `EVIDENCE_INSUFFICIENT` / `SUBQUESTION_UNCOVERED` | matrix |
| 冲突结论只披露一边 | `CONFLICT_UNDISCLOSED` | matrix |
| 检索路径无法复跑（引用未来步/缺步） | `FUTURE_REFERENCE` / `TRACE_STEP_MISSING` | replay |
| 题录重复未去重 | `DUPLICATE_RECORD` | screen |
| PRISMA 计数不闭合 / 理由引用不存在条款 | `PRISMA_COUNT_MISMATCH` / `REASON_INVALID` | screen |
| 两人判定 id 不一致 | `SCREENER_ID_MISMATCH` | kappa |
| 质量引文不在全文 / 越级 grade | `QUALITY_QUOTE_NOT_FOUND` / `QUALITY_GRADE_INVALID` | quality |
| 空白无排除证据（检索遗漏冒充空白） | `GAP_WITHOUT_EVIDENCE` | trend |
| 创新已被覆盖未标记 | `COVERED_BY_PRIOR` / `COVERED_CLAIM_UNFLAGGED` | assess novelty |
| 前提声称已验证但无来源 | `PREMISE_WITHOUT_SOURCE` | assess feasibility |
| 六要点缺 evidence / 产物哈希造假 / 状态不诚实 | `SIX_POINT_NO_EVIDENCE` / `ARTIFACT_HASH_MISMATCH` / `STATUS_DISHONEST` | audit |
| 增益跨输入/异权限 | `GAIN_UNFAIR_COMPARISON` | gain |

## 5. 异常处置（脚本失败 ≠ 任务失败）

| 识别信号 | 原因 | 你的动作 | 交付状态 |
|-|-|-|-|
| 退出码 2 + `INPUT_NOT_FOUND`/`JSON_INVALID` | 材料缺失或格式错 | 补齐材料或修正 JSON 后重跑 | fail |
| `SLOT_UNCOVERED` | 问题缺某要素 | 改述研究问题或人工补该要素子问题，写 limits | partial |
| `UNCHECKED` 大面积出现 | 引擎对你材料的字段不认识 | 按 `next_actions` 人工核对，在 limits 记录 | partial |
| `GHOST_QUOTE` 批量出现 | 引文与来源不符 | 回原文逐字复制，绝不手改来源去迎合引文 | fail |
| `GAP_WITHOUT_EVIDENCE` | 空白可能是检索遗漏 | 补检索并在 corpus `search_log` 记录 returned=0 的证据 | partial |
| `TOOL_INTERNAL_ERROR`（应罕见） | 引擎缺陷 | 人工完成该步并在 limits 记录，把输入样例发回以便修复 | partial |

原则：**部分诚实交付 > 编造通过**。`limits[]` 写清「哪一步脚本做不了、你用什么替代」。

## 6. 输入边界

- 来源：纯文本（txt/md，UTF-8），引擎逐行匹配引文；目录或单文件均可作 `--source`。
- 题录：JSONL，每行 {id,title,authors,year,doi,abstract,journal,type,language,fulltext_path,screeners}。
- 语料（trend）：JSONL，每行 {id,title,year,venue_type(online|published|preprint),themes[],citations,term_aliases?,search_log?}。
- 不处理：付费库全文抓取（引擎离线）、PDF/图片解析（你先转文本）、非中英文材料（词表覆盖有限，未识别走 unchecked）。
- 严禁：编造引文、把检索遗漏写成研究空白、把未核实前提写成 verified。

## 7. 引擎自检与目录

```bash
python3 litkit.py selftest    # 7 项冒烟：stat 内核 + 五模块集成已知值
python3 litkit.py --list      # 全部命令
python3 litkit.py spec --name plan|criteria|scale|corpus_record|result
```

- `scripts/litkit.py`：CLI 入口。
- `scripts/lib/`：`envelope`/`stat`（复用自 dsh-sci-figure）+ `query`/`evidence`/`review`/`trend`/`assess`/`deliver`。
- `templates/*.json`：五套规格模板（`spec --name` 打印，或 `--out` 写出）。
- `examples/`：可分享脱敏样例与最小跑通步骤。
- `bench/bench_run.py`：正向零误杀 + 变异必命中回归。
