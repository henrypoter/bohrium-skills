# minimal — 最小 5 步跑通

以脱敏样例（`samples/`）为例，从产品根目录执行（`$DK =
skills/data-analysis/scripts/datakit.py`）。每步 stdout 恒为单个 JSON 信封，
退出码 0=pass / 1=violation / 2=error。

## 1. selftest —— 确认引擎健康

```bash
python3 $DK selftest
```

实测：`status=pass`，5/5 冒烟通过（stat 内核 + cleankit/statskit/vizkit/
pipekit 集成已知值）。

## 2. profile —— 字段级剖析

```bash
python3 $DK profile --csv samples/raw.csv --out profile.json
```

实测：27 行 × 6 列；`conc_ng_ml` 缺失 1（`NA`）、IQR 异常 1（2500）；
`weight_kg` 缺失 1（空串）；`collection_date` 识别为 date。

## 3. clean —— 外置规则清洗（留痕 + 行数守恒）

```bash
python3 $DK clean --csv samples/raw.csv --rules samples/rules.json --out cleaned.csv
```

实测：27 → 24 行（missing drop 2 + outlier drop 1），5 步留痕写入同目录
`clean_audit.json`（每步含 rule/reason/rows_before/rows_after/cells_affected）；
`1.2e3` 规范化为 `1200`；行数守恒 `conservation_holds=true`。

## 4. infer —— 推断统计（检验与分布/设计匹配）

```bash
python3 $DK infer --csv cleaned.csv --spec samples/analysis.json --out infer_result.json
```

实测：分布筛查（两组 |偏度|≤1、|超额峰度|≤3、n=12≥8）通过 → Welch t；
t(20.184)=−7.7385，p=1.824e-07，Hedges' g=−3.050（95%CI [−4.237, −1.863]），
均值差 −95.75 ng/mL（95%CI [−121.545, −69.955]，t_exact）。

## 5. vizspec —— 图型推荐 + 绘图数据抽取

```bash
python3 $DK vizspec --csv cleaned.csv --spec samples/viz.json --out chart_spec.json
```

实测：comparison + 已声明 `error=sem` → 推荐 bar；抽取均值/SEM
（Dose_A 1099.833±7.320、Dose_B 1195.583±9.975，与第 4 步统计口径一致）。
后续接 `render`（chart_spec.json → SVG，渲染后回读校验）与
`readability`（manifest 机检色盲/灰度/字号）即可得到发表级图：

```bash
python3 $DK render --spec chart_spec.json --out chart.svg
python3 $DK readability --manifest samples/manifest.json --out readability.json
```

> 注意：audit 命令当前因引擎 BUG（deliver.py 的 `six`/`mark_unchecked`
> 两个 NameError）不可用，详见 examples/README.md §4；其余 17 命令正常。
