# 分析报告（模板，{{ }} 槽位由 backfill 从 stats.json 同源回填）

- 案例：见 result.json case_id；本报告数字与 stats.json 同源同哈希，可回算。
- 分析样本量：{{n}} 行。
- 主指标均值：{{descriptive.<value_column>.mean}}，标准差：{{descriptive.<value_column>.sd}}。
- 组间检验：统计量 {{tests.0.statistic}}，p={{tests.0.p}}。
- 前提校验：Levene p={{tests.0.assumption_checks.levene_p}}；偏度提示见 stats.json。
- 多重比较：校正后 α={{multiple_comparisons.bonferroni_alpha}}。

## 口径与版本

规则集版本、工具版本、输入/输出 SHA-256 见 impact_log.json 与 backfill_audit.json；
异常与未决项见 result.json 的 uncertainty/unchecked，不静默修改。
