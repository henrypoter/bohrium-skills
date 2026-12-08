#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lit-research litkit 回归 bench（黑盒）。

用法：python3 bench/bench_run.py
- 只经 subprocess 调用 litkit.py，不 import 引擎内部；
- 夹具全部在临时目录合成，跑完自动清理；
- 每个检查断言：退出码 + 信封 status + 必中码 ⊆ violations（正向 violations 必须空）
  + stderr 无 Traceback；
- 覆盖 14 命令：decompose/plan/quote/matrix/screen/kappa/quality/trend/replay/
  assess(question|compare|novelty|feasibility)/audit/gain/spec/selftest；
- 末尾打印 PASS x/y 并 exit 0/1。
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LITKIT = os.path.join(ROOT, "scripts", "litkit.py")

RESULTS = []  # (name, ok, detail)


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print("%s %s%s" % ("PASS" if ok else "FAIL", name,
                       (" -- " + detail) if (detail and not ok) else ""))


def run(args, cwd=None):
    """黑盒跑一次 litkit；返回 (exit_code, envelope|None, stderr)。"""
    proc = subprocess.run([sys.executable, LITKIT] + list(args),
                          capture_output=True, text=True, cwd=cwd)
    env = None
    try:
        env = json.loads(proc.stdout)
    except ValueError:
        pass
    return proc.returncode, env, proc.stderr


def no_traceback(stderr):
    return "Traceback" not in (stderr or "")


def codes(env):
    return [v.get("code") for v in (env or {}).get("violations", [])]


def assert_pass(name, rc, env, stderr):
    ok = (rc == 0 and env is not None and env.get("status") == "pass"
          and env.get("violations") == [] and no_traceback(stderr))
    check(name, ok, "rc=%s status=%s viol=%s stderr=%r"
          % (rc, (env or {}).get("status"), codes(env), stderr[:200]))
    return ok


def assert_hit(name, rc, env, stderr, *want_codes):
    got = codes(env)
    ok = (rc == 1 and env is not None and env.get("status") == "violation"
          and all(w in got for w in want_codes) and no_traceback(stderr))
    check(name, ok, "rc=%s status=%s want=%s got=%s stderr=%r"
          % (rc, (env or {}).get("status"), want_codes, got, stderr[:200]))
    return ok


def assert_error(name, rc, env, stderr, want_code=None):
    ecode = ((env or {}).get("metrics", {}).get("error") or {}).get("code")
    ok = (rc == 2 and env is not None and env.get("status") == "error"
          and no_traceback(stderr)
          and (want_code is None or ecode == want_code))
    check(name, ok, "rc=%s status=%s code=%s stderr=%r"
          % (rc, (env or {}).get("status"), ecode, stderr[:200]))
    return ok


def wj(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(obj, ensure_ascii=False, indent=2))


def wjsonl(path, rows):
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


Q6 = ("在 2015-2024 年间，相比传统化疗，免疫检查点抑制剂通过 PD-1/PD-L1 通路"
      "对非小细胞肺癌患者无进展生存期（PFS）的影响：基于随机对照试验与荟萃分析"
      "的系统综述，核查其疗效结论是否有 RCT 级别循证证据支持？")


# ================================================================ decompose
def t_decompose(td):
    qp = os.path.join(td, "q.txt")
    with open(qp, "w", encoding="utf-8") as fh:
        fh.write(Q6 + "\n")
    rc, env, err = run(["decompose", "--question", qp,
                        "--out", os.path.join(td, "plan.json")])
    ok = assert_pass("decompose/positive-six-slots", rc, env, err)
    if ok:
        cov = env["metrics"]["coverage"]
        check("decompose/coverage-all-true", all(cov.values()), str(cov))

    qp2 = os.path.join(td, "q_notime.txt")
    with open(qp2, "w", encoding="utf-8") as fh:
        fh.write("相比传统化疗，免疫检查点抑制剂通过 PD-1 通路对非小细胞肺癌的 PFS "
                 "影响：基于随机对照试验的荟萃分析，核查是否有 RCT 证据支持？\n")
    rc, env, err = run(["decompose", "--question", qp2,
                        "--out", os.path.join(td, "plan2.json")])
    assert_hit("decompose/no-timeframe->SLOT_UNCOVERED", rc, env, err,
               "SLOT_UNCOVERED")


