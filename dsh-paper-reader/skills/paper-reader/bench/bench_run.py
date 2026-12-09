#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py — paper-reader/readkit 黑盒回归（正向零误杀 + 变异必命中 + 鲁棒性）。

铁律：
  * 只经 subprocess 调用 readkit.py（黑盒），绝不 import 引擎内部模块。
  * 夹具全部在 tempfile.mkdtemp 内现造，不依赖 samples/ 或其他外部文件。
  * 每个用例断言：退出码、信封 status、必中码 ⊆ violations（正向 violations 为空）、
    stderr 无 Traceback。
  * 末尾打印 PASS x/y 并以 0/1 退出；跑完清理引擎目录下产生的 __pycache__。

用法：python3 bench_run.py
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RK = os.path.normpath(os.path.join(HERE, "..", "scripts", "readkit.py"))

RESULTS = []  # (name, ok, detail)


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print("%s %s%s" % ("PASS" if ok else "FAIL", name,
                       ("  -- " + detail) if (detail and not ok) else ""))


def wj(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    return path


def wt(path, text, binary=False):
    mode = "wb" if binary else "w"
    with open(path, mode, **({} if binary else {"encoding": "utf-8"})) as fh:
        fh.write(text)
    return path


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run(args):
    """黑盒调用 readkit.py。返回 (exit_code, envelope_or_None, stderr)。"""
    proc = subprocess.run([sys.executable, RK] + args,
                          capture_output=True, text=True, timeout=120)
    env = None
    try:
        env = json.loads(proc.stdout)
    except ValueError:
        pass
    return proc.returncode, env, proc.stderr


def expect(name, args, want_code, want_status, must_codes=(),
           forbid_violations=False):
    code, env, err = run(args)
    ok = code == want_code
    detail = "exit=%s want=%s" % (code, want_code)
    if "Traceback" in (err or ""):
        ok, detail = False, detail + " +stderr Traceback"
    if env is None:
        ok, detail = False, detail + " +stdout 非 JSON: %r" % (err or "")[:120]
    else:
        if env.get("status") != want_status:
            ok = False
            detail += " status=%s want=%s" % (env.get("status"), want_status)
        codes = {v.get("code") for v in env.get("violations") or []}
        missing = [c for c in must_codes if c not in codes]
        if missing:
            ok = False
            detail += " 未命中 %s (实际 %s)" % (missing, sorted(codes))
        if forbid_violations and codes:
            ok = False
            detail += " 正向误杀 %s" % sorted(codes)
    check(name, ok, detail)


def expect_error(name, args):
    """鲁棒性：坏输入 → exit 2 + status error + 无 Traceback。"""
    code, env, err = run(args)
    ok = code == 2 and env is not None and env.get("status") == "error" \
        and "Traceback" not in (err or "")
    check(name, ok, "exit=%s env=%s" % (code, bool(env)))


def main():
    td = tempfile.mkdtemp(prefix="paper_reader_bench_")
    try:
        _main_in(td)
    finally:
        shutil.rmtree(td, ignore_errors=True)
        # 清 __pycache__（铁律：跑完不留缓存）
        for root in (os.path.join(HERE, "..", "scripts"),):
            for dirpath, dirnames, _ in os.walk(root):
                for d in [d for d in dirnames if d == "__pycache__"]:
                    shutil.rmtree(os.path.join(dirpath, d), ignore_errors=True)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    total = len(RESULTS)
    print("PASS %d/%d" % (passed, total))
    return 0 if passed == total else 1


def _main_in(td):
    p = lambda *a: os.path.join(td, *a)

    # ---------------------------------------------------------------- parse
    src = wt(p("src.txt"),
             "摘要\n"
             "本文研究某合金热处理工艺对强度的影响。\n"
             "1 引言\n"
             "合金强度受热处理制度调控。\n"
             "2 方法\n"
             "试样经固溶与时效处理。\n"
             "参考文献\n"
             "[1] 某文献。\n")

    def extract(level2=1, line2=4):
        return {"sections": [
            {"id": "s1", "level": 1, "title": "摘要", "line_start": 1, "line_end": 2,
             "paragraphs": [{"text": "本文研究某合金热处理工艺对强度的影响。",
                             "source_line": 2}]},
            {"id": "s2", "level": level2, "title": "1 引言", "line_start": 3, "line_end": 4,
             "paragraphs": [{"text": "合金强度受热处理制度调控。", "source_line": line2}]},
            {"id": "s3", "level": 1, "title": "2 方法", "line_start": 5, "line_end": 6,
             "paragraphs": [{"text": "试样经固溶与时效处理。", "source_line": 6}]},
            {"id": "s4", "level": 1, "title": "参考文献", "line_start": 7, "line_end": 8,
             "paragraphs": [{"text": "[1] 某文献。", "source_line": 8}]}]}

    wj(p("extract_ok.json"), extract())
    wj(p("extract_level.json"), extract(level2=3))
    wj(p("extract_line.json"), extract(line2=99))
    expect("parse 正向", ["parse", "--extract", p("extract_ok.json"), "--source", src],
           0, "pass", forbid_violations=True)
    expect("parse 变异 LEVEL_BROKEN", ["parse", "--extract", p("extract_level.json"),
           "--source", src], 1, "violation", ["LEVEL_BROKEN"])
    expect("parse 变异 SOURCE_LINE_MISMATCH", ["parse", "--extract", p("extract_line.json"),
           "--source", src], 1, "violation", ["SOURCE_LINE_MISMATCH"])

    # ------------------------------------------------------------- formula
    fsrc = wt(p("fsrc.txt"),
              "We define a as the rate constant and b as the offset.\n"
              "Equation (1) gives y.\nEquation (2) gives z.\n")

    def formulas(num2=2, expected=7):
        return [{"id": "f1", "number": 1, "latex": "y = a*x + b",
                 "variables": [
                     {"symbol": "a", "meaning": "rate constant",
                      "defined_at": {"type": "explicit", "line": 1}},
                     {"symbol": "b", "meaning": "offset",
                      "defined_at": {"type": "explicit", "line": 1}},
                     {"symbol": "x", "meaning": "input variable",
                      "defined_at": {"type": "common"}}],
                 "numeric_check": {"expression": "a*x+b",
                                   "substitutions": {"a": 2, "x": 3, "b": 1},
                                   "expected": expected, "tolerance": 0.01}},
                {"id": "f2", "number": num2, "latex": "z = a*x", "variables": []}]

    wj(p("formulas_ok.json"), formulas())
    wj(p("formulas_gap.json"), formulas(num2=3))
    wj(p("formulas_num.json"), formulas(expected=9))
    expect("formula 正向", ["formula", "--formulas", p("formulas_ok.json"),
           "--source", fsrc, "--numeric"], 0, "pass", forbid_violations=True)
    expect("formula 变异 EQ_NUMBER_GAP", ["formula", "--formulas", p("formulas_gap.json"),
           "--source", fsrc], 1, "violation", ["EQ_NUMBER_GAP"])
    expect("formula 变异 NUMERIC_MISMATCH", ["formula", "--formulas", p("formulas_num.json"),
           "--source", fsrc, "--numeric"], 1, "violation", ["NUMERIC_MISMATCH"])

    # --------------------------------------------------------------- chart
    csrc = wt(p("csrc.txt"), "Fig. 1(a) shows the data. The maximum is 5 MPa.\n")

    def chart(points):
        return {"figure_id": "fig1", "caption": "Fig. 1(a) data panel.",
                "subfigures": [{"id": "a"}],
                "declared_range": {"x": [0, 10], "y": [0, 10]},
                "series": [{"name": "s", "points": points}],
                "stats": [{"kind": "max", "value": 5, "text": "maximum is 5 MPa"}]}

    wj(p("chart_ok.json"), chart([[1, 2], [3, 4]]))
    wj(p("chart_bad.json"), chart([[1, 2], [30, 4]]))
    expect("chart 正向", ["chart", "--chart", p("chart_ok.json"), "--source", csrc],
           0, "pass", forbid_violations=True)
    expect("chart 变异 POINT_OUT_OF_RANGE", ["chart", "--chart", p("chart_bad.json"),
           "--source", csrc], 1, "violation", ["POINT_OUT_OF_RANGE"])

    # ----------------------------------------------------------- translate
    en = wt(p("en.txt"), "The strength did not decrease at 500 °C.\n")
    wt(p("zh_ok.txt"), "强度在 500 °C 时未下降。\n")
    wt(p("zh_neg.txt"), "强度在 500 °C 时下降。\n")
    wt(p("zh_num.txt"), "强度在高温时未下降。\n")
    expect("translate 正向", ["translate", "--source", en, "--translation", p("zh_ok.txt")],
           0, "pass", forbid_violations=True)
    expect("translate 变异 NEGATION_LOST", ["translate", "--source", en,
           "--translation", p("zh_neg.txt")], 1, "violation", ["NEGATION_LOST"])
    expect("translate 变异 NUMBER_LOST", ["translate", "--source", en,
           "--translation", p("zh_num.txt")], 1, "violation", ["NUMBER_LOST"])

    # ------------------------------------------------------------ glossary
    zhg = wt(p("zh_g.txt"), "时效处理显著提高了合金的强度。\n")
    wj(p("gl_ok.json"), [{"source_term": "aging", "target_term": "时效处理"}])
    wj(p("gl_bad.json"), [{"source_term": "aging", "target_term": "时效处理"},
                          {"source_term": "aging", "target_term": "老化"}])
    expect("glossary 正向", ["glossary", "--translation", zhg, "--glossary", p("gl_ok.json")],
           0, "pass", forbid_violations=True)
    expect("glossary 变异 TERM_INCONSISTENT", ["glossary", "--translation", zhg,
           "--glossary", p("gl_bad.json")], 1, "violation", ["TERM_INCONSISTENT"])

    # ------------------------------------------------------------- compare
    fields = wj(p("fields.json"), [{"name": "f1", "rule": "取论文报告值，单位 °C"}])
    os.makedirs(p("papers_ok"))
    wt(p("papers_ok", "p1.txt"), "Samples were treated at 950 °C for 2 h.\n")
    wj(p("papers_ok", "p1.json"),
       {"paper_id": "p1",
        "fields": {"f1": {"value": "950 °C",
                          "source": {"line": 1, "quote": "treated at 950 °C"}}}})
    os.makedirs(p("papers_bad"))
    wt(p("papers_bad", "p1.txt"), "Samples were treated at 950 °C for 2 h.\n")
    wj(p("papers_bad", "p1.json"),
       {"paper_id": "p1", "fields": {"f1": {"value": "950 °C"}}})
    expect("compare 正向", ["compare", "--fields", fields, "--papers", p("papers_ok")],
           0, "pass", forbid_violations=True)
    expect("compare 变异 FIELD_NO_PROVENANCE", ["compare", "--fields", fields,
           "--papers", p("papers_bad")], 1, "violation", ["FIELD_NO_PROVENANCE"])

    # --------------------------------------------------------------- align
    cond = {"dataset_version": "v1", "split": "70/30", "metric": "MPa"}

    def matrix(verdict):
        return {"papers": ["pA", "pB"],
                "conditions": {"pA": dict(cond), "pB": dict(cond)},
                "comparability": [{"pair": ["pA", "pB"], "verdict": verdict,
                                   "basis": "关键条件（数据集版本/划分/指标）完全一致"}]}

    wj(p("mx_ok.json"), matrix("comparable"))
    wj(p("mx_bad.json"), matrix("incomparable"))
    expect("align 正向", ["align", "--matrix", p("mx_ok.json")],
           0, "pass", forbid_violations=True)
    expect("align 变异 VERDICT_INCONSISTENT", ["align", "--matrix", p("mx_bad.json")],
           1, "violation", ["VERDICT_INCONSISTENT"])

    # ------------------------------------------------------------ conflict
    os.makedirs(p("cpapers"))
    wt(p("cpapers", "pA.txt"), "Aging improved the strength to 1280 MPa.\n")
    wt(p("cpapers", "pB.txt"), "Aging reduced the strength to 900 MPa.\n")

    def claims(attr_b):
        return [{"paper_id": "pA", "topic": "aging effect", "claim": "时效提高强度",
                 "direction": "positive", "strength": "strong", "attribution": "",
                 "evidence": {"line": 1, "quote": "Aging improved the strength to 1280 MPa."}},
                {"paper_id": "pB", "topic": "aging effect", "claim": "时效降低强度",
                 "direction": "negative", "strength": "moderate", "attribution": attr_b,
                 "evidence": {"line": 1, "quote": "Aging reduced the strength to 900 MPa."}}]

    wj(p("cl_ok.json"), claims("pB 采用过时效温度，方向差异由温度区间不同解释"))
    wj(p("cl_bad.json"), claims(""))
    expect("conflict 正向", ["conflict", "--claims", p("cl_ok.json"),
           "--papers", p("cpapers")], 0, "pass", forbid_violations=True)
    expect("conflict 变异 CONFLICT_NO_ATTRIBUTION", ["conflict", "--claims",
           p("cl_bad.json"), "--papers", p("cpapers")],
           1, "violation", ["CONFLICT_NO_ATTRIBUTION"])

    # --------------------------------------------------------------- repro
    psrc = wt(p("psrc.txt"), "The alloy was solution treated at 950 °C for 2 h.\n")

    def checklist(with_source=True):
        it = {"item": "合金试样", "status": "present"}
        if with_source:
            it["source"] = "psrc.txt L1"
        return {"materials": [it],
                "environment": [{"key": "淬火介质", "value": "水", "source": "psrc.txt L1"}],
                "params": [{"name": "solution_temp", "value": "950 °C",
                            "basis": "paper_explicit",
                            "source": "solution treated at 950 °C for 2 h"}]}

    wj(p("ck_ok.json"), checklist())
    wj(p("ck_bad.json"), checklist(with_source=False))
    expect("repro 正向", ["repro", "--checklist", p("ck_ok.json"), "--paper", psrc],
           0, "pass", forbid_violations=True)
    expect("repro 变异 ITEM_NO_SOURCE", ["repro", "--checklist", p("ck_bad.json"),
           "--paper", psrc], 1, "violation", ["ITEM_NO_SOURCE"])

    # ----------------------------------------------------------- reprodiff
    def repro_report(within):
        return {"comparisons": [{"metric": "strength", "paper_value": 100,
                                 "repro_value": 101, "tolerance": 2,
                                 "within": within}],
                "grade": "reproducible", "grade_basis": "1/1 比较在容差内"}

    wj(p("rd_ok.json"), repro_report(True))
    wj(p("rd_bad.json"), repro_report(False))
    expect("reprodiff 正向", ["reprodiff", "--report", p("rd_ok.json")],
           0, "pass", forbid_violations=True)
    expect("reprodiff 变异 WITHIN_MISMATCH", ["reprodiff", "--report", p("rd_bad.json")],
           1, "violation", ["WITHIN_MISMATCH"])

    # ------------------------------------------------------------- nanopub
    nsrc = wt(p("nsrc.txt"), "Under 500 °C the alloy reaches 1280 MPa.\n")

    def assertions(quote):
        return [{"id": "a1", "text": "合金在 500 °C 时达到 1280 MPa",
                 "conditions": "时效温度 500 °C",
                 "evidence": [{"type": "direct", "source_line": 1, "quote": quote}],
                 "provenance": {"paper": "bench-p1", "authors": "Bench", "year": 2024}}]

    wj(p("as_ok.json"), assertions("Under 500 °C the alloy reaches 1280 MPa."))
    wj(p("as_bad.json"), assertions("The alloy gains fifty percent extra strength."))
    expect("nanopub 正向", ["nanopub", "--assertions", p("as_ok.json"), "--source", nsrc],
           0, "pass", forbid_violations=True)
    expect("nanopub 变异 EVIDENCE_NOT_IN_SOURCE", ["nanopub", "--assertions",
           p("as_bad.json"), "--source", nsrc], 1, "violation", ["EVIDENCE_NOT_IN_SOURCE"])

    # ------------------------------------------------------------- kgcheck
    os.makedirs(p("kgpapers"))
    wt(p("kgpapers", "p1.txt"), "Method X improves yield by 20%.\n")

    def graph(edge_evidence):
        return {"nodes": [{"id": "n1", "label": "Method X"},
                          {"id": "n2", "label": "yield"}],
                "edges": [{"id": "e1", "subject": "n1", "predicate": "causes",
                           "object": "n2", "evidence": edge_evidence}]}

    wj(p("g_ok.json"), graph([{"paper": "p1", "locator": 1,
                               "quote": "improves yield by 20%"}]))
    wj(p("g_bad.json"), graph([]))
    expect("kgcheck 正向", ["kgcheck", "--graph", p("g_ok.json"), "--papers",
           p("kgpapers")], 0, "pass", forbid_violations=True)
    expect("kgcheck 变异 EDGE_NO_EVIDENCE", ["kgcheck", "--graph", p("g_bad.json"),
           "--papers", p("kgpapers")], 1, "violation", ["EDGE_NO_EVIDENCE"])

    # ------------------------------------------------------------- kgquery
    wj(p("q_ok.json"), {"question": "什么提升产率？",
                        "result": {"nodes": ["n1", "n2"], "edges": ["e1"]},
                        "evidence": ["e1"], "unknowns": []})
    wj(p("q_bad.json"), {"question": "什么提升产率？",
                         "result": {"nodes": ["n1", "nX"], "edges": ["e1"]},
                         "evidence": ["e1"], "unknowns": []})
    expect("kgquery 正向", ["kgquery", "--graph", p("g_ok.json"), "--query", p("q_ok.json")],
           0, "pass", forbid_violations=True)
    expect("kgquery 变异 RESULT_NOT_IN_GRAPH", ["kgquery", "--graph", p("g_ok.json"),
           "--query", p("q_bad.json")], 1, "violation", ["RESULT_NOT_IN_GRAPH"])

    # --------------------------------------------------------------- audit
    rep = wj(p("rep.json"), {"ok": True})
    five = {k: {"evidence": "rep.json"} for k in
            ("parse_faithful", "translation_faithful", "comparison_aligned",
             "reproduction_graded", "knowledge_grounded")}

    def result_doc(digest):
        return {"status": "pass",
                "artifacts": {"rep": {"path": "rep.json", "sha256": digest}},
                "metrics": {"five_points": five},
                "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                        "model": "bench", "permissions": "bench", "budget": "bench"},
                "lineage": {"case_id": "bench-case",
                            "inputs": [{"path": "src.txt",
                                        "sha256": sha256_file(src)}]},
                "limits": []}

    wj(p("result_ok.json"), result_doc(sha256_file(rep)))
    wj(p("result_bad.json"), result_doc("0" * 64))
    expect("audit 正向（五要点+真实哈希）", ["audit", "--result", p("result_ok.json")],
           0, "pass", forbid_violations=True)
    expect("audit 变异 ARTIFACT_HASH_MISMATCH+STATUS_DISHONEST",
           ["audit", "--result", p("result_bad.json")], 1, "violation",
           ["ARTIFACT_HASH_MISMATCH", "STATUS_DISHONEST"])

    # ---------------------------------------------------------------- gain
    def gain_doc(n):
        return {"status": "pass", "metrics": {"score": n},
                "run": {"model": "bench", "permissions": "bench", "budget": "bench"},
                "lineage": {"case_id": "bench-case",
                            "inputs": [{"path": "src.txt",
                                        "sha256": sha256_file(src)}]}}

    wj(p("base.json"), gain_doc(1))
    wj(p("skill.json"), gain_doc(2))
    unfair = gain_doc(2)
    unfair["lineage"]["inputs"][0]["sha256"] = "f" * 64
    wj(p("base_unfair.json"), unfair)
    expect("gain 正向（同输入 delta）", ["gain", "--baseline", p("base.json"),
           "--skill", p("skill.json")], 0, "pass", forbid_violations=True)
    expect("gain 变异 GAIN_UNFAIR_COMPARISON", ["gain", "--baseline",
           p("base_unfair.json"), "--skill", p("skill.json")],
           1, "violation", ["GAIN_UNFAIR_COMPARISON"])

    # ---------------------------------------------------------------- spec
    for name in ("extract", "formulas", "fields", "assertions", "graph", "result"):
        code, env, err = run(["spec", "--name", name])
        ok = (code == 0 and env is not None and env.get("status") == "pass"
              and isinstance((env.get("metrics") or {}).get("template"), (dict, list))
              and not env.get("violations") and "Traceback" not in (err or ""))
        check("spec 模板 %s 合法" % name, ok, "exit=%s" % code)

    # ------------------------------------------------------------ selftest
    code, env, err = run(["selftest"])
    n_smoke = ((env or {}).get("metrics", {}).get("stat_selftest", {}) or {}).get("n_checks", 0)
    ok = (code == 0 and env is not None and env.get("status") == "pass"
          and n_smoke > 0 and "Traceback" not in (err or ""))
    check("selftest 通过且冒烟数>0", ok, "exit=%s n_checks=%s" % (code, n_smoke))

    # ------------------------------------------------------------ 鲁棒性
    wt(p("bad.json"), "{not valid json", )
    wt(p("rand.bin"), bytes(range(256)) * 4, binary=True)
    expect_error("鲁棒性 缺文件", ["parse", "--extract", p("nope.json"), "--source", src])
    expect_error("鲁棒性 坏 JSON", ["parse", "--extract", p("bad.json"), "--source", src])
    expect_error("鲁棒性 随机字节", ["parse", "--extract", p("extract_ok.json"),
                 "--source", p("rand.bin")])
    expect_error("鲁棒性 translate 缺译文", ["translate", "--source", en,
                 "--translation", p("nope.txt")])
    expect_error("鲁棒性 compare 坏 JSON", ["compare", "--fields", p("bad.json"),
                 "--papers", p("papers_ok")])
    expect_error("鲁棒性 repro 随机字节", ["repro", "--checklist", p("rand.bin")])


if __name__ == "__main__":
    sys.exit(main())
