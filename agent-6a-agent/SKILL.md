---
name: multistep-analysis-pipeline
description: 多步骤数据分析闭环编排：导入→清洗→统计→可视化→报告五段在同一环境串通，纯标准库机检命令覆盖字段对齐、清洗影响留痕、统计前提校验、图表选型回算、报告数字同源回填与五段哈希链闭环；evidence 定位到句/字段、引文逐字回原文、聚合值独立复算，含同输入同权限 gain 对照与题面点名异常（空表/列缺失/类型不符/除零/编码错误/数据库连接失败/权限不足）处置。
---

# 多步骤数据分析闭环（v1.0.0）

**判对总闸：五段必须闭环——后段输入只能是外部输入或前段产物且哈希一致；报告正文数字必须与统计结果同源（槽位回填，不手填）；每个聚合值可被独立复算；每条结论的 evidence 定位到真实文件的句（line N）或字段（JSON 键路径/CSV 列名），引文逐字回原文；任何一步口径走偏即阻断，不静默丢数据、不编造缺失状态。** 不适用：因果推断与实验设计、任意专有数据库运维、无法只读导出的在线系统直查、论文写作。

## 1. 输入、输出与立即降级

读取 `/input/case.json`、`/input/task.md` 与实际材料（CSV/SQLite/数据字典），先沿用原 `output_contract` 与 `case_id`；本说明中的样例均为接口示意，**不得用示例替代正式案例，不预置答案**。输出到 `/app/output`：`result.json`、清洗表、影响日志、统计结果、图表审计、回填报告与 `backfill_audit.json`、`pipeline_manifest.json`。开始即写带 `status:"partial"` 的诚实结果再增量完善；`issues`=完成但有明示问题，`partial`=材料/权限不完整，`failed`=无法交付主结果。

工具为纯 Python 3 标准库单文件 `scripts/pipeline_tool.py`（v1.0.0）；从 Skill 根目录调用，安装后可用 `/skills/weekly-skill/scripts/pipeline_tool.py`。所有命令 JSON 输出：通过退出码 0，违规/失败退出码 1 并带 `error_code`。

## 2. 五段流程与机检命令

### 2.1 导入画像与字段对齐（突破方向1）

```bash
python3 scripts/pipeline_tool.py profile data.csv
python3 scripts/pipeline_tool.py align subjects.csv measurements.csv \
  --left-key subject_id --right-key subject_code > field_mapping.json
```

`profile` 给出逐列缺失/脏数值/重复行/IQR 异常/量级告警与输入 SHA-256；`align` 输出可核对的字段映射（归一名匹配 + `source`），大小写/空白/全半角归一只用于匹配、原值原样保留；键列缺失（`COLUMN_MISSING`）、归一后主键冲突、同键公共字段值冲突（`ALIGN_BLOCKED`，带两侧行号与原值）一律阻断，未匹配键不当 0。

### 2.2 清洗与影响留痕（突破方向2）

```bash
python3 scripts/pipeline_tool.py impact rules.json --input data.csv \
  --out /app/output/cleaned.csv --log /app/output/impact_log.json
```

规则须显式（`drop_exact_duplicates` / `filter_range` / `flag_missing`，见 `templates/` 与示例）。每条规则记录 `rows_before/rows_after`、被删行的**行号与原值**、各数值列前后均值/标准差；断言 `rows_before == rows_after + removed_count`（`no_silent_loss`），杜绝静默丢数据。规则列缺失报 `COLUMN_MISSING`，范围过滤遇到非数值文本报 `TYPE_MISMATCH`（带行号，不静默置零）。缺失只标记不自动填补；IQR 异常只提示，剔除须另有依据。

### 2.3 统计分析与前提校验（突破方向3）

```bash
python3 scripts/pipeline_tool.py stats stats_spec.json --csv /app/output/cleaned.csv > stats.json
```

输出描述统计（n/mean/sd/median/min/max/skew）、Welch t 或单因素 ANOVA（统计量、自由度、p、效应量 Cohen's d / η²）、逐检验前提校验（Levene 方差齐性、偏度>1 正态代理提示、最小组样本量）与多重比较 Bonferroni 校正 α。**统计必须消费清洗表**以保证行血缘；组内方差为 0 报 `DIVISION_BY_ZERO`（如实报告，不把 0/0 写成 p=1），样本量不足报 `INSUFFICIENT_SAMPLE`，两组以上误用 t 检验报 `DESIGN_MISMATCH`。偏度仅为正态性代理，正式结论结合 Q-Q 图复核并写入 `uncertainty`。

### 2.4 可视化选型与图元回算（突破方向4）