# ================================================================ plan
def t_plan(td):
    qp = os.path.join(td, "q.txt")
    with open(qp, "w", encoding="utf-8") as fh:
        fh.write(Q6 + "\n")
    plan_p = os.path.join(td, "plan.json")
    run(["decompose", "--question", qp, "--out", plan_p])
    rc, env, err = run(["plan", "--plan", plan_p,
                        "--out", os.path.join(td, "sp.json")])
    assert_pass("plan/positive", rc, env, err)

    bad = {"question": "q", "slots": {},
           "subquestions": [{"id": "SQ1", "text": "x", "slot": "generic",
                             "query": 'TS=("a" AND ("b")'}]}
    bp = os.path.join(td, "badplan.json")
    wj(bp, bad)
    rc, env, err = run(["plan", "--plan", bp, "--out", os.path.join(td, "sp2.json")])
    assert_hit("plan/unbalanced-parens->SYNTAX_INVALID", rc, env, err,
               "SYNTAX_INVALID")

    dup = {"question": "q", "slots": {},
           "subquestions": [
               {"id": "SQ1", "text": "x", "slot": "generic",
                "query": 'TS=("a" OR "b")'},
               {"id": "SQ2", "text": "y", "slot": "generic",
                "query": 'TS=("a" OR "b")'}]}
    dp = os.path.join(td, "dupplan.json")
    wj(dp, dup)
    rc, env, err = run(["plan", "--plan", dp, "--out", os.path.join(td, "sp3.json")])
    assert_hit("plan/same-query->DUPLICATE_QUERY", rc, env, err,
               "DUPLICATE_QUERY")


# ================================================================ quote
SRC1 = ("median PFS was 6.5 months with ICI versus 5.0 months with chemotherapy.\n"
        "second line of source.\n")


def t_quote(td):
    sd = os.path.join(td, "src")
    os.makedirs(sd)
    with open(os.path.join(sd, "s1.txt"), "w", encoding="utf-8") as fh:
        fh.write(SRC1)
    cl = os.path.join(td, "claims.json")
    wj(cl, [{"id": "C1",
             "quote": "median PFS was 6.5 months with ICI versus 5.0 months with chemotherapy.",
             "source_file": "s1.txt"}])
    rc, env, err = run(["quote", "--source", sd, "--claims", cl])
    assert_pass("quote/positive-verbatim", rc, env, err)

    wj(cl, [{"id": "C1",
             "quote": "median PFS was 6.4 months with ICI versus 5.0 months with chemotherapy.",
             "source_file": "s1.txt"}])
    rc, env, err = run(["quote", "--source", sd, "--claims", cl])
    assert_hit("quote/one-char-off->GHOST_QUOTE", rc, env, err, "GHOST_QUOTE")

    wj(cl, [{"id": "C1", "quote": "anything", "source_file": "ghost.txt"}])
    rc, env, err = run(["quote", "--source", sd, "--claims", cl])
    assert_hit("quote/missing-file->GHOST_SOURCE", rc, env, err, "GHOST_SOURCE")


# ================================================================ matrix
def _matrix_fixture(td):
    sd = os.path.join(td, "src")
    os.makedirs(sd, exist_ok=True)
    with open(os.path.join(sd, "a.txt"), "w", encoding="utf-8") as fh:
        fh.write("ICI improves PFS versus chemotherapy.\nsome other sentence.\n")
    with open(os.path.join(sd, "b.txt"), "w", encoding="utf-8") as fh:
        fh.write("ICI did not improve PFS in the real-world cohort.\n"
                 "RCT evidence is high quality.\n")
    plan = {"subquestions": [{"id": "SQ1"}, {"id": "SQ2"}, {"id": "SQ3"}]}
    pp = os.path.join(td, "plan.json")
    wj(pp, plan)
    entries = [
        {"id": "E1", "subquestion_id": "SQ1", "claim": "c1", "supports": True,
         "quote": "ICI improves PFS versus chemotherapy.", "source_file": "a.txt"},
        {"id": "E2", "subquestion_id": "SQ2", "claim": "c2", "supports": True,
         "quote": "ICI improves PFS versus chemotherapy.", "source_file": "a.txt"},
        {"id": "E3", "subquestion_id": "SQ2", "claim": "c2", "supports": False,
         "quote": "ICI did not improve PFS in the real-world cohort.",
         "source_file": "b.txt"},
        {"id": "E4", "subquestion_id": "SQ3", "claim": "c3", "supports": True,
         "quote": "RCT evidence is high quality.", "source_file": "b.txt"},
    ]
    ev = {"evidence": entries,
          "conflicts": [{"subquestion_id": "SQ2", "for": ["E2"],
                         "against": ["E3"]}]}
    ep = os.path.join(td, "ev.json")
    wj(ep, ev)
    return pp, ep, entries, ev


