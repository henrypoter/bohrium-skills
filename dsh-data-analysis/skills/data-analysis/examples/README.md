# examples — 脱敏样例 ↔ 真实产物对照

主题（全脱敏虚构）：某药物两种剂量组（Dose_A n=12 / Dose_B n=12）血药浓度
（ng/mL）对比 + 基线体重协变量。原始数据 `samples/raw.csv` 共 27 行，含
2 条缺失（A13 浓度 `NA`、B14 体重空串）、1 条超量程异常值（B13 = 2500）、
1 处科学计数法（B04 = `1.2e3`）、剂量单位写法不一致（`5mg` / `5 mg`）。

**下列所有数字均为对样例真实运行 `datakit.py` 的输出，可照命令复跑。**
引擎入口：`skills/data-analysis/scripts/datakit.py`（下称 `$DK`）。

## 1. samples ↔ artifacts 对照表

| 步骤 | 输入（samples/） | 命令（真实复跑） | 产物（artifacts/） | 结果 |
|-|-|-|-|-|
| 00 自检 | — | `python3 $DK selftest` | `00_selftest/envelope.json` | pass，5/5 冒烟 |
| 01 剖析 | `raw.csv` | `profile --csv samples/raw.csv --out artifacts/01_profile/profile.json` | `01_profile/profile.json` | pass：27×6，conc 缺失 1、IQR 异常 1 |
| 02 去重 | `raw.csv` | `dedupe --csv samples/raw.csv --key subject_id --retain first --out artifacts/02_dedupe/dedupe.json` | `02_dedupe/dedupe.json` | pass：0 重复组 |
| 03 清洗 | `raw.csv` + `rules.json` | `clean --csv samples/raw.csv --rules samples/rules.json --out artifacts/03_clean/cleaned.csv` | `03_clean/cleaned.csv` + `clean_audit.json` | pass：27→24，5 步留痕 |
| 04 换算 | `conv.json` | `convert --csv artifacts/03_clean/cleaned.csv --plan samples/conv.json --out artifacts/04_convert/converted.csv` | `04_convert/converted.csv` + `conv_audit.json` | pass：24 格，ng/mL→µg/mL（factor=0.001，可逆） |
| 05 对齐 | `a.csv` + `b.csv` | `align --left samples/a.csv --right samples/b.csv --out artifacts/05_align/mapping.json` | `05_align/mapping.json` | pass：主键覆盖 9/12=75%（≥50%） |
| 06 推荐 | `analysis.json` | `recommend --csv artifacts/03_clean/cleaned.csv --spec samples/analysis.json --out artifacts/06_recommend/rec.json` | `06_recommend/rec.json` | pass：推荐 **welch_t** |
| 07 推断 | `analysis.json` | `infer --csv artifacts/03_clean/cleaned.csv --spec samples/analysis.json --out artifacts/07_infer/infer_result.json` | `07_infer/infer_result.json` | pass：t/p/g/CI 见 §2 |
| 08 可视化 | `viz.json` + `manifest.json` | `vizspec … --out chart_spec.json` → `render … --out chart.svg` → `readability --manifest samples/manifest.json --out readability.json` | `08_viz/chart_spec.json` + `chart.svg` + `readability.json` | pass ×3：柱图 + SEM 误差线，1/1 图通过 |
| 09 流水线 | `pipeline.json` + `report.md` | `cd artifacts/09_pipeline && python3 $DK pipeline --config ../../samples/pipeline.json --out run.json` 然后 `impact --run run.json --out impact.json`、`report --run run.json --template ../../samples/report.md --out final_report.md` | `09_pipeline/run.json` + `impact.json` + `final.md` | pass：5 检查点 ok |
| 09 审计 | `09_audit/result.json` | `audit --result artifacts/09_audit/result.json` | `09_audit/audit_envelope.json` | **error（引擎 BUG-1，见 §4）** |
| 09 审计·篡改 | `09_audit_tampered/result.json` | `audit --result artifacts/09_audit_tampered/result.json` | `09_audit_TAMPERED_detected.json` | **error（被 BUG-1/2 遮蔽，见 §4）** |
| 09 流水线·失败 | `pipeline_failed.json`（rules 路径指错） | `pipeline --config ../../samples/pipeline_failed.json --out run.json`（cwd=`artifacts/09_pipeline_failed_run`） | `09_pipeline_failed.json`（信封） | violation：`PIPELINE_STAGE_FAILED`，clean failed、stats/visualize/report skipped |
| 09 报告·错数 | `report_bad_prefill.md`（预填 t=999） | `report --run artifacts/09_pipeline/run.json --template samples/report_bad_prefill.md --out artifacts/09_report_mismatch_run/final.md` | `09_report_number_mismatch.json`（信封） | violation：`NUMBER_MISMATCH` |
| 10 字段核对 | `out.sql` + `required.json` | `dbcheck --sql samples/out.sql --fields samples/required.json --out artifacts/10_dbcheck/dbcheck.json` | `10_dbcheck/dbcheck.json` | violation（预期命中）：`COLUMN_MISSING`（`weight_kg` 缺 1 列） |
| 11 增益 | `11_gain/baseline.json` + `skill_result.json` | `gain --baseline … --skill …` | `11_gain/envelope.json` | pass：delta 见 §2 |

