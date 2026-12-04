#!/usr/bin/env python3
"""annotation_tool 自测：锚点核验、笔记支撑、关联依据、版本归并、可复现契约；正向零误杀 + 变异必命中。"""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "annotation_tool.py")
TMP = tempfile.mkdtemp()
checks = []


def run(*a):
    r = subprocess.run([sys.executable, TOOL, *a], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:150]}


def dump(n, o):
    p = os.path.join(TMP, n); json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False); return p


def add(n, c, d=""):
    checks.append((n, c, d))


SRC = "我们在45例样本中观察到显著差异。机制研究表明X蛋白起关键作用。"
srcp = os.path.join(TMP, "src.txt"); open(srcp, "w", encoding="utf-8").write(SRC)

ANN = {"annotations": [
    {"id": "A1", "type": "highlight", "source_file": "paper.pdf", "page": 3, "color": "yellow",
     "quote": "我们在45例样本中观察到显著差异", "note": "样本量关键"},
    {"id": "A2", "type": "margin", "source_file": "paper.pdf", "page": 5,
     "quote": "机制研究表明X蛋白起关键作用", "note": "机制"}]}

rc, d = run("anchor_check", dump("a.json", ANN), "--text", srcp)
add("anchor正向:锚点都在原文", rc == 0 and d.get("ok"), str(d)[:150])

bad = json.loads(json.dumps(ANN)); bad["annotations"][0]["quote"] = "原文里没有这句"
rc, d = run("anchor_check", dump("a1.json", bad), "--text", srcp)
add("anchor变异:锚点错位被抓", rc == 1 and d.get("anchor_not_in_source"), str(d.get("anchor_not_in_source"))[:120])

bad = json.loads(json.dumps(ANN)); bad["annotations"][0]["type"] = "note"
rc, d = run("anchor_check", dump("a2.json", bad), "--text", srcp)
add("anchor变异:类型混同被抓", rc == 1 and d.get("type_invalid_or_mixed"), str(d.get("type_invalid_or_mixed")))

bad = json.loads(json.dumps(ANN)); bad["annotations"][0].pop("page")
rc, d = run("anchor_check", dump("a3.json", bad), "--text", srcp)
add("anchor变异:缺页码被抓", rc == 1 and any(m.get("field") == "page" for m in d.get("missing_field", [])), str(d.get("missing_field")))

NOTE = {"notes": [
    {"id": "N1", "kind": "conclusion", "claim": "X蛋白起关键作用",
     "support": [{"annotation_id": "A2", "quote": "机制研究表明X蛋白起关键作用", "location": "p5"}]}]}
rc, d = run("note_check", dump("n.json", NOTE))
add("note正向:论断有支撑", rc == 0 and d.get("ok"), str(d)[:150])

bad = json.loads(json.dumps(NOTE)); bad["notes"][0]["support"] = []
rc, d = run("note_check", dump("n1.json", bad))
add("note变异:摘抄(无支撑)被抓", rc == 1 and d.get("notes_without_support"), str(d.get("notes_without_support")))

LINK = {"links": [{"from": "N1", "to": "N2", "relation": "supports", "basis": "两条证据独立指向同一结论"}]}
rc, d = run("link_check", dump("l.json", LINK))
add("link正向:关联有依据", rc == 0 and d.get("ok"), str(d)[:150])

bad = json.loads(json.dumps(LINK)); bad["links"][0]["basis"] = "都提到X"
rc, d = run("link_check", dump("l1.json", bad))
add("link变异:关键词误连被抓", rc == 1 and d.get("links_keyword_only"), str(d.get("links_keyword_only")))

bad = json.loads(json.dumps(LINK)); bad["links"][0]["basis"] = ""
rc, d = run("link_check", dump("l2.json", bad))
add("link变异:无依据被抓", rc == 1 and d.get("links_without_basis"), str(d.get("links_without_basis")))

FILES = {"files": [{"path": "a.pdf", "sha256": "h1"}, {"path": "a_copy.pdf", "sha256": "h1"},
                   {"path": "b.pdf", "sha256": "h2"}]}
