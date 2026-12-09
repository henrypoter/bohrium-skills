"""pipekit — D4 分析流水线模块（pipeline / impact / report / dbcheck）。

五段流水线（import → clean → stats → visualize → report）带检查点与失败回退：
  * 每段必有检查点 {stage, input_hash, rows_in, rows_out, action,
    artifact_hash, status: ok|failed|skipped, error?}
  * 某段失败 → 标记 failed + next_actions 人工接管，后续段标 skipped，不静默继续
  * 行数守恒可解释（SILENT_DATA_LOSS 复核），占位符回填数字可回算
优先复用 cleankit / statskit / vizkit（存在时），否则使用内置兜底实现
（移植自已验证参考 pipeline_tool.py，纯标准库）。
"""
import contextlib
import csv
import hashlib
import io
import json
import math
import os
import re
import time
from types import SimpleNamespace

from .envelope import (FigkitError, add_violation, mark_unchecked, fail_command,
                       read_json, bind_artifact, new_envelope)

# ---------------------------------------------------------------- 可选复用
try:  # 兄弟模块由其他实现者提供；缺失或损坏时降级为内置实现
    from . import cleankit
except Exception:  # noqa: BLE001 - 任何导入故障都走内置兜底
    cleankit = None
try:
    from . import statskit
except Exception:  # noqa: BLE001
    statskit = None
try:
    from . import vizkit
except Exception:  # noqa: BLE001
    vizkit = None

VERSION = "1.0.0"
STAGES = ["import", "clean", "stats", "visualize", "report"]
MISSING_DEFAULT = {"", "NA", "N/A", "null", "None", "nan", "NaN"}
TOL_REL = 1e-6
TOL_ABS = 1e-9
SLOT_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.]+?)(?:=([^{}]*?))?\s*\}\}")


# ---------------------------------------------------------------- 基础工具

def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _read_csv(path, missing=None):
    """读 CSV → (header, [(line_no, row), ...])；失败抛 FigkitError（绝不裸异常）。"""
    if not path or not os.path.exists(path):
        fail_command("INPUT_NOT_FOUND", "CSV not found: %s" % path, {"path": path})
    if os.path.isdir(path):
        fail_command("INPUT_INVALID", "path is a directory: %s" % path, {"path": path})
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (path, exc),
                     {"path": path})
    if b"\x00" in raw:
        fail_command("FILE_CORRUPT", "NUL byte present in %s" % path,
                     {"path": path})
    text, errors = None, []
    for enc in ("utf-8-sig", "gb18030"):
        try:
            text = raw.decode(enc, errors="strict")
            break
        except (UnicodeDecodeError, LookupError) as exc:
            errors.append("%s: %s" % (enc, exc))
    if text is None:
        fail_command("ENCODING_UNKNOWN", "%s: unknown encoding" % path,
                     {"path": path, "errors": errors})
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error as exc:
        fail_command("FILE_CORRUPT", "%s: %s" % (path, exc), {"path": path})
    if not rows or not any(c.strip() for c in rows[0]):
        fail_command("EMPTY_TABLE", "%s: no header row" % path, {"path": path})
    header = rows[0]
    body = []
    for i, r in enumerate(rows[1:], start=2):
        if not r or all(not c.strip() for c in r):
            continue
        if len(r) != len(header):
            fail_command("FILE_CORRUPT", "%s line %d: field count mismatch" % (path, i),
                         {"path": path, "line": i})
        body.append((i, r))
    return header, body


def _parse_number(s, missing):
    t = s.strip()
    if t in missing:
        return None, "missing"
    try:
        return float(t), "ok"
    except ValueError:
        return None, "dirty"


def _col_stats(values):
    n = len(values)
    m = sum(values) / n
    var = sum((x - m) ** 2 for x in values) / (n - 1) if n >= 2 else 0.0
    srt = sorted(values)
    med = srt[n // 2] if n % 2 else (srt[n // 2 - 1] + srt[n // 2]) / 2
    m2 = sum((x - m) ** 2 for x in values) / n
    m3 = sum((x - m) ** 3 for x in values) / n
    skew = (m3 / m2 ** 1.5) if m2 > 0 else 0.0
    return {"n": n, "mean": m, "sd": math.sqrt(var), "median": med,
            "min": srt[0], "max": srt[-1], "skew": skew}


def _close(a, b, rel=TOL_REL, abs_=TOL_ABS):
    return abs(a - b) <= max(abs_, rel * max(abs(a), abs(b)))


def _fmt_num(v):
    return "%.10g" % v if isinstance(v, float) else str(v)


def _resolve_path(obj, dotted):
    cur = obj
    for part in dotted.split("."):
        if isinstance(cur, list):
            cur = cur[int(part)]
        elif isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            raise KeyError(dotted)
    return cur


# ---------------------------------------------------------------- 数值例程（移植自参考实现）

def _betacf(a, b, x):
    MAXIT, EPS, FPMIN = 300, 3e-14, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m2) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        de = d * c
        h *= de
        if abs(de - 1.0) < EPS:
            break
    return h


def _betai(a, b, x):
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                  + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _t_pvalue_two_sided(t, df):
    return _betai(df / 2.0, 0.5, df / (df + t * t))


def _f_pvalue(f, df1, df2):
    return _betai(df2 / 2.0, df1 / 2.0, df2 / (df2 + df1 * f))


def _anova_f(groups):
    k = len(groups)
    n_total = sum(len(g) for g in groups)
    grand = sum(sum(g) for g in groups) / n_total
    ssb = sum(len(g) * (sum(g) / len(g) - grand) ** 2 for g in groups)
    ssw = sum(sum((x - sum(g) / len(g)) ** 2 for x in g) for g in groups)
    df1, df2 = k - 1, n_total - k
    if ssw == 0.0:
        return None, df1, df2, ssb, ssw
    return (ssb / df1) / (ssw / df2), df1, df2, ssb, ssw


# ---------------------------------------------------------------- 外部模块调用（受保护）

def _external_call(mod, fname, **nskw):
    """尝试复用兄弟模块的 cmd_*；任何失败都返回 None 以走内置兜底。"""
    fn = getattr(mod, fname, None) if mod is not None else None
    if fn is None:
        return None
    defaults = dict(paths=[], out=None, outdir=None, seed=None, csv=None,
                    rules=None, spec=None, viz=None, key=None, dictionary=None,
                    template=None, config=None, run=None)
    defaults.update(nskw)
    ns2 = SimpleNamespace(**defaults)
    env2 = new_envelope(fname)
    sink = io.StringIO()
    try:
        with contextlib.redirect_stdout(sink):
            fn(env2, ns2)
    except BaseException:  # noqa: BLE001 - 外部模块故障不传染本模块
        return None
    if env2.get("status") != "pass":
        return None
    return env2


