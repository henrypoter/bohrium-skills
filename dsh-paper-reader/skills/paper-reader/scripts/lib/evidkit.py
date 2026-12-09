#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""evidkit.py — paper-reader P3 复现与知识单元内核（纯 Python 3 标准库）。

子命令（签名固定 cmd_xxx(env, ns)，就地填 env，绝不 finalize/exit）：
  repro      复现清单机检：材料/环境来源、参数 basis 三分类与论文回查、缺失处置、版本建议
  reprodiff  复现结果比较：容差/within 一致性、复现等级一致性、差异分类
  nanopub    断言拆解：复合断言、条件保留、证据逐字绑定（source_line ±3 行）、provenance
  kgcheck    知识图谱核对：实体对齐依据、重复节点、边证据回查、谓词枚举、id 唯一性
  kgquery    图谱查询验证：结果 id 存在性、证据携带、未知关系标记、子图连通性提示

复用来源（已验证提交，逻辑重写为信封内核风格）：
  - competition-p5/dec-reading-q6/scripts/reprokit.py     复现清单/容差比较判定
  - competition-p5/dec-reading-q8/scripts/nanopub_check.py NFKC 规范化 + 逐字回查 + 条件标记
  - competition-p5/dec-reading-q9/scripts/kg_core.py / kg_check.py 标签归一、谓词枚举、证据定位

铁律：
  1. 仅标准库（json/re/os/hashlib/unicodedata）。禁第三方、禁网络。
  2. 绝不裸异常；每条命中带断言 id / 边 id / 行号。
  3. 启发式项（复合断言、相似节点、软件版本建议、连通性）在 metrics.boundary 声明。
  4. env['next_actions'] 写人工接管步骤。