rc, d = run("version_check", dump("f.json", FILES))
add("version正向:重复归并", rc == 0 and d.get("n_duplicate_groups") == 1, str(d)[:150])

bad = json.loads(json.dumps(FILES)); bad["files"][0].pop("sha256")
rc, d = run("version_check", dump("f1.json", bad))
add("version变异:缺哈希被抓", rc == 1 and d.get("files_without_hash"), str(d.get("files_without_hash")))

RES = {"case_id": "c1", "status": "issues", "script_version": "annotate-v1.0",
       "sources": [{"file": "paper.pdf", "sha256": "h1"}], "annotations": ANN["annotations"],
       "notes": NOTE["notes"], "links": LINK["links"], "counts": {}, "skipped": [], "conflicts": [],
       "gain": {}, "unchecked": [], "uncertainty": [], "change_log": []}
rc, d = run("schema", dump("r.json", RES))
add("schema正向:合规零误杀", rc == 0 and d.get("ok"), str(d.get("errors")))

bad = json.loads(json.dumps(RES)); bad["sources"][0].pop("sha256")
rc, d = run("schema", dump("r1.json", bad))
add("schema变异:缺文件哈希->失败", rc == 1, str(d.get("errors"))[:120])

# --- anchor_fix：扫描件/OCR漂移锚点校正 ---
OCR_ANN = {"annotations": [
    {"id": "A1", "type": "handwritten", "source_file": "scan.pdf", "page": 3,
     "quote": "我们在45例样木中观察到显著差异", "note": "OCR 把 本 识成 木"}]}
rc, d = run("anchor_fix", dump("af.json", OCR_ANN), "--text", srcp)
add("anchor_fix正向:OCR漂移被校正回原文", rc == 0 and d.get("corrected")
    and d["corrected"][0]["corrected_quote"] == "我们在45例样本中观察到显著差异", str(d)[:200])

bad = {"annotations": [{"id": "A9", "type": "handwritten", "source_file": "scan.pdf", "page": 3,
                        "quote": " completely unrelated english sentence here", "note": ""}]}
rc, d = run("anchor_fix", dump("af1.json", bad), "--text", srcp)
add("anchor_fix变异:原文没有的句子拒绝臆造锚点", rc == 1 and d.get("unresolved"), str(d)[:150])

# --- search_check：检索入口 + 真实问题召回 ---
IDX = {"index": [
    {"id": "E1", "topic": "样本量", "tags": ["样本", "统计"], "entities": ["X蛋白"],
     "source_file": "paper.pdf", "time": "2026-11-01", "snippet": "45例样本显著差异"},
    {"id": "E2", "topic": "机制", "tags": ["机制"], "entities": ["X蛋白"],
     "source_file": "paper.pdf", "time": "2026-11-01", "snippet": "X蛋白起关键作用"}]}
QS = {"questions": [{"q": "X蛋白的机制结论是什么"}, {"q": "样本量差异是否显著"}]}
rc, d = run("search_check", dump("i.json", IDX), "--questions", dump("q.json", QS))
add("search正向:五维可检且问题全召回", rc == 0 and d.get("recalled") == 2, str(d)[:200])

bad = json.loads(json.dumps(IDX)); bad["index"][0].pop("tags")
rc, d = run("search_check", dump("i1.json", bad), "--questions", dump("q.json", QS))
add("search变异:缺标签不可检索被抓", rc == 1 and d.get("entries_not_searchable"), str(d.get("entries_not_searchable")))

badq = {"questions": [{"q": "量子引力与弦论最新进展"}]}
rc, d = run("search_check", dump("i.json", IDX), "--questions", dump("q2.json", badq))
add("search变异:召回不足被抓并给处置", rc == 1 and d.get("recall_gaps"), str(d.get("recall_gaps"))[:150])