# ---------------------------------------------------------------- 内置 clean 兜底

def _column_distribution(header, rows, missing):
    """每个含数值的列：n/mean/sd + 缺失计数与缺失率。"""
    dist = {}
    for j, name in enumerate(header):
        states = [_parse_number(r[j], missing)[1] for _, r in rows]
        nums = [_parse_number(r[j], missing)[0]
                for (_, r), st in zip(rows, states) if st == "ok"]
        n_miss = states.count("missing")
        if nums:
            st = _col_stats(nums)
            dist[name] = {"n": st["n"], "mean": st["mean"], "sd": st["sd"],
                          "missing": n_miss,
                          "missing_rate": (n_miss / len(rows)) if rows else 0.0}
        elif n_miss:
            dist[name] = {"n": 0, "mean": None, "sd": None,
                          "missing": n_miss,
                          "missing_rate": (n_miss / len(rows)) if rows else 0.0}
    return dist


def _clean_internal(csv_path, rules_path, out_csv):
    """应用清洗规则；返回 {rows_in, rows_out, steps, cleaned_csv}。"""
    plan = read_json(rules_path)  # 缺文件/坏 JSON → FigkitError（调用方捕获）
    rules = plan.get("rules", plan if isinstance(plan, list) else [])
    missing = set(plan.get("missing_tokens", MISSING_DEFAULT)) if isinstance(plan, dict) \
        else set(MISSING_DEFAULT)
    header, body = _read_csv(csv_path)
    current = list(body)
    steps = []
    for k, rule in enumerate(rules):
        rid = rule.get("id", "rule-%d" % (k + 1))
        action = rule.get("action")
        before = list(current)
        removed = []
        if action == "drop_exact_duplicates":
            seen, keep = set(), []
            for line, r in current:
                t = tuple(r)
                if t in seen:
                    removed.append(line)
                else:
                    seen.add(t)
                    keep.append((line, r))
            current = keep
        elif action == "drop_missing":
            cols = rule.get("columns") or [rule.get("column")]
            cols = [c for c in cols if c]
            for c in cols:
                if c not in header:
                    fail_command("COLUMN_MISSING",
                                 "rule %s: column %s not in header" % (rid, c),
                                 {"rule_id": rid, "column": c, "available": header})
            keep = []
            for line, r in current:
                if any(_parse_number(r[header.index(c)], missing)[1] == "missing"
                       for c in cols):
                    removed.append(line)
                else:
                    keep.append((line, r))
            current = keep
        elif action == "filter_range":
            col = rule["column"]
            if col not in header:
                fail_command("COLUMN_MISSING",
                             "rule %s: column %s not in header" % (rid, col),
                             {"rule_id": rid, "column": col, "available": header})
            j = header.index(col)
            lo, hi = rule.get("min", -math.inf), rule.get("max", math.inf)
            on_missing = rule.get("on_missing", "keep")
            keep = []
            for line, r in current:
                v, st = _parse_number(r[j], missing)
                if st == "dirty":
                    fail_command("TYPE_MISMATCH",
                                 "rule %s: non-numeric value %r at line %d"
                                 % (rid, r[j], line),
                                 {"rule_id": rid, "column": col, "line": line})
                if st == "missing":
                    if on_missing == "keep":
                        keep.append((line, r))
                    else:
                        removed.append(line)
                    continue
                if lo <= v <= hi:
                    keep.append((line, r))
                else:
                    removed.append(line)
            current = keep
        elif action == "flag_missing":
            cols = rule.get("columns", header)
            counts = {c: sum(1 for _, r in current
                             if c in header and
                             _parse_number(r[header.index(c)], missing)[1] == "missing")
                      for c in cols}
            steps.append({"rule_id": rid, "action": action,
                          "rows_before": len(before), "rows_after": len(current),
                          "removed_count": 0, "removed_lines": [],
                          "missing_by_field": counts,
                          "distribution": {
                              "before": _column_distribution(header, before, missing),
                              "after": _column_distribution(header, current, missing)}})
            continue
        else:
            fail_command("RULE_UNKNOWN", "rule %s: unknown action %r" % (rid, action),
                         {"rule_id": rid, "action": action})
        if len(before) != len(current) + len(removed):  # 内部不变式，防御性
            fail_command("TOOL_INTERNAL_ERROR",
                         "rule %s broke row conservation" % rid, {"rule_id": rid})
        steps.append({"rule_id": rid, "action": action,
                      "rows_before": len(before), "rows_after": len(current),
                      "removed_count": len(removed), "removed_lines": removed,
                      "distribution": {
                          "before": _column_distribution(header, before, missing),
                          "after": _column_distribution(header, current, missing)}})
    try:
        with open(out_csv, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(header)
            for _, r in current:
                w.writerow(r)
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write %s: %s" % (out_csv, exc),
                     {"path": out_csv})
    return {"rows_in": len(body), "rows_out": len(current), "steps": steps,
            "cleaned_csv": out_csv, "header": header}


# ---------------------------------------------------------------- 内置 stats 兜底

