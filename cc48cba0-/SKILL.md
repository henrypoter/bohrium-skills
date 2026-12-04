---
name: evidence-citation-workbench
description: 证据可追溯的科研引用工作台。用于写综述/报告时从论文、史料、访谈稿等原文中选取数值，把『数值+单位+逐字引文+句/字段级定位+来源SHA-256』存入比较表，机检回原文逐字核对（引文在记录行、数值在引文内、单位在上下文、原文未变），同单位条目真实Decimal计算，草稿[@id:值]标记对账并返回原处核对，同输入同权限的基础Agent vs 本Skill增益对照。纯标准库，locate/extract/verify/calc/draft/schema/gain/run八个子命令，覆盖搜读文献、整理史料或访谈、实验分析、科研写作四个方向。
---

# 证据可追溯科研引用工作台（v1.0.0）

**选题落点（题面示例困难的具体化）：写综述时已能用 Agent 比较几篇论文，但每次引用数值都要重新翻原文；凭上下文转写会漏证据、引错数。本 Skill 把『从原文选数值 → 连带单位和出处存比较表 → 写作时返回原处核对』做成可反复使用的 DSH 插件。**

**判对总闸：比较表每条目必须 ①逐字引文回原文可验 ②定位到行/句或表格字段 ③数值出现在引文内（不编造）④单位在上下文（含表头）内 ⑤来源 SHA-256 未漂移；派生量只由 `calc` 用 Decimal 真算；交付前 `run` 闭环跑通且 `schema` 自检通过。** 不适用：数值之外的全文翻译/润色、统计推断建模、无原文可对照的凭记忆写作、文献数据库检索本身。

## 1. 输入、输出与立即降级

输入：原文语料目录（论文/史料/访谈稿的 UTF-8 文本或 Markdown，可含管道表格）+ `claims.json` 抽取规格（模板见 `templates/claims.template.json`）。语料文件保持只读，**绝不修改原文**；脱敏责任在语料准备方，示例语料为全合成脱敏数据。

输出（`--out` 目录）：`compare_table.json`（机检比较表）、`result.json`（含 verification/calculations/gain/closed_loop/schema_self_check）。开始即写带 `status` 的诚实结果；`ok`=全部机检通过，`issues`=完成但有明示问题，`failed`=无法交付主结果。

工具为 Python 3 标准库单文件 `scripts/cite_tool.py`（v1.0.0），从 Skill 根目录调用；DSH 安装后可用绝对路径。全部子命令 stdout 输出 JSON，通过=退出码 0，机检失败=退出码 1 且附 `action` 处置建议。

## 2. 可复跑流程

### 2.1 先定位（搜读文献方向）：逐字引文 → 行号 + 小节 + 表格字段

```bash
python3 scripts/cite_tool.py locate corpus/paper_a.txt \
  --quote "| Ours-1B | 1000 | 78.9 |" --value 78.9
```

返回每次出现的行号、所属小节标题、管道表格列头（字段，如 `Accuracy (%)`）。**写 claims 前必须先用 locate 确认逐字引文真实存在**；引文找不到时退出码 1，禁止凭记忆改写原文凑数。换一份适用材料时同样先 locate 重定位，不沿用旧行号。

### 2.2 抽取入表（整理史料或访谈方向）：数值+单位+出处一同入比较表

```bash
python3 scripts/cite_tool.py extract claims.json --corpus corpus --out compare_table.json
```

每条 claim 机检四道闸，任一不过则**整条不落盘**：`QUOTE_NOT_FOUND`（逐字引文出现 0 次）、`VALUE_NOT_IN_QUOTE`（数值不在引文内，按疑似编造处理）、`UNIT_NOT_IN_CONTEXT`（单位不在引文所在段落/表格块含表头内）、`ENTRY_SOURCE_MISSING`。通过后条目带 `locator{file,line,section,field}` 与 `source_sha256`，语料快照 `corpus_snapshot` 由被引用文件的 路径+哈希 决定。访谈稿/史料等非表格材料同样适用（逐字引文+行号+小节即可，无字段时 `field=null`）。

