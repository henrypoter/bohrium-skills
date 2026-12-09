#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py — writekit 引擎 17 命令回归台（黑盒，纯标准库）。

用法：python3 bench_run.py
  - 夹具全部在 tempfile.mkdtemp 中自造，不依赖 samples/；
  - 只经 subprocess 调 writekit.py（绝不 import 引擎内部）；
  - 每命令 >=1 正向（零误杀：exit 0 / status pass / violations 空）
         + >=1 变异（必命中：exit 1 / 期望码 ⊆ violations）
         + 鲁棒性（随机字节/缺文件/坏 JSON -> exit 2 且无 traceback）；
  - 每个 subprocess 调用都断言 stderr 无 Traceback、stdout 可解析为单个 JSON 信封；
  - 结束打印 PASS x/y 并 exit 0/1；清理临时夹具与引擎 __pycache__。
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
WK = os.path.normpath(os.path.join(HERE, "..", "scripts", "writekit.py"))
FIX = tempfile.mkdtemp(prefix="writekit_bench_")

RESULTS = []  # (name, ok, detail)


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print("%s %-42s %s" % ("PASS" if ok else "FAIL", name, detail))


def w(*args):
    """黑盒调用 writekit.py；返回 (exit_code, envelope|None, stderr)。"""
    cp = subprocess.run([sys.executable, WK] + [str(a) for a in args],
                        cwd=FIX, capture_output=True, text=True, timeout=120)
    env = None
    try:
        env = json.loads(cp.stdout)
    except ValueError:
        pass
    return cp.returncode, env, cp.stderr


def put(name, content, binary=False):
    p = os.path.join(FIX, name)
    os.makedirs(os.path.dirname(p) or FIX, exist_ok=True)
    if binary:
        with open(p, "wb") as fh:
            fh.write(content)
    else:
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(content)
    return p


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def expect_pass(name, rc, env, err):
    ok = (rc == 0 and env is not None and env.get("status") == "pass"
          and not env.get("violations") and "Traceback" not in err)
    check(name, ok, "rc=%d status=%s nv=%s" % (
        rc, env.get("status") if env else None,
        len(env.get("violations", [])) if env else "n/a"))


def expect_hit(name, rc, env, err, codes):
    have = {v.get("code") for v in (env or {}).get("violations", [])}
    miss = [c for c in codes if c not in have]
    ok = (rc == 1 and env is not None and env.get("status") == "violation"
          and not miss and "Traceback" not in err)
    check(name, ok, "rc=%d codes=%s miss=%s" % (rc, sorted(have), miss))


def expect_error(name, rc, env, err, want_codes=None):
    code = ((env or {}).get("metrics", {}).get("error", {}) or {}).get("code")
    ok = (rc == 2 and env is not None and env.get("status") == "error"
          and "Traceback" not in err
          and (want_codes is None or code in want_codes))
    check(name, ok, "rc=%d error=%s" % (rc, code))


