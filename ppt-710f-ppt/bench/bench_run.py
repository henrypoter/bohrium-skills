#!/usr/bin/env python3
"""read_tool 自测：证据逐字回链、支持度分档、交付校验。"""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "read_tool.py")
PLAN = os.path.join(HERE, "..", "tools", "plan_check.py")
BUILD = os.path.join(HERE, "..", "tools", "pptx_build.py")
DECK = os.path.join(HERE, "..", "tools", "deck_check.py")
TMP = tempfile.mkdtemp()
checks = []


def run(*a):
    r = subprocess.run([sys.executable, TOOL, *a], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:150]}


def run_tool(tool, *a):
    r = subprocess.run([sys.executable, tool, *a], capture_output=True, text=True)
    out = r.stdout.strip()
    try:
        return r.returncode, json.loads(out.splitlines()[-1])
    except Exception:
        return r.returncode, {"raw": out[-200:], "err": r.stderr[-200:]}


def dump(n, o):
    p = os.path.join(TMP, n)
    json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p


def add(n, c, d=""):
    checks.append((n, c, d))


SRC = "我们在45例样本中观察到显著差异。机制研究表明X蛋白起关键作用。方法采用三层网络结构。局限是仅验证小样本。"
srcp = os.path.join(TMP, "src.txt")
open(srcp, "w", encoding="utf-8").write(SRC)

GOOD = {"case_id": "c1", "status": "issues", "material_version": "v1",
        "answers": [{"id": "A1", "question": "样本量?", "answer": "45例", "support": "full",
                     "evidence": [{"quote": "我们在45例样本中观察到显著差异", "location": "结果第1段"}]},
                    {"id": "A2", "question": "机制?", "answer": "X蛋白", "support": "partial",
                     "evidence": [{"quote": "机制研究表明X蛋白起关键作用", "location": "讨论"}]}],
        "gain": {}, "unchecked": [], "sources": [], "uncertainty": [], "change_log": []}

rc, d = run("support_check", dump("g.json", GOOD), "--text", srcp)
add("support正向:引文都在原文", rc == 0 and d.get("ok"), str(d)[:150])

bad = json.loads(json.dumps(GOOD)); bad["answers"][0]["evidence"] = [{"quote": "这句话原文里没有", "location": "x"}]
rc, d = run("support_check", dump("b1.json", bad), "--text", srcp)
add("support变异:引文不在原文被抓", rc == 1 and d.get("quote_not_in_source"), str(d.get("quote_not_in_source"))[:140])

bad = json.loads(json.dumps(GOOD)); bad["answers"][0]["support"] = "high"
rc, d = run("support_check", dump("b2.json", bad), "--text", srcp)
add("support变异:支持度非法被抓", rc == 1 and d.get("missing_support_level"), str(d.get("missing_support_level")))

bad = json.loads(json.dumps(GOOD)); bad["answers"][0]["evidence"] = []
rc, d = run("support_check", dump("b3.json", bad), "--text", srcp)
add("support变异:full无证据被抓", rc == 1 and any("无证据" in e for e in d.get("errors", [])), str(d.get("errors"))[:140])

rc, d = run("support_check", dump("g.json", GOOD))
add("support无原文:仅结构校验零误杀", rc == 0 and d.get("ok"), str(d)[:150])

