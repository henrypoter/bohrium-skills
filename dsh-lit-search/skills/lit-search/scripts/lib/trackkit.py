#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trackkit.py — lit-search S2 多库与追踪 + S3 质量与专利内核（纯 Python 3 标准库）。

命令（签名固定 (env, ns)，就地填 env，绝不 finalize/exit）：
  provenance  多库记录来源回溯：source_db / query_params / raw_snippet / 字段级 from_field
  increment   增量追踪核验：水位+时区 / 时间窗声明 / 幂等 / kind 枚举 / 窗口外记录
  quality     研究质量评价：维度受控集合 / 判定证据回查原文 / 偏倚四态 / 分级规则一致性
  patent      专利记录：公开号格式 / 同族归并 / 法律状态来源 / 风险标注 / 状态枚举

复用自 12 月赛已验证提交（逻辑移植 + 信封化重构）：
  - 来源回溯链 / 每库记录统计      ← competition-p5/dec-search-q2 search_tool.py (cmd_trace/cmd_degrade)
  - 水位、时区强声明、幂等判定     ← competition-p5/dec-search-q3 search_tool.py (cmd_track/_parse_ts)
  - 维度证据强制、显式阈值汇总分级 ← competition-p5/dec-search-q5 search_tool.py (cmd_grade/cmd_evidence)
  - 专利号规范化/同族/法律状态     ← competition-p5/dec-search-q6 search_tool.py (cmd_pnorm/cmd_family/cmd_legal)

铁律：
  1. 纯标准库（json/re/os/datetime/hashlib）。禁第三方、禁网络。
  2. 绝不裸异常：输入/环境问题一律 FigkitError（error 信封，exit 2）；
     违例一律 add_violation 且带记录 id / 维度名，不黑箱；
     无法核验的项 mark_unchecked，绝不猜测放行。
  3. 枚举集合做成模块常量，便于审计。
  4. env['next_actions'] 始终写人工接管步骤。