### 2.3 回原文核对（结果可靠闸）：verify 逐条重验

```bash
python3 scripts/cite_tool.py verify compare_table.json
```

对每条目重新读原文：逐字引文必须在记录行（行号漂移报 `QUOTE_NOT_AT_LOCATOR`）、数值在引文内、单位在上下文、来源 SHA-256 一致（原文被改报 `SOURCE_CHANGED`）、被引用文件集合未变（`SOURCE_SET_CHANGED`）。**全部通过才允许进入写作与交付**；任何失败先回原文修正比较表，不得手改结果迎检。

### 2.4 派生量真算（实验分析方向）：calc 不编造

```bash
python3 scripts/cite_tool.py calc compare_table.json --metric accuracy --op mean
```

仅对同 `metric` 条目做 count/sum/mean/min/max/range；单位不一致报 `UNIT_MIXED` 并列出单位与条目（先做显式换算，不猜比例），非数值报 `VALUE_NOT_NUMERIC`（拒绝静默置零）。输出含 Decimal 精确值、公式串与参与条目，可独立复算。

### 2.5 写作闭环（科研写作方向）：draft 对账并返回原处

```bash
python3 scripts/cite_tool.py draft draft.md compare_table.json
```

草稿中以 `[@c1: 78.9]` 引用条目数值：机检引用值与比较表 Decimal 相等（不等报 `DRAFT_VALUE_MISMATCH`）、带单位条目正文该行有单位（`DRAFT_UNIT_MISSING`）、条目存在（`DRAFT_ENTRY_UNKNOWN`）。输出 `backcheck` 逐条给出 文件:行+小节+字段+逐字引文——**写作时直接返回原处核对**，即题面示例要求的闭环动作。

### 2.6 交付机检与增益对照

```bash
# 1) 闭环跑通：extract -> verify -> calc -> result.json（自含 schema 自检）
python3 scripts/cite_tool.py run claims.json --corpus corpus --out out \
  --case-id demo-review --calc accuracy:mean
# 2) result.json 契约机检：必填块、比较表哈希一致、快照一致、条目出处字段齐全
python3 scripts/cite_tool.py schema out/result.json
# 3) 使用增益对照：同 case_id + 同语料快照（同输入同权限）才允许比较
python3 scripts/cite_tool.py gain baseline_result.json out/result.json
```

`run` 退出码 0 ⇔ verify 全过 + calc 无错 + schema 自检过，否则写 `issues/failed` 诚实状态。`gain` 输出双方 `gain.metrics` 数值字段差值（verified_citation_rate、fabricated_citations、manual_minutes 等）与 `net_minutes_saved_after_setup`（=基线人工分钟−本Skill人工分钟−本Skill准备分钟，**计入准备和复核成本**；任一侧未实测为 null，禁止自报），并给出可并入 result.json 的 `result_gain_block.measured_by` 复算命令。

## 3. 异常处置表