```bash
python3 scripts/pipeline_tool.py chart figure_spec.json --csv /app/output/cleaned.csv > figure_audit.json
```

按（意图 × 数据角色）校验图型：distribution/continuous→histogram·density·box·violin；comparison/continuous→box·bar·violin·point；relation→scatter·line；composition→bar·stacked_bar，不符报 `CHART_TYPE_MISMATCH`。图中聚合值（mean/sd/sem/ci95/median/count/sum/min/max）与误差表示逐组从底层数据**重算比对**（`CHART_VALUE_MISMATCH`/`ERROR_BAR_MISMATCH`）；声明的坐标轴范围截断数据报 `AXIS_TRUNCATION`，防止图形放大或掩盖差异。

### 2.5 报告数字回填（突破方向5）

```bash
python3 scripts/pipeline_tool.py backfill report_template.md --stats stats.json \
  --out /app/output/report.md --audit /app/output/backfill_audit.json
```

模板槽位 `{{descriptive.x.mean}}` 等从 `stats.json` 同源解析回填（`%.10g` 原值，不二次修约）；槽位不可解析报 `REPORT_SLOT_UNRESOLVED` 且**不产报告**，禁止手填数字。审计文件记录模板/统计/报告三方 SHA-256、逐槽位来源路径与口径版本说明。

### 2.6 五段闭环与数据库核对

```bash
python3 scripts/pipeline_tool.py pipeline pipeline_manifest.json
python3 scripts/pipeline_tool.py dbcheck lab.sqlite --query "SELECT grp, COUNT(*) FROM runs GROUP BY grp"
```

`pipeline` 校验五段顺序（import→clean→stats→visualize→report）、全部产物存在且 SHA-256 一致、每段输入均为外部输入或前段产物（`CHAIN_BROKEN`）、行血缘单调不增（`ROW_LINEAGE_MISMATCH`）。`dbcheck` 仅允许只读 SELECT（`QUERY_NOT_READONLY` 拒绝写操作），连接失败 `DB_CONNECT_FAILED`、权限不足 `PERMISSION_DENIED`、缺表/列 `DB_SCHEMA_ERROR`、0 行 `QUERY_EMPTY` 与错误显式区分，并留库文件哈希与查询原文。

### 2.7 交付机检与增益对照

```bash
python3 scripts/pipeline_tool.py schema /app/output/result.json
python3 scripts/pipeline_tool.py audit /app/output/result.json --stats stats.json
python3 scripts/pipeline_tool.py gain baseline_result.json /app/output/result.json
```

`audit` 总闸：契约字段齐全；`lineage.inputs`/`artifacts` 哈希与真实文件一致（`INPUT_HASH_MISMATCH`/`ARTIFACT_HASH_MISMATCH`）；`questions[].evidence` 定位到真实文件且行号不越界（`EVIDENCE_FILE_NOT_FOUND`/`EVIDENCE_LOCATOR_INVALID`/`EVIDENCE_LINE_OUT_OF_RANGE`），带 `quote` 的引文逐字回原文该句（`EVIDENCE_QUOTE_MISMATCH`）；`aggregates` 与 stats 同源复算一致（`RESULT_STATS_MISMATCH`/`STATS_FIELD_UNVERIFIABLE`）；`status=ok` 时 `unchecked` 必须为空（`STATUS_INCONSISTENT`）。`gain` 先校验同 `case_id` 且同快照或同输入哈希（否则 `GAIN_UNFAIR_COMPARISON` 拒绝比较），机算 evidence 覆盖率、已答问题数、unchecked 数与双方 `gain` 数值字段差值，输出可直接并入 `result.json.gain` 的指标块；端到端耗时与返工轮次须来自平台同预算对照，未实测保持 `null`，禁止自报。

## 3. 异常处置表