def t_matrix(td):
    pp, ep, entries, ev = _matrix_fixture(td)
    sd = os.path.join(td, "src")
    rc, env, err = run(["matrix", "--plan", pp, "--evidence", ep,
                        "--source", sd,
                        "--out", os.path.join(td, "matrix.md")])
    ok = assert_pass("matrix/positive-conflict-both-sides", rc, env, err)
    if ok:
        m = json.load(open(os.path.join(td, "matrix.json")))
        check("matrix/conflict-recorded",
              m["stats"]["conflicts"] == 1 and m["stats"]["covered"] == 3,
              str(m["stats"]))

    ev2 = {"evidence": [e for e in entries if e["id"] != "E3"],
           "conflicts": ev["conflicts"]}
    wj(ep, ev2)
    rc, env, err = run(["matrix", "--plan", pp, "--evidence", ep,
                        "--source", sd,
                        "--out", os.path.join(td, "matrix2.md")])
    assert_hit("matrix/drop-against->CONFLICT_UNDISCLOSED", rc, env, err,
               "CONFLICT_UNDISCLOSED")


# ================================================================ screen
def _screen_corpus(dup=False):
    recs = [
        {"id": "a1", "title": "RCT of ICI", "year": 2020, "doi": "10.1/x",
         "type": "rct", "language": "en", "abstract": "rct"},
        {"id": "a2", "title": "A narrative review", "year": 2021,
         "doi": "10.1/y", "type": "review", "language": "en",
         "abstract": "review"},
    ]
    if dup:
        recs.append({"id": "a3", "title": "RCT of ICI report 2", "year": 2020,
                     "doi": "https://doi.org/10.1/X", "type": "rct",
                     "language": "en", "abstract": "dup doi of a1"})
    return recs


def _screen_criteria(prisma=None):
    c = {"include": [{"id": "I1", "desc": "rct/meta",
                      "test": "type in rct|meta"}],
         "exclude": [{"id": "E1", "desc": "lang", "reason_code": "NOT_LANGUAGE",
                      "test": "language not_in en|zh"}],
         "priority": ["E1"], "conflicts": {}}
    if prisma is not None:
        c["prisma"] = prisma
    return c


def t_screen(td):
    cp = os.path.join(td, "corpus.jsonl")
    cr = os.path.join(td, "criteria.json")
    wjsonl(cp, _screen_corpus())
    wj(cr, _screen_criteria())
    rc, env, err = run(["screen", "--corpus", cp, "--criteria", cr,
                        "--out", os.path.join(td, "sl.json")])
    ok = assert_pass("screen/positive-prisma-closure", rc, env, err)
    if ok:
        sl = json.load(open(os.path.join(td, "sl.json")))
        p = sl["prisma"]
        check("screen/prisma-arithmetic",
              (p["title_abstract_included"] + p["title_abstract_excluded"]
               == p["records_identified"]
               and p["fulltext_included"] + p["fulltext_excluded"]
               == p["fulltext_assessed"]), str(p))

    wjsonl(cp, _screen_corpus(dup=True))
    rc, env, err = run(["screen", "--corpus", cp, "--criteria", cr,
                        "--out", os.path.join(td, "sl2.json")])
    assert_hit("screen/doi-dup->DUPLICATE_RECORD", rc, env, err,
               "DUPLICATE_RECORD")

    wjsonl(cp, _screen_corpus())
    wj(cr, _screen_criteria(prisma={"records_identified": 99}))
    rc, env, err = run(["screen", "--corpus", cp, "--criteria", cr,
                        "--out", os.path.join(td, "sl3.json")])
    assert_hit("screen/handfilled-count->PRISMA_COUNT_MISMATCH", rc, env, err,
               "PRISMA_COUNT_MISMATCH")

    # 回归（2026-12-08 修复）：spec 模板的 dict 形态 test
    # {"field":..., "in":[...]} 在 norm_item 被 str() 化为字符串后无法解析，
    # 合格的 RCT 被静默误判 OUT_OF_SCOPE。修复后应正常 include。
    wjsonl(cp, _screen_corpus())
    wj(cr, {"include": [{"id": "I1", "desc": "rct/meta",
                         "test": {"field": "type", "in": ["rct", "meta"]}}],
            "exclude": [], "priority": [], "conflicts": {}})
    rc, env, err = run(["screen", "--corpus", cp, "--criteria", cr,
                        "--out", os.path.join(td, "sl4.json")])
    ok = assert_pass("screen/dict-form-test-not-misjudged", rc, env, err)
    if ok:
        sl = json.load(open(os.path.join(td, "sl4.json")))
        decs = {d["id"]: d["decision"] for d in sl.get("decisions", [])
                if d.get("round", "").startswith("round1")}
        check("screen/dict-test-rct-included", decs.get("a1") == "include",
              str(decs))


