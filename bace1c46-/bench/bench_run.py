#!/usr/bin/env python3
"""search_tool v3 自测：七命令正向零误杀 + 变异必命中 + SKILL.md 异常覆盖机检。"""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "search_tool.py")
FIX = os.path.join(HERE, "fixtures")
SKILL = os.path.join(HERE, "..", "SKILL.md")
checks = []


def run(cmd, path):
    r = subprocess.run([sys.executable, TOOL, cmd, path], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:200]}


def tmp_copy(mutate, name):
    d = json.load(open(os.path.join(FIX, "good_result.json"), encoding="utf-8"))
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

# 11) audit 正向：内嵌 A/B 双标注且声明值与重算一致 -> 零误杀
def m_dual(d, kappa=0.6):
    for s in list(d["screening"]):
        b = dict(s); b["annotator"] = "B"
        if s["record_id"] == "R3":
            b["decision"] = "maybe"
        d["screening"].append(b)
    d["agreement"] = {"decision_agreement": 0.75, "cohen_kappa": kappa, "n": 4}
rc, d = run("audit", tmp_copy(m_dual, "a4.json"))
add("audit正向:双标注重算一致零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:160])

# 12) audit 变异：声明 kappa 与 screening 重算不符（编造指标）-> 必命中
rc, d = run("audit", tmp_copy(lambda d: m_dual(d, kappa=0.9), "a5.json"))
add("audit变异:声明κ与重算不符->失败", rc == 1 and any("重算" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# 13) evidence 正向：逐字引文 + 句/字段级定位 -> 零误杀
rc, d = run("evidence", os.path.join(FIX, "good_result.json"))
add("evidence正向:逐字引文+定位锚点零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:160])

# 14) evidence 变异：片段不在原文（复述/编造）-> 必命中
def m5(d):
    d["screening"][0]["evidence_snippet"] = "this paraphrased sentence never appears in the record"
rc, d = run("evidence", tmp_copy(m5, "e1.json"))
add("evidence变异:片段非原文逐字->失败", rc == 1 and any("逐字子串" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# 15) evidence 变异：定位模糊无锚点 -> 必命中
def m6(d):
    d["screening"][0]["evidence_location"] = "摘要里"
rc, d = run("evidence", tmp_copy(m6, "e2.json"))
add("evidence变异:模糊定位->失败", rc == 1 and any("锚点" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# 16) gain 正向：同输入同权限对照，准确率/改善记录/人工节省正确
rc, d = run("gain", os.path.join(FIX, "gain_input.json"))
add("gain正向:对照指标计算正确",
    rc == 0 and d.get("baseline_accuracy") == 0.5 and d.get("skill_accuracy") == 1.0
    and d.get("improved_records") == ["R2", "R3"] and d.get("regressed_records") == []
    and d.get("manual_checks_saved") == 0.625,
    str({k: d.get(k) for k in ("baseline_accuracy", "skill_accuracy", "manual_checks_saved")}))

# 17) gain 变异：两边记录集不一致（违反同输入同权限）-> 必命中
p = os.path.join(tempfile.gettempdir(), "g1.json")
gj = json.load(open(os.path.join(FIX, "gain_input.json"), encoding="utf-8"))
gj["skill"].pop("R4")
json.dump(gj, open(p, "w", encoding="utf-8"), ensure_ascii=False)
rc, d = run("gain", p)
add("gain变异:记录集不一致->失败", rc == 1 and "记录集" in d.get("error", ""), str(d)[:160])

# 18) grade 正向：四档按显式阈值汇总，规则回显
rc, d = run("grade", os.path.join(FIX, "grade_input.json"))
add("grade正向:阈值汇总+规则回显",
    rc == 0 and d.get("overall") == "中风险（存疑）" and "可能存在" in d.get("rule_applied", "")
    and "低风险" in (d.get("thresholds") or {}), str(d)[:160])

# 19) grade 变异：有等级却无证据（未按规则弃权）-> 必命中
p = os.path.join(tempfile.gettempdir(), "g2.json")
gj = json.load(open(os.path.join(FIX, "grade_input.json"), encoding="utf-8"))
gj["dimensions"][0].pop("evidence_snippet")
json.dump(gj, open(p, "w", encoding="utf-8"), ensure_ascii=False)
rc, d = run("grade", p)
add("grade变异:有等级无证据->失败", rc == 1 and any("弃权" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# 20) schema 变异：gain 缺计算命令 -> 必命中
def m7(d):
    d["gain"].pop("command")
rc, d = run("schema", tmp_copy(m7, "s2.json"))
add("schema变异:gain缺计算命令->失败", rc == 1 and any("command" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# 21) 文档正向：SKILL.md 异常处置表覆盖题面点名的失败情形
NAMED = ["全文不可得", "仅有摘要", "图表不可解析", "预印本", "语言", "关键证据缺失"]
skill_text = open(SKILL, encoding="utf-8").read()
add("文档正向:SKILL异常表覆盖题面点名情形", all(k in skill_text for k in NAMED),
    "缺: " + ",".join(k for k in NAMED if k not in skill_text))

# 22) 文档变异：删掉点名情形 -> 机检必命中
stripped = "\n".join(l for l in skill_text.splitlines()
                     if "图表不可解析" not in l and "关键证据缺失" not in l)
add("文档变异:删掉点名情形->必命中", not all(k in stripped for k in NAMED))

ok = 0
for name, cond, detail in checks:
    print(("PASS" if cond else "FAIL"), name, ("| " + detail if not cond else ""))
    ok += 1 if cond else 0
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