# ---------------------------------------------------------------- 夹具
def build_fixtures():
    f = {}
    f["src_num"] = put("src_num.txt", "The mean yield was 12.5% in group A.\n")
    f["rw_num"] = put("rw_num.txt", "The mean yield was 15.2% in group A.\n")
    f["src_neg"] = put("src_neg.txt", "在对照条件下未观察到显著差异。\n")
    f["rw_neg"] = put("rw_neg.txt", "在对照条件下观察到显著差异。\n")
    f["src_str"] = put("src_str.txt", "结果提示该处理有效。\n")
    f["rw_str"] = put("rw_str.txt", "结果证明该处理有效。\n")
    f["src_ok"] = put("src_ok.txt",
                      "本研究考察催化剂对产率的影响。\n"
                      "结果提示催化活性提升。\n")
    f["rw_ok"] = put("rw_ok.txt",
                     "本研究考察了催化剂对于产率的影响。\n"
                     "结果提示催化活性的提升。\n")

    f["facts"] = put("facts.json", json.dumps([
        {"id": "F1", "subject": "实验组平均产率", "predicate": "equals",
         "value": 12.5, "unit": "%"}], ensure_ascii=False))
    f["ms_claims_ok"] = put("ms_claims_ok.txt", "实验组平均产率为 12.5%。\n")
    f["ms_claims_bad"] = put("ms_claims_bad.txt", "实验组平均产率为 15.2%。\n")
    f["bad_json"] = put("bad.json", "{not json", binary=False)
    f["rand_bin"] = put("rand.bin", b"\xff\xfe\x00\x01badbytes\x80\x81", binary=True)

    f["refs"] = put("refs.json", json.dumps([
        {"key": "1", "title": "催化剂研究一", "authors": ["张三"], "year": 2021},
        {"key": "2", "title": "催化剂研究二", "authors": ["李四"], "year": 2022},
    ], ensure_ascii=False))
    f["ms_cite_ok"] = put("ms_cite_ok.txt", "前期工作见[1]，谱学证据见[2]。\n")
    f["ms_cite_bad"] = put("ms_cite_bad.txt", "前期工作见[1]，更多证据见[3]。\n")

    put("mats/mat1.txt", "材料摘录：氧空位促进了表面反应物分子的活化，从而降低表观活化能。\n")
    f["mats"] = os.path.join(FIX, "mats")
    f["rw_q_ok"] = put("rw_q_ok.txt", "原文指出“氧空位促进了表面反应物分子的活化”。\n")
    f["rw_q_alt"] = put("rw_q_alt.txt", "原文指出“氧空位促进了表面反应物分子的催化”。\n")
    f["rw_q_ghost"] = put("rw_q_ghost.txt", "原文指出“晶格氧直接参与了速控步骤的质子转移”。\n")

    f["orig"] = put("orig.txt", "第一段允许润色。\n锁定结论段逐字保留。\n第三段允许润色。\n")
    f["edit_ok"] = put("edit_ok.txt", "第一段经过润色改写。\n锁定结论段逐字保留。\n第三段允许润色。\n")
    f["edit_bad"] = put("edit_bad.txt", "第一段允许润色。\n锁定结论段被改动了。\n第三段允许润色。\n")
    f["rules"] = put("rules.json", json.dumps({
        "locked_segments": ["锁定结论段逐字保留。"],
        "protected_patterns": ["第三段"],
        "authorized_ranges": [{"start": 1, "end": 1, "desc": "仅第一段"}],
    }, ensure_ascii=False))

    f["ms_struct_ok"] = put("ms_struct_ok.txt",
                            "摘要\n这是摘要。\n引言\n这是引言。\n方法\n这是方法。\n"
                            "结果\n这是结果。\n讨论\n这是讨论。\n")
    f["ms_struct_bad"] = put("ms_struct_bad.txt",
                             "摘要\n这是摘要。\n引言\n这是引言。\n方法\n这是方法。\n"
                             "结果\n这是结果。\n")

    f["ms_ctx"] = put("ms_ctx.txt",
                      "在本实验条件下（25℃），反应温度保持恒定。\n"
                      "该催化剂可能在某种意义上或许对反应选择性有一定影响。\n")
    f["cand_ok"] = put("cand_ok.json", json.dumps([
        {"id": "C1", "sentence": "在本实验条件下（25℃），反应温度保持恒定。",
         "locator": "L0001", "judgment": "functional",
         "basis": "限定结论适用的实验条件范围，属必要科学限定",
         "function_type": "scope_limiting"},
        {"id": "C2", "sentence": "该催化剂可能在某种意义上或许对反应选择性有一定影响。",
         "locator": "L0002", "judgment": "redundant",
         "basis": "同句多重设防且无指代限定，删除不损失信息"},
    ], ensure_ascii=False))
    f["cand_bad"] = put("cand_bad.json", json.dumps([
        {"id": "C3", "sentence": "在本实验条件下（25℃），反应温度保持恒定。",
         "locator": "L0001", "judgment": "redundant",
         "basis": "误判演示：把功能句当冗余"},
    ], ensure_ascii=False))

    f["ms_def_ok"] = put("ms_def_ok.txt",
                         "在本实验条件下（25℃），反应温度保持恒定。\n"
                         "与文献报道的体系相比，本体系未观察到副产物的显著积累。\n")
    f["ms_def_bad"] = put("ms_def_bad.txt",
                          "该催化剂可能在某种意义上或许对反应选择性有一定影响。\n")

    f["edits_ok"] = put("edits_ok.json", json.dumps([
        {"id": "E1", "target_locator": "L0002", "action": "rewrite",
         "reason": "多重设防冗余，改写为直陈句"},
    ], ensure_ascii=False))
    f["edits_bad"] = put("edits_bad.json", json.dumps([
        {"id": "E2", "target_locator": "L0001", "action": "delete",
         "reason": "误删功能句演示"},
    ], ensure_ascii=False))

    f["tex_ok"] = put("ok.tex",
                      "\\documentclass{article}\n\\usepackage{amsmath}\n"
                      "\\usepackage{graphicx}\n\\begin{document}\n"
                      "活化能 $E_a = 58.3$ kJ/mol。\n"
                      "\\begin{equation} r = k c \\label{eq:r} \\end{equation}\n"
                      "式\\eqref{eq:r}。见图\\ref{fig:s}。\n"
                      "\\includegraphics{fig/s.pdf}\n\\end{document}\n")
    f["tex_bad_env"] = put("bad_env.tex",
                           "\\documentclass{article}\n\\begin{document}\n"
                           "\\begin{equation} x = 1\n\\end{document}\n")
    f["tex_no_graphicx"] = put("no_graphicx.tex",
                               "\\documentclass{article}\n\\begin{document}\n"
                               "\\includegraphics{fig/s.pdf}\n\\end{document}\n")

    f["log_err"] = put("err.log", (
        "This is pdfTeX, Version 3.141592653-2.6-1.40.24 (TeX Live 2022)\n"
        "(./main.tex\n"
        "LaTeX2e <2022-11-01> patch level 1\n"
        "! Undefined control sequence.\n"
        "l.42 \\includegraphics\n"
        "                      {fig/s.pdf}\n"
        "? \n"
        "! Missing $ inserted.\n"
        "<inserted text> \n"
        "                $\n"
        "l.50 活化能 $E_a = 58.3\n"
        "? \n"
        "! Extra }, or forgotten \\endgroup.\n"
        "l.68 \\end{document}\n"
        "? \n"
        ")\n"))
    f["tex_main"] = put("main.tex", "\n".join("%% filler %d" % i for i in range(1, 42))
                        + "\n\\includegraphics{fig/s.pdf}\n")
    f["log_warn"] = put("warn.log", (
        "This is pdfTeX, Version 3.141592653-2.6-1.40.24 (TeX Live 2022)\n"
        "(./main.tex\n"
        "LaTeX Warning: Reference `eq:r' on page 1 undefined on input line 7.\n"
        "LaTeX Warning: Citation `wang2021' on page 1 undefined on input line 9.\n"
        "LaTeX Warning: There were undefined references.\n"
        ")\n"
        "Output written on main.pdf (1 page).\n"))

    f["termlib_ok"] = put("termlib_ok.json", json.dumps([
        {"zh": "强化学习", "en": "reinforcement learning", "aliases": ["RL"],
         "evidence": {"source": "mats/mat1.txt", "locator": "L0001"}},
        {"zh": "产率", "en": "yield",
         "evidence": {"source": "mats/mat1.txt", "locator": "L0001"}},
    ], ensure_ascii=False))
    f["termlib_dup"] = put("termlib_dup.json", json.dumps([
        {"zh": "强化学习", "en": "reinforcement learning",
         "evidence": {"source": "mats/mat1.txt", "locator": "L0001"}},
        {"zh": "强化学习", "en": "enhanced learning",
         "evidence": {"source": "mats/mat1.txt", "locator": "L0001"}},
    ], ensure_ascii=False))
    f["ms_terms_ok"] = put("ms_terms_ok.txt",
                           "方法部分采用强化学习（reinforcement learning）优化条件，产率稳定。\n")
    f["ms_terms_bad"] = put("ms_terms_bad.txt",
                            "方法部分采用强化学习（enhanced learning）优化条件，产率稳定。\n")

    rep = put("rep1.json", json.dumps({"command": "fidelity", "violations": []},
                                      ensure_ascii=False))
    base_result = {
        "status": "pass",
        "artifacts": {"fidelity": {"path": "rep1.json", "sha256": sha(rep)}},
        "metrics": {
            "five_points": {
                "fidelity_preserved": {"evidence": "rep1.json"},
                "context_judged": {"evidence": "rep1.json"},
                "redundancy_safe": {"evidence": "rep1.json"},
                "latex_compilable": {"evidence": "rep1.json"},
                "terms_consistent": {"evidence": "rep1.json"},
            },
            "external_verified": None,
            "score": 0.9,
        },
        "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                "python_version": "3.x", "model": "bench-fixture",
                "permissions": "sandbox", "budget": "offline"},
        "lineage": {"case_id": "bench-case-1",
                    "inputs": [{"path": "ms_ctx.txt", "sha256": sha(f["ms_ctx"])}]},
        "limits": [],
    }
    f["result_ok"] = put("result_ok.json", json.dumps(base_result, ensure_ascii=False))
    bad = json.loads(json.dumps(base_result))
    bad["artifacts"]["fidelity"]["sha256"] = "0" * 64
    f["result_tampered"] = put("result_tampered.json", json.dumps(bad, ensure_ascii=False))

    f["baseline"] = put("baseline.json", json.dumps({
        "status": "pass", "artifacts": {},
        "metrics": {"score": 0.6},
        "run": base_result["run"],
        "lineage": base_result["lineage"],
        "limits": [],
    }, ensure_ascii=False))
    unfair = json.loads(json.dumps(base_result))
    unfair["lineage"]["inputs"][0]["sha256"] = "f" * 64
    f["skill_unfair"] = put("skill_unfair.json", json.dumps(unfair, ensure_ascii=False))
    return f