# ================================================================ kappa
def t_kappa(td):
    pa = os.path.join(td, "A.jsonl")
    pb = os.path.join(td, "B.jsonl")
    # 手算：po=3/4=0.75；pe=(2/4*1/4)+(2/4*3/4)=0.5；kappa=(0.75-0.5)/0.5=0.5
    wjsonl(pa, [{"id": "r1", "decision": "include"},
                {"id": "r2", "decision": "include"},
                {"id": "r3", "decision": "exclude"},
                {"id": "r4", "decision": "exclude"}])
    wjsonl(pb, [{"id": "r1", "decision": "include"},
                {"id": "r2", "decision": "exclude"},
                {"id": "r3", "decision": "exclude"},
                {"id": "r4", "decision": "exclude"}])
    rc, env, err = run(["kappa", "--a", pa, "--b", pb,
                        "--out", os.path.join(td, "k.json")])
    ok = assert_pass("kappa/positive-known-value", rc, env, err)
    if ok:
        k = json.load(open(os.path.join(td, "k.json")))
        check("kappa/hand-computed-0.5",
              k["kappa"] is not None and abs(k["kappa"] - 0.5) < 1e-9,
              "kappa=%r" % k["kappa"])

    wjsonl(pb, [{"id": "r1", "decision": "include"},
                {"id": "rX", "decision": "exclude"}])
    rc, env, err = run(["kappa", "--a", pa, "--b", pb,
                        "--out", os.path.join(td, "k2.json")])
    assert_hit("kappa/id-mismatch->SCREENER_ID_MISMATCH", rc, env, err,
               "SCREENER_ID_MISMATCH")