# --- trace：批注→笔记→关联→版本组 闭环贯通 ---
TRACE_OK = {"sources": [{"file": "paper.pdf", "sha256": "h1"}, {"file": "paper_copy.pdf", "sha256": "h1"}],
            "annotations": ANN["annotations"], "notes": NOTE["notes"],
            "links": [{"from": "N1", "to": "A2", "relation": "supports", "basis": "两条证据独立指向同一结论"}],
            "version_groups": [{"sha256": "h1", "files": ["paper.pdf", "paper_copy.pdf"]}]}
rc, d = run("trace", dump("t.json", TRACE_OK))
add("trace正向:闭环贯通零误杀", rc == 0 and d.get("ok"), str(d.get("errors")))

bad = json.loads(json.dumps(TRACE_OK)); bad["notes"][0]["support"][0]["annotation_id"] = "A999"
rc, d = run("trace", dump("t1.json", bad))
add("trace变异:笔记回指不存在批注被抓", rc == 1 and any("闭环断裂" in e for e in d.get("errors", [])), str(d.get("errors")))

bad = json.loads(json.dumps(TRACE_OK)); bad["links"][0]["to"] = "N999"
rc, d = run("trace", dump("t2.json", bad))
add("trace变异:关联端点无落点被抓", rc == 1 and any("关联无落点" in e for e in d.get("errors", [])), str(d.get("errors")))

# --- triage：异常前置识别 ---
good_pdf = os.path.join(TMP, "good.pdf")
open(good_pdf, "wb").write(b"%PDF-1.4\n1 0 obj<</Font<</F1 5 0 R>>>>\nBT (text) ET\n%%EOF")
good_txt = os.path.join(TMP, "clip.txt"); open(good_txt, "w", encoding="utf-8").write("网页剪藏片段")
rc, d = run("triage", good_pdf, good_txt)
add("triage正向:正常文件零误杀", rc == 0 and d.get("ok"), str(d.get("problems")))

enc_pdf = os.path.join(TMP, "enc.pdf")
open(enc_pdf, "wb").write(b"%PDF-1.4\n/Encrypt 12 0 R\n/Font<</F1 5 0 R>>\n%%EOF")
cor_pdf = os.path.join(TMP, "corrupted.pdf"); open(cor_pdf, "wb").write(b"not a pdf at all, just text")
scan_pdf = os.path.join(TMP, "scan.pdf"); open(scan_pdf, "wb").write(b"%PDF-1.4\n1 0 obj<</Type/Page>>\n%%EOF")
rc, d = run("triage", enc_pdf, cor_pdf, scan_pdf, os.path.join(TMP, "missing.pdf"))
sigs = {p["signal"] for p in d.get("problems", [])}
add("triage变异:加密/损坏/无文本层/缺失逐类识别", rc == 1
    and sigs == {"encrypted_pdf", "corrupted_pdf", "no_text_layer", "missing"}, str(d.get("problems"))[:200])

# --- gain_check：同输入同权限增益对照 ---
GAIN_OK = {"gain": {"baseline_anchor_accuracy": 0.62, "skill_anchor_accuracy": 0.97,
                    "baseline_notes_with_support": 0.4, "skill_notes_with_support": 1.0,
                    "command": "python3 scripts/annotation_tool.py anchor_check anns.json --text src.txt"}}
rc, d = run("gain_check", dump("g.json", GAIN_OK))
add("gain正向:对照字段+命令零误杀", rc == 0 and d.get("ok"), str(d.get("errors")))

rc, d = run("gain_check", dump("g1.json", {"gain": {}}))
add("gain变异:空对照被抓", rc == 1 and d.get("errors"), str(d.get("errors"))[:120])

bad = json.loads(json.dumps(GAIN_OK)); bad["gain"]["baseline_anchor_accuracy"] = None
rc, d = run("gain_check", dump("g2.json", bad))
add("gain变异:null不给reason被抓(防编造)", rc == 1 and any("reason" in e for e in d.get("errors", [])), str(d.get("errors")))

ok = sum(1 for _, c, _ in checks if c)
for n, c, dd in checks:
    print(("PASS" if c else "FAIL"), n, ("| " + dd if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
