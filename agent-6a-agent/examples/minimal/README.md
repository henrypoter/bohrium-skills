# 最小调用示例（合成数据，接口示意，**非正式案例答案**）

一条完整五段链：9 行合成强度数据（含 1 行完全重复、1 行缺失、1 行超界高值 55.9）。

```bash
cd examples/minimal
T=../../scripts/pipeline_tool.py
python3 $T profile sample_data.csv > profile.json            # 1 导入画像
python3 $T impact rules.json --input sample_data.csv \
  --out cleaned.csv --log impact_log.json                    # 2 清洗+影响留痕
python3 $T stats stats_spec.json --csv cleaned.csv > stats.json          # 3 统计
python3 $T chart figure_spec.json --csv cleaned.csv > figure_audit.json  # 4 图表回算
python3 $T backfill report_template.md --stats stats.json \
  --out report.md --audit backfill_audit.json                # 5 数字回填
python3 $T pipeline pipeline_manifest.json                   # 五段闭环校验
```

示意输出（`report.md`，由 backfill 从 stats.json 同源回填，**示例**）：

```text
样本 7 行；strength 均值 36.68333333，sd 3.381961955；
Welch t=-5.225656107，p=0.006501737771；Levene p=0.8931072761。
```

本目录 `pipeline_manifest.json` 与 `*.json` 产物为按上述命令实际生成的示意输出；
文件一旦被编辑，SHA-256 即失效，重跑命令后用新哈希更新 manifest 再跑 `pipeline`。
规则口径：完全重复删 1 行（保留依据见 impact_log.json），strength>50 判超界删 1 行，缺失只标记不填补。