# ================================================================ quality
def t_quality(td):
    fd = os.path.join(td, "ft")
    os.makedirs(fd)
    ft = os.path.join(fd, "ft1.txt")
    with open(ft, "w", encoding="utf-8") as fh:
        fh.write("Patients were randomly assigned using a computer sequence.\n")
    scale = {"dimensions": [
        {"id": "D1", "name": "rand", "weight": 2,
         "levels": [{"grade": "high", "desc": "ok", "score": 1},
                    {"grade": "low", "desc": "bad", "score": 0}]}],
        "rules": {"bands": [{"rating": "high", "min": 0.8},
                            {"rating": "low", "min": 0.0}]}}
    sp = os.path.join(td, "scale.json")
    wj(sp, scale)
    inc = os.path.join(td, "inc.jsonl")
    wjsonl(inc, [{"id": "s1", "title": "t", "fulltext": "ft/ft1.txt",
                  "appraisal": [{"dimension": "D1", "grade": "high",
                                 "evidence_quote": "Patients were randomly assigned using a computer sequence.",
                                 "source_locator": "ft/ft1.txt"}]}])
    rc, env, err = run(["quality", "--included", inc, "--scale", sp,
                        "--out", os.path.join(td, "q.json")])
    ok = assert_pass("quality/positive-weighted-total", rc, env, err)
    if ok:
        q = json.load(open(os.path.join(td, "q.json")))
        st = q["studies"][0]
        check("quality/total-equals-2.0-high",
              st["total_score"] == 2.0 and st["rating"] == "high",
              str({k: st[k] for k in ("total_score", "normalized", "rating")}))

    wjsonl(inc, [{"id": "s1", "title": "t", "fulltext": "ft/ft1.txt",
                  "appraisal": [{"dimension": "D1", "grade": "high",
                                 "evidence_quote": "a quote that does not exist anywhere",
                                 "source_locator": "ft/ft1.txt"}]}])
    rc, env, err = run(["quality", "--included", inc, "--scale", sp,
                        "--out", os.path.join(td, "q2.json")])
    assert_hit("quality/fake-quote->QUALITY_QUOTE_NOT_FOUND", rc, env, err,
               "QUALITY_QUOTE_NOT_FOUND")

    # 回归（2026-12-08 修复）：levels 无显式 score 时按列表序号派分，
    # spec 模板把 high 写在第一位 → high 得 0 分、全 high 研究被判 low（完全反向）。
    # 修复后按质量语义序派分，high 在列表首位也必须得高分。
    scale_ns = {"dimensions": [
        {"id": "D1", "name": "rand", "weight": 2,
         "levels": [{"grade": "high", "desc": "ok"},     # high 在前、无 score
                    {"grade": "low", "desc": "bad"}]}],
        "rules": {"bands": {"high": 0.8, "low": 0.0}}}   # bands dict 形态
    sp2 = os.path.join(td, "scale2.json")
    wj(sp2, scale_ns)
    wjsonl(inc, [{"id": "s1", "title": "t", "fulltext": "ft/ft1.txt",
                  "appraisal": [{"dimension": "D1", "grade": "high",
                                 "evidence_quote": "Patients were randomly assigned using a computer sequence.",
                                 "source_locator": "ft/ft1.txt"}]}])
    rc, env, err = run(["quality", "--included", inc, "--scale", sp2,
                        "--out", os.path.join(td, "q3.json")])
    ok = assert_pass("quality/scoreless-scale-semantic-order", rc, env, err)
    if ok:
        q = json.load(open(os.path.join(td, "q3.json")))
        st = q["studies"][0]
        check("quality/all-high-rates-high-not-low",
              st["rating"] == "high",
              "rating=%r normalized=%r (回归: high 在前得 0 分的反向缺陷)"
              % (st.get("rating"), st.get("normalized")))


# ================================================================ trend
def _trend_rows():
    years = [2015, 2015, 2016, 2016, 2017, 2017, 2017,
             2018, 2018, 2018, 2018, 2018, 2019, 2019, 2019, 2019, 2019]
    return [{"id": "t%02d" % i, "title": "x", "year": y,
             "venue_type": "published", "themes": ["th"], "citations": i}
            for i, y in enumerate(years, 1)]


def t_trend(td):
    cp = os.path.join(td, "trend.jsonl")
    wjsonl(cp, _trend_rows())
    rc, env, err = run(["trend", "--corpus", cp,
                        "--out", os.path.join(td, "t.json")])
    ok = assert_pass("trend/positive-inflection", rc, env, err)
    if ok:
        tr = json.load(open(os.path.join(td, "t.json")))
        yrs = [c["year"] for c in tr["inflection_points"]]
        check("trend/inflection-2017-acceleration", yrs == [2017],
              "inflections=%r" % yrs)

    # 空白无 search_log：2020/2022 有记录、2021 为 0 计数年，无检索日志证据
    wjsonl(cp, [{"id": "g1", "title": "x", "year": 2020,
                 "venue_type": "published", "themes": ["a"], "citations": 1},
                {"id": "g2", "title": "y", "year": 2022,
                 "venue_type": "published", "themes": ["a"], "citations": 2}])
    rc, env, err = run(["trend", "--corpus", cp, "--gaps",
                        "--out", os.path.join(td, "t2.json")])
    assert_hit("trend/gap-no-searchlog->GAP_WITHOUT_EVIDENCE", rc, env, err,
               "GAP_WITHOUT_EVIDENCE")


