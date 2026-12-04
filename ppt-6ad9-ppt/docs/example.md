# 最小调用示例（自拟材料，全部产物均为示例，非正式案例结果）

场景（**示例**）：/input 给了 3 页起始 deck `demo.pptx`（正文页、图文页、表格页，页脚为静态"第 N 页 / 共 M 页"）与任务"把图文页标题写成断言式结论、换掉 Fig.2 图、修正表格里的数字、删掉多余一页，总页数 ≤3"。

```bash
S=/skills/weekly-skill   # Skill 安装目录; W=/app/work; O=/app/output
# 0) 造示例 deck（正式运行时此步由 /input 提供，此处仅为演示）
python3 - <<'EOF'
from pptx import Presentation
from pptx.util import Inches, Pt
p = Presentation(); L = p.slide_layouts
s = p.slides.add_slide(L[1]); s.shapes.title.text = "示例: 催化剂筛选"
s.placeholders[1].text = "旧要点1\n旧要点2\n旧要点3\n旧要点4\n旧要点5"
s = p.slides.add_slide(L[8]); s.shapes.title.text = "旧标题"
s.placeholders[1].insert_picture("/tmp/fig_old.png"); s.placeholders[2].text = "Fig.2 旧图注"
s = p.slides.add_slide(L[5]); s.shapes.title.text = "数据"
t = s.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(5), Inches(1.5)).table
t.cell(0, 0).text = "样品"; t.cell(0, 1).text = "TOF"; t.cell(1, 0).text = "对照"; t.cell(1, 1).text = "1.0"
for i, sl in enumerate(p.slides, 1):
    b = sl.shapes.add_textbox(Inches(8), Inches(6.7), Inches(1.4), Inches(0.3))
    b.text_frame.text = "第 %d 页 / 共 %d 页" % (i, len(p.slides))
p.save("/tmp/demo.pptx")
EOF
# 1) 检视 + 结果骨架
python3 $S/scripts/deck_tool.py inspect /tmp/demo.pptx $W/deck_map.json
python3 $S/scripts/result_tool.py init-result /input/case.json $O/result.json
# 1b) 原文取字（正式运行时来自 pdftotext；此处示例）
printf '初代催化剂 TOF 为 1.0，改性后提升至 2.3，稳定性 100 h 内无衰减。局限：仅实验室规模。\n' > $W/paper.txt
# 2) Agent 写 edit_plan.json（示例内容；op_id 字典序执行，slide=该 op 执行前页码）
cat > $W/edit_plan.json <<'EOF'
{"meta": {"case_id": "demo", "source_deck": "/tmp/demo.pptx", "max_slides": 4},
 "ops": [
  {"op_id": "01", "op": "set_title", "slide": 2, "text": "结论：TOF 提升 2.3 倍（Fig.2）"},
  {"op_id": "02", "op": "set_body", "slide": 1, "ph_idx": 1,
   "bullets": [["TOF 提升 2.3 倍（Fig.2）", 0], ["稳定性 100 h（Table 1）", 0],
               ["2.3 倍即 1.0→2.3", 1], ["局限: 仅实验室规模", 1]],
   "evidence": [{"ref": "Fig.2", "locator": "§3 p.4", "quote": "改性后提升至 2.3"},
                {"ref": "Table 1", "locator": "§3 p.5", "quote": "稳定性 100 h 内无衰减"}]},
  {"op_id": "03", "op": "set_notes", "slide": 1, "mode": "append",
   "text": "先讲性能提升，再讲稳定性，最后主动交代局限。"},
  {"op_id": "04", "op": "replace_text", "slide": 1, "ph_idx": 1, "find": "2.3 倍", "replace": "2.3×"},
  {"op_id": "05", "op": "set_image", "slide": 2, "ph_idx": 1, "image": "/tmp/fig_new.png"},
  {"op_id": "06", "op": "set_table", "slide": 3, "shape": 1,
   "cells": [{"r": 1, "c": 1, "text": "2.3"}],
   "derived": [{"value": "1.3", "expr": "2.3-1.0"}],
   "evidence": [{"ref": "Table 1", "locator": "§3 p.5", "quote": "初代催化剂 TOF 为 1.0"}]},
  {"op_id": "07", "op": "delete_slide", "slide": 3}]}
EOF
# 3) 校验（证据定位/页数/密度/溢出/素材）
python3 $S/scripts/result_tool.py check $W/edit_plan.json $W/check_report.json
python3 $S/scripts/deck_tool.py lint $W/edit_plan.json $W/deck_map.json $W/lint_report.json
# 3b) 证据三关: 引文逐字回原文 / 定位含锚点 / 数字逐字或 derived 真算
python3 $S/scripts/evidence_tool.py verify $W/edit_plan.json --text $W/paper.txt --out $W/verify_report.json
# 4) 幂等应用（从原始 deck 重放 + 母版字节门禁 + 页码联动）
python3 $S/scripts/deck_tool.py apply $W/edit_plan.json /tmp/demo.pptx $O/deck.pptx $O/change_log.json
# 5) 成稿审计 + 真实渲染回归（PDF 页数==幻灯片数、逐页 PNG 非空、比例/页码/字体）
python3 $S/scripts/deck_tool.py audit $W/edit_plan.json $O/deck.pptx $O/audit_report.json --render
# 6) 增益对照（同一套规则测双侧, 缺侧记 unknown 不编造）
python3 $S/scripts/gain_tool.py measure /tmp/base_deck.pptx $W/base_metrics.json --text $W/paper.txt --template /tmp/demo.pptx
python3 $S/scripts/gain_tool.py measure $O/deck.pptx $W/skill_metrics.json --evidence $O/evidence_map.json --text $W/paper.txt --pdf $O/deck.pdf --png-glob "$O/preview-*.png" --template /tmp/demo.pptx
python3 $S/scripts/gain_tool.py compare --base $W/base_metrics.json --skill $W/skill_metrics.json --out $O/gain.json --control $W/control.json
python3 $S/scripts/gain_tool.py inject --result $O/result.json --gain $O/gain.json
# 7) 自测（改动脚本后）
python3 $S/scripts/selftest.py --render
python3 $S/bench/bench_run.py --render
```