rc, d = run("schema", dump("g.json", GOOD))
add("schema正向:合规零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:150])

bad = json.loads(json.dumps(GOOD)); bad.pop("material_version")
rc, d = run("schema", dump("b4.json", bad))
add("schema变异:缺material_version->失败", rc == 1, str(d.get("errors"))[:120])

# ========== deck_check / 闭环: plan→check→build→audit→inherit→export→gain ==========
DEMO_PLAN = {
 "meta": {"case_id": "demo", "title": "示例汇报", "audience": "defense",
          "duration_min": 5, "slide_count": 5, "language": "zh"},
 "spine": {"problem": "差异机制不明", "method": "三层网络", "results": "45例显著", "limitations": "小样本"},
 "slides": [
  {"n": 1, "role": "title", "title": "示例汇报", "claim": "X蛋白起关键作用", "bullets": [], "evidence": [],
   "visual": "", "notes": "各位老师好,今天汇报我们的研究工作,大约五分钟讲完。", "time_s": 30},
  {"n": 2, "role": "background", "title": "背景", "claim": "样本差异机制尚不清楚", "bullets": ["问题由来"],
   "evidence": [], "visual": "纯文字",
   "notes": "这个领域长期存在一个问题,观察到的差异背后机制不清楚,我们的工作从这里出发。", "time_s": 60},
  {"n": 3, "role": "method", "title": "方法", "claim": "采用三层网络结构建模", "bullets": ["三层结构"],
   "evidence": [{"ref": "§方法", "locator": "§1 p.1", "quote": "方法采用三层网络结构"}],
   "visual": "Fig.1 结构图",
   "notes": "方法上我们采用了三层网络结构,这样可以在表达能力和计算成本之间取得平衡。", "time_s": 70},
  {"n": 4, "role": "results", "title": "结果", "claim": "45例样本中观察到显著差异", "bullets": ["显著差异"],
   "evidence": [{"ref": "Fig.2", "locator": "§2 p.3", "quote": "我们在45例样本中观察到显著差异"}],
   "visual": "Fig.2 主结果",
   "notes": "最关键的结果在这里,四十五例样本中观察到了显著差异,这与我们的假设一致。", "time_s": 80},
  {"n": 5, "role": "conclusion", "title": "结论", "claim": "X蛋白是关键机制但样本量有限",
   "bullets": ["机制明确", "样本有限"],
   "evidence": [{"ref": "§讨论", "locator": "§4 p.5", "quote": "局限是仅验证小样本"}],
   "visual": "纯文字",
   "notes": "总结一下,X蛋白起关键作用,但目前只验证了小样本,后续会扩大验证范围,谢谢各位。", "time_s": 60}]}
planp = dump("plan.json", DEMO_PLAN)

rc, d = run_tool(PLAN, "check", planp, os.path.join(TMP, "qa.json"), srcp)
add("闭环:plan_check正向零误杀", rc == 0 and "pass" in str(d.get("raw", "pass")), str(d)[:120])

pptx = os.path.join(TMP, "talk.pptx")
rc, d = run_tool(BUILD, "build", planp, pptx)
add("闭环:pptx_build生成成功", rc == 0 and os.path.exists(pptx), str(d)[:120])

rc, d = run_tool(DECK, "audit", pptx)
add("audit正向:合规deck零误杀", rc == 0 and d.get("ok"), str(d)[:150])

over = json.loads(json.dumps(DEMO_PLAN))
over["slides"][3]["bullets"] = ["这是一条非常非常长的要点用来撑爆文本框" * 8] * 6
overp = os.path.join(TMP, "over.pptx")
run_tool(BUILD, "build", dump("plan_over.json", over), overp)
rc, d = run_tool(DECK, "audit", overp)
add("audit变异:文本框溢出必命中", rc == 1 and not d.get("ok"), str(d)[:150])

import zipfile
zin = zipfile.ZipFile(pptx)
broken = os.path.join(TMP, "broken.pptx")
with zipfile.ZipFile(broken, "w", zipfile.ZIP_DEFLATED) as zout:
    for n in zin.namelist():
        if "slideLayout" not in n:
            zout.writestr(n, zin.read(n))
zin.close()
rc, d = run_tool(DECK, "audit", broken)
add("audit变异:版式继承链断裂必命中", rc == 1 and not d.get("ok"), str(d)[:150])

tpl = os.path.join(TMP, "tpl.pptx")
deck_tpl = os.path.join(TMP, "deck_tpl.pptx")
run_tool(BUILD, "build", planp, tpl)
run_tool(BUILD, "build", planp, deck_tpl, "--template", tpl)
rc, d = run_tool(DECK, "inherit", tpl, deck_tpl)
add("inherit正向:模板真实套用", rc == 0 and d.get("ok"), str(d)[:150])

zin = zipfile.ZipFile(tpl)
tpl2 = os.path.join(TMP, "tpl2.pptx")
with zipfile.ZipFile(tpl2, "w", zipfile.ZIP_DEFLATED) as zout:
    for n in zin.namelist():
        b = zin.read(n)
        if n.endswith("slideMaster1.xml"):
            b += b"<!--tampered-->"
        zout.writestr(n, b)
zin.close()
rc, d = run_tool(DECK, "inherit", tpl2, pptx)
add("inherit变异:母版未套用必命中", rc == 1 and not d.get("ok"), str(d)[:150])

good_pdf = os.path.join(TMP, "good.pdf")
open(good_pdf, "wb").write(b"%PDF-1.4\n" + b"1 0 obj<</Type/Page>>endobj\n" * 5 + b"%" * 300)
rc, d = run_tool(DECK, "export_check", pptx, good_pdf)
add("export正向:页数一致零误杀", rc == 0 and d.get("ok"), str(d)[:150])

bad_pdf = os.path.join(TMP, "bad.pdf")
open(bad_pdf, "wb").write(b"%PDF-1.4\n" + b"1 0 obj<</Type/Page>>endobj\n" * 3 + b"%" * 300)
rc, d = run_tool(DECK, "export_check", pptx, bad_pdf)
add("export变异:导出丢页必命中", rc == 1 and not d.get("ok"), str(d)[:150])

BASE = {"case_id": "demo", "status": "pass", "uncertainty": ["x"],
        "answers": [{"question": "q", "answer": "a", "support": "partial", "evidence": []}]}
SKILLR = {"case_id": "demo", "status": "pass", "uncertainty": [],
          "answers": [{"question": "q", "answer": "a", "support": "full",
                       "evidence": [{"quote": "q", "location": "p1"}]},
                      {"question": "q2", "answer": "b", "support": "full",
                       "evidence": [{"quote": "w", "location": "p2"}]}]}
rc, d = run_tool(DECK, "gain", dump("base.json", BASE), dump("skill.json", SKILLR),
                 "--write", os.path.join(TMP, "skill_out.json"))
wrote = json.load(open(os.path.join(TMP, "skill_out.json"), encoding="utf-8")).get("gain", {})
add("gain正向:同输入对照+写入result", rc == 0 and d.get("ok") and wrote.get("command"), str(d)[:150])

badb = dict(BASE); badb["case_id"] = "other"
rc, d = run_tool(DECK, "gain", dump("badb.json", badb), dump("skill.json", SKILLR))
add("gain变异:case_id不一致必拒", rc == 1 and not d.get("ok"), str(d)[:150])

ok = sum(1 for _, c, _ in checks if c)
for n, c, dd in checks:
    print(("PASS" if c else "FAIL"), n, ("| " + dd if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
