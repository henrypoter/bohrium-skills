# examples — 脱敏样例 ↔ 全链路真实产物对照

场景：耐热酶催化反应工艺优化——温度（150-250℃，设备手册上限 250℃）与时间（30-120min）对产率的影响。
所有数字均由 `scripts/expkit.py` 对 `samples/` 真实重算产生（2026-12-09 运行，Python 3.12），未编造。

## 1. samples/（输入）↔ artifacts/（产物）对照表

| 输入（samples/） | 命令 | 产物（artifacts/） | 实测结果 |
|-|-|-|-|
| — | `selftest` | `00_selftest.json` | pass，冒烟 5/5 |
| `proto.json` | `check` | `01_check.json` + `01_check_report.json` | pass，2 假设/3 变量（含混杂）/4 步骤，0 违例 |
| `proto.json` | `controls` | `02_controls.json` + `02_controls_report.json` | pass，3 类对照，目标变量全覆盖 |
| `proto.json` + `feasible.json` | `params` | `03_params.json` + `03_params_report.json` | pass，5 参数均在可行域，互斥对未同启 |
| `proto.json` | `schedule` | `04_schedule.json` + `04_schedule_report.json` | pass，总时长 **175 min**（G1=max(30,45)=45 + G2=90 + G3=40），总成本 **530**，关键路径 **s2→s3→s4** |
| `proto.json` | `risks` | `05_risks.json` + `05_risks_report.json` | pass，4 类失败模式全覆盖 |
| `proto.json` | `review` | `06_review.json` + `review.json` | pass，7/7 类检查项可判定，verdict=conditional 且与推导一致 |
| `proto.json` + `inventory.json` | `resources` | `07_resources.json` + `resources_report.json` | pass，四态计数 **available 1 / outsource 1 / procurement 1 / unavailable 1** |
| `proto.json` + `ethics_rules.json` | `ethics` | `08_ethics.json` + `ethics_report.json` | pass，自定义 4 条目 **4/4 覆盖** |
| `evidence.json` + `docs/` | `verify` | `09_verify.json` + `verify_report.json` | pass，证据回链 **3/3 核验通过**（含文件 SHA-256 留痕） |
| `history.json` | `fit` | `10_fit.json` + `model.json` | pass，**R²=1.0**（精确线性 y=20+0.2T+0.15t），残差标准误 0.0，n=9，df=6 |
| `problem.json` | `optimize --tradeoffs` | `11_optimize.json` + `optimize_result.json` | pass，推荐 **temperature=250℃ / time=120min**，预测产率 **88.0%**，不确定度 0.0，成本 100.0，可行点 20/20，权衡表 4 行且逐行双口径依据 |
| `problem.json` | `diagnose` | `12_diagnose.json` + `diagnosis.json` | pass，kind=feasible，可行点 20/20 |
| `problem.json` + `optimize_result.json` | `replay` | `13_replay.json` + `replay.json` | pass，canonical SHA-256 一致，推荐组合一致 |
| `interp_input.json` + `data.csv` | `interp` | `14_interp.json` + `interp.json` | pass，趋势方向与实算斜率（+0.5696）一致；row 7 异常幅度 24.0 与 \|88.0−中位 64.0\| 实算一致 |
| `interp_input.json` + 源文件 | `trace` | `15_trace.json` + `trace_report.json` | pass，结论回链 **6/6 核验通过** |
| `result.json`（在 samples/） | `audit` | `16_audit.json` | pass，五要点齐全、产物哈希全部匹配 |
| `result_TAMPERED.json`（反例） | `audit` | `16_audit_TAMPERED_detected.json` | violation（exit 1），命中 **ARTIFACT_HASH_MISMATCH + STATUS_DISHONEST** |
| `baseline.json` + `../samples/result.json` | `gain` | `17_gain.json` | pass，同输入同权限对账通过；delta：experiments_total **−8.0**，predicted_yield_pct **+13.5** |