def _infer_internal(csv_path, spec):
    """描述统计 + 分组 + welch_t/anova；返回可序列化结果字典。"""
    missing = set(spec.get("missing_tokens", MISSING_DEFAULT))
    header, body = _read_csv(csv_path)
    alpha = spec.get("alpha", 0.05)
    tests = spec.get("tests", [])
    valcol = spec.get("value") or (tests[0]["value"] if tests else None)
    if valcol and valcol not in header:
        fail_command("COLUMN_MISSING", "value column %s not in header" % valcol,
                     {"column": valcol, "available": header})
    result = {"n": len(body), "value_column": valcol, "alpha": alpha}

    def col_values(col):
        j = header.index(col)
        vals = []
        for line, r in body:
            v, st = _parse_number(r[j], missing)
            if st == "ok":
                vals.append(v)
            elif st == "dirty":
                fail_command("TYPE_MISMATCH",
                             "column %s line %d: non-numeric %r" % (col, line, r[j]),
                             {"column": col, "line": line})
        return vals

    desc_cols = spec.get("descriptive") or ([valcol] if valcol else [])
    for c in desc_cols:
        if c not in header:
            fail_command("COLUMN_MISSING", "column %s not in header" % c,
                         {"column": c, "available": header})
    result["descriptive"] = {}
    for c in desc_cols:
        vals = col_values(c)
        if vals:
            result["descriptive"][c] = _col_stats(vals)

    gcol = spec.get("group_by")
    groups_meta = {}
    if gcol:
        if gcol not in header:
            fail_command("COLUMN_MISSING", "group column %s not in header" % gcol,
                         {"column": gcol, "available": header})
        gj = header.index(gcol)
        vj = header.index(valcol) if valcol else None
        bucket, miss_cnt = {}, {}
        for line, r in body:
            g = r[gj].strip()
            bucket.setdefault(g, [])
            if vj is not None:
                v, st = _parse_number(r[vj], missing)
                if st == "ok":
                    bucket[g].append(v)
                elif st == "missing":
                    miss_cnt[g] = miss_cnt.get(g, 0) + 1
                else:
                    fail_command("TYPE_MISMATCH",
                                 "column %s line %d: non-numeric %r"
                                 % (valcol, line, r[vj]),
                                 {"column": valcol, "line": line})
        for g in sorted(bucket):
            vals = bucket[g]
            entry = {"n": len(vals), "missing": miss_cnt.get(g, 0)}
            if vals:
                st = _col_stats(vals)
                entry.update({"mean": st["mean"], "sd": st["sd"],
                              "median": st["median"], "min": st["min"],
                              "max": st["max"]})
            groups_meta[g] = entry
    result["groups"] = groups_meta

    test_outs = []
    for t in tests:
        kind, col = t.get("kind"), t.get("value")
        if col not in header:
            fail_command("COLUMN_MISSING", "column %s not in header" % col,
                         {"column": col, "available": header})
        if not gcol:
            fail_command("DESIGN_MISMATCH", "test %s requires group_by" % kind,
                         {"kind": kind})
        j, gj = header.index(col), header.index(gcol)
        gv = {}
        for line, r in body:
            v, st = _parse_number(r[j], missing)
            if st == "dirty":
                fail_command("TYPE_MISMATCH",
                             "column %s line %d: non-numeric %r" % (col, line, r[j]),
                             {"column": col, "line": line})
            if st == "ok":
                gv.setdefault(r[gj].strip(), []).append(v)
        gnames = sorted(gv)
        entry = {"kind": kind, "value_column": col,
                 "group_sizes": {g: len(gv[g]) for g in gnames}}
        if any(len(gv[g]) < 2 for g in gnames):
            fail_command("INSUFFICIENT_SAMPLE",
                         "column %s: group too small" % col,
                         {"column": col, "group_sizes": entry["group_sizes"]})
        zs = [[abs(x - sum(g) / len(g)) for x in g] for g in (gv[g] for g in gnames)]
        lf, ldf1, ldf2, _, _ = _anova_f(zs)
        levene_p = _f_pvalue(lf, ldf1, ldf2) if lf is not None else None
        entry["assumption_checks"] = {
            "levene_p": levene_p,
            "variance_homogeneity_ok": (levene_p is None) or levene_p > alpha,
            "min_group_n": min(len(gv[g]) for g in gnames)}
        if kind == "welch_t":
            if len(gnames) != 2:
                fail_command("DESIGN_MISMATCH", "welch_t needs exactly 2 groups",
                             {"groups": gnames})
            a, b = gv[gnames[0]], gv[gnames[1]]
            ma, mb = sum(a) / len(a), sum(b) / len(b)
            va = sum((x - ma) ** 2 for x in a) / (len(a) - 1)
            vb = sum((x - mb) ** 2 for x in b) / (len(b) - 1)
            denom = va / len(a) + vb / len(b)
            if denom == 0.0:
                fail_command("DIVISION_BY_ZERO",
                             "both groups have zero within-group variance",
                             {"column": col})
            tstat = (ma - mb) / math.sqrt(denom)
            df = denom ** 2 / ((va / len(a)) ** 2 / (len(a) - 1)
                               + (vb / len(b)) ** 2 / (len(b) - 1))
            sp2 = ((len(a) - 1) * va + (len(b) - 1) * vb) / (len(a) + len(b) - 2)
            entry.update({"statistic": tstat, "df": df,
                          "p": _t_pvalue_two_sided(abs(tstat), df),
                          "effect": {"cohens_d": (ma - mb) / math.sqrt(sp2)},
                          "group_means": {gnames[0]: ma, gnames[1]: mb}})
        elif kind == "anova":
            f, df1, df2, ssb, ssw = _anova_f([gv[g] for g in gnames])
            if f is None:
                fail_command("DIVISION_BY_ZERO",
                             "within-group sum of squares is 0", {"column": col})
            sst = ssb + ssw
            entry.update({"statistic": f, "df1": df1, "df2": df2,
                          "p": _f_pvalue(f, df1, df2),
                          "effect": {"eta_squared": ssb / sst if sst else None},
                          "group_means": {g: sum(gv[g]) / len(gv[g]) for g in gnames}})
        else:
            fail_command("TEST_UNKNOWN", "unknown test kind %r" % kind,
                         {"kind": kind})
        test_outs.append(entry)
    result["tests"] = test_outs
    result["multiple_comparisons"] = {
        "n_tests": len(test_outs),
        "bonferroni_alpha": alpha / len(test_outs) if len(test_outs) > 1 else alpha}
    return result


# ---------------------------------------------------------------- 内置 visualize 兜底

_ALLOWED = {
    ("distribution", "continuous"): {"histogram", "density", "box", "violin"},
    ("comparison", "continuous"): {"box", "bar", "violin", "point"},
    ("relation", "continuous"): {"scatter", "line"},
    ("composition", "categorical"): {"bar", "stacked_bar"},
}


def _aggregate(values, op):
    st = _col_stats(values)
    if op == "mean":
        return st["mean"]
    if op == "sd":
        return st["sd"]
    if op == "sem":
        return st["sd"] / math.sqrt(st["n"])
    if op == "ci95":
        return 1.96 * st["sd"] / math.sqrt(st["n"])
    if op == "median":
        return st["median"]
    if op == "count":
        return float(st["n"])
    if op == "min":
        return st["min"]
    if op == "max":
        return st["max"]
    if op == "sum":
        return sum(values)
    fail_command("OP_UNKNOWN", "unknown aggregate op %r" % op, {"op": op})


def _render_svg_bars(figure_id, series, path, title):
    """极简分组柱状图 SVG（真实图元，值可回算）。"""
    width, height, margin = 640, 400, 60
    keys = sorted(series)
    vmax = max([series[k] for k in keys] + [1e-12])
    plot_w, plot_h = width - 2 * margin, height - 2 * margin
    bw = plot_w / max(1, len(keys)) * 0.6
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d">'
             % (width, height),
             '<rect width="%d" height="%d" fill="white"/>' % (width, height),
             '<text x="%d" y="30" text-anchor="middle" font-size="16">%s</text>'
             % (width // 2, _xml_escape(title)),
             '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="black"/>'
             % (margin, height - margin, width - margin, height - margin),
             '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="black"/>'
             % (margin, margin, margin, height - margin)]
    for i, k in enumerate(keys):
        v = series[k]
        bh = plot_h * (v / vmax) if vmax else 0
        x = margin + plot_w * (i + 0.2) / max(1, len(keys))
        y = height - margin - bh
        parts.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" '
                     'fill="#4C78A8"><title>%s = %.10g</title></rect>'
                     % (x, y, bw, bh, _xml_escape(k), v))
        parts.append('<text x="%.2f" y="%d" text-anchor="middle" font-size="12">%s</text>'
                     % (x + bw / 2, height - margin + 16, _xml_escape(k)))
        parts.append('<text x="%.2f" y="%.2f" text-anchor="middle" font-size="11">%.4g</text>'
                     % (x + bw / 2, y - 4, v))
    parts.append("</svg>")
    svg = "\n".join(parts)
    try:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(svg)
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write %s: %s" % (path, exc),
                     {"path": path})
    return path


