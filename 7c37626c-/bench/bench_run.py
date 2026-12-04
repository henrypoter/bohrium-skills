#!/usr/bin/env python3
"""全量自测：证据逐字回链、支持度分档、交付校验、变量表 origin 纪律、推导闭环、
gain 对照、run_case 端到端闭环、verify 自测与代入无解异常。正向零误杀+变异必命中。"""
import hashlib, json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
TOOL = os.path.join(SCRIPTS, "read_tool.py")
VERIFY = os.path.join(SCRIPTS, "verify.py")
RUNCASE = os.path.join(SCRIPTS, "run_case.py")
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


SRC = "我们在45例样本中观察到显著差异。机制研究表明X蛋白起关键作用。"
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

# ---------- symbol_check: 变量表 origin 纪律(讲得清) ----------
SYMS = {"case_id": "c1", "symbol_table": [
    {"symbol": "G", "latex": "G", "meaning": "引力常量", "unit": "m^3/(kg*s^2)",
     "origin": "explicit_in_text", "sources": ["正文第2段"]},
    {"symbol": "v", "subscript": "esc", "latex": "v_{esc}", "meaning": "逃逸速度",
     "unit": None, "origin": "inferred_from_context", "basis": "公式 v_esc=sqrt(2GM/R) 语境"},
    {"symbol": "tau", "latex": "\\tau", "meaning": None, "unit": None, "origin": "unknown"}]}
