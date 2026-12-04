#!/usr/bin/env python3
"""search_tool v3 自测：九命令正向零误杀 + 变异必命中（20 项）。"""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "search_tool.py")
FIX = os.path.join(HERE, "fixtures")
checks = []


def run(cmd, *paths):
    r = subprocess.run([sys.executable, TOOL, cmd] + list(paths), capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:200]}


def tmp_copy(mutate, name, src="good_result.json"):
    d = json.load(open(os.path.join(FIX, src), encoding="utf-8"))
    mutate(d)
    p = os.path.join(tempfile.gettempdir(), name)
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p


def add(name, cond, detail=""):
    checks.append((name, cond, detail))


# 1) dedup 正向：DOI 精确重复 1 组，且预印本/正式版近似候选被发现
rc, d = run("dedup", os.path.join(FIX, "records.json"))
near_pairs = {(n["a"], n["b"]) for n in d.get("near_duplicate_candidates", [])}
add("dedup正向:精确重复+近似候选", rc == 0 and d.get("exact_duplicate_groups") == 1
    and ("R1", "R3") in near_pairs, str(d)[:160])

# 2) dedup 变异：缺文件失败
rc, _ = run("dedup", os.path.join(FIX, "不存在.json"))
add("dedup变异:缺文件->失败", rc == 1, "rc=%d" % rc)

