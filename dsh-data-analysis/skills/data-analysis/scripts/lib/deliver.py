# -*- coding: utf-8 -*-
"""deliver.py — 交付总闸命令：audit / gain / spec / selftest（data-analysis）。

子命令（litkit.py 派发，签名固定 (env, ns)）：
  audit     cmd_audit     五要点交付闸（剖析/清洗留痕/统计绑定/图表一致/流水线可复跑）+ 契约 + 哈希 + 状态诚实
  gain      cmd_gain      同输入同权限增益对照（不一致 -> GAIN_UNFAIR_COMPARISON 拒算）
  spec      cmd_spec      打印 plan/criteria/scale/corpus/result 模板 JSON
  selftest  cmd_selftest  内核已知值守护（stat 自检 + cleankit/statskit/vizkit/pipekit 冒烟）

铁律：
  * 产物坏却报 pass -> STATUS_DISHONEST 必拦；
    未实测声称外部验证 -> CLAIM_WITHOUT_MEASUREMENT 必拦。
  * 绝不裸异常：所有 JSON/文件读取经 envelope.read_json / FigkitError。

复用来源：dsh-lit-research deliver.py 的 audit/gain/公平性/诚实性框架（改写为数据分析语境）。
"""
import math
import os
import tempfile

try:  # 包内相对导入（正常路径）
    from .envelope import (FigkitError, add_violation, bind_artifact,
                           fail_command, mark_unchecked, read_json, sha256_file)
    from . import stat as statkit
except ImportError:  # 允许独立脚本方式调试
    from envelope import (FigkitError, add_violation, bind_artifact,
                          fail_command, mark_unchecked, read_json, sha256_file)
    import stat as statkit


def _arg(ns, *names):
    for n in names:
        v = getattr(ns, n, None)
        if v not in (None, ""):
            return v
    return None


def _pos(ns, idx):
    paths = getattr(ns, "paths", None) or []
    return paths[idx] if len(paths) > idx else None


# ---------------------------------------------------------------- 契约常量
RESULT_REQUIRED = ["status", "artifacts", "metrics", "run", "lineage", "limits"]
RUN_REQUIRED = ["skill_version", "tool_version", "model", "permissions", "budget"]

# 五要点（数据分析交付闸）：analysis-q1..q4 判据合并
FIVE_POINTS = [
    ("profile", "数据剖析：字段级类型/缺失率/分布/单位推断，数字与结果表一致"),
    ("clean_audit", "清洗留痕：每字段处置有规则+理由+行数变化记录，行数守恒"),
    ("stats_binding", "统计绑定：检验与设计匹配、效应量+CI 绑定到结论句、方法可复算"),
    ("chart_consistency", "图表一致：图上数字与数据一致、误差线定义、可读性达标"),
    ("pipeline_replay", "流水线可复跑：五段检查点齐、输入哈希+行数+动作留痕、可重跑"),
]


def _artifact_entries(arts):
    if isinstance(arts, dict):
        return [(k, v) for k, v in arts.items() if isinstance(v, dict)]
    if isinstance(arts, list):
        return [(str(i), v) for i, v in enumerate(arts) if isinstance(v, dict)]
    return []


