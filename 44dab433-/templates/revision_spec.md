# 改稿规格（revision_spec.md）

## 三类多余防御性表达（删除/改写对象）

| 类别 | 定义 | 典型信号 |
|---|---|---|
| strawman | 先把结论扩大到「所有/任何/完全」再郑重否认（原稿从未主张该泛化） | 「这并不意味着…所有…」「虽然不能断言…完全…」 |
| unfounded_doubt | 列出材料**未报告**的干扰因素/混杂，提示读者继续存疑 | 「不能排除…因素」「可能存在…混杂」 |
| vague_hedge | 反复削弱已有发现的空泛退让，无具体材料依据 | 「需要谨慎解读」「有待进一步研究加以确认」「结果仅供参考」 |

判定规则：句子主张的疑虑/限制**材料有明确报告** → 必要限定，不得删；**材料未报告** → 多余设防，可删；拿不准 → 保留并写入 uncertainties。`scan` 只给候选，裁决必须回材料。

## 七类必要限定（保留对象，protected.kind）

| kind | 内容 | 材料依据 |
|---|---|---|
| design_boundary | 非随机设计等关键设计边界 | 必须 material_quote |
| negative_result | 阴性结果（无显著差异/未观察到） | 必须 material_quote |
| reported_limitation | 研究明确报告的限制 | 必须 material_quote |
| data | 数据、样本量、显著性 | 必须 material_quote |
| comparison | 比较对象与对照 | 必须 material_quote |
| future_suggestion | 作者的后续建议 | 建议附 material_quote |
| faithful_translation / locked | 忠实翻译的限定 / 授权外保留文本 | 无需材料（授权依据写入 reason） |

## revision.json 结构

```json
{
  "case_id": "C01",
  "status": "complete | partial | kept",
  "original_text": "完整原稿（逐字）",
  "revised_text": "完整修订稿",
  "edits": [
    {"id": "E1", "action": "delete | rewrite | keep",
     "category": "strawman | unfounded_doubt | vague_hedge | other",
     "target_quote": "原稿逐字片段", "loc": "P2-S1",
     "replacement": "改后文本（仅 rewrite）",
     "reason": "为什么改",
     "material_basis": "not_in_materials | reported | editor_request",
     "material_quote": "材料逐字片段（basis=reported 时必填）", "material_loc": "L0003"}
  ],
  "protected": [
    {"kind": "negative_result", "quote": "原稿逐字片段", "loc": "P3-S1",
     "material_quote": "材料逐字片段", "material_loc": "L0004"}
  ],
  "evidence": [{"material": "record.txt", "loc": "L0003", "quote": "材料逐字片段"}],
  "uncertainties": [],
  "gain": {}
}
```

规则：
- `target_quote`/`quote`/`material_quote` 一律**逐字**（归一化仅折叠空白、统一 µ/μ）。loc 用 `defense_tool.py locate` 实取，禁止手写估算。
- status=kept 仅当对照材料后确认原稿已合适：revised_text 必须与 original_text 一致、edits 为空。
- status=partial 时 uncertainties 必须写明缺什么、为什么。
- 数值、单位、样本量、显著性只许照抄（年份豁免由 verify 处理）。

## 交付物（/app/output）

- `result.json`：case_id、status、result.text（完整修订稿）、result.change_report、evidence、uncertainties、edits、protected、gain。
- `changes.md`：`defense_tool.py report` 生成的主要改动说明（改动清单+保留的必要限定+不确定项）。
- `verify_report.json`：verify 留档（fails/warns/counts）。

## gain 对照块（result.json.gain）

- 公平前提：`same_input/same_permission/same_budget` 均为 true（同案例输入、同工具权限、同预算）。
- 两侧指标：baseline 与 skill 各记 `time_seconds`、`rework_items`（verify fails + uncertainties 条数）、`rewrite_rounds`、`verify_fails`、`edits_declared`。
- delta = baseline − skill，正值为增益；用 `defense_tool.py gain --baseline <dir> --skill <dir> --out gain.json` 计算，`defense_tool.py gain <result.json>` 校验。平台对照以平台结果为准，不虚构基线。