def _xml_escape(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _viz_internal(csv_path, viz_path, outdir):
    """vizspec 校验 + 渲染；返回 {figure_id, chart_type, path, recomputed}。"""
    spec = read_json(viz_path)
    missing = set(spec.get("missing_tokens", MISSING_DEFAULT))
    header, body = _read_csv(csv_path)
    intent = spec.get("intent")
    chart_type = spec.get("chart_type")
    x, y = spec.get("x", {}), spec.get("y", {})
    for role in (x, y):
        col = role.get("column")
        if col and col not in header:
            fail_command("COLUMN_MISSING", "column %s not in header" % col,
                         {"column": col, "available": header})
    main_role = y.get("role") or x.get("role")
    allowed = _ALLOWED.get((intent, main_role))
    if allowed is None:
        fail_command("INTENT_UNKNOWN", "unknown intent/role %r/%r" % (intent, main_role),
                     {"intent": intent, "role": main_role})
    if chart_type not in allowed:
        fail_command("CHART_TYPE_MISMATCH",
                     "chart_type %r not allowed for %s/%s" % (chart_type, intent, main_role),
                     {"chart_type": chart_type, "allowed": sorted(allowed)})
    gcol = spec.get("group_by") or x.get("column")
    if gcol and gcol not in header:
        fail_command("COLUMN_MISSING", "group column %s not in header" % gcol,
                     {"column": gcol, "available": header})
    recomputed = {}
    aggs = spec.get("aggregates") or (
        [{"column": y["column"], "op": y.get("op", "mean")}] if y.get("column") else [])
    for agg in aggs:
        col, op = agg["column"], agg["op"]
        if col not in header:
            fail_command("COLUMN_MISSING", "column %s not in header" % col,
                         {"column": col, "available": header})
        j = header.index(col)
        per_group = {}
        for line, r in body:
            v, st = _parse_number(r[j], missing)
            if st == "dirty":
                fail_command("TYPE_MISMATCH",
                             "column %s line %d: non-numeric %r" % (col, line, r[j]),
                             {"column": col, "line": line})
            if st == "ok":
                gk = r[header.index(gcol)].strip() if gcol else "__all__"
                per_group.setdefault(gk, []).append(v)
        recomputed["%s.%s" % (col, op)] = {g: _aggregate(v, op)
                                           for g, v in per_group.items()}
    figure_id = spec.get("figure_id", "fig1")
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", figure_id)
    out_svg = os.path.join(outdir, "%s.svg" % safe_id)
    series = {}
    if recomputed:
        series = list(recomputed.values())[0]
    if not series:
        series = {"__all__": 0.0}
    _render_svg_bars(figure_id, series, out_svg,
                     spec.get("title", figure_id))
    return {"figure_id": figure_id, "chart_type": chart_type, "intent": intent,
            "path": out_svg, "recomputed": recomputed}


# ---------------------------------------------------------------- 内置 report 兜底（回填核心，供 pipeline 段与 cmd_report 共用）

def _backfill(run_obj, template_text):
    """回填 {{path.to.number}} 与 {{path.to.number=预填值}} 占位符。

    返回 (filled_text, filled, unresolved, mismatches)。
    每个回填数字附 <!-- source: path --> 注释；预填值与源不一致记入 mismatches。
    """
    filled, unresolved, mismatches = [], [], []

    def repl(m):
        path, prefill = m.group(1), m.group(2)
        try:
            v = _resolve_path(run_obj, path)
        except (KeyError, IndexError, ValueError, TypeError):
            unresolved.append(path)
            return m.group(0)
        # 回填任意 JSON 标量：数字走数字格式与预填比对，字符串/布尔直接回填
        if not isinstance(v, (int, float, str)) or isinstance(v, bool):
            unresolved.append(path)
            return m.group(0)
        if isinstance(v, str):
            if v == "":
                unresolved.append(path)
                return m.group(0)
            filled.append({"slot": path, "value": v})
            return "%s <!-- source: %s -->" % (v, path)
        if prefill is not None and prefill != "":
            try:
                pv = float(prefill)
                if not _close(float(v), pv):
                    mismatches.append({"slot": path, "prefilled": pv,
                                       "source_value": v})
            except ValueError:
                mismatches.append({"slot": path, "prefilled": prefill,
                                   "source_value": v})
        filled.append({"slot": path, "value": v})
        return "%s <!-- source: %s -->" % (_fmt_num(v), path)

    text = SLOT_RE.sub(repl, template_text)
    return text, filled, unresolved, mismatches


def _spot_check(run_path, filled, filled_text, k=3):
    """抽查至多 k 个数字：重新从 run.json 提取并比对已写入文本。"""
    checks = []
    try:
        fresh = read_json(run_path)
    except FigkitError:
        return {"checked": 0, "ok": False,
                "note": "run.json unavailable for re-extraction"}
    for item in filled[:k]:
        try:
            v = _resolve_path(fresh, item["slot"])
        except (KeyError, IndexError, ValueError, TypeError):
            checks.append({"slot": item["slot"], "ok": False,
                           "reason": "path no longer resolves"})
            continue
        # 字符串回填：核对写入文本含源字符串
        if isinstance(v, str):
            checks.append({"slot": item["slot"],
                           "ok": v in filled_text,
                           "recomputed": v[:80], "written": str(item["value"])[:80]})
            continue
        ok = (_close(float(v), float(item["value"]))
              and (_fmt_num(v) in filled_text))
        checks.append({"slot": item["slot"], "ok": ok,
                       "recomputed": v, "written": item["value"]})
    return {"checked": len(checks), "ok": all(c["ok"] for c in checks),
            "details": checks}


# ---------------------------------------------------------------- pipeline

def _checkpoint(stage, status, input_hash=None, rows_in=None, rows_out=None,
                action="", artifact_hash=None, error=None):
    cp = {"stage": stage, "input_hash": input_hash, "rows_in": rows_in,
          "rows_out": rows_out, "action": action,
          "artifact_hash": artifact_hash, "status": status}
    if error is not None:
        cp["error"] = error
    return cp


def cmd_pipeline(env, ns):
    t0 = time.time()
    cfg_path = getattr(ns, "config", None) or (ns.paths[0] if ns.paths else None)
    if not cfg_path:
        fail_command("USAGE_ERROR", "pipeline requires --config pipeline.json")
    cfg = read_json(cfg_path)  # 缺文件/坏 JSON → error 信封 exit 2
    stages_cfg = cfg.get("stages")
    if not isinstance(stages_cfg, dict) or not stages_cfg:
        fail_command("CONFIG_INVALID", "pipeline.json must contain stages object",
                     {"path": cfg_path})
    out_path = getattr(ns, "out", None) or "run.json"
    out_path = os.path.abspath(out_path)
    outdir = os.path.abspath(getattr(ns, "outdir", None) or os.path.dirname(out_path))
    try:
        os.makedirs(outdir, exist_ok=True)
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot create %s: %s" % (outdir, exc))
    run = {"run_id": cfg.get("run_id") or "run-%s" % _sha256_bytes(
               json.dumps(stages_cfg, sort_keys=True).encode("utf-8"))[:8],
           "seed": getattr(ns, "seed", None)
           if getattr(ns, "seed", None) is not None else cfg.get("seed"),
           "tool": "datakit.pipekit", "version": VERSION,
           "config": os.path.abspath(cfg_path),
           "stage_order": STAGES, "checkpoints": [], "rows": {},
           "status": "ok", "next_actions": []}

    order = list(stages_cfg.keys())
    if order != STAGES:
        add_violation(env, "STAGE_ORDER_VIOLATION", target=cfg_path,
                      expected=STAGES, actual=order,
                      locator="stages")
        for st in STAGES:
            run["checkpoints"].append(_checkpoint(
                st, "skipped", action="aborted: stage order violation",
                error={"code": "STAGE_ORDER_VIOLATION",
                       "message": "config stage order %s != %s" % (order, STAGES)}))
        run["status"] = "failed"
        run["next_actions"].append(
            "人工修正 pipeline.json 的 stages 键顺序为 import/clean/stats/visualize/report 后重跑")
        env["next_actions"].extend(run["next_actions"])
        run["duration_seconds"] = time.time() - t0
        _write_run(env, out_path, run)
        env["summary"] = "stage order violation; pipeline aborted"
        return

    seed = run["seed"]
    carry_csv = None
    failed_stage = None

    def _fail_checkpoint(stage, exc, input_hash, rows_in):
        code = exc.code if isinstance(exc, FigkitError) else "STAGE_INTERNAL_ERROR"
        msg = exc.message if isinstance(exc, FigkitError) else str(exc)
        detail = exc.detail if isinstance(exc, FigkitError) else {}
        return _checkpoint(stage, "failed", input_hash=input_hash,
                           rows_in=rows_in, rows_out=None,
                           action="failed",
                           error={"code": code, "message": msg, "detail": detail})

    for stage in STAGES:
        scfg = stages_cfg.get(stage) or {}
        if failed_stage is not None:
            run["checkpoints"].append(_checkpoint(
                stage, "skipped",
                action="skipped: depends on failed stage '%s'" % failed_stage,
                error={"code": "UPSTREAM_FAILED", "upstream": failed_stage}))
            continue
        try:
            if stage == "import":
                csv_path = scfg.get("csv")
                if not csv_path:
                    fail_command("CONFIG_INVALID", "stages.import.csv missing")
                ih = _sha256_file(csv_path) if os.path.exists(csv_path) else None
                header, body = _read_csv(csv_path)
                carry_csv = csv_path
                run["rows"]["import"] = len(body)
                run["import"] = {"csv": os.path.abspath(csv_path),
                                 "sha256": _sha256_file(csv_path),
                                 "rows": len(body), "columns": header}
                run["checkpoints"].append(_checkpoint(
                    "import", "ok", input_hash=ih, rows_in=None,
                    rows_out=len(body), action="read csv + sha256",
                    artifact_hash=run["import"]["sha256"]))

            elif stage == "clean":
                rules_path = scfg.get("rules")
                if not rules_path:
                    fail_command("CONFIG_INVALID", "stages.clean.rules missing")
                ih = _sha256_file(rules_path) if os.path.exists(rules_path) else None
                rows_in = run["rows"].get("import")
                out_csv = os.path.join(outdir, "cleaned.csv")
                impl = "internal"
                res = None
                env2 = _external_call(cleankit, "cmd_clean", csv=carry_csv,
                                      rules=rules_path, out=out_csv,
                                      outdir=outdir, paths=[carry_csv])
                if env2 is not None and os.path.exists(out_csv):
                    _, nbody = _read_csv(out_csv)
                    steps = env2.get("metrics", {}).get("steps")
                    if not isinstance(steps, list) or not steps:
                        steps = [{"rule_id": "external_ruleset",
                                  "action": "external_cleankit",
                                  "rows_before": rows_in,
                                  "rows_after": len(nbody),
                                  "removed_count": rows_in - len(nbody),
                                  "removed_lines": []}]
                        mark_unchecked(env, "clean.steps",
                                       "外部 cleankit 未提供逐条规则行数归属，"
                                       "以聚合差值记一步")
                    res = {"rows_in": rows_in, "rows_out": len(nbody),
                           "steps": steps, "cleaned_csv": out_csv}
                    impl = "cleankit.cmd_clean"
                else:
                    res = _clean_internal(carry_csv, rules_path, out_csv)
                removed_total = sum(s.get("removed_count", 0) for s in res["steps"])
                if res["rows_in"] - res["rows_out"] != removed_total:
                    add_violation(env, "SILENT_DATA_LOSS", target=out_csv,
                                  expected="rows_in - rows_out == sum(removed_count)",
                                  actual="%d - %d != %d" % (
                                      res["rows_in"], res["rows_out"], removed_total),
                                  locator="clean")
                carry_csv = res["cleaned_csv"]
                run["rows"]["clean"] = res["rows_out"]
                run["clean"] = {"rules": os.path.abspath(rules_path),
                                "cleaned_csv": os.path.abspath(out_csv),
                                "rows_in": res["rows_in"],
                                "rows_out": res["rows_out"],
                                "removed_total": removed_total,
                                "steps": res["steps"], "impl": impl}
                run["checkpoints"].append(_checkpoint(
                    "clean", "ok", input_hash=ih, rows_in=res["rows_in"],
                    rows_out=res["rows_out"],
                    action="apply rules (%s); removed %d row(s)" % (impl, removed_total),
                    artifact_hash=_sha256_file(out_csv)))

            elif stage == "stats":
                spec_path = scfg.get("spec")
                if not spec_path:
                    fail_command("CONFIG_INVALID", "stages.stats.spec missing")
                ih = _sha256_file(spec_path) if os.path.exists(spec_path) else None
                spec = read_json(spec_path)
                impl = "internal"
                result = None
                env2 = _external_call(statskit, "cmd_infer", csv=carry_csv,
                                      spec=spec_path, paths=[carry_csv],
                                      out=os.path.join(outdir, "_stats_ext.json"))
                if env2 is not None:
                    ext_out = os.path.join(outdir, "_stats_ext.json")
                    if os.path.exists(ext_out):
                        try:
                            result = read_json(ext_out)
                            impl = "statskit.cmd_infer"
                        except FigkitError:
                            result = None
                    if result is None:
                        result = env2.get("metrics", {}).get("result")
                        if isinstance(result, dict):
                            impl = "statskit.cmd_infer"
                        else:
                            result = None
                if result is None:
                    result = _infer_internal(carry_csv, spec)
                n_rows = result.get("n")
                run["rows"]["stats"] = n_rows
                run["stats"] = {"infer": {"spec": os.path.abspath(spec_path),
                                          "result": result, "impl": impl}}
                run["checkpoints"].append(_checkpoint(
                    "stats", "ok", input_hash=ih, rows_in=n_rows, rows_out=n_rows,
                    action="descriptive + inferential tests (%s)" % impl,
                    artifact_hash=_sha256_bytes(json.dumps(
                        result, sort_keys=True, ensure_ascii=False).encode("utf-8"))))

            elif stage == "visualize":
                viz_path = scfg.get("viz")
                if not viz_path:
                    fail_command("CONFIG_INVALID", "stages.visualize.viz missing")
                ih = _sha256_file(viz_path) if os.path.exists(viz_path) else None
                impl = "internal"
                vres = None
                # 契约：vizspec 需要 --csv + --spec(viz.json) + --out(chart_spec.json)；
                # render 需要 --spec(chart_spec.json) + --out(chart.svg)。
                cs_path = os.path.join(outdir, "chart_spec.json")
                svg_path = os.path.join(outdir, "chart.svg")
                env2 = _external_call(vizkit, "cmd_vizspec", csv=carry_csv,
                                      spec=viz_path, out=cs_path,
                                      paths=[carry_csv], outdir=outdir)
                env3 = None
                if (env2 is not None and os.path.exists(cs_path)):
                    env3 = _external_call(vizkit, "cmd_render", csv=carry_csv,
                                          spec=cs_path, out=svg_path,
                                          paths=[cs_path], outdir=outdir)
                if env3 is not None and os.path.exists(svg_path):
                    vres = {"figure_id": env3.get("metrics", {}).get(
                                "figure_id", "fig1"),
                            "chart_type": env3.get("metrics", {}).get(
                                "chart_type", "unknown"),
                            "intent": None, "path": svg_path,
                            "recomputed": env3.get("metrics", {}).get(
                                "recomputed", {})}
                    impl = "vizkit.cmd_vizspec+cmd_render"
                if vres is None:
                    vres = _viz_internal(carry_csv, viz_path, outdir)
                run["visualize"] = {"viz": os.path.abspath(viz_path), "impl": impl,
                                    "charts": [{"figure_id": vres["figure_id"],
                                                "chart_type": vres["chart_type"],
                                                "path": os.path.abspath(vres["path"]),
                                                "sha256": _sha256_file(vres["path"])}],
                                    "recomputed": vres["recomputed"]}
                n_rows = run["rows"].get("stats", run["rows"].get("clean"))
                run["checkpoints"].append(_checkpoint(
                    "visualize", "ok", input_hash=ih, rows_in=n_rows,
                    rows_out=n_rows,
                    action="vizspec + render %s (%s)" % (vres["figure_id"], impl),
                    artifact_hash=_sha256_file(vres["path"])))

            elif stage == "report":
                tpl_path = scfg.get("template")
                if not tpl_path:
                    fail_command("CONFIG_INVALID", "stages.report.template missing")
                ih = _sha256_file(tpl_path) if os.path.exists(tpl_path) else None
                if not os.path.exists(tpl_path):
                    fail_command("INPUT_NOT_FOUND",
                                 "template not found: %s" % tpl_path,
                                 {"path": tpl_path})
                try:
                    with open(tpl_path, encoding="utf-8") as fh:
                        tpl = fh.read()
                except OSError as exc:
                    fail_command("FILE_UNREADABLE",
                                 "cannot read %s: %s" % (tpl_path, exc))
                filled_text, filled, unresolved, mismatches = _backfill(run, tpl)
                if unresolved or mismatches:
                    err = {"unresolved": unresolved, "mismatches": mismatches}
                    fail_command(
                        "PLACEHOLDER_UNRESOLVED" if unresolved else "NUMBER_MISMATCH",
                        "report backfill failed: %d unresolved, %d mismatched"
                        % (len(unresolved), len(mismatches)), err)
                final_md = os.path.join(outdir, "final.md")
                try:
                    with open(final_md, "w", encoding="utf-8") as fh:
                        fh.write(filled_text)
                except OSError as exc:
                    fail_command("OUTPUT_UNWRITABLE",
                                 "cannot write %s: %s" % (final_md, exc))
                run["report"] = {"template": os.path.abspath(tpl_path),
                                 "final_md": os.path.abspath(final_md),
                                 "sha256": _sha256_file(final_md),
                                 "filled_slots": filled}
                n_rows = run["rows"].get("stats")
                run["checkpoints"].append(_checkpoint(
                    "report", "ok", input_hash=ih, rows_in=n_rows,
                    rows_out=n_rows,
                    action="backfill %d slot(s) with source comments" % len(filled),
                    artifact_hash=_sha256_file(final_md)))
        except FigkitError as exc:
            run["checkpoints"].append(_fail_checkpoint(stage, exc, None, None))
            failed_stage = stage
        except Exception as exc:  # noqa: BLE001 - 段级故障必须转为检查点，绝不裸抛
            run["checkpoints"].append(_fail_checkpoint(stage, exc, None, None))
            failed_stage = stage

    # 检查点完备性自检（防御 CHECKPOINT_MISSING）
    seen = {cp["stage"] for cp in run["checkpoints"]}
    for st in STAGES:
        if st not in seen:
            add_violation(env, "CHECKPOINT_MISSING", target=st,
                          expected="checkpoint present", actual="absent")
            run["checkpoints"].append(_checkpoint(
                st, "skipped", action="auto-appended: checkpoint missing"))

    if failed_stage is not None:
        cp = next(c for c in run["checkpoints"]
                  if c["stage"] == failed_stage and c["status"] == "failed")
        err = cp.get("error", {})
        run["status"] = "failed"
        run["next_actions"] = [
            "段 '%s' 失败（%s: %s）：人工检查该段输入后修复重跑" % (
                failed_stage, err.get("code"), err.get("message")),
            "失败段输入路径见 pipeline.json stages.%s；修复后从该段重跑，"
            "不要手工编造其产物" % failed_stage,
            "后续段已标 skipped，需在失败段修复后整体重跑以保证哈希链一致"]
        env["next_actions"].extend(run["next_actions"])
        add_violation(env, "PIPELINE_STAGE_FAILED", target=failed_stage,
                      expected="stage ok", actual=err.get("code"),
                      locator="checkpoints")
        env["summary"] = "pipeline failed at stage '%s'; downstream skipped" % failed_stage
    else:
        # 跨段行数守恒复核
        n_imp = run["rows"].get("import")
        n_clean = run["rows"].get("clean")
        n_stats = run["rows"].get("stats")
        if None not in (n_imp, n_clean, n_stats) and not (
                n_imp >= n_clean >= n_stats):
            add_violation(env, "SILENT_DATA_LOSS",
                          target="rows",
                          expected="import >= clean >= stats",
                          actual=run["rows"], locator="rows")
        env["summary"] = "pipeline ok: %d checkpoints, rows %s" % (
            len(run["checkpoints"]), run["rows"])

    run["duration_seconds"] = round(time.time() - t0, 6)
    run["artifacts"] = {}
    _write_run(env, out_path, run)
    env["metrics"]["run"] = {"run_id": run["run_id"], "status": run["status"],
                             "rows": run["rows"],
                             "duration_seconds": run["duration_seconds"],
                             "checkpoints": len(run["checkpoints"])}
    env["metrics"]["checkpoints"] = run["checkpoints"]


def _write_run(env, out_path, run):
    try:
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(run, fh, ensure_ascii=False, indent=1)
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write %s: %s" % (out_path, exc),
                     {"path": out_path})
    bind_artifact(env, out_path, must_exist=True)


