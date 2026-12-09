#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py — data-analysis 引擎回归 bench（黑盒，纯标准库）。

用法：python3 bench_run.py  （末尾打印 PASS x/y 并以 0/1 退出）

原则：
  * 只经 subprocess 调 datakit.py（黑盒）；夹具全部放临时目录，不依赖 samples/。
  * 每命令 ≥1 正向（退出 0、status=pass、violations 为空——零误杀）
    + ≥1 变异（退出 1、必中码 ⊆ violations——必命中）
    + 鲁棒性（随机字节/缺文件/坏 JSON → 退出 2，stderr 无 Traceback）。
  * 2026-12-08 已修复的引擎缺陷（用例已改为断言正确行为）：
      BUG-1/2 deliver.py cmd_audit 的 six 残留引用 + mark_unchecked 未导入，
             曾使 audit 全崩 TOOL_INTERNAL_ERROR；已修复并回归（见 t_audit 三项）。
             ARTIFACT_HASH_MISMATCH / STATUS_DISHONEST 检测现已可达并必拦。
      GAP-1  statskit 的 CI_METHOD_UNSTATED 是不可达的 dead guard：
             所有检验内核恒写 ci_method，黑盒输入无法触发（infer 变异改用
             TEST_DESIGN_MISMATCH 覆盖）。
      GAP-2  profile --dictionary 引用 CSV 不存在的列时静默忽略（无拦截码），
             profile 变异改用 DICTIONARY_INVALID（字典结构非法）覆盖。
      GAP-3  pipeline 走 statskit 实现时 run.rows.stats = None（statskit 结果
             无顶层 n），跨段行数守恒复核被跳过。