| 题面点名失败情形 | 识别信号 | 具体动作 | 交付状态/定位 |
|-|-|-|-|
| 空表 | `EMPTY_TABLE`（无表头或 0 数据行） | 区分真实无记录与筛选/连接错误；保留表头与查询条件，不补数 | `issues`；筛选条件、SQL/代码、0 行日志 |
| 列缺失 | `COLUMN_MISSING`（align/impact/stats/chart） | 核对数据字典字段名，给可用列清单，不猜测替代列 | `partial`；字段名、可用列、待确认问题 |
| 类型不符 | `TYPE_MISMATCH`（非数值文本进数值口径，带行号原值） | 核对类型语义与单位，不静默置零、不强转 | `issues`；`uncertainty` + 原行定位 |
| 除零 | `DIVISION_BY_ZERO`（组内方差/组内平方和为 0） | 如实报告零方差，不把 0/0 写成 p=1 或显著 | `issues`；涉及组、样本量、原始值 |
| 编码错误 | `ENCODING_UNKNOWN`（UTF/GB18030 严格解码均失败） | 要求提供方显式声明编码，不以 Latin-1 静默吞乱码 | `partial`；文件名、已试编码与错误 |
| 数据库连接失败 | `DB_CONNECT_FAILED`（文件缺失/无法只读打开） | 记录连接串与系统错误，请求材料或降级为只读导出，不伪造查询结果 | `partial/failed`；`unchecked` |
| 权限不足 | `PERMISSION_DENIED`（读前 `os.access` 检查 + `PermissionError`） | 记录最小必要只读权限，申请授权后重试，不绕过权限 | `partial`；路径、所需权限 |
| 文件损坏 | `FILE_CORRUPT`（NUL 字节/字段数不齐，带行号） | 要求重新导出，不修补不覆盖源文件 | `partial`；行号、错误类型 |
| 查询为空 | `QUERY_EMPTY`（与 `DB_SCHEMA_ERROR` 显式区分） | 保留查询原文，复核过滤条件 | `issues`；查询、行数 0 说明 |
| 报告与统计对不上 | `RESULT_STATS_MISMATCH` / `REPORT_SLOT_UNRESOLVED` | 从 stats 重算重填，新旧值与原因进 `change_log`，不手改迎检 | `change_log` 双值与版本 |
| 图形失真 | `CHART_VALUE_MISMATCH`/`ERROR_BAR_MISMATCH`/`AXIS_TRUNCATION` | 回算图值与误差、调整轴范围或明示断轴 | `figure_audit.json` 逐组对照 |

## 4. result.json 可核验契约（示意字段，数值须替换为实际运行值）

```json
{
 "case_id":"实际case_id", "status":"issues",
 "questions":[{"id":"Q1","answer":"实际答案",
   "evidence":[{"locator":"stats.json:descriptive.x.mean","quote":"\"mean\""},
               "data.csv:line 3","cleaned.csv:x"]}],
 "aggregates":[{"column":"x","op":"mean","value":26.666666666666668,"group_by":null}],
 "lineage":{"snapshot":"实际快照ID",
   "inputs":[{"path":"/input/data.csv","sha256":"实际64位SHA256"}]},
 "run":{"tool_version":"1.0.0","python_version":"实际platform.python_version()",
   "started_at":"实际UTC时间"},
 "gain":{"baseline_accuracy":null,"skill_accuracy":null,
   "measured_by":"python3 scripts/pipeline_tool.py gain baseline_result.json result.json"},
 "quality_summary":{"n_analyzed":5},
 "artifacts":[{"path":"/app/output/report.md","sha256":"实际64位SHA256","type":"report"}],
 "sources":["/input/data.csv"],"uncertainty":[], "unchecked":[], "change_log":[]
}
```

证据定位三式：`文件:line N`（句）、`文件.csv:列名`（字段）、`文件.json:键.路径`（字段）；对象式 `{locator, quote}` 追加逐字核对。无公平对照时 `gain` 各值为 `null` 并注明未测。

## 5. 最小调用与自测

`examples/minimal/` 一组合成样例即可跑通全链（**接口示意，非正式案例答案**）：

```bash
cd examples/minimal
python3 ../../scripts/pipeline_tool.py profile sample_data.csv
python3 ../../scripts/pipeline_tool.py impact rules.json --input sample_data.csv --out cleaned.csv --log impact_log.json
python3 ../../scripts/pipeline_tool.py stats stats_spec.json --csv cleaned.csv > stats.json
python3 ../../scripts/pipeline_tool.py chart figure_spec.json --csv cleaned.csv > figure_audit.json
python3 ../../scripts/pipeline_tool.py backfill report_template.md --stats stats.json --out report.md --audit backfill_audit.json
python3 ../../scripts/pipeline_tool.py pipeline pipeline_manifest.json   # 哈希需按实际产物更新
python3 ../../scripts/pipeline_tool.py selftest && python3 bench/bench_run.py  # 维护验收：当前 50/50
```

适用边界：自动统计限 Welch t 与单因素 ANOVA；图表校验限声明式 spec（不替 Agent 画图）；数据库仅 SQLite 只读。基础 Agent 可分段完成分析，本 Skill 的增量边界是**五段哈希链闭环、报告数字同源回填、图元逐组回算、统计前提校验、引文逐字回原文与同输入 gain 对照均为可执行机检**；并非声称已获平台对照增益。
