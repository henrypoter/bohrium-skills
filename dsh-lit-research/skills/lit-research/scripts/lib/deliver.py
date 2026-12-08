# -*- coding: utf-8 -*-
"""deliver.py — 交付总闸命令：audit / gain / spec / selftest（lit-research）。

子命令（litkit.py 派发，签名固定 (env, ns)）：
  audit     cmd_audit     六要点交付闸（拆解/覆盖/回链/冲突/综合/空白）+ 契约 + 哈希 + 状态诚实
  gain      cmd_gain      同输入同权限增益对照（不一致 -> GAIN_UNFAIR_COMPARISON 拒算）
  spec      cmd_spec      打印 plan/criteria/scale/corpus/result 模板 JSON
  selftest  cmd_selftest  内核已知值守护（stat 自检 + query/evidence/review/trend/assess 冒烟）

铁律：
  * 产物坏却报 pass -> STATUS_DISHONEST 必拦；
    未实测声称外部验证 -> CLAIM_WITHOUT_MEASUREMENT 必拦。
  * 绝不裸异常：所有 JSON/文件读取经 envelope.read_json / FigkitError。

复用来源：dsh-sci-figure deliver.py 的 audit/gain/公平性/诚实性框架（改写为研究语境）。
"""
import math
import os
import tempfile

try:  # 包内相对导入（正常路径）
    from .envelope import (FigkitError, add_violation, bind_artifact,
                           fail_command, read_json, sha256_file)
    from . import stat as statkit
except ImportError:  # 允许独立脚本方式调试
    from envelope import (FigkitError, add_violation, bind_artifact,
                          fail_command, read_json, sha256_file)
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

# 六要点（研究交付闸）：research-q1 判据
SIX_POINTS = [
    ("decomposition", "问题拆解：subquestions 清单 + 依赖 DAG"),
    ("coverage", "检索覆盖：每个子问题都有检索记录或覆盖证据"),
    ("evidence_backlink", "证据回链：每条结论回链到具体文献段落（逐字+行号）"),
    ("conflict", "冲突证据：相互冲突的结论双向披露"),
    ("synthesis", "综合结论：结论有组织、证据强度分级"),
    ("gap", "研究空白：空白有排除证据，非检索遗漏"),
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

    # ② 六要点（metrics 里声明的要点必须带 evidence 指针）
    six = res.get("metrics", {}).get("six_points") or {}
    if not six:
        mark_unchecked(env, "six_points",
                       "result.metrics 未声明 six_points，六要点未检；"
                       "请按 plan/matrix/trend 产物逐点核对")
    else:
        for key, desc in SIX_POINTS:
            pt = six.get(key)
            if pt is None:
                add_violation(env, "SIX_POINT_MISSING", target=res_path,
                              expected="six_points.%s 存在" % key, actual="missing",
                              locator="metrics.six_points.%s" % key)
                continue
            ev = (pt or {}).get("evidence") if isinstance(pt, dict) else None
            if not ev:
                add_violation(env, "SIX_POINT_NO_EVIDENCE", target=res_path,
                              expected="six_points.%s.evidence 非空" % key,
                              actual="empty",
                              locator="metrics.six_points.%s.evidence" % key)
        # 冲突双向披露专项
        cf = six.get("conflict") or {}
        both = cf.get("both_sides_listed") if isinstance(cf, dict) else None
        if both is False:
            add_violation(env, "CONFLICT_UNDISCLOSED", target=res_path,
                          expected="冲突结论双向披露", actual="only one side",
                          locator="metrics.six_points.conflict")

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

    env["metrics"]["six_points_declared"] = len(six) if isinstance(six, dict) else 0
    env["metrics"]["artifacts_checked"] = len(resolved)
    env["next_actions"].append(
        "若任一六要点缺 evidence：回到 plan/matrix/trend 产物补齐逐字引文与定位，"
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
    "plan": {
        "question": "<研究问题一句话>",
        "slots": {"object": None, "mechanism": None, "method": None,
                  "timeframe": None, "comparison": None, "evidence": None},
        "subquestions": [
            {"id": "SQ1", "text": "<可独立检索的子问题>", "slot": "object",
             "depends_on": []}
        ],
        "order": ["SQ1"],
        "coverage": {"object": True, "mechanism": False, "method": False,
                     "timeframe": False, "comparison": False, "evidence": False},
    },
    "criteria": {
        "include": [{"id": "I1", "desc": "随机对照试验或荟萃分析",
                     "test": {"field": "type", "in": ["rct", "meta"]}}],
        "exclude": [
            {"id": "E1", "desc": "非英文/非中文", "code": "NOT_LANGUAGE",
             "test": {"field": "language", "not_in": ["en", "zh"]}},
            {"id": "E2", "desc": "时间范围外", "code": "NOT_TIME",
             "test": {"field": "year", "lt": 2015}},
        ],
        "priority": ["E1", "E2"],
        "conflicts": {"rule": "排除优先于纳入；条款冲突按 priority 顺序裁决"},
    },
    "scale": {
        "dimensions": [
            {"id": "D1", "name": "随机化方法", "weight": 2,
             "levels": [{"grade": "high", "desc": "随机序列充分"},
                        {"grade": "low", "desc": "未报告"}]},
            {"id": "D2", "name": "分配隐藏", "weight": 2,
             "levels": [{"grade": "high", "desc": "充分"},
                        {"grade": "low", "desc": "未报告"}]},
            {"id": "D3", "name": "盲法", "weight": 1,
             "levels": [{"grade": "high", "desc": "双盲"},
                        {"grade": "low", "desc": "开放"}]},
        ],
        "rules": {"conclusion_weight": {"high": 1.0, "moderate": 0.75, "low": 0.5},
                  "bands": {"high": 0.8, "moderate": 0.5},
                  "explanation": "low 研究结论降权 0.5；moderate 降权 0.25"},
    },
    "corpus_record": {
        "id": "<id>", "title": "<题名>", "authors": ["<a>"],
        "year": 2024, "doi": "<doi>", "abstract": "<摘要>",
        "journal": "<刊名>", "type": "rct|cohort|review|preprint",
        "language": "en|zh", "fulltext_path": "<全文文本路径或 null>",
        "screeners": {"A": {"decision": "include|exclude", "reason_code": "<码>"},
                      "B": {"decision": "include|exclude", "reason_code": "<码>"}},
    },
    "result": {
        "status": "pass | blocked | failed",
        "artifacts": {
            "plan": {"path": "plan.json", "sha256": "<64 hex>"},
            "matrix": {"path": "matrix.md", "sha256": "<64 hex>"},
            "screen_log": {"path": "screen_log.json", "sha256": "<64 hex>"},
        },
        "metrics": {
            "six_points": {
                "decomposition": {"evidence": "plan.json#subquestions"},
                "coverage": {"evidence": "search_plan.json"},
                "evidence_backlink": {"evidence": "matrix.json"},
                "conflict": {"evidence": "matrix.json", "both_sides_listed": True},
                "synthesis": {"evidence": "matrix.md"},
                "gap": {"evidence": "trend.json"},
            },
            "external_verified": None,
        },
        "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                "python_version": "3.x", "model": "<model id>",
                "permissions": "<perm set>", "budget": "<budget>"},
        "lineage": {"case_id": "<case id>",
                    "inputs": [{"path": "corpus.jsonl", "sha256": "<64 hex>"}]},
        "gain": {"measured_by": "litkit gain --baseline B --skill S",
                 "baseline_not_provided": True},
        "limits": [],
    },
}


