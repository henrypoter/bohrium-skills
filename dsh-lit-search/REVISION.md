# REVISION —— lit-search v1.0.0 构建与变更记录

## v1.0.0（2026-12-09）产品化构建

**目标**：从 12 月赛 search 赛道 6 题 + library 赛道 4 题的参赛提交，重构为符合 DSH 规范的可分发文献检索与馆藏管理核对工作台插件。

### 架构

- 单一 CLI 引擎 `skills/lit-search/scripts/seekit.py`（16 命令），统一 JSON 信封与退出码语义，全程无 traceback。
- 共享内核 `scripts/lib/`：`envelope`/`stat` 复用自产品族；`searchkit`（筛选/排序/覆盖率/去重）、`trackkit`（来源回溯/增量/质量/专利）、`shelfkit`（入库/分类/问答/批注）、`deliver`（audit/gain/spec/selftest）。
- DSH bundle：`index.js` + `tool.js` 双行解耦。

### 与参赛版本的差异

1. 10 份提交分散的工具 → 去重合并为单一 CLI（16 命令）。
2. 覆盖率从 results **独立实算**而非信任声明（修复参考实现 q4 covercheck 无法证伪的设计缺陷）。
3. 剥离题面专用性，改成 `templates/*.json` 通用模板 + `spec` 打印。
4. 统一 audit 为五要点检索闸（筛选有依据/覆盖可复跑/多库可追溯/质量分级有阈值/馆藏哈希一致）。

### 构建期修复的真实缺陷（bench 抓出）

1. **assessment 模板枚举与引擎不一致**：模板写 `low_risk|some_concerns|high_risk`，引擎 `JUDGMENTS=("low","moderate","high_risk")`，且模板漏必填 `grading_rule`——照模板填写必被误判 JUDGMENT_INVALID/GRADING_RULE_MISSING。修复：模板对齐引擎并补字段；bench 固化回归（spec_assessment_enum_matches_engine）。
2. **classify NOT_IDEMPOTENT 的 expected/actual 写反**：改为 expected=实算值、actual=声明值。

### 参考实现中规避的缺陷（子代理发现，仅记录）

q4 covercheck 只校验声明一致性不实算；多份参考 json.load 无异常封装/句柄不关闭；q2/q3 dedup O(n²)+StopIteration 裸抛；q4 annotation_tool 弱依据判定可绕过；q6 专利号位数未按国别校验。

### 验证

- `seekit.py selftest`：4 项冒烟 + stat 内核 55 项。
- `bench/bench_run.py`：44 项（16 命令 × 正向零误杀 + 变异必命中 + 鲁棒性 + 模板枚举回归）。
- 样例闭环：`samples/`（镁合金支架综述案例）→ `artifacts/`（13 变异版 exit 1 + 12 干净版 exit 0），audit 0 违例、篡改反例 2 码必中。
- DSH 插件：index.js/tool.js `node --check` 通过，cordis.patch.yml 两行注入。

### 样例关键数字（真实复跑）

coverage 实算 7/10（rate 0.7 与声明一致，漏检 1 条未分类必拦）；quality 声明 low 实算 moderate（GRADE_INCONSISTENT 必拦）；patent 同优先权组未归并必拦；classify delete 无 protect 必拦；gain delta coverage_rate +0.10、candidates_screened +1；篡改演示经「追加字节→audit 被拦→恢复」流程，恢复后 sha256 与登记一致。

### 限制

见 README.md 限制节：引擎离线只核对提供的文件；模糊阈值未声明时用常量 0.90 并记 unchecked；调度器 `--out` 覆盖小瑕疵。
