# -*- coding: utf-8 -*-
"""deliver.py — 交付总闸命令：audit / gain / spec / selftest（sci-writing）。

子命令（litkit.py 派发，签名固定 (env, ns)）：
  audit     cmd_audit     五要点交付闸（事实保真/语境判别/冗余不误伤/LaTeX可编译/术语一致）+ 契约 + 哈希 + 状态诚实
  gain      cmd_gain      同输入同权限增益对照（不一致 -> GAIN_UNFAIR_COMPARISON 拒算）
  spec      cmd_spec      打印 plan/criteria/scale/corpus/result 模板 JSON
  selftest  cmd_selftest  内核已知值守护（stat 自检 + fidelitykit/stylekit/texkit 冒烟）

铁律：
  * 产物坏却报 pass -> STATUS_DISHONEST 必拦；
    未实测声称外部验证 -> CLAIM_WITHOUT_MEASUREMENT 必拦。
  * 绝不裸异常：所有 JSON/文件读取经 envelope.read_json / FigkitError。

复用来源：dsh-acad-review deliver.py 的 audit/gain/公平性/诚实性框架（改写为学术写作语境）。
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
    ("fidelity_preserved", "事实保真：数字/否定/强度/引用在改写中不漂移，事实有来源"),
    ("context_judged", "语境判别：AI 特征逐条二值判定带依据、功能句不误伤"),
    ("redundancy_safe", "冗余不误伤：多重设防检出、必要限定与阴性结果受保护"),
    ("latex_compilable", "LaTeX 可编译：源静态核对通过、编译错误定位到首个真实错误"),
    ("terms_consistent", "术语一致：中英术语全文统一、条目带证据回链"),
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
                       "请按 fidelity/context/defense/texlint/terms 产物逐点核对")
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
        "若任一五要点缺 evidence：回到 fidelity/context/defense/texlint/terms 产物补齐记录，"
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
        "measured_by": "writekit gain --baseline %s --skill %s" % (b_path, s_path),
    }
    env["next_actions"].append("已按同输入同权限五元签名对账；delta 可复算。")


# ---------------------------------------------------------------- spec
_TEMPLATES = {
    "facts": [
        {"id": "F1", "subject": "<研究对象>", "predicate": "<指标>",
         "value": 12.5, "unit": "<单位>"}
    ],
    "candidates": [
        {"id": "C1", "sentence": "<候选句原文>", "locator": "L0003",
         "judgment": "functional|redundant",
         "basis": "<判定依据：该句在语境中的功能>",
         "function_type": "scope_limiting|limitation_disclosure|source_attribution|hedge_necessary"}
    ],
    "edits": [
        {"id": "E1", "target_locator": "L0005", "action": "delete|rewrite|keep",
         "reason": "<编辑理由>"}
    ],
    "termlib": [
        {"zh": "强化学习", "en": "reinforcement learning",
         "aliases": ["RL"],
         "evidence": {"source": "textbook.txt", "locator": "L0012"}}
    ],
    "result": {
        "status": "pass | blocked | failed",
        "artifacts": {
            "fidelity": {"path": "fidelity_report.json", "sha256": "<64 hex>"},
            "context": {"path": "context_report.json", "sha256": "<64 hex>"},
            "texlint": {"path": "texlint_report.json", "sha256": "<64 hex>"}
        },
        "metrics": {
            "five_points": {
                "fidelity_preserved": {"evidence": "fidelity_report.json"},
                "context_judged": {"evidence": "context_report.json"},
                "redundancy_safe": {"evidence": "defense_report.json"},
                "latex_compilable": {"evidence": "texlint_report.json"},
                "terms_consistent": {"evidence": "terms_report.json"}
            },
            "external_verified": None
        },
        "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                "python_version": "3.x", "model": "<model id>",
                "permissions": "<perm set>", "budget": "<budget>"},
        "lineage": {"case_id": "<case id>",
                    "inputs": [{"path": "ms.txt", "sha256": "<64 hex>"}]},
        "gain": {"measured_by": "writekit gain --baseline B --skill S",
                 "baseline_not_provided": True},
        "limits": []
    },
}

def cmd_spec(env, ns):
    kind = _arg(ns, "name")
    if not kind:
        fail_command("USAGE_ERROR",
                     "spec 需要 --name facts|candidates|edits|termlib|result")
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

    # ② fidelitykit：fidelity 数字漂移必拦冒烟
    try:
        from . import fidelitykit as _f
        with tempfile.TemporaryDirectory() as td:
            sp = os.path.join(td, "src.txt")
            open(sp, "w", encoding="utf-8").write(
                "The mean score was 12.5 in group A.\n")
            rp = os.path.join(td, "rw.txt")
            open(rp, "w", encoding="utf-8").write(
                "The mean score was 15.2 in group A.\n")
            import argparse as _ap
            ns2 = _ap.Namespace(source=sp, rewrite=rp, evidence=False,
                                manuscript=None, facts=None, bibliography=None,
                                materials=None, original=None, edited=None,
                                rules=None, out=os.path.join(td, "r.json"),
                                paths=[])
            env2 = _mk_env()
            _f.cmd_fidelity(env2, ns2)
            chk("fidelitykit fidelity 数字漂移必拦冒烟",
                any(v["code"] == "NUMBER_DRIFT" for v in env2["violations"]))
    except Exception as exc:
        chk("fidelitykit fidelity 冒烟: %s" % type(exc).__name__, False)

    # ③ stylekit：defense 多重设防必拦 + 功能句不误伤冒烟
    try:
        from . import stylekit as _s
        with tempfile.TemporaryDirectory() as td:
            mp = os.path.join(td, "ms.txt")
            open(mp, "w", encoding="utf-8").write(
                "结果可能在某种意义上或许有一定影响。\n"
                "在本实验条件下（25℃），结果提示药物有效。\n")
            import argparse as _ap
            ns3 = _ap.Namespace(manuscript=mp, protect=None, candidates=None,
                                edits=None, out=os.path.join(td, "d.json"),
                                paths=[])
            env3 = _mk_env()
            _s.cmd_defense(env3, ns3)
            codes = {v["code"] for v in env3["violations"]}
            hit_multi = "MULTI_HEDGE" in codes or "VAGUE_HEDGE" in codes
            # 第二行功能句（含条件数字范围）不得被拦
            func_hit = any("25" in str(v.get("text", "")) or v.get("locator") in ("line 2", "2", "L0002")
                           for v in env3["violations"])
            chk("stylekit defense 多重设防必拦且功能句不误伤冒烟",
                hit_multi and not func_hit)
    except Exception as exc:
        chk("stylekit defense 冒烟: %s" % type(exc).__name__, False)

    # ④ texkit：texlint 环境不配对必拦冒烟
    try:
        from . import texkit as _t
        with tempfile.TemporaryDirectory() as td:
            tp = os.path.join(td, "main.tex")
            open(tp, "w", encoding="utf-8").write(
                "\\documentclass{article}\n\\begin{document}\n"
                "\\begin{equation} x=1 \n\\end{document}\n")
            import argparse as _ap
            ns4 = _ap.Namespace(source=tp, project=None, log=None,
                                manuscript=None, termlib=None,
                                out=os.path.join(td, "t.json"), paths=[])
            env4 = _mk_env()
            _t.cmd_texlint(env4, ns4)
            chk("texkit texlint 环境不配对必拦冒烟",
                any(v["code"] == "ENV_UNBALANCED" for v in env4["violations"]))
    except Exception as exc:
        chk("texkit texlint 冒烟: %s" % type(exc).__name__, False)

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