"""
import datetime
import json
import os
import re

from .envelope import (FigkitError, add_violation, bind_artifact,  # noqa: F401
                       fail_command, mark_unchecked, read_json, sha256_file)

# ================================================================ 枚举常量（审计入口）

QP_REQUIRED_KEYS = ("db", "query", "timestamp")          # query_params 必须齐三项

KIND_ENUM = ("new", "version_update", "retraction", "duplicate")  # 增量记录 kind

DIMENSION_SET = ("design", "sample", "measurement", "statistics", "reporting")
MIN_DIMENSIONS = 4
JUDGMENTS = ("low", "moderate", "high_risk")             # 维度判定三档
BIAS_STATES = ("present", "possible", "no_indication", "insufficient")  # 偏倚四态
GRADES = ("low", "moderate", "high_risk")                # 总分级

# 分级规则：规则名 -> (说明, 由维度判定集合计算期望 grade)。显式、可解释、可回放。
_GRADE_RANK = {"low": 0, "moderate": 1, "high_risk": 2}


def _grade_worst(judgments):
    worst = max((_GRADE_RANK[j] for j in judgments), default=None)
    for name, r in _GRADE_RANK.items():
        if r == worst:
            return name
    return None


GRADING_RULES = {
    "any_high_risk": ("任一维度 high_risk → high_risk；否则任一 moderate → moderate；否则 low",
                      _grade_worst),
    "worst_dimension": ("总分级取全部维度判定中最差一档", _grade_worst),
}

LEGAL_STATUSES = ("granted", "expired", "withdrawn", "rejected", "pending")

# 专利国别/地区代码（与 q6 一致，EPO/WIPO 常用集合）
PATENT_COUNTRIES = frozenset({
    "CN", "US", "EP", "WO", "JP", "KR", "DE", "GB", "FR", "CA", "AU", "RU",
    "IN", "BR", "TW", "IT", "ES", "NL", "SE", "CH", "AT", "BE", "DK", "FI",
    "NO", "PL", "IL", "SG", "EA", "AP",
})
# 国别码 2 字母 + 序号(≥4 位) + 可选种类码（如 CN123456789A / US10234567B2）
_PATENT_NO_RE = re.compile(r"^([A-Z]{2})(\d{4,})([A-Z]\d?)?$")

RISK_REQUIRED_KEYS = ("evidence_strength", "uncertainty")

PAPER_EXTS = ("", ".txt", ".md", ".json")


# ================================================================ 通用工具

def _arg(ns, name):
    """取 namespace 参数，缺失即 FigkitError（error 信封，绝不裸异常）。"""
    v = getattr(ns, name, None)
    if v is None or (isinstance(v, str) and not v.strip()):
        fail_command("ARG_MISSING", "--%s is required for this command" % name,
                     {"arg": name})
    return v


def _load_list(path, key):
    """读 JSON 并归一为 list（接受顶层 list 或 {key: [...]}）。"""
    data = read_json(path)
    if isinstance(data, dict):
        data = data.get(key)
    if not isinstance(data, list):
        fail_command("SCHEMA_INVALID",
                     "%s must be a JSON list or an object with key %r" % (path, key),
                     {"path": path, "key": key})
    return data


def _load_dict(path, name):
    data = read_json(path)
    if not isinstance(data, dict):
        fail_command("SCHEMA_INVALID", "%s (%s) must be a JSON object" % (path, name),
                     {"path": path})
    return data


def _hash_input(env, path):
    """输入文件 sha256 入信封，保证违例可回溯到具体输入版本。"""
    try:
        env["sha256"][os.path.abspath(path)] = sha256_file(path)
    except OSError:
        pass  # read_json 已对不可读文件 fail；这里只是留痕


def _rid(rec, i, key="id"):
    v = rec.get(key) if isinstance(rec, dict) else None
    return str(v) if v not in (None, "") else "records[%d]" % i


def _nonempty(v):
    return isinstance(v, str) and bool(v.strip())


def _parse_dt(s):
    """解析 ISO 日期/时间戳；'Z' 归一为 +00:00。解析失败返回 None（不猜测）。"""
    if not isinstance(s, str) or not s.strip():
        return None
    t = s.strip()
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    try:
        return datetime.datetime.fromisoformat(t)
    except ValueError:
        return None


def _in_window(dt, ws, we):
    """记录时间是否落在 [ws, we]；任一侧无时区则退化为日期粒度比较（不猜时区）。"""
    if dt.tzinfo is None or ws.tzinfo is None or we.tzinfo is None:
        d = dt.date()
        return ws.date() <= d <= we.date()
    return ws <= dt <= we


def _write_out(env, ns):
    """--out/--outdir 落盘惯例：把 env 快照 JSON 写盘并 bind_artifact。"""
    out = getattr(ns, "out", None)
    outdir = getattr(ns, "outdir", None)
    if not out and outdir:
        out = os.path.join(outdir, "%s.json" % env["command"])
    if not out:
        return
    if os.path.isdir(out):
        out = os.path.join(out, "%s.json" % env["command"])
    try:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(env, ensure_ascii=False, indent=2))
    except OSError as exc:
        fail_command("OUT_UNWRITABLE", "cannot write %s: %s" % (out, exc),
                     {"path": out})
    bind_artifact(env, out)


# ================================================================ S2-1 provenance

def cmd_provenance(env, ns):
    """多库记录来源回溯：每条记录必须能回指 库→查询参数→原始响应→字段来源。"""
    path = _arg(ns, "records")
    recs = _load_list(path, "records")
    _hash_input(env, path)

    per_source = {}
    for i, r in enumerate(recs):
        if not isinstance(r, dict):
            add_violation(env, "RECORD_INVALID", target="records[%d]" % i,
                          expected="object", actual=type(r).__name__)
            continue
        rid = _rid(r, i)
        # ① source_db 非空
        db = r.get("source_db")
        if not _nonempty(db):
            add_violation(env, "SOURCE_MISSING", target=rid,
                          expected="non-empty source_db",
                          actual=repr(db), locator="source_db")
            db = "(missing)"
        # ② query_params 非空且含 db/query/timestamp
        qp = r.get("query_params")
        if not isinstance(qp, dict) or not qp:
            add_violation(env, "QUERY_PARAMS_MISSING", target=rid,
                          expected="query_params object with db/query/timestamp",
                          actual=repr(qp), locator="query_params")
        else:
            missing = [k for k in QP_REQUIRED_KEYS
                       if qp.get(k) in (None, "") ]
            if missing:
                add_violation(env, "QUERY_PARAMS_MISSING", target=rid,
                              expected="keys db/query/timestamp all present",
                              actual="missing: %s" % ",".join(missing),
                              locator="query_params")
        # ③ raw_snippet 非空
        if not _nonempty(r.get("raw_snippet")):
            add_violation(env, "RAW_SNIPPET_MISSING", target=rid,
                          expected="non-empty raw_snippet",
                          actual=repr(r.get("raw_snippet")), locator="raw_snippet")
        # ④ 字段级来源：fields 每个值带 from_field
        fields = r.get("fields")
        if fields is None:
            mark_unchecked(env, "%s.fields" % rid,
                           "记录未提供 fields 映射，字段级来源未核验")
        elif isinstance(fields, dict):
            for fname, fval in fields.items():
                ok = isinstance(fval, dict) and _nonempty(fval.get("from_field"))
                if not ok:
                    add_violation(env, "FIELD_PROVENANCE_MISSING",
                                  target=rid,
                                  expected="fields.%s.from_field non-empty" % fname,
                                  actual=repr(fval)[:120],
                                  locator="fields.%s" % fname,
                                  field=fname)
        else:
            add_violation(env, "FIELD_PROVENANCE_MISSING", target=rid,
                          expected="fields object {name: {value, from_field}}",
                          actual=type(fields).__name__, locator="fields")
        per_source[str(db)] = per_source.get(str(db), 0) + 1

    # ⑤ 统计：每来源库记录数入 metrics
    env["metrics"]["records_total"] = len(recs)
    env["metrics"]["records_per_source"] = dict(sorted(per_source.items()))
    env["summary"] = "provenance: %d records from %d source(s), %d violation(s)" % (
        len(recs), len(per_source), len(env["violations"]))
    env["next_actions"].append(
        "对每条违例记录：回到 source_db 对应数据库的原始查询，补齐 query_params(db/query/timestamp)、"
        "raw_snippet 与 fields.*.from_field 后重跑本命令；无法补齐的记录在结果中剔除并说明。")
    _write_out(env, ns)


# ================================================================ S2-2 increment

def cmd_increment(env, ns):
    """增量追踪核验：水位+时区 / 窗口声明 / 幂等 / kind 枚举 / 窗口外记录。"""
    state_path = _arg(ns, "state")
    fetch_path = _arg(ns, "fetch")
    state = _load_dict(state_path, "state")
    fetch = _load_dict(fetch_path, "fetch")
    _hash_input(env, state_path)
    _hash_input(env, fetch_path)

    # ① watermark 存在且含时区
    wm = state.get("watermark")
    if not isinstance(wm, dict) or not (wm.get("last_seen_id") or wm.get("last_seen_time")):
        add_violation(env, "WATERMARK_MISSING", target="state.watermark",
                      expected="watermark with last_seen_id or last_seen_time",
                      actual=repr(wm)[:120], locator="watermark")
        wm = {}
    if not _nonempty(wm.get("timezone")):
        add_violation(env, "TIMEZONE_MISSING", target="state.watermark.timezone",
                      expected="explicit timezone (e.g. UTC, Asia/Shanghai)",
                      actual=repr(wm.get("timezone")), locator="watermark.timezone")

    # ② window 起止与时区声明
    win = state.get("window")
    ws = we = None
    if not isinstance(win, dict) or not (win.get("start") and win.get("end")):
        add_violation(env, "WINDOW_UNDECLARED", target="state.window",
                      expected="window with start and end",
                      actual=repr(win)[:120], locator="window")
    else:
        if not _nonempty(win.get("timezone")):
            add_violation(env, "WINDOW_UNDECLARED", target="state.window.timezone",
                          expected="window timezone declared",
                          actual=repr(win.get("timezone")), locator="window.timezone")
        ws, we = _parse_dt(win.get("start")), _parse_dt(win.get("end"))
        if ws is None or we is None:
            mark_unchecked(env, "state.window",
                           "window start/end 无法解析为 ISO 时间，窗口归属未核验")
        elif ws >= we:
            add_violation(env, "WINDOW_UNDECLARED", target="state.window",
                          expected="window.start < window.end",
                          actual="%s >= %s" % (win.get("start"), win.get("end")),
                          locator="window")

    seen = state.get("seen_ids")
    if not isinstance(seen, list):
        mark_unchecked(env, "state.seen_ids", "seen_ids 非列表，幂等核对受限")
        seen = set()
    else:
        seen = {str(x) for x in seen}

    # ③④⑤ 逐条核验新批次
    batch = fetch.get("records")
    if not isinstance(batch, list):
        fail_command("SCHEMA_INVALID", "fetch.records must be a list",
                     {"path": fetch_path})
    kind_counts = {}
    for i, r in enumerate(batch):
        if not isinstance(r, dict):
            add_violation(env, "RECORD_INVALID", target="fetch.records[%d]" % i,
                          expected="object", actual=type(r).__name__)
            continue
        rid = _rid(r, i)
        kind = r.get("kind")
        # ④ kind 枚举合法
        if kind not in KIND_ENUM:
            add_violation(env, "ALERT_KIND_UNSET", target=rid,
                          expected="/".join(KIND_ENUM),
                          actual=repr(kind), locator="kind")
        else:
            kind_counts[kind] = kind_counts.get(kind, 0) + 1
        # ③ 幂等：水位已见的记录重复出现而未标 duplicate
        if rid in seen and kind != "duplicate":
            add_violation(env, "NOT_IDEMPOTENT", target=rid,
                          expected="seen record re-fetched must be kind=duplicate",
                          actual="kind=%r" % kind, locator="fetch.records",
                          batch_id=fetch.get("batch_id"))
        # ⑤ 批次落在 window 外（若记录带 date）
        if ws is not None and we is not None:
            raw_date = r.get("date")
            if raw_date in (None, ""):
                mark_unchecked(env, "%s.date" % rid,
                               "记录无 date，窗口归属未核验")
            else:
                dt = _parse_dt(raw_date)
                if dt is None:
                    mark_unchecked(env, "%s.date" % rid,
                                   "date %r 无法解析，窗口归属未核验" % raw_date)
                elif not _in_window(dt, ws, we):
                    add_violation(env, "OUT_OF_WINDOW", target=rid,
                                  expected="date within [%s, %s]"
                                           % (win.get("start"), win.get("end")),
                                  actual=str(raw_date), locator="date",
                                  batch_id=fetch.get("batch_id"))

    env["metrics"]["batch_id"] = fetch.get("batch_id")
    env["metrics"]["batch_records"] = len(batch)
    env["metrics"]["kind_counts"] = kind_counts
    env["metrics"]["seen_overlap"] = sum(
        1 for r in batch if isinstance(r, dict) and str(r.get("id")) in seen)
    env["summary"] = "increment: batch %r, %d records, %d violation(s)" % (
        fetch.get("batch_id"), len(batch), len(env["violations"]))
    env["next_actions"].append(
        "对 NOT_IDEMPOTENT：与调度方确认是重抓（补标 kind=duplicate）还是漏更水位（更新 seen_ids）；"
        "对 OUT_OF_WINDOW：核对抓取时窗与 state.window 时区是否一致；"
        "unchecked 项补齐 date/时区后重跑本命令。")
    _write_out(env, ns)


# ================================================================ S3-1 quality

def _find_paper_text(papers_dir, paper_id):
    """在论文目录中定位 paper_id 对应文件并读文本；找不到返回 None。"""
    if not papers_dir or not os.path.isdir(papers_dir):
        return None
    pid = str(paper_id)
    names = [pid + ext for ext in PAPER_EXTS]
    try:
        names += sorted(fn for fn in os.listdir(papers_dir)
                        if fn.startswith(pid) and fn not in names)
    except OSError:
        return None
    for name in names:
        p = os.path.join(papers_dir, name)
        if os.path.isfile(p):
            try:
                with open(p, "rb") as fh:
                    return fh.read().decode("utf-8-sig", errors="replace")
            except OSError:
                return None
    return None


def _quote_in_text(quote, text):
    """逐字命中优先；否则空白折叠后再比（换行/多空格不判编造）。"""
    if quote in text:
        return True
    collapse = lambda s: re.sub(r"\s+", " ", s).strip()  # noqa: E731
    return collapse(quote) in collapse(text)


def cmd_quality(env, ns):
    """研究质量评价：维度受控 / 判定有证据且回查原文 / 偏倚四态 / 分级规则一致。"""
    a_path = _arg(ns, "assessment")
    papers_dir = getattr(ns, "papers", None)
    a = _load_dict(a_path, "assessment")
    _hash_input(env, a_path)
    pid = str(a.get("paper_id") or "(unset)")

    text = _find_paper_text(papers_dir, pid)
    if text is None:
        mark_unchecked(env, "papers:%s" % pid,
                       "论文目录中未找到 paper_id=%r 的文本文件，quote 回查跳过" % pid)

    # ① 维度 ≥4 且来自受控集合
    dims = a.get("dimensions")
    if not isinstance(dims, list) or not dims:
        add_violation(env, "DIMENSION_MISSING", target=pid,
                      expected="dimensions list (>= %d, from %s)"
                               % (MIN_DIMENSIONS, "/".join(DIMENSION_SET)),
                      actual=repr(dims)[:120], locator="dimensions")
        dims = []
    elif len(dims) < MIN_DIMENSIONS:
        add_violation(env, "DIMENSION_MISSING", target=pid,
                      expected=">= %d dimensions" % MIN_DIMENSIONS,
                      actual="%d" % len(dims), locator="dimensions")

    judgments = []
    for i, d in enumerate(dims):
        if not isinstance(d, dict):
            add_violation(env, "DIMENSION_UNKNOWN", target=pid,
                          expected="dimension object", actual=type(d).__name__,
                          locator="dimensions[%d]" % i)
            continue
        name = str(d.get("name") or "dimensions[%d]" % i)
        if d.get("name") not in DIMENSION_SET:
            add_violation(env, "DIMENSION_UNKNOWN", target=pid,
                          expected="/".join(DIMENSION_SET),
                          actual=repr(d.get("name")), locator=name,
                          dimension=name)
        j = d.get("judgment")
        if j not in JUDGMENTS:
            add_violation(env, "JUDGMENT_INVALID", target=pid,
                          expected="/".join(JUDGMENTS), actual=repr(j),
                          locator=name, dimension=name)
        else:
            judgments.append(j)
        # ② judgment 带 evidence.locator+quote 且回查论文原文
        ev = d.get("evidence")
        loc = ev.get("locator") if isinstance(ev, dict) else None
        quote = ev.get("quote") if isinstance(ev, dict) else None
        if not _nonempty(loc) or not _nonempty(quote):
            add_violation(env, "JUDGMENT_NO_EVIDENCE", target=pid,
                          expected="evidence.locator + evidence.quote non-empty",
                          actual=repr(ev)[:120], locator=name, dimension=name)
        elif text is not None and not _quote_in_text(quote, text):
            add_violation(env, "JUDGMENT_NO_EVIDENCE", target=pid,
                          expected="quote verbatim in paper text of %s" % pid,
                          actual=quote[:120], locator=name, dimension=name)

    # ③ bias state 四态之一
    bias = a.get("bias")
    if not isinstance(bias, list) or not bias:
        add_violation(env, "BIAS_STATE_INVALID", target=pid,
                      expected="non-empty bias list", actual=repr(bias)[:120],
                      locator="bias")
        bias = []
    for i, b in enumerate(bias):
        if not isinstance(b, dict):
            add_violation(env, "BIAS_STATE_INVALID", target=pid,
                          expected="bias object", actual=type(b).__name__,
                          locator="bias[%d]" % i)
            continue
        dom = str(b.get("domain") or "bias[%d]" % i)
        if b.get("state") not in BIAS_STATES:
            add_violation(env, "BIAS_STATE_INVALID", target=pid,
                          expected="/".join(BIAS_STATES),
                          actual=repr(b.get("state")), locator=dom, domain=dom)

    # ④ grade_basis 非空 + grade 与维度判定按声明规则汇总一致
    grade = a.get("grade")
    if grade not in GRADES:
        add_violation(env, "GRADE_INCONSISTENT", target=pid,
                      expected="/".join(GRADES), actual=repr(grade),
                      locator="grade")
    if not _nonempty(a.get("grade_basis")):
        add_violation(env, "GRADE_BASIS_MISSING", target=pid,
                      expected="non-empty grade_basis explaining the roll-up",
                      actual=repr(a.get("grade_basis")), locator="grade_basis")
    rule_name = a.get("grading_rule")
    rule = GRADING_RULES.get(rule_name)
    if rule is None:
        add_violation(env, "GRADING_RULE_MISSING", target=pid,
                      expected="grading_rule in %s" % "/".join(sorted(GRADING_RULES)),
                      actual=repr(rule_name), locator="grading_rule")
    elif judgments and grade in GRADES:
        desc, fn = rule
        expected_grade = fn(judgments)
        env["metrics"]["expected_grade"] = expected_grade
        env["metrics"]["grading_rule_applied"] = desc
        if grade != expected_grade:
            add_violation(env, "GRADE_INCONSISTENT", target=pid,
                          expected="grade=%s (rule %s: %s)"
                                   % (expected_grade, rule_name, desc),
                          actual="grade=%s" % grade, locator="grade")
    else:
        mark_unchecked(env, "%s.grade" % pid,
                       "无有效维度判定，grade 一致性未核验")

    env["metrics"]["paper_id"] = pid
    env["metrics"]["n_dimensions"] = len(dims)
    env["metrics"]["n_bias_domains"] = len(bias)
    env["metrics"]["declared_grade"] = grade
    env["summary"] = "quality: %s, %d dimensions, %d bias domains, %d violation(s)" % (
        pid, len(dims), len(bias), len(env["violations"]))
    env["next_actions"].append(
        "对 JUDGMENT_NO_EVIDENCE：回到论文原文补 locator+逐字 quote，无法找到证据的判定弃权并说明；"
        "对 GRADE_INCONSISTENT：按 grading_rule 重算总分级或修改 grading_rule 并说明理由；"
        "若论文文本缺失，先补 papers 目录中的全文文件再重跑。")
    _write_out(env, ns)


# ================================================================ S3-2 patent

def _parse_patent_no(raw):
    """规范为 国别码+序号+种类码（如 US10234567B2）；非法返回 None。"""
    s = re.sub(r"[\s,./\-]", "", str(raw or "").upper())
    m = _PATENT_NO_RE.match(s)
    if not m or m.group(1) not in PATENT_COUNTRIES:
        return None
    return {"normalized": m.group(1) + m.group(2) + (m.group(3) or ""),
            "country": m.group(1), "serial": m.group(2),
            "kind_code": m.group(3) or ""}


def cmd_patent(env, ns):
    """专利记录：号码格式 / 同族归并 / 法律状态来源 / 风险标注 / 状态枚举。"""
    path = _arg(ns, "records")
    recs = _load_list(path, "records")
    _hash_input(env, path)

    status_counts, country_counts = {}, {}
    prio_groups = {}
    for i, r in enumerate(recs):
        if not isinstance(r, dict):
            add_violation(env, "RECORD_INVALID", target="records[%d]" % i,
                          expected="object", actual=type(r).__name__)
            continue
        rid = _rid(r, i)
        # ① publication_number 格式（国别码+序号+种类码）
        pn = _parse_patent_no(r.get("publication_number"))
        if pn is None:
            add_violation(env, "NUMBER_INVALID", target=rid,
                          expected="CC + >=4 digits + optional kind code "
                                   "(e.g. CN123456789A, US10234567B2)",
                          actual=repr(r.get("publication_number")),
                          locator="publication_number")
        else:
            country_counts[pn["country"]] = country_counts.get(pn["country"], 0) + 1
        # ③④⑤ 法律状态来源 / 风险标注 / 状态枚举
        ls = r.get("legal_status")
        if not isinstance(ls, dict):
            add_violation(env, "STATUS_NO_PROVENANCE", target=rid,
                          expected="legal_status object with status/source/query_date",
                          actual=repr(ls)[:120], locator="legal_status")
        else:
            st = ls.get("status")
            if st not in LEGAL_STATUSES:
                add_violation(env, "STATUS_INVALID", target=rid,
                              expected="/".join(LEGAL_STATUSES),
                              actual=repr(st), locator="legal_status.status")
            else:
                status_counts[st] = status_counts.get(st, 0) + 1
            if not _nonempty(ls.get("source")) or not _nonempty(ls.get("query_date")):
                add_violation(env, "STATUS_NO_PROVENANCE", target=rid,
                              expected="legal_status.source + query_date non-empty",
                              actual=repr({k: ls.get(k) for k in ("source", "query_date")}),
                              locator="legal_status")
        risk = r.get("risk")
        if not isinstance(risk, dict) or any(
                risk.get(k) in (None, "") for k in RISK_REQUIRED_KEYS):
            add_violation(env, "RISK_UNGRADED", target=rid,
                          expected="risk.evidence_strength + risk.uncertainty non-empty",
                          actual=repr(risk)[:120], locator="risk")
        # 归集同族核对（②）
        prio = re.sub(r"\s+", "", str(r.get("priority_number") or "").upper())
        if prio:
            prio_groups.setdefault(prio, []).append(r)

    # ② 同 priority_number 的记录 family_id 相同或有说明
    n_unmerged = 0
    for prio, members in sorted(prio_groups.items()):
        if len(members) < 2:
            continue
        fams = {str(m.get("family_id") or "") for m in members}
        explained = all(_nonempty(m.get("family_note")) for m in members)
        if len(fams) > 1 and not explained:
            n_unmerged += 1
            ids = [_rid(m, 0) for m in members]
            add_violation(env, "FAMILY_UNMERGED", target=",".join(ids),
                          expected="same family_id for shared priority %s "
                                   "or per-record family_note explanation" % prio,
                          actual="family_ids: %s" % ",".join(sorted(fams)),
                          locator="priority_number:%s" % prio,
                          priority_number=prio)

    env["metrics"]["records_total"] = len(recs)
    env["metrics"]["status_counts"] = dict(sorted(status_counts.items()))
    env["metrics"]["country_counts"] = dict(sorted(country_counts.items()))
    env["metrics"]["unmerged_priority_groups"] = n_unmerged
    env["summary"] = "patent: %d records, %d unmerged family group(s), %d violation(s)" % (
        len(recs), n_unmerged, len(env["violations"]))
    env["next_actions"].append(
        "对 NUMBER_INVALID：回官方登记核对公开号原文，不得臆造改号；"
        "对 FAMILY_UNMERGED：按优先权核对是否同族，归并 family_id 或为每条记录写 family_note 说明；"
        "对 STATUS_NO_PROVENANCE：补登记来源与查询日期（状态有时效性，注明 query_date）；"
        "对 RISK_UNGRADED：补 evidence_strength 与 uncertainty 两档标注。")
    _write_out(env, ns)