# ================================================================ replay
def t_replay(td):
    tp = os.path.join(td, "trace.jsonl")
    wjsonl(tp, [
        {"step": 1, "tool": "search", "args": {"q": "ici nsclc"},
         "uses": [], "returned_count": 5, "retries": 0},
        {"step": 2, "tool": "search", "args": {"q": "pfs"},
         "uses": [1], "returned_count": 3, "retries": 0},
        {"step": 3, "tool": "matrix", "args": {"mode": "build"},
         "uses": [1, 2], "returned_count": 1, "retries": 0}])
    rc, env, err = run(["replay", "--trace", tp,
                        "--out", os.path.join(td, "rr.json")])
    ok = assert_pass("replay/positive-replayable", rc, env, err)
    if ok:
        check("replay/replayable-true",
              env["metrics"]["replay_report"]["replayable"] is True,
              str(env["metrics"]["replay_report"]))

    wjsonl(tp, [
        {"step": 1, "tool": "search", "args": {"q": "x"},
         "uses": [3], "returned_count": 1, "retries": 0},
        {"step": 2, "tool": "search", "args": {"q": "y"},
         "uses": [1], "returned_count": 1, "retries": 0},
        {"step": 3, "tool": "matrix", "args": {"mode": "build"},
         "uses": [2], "returned_count": 1, "retries": 0}])
    rc, env, err = run(["replay", "--trace", tp])
    assert_hit("replay/uses-future->FUTURE_REFERENCE", rc, env, err,
               "FUTURE_REFERENCE")


# ================================================================ assess
def t_assess(td):
    sd = os.path.join(td, "src")
    os.makedirs(sd, exist_ok=True)
    with open(os.path.join(sd, "p.txt"), "w", encoding="utf-8") as fh:
        fh.write("Pooled results showed a significant PFS benefit favoring ICI.\n")

    iq = os.path.join(td, "q.json")
    wj(iq, {"idea": "评估 ICI 对 NSCLC 的 PFS 影响。",
            "object": "晚期 NSCLC 患者",
            "variables": ["PFS"],
            "baseline": "化疗",
            "expected_outcome": "ICI 延长 PFS",
            "falsifiable": "若观察到 PFS 无显著差异，则原假设被否定"})
    rc, env, err = run(["assess", "--what", "question", "--input", iq,
                        "--out", os.path.join(td, "aq.json")])
    assert_pass("assess/question-positive", rc, env, err)

    wj(iq, {"idea": "x", "object": "o", "variables": ["v"], "baseline": "b",
            "expected_outcome": "e",
            "falsifiable": "若观察到 PFS 延长，则进一步确认假设"})
    rc, env, err = run(["assess", "--what", "question", "--input", iq,
                        "--out", os.path.join(td, "aq2.json")])
    assert_hit("assess/question-no-negation->NOT_FALSIFIABLE", rc, env, err,
               "NOT_FALSIFIABLE")

    ic = os.path.join(td, "c.json")
    wj(ic, {"proposed": {"task": "t1", "method": "m1", "data": "d1",
                         "metrics": "PFS HR", "claims": "c1"},
            "prior": [{"work": "w1", "task": "t1", "method": "m2",
                       "data": "d2", "metrics": "PFS HR", "claims": "c2",
                       "quote": "Pooled results showed a significant PFS benefit favoring ICI.",
                       "source_file": "p.txt"}]})
    rc, env, err = run(["assess", "--what", "compare", "--input", ic,
                        "--source", sd,
                        "--out", os.path.join(td, "ac.json")])
    assert_pass("assess/compare-positive", rc, env, err)

    ino = os.path.join(td, "n.json")
    wj(ino, {"innovation_claims": [
        {"id": "N1", "type": "method",
         "statement": "一种全新的个体患者数据亚组分析方法",
         "vs_prior": ["w1"]}],
        "prior": [{"work": "w1", "method": "aggregate pairwise meta-analysis",
                   "quote": "Pooled results showed a significant PFS benefit favoring ICI.",
                   "source_file": "p.txt"}]})
    rc, env, err = run(["assess", "--what", "novelty", "--input", ino,
                        "--source", sd,
                        "--out", os.path.join(td, "an.json")])
    assert_pass("assess/novelty-positive", rc, env, err)

    ife = os.path.join(td, "f.json")
    wj(ife, {"premises": [
        {"what": "P1", "kind": "data", "claim": "数据可得",
         "status": "verified", "source_file": "p.txt",
         "quote": "Pooled results showed a significant PFS benefit favoring ICI."}]})
    rc, env, err = run(["assess", "--what", "feasibility", "--input", ife,
                        "--source", sd,
                        "--out", os.path.join(td, "af.json")])
    ok = assert_pass("assess/feasibility-positive", rc, env, err)
    if ok:
        f = json.load(open(os.path.join(td, "af.json")))
        check("assess/feasibility-conclusion-feasible",
              f["conclusion"] == "feasible", f["conclusion"])

    wj(ife, {"premises": [
        {"what": "P1", "kind": "data", "claim": "数据可得",
         "status": "verified"}]})
    rc, env, err = run(["assess", "--what", "feasibility", "--input", ife,
                        "--source", sd,
                        "--out", os.path.join(td, "af2.json")])
    assert_hit("assess/feasibility-verified-no-source->PREMISE_WITHOUT_SOURCE",
               rc, env, err, "PREMISE_WITHOUT_SOURCE")


