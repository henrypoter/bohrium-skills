# 最小调用示例（合成接口示例，非正式案例结果）

本示例说明接口与完整使用流程。输入与输出均为**合成夹具**，不冒充正式案例结果。

## 输入

- `sample_source.txt`：合成 mini-review 文本（3 页，含 `\f` 分页、`Figure 1.`/`Table 1.` 图注表注段）。
- `assertions_minimal.jsonl`：从该文本拆出的 3 条断言（M001 疗效、M005 机制、M013 图注证据）。

## 调用

```bash
python3 scripts/nanopub_check.py check \
  --assertions examples/assertions_minimal.jsonl \
  --source examples/sample_source.txt \
  --vocab templates/relation_vocab.json \
  --case-id MINIMAL-EXAMPLE \
  --out examples/output
python3 scripts/nanopub_check.py audit --out examples/output --source examples/sample_source.txt
python3 scripts/nanopub_check.py report --out examples/output
```

## 示意输出（示例）

`examples/output/` 是上述命令的真实运行产物（status=success、review 为空）：

- `result.json`：`status=success`，`summary.output_assertions=3`，`evidence_verbatim=3`；
- `evidence.json` 中 M001 的定位（示例）：

```json
{"assertion_id": "M001", "quote": "Dapagliflozin reduced HbA1c by 0.8 percentage points relative to placebo in the DECLARE program.",
 "type": "direct", "ok": true,
 "location": {"page": 1, "paragraph": 2, "sentence": 1, "char_offset": 180}}
```

- M013 的证据带 `"container": {"kind": "figure", "label": "Figure 1"}`，核验范围被限定到图注段，
  定位为第 2 页第 6 段并带 `"container": "Figure 1"`；
- `nanopub.json` 每条含 assertion/evidence/provenance/pubinfo 四层，下游 `json.load` 直接可用；
- `report.md` 五类质量节均为"无"，覆盖节给出逐字率与被引段落。

## 20 条断言样例（可复用题集）

`assertion_samples.jsonl` 覆盖词表全部关系类别（因果/临床/相关/分子/结构/比较/测量），
含否定极性（S011）、条件限定（S012）、图注/表注证据（S013/S019）、词表别名（S017）等形态。
端到端自验：

```bash
python3 scripts/nanopub_check.py check \
  --assertions examples/assertion_samples.jsonl \
  --source examples/sample_source.txt \
  --vocab templates/relation_vocab.json --case-id SAMPLES --out /tmp/samples_out
python3 scripts/nanopub_check.py audit --out /tmp/samples_out --source examples/sample_source.txt
```

bench 最后一项即固化此自验：20 条样例 check 零 review、audit 退出码 0。
