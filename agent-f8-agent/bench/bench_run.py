#!/usr/bin/env python3
"""深度研究 Agent Skill bench：正向零误杀 + 变异必命中。仅标准库与合成数据。
覆盖闭环：decompose -> treecheck -> plan -> plancheck -> schema -> quote -> matrix -> audit -> replay -> gain。
用法：python3 bench/bench_run.py  （退出码 0 = 全绿）
"""
import copy
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")
SRC = os.path.join(FIX, "src")
RT = os.path.join(HERE, "..", "scripts", "research_tool.py")
ET = os.path.join(HERE, "..", "scripts", "evidence_tool.py")
TMP = tempfile.mkdtemp(prefix="research-bench-")
checks = []


def invoke(tool, *args):
    r = subprocess.run([sys.executable, tool, *map(str, args)], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:300], "stderr": r.stderr[:300]}


def rt(*args):
    return invoke(RT, *args)


def et(*args):
    return invoke(ET, *args)


def dump(name, obj):
    path = os.path.join(TMP, name)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    return path


def add(name, condition, detail=""):
    checks.append((name, bool(condition), detail))


GOOD = json.load(open(os.path.join(FIX, "good_result.json"), encoding="utf-8"))
GOOD_P = dump("good_result.json", GOOD)
QP = os.path.join(FIX, "question.txt")


def codes(d):
    return {e.get("code") for e in d.get("errors", [])} | {d.get("error")}


# ---------- 正向：拆解 -> 计划 -> 契约 -> 引文 -> 矩阵 -> 闭环 -> 复跑 -> 增益（零误杀） ----------
rc, tree = rt("decompose", QP)
add("decompose正向:六要素槽位全抽取",
    rc == 0 and tree.get("aspects", {}).get("object") == "去甲肾上腺素与多巴胺"
    and set(tree.get("question_slots", [])) == {"comparison", "mechanism", "method",
                                                "evidence_requirement", "time_range"}, str(tree)[:400])
add("decompose正向:子问题带依赖且可检索",
    rc == 0 and len(tree.get("subquestions", [])) == 3
    and tree["subquestions"][1]["depends_on"] == ["SQ1"]
    and all(len(sq["keywords"]) >= 2 and sq["evidence_requirement"] for sq in tree["subquestions"]),
    str(tree)[:400])
TREE_P = dump("tree_gen.json", tree)
rc, d = rt("treecheck", TREE_P)
add("treecheck正向:生成树零误杀", rc == 0 and d.get("ok") and d.get("order", [None])[0] == "SQ1", str(d))

GOOD_TREE_P = dump("tree_good.json", GOOD["decomposition_tree"])
rc, d = rt("treecheck", GOOD_TREE_P)
add("treecheck正向:交付树零误杀", rc == 0 and d.get("ok"), str(d))

rc, plan = rt("plan", GOOD_TREE_P, "--sources", "pubmed,cnki")
add("plan正向:拓扑序+停止条件+并行标注",
    rc == 0 and [s["step_id"] for s in plan["steps"]] == ["S1", "S2", "S3"]
    and plan["steps"][1]["depends_on"] == ["S1"] and plan["steps"][1]["stop_condition"]
    and plan["steps"][1]["parallelizable_with"] == ["S3"], str(plan)[:400])
PLAN_P = dump("plan_gen.json", plan)
rc, d = rt("plancheck", PLAN_P, "--tree", GOOD_TREE_P)
add("plancheck正向:生成计划零误杀", rc == 0 and d.get("ok"), str(d))
rc, d = rt("plancheck", dump("plan_good.json", GOOD["search_plan"]), "--tree", GOOD_TREE_P)
add("plancheck正向:交付计划零误杀", rc == 0 and d.get("ok"), str(d))

rc, d = rt("schema", GOOD_P)
add("schema正向:合规结果零误杀", rc == 0 and d.get("ok"), str(d))
rc, d = et("quote", GOOD_P, "--src-dir", SRC)
add("quote正向:六条引文逐字回原文零误杀", rc == 0 and d.get("checked") == 6, str(d))
rc, d = et("matrix", GOOD_P, "--src-dir", SRC)
add("matrix正向:回链/冲突披露/空白有据/统计复算零误杀",
    rc == 0 and d.get("linked_conclusions") == 3, str(d))
rc, d = et("audit", GOOD_P, "--src-dir", SRC)
add("audit正向:六类要点全覆盖零误杀",
    rc == 0 and d.get("ok") and all((d.get("aspects") or {}).values()), str(d))
