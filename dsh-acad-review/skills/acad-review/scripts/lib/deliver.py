# -*- coding: utf-8 -*-
"""deliver.py — 交付总闸命令：coverage / gate / audit / gain / spec / selftest（acad-review）。

子命令（litkit.py 派发，签名固定 (env, ns)）：
  audit     cmd_audit     五要点交付闸（引用核验/定位可回查/方法学匹配/逻辑一致/规范齐全）+ 契约 + 哈希 + 状态诚实
  gain      cmd_gain      同输入同权限增益对照（不一致 -> GAIN_UNFAIR_COMPARISON 拒算）
  spec      cmd_spec      打印 plan/criteria/scale/corpus/result 模板 JSON
  selftest  cmd_selftest  内核已知值守护（stat 自检 + factkit/methodkit/logickit 冒烟）

铁律：
  * 产物坏却报 pass -> STATUS_DISHONEST 必拦；
    未实测声称外部验证 -> CLAIM_WITHOUT_MEASUREMENT 必拦。
  * 绝不裸异常：所有 JSON/文件读取经 envelope.read_json / FigkitError。

复用来源：dsh-exp-design deliver.py 的 audit/gain/公平性/诚实性框架（改写为学术审查语境）。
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
    ("citation_verified", "引用核验：每条引用主张四态判定、语义一致、无结论超出引文"),
    ("locator_checkable", "定位可回查：每条结论落到页/段/句/图表条目，定位真实存在"),
    ("methodology_matched", "方法学匹配：设计与问题匹配、检验与数据结构匹配、统计一致"),
    ("logic_sound", "逻辑一致：推理链无跳跃/循环/以偏概全、相关不当因果、严重度匹配"),
    ("compliance_complete", "规范齐全：署名/重复发表/数据可用性/伦理/利益冲突覆盖"),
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
                       "请按 verify/locate/preflight/logic/compliance 产物逐点核对")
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
        "若任一五要点缺 evidence：回到 verify/locate/preflight/logic/compliance 产物补齐记录，"
        "再重跑 audit；产物哈希造假时重新生成产物并回写 result.json。")


# ---------------------------------------------------------------- coverage
REVIEW_CATEGORIES = ["citation", "locator", "methodology", "statistics",
                     "logic", "compliance"]


def cmd_coverage(env, ns):
    """覆盖核对：六类问题（引用/定位/方法学/统计/逻辑/规范）全覆盖。"""
    res_path = _arg(ns, "result") or _pos(ns, 0)
    if not res_path:
        fail_command("USAGE_ERROR", "coverage 需要 --result result.json")
    res = read_json(res_path)
    if not isinstance(res, dict):
        fail_command("RESULT_INVALID", "%s 不是 JSON object" % res_path)
    cats = res.get("metrics", {}).get("categories") or {}
    if not cats and isinstance(res.get("categories"), dict):
        cats = res["categories"]
    if not cats:
        mark_unchecked(env, "categories",
                       "result 未声明 categories 覆盖，六类未检；"
                       "请按六类问题逐类核对")
        env["metrics"]["coverage_declared"] = 0
        return
    covered = []
    for cat in REVIEW_CATEGORIES:
        entry = cats.get(cat)
        ok = bool(entry) and (
            entry is True or (isinstance(entry, dict)
                              and (entry.get("checked") or entry.get("evidence"))))
        if ok:
            covered.append(cat)
        else:
            add_violation(env, "COVERAGE_GAP", target=res_path,
                          expected="categories.%s 覆盖" % cat, actual="missing",
                          locator="categories.%s" % cat)
    env["metrics"]["covered"] = covered
    env["metrics"]["coverage_declared"] = len(covered)
    env["metrics"]["coverage_rate"] = round(len(covered) / len(REVIEW_CATEGORIES), 4)
    env["next_actions"].append("六类问题（引用/定位/方法学/统计/逻辑/规范）逐类补齐后再重跑 coverage。")


# ---------------------------------------------------------------- gate
def cmd_gate(env, ns):
    """交付闸门：字段契约 + 证据完整 + 可复核标记。"""
    res_path = _arg(ns, "result") or _pos(ns, 0)
    if not res_path:
        fail_command("USAGE_ERROR", "gate 需要 --result result.json")
    res = read_json(res_path)
    if not isinstance(res, dict):
        fail_command("RESULT_INVALID", "%s 不是 JSON object" % res_path)
    # ① 契约字段
    for f in ("status", "artifacts", "metrics", "run", "lineage"):
        if f not in res:
            add_violation(env, "GATE_FIELD_MISSING", target=res_path,
                          expected="字段 %s 存在" % f, actual="missing", locator=f)
    # ② 证据完整：findings 每条须有 locator
    findings = res.get("findings") or res.get("metrics", {}).get("findings") or []
    n_unlocated = 0
    for i, f in enumerate(findings):
        if isinstance(f, dict) and not f.get("locator"):
            n_unlocated += 1
    if findings and n_unlocated:
        add_violation(env, "GATE_EVIDENCE_INCOMPLETE", target=res_path,
                      expected="每条 finding 带 locator",
                      actual="%d/%d 缺 locator" % (n_unlocated, len(findings)),
                      locator="findings")
    # ③ 可复核标记：run 段须有可复跑声明
    run = res.get("run") or {}
    if not (run.get("reproducible") or run.get("tool_version")):
        mark_unchecked(env, "run.reproducible",
                       "run 段未声明可复跑标记或 tool_version，可复核性未确认")
    env["metrics"]["gate_findings"] = len(findings)
    env["metrics"]["gate_unlocated"] = n_unlocated
    env["next_actions"].append("缺 locator 的 finding 回原文补定位；run 段补 tool_version 后再重跑 gate。")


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
        "measured_by": "revkit gain --baseline %s --skill %s" % (b_path, s_path),
    }
    env["next_actions"].append("已按同输入同权限五元签名对账；delta 可复算。")


# ---------------------------------------------------------------- spec
_TEMPLATES = {
    "claims": [
        {"id": "C1", "claim_text": "<主张文本>", "cited_source": "S1",
         "cited_quote": "<逐字引文>",
         "type": "author|cited|hypothetical", "qualifier": "<限定条件>",
         "evidence_type": "own_experiment|cited_literature|none",
         "evidence_strength": "strong|moderate|weak"}
    ],
    "registry": {
        "S1": {"tier": "A|B|C|preprint", "status": "published|preprint|retracted|corrected",
               "version": "v1", "doi": "10.1000/demo.001",
               "work": "work-001", "text_path": "sources/S1.txt"}
    },
    "manifest": {
        "design": "RCT|cohort|case_control|cross_sectional",
        "research_question_type": "causal|associational|descriptive",
        "variables": [{"name": "<变量>", "role": "exposure|outcome|covariate|grouping",
                       "definition": "<定义>", "measure": "<测量方式>",
                       "unit": "<单位>", "missing_policy": "<缺失处理>"}],
        "stats_methods": [{"test": "welch_t|paired_t|anova|...",
                           "data_structure": "independent|paired|repeated",
                           "assumptions": "<假设声明>"}],
        "primary_endpoint": "<主要终点>", "hypothesis_pre_registered": True
    },
    "review": [
        {"id": "R1", "issue": "<审查意见>", "severity": "major|minor",
         "affects_main_conclusion": False, "fixable": True,
         "affects_reproducibility": False,
         "severity_basis": "<分级依据：影响主结论/可修正/可复现性>",
         "locator": "MS:P2-L5"}
    ],
    "result": {
        "status": "pass | blocked | failed",
        "artifacts": {
            "verify": {"path": "verify_report.json", "sha256": "<64 hex>"},
            "preflight": {"path": "preflight_report.json", "sha256": "<64 hex>"},
            "claims": {"path": "claims_report.json", "sha256": "<64 hex>"}
        },
        "metrics": {
            "five_points": {
                "citation_verified": {"evidence": "verify_report.json"},
                "locator_checkable": {"evidence": "locate_report.json"},
                "methodology_matched": {"evidence": "preflight_report.json"},
                "logic_sound": {"evidence": "logic_report.json"},
                "compliance_complete": {"evidence": "compliance_report.json"}
            },
            "external_verified": None
        },
        "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                "python_version": "3.x", "model": "<model id>",
                "permissions": "<perm set>", "budget": "<budget>"},
        "lineage": {"case_id": "<case id>",
                    "inputs": [{"path": "ms.txt", "sha256": "<64 hex>"}]},
        "gain": {"measured_by": "revkit gain --baseline B --skill S",
                 "baseline_not_provided": True},
        "limits": []
    },
}

def cmd_spec(env, ns):
    kind = _arg(ns, "name")
    if not kind:
        fail_command("USAGE_ERROR",
                     "spec 需要 --name claims|registry|manifest|review|result")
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

    # ② factkit：verify OVERCLAIM 必拦冒烟（因果词表）
    try:
        from . import factkit as _f
        with tempfile.TemporaryDirectory() as td:
            srcd = os.path.join(td, "src")
            os.makedirs(srcd)
            open(os.path.join(srcd, "S1.txt"), "w", encoding="utf-8").write(
                "Line one.\nDrug P is associated with liver enzyme elevation.\n")
            mp = os.path.join(td, "ms.txt")
            open(mp, "w", encoding="utf-8").write("P causes liver injury.\n")
            cp = os.path.join(td, "c.json")
            import json as _j
            open(cp, "w", encoding="utf-8").write(_j.dumps([
                {"id": "C1", "claim_text": "Drug P causes liver enzyme elevation",
                 "cited_source": "S1",
                 "cited_quote": "Drug P is associated with liver enzyme elevation."}]))
            import argparse as _ap
            ns2 = _ap.Namespace(claims=cp, manuscript=mp, sources=srcd,
                                registry=None, out=os.path.join(td, "r.json"), paths=[])
            env2 = _mk_env()
            _f.cmd_verify(env2, ns2)
            codes = {v["code"] for v in env2["violations"]}
            chk("factkit verify 因果越界必拦冒烟",
                "OVERCLAIM" in codes and "GHOST_QUOTE" not in codes)
    except Exception as exc:
        chk("factkit verify 冒烟: %s" % type(exc).__name__, False)

    # ③ methodkit：statcheck 数字矛盾必拦冒烟
    try:
        from . import methodkit as _m
        with tempfile.TemporaryDirectory() as td:
            mp = os.path.join(td, "ms.txt")
            open(mp, "w", encoding="utf-8").write(
                "Abstract\nWe enrolled n=30 patients. Score mean=12.5 (SD 2.1).\n"
                "Table 1 shows results.\n")
            tp = os.path.join(td, "t.json")
            import json as _j
            open(tp, "w", encoding="utf-8").write(_j.dumps({
                "T1": {"caption": "Table 1 score mean",
                       "rows": [["group", "score"], ["A", "13.8"]]}}))
            import argparse as _ap
            ns3 = _ap.Namespace(manuscript=mp, tables=tp, alpha=0.05,
                                manifest=None, spec=None,
                                variables=False, methods=False, report=False,
                                out=os.path.join(td, "r.json"), paths=[])
            env3 = _mk_env()
            _m.cmd_statcheck(env3, ns3)
            chk("methodkit statcheck 数字矛盾必拦冒烟",
                any(v["code"] == "STAT_INCONSISTENT"
                    for v in env3["violations"]))
    except Exception as exc:
        chk("methodkit statcheck 冒烟: %s" % type(exc).__name__, False)

    # ④ logickit：sevcheck 分级匹配必拦冒烟
    try:
        from . import logickit as _l
        with tempfile.TemporaryDirectory() as td:
            rp = os.path.join(td, "r.json")
            import json as _j
            open(rp, "w", encoding="utf-8").write(_j.dumps([
                {"id": "R1", "issue": "main conclusion unsupported",
                 "severity": "minor", "affects_main_conclusion": True,
                 "fixable": True, "affects_reproducibility": False,
                 "severity_basis": "affects main conclusion"}]))
            import argparse as _ap
            ns4 = _ap.Namespace(review=rp, manuscript=None, claims=None,
                                require=None, evidence=False, consistency=False,
                                out=os.path.join(td, "s.json"), paths=[])
            env4 = _mk_env()
            _l.cmd_sevcheck(env4, ns4)
            chk("logickit sevcheck 分级匹配必拦冒烟",
                any(v["code"] == "SEVERITY_MISMATCH"
                    for v in env4["violations"]))
    except Exception as exc:
        chk("logickit sevcheck 冒烟: %s" % type(exc).__name__, False)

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