# ---------------------------------------------------------------- audit
def cmd_audit(env, ns):
    """六要点交付闸 + 契约字段 + 产物 SHA-256 + 状态诚实。"""
    res_path = _arg(ns, "result") or _pos(ns, 0)
    if not res_path:
        fail_command("USAGE_ERROR", "audit 需要 --result result.json")
    res = read_json(res_path)
    if not isinstance(res, dict):
        fail_command("RESULT_INVALID", "%s 不是 JSON object" % res_path)
    base = os.path.dirname(os.path.abspath(res_path))
    case = None
    case_path = _arg(ns, "case")
    if case_path:
        case = read_json(case_path)
        if not isinstance(case, dict):
            fail_command("CASE_INVALID", "%s 不是 JSON object" % case_path)

    # ① 契约字段齐全（case.contract 可覆写）
    contract = (case or {}).get("contract", {})
    req_fields = contract.get("result_required", RESULT_REQUIRED)
    run_fields = contract.get("run_required", RUN_REQUIRED)
    for f in req_fields:
        if f not in res:
            add_violation(env, "CONTRACT_FIELD_MISSING", target=res_path,
                          expected="字段 %s 存在" % f, actual="missing", locator=f)
    for f in run_fields:
        if f not in (res.get("run") or {}):
            add_violation(env, "VERSION_FIELD_MISSING", target=res_path,
                          expected="run.%s 存在" % f, actual="missing",
                          locator="run." + f)

    # ② 五要点（metrics 里声明的要点必须带 evidence 指针）
    five = res.get("metrics", {}).get("five_points") or {}
    if not five:
        mark_unchecked(env, "five_points",
                       "result.metrics 未声明 five_points，五要点未检；"
                       "请按 profile/clean_audit/infer/chart_spec/run 产物逐点核对")
    else:
        for key, desc in FIVE_POINTS:
            pt = five.get(key)
            if pt is None:
                add_violation(env, "FIVE_POINT_MISSING", target=res_path,
                              expected="five_points.%s 存在" % key, actual="missing",
                              locator="metrics.five_points.%s" % key)
                continue
            ev = (pt or {}).get("evidence") if isinstance(pt, dict) else None
            if not ev:
                add_violation(env, "FIVE_POINT_NO_EVIDENCE", target=res_path,
                              expected="five_points.%s.evidence 非空" % key,
                              actual="empty",
                              locator="metrics.five_points.%s.evidence" % key)

    # ③ 产物真实存在且 SHA-256 匹配
    entries = _artifact_entries(res.get("artifacts"))
    if not entries:
        add_violation(env, "CONTRACT_FIELD_MISSING", target=res_path,
                      expected="artifacts 至少登记 1 个产物", actual="empty",
                      locator="artifacts")
    art_ok = True
    resolved = {}
    for name, a in entries:
        p = a.get("path")
        if not p:
            add_violation(env, "CONTRACT_FIELD_MISSING", target=res_path,
                          expected="artifacts.%s.path" % name, actual="missing",
                          locator="artifacts.%s.path" % name)
            art_ok = False
            continue
        p_abs = p if os.path.isabs(p) else os.path.join(base, p)
        resolved[name] = p_abs
        if not os.path.exists(p_abs):
            add_violation(env, "ARTIFACT_MISSING", target=p_abs,
                          expected="exists", actual="missing",
                          locator="artifacts.%s" % name)
            art_ok = False
            continue
        actual = sha256_file(p_abs)
        if a.get("sha256") is not None and a.get("sha256") != actual:
            add_violation(env, "ARTIFACT_HASH_MISMATCH", target=p_abs,
                          expected=a.get("sha256"), actual=actual,
                          locator="artifacts.%s.sha256" % name)
            art_ok = False
        env["sha256"][p_abs] = actual
        if p_abs not in env["artifacts"]:
            env["artifacts"].append(p_abs)

    # --bind artifact=path
    for pair in (getattr(ns, "bind", None) or []):
        if "=" not in pair:
            add_violation(env, "BIND_INVALID", target=pair,
                          expected="artifact=path", actual=pair)
            continue
        name, p = pair.split("=", 1)
        name, p = name.strip(), p.strip()
        p_abs = p if os.path.isabs(p) else os.path.join(base, p)
        if not os.path.exists(p_abs):
            add_violation(env, "ARTIFACT_MISSING", target=p_abs,
                          expected="exists", actual="missing",
                          locator="bind:%s" % name)
            art_ok = False
            continue
        actual = sha256_file(p_abs)
        claimed = None
        for en, ea in entries:
            if en == name:
                claimed = ea.get("sha256")
        if claimed is not None and claimed != actual:
            add_violation(env, "ARTIFACT_HASH_MISMATCH", target=p_abs,
                          expected=claimed, actual=actual,
                          locator="artifacts.%s.sha256" % name)
            art_ok = False
        env["sha256"][p_abs] = actual
        if p_abs not in env["artifacts"]:
            env["artifacts"].append(p_abs)

    # ④ 状态诚实：产物坏/违例却报 pass -> STATUS_DISHONEST
    status = str(res.get("status", "")).lower()
    if status in ("pass", "success", "ok"):
        if not art_ok:
            add_violation(env, "STATUS_DISHONEST", target=res_path,
                          expected="产物有问题时 status 不得为 pass", actual="pass",
                          locator="status")
        if res.get("limits") and isinstance(res["limits"], list) and not res["limits"]:
            pass  # 空 limits 与 pass 不矛盾

    # ⑤ 未实测声称外部验证 -> CLAIM_WITHOUT_MEASUREMENT
    def _scan_claims(obj, path):
        hits = []
        if isinstance(obj, dict):
            for k, v in obj.items():
                hits += _scan_claims(v, "%s.%s" % (path, k) if path else str(k))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                hits += _scan_claims(v, "%s[%d]" % (path, i))
        elif isinstance(obj, str):
            low = obj.lower()
            for pat in ("已在", "已验证于", "verified on", "tested with",
                        "confirmed in", "已在实际", "已在生产"):
                if pat in low and not any(neg in low for neg in
                                          ("未", "not", "尚未", "无法", "cannot")):
                    hits.append((path, pat))
        return hits
    for path, pat in _scan_claims(res, ""):
        m = res.get("metrics", {})
        measured = m.get("external_verified") or m.get("measured")
        if not measured:
            add_violation(env, "CLAIM_WITHOUT_MEASUREMENT", target=res_path,
                          expected="声称 %s 须附实测 metrics" % pat,
                          actual="metrics.external_verified 未填",
                          locator=path)

    # ⑥ 增益块诚实（如有 gain 声明，须带 measured_by 或标记未实测）
    gain = res.get("gain")
    if isinstance(gain, dict) and gain and not gain.get("baseline_not_provided"):
        if not gain.get("measured_by") and not gain.get("metrics"):
            mark_unchecked(env, "gain",
                           "gain 块无 measured_by 命令且无 metrics，增益未实测")

    env["metrics"]["five_points_declared"] = len(five) if isinstance(five, dict) else 0
    env["metrics"]["artifacts_checked"] = len(resolved)
    env["next_actions"].append(
        "若任一五要点缺 evidence：回到 profile/clean_audit/infer/chart/run 产物补齐记录，"
        "再重跑 audit；产物哈希造假时重新生成产物并回写 result.json。")