> 说明：`trace` 的 `--interp` 指向解读文档 `interp_input.json`（含 trend/anomalies/cause_candidates 与 evidence 回链）；`14_interp` 产出的 `interp.json` 是核对报告，不含结论原文。

## 2. 真实复现命令

```bash
cd dsh-exp-design/skills/exp-design
EK=scripts/expkit.py; S=samples; A=artifacts
python3 $EK selftest                                            > $A/00_selftest.json
python3 $EK check    --protocol $S/proto.json --out $A/01_check_report.json      > $A/01_check.json
python3 $EK controls --protocol $S/proto.json --out $A/02_controls_report.json   > $A/02_controls.json
python3 $EK params   --protocol $S/proto.json --spec $S/feasible.json --out $A/03_params_report.json > $A/03_params.json
python3 $EK schedule --protocol $S/proto.json --out $A/04_schedule_report.json   > $A/04_schedule.json
python3 $EK risks    --protocol $S/proto.json --out $A/05_risks_report.json      > $A/05_risks.json
python3 $EK review   --protocol $S/proto.json --out $A/review.json               > $A/06_review.json
python3 $EK resources --protocol $S/proto.json --inventory $S/inventory.json --out $A/resources_report.json > $A/07_resources.json
python3 $EK ethics   --protocol $S/proto.json --rules $S/ethics_rules.json --out $A/ethics_report.json > $A/08_ethics.json
python3 $EK verify   --result $S/evidence.json --source-root $S/docs --out $A/verify_report.json > $A/09_verify.json
python3 $EK fit      --data $S/history.json --out $A/model.json                  > $A/10_fit.json
python3 $EK optimize --problem $S/problem.json --tradeoffs --out $A/optimize_result.json > $A/11_optimize.json
python3 $EK diagnose --problem $S/problem.json --out $A/diagnosis.json           > $A/12_diagnose.json
python3 $EK replay   --problem $S/problem.json --result $A/optimize_result.json --out $A/replay.json > $A/13_replay.json
python3 $EK interp   --result $S/interp_input.json --data $S/data.csv --out $A/interp.json > $A/14_interp.json
python3 $EK trace    --interp $S/interp_input.json --source-root $S --out $A/trace_report.json > $A/15_trace.json
python3 $EK audit    --result $S/result.json                                     > $A/16_audit.json
python3 $EK audit    --result $A/result_TAMPERED.json                            > $A/16_audit_TAMPERED_detected.json  # exit 1
python3 $EK gain     --baseline $A/baseline.json --skill $S/result.json          > $A/17_gain.json
```

## 3. 关键真实数字（摘自 artifacts 信封）

- 优化推荐：`temperature=250.0, time=120.0`；预测产率 **88.0%**；uncertainty 0.0（history 精确线性）；成本 100.0（50/h × 2h）
- 拟合：**R²=1.0**，residual_se=0.0，n=9 点 / 3 系数 / df=6
- 排期：总时长 **175.0 min**，总成本 **530.0**，关键路径 `["s2","s3","s4"]`
- 资源四态：available=1（RFS-250Pro 精确匹配，精度 ±0.5℃ 满足要求 ±1℃）、outsource=1（HPLC LC-20AD ≈ LC-20A 近似走外协）、procurement=1（NanoDrop One 有采购信息）、unavailable=1（RE-52AA-1998 给了替代方案故不违例）
- 审计：正向 pass；篡改反例命中 `ARTIFACT_HASH_MISMATCH` + `STATUS_DISHONEST`
- 回归：`bench/bench_run.py` 实测 **PASS 39/39**（19 命令正向零误杀 + 变异必命中 + 鲁棒性 exit 2 无 traceback）

## 4. 已知引擎限制（样例已绕开，未改引擎）

- `schedule` 的 `parallel_group` 必须使用**字符串**（如 `"G1"`）。整数值（包括 `spec --name protocol` 模板里印的 `1`）会触发 `TOOL_INTERNAL_ERROR`（`int.startswith` AttributeError，exit 2）。本样例与 bench 夹具均用字符串组号。