"""
import json
import os
import re
import unicodedata

try:  # 包内引用（readkit 引擎）
    from .envelope import (FigkitError, add_violation, mark_unchecked,
                           fail_command, read_json, bind_artifact, sha256_file)
except ImportError:  # 允许脱离包上下文直接导入
    from envelope import (FigkitError, add_violation, mark_unchecked,
                          fail_command, read_json, bind_artifact, sha256_file)

__all__ = ["cmd_repro", "cmd_reprodiff", "cmd_nanopub", "cmd_kgcheck", "cmd_kgquery"]

MODULE_VERSION = "1.0.0"

# ---------------------------------------------------------------- 受控词表

PARAM_BASIS = ("paper_explicit", "code_inferred", "user_set")
DIFF_KINDS = ("numerical_variation", "methodological")
GRADES = ("reproducible", "partial", "irreproducible")
EVIDENCE_TYPES = ("direct", "indirect")
PREDICATES = ("uses", "compares", "outperforms", "supports",
              "contradicts", "causes", "associates")
PROVENANCE_REQUIRED = ("paper", "authors", "year")

# 复合断言连接词（启发式，见 metrics.boundary）
COMPOUND_MARKERS = ("并且", "同时", "以及", "而且")
# 条件/限定标记（启发式）：原文对应句出现而 conditions 为空 → CONDITION_DROPPED
CONDITION_MARKERS = ("条件下", "当", "若")
# 软件类材料关键词（启发式）：无 version → unchecked 建议
SOFTWARE_HINTS = ("python", "matlab", "cuda", "pytorch", "tensorflow", "linux",
                  "software", "library", "package", "code", "framework",
                  "软件", "代码", "库", "框架")

QUOTE_WINDOW = 3  # nanopub 证据回查：source_line ±3 行


# ================================================================ 基础工具

def _norm(s):
    """NFKC + 全部空白折叠为单空格（复用 nanopub_check.norm_text 口径）。"""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(s or ""))).strip()


def _key(s):
    return _norm(s).casefold()


def _label_key(s):
    """节点 label 归一：NFKC + casefold + 去全部空白与标点（复用 kg_core 口径）。"""
    t = unicodedata.normalize("NFKC", str(s or "")).casefold()
    out = []
    for ch in t:
        cat = unicodedata.category(ch)
        if cat.startswith(("P", "S", "Z", "C")):
            continue
        out.append(ch)
    return "".join(out)


def _read_text(path, what):
    if not path:
        fail_command("ARG_MISSING", "missing required argument for %s" % what, {"field": what})
    if not os.path.isfile(path):
        fail_command("INPUT_NOT_FOUND", "%s does not exist" % path,
                     {"path": path, "field": what})
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (path, exc), {"path": path})
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        fail_command("ENCODING_UNKNOWN", "%s is not valid UTF-8" % path, {"path": path})


def _load_json_arg(path, what):
    if not path:
        fail_command("ARG_MISSING", "missing required argument for %s" % what, {"field": what})
    data = read_json(path)  # envelope.read_json：缺文件/坏 JSON → FigkitError
    return data


def _write_out(env, ns):
    """--out 指定时把 env 快照 JSON 写盘并 bind_artifact（自实现，不经 dispatcher）。"""
    out = getattr(ns, "out", None)
    if not out:
        return None
    ap = os.path.abspath(out)
    d = os.path.dirname(ap)
    if d:
        os.makedirs(d, exist_ok=True)
    snapshot = {k: env.get(k) for k in
                ("tool", "command", "version", "status", "summary",
                 "metrics", "violations", "unchecked", "next_actions")}
    try:
        with open(ap, "w", encoding="utf-8") as fh:
            json.dump(snapshot, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write %s: %s" % (ap, exc), {"path": ap})
    bind_artifact(env, ap)
    return ap


def _boundary(env, note):
    env["metrics"].setdefault("boundary", [])
    if note not in env["metrics"]["boundary"]:
        env["metrics"]["boundary"].append(note)


def _to_float(v):
    """尽力转浮点；失败返回 None（不静默置零）。"""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def _quote_near_lines(lines, quote, source_line, window=QUOTE_WINDOW):
    """quote 在 source_line（1-based）±window 行内逐字回查。

    返回 True/False；source_line 不可解析时返回 None（调用方退回全文回查并记 unchecked）。
    比较两侧都做 NFKC+空白折叠（与 nanopub_check 的规范化口径一致）。
    """
    try:
        ln = int(source_line)
    except (TypeError, ValueError):
        return None
    if ln < 1 or ln > len(lines):
        return None
    lo = max(0, ln - 1 - window)
    hi = min(len(lines), ln + window)
    seg = _key(" ".join(lines[lo:hi]))
    return _key(quote) in seg


def _find_line(lines, quote):
    """返回 quote 逐字命中的首个 1-based 行号；未命中返回 None。"""
    kq = _key(quote)
    if not kq:
        return None
    for i, line in enumerate(lines, 1):
        if kq in _key(line):
            return i
    return None


def _has_condition_marker(text):
    return any(m in text for m in CONDITION_MARKERS)


def _empty_conditions(cond):
    if cond is None:
        return True
    if isinstance(cond, (dict, list, str)):
        return len(cond) == 0 or (isinstance(cond, str) and not cond.strip())
    return False


# ================================================================ repro

def cmd_repro(env, ns):
    """复现清单机检：来源追溯 / 参数 basis / 缺失处置 / 版本建议。"""
    data = _load_json_arg(getattr(ns, "checklist", None), "checklist")
    if not isinstance(data, dict):
        fail_command("SCHEMA_INVALID", "checklist JSON must be an object", {})
    paper_path = getattr(ns, "paper", None)
    paper_text = _read_text(paper_path, "paper") if paper_path else ""
    paper_flat = _key(paper_text)
    paper_lines = paper_text.splitlines()

    _boundary(env, "软件类材料判定为关键词启发式（%s）；无 version 仅记 unchecked 建议"
              % "/".join(SOFTWARE_HINTS[:6]))
    _boundary(env, "paper_explicit 参数回查为 NFKC+空白折叠后的逐字匹配；"
                   "数值写法差异（0.001 vs 1e-3）判不回查命中")

    n_mat, n_env, n_par = 0, 0, 0

    # ---- ① 材料/环境来源 ----
    materials = data.get("materials") or []
    if not isinstance(materials, list):
        fail_command("SCHEMA_INVALID", "checklist.materials must be a list", {})
    for i, it in enumerate(materials):
        if not isinstance(it, dict):
            add_violation(env, "ITEM_NO_SOURCE", target="materials[%d]" % i,
                          expected="object with item/source/status", actual=type(it).__name__)
            continue
        n_mat += 1
        name = str(it.get("item", "materials[%d]" % i))
        if not _norm(it.get("source", "")):
            add_violation(env, "ITEM_NO_SOURCE", target=name,
                          expected="non-empty source locator",
                          actual=repr(it.get("source")),
                          locator="materials[%d]" % i)
        # ③ 缺失处置说明
        status = str(it.get("status", "")).strip()
        if status == "missing":
            if not _norm(it.get("note", "")):
                add_violation(env, "MISSING_UNMARKED", target=name,
                              expected="missing item carries a non-empty note (处置说明)",
                              actual="note empty", locator="materials[%d]" % i)
        elif status != "present":
            add_violation(env, "STATUS_INVALID", target=name,
                          expected="status in present|missing", actual=status,
                          locator="materials[%d]" % i)
        # ④ 软件类版本建议（unchecked 级，启发式）
        if not _norm(it.get("version", "")) and any(
                h in _key(name) for h in SOFTWARE_HINTS):
            mark_unchecked(env, name,
                           "软件/代码类材料未登记 version（启发式判定）；建议补具体版本号")

    enviro = data.get("environment") or []
    if not isinstance(enviro, list):
        fail_command("SCHEMA_INVALID", "checklist.environment must be a list", {})
    for i, e in enumerate(enviro):
        if not isinstance(e, dict):
            add_violation(env, "ITEM_NO_SOURCE", target="environment[%d]" % i,
                          expected="object with key/value/source", actual=type(e).__name__)
            continue
        n_env += 1
        key = str(e.get("key", "environment[%d]" % i))
        if not _norm(e.get("source", "")):
            add_violation(env, "ITEM_NO_SOURCE", target=key,
                          expected="non-empty source locator",
                          actual=repr(e.get("source")),
                          locator="environment[%d]" % i)

    # ---- ② 参数 basis 与论文回查 ----
    params = data.get("params") or []
    if not isinstance(params, list):
        fail_command("SCHEMA_INVALID", "checklist.params must be a list", {})
    basis_counts = {b: 0 for b in PARAM_BASIS}
    for i, p in enumerate(params):
        if not isinstance(p, dict):
            add_violation(env, "PARAM_BASIS_MISSING", target="params[%d]" % i,
                          expected="object with name/value/basis", actual=type(p).__name__)
            continue
        n_par += 1
        pname = str(p.get("name", "params[%d]" % i))
        basis = p.get("basis")
        if basis not in PARAM_BASIS:
            add_violation(env, "PARAM_BASIS_MISSING", target=pname,
                          expected="basis in %s" % "/".join(PARAM_BASIS),
                          actual=repr(basis), locator="params[%d]" % i)
            continue
        basis_counts[basis] += 1
        if basis != "paper_explicit":
            continue
        value = _norm(p.get("value", ""))
        if not value:
            add_violation(env, "PARAM_BASIS_NOT_IN_SOURCE", target=pname,
                          expected="non-empty value for paper_explicit param",
                          actual="value empty", locator="params[%d]" % i)
            continue
        src = _norm(p.get("source", ""))
        if not paper_flat:
            mark_unchecked(env, pname, "未提供 --paper，paper_explicit 参数无法回查")
            continue
        if src:
            line_no = _find_line(paper_lines, src)
            if line_no is None:
                add_violation(env, "PARAM_BASIS_NOT_IN_SOURCE", target=pname,
                              expected="source line locatable in paper",
                              actual="source %r not found" % src[:80],
                              locator="params[%d]" % i)
                continue
            near = _quote_near_lines(paper_lines, value, line_no, window=1)
            if near is not True:
                add_violation(env, "PARAM_BASIS_NOT_IN_SOURCE", target=pname,
                              expected="value %r on/near the source line (paper line %d)"
                                       % (value, line_no),
                              actual="value absent from source line",
                              locator="params[%d]" % i)
        else:
            if _key(value) not in paper_flat:
                add_violation(env, "PARAM_BASIS_NOT_IN_SOURCE", target=pname,
                              expected="value %r verbatim in paper (full-text fallback)"
                                       % value,
                              actual="not found", locator="params[%d]" % i)
            else:
                mark_unchecked(env, pname,
                               "paper_explicit 参数缺 source 定位行；仅在全文范围回查到该值")

    env["metrics"]["repro"] = {
        "materials": n_mat, "environment": n_env, "params": n_par,
        "param_basis_counts": basis_counts,
        "paper_provided": bool(paper_flat),
        "checklist_sha256": sha256_file(ns.checklist),
    }
    env["next_actions"] += [
        "ITEM_NO_SOURCE：回到论文/仓库补 source 定位，不得凭记忆填写",
        "PARAM_BASIS_NOT_IN_SOURCE：核对参数值是否真出自论文；否则把 basis 改为 code_inferred/user_set 并写明出处",
        "MISSING_UNMARKED：为缺失材料补 note 说明处置（替代方案/联系作者/放弃哪一步）",
    ]
    env["summary"] = "repro: %d materials / %d env / %d params checked, %d violation(s)" % (
        n_mat, n_env, n_par, len(env["violations"]))
    _write_out(env, ns)


# ================================================================ reprodiff

def cmd_reprodiff(env, ns):
    """复现结果比较机检：within 与容差一致性、等级一致性、差异分类。"""
    data = _load_json_arg(getattr(ns, "report", None), "report")
    if not isinstance(data, dict):
        fail_command("SCHEMA_INVALID", "report JSON must be an object", {})
    comps = data.get("comparisons") or []
    if not isinstance(comps, list):
        fail_command("SCHEMA_INVALID", "report.comparisons must be a list", {})

    _boundary(env, "容差按绝对差 |paper-repro|<=tolerance 判定；"
                   "非数值比较记 unchecked，不参与等级推算")

    n_within_true, n_decidable = 0, 0
    for i, c in enumerate(comps):
        if not isinstance(c, dict):
            add_violation(env, "TOLERANCE_MISSING", target="comparisons[%d]" % i,
                          expected="object with metric/paper_value/repro_value/tolerance/within",
                          actual=type(c).__name__)
            continue
        metric = str(c.get("metric", "comparisons[%d]" % i))
        tol = _to_float(c.get("tolerance"))
        if tol is None:
            add_violation(env, "TOLERANCE_MISSING", target=metric,
                          expected="numeric tolerance declared before comparison",
                          actual=repr(c.get("tolerance")), locator="comparisons[%d]" % i)
            continue
        pv, rv = _to_float(c.get("paper_value")), _to_float(c.get("repro_value"))
        if pv is None or rv is None:
            mark_unchecked(env, metric, "paper_value/repro_value 非数值，within 无法机检")
            continue
        n_decidable += 1
        computed = abs(pv - rv) <= tol
        declared = c.get("within")
        if not isinstance(declared, bool):
            add_violation(env, "WITHIN_MISMATCH", target=metric,
                          expected="within is a bool", actual=repr(declared),
                          locator="comparisons[%d]" % i)
            continue
        if declared != computed:
            add_violation(env, "WITHIN_MISMATCH", target=metric,
                          expected="within=%s (|%r-%r|=%g vs tolerance %g)"
                                   % (computed, c.get("paper_value"), c.get("repro_value"),
                                      abs(pv - rv), tol),
                          actual="within=%s" % declared, locator="comparisons[%d]" % i)
        if computed:
            n_within_true += 1
        else:
            # 超容差的比较须区分差异性质
            if c.get("diff_kind") not in DIFF_KINDS:
                add_violation(env, "DIFF_KIND_MISSING", target=metric,
                              expected="diff_kind in %s" % "/".join(DIFF_KINDS),
                              actual=repr(c.get("diff_kind")),
                              locator="comparisons[%d]" % i)

    # ② 等级一致性
    grade = data.get("grade")
    if grade not in GRADES:
        add_violation(env, "GRADE_INCONSISTENT", target="grade",
                      expected="grade in %s" % "/".join(GRADES), actual=repr(grade))
    elif n_decidable == 0:
        mark_unchecked(env, "grade", "无可判定比较，等级一致性无法机检")
    else:
        if n_within_true == n_decidable:
            expected_grade = "reproducible"
        elif n_within_true == 0:
            expected_grade = "irreproducible"
        else:
            expected_grade = "partial"
        if grade != expected_grade:
            add_violation(env, "GRADE_INCONSISTENT", target="grade",
                          expected="%s (%d/%d comparisons within tolerance)"
                                   % (expected_grade, n_within_true, n_decidable),
                          actual=grade)

    # ③ 等级依据
    if not _norm(data.get("grade_basis", "")):
        add_violation(env, "GRADE_NO_BASIS", target="grade_basis",
                      expected="non-empty justification of the grade",
                      actual=repr(data.get("grade_basis")))

    env["metrics"]["reprodiff"] = {
        "comparisons": len(comps), "decidable": n_decidable,
        "within_true": n_within_true,
        "grade_declared": grade,
        "report_sha256": sha256_file(ns.report),
    }
    env["next_actions"] += [
        "WITHIN_MISMATCH：以 |paper-repro|<=tolerance 重算 within，勿手填",
        "GRADE_INCONSISTENT：按 全within=reproducible / 部分=partial / 全不=irreproducible 重判等级",
        "DIFF_KIND_MISSING：超容差比较须人工归因 numerical_variation（统计波动）或 methodological（方法学差异）",
    ]
    env["summary"] = "reprodiff: %d comparisons (%d decidable), grade=%s, %d violation(s)" % (
        len(comps), n_decidable, grade, len(env["violations"]))
    _write_out(env, ns)


# ================================================================ nanopub

def _is_compound(text):
    """复合断言启发式：连接词两侧各有非平凡论断（≥4 字符）。"""
    for m in COMPOUND_MARKERS:
        pos = text.find(m)
        while pos >= 0:
            left, right = text[:pos].strip("，,；; "), text[pos + len(m):].strip("，,；; ")
            if len(left) >= 4 and len(right) >= 4:
                return m
            pos = text.find(m, pos + 1)
    return None


def cmd_nanopub(env, ns):
    """断言拆解与证据绑定机检：单一断言 / 条件保留 / 证据逐字 / provenance。"""
    assertions = _load_json_arg(getattr(ns, "assertions", None), "assertions")
    if isinstance(assertions, dict):  # 兼容 {"assertions": [...]} 包装
        assertions = assertions.get("assertions") or []
    if not isinstance(assertions, list):
        fail_command("SCHEMA_INVALID", "assertions JSON must be a list", {})
    src_path = getattr(ns, "source", None)
    src_text = _read_text(src_path, "source") if src_path else ""
    src_lines = src_text.splitlines()

    _boundary(env, "复合断言为连接词启发式（%s，两侧≥4字符）；误报须人工裁决"
              % "/".join(COMPOUND_MARKERS))
    _boundary(env, "条件保留为标记启发式（%s）；回查窗口 source_line ±%d 行，NFKC+空白折叠逐字"
              % ("/".join(CONDITION_MARKERS), QUOTE_WINDOW))

    n = 0
    for idx, a in enumerate(assertions):
        if not isinstance(a, dict):
            add_violation(env, "EVIDENCE_MISSING", target="assertions[%d]" % idx,
                          expected="assertion object", actual=type(a).__name__)
            continue
        aid = str(a.get("id", "assertions[%d]" % idx))
        n += 1
        text = str(a.get("text") or "")

        # ① 单一断言（启发式）
        marker = _is_compound(text)
        if marker:
            add_violation(env, "COMPOUND_ASSERTION", target=aid,
                          expected="single verifiable assertion",
                          actual="compound marker %r joins two claims" % marker,
                          heuristic=True)

        # 证据收集（条件保留与证据绑定共用定位结果）
        evidence = a.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            add_violation(env, "EVIDENCE_MISSING", target=aid,
                          expected="non-empty evidence list",
                          actual=repr(evidence))
            evidence = []

        located_lines = []
        for j, e in enumerate(evidence):
            if not isinstance(e, dict):
                add_violation(env, "EVIDENCE_MISSING", target=aid,
                              expected="evidence entry object", actual=type(e).__name__,
                              locator="evidence[%d]" % j)
                continue
            # direct/indirect 标记齐全
            if e.get("type") not in EVIDENCE_TYPES:
                add_violation(env, "EVIDENCE_TYPE_MISSING", target=aid,
                              expected="type in direct|indirect", actual=repr(e.get("type")),
                              locator="evidence[%d]" % j)
            quote = e.get("quote")
            if not _norm(quote or ""):
                add_violation(env, "EVIDENCE_MISSING", target=aid,
                              expected="non-empty verbatim quote", actual=repr(quote),
                              locator="evidence[%d]" % j)
                continue
            if not src_lines:
                mark_unchecked(env, "%s evidence[%d]" % (aid, j),
                               "未提供 --source，证据无法逐字回查")
                continue
            near = _quote_near_lines(src_lines, quote, e.get("source_line"))
            if near is True:
                located_lines.append(int(e.get("source_line")))
            elif near is False:
                # 定位行有效但引文不在 ±3 行窗口：再查全文以区分"行号错"与"引文伪造"
                whole = _find_line(src_lines, quote)
                add_violation(env, "EVIDENCE_NOT_IN_SOURCE", target=aid,
                              expected="quote verbatim within ±%d lines of source_line %s"
                                       % (QUOTE_WINDOW, e.get("source_line")),
                              actual=("quote found at line %d instead" % whole) if whole
                              else "quote not found anywhere in source",
                              locator="evidence[%d]" % j)
                if whole:
                    located_lines.append(whole)
            else:  # source_line 不可解析 → 全文退回
                whole = _find_line(src_lines, quote)
                if whole is None:
                    add_violation(env, "EVIDENCE_NOT_IN_SOURCE", target=aid,
                                  expected="quote verbatim in source",
                                  actual="not found; source_line %r unparsable"
                                         % repr(e.get("source_line")),
                                  locator="evidence[%d]" % j)
                else:
                    located_lines.append(whole)
                    mark_unchecked(env, "%s evidence[%d]" % (aid, j),
                                   "source_line 不可解析；引文全文命中于第 %d 行，定位未验证" % whole)

        # ② 条件保留：原文对应句含条件标记但 conditions 为空
        if _empty_conditions(a.get("conditions")) and located_lines:
            for ln in located_lines:
                if 1 <= ln <= len(src_lines) and _has_condition_marker(src_lines[ln - 1]):
                    add_violation(env, "CONDITION_DROPPED", target=aid,
                                  expected="conditions carried from source sentence",
                                  actual="source line %d has condition marker but conditions empty"
                                         % ln,
                                  locator="line %d" % ln)
                    break

        # ④ provenance 必填
        prov = a.get("provenance")
        if not isinstance(prov, dict):
            add_violation(env, "PROVENANCE_INCOMPLETE", target=aid,
                          expected="provenance object with %s" % "/".join(PROVENANCE_REQUIRED),
                          actual=repr(prov))
        else:
            missing = [f for f in PROVENANCE_REQUIRED
                       if prov.get(f) in (None, "", [])]
            if missing:
                add_violation(env, "PROVENANCE_INCOMPLETE", target=aid,
                              expected="provenance fields %s non-empty"
                                       % "/".join(PROVENANCE_REQUIRED),
                              actual="missing/empty: %s" % ",".join(missing))

    env["metrics"]["nanopub"] = {
        "assertions": n, "source_provided": bool(src_lines),
        "assertions_sha256": sha256_file(ns.assertions),
    }
    env["next_actions"] += [
        "COMPOUND_ASSERTION：按连接词拆成各自可判真假的单一断言；确属单断言时人工复核并在 note 说明",
        "CONDITION_DROPPED：把原文条件（温度/剂量/人群等限定）写回 conditions 字段",
        "EVIDENCE_NOT_IN_SOURCE：回原文复制逐字句；找不到就删除该引文并标 unsupported，不得改写",
    ]
    env["summary"] = "nanopub: %d assertions checked, %d violation(s)" % (
        n, len(env["violations"]))
    _write_out(env, ns)


# ================================================================ kgcheck

def _resolve_paper_file(papers_dir, name):
    """在论文目录中解析 evidence.paper → 实际文件路径。"""
    if not papers_dir or not name:
        return None
    for cand in (str(name), str(name) + ".txt", str(name) + ".md"):
        p = os.path.join(papers_dir, cand)
        if os.path.isfile(p):
            return p
    return None


def _check_graph_evidence(env, owner_kind, owner_id, evidence, papers_dir, paper_cache):
    """边/节点证据回查。返回有效证据条数。"""
    ok = 0
    for j, e in enumerate(evidence):
        if not isinstance(e, dict) or not _norm(e.get("quote", "")):
            add_violation(env, "EVIDENCE_LOCATOR_INVALID", target=owner_id,
                          expected="evidence entry with non-empty quote",
                          actual=repr(e)[:120],
                          locator="%s evidence[%d]" % (owner_kind, j))
            continue
        pf = _resolve_paper_file(papers_dir, e.get("paper"))
        if pf is None:
            mark_unchecked(env, "%s evidence[%d]" % (owner_id, j),
                           "论文文件 %r 在 --papers 目录中不存在，无法回查"
                           % repr(e.get("paper")))
            continue
        if pf not in paper_cache:
            paper_cache[pf] = _read_text(pf, "papers").splitlines()
        lines = paper_cache[pf]
        locator = e.get("locator")
        near = _quote_near_lines(lines, e["quote"], locator, window=2)
        if near is True:
            ok += 1
            continue
        whole = _find_line(lines, e["quote"])
        if near is False and whole is not None:
            add_violation(env, "EVIDENCE_LOCATOR_INVALID", target=owner_id,
                          expected="quote near locator %r in %s"
                                   % (locator, os.path.basename(pf)),
                          actual="quote found at line %d instead" % whole,
                          locator="%s evidence[%d]" % (owner_kind, j))
        elif whole is None:
            add_violation(env, "EVIDENCE_LOCATOR_INVALID", target=owner_id,
                          expected="quote verbatim in %s" % os.path.basename(pf),
                          actual="quote not found",
                          locator="%s evidence[%d]" % (owner_kind, j))
        else:
            # locator 不可解析但全文命中：定位不可验证
            ok += 1
            mark_unchecked(env, "%s evidence[%d]" % (owner_id, j),
                           "locator %r 不可解析；引文全文命中于第 %d 行"
                           % (repr(locator), whole))
    return ok


def cmd_kgcheck(env, ns):
    """知识图谱核对：实体对齐 / 边证据 / 谓词枚举 / id 唯一性。"""
    graph = _load_json_arg(getattr(ns, "graph", None), "graph")
    if not isinstance(graph, dict):
        fail_command("SCHEMA_INVALID", "graph JSON must be an object", {})
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    if not isinstance(nodes, list) or not isinstance(edges, list):
        fail_command("SCHEMA_INVALID", "graph.nodes / graph.edges must be lists", {})
    papers_dir = getattr(ns, "papers", None)
    if papers_dir and not os.path.isdir(papers_dir):
        fail_command("INPUT_NOT_FOUND", "papers dir %s does not exist" % papers_dir,
                     {"path": papers_dir})

    _boundary(env, "重复节点为 label 归一（NFKC+casefold+去空白标点）相等启发式；"
                   "可能误并同形异义实体，须人工裁决")
    _boundary(env, "ALIAS_NO_BASIS 为 unchecked 级提示，不单独判 violation")

    paper_cache = {}
    seen_ids = {}
    label_seen = {}

    # ---- 节点 ----
    n_nodes = 0
    for i, nd in enumerate(nodes):
        if not isinstance(nd, dict):
            add_violation(env, "ID_DUPLICATE", target="nodes[%d]" % i,
                          expected="node object", actual=type(nd).__name__)
            continue
        n_nodes += 1
        nid = str(nd.get("id", "nodes[%d]" % i))
        # ③ id 唯一性
        if nid in seen_ids:
            add_violation(env, "ID_DUPLICATE", target=nid,
                          expected="unique node/edge id",
                          actual="already used by %s" % seen_ids[nid],
                          locator="nodes[%d]" % i)
        else:
            seen_ids[nid] = "nodes[%d]" % i
        # ① 实体对齐：aliases 非空须给 align_basis 或 evidence（unchecked 级）
        aliases = nd.get("aliases") or []
        if aliases and not _norm(nd.get("align_basis", "")) and not nd.get("evidence"):
            mark_unchecked(env, nid,
                           "aliases 非空但无 align_basis/evidence；人工确认别名对齐依据")
        # 重复节点（归一 label 相等）
        lk = _label_key(nd.get("label", ""))
        if lk:
            if lk in label_seen:
                add_violation(env, "DUPLICATE_NODE", target=nid,
                              expected="merged node (labels identical after normalization)",
                              actual="duplicates node %s (label %r)"
                                     % (label_seen[lk], nd.get("label")),
                              locator="nodes[%d]" % i, heuristic=True)
            else:
                label_seen[lk] = nid

    # ---- 边 ----
    n_edges = 0
    for i, ed in enumerate(edges):
        if not isinstance(ed, dict):
            add_violation(env, "EDGE_NO_EVIDENCE", target="edges[%d]" % i,
                          expected="edge object", actual=type(ed).__name__)
            continue
        n_edges += 1
        eid = str(ed.get("id", "edges[%d]" % i))
        if eid in seen_ids:
            add_violation(env, "ID_DUPLICATE", target=eid,
                          expected="unique node/edge id",
                          actual="already used by %s" % seen_ids[eid],
                          locator="edges[%d]" % i)
        else:
            seen_ids[eid] = "edges[%d]" % i
        # 谓词枚举
        pred = ed.get("predicate")
        if pred not in PREDICATES:
            add_violation(env, "PREDICATE_UNKNOWN", target=eid,
                          expected="predicate in %s" % "/".join(PREDICATES),
                          actual=repr(pred), locator="edges[%d]" % i)
        # 端点存在性（unchecked 提示）
        for role in ("subject", "object"):
            ep = ed.get(role)
            if ep is not None and str(ep) not in seen_ids \
                    and not any(str(nd.get("id")) == str(ep)
                                for nd in nodes if isinstance(nd, dict)):
                mark_unchecked(env, eid, "边端点 %s=%r 不在节点表中" % (role, ep))
        # ② 边证据
        evidence = ed.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            add_violation(env, "EDGE_NO_EVIDENCE", target=eid,
                          expected="non-empty evidence list", actual=repr(evidence),
                          locator="edges[%d]" % i)
            continue
        _check_graph_evidence(env, "edge", eid, evidence, papers_dir, paper_cache)

    # 节点 evidence 也回查（有则校验，无则跳过——节点证据非强制）
    for i, nd in enumerate(nodes):
        if isinstance(nd, dict) and nd.get("evidence"):
            _check_graph_evidence(env, "node", str(nd.get("id", "nodes[%d]" % i)),
                                  nd["evidence"], papers_dir, paper_cache)

    env["metrics"]["kgcheck"] = {
        "nodes": n_nodes, "edges": n_edges,
        "papers_dir": papers_dir, "papers_read": sorted(paper_cache),
        "graph_sha256": sha256_file(ns.graph),
    }
    env["next_actions"] += [
        "DUPLICATE_NODE：人工确认是否同一实体；是则合并节点并保留全部 evidence",
        "EDGE_NO_EVIDENCE：回原文为每条边找最小充分引文；找不到就删边，不得保留空证据",
        "EVIDENCE_LOCATOR_INVALID：按提示的真实行号修正 locator，或重新复制逐字引文",
    ]
    env["summary"] = "kgcheck: %d nodes / %d edges checked, %d violation(s)" % (
        n_nodes, n_edges, len(env["violations"]))
    _write_out(env, ns)


# ================================================================ kgquery

def cmd_kgquery(env, ns):
    """图谱查询结果验证：id 存在性 / 证据携带 / 未知关系 / 连通性提示。"""
    graph = _load_json_arg(getattr(ns, "graph", None), "graph")
    query = _load_json_arg(getattr(ns, "query", None), "query")
    if not isinstance(graph, dict) or not isinstance(query, dict):
        fail_command("SCHEMA_INVALID", "graph and query JSON must be objects", {})
    node_ids = {str(nd.get("id")) for nd in (graph.get("nodes") or [])
                if isinstance(nd, dict)}
    edge_map = {str(ed.get("id")): ed for ed in (graph.get("edges") or [])
                if isinstance(ed, dict)}

    _boundary(env, "结果子图连通性为无向 BFS 启发式提示（unchecked 级），不构成违例")

    result = query.get("result") or {}
    res_nodes = [str(x) for x in (result.get("nodes") or [])]
    res_edges = [str(x) for x in (result.get("edges") or [])]

    # ① 结果 id 存在性
    for rid in res_nodes:
        if rid not in node_ids:
            add_violation(env, "RESULT_NOT_IN_GRAPH", target=rid,
                          expected="node id present in graph",
                          actual="not in graph.nodes", locator="result.nodes")
    for rid in res_edges:
        if rid not in edge_map:
            add_violation(env, "RESULT_NOT_IN_GRAPH", target=rid,
                          expected="edge id present in graph",
                          actual="not in graph.edges", locator="result.edges")

    # ② 结果带证据
    if not query.get("evidence"):
        add_violation(env, "RESULT_NO_EVIDENCE", target="query.evidence",
                      expected="non-empty evidence list supporting the result",
                      actual=repr(query.get("evidence")))

    # ③ 未知关系标记
    unknowns = query.get("unknowns") or []
    for j, u in enumerate(unknowns):
        if not isinstance(u, dict) or not _norm(u.get("relation", "")) \
                or not _norm(u.get("reason", "")):
            add_violation(env, "UNKNOWN_UNMARKED", target="unknowns[%d]" % j,
                          expected="unknown entry with non-empty relation and reason",
                          actual=repr(u)[:120])
    if query.get("expect_unknown") is True and not unknowns:
        add_violation(env, "UNKNOWN_UNMARKED", target="query",
                      expected="unknowns listing undecidable relations with reasons",
                      actual="expect_unknown=true but unknowns empty")

    # ④ 结果子图连通性提示（unchecked）
    valid_nodes = [r for r in res_nodes if r in node_ids]
    valid_edges = [edge_map[r] for r in res_edges if r in edge_map]
    if len(valid_nodes) > 1:
        adj = {r: set() for r in valid_nodes}
        for ed in valid_edges:
            s, o = str(ed.get("subject")), str(ed.get("object"))
            if s in adj and o in adj:
                adj[s].add(o)
                adj[o].add(s)
        seen = set()
        stack = [valid_nodes[0]]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(adj[cur] - seen)
        unreached = [r for r in valid_nodes if r not in seen]
        if unreached:
            mark_unchecked(env, "result subgraph",
                           "结果子图不连通：节点 %s 与主连通分量无结果边相连；"
                           "人工确认是否漏边或结果过宽" % ",".join(unreached))

    env["metrics"]["kgquery"] = {
        "question": query.get("question"),
        "result_nodes": len(res_nodes), "result_edges": len(res_edges),
        "unknowns": len(unknowns),
        "graph_sha256": sha256_file(ns.graph),
        "query_sha256": sha256_file(ns.query),
    }
    env["next_actions"] += [
        "RESULT_NOT_IN_GRAPH：结果 id 必须来自图谱；人工核对是否笔误或图谱缺节点",
        "RESULT_NO_EVIDENCE：为查询结果附图谱中的 evidence 引用",
        "UNKNOWN_UNMARKED：无法确定的关系显式列入 unknowns 并给 reason，不得静默省略",
    ]
    env["summary"] = "kgquery: %d nodes / %d edges in result, %d violation(s)" % (
        len(res_nodes), len(res_edges), len(env["violations"]))
    _write_out(env, ns)