回归：`cd skills/data-analysis/bench && python3 bench_run.py` → **PASS 55/55**
（18 命令各 ≥1 正向零误杀 + ≥1 变异必命中 + 4 项鲁棒性；黑盒 subprocess、临时目录夹具）。

## 2. 关键真实数字（可直接引用）

**清洗行数瀑布（PRISMA 式，`artifacts/03_clean/clean_audit.json`）**

| 阶段 | 行前 | 行后 | 说明 |
|-|-|-|-|
| 导入 | — | 27 | raw.csv |
| conc_ng_ml type=float | 27 | 27 | 26 格规范化（`1.2e3`→`1200`） |
| conc_ng_ml missing=drop | 27 | 26 | -1（A13，主要结局缺失） |
| conc_ng_ml outliers=physical[0,2000] drop | 26 | 25 | -1（B13=2500 超量程） |
| weight_kg type=float | 25 | 25 | 24 格 |
| weight_kg missing=drop | 25 | 24 | -1（B14） |
| 合计 | 27 | 24 | 守恒：27 − 2(missing) − 1(outlier) = 24 |

**统计（`artifacts/07_infer/infer_result.json`，Welch 双样本 t，α=0.05）**

- Dose_A：n=12，mean=1099.833 ng/mL，SD=25.359
- Dose_B：n=12，mean=1195.583 ng/mL，SD=34.556
- t(20.184) = **−7.7385**，p = **1.824e-07**（双侧，lib.stat 不完全 Beta 实算）
- Hedges' g = **−3.050**，95% CI [−4.237, −1.863]（approximate，Hedges–Olkin）
- 均值差（A−B）= **−95.75 ng/mL**，95% CI [−121.545, −69.955]（t_exact）
- 结论句（引擎生成）：`Dose_A vs Dose_B: t(20.18)=-7.739, p=1.824e-07, g=-3.05, 95%CI[-4.237, -1.863]`

**图表（`artifacts/08_viz/`）**：bar 图，均值±SEM（SEM_A=7.320、SEM_B=9.975，
与 stat.summarize 口径一致）；render 回读 SVG 数字校验 pass；readability
1/1 通过（Okabe-Ito `#0072B2`/`#E69F00`，最小字号 7.2pt @85mm 单栏）。

**流水线（`artifacts/09_pipeline/run.json`）**：5 检查点全 ok；
rows = import 27 → clean 24；impact 瀑布 27 →(−3)→ 24，SILENT_DATA_LOSS
复核 ok；`final.md` 占位符全部回填并附 `<!-- source: … -->` 来源注释，
spot check 通过。

**增益（`artifacts/11_gain/envelope.json`）**：同 case_id/输入哈希/权限下
delta = {p_value: −0.5, rows_out: 0, n_tests: 0}（示例基线 p=0.5 → 实测
p=1.824e-07）。

**五要点（交付闸口径）**：profile→`01_profile/profile.json`；
clean_audit→`03_clean/clean_audit.json`；stats_binding→`07_infer/infer_result.json`；
chart_consistency→`08_viz/chart.svg + readability.json`；
pipeline_replay→`09_pipeline/run.json`（指针已写入
`artifacts/09_audit/result.json` 的 metrics.five_points）。

