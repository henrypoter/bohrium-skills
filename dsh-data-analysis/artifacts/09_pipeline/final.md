# 血药浓度两剂量组比较报告（脱敏样例）

## 数据与清洗

- 导入行数：27 <!-- source: rows.import --> 行；清洗后行数：24 <!-- source: rows.clean --> 行。
- 清洗规则外置于 rules.json（type/missing/outliers 各步均带 reason），行数守恒：27 - 2(missing) - 1(outlier) = 24。

## 描述统计

- Dose_A 组（n=12）平均血药浓度：1099.833333 <!-- source: stats.infer.result.descriptive_statistics.Dose_A.mean --> ng/mL。
- Dose_B 组（n=12）平均血药浓度：1195.583333 <!-- source: stats.infer.result.descriptive_statistics.Dose_B.mean --> ng/mL。

## 推断统计（Welch 双样本 t 检验）

- t(20.18421464 <!-- source: stats.infer.result.test.df -->) = -7.738518291 <!-- source: stats.infer.result.test.statistic -->，p = 1.824336187e-07 <!-- source: stats.infer.result.test.p_value -->。
- Hedges' g = -3.050297661 <!-- source: stats.infer.result.effect.value -->。
- 均值差（Dose_A - Dose_B）95% CI = [-121.544887 <!-- source: stats.infer.result.estimate.ci.0 -->, -69.95511303 <!-- source: stats.infer.result.estimate.ci.1 -->]（t_exact）。

## 结论句（引擎生成，同源回填）

Dose_A vs Dose_B: t(20.18)=-7.739, p=1.824e-07, g=-3.05, 95%CI[-4.237, -1.863] <!-- source: stats.infer.result.conclusion -->