"""
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DK = os.path.normpath(os.path.join(HERE, "..", "scripts", "datakit.py"))

RESULTS = []  # (name, ok, detail)


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print("[%s] %s%s" % ("ok" if ok else "FAIL", name,
                         (" :: %s" % detail) if (detail and not ok) else ""))


def run_cmd(args, cwd=None):
    """黑盒调用 datakit.py；返回 (rc, envelope|None, stderr)。"""
    proc = subprocess.run([sys.executable, DK] + list(args),
                          capture_output=True, text=True, cwd=cwd)
    env = None
    try:
        env = json.loads(proc.stdout)
    except ValueError:
        pass
    return proc.returncode, env, proc.stderr


def expect(name, rc, env, stderr, want_rc, want_status, codes=(),
           violations_empty=False):
    """统一信封断言：退出码 + status + 必中码 + 无 Traceback。"""
    ok = rc == want_rc
    if env is None:
        check(name, False, "stdout 不是 JSON 信封 (rc=%d): %r" % (rc, stderr[:200]))
        return False
    ok = ok and env.get("status") == want_status
    have = {v.get("code") for v in env.get("violations", [])}
    err = (env.get("metrics", {}).get("error") or {}).get("code")
    if err:
        have.add(err)
    ok = ok and set(codes) <= have
    if violations_empty:
        ok = ok and not env.get("violations")
    ok = ok and "Traceback" not in stderr
    detail = "rc=%d status=%s codes=%s stderr=%r" % (
        rc, env.get("status"), sorted(have), stderr[:120])
    check(name, ok, detail)
    return ok


def wj(dirpath, name, obj):
    p = os.path.join(dirpath, name)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    return p


def wt(dirpath, name, text):
    p = os.path.join(dirpath, name)
    with open(p, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    return p


def rj(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------- 共享夹具数据
A_VALS = [1085, 1112, 1068, 1130, 1097, 1075, 1145, 1108, 1062, 1091, 1123, 1102]
B_VALS = [1164, 1219, 1189, 1200, 1137, 1258, 1177, 1224, 1202, 1155, 1232, 1190]
# 手算核对基准（statistics 独立重算）：t ≈ -7.7385（任务基准 t≈-7.73），df ≈ 20.18


def welch_t(a, b):
    n0, n1 = len(a), len(b)
    m0, m1 = statistics.fmean(a), statistics.fmean(b)
    v0, v1 = statistics.variance(a), statistics.variance(b)
    se2 = v0 / n0 + v1 / n1
    t = (m0 - m1) / math.sqrt(se2)
    df = se2 ** 2 / ((v0 / n0) ** 2 / (n0 - 1) + (v1 / n1) ** 2 / (n1 - 1))
    return t, df


def clean24_csv(td):
    lines = ["subject_id,dose_group,conc"]
    for i, v in enumerate(A_VALS):
        lines.append("A%02d,Dose_A,%d" % (i + 1, v))
    for i, v in enumerate(B_VALS):
        lines.append("B%02d,Dose_B,%d" % (i + 1, v))
    return wt(td, "clean24.csv", "\n".join(lines) + "\n")


def analysis_spec(td, name="analysis.json"):
    return wj(td, name, {
        "design": "independent_two", "groups": "dose_group", "value": "conc",
        "alpha": 0.05, "correction": "none",
        "ci": {"method": "t_exact", "seed": 42}, "seed": 42})


def viz_spec(td, with_error=True):
    viz = {"purpose": "comparison", "x": "dose_group", "y": "conc",
           "group": None, "title": "bench", "unit": "ng/mL"}
    if with_error:
        viz["error"] = "sem"
    return wj(td, "viz.json", viz)


def audit_result(td, artifact_path, five_points=None, tamper=False):
    import hashlib
    sha = hashlib.sha256(open(artifact_path, "rb").read()).hexdigest()
    if tamper:
        sha = "0" * 64
    res = {
        "status": "pass",
        "artifacts": {"profile": {"path": os.path.basename(artifact_path),
                                  "sha256": sha}},
        "metrics": {"external_verified": None},
        "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                "model": "bench", "permissions": "none", "budget": "bench"},
        "lineage": {"case_id": "bench", "inputs": [
            {"path": "raw.csv", "sha256": "0" * 64}]},
        "limits": [],
    }
    if five_points:
        res["metrics"]["five_points"] = {
            "profile": {"evidence": "a.json"},
            "clean_audit": {"evidence": "b.json"},
            "stats_binding": {"evidence": "c.json"},
            "chart_consistency": {"evidence": "d.svg"},
            "pipeline_replay": {"evidence": "e.json"}}
    return res


# ---------------------------------------------------------------- 各命令用例

def t_selftest(td):
    rc, env, se = run_cmd(["selftest"])
    ok = expect("selftest_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    st = ((env or {}).get("metrics", {}).get("selftest") or {}).get("total", {})
    check("selftest_smoke_count", ok and st.get("pass", 0) > 0,
          "smoke pass=%r" % st.get("pass"))


def t_spec(td):
    ok = True
    for name in ("rules", "analysis", "viz", "pipeline", "result"):
        rc, env, se = run_cmd(["spec", "--name", name])
        ok = ok and rc == 0 and env is not None \
            and isinstance(env.get("metrics", {}).get("template"), dict) \
            and env.get("status") == "pass" and not env.get("violations") \
            and "Traceback" not in se
    check("spec_templates_positive", ok)


def t_profile(td):
    csvp = wt(td, "p.csv", "id,age,conc\nP01,25,1.5\nP02,NA,2.5\nP03,30,\nP04,41,3.0\n")
    outp = os.path.join(td, "profile.json")
    rc, env, se = run_cmd(["profile", "--csv", csvp, "--out", outp])
    ok = expect("profile_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    prof = rj(outp)
    cols = {c["column"]: c for c in prof["columns"]}
    ok = ok and cols["age"]["inferred_type"] == "integer" \
        and cols["age"]["missing"]["total"] == 1 \
        and abs(cols["age"]["missing"]["rate"] - 0.25) < 1e-9 \
        and cols["conc"]["inferred_type"] == "numeric" \
        and cols["conc"]["missing"]["total"] == 1 \
        and prof["rows"] == 4
    check("profile_values_handcheck", ok)
    # 变异：dictionary 结构非法（GAP-2：dict 引不存在列被静默忽略，无码可命中）
    bad_dict = wj(td, "dict.json", {"fields": ["age"]})
    rc, env, se = run_cmd(["profile", "--csv", csvp, "--dictionary", bad_dict,
                           "--out", os.path.join(td, "p2.json")])
    expect("profile_mutation_dictionary_invalid", rc, env, se, 2, "error",
           codes=("DICTIONARY_INVALID",))


def t_clean(td):
    rows = ["id,val"] + ["R%02d,%.1f" % (i, 10.0 + i) for i in range(1, 20)] \
           + ["R20,NA"]
    csvp = wt(td, "c.csv", "\n".join(rows) + "\n")
    rules = wj(td, "rules.json", {"fields": {"val": {
        "type": {"to": "float", "reason": "数值列"},
        "missing": {"policy": "drop", "reason": "缺失剔除留痕（1/20=5%）"}}}})
    outp = os.path.join(td, "cleaned.csv")
    rc, env, se = run_cmd(["clean", "--csv", csvp, "--rules", rules,
                           "--out", outp])
    ok = expect("clean_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    audit = rj(os.path.join(td, "clean_audit.json"))
    m = (env or {}).get("metrics", {})
    ok = ok and m.get("rows_in") == 20 and m.get("rows_out") == 19 \
        and m.get("conservation_holds") is True \
        and all(s.get("reason") for s in audit["steps"]
                if s["step"] in ("missing", "outliers")) \
        and audit["metrics"]["rows_in"] - audit["metrics"]["rows_dropped_missing"] \
            - audit["metrics"]["rows_dropped_outliers"] \
            == audit["metrics"]["rows_out"]
    check("clean_row_conservation", ok)
    # 变异 1：缺 reason → RULE_UNJUSTIFIED
    bad_rules = wj(td, "rules_bad.json", {"fields": {"val": {
        "missing": {"policy": "drop"}}}})
    rc, env, se = run_cmd(["clean", "--csv", csvp, "--rules", bad_rules,
                           "--out", os.path.join(td, "c2.csv")])
    expect("clean_mutation_rule_unjustified", rc, env, se, 1, "violation",
           codes=("RULE_UNJUSTIFIED",))
    # 变异 2：float→int 非整 → TYPE_CONVERSION_LOSS
    csv2 = wt(td, "c3.csv", "id,val\n1,1.5\n2,2\n3,3.0\n")
    rules2 = wj(td, "rules_int.json", {"fields": {"val": {
        "type": {"to": "int", "reason": "演示非整转换"}}}})
    rc, env, se = run_cmd(["clean", "--csv", csv2, "--rules", rules2,
                           "--out", os.path.join(td, "c4.csv")])
    expect("clean_mutation_type_conversion_loss", rc, env, se, 1, "violation",
           codes=("TYPE_CONVERSION_LOSS",))


def t_dedupe(td):
    csvp = wt(td, "d.csv",
              "sample_id,grp,visit_date,conc\n"
              "P01,A,2026-01-05,10.5\n"
              "P01,A,2026-01-12,11.0\n"
              "P02,B,2026-01-05,20.1\n"
              "P03,B,2026-01-06,19.8\n")
    outp = os.path.join(td, "dedupe.json")
    rc, env, se = run_cmd(["dedupe", "--csv", csvp, "--key", "sample_id",
                           "--retain", "latest:visit_date", "--out", outp])
    ok = expect("dedupe_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    rep = rj(outp)
    ok = ok and len(rep["decisions"]) == 1 \
        and rep["decisions"][0]["keep"]["row"] == 3 \
        and "latest" in rep["decisions"][0]["rationale"]
    check("dedupe_retain_rationale", ok)
    # 变异：retain min:<非数值列> → DUPLICATE_GROUP_UNRESOLVED
    rc, env, se = run_cmd(["dedupe", "--csv", csvp, "--key", "sample_id",
                           "--retain", "min:grp",
                           "--out", os.path.join(td, "dedupe2.json")])
    expect("dedupe_mutation_group_unresolved", rc, env, se, 1, "violation",
           codes=("DUPLICATE_GROUP_UNRESOLVED",))


def t_align(td):
    left = wt(td, "a.csv",
              "Sample_ID,Group,Weight_kg\n" +
              "\n".join("S%02d,%s,%.1f" % (i, "Dose_A" if i % 2 else "Dose_B",
                                           60.0 + i) for i in range(1, 13))
              + "\n")
    right = wt(td, "b.csv",
               "sample_id,CONC_NG_ML,Batch\n" +
               "\n".join(["S%02d,%d,batch-1" % (i, 1000 + i)
                          for i in range(1, 10)] +
                         ["X%02d,%d,batch-9" % (i, 9990 + i)
                          for i in range(1, 4)]) + "\n")
    outp = os.path.join(td, "mapping.json")
    rc, env, se = run_cmd(["align", "--left", left, "--right", right,
                           "--out", outp])
    ok = expect("align_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    mp = rj(outp)
    f0 = mp["fields"][0]
    ok = ok and f0["left"] == "Sample_ID" and f0["right"] == "sample_id" \
        and f0["mapped_by"] == "casefold" \
        and abs(mp["key_coverage"]["hit_rate"] - 0.75) < 1e-9 \
        and mp["key_coverage"]["orphans_left_total"] == 3
    check("align_mapping_and_coverage", ok)
    # 变异：覆盖率 <50% → KEY_COVERAGE_LOW
    right2 = wt(td, "b2.csv",
                "sample_id,CONC_NG_ML\nS01,1\nS02,2\nX01,9\nX02,8\n")
    rc, env, se = run_cmd(["align", "--left", left, "--right", right2,
                           "--out", os.path.join(td, "mapping2.json")])
    expect("align_mutation_key_coverage_low", rc, env, se, 1, "violation",
           codes=("KEY_COVERAGE_LOW",))


def t_convert(td):
    csvp = wt(td, "cv.csv", "id,conc\n1,1100\n2,1200.5\n3,1.2e3\n")
    plan = wj(td, "conv.json", {"columns": {"conc": {
        "unit": {"from": "ng/mL", "to": "µg/mL", "factor": 0.001}}}})
    outp = os.path.join(td, "converted.csv")
    rc, env, se = run_cmd(["convert", "--csv", csvp, "--plan", plan,
                           "--out", outp])
    ok = expect("convert_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    got = [l.split(",")[1] for l in open(outp, encoding="utf-8")
           .read().strip().splitlines()[1:]]
    audit = rj(os.path.join(td, "conv_audit.json"))
    ok = ok and got == ["1.1", "1.2005", "1.2"] \
        and audit["mapping_table"][0]["operations"][0]["op"] == "unit" \
        and audit["mapping_table"][0]["irreversible"] is False
    check("convert_mapping_handcheck", ok, "got=%r" % got)
    # 变异：round 丢精度 → PRECISION_LOSS
    csv2 = wt(td, "cv2.csv", "id,v\n1,1.234\n2,5.678\n3,9.111\n")
    plan2 = wj(td, "conv2.json", {"columns": {"v": {
        "unit": {"factor": 1, "round": 1}}}})
    rc, env, se = run_cmd(["convert", "--csv", csv2, "--plan", plan2,
                           "--out", os.path.join(td, "cv3.csv")])
    expect("convert_mutation_precision_loss", rc, env, se, 1, "violation",
           codes=("PRECISION_LOSS",))


def t_recommend(td):
    csvp = clean24_csv(td)
    spec = analysis_spec(td)
    rc, env, se = run_cmd(["recommend", "--csv", csvp, "--spec", spec,
                           "--out", os.path.join(td, "rec.json")])
    ok = expect("recommend_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    ok = ok and (env or {}).get("metrics", {}).get("recommended_test") \
        == "welch_t"
    check("recommend_welch_t_n12", ok)
    # 变异：paired 缺 paired_id → DESIGN_MISMATCH
    pspec = wj(td, "paired.json", {"design": "paired", "groups": "dose_group",
                                   "value": "conc", "alpha": 0.05})
    rc, env, se = run_cmd(["recommend", "--csv", csvp, "--spec", pspec,
                           "--out", os.path.join(td, "rec2.json")])
    expect("recommend_mutation_design_mismatch", rc, env, se, 1, "violation",
           codes=("DESIGN_MISMATCH",))


def t_infer(td):
    csvp = clean24_csv(td)
    spec = analysis_spec(td)
    outp = os.path.join(td, "infer.json")
    rc, env, se = run_cmd(["infer", "--csv", csvp, "--spec", spec,
                           "--out", outp])
    ok = expect("infer_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    res = rj(outp)
    t_ref, df_ref = welch_t(A_VALS, B_VALS)
    t_eng = res["test"]["statistic"]
    ok = ok and res["test"]["name"] == "welch_t" \
        and abs(t_eng - t_ref) < 1e-9 \
        and abs(t_eng - (-7.73)) < 0.01 \
        and abs(res["test"]["df"] - df_ref) < 1e-9 \
        and res["test"]["p_value"] < 1e-5 \
        and res["effect"].get("ci_method") and res["estimate"].get("ci_method")
    check("infer_welch_handcheck_t~-7.73", ok,
          "t=%r ref=%r" % (t_eng, t_ref))
    # 变异：执行检验与既有 recommend 结论不符 → TEST_DESIGN_MISMATCH
    # （GAP-1：CI_METHOD_UNSTATED 为不可达 dead guard，见文件头注释）
    prior = wj(td, "prior.json", {"recommendation": {"test": "mann_whitney_u"}})
    rc, env, se = run_cmd(["infer", "--csv", csvp, "--spec", spec,
                           "--analysis", prior,
                           "--out", os.path.join(td, "infer2.json")])
    expect("infer_mutation_test_design_mismatch", rc, env, se, 1, "violation",
           codes=("TEST_DESIGN_MISMATCH",))


def t_vizspec(td):
    csvp = clean24_csv(td)
    viz = viz_spec(td)
    outp = os.path.join(td, "chart_spec.json")
    rc, env, se = run_cmd(["vizspec", "--csv", csvp, "--spec", viz,
                           "--out", outp])
    ok = expect("vizspec_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    cs = rj(outp)
    means = {d["group"]: d for d in cs["data"]}
    sa, sb = statistics.stdev(A_VALS), statistics.stdev(B_VALS)
    ok = ok and cs["chart_type"] == "bar" \
        and abs(means["Dose_A"]["mean"] - statistics.fmean(A_VALS)) < 1e-9 \
        and abs(means["Dose_B"]["mean"] - statistics.fmean(B_VALS)) < 1e-9 \
        and abs(means["Dose_A"]["sem"] - sa / math.sqrt(12)) < 1e-9 \
        and abs(means["Dose_B"]["sem"] - sb / math.sqrt(12)) < 1e-9 \
        and cs["labels"]["error_bar_def"] == "sem"
    check("vizspec_means_match_stat_summarize", ok)
    # 变异：comparison 未声明 error → ERROR_BAR_UNDEFINED
    viz2 = viz_spec(td, with_error=False)
    rc, env, se = run_cmd(["vizspec", "--csv", csvp, "--spec", viz2,
                           "--out", os.path.join(td, "cs2.json")])
    expect("vizspec_mutation_error_bar_undefined", rc, env, se, 1,
           "violation", codes=("ERROR_BAR_UNDEFINED",))


def _make_chart_spec(td):
    csvp = clean24_csv(td)
    viz = viz_spec(td)
    outp = os.path.join(td, "chart_spec.json")
    run_cmd(["vizspec", "--csv", csvp, "--spec", viz, "--out", outp])
    return outp


def t_render(td):
    cs = _make_chart_spec(td)
    svg = os.path.join(td, "chart.svg")
    rc, env, se = run_cmd(["render", "--spec", cs, "--out", svg])
    ok = expect("render_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    text = open(svg, encoding="utf-8").read()
    ok = ok and 'data-verify="group=Dose_A;;mean=1099.833333' in text \
        and 'data-verify="group=Dose_B;;mean=1195.583333' in text \
        and "viewBox" in text
    check("render_svg_verify_anchors", ok)
    # 变异：significance 指向不存在组 → RENDER_DATA_INCONSISTENT
    # （渲染后回读校验同源；"改 SVG 数字"在黑盒外不可达，同码覆盖）
    spec = rj(cs)
    spec["significance"] = [{"groups": ["Dose_A", "ZZZ"], "p": 0.01,
                             "label": "*"}]
    cs2 = wj(td, "chart_spec_bad.json", spec)
    rc, env, se = run_cmd(["render", "--spec", cs2,
                           "--out", os.path.join(td, "chart2.svg")])
    expect("render_mutation_data_inconsistent", rc, env, se, 1, "violation",
           codes=("RENDER_DATA_INCONSISTENT",))


def t_readability(td):
    cs = _make_chart_spec(td)
    svg = os.path.join(td, "chart.svg")
    run_cmd(["render", "--spec", cs, "--out", svg])
    man = wj(td, "manifest.json", {"charts": [{
        "svg_path": "chart.svg", "type": "bar", "width_mm": 85,
        "colors": ["#0072B2", "#E69F00"], "error_bar": "sem",
        "categories": 2,
        "labels": {"x_title": "dose_group", "y_title": "conc",
                   "unit": "ng/mL"}}]})
    rc, env, se = run_cmd(["readability", "--manifest", man,
                           "--out", os.path.join(td, "read.json")])
    expect("readability_positive", rc, env, se, 0, "pass",
           violations_empty=True)
    # 变异：红绿对 → COLOR_NOT_CVD_SAFE
    man2 = wj(td, "manifest_rg.json", {"charts": [{
        "svg_path": "chart.svg", "type": "bar", "width_mm": 85,
        "colors": ["#FF0000", "#00CC00"], "error_bar": "sem",
        "categories": 2}]})
    rc, env, se = run_cmd(["readability", "--manifest", man2,
                           "--out", os.path.join(td, "read2.json")])
    expect("readability_mutation_color_not_cvd_safe", rc, env, se, 1,
           "violation", codes=("COLOR_NOT_CVD_SAFE",))


def _dirty26_and_configs(td):
    """pipeline 夹具：26 行脏 CSV（1 缺失 + 1 超量程异常值）+ 全套配置。"""
    lines = ["subject_id,dose_group,conc"]
    for i, v in enumerate(A_VALS):
        lines.append("A%02d,Dose_A,%d" % (i + 1, v))
    lines.append("A13,Dose_A,NA")
    for i, v in enumerate(B_VALS):
        lines.append("B%02d,Dose_B,%d" % (i + 1, v))
    lines.append("B13,Dose_B,2500")
    csvp = wt(td, "raw.csv", "\n".join(lines) + "\n")
    rules = wj(td, "rules.json", {"fields": {"conc": {
        "type": {"to": "float", "reason": "数值列"},
        "missing": {"policy": "drop", "reason": "主要结局缺失剔除（1/26<10%）"},
        "outliers": {"method": "physical", "lower": 0, "upper": 2000,
                     "action": "drop",
                     "reason": "assay 量程上限 2000，2500 为录入错误"}}}})
    spec = analysis_spec(td)
    viz = viz_spec(td)
    tpl = wt(td, "report.md",
             "meanA={{stats.infer.result.descriptive_statistics.Dose_A.mean}}\n"
             "meanB={{stats.infer.result.descriptive_statistics.Dose_B.mean}}\n"
             "rows {{rows.import}} -> {{rows.clean}}\n")
    cfg = wj(td, "pipeline.json", {
        "run_id": "bench-run", "seed": 42,
        "stages": {"import": {"csv": "raw.csv"},
                   "clean": {"rules": "rules.json"},
                   "stats": {"spec": "analysis.json"},
                   "visualize": {"viz": "viz.json"},
                   "report": {"template": "report.md"}}})
    return csvp, cfg


def t_pipeline(td):
    sub = os.path.join(td, "pipe")
    os.makedirs(sub)
    _, cfg = _dirty26_and_configs(sub)
    rc, env, se = run_cmd(["pipeline", "--config", cfg, "--out", "run.json"],
                          cwd=sub)
    ok = expect("pipeline_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    run = rj(os.path.join(sub, "run.json"))
    cps = run["checkpoints"]
    ok = ok and run["status"] == "ok" and len(cps) == 5 \
        and all(c["status"] == "ok" for c in cps) \
        and run["rows"]["import"] == 26 and run["rows"]["clean"] == 24 \
        and os.path.exists(os.path.join(sub, "final.md"))
    check("pipeline_five_checkpoints_ok", ok)
    # 变异：clean 规则路径指错 → clean failed + 后续 skipped
    sub2 = os.path.join(td, "pipe_bad")
    os.makedirs(sub2)
    _, cfg2 = _dirty26_and_configs(sub2)
    cfg_obj = rj(cfg2)
    cfg_obj["stages"]["clean"]["rules"] = "no_such_rules.json"
    wj(sub2, "pipeline.json", cfg_obj)
    rc, env, se = run_cmd(["pipeline", "--config", cfg2, "--out", "run.json"],
                          cwd=sub2)
    ok = expect("pipeline_mutation_stage_failed", rc, env, se, 1, "violation",
                codes=("PIPELINE_STAGE_FAILED",))
    run2 = rj(os.path.join(sub2, "run.json"))
    stat = {c["stage"]: c["status"] for c in run2["checkpoints"]}
    ok = ok and stat.get("clean") == "failed" \
        and stat.get("stats") == "skipped" \
        and stat.get("visualize") == "skipped" \
        and stat.get("report") == "skipped"
    check("pipeline_failed_downstream_skipped", ok)


def _make_run(td, name="pipe_run"):
    sub = os.path.join(td, name)
    os.makedirs(sub)
    _, cfg = _dirty26_and_configs(sub)
    run_cmd(["pipeline", "--config", cfg, "--out", "run.json"], cwd=sub)
    return sub, os.path.join(sub, "run.json")


def t_impact(td):
    sub, runp = _make_run(td, "pipe_impact")
    outp = os.path.join(sub, "impact.json")
    rc, env, se = run_cmd(["impact", "--run", runp, "--out", outp])
    ok = expect("impact_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    imp = rj(outp)
    wf = imp["waterfall"]
    ok = ok and wf[0]["rows"] == 26 and wf[0]["delta"] == 0 \
        and wf[1]["rows"] == 24 and wf[1]["delta"] == -2 \
        and imp["silent_data_loss_recheck"]["ok"] is True
    # GAP-3：statskit 实现下 run.rows.stats=None，stats 瀑布行数不可核
    check("impact_waterfall_handcheck", ok, json.dumps(wf))


def t_report(td):
    sub, runp = _make_run(td, "pipe_report")
    tpl = wt(td, "tpl.md",
             "t={{stats.infer.result.test.statistic}} "
             "p={{stats.infer.result.test.p_value}} "
             "g={{stats.infer.result.effect.value}} "
             "rows={{rows.import}}->{{rows.clean}}\n")
    outp = os.path.join(td, "final.md")
    rc, env, se = run_cmd(["report", "--run", runp, "--template", tpl,
                           "--out", outp])
    ok = expect("report_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    m = (env or {}).get("metrics", {})
    text = open(outp, encoding="utf-8").read()
    ok = ok and m.get("n_filled", 0) >= 5 \
        and (m.get("spot_check") or {}).get("ok") is True \
        and "<!-- source:" in text
    check("report_backfill_spotcheck", ok)
    # 变异 1：占位符路径不存在 → PLACEHOLDER_UNRESOLVED
    tpl2 = wt(td, "tpl2.md", "bad={{stats.infer.result.nope.x}}\n")
    rc, env, se = run_cmd(["report", "--run", runp, "--template", tpl2,
                           "--out", os.path.join(td, "f2.md")])
    expect("report_mutation_placeholder_unresolved", rc, env, se, 1,
           "violation", codes=("PLACEHOLDER_UNRESOLVED",))
    # 变异 2：预填错数字 → NUMBER_MISMATCH
    tpl3 = wt(td, "tpl3.md", "rows={{rows.import=999}}\n")
    rc, env, se = run_cmd(["report", "--run", runp, "--template", tpl3,
                           "--out", os.path.join(td, "f3.md")])
    expect("report_mutation_number_mismatch", rc, env, se, 1, "violation",
           codes=("NUMBER_MISMATCH",))


def t_dbcheck(td):
    sql = wt(td, "out.sql",
             "CREATE TABLE t (id INTEGER PRIMARY KEY, v REAL, batch TEXT);\n")
    fields = wj(td, "required.json", {"t": {"id": "INTEGER", "v": "REAL"}})
    rc, env, se = run_cmd(["dbcheck", "--sql", sql, "--fields", fields,
                           "--out", os.path.join(td, "db.json")])
    expect("dbcheck_positive", rc, env, se, 0, "pass",
           violations_empty=True)
    # 变异：缺列 → COLUMN_MISSING
    fields2 = wj(td, "required2.json",
                 {"t": {"id": "INTEGER", "v": "REAL", "missing_col": "TEXT"}})
    rc, env, se = run_cmd(["dbcheck", "--sql", sql, "--fields", fields2,
                           "--out", os.path.join(td, "db2.json")])
    expect("dbcheck_mutation_column_missing", rc, env, se, 1, "violation",
           codes=("COLUMN_MISSING",))


def t_audit(td):
    art = wt(td, "art.json", '{"ok": true}\n')
    # 回归（2026-12-08 修复 BUG-1/2 后）：声明 five_points 且哈希真实 → pass
    res = audit_result(td, art, five_points=True)
    rp = wj(td, "result_five.json", res)
    rc, env, se = run_cmd(["audit", "--result", rp])
    expect("audit_five_points_declared_pass", rc, env, se, 0, "pass",
           violations_empty=True)
    # 不声明 five_points → 走 mark_unchecked 诚实降级（exit 0，非崩溃）
    res2 = audit_result(td, art)
    rp2 = wj(td, "result_nofive.json", res2)
    rc, env, se = run_cmd(["audit", "--result", rp2])
    expect("audit_five_points_absent_unchecked", rc, env, se, 0, "pass",
           violations_empty=True)
    # 哈希造假 → ARTIFACT_HASH_MISMATCH + STATUS_DISHONEST 必拦
    res3 = audit_result(td, art, tamper=True)
    rp3 = wj(td, "result_tampered.json", res3)
    rc, env, se = run_cmd(["audit", "--result", rp3])
    expect("audit_tampered_hash_detected", rc, env, se, 1, "violation",
           codes=("ARTIFACT_HASH_MISMATCH", "STATUS_DISHONEST"))


def t_gain(td):
    sig = {"case_id": "bench", "inputs": [{"path": "raw.csv", "sha256": "aa"}]}
    run = {"permissions": "p", "model": "m", "budget": "b"}
    base = wj(td, "baseline.json",
              {"lineage": sig, "run": run, "metrics": {"acc": 0.8, "rows": 10}})
    skill = wj(td, "skill.json",
               {"lineage": sig, "run": run, "metrics": {"acc": 0.9, "rows": 10}})
    rc, env, se = run_cmd(["gain", "--baseline", base, "--skill", skill])
    ok = expect("gain_positive", rc, env, se, 0, "pass",
                violations_empty=True)
    deltas = ((env or {}).get("metrics", {}).get("gain") or {}) \
        .get("metric_deltas", {})
    ok = ok and abs(deltas.get("acc", 0) - 0.1) < 1e-9 \
        and deltas.get("rows") == 0.0
    check("gain_delta_handcheck", ok, "deltas=%r" % deltas)
    # 变异：跨输入 → GAIN_UNFAIR_COMPARISON
    skill2 = wj(td, "skill2.json", {
        "lineage": {"case_id": "bench",
                    "inputs": [{"path": "raw.csv", "sha256": "bb"}]},
        "run": run, "metrics": {"acc": 0.9, "rows": 10}})
    rc, env, se = run_cmd(["gain", "--baseline", base, "--skill", skill2])
    expect("gain_mutation_unfair_comparison", rc, env, se, 1, "violation",
           codes=("GAIN_UNFAIR_COMPARISON",))


def t_robustness(td):
    # 随机字节 + NUL → FILE_CORRUPT，退出 2 且无 traceback
    bad = os.path.join(td, "rand.csv")
    with open(bad, "wb") as fh:
        fh.write(os.urandom(512) + b"\x00" + os.urandom(64))
    rc, env, se = run_cmd(["profile", "--csv", bad,
                           "--out", os.path.join(td, "x.json")])
    expect("robustness_random_bytes_csv", rc, env, se, 2, "error")
    # 缺文件 → INPUT_NOT_FOUND
    rc, env, se = run_cmd(["infer", "--csv", os.path.join(td, "nope.csv"),
                           "--spec", analysis_spec(td),
                           "--out", os.path.join(td, "y.json")])
    expect("robustness_missing_file", rc, env, se, 2, "error",
           codes=("INPUT_NOT_FOUND",))
    # 坏 JSON → JSON_INVALID
    badj = wt(td, "bad.json", "{not json")
    csvp = clean24_csv(td)
    rc, env, se = run_cmd(["clean", "--csv", csvp, "--rules", badj,
                           "--out", os.path.join(td, "z.csv")])
    expect("robustness_bad_json", rc, env, se, 2, "error",
           codes=("JSON_INVALID",))
    # audit 缺文件（在 BUG-1/2 之前就被 read_json 拦截）→ INPUT_NOT_FOUND
    rc, env, se = run_cmd(["audit", "--result", os.path.join(td, "nope.json")])
    expect("robustness_audit_missing", rc, env, se, 2, "error",
           codes=("INPUT_NOT_FOUND",))


def main():
    if not os.path.exists(DK):
        print("datakit.py not found: %s" % DK)
        return 1
    with tempfile.TemporaryDirectory(prefix="datakit-bench-") as td:
        t_selftest(td)
        t_spec(td)
        t_profile(td)
        t_clean(td)
        t_dedupe(td)
        t_align(td)
        t_convert(td)
        t_recommend(td)
        t_infer(td)
        t_vizspec(td)
        t_render(td)
        t_readability(td)
        t_pipeline(td)
        t_impact(td)
        t_report(td)
        t_dbcheck(td)
        t_audit(td)
        t_gain(td)
        t_robustness(td)
    # 清 __pycache__（引擎子进程导入 lib 产生的缓存）
    for d in (os.path.join(HERE, "__pycache__"),
              os.path.join(HERE, "..", "scripts", "__pycache__"),
              os.path.join(HERE, "..", "scripts", "lib", "__pycache__")):
        shutil.rmtree(d, ignore_errors=True)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    total = len(RESULTS)
    print("PASS %d/%d" % (passed, total))
    if passed != total:
        for name, ok, detail in RESULTS:
            if not ok:
                print("  FAILED: %s :: %s" % (name, detail))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
