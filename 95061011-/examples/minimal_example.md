# 最小调用示例（合成材料，仅说明接口，非正式案例结果）

## 示例输入（合成双文档，模拟工单指定的两篇“论文”）

`/app/work/text/P1.txt`：

```
We synthesized g-C3N4 nanosheets by thermal polymerization.

The degradation of methyl orange (20 mg/L) under visible light reached
92.4% removal in 60 min.
```

`/app/work/text/P2.txt`：

```
TiO2 P25 was used as received.

The pseudo-first-order rate constant for methyl orange (10 mg/L) under
UV light was 0.031 min-1.
```

## 调用步骤

```bash
python3 scripts/index_corpus.py --text-dir /app/work/text --out /app/work/corpus_index.json
# Agent 写 evidence_cards.jsonl / relations.json / case_meta.json（含下方分诊）后：
python3 scripts/intake_audit.py audit --work /app/work
python3 scripts/validate_and_render.py validate --work /app/work
python3 scripts/validate_and_render.py render   --work /app/work
python3 scripts/validate_and_render.py verify   --work /app/work --sample 100 --text-dir /app/work/text
python3 scripts/recheck.py snapshot --work /app/work
python3 scripts/validate_and_render.py result   --work /app/work --out /app/output
# 有同案例基线结果时再算使用增益（写回 /app/work/gain_report.json 后重跑 result 即嵌入）
python3 scripts/gain_report.py gain --baseline /app/work/baseline.json \
    --skill /app/output/result.json --baseline-requests 18 --skill-requests 9 \
    --out /app/work/gain_report.json
```

`index_corpus.py` 现在同时输出句级 ID（`P1::p002::s01`）；`verify` 输出 `verification_log.json`（逐卡判定 + `recheck_command`）；`recheck.py snapshot` 输出 `matrix_snapshot.json`（矩阵指纹 + 材料哈希）。

## 示意 evidence_cards.jsonl

```json
{"source_document_id":"P1","field":"metric_value","value":"92.4","unit":"%","context":"MO 20 mg/L, vis 60 min","paragraph_id":"P1::p002","sentence_id":"P1::p002::s01","quote":"reached 92.4% removal in 60 min","confidence":"direct","value_state":"reported-positive","caliber":{"task":"degradation","metric":"removal rate","unit":"%","object":"MO 20 mg/L","condition":"vis 60 min"}}
{"source_document_id":"P2","field":"metric_value","value":"0.031","unit":"min-1","context":"MO 10 mg/L, UV","paragraph_id":"P2::p002","sentence_id":"P2::p002::s01","quote":"under UV light was 0.031 min-1","confidence":"direct","value_state":"reported-positive","caliber":{"task":"degradation","metric":"rate constant","unit":"min-1","object":"MO 10 mg/L","condition":"UV"}}
```

## 示意 case_meta.json：全部文档先做主题/版本分诊

```json
{"case_id":"synthetic-demo","status":"success","contract_fields":{},"uncertainty":[],"change_records":[],
 "document_assessments":[
  {"source_document_id":"P1","relevance":"relevant","version_state":"selected"},
  {"source_document_id":"P2","relevance":"relevant","version_state":"selected"}],
 "visual_gaps":[]}
```

## 示意 relations.json：口径不同 → noncomparable + 阻断维度

```json
[{"dimension":"metric","relation":"noncomparable","documents":["P1","P2"],"blocking_dims":["metric","unit","condition"],"explanation":"P1 去除率%（可见光），P2 速率常数 min-1（UV），metric/unit/condition 口径不同，禁合并","evidence":[{"source_document_id":"P1","paragraph_id":"P1::p002"},{"source_document_id":"P2","paragraph_id":"P2::p002"}]}]
```

若错标为 `comparable`，validate 记 issue `... forced merge?`（告警 exit 0，不阻断），矩阵出现【问题与告警】表，result.json 的 validation_issues 可复核。

## 示意输出

- 矩阵 metric_value 行：P1 格 `92.4 % (MO 20 mg/L, 可见光 60 min) [P1::p002 / P1::p002::s01]`，P2 格 `0.031 min-1 (MO 10 mg/L, UV) [P2::p002 / P2::p002::s01]`；
- 覆盖度报告：P2 的 main_conclusion 等字段标 NR；gaps 含 unreported 记录；coverage.per_document 给出每篇覆盖率；
- `verification_log.json`：`cards_checked=2, cards_failed=0, recheck_rate=100.0`，含可复跑 `recheck_command`；
- `matrix_snapshot.json`：`filled_cells=2, ungrounded_cards=0`，每格带 `cell_sha/quote_sha/locator/sentence_id`（见下）；
- result.json 的 `traceability`：`{"paragraph_located": 2, "sentence_located": 2, "cards_total": 2}`；`gain.state` 未跑对照时为 `not_measured`；
- 合成示例 status="success"；真实案例若 PDF 解析失败则为 partial 并在 status_reason 说明。

## 示意增量复用（新加第 3 篇 P3）

```bash
python3 scripts/recheck.py snapshot --work /app/work --out /tmp/after.json
python3 scripts/recheck.py diff --before /app/work/matrix_snapshot.json --after /tmp/after.json
# 输出：new_documents=["P3"]，cells_added=["metric_value::P3"]，cells_unchanged=2，
#       verdict="incremental_update_ok"——旧两列逐格复用，只抽 P3 列。
```

## 示意 gain 对照（合成，非正式评分）

```json
{"state":"measured","verdict":"quality_gain_observed",
 "metrics":{"per_metric":[{"metric":"sentence_located","baseline":0,"skill":2,"verdict":"better"},
            {"metric":"hard_errors","baseline":1,"skill":0,"verdict":"better"}],"better":2,"worse":0,"unknown":0},
 "efficiency":{"model_requests":{"baseline":18,"skill":9,"delta":-9,"verdict":"better"}},
 "compute_command":"python3 scripts/gain_report.py gain --baseline ... --skill ... --baseline-requests 18 --skill-requests 9"}
```
