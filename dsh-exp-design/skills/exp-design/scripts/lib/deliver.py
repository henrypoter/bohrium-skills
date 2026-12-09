# -*- coding: utf-8 -*-
"""deliver.py — 交付总闸命令：audit / gain / spec / selftest（exp-design）。

子命令（litkit.py 派发，签名固定 (env, ns)）：
  audit     cmd_audit     五要点交付闸（方案完整/审查落地/参数可行/优化可复跑/解读可溯源）+ 契约 + 哈希 + 状态诚实
  gain      cmd_gain      同输入同权限增益对照（不一致 -> GAIN_UNFAIR_COMPARISON 拒算）
  spec      cmd_spec      打印 plan/criteria/scale/corpus/result 模板 JSON
  selftest  cmd_selftest  内核已知值守护（stat 自检 + designkit/reviewkit/optkit/interpkit 冒烟）

铁律：
  * 产物坏却报 pass -> STATUS_DISHONEST 必拦；
    未实测声称外部验证 -> CLAIM_WITHOUT_MEASUREMENT 必拦。
  * 绝不裸异常：所有 JSON/文件读取经 envelope.read_json / FigkitError。

复用来源：dsh-data-analysis deliver.py 的 audit/gain/公平性/诚实性框架（改写为实验设计语境）。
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
    ("design_complete", "方案完整：假设可证伪/变量操作定义/对照/参数范围/风险预案齐全"),
    ("review_grounded", "审查落地：检查项七类可判定、依据定位、有条件可行列条件"),
    ("params_feasible", "参数可行：关键参数落在手册/文献给定可行域、单位一致、互斥不冲突"),
    ("optimize_replayable", "优化可复跑：推荐在可行域、权衡带口径、按问题记录可重放"),
    ("interp_traceable", "解读可溯源：趋势/异常/原因候选回链到数据文件与字段"),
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
                       "请按 protocol/review/params/optimize/interp 产物逐点核对")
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
        "若任一五要点缺 evidence：回到 protocol/review/params/optimize/interp 产物补齐记录，"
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
    "protocol": {
        "title": "<方案标题>", "objective": "<研究目标>",
        "hypothesis": [{"statement": "<可检验假设>", "falsifiable": "<可证伪条件>"}],
        "variables": [{"name": "<变量>", "kind": "independent|dependent|confounder",
                       "unit": "<单位>", "range": "<取值范围>", "measure": "<测量方式>"}],
        "steps": [{"id": "s1", "action": "<操作>", "duration_min": 30,
                   "parallel_group": 1, "cost": 100, "equipment": ["<设备>"],
                   "materials": ["<材料>"]}],
        "controls": [{"type": "blank|positive|negative|dose_gradient",
                      "excludes_confounder": "<排除的混杂>", "covers": ["<变量>"]}],
        "params": [{"name": "<参数>", "value": 200, "unit": "℃",
                    "source": "设备手册 §3.2", "enabled": True}],
        "risks": [{"failure_mode": "污染", "criterion": "<判据>",
                   "stop_loss": "<止损点>", "fallback": "<替代路径>"}],
        "checklist": {"equipment": [{"item": "<检查项>", "result": "pass",
                                     "basis": "SOP-001 §2", "locator": "steps[0]"}]},
        "verdict": "feasible | conditional | infeasible",
        "conditions": []
    },
    "inventory": {
        "equipment": [{"model": "<型号>", "precision": "<精度>",
                       "accessories": ["<附件>"], "consumables": ["<耗材>"],
                       "status": "owned|shared|outsource"}]
    },
    "problem": {
        "objective": "maximize | minimize",
        "response": {"name": "yield", "unit": "%", "tolerance": 0.5},
        "params": {"temperature": {"min": 150, "max": 250, "step": 25,
                                    "mutex_with": ["time"]},
                   "time": {"min": 30, "max": 120, "step": 30}},
        "cost_model": {"per_hour": 50},
        "history": [{"params": {"temperature": 150, "time": 30},
                     "response": 45.0, "cost": 25}]
    },
    "interp": {
        "trend": {"direction": "increasing|decreasing|flat",
                  "inflection_points": [], "plateau": [], "deviation": 0.0,
                  "basis": {"interval": "<区间>", "control": "<对照>",
                            "fit_method": "linear"}},
        "anomalies": [{"dimension": "sample", "locator": "row 7",
                       "magnitude": 3.2, "threshold": 2.0,
                       "deviation_from": "median"}],
        "cause_candidates": [{"id": "C1", "hypothesis": "<假设>",
                              "supporting_evidence": ["<证据>"],
                              "excluding_evidence": ["<排除证据>"],
                              "strength": "high|medium|low",
                              "correlation_caveat": "<相关非因果提醒>"}],
        "recheck_steps": [{"action": "<核查动作>", "target_file": "data.csv",
                           "target_field": "value"}],
        "next_experiments": [{"change": "<改动>", "rationale": "<理由>",
                              "based_on_candidate": "C1"}]
    },
    "result": {
        "status": "pass | blocked | failed",
        "artifacts": {
            "protocol": {"path": "protocol.json", "sha256": "<64 hex>"},
            "review": {"path": "review.json", "sha256": "<64 hex>"},
            "optimize": {"path": "optimize_result.json", "sha256": "<64 hex>"},
            "interp": {"path": "interp.json", "sha256": "<64 hex>"}
        },
        "metrics": {
            "five_points": {
                "design_complete": {"evidence": "check_report.json"},
                "review_grounded": {"evidence": "review.json"},
                "params_feasible": {"evidence": "params_report.json"},
                "optimize_replayable": {"evidence": "replay.json"},
                "interp_traceable": {"evidence": "trace.json"}
            },
            "external_verified": None
        },
        "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                "python_version": "3.x", "model": "<model id>",
                "permissions": "<perm set>", "budget": "<budget>"},
        "lineage": {"case_id": "<case id>",
                    "inputs": [{"path": "protocol.json", "sha256": "<64 hex>"}]},
        "gain": {"measured_by": "expkit gain --baseline B --skill S",
                 "baseline_not_provided": True},
        "limits": []
    },
}

def cmd_spec(env, ns):
    kind = _arg(ns, "name")
    if not kind:
        fail_command("USAGE_ERROR",
                     "spec 需要 --name protocol|inventory|problem|interp|result")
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

    # ② designkit：check 冒烟（可证伪假设必拦）
    try:
        from . import designkit as _d
        with tempfile.TemporaryDirectory() as td:
            pp = os.path.join(td, "proto.json")
            import json as _j
            open(pp, "w", encoding="utf-8").write(_j.dumps({
                "title": "t", "objective": "o",
                "hypothesis": [{"statement": "X improves Y", "falsifiable": ""}],
                "variables": [{"name": "v", "kind": "independent",
                               "unit": "u", "measure": "m"}],
                "steps": [], "controls": [], "params": [], "risks": []}))
            import argparse as _ap
            ns2 = _ap.Namespace(protocol=pp, spec=None,
                                out=os.path.join(td, "r.json"), paths=[])
            env2 = _mk_env()
            _d.cmd_check(env2, ns2)
            chk("designkit check 可证伪必拦冒烟",
                any(v["code"] == "HYPOTHESIS_NOT_FALSIFIABLE"
                    for v in env2["violations"]))
    except Exception as exc:
        chk("designkit check 冒烟: %s" % type(exc).__name__, False)

    # ③ optkit：fit 手算核对（精确线性 R²=1.0）
    try:
        from . import optkit as _o
        with tempfile.TemporaryDirectory() as td:
            dp = os.path.join(td, "d.json")
            import json as _j
            # y = 1 + 2*x1 + 3*x2 的 4 个精确点
            open(dp, "w", encoding="utf-8").write(_j.dumps({
                "points": [{"x": {"x1": 0, "x2": 0}, "y": 1.0},
                           {"x": {"x1": 1, "x2": 0}, "y": 3.0},
                           {"x": {"x1": 0, "x2": 1}, "y": 4.0},
                           {"x": {"x1": 1, "x2": 1}, "y": 6.0}],
                "response_unit": "u"}))
            import argparse as _ap
            ns3 = _ap.Namespace(data=dp, validate=None,
                                out=os.path.join(td, "m.json"), paths=[])
            env3 = _mk_env()
            _o.cmd_fit(env3, ns3)
            m = read_json(os.path.join(td, "m.json"))
            model = m.get("model") or {}
            coefs = model.get("coefficients") or model.get("coef") or {}
            r2 = m.get("r_squared")
            chk("optkit fit 精确线性冒烟",
                r2 is not None and abs(r2 - 1.0) < 1e-9)
    except Exception as exc:
        chk("optkit fit 冒烟: %s" % type(exc).__name__, False)

    # ④ reviewkit：verify 证据回链冒烟
    try:
        from . import reviewkit as _r
        with tempfile.TemporaryDirectory() as td:
            srcf = os.path.join(td, "SOP.txt")
            open(srcf, "w", encoding="utf-8").write(
                "Section 1: general rules\nSection 2: temperature limit 250 C\n")
            resp = os.path.join(td, "res.json")
            import json as _j
            open(resp, "w", encoding="utf-8").write(_j.dumps({
                "evidence": [{"claim": "temp limit",
                              "source_file": "SOP.txt", "locator": "L2"}]}))
            import argparse as _ap
            ns4 = _ap.Namespace(result=resp, source_root=td,
                                out=os.path.join(td, "v.json"), paths=[])
            env4 = _mk_env()
            _r.cmd_verify(env4, ns4)
            chk("reviewkit verify 回链冒烟",
                env4["status"] != "error" and not any(
                    v["code"] == "EVIDENCE_FILE_MISSING"
                    for v in env4["violations"]))
    except Exception as exc:
        chk("reviewkit verify 冒烟: %s" % type(exc).__name__, False)

    # ⑤ interpkit：原因候选排序必拦冒烟
    try:
        from . import interpkit as _i
        with tempfile.TemporaryDirectory() as td:
            rp = os.path.join(td, "r.json")
            import json as _j
            open(rp, "w", encoding="utf-8").write(_j.dumps({
                "trend": {"direction": "increasing", "deviation": 0.1,
                          "basis": {"interval": "all", "control": "c",
                                    "fit_method": "linear"}},
                "anomalies": [],
                "cause_candidates": [
                    {"id": "C1", "hypothesis": "h1", "strength": "low",
                     "supporting_evidence": ["e"], "excluding_evidence": ["x"],
                     "correlation_caveat": "c"},
                    {"id": "C2", "hypothesis": "h2", "strength": "high",
                     "supporting_evidence": ["e"], "excluding_evidence": ["x"],
                     "correlation_caveat": "c"}],
                "recheck_steps": [{"action": "a", "target_file": "f",
                                   "target_field": "v"}],
                "next_experiments": []}))
            import argparse as _ap
            ns5 = _ap.Namespace(result=rp, data=None,
                                out=os.path.join(td, "i.json"), paths=[])
            env5 = _mk_env()
            _i.cmd_interp(env5, ns5)
            chk("interpkit 候选排序必拦冒烟",
                any(v["code"] == "CANDIDATE_ORDER_WRONG"
                    for v in env5["violations"]))
    except Exception as exc:
        chk("interpkit interp 冒烟: %s" % type(exc).__name__, False)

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
