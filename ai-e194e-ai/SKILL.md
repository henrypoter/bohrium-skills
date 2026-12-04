---
name: fidelity-rewrite
description: 科研稿件编号段的保真改写工作流。从案例 Word(.docx) 抽取黄色高亮定位的 E 编号编辑目标（纯标准库解析 OOXML），逐段交付可直接粘贴的替换稿 + 保真核对表；机检守住保真底线：数字逐字回原文不编造、引文落点不增不减、计划/待验证状态不丢、完成态/强论断/全称表述/比较词不引入、锁定段逐字符、未编号段不越界、keep 例外须给理由且逐字一致、删除的独有数字必须登记 open_items。统一外层字段 case_id/result/evidence/status/uncertainties，支持 gain 对照块计算与校验。适用于编辑已圈定范围的科研段落去 AI 味改写；不适用于自由创作、整稿重写或无编号输入的自动圈段。
---

# 保真改写：AI 特征如何改得更好

目标：只改圈定段落，改得真正更好，且每个事实、条件、引文落点、证据关系与
论断力度都可机检地保住。**程序只报告可定位的事实，不凭命中词判定 AI 味；
语义保真由评审按冻结锚点判定。**

## 资源

- `scripts/docx_extract.py`：纯标准库 docx 解析。子命令：直接给出 docx 路径
  与 `--out`。逐段抽取文本、黄色高亮 run、E 编号目标、未编号段清单、
  docx SHA-256（与题面第五节材料哈希对照）。
- `scripts/fidelity_check.py`：保真机检。子命令 `check`（全量）/ `schema`
  （统一外层字段）。fail 必须修复或显式降级写入 `uncertainties`；
  exit code 1 = 仍有 fail。
- `scripts/gain.py`：gain 对照块。`compare`（两次真实运行记录 → 可复算
  对照块）/ `verify`（校验 result.json 的 gain 字段）。
- `scripts/make_demo_docx.py`：运行时生成合成演示案例 docx（提交包只收文本，
  docx 属非法类型，故现写现用）。
- `config/case_config.json`：逐案例配置——体裁、语言、keep 例外编号
  （如 C01 的 E01）、锁定段、作者要求（对应 S3 输入与复用）。
- `templates/rewrite_output_spec.md`：result.json 输出契约与逐段规则。
- `templates/fidelity_checklist.md`：逐段保真核对表模板。
- `examples/EXAMPLE.md`：最小调用示例（合成 DEMO 案例，非正式案例）。
- `bench/bench_run.py`：25 项自测（正向零误杀 + 变异必命中 + 闭环）。

## 预算纪律

每案例 ≤12 次模型请求、全程 ≤600 秒。**先写诚实的 result.json 占位**
（case_id、status:"in_progress"→后改为真实状态、已识别缺口写入
uncertainties），再增量改进；失败不得回退为捏造内容。

## 标准流程（每案例）

1. **读题**：读 `input.json` / 任务说明，记录 `case_id`、编号范围
   （固定案例 E01—E08，公开开发案例 E01—E09）、逐案完整任务与作者要求；
   对照题面 SHA-256 核验材料版本。立即写 `/app/output/result.json` 占位。
2. **抽取**：
   `python3 scripts/docx_extract.py <案例.docx> --out work/<case>_extracted.json`
   得到编号目标表（段落序号、原段全文、高亮片段）与未编号段清单。
   退出码 2 = 材料不可读或无编号目标：如实记录，**不得自行圈段**。
3. **逐段改写**（核心，仅改圈定段落，未编号段只读）：
   - 诊断该段被圈定的 AI 式问题（套话、重复、机械结构、拔高）；
   - 重组句内信息、压缩无效重复、把抽象表态落到具体命题；
   - 区分"重复"与"必要复现"：独有事实、必要限定、引文落点必须保留；
   - 保持段落功能与科研写作语气；术语与体裁适配（见 config）。
   - keep 例外：C01 的 E01 已清楚时可 `action:"keep"` 原样保留并填
     `keep_reason`；等义且有实际改善的轻改亦可，不因未改动扣分。