# ---------------------------------------------------------------- impact

def cmd_impact(env, ns):
    run_path = getattr(ns, "run", None) or (ns.paths[0] if ns.paths else None)
    if not run_path:
        fail_command("USAGE_ERROR", "impact requires --run run.json")
    run = read_json(run_path)
    out_path = os.path.abspath(getattr(ns, "out", None) or "impact.json")

    cps = {cp["stage"]: cp for cp in run.get("checkpoints", [])}
    waterfall = []
    n0 = (run.get("rows") or {}).get("import")
    if n0 is None and "import" in cps:
        n0 = cps["import"].get("rows_out")
    waterfall.append({"stage": "import", "rows": n0, "delta": 0,
                      "reason": "原始导入"})
    clean = run.get("clean") or {}
    cur = n0
    for step in clean.get("steps", []):
        removed = step.get("removed_count", 0)
        cur = step.get("rows_after", cur)
        action = step.get("action", "")
        tag = "dedupe" if ("dedupe" in action or action == "drop_exact_duplicates") \
            else "clean"
        waterfall.append({"stage": tag, "rule_id": step.get("rule_id"),
                          "rows": cur, "delta": -removed,
                          "reason": "%s: %s（-%d 行，行号留痕 %d 条）" % (
                              step.get("rule_id"), action, removed,
                              len(step.get("removed_lines", [])))})
    n_stats = (run.get("rows") or {}).get("stats")
    if n_stats is None:
        n_stats = ((run.get("stats") or {}).get("infer") or {}).get(
            "result", {}).get("n")
    waterfall.append({"stage": "stats", "rows": n_stats, "delta": 0,
                      "reason": "进入统计分析的行数"})

    distribution_changes = []
    for step in clean.get("steps", []):
        dist = step.get("distribution") or {}
        before, after = dist.get("before") or {}, dist.get("after") or {}
        for col in sorted(set(before) | set(after)):
            b, a = before.get(col) or {}, after.get(col) or {}
            distribution_changes.append({
                "rule_id": step.get("rule_id"), "column": col,
                "mean_before": b.get("mean"), "mean_after": a.get("mean"),
                "missing_rate_before": b.get("missing_rate"),
                "missing_rate_after": a.get("missing_rate"),
                "n_before": b.get("n"), "n_after": a.get("n")})

    recheck_steps = []
    ok_all = True
    for step in clean.get("steps", []):
        ok = (step.get("rows_before") == step.get("rows_after", 0)
              + step.get("removed_count", 0))
        ok_all = ok_all and ok
        recheck_steps.append({"rule_id": step.get("rule_id"),
                              "rows_before": step.get("rows_before"),
                              "rows_after": step.get("rows_after"),
                              "removed_count": step.get("removed_count"),
                              "ok": ok})
    cp_ok = True
    if "clean" in cps and "import" in cps:
        cp_ok = (cps["clean"].get("rows_in") == cps["import"].get("rows_out"))
        ok_all = ok_all and cp_ok
    if not ok_all:
        add_violation(env, "SILENT_DATA_LOSS", target=run_path,
                      expected="rows_before == rows_after + removed_count",
                      actual=recheck_steps, locator="clean.steps")

    impact = {"tool": "datakit.pipekit", "command": "impact",
              "run": os.path.abspath(run_path),
              "run_id": run.get("run_id"), "run_status": run.get("status"),
              "waterfall": waterfall,
              "distribution_changes": distribution_changes,
              "silent_data_loss_recheck": {"ok": ok_all,
                                           "steps": recheck_steps,
                                           "checkpoint_rows_consistent": cp_ok}}
    try:
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(impact, fh, ensure_ascii=False, indent=1)
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write %s: %s" % (out_path, exc))
    bind_artifact(env, out_path)
    env["metrics"]["waterfall"] = [
        {"stage": w["stage"], "rows": w["rows"], "delta": w["delta"]}
        for w in waterfall]
    env["metrics"]["silent_data_loss_recheck_ok"] = ok_all
    if ok_all:
        env["summary"] = "impact ok: rows %s→%s, recheck passed" % (n0, n_stats)
    else:
        env["summary"] = "SILENT_DATA_LOSS detected in recheck"


