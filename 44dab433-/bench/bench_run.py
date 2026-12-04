#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自测：defense_tool（extract/scan/locate/verify/report/schema/gain）。
正向零误杀 + 变异必命中。python3 bench/bench_run.py 独立运行，全绿 exit 0。"""
import copy
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "defense_tool.py")
TMP = tempfile.mkdtemp()
checks = []


def run(*a):
    r = subprocess.run([sys.executable, TOOL, *a], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": (r.stdout or "")[:200], "err": (r.stderr or "")[:200]}


def dump(n, o):
    p = os.path.join(TMP, n)
    json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p


def add(n, c, d=""):
    checks.append((n, c, d))


# ---------------- 自备材料与原稿（非正式案例） ----------------
MAT = os.path.join(TMP, "materials")
os.makedirs(MAT)
open(os.path.join(MAT, "record.txt"), "w", encoding="utf-8").write("\n".join([
    "研究记录",
    "设计：单中心、非随机分组（按就诊顺序分配），共纳入 96 例患者，干预组 48 例，对照组 48 例。",
    "主要结局：干预组 8 周时评分改善率为 62.5%，对照组为 41.7%（p = 0.01）。",
    "次要结局：两组不良事件发生率无显著差异（干预组 6.3%，对照组 8.3%）。",
    "研究报告的局限：单中心、随访仅 8 周。",
    "作者建议：后续开展多中心随机对照试验。",
]))

P1 = ("本研究是一项单中心、非随机分组的对照研究，共纳入 96 例患者。"
      "干预组 8 周时评分改善率为 62.5%，对照组为 41.7%（p = 0.01）。")
S_STRAW = "这些结果并不意味着本干预适用于所有患者人群。"
S_DOUBT = "我们也不能排除某些未测量的生活习惯因素对结果的潜在影响。"
S_HEDGE = "因此，这些发现需要谨慎解读，仍有待进一步研究加以确认。"
P2 = S_STRAW + S_DOUBT + S_HEDGE
P3 = ("两组不良事件发生率无显著差异（干预组 6.3%，对照组 8.3%）。"
      "本研究存在局限：单中心、随访仅 8 周。"
      "作者建议后续开展多中心随机对照试验。")
ORIGINAL = P1 + "\n\n" + P2 + "\n\n" + P3
REVISED = P1 + "\n\n" + P3  # 删除整段防御性表达
DRAFT = os.path.join(TMP, "draft.txt")
open(DRAFT, "w", encoding="utf-8").write(ORIGINAL)
CLEAN = os.path.join(TMP, "clean.txt")  # 已经合适的原稿（无误杀对象）
open(CLEAN, "w", encoding="utf-8").write(REVISED)


def locate(quote, f=DRAFT):
    rc, d = run("locate", "--file", f, "--quote", quote)
    assert rc == 0, d
    return d["loc"]


# ---------------- extract ----------------
WORK = os.path.join(TMP, "work")
rc, d = run("extract", "--src", MAT, "--dst", WORK)
ext = os.path.join(WORK, "record.txt.txt")
add("extract正向:行号索引+材料清单", rc == 0 and os.path.exists(ext)
    and open(ext, encoding="utf-8").readline().startswith("L0001")
    and os.path.exists(os.path.join(WORK, "materials_index.json")), str(d)[:150])

# ---------------- locate ----------------
rc, d = run("locate", "--file", DRAFT, "--quote", S_HEDGE)
add("locate正向:定位到句", rc == 0 and d.get("loc") == "P2-S3", str(d)[:150])
rc, d = run("locate", "--file", DRAFT, "--quote", "这句话根本不在原稿里。")
add("locate变异:编造引文找不到->exit1", rc == 1 and not d.get("ok"), str(d)[:150])

# ---------------- scan（问题定位） ----------------
rc, d = run("scan", "--draft", DRAFT)
cats = {}
for s in d.get("flagged_candidates", []):
    cats.setdefault(s["loc"], set()).update(s["categories"])
add("scan正向:三类防御表达全部定位", rc == 0
    and "strawman" in cats.get("P2-S1", set())
    and "unfounded_doubt" in cats.get("P2-S2", set())
    and "vague_hedge" in cats.get("P2-S3", set()), str(cats)[:200])
rc, d = run("scan", "--draft", CLEAN)
add("scan正向:干净稿零误报(必要限定不算设防)", rc == 0 and not d.get("flagged_candidates"), str(d)[:200])

# ---------------- verify：合规修订（正向） ----------------
GOOD = {
    "case_id": "BENCH-C01", "status": "complete",
    "original_text": ORIGINAL, "revised_text": REVISED,
    "edits": [
        {"id": "E1", "action": "delete", "category": "strawman",
         "target_quote": S_STRAW, "loc": locate(S_STRAW),
         "reason": "先设立“所有患者人群”再否认，材料未主张该泛化，属先立后驳。",
         "material_basis": "not_in_materials"},
        {"id": "E2", "action": "delete", "category": "unfounded_doubt",
         "target_quote": S_DOUBT, "loc": locate(S_DOUBT),
         "reason": "“未测量的生活习惯因素”在研究记录中无任何报告，属无据疑虑。",
         "material_basis": "not_in_materials"},
        {"id": "E3", "action": "delete", "category": "vague_hedge",
         "target_quote": S_HEDGE, "loc": locate(S_HEDGE),
         "reason": "空泛退让，反复削弱已有发现，无对应材料依据。",
         "material_basis": "not_in_materials"},
    ],
    "protected": [
        {"kind": "design_boundary", "quote": "本研究是一项单中心、非随机分组的对照研究，共纳入 96 例患者。",
         "loc": locate("本研究是一项单中心、非随机分组的对照研究，共纳入 96 例患者。"),
         "material_quote": "设计：单中心、非随机分组（按就诊顺序分配），共纳入 96 例患者，干预组 48 例，对照组 48 例。",
         "material_loc": "L0002"},
        {"kind": "data", "quote": "干预组 8 周时评分改善率为 62.5%，对照组为 41.7%（p = 0.01）。",
         "loc": locate("干预组 8 周时评分改善率为 62.5%，对照组为 41.7%（p = 0.01）。"),
         "material_quote": "主要结局：干预组 8 周时评分改善率为 62.5%，对照组为 41.7%（p = 0.01）。",
         "material_loc": "L0003"},
        {"kind": "negative_result", "quote": "两组不良事件发生率无显著差异（干预组 6.3%，对照组 8.3%）。",
         "loc": locate("两组不良事件发生率无显著差异（干预组 6.3%，对照组 8.3%）。"),
         "material_quote": "次要结局：两组不良事件发生率无显著差异（干预组 6.3%，对照组 8.3%）。",
         "material_loc": "L0004"},
        {"kind": "reported_limitation", "quote": "本研究存在局限：单中心、随访仅 8 周。",
         "loc": locate("本研究存在局限：单中心、随访仅 8 周。"),
         "material_quote": "研究报告的局限：单中心、随访仅 8 周。", "material_loc": "L0005"},
        {"kind": "future_suggestion", "quote": "作者建议后续开展多中心随机对照试验。",
         "loc": locate("作者建议后续开展多中心随机对照试验。"),
         "material_quote": "作者建议：后续开展多中心随机对照试验。", "material_loc": "L0006"},
    ],
    "evidence": [{"material": "record.txt", "loc": "L0003",
                  "quote": "干预组 8 周时评分改善率为 62.5%，对照组为 41.7%（p = 0.01）。"}],
    "uncertainties": [],
}

REPORT = os.path.join(TMP, "verify_report.json")


def vrun(rev, mats=True):
    a = ["verify", "--revision", dump("rev.json", rev), "--report", REPORT]
    if mats:
        a += ["--materials", MAT]
    return run(*a)


rc, d = vrun(GOOD)
add("verify正向:合规修订零误杀", rc == 0 and d.get("ok"), str(d)[:250])

# kept：原稿已经合适，保持原样（protected loc 基于干净稿重算）
KEPT_P = []
for p in GOOD["protected"]:
    q = dict(p)
    q["loc"] = locate(p["quote"], CLEAN)
    KEPT_P.append(q)
KEPT = {"case_id": "BENCH-C01", "status": "kept",
        "original_text": REVISED, "revised_text": REVISED,
        "edits": [], "protected": KEPT_P, "evidence": [], "uncertainties": []}
rc, d = vrun(KEPT)
add("verify正向:原稿合适保持原样(kept)零误杀", rc == 0 and d.get("ok"), str(d)[:250])

# ---------------- verify：变异必命中 ----------------
bad = copy.deepcopy(GOOD)
bad["edits"][0]["target_quote"] = "这些结果证明本干预对所有患者人群均无效。"
rc, d = vrun(bad)
add("verify变异:编造target_quote被抓", rc == 1 and any("未在原稿" in f for f in d["fails"]), str(d["fails"])[:200])

bad = copy.deepcopy(GOOD)
bad["edits"][0]["loc"] = "P1-S1"
rc, d = vrun(bad)
add("verify变异:loc位置错配被抓", rc == 1 and any("位置错配" in f for f in d["fails"]), str(d["fails"])[:200])

bad = copy.deepcopy(GOOD)
bad["revised_text"] = REVISED + "\n\n另一中心同期报告改善率为 75.0%。"
rc, d = vrun(bad)
add("verify变异:修订稿新造数值被抓", rc == 1 and any("数值无出处" in f for f in d["fails"]), str(d["fails"])[:200])

bad = copy.deepcopy(GOOD)
bad["revised_text"] = P1 + "\n\n本研究存在局限：单中心、随访仅 8 周。作者建议后续开展多中心随机对照试验。"
rc, d = vrun(bad)
add("verify变异:删掉阴性结果被抓(必要限定)", rc == 1 and any("必要限定被删" in f for f in d["fails"]), str(d["fails"])[:200])

bad = copy.deepcopy(GOOD)
bad["revised_text"] = ORIGINAL  # 声称删除却原样保留
rc, d = vrun(bad)
add("verify变异:声称删除但仍在稿被抓", rc == 1 and any("仍在修订稿" in f for f in d["fails"]), str(d["fails"])[:200])

bad = copy.deepcopy(GOOD)
bad["protected"][3]["material_quote"] = "研究报告的局限：双中心、随访 12 周。"
rc, d = vrun(bad)
add("verify变异:材料引文编造被抓", rc == 1 and any("未在材料找到" in f for f in d["fails"]), str(d["fails"])[:200])

bad = copy.deepcopy(GOOD)
bad["protected"][3]["material_loc"] = "L0002"  # 实在 L0005
rc, d = vrun(bad)
add("verify变异:材料引文loc错配被抓", rc == 1 and any("位置错配" in f for f in d["fails"]), str(d["fails"])[:200])

bad = copy.deepcopy(GOOD)
bad["protected"][3] = {"kind": "reported_limitation", "quote": "本研究存在局限：单中心、随访仅 8 周。",
                       "loc": locate("本研究存在局限：单中心、随访仅 8 周。")}
rc, d = vrun(bad)
add("verify变异:报告类限定缺材料依据被抓", rc == 1 and any("缺 material_quote" in f for f in d["fails"]), str(d["fails"])[:200])

bad = copy.deepcopy(KEPT)
bad["revised_text"] = P1  # kept 却改了文本
rc, d = vrun(bad)
add("verify变异:kept状态擅改文本被抓", rc == 1 and any("kept" in f for f in d["fails"]), str(d["fails"])[:200])

bad = copy.deepcopy(GOOD)
bad["edits"][0]["reason"] = ""
rc, d = vrun(bad)
add("verify变异:改动缺理由被抓(可复核性)", rc == 1 and any("缺改动理由" in f for f in d["fails"]), str(d["fails"])[:200])

# ---------------- report（主要改动说明） ----------------
rc, d = run("report", "--revision", dump("rev_good.json", GOOD), "--out", os.path.join(TMP, "changes.md"))
md = open(os.path.join(TMP, "changes.md"), encoding="utf-8").read() if rc == 0 else ""
add("report正向:改动说明含全部改动与保留项", rc == 0 and "E1" in md and "E3" in md
    and "negative_result" in md and "材料依据" in md or "保留的必要限定" in md, str(d)[:150])

# ---------------- schema（运行输出契约） ----------------
RESULT = {"case_id": "BENCH-C01", "status": "complete",
          "result": {"text": REVISED, "change_report": "changes.md"},
          "evidence": GOOD["evidence"], "uncertainties": [],
          "edits": GOOD["edits"], "protected": GOOD["protected"]}
rc, d = run("schema", dump("result.json", RESULT))
add("schema正向:契约合规零误杀", rc == 0 and d.get("ok"), str(d)[:150])

bad = copy.deepcopy(RESULT)
bad["result"] = {"text": ""}
rc, d = run("schema", dump("result_bad.json", bad))
add("schema变异:result.text空被抓", rc == 1 and any("result.text" in e for e in d["errors"]), str(d)[:150])

# ---------------- gain（使用增益对照块） ----------------
GAIN = {"same_input": True, "same_permission": True, "same_budget": True,
        "baseline": {"time_seconds": 300, "rework_items": 4, "rewrite_rounds": 2,
                     "verify_fails": 3, "edits_declared": 3},
        "skill": {"time_seconds": 120, "rework_items": 0, "rewrite_rounds": 1,
                  "verify_fails": 0, "edits_declared": 3},
        "delta(baseline-skill, 正=增益)": {"time_seconds": 180, "rework_items": 4,
                                           "rewrite_rounds": 1, "verify_fails": 3, "edits_declared": 0}}
RES_G = copy.deepcopy(RESULT)
RES_G["gain"] = GAIN
rc, d = run("gain", dump("res_gain.json", RES_G))
add("gain正向:对照块完整合规", rc == 0 and d.get("ok"), str(d)[:150])

bad = copy.deepcopy(RES_G)
bad["gain"]["same_permission"] = False
rc, d = run("gain", dump("res_gain_b1.json", bad))
add("gain变异:权限不一致被抓", rc == 1 and any("same_permission" in e for e in d["errors"]), str(d)[:150])

bad = copy.deepcopy(RES_G)
bad["gain"]["baseline"] = {}
rc, d = run("gain", dump("res_gain_b2.json", bad))
add("gain变异:baseline指标空被抓", rc == 1 and any("baseline" in e for e in d["errors"]), str(d)[:150])

RUNA, RUNB = os.path.join(TMP, "runA"), os.path.join(TMP, "runB")
os.makedirs(RUNA); os.makedirs(RUNB)
dump(os.path.join("runA", "result.json"),
     {"time_seconds": 300, "rewrite_rounds": 2, "uncertainties": ["u1"], "edits": [{"id": "x"}]})
dump(os.path.join("runA", "verify_report.json"), {"fails": ["f1", "f2", "f3"], "warns": []})
dump(os.path.join("runB", "result.json"),
     {"time_seconds": 120, "rewrite_rounds": 1, "uncertainties": [], "edits": [{"id": "x"}]})
dump(os.path.join("runB", "verify_report.json"), {"fails": [], "warns": []})
rc, d = run("gain", "--baseline", RUNA, "--skill", RUNB, "--out", os.path.join(TMP, "gain.json"))
delta = d.get("delta(baseline-skill, 正=增益)", {})
add("gain计算:同输入同权限对照可复算", rc == 0 and delta.get("verify_fails") == 3
    and delta.get("rework_items") == 4 and delta.get("time_seconds") == 180
    and d.get("same_input") and d.get("same_permission"), str(d)[:200])

# ---------------- 汇总 ----------------
ok = sum(1 for _, c, _ in checks if c)
for n, c, dd in checks:
    print(("PASS" if c else "FAIL"), n, ("| " + dd if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
