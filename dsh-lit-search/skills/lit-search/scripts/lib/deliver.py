# -*- coding: utf-8 -*-
"""deliver.py — 交付总闸命令：audit / gain / spec / selftest（lit-search）。

子命令（litkit.py 派发，签名固定 (env, ns)）：
  audit     cmd_audit     五要点交付闸（筛选有依据/覆盖可复跑/多库可追溯/质量分级有阈值/馆藏哈希一致）+ 契约 + 哈希 + 状态诚实
  gain      cmd_gain      同输入同权限增益对照（不一致 -> GAIN_UNFAIR_COMPARISON 拒算）
  spec      cmd_spec      打印 plan/criteria/scale/corpus/result 模板 JSON
  selftest  cmd_selftest  内核已知值守护（stat 自检 + searchkit/trackkit/shelfkit 冒烟）

铁律：
  * 产物坏却报 pass -> STATUS_DISHONEST 必拦；
    未实测声称外部验证 -> CLAIM_WITHOUT_MEASUREMENT 必拦。
  * 绝不裸异常：所有 JSON/文件读取经 envelope.read_json / FigkitError。

复用来源：dsh-paper-reader deliver.py 的 audit/gain/公平性/诚实性框架（改写为文献检索语境）。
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
    ("screening_evidenced", "筛选判定有依据：每条候选三态判定带纳排条款与摘要证据"),
    ("coverage_replayable", "覆盖可复跑：参考集冻结哈希、命中逐条判定、漏检分类到原因"),
    ("multisource_traceable", "多库可追溯：每条记录带来源库/请求参数/字段来源，去重有依据"),
    ("quality_graded", "质量分级有阈值：维度条目化带证据定位、偏倚四态、分级与汇总一致"),
    ("library_consistent", "馆藏哈希一致：入库文件哈希可核、版本链完整、删除动作受保护"),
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
                       "请按 screen/coverage/provenance/quality/archive 产物逐点核对")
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
        "若任一五要点缺 evidence：回到 screen/coverage/provenance/quality/archive 产物补齐记录，"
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
        "measured_by": "seekit gain --baseline %s --skill %s" % (b_path, s_path),
    }
    env["next_actions"].append("已按同输入同权限五元签名对账；delta 可复算。")


# ---------------------------------------------------------------- spec
_TEMPLATES = {
    "candidates": [
        {"id": "c1", "title": "<标题>", "abstract": "<摘要>",
         "verdict": "include|pending|exclude",
         "reasons": [{"criterion": "I1", "quote": "<摘要逐字片段>"}]}
    ],
    "reference": {
        "frozen_sha256": "<64 hex>",
        "items": [{"id": "r1", "doi": "10.1000/x", "title": "<标题>",
                   "authors": ["Zhang"], "year": 2024,
                   "reason": "<纳入理由>", "miss_class": "synonym_gap|field_narrow|time_window|source_absent|id_anomaly"}]
    },
    "records": [
        {"id": "rec1", "doi": "10.1000/x", "title": "<标题>",
         "authors": ["Zhang"], "year": 2024,
         "source_db": "openalex",
         "query_params": {"db": "openalex", "query": "<查询式>",
                          "timestamp": "2026-12-09T00:00:00+08:00"},
         "raw_snippet": "<原始响应片段>",
         "fields": {"title": {"value": "<标题>", "from_field": "display_name"}}}
    ],
    "assessment": {
        "paper_id": "p1",
        "grading_rule": "any_high_risk|worst_dimension",
        "dimensions": [{"name": "design|sample|measurement|statistics|reporting",
                        "judgment": "low|moderate|high_risk",
                        "evidence": {"locator": "L0012", "quote": "<原文逐字>"}}],
        "bias": [{"domain": "selection",
                  "state": "present|possible|no_indication|insufficient",
                  "basis": "<依据>"}],
        "grade": "low|moderate|high_risk", "grade_basis": "<汇总依据>"
    },
    "manifest": {
        "entries": [{"path": "papers/zhang2024.pdf", "sha256": "<64 hex>",
                     "version_of": "zhang2024", "supersedes": "papers/zhang2023.pdf"}],
        "naming_pattern": "^[a-z]+\\d{4}.*\\.(pdf|txt)$"
    },
    "result": {
        "status": "pass | blocked | failed",
        "artifacts": {
            "screen": {"path": "screen_report.json", "sha256": "<64 hex>"},
            "coverage": {"path": "coverage_report.json", "sha256": "<64 hex>"},
            "archive": {"path": "archive_report.json", "sha256": "<64 hex>"}
        },
        "metrics": {
            "five_points": {
                "screening_evidenced": {"evidence": "screen_report.json"},
                "coverage_replayable": {"evidence": "coverage_report.json"},
                "multisource_traceable": {"evidence": "provenance_report.json"},
                "quality_graded": {"evidence": "quality_report.json"},
                "library_consistent": {"evidence": "archive_report.json"}
            },
            "external_verified": None
        },
        "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                "python_version": "3.x", "model": "<model id>",
                "permissions": "<perm set>", "budget": "<budget>"},
        "lineage": {"case_id": "<case id>",
                    "inputs": [{"path": "candidates.json", "sha256": "<64 hex>"}]},
        "gain": {"measured_by": "seekit gain --baseline B --skill S",
                 "baseline_not_provided": True},
        "limits": []
    },
}

def cmd_spec(env, ns):
    kind = _arg(ns, "name")
    if not kind:
        fail_command("USAGE_ERROR",
                     "spec 需要 --name candidates|reference|records|assessment|manifest|result")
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

    # ② searchkit：screen 证据伪造必拦冒烟
    try:
        from . import searchkit as _s
        with tempfile.TemporaryDirectory() as td:
            cp = os.path.join(td, "c.json")
            import json as _j
            open(cp, "w", encoding="utf-8").write(_j.dumps([
                {"id": "c1", "title": "T", "abstract": "real abstract text",
                 "verdict": "include",
                 "reasons": [{"criterion": "I1", "quote": "fabricated quote"}]}]))
            kp = os.path.join(td, "k.json")
            open(kp, "w", encoding="utf-8").write(_j.dumps(
                {"inclusion": [{"id": "I1", "text": "relevant"}], "exclusion": []}))
            import argparse as _ap
            ns2 = _ap.Namespace(candidates=cp, criteria=kp, ranking=None,
                                reference=None, results=None, records=None,
                                out=os.path.join(td, "r.json"), paths=[])
            env2 = _mk_env()
            _s.cmd_screen(env2, ns2)
            chk("searchkit screen 证据伪造必拦冒烟",
                any(v["code"] == "REASON_NO_EVIDENCE"
                    for v in env2["violations"]))
    except Exception as exc:
        chk("searchkit screen 冒烟: %s" % type(exc).__name__, False)

    # ③ trackkit：patent 号码格式必拦冒烟
    try:
        from . import trackkit as _t
        with tempfile.TemporaryDirectory() as td:
            pp = os.path.join(td, "p.json")
            import json as _j
            open(pp, "w", encoding="utf-8").write(_j.dumps([
                {"id": "pat1", "publication_number": "BAD_NUMBER",
                 "legal_status": {"status": "granted",
                                  "source": "register", "query_date": "2026-12-01"},
                 "risk": {"evidence_strength": "high", "uncertainty": "low"}}]))
            import argparse as _ap
            ns3 = _ap.Namespace(records=pp, state=None, fetch=None,
                                assessment=None, papers=None,
                                out=os.path.join(td, "r.json"), paths=[])
            env3 = _mk_env()
            _t.cmd_patent(env3, ns3)
            chk("trackkit patent 号码格式必拦冒烟",
                any(v["code"] == "NUMBER_INVALID" for v in env3["violations"]))
    except Exception as exc:
        chk("trackkit patent 冒烟: %s" % type(exc).__name__, False)

    # ④ shelfkit：classify delete 无保护必拦冒烟
    try:
        from . import shelfkit as _h
        with tempfile.TemporaryDirectory() as td:
            open(os.path.join(td, "old.pdf"), "w").write("x")
            pp = os.path.join(td, "plan.json")
            import json as _j
            open(pp, "w", encoding="utf-8").write(_j.dumps(
                {"actions": [{"op": "delete", "path": "old.pdf",
                              "basis": "duplicate"}]}))
            import argparse as _ap
            ns4 = _ap.Namespace(plan=pp, root=td, manifest=None, answer=None,
                                corpus=None, notes=None,
                                out=os.path.join(td, "r.json"), paths=[])
            env4 = _mk_env()
            _h.cmd_classify(env4, ns4)
            chk("shelfkit classify 删除无保护必拦冒烟",
                any(v["code"] == "DELETE_UNPROTECTED"
                    for v in env4["violations"]))
    except Exception as exc:
        chk("shelfkit classify 冒烟: %s" % type(exc).__name__, False)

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