4. **填 result.json**：结构见 `templates/rewrite_output_spec.md`。
   每段：target_id / action / replacement（可直接粘贴）/
   evidence（source_paragraph_index + 逐字 quoted_original）/
   checklist（facts_preserved、citations_preserved、open_items、risk_flags）。
5. **机检**：
   `python3 scripts/fidelity_check.py check --extract work/<case>_extracted.json --output /app/output/result.json --report /app/output/fidelity_report.json --config config/case_config.json`
   fail 逐条修复；无法修复的实质风险写入 `uncertainties` 与
   `checklist.risk_flags`（标出缺证据的风险，不编造补充内容）。
6. **gain 对照**（平台做 A/B 时以平台为准，不虚构基线数字）：
   基础 Agent 与本 Skill 在**同一案例、同一模型版本、同一工具权限、同一
   资源上限、干净会话**下各跑一次，两目录各含 result.json +
   fidelity_report.json，然后
   `python3 scripts/gain.py compare --baseline <基础目录> --skill <本目录> --out work/gain.json`
   把输出并入 result.json 的 `gain` 字段；
   `python3 scripts/gain.py verify /app/output/result.json` 校验可复算。
7. **收尾**：`status` 更新为 success/partial（写明限制）；全部产物放
   `/app/output`；核对表逐段对应原稿与改稿、待复核项和状态准确。

## 「判断本课题是否做对」→ 机检（实际效果 40）

| 题面判据 | 机检命令 | 判据 |
|-|-|-|
| 逐字引文回原文 | `fidelity_check.py check`（quote 通道） | 每段 evidence.quoted_original 空白归一化后必须是该编号原段子串；否则 fail `quote_not_in_source` |
| 定位到句或字段 | 同上（loc 通道） | quoted_original 落在未编号段 = fail `scope_violation`；source_paragraph_index 与抽取序号不符 = fail `paragraph_index_mismatch` |
| 真算不编造 | 同上（number/citation 通道） | 改写每个数字（含区间与 %）必须逐字见于原段（fail `number_added`）；引文多重集不增不减（fail `citation_missing`/`citation_added`）；原段独有数字被删必须登记 open_items（fail `dropped_number_unlisted`） |
| 闭环跑通 | `make_demo_docx → docx_extract → fidelity_check` | bench 第 1—2 项验证：docx 生成、目标抽取、正向输出 0 fail、报告落盘 |

## 「可选择的突破方向」点名能力 → 纯标准库可执行命令（创新增益 15）

| 题面点名能力 | 命令 | 机检产出 |
|-|-|-|
| 压缩无效重复 | `fidelity_check.py check`（dup 通道） | 改写内重复子句（≥8 字）逐条报告为 warn 事实，供清理核对，不作判定 |
| 把抽象表态落到具体命题 | 同上（status 通道） | 计划/待验证标记（拟/计划/待验证/尚未/proposed…）不得全丢：fail `status_marker_dropped` |
| 保住事实与条件 | 同上（number 通道） | 数字逐字回原文；删除必登记 |
| 保住引文落点 | 同上（citation 通道） | `[n]`/`(Author, 2020)`/（作者，年份）多重集一致 + 核对表逐条登记 |
| 保住证据关系与论断力度 | 同上（strong/universal/comparative 通道） | 完成态·强论断词不引入（`claim_strength_introduced`）；全称普遍化不引入（`universal_claim_introduced`）；比较词不引入（`comparative_introduced`，防改反方向） |
| 仅改圈定段落 | 同上（scope 通道）+ `docx_extract.py` | 未知编号 fail `unknown_target`；缺编号 fail `missing_target`；未编号段文本不得进入替换稿 |
| C01E01 保留例外 | 同上（keep 通道）+ `config` keep_allowed | `action=keep` 必须有 `keep_reason` 且与原段逐字一致（fail `keep_mismatch`） |
| 锁定范围 | 同上（locked 通道）+ `config` locked_spans | 配置锁定段逐字符保留（fail `locked_span_modified`） |