# ================================================================ audit
def _result_doc(art_path, digest, status="pass", artifact_name="plan"):
    return {
        "status": status,
        "artifacts": {artifact_name: {"path": os.path.basename(art_path),
                                      "sha256": digest}},
        "metrics": {"six_points": {
            "decomposition": {"evidence": "plan.json#subquestions"},
            "coverage": {"evidence": "search_plan.json#steps"},
            "evidence_backlink": {"evidence": "matrix.json#evidence"},
            "conflict": {"evidence": "matrix.json#conflicts",
                         "both_sides_listed": True},
            "synthesis": {"evidence": "matrix.md"},
            "gap": {"evidence": "trend.json#gaps"}},
            "external_verified": None},
        "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                "python_version": "3", "model": "bench", "permissions": "none",
                "budget": "bench"},
        "lineage": {"case_id": "bench-case",
                    "inputs": [{"path": "in.jsonl", "sha256": "ab" * 32}]},
        "gain": {"measured_by": "litkit gain", "baseline_not_provided": True},
        "limits": []}


def t_audit(td):
    ap = os.path.join(td, "plan.json")
    wj(ap, {"subquestions": [{"id": "SQ1"}]})
    rp = os.path.join(td, "result.json")
    wj(rp, _result_doc(ap, sha(ap)))
    rc, env, err = run(["audit", "--result", rp])
    assert_pass("audit/positive-six-points-hash", rc, env, err)

    wj(rp, _result_doc(ap, "0" * 64))
    rc, env, err = run(["audit", "--result", rp])
    assert_hit("audit/fake-hash->ARTIFACT_HASH_MISMATCH", rc, env, err,
               "ARTIFACT_HASH_MISMATCH")

    doc = _result_doc(ap, sha(ap))
    doc["artifacts"]["plan"]["path"] = "missing.json"
    doc["artifacts"]["plan"]["sha256"] = "ab" * 32
    wj(rp, doc)
    rc, env, err = run(["audit", "--result", rp])
    assert_hit("audit/broken-artifact-but-pass->STATUS_DISHONEST", rc, env, err,
               "STATUS_DISHONEST")


# ================================================================ gain
def t_gain(td):
    base = {"status": "pass", "metrics": {"n": 1.0, "sub": {"score": 2.0}},
            "run": {"model": "m", "permissions": "p", "budget": "b"},
            "lineage": {"case_id": "case-1",
                        "inputs": [{"path": "in.jsonl", "sha256": "cd" * 32}]}}
    skill = {"status": "pass", "metrics": {"n": 3.0, "sub": {"score": 2.0}},
             "run": {"model": "m", "permissions": "p", "budget": "b"},
             "lineage": {"case_id": "case-1",
                         "inputs": [{"path": "in.jsonl", "sha256": "cd" * 32}]}}
    bp = os.path.join(td, "base.json")
    sp = os.path.join(td, "skill.json")
    wj(bp, base)
    wj(sp, skill)
    rc, env, err = run(["gain", "--baseline", bp, "--skill", sp])
    ok = assert_pass("gain/positive-same-input-delta", rc, env, err)
    if ok:
        d = env["metrics"]["gain"]["metric_deltas"]
        check("gain/delta-computed", d.get("n") == 2.0 and d.get("sub.score") == 0.0,
              str(d))

    skill["lineage"]["inputs"] = [{"path": "in.jsonl", "sha256": "ef" * 32}]
    wj(sp, skill)
    rc, env, err = run(["gain", "--baseline", bp, "--skill", sp])
    assert_hit("gain/cross-input->GAIN_UNFAIR_COMPARISON", rc, env, err,
               "GAIN_UNFAIR_COMPARISON")


