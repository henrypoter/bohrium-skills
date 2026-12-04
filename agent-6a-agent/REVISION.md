# 构建说明（v1.0.0，2026-12-04，新题从零构建）

challenge agent-6aefb2fd（多步骤数据分析 Agent）无历史提交；按任务包五维评分构建计划从零建成，未套用 q1（清洗）/q2（统计解读）/q3（可视化）任何提交。本题选择的明确问题：**多步骤编排的闭环一致性与报告数字同源回填**——五段（导入→清洗→统计→可视化→报告）任何一步口径走偏即被机检闸阻断。

## 按评分维度的判据覆盖

- **实际效果（40）：**
  - 任务完成度/五段串通 → `pipeline` 命令：五段顺序、产物存在且 SHA-256 一致、后段输入只能是外部输入或前段产物（`CHAIN_BROKEN`）、行血缘单调不增（`ROW_LINEAGE_MISMATCH`）。
  - 结果正确性/真算不编造 → `stats` 描述统计与 Welch t/ANOVA 独立复算（bench 内独立公式对账 + `selftest` t/F 尾概率已知值）；`chart` 图值与误差逐组回算；`impact` 断言无静默丢行；`audit` 的 `RESULT_STATS_MISMATCH`。
  - 结果完整性 → `schema` 契约字段存在性快检（case_id/status/questions/lineage/run/gain/sources/uncertainty/unchecked/change_log）。
  - 结果可核验性 → `audit`：输入/产物哈希真实；evidence 定位到真实文件的句（`line N`，行号越界必命中）或字段（JSON 键路径/CSV 列名）；`quote` 逐字回原文（`EVIDENCE_QUOTE_MISMATCH`）。
- **使用增益（25）：** result.json 保留 `gain` 块（含 `measured_by` 计算命令）；`gain` 命令先校验同 case_id+同快照或同输入哈希（否则 `GAIN_UNFAIR_COMPARISON`），机算 evidence 覆盖率/已答问题数/unchecked 数及双方 gain 数值字段差值；耗时/返工未实测保持 null。
- **创新增益（15）：** 题面五个突破方向逐一落到纯标准库可执行命令：方向1 `profile`+`align`（字段映射/键冲突/类型混淆）、方向2 `impact`（逐规则行数与原值+分布影响）、方向3 `stats`（Levene/偏度代理/样本量/Bonferroni）、方向4 `chart`（图型-形态匹配/图值回算/截断轴）、方向5 `backfill`（槽位同源回填+三方哈希）。
- **可靠体验（10）：** 异常处置表逐条覆盖题面点名的空表、列缺失、类型不符、除零、编码错误、数据库连接失败、权限不足（`dbcheck` 另区分 `QUERY_EMPTY` 与 `DB_SCHEMA_ERROR`），每条含识别信号+具体动作+交付状态；bench 对每个 error_code 均有变异必命中，权限变异以降权子进程真实触发 EACCES。
- **生态贡献（10）：** SKILL.md（name/description frontmatter）、templates 五件、examples/minimal 最小示例（实际跑通，输出标注示例）、bench、docs/README.md、GITHUB_URL.txt。

## Bench 证据（本地合成数据，不是平台成绩）

```text
python3 bench/bench_run.py
total 50/50（正向 24 项零误杀 + 变异 26 项必命中；另 selftest 已知值 1 项）
```

未生成/提交正式案例答案与白板；平台固定三案例（Concrete 1030 / Iris 150 bezdek / Wine 178 及 SQLite）的基础 Agent 对照由平台产生。
