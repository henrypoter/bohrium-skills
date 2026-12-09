# 血药浓度两剂量组比较报告（脱敏样例）

## 数据与清洗

- 导入行数：{{rows.import}} 行；清洗后行数：{{rows.clean}} 行。
- 清洗规则外置于 rules.json（type/missing/outliers 各步均带 reason），行数守恒：27 - 2(missing) - 1(outlier) = 24。

## 描述统计

- Dose_A 组（n=12）平均血药浓度：{{stats.infer.result.descriptive_statistics.Dose_A.mean}} ng/mL。
- Dose_B 组（n=12）平均血药浓度：{{stats.infer.result.descriptive_statistics.Dose_B.mean}} ng/mL。

## 推断统计（Welch 双样本 t 检验）

- t({{stats.infer.result.test.df}}) = {{stats.infer.result.test.statistic}}，p = {{stats.infer.result.test.p_value}}。
- Hedges' g = {{stats.infer.result.effect.value}}。
- 均值差（Dose_A - Dose_B）95% CI = [{{stats.infer.result.estimate.ci.0}}, {{stats.infer.result.estimate.ci.1}}]（t_exact）。

## 结论句（引擎生成，同源回填）

{{stats.infer.result.conclusion}}