rc, d = et("replay", GOOD_P)
add("replay正向:调用链可复跑", rc == 0 and d.get("steps") == 3, str(d))

BASE = copy.deepcopy(GOOD)
BASE["metrics"] = {"evidence_link_rate": 0.4, "conflict_disclosed": 0,
                   "subquestion_searchable_rate": 0.5, "tool_calls": 9}
rc, d = rt("gain", dump("base.json", BASE), GOOD_P)
add("gain正向:同输入同权限对照算增量",
    rc == 0 and d.get("ok") and d["metrics"]["evidence_link_rate"]["delta"] == 0.6
    and d["result_gain_block"]["measured_by"], str(d))

# ---------- 变异：每条判据必须被机检命中 ----------
bad = copy.deepcopy(GOOD["decomposition_tree"])
bad["subquestions"][1]["keywords"] = []
rc, d = rt("treecheck", dump("t1.json", bad))
add("treecheck变异:无检索词子问题必命中", rc == 1 and "SUBQUESTION_NOT_SEARCHABLE" in codes(d), str(d))
bad = copy.deepcopy(GOOD["decomposition_tree"])
bad["subquestions"][0]["depends_on"] = ["SQ2"]
rc, d = rt("treecheck", dump("t2.json", bad))
add("treecheck变异:依赖环必命中", rc == 1 and "DEPENDENCY_CYCLE" in codes(d), str(d))
bad = copy.deepcopy(GOOD["decomposition_tree"])
bad["subquestions"][1]["keywords"] = list(bad["subquestions"][0]["keywords"])
rc, d = rt("treecheck", dump("t3.json", bad))
add("treecheck变异:重复检索范围必命中", rc == 1 and "DUPLICATE_SCOPE" in codes(d), str(d))
bad = copy.deepcopy(GOOD["decomposition_tree"])
for sq in bad["subquestions"]:
    sq["covers"] = [c for c in sq["covers"] if c != "mechanism"]
rc, d = rt("treecheck", dump("t4.json", bad))
add("treecheck变异:机制槽位无人承接必命中", rc == 1 and "SLOT_UNCOVERED" in codes(d), str(d))

bad = copy.deepcopy(GOOD["search_plan"])
bad["steps"] = [bad["steps"][1], bad["steps"][0], bad["steps"][2]]
rc, d = rt("plancheck", dump("p1.json", bad), "--tree", GOOD_TREE_P)
add("plancheck变异:前置检索排后必命中", rc == 1 and "PLAN_ORDER_VIOLATION" in codes(d), str(d))
bad = copy.deepcopy(GOOD["search_plan"])
dup = copy.deepcopy(bad["steps"][0])
dup["step_id"] = "S9"
bad["steps"].append(dup)
rc, d = rt("plancheck", dump("p2.json", bad), "--tree", GOOD_TREE_P)
add("plancheck变异:同检索式同来源重复检索必命中", rc == 1 and "PLAN_DUPLICATE_QUERY" in codes(d), str(d))
bad = copy.deepcopy(GOOD["search_plan"])
bad["steps"][0].pop("stop_condition")
rc, d = rt("plancheck", dump("p3.json", bad), "--tree", GOOD_TREE_P)
add("plancheck变异:缺停止条件必命中", rc == 1 and "PLAN_FIELD_MISSING" in codes(d), str(d))

bad = copy.deepcopy(GOOD)
bad.pop("uncertainty")
rc, d = rt("schema", dump("s1.json", bad))
add("schema变异:缺uncertainty必命中", rc == 1 and "SCHEMA_FIELD_MISSING" in codes(d), str(d))
bad = copy.deepcopy(GOOD)
bad["research_product"]["conclusions"][0]["evidence_ids"] = []
rc, d = rt("schema", dump("s2.json", bad))
add("schema变异:事实结论无证据必命中", rc == 1 and "CONCLUSION_NO_EVIDENCE" in codes(d), str(d))
bad = copy.deepcopy(GOOD)
bad["research_product"]["conclusions"][3].pop("reason")
rc, d = rt("schema", dump("s3.json", bad))
add("schema变异:无法判断项缺理由必命中", rc == 1 and "UNDETERMINED_NO_REASON" in codes(d), str(d))

