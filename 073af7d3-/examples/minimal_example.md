# 最小调用示例（示意输出，非正式案例结果）

> 本示例输入输出均为**示例**，仅说明接口与完整流程，不代表平台正式案例结果。

## 输入
同 bench 的 `GOOD` 样例：2 篇带年份文献（R1/2019 机制X、R2/2023 深度学习）、1 条趋势、2 个演化阶段、1 条空白、2 篇代表作、gain 对照声明。文件：`examples/minimal_result.json`。

## 调用
```bash
for c in schema trend_check yearstats quote_check coverage gain_report; do
  python3 scripts/trend_tool.py "$c" examples/minimal_result.json || echo "FAIL $c"
done
```

## 示意输出（节选，标明为示例）
```
schema:      {"ok": true, "trends": 1, "works": 2}
trend_check: {"ok": true, "n_trends": 1, ..., "errors": []}
yearstats:   {"ok": true, "computed_from_records": true, "year_counts": {"2019": 1, "2023": 1},
              "zero_count_years": [2020, 2021, 2022], "topic_stats": {...}, "errors": []}
quote_check: {"ok": true, "citations_checked": 2, "skipped_no_source_text": 0}
coverage:    {"ok": true, "n_stages": 2, "n_works": 2, "uncovered_stages": []}
gain_report: {"ok": true, "computed_skill_traceability": 1.0, "declared_skill_traceability": 1.0,
              "baseline_traceability": 0.5, "delta_gain": 0.5}
```
六项全绿 = 趋势有时间+引用+定位、引文逐字可回原文、年度分布真算支撑、代表作覆盖各阶段、空白有排除证据、增益同输入同权限且声明与重算一致。
