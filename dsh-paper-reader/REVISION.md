# REVISION —— paper-reader v1.0.0 构建与变更记录

## v1.0.0（2026-12-09）产品化构建

**目标**：从 12 月赛 reading 赛道 9 道题中 8 道的参赛提交，重构为符合 DSH 规范的可分发文献精读核对工作台插件。

### 架构

- 单一 CLI 引擎 `skills/paper-reader/scripts/readkit.py`（17 命令），统一 JSON 信封与退出码语义，全程无 traceback。
- 共享内核 `scripts/lib/`：`envelope`/`stat` 复用自产品族；`parsekit`（解析/公式/图表）、`comparekit`（翻译/术语/字段/对齐/冲突）、`evidkit`（复现/断言/图谱）、`deliver`（audit/gain/spec/selftest）。
- DSH bundle：`index.js` + `tool.js` 双行解耦。

### 与参赛版本的差异

1. 8 份提交分散的工具 → 去重合并为单一 CLI（17 命令）。
2. 剥离题面专用性，改成 `templates/*.json` 通用模板 + `spec` 打印。
3. 确立「AI 抽取、引擎核对」分工；变异版/干净版双份样例产物（演示拦截 + 证明零误杀）。
4. 统一 audit 为五要点精读闸（解析保真/翻译保真/比较可对齐/复现可分级/知识单元有证据）。
5. 范围说明：q7 文献数据清洗与 dsh-data-analysis 重叠，不重复收录。

### 构建期记录

- bench 46/46 一次通过，未发现引擎级真实 bug。
- 调度器小瑕疵（产品族共用）：`--out` 已存在时 audit 不覆盖旧信封；gain 不支持 `--out` 持久化。记入限制。
- 参考实现缺陷（子代理发现，本产品已规避）：check_result.py 数字子串假阳性；verify.py log/ln 底数不一致；formula_parse.py msub 基底静默丢符号；nanopub_check.py casefold 偏移错位 + O(n²)；reprokit.py 三值链冲突漏报；term_tool.py 锚点编号双计数。

### 验证

- `readkit.py selftest`：4 项冒烟 + stat 内核 55 项。
- `bench/bench_run.py`：46 项（17 命令 × 正向零误杀 + 变异必命中 + 鲁棒性）。
- 样例闭环：`samples/`（41 输入）→ `artifacts/`（14 干净版 exit 0 + 13 变异版 exit 1 对照 + RUNS.md），audit 0 违例、篡改反例必中。
- DSH 插件：index.js/tool.js `node --check` 通过，cordis.patch.yml 两行注入。

### 样例关键数字（真实复跑）

parse_ok 6 节 14 段回链全过；formula_ok 代入 15×4+5=65 通过；translate_ok 8/8 句零丢失；compare_ok 12/12 字段来源逐字回查；变异版 13 个设计拦截码全命中（LEVEL_BROKEN/EQ_NUMBER_GAP/POINT_OUT_OF_RANGE/NEGATION_LOST/TERM_INCONSISTENT/FIELD_NO_PROVENANCE/VERDICT_INCONSISTENT/CONFLICT_NO_ATTRIBUTION/ITEM_NO_SOURCE/WITHIN_MISMATCH/EVIDENCE_NOT_IN_SOURCE/EDGE_NO_EVIDENCE/RESULT_NOT_IN_GRAPH）；gain delta clean_runs +11 / mutants_intercepted +13。

### 限制

见 README.md 限制节：离线只核对提供的文件；不解析 PDF/OCR；公式核验用表达式契约；启发式命中为候选。