bad = copy.deepcopy(GOOD)
bad["evidence_matrix"][0]["quote"] = "Norepinephrine reduced 28-day mortality compared with dopamine (RR 0.90)."
rc, d = et("quote", dump("q1.json", bad), "--src-dir", SRC)
add("quote变异:引文改写一字必命中", rc == 1 and "EVIDENCE_QUOTE_MISMATCH" in codes(d), str(d))
bad = copy.deepcopy(GOOD)
bad["evidence_matrix"][1]["source_file"] = "ghost.txt"
rc, d = et("quote", dump("q2.json", bad), "--src-dir", SRC)
add("quote变异:证据指向不存在文献必命中", rc == 1 and "EVIDENCE_FILE_NOT_FOUND" in codes(d), str(d))
bad = copy.deepcopy(GOOD)
bad["evidence_matrix"][4]["locator"] = "L99"
rc, d = et("quote", dump("q3.json", bad), "--src-dir", SRC)
add("quote变异:行号越界必命中", rc == 1 and "EVIDENCE_LOCATOR_INVALID" in codes(d), str(d))

bad = copy.deepcopy(GOOD)
bad["research_product"]["conclusions"][0]["evidence_ids"] = ["E9"]
rc, d = et("matrix", dump("m1.json", bad), "--src-dir", SRC)
add("matrix变异:结论挂幽灵证据必命中", rc == 1 and "EVIDENCE_ID_UNKNOWN" in codes(d), str(d))
bad = copy.deepcopy(GOOD)
bad["uncertainty"]["conflicts"] = []
rc, d = et("matrix", dump("m2.json", bad), "--src-dir", SRC)
add("matrix变异:冲突证据不披露必命中", rc == 1 and "CONFLICT_NOT_DISCLOSED" in codes(d), str(d))
bad = copy.deepcopy(GOOD)
bad["uncertainty"]["gaps"][0]["basis"] = "该领域尚存争议，有待进一步研究"
rc, d = et("matrix", dump("m3.json", bad), "--src-dir", SRC)
add("matrix变异:研究空白写套话必命中", rc == 1 and "GAP_WITHOUT_BASIS" in codes(d), str(d))
bad = copy.deepcopy(GOOD)
bad["stats"]["evidence_count"] = 5
rc, d = et("matrix", dump("m4.json", bad), "--src-dir", SRC)
add("matrix变异:统计编造必命中", rc == 1 and "STATS_MISMATCH" in codes(d), str(d))

bad = copy.deepcopy(GOOD)
bad["tool_call_log"][0].pop("params")
rc, d = et("audit", dump("a1.json", bad), "--src-dir", SRC)
add("audit变异:工具调用不留参数必命中", rc == 1 and "TOOL_LOG_INCOMPLETE" in codes(d), str(d))
bad = copy.deepcopy(GOOD)
bad["tool_call_log"] = bad["tool_call_log"][:2]
rc, d = et("audit", dump("a2.json", bad), "--src-dir", SRC)
add("audit变异:计划步骤无调用记录必命中", rc == 1 and "TOOL_CALL_UNRECORDED" in codes(d), str(d))
bad = copy.deepcopy(GOOD)
bad["decomposition_tree"]["subquestions"] = []
rc, d = et("audit", dump("a3.json", bad), "--src-dir", SRC)
add("audit变异:六要点缺问题拆解必命中", rc == 1 and ("ASPECT_MISSING" in codes(d) or "SCHEMA_FIELD_MISSING" in codes(d)), str(d))

bad_log = copy.deepcopy(GOOD["tool_call_log"])
bad_log[1]["uses"] = ["S9"]
rc, d = et("replay", dump("r1.json", bad_log))
add("replay变异:引用不存在的前序产物必命中", rc == 1 and "REPLAY_CHAIN_BROKEN" in codes(d), str(d))

bad = copy.deepcopy(BASE)
bad["case_id"] = "demo-other"
rc, d = rt("gain", dump("g1.json", bad), GOOD_P)
add("gain变异:不同输入拒绝比较必命中", rc == 1 and d.get("error") == "GAIN_UNFAIR_COMPARISON", str(d))
bad = copy.deepcopy(BASE)
bad["lineage"]["snapshot"] = "snap-other"
rc, d = rt("gain", dump("g2.json", bad), GOOD_P)
add("gain变异:不同快照拒绝比较必命中", rc == 1 and d.get("error") == "GAIN_UNFAIR_COMPARISON", str(d))

ok = sum(1 for _, c, _ in checks if c)
for name, condition, detail in checks:
    print(("PASS" if condition else "FAIL"), name, ("| " + detail if not condition else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
