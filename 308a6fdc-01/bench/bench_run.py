#!/usr/bin/env python3
"""自测：write_tool（论断-引用回路/结构/交付/引用审计/gain 对照）
+ manuscript_tool（extract→check→build 闭环；逐字引文回原文、loc 定位、真算不编造）。"""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "write_tool.py")
MTOOL = os.path.join(HERE, "..", "scripts", "manuscript_tool.py")
TMP = tempfile.mkdtemp()
checks = []


def run(*a):
    r = subprocess.run([sys.executable, TOOL, *a], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:150]}


def dump(n, o):
    p = os.path.join(TMP, n)
    json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p


def add(n, c, d=""):
    checks.append((n, c, d))


GOOD = {"case_id": "c1", "status": "issues", "draft_version": "v1.0",
        "required_sections": ["introduction", "methods", "results", "references"],
        "sections": [
            {"id": "introduction", "content": "背景",
             "claims": [{"id": "cl1", "text": "该机制在 2020 年被报道",
                         "citations": [{"ref_id": "r1", "location": "引言"}]}]},
            {"id": "methods", "content": "方法", "claims": []},
            {"id": "results", "content": "结果",
             "claims": [{"id": "cl2", "text": "样本量 n=45",
                         "citations": [{"ref_id": "r2", "location": "表1"}]}]},
            {"id": "references", "content": "refs", "claims": []}],
        "references": [{"ref_id": "r1", "title": "Paper A", "doi": "10.1/a"},
                       {"ref_id": "r2", "title": "Paper B", "doi": "10.1/b"}],
        "gain": {}, "unchecked": [], "sources": [], "uncertainty": [], "change_log": []}

rc, d = run("claim_check", dump("g.json", GOOD))
add("claim正向:论断引用闭合", rc == 0 and d.get("ok"), str(d)[:150])

bad = json.loads(json.dumps(GOOD)); bad["sections"][2]["claims"] = [{"id": "cl3", "text": "样本量 n=45"}]
rc, d = run("claim_check", dump("b1.json", bad))
add("claim变异:数值论断无引用被抓", rc == 1 and d.get("numeric_claims_without_citation"), str(d.get("numeric_claims_without_citation"))[:140])

bad = json.loads(json.dumps(GOOD)); bad["sections"][0]["claims"][0]["citations"] = [{"ref_id": "r9", "location": "p1"}]
rc, d = run("claim_check", dump("b2.json", bad))
add("claim变异:悬空引用被抓", rc == 1 and d.get("dangling_citations"), str(d.get("dangling_citations"))[:120])

bad = json.loads(json.dumps(GOOD)); bad["sections"][0]["claims"][0]["citations"] = []
rc, d = run("claim_check", dump("b3.json", bad))
add("claim变异:论断无引用被抓", rc == 1 and d.get("uncited_claims"), str(d.get("uncited_claims"))[:120])

rc, d = run("structure", dump("g.json", GOOD))
add("structure正向:章节完整", rc == 0 and d.get("ok"), str(d)[:150])

bad = json.loads(json.dumps(GOOD)); bad["sections"] = [s for s in bad["sections"] if s["id"] != "methods"]
rc, d = run("structure", dump("b4.json", bad))
add("structure变异:缺章节被抓", rc == 1 and "methods" in d.get("missing_sections", []), str(d.get("missing_sections")))

bad = json.loads(json.dumps(GOOD)); bad["sections"][1]["content"] = "   "
rc, d = run("structure", dump("b5.json", bad))
add("structure变异:空章节被抓", rc == 1 and d.get("empty_sections"), str(d.get("empty_sections")))