rc, d = run("symbol_check", dump("s1.json", SYMS))
add("symbol正向:三种origin合规零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:150])

bad = json.loads(json.dumps(SYMS)); bad["symbol_table"][0]["origin"] = "from_text"
rc, d = run("symbol_check", dump("s2.json", bad))
add("symbol变异:origin非法被抓", rc == 1 and any("origin 非法" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = json.loads(json.dumps(SYMS)); bad["symbol_table"][2]["meaning"] = "弛豫时间(按常识)"
rc, d = run("symbol_check", dump("s3.json", bad))
add("symbol变异:unknown却常识补写被抓", rc == 1 and any("禁止按常识补写" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = json.loads(json.dumps(SYMS)); bad["symbol_table"][1].pop("basis")
rc, d = run("symbol_check", dump("s4.json", bad))
add("symbol变异:inferred缺依据被抓", rc == 1 and any("basis" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

# ---------- deriv_check: 推导步骤闭环(推得顺) ----------
DER = {"case_id": "c1",
       "formulas": [{"id": "eq-esc"}, {"id": "eq-ke"}],
       "derivation_steps": [
           {"id": "step-0", "operation": "动能=引力势能积分", "assumptions": ["保守力场"],
            "depends_on": ["eq-ke"], "evidence": "正文第3段"},
           {"id": "step-1", "operation": "解出 v_esc", "assumptions": [],
            "depends_on": ["eq-esc", "step-0"], "evidence": None,
            "evidence_note": "材料未给此步,为标准代数整理"}],
       "limitations": []}
rc, d = run("deriv_check", dump("d1.json", DER))
add("deriv正向:跨公式引用闭环零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:150])

bad = json.loads(json.dumps(DER)); bad["derivation_steps"][1]["depends_on"] = ["eq-missing"]
rc, d = run("deriv_check", dump("d2.json", bad))
add("deriv变异:悬空引用被抓", rc == 1 and any("悬空" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = json.loads(json.dumps(DER)); bad["derivation_steps"][0].pop("operation")
rc, d = run("deriv_check", dump("d3.json", bad))
add("deriv变异:缺operation被抓", rc == 1 and any("operation" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = json.loads(json.dumps(DER)); bad["derivation_steps"][1].pop("evidence_note")
rc, d = run("deriv_check", dump("d4.json", bad))
add("deriv变异:evidence空且未说明被抓", rc == 1 and any("evidence" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

# ---------- gain_check: 使用增益对照(同输入同权限) ----------
GAIN = {"case_id": "c1", "gain": {
    "same_input": "case.json@sha256:demo", "same_budget": "64 requests / 900 s",
    "baseline": {"metrics": {"symbols_with_source": 2, "numeric_checks_run": 0}},
    "skill": {"metrics": {"symbols_with_source": 4, "numeric_checks_run": 1}},
    "commands": "python3 scripts/read_tool.py gain_check result.json",
    "method": "同案例同预算各跑一次,按 symbol_table/verification 条目计数"}}
rc, d = run("gain_check", dump("ga1.json", GAIN))
add("gain正向:合规对照零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:150])

bad = json.loads(json.dumps(GAIN)); bad["gain"]["baseline"]["metrics"] = {"quality": "good"}
rc, d = run("gain_check", dump("ga2.json", bad))
add("gain变异:非数值指标被抓", rc == 1 and any("非数值" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = json.loads(json.dumps(GAIN)); bad["gain"].pop("same_budget"); bad["gain"].pop("commands"); bad["gain"].pop("method")
rc, d = run("gain_check", dump("ga3.json", bad))
add("gain变异:缺同预算与计算命令被抓", rc == 1 and any("same_budget" in e for e in d.get("errors", []))
    and any("method" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = {"case_id": "c1", "gain": {}}
rc, d = run("gain_check", dump("ga4.json", bad))
add("gain变异:空gain被抓", rc == 1, str(d.get("errors"))[:120])

# ---------- run_case 端到端闭环(认得准->骨架可交付) ----------
DEMO_XML = ('<formulas><math id="eq-esc"><mrow><msub><mi>v</mi><mi>esc</mi></msub>'
            '<mo>=</mo><msqrt><mfrac><mrow><mn>2</mn><mi>G</mi><mi>M</mi></mrow>'
            '<mi>R</mi></mfrac></msqrt></mrow></math></formulas>')
ind = os.path.join(TMP, "input"); outd = os.path.join(TMP, "out"); wrk = os.path.join(TMP, "work")
os.makedirs(os.path.join(ind, "artifacts"))
json.dump({"case_id": "demo", "output_contract": {"case_id": "", "status": ""}},
          open(os.path.join(ind, "case.json"), "w", encoding="utf-8"))
open(os.path.join(ind, "artifacts", "source-formulas.xml"), "w", encoding="utf-8").write(DEMO_XML)
env = dict(os.environ, WORK_DIR=wrk)
r = subprocess.run([sys.executable, RUNCASE, ind, outd], capture_output=True, text=True, env=env)
skel = None
try:
    skel = json.load(open(os.path.join(outd, "result.json"), encoding="utf-8"))
except Exception:
    pass
add("闭环:run_case骨架可解析+公式还原",
    r.returncode == 0 and skel and skel.get("case_id") == "demo"
    and len(skel.get("formulas", [])) == 1
    and "\\frac" in skel["formulas"][0]["latex"]
    and len(skel.get("symbol_table", [])) == 4,
    (r.stdout + r.stderr)[:200])
h16 = hashlib.sha256(DEMO_XML.encode("utf-8")).hexdigest()[:16]
add("闭环:formula_version哈希正确",
    bool(skel) and (skel.get("formula_version") or {}).get("sha256_16") == h16,
    str(skel.get("formula_version") if skel else None)[:150])

ind2 = os.path.join(TMP, "input2"); outd2 = os.path.join(TMP, "out2")
os.makedirs(ind2)
json.dump({"case_id": "demo-nofx"}, open(os.path.join(ind2, "case.json"), "w", encoding="utf-8"))
r = subprocess.run([sys.executable, RUNCASE, ind2, outd2], capture_output=True, text=True,
                   env=dict(os.environ, WORK_DIR=os.path.join(TMP, "work2")))
skel2 = None
try:
    skel2 = json.load(open(os.path.join(outd2, "result.json"), encoding="utf-8"))
except Exception:
    pass
add("闭环变异:无公式表示诚实降级insufficient_evidence",
    r.returncode == 0 and skel2 and not skel2.get("formulas")
    and any("insufficient_evidence" in u for u in skel2.get("uncertainty", [])),
    (r.stdout + r.stderr)[:200])

# ---------- verify: 自测 + 代入无解异常(算得回/异常处置) ----------
r = subprocess.run([sys.executable, VERIFY, "selftest"], capture_output=True, text=True)
add("verify:selftest全绿", r.returncode == 0 and "11/11" in r.stdout, (r.stdout + r.stderr)[-150:])

spec = dump("num-nosol.json", {"checks": [{"name": "nosol", "expr": "sqrt(x)",
                                           "values": {"x": -1}, "expected": 1.0}]})
r = subprocess.run([sys.executable, VERIFY, "num", spec], capture_output=True, text=True)
try:
    nd = json.loads(r.stdout)
except Exception:
    nd = {}
add("verify变异:代入无解记error不误判match",
    r.returncode == 0 and nd.get("results") and nd["results"][0].get("match") is False
    and "error" in nd["results"][0] and nd.get("warning"),
    (r.stdout + r.stderr)[:200])

ok = sum(1 for _, c, _ in checks if c)
for n, c, dd in checks:
    print(("PASS" if c else "FAIL"), n, ("| " + dd if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
