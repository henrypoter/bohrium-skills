# 最小调用示例（示例材料，非正式案例结果）

## 输入：自拟短材料 demo_paper.txt（示例）
```
标题：低温水热法合成ZnO纳米棒及其光催化性能
摘要：针对高温合成能耗高的问题，本文提出90°C低温水热法。XRD(Fig.1)显示产物为纯纤锌矿相；
亚甲基蓝降解实验(Fig.2, Table 1)表明120 min降解率达94%，高于商用P25的81%。
限制：仅验证了单一染料体系(Sec.5)。
```

## 调用
```
python3 scripts/paper2slides.py scaffold plan.json      # 生成骨架后按材料填写
python3 scripts/paper2slides.py lint plan.json --text demo_paper.txt   # 引文/编号/数值/叙事弧/备注分离机检，exit 0 再继续
python3 scripts/paper2slides.py build plan.json /app/output --case /input/case.json [--template t.pptx]
python3 scripts/paper2slides.py render /app/output/deck.pptx /app/output --result /app/output/result.json
python3 scripts/paper2slides.py gain /app/output/result.json [--baseline 基线result.json]  # 增益指标回写+对照
python3 scripts/paper2slides.py selftest /tmp/selftest  # 提交前自测：正向+变异夹具，应 PASS 6/6
python3 bench/bench_run.py                              # 全量 bench：应 15/15 且 exit 0
```

## plan.json 片段（示例）
```json
{"meta": {"title": "低温水热法合成ZnO纳米棒", "max_slides": 5},
 "storyline": {"problem": "高温合成能耗高", "method": "90°C低温水热法",
               "key_results": "120 min降解率94%，优于P25的81%", "limits": "仅验证单一染料体系(Sec.5)"},
 "slides": [
  {"kind": "title", "title": "低温水热法合成ZnO纳米棒及其光催化性能", "bullets": [],
   "notes": "开场：从能耗问题切入，30秒。",
   "evidence": [{"type": "section", "ref": "Title/Abstract", "note": "", "source": "摘要第一句"}]},
  {"kind": "content", "title": "方法：90°C水热法获得纯纤锌矿相ZnO",
   "bullets": ["XRD证实纯纤锌矿相", "合成温度降至90°C"],
   "notes": "强调与传统高温法的能耗对比；被问晶相判据时补充JCPDS卡片号。",
   "evidence": [{"type": "figure", "ref": "Fig.1", "note": "XRD图谱",
                 "source": "Sec.2.1 原文：XRD(Fig.1)显示产物为纯纤锌矿相"}]},
  {"kind": "content", "title": "结果：120 min降解率94%，优于P25的81%",
   "bullets": ["亚甲基蓝120 min降解率94%", "商用P25对照为81%"],
   "notes": "先讲对照设置再报数值；数值与单位逐字来自Table 1。",
   "evidence": [{"type": "figure", "ref": "Fig.2", "note": "降解曲线",
                 "source": "Sec.3.2 原文：亚甲基蓝降解实验(Fig.2, Table 1)表明120 min降解率达94%"},
                {"type": "table", "ref": "Table 1", "note": "降解率数值",
                 "source": "Table 1 原文：高于商用P25的81%"}]}
 ]}
```

## 示意输出（示例）
- /app/output/deck.pptx（3页，可重开编辑，备注含讲稿 + `[页级证据映射]`，正文超长时字号阶梯/截断移备注）
- /app/output/evidence_map.json（4条页级映射，含 source_type/source_ref/source）
- /app/output/checklist_report.json（母版门禁、定量溢出利用率≤100%、PDF页数==幻灯片数、逐页PNG非空）
- /app/output/deck.pdf + slide-*.png（渲染件，供逐页复核）
- /app/output/result.json：status="ok"（无模板/有降级/缺渲染工具时 "partial" 并在 uncertainty/changes 说明）