# ---------------------------------------------------------------- 测试
def main():
    if not os.path.exists(WK):
        print("writekit.py not found: %s" % WK)
        return 1
    f = build_fixtures()

    # ---- fidelity
    rc, env, err = w("fidelity", "--source", f["src_ok"], "--rewrite", f["rw_ok"])
    expect_pass("fidelity 正向零误杀", rc, env, err)
    rc, env, err = w("fidelity", "--source", f["src_num"], "--rewrite", f["rw_num"])
    expect_hit("fidelity 数字漂移", rc, env, err, ["NUMBER_DRIFT"])
    rc, env, err = w("fidelity", "--source", f["src_neg"], "--rewrite", f["rw_neg"])
    expect_hit("fidelity 否定丢失", rc, env, err, ["NEGATION_FLIP"])
    rc, env, err = w("fidelity", "--source", f["src_str"], "--rewrite", f["rw_str"])
    expect_hit("fidelity 强度升级", rc, env, err, ["STRENGTH_DRIFT"])
    rc, env, err = w("fidelity", "--source", f["rand_bin"], "--rewrite", f["rw_ok"])
    expect_error("fidelity 鲁棒-随机字节", rc, env, err, ["ENCODING_UNKNOWN"])

    # ---- claims
    rc, env, err = w("claims", "--manuscript", f["ms_claims_ok"], "--facts", f["facts"])
    expect_pass("claims 正向零误杀", rc, env, err)
    rc, env, err = w("claims", "--manuscript", f["ms_claims_bad"], "--facts", f["facts"])
    expect_hit("claims 数字不一致", rc, env, err, ["NUMBER_DRIFT"])
    rc, env, err = w("claims", "--manuscript", f["ms_claims_ok"], "--facts", f["bad_json"])
    expect_error("claims 鲁棒-坏JSON", rc, env, err, ["JSON_INVALID"])

    # ---- citeaudit
    rc, env, err = w("citeaudit", "--manuscript", f["ms_cite_ok"], "--bibliography", f["refs"])
    expect_pass("citeaudit 正向零误杀", rc, env, err)
    rc, env, err = w("citeaudit", "--manuscript", f["ms_cite_bad"], "--bibliography", f["refs"])
    expect_hit("citeaudit 引用无条目", rc, env, err, ["CITE_ORPHAN"])
    rc, env, err = w("citeaudit", "--manuscript", f["ms_cite_ok"],
                     "--bibliography", os.path.join(FIX, "nope.json"))
    expect_error("citeaudit 鲁棒-缺文件", rc, env, err, ["INPUT_NOT_FOUND"])

    # ---- quote
    rc, env, err = w("quote", "--rewrite", f["rw_q_ok"], "--materials", f["mats"])
    expect_pass("quote 正向零误杀", rc, env, err)
    rc, env, err = w("quote", "--rewrite", f["rw_q_alt"], "--materials", f["mats"])
    expect_hit("quote 改一字未声明", rc, env, err, ["QUOTE_ALTERED"])
    rc, env, err = w("quote", "--rewrite", f["rw_q_ghost"], "--materials", f["mats"])
    expect_hit("quote 编造引文", rc, env, err, ["GHOST_QUOTE"])
    rc, env, err = w("quote", "--rewrite", os.path.join(FIX, "nope.txt"),
                     "--materials", f["mats"])
    expect_error("quote 鲁棒-缺文件", rc, env, err, ["INPUT_NOT_FOUND"])

    # ---- scope
    rc, env, err = w("scope", "--original", f["orig"], "--edited", f["edit_ok"],
                     "--rules", f["rules"])
    expect_pass("scope 正向零误杀", rc, env, err)
    rc, env, err = w("scope", "--original", f["orig"], "--edited", f["edit_bad"],
                     "--rules", f["rules"])
    expect_hit("scope 锁定段改动", rc, env, err, ["LOCKED_SEGMENT_CHANGED"])
    rc, env, err = w("scope", "--original", f["orig"], "--edited", f["edit_ok"],
                     "--rules", f["bad_json"])
    expect_error("scope 鲁棒-坏JSON", rc, env, err, ["JSON_INVALID"])

    # ---- structure
    rc, env, err = w("structure", "--manuscript", f["ms_struct_ok"])
    expect_pass("structure 正向零误杀", rc, env, err)
    rc, env, err = w("structure", "--manuscript", f["ms_struct_bad"])
    expect_hit("structure 删讨论", rc, env, err, ["SECTION_MISSING"])
    rc, env, err = w("structure", "--manuscript", os.path.join(FIX, "nope.txt"))
    expect_error("structure 鲁棒-缺文件", rc, env, err, ["INPUT_NOT_FOUND"])

    # ---- context
    rc, env, err = w("context", "--manuscript", f["ms_ctx"], "--candidates", f["cand_ok"])
    expect_pass("context 正向零误杀", rc, env, err)
    rc, env, err = w("context", "--manuscript", f["ms_ctx"], "--candidates", f["cand_bad"])
    expect_hit("context 误判功能句", rc, env, err, ["FUNCTIONAL_MISJUDGED"])
    rc, env, err = w("context", "--manuscript", f["ms_ctx"], "--candidates", f["bad_json"])
    expect_error("context 鲁棒-坏JSON", rc, env, err, ["JSON_INVALID"])

    # ---- defense
    rc, env, err = w("defense", "--manuscript", f["ms_def_ok"])
    expect_pass("defense 正向零误杀(功能句+阴性结果不拦)", rc, env, err)
    rc, env, err = w("defense", "--manuscript", f["ms_def_bad"])
    expect_hit("defense 多重设防", rc, env, err, ["MULTI_HEDGE", "VAGUE_HEDGE"])
    rc, env, err = w("defense", "--manuscript", os.path.join(FIX, "nope.txt"))
    expect_error("defense 鲁棒-缺文件", rc, env, err, ["INPUT_NOT_FOUND"])

    # ---- boundary
    rc, env, err = w("boundary", "--manuscript", f["ms_ctx"], "--edits", f["edits_ok"])
    expect_pass("boundary 正向零误杀", rc, env, err)
    rc, env, err = w("boundary", "--manuscript", f["ms_ctx"], "--edits", f["edits_bad"])
    expect_hit("boundary 删功能句", rc, env, err, ["BOUNDARY_HIT"])
    rc, env, err = w("boundary", "--manuscript", f["ms_ctx"],
                     "--edits", os.path.join(FIX, "nope.json"))
    expect_error("boundary 鲁棒-缺文件", rc, env, err, ["INPUT_NOT_FOUND"])

    # ---- stylekit --out 落盘回归（2026-12-09 修复：context/defense/boundary 曾忽略 --out）
    for _cmd, _extra in (("context", ["--candidates", f["cand_ok"]]),
                         ("defense", []),
                         ("boundary", ["--edits", f["edits_ok"]])):
        _out = os.path.join(FIX, "out_%s.json" % _cmd)
        _ms = f["ms_ctx"] if _cmd != "defense" else f["ms_def_ok"]
        rc, env, err = w(_cmd, "--manuscript", _ms, "--out", _out, *_extra)
        _ok = (rc == 0 and env is not None and env.get("status") == "pass"
               and os.path.isfile(_out)
               and json.load(open(_out, encoding="utf-8")).get("command") == _cmd
               and "Traceback" not in err)
        check("stylekit %s --out 落盘回归" % _cmd, _ok,
              "rc=%d file=%s" % (rc, os.path.isfile(_out)))

    # ---- texlint
    rc, env, err = w("texlint", "--source", f["tex_ok"])
    expect_pass("texlint 正向零误杀", rc, env, err)
    rc, env, err = w("texlint", "--source", f["tex_bad_env"])
    expect_hit("texlint 环境不配对", rc, env, err, ["ENV_UNBALANCED"])
    rc, env, err = w("texlint", "--source", os.path.join(FIX, "nope.tex"))
    expect_error("texlint 鲁棒-缺文件", rc, env, err, ["INPUT_NOT_FOUND"])

    # ---- texdiag
    rc, env, err = w("texdiag", "--log", f["log_err"], "--source", f["tex_main"])
    fe = ((env or {}).get("metrics", {}).get("first_error") or {})
    ok = (rc == 1 and env is not None and env.get("status") == "violation"
          and fe.get("line") == 42
          and fe.get("error_class") == "undefined_control_sequence"
          and env["metrics"].get("errors_total") == 3
          and env["metrics"].get("cascade_suppressed") == 2
          and not fe.get("cascade") and "Traceback" not in err)
    check("texdiag 首错定位(非级联)", ok, "first_error=%s" % fe)
    rc, env, err = w("texdiag", "--log", f["log_warn"])
    ok = (rc == 0 and env is not None and env.get("status") == "pass"
          and not env.get("violations") and len(env.get("unchecked", [])) >= 1
          and "Traceback" not in err)
    check("texdiag 仅undefined引用->pass+unchecked", ok,
          "rc=%d unchecked=%d" % (rc, len((env or {}).get("unchecked", []))))
    rc, env, err = w("texdiag", "--log", os.path.join(FIX, "nope.log"))
    expect_error("texdiag 鲁棒-缺文件", rc, env, err, ["INPUT_NOT_FOUND"])

    # ---- texenv
    rc, env, err = w("texenv", "--source", f["tex_ok"])
    expect_pass("texenv 正向零误杀", rc, env, err)
    rc, env, err = w("texenv", "--source", f["tex_no_graphicx"])
    expect_hit("texenv 缺graphicx", rc, env, err, ["PACKAGE_MISSING"])
    rc, env, err = w("texenv", "--source", os.path.join(FIX, "nope.tex"))
    expect_error("texenv 鲁棒-缺文件", rc, env, err, ["INPUT_NOT_FOUND"])

    # ---- terms
    rc, env, err = w("terms", "--manuscript", f["ms_terms_ok"], "--termlib", f["termlib_ok"])
    expect_pass("terms 正向零误杀", rc, env, err)
    rc, env, err = w("terms", "--manuscript", f["ms_terms_ok"], "--termlib", f["termlib_dup"])
    expect_hit("terms 同zh两个en", rc, env, err, ["TERM_INCONSISTENT"])
    rc, env, err = w("terms", "--manuscript", f["ms_terms_bad"], "--termlib", f["termlib_ok"])
    expect_hit("terms 违规写法", rc, env, err, ["TERM_VIOLATION"])
    rc, env, err = w("terms", "--manuscript", f["ms_terms_ok"], "--termlib", f["rand_bin"])
    expect_error("terms 鲁棒-随机字节", rc, env, err, ["ENCODING_UNKNOWN", "JSON_INVALID"])

    # ---- audit
    rc, env, err = w("audit", "--result", f["result_ok"])
    expect_pass("audit 正向(五要点+哈希)", rc, env, err)
    rc, env, err = w("audit", "--result", f["result_tampered"])
    expect_hit("audit 篡改检测", rc, env, err, ["ARTIFACT_HASH_MISMATCH", "STATUS_DISHONEST"])
    rc, env, err = w("audit", "--result", f["bad_json"])
    expect_error("audit 鲁棒-坏JSON", rc, env, err, ["JSON_INVALID"])

    # ---- gain
    rc, env, err = w("gain", "--baseline", f["baseline"], "--skill", f["result_ok"])
    ok = (rc == 0 and env is not None and env.get("status") == "pass"
          and not env.get("violations")
          and env.get("metrics", {}).get("gain", {}).get("metric_deltas", {}).get("score")
          == round(0.9 - 0.6, 6) and "Traceback" not in err)
    check("gain 同输入delta正向", ok,
          "deltas=%s" % ((env or {}).get("metrics", {}).get("gain", {}).get("metric_deltas")))
    rc, env, err = w("gain", "--baseline", f["baseline"], "--skill", f["skill_unfair"])
    expect_hit("gain 跨输入", rc, env, err, ["GAIN_UNFAIR_COMPARISON"])
    rc, env, err = w("gain", "--baseline", os.path.join(FIX, "nope.json"),
                     "--skill", f["result_ok"])
    expect_error("gain 鲁棒-缺文件", rc, env, err, ["INPUT_NOT_FOUND"])

    # ---- spec
    ok_all, det = True, []
    for name in ("facts", "candidates", "edits", "termlib", "result"):
        rc, env, err = w("spec", "--name", name)
        tpl = (env or {}).get("metrics", {}).get("template")
        good = (rc == 0 and env is not None and env.get("status") == "pass"
                and tpl and json.dumps(tpl, ensure_ascii=False)
                and "Traceback" not in err)
        ok_all = ok_all and bool(good)
        det.append("%s:%s" % (name, "ok" if good else "bad"))
    check("spec 5模板合法JSON", ok_all, " ".join(det))
    rc, env, err = w("spec", "--name", "bogus")
    expect_error("spec 鲁棒-未知模板", rc, env, err, ["TEMPLATE_UNKNOWN"])

    # ---- selftest
    rc, env, err = w("selftest")
    st = (env or {}).get("metrics", {}).get("selftest", {}).get("total", {})
    ok = (rc == 0 and env is not None and env.get("status") == "pass"
          and not env.get("violations") and st.get("pass", 0) > 0
          and "Traceback" not in err)
    check("selftest 通过且冒烟数>0", ok, "pass=%s fail=%s" % (st.get("pass"), st.get("fail")))

    # ---- 汇总
    n_pass = sum(1 for _, ok, _ in RESULTS if ok)
    n_all = len(RESULTS)
    print("PASS %d/%d" % (n_pass, n_all))
    return 0 if n_pass == n_all else 1


def cleanup():
    shutil.rmtree(FIX, ignore_errors=True)
    root = os.path.normpath(os.path.join(HERE, "..", "scripts"))
    for dirpath, dirnames, _files in os.walk(root):
        for d in list(dirnames):
            if d == "__pycache__":
                shutil.rmtree(os.path.join(dirpath, d), ignore_errors=True)


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        cleanup()
