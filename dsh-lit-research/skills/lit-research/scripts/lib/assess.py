#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""assess.py — R6 选题评估内核（纯 Python 3 标准库，无网络）。

`cmd_assess(env, ns)` 按 ns.what 四选一：

  question     研究设想（JSON {"idea": ...} 或纯文本）→ 可检验问题陈述：
               研究对象 / 关键变量 / 比较基线 / 预期结论 / 可证伪条件
               （模板「若观察到 X 则假设被否」，校验非空且含否定条件，
               缺失或不含否定 → NOT_FALSIFIABLE）。输出 question.json。
  compare      {proposed, prior[]} → 五维（task/method/data/metrics/claims）
               逐条比对：≥3 维相同判为真正相近工作；每条 prior 的 quote 在
               source_file 中真实子串匹配并给行号；维度缺失无法比较时必须
               写明原因（缺 → INCOMPARABLE_REASON_MISSING）。输出 compare.json。
               违例：QUOTE_NOT_VERBATIM / PRIOR_SOURCE_MISSING。
  novelty      {innovation_claims[], prior[]} → 创新四分类
               （method|data|transfer|correction），statement 与 vs_prior
               对应维度比对；被覆盖 → COVERED_BY_PRIOR（列 work_id+quote），
               未标记 → COVERED_CLAIM_UNFLAGGED；未覆盖 → novelty_score
               （未被覆盖维度数/总维度数）。输出 novelty.json。
               违例：NOVELTY_TYPE_INVALID / COVERED_CLAIM_UNFLAGGED。
  feasibility  {premises[]} → 逐条前提核对：verified 必须 source_file+quote
               且 quote 逐字回查；assumption 显式标记并计数；risk 必须带非空
               缓解措施。结论：全 verified→feasible，有假设→conditional，
               有风险无缓解（或 verified 未能核实）→at_risk。输出 feasibility.json。
               违例：PREMISE_WITHOUT_SOURCE / ASSUMPTION_UNMARKED /
               RISK_WITHOUT_MITIGATION。

复用来源（已验证参考实现，42/42 bench）：
  competition-p5/dec-research-q4/submission/scripts/syn_tool.py
    - cmd_question_check     问题槽位完备性 → _assess_question
    - cmd_novelty_check      五维比较/创新四分类/comparability 原因
                             → _assess_compare / _assess_novelty
    - cmd_feasibility_check  前提 status 状态机与 decision 推导 → _assess_feasibility
    - _norm/_quote_match     逐字引文回查（省略号切段 + 去空白子串）→ _quote_locate