# ---------------------------------------------------------------- gain
def _fairness_sig(res):
    lineage = res.get("lineage") or {}
    run = res.get("run") or {}
    inputs = []
    for i in lineage.get("inputs", []) or []:
        if isinstance(i, dict):
            inputs.append((os.path.basename(str(i.get("path", ""))),
                           i.get("sha256")))
    return {
        "input_sha256": sorted(inputs),
        "case_id": lineage.get("case_id", res.get("case_id")),
        "permissions": run.get("permissions", res.get("permissions")),
        "model": run.get("model", res.get("model")),
        "budget": run.get("budget", res.get("budget")),
    }


def _flatten_numbers(obj, prefix=""):
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(_flatten_numbers(v, "%s.%s" % (prefix, k)
                                        if prefix else str(k)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.update(_flatten_numbers(v, "%s[%d]" % (prefix, i)))
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        out[prefix] = float(obj)
    return out


def cmd_gain(env, ns):
    """同输入同权限增益对照。"""
    b_path = _arg(ns, "baseline")
    s_path = _arg(ns, "skill")
    if not b_path or not s_path:
        fail_command("USAGE_ERROR", "gain 需要 --baseline B.json --skill S.json")
    base = read_json(b_path)
    skill = read_json(s_path)
    if not isinstance(base, dict) or not isinstance(skill, dict):
        fail_command("RESULT_INVALID", "baseline/skill 必须是 JSON object")

    sig_b, sig_s = _fairness_sig(base), _fairness_sig(skill)
    mismatches = []
    for key in ("input_sha256", "case_id", "permissions", "model", "budget"):
        if sig_b[key] != sig_s[key]:
            mismatches.append({"field": key, "baseline": sig_b[key],
                               "skill": sig_s[key]})
    if not sig_b["input_sha256"]:
        mismatches.append({"field": "input_sha256",
                           "baseline": None, "skill": sig_s["input_sha256"]})
    if mismatches:
        for m in mismatches:
            add_violation(env, "GAIN_UNFAIR_COMPARISON",
                          target=m["field"],
                          expected=m["baseline"], actual=m["skill"])
        env["next_actions"].append(
            "用同一 case_id、同一输入文件（SHA-256 集合一致）、同一 permissions/"
            "model/budget 重跑 baseline 与 skill 两侧")
        return

    fb = _flatten_numbers(base.get("metrics") or {})
    fs = _flatten_numbers(skill.get("metrics") or {})
    shared = sorted(set(fb) & set(fs))
    deltas = {k: round(fs[k] - fb[k], 6) for k in shared}
    env["metrics"]["gain"] = {
        "fair": {"same_inputs": True, "case_id": sig_b["case_id"],
                 "permissions": sig_b["permissions"], "model": sig_b["model"],
                 "budget": sig_b["budget"], "n_inputs": len(sig_b["input_sha256"])},
        "metric_deltas": deltas,
        "measured_by": "litkit gain --baseline %s --skill %s" % (b_path, s_path),
    }
    env["next_actions"].append("已按同输入同权限五元签名对账；delta 可复算。")


# ---------------------------------------------------------------- spec
_TEMPLATES = {
    "rules": {
        "note": "清洗规则外置配置：每字段四步 unit->type->missing->outliers，每步须给 reason",
        "fields": {
            "value": {
                "unit": {"from": "mg", "to": "g", "factor": 0.001, "reason": "统一为克"},
                "type": {"to": "float", "reason": "数值列"},
                "missing": {"policy": "median", "reason": "近似对称分布，中位数稳健"},
                "outliers": {"method": "iqr", "k": 1.5, "action": "cap",
                             "reason": "保留信息，盖帽到边界"}
            }
        }
    },
    "analysis": {
        "design": "independent_two | independent_multi | paired | one_sample",
        "groups": "<分组列名>", "value": "<数值列名>",
        "paired_id": "<配对标识列，paired 设计必填>", "mu0": 100,
        "alpha": 0.05, "correction": "bonferroni | bh | none",
        "ci": {"method": "t_exact | bootstrap | approximate", "seed": 42}
    },
    "viz": {
        "purpose": "distribution | comparison | correlation | trend | composition",
        "x": "<x 列名>", "y": "<y 列名>", "group": "<分组列名或 null>",
        "error": "sd | sem | ci95 | null",
        "title": "<图题>", "unit": "<y 单位>"
    },
    "pipeline": {
        "run_id": "run-001", "seed": 42,
        "stages": {
            "import": {"csv": "data/raw.csv"},
            "clean": {"rules": "config/rules.json"},
            "stats": {"spec": "config/analysis.json"},
            "visualize": {"viz": "config/viz.json"},
            "report": {"template": "config/report.md"}
        }
    },
    "result": {
        "status": "pass | blocked | failed",
        "artifacts": {
            "profile": {"path": "profile.json", "sha256": "<64 hex>"},
            "clean_audit": {"path": "clean_audit.json", "sha256": "<64 hex>"},
            "infer_result": {"path": "infer_result.json", "sha256": "<64 hex>"},
            "chart": {"path": "chart.svg", "sha256": "<64 hex>"},
            "run": {"path": "run.json", "sha256": "<64 hex>"}
        },
        "metrics": {
            "five_points": {
                "profile": {"evidence": "profile.json"},
                "clean_audit": {"evidence": "clean_audit.json"},
                "stats_binding": {"evidence": "infer_result.json"},
                "chart_consistency": {"evidence": "chart.svg + readability_report.json"},
                "pipeline_replay": {"evidence": "run.json"}
            },
            "external_verified": None
        },
        "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                "python_version": "3.x", "model": "<model id>",
                "permissions": "<perm set>", "budget": "<budget>"},
        "lineage": {"case_id": "<case id>",
                    "inputs": [{"path": "raw.csv", "sha256": "<64 hex>"}]},
        "gain": {"measured_by": "datakit gain --baseline B --skill S",
                 "baseline_not_provided": True},
        "limits": []
    },
}

def cmd_spec(env, ns):
    kind = _arg(ns, "name")
    if not kind:
        fail_command("USAGE_ERROR",
                     "spec 需要 --name rules|analysis|viz|pipeline|result")
    if kind not in _TEMPLATES:
        fail_command("TEMPLATE_UNKNOWN", "未知模板 %r" % kind,
                     {"available": sorted(_TEMPLATES)})
    env["metrics"]["template"] = _TEMPLATES[kind]
    out = _arg(ns, "out")
    if out:
        import json as _j
        try:
            with open(out, "w", encoding="utf-8") as fh:
                fh.write(_j.dumps(_TEMPLATES[kind], ensure_ascii=False, indent=2))
        except OSError as exc:
            fail_command("FILE_UNWRITABLE", "无法写出 %s: %s" % (out, exc))
        bind_artifact(env, out, must_exist=True)
    env["summary"] = "模板 %s" % kind


# ---------------------------------------------------------------- selftest
def cmd_selftest(env, ns):
    """内核已知值守护。"""
    checks = []

    def chk(name, cond):
        checks.append({"name": name, "pass": bool(cond)})
        if not cond:
            add_violation(env, "SELFTEST_FAILED", target=name,
                          expected="known value", actual=name)

    # ① stat 内核自检
    try:
        st = statkit.selftest()
        n = st.get("n_checks") or st.get("passed") or 0
        chk("stat 内核 selftest", bool(st) and n > 0)
        env["metrics"]["stat_selftest"] = st
    except FigkitError as exc:
        chk("stat selftest: %s" % exc.code, False)

    # ② cleankit：profile 冒烟（脏 CSV 类型+缺失率已知值）
    try:
        from . import cleankit as _c
        with tempfile.TemporaryDirectory() as td:
            csvp = os.path.join(td, "d.csv")
            open(csvp, "w", encoding="utf-8").write(
                "id,age\n"
                "P01,25\nP02,NA\nP03,30\nP04,\n")
            import argparse as _ap
            ns2 = _ap.Namespace(csv=csvp, dictionary=None,
                                out=os.path.join(td, "p.json"), paths=[])
            env2 = _mk_env()
            _c.cmd_profile(env2, ns2)
            pr = read_json(os.path.join(td, "p.json"))
            cols = pr.get("columns") or []
            age = next((c for c in cols if isinstance(c, dict)
                        and c.get("column") == "age"), {})
            missing = age.get("missing") or {}
            chk("cleankit profile 缺失计数冒烟",
                age.get("inferred_type") in ("integer", "numeric")
                and missing.get("total") == 2)
    except Exception as exc:
        chk("cleankit profile 冒烟: %s" % type(exc).__name__, False)

    # ③ statskit：Welch t 手算核对
    try:
        from . import statskit as _s
        with tempfile.TemporaryDirectory() as td:
            csvp = os.path.join(td, "d.csv")
            rows = ["group,value"]
            for v in (10, 11, 12, 13, 14, 12, 13, 11, 14, 12, 13, 11):
                rows.append("A,%d" % v)
            for v in (14, 15, 16, 17, 18, 15, 16, 17, 15, 16, 17, 18):
                rows.append("B,%d" % v)
            open(csvp, "w", encoding="utf-8").write("\n".join(rows) + "\n")
            specp = os.path.join(td, "a.json")
            import json as _j
            open(specp, "w", encoding="utf-8").write(_j.dumps({
                "design": "independent_two", "groups": "group", "value": "value",
                "alpha": 0.05, "correction": "none",
                "ci": {"method": "t_exact"}}))
            import argparse as _ap
            ns3 = _ap.Namespace(csv=csvp, spec=specp, analysis=None,
                                out=os.path.join(td, "r.json"), seed=42, paths=[])
            env3 = _mk_env()
            _s.cmd_infer(env3, ns3)
            res = read_json(os.path.join(td, "r.json"))
            # n=12 过正态筛查 → welch_t；A 均值=146/12≈12.1667，B=194/12≈16.1667
            desc = res.get("descriptive_statistics") or {}
            test = res.get("test") or {}
            chk("statskit Welch t 手算冒烟",
                abs(desc.get("A", {}).get("mean", 0) - 146.0 / 12) < 1e-9
                and abs(desc.get("B", {}).get("mean", 0) - 194.0 / 12) < 1e-9
                and test.get("name") == "welch_t"
                and abs(test.get("statistic") or 0) > 3.0)
    except Exception as exc:
        chk("statskit infer 冒烟: %s" % type(exc).__name__, False)

    # ④ vizkit：vizspec 抽取冒烟（组均值与统计口径一致）
    try:
        from . import vizkit as _v
        with tempfile.TemporaryDirectory() as td:
            csvp = os.path.join(td, "d.csv")
            open(csvp, "w", encoding="utf-8").write(
                "group,value\nA,10\nA,20\nB,30\nB,40\n")
            specp = os.path.join(td, "v.json")
            import json as _j
            open(specp, "w", encoding="utf-8").write(_j.dumps({
                "purpose": "comparison", "x": "group", "y": "value",
                "group": "group", "error": "sem", "title": "t", "unit": "u"}))
            import argparse as _ap
            ns4 = _ap.Namespace(csv=csvp, spec=specp,
                                out=os.path.join(td, "cs.json"), paths=[])
            env4 = _mk_env()
            _v.cmd_vizspec(env4, ns4)
            cs = read_json(os.path.join(td, "cs.json"))
            data = cs.get("data") or []
            means = {d.get("category") or d.get("group"): d.get("mean")
                     for d in data if isinstance(d, dict)}
            chk("vizkit vizspec 均值冒烟",
                means.get("A") == 15.0 and means.get("B") == 35.0)
    except Exception as exc:
        chk("vizkit vizspec 冒烟: %s" % type(exc).__name__, False)

    # ⑤ pipekit：dbcheck 冒烟（缺列必拦）
    try:
        from . import pipekit as _p
        with tempfile.TemporaryDirectory() as td:
            sqlp = os.path.join(td, "o.sql")
            open(sqlp, "w", encoding="utf-8").write(
                "CREATE TABLE t (id INTEGER PRIMARY KEY, v REAL);\n")
            fjp = os.path.join(td, "f.json")
            import json as _j
            open(fjp, "w", encoding="utf-8").write(_j.dumps({
                "t": {"id": "INTEGER", "v": "REAL", "batch": "TEXT"}}))
            import argparse as _ap
            ns5 = _ap.Namespace(sql=sqlp, fields=fjp,
                                out=os.path.join(td, "d.json"), paths=[])
            env5 = _mk_env()
            _p.cmd_dbcheck(env5, ns5)
            chk("pipekit dbcheck 缺列冒烟",
                any(v["code"] == "COLUMN_MISSING" for v in env5["violations"]))
    except Exception as exc:
        chk("pipekit dbcheck 冒烟: %s" % type(exc).__name__, False)

    passed = sum(1 for c in checks if c["pass"])
    total = len(checks)
    env["metrics"]["selftest"] = {
        "sections": {"selftest": {"n": total,
                                  "failed": [c["name"] for c in checks if not c["pass"]]}},
        "total": {"pass": passed, "fail": total - passed}}
    env["summary"] = "selftest %d/%d passed" % (passed, total)


def _mk_env():
    from .envelope import new_envelope
    return new_envelope("selftest-smoke")