## 3. 复现命令（端到端）

```bash
DK=skills/data-analysis/scripts/datakit.py
python3 $DK selftest
python3 $DK profile  --csv samples/raw.csv --out artifacts/01_profile/profile.json
python3 $DK dedupe   --csv samples/raw.csv --key subject_id --retain first --out artifacts/02_dedupe/dedupe.json
python3 $DK clean    --csv samples/raw.csv --rules samples/rules.json --out artifacts/03_clean/cleaned.csv
python3 $DK convert  --csv artifacts/03_clean/cleaned.csv --plan samples/conv.json --out artifacts/04_convert/converted.csv
python3 $DK align    --left samples/a.csv --right samples/b.csv --out artifacts/05_align/mapping.json
python3 $DK recommend --csv artifacts/03_clean/cleaned.csv --spec samples/analysis.json --out artifacts/06_recommend/rec.json
python3 $DK infer    --csv artifacts/03_clean/cleaned.csv --spec samples/analysis.json --out artifacts/07_infer/infer_result.json
python3 $DK vizspec  --csv artifacts/03_clean/cleaned.csv --spec samples/viz.json --out artifacts/08_viz/chart_spec.json
python3 $DK render   --spec artifacts/08_viz/chart_spec.json --out artifacts/08_viz/chart.svg
python3 $DK readability --manifest samples/manifest.json --out artifacts/08_viz/readability.json
(cd artifacts/09_pipeline && python3 ../../$DK pipeline --config ../../samples/pipeline.json --out run.json \
  && python3 ../../$DK impact --run run.json --out impact.json \
  && python3 ../../$DK report --run run.json --template ../../samples/report.md --out final_report.md)
python3 $DK dbcheck  --sql samples/out.sql --fields samples/required.json --out artifacts/10_dbcheck/dbcheck.json
python3 $DK audit    --result artifacts/09_audit/result.json        # 当前触发 BUG-1（见 §4）
python3 $DK gain     --baseline artifacts/11_gain/baseline.json --skill artifacts/11_gain/skill_result.json
```

## 4. 已知引擎问题（未改引擎，如实记录；bench 已钉住当前行为）

1. **BUG-1（严重）**：`scripts/lib/deliver.py` L105 `pt = six.get(key)` 变量名
   笔误（应为 `five`）。result.json 声明 `metrics.five_points` 时 `audit` 必崩
   `TOOL_INTERNAL_ERROR`（exit 2）。证据：`artifacts/09_audit/audit_envelope.json`。
2. **BUG-2（严重）**：同文件 `cmd_audit` 未从 `envelope` 导入 `mark_unchecked`，
   result.json 不声明 five_points 时同样必崩（证据：
   `artifacts/09_audit/audit_nofive_envelope.json`）。**两 bug 叠加使 audit
   命令当前完全不可用**：`ARTIFACT_HASH_MISMATCH` / `STATUS_DISHONEST` 检测
   逻辑在代码里存在但不可达，`artifacts/09_audit_TAMPERED_detected.json`
   只能给出真实崩溃信封而非预期违例。
3. **GAP-1**：`statskit` 的 `CI_METHOD_UNSTATED` 为不可达 dead guard（所有
   检验内核恒写 `ci_method`）；`spec.ci` 块实际未被 infer 消费。
4. **GAP-2**：`profile --dictionary` 引用 CSV 中不存在的列时静默忽略，
   无拦截码。
5. **GAP-3**：pipeline 走 statskit 实现时 `run.rows.stats = None`
   （statskit 结果无顶层 `n`），跨段行数守恒复核（import≥clean≥stats）被跳过。

## 5. 样例文件清单（samples/，全部 UTF-8）

`raw.csv`（27 行脏数据）、`rules.json`、`analysis.json`、`viz.json`、
`pipeline.json`、`report.md`（占位符模板）、`conv.json`、`a.csv`/`b.csv`
（对齐演示：字段大小写不一致 + 主键覆盖 75%）、`out.sql` + `required.json`
（dbcheck 演示：CREATE TABLE 缺 `weight_kg`）、`manifest.json`（指向
`../artifacts/08_viz/chart.svg`，Okabe-Ito 配色）、
`pipeline_failed.json` 与 `report_bad_prefill.md`（负例输入）。