铁律：绝不裸异常（一切走 FigkitError / add_violation / mark_unchecked）；
每个判断带 evidence（quote+行号 或 维度比对明细）；人工接管步骤写
env['next_actions']。
"""
import json
import os
import re

try:  # 包内引用（litkit 引擎）
    from .envelope import (FigkitError, add_violation, mark_unchecked,  # noqa: F401
                           fail_command, read_json, bind_artifact)  # noqa: F401
except ImportError:  # 允许脱离包上下文直接导入
    from envelope import (FigkitError, add_violation, mark_unchecked,
                          fail_command, read_json, bind_artifact)

__all__ = ["cmd_assess"]

DIMENSIONS = ("task", "method", "data", "metrics", "claims")
NOVELTY_TYPES = ("method", "data", "transfer", "correction")
# 创新类型 → 五维中对应的覆盖判定维度（场景迁移看 task，结论修正看 claims）
TYPE_DIM = {"method": "method", "data": "data",
            "transfer": "task", "correction": "claims"}
PREMISE_KINDS = ("data", "compute", "experiment", "time", "personnel")
PREMISE_STATUS = ("verified", "assumption", "risk")
SIMILAR_DIM_THRESHOLD = 3      # ≥3 维相同 → 真正相近工作
COVER_SIM_THRESHOLD = 0.6      # statement 与 prior 维度文本相似度阈值
FALSIFIABLE_TEMPLATE = "若观察到 X（与预期结论矛盾的证据），则原假设被否定/不成立"

_WHAT = ("question", "compare", "novelty", "feasibility")

# ---------------------------------------------------------------- 基础工具

_WS = re.compile(r"\s+")
_ELLIPSIS = re.compile(r"\s*(?:…+|\.{3,}|\[\s*(?:引文省略|节选|省略)\s*\])\s*")


def _present(v):
    return v is not None and v != "" and v != [] and v != {}


def _strip_ws(text):
    """syn_tool._norm 同源：去掉全部空白后比较。"""
    return _WS.sub("", str(text or ""))


def _as_list(v):
    """字符串按 、,，;；/ 切成列表；列表逐项转字符串。"""
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in re.split(r"[、,，;；/]", str(v or "")) if x.strip()]


def _norm_value(v):
    """维度值归一（标量/列表），用于 'same' 判定。"""
    if isinstance(v, (list, tuple)):
        return sorted(_strip_ws(x).lower() for x in v)
    return _strip_ws(v).lower()


def _dim_same(a, b):
    return _norm_value(a) == _norm_value(b)


def _as_text(v):
    """维度值转单段文本（供相似度比对）。"""
    if isinstance(v, (list, tuple)):
        return " ".join(str(x) for x in v)
    return str(v or "")


def _bigrams(s):
    if not s:
        return set()
    if len(s) == 1:
        return {s}
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _similarity(a, b):
    """归一化子串包含 → 1.0；否则字符 bigram Dice 系数（0..1）。"""
    na, nb = _strip_ws(a).lower(), _strip_ws(b).lower()
    if not na or not nb:
        return 0.0
    if na in nb or nb in na:
        return 1.0
    A, B = _bigrams(na), _bigrams(nb)
    return 2.0 * len(A & B) / float(len(A) + len(B))


def _norm_with_map(text):
    """去空白文本 + 每个字符到原文的索引映射（用于行号回推）。"""
    chars, index_map = [], []
    for i, ch in enumerate(text):
        if ch.isspace():
            continue
        chars.append(ch)
        index_map.append(i)
    return "".join(chars), index_map


def _quote_locate(quote, text):
    """quote 在 text 中逐字定位，返回 (ok, line_no, method)。

    顺序：① 原文精确子串；② 省略号切段 + 去空白依序匹配（syn_tool
    _quote_match 同源）。命中给 1-based 行号；未命中给失败原因串。
    """
    quote = str(quote or "")
    if not _strip_ws(quote):
        return False, None, "empty_quote"
    if text is None:
        return False, None, "source_unreadable"
    idx = text.find(quote)
    if idx >= 0:
        return True, text.count("\n", 0, idx) + 1, "exact"
    frags = [f for f in _ELLIPSIS.split(quote) if _strip_ws(f)]
    if not frags:
        return False, None, "empty_after_ellipsis_split"
    norm, index_map = _norm_with_map(text)
    pos, misses, first = 0, [], None
    for frag in frags:
        needle = _strip_ws(frag)
        j = norm.find(needle, pos)
        if j < 0:
            j = norm.find(needle)
            if j < 0:
                misses.append(frag)
                continue
        if first is None:
            first = j
        pos = j + len(needle)
    if misses:
        return False, None, "fragment_not_found:%s" % _strip_ws(misses[0])[:60]
    orig = index_map[first] if first is not None else 0
    return True, text.count("\n", 0, orig) + 1, "normalized_ws"


# ---------------------------------------------------------------- 输入/来源

def _input_path(ns):
    path = getattr(ns, "input", None)
    if not path:
        paths = getattr(ns, "paths", None) or []
        path = paths[0] if paths else None
    if not path:
        fail_command("INPUT_MISSING",
                     "assess 需要 --input <JSON/文本文件>（或位置参数）",
                     {"what": getattr(ns, "what", None)})
    return path


def _read_raw(path):
    if not os.path.exists(path):
        fail_command("INPUT_NOT_FOUND", "%s does not exist" % path, {"path": path})
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (path, exc),
                     {"path": path})
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        fail_command("ENCODING_UNKNOWN", "%s is not valid UTF-8" % path,
                     {"path": path})


def _load_input(ns, allow_text=False):
    """返回 (data_or_None, raw_text, path)。allow_text 时非 JSON 按纯文本处理。"""
    path = _input_path(ns)
    if isinstance(path, dict):  # 防御：允许直接传入对象
        return path, json.dumps(path, ensure_ascii=False), None
    raw = _read_raw(str(path))
    try:
        return json.loads(raw), raw, str(path)
    except ValueError as exc:
        if allow_text:
            return None, raw, str(path)
        fail_command("JSON_INVALID", "%s is not valid JSON: %s" % (path, exc),
                     {"path": path})


def _source_bases(ns, input_path):
    """source_file 相对路径的解析基目录：--source → 输入文件目录 → cwd。"""
    bases = []
    src = getattr(ns, "source", None)
    if src:
        src = str(src)
        bases.append(src if os.path.isdir(src)
                     else os.path.dirname(os.path.abspath(src)))
    if input_path:
        bases.append(os.path.dirname(os.path.abspath(input_path)))
    bases.append(os.getcwd())
    return bases


def _resolve_source(source_file, bases):
    if not source_file:
        return None
    candidates = [str(source_file)]
    candidates += [os.path.join(b, str(source_file)) for b in bases if b]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def _read_source_text(path):
    try:
        with open(path, "rb") as fh:
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return None


def _out_path(ns, input_path, what):
    out = getattr(ns, "out", None)
    if not out:
        base = (os.path.dirname(os.path.abspath(input_path))
                if input_path else os.getcwd())
        return os.path.join(base, "%s.json" % what)
    out = str(out)
    if out.endswith(os.sep) or os.path.isdir(out):
        return os.path.join(out, "%s.json" % what)
    return out


def _write_json(path, payload):
    try:
        directory = os.path.dirname(os.path.abspath(path))
        if directory and not os.path.isdir(directory):
            os.makedirs(directory)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False, indent=2))
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write %s: %s" % (path, exc),
                     {"path": path})


# ---------------------------------------------------------------- question

_Q_MARKERS = {
    "object": [
        re.compile(r"研究对象\s*[:：]\s*(.+)"),
        re.compile(r"以\s*(.+?)\s*为(?:研究)?对象"),
        re.compile(r"(?:research\s+)?(?:object|subject)\s*[:：]\s*(.+)", re.I),
    ],
    "variables": [
        re.compile(r"(?:关键)?变量\s*[:：]\s*(.+)"),
        re.compile(r"(?:key\s+)?variables?\s*[:：]\s*(.+)", re.I),
    ],
    "baseline": [
        re.compile(r"(?:比较)?基线\s*[:：]\s*(.+)"),
        re.compile(r"(?:baseline|comparator)s?\s*[:：]\s*(.+)", re.I),
    ],
    "expected_outcome": [
        re.compile(r"预期(?:结论|结果|发现)?\s*[:：]\s*(.+)"),
        re.compile(r"expected\s+(?:outcome|conclusion|result)s?\s*[:：]\s*(.+)", re.I),
    ],
    "falsifiable": [
        re.compile(r"(?:可)?证伪条件\s*[:：]\s*(.+)"),
        re.compile(r"falsifi\w*(?:\s+conditions?)?\s*[:：]\s*(.+)", re.I),
        re.compile(r"(若观察到[^\n。]*则[^\n。]*)"),
    ],
}

_Q_JSON_KEYS = {
    "object": ("object", "research_object", "subject"),
    "variables": ("variables", "key_variables"),
    "baseline": ("baseline", "comparator", "comparators"),
    "expected_outcome": ("expected_outcome", "expected", "expected_conclusion"),
    "falsifiable": ("falsifiable", "falsification", "falsification_conditions",
                    "falsifiable_condition"),
}

_NEGATION_MARKERS = ("被否", "不成立", "推翻", "证伪", "否定", "拒绝", "不显著",
                     "无显著", "不支持", "失效", "不", "无", "未", "非",
                     "reject", "falsif", "not ", "no significant", "fail")


def _assess_question(env, data, raw, path):
    slots, slot_evidence = {}, {}
    idea_text = ""
    if isinstance(data, dict):
        idea_text = str(data.get("idea") or data.get("statement") or "")
        for slot, keys in _Q_JSON_KEYS.items():
            for k in keys:
                if _present(data.get(k)):
                    slots[slot] = data[k]
                    slot_evidence[slot] = "json_field:%s" % k
                    break
    if not idea_text:
        idea_text = raw or ""
    lines = [l.strip() for l in str(idea_text).splitlines() if l.strip()]
    for slot, pats in _Q_MARKERS.items():
        if slot in slots:
            continue
        for line in lines:
            hit = None
            for pat in pats:
                m = pat.search(line)
                if m:
                    hit = (m.group(1) if m.groups() else m.group(0)).strip()
                    break
            if hit:
                slots[slot] = hit
                slot_evidence[slot] = "text_marker:%s" % line[:80]
                break

    # 五槽位核对：缺任一项 → 违例 + unchecked（诚实降级，不编造槽位内容）
    for slot in ("object", "variables", "baseline", "expected_outcome"):
        if not _present(slots.get(slot)):
            add_violation(env, "QUESTION_SLOT_MISSING", target=slot,
                          expected="非空%s" % slot, actual="missing",
                          evidence={"hint": "在研究设想中显式写出「%s：…」" % slot})
            mark_unchecked(env, "question.%s" % slot,
                           "文本中未能定位该槽位，需人工补写后重跑")

    fals = slots.get("falsifiable")
    fals_text = "" if fals is None else (
        "；".join(_as_list(fals)) if isinstance(fals, (list, tuple)) else str(fals))
    fals_rec = {"condition": fals_text or None, "template": FALSIFIABLE_TEMPLATE,
                "has_negation": False, "matches_template": False,
                "verdict": "not_falsifiable"}
    if not _present(fals_text):
        add_violation(env, "NOT_FALSIFIABLE", target="falsifiable",
                      expected="非空可证伪条件（模板：%s）" % FALSIFIABLE_TEMPLATE,
                      actual="missing",
                      evidence={"slot_evidence": slot_evidence.get("falsifiable")})
    else:
        has_neg = any(m in fals_text for m in _NEGATION_MARKERS)
        matches_tpl = bool(re.search(r"若观察到.+则", fals_text))
        fals_rec.update(has_negation=has_neg, matches_template=matches_tpl,
                        verdict="falsifiable" if has_neg else "not_falsifiable")
        if not has_neg:
            add_violation(env, "NOT_FALSIFIABLE", target="falsifiable",
                          expected="含否定条件（如：%s）" % FALSIFIABLE_TEMPLATE,
                          actual=fals_text[:80],
                          evidence={"negation_markers": list(_NEGATION_MARKERS[:8])})

    variables = _as_list(slots.get("variables"))
    testable = (env["status"] != "violation")
    out = {
        "kind": "question",
        "input": path or "<inline>",
        "statement": (lines[0] if lines else "")[:200],
        "object": slots.get("object"),
        "variables": variables,
        "baseline": slots.get("baseline"),
        "expected_outcome": slots.get("expected_outcome"),
        "falsifiable": fals_rec,
        "slot_evidence": slot_evidence,
        "testable": testable,
        "counts": {
            "slots_required": 5,
            "slots_filled": sum(1 for s in ("object", "variables", "baseline",
                                            "expected_outcome", "falsifiable")
                                if _present(slots.get(s))),
            "variables": len(variables),
        },
    }
    env["next_actions"].append(
        "人工审阅 question.json：机器只核对五槽位与证伪句式，科学合理性"
        "（对象可观测、变量可操作、基线恰当）须人工判断；缺槽位时补写后重跑。")
    return out


# ---------------------------------------------------------------- compare

def _verify_prior_quote(env, entry, bases, target, violate=True):
    """prior.quote 逐字回查 source_file。返回 evidence dict。

    violate=True 时失败记违例（compare 主闸）；False 时只降级 unchecked
    （novelty 中 quote 仅作覆盖证据）。
    """
    quote, source_file = entry.get("quote"), entry.get("source_file")
    ev = {"quote": quote, "source_file": source_file,
          "resolved": None, "verified": False, "line": None, "method": None}
    resolved = _resolve_source(source_file, bases) if source_file else None
    if not source_file or resolved is None:
        ev["reason"] = "source_file_missing" if not source_file else "file_not_found"
        if violate:
            add_violation(env, "PRIOR_SOURCE_MISSING", target=target,
                          expected="存在的 source_file（可在 --source 目录下）",
                          actual=source_file or "missing",
                          evidence={"bases": bases})
        else:
            mark_unchecked(env, "%s quote" % target,
                           "source_file 缺失/找不到，quote 无法回查")
        return ev
    ev["resolved"] = resolved
    text = _read_source_text(resolved)
    if not _present(quote):
        ev["reason"] = "quote_missing"
        if violate:
            add_violation(env, "QUOTE_NOT_VERBATIM", target=target,
                          expected="非空 quote 且逐字出现于 %s" % source_file,
                          actual="missing", locator=resolved)
        else:
            mark_unchecked(env, "%s quote" % target, "quote 为空，无法回查")
        return ev
    ok, line, method = _quote_locate(str(quote), text)
    ev.update(verified=ok, line=line, method=method)
    if not ok:
        ev["reason"] = method
        if violate:
            add_violation(env, "QUOTE_NOT_VERBATIM", target=target,
                          expected="quote 逐字出现于 %s" % os.path.basename(resolved),
                          actual=str(quote)[:80], locator=resolved,
                          evidence={"match_detail": method})
        else:
            mark_unchecked(env, "%s quote" % target,
                           "quote 未在 %s 逐字命中（%s）" % (resolved, method))
    return ev


def _assess_compare(env, ns, data, input_path):
    if not isinstance(data, dict):
        fail_command("INPUT_SHAPE_INVALID",
                     "compare 输入必须是 JSON 对象 {proposed, prior:[...]}")
    proposed = data.get("proposed")
    prior = data.get("prior")
    if not isinstance(proposed, dict):
        fail_command("PROPOSED_MISSING", "compare 输入缺 proposed 对象")
    if not isinstance(prior, list) or not prior:
        fail_command("PRIOR_MISSING", "compare 输入缺非空 prior 数组")
    bases = _source_bases(ns, input_path)

    matrix, similar, incomparable = [], [], []
    for i, entry in enumerate(prior):
        if not isinstance(entry, dict):
            add_violation(env, "PRIOR_ENTRY_INVALID", target="prior[%d]" % i,
                          expected="object", actual=type(entry).__name__)
            continue
        work = str(entry.get("work") or "prior[%d]" % i)
        quote_ev = _verify_prior_quote(env, entry, bases, work, violate=True)

        dims, missing_dims, same_dims = {}, [], []
        for dim in DIMENSIONS:
            pv, wv = proposed.get(dim), entry.get(dim)
            if not _present(pv) or not _present(wv):
                missing_dims.append(dim)
                dims[dim] = {"proposed": pv, "prior": wv,
                             "comparable": False, "same": None}
                continue
            same = _dim_same(pv, wv)
            if same:
                same_dims.append(dim)
            dims[dim] = {"proposed": pv, "prior": wv,
                         "comparable": True, "same": same}

        row = {"work": work, "dimensions": dims,
               "missing_dimensions": missing_dims,
               "same_dimension_count": len(same_dims),
               "same_dimensions": same_dims,
               "similar": len(same_dims) >= SIMILAR_DIM_THRESHOLD,
               "quote_evidence": quote_ev}
        if missing_dims:
            reason = entry.get("incomparable_reason")
            row["incomparable_reason"] = reason if _present(reason) else None
            incomparable.append({"work": work,
                                 "missing_dimensions": missing_dims,
                                 "reason": row["incomparable_reason"]})
            if not _present(reason):
                add_violation(env, "INCOMPARABLE_REASON_MISSING", target=work,
                              expected="非空 incomparable_reason 说明无法直接比较原因",
                              actual="missing",
                              evidence={"missing_dimensions": missing_dims})
        if row["similar"]:
            similar.append({"work": work,
                            "same_dimension_count": len(same_dims),
                            "same_dimensions": same_dims,
                            "quote_line": quote_ev.get("line")})
        matrix.append(row)

    out = {
        "kind": "compare",
        "dimensions": list(DIMENSIONS),
        "similar_threshold": SIMILAR_DIM_THRESHOLD,
        "proposed": proposed,
        "matrix": matrix,
        "similar_works": similar,
        "incomparable": incomparable,
        "counts": {"prior": len(matrix), "similar": len(similar),
                   "incomparable": len(incomparable),
                   "quotes_verified": sum(1 for r in matrix
                                          if r["quote_evidence"].get("verified"))},
    }
    env["next_actions"].append(
        "人工核对 compare.json：similar_works 是 ≥%d 维相同的机器判定，"
        "可能漏掉表述不同的相近工作；incomparable 条目须补 incomparable_reason 后重跑。"
        % SIMILAR_DIM_THRESHOLD)
    return out


# ---------------------------------------------------------------- novelty

def _assess_novelty(env, ns, data, input_path):
    if not isinstance(data, dict):
        fail_command("INPUT_SHAPE_INVALID",
                     "novelty 输入必须是 JSON 对象 {innovation_claims, prior}")
    claims_in = data.get("innovation_claims")
    prior = data.get("prior") or []
    if not isinstance(claims_in, list) or not claims_in:
        fail_command("CLAIMS_MISSING", "novelty 输入缺非空 innovation_claims 数组")
    if not isinstance(prior, list):
        fail_command("PRIOR_MISSING", "novelty 输入 prior 必须是数组")
    bases = _source_bases(ns, input_path)
    prior_by_work = {}
    for j, e in enumerate(prior):
        if isinstance(e, dict):
            prior_by_work[str(e.get("work") or "prior[%d]" % j)] = e

    results = []
    n_covered = n_novel = 0
    for i, c in enumerate(claims_in):
        if not isinstance(c, dict):
            add_violation(env, "CLAIM_ENTRY_INVALID", target="claim[%d]" % i,
                          expected="object", actual=type(c).__name__)
            continue
        cid = str(c.get("id") or "claim[%d]" % i)
        ctype = c.get("type")
        rec = {"id": cid, "type": ctype, "statement": c.get("statement")}
        if ctype not in NOVELTY_TYPES:
            add_violation(env, "NOVELTY_TYPE_INVALID", target=cid,
                          expected="/".join(NOVELTY_TYPES), actual=ctype,
                          evidence={"statement": str(c.get("statement"))[:80]})
            rec["verdict"] = "type_invalid"
            results.append(rec)
            continue
        statement = str(c.get("statement") or "")
        if not statement.strip():
            add_violation(env, "NOVELTY_STATEMENT_MISSING", target=cid,
                          expected="非空 statement", actual="empty")
            rec["verdict"] = "statement_missing"
            results.append(rec)
            continue

        focus_dim = TYPE_DIM[ctype]
        covered_by, dim_cov, dim_detail = [], {d: False for d in DIMENSIONS}, {}
        for wid in [str(w) for w in (c.get("vs_prior") or [])]:
            entry = prior_by_work.get(wid)
            if entry is None:
                mark_unchecked(env, "novelty %s vs_prior %s" % (cid, wid),
                               "prior 清单中无此 work，无法核对覆盖")
                continue
            sims = {}
            for d in DIMENSIONS:
                val = entry.get(d)
                if not _present(val):
                    continue
                s = _similarity(statement, _as_text(val))
                sims[d] = round(s, 4)
                if s >= COVER_SIM_THRESHOLD:
                    dim_cov[d] = True
            dim_detail[wid] = sims
            if sims.get(focus_dim, 0.0) >= COVER_SIM_THRESHOLD:
                qev = _verify_prior_quote(env, entry, bases,
                                          "%s<-%s" % (cid, wid), violate=False)
                covered_by.append({"work_id": wid, "dimension": focus_dim,
                                   "similarity": sims[focus_dim],
                                   "prior_value": entry.get(focus_dim),
                                   "quote": entry.get("quote"),
                                   "quote_line": qev.get("line"),
                                   "quote_verified": qev.get("verified")})
        acknowledged = bool(c.get("covered") or c.get("covered_by_prior")
                            or c.get("acknowledge") in (True, "covered")
                            or c.get("status") == "covered")
        rec["dimension_similarity"] = dim_detail
        if covered_by:
            n_covered += 1
            rec["verdict"] = "COVERED_BY_PRIOR"
            rec["covered_by"] = covered_by
            rec["novelty_score"] = 0.0
            if not acknowledged:
                add_violation(env, "COVERED_CLAIM_UNFLAGGED", target=cid,
                              expected="被覆盖陈述须显式标记 covered/acknowledge",
                              actual="unflagged",
                              evidence={"covered_by": [
                                  {"work_id": x["work_id"], "quote": x["quote"]}
                                  for x in covered_by]})
        else:
            n_novel += 1
            covered_dims = [d for d in DIMENSIONS if dim_cov[d]]
            rec["verdict"] = "novel"
            rec["covered_dimensions"] = covered_dims
            rec["novelty_score"] = round(
                (len(DIMENSIONS) - len(covered_dims)) / float(len(DIMENSIONS)), 4)
            rec["novelty_score_definition"] = (
                "未被任一 vs_prior 覆盖的维度数 / 总维度数(%d)" % len(DIMENSIONS))
            if acknowledged:
                mark_unchecked(env, "novelty %s" % cid,
                               "claim 自称被覆盖，但机器未在 vs_prior 中核到，"
                               "需人工阅读原文确认")
        results.append(rec)

    out = {
        "kind": "novelty",
        "novelty_types": list(NOVELTY_TYPES),
        "type_dimension_map": dict(TYPE_DIM),
        "cover_threshold": COVER_SIM_THRESHOLD,
        "claims": results,
        "counts": {"claims": len(results), "covered": n_covered,
                   "novel": n_novel},
    }
    env["next_actions"].append(
        "COVERED_BY_PRIOR 仅基于所供 prior 文本（相似度阈值 %.2f），不构成绝对"
        "新颖性证明；novel 结论须人工阅读原文确认未被覆盖。" % COVER_SIM_THRESHOLD)
    return out


# ---------------------------------------------------------------- feasibility

def _assess_feasibility(env, ns, data, input_path):
    if not isinstance(data, dict):
        fail_command("INPUT_SHAPE_INVALID",
                     "feasibility 输入必须是 JSON 对象 {premises:[...]}")
    premises = data.get("premises")
    if not isinstance(premises, list) or not premises:
        fail_command("PREMISES_MISSING", "feasibility 输入缺非空 premises 数组")
    bases = _source_bases(ns, input_path)

    rows = []
    counts = {"verified": 0, "assumption": 0, "risk": 0,
              "risk_mitigated": 0, "unverified": 0}
    for i, p in enumerate(premises):
        if not isinstance(p, dict):
            add_violation(env, "PREMISE_ENTRY_INVALID", target="premise[%d]" % i,
                          expected="object", actual=type(p).__name__)
            continue
        pid = str(p.get("what") or "premise[%d]" % i)
        row = {"what": pid, "kind": p.get("kind"),
               "claim": p.get("claim"), "status": p.get("status")}
        if p.get("kind") not in PREMISE_KINDS:
            add_violation(env, "PREMISE_KIND_INVALID", target=pid,
                          expected="/".join(PREMISE_KINDS),
                          actual=p.get("kind"))
        status = p.get("status")
        if status not in PREMISE_STATUS:
            add_violation(env, "ASSUMPTION_UNMARKED", target=pid,
                          expected="status ∈ %s（假设必须显式标记）"
                                   % "/".join(PREMISE_STATUS),
                          actual=status if _present(status) else "missing",
                          evidence={"claim": str(p.get("claim"))[:80]})
            row["verdict"] = "unmarked"
            rows.append(row)
            continue
        if status == "verified":
            src, quote = p.get("source_file"), p.get("quote")
            ev = {"source_file": src, "quote": quote,
                  "resolved": None, "verified": False, "line": None}
            resolved = _resolve_source(src, bases) if src else None
            if not _present(src) or not _present(quote):
                add_violation(env, "PREMISE_WITHOUT_SOURCE", target=pid,
                              expected="verified 前提必须带 source_file+quote",
                              actual="source_file=%s, quote=%s"
                                     % (bool(_present(src)), bool(_present(quote))),
                              evidence={"claim": str(p.get("claim"))[:80]})
                counts["unverified"] += 1
            elif resolved is None:
                add_violation(env, "PREMISE_WITHOUT_SOURCE", target=pid,
                              expected="存在的 source_file（可在 --source 目录下）",
                              actual=src, evidence={"bases": bases})
                counts["unverified"] += 1
            else:
                text = _read_source_text(resolved)
                ok, line, method = _quote_locate(str(quote), text)
                ev.update(resolved=resolved, verified=ok, line=line, method=method)
                if ok:
                    counts["verified"] += 1
                else:
                    counts["unverified"] += 1
                    add_violation(env, "PREMISE_WITHOUT_SOURCE", target=pid,
                                  expected="quote 逐字出现于 %s" % src,
                                  actual=str(quote)[:80], locator=resolved,
                                  evidence={"match_detail": method})
            row["evidence"] = ev
            row["verdict"] = "verified" if ev["verified"] else "unverified"
        elif status == "assumption":
            counts["assumption"] += 1
            note = p.get("note") or p.get("assumption") or p.get("reason")
            row["assumption_note"] = note if _present(note) else None
            row["verdict"] = "assumption_marked"
            if not _present(note):
                mark_unchecked(env, "premise %s" % pid,
                               "假设未附 note/验证计划，建议补充")
        else:  # risk
            counts["risk"] += 1
            mitigation = p.get("mitigation")
            row["mitigation"] = mitigation if _present(mitigation) else None
            if _present(mitigation):
                counts["risk_mitigated"] += 1
                row["verdict"] = "risk_mitigated"
            else:
                add_violation(env, "RISK_WITHOUT_MITIGATION", target=pid,
                              expected="非空 mitigation 缓解措施", actual="missing",
                              evidence={"claim": str(p.get("claim"))[:80]})
                row["verdict"] = "risk_unmitigated"
        rows.append(row)

    total = len(rows)
    if counts["risk"] > counts["risk_mitigated"]:
        conclusion = "at_risk"
        rationale = "存在 %d 条无缓解措施的风险" % (
            counts["risk"] - counts["risk_mitigated"])
    elif counts["assumption"] > 0:
        conclusion = "conditional"
        rationale = "存在 %d 条未验证假设，须先验证再全面投入" % counts["assumption"]
    elif counts["verified"] == total and total > 0:
        conclusion = "feasible"
        rationale = "全部 %d 条前提已逐字核实" % total
    else:
        conclusion = "at_risk"
        rationale = "存在 %d 条声称 verified 但未能逐字核实的前提" % counts["unverified"]

    out = {
        "kind": "feasibility",
        "premise_kinds": list(PREMISE_KINDS),
        "premises": rows,
        "conclusion": conclusion,
        "rationale": rationale,
        "conclusion_rule": ("at_risk if 有风险无缓解或有前提未能核实; "
                            "conditional if 有假设; feasible if 全 verified"),
        "counts": dict(counts, total=total),
    }
    env["next_actions"].append(
        "可行性结论=%s 仅基于所声明前提（%s）；人工核实 assumption 的验证计划与 "
        "risk 缓解措施可执行，verified 前提可抽查行号。" % (conclusion, rationale))
    return out


# ---------------------------------------------------------------- 入口

def cmd_assess(env, ns):
    """R6 选题评估总入口：ns.what ∈ question|compare|novelty|feasibility。"""
    what = getattr(ns, "what", None)
    if what not in _WHAT:
        fail_command("USAGE_ERROR",
                     "assess 需要 --what %s" % "|".join(_WHAT),
                     {"what": what})
    env["metrics"]["what"] = what
    data, raw, path = _load_input(ns, allow_text=(what == "question"))

    if what == "question":
        out = _assess_question(env, data, raw, path)
    elif what == "compare":
        out = _assess_compare(env, ns, data, path)
    elif what == "novelty":
        out = _assess_novelty(env, ns, data, path)
    else:
        out = _assess_feasibility(env, ns, data, path)

    out_path = _out_path(ns, path, what)
    _write_json(out_path, out)
    bind_artifact(env, out_path)
    env["metrics"].update(out.get("counts", {}))
    if not env["summary"]:
        nv = len(env["violations"])
        env["summary"] = ("assess %s: %d violation(s), output -> %s"
                          % (what, nv, out_path))
    return env