rc, d = run("schema", dump("g.json", GOOD))
add("schema正向:合规零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:150])

bad = json.loads(json.dumps(GOOD)); bad.pop("draft_version")
rc, d = run("schema", dump("b6.json", bad))
add("schema变异:缺draft_version->失败", rc == 1, str(d.get("errors"))[:120])

# ============ cite_audit（引用管理：元数据/装饰性/过度/错配） ============
AUDIT = json.loads(json.dumps(GOOD))
AUDIT["references"] = [
    {"ref_id": "r1", "title": "Paper A", "authors": "Smith J", "year": "2020",
     "journal": "J Test Biol", "volume": "12", "doi": "10.1000/xyz123"},
    {"ref_id": "r2", "title": "Paper B", "authors": "Lee K", "year": "2021",
     "journal": "Nat Demo", "volume": "3", "doi": "10.1000/abc456"}]
rc, d = run("cite_audit", dump("a0.json", AUDIT))
add("cite正向:元数据齐备零误杀", rc == 0 and d.get("ok"), str(d)[:150])

bad = json.loads(json.dumps(AUDIT)); bad["references"][0] = {"ref_id": "r1", "title": "Paper A"}
rc, d = run("cite_audit", dump("a1.json", bad))
add("cite变异:缺作者/年份/期刊被抓", rc == 1 and d.get("incomplete_metadata"), str(d.get("incomplete_metadata"))[:120])

bad = json.loads(json.dumps(AUDIT)); bad["references"][0]["doi"] = "xyz-not-a-doi"
rc, d = run("cite_audit", dump("a2.json", bad))
add("cite变异:DOI格式错误被抓", rc == 1 and d.get("bad_doi"), str(d.get("bad_doi"))[:120])

bad = json.loads(json.dumps(AUDIT))
bad["references"].append({"ref_id": "r9", "title": "Paper C", "authors": "Wang", "year": "2019",
                          "journal": "J X", "doi": "10.1000/c9"})
rc, d = run("cite_audit", dump("a3.json", bad))
add("cite变异:装饰性引用被标记(warn不拦)", rc == 0 and d.get("decorative_citations(warn)") == ["r9"], str(d)[:150])

# ============ gain（同输入同权限对照：校验 + 计算） ============
GA = json.loads(json.dumps(GOOD))
GA["gain"] = {"same_input": True, "same_permission": True, "same_budget": True,
              "baseline": {"time_seconds": 300, "rework_items": 5, "rewrite_rounds": 2, "check_fails": 3},
              "skill": {"time_seconds": 120, "rework_items": 1, "rewrite_rounds": 1, "check_fails": 0},
              "delta(baseline-skill, 正=增益)": {"time_seconds": 180, "rework_items": 4,
                                                 "rewrite_rounds": 1, "check_fails": 3}}
rc, d = run("gain", dump("g0.json", GA))
add("gain正向:对照块完整", rc == 0 and d.get("ok"), str(d)[:150])

bad = json.loads(json.dumps(GA)); bad["gain"]["same_permission"] = False
rc, d = run("gain", dump("g1.json", bad))
add("gain变异:权限不一致被抓", rc == 1, str(d.get("errors"))[:120])

bad = json.loads(json.dumps(GA)); bad["gain"]["baseline"] = {}
rc, d = run("gain", dump("g2.json", bad))
add("gain变异:baseline指标空被抓", rc == 1, str(d.get("errors"))[:120])

RUNA = os.path.join(TMP, "runA"); RUNB = os.path.join(TMP, "runB")
os.makedirs(RUNA); os.makedirs(RUNB)
dump(os.path.join("runA", "result.json"),
     {"time_seconds": 300, "rewrite_rounds": 2, "human_review": ["a", "b"],
      "required_sections": ["results"], "sections": [{"id": "results", "claims": [{"id": "c1"}]}]})
dump(os.path.join("runA", "check_report.json"), {"fails": 3, "warns": 1, "items": []})
dump(os.path.join("runB", "result.json"),
     {"time_seconds": 120, "rewrite_rounds": 1, "human_review": [],
      "required_sections": ["results"],
      "sections": [{"id": "results", "claims": [{"id": "c1", "citations": [{"ref_id": "r1", "location": "p1"}]}]}]})
dump(os.path.join("runB", "check_report.json"), {"fails": 0, "warns": 0, "items": []})
r = subprocess.run([sys.executable, TOOL, "gain", "--baseline", RUNA, "--skill", RUNB,
                    "--out", os.path.join(TMP, "gain.json")], capture_output=True, text=True)
gd = json.loads(open(os.path.join(TMP, "gain.json"), encoding="utf-8").read()) \
    if os.path.exists(os.path.join(TMP, "gain.json")) else {}
delta = gd.get("delta(baseline-skill, 正=增益)", {})
add("gain计算:对照块可复算", r.returncode == 0 and delta.get("check_fails") == 3
    and delta.get("rework_items") == 5 and delta.get("uncited_claims") == 1
    and gd.get("same_input") and gd.get("same_permission"), str(gd)[:200])

# ============ manuscript_tool（extract→check→build 闭环；三条件机检） ============
def mrun(*a):
    r = subprocess.run([sys.executable, MTOOL, *a], capture_output=True, text=True)
    return r.returncode, (r.stdout or "") + (r.stderr or "")

MAT = os.path.join(TMP, "materials"); os.makedirs(MAT)
open(os.path.join(MAT, "exp_notes.txt"), "w", encoding="utf-8").write("\n".join([
    "实验记录",
    "细胞系 HeLa，处理组 n = 6，对照组 n = 6。",
    "药物 X 浓度 10 µM 处理 24 h 后，细胞活力降至 42.3%（对照 100%）。",
    "qPCR: TARGET1 表达上调 2.1 fold（p = 0.003，t 检验）。",
    "Western blot 见图 1（材料未附图注）。",
]))
WORK = os.path.join(TMP, "work")
rc, out = mrun("extract", "--src", MAT, "--dst", WORK)
ext_txt = os.path.join(WORK, "exp_notes.txt.txt")
inv = os.path.join(WORK, "figure_inventory.json")
add("extract正向:行号索引+图表清单", rc == 0 and os.path.exists(ext_txt)
    and open(ext_txt, encoding="utf-8").readline().startswith("L0001")
    and os.path.exists(inv) and json.load(open(inv, encoding="utf-8")).get("exp_notes.txt"),
    out[:150])

DRAFT = {
 "meta": {"case_id": "BENCH-1", "status": "partial"}, "title": "bench 用稿",
 "abstract": "示例摘要。",
 "required_sections": ["Abstract", "Introduction", "Methods", "Results", "Discussion",
                       "Conclusion", "References"],
 "sections": [
  {"heading": "Introduction", "paragraphs": [
   {"kind": "comment", "text": "背景评述段。", "evidence": []}]},
  {"heading": "Methods", "paragraphs": [
   {"text": "HeLa 细胞分为处理组与对照组（各 n = 6），以 10 µM 药物 X 处理 24 h。",
    "evidence": [{"material": "exp_notes.txt", "loc": "L0002-L0003",
      "quote": "细胞系 HeLa，处理组 n = 6，对照组 n = 6。\n药物 X 浓度 10 µM 处理 24 h"}]}]},
  {"heading": "Results", "paragraphs": [
   {"text": "处理后细胞活力降至 42.3%（对照 100%）；TARGET1 表达上调 2.1 fold（p = 0.003），Western blot 见图 1 [@smith2023]。",
    "strength": "hedged",
    "evidence": [{"material": "exp_notes.txt", "loc": "L0003-L0004",
      "quote": "细胞活力降至 42.3%（对照 100%）\nTARGET1 表达上调 2.1 fold（p = 0.003"},
     {"citation": "smith2023"}]}]},
  {"heading": "Discussion", "paragraphs": [
   {"kind": "comment", "text": "结果提示药物 X 抑制细胞活力，因果需进一步实验。", "evidence": []}]},
  {"heading": "Conclusion", "paragraphs": [
   {"kind": "comment", "text": "小结。", "evidence": []}]}],
 "figures": [{"id": "1", "caption": "Western blot 蛋白表达结果", "source": "exp_notes.txt L0005"}],
 "citations": {"smith2023": {"authors": "Smith J, Lee K", "year": "2023",
               "journal": "J Test Biol", "doi": "10.1000/xyz123"}},
 "sources": [], "uncertainty": [], "change_log": [], "human_review": []}

def mcheck(draft):
    return mrun("check", "--draft", dump("md.json", draft),
                "--report", os.path.join(TMP, "cr.json"), "--materials", WORK)

rc, out = mcheck(DRAFT)
add("check正向:合规稿零误杀", rc == 0, out[:200])

bad = json.loads(json.dumps(DRAFT))
bad["sections"][2]["paragraphs"][0]["evidence"][0]["quote"] = "细胞活力升至 42.3%"
rc, out = mcheck(bad)
add("check变异:编造引文未回原文被抓", rc == 1 and "未在材料" in out, out[:200])

bad = json.loads(json.dumps(DRAFT))
bad["sections"][1]["paragraphs"][0]["evidence"][0]["loc"] = "L0001-L0002"
rc, out = mcheck(bad)
add("check变异:引文loc位置错配被抓", rc == 1 and "位置错配" in out, out[:200])

bad = json.loads(json.dumps(DRAFT))
bad["sections"][2]["paragraphs"][0]["text"] += " 另一组为 58.0%。"
rc, out = mcheck(bad)
add("check变异:数值不在引文中被抓(不编造)", rc == 1 and "58.0" in out, out[:200])

bad = json.loads(json.dumps(DRAFT))
bad["sections"][2]["paragraphs"][0]["text"] += " 另见图 2。"
rc, out = mcheck(bad)
add("check变异:正文图表错位被抓", rc == 1 and "不在 figures 清单" in out, out[:200])

OUT = os.path.join(TMP, "out")
rc, out = mrun("build", "--draft", dump("md.json", DRAFT), "--outdir", OUT)
res = {}
try:
    res = json.load(open(os.path.join(OUT, "result.json"), encoding="utf-8"))
except Exception:
    pass
add("build闭环:md+evidence_map+result.json", rc == 0
    and os.path.exists(os.path.join(OUT, "manuscript.md"))
    and os.path.exists(os.path.join(OUT, "evidence_map.md"))
    and res.get("case_id") == "BENCH-1" and res.get("outputs", {}).get("manuscript_md"),
    out[:150] + " | " + str(res)[:100])

ok = sum(1 for _, c, _ in checks if c)
for n, c, dd in checks:
    print(("PASS" if c else "FAIL"), n, ("| " + dd if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