# ---------------------------------------------------------------- report

def cmd_report(env, ns):
    run_path = getattr(ns, "run", None)
    tpl_path = getattr(ns, "template", None)
    if not run_path or not tpl_path:
        fail_command("USAGE_ERROR", "report requires --run run.json --template tpl.md")
    run = read_json(run_path)
    if not os.path.exists(tpl_path):
        fail_command("INPUT_NOT_FOUND", "template not found: %s" % tpl_path,
                     {"path": tpl_path})
    try:
        with open(tpl_path, encoding="utf-8") as fh:
            tpl = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (tpl_path, exc))
    out_path = os.path.abspath(getattr(ns, "out", None) or "final.md")

    filled_text, filled, unresolved, mismatches = _backfill(run, tpl)
    for slot in unresolved:
        add_violation(env, "PLACEHOLDER_UNRESOLVED", target=slot,
                      expected="numeric path in run.json", actual="not found",
                      locator=os.path.basename(tpl_path))
    for mm in mismatches:
        add_violation(env, "NUMBER_MISMATCH", target=mm["slot"],
                      expected=mm["source_value"], actual=mm["prefilled"],
                      locator=os.path.basename(tpl_path))
    if unresolved or mismatches:
        env["next_actions"].append(
            "人工核对未解析占位符/预填数字：补统计结果或修正模板后重跑 report，不手填数字")

    spot = _spot_check(run_path, filled, filled_text, k=3)
    try:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(filled_text)
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write %s: %s" % (out_path, exc))
    bind_artifact(env, out_path)
    env["metrics"]["filled_slots"] = filled
    env["metrics"]["n_filled"] = len(filled)
    env["metrics"]["spot_check"] = spot
    if not spot["ok"]:
        add_violation(env, "NUMBER_MISMATCH", target="spot_check",
                      expected="written numbers re-derivable from run.json",
                      actual=spot.get("details"), locator=out_path)
    if env["status"] == "pass":
        env["summary"] = "report ok: %d slot(s) filled, spot check %d/%d" % (
            len(filled), spot["checked"], min(3, len(filled)))
    else:
        env["summary"] = "report violations: %d unresolved, %d mismatched" % (
            len(unresolved), len(mismatches))