# 3) audit 正向：闭合通过
rc, d = run("audit", os.path.join(FIX, "good_result.json"))
add("audit正向:计数闭合零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:120])

# 4) audit 变异1：少一条判定 -> 闭合失败
def m1(d):
    d["screening"].pop()
rc, d = run("audit", tmp_copy(m1, "a1.json"))
add("audit变异:少一条判定->不闭合", rc == 1 and any("筛选合计" in e for e in d.get("errors", [])), str(d.get("errors"))[:120])

# 5) audit 变异2：未知理由码
def m2(d):
    d["screening"][0]["reason_code"] = "E99"
rc, d = run("audit", tmp_copy(m2, "a2.json"))
add("audit变异:未知理由码->失败", rc == 1 and any("不在字典内" in e for e in d.get("errors", [])), str(d.get("errors"))[:120])

# 6) audit 变异3：纳入判定却用排除码（方向矛盾）
def m3(d):
    d["screening"][0]["reason_code"] = "E3"
rc, d = run("audit", tmp_copy(m3, "a3.json"))
add("audit变异:码族与方向矛盾->失败", rc == 1 and any("矛盾" in e for e in d.get("errors", [])), str(d.get("errors"))[:120])

# 7) agreement 正向：一致率/kappa/分歧条数
rc, d = run("agreement", os.path.join(FIX, "pairs.json"))
add("agreement正向:一致率与kappa",
    rc == 0 and abs(d.get("decision_agreement", 0) - 2 / 3) < 1e-3
    and abs(d.get("cohen_kappa", 0) - 1 / 3) < 1e-3 and len(d.get("disagreements", [])) == 3,
    str({k: d.get(k) for k in ("decision_agreement", "cohen_kappa")}))

# 8) agreement 变异：空 pairs 失败
p = os.path.join(tempfile.gettempdir(), "p0.json")
json.dump({"pairs": []}, open(p, "w"))
rc, _ = run("agreement", p)
add("agreement变异:空pairs->失败", rc == 1, "rc=%d" % rc)

# 9) schema 正向
rc, d = run("schema", os.path.join(FIX, "good_result.json"))
add("schema正向:合规结果零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:120])

# 10) schema 变异：记录缺来源
def m4(d):
    d["records"][0].pop("source")
rc, d = run("schema", tmp_copy(m4, "s1.json"))
add("schema变异:记录缺source->失败", rc == 1 and any("source" in e for e in d.get("errors", [])), str(d.get("errors"))[:120])

# 11) normalize 正向：各库字段覆盖率 + 缺失/未知区分
rc, d = run("normalize", os.path.join(FIX, "records.json"))
r3 = next((x for x in d.get("normalized", []) if x.get("id") == "R3"), {})
add("normalize正向:覆盖率与缺失标记", rc == 0 and d.get("ok")
    and d.get("field_coverage", {}).get("PubMed", {}).get("doi") == "2/2"
    and r3.get("field_status", {}).get("doi") == "missing",
    str(d.get("field_coverage"))[:160])

# 12) normalize 变异：year 占位符 "N/A" 必须判 unknown 而非 missing
def n1(d):
    d["records"][0]["year"] = "N/A"
rc, d = run("normalize", tmp_copy(n1, "n1.json", "records.json"))
st = d.get("normalized", [{}])[0].get("field_status", {})
add("normalize变异:占位符->unknown非missing", rc == 0 and st.get("year") == "unknown", str(st)[:120])

# 13) merge 正向：R1/R2 按 DOI 合并成 1 条，4 进 4 出变 4，字段来源保留
rc, d = run("merge", os.path.join(FIX, "records.json"))
m0 = next((x for x in d.get("records", []) if x.get("merged_from")), {})
add("merge正向:重复组合并+字段来源", rc == 0 and d.get("output") == 4
    and d.get("merged_groups") == 1 and d.get("conflicts_total") == 0
    and m0.get("field_sources", {}).get("doi") in ("PubMed", "Scopus"),
    str({k: d.get(k) for k in ("output", "merged_groups", "conflicts_total")}))

# 14) merge 变异：重复组年份冲突 -> 必须记录冲突且优先级胜者确定（PubMed 2021）
def n2(d):
    d["records"][1]["year"] = 2022
rc, d = run("merge", tmp_copy(n2, "m2.json", "records.json"))
m0 = next((x for x in d.get("records", []) if x.get("merged_from")), {})
conf = (m0.get("conflicts") or [{}])[0]
add("merge变异:字段冲突->记录不静默", rc == 0 and d.get("conflicts_total") == 1
    and conf.get("field") == "year" and str(conf.get("winner")) == "2021",
    str(conf)[:160])

# 15) trace 正向：四条记录回溯链完整
rc, d = run("trace", os.path.join(FIX, "good_result.json"))
add("trace正向:回溯链完整零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:120])

# 16) trace 变异：删 raw_snippet -> 必失败
def t1(d):
    d["records"][0].pop("raw_snippet")
rc, d = run("trace", tmp_copy(t1, "t1.json"))
add("trace变异:缺原始响应片段->失败", rc == 1 and any("raw_snippet" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:120])

# 17) gain 正向：同案例同输入，kappa 差 0.36，R2 判定变化被指认
rc, d = run("gain", os.path.join(FIX, "baseline_result.json"), os.path.join(FIX, "good_result.json"))
add("gain正向:公平对照+差异指认", rc == 0 and d.get("ok")
    and abs(d.get("delta", {}).get("kappa", 0) - 0.36) < 1e-3
    and d.get("decision_changes") == ["R2"],
    str({k: d.get(k) for k in ("delta", "decision_changes")})[:160])

# 18) gain 变异：case_id 不同 -> 对照无效必失败
def g1(d):
    d["case_id"] = "case-999"
rc, d = run("gain", tmp_copy(g1, "g1.json", "baseline_result.json"), os.path.join(FIX, "good_result.json"))
add("gain变异:case_id不同->对照无效", rc == 1 and any("case_id" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:120])

# 19) degrade 正向：声明的库均有记录，无静默缺口
rc, d = run("degrade", os.path.join(FIX, "good_result.json"))
add("degrade正向:无静默缺口零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:120])

# 20) degrade 变异：声明 WebOfScience 却零记录无说明 -> 必失败
def d1(d):
    d["sources"].append("WebOfScience")
rc, d = run("degrade", tmp_copy(d1, "d1.json"))
add("degrade变异:静默缺口->失败", rc == 1 and any("静默缺口" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:120])

ok = 0
for name, cond, detail in checks:
    print(("PASS" if cond else "FAIL"), name, ("| " + detail if not cond else ""))
    ok += 1 if cond else 0
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
