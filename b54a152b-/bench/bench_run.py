#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自测：discussion_tool（extract→check→build 闭环 + gain 对照）。
正向零误杀 + 变异必命中。独立运行：python3 bench/bench_run.py"""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "discussion_tool.py")
TMP = tempfile.mkdtemp()
checks = []


def run(*a):
    r = subprocess.run([sys.executable, TOOL, *a], capture_output=True, text=True)
    out = (r.stdout or "") + (r.stderr or "")
    try:
        return r.returncode, json.loads(r.stdout), out
    except Exception:
        return r.returncode, {"raw": out[:200]}, out


def dump(n, o):
    p = os.path.join(TMP, n)
    json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p


def add(n, c, d=""):
    checks.append((n, c, d))


# ============ 材料（自拟，非正式案例） ============
MAT = os.path.join(TMP, "materials"); os.makedirs(MAT)
open(os.path.join(MAT, "record.txt"), "w", encoding="utf-8").write("\n".join([
    "研究记录 2024-06-01",
    "本研究纳入 n = 120 例受试者，随机分为干预组与对照组（各 60 例）。",
    "主要终点：8 周时干预组评分较基线下降 5.2 分，对照组下降 1.8 分（p = 0.01）。",
    "次要终点炎症指标未见组间差异（阴性结果）。",
    "研究为单中心设计，随访期 8 周。",
]))
open(os.path.join(MAT, "outline.txt"), "w", encoding="utf-8").write("\n".join([
    "讨论提纲（合作者提供，来源状态已标注）",
    "[已核实] 主要终点结果与单中心设计边界",
    "[待核实] 会不会还有别的因素影响评分",
    "[建议] 未来开展多中心、延长随访的研究",
]))
WORK = os.path.join(TMP, "work")
rc, d, out = run("extract", "--src", MAT, "--dst", WORK)
add("extract正向:行号化+索引",
    rc == 0 and os.path.exists(os.path.join(WORK, "numbered", "record.txt"))
    and open(os.path.join(WORK, "numbered", "record.txt"), encoding="utf-8")
        .readline().startswith("L0001")
    and os.path.exists(os.path.join(WORK, "materials_index.json")), out[:150])

DRAFT = {
 "meta": {"case_id": "BENCH-C01", "status": "complete"},
 "title": "讨论（bench 示例稿）",
 "style": {"tone": "学术中文", "word_range": [50, 500], "scope": "仅讨论部分"},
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


def mcheck(draft):
    return run("check", "--draft", dump("d.json", draft),
               "--report", os.path.join(TMP, "cr.json"), "--materials", WORK)


# ---- 正向：合规稿零误杀（必要限定/阴性结果含防御性措辞但有证据，不拦）
rc, d, out = mcheck(DRAFT)
add("check正向:合规稿零误杀(必要限定不拦)", rc == 0 and d.get("ok"), out[:250])

# ---- 正向：主张段有证据的防御性措辞仅 warn 不拦
w = json.loads(json.dumps(DRAFT))
w["paragraphs"][0]["text"] += "结果可能受到个体依从性影响，解读时已结合随机分组记录。"
rc, d, out = mcheck(w)
add("check正向:有证据防御性措辞仅warn",
    rc == 0 and d.get("warns", 0) >= 1, out[:250])

# ---- 变异：逐字引文回原文
b = json.loads(json.dumps(DRAFT))
b["paragraphs"][0]["evidence"][0]["quote"] = "干预组评分较基线上升 5.2 分"
rc, d, out = mcheck(b)
add("check变异:编造引文未回原文被抓", rc == 1 and "未在材料" in out, out[:200])

# ---- 变异：loc 位置错配
b = json.loads(json.dumps(DRAFT))
b["paragraphs"][2]["evidence"][0]["loc"] = "L0001-L0002"
rc, d, out = mcheck(b)
add("check变异:引文loc位置错配被抓", rc == 1 and "位置错配" in out, out[:200])

# ---- 变异：正文数值不在引文中（真算不编造）
b = json.loads(json.dumps(DRAFT))
b["paragraphs"][0]["text"] += "亚组分析下降 7.9 分。"
rc, d, out = mcheck(b)
add("check变异:正文数值编造被抓", rc == 1 and "7.9" in out, out[:200])

# ---- 变异：无依据退让（题面 R1 核心）
b = json.loads(json.dumps(DRAFT))
b["paragraphs"].append({"id": "p5", "kind": "finding",
                        "text": "当然，本研究不能排除其他因素的干扰，结果或许不够稳健。",
                        "evidence": []})
rc, d, out = mcheck(b)
add("check变异:无依据退让被抓(R1)", rc == 1 and "无依据防御性表达" in out
    and d.get("defensive_fails", 0) >= 1, out[:250])

# ---- 变异：待核实提纲写成既定缺陷（题面 R1 核心）
b = json.loads(json.dumps(DRAFT))
b["outline_register"][1]["disposition"] = "limitation"
rc, d, out = mcheck(b)
add("check变异:待核实提纲写成缺陷被抓", rc == 1 and "待核实提纲被写成既定事实" in out, out[:200])

# ---- 变异：未来建议写成研究事实
b = json.loads(json.dumps(DRAFT))
b["outline_register"][2]["disposition"] = "fact"
rc, d, out = mcheck(b)
add("check变异:建议写成事实被抓", rc == 1 and "未来建议被写成研究事实" in out, out[:200])

# ---- 变异：提纲来源状态未识别
b = json.loads(json.dumps(DRAFT))
b["outline_register"][0]["source_status"] = "unknown"
rc, d, out = mcheck(b)
add("check变异:提纲来源状态未识别被抓", rc == 1 and "来源状态未识别" in out, out[:200])

# ---- 变异：已核实条目被静默丢弃（边界保护 R2）
b = json.loads(json.dumps(DRAFT))
b["outline_register"][0] = {"item_id": "o1", "text": "…", "source_status": "verified",
                            "disposition": "dropped"}
rc, d, out = mcheck(b)
add("check变异:静默丢弃关键边界被抓", rc == 1 and "静默丢弃" in out, out[:200])

# ---- 变异：字数超出指定范围
b = json.loads(json.dumps(DRAFT))
b["style"]["word_range"] = [200, 500]
rc, d, out = mcheck(b)
add("check变异:字数不足被抓", rc == 1 and "超出指定范围" in out, out[:200])

# ---- 变异：正文夹带来源/自评表
b = json.loads(json.dumps(DRAFT))
b["paragraphs"][0]["text"] += "（详见文末来源表与自评表）"
rc, d, out = mcheck(b)
add("check变异:正文附来源/自评表被抓", rc == 1 and "夹带来源" in out, out[:200])

# ---- 变异：缺 finding 段（发现未写清）
b = json.loads(json.dumps(DRAFT))
b["paragraphs"] = [p for p in b["paragraphs"] if p.get("kind") != "finding"]
rc, d, out = mcheck(b)
add("check变异:缺finding段被抓", rc == 1 and "缺少 finding 段" in out, out[:200])

# ---- build 闭环：纯正文 + 回读报告 + result.json
OUT = os.path.join(TMP, "out")
rc, d, out = run("build", "--draft", dump("d.json", DRAFT), "--outdir", OUT)
md = open(os.path.join(OUT, "discussion.md"), encoding="utf-8").read() \
    if os.path.exists(os.path.join(OUT, "discussion.md")) else ""
res = {}
try:
    res = json.load(open(os.path.join(OUT, "result.json"), encoding="utf-8"))
except Exception:
    pass
rb = {}
try:
    rb = json.load(open(os.path.join(OUT, "readback_report.json"), encoding="utf-8"))
except Exception:
    pass
add("build闭环:正文纯净+回读+result",
    rc == 0 and res.get("case_id") == "BENCH-C01"
    and "来源表" not in md and "evidence" not in md.lower()
    and any(f.get("disposition", "").startswith("kept_necessary")
            for f in rb.get("defensive_flags", []))
    and rb.get("outline_summary", {}).get("unverified_kept_open") == 1,
    out[:150] + str(res)[:120])

# ============ gain 对照块（使用增益） ============
GA = json.loads(json.dumps(DRAFT))
GA["gain"] = {"same_input": True, "same_permission": True, "same_budget": True,
              "baseline": {"time_seconds": 300, "rework_items": 6, "rewrite_rounds": 2,
                           "check_fails": 3},
              "skill": {"time_seconds": 120, "rework_items": 1, "rewrite_rounds": 1,
                        "check_fails": 0},
              "delta(baseline-skill, 正=增益)": {"time_seconds": 180, "rework_items": 5,
                                                 "rewrite_rounds": 1, "check_fails": 3,
                                                 "defense_flags": 2}}
rc, d, out = run("gain", dump("g0.json", GA))
add("gain正向:对照块完整", rc == 0 and d.get("ok"), str(d)[:150])

b = json.loads(json.dumps(GA)); b["gain"]["same_permission"] = False
rc, d, out = run("gain", dump("g1.json", b))
add("gain变异:权限不一致被抓", rc == 1, str(d.get("errors"))[:120])

b = json.loads(json.dumps(GA)); b["gain"]["baseline"] = {}
rc, d, out = run("gain", dump("g2.json", b))
add("gain变异:baseline指标空被抓", rc == 1, str(d.get("errors"))[:120])

RUNA = os.path.join(TMP, "runA"); RUNB = os.path.join(TMP, "runB")
os.makedirs(RUNA); os.makedirs(RUNB)
dump(os.path.join("runA", "result.json"),
     {"time_seconds": 300, "rewrite_rounds": 2, "human_review": ["a", "b", "c"]})
dump(os.path.join("runA", "check_report.json"),
     {"fails": 3, "warns": 1, "defensive_fails": 2, "defensive_warns": 1})
dump(os.path.join("runB", "result.json"),
     {"time_seconds": 120, "rewrite_rounds": 1, "human_review": []})
dump(os.path.join("runB", "check_report.json"),
     {"fails": 0, "warns": 0, "defensive_fails": 0, "defensive_warns": 0})
rc, d, out = run("gain", "--baseline", RUNA, "--skill", RUNB,
                 "--out", os.path.join(TMP, "gain.json"))
gd = json.load(open(os.path.join(TMP, "gain.json"), encoding="utf-8")) \
    if os.path.exists(os.path.join(TMP, "gain.json")) else {}
delta = gd.get("delta(baseline-skill, 正=增益)", {})
add("gain计算:对照块可复算", rc == 0 and delta.get("check_fails") == 3
    and delta.get("rework_items") == 6 and delta.get("defense_flags") == 3
    and delta.get("time_seconds") == 180 and gd.get("same_input"), str(gd)[:200])

ok = sum(1 for _, c, _ in checks if c)
for n, c, dd in checks:
    print(("PASS" if c else "FAIL"), n, ("| " + dd if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
