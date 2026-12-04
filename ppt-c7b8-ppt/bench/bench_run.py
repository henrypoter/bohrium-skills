#!/usr/bin/env python3
"""paper2slides bench：保留 selftest 回归 + v3 lint/gain 机检（正向零误杀 + 变异必命中 + 闭环跑通）。
用法: python3 bench/bench_run.py   全绿 exit 0，任一失败 exit 1。"""
import json, os, subprocess, sys, tempfile, copy

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "paper2slides.py")
TMP = tempfile.mkdtemp(prefix="p2s_bench_")
checks = []


def run(*a):
    r = subprocess.run([sys.executable, TOOL, *a], capture_output=True, text=True, timeout=600)
    out = r.stdout
    try:
        j = json.loads(out[out.index("{"):])
    except Exception:
        j = {"raw": out[-300:] + r.stderr[-200:]}
    return r.returncode, j, out + r.stderr


def add(name, cond, detail=""):
    checks.append((name, bool(cond), str(detail)[:200]))


def dump(name, obj):
    p = os.path.join(TMP, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    return p


# ---------- 夹具：示例论文文本（bench 专用，非正式案例） ----------
PAPER = """低温水热法合成ZnO纳米棒及其光催化性能
摘要：针对高温合成能耗高的问题，本文提出90°C低温水热法。
Sec.2.1: XRD patterns show wurtzite phase (Fig.1)。
Sec.3.2 degradation curves (Fig.2) 与 Table 1 表明：亚甲基蓝120 min降解率达94%，高于商用P25的81%。
Sec.5 限制：仅验证了单一染料体系。
结论：90°C水热法在低能耗下获得高效光催化剂。
"""
paper_p = os.path.join(TMP, "paper.txt")
open(paper_p, "w", encoding="utf-8").write(PAPER)


def ev(t, ref, src, note=""):
    return {"type": t, "ref": ref, "note": note, "source": src}


GOOD = {
    "meta": {"title": "低温水热法合成ZnO纳米棒", "max_slides": 6, "language": "zh"},
    "storyline": {"problem": "高温合成能耗高", "method": "90°C低温水热法",
                  "key_results": "120 min降解率94%，优于P25的81%", "limits": "仅单一染料体系"},
    "slides": [
        {"kind": "title", "title": "低温水热法合成ZnO纳米棒及其光催化性能", "bullets": [],
         "notes": "开场：从能耗问题切入，30秒。",
         "evidence": [ev("section", "Title/Abstract", "摘要：针对高温合成能耗高的问题")]},
        {"kind": "content", "title": "背景与问题：高温合成能耗高",
         "bullets": ["传统高温法能耗高", "低温路线是缺口"],
         "notes": "承上启下：先与听众共识能耗痛点，再引出本文问题。",
         "evidence": [ev("section", "摘要", "摘要：针对高温合成能耗高的问题")]},
        {"kind": "content", "title": "方法：90°C低温水热合成",
         "bullets": ["合成温度90°C", "水热法一步生长"],
         "notes": "强调与传统高温法的温度对比；被问生长机理时补充水热动力学。",
         "evidence": [ev("section", "Sec.2.1", "Sec.2.1: XRD patterns show wurtzite phase")]},
        {"kind": "content", "title": "结果：120 min降解率94%优于P25",
         "bullets": ["亚甲基蓝120 min降解率94%", "商用P25对照为81%"],
         "notes": "先讲对照设置再报数值；数值与单位逐字来自Table 1。",
         "evidence": [ev("figure", "Fig.2", "Sec.3.2 degradation curves"),
                      ev("table", "Table 1", "Table 1 表明：亚甲基蓝120 min降解率达94%")]},
        {"kind": "content", "title": "限制与结论",
         "bullets": ["仅验证单一染料体系", "低能耗获得高效光催化剂"],
         "notes": "主动交代适用边界，落回一句话结论。",
         "evidence": [ev("section", "Sec.5", "Sec.5 限制：仅验证了单一染料体系")]},
    ],
}

# ---------- 1) 保留已验证机检：selftest 回归 ----------
rc, j, raw = run("selftest", os.path.join(TMP, "selftest"))
add("selftest回归 PASS 6/6 exit0", rc == 0 and "PASS 6/6" in raw, raw[-120:])

# ---------- 2) 正向零误杀：lint ----------
gp = dump("good_plan.json", GOOD)
rc, j, _ = run("lint", gp, "--text", paper_p)
add("lint正向:带原文全绿(exit0)", rc == 0 and j.get("all_pass"), j)
rc, j, _ = run("lint", gp)
add("lint正向:无原文仅结构检零误杀", rc == 0 and j.get("all_pass"), j)

# ---------- 3) 闭环跑通：lint→build→render→gain ----------
outdir = os.path.join(TMP, "loop_out")
rc, j, raw = run("build", gp, outdir)
add("闭环:build成功status=ok", rc == 0 and os.path.exists(os.path.join(outdir, "deck.pptx")), raw[-120:])
rc, j, raw = run("render", os.path.join(outdir, "deck.pptx"), outdir,
                 "--result", os.path.join(outdir, "result.json"))
add("闭环:render+checklist全过", rc == 0 and j.get("checklist_all_pass") and j.get("pdf_pages") == 5, j)
res_p = os.path.join(outdir, "result.json")
rc, j, _ = run("gain", res_p)
res = json.load(open(res_p, encoding="utf-8"))
add("闭环:gain回写result.json", rc == 0 and res.get("gain", {}).get("metrics", {}).get("slides") == 5
    and "comparison_command" in res.get("gain", {}), res.get("gain"))

# 模拟基线（bench夹具：无Skill同输入运行的典型结果形态，非正式白板）
BASE = {"case_id": "fixture", "status": "partial",
        "deliverables": {"editable_deck": {"slides": 5, "notes_slides": 2},
                         "evidence_map": {"entries": [{"source_ref": "Fig.2", "source": ""},
                                                      {"source_ref": "", "source": ""}]}},
        "warnings": ["x", "y"], "uncertainty": ["z"]}
bp = dump("baseline_fixture.json", BASE)
rc, j, _ = run("gain", res_p, "--baseline", bp)
g = j.get("gain", {})
add("gain对照:相对基线有正向delta", rc == 0 and g.get("delta", {}).get("evidence_grounded_ratio", 0) > 0
    and g.get("delta", {}).get("notes_slides", 0) > 0 and g.get("improved"), g.get("delta"))
rc, j, _ = run("gain", res_p, "--baseline", os.path.join(TMP, "no_such.json"))
add("gain变异:基线缺失诚实报错exit1", rc == 1 and "not found" in json.dumps(j), j)

# ---------- 4) 变异必命中：lint ----------
def mut(name, fn, check_key, with_text=True):
    m = copy.deepcopy(GOOD)
    fn(m)
    p = dump(name + ".json", m)
    a = ["lint", p, "--text", paper_p] if with_text else ["lint", p]
    rc, j, _ = run(*a)
    fails = [i["check"] for i in j.get("items", []) if not i.get("pass")]
    add("lint变异:%s->%s被抓" % (name, check_key), rc == 1 and check_key in fails, fails)


mut("M1_quote_fabricated",
    lambda m: m["slides"][2]["evidence"].__setitem__(0, ev("section", "Sec.9.9", "Sec.9.9: 该方法使用脉冲激光沉积制备薄膜")),
    "quote_verbatim")
mut("M2_ref_fabricated",
    lambda m: m["slides"][3]["evidence"].__setitem__(0, ev("figure", "Fig.9", "Sec.3.2 degradation curves")),
    "ref_grounded")
mut("M3_numeric_fabricated",
    lambda m: m["slides"][3]["bullets"].__setitem__(0, "亚甲基蓝120 min降解率95%"),
    "numeric_faithful")
mut("M4_notes_repeat_page",
    lambda m: m["slides"][3].__setitem__("notes", "亚甲基蓝120 min降解率94%；商用P25对照为81%。"),
    "notes_separation")
mut("M5_storyline_empty",
    lambda m: m.__setitem__("storyline", {"problem": "", "method": "", "key_results": "", "limits": ""}),
    "storyline_complete", with_text=False)
mut("M6_arc_inversion",
    lambda m: m.__setitem__("slides", [m["slides"][0], m["slides"][4], m["slides"][1], m["slides"][2], m["slides"][3]]),
    "arc_order", with_text=False)
mut("M7_evidence_no_source",
    lambda m: m["slides"][2]["evidence"].__setitem__(0, {"type": "section", "ref": "Sec.2.1", "note": "", "source": ""}),
    "evidence_complete", with_text=False)

# ---------- 汇总 ----------
ok = sum(1 for _, c, _ in checks if c)
for n, c, d in checks:
    print(("PASS" if c else "FAIL"), n, ("| " + d if not c else ""))
print("total %d/%d" % (ok, len(checks)))
print("workdir:", TMP)
sys.exit(0 if ok == len(checks) else 1)
