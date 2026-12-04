#!/usr/bin/env python3
"""search_tool v3 自测：十命令正向零误杀 + 变异必命中（v2 十项 + v3 十六项）。"""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "search_tool.py")
FIX = os.path.join(HERE, "fixtures")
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

# ---------- v3 专利专项：六命令 正向零误杀 + 变异必命中 ----------

def tmp_fixture(src, mutate, name):
    d = json.load(open(os.path.join(FIX, src), encoding="utf-8"))
    mutate(d)
    p = os.path.join(tempfile.gettempdir(), name)
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p

# 11) pnorm 正向：五种格式全部规范化
rc, d = run("pnorm", os.path.join(FIX, "patent_numbers.json"))
add("pnorm正向:全格式规范化零误杀", rc == 0 and d.get("ok")
    and d["results"][0]["normalized"] == "US10234567B2"
    and d["results"][2]["normalized"] == "WO2019123456A1", str(d.get("errors"))[:120])

# 12) pnorm 变异1：未知国别代码 -> 失败
def pn1(d):
    d["numbers"].append("XX123456A")
rc, d = run("pnorm", tmp_fixture("patent_numbers.json", pn1, "pn1.json"))
add("pnorm变异:未知国别->失败", rc == 1 and any("无法规范化" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:120])

# 13) pnorm 变异2：公开号/授权号混用 -> 失败
def pn2(d):
    d["numbers"].append("CN101234567B")
rc, d = run("pnorm", tmp_fixture("patent_numbers.json", pn2, "pn2.json"))
add("pnorm变异:公开/授权号混用->失败", rc == 1 and len(d.get("kind_code_conflicts", [])) == 1,
    str(d.get("errors"))[:120])

# 14) family 正向：简单族3组 + 扩展族并成1组 + 无优先权1条
rc, d = run("family", os.path.join(FIX, "patent_family.json"))
add("family正向:简单/扩展双口径零误杀", rc == 0 and len(d.get("simple_families", [])) == 3
    and len(d.get("extended_families", [])) == 1
    and len(d["extended_families"][0]["members"]) == 4
    and d.get("unassigned_no_priority") == ["JP2020123456A"], str(d.get("errors"))[:120])

# 15) family 变异：同号多优先权 -> 数据矛盾必命中
def fm1(d):
    d["records"].append({"id": "P6", "patent_no": "CN101234567A", "priorities": ["CN2022999888"]})
rc, d = run("family", tmp_fixture("patent_family.json", fm1, "fm1.json"))
add("family变异:同号多优先权->失败", rc == 1 and any("数据矛盾" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:120])

# 16) legal 正向：三条官方登记（含一条合规未知）通过
rc, d = run("legal", os.path.join(FIX, "legal_status.json"))
add("legal正向:官方登记零误杀", rc == 0 and d.get("ok") and d.get("checked") == 3,
    str(d.get("errors"))[:120])

# 17) legal 变异1：转载页面当登记依据 -> 失败
def lg1(d):
    d["statuses"][0]["source_kind"] = "aggregator"
rc, d = run("legal", tmp_fixture("legal_status.json", lg1, "lg1.json"))
add("legal变异:转载当登记->失败", rc == 1 and any("登记依据" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:120])

# 18) legal 变异2：状态日期滞后>90天 -> 失败
def lg2(d):
    d["statuses"][1]["status_date"] = "2026-01-01"
rc, d = run("legal", tmp_fixture("legal_status.json", lg2, "lg2.json"))
add("legal变异:状态滞后>90天->失败", rc == 1 and any("滞后" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:120])

# 19) legal 变异3：同号状态冲突 -> 失败
def lg3(d):
    d["statuses"].append({"patent_no": "CN101234567A", "legal_status": "失效",
                          "source_kind": "official_registry", "status_source": "CNIPA 著录项目",
                          "status_date": "2026-11-15"})
rc, d = run("legal", tmp_fixture("legal_status.json", lg3, "lg3.json"))
add("legal变异:同号状态冲突->失败", rc == 1 and any("冲突" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:120])

# 20) license 正向：绿黄红齐备且红源有降级方案
rc, d = run("license", os.path.join(FIX, "licenses.json"))
add("license正向:绿黄红分级零误杀", rc == 0 and d.get("ok")
    and d.get("grade_count") == {"green": 1, "yellow": 1, "red": 1}, str(d.get("errors"))[:120])

# 21) license 变异：红源缺降级方案 -> 失败
def lc1(d):
    d["sources"][2].pop("degrade_plan")
rc, d = run("license", tmp_fixture("licenses.json", lc1, "lc1.json"))
add("license变异:红源缺降级方案->失败", rc == 1 and any("degrade_plan" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:120])

# 22) quote 正向：逐字命中 + 定位到 claim/字段
rc, d = run("quote", os.path.join(FIX, "quotes.json"))
add("quote正向:逐字引文零误杀", rc == 0 and d.get("ok") and d.get("checked") == 2,
    str(d.get("errors"))[:120])

# 23) quote 变异1：引文被改写（非逐字） -> 失败
def qt1(d):
    d["claims"][0]["evidence_snippet"] = "a method of preparing a catalyst with step (a)"
rc, d = run("quote", tmp_fixture("quotes.json", qt1, "qt1.json"))
add("quote变异:引文非逐字->失败", rc == 1 and any("逐字" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:120])

# 24) quote 变异2：定位模糊 -> 失败
def qt2(d):
    d["claims"][1]["evidence_location"] = "文中某处"
rc, d = run("quote", tmp_fixture("quotes.json", qt2, "qt2.json"))
add("quote变异:定位模糊->失败", rc == 1 and any("定位" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:120])

# 25) gain 正向：公平对照下真算质量/效率增益
rc, d = run("gain", os.path.join(FIX, "gain.json"))
add("gain正向:对照计算零误杀", rc == 0 and abs(d.get("quality_gain_mean", 0) - 0.4667) < 1e-3
    and abs(d["efficiency_saved"]["manual_checks"] - 0.7) < 1e-3, str(d)[:160])

# 26) gain 变异：同输入条件不成立 -> 增益不可比，失败
def gn1(d):
    d["same_input"] = False
rc, d = run("gain", tmp_fixture("gain.json", gn1, "gn1.json"))
add("gain变异:非同输入->失败", rc == 1 and any("same_input" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:120])

ok = 0
for name, cond, detail in checks:
    print(("PASS" if cond else "FAIL"), name, ("| " + detail if not cond else ""))
    ok += 1 if cond else 0
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
