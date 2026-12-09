#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py — acad-review revkit 回归 bench（黑盒，仅 subprocess 调引擎）。

覆盖全部 17 个命令：
  * 每个命令 ≥1 正向零误杀（exit 0，status=pass，violations 为空）
  * 每个命令 ≥1 变异必命中（exit 1，status=violation，指定违例码 ⊆ violations）
  * 鲁棒性：随机字节 / 缺文件 / 坏 JSON → exit 2，status=error，stderr 无 Traceback

所有夹具用 tempfile.mkdtemp 现造现删，不依赖 samples/。
用法：python3 bench_run.py    末尾打印 PASS x/y，exit 0/1。
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RK = os.path.normpath(os.path.join(HERE, "..", "scripts", "revkit.py"))
LIB_DIR = os.path.normpath(os.path.join(HERE, "..", "scripts", "lib"))

RESULTS = []  # (name, ok, detail)


def w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def wb(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def wj(path, obj):
    return w(path, json.dumps(obj, ensure_ascii=False, indent=2))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run(args):
    """黑盒调用：返回 (exit_code, envelope_or_None, stderr)。"""
    p = subprocess.run([sys.executable, RK] + args,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out = p.stdout.decode("utf-8", "replace")
    err = p.stderr.decode("utf-8", "replace")
    env = None
    try:
        env = json.loads(out)
    except ValueError:
        pass
    return p.returncode, env, err


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    return bool(cond)


def no_traceback(err):
    return "Traceback" not in err


def expect_pass(name, args):
    code, env, err = run(args)
    ok = (code == 0 and env is not None and env.get("status") == "pass"
          and not env.get("violations") and no_traceback(err))
    detail = "exit=%s status=%s v=%s" % (
        code, env and env.get("status"),
        env and [v["code"] for v in env.get("violations", [])])
    if env is None:
        detail = "stdout not JSON: %s" % err[:120]
    check(name, ok, detail)


def expect_hit(name, args, codes):
    code, env, err = run(args)
    got = [v["code"] for v in env.get("violations", [])] if env else []
    ok = (code == 1 and env is not None and env.get("status") == "violation"
          and set(codes) <= set(got) and no_traceback(err))
    check(name, ok, "exit=%s need=%s got=%s" % (code, codes, got))


def expect_error(name, args):
    code, env, err = run(args)
    ok = (code == 2 and env is not None and env.get("status") == "error"
          and no_traceback(err))
    detail = "exit=%s status=%s code=%s" % (
        code, env and env.get("status"),
        env and (env.get("metrics", {}).get("error") or {}).get("code"))
    if env is None:
        detail = "stdout not JSON: %s" % err[:120]
    check(name, ok, detail)


# ---------------------------------------------------------------- 夹具文本
SRC_GOOD = "P药在推荐剂量范围内总体耐受性良好，未见严重肝毒性信号。\n随访两年未见异常信号。\n"
SRC_ASSOC = "队列分析显示，P药使用与肝功能异常相关，机制未明。\n"

CLAIM_OK = [{"id": "C1",
             "claim_text": "P药在推荐剂量范围内总体耐受性良好",
             "cited_source": "S1",
             "cited_quote": "P药在推荐剂量范围内总体耐受性良好，未见严重肝毒性信号。"}]
MS_FOR_CLAIM = "既往队列研究报道，P药在推荐剂量范围内总体耐受性良好[1]。\n"

REG_OK = {"S1": {"tier": "A", "status": "published", "version": "v1",
                 "doi": "10.1000/demo.001", "work": "w1", "text_path": "src/S1.txt"}}

MS_PF_OK = ("本研究为观察性队列研究。\n设置未用药对照组并控制混杂偏倚。\n"
            "主要终点为12周Child-Pugh评分变化。\n采用独立样本t检验进行组间比较。\n")
MANIFEST_OK = {
    "design": "cohort", "research_question_type": "associational",
    "variables": [{"name": "Child-Pugh评分", "role": "outcome",
                   "definition": "连续型量表评分", "measure": "标准化量表测评",
                   "unit": "分", "missing_policy": "多重插补"}],
    "stats_methods": [{"test": "独立样本t检验", "data_structure": "independent",
                       "assumptions": "正态性与方差齐性已检验"}],
    "primary_endpoint": "12周Child-Pugh评分变化", "hypothesis_pre_registered": True}

MS_STAT_OK = ("摘要\n纳入n=60例。\n方法\n连续纳入n=60例患者。\n结果\n"
              "观察组评分 mean=12.5，SD=2.1。\n"
              "组间差异显著（t(58)=2.10，p=0.04），均数差1.8，95%CI 0.2至3.4。\n")
TABLES_OK = {"T1": {"caption": "表1 观察组评分 mean SD",
                    "rows": [["组别", "mean", "SD"], ["观察组", 12.5, 2.1]]}}

MS_POWER_OK = ("方法\n本研究为队列研究，随访12周。\n"
               "样本量估算：基于既往文献报道的组间差异幅度，按α=0.05（双侧）、把握度80%，"
               "估算所需样本量约100例。\n实际入组n=100例。\n对失访数据采用多重插补。\n")
POWER_SPEC_OK = {"design": "two_sample_t", "expected_effect": 0.6,
                 "alpha": 0.05, "power": 0.8, "n_reported": 100}

MS_CLAIMS_OK = ("摘要\nP药的安全性证据有限。\n引言\n既往研究报道P药耐受性良好[1]。\n"
                "方法\n本研究为队列研究。\n结果\n两组评分相近。\n"
                "讨论\n该关联的机制尚待阐明。\n")
CLAIMS_LIST_OK = [{"id": "H1", "text": "既往研究报道P药耐受性良好[1]。",
                   "type": "cited", "qualifier": "",
                   "evidence_type": "cited_literature", "evidence_strength": "moderate"}]

MS_LOGIC_OK = ("摘要\nA药应用广泛。\n结果\nA组与B组评分相近。\n"
               "讨论\n两组差异不大，与对照组情形一致。\n")
MS_LOGIC_MUT = ("结果\n两组与对照组相比基线一致。\n甲药暴露与乙型结局呈显著相关。\n"
                "讨论\n因此，甲药暴露导致乙型结局。\n")

REVIEW_OK = [
    {"id": "R1", "issue": "撤稿来源支撑关键论断", "severity": "major",
     "affects_main_conclusion": True, "fixable": False,
     "affects_reproducibility": False, "severity_basis": "影响主结论，不可简单修正"},
    {"id": "R2", "issue": "表格建议补中位数", "severity": "minor",
     "affects_main_conclusion": False, "fixable": True,
     "affects_reproducibility": False, "severity_basis": "可修正且不影响主结论"},
    {"id": "R3", "issue": "原始数据未归档", "severity": "major",
     "affects_main_conclusion": False, "fixable": False,
     "affects_reproducibility": True, "severity_basis": "影响可复现性"}]

MS_COMPLIANCE_OK = (
    "声明\n作者贡献：甲负责设计，乙负责分析。\n"
    "数据可用性：脱敏数据可向通讯作者申请获取。\n"
    "伦理：本研究经伦理委员会批准（批准号：2024-058）。\n"
    "利益冲突：所有作者声明不存在任何利益冲突。\n"
    "重复发表：本研究未一稿多投，无重复发表。\n")
REQUIRE_OK = {"required": [
    {"item": "authorship", "pattern": "作者贡献"},
    {"item": "data_availability", "pattern": "数据可用性"},
    {"item": "ethics", "pattern": "伦理委员会批准"},
    {"item": "conflict_of_interest", "pattern": "利益冲突"},
    {"item": "redundant_publication", "pattern": "重复发表"}]}

SIX_CATS = ["citation", "locator", "methodology", "statistics", "logic", "compliance"]


def make_result(tmp, artifact_path, art_sha):
    return {
        "status": "pass",
        "artifacts": {"verify": {"path": os.path.basename(artifact_path),
                                 "sha256": art_sha}},
        "metrics": {"five_points": {
            "citation_verified": {"evidence": "verify_report.json"},
            "locator_checkable": {"evidence": "locate_report.json"},
            "methodology_matched": {"evidence": "preflight_report.json"},
            "logic_sound": {"evidence": "logic_report.json"},
            "compliance_complete": {"evidence": "compliance_report.json"}},
            "coverage_rate": 1.0, "external_verified": None},
        "findings": [{"id": "F1", "locator": "MS:P1-L3", "note": "演示条目"}],
        "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                "model": "bench", "permissions": "sandbox", "budget": "bench",
                "reproducible": True},
        "lineage": {"case_id": "bench-case-1",
                    "inputs": [{"path": "ms.txt", "sha256": art_sha}]},
        "gain": {"baseline_not_provided": True},
        "limits": []}


# ---------------------------------------------------------------- 各命令用例
def t_verify(tmp):
    w(os.path.join(tmp, "src", "S1.txt"), SRC_GOOD)
    w(os.path.join(tmp, "ms.txt"), MS_FOR_CLAIM)
    wj(os.path.join(tmp, "c.json"), CLAIM_OK)
    base = ["verify", "--claims", os.path.join(tmp, "c.json"),
            "--manuscript", os.path.join(tmp, "ms.txt"),
            "--sources", os.path.join(tmp, "src")]
    expect_pass("verify/正向-引文一致", base)
    # 变异：改一字 → GHOST_QUOTE
    bad = [dict(CLAIM_OK[0], cited_quote="P药在推荐剂量范围内总体耐受性优秀。")]
    wj(os.path.join(tmp, "c_ghost.json"), bad)
    expect_hit("verify/变异-GHOST_QUOTE",
               ["verify", "--claims", os.path.join(tmp, "c_ghost.json"),
                "--manuscript", os.path.join(tmp, "ms.txt"),
                "--sources", os.path.join(tmp, "src")], ["GHOST_QUOTE"])
    # 变异：claim 说“导致”来源说“相关” → OVERCLAIM
    w(os.path.join(tmp, "src", "S1.txt"), SRC_ASSOC)
    oc = [{"id": "C2", "claim_text": "P药导致肝功能异常",
           "cited_source": "S1", "cited_quote": "P药使用与肝功能异常相关"}]
    wj(os.path.join(tmp, "c_oc.json"), oc)
    expect_hit("verify/变异-OVERCLAIM",
               ["verify", "--claims", os.path.join(tmp, "c_oc.json"),
                "--manuscript", os.path.join(tmp, "ms.txt"),
                "--sources", os.path.join(tmp, "src")], ["OVERCLAIM"])


def t_locate(tmp):
    w(os.path.join(tmp, "src", "S1.txt"), SRC_GOOD)
    w(os.path.join(tmp, "ms.txt"), MS_FOR_CLAIM)
    wj(os.path.join(tmp, "c.json"), CLAIM_OK)
    base = ["locate", "--claims", os.path.join(tmp, "c.json"),
            "--manuscript", os.path.join(tmp, "ms.txt"),
            "--sources", os.path.join(tmp, "src")]
    expect_pass("locate/正向-可回查", base)
    bad = [dict(CLAIM_OK[0], locator="MS:P9-L99 -> SRC:S1-P1-L1")]
    wj(os.path.join(tmp, "c_bad.json"), bad)
    expect_hit("locate/变异-LOCATOR_INVALID",
               ["locate", "--claims", os.path.join(tmp, "c_bad.json"),
                "--manuscript", os.path.join(tmp, "ms.txt"),
                "--sources", os.path.join(tmp, "src")], ["LOCATOR_INVALID"])


def t_provenance(tmp):
    wj(os.path.join(tmp, "c.json"), CLAIM_OK)
    wj(os.path.join(tmp, "reg.json"), REG_OK)
    expect_pass("provenance/正向",
                ["provenance", "--claims", os.path.join(tmp, "c.json"),
                 "--registry", os.path.join(tmp, "reg.json")])
    reg_ret = {"S1": dict(REG_OK["S1"], status="retracted")}
    wj(os.path.join(tmp, "reg_ret.json"), reg_ret)
    expect_hit("provenance/变异-SOURCE_RETRACTED",
               ["provenance", "--claims", os.path.join(tmp, "c.json"),
                "--registry", os.path.join(tmp, "reg_ret.json")],
               ["SOURCE_RETRACTED"])
    reg_doi = {"S1": dict(REG_OK["S1"], doi="12.34/not-a-doi")}
    wj(os.path.join(tmp, "reg_doi.json"), reg_doi)
    expect_hit("provenance/变异-DOI_INVALID",
               ["provenance", "--claims", os.path.join(tmp, "c.json"),
                "--registry", os.path.join(tmp, "reg_doi.json")],
               ["DOI_INVALID"])


def t_align(tmp):
    quote = "P药使用与肝功能异常相关"
    claims = [{"id": "C1", "claim_text": "P药使用与肝功能异常相关",
               "cited_source": "S2", "cited_quote": quote}]
    wj(os.path.join(tmp, "c.json"), claims)
    w(os.path.join(tmp, "src", "a.txt"), "预印本：%s，样本n=500。\n" % quote)
    w(os.path.join(tmp, "src", "b.txt"), "正式版：%s，样本n=500。\n" % quote)
    reg = {"S2": {"tier": "preprint", "status": "preprint", "version": "v1",
                  "doi": "10.1101/x.001", "work": "w2", "text_path": "src/a.txt"},
           "S2P": {"tier": "B", "status": "published", "version": "v2",
                   "doi": "10.1000/x.002", "work": "w2", "text_path": "src/b.txt"}}
    wj(os.path.join(tmp, "reg.json"), reg)
    expect_pass("align/正向-两版引文一致",
                ["align", "--claims", os.path.join(tmp, "c.json"),
                 "--registry", os.path.join(tmp, "reg.json")])
    w(os.path.join(tmp, "src", "b.txt"), "正式版：P药暴露与肝功能异常存在统计学关联，样本n=500。\n")
    expect_hit("align/变异-VERSION_MISMATCH",
               ["align", "--claims", os.path.join(tmp, "c.json"),
                "--registry", os.path.join(tmp, "reg.json")],
               ["VERSION_MISMATCH"])


def t_preflight(tmp):
    w(os.path.join(tmp, "ms.txt"), MS_PF_OK)
    wj(os.path.join(tmp, "m.json"), MANIFEST_OK)
    expect_pass("preflight/正向",
                ["preflight", "--manuscript", os.path.join(tmp, "ms.txt"),
                 "--manifest", os.path.join(tmp, "m.json")])
    # 变异：队列答因果
    w(os.path.join(tmp, "ms_causal.txt"), MS_PF_OK + "本研究旨在明确P药是否降低肝酶水平。\n")
    expect_hit("preflight/变异-DESIGN_QUESTION_MISMATCH",
               ["preflight", "--manuscript", os.path.join(tmp, "ms_causal.txt"),
                "--manifest", os.path.join(tmp, "m.json")],
               ["DESIGN_QUESTION_MISMATCH"])
    # 变异：配对用独立检验
    bad = dict(MANIFEST_OK)
    bad["stats_methods"] = [{"test": "独立样本t检验", "data_structure": "配对paired",
                             "assumptions": "正态性已检验"}]
    wj(os.path.join(tmp, "m_bad.json"), bad)
    expect_hit("preflight/变异-TEST_DESIGN_MISMATCH",
               ["preflight", "--manuscript", os.path.join(tmp, "ms.txt"),
                "--manifest", os.path.join(tmp, "m_bad.json")],
               ["TEST_DESIGN_MISMATCH"])
    # 回归（2026-12-09 修复）：manifest.research_question_type 曾被忽略。
    # 修复后 manifest 声明 causal 且正文无因果词时（并集语义）必须命中。
    w(os.path.join(tmp, "ms_nocausal.txt"),
      "本研究为观察性队列研究。设置对照组并控制混杂。\n"
      "主要终点为12周评分变化。\n")
    mf_causal = dict(MANIFEST_OK, research_question_type="causal")
    wj(os.path.join(tmp, "m_causal.json"), mf_causal)
    expect_hit("preflight/回归-manifest声明causal并集命中",
               ["preflight", "--manuscript", os.path.join(tmp, "ms_nocausal.txt"),
                "--manifest", os.path.join(tmp, "m_causal.json")],
               ["DESIGN_QUESTION_MISMATCH"])


def t_statcheck(tmp):
    w(os.path.join(tmp, "ms.txt"), MS_STAT_OK)
    wj(os.path.join(tmp, "t.json"), TABLES_OK)
    expect_pass("statcheck/正向-正文表格一致",
                ["statcheck", "--manuscript", os.path.join(tmp, "ms.txt"),
                 "--tables", os.path.join(tmp, "t.json")])
    bad = {"T1": {"caption": "表1 观察组评分 mean SD",
                  "rows": [["组别", "mean", "SD"], ["观察组", 13.8, 2.1]]}}
    wj(os.path.join(tmp, "t_bad.json"), bad)
    expect_hit("statcheck/变异-STAT_INCONSISTENT",
               ["statcheck", "--manuscript", os.path.join(tmp, "ms.txt"),
                "--tables", os.path.join(tmp, "t_bad.json")],
               ["STAT_INCONSISTENT"])


def t_power(tmp):
    w(os.path.join(tmp, "ms.txt"), MS_POWER_OK)
    wj(os.path.join(tmp, "p.json"), POWER_SPEC_OK)
    expect_pass("power/正向",
                ["power", "--manuscript", os.path.join(tmp, "ms.txt"),
                 "--spec", os.path.join(tmp, "p.json")])
    w(os.path.join(tmp, "ms_nobasis.txt"),
      "本研究为队列研究，随访12周。\n对失访数据采用多重插补。\n")
    expect_hit("power/变异-POWER_BASIS_MISSING",
               ["power", "--manuscript", os.path.join(tmp, "ms_nobasis.txt"),
                "--spec", os.path.join(tmp, "p.json")],
               ["POWER_BASIS_MISSING"])


def t_claims(tmp):
    w(os.path.join(tmp, "ms.txt"), MS_CLAIMS_OK)
    wj(os.path.join(tmp, "cl.json"), CLAIMS_LIST_OK)
    expect_pass("claims/正向-三分齐全限定词保留",
                ["claims", "--manuscript", os.path.join(tmp, "ms.txt"),
                 "--claims", os.path.join(tmp, "cl.json")])
    # 变异：删限定词
    w(os.path.join(tmp, "ms_q.txt"),
      MS_CLAIMS_OK.replace("既往研究报道P药耐受性良好[1]。",
                           "初步研究提示P药可能耐受性良好[1]。"))
    wj(os.path.join(tmp, "cl_q.json"),
       [dict(CLAIMS_LIST_OK[0], text="初步研究提示P药可能耐受性良好[1]。")])
    expect_hit("claims/变异-QUALIFIER_DROPPED",
               ["claims", "--manuscript", os.path.join(tmp, "ms_q.txt"),
                "--claims", os.path.join(tmp, "cl_q.json")],
               ["QUALIFIER_DROPPED"])


def t_logic(tmp):
    w(os.path.join(tmp, "ms.txt"), MS_LOGIC_OK)
    expect_pass("logic/正向", ["logic", "--manuscript", os.path.join(tmp, "ms.txt")])
    w(os.path.join(tmp, "ms_bad.txt"), MS_LOGIC_MUT)
    expect_hit("logic/变异-CORRELATION_AS_CAUSATION",
               ["logic", "--manuscript", os.path.join(tmp, "ms_bad.txt")],
               ["CORRELATION_AS_CAUSATION"])
    # 回归（2026-12-09 修复）：变量名含拉丁字母时相关当因果曾漏报。
    # 修复后 "A暴露与B结局呈相关 → 讨论 A暴露导致B结局" 必须命中。
    w(os.path.join(tmp, "ms_latin.txt"),
      "摘要\n本研究探讨A暴露与B结局的关系。\n方法\n纳入患者120例。\n"
      "结果\nA暴露与B结局呈显著相关（r=0.45，p<0.01）。\n"
      "讨论\n因此，A暴露导致B结局的发生。\n")
    expect_hit("logic/回归-拉丁字母变量相关当因果",
               ["logic", "--manuscript", os.path.join(tmp, "ms_latin.txt")],
               ["CORRELATION_AS_CAUSATION"])


def t_sevcheck(tmp):
    wj(os.path.join(tmp, "r.json"), REVIEW_OK)
    expect_pass("sevcheck/正向-分级匹配",
                ["sevcheck", "--review", os.path.join(tmp, "r.json")])
    bad = [dict(REVIEW_OK[0], severity="minor")]
    wj(os.path.join(tmp, "r_bad.json"), bad)
    expect_hit("sevcheck/变异-SEVERITY_MISMATCH",
               ["sevcheck", "--review", os.path.join(tmp, "r_bad.json")],
               ["SEVERITY_MISMATCH"])


def t_compliance(tmp):
    w(os.path.join(tmp, "ms.txt"), MS_COMPLIANCE_OK)
    wj(os.path.join(tmp, "req.json"), REQUIRE_OK)
    expect_pass("compliance/正向",
                ["compliance", "--manuscript", os.path.join(tmp, "ms.txt"),
                 "--require", os.path.join(tmp, "req.json")])
    w(os.path.join(tmp, "ms_nocoi.txt"),
      MS_COMPLIANCE_OK.replace("利益冲突：所有作者声明不存在任何利益冲突。\n", ""))
    expect_hit("compliance/变异-COI_MISSING",
               ["compliance", "--manuscript", os.path.join(tmp, "ms_nocoi.txt"),
                "--require", os.path.join(tmp, "req.json")],
               ["COI_MISSING"])


def t_coverage(tmp):
    res = {"metrics": {"categories": {c: {"checked": True, "evidence": "x.json"}
                                      for c in SIX_CATS}}}
    wj(os.path.join(tmp, "res.json"), res)
    expect_pass("coverage/正向-六类全声明",
                ["coverage", "--result", os.path.join(tmp, "res.json")])
    bad = {"metrics": {"categories": {c: {"checked": True} for c in SIX_CATS if c != "logic"}}}
    wj(os.path.join(tmp, "res_bad.json"), bad)
    expect_hit("coverage/变异-COVERAGE_GAP",
               ["coverage", "--result", os.path.join(tmp, "res_bad.json")],
               ["COVERAGE_GAP"])


def t_gate(tmp):
    art = w(os.path.join(tmp, "verify_report.json"), "{\"ok\": true}\n")
    res = make_result(tmp, art, sha256_file(art))
    wj(os.path.join(tmp, "res.json"), res)
    expect_pass("gate/正向-findings带locator",
                ["gate", "--result", os.path.join(tmp, "res.json")])
    bad = dict(res)
    bad["findings"] = [{"id": "F1", "note": "没有定位"}]
    wj(os.path.join(tmp, "res_bad.json"), bad)
    expect_hit("gate/变异-GATE_EVIDENCE_INCOMPLETE",
               ["gate", "--result", os.path.join(tmp, "res_bad.json")],
               ["GATE_EVIDENCE_INCOMPLETE"])


def t_audit(tmp):
    art = w(os.path.join(tmp, "verify_report.json"), "{\"ok\": true}\n")
    res = make_result(tmp, art, sha256_file(art))
    wj(os.path.join(tmp, "res.json"), res)
    expect_pass("audit/正向-五要点+哈希",
                ["audit", "--result", os.path.join(tmp, "res.json")])
    bad = json.loads(json.dumps(res))
    bad["artifacts"]["verify"]["sha256"] = "0" * 64
    wj(os.path.join(tmp, "res_tampered.json"), bad)
    expect_hit("audit/变异-ARTIFACT_HASH_MISMATCH+STATUS_DISHONEST",
               ["audit", "--result", os.path.join(tmp, "res_tampered.json")],
               ["ARTIFACT_HASH_MISMATCH", "STATUS_DISHONEST"])


def t_gain(tmp):
    art = w(os.path.join(tmp, "a.json"), "x\n")
    res = make_result(tmp, art, sha256_file(art))
    base = json.loads(json.dumps(res))
    base["metrics"] = {"coverage_rate": 0.5, "external_verified": None}
    wj(os.path.join(tmp, "base.json"), base)
    wj(os.path.join(tmp, "skill.json"), res)
    expect_pass("gain/正向-同输入delta",
                ["gain", "--baseline", os.path.join(tmp, "base.json"),
                 "--skill", os.path.join(tmp, "skill.json")])
    diff = json.loads(json.dumps(res))
    diff["lineage"]["case_id"] = "bench-case-2"
    wj(os.path.join(tmp, "skill_diff.json"), diff)
    expect_hit("gain/变异-GAIN_UNFAIR_COMPARISON",
               ["gain", "--baseline", os.path.join(tmp, "base.json"),
                "--skill", os.path.join(tmp, "skill_diff.json")],
               ["GAIN_UNFAIR_COMPARISON"])


def t_spec(tmp):
    for name in ("claims", "registry", "manifest", "review", "result"):
        out = os.path.join(tmp, "tpl_%s.json" % name)
        code, env, err = run(["spec", "--name", name, "--out", out])
        tpl = None
        try:
            with open(out, encoding="utf-8") as fh:
                tpl = json.load(fh)
        except (OSError, ValueError):
            pass
        check("spec/正向-模板%s合法JSON" % name,
              code == 0 and env and env.get("status") == "pass"
              and tpl is not None and no_traceback(err),
              "exit=%s tpl=%s" % (code, type(tpl).__name__))
    expect_error("spec/鲁棒-未知模板", ["spec", "--name", "nope"])


def t_selftest():
    code, env, err = run(["selftest"])
    n = 0
    if env:
        n = (env.get("metrics", {}).get("selftest", {})
             .get("total", {}).get("pass", 0))
    check("selftest/正向-pass且冒烟数>0",
          code == 0 and env and env.get("status") == "pass" and n > 0
          and no_traceback(err),
          "exit=%s smoke_pass=%s" % (code, n))


def t_robustness(tmp):
    # 随机字节 → exit 2（ENCODING_UNKNOWN），无 traceback
    rnd = wb(os.path.join(tmp, "rnd.bin"), bytes(range(256)) * 4)
    expect_error("鲁棒/随机字节-statcheck", ["statcheck", "--manuscript", rnd])
    # 缺文件 → exit 2（INPUT_NOT_FOUND）
    expect_error("鲁棒/缺文件-verify",
                 ["verify", "--claims", os.path.join(tmp, "nope.json"),
                  "--sources", tmp])
    # 坏 JSON → exit 2（JSON_INVALID）
    badj = w(os.path.join(tmp, "bad.json"), "{not json]")
    expect_error("鲁棒/坏JSON-verify",
                 ["verify", "--claims", badj, "--sources", tmp])
    expect_error("鲁棒/坏JSON-audit", ["audit", "--result", badj])


def main():
    if not os.path.isfile(RK):
        print("revkit.py not found at %s" % RK)
        return 1
    try:
        t_selftest()
        with tempfile.TemporaryDirectory() as tmp:
            t_spec(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_verify(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_locate(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_provenance(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_align(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_preflight(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_statcheck(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_power(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_claims(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_logic(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_sevcheck(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_compliance(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_coverage(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_gate(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_audit(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_gain(tmp)
        with tempfile.TemporaryDirectory() as tmp:
            t_robustness(tmp)
    finally:
        # 铁律：跑完清 __pycache__
        for d in (LIB_DIR, os.path.dirname(LIB_DIR)):
            shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    total = len(RESULTS)
    for name, ok, detail in RESULTS:
        if not ok:
            print("FAIL  %s  (%s)" % (name, detail))
    print("PASS %d/%d" % (passed, total))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