# ================================================================ spec
def t_spec(td):
    ok_all = True
    detail = ""
    for name in ("plan", "criteria", "scale", "corpus_record", "result"):
        rc, env, err = run(["spec", "--name", name])
        good = (rc == 0 and env is not None and env.get("status") == "pass"
                and isinstance(env.get("metrics", {}).get("template"), dict)
                and env.get("violations") == [] and no_traceback(err))
        ok_all = ok_all and good
        if not good:
            detail = "template %s broken: rc=%s" % (name, rc)
    check("spec/five-templates-valid-json", ok_all, detail)


# ================================================================ selftest
def t_selftest(td):
    rc, env, err = run(["selftest"])
    ok = assert_pass("selftest/pass", rc, env, err)
    if ok:
        n = env["metrics"]["selftest"]["total"]["pass"]
        check("selftest/smoke-count-positive", isinstance(n, int) and n > 0,
              "n=%r" % n)


# ================================================================ 鲁棒性（exit 2 无 traceback）
def t_robust(td):
    junk = os.path.join(td, "junk.bin")
    with open(junk, "wb") as fh:
        fh.write(bytes(range(256)) * 4)
    badjson = os.path.join(td, "bad.json")
    with open(badjson, "w", encoding="utf-8") as fh:
        fh.write('{"a": 1,')  # 截断 JSON
    badjsonl = os.path.join(td, "bad.jsonl")
    with open(badjsonl, "w", encoding="utf-8") as fh:
        fh.write('{"id":"a"}\nnot-json\n')
    missing = os.path.join(td, "no_such_file.txt")
    okj = os.path.join(td, "ok.json")
    wj(okj, {"include": [{"id": "I1", "desc": "x", "test": "type in rct"}],
             "exclude": [], "priority": []})

    cases = [
        ("robust/decompose-missing-file",
         ["decompose", "--question", missing], "INPUT_NOT_FOUND"),
        ("robust/decompose-random-bytes",
         ["decompose", "--question", junk], None),
        ("robust/plan-bad-json",
         ["plan", "--plan", badjson], "JSON_INVALID"),
        ("robust/quote-random-bytes-claims",
         ["quote", "--claims", junk], None),
        ("robust/matrix-missing-plan",
         ["matrix", "--plan", missing, "--evidence", okj], None),
        ("robust/screen-bad-jsonl",
         ["screen", "--corpus", badjsonl, "--criteria", okj], "JSONL_INVALID"),
        ("robust/screen-missing-corpus",
         ["screen", "--corpus", missing, "--criteria", okj], "INPUT_NOT_FOUND"),
        ("robust/kappa-bad-jsonl",
         ["kappa", "--a", badjsonl, "--b", badjsonl], None),
        ("robust/quality-bad-scale",
         ["quality", "--included", badjsonl, "--scale", badjson], None),
        ("robust/trend-bad-jsonl",
         ["trend", "--corpus", badjsonl], "JSON_INVALID"),
        ("robust/replay-bad-jsonl",
         ["replay", "--trace", badjsonl], "JSON_INVALID"),
        ("robust/assess-bad-json",
         ["assess", "--what", "compare", "--input", badjson], "JSON_INVALID"),
        ("robust/audit-random-bytes",
         ["audit", "--result", junk], None),
        ("robust/gain-missing-file",
         ["gain", "--baseline", missing, "--skill", missing], None),
    ]
    for name, args, want in cases:
        rc, env, err = run(args)
        assert_error(name, rc, env, err, want)


def main():
    if not os.path.isfile(LITKIT):
        print("litkit not found: %s" % LITKIT)
        return 1
    td = tempfile.mkdtemp(prefix="litkit_bench_")
    try:
        t_decompose(td)
        t_plan(td)
        t_quote(td)
        t_matrix(td)
        t_screen(td)
        t_kappa(td)
        t_quality(td)
        t_trend(td)
        t_replay(td)
        t_assess(td)
        t_audit(td)
        t_gain(td)
        t_spec(td)
        t_selftest(td)
        t_robust(td)
    finally:
        shutil.rmtree(td, ignore_errors=True)
        # 清理测试垃圾：引擎 __pycache__（subprocess 运行可能重新生成）
        for root, dirs, _files in os.walk(os.path.join(ROOT, "skills")):
            for d in list(dirs):
                if d == "__pycache__":
                    shutil.rmtree(os.path.join(root, d), ignore_errors=True)
    passed = sum(1 for _n, ok, _d in RESULTS if ok)
    total = len(RESULTS)
    print("PASS %d/%d" % (passed, total))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
