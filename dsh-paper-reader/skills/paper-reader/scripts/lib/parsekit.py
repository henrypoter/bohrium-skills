#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""parsekit.py — paper-reader P1 解析与结构内核（纯 Python 3 标准库）。

三个命令（签名固定 (env, ns)，就地填 env，绝不 finalize/exit）：

  cmd_parse   解析结果 vs 原文：章节层级完整性（LEVEL_BROKEN / SECTION_MISSING）、
              行号回链（SOURCE_LINE_MISMATCH）、串栏候选（COLUMN_MIX，启发式→unchecked）、
              页眉页脚残留（HEADER_RESIDUE）。
  cmd_formula 公式核验：编号连续性（EQ_NUMBER_GAP / EQ_NUMBER_DUP）、
              变量定义（VAR_UNDEFINED / VAR_DEFINITION_NOT_IN_SOURCE）、
              --numeric 代入验算（NUMERIC_MISMATCH / MAGNITUDE_ERROR）。
  cmd_chart   图表核验：数据点越界（POINT_OUT_OF_RANGE）、统计声明回查
              （STAT_MISMATCH）、子图引用（SUBFIG_ORPHAN / SUBFIG_UNREFERENCED→unchecked）。

数值代入契约（铁律 1）：不在本模块解析 LaTeX；numeric_check 必须自带
  "expression": "<python expr>"，其中符号名取自 substitutions 的键，
  求值命名空间仅限 {abs, min, max, sqrt, log, exp, pi}，且 __builtins__={}。
没有 expression 的 numeric_check 一律记 unchecked，绝不猜语义。

复用来源（competition-p5 已验证提交，只取思路与口径，代码重写）：
  - dec-reading-q1 check_result.py：规范化子串回查原文、结构覆盖键、
    limits/unreported 声明豁免的思路 → 本模块 _norm/_overlap/必备章节判定。
  - dec-reading-q5 verify.py run_num：substitute→compare 管线、rel_err/rtol、
    magnitude_ratio 口径 → 本模块 _check_numeric（改用受限 eval 而非 ast 白名单，
    契约写明 expression 字段）。
  - dec-reading-q5 formula_parse.py：公式 id/符号清单 JSON 契约 → variables 结构。
  - dec-reading-q2 chart_tool.py：finite_number 有限数校验、declared 口径
    （声明范围之外即违规，不自动扩标定）→ 本模块 _check_points。
