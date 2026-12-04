#!/usr/bin/env python3
"""interp_tool 自测：五段结构、异常维度绑定、原因可检验性排序、复核可执行、
逐字引文/定位/真算可核验、gain 同输入同权限对照、异常处置六类覆盖、闭环跑通。
每条机检：正向零误杀 + 变异必命中。"""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "interp_tool.py")
TMP = tempfile.mkdtemp()
checks = []


def run(*a):
    r = subprocess.run([sys.executable, TOOL, *a], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:200]}


def dump(n, o):
    p = os.path.join(TMP, n); json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False); return p


def add(n, c, d=""):
    checks.append((n, c, d))


def mut(**kw):
    b = json.loads(json.dumps(GOOD))
    for path, val in kw.items():
        cur = b
        keys = path.split(".")
        for k in keys[:-1]:
            cur = cur[int(k)] if k.isdigit() else cur[k]
        last = keys[-1]
        if val is None:
            cur.pop(last if not last.isdigit() else int(last), None)
        else:
            cur[int(last) if last.isdigit() else last] = val
    return b


GOOD = {
    "case_id": "c1", "status": "issues", "analysis_version": "v1",
    "data_sources": [{"file": "exp1.csv", "field": "OD600", "threshold": "3σ", "version": "v2"}],
    "trends": [{"direction": "随浓度上升", "interval": "0-100μM", "control": "vehicle", "fitting": "logistic",
                "knee": "50μM", "deviation": "+15%",
                "locator": "exp1.csv#OD600", "quote": "0,12,25,48,96μM: 0.08,0.21,0.45,0.83,0.91"}],
    "anomalies": [{"dimension": "batch=3 通道B", "severity": "major", "threshold": "3σ",
                   "deviation": "偏离对照 2.8σ", "evidence": "exp1.csv OD600",
                   "locator": "exp1.csv#OD600", "quote": "batch3 通道B OD600=0.61, 对照=0.45"}],
    "causes": [{"candidate": "加样误差", "evidence_support": "同批复孔一致", "evidence_exclude": "非全局",
                "correlation_risk": "低", "testability": 3,
                "locator": "exp1.csv#OD600", "quote": "复孔 CV=38%"},
               {"candidate": "批次效应", "evidence_support": "跨批重现", "evidence_exclude": "单批",
                "correlation_risk": "中", "testability": 2,
                "locator": "exp1.csv#OD600", "quote": "batch3 均值偏离 batch1/2 超过 2σ"}],
    "recheck_steps": [{"action": "回查 OD600 原始列", "target": "exp1.csv/OD600"}],
    "next_experiments": [{"change": "加 3 个复孔", "rationale": "区分加样误差与真差异"}],
    "unexplained": [],
    "gain": {"method": "基础Agent与本Skill同输入同权限各跑一次，diff 五段命中条目数",
             "baseline": {"trend_agreement": 0.4, "anomaly_hit": 0.5, "rework_items": 6},
             "skill": {"trend_agreement": 0.9, "anomaly_hit": 1.0, "rework_items": 1}},
    "exception_log": [{"type": "insufficient_replicates", "signal": "复孔 n=2<3 且 CV=38%>30%",
                       "action": "标低置信，补 3 复孔后重判"}],
    "unchecked": [], "uncertainty": [], "change_log": []
}

