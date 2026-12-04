# 最小调用示例（自拟短材料，仅演示接口；非正式案例结果）

## 1. 示例输入

`materials/record.txt`（研究记录）：

```
研究记录 2024-06-01
本研究纳入 n = 120 例受试者，随机分为干预组与对照组（各 60 例）。
主要终点：8 周时干预组评分较基线下降 5.2 分，对照组下降 1.8 分（p = 0.01）。
次要终点炎症指标未见组间差异（阴性结果）。
研究为单中心设计，随访期 8 周。
```

`materials/outline.txt`（讨论提纲，来源状态已标注）：

```
讨论提纲（合作者提供，来源状态已标注）
[已核实] 主要终点结果与单中心设计边界
[待核实] 会不会还有别的因素影响评分
[建议] 未来开展多中心、延长随访的研究
```

## 2. 调用步骤

```bash
python3 scripts/discussion_tool.py extract --src materials --dst /app/work
# -> numbered/record.txt（L0001 行号）+ materials_index.json（outline.txt 标 outline? 提示）

# 撰写 draft.json（提纲登记 + 段落绑定证据），随后：
python3 scripts/discussion_tool.py check --draft /app/work/draft.json \
    --report /app/output/check_report.json --materials /app/work
python3 scripts/discussion_tool.py build --draft /app/work/draft.json --outdir /app/output
```

## 3. 示例 draft.json（示意，非正式案例）

```json
{
 "meta": {"case_id": "DEMO-C01", "status": "complete"},
 "title": "讨论", "style": {"tone": "学术中文", "word_range": [50, 500], "scope": "仅讨论部分"},
 "outline_register": [
  {"item_id": "o1", "text": "[已核实] 主要终点结果与单中心设计边界",
   "source_status": "verified", "disposition": "boundary",
   "evidence": {"material": "record.txt", "loc": "L0005-L0005",
                "quote": "研究为单中心设计，随访期 8 周。"}},
  {"item_id": "o2", "text": "[待核实] 会不会还有别的因素影响评分",
   "source_status": "unverified", "disposition": "open_question",
   "justification": "材料未报告其他因素，保留为待核实问题，不写成缺陷。"},
  {"item_id": "o3", "text": "[建议] 未来开展多中心、延长随访的研究",
   "source_status": "recommendation", "disposition": "future_work"}],
 "paragraphs": [
  {"id": "p1", "kind": "finding",
   "text": "本研究显示，8 周干预后干预组评分较基线下降 5.2 分，对照组下降 1.8 分（p = 0.01），组间差异明确。",
   "outline_refs": ["o1"],
   "evidence": [{"material": "record.txt", "loc": "L0003-L0003",
                 "quote": "8 周时干预组评分较基线下降 5.2 分，对照组下降 1.8 分（p = 0.01）"}]},
  {"id": "p2", "kind": "negative_result",
   "text": "次要终点炎症指标未见组间差异，该阴性结果提示干预作用可能集中于症状评分层面。",
   "evidence": [{"material": "record.txt", "loc": "L0004-L0004",
                 "quote": "次要终点炎症指标未见组间差异（阴性结果）。"}]},
  {"id": "p3", "kind": "limitation",
   "text": "本研究为单中心设计、随访期 8 周，结论向其他中心与更长随访期的外推存在局限。",
   "evidence": [{"material": "record.txt", "loc": "L0005-L0005",
                 "quote": "研究为单中心设计，随访期 8 周。"}]},
  {"id": "p4", "kind": "future",
   "text": "未来研究可采用多中心设计并延长随访，以检验结论的稳健性。", "evidence": []}],
 "sources": ["record.txt", "outline.txt"],
 "uncertainty": [], "human_review": [], "change_log": []}
```

## 4. 预期行为（示意）

- `check` 退出码 0：`o2` 保持 open_question 未被写成缺陷；`p3` 的“局限”属必要限定（limitation + 证据），不误杀。
- 若把 `o2` 的 disposition 改成 `limitation`，check 报 fail「待核实提纲被写成既定事实/缺陷」。
- 若新增一段无证据的“本研究不能排除其他因素的干扰”，check 报 fail「无依据防御性表达」。
- `build` 产出 `discussion.md`（仅标题 + 四段正文，无来源表/自评表）、`readback_report.json`（p3 记 `kept_necessary`）、`result.json`（case_id=DEMO-C01）。