"""
import json
import math
import os
import re

try:  # 包内引用（readkit 引擎）
    from .envelope import (FigkitError, add_violation, mark_unchecked,  # noqa: F401
                           fail_command, read_json, bind_artifact, sha256_file)
except ImportError:  # 允许脱离包上下文直接导入自测
    from envelope import (FigkitError, add_violation, mark_unchecked,  # noqa: F401
                          fail_command, read_json, bind_artifact, sha256_file)

__all__ = ["cmd_parse", "cmd_formula", "cmd_chart"]

# 行号回链/串栏判定的词面重叠阈值（题面口径，勿随意调）。
OVERLAP_OK = 0.5
OVERLAP_COLUMN_MIX = 0.3
# 页眉页脚残留：同一短行出现次数阈值与长度上限。
HEADER_MIN_COUNT = 3
HEADER_MAX_LEN = 40
# numeric 验算的受限命名空间（契约，见模块 docstring）。
SAFE_NAMESPACE = {"abs": abs, "min": min, "max": max,
                  "sqrt": math.sqrt, "log": math.log, "exp": math.exp,
                  "pi": math.pi}
DEFAULT_TOLERANCE = 0.01
MAGNITUDE_RATIO = 10.0
DEFINED_AT_TYPES = ("explicit", "context", "common")

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+|[一-鿿]")
_ABSTRACT_RE = re.compile(r"abstract|摘要", re.I)
_REF_RE = re.compile(r"references|bibliography|参考文献|引文", re.I)
_SUBFIG_REF_RE = re.compile(r"[\(（]([a-zA-Z])[\)）]")


# ================================================================ 基础工具

def _norm(s):
    """空白规范化（复用 check_result.py 的 norm 口径）。"""
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _tokens(text):
    """词面 token：英文/数字按词，CJK 按字（小写化）。"""
    return [t.lower() for t in _TOKEN_RE.findall(text or "")]


def _overlap(par_text, line_text):
    """段落词面 token 在原文行中的命中率：|命中| / |段落 token|。"""
    pt = _tokens(par_text)
    if not pt:
        return 1.0 if not _tokens(line_text) else 0.0
    lt = set(_tokens(line_text))
    return sum(1 for t in pt if t in lt) / float(len(pt))


def _read_lines(path, what="source"):
    if not path or not os.path.exists(path):
        fail_command("INPUT_NOT_FOUND", "%s does not exist" % path,
                     {"path": path, "role": what})
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (path, exc),
                     {"path": path})
    try:
        return raw.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        fail_command("ENCODING_UNKNOWN", "%s is not valid UTF-8" % path,
                     {"path": path})


def _pick(ns, primary, secondary):
    """选项优先，positional paths 兜底；缺则 USAGE_ERROR（不裸异常）。"""
    a = getattr(ns, primary, None)
    b = getattr(ns, secondary, None)
    paths = list(getattr(ns, "paths", None) or [])
    if not a and paths:
        a = paths.pop(0)
    if not b and paths:
        b = paths.pop(0)
    if not a:
        fail_command("USAGE_ERROR", "--%s is required" % primary)
    if not b:
        fail_command("USAGE_ERROR", "--%s is required" % secondary)
    return a, b


def _find_line(source_lines, needle):
    """首个包含 needle 的 1-based 行号；找不到返回 ""。"""
    for i, line in enumerate(source_lines, 1):
        if needle in line:
            return i
    return ""


def _num_strings(value):
    """数值在正文中可能出现的写法（0.85 / 0.850000 / 1）。"""
    out = {str(value)}
    try:
        f = float(value)
    except (TypeError, ValueError):
        return out
    out.add("%g" % f)
    if f.is_integer():
        out.add(str(int(f)))
    return out


def _write_out(env, ns):
    """--out 落盘 env 快照 JSON 并 bind_artifact（同族 stylekit._write_out 模式）。"""
    out = getattr(ns, "out", None)
    if not out:
        return
    path = out
    if os.path.isdir(path):
        path = os.path.join(path, "%s_report.json" % env.get("command", "parsekit"))
    parent = os.path.dirname(os.path.abspath(path))
    try:
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(env, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE",
                     "cannot write %s: %s" % (path, exc), {"path": path})
    bind_artifact(env, path)
    env["report_path"] = os.path.abspath(path)


def _bind_inputs(env, *paths):
    for p in paths:
        if p:
            bind_artifact(env, p, must_exist=True)


# ================================================================ cmd_parse

def _check_levels(env, sections):
    """层级完整性：level 只允许逐级深入，跳级（1→3）即 LEVEL_BROKEN。"""
    prev = None
    for sec in sections:
        if not isinstance(sec, dict):
            mark_unchecked(env, "section entry", "非对象，跳过层级检查")
            prev = None
            continue
        sid = str(sec.get("id") or "?")
        level = sec.get("level")
        if isinstance(level, bool) or not isinstance(level, int) or level < 1:
            mark_unchecked(env, "section %s" % sid,
                           "level=%r 非正整数，跳过该节层级检查" % (level,))
            prev = None
            continue
        if prev is not None and level > prev + 1:
            add_violation(env, "LEVEL_BROKEN", target="section %s" % sid,
                          expected="level <= %d (previous %d)" % (prev + 1, prev),
                          actual=level,
                          locator=str(sec.get("line_start", "")))
        prev = level


def _check_required_sections(env, sections):
    """必备章节：摘要 / 正文 / 参考文献，缺失 → SECTION_MISSING。"""
    titles = [str(s.get("title") or "") for s in sections if isinstance(s, dict)]
    has_abstract = any(_ABSTRACT_RE.search(t) for t in titles)
    has_refs = any(_REF_RE.search(t) for t in titles)
    has_body = any(t.strip() and not _ABSTRACT_RE.search(t)
                   and not _REF_RE.search(t) for t in titles)
    for name, ok in (("abstract/摘要", has_abstract),
                     ("body/正文", has_body),
                     ("references/参考文献", has_refs)):
        if not ok:
            add_violation(env, "SECTION_MISSING", target=name,
                          expected="present in sections", actual="missing")


def _iter_paragraphs(sections):
    for sec in sections:
        if not isinstance(sec, dict):
            continue
        sid = str(sec.get("id") or "?")
        for j, par in enumerate(sec.get("paragraphs") or []):
            if isinstance(par, dict):
                yield sid, j, par


def _check_source_lines(env, sections, source_lines):
    """行号回链：source_line 在原文行数内且词面重叠 >=0.5，否则
    SOURCE_LINE_MISMATCH；重叠 <0.3 但与相邻行拼合后匹配 → COLUMN_MIX（候选）。"""
    n = len(source_lines)
    for sid, j, par in _iter_paragraphs(sections):
        pid = "%s/p%d" % (sid, j)
        text = str(par.get("text") or "")
        sl = par.get("source_line")
        if isinstance(sl, bool) or not isinstance(sl, int):
            add_violation(env, "SOURCE_LINE_MISMATCH", target=pid,
                          expected="integer source_line in 1..%d" % n,
                          actual=sl)
            continue
        if sl < 1 or sl > n:
            add_violation(env, "SOURCE_LINE_MISMATCH", target=pid,
                          expected="source_line in 1..%d" % n, actual=sl,
                          locator=str(sl))
            continue
        ov = _overlap(text, source_lines[sl - 1])
        if ov >= OVERLAP_OK:
            continue
        if ov < OVERLAP_COLUMN_MIX:
            merged_hit = False
            lo2, hi2 = max(0, sl - 2), min(n, sl + 1)
            for a, b in ((max(0, sl - 2), sl), (sl - 1, min(n, sl + 1)),
                         (lo2, hi2)):
                if a < b and _overlap(text, " ".join(source_lines[a:b])) >= OVERLAP_OK:
                    merged_hit = True
                    break
            if merged_hit:
                add_violation(env, "COLUMN_MIX", target=pid,
                              expected="overlap>=%.1f on source line %d"
                                       % (OVERLAP_OK, sl),
                              actual="overlap %.2f; matches only when merged "
                                     "with adjacent lines" % ov,
                              locator=str(sl), candidate=True)
                mark_unchecked(
                    env, "COLUMN_MIX %s" % pid,
                    "启发式候选：段落与第 %d 行重叠 %.2f<%.1f，与相邻行拼合后"
                    "匹配，疑似双栏串栏，须人工核对原 PDF 版面"
                    % (sl, ov, OVERLAP_COLUMN_MIX))
                continue
        add_violation(env, "SOURCE_LINE_MISMATCH", target=pid,
                      expected="token overlap >= %.1f" % OVERLAP_OK,
                      actual="%.2f" % ov, locator=str(sl))


def _check_header_residue(env, sections):
    """页眉页脚残留：同一短行（<=40 字符）在段落中出现 >=3 次 → HEADER_RESIDUE。"""
    counts = {}
    locs = {}
    for sid, j, par in _iter_paragraphs(sections):
        for raw in str(par.get("text") or "").splitlines():
            t = _norm(raw)
            if not t or len(t) > HEADER_MAX_LEN:
                continue
            counts[t] = counts.get(t, 0) + 1
            locs.setdefault(t, []).append(par.get("source_line"))
    for t in sorted(counts):
        c = counts[t]
        if c >= HEADER_MIN_COUNT:
            add_violation(env, "HEADER_RESIDUE", target=t,
                          expected="< %d occurrences" % HEADER_MIN_COUNT,
                          actual="%d occurrences" % c,
                          locator=",".join(str(x) for x in locs[t]))


def cmd_parse(env, ns):
    extract_path, source_path = _pick(ns, "extract", "source")
    data = read_json(extract_path)
    source_lines = _read_lines(source_path)
    _bind_inputs(env, extract_path, source_path)
    if not isinstance(data, dict) or not isinstance(data.get("sections"), list):
        fail_command("SCHEMA_INVALID",
                     "extract JSON must be an object with a sections list",
                     {"path": extract_path})
    sections = data["sections"]
    _check_levels(env, sections)
    _check_required_sections(env, sections)
    _check_source_lines(env, sections, source_lines)
    _check_header_residue(env, sections)
    n_par = sum(1 for _ in _iter_paragraphs(sections))
    env["metrics"].update(sections=len(sections), paragraphs=n_par,
                          source_lines=len(source_lines))
    env["next_actions"].extend([
        "逐条违规按 locator 行号/段落 id 回 extract.json 与原文人工复核后再改提取器。",
        "COLUMN_MIX 为启发式候选：打开原 PDF 对应页确认双栏顺序，确认前不要自动重排。",
        "HEADER_RESIDUE 命中行应由提取器统一剔除后重跑本命令。",
    ])
    _write_out(env, ns)


# ================================================================ cmd_formula

def _formula_list(data, path):
    formulas = data if isinstance(data, list) else \
        (data.get("formulas") if isinstance(data, dict) else None)
    if not isinstance(formulas, list):
        fail_command("SCHEMA_INVALID",
                     "formulas JSON must be a list or an object with formulas list",
                     {"path": path})
    return formulas


def _check_eq_numbers(env, formulas):
    """编号连续性：重号 EQ_NUMBER_DUP，[min,max] 内缺号 EQ_NUMBER_GAP。"""
    seen = {}
    for f in formulas:
        if not isinstance(f, dict):
            continue
        fid = str(f.get("id") or "?")
        num = f.get("number")
        if isinstance(num, bool) or not isinstance(num, int):
            mark_unchecked(env, "formula %s number" % fid,
                           "number=%r 非整数，跳过连续性检查" % (num,))
            continue
        seen.setdefault(num, []).append(fid)
    for num in sorted(seen):
        if len(seen[num]) > 1:
            add_violation(env, "EQ_NUMBER_DUP", target="(%d)" % num,
                          expected="unique equation number",
                          actual="used by %s" % ",".join(seen[num]))
    if seen:
        lo, hi = min(seen), max(seen)
        missing = [m for m in range(lo, hi + 1) if m not in seen]
        if missing:
            add_violation(env, "EQ_NUMBER_GAP",
                          target="(%s)" % ",".join(str(m) for m in missing),
                          expected="continuous numbering %d..%d" % (lo, hi),
                          actual="missing")
        if lo > 1:
            mark_unchecked(env, "equation numbering start",
                           "最小编号为 %d(>1)，1..%d 是否遗漏需人工确认"
                           % (lo, lo - 1))


def _symbol_in_line(symbol, line):
    """符号在定义行出现：原样或去反斜杠（\\alpha→alpha 的弱匹配）。"""
    cands = {symbol, symbol.replace("\\", "")}
    return any(c and c in line for c in cands)


def _check_variables(env, formulas, source_lines):
    """变量定义：meaning 非空、defined_at 三类之一；explicit 的行须在原文含该符号。"""
    n = len(source_lines)
    n_var = 0
    for f in formulas:
        if not isinstance(f, dict):
            continue
        fid = str(f.get("id") or "?")
        for var in f.get("variables") or []:
            if not isinstance(var, dict):
                continue
            n_var += 1
            sym = str(var.get("symbol") or "")
            tgt = "%s:%s" % (fid, sym or "?")
            meaning = var.get("meaning")
            if not isinstance(meaning, str) or not meaning.strip():
                add_violation(env, "VAR_UNDEFINED", target=tgt,
                              expected="non-empty meaning", actual=meaning)
            da = var.get("defined_at")
            if not isinstance(da, dict):
                add_violation(env, "VAR_UNDEFINED", target=tgt,
                              expected="defined_at {type: explicit|context|"
                                       "common, line}", actual=da)
                continue
            dt = da.get("type")
            if dt not in DEFINED_AT_TYPES:
                add_violation(env, "VAR_UNDEFINED", target=tgt,
                              expected="type in explicit|context|common",
                              actual=dt)
                continue
            line = da.get("line")
            if dt == "explicit":
                if isinstance(line, bool) or not isinstance(line, int) \
                        or line < 1 or line > n:
                    add_violation(env, "VAR_DEFINITION_NOT_IN_SOURCE",
                                  target=tgt,
                                  expected="explicit line in 1..%d" % n,
                                  actual=line, locator=str(line))
                    continue
                if not _symbol_in_line(sym, source_lines[line - 1]):
                    add_violation(env, "VAR_DEFINITION_NOT_IN_SOURCE",
                                  target=tgt,
                                  expected="symbol %r occurs on line %d"
                                           % (sym, line),
                                  actual="not found", locator=str(line))
            elif line is not None and (isinstance(line, bool)
                                       or not isinstance(line, int)
                                       or line < 1 or line > n):
                mark_unchecked(env, "%s defined_at.line" % tgt,
                               "context/common 定义行 %r 越界，仅作参考，"
                               "需人工确认" % (line,))
    env["metrics"]["variables"] = n_var


def _check_numeric(env, formulas, enabled):
    """--numeric 代入验算：eval 仅限 SAFE_NAMESPACE + substitutions，
    __builtins__={}；|v-e|/|e| > tolerance → NUMERIC_MISMATCH，
    比值越 10× 量级 → MAGNITUDE_ERROR。求值失败记 unchecked，绝不裸抛。"""
    n_checks = 0
    for f in formulas:
        if not isinstance(f, dict):
            continue
        fid = str(f.get("id") or "?")
        ncs = f.get("numeric_check")
        if not ncs:
            continue
        if isinstance(ncs, dict):
            ncs = [ncs]
        for k, nck in enumerate(ncs):
            if not isinstance(nck, dict):
                continue
            n_checks += 1
            tgt = "%s.numeric_check[%d]" % (fid, k)
            if not enabled:
                mark_unchecked(env, tgt, "未启用 --numeric，代入验算跳过")
                continue
            expr = nck.get("expression")
            if not isinstance(expr, str) or not expr.strip():
                mark_unchecked(env, tgt,
                               "缺 expression 字段（契约：python 表达式，"
                               "命名空间限 abs/min/max/sqrt/log/exp/pi），"
                               "无法机检，需人工代入")
                continue
            loc = dict(SAFE_NAMESPACE)
            try:
                for s, v in (nck.get("substitutions") or {}).items():
                    loc[str(s)] = float(v)
            except (TypeError, ValueError) as exc:
                mark_unchecked(env, tgt, "substitutions 非数值: %s" % exc)
                continue
            try:
                val = float(eval(expr, {"__builtins__": {}}, loc))  # noqa: S307
            except Exception as exc:
                mark_unchecked(env, tgt,
                               "expression 求值失败（受限命名空间）: %s" % exc)
                continue
            if not math.isfinite(val):
                add_violation(env, "NUMERIC_MISMATCH", target=tgt,
                              expected="finite computed value",
                              actual=str(val))
                continue
            expected = nck.get("expected")
            if expected is None:
                mark_unchecked(env, tgt,
                               "缺 expected，只算不比（computed=%g）" % val)
                continue
            try:
                expected = float(expected)
            except (TypeError, ValueError):
                mark_unchecked(env, tgt, "expected 非数值: %r" % (expected,))
                continue
            try:
                tol = float(nck.get("tolerance", DEFAULT_TOLERANCE))
            except (TypeError, ValueError):
                tol = DEFAULT_TOLERANCE
            if expected != 0:
                rel = abs(val - expected) / abs(expected)
                ratio = abs(val) / abs(expected)
            else:
                rel = 0.0 if val == 0 else float("inf")
                ratio = None
            if ratio is not None and (ratio >= MAGNITUDE_RATIO
                                      or ratio <= 1.0 / MAGNITUDE_RATIO):
                add_violation(env, "MAGNITUDE_ERROR", target=tgt,
                              expected="computed/expected within 10x",
                              actual="computed=%g expected=%g ratio=%.3g"
                                     % (val, expected, ratio))
            elif rel > tol:
                add_violation(env, "NUMERIC_MISMATCH", target=tgt,
                              expected="rel_err <= %g" % tol,
                              actual="computed=%g expected=%g rel_err=%.4g"
                                     % (val, expected, rel))
    env["metrics"]["numeric_checks"] = n_checks


def cmd_formula(env, ns):
    formulas_path, source_path = _pick(ns, "formulas", "source")
    data = read_json(formulas_path)
    source_lines = _read_lines(source_path)
    _bind_inputs(env, formulas_path, source_path)
    formulas = _formula_list(data, formulas_path)
    _check_eq_numbers(env, formulas)
    _check_variables(env, formulas, source_lines)
    _check_numeric(env, formulas, enabled=bool(getattr(ns, "numeric", False)))
    env["metrics"]["formulas"] = len(formulas)
    env["metrics"]["source_lines"] = len(source_lines)
    env["next_actions"].extend([
        "EQ_NUMBER_GAP/DUP：回原文公式编号人工核对，缺号需补提取或更正 number。",
        "VAR_UNDEFINED/NOT_IN_SOURCE：按 formula:symbol 与行号补定义或修正 line。",
        "numeric 仅覆盖带 expression 字段的公式；其余公式需人工代入验算并记录。",
    ])
    _write_out(env, ns)


# ================================================================ cmd_chart

def _is_range(v):
    return isinstance(v, (list, tuple)) and len(v) == 2 \
        and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                for x in v)


def _check_points(env, fig, data):
    """数据点须在 declared_range 内（声明口径，不自动扩）→ POINT_OUT_OF_RANGE。"""
    dr = data.get("declared_range")
    if not isinstance(dr, dict) or not _is_range(dr.get("x")) \
            or not _is_range(dr.get("y")):
        mark_unchecked(env, "%s declared_range" % fig,
                       "declared_range 缺失或不完整，跳过越界检查")
        return 0
    xmin, xmax = float(dr["x"][0]), float(dr["x"][1])
    ymin, ymax = float(dr["y"][0]), float(dr["y"][1])
    n_points = 0
    for si, series in enumerate(data.get("series") or []):
        if not isinstance(series, dict):
            continue
        sname = str(series.get("name") or "series[%d]" % si)
        for pi, pt in enumerate(series.get("points") or []):
            try:
                x, y = float(pt[0]), float(pt[1])
            except (TypeError, ValueError, IndexError):
                mark_unchecked(env, "%s/%s point[%d]" % (fig, sname, pi),
                               "point %r 非 [x,y] 数值对" % (pt,))
                continue
            n_points += 1
            tgt = "%s/%s point[%d]" % (fig, sname, pi)
            if not math.isfinite(x) or not math.isfinite(y):
                add_violation(env, "POINT_OUT_OF_RANGE", target=tgt,
                              expected="finite [x,y]",
                              actual=[pt[0], pt[1]])
                continue
            if x < xmin or x > xmax:
                add_violation(env, "POINT_OUT_OF_RANGE", target=tgt,
                              expected="x in [%g, %g]" % (xmin, xmax),
                              actual=x)
            if y < ymin or y > ymax:
                add_violation(env, "POINT_OUT_OF_RANGE", target=tgt,
                              expected="y in [%g, %g]" % (ymin, ymax),
                              actual=y)
    return n_points


def _check_stats(env, fig, data, source_lines):
    """stats 声明数字须回查到正文（行号定位），查不到 → STAT_MISMATCH。"""
    for i, st in enumerate(data.get("stats") or []):
        if not isinstance(st, dict):
            continue
        tgt = "%s.stats[%d](%s)" % (fig, i, st.get("kind", "?"))
        val = st.get("value")
        if val is None:
            mark_unchecked(env, tgt, "缺 value，跳过回查")
            continue
        hit_line = ""
        for cand in _num_strings(val):
            hit_line = _find_line(source_lines, cand)
            if hit_line != "":
                break
        if hit_line == "":
            add_violation(env, "STAT_MISMATCH", target=tgt,
                          expected="value %r occurs in source" % (val,),
                          actual="not found in any source line")
            continue
        # text 中的数字也须与正文一致（复用 R6 数字保真口径）
        text = str(st.get("text") or "")
        for tok in sorted(set(re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])",
                                         text))):
            if _find_line(source_lines, tok) == "":
                add_violation(env, "STAT_MISMATCH", target=tgt,
                              expected="text number %r in source" % tok,
                              actual="not found", locator=str(hit_line))


def _check_subfigures(env, fig, data, source_lines):
    """子图引用闭环：正文引用了 (x) 但 subfigures 无 id=x → SUBFIG_ORPHAN；
    subfigures 有 id 但正文从未引用 → SUBFIG_UNREFERENCED（unchecked，启发式）。"""
    src_text = "\n".join(source_lines)
    refs_src = set(_SUBFIG_REF_RE.findall(src_text))
    caption = str(data.get("caption") or "")
    refs_cap = set(_SUBFIG_REF_RE.findall(caption))
    subs = [s for s in (data.get("subfigures") or []) if isinstance(s, dict)]
    sub_ids = [str(s.get("id") or "") for s in subs]
    for r in sorted(refs_src):
        if r not in sub_ids:
            line = _find_line(source_lines, "(%s)" % r)
            add_violation(env, "SUBFIG_ORPHAN", target="%s:(%s)" % (fig, r),
                          expected="subfigure id %r declared in chart JSON" % r,
                          actual="missing", locator=str(line))
    for sid in sub_ids:
        if not sid:
            mark_unchecked(env, "%s subfigure id" % fig, "id 为空，无法核对引用")
            continue
        if sid not in refs_src:
            mark_unchecked(env, "SUBFIG_UNREFERENCED %s:(%s)" % (fig, sid),
                           "subfigure id %r 在正文从未被引用（启发式，需人工"
                           "确认子图是否真实存在）" % sid)
        if sid not in refs_cap:
            mark_unchecked(env, "%s caption (%s)" % (fig, sid),
                           "subfigure id %r 未在 caption 中标注" % sid)
    return len(subs)


def cmd_chart(env, ns):
    chart_path, source_path = _pick(ns, "chart", "source")
    data = read_json(chart_path)
    source_lines = _read_lines(source_path)
    _bind_inputs(env, chart_path, source_path)
    if not isinstance(data, dict):
        fail_command("SCHEMA_INVALID", "chart JSON must be an object",
                     {"path": chart_path})
    fig = str(data.get("figure_id") or "?")
    n_points = _check_points(env, fig, data)
    _check_stats(env, fig, data, source_lines)
    n_subs = _check_subfigures(env, fig, data, source_lines)
    env["metrics"].update(figure=fig, points=n_points, subfigures=n_subs,
                          stats=len(data.get("stats") or []),
                          source_lines=len(source_lines))
    env["next_actions"].extend([
        "POINT_OUT_OF_RANGE：回原图重新读数，或修正 declared_range 并说明依据。",
        "STAT_MISMATCH：按行号回正文核对统计声明数字，不一致以正文为准并留痕。",
        "SUBFIG_UNREFERENCED 为 unchecked 启发式：人工确认子图存在性与引用后再改。",
    ])
    _write_out(env, ns)
