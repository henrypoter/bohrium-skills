# 最小调用示例（自备材料，非正式案例）

演示 extract → scan → locate → revision → verify → report 全流程。材料与原稿均为示例自编。

## 0. 准备输入

`materials/record.txt`（研究记录）：

```
研究记录
设计：单中心、非随机分组（按就诊顺序分配），共纳入 96 例患者，干预组 48 例，对照组 48 例。
主要结局：干预组 8 周时评分改善率为 62.5%，对照组为 41.7%（p = 0.01）。
次要结局：两组不良事件发生率无显著差异（干预组 6.3%，对照组 8.3%）。
研究报告的局限：单中心、随访仅 8 周。
作者建议：后续开展多中心随机对照试验。
```

`draft.txt`（原稿，第二段混入三句多余设防）：

```
本研究是一项单中心、非随机分组的对照研究，共纳入 96 例患者。干预组 8 周时评分改善率为 62.5%，对照组为 41.7%（p = 0.01）。

这些结果并不意味着本干预适用于所有患者人群。我们也不能排除某些未测量的生活习惯因素对结果的潜在影响。因此，这些发现需要谨慎解读，仍有待进一步研究加以确认。

两组不良事件发生率无显著差异（干预组 6.3%，对照组 8.3%）。本研究存在局限：单中心、随访仅 8 周。作者建议后续开展多中心随机对照试验。
```

## 1. 材料行号化

```bash
python3 scripts/defense_tool.py extract --src materials --dst work
# → work/record.txt.txt（L0001… 行号）+ materials_index.json
```

## 2. 问题定位

```bash
python3 scripts/defense_tool.py scan --draft draft.txt
```

输出三个候选：P2-S1=strawman、P2-S2=unfounded_doubt、P2-S3=vague_hedge。
回材料裁决：三句的疑虑在 record.txt 中**均无报告** → 删除；非随机设计、62.5%/41.7%、无显著差异、单中心局限、后续建议在材料中**均有报告** → 进 protected 保留。

## 3. 写 revision.json

loc 用工具实取：`python3 scripts/defense_tool.py locate --file draft.txt --quote "这些结果并不意味着本干预适用于所有患者人群。"` → `P2-S1`。

```json
{
  "case_id": "EX-01", "status": "complete",
  "original_text": "<draft.txt 全文>",
  "revised_text": "<删除第二段后的全文>",
  "edits": [
    {"id": "E1", "action": "delete", "category": "strawman",
     "target_quote": "这些结果并不意味着本干预适用于所有患者人群。", "loc": "P2-S1",
     "reason": "原稿从未主张该泛化，先立后驳。", "material_basis": "not_in_materials"},
    {"id": "E2", "action": "delete", "category": "unfounded_doubt",
     "target_quote": "我们也不能排除某些未测量的生活习惯因素对结果的潜在影响。", "loc": "P2-S2",
     "reason": "材料未报告任何生活习惯因素。", "material_basis": "not_in_materials"},
    {"id": "E3", "action": "delete", "category": "vague_hedge",
     "target_quote": "因此，这些发现需要谨慎解读，仍有待进一步研究加以确认。", "loc": "P2-S3",
     "reason": "空泛退让，无材料依据。", "material_basis": "not_in_materials"}
  ],
  "protected": [
    {"kind": "design_boundary", "quote": "本研究是一项单中心、非随机分组的对照研究，共纳入 96 例患者。", "loc": "P1-S1",
     "material_quote": "设计：单中心、非随机分组（按就诊顺序分配），共纳入 96 例患者，干预组 48 例，对照组 48 例。", "material_loc": "L0002"},
    {"kind": "negative_result", "quote": "两组不良事件发生率无显著差异（干预组 6.3%，对照组 8.3%）。", "loc": "P3-S1",
     "material_quote": "次要结局：两组不良事件发生率无显著差异（干预组 6.3%，对照组 8.3%）。", "material_loc": "L0004"},
    {"kind": "reported_limitation", "quote": "本研究存在局限：单中心、随访仅 8 周。", "loc": "P3-S2",
     "material_quote": "研究报告的局限：单中心、随访仅 8 周。", "material_loc": "L0005"},
    {"kind": "future_suggestion", "quote": "作者建议后续开展多中心随机对照试验。", "loc": "P3-S3",
     "material_quote": "作者建议：后续开展多中心随机对照试验。", "material_loc": "L0006"}
  ],
  "evidence": [], "uncertainties": []
}
```

（data 类保留项 P1-S2 同样应登记，此处从简；bench 中有完整五类示例。）

## 4. 改后证据核对 + 改动说明

```bash
python3 scripts/defense_tool.py verify --revision revision.json --materials materials --report verify_report.json
# ok=true，exit 0
python3 scripts/defense_tool.py report --revision revision.json --out changes.md
# → 主要改动说明（改动清单 + 保留的必要限定）
python3 scripts/defense_tool.py schema result.json   # 组装 result.json 后校验契约
```

## 5. 原稿已合适的情况

若 scan 无候选（或候选全部有材料依据）：`status:"kept"`，`revised_text = original_text`，`edits: []`，protected 照常登记。verify 同样通过——保持原样是合法结案，不制造改动。

完整可运行用例见 `bench/bench_run.py`（24 项，含上述正向流程与全部变异场景）。