# ---------------------------------------------------------------- dbcheck

_TYPE_SYNONYMS = {"INT": "INTEGER", "BOOL": "BOOLEAN", "DOUBLE PRECISION": "DOUBLE",
                  "DECIMAL": "NUMERIC", "STRING": "TEXT", "CHAR": "TEXT"}


def _norm_type(t):
    t = re.sub(r"\(.*?\)", "", t or "").strip().upper()
    t = re.sub(r"\s+", " ", t)
    return _TYPE_SYNONYMS.get(t, t)


def _split_columns(defs):
    """按顶层逗号切分列定义（兼容 VARCHAR(10) 内的逗号）。"""
    parts, depth, cur = [], 0, []
    for ch in defs:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if cur:
        parts.append("".join(cur))
    return parts


def _parse_create_tables(sql_text):
    tables = {}
    pat = re.compile(
        r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"'`\[]?(\w+)[\"'`\]]?\s*\((.*?)\)\s*;",
        re.S | re.I)
    for m in pat.finditer(sql_text):
        name, defs = m.group(1), m.group(2)
        cols = {}
        for part in _split_columns(defs):
            toks = part.strip().split()
            if not toks:
                continue
            kw = toks[0].strip("\"'`[]").upper()
            if kw in ("PRIMARY", "FOREIGN", "UNIQUE", "CONSTRAINT", "CHECK", "KEY"):
                continue
            cname = toks[0].strip("\"'`[]")
            ctype = " ".join(toks[1:]) if len(toks) > 1 else ""
            ctype = re.split(r"\s+(?:PRIMARY|NOT|NULL|DEFAULT|REFERENCES|UNIQUE|CHECK)\b",
                             ctype, flags=re.I)[0].strip()
            cols[cname] = ctype
        tables[name] = cols
    return tables