def cmd_spec(env, ns):
    kind = _arg(ns, "name")
    if not kind:
        fail_command("USAGE_ERROR",
                     "spec 需要 --name plan|criteria|scale|corpus_record|result")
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

    # ① stat 内核自检（含 t 分位/kappa/单位/scalebar 已知值）
    try:
        st = statkit.selftest()
        n = st.get("n_checks") or st.get("passed") or 0
        chk("stat 内核 selftest", bool(st) and n > 0)
        env["metrics"]["stat_selftest"] = st
    except FigkitError as exc:
        chk("stat selftest: %s" % exc.code, False)

    # ② query：decompose 六槽位启发式冒烟（中文六要素句子）
    try:
        from . import query as _q
        with tempfile.TemporaryDirectory() as td:
            qp = os.path.join(td, "q.txt")
            open(qp, "w", encoding="utf-8").write(
                "2015-2024 年间，相比传统化疗，免疫检查点抑制剂通过 PD-1 通路"
                "对非小细胞肺癌的 PFS 获益是否有 RCT 与荟萃分析证据支持？")
            import argparse as _ap
            ns2 = _ap.Namespace(question=qp, paths=[], out=os.path.join(td, "p.json"),
                                input=None, source=None, what=None)
            env2 = _mk_env()
            _q.cmd_decompose(env2, ns2)
            plan = read_json(os.path.join(td, "p.json"))
            chk("query decompose 六槽位冒烟",
                plan.get("coverage", {}).get("timeframe") is True
                and plan.get("coverage", {}).get("comparison") is True
                and len(plan.get("subquestions", [])) >= 1
                and plan.get("order"))
    except Exception as exc:
        chk("query decompose 冒烟: %s" % type(exc).__name__, False)

    # ③ evidence：quote 逐字回查冒烟
    try:
        from . import evidence as _e
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "src.txt")
            open(src, "w", encoding="utf-8").write("line one\nimmune checkpoint therapy improves PFS\nline three\n")
            cl = os.path.join(td, "c.json")
            import json as _j
            open(cl, "w", encoding="utf-8").write(_j.dumps(
                [{"id": "C1", "quote": "immune checkpoint therapy improves PFS",
                  "source_file": "src.txt"}]))
            import argparse as _ap
            ns3 = _ap.Namespace(source=td, claims=cl, paths=[])
            env3 = _mk_env()
            _e.cmd_quote(env3, ns3)
            items = env3["metrics"].get("quotes") or []
            found = (env3["metrics"].get("found", 0) > 0) or \
                any(it.get("found") for it in items)
            chk("evidence quote 逐字命中冒烟", found)
    except Exception as exc:
        chk("evidence quote 冒烟: %s" % type(exc).__name__, False)

    # ④ review：PRISMA 计数闭合冒烟（最小 corpus）
    try:
        from . import review as _r
        with tempfile.TemporaryDirectory() as td:
            corpus = os.path.join(td, "corpus.jsonl")
            import json as _j
            recs = [
                {"id": "r1", "title": "Study A", "year": 2020, "doi": "10.1/a",
                 "type": "rct", "language": "en", "abstract": "a"},
                {"id": "r2", "title": "Study A", "year": 2020, "doi": "10.1/A",
                 "type": "rct", "language": "en", "abstract": "a"},
            ]
            open(corpus, "w", encoding="utf-8").write(
                "\n".join(_j.dumps(r) for r in recs))
            crit = os.path.join(td, "criteria.json")
            open(crit, "w", encoding="utf-8").write(_j.dumps(
                {"include": [{"id": "I1", "desc": "rct",
                              "test": {"field": "type", "in": ["rct"]}}],
                 "exclude": [], "priority": [], "conflicts": {}}))
            import argparse as _ap
            ns4 = _ap.Namespace(corpus=corpus, criteria=crit, included=None,
                                scale=None, screener_a=None, screener_b=None,
                                out=os.path.join(td, "sl.json"), outdir=None,
                                source=None, paths=[])
            env4 = _mk_env()
            _r.cmd_screen(env4, ns4)
            sl = read_json(os.path.join(td, "sl.json"))
            pr = sl.get("prisma") or sl.get("prisma_counts") or {}
            dup = sl.get("duplicates") or []
            chk("review screen DOI 去重冒烟", len(dup) >= 1)
            identified = pr.get("records_identified") or pr.get("identified")
            chk("review PRISMA 闭合冒烟", isinstance(identified, int) and identified >= 1)
    except Exception as exc:
        chk("review screen 冒烟: %s" % type(exc).__name__, False)

    # ⑤ trend：年度分布冒烟
    try:
        from . import trend as _t
        with tempfile.TemporaryDirectory() as td:
            corpus = os.path.join(td, "corpus.jsonl")
            import json as _j
            recs = [{"id": "a%d" % i, "title": "t", "year": 2020,
                     "venue_type": "published", "themes": ["x"], "citations": i}
                    for i in range(5)]
            open(corpus, "w", encoding="utf-8").write(
                "\n".join(_j.dumps(r) for r in recs))
            import argparse as _ap
            ns5 = _ap.Namespace(corpus=corpus, out=os.path.join(td, "tr.json"),
                                themes=False, canon=False, gaps=False, paths=[])
            env5 = _mk_env()
            _t.cmd_trend(env5, ns5)
            tr = read_json(os.path.join(td, "tr.json"))
            yd = tr.get("yearly_distribution") or {}
            yearly = tr.get("yearly") or tr.get("by_year") or \
                yd.get("combined") or yd.get("yearly_counts") or yd or {}
            chk("trend 年度分布冒烟", bool(yearly))
    except Exception as exc:
        chk("trend 冒烟: %s" % type(exc).__name__, False)

    # ⑥ assess：question 可证伪冒烟
    try:
        from . import assess as _a
        with tempfile.TemporaryDirectory() as td:
            import json as _j
            inp = os.path.join(td, "idea.json")
            open(inp, "w", encoding="utf-8").write(_j.dumps({
                "idea": "研究对象：非小细胞肺癌。关键变量：PFS。比较基线：化疗。"
                        "预期结论：免疫治疗改善 PFS。若观察到 PFS 无差异则假设被否定。"}))
            import argparse as _ap
            ns6 = _ap.Namespace(input=inp, what="question",
                                out=os.path.join(td, "q.json"), source=None, paths=[])
            env6 = _mk_env()
            _a.cmd_assess(env6, ns6)
            chk("assess question 可证伪冒烟",
                not any(v["code"] == "NOT_FALSIFIABLE" for v in env6["violations"]))
    except Exception as exc:
        chk("assess 冒烟: %s" % type(exc).__name__, False)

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