| 题面点名/派生失败情形 | 识别信号 | 具体动作 | 交付状态 |
|-|-|-|-|
| 漏掉证据（题面） | `extract/verify: QUOTE_NOT_FOUND`，引文出现 0 次 | 用 `locate` 重新定位真实原文；找不到则该条进 `unchecked`，不凭记忆补写 | `issues`；条目ID+文件 |
| 引入错误：编造/转写数值（题面） | `VALUE_NOT_IN_QUOTE`，`draft: DRAFT_VALUE_MISMATCH` | 回原文照抄数值；比较表与正文以原文为准双改 | `issues`；claimed vs expected |
| 引入错误：单位错漏 | `UNIT_NOT_IN_CONTEXT`，`DRAFT_UNIT_MISSING`，`calc: UNIT_MIXED` | 确认单位出处（含表头）后再入表；正文补单位；换算须显式，不猜比例 | `unchecked`；单位与条目 |
| 花费大量人工（题面） | `gain` 中 manual_minutes 对照 | 以同快照对照计算净节省；收益不成立时如实保留 null 并说明 | result.gain 块 |
| 原文被更新/替换 | `verify: SOURCE_CHANGED`（SHA-256 漂移）、`SOURCE_SET_CHANGED` | 冻结语料副本，重新 extract 全部条目并复核正文引用 | `issues`；双哈希对照 |
| 定位行号漂移 | `QUOTE_NOT_AT_LOCATOR` | 以 locate 重定位并更新比较表；禁止手改行号 | `issues`；记录行 vs 实际行 |
| 来源文件丢失/权限不足 | `ENTRY_SOURCE_MISSING` / `FILE_NOT_FOUND` | 恢复来源或重挂语料目录；缺证据条目不静默跳过 | `partial/failed`；文件名 |
| 语料损坏/非UTF-8 | `FILE_CORRUPT`（NUL 字节）/ `ENCODING_UNKNOWN` | 要求重新导出或显式转码；不静默吞乱码 | `partial`；错误位置 |
| 换一份适用材料结构不同（题面"结果可靠"） | 新语料 extract 全数 `QUOTE_NOT_FOUND` | 先 locate 探查新材料格式，重写 claims 引文；不沿用旧表 | `unchecked`；新材料画像 |
| 空结果/语料为空 | extract 条目 0 或 calc `METRIC_NOT_FOUND` | 区分真实无证据与规格错误；保留 claims 与语料清单 | `issues`；0 条日志 |
| 结果与比较表对不上 | `schema: TABLE_HASH_MISMATCH / SNAPSHOT_MISMATCH / CLOSED_LOOP_NOT_PASSED` | 重跑 `run` 重建闭环；change_log 记录旧值/修正值/原因 | `issues` |
| 不公平增益对照 | `gain: GAIN_UNFAIR_COMPARISON` | 双方按同 case_id 同语料快照重跑后再比 | 拒绝比较并说明 |

## 4. result.json 可核验契约

`run` 自动生成（模板见 `templates/result.template.json`；数值均为实际运行值，未实测保持 null）：`case_id/status/plugin{name,version}`、`comparison_table{path,sha256,entry_count}`、`lineage{corpus_snapshot,inputs[路径+哈希]}`、`verification{command,verified,failed,all_passed}`、`calculations[]`、`gain{metrics,measured_by}`、`closed_loop{command,exit_code,steps}`、`schema_self_check`、`unchecked/sources/change_log`。`schema` 子命令机检：必填块齐全、比较表文件存在且哈希一致、快照一致、每条目含 id/paper/metric/value/unit/quote/locator.file/locator.line/source_sha256、闭环退出码为 0。

## 5. 最小调用与自测

`examples/minimal/` 三份脱敏合成材料（论文A表格、论文B表格、访谈稿）+ claims.json + draft.md 即可跑通全流程：

```bash
cd examples/minimal
python3 ../../scripts/cite_tool.py run claims.json --corpus corpus --out /tmp/out --calc accuracy:mean
python3 ../../scripts/cite_tool.py draft draft.md /tmp/out/compare_table.json
python3 ../../scripts/cite_tool.py gain baseline_result.json /tmp/out/result.json
python3 bench/bench_run.py   # 维护/验收自测：正向零误杀 + 变异必命中，当前 30/30
```

适用边界：原文须为可逐字检索的 UTF-8 文本/Markdown（PDF/扫描件先无损转出并留转出记录）；`calc` 不做跨单位换算（显式换算属独立工序）；增益的耗时类指标须来自真实对照，未实测为 null。基础 Agent 可泛泛转写比较，本 Skill 的增量边界是**逐字引文回原文、句/字段级定位、来源哈希防漂移、同单位真算、草稿对账、同输入增益对照全部为可执行机检**；并非声称已获平台实测增益。