def cmd_dbcheck(env, ns):
    sql_path = getattr(ns, "sql", None) or (ns.paths[0] if ns.paths else None)
    fields_path = getattr(ns, "fields", None) or (ns.paths[1] if ns.paths and len(ns.paths) > 1 else None)
    if not sql_path or not fields_path:
        fail_command("USAGE_ERROR", "dbcheck requires --sql schema.sql --fields required.json")
    if not os.path.exists(sql_path):
        fail_command("INPUT_NOT_FOUND", "SQL file not found: %s" % sql_path,
                     {"path": sql_path})
    required = read_json(fields_path)
    if not isinstance(required, dict):
        fail_command("CONFIG_INVALID", "required.json must be {table: {col: type}}",
                     {"path": fields_path})
    try:
        with open(sql_path, encoding="utf-8") as fh:
            sql_text = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (sql_path, exc))
    out_path = os.path.abspath(getattr(ns, "out", None) or "dbcheck.json")

    parsed = _parse_create_tables(sql_text)
    report = {"tool": "datakit.pipekit", "command": "dbcheck",
              "sql": os.path.abspath(sql_path),
              "fields": os.path.abspath(fields_path),
              "tables_parsed": {t: cols for t, cols in parsed.items()},
              "checks": []}
    n_missing = n_type = n_extra = 0
    for table, req_cols in required.items():
        if table not in parsed:
            add_violation(env, "TABLE_MISSING", target=table,
                          expected="CREATE TABLE %s" % table, actual="absent",
                          locator=os.path.basename(sql_path))
            report["checks"].append({"table": table, "code": "TABLE_MISSING"})
            continue
        got = parsed[table]
        for col, typ in req_cols.items():
            if col not in got:
                add_violation(env, "COLUMN_MISSING", target="%s.%s" % (table, col),
                              expected=typ, actual="absent",
                              locator=os.path.basename(sql_path))
                report["checks"].append({"table": table, "column": col,
                                         "code": "COLUMN_MISSING",
                                         "required_type": typ})
                n_missing += 1
            else:
                actual_t = got[col]
                if _norm_type(actual_t) != _norm_type(typ):
                    add_violation(env, "TYPE_MISMATCH",
                                  target="%s.%s" % (table, col),
                                  expected=_norm_type(typ),
                                  actual=_norm_type(actual_t),
                                  locator=os.path.basename(sql_path))
                    report["checks"].append({"table": table, "column": col,
                                             "code": "TYPE_MISMATCH",
                                             "required_type": typ,
                                             "actual_type": actual_t})
                    n_type += 1
                else:
                    report["checks"].append({"table": table, "column": col,
                                             "code": "OK", "type": actual_t})
        for col in sorted(set(got) - set(req_cols)):
            mark_unchecked(env, "%s.%s" % (table, col),
                           "EXTRA_COLUMN: SQL 产物存在但 required.json 未声明，"
                           "请人工确认是否应纳入契约")
            report["checks"].append({"table": table, "column": col,
                                     "code": "EXTRA_COLUMN",
                                     "actual_type": got[col]})
            n_extra += 1
    report["summary"] = {"column_missing": n_missing, "type_mismatch": n_type,
                         "extra_column": n_extra}
    try:
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write %s: %s" % (out_path, exc))
    bind_artifact(env, out_path)
    env["metrics"]["dbcheck"] = report["summary"]
    env["metrics"]["tables_parsed"] = sorted(parsed)
    if n_missing or n_type:
        env["next_actions"].append(
            "人工补齐缺失列/修正类型后重跑 dbcheck；不要删 required.json 来消违例")
        env["summary"] = "dbcheck violations: %d missing, %d type mismatch" % (
            n_missing, n_type)
    else:
        env["summary"] = "dbcheck ok: %d table(s), %d extra column(s) unchecked" % (
            len(parsed), n_extra)