## gain 对照块规格（使用增益 25）

result.json 的 `gain` 字段必须可复算：`same_input/same_permission/
same_budget:true`，`baseline` 与 `skill` 各含 check_fails / check_warns /
time_seconds，`delta = baseline − skill`（正 = 增益）。计算与校验命令见
流程第 6 步。缺任一侧真实运行记录不得生成 gain 块；对照不公平的 gain
不提交。

## 事实纪律（题面重大保真错误，触发当次 R1=0 且 R≤40）

禁止：新增或篡改关键数据/研究活动/对象/方法/引文；把计划、构造示例或解释
写成已完成研究；改反核心比较方向；把描述性关系写成因果；把引文移动到另
一项主张；将有限发现扩大为普遍结论。机检守住其中可定位的部分（数字、
引文、状态词、全称词、比较词、锁定段）；语义层面由你按冻结命题自查并
写入 checklist.risk_flags。

## 异常处置表（识别信号 + 具体动作；逐条覆盖题面点名失败情形）

| 失败情形 | 识别信号 | 具体动作 |
|-|-|-|
| 组织方材料缺失/损坏 | docx 不存在或 `docx_extract` 退出码 2（file_not_found/unreadable） | result.json 记 `status:"failed"` + 原因，uncertainties 写明缺哪份材料；不编造段落内容；记录并请求复核，不视为选手缺失输出 |
| 材料无编号目标 | `docx_extract` 退出码 2（no_numbered_targets_found） | 停止改写，`status:"unknown"`，提示人工核对高亮/编号格式；**不得自行圈段** |
| 平台运行故障（超时/预算耗尽） | 请求失败、900 秒或 64 次请求耗尽 | 因先写诚实占位，result.json 始终存在：已完成段落交付、`status:"partial"`、未完成编号逐条列入 uncertainties |
| 输出格式无法解析 | `fidelity_check.py schema` 报 `schema_missing_field`/`status_invalid` | 修复后复检；仍不通过则 `status:"partial"` 并把解析失败原因写入 uncertainties（触发复核，不冒充成功） |
| 整份案例输出缺失风险 | 流程第 1 步占位缺失 | 任何阶段先落盘占位 result.json，保证五字段恒在；必需项缺失按 0 分计，故宁 partial 不缺失 |
| 引文无法定位/原文本就缺引文 | checklist 填不出 citations_preserved；extract 高亮片段为空 | 如实记 `risk_flags` + uncertainties；不编造引文落点，不用记忆补全文献 |
| 机检 fail 无法修复 | check 持续 exit 1 | 降级：`status:"partial"`，fail 条目逐条写入 uncertainties，保留最好稿；不删除诚实中间结果 |
| 编号映射歧义（同编号多段） | extract 中同一编号出现在多段 | 只处理首段为主目标，其余段落位置写入 uncertainties 请求复核，不擅自合并 |
| C01E01 例外误用 | 非 keep_allowed 编号使用 action=keep | 按 config 的 keep_allowed 核对；滥用 keep 视为未交付改善，改回 rewrite 或在 uncertainties 说明 |

## 失败与部分结果

任何阶段失败：`status:"partial"` 或 `"failed"`，已生成的最好稿与报告保留，
uncertainties 写明缺什么、为什么；绝不删除诚实中间结果，绝不捏造未完成的
检查。

## 自查（提交前）

1. `fidelity_check.py check` 无 fail（或已转化为显式标注的缺口）；
2. result.json 五字段齐备、E01—E08 逐段交付、每段 checklist 四字段非空；
3. 每段 quoted_original 逐字回原文、段落序号正确；
4. gain 块可复算（有真实对照时）；
5. 提交包只含文本类文件（bench 最后一项自动核验）。

## 最小调用示例

见 `examples/EXAMPLE.md`（合成 DEMO 案例演示
造 docx → 抽取 → 改写 → 机检 → gain 全流程；非正式案例结果）。

## 交付前自检

```bash
python3 bench/bench_run.py   # 25 项：正向零误杀 + 变异必命中 + 闭环 + 包合法性
```