示意 change_log.json 片段（**示例**）：

```json
{"ops_total": 7, "ops_applied": 7, "dst_sha1": "ebb1cd743f5e…",
 "entries": [{"op_id": "05", "op": "set_image", "status": "applied",
              "before": {"preview": "img1061B crop[0.0, 0.0, 0.0, 0.0] dev0.0"},
              "after": {"preview": "img 480x270 crop[0.0, 0.125, 0.0, 0.125] dev0.000"}},
             {"op_id": "04", "op": "replace_text", "status": "applied", "hits": 1, "replace_mode": "run"},
             {"op_id": "06", "op": "set_table", "status": "applied", "cells_changed": 1}],
 "pagenum_sync": {"slides": 2, "updated": [[1, "TextBox 3", "第 1 页 / 共 3 页", "第 1 页 / 共 2 页"]]},
 "master_guard": {"violations": [], "added_parts": ["ppt/theme/theme2.xml"], "removed_parts": []},
 "master_guard_ok": true}
```

示意 result.json（**示例**，字段名以实际 case.json 的 output_contract 为准）：

```json
{"case_id": "demo", "status": "success",
 "output": {"editable_deck": "deck.pptx", "evidence_map": "evidence_map.json",
            "render_previews": ["deck.pdf", "preview-1.png"], "change_records": "change_log.json"},
 "sources": ["/tmp/demo.pptx", "/tmp/paper.pdf"],
 "uncertainties": ["主题字体 Calibri 缺失, 渲染以替代字体呈现"],
 "change_log": ["见 change_log.json: 7/7 ops applied; master_guard OK; 页码联动 2 处"],
 "gain": {"score_base": 41.2, "score_skill": 88.9, "score_delta": 47.7, "wins": 7, "losses": 0,
          "unknown_metrics": ["render_ok"], "self_claim_check": "ok",
          "control_conditions": {"same_input": true, "same_template": true, "same_permissions": true},
          "computation_commands": ["python3 $SKILL/scripts/gain_tool.py measure ... (见 compare 报告)"]}}
```

示意 verify 报告（**示例**）——三关各自拦截什么：

```json
{"ok": false, "checked_quotes": 6, "checked_numbers": 14, "derived_ok": 1,
 "fails": [{"type": "quote_not_in_source", "where": "op 02", "quote": "改性后提升到约 2.3"},
           {"type": "locator_imprecise", "where": "op 06", "locator": "结果部分"},
           {"type": "number_not_in_source", "where": "op 02", "token": "88.9"},
           {"type": "derived_mismatch", "where": "op 06", "claimed": 1.5, "computed": 1.3}]}
```

`quote_not_in_source`=引文被改写/凭记忆；`locator_imprecise`=没定位到句或字段；`number_not_in_source`=页面数字在原文找不到；`derived_*`=派生计算不诚实。修 plan 重放直到 ok=true。