# ---- interp_check：五段结构（保留已验证机检） ----
rc, d = run("interp_check", dump("g.json", GOOD))
add("interp正向:五段合规零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:150])

bad = mut(**{"anomalies.0.dimension": "某批数据"})
rc, d = run("interp_check", dump("g1.json", bad))
add("interp变异:异常未绑定维度->被抓", rc == 1 and any("dimension" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = mut(**{"anomalies.0.threshold": None})
rc, d = run("interp_check", dump("g2.json", bad))
add("interp变异:缺阈值->被抓", rc == 1 and any("threshold" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = mut(**{"causes.0.testability": 1})  # 破坏降序
rc, d = run("interp_check", dump("g3.json", bad))
add("interp变异:原因未按可检验性降序->被抓", rc == 1 and any("降序" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = mut(**{"recheck_steps.0.target": None})
rc, d = run("interp_check", dump("g4.json", bad))
add("interp变异:复核无可执行目标->被抓", rc == 1 and any("target" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

# ---- schema：交付契约（保留已验证机检） ----
rc, d = run("schema", dump("s.json", GOOD))
add("schema正向:合规", rc == 0 and d.get("ok"), str(d.get("errors"))[:150])

bad = mut(**{"data_sources.0.field": None})
rc, d = run("schema", dump("s1.json", bad))
add("schema变异:数据源缺字段->被抓", rc == 1, str(d.get("errors"))[:150])

# ---- trace_check：逐字引文回原文/定位到句或字段/真算不编造 ----
rc, d = run("trace_check", dump("t.json", GOOD))
add("trace正向:引文+定位+数值合规零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:150])

bad = mut(**{"trends.0.locator": None})
rc, d = run("trace_check", dump("t1.json", bad))
add("trace变异:缺定位(locator)->被抓", rc == 1 and any("定位" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = mut(**{"anomalies.0.quote": None})
rc, d = run("trace_check", dump("t2.json", bad))
add("trace变异:缺逐字引文(quote)->被抓", rc == 1 and any("quote" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = mut(**{"anomalies.0.deviation": "明显偏高"})
rc, d = run("trace_check", dump("t3.json", bad))
add("trace变异:偏离无数值(编造)->被抓", rc == 1 and any("数值" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = mut(**{"trends.0.locator": "ghost.csv#x"})
rc, d = run("trace_check", dump("t4.json", bad))
add("trace变异:定位到未登记文件->被抓", rc == 1 and any("未定位" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

# ---- gain_check：同输入同权限对照 ----
rc, d = run("gain_check", dump("n.json", GOOD))
add("gain正向:baseline/skill对照合规零误杀", rc == 0 and d.get("ok") and d.get("delta", {}).get("anomaly_hit") == 0.5,
    str(d.get("errors"))[:150])

bad = mut(**{"gain": {}})
rc, d = run("gain_check", dump("n1.json", bad))
add("gain变异:gain为空->被抓", rc == 1, str(d.get("errors"))[:150])

bad = mut(**{"gain.baseline": None})
rc, d = run("gain_check", dump("n2.json", bad))
add("gain变异:缺baseline对照->被抓", rc == 1 and any("baseline" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = mut(**{"gain.method": None})
rc, d = run("gain_check", dump("n3.json", bad))
add("gain变异:缺对照方法/计算命令->被抓", rc == 1 and any("method" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

# ---- exceptions_check：题面点名六类失败情形逐条处置 ----
rc, d = run("exceptions_check", dump("e.json", GOOD))
add("exc正向:signal+action+合法type零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:150])

bad = mut(**{"exception_log.0.signal": None})
rc, d = run("exceptions_check", dump("e1.json", bad))
add("exc变异:缺识别信号->被抓", rc == 1 and any("signal" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = mut(**{"exception_log.0.action": None})
rc, d = run("exceptions_check", dump("e2.json", bad))
add("exc变异:缺具体动作->被抓", rc == 1 and any("action" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = mut(**{"exception_log.0.type": "weird"})
rc, d = run("exceptions_check", dump("e3.json", bad))
add("exc变异:type非题面点名六类->被抓", rc == 1 and any("type" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

bad = mut(**{"exception_log": []})
rc, d = run("exceptions_check", dump("e4.json", bad))
add("exc变异:status=issues但零留痕->被抓", rc == 1 and any("留痕" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

# ---- selfcheck：闭环跑通 ----
rc, d = run("selfcheck", dump("c.json", GOOD))
add("selfcheck正向:五项机检闭环全绿", rc == 0 and d.get("ok") and len(d.get("stages", {})) == 5, str(d)[:150])

bad = mut(**{"anomalies.0.threshold": None})
rc, d = run("selfcheck", dump("c1.json", bad))
add("selfcheck变异:任一机检失败->闭环被抓", rc == 1 and d.get("stages", {}).get("interp_check", {}).get("rc") == 1, str(d)[:150])

ok = sum(1 for _, c, _ in checks if c)
for n, c, dd in checks:
    print(("PASS" if c else "FAIL"), n, ("| " + dd if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
