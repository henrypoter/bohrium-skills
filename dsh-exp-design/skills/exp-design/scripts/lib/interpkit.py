#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""interpkit.py — E4 实验结果解读：interp / trace 两个命令（纯 Python 3 标准库）。

产品化重构自 competition-p5/dec-experiment-q4/submission/scripts/interp_tool.py
（cmd_interp_check / cmd_trace_check，67/67 bench）：

  interp  五段结论结构核验 + 可选数据真算复核（线性拟合斜率符号、异常幅度）
  trace   结论回链核验（source_file 真实存在 + locator 可定位 + 至少一条回链）

铁律（与 envelope.py / ENGINE-CONTRACT.md 对齐）：
  1. 仅标准库（json / os / csv / math）。禁止第三方与网络。
  2. 绝不裸异常：可恢复失败一律 FigkitError（error 信封 exit 2）；无法核对的
     判断写 unchecked[] 带原因；绝不凭字符串真算，趋势/异常与数据复核一律实算。
  3. 溯源必须真实文件定位，回链断必拦（TRACE_CHAIN_BROKEN）。
  4. 违例命中时 env['next_actions'] 写人工接管步骤。
"""
import csv
import json
import math
import os

try:  # 包内引用（expkit 引擎）
    from .envelope import (FigkitError, add_violation, bind_artifact,
                           fail_command, mark_unchecked, read_json, sha256_file)
except ImportError:  # 允许脱离包上下文做单元自测
    from envelope import (FigkitError, add_violation, bind_artifact, fail_command,
                          mark_unchecked, read_json, sha256_file)

MODULE_VERSION = "1.0.0"

DIMS = ("sample", "batch", "channel", "timepoint")
STRENGTH_RANK = {"high": 3, "medium": 2, "low": 1}

# 趋势方向词 → 期望斜率符号（+1 / -1 / 0）；真算复核不凭字符串猜。
DIR_POSITIVE = ("increasing", "increase", "up", "rising", "rise", "positive",
                "growth", "growing", "upward", "上升", "增长", "升高", "递增", "增大", "上扬")
DIR_NEGATIVE = ("decreasing", "decrease", "down", "falling", "fall", "negative",
                "decline", "declining", "downward", "下降", "降低", "递减", "减少", "回落")
DIR_FLAT = ("flat", "plateau", "stable", "constant", "no trend", "none",
            "steady", "平稳", "不变", "持平", "平台")

# CSV 数值列名优先级（不区分大小写）。
VALUE_COL_PREFER = ("value", "signal", "response", "y", "measurement", "reading",
                    "readout", "result", "intensity", "abs", "od", "count")

_EPS = 1e-12


# ================================================================ 输入解析

def _ns_get(ns, name, default=None):
    return getattr(ns, name, default)


def _first_path(ns):
    paths = _ns_get(ns, "paths") or []
    return paths[0] if paths else None


def _resolve_input(env, ns, attr):
    """从 --<attr> 或位置参数取输入文件路径；缺失报 USAGE 错误。"""
    p = _ns_get(ns, attr) or (None if attr != "result" and attr != "interp" else _first_path(ns))
    if not p:
        fail_command("USAGE_ERROR", "missing input: pass --%s or a positional path" % attr,
                     {"arg": attr})
    if not os.path.exists(p):
        fail_command("INPUT_NOT_FOUND", "%s does not exist" % p, {"path": p})
    return p


def _out_path(ns, default_name):
    out = _ns_get(ns, "out")
    if out:
        return out
    outdir = _ns_get(ns, "outdir")
    if outdir:
        if not os.path.isdir(outdir):
            fail_command("OUTDIR_NOT_FOUND", "outdir does not exist: %s" % outdir,
                         {"path": outdir})
        return os.path.join(outdir, default_name)
    return None


def _write_report(env, ns, report, default_name):
    """把报告写到 --out / --outdir（无则只留在信封 metrics 里）。"""
    path = _out_path(ns, default_name)
    if not path:
        env["metrics"]["report"] = report
        return None
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write %s: %s" % (path, exc),
                     {"path": path})
    bind_artifact(env, path)
    env["metrics"]["report"] = report
    return path


def _next_actions_for(env, codes):
    """违例命中 → 人工接管步骤（铁律 4）。"""
    hints = {
        "TREND_BASIS_MISSING": "补齐 trend.basis 的 interval/control/fit_method（判据须可复算）后重跑 interp。",
        "ANOMALY_UNLOCATED": "把异常点绑定到 sample/batch/channel/timepoint 维度，补 locator/threshold/magnitude/deviation_from 后重跑 interp。",
        "CANDIDATE_NO_EXCLUSION": "为原因候选补 supporting_evidence 与 excluding_evidence（排除证据可以是'已排除X'的记录）后重跑 interp。",
        "CANDIDATE_ORDER_WRONG": "按 strength（high>medium>low）降序重排 cause_candidates 后重跑 interp。",
        "CAVEAT_MISSING": "为每条原因候选补 correlation_caveat（相关误当因果的风险说明）后重跑 interp。",
        "RECHECK_NOT_EXECUTABLE": "把复核步骤改成可执行动作：action + 具体 target_file + target_field 后重跑 interp。",
        "SUGGESTION_UNGROUNDED": "让 next_experiments.based_on_candidate 引用 cause_candidates 中真实存在的候选 id 后重跑 interp。",
        "TREND_DATA_MISMATCH": "用 --data 提供的数据真算趋势（最小二乘斜率符号），修正 trend.direction 或检查数据文件后重跑 interp。",
        "ANOMALY_MAGNITUDE_WRONG": "按 --data 实算异常幅度（|读数-基准|），修正 anomalies[].magnitude 后重跑 interp。",
        "TRACE_FILE_MISSING": "修正 evidence.source_file 为 source_root 下真实存在的文件后重跑 trace。",
        "TRACE_LOCATOR_NOT_FOUND": "修正 evidence.locator（行号须在文件行数内、字段名须在表头/文本中）后重跑 trace。",
        "TRACE_CHAIN_BROKEN": "为每条结论补至少一条 evidence 回链（source_file + locator）后重跑 trace。",
    }
    for c in codes:
        step = hints.get(c)
        if step and step not in env["next_actions"]:
            env["next_actions"].append("[人工接管] " + step)


# ================================================================ CSV 真算内核

def _try_float(x):
    try:
        v = float(str(x).strip())
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _median(xs):
    s = sorted(xs)
    n = len(s)
    mid = n // 2
    return s[mid] if n % 2 else 0.5 * (s[mid - 1] + s[mid])


def _least_squares_slope(xs, ys):
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx < _EPS:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return sxy / sxx


class _Series(object):
    """CSV 数值序列：x（自变量或行序）、y（数值列）、表头与数据行定位。"""

    def __init__(self, path):
        self.path = path
        self.error = None
        self.header = None
        self.rows = []            # 数据行（list[str]）
        self.col_names = []       # 列名（无表头则为 col0..colN）
        self.y_col = None
        self.y_name = None
        self.x = []
        self.y = []
        self.line_of_row = []     # 每个数据行的文件行号（1-based，含表头）
        self._load()

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.reader(fh))
        except (OSError, UnicodeDecodeError, csv.Error) as exc:
            self.error = "cannot read CSV %s: %s" % (self.path, exc)
            return
        rows = [r for r in rows if any(str(c).strip() for c in r)]
        if len(rows) < 2:
            self.error = "CSV %s 行数不足（<2），无法真算" % self.path
            return
        first_numeric = all(_try_float(c) is not None for c in rows[0] if str(c).strip())
        if first_numeric:
            width = max(len(r) for r in rows)
            self.col_names = ["col%d" % i for i in range(width)]
            self.rows = rows
            self.line_of_row = list(range(1, len(rows) + 1))
        else:
            self.header = [str(c).strip() for c in rows[0]]
            self.col_names = self.header
            self.rows = rows[1:]
            self.line_of_row = list(range(2, len(rows) + 1))
        self._pick_columns()

    def _numeric_cols(self):
        out = []
        width = max((len(r) for r in self.rows), default=0)
        for ci in range(width):
            vals = [_try_float(r[ci]) if ci < len(r) else None for r in self.rows]
            ok = [v for v in vals if v is not None]
            if len(ok) >= 2 and len(ok) >= 0.9 * len(self.rows):
                out.append((ci, ok))
        return out

    def _pick_columns(self):
        numeric = self._numeric_cols()
        if not numeric:
            self.error = "CSV %s 无可数值化的列，无法真算" % self.path
            return
        # y 列：名称优先，否则唯一数值列；多列无名匹配 → 报错留痕
        by_name = None
        lower = {name.lower(): ci for ci, name in enumerate(self.col_names)}
        for pref in VALUE_COL_PREFER:
            if pref in lower and any(ci == lower[pref] for ci, _ in numeric):
                by_name = lower[pref]
                break
        if by_name is not None:
            self.y_col = by_name
        elif len(numeric) == 1:
            self.y_col = numeric[0][0]
        else:
            self.error = ("CSV %s 有多个数值列 %s，请把数值列命名为 %s 之一"
                          % (self.path, [self.col_names[ci] for ci, _ in numeric],
                             "/".join(VALUE_COL_PREFER)))
            return
        self.y_name = self.col_names[self.y_col]
        # x：首个数值列（非 y）且取值不全相同 → 用它；否则用行序
        x_col = None
        for ci, ok in numeric:
            if ci != self.y_col and len(set(ok)) >= 2:
                x_col = ci
                break
        for i, r in enumerate(self.rows):
            yv = _try_float(r[self.y_col]) if self.y_col < len(r) else None
            if yv is None:
                continue
            xv = (_try_float(r[x_col]) if (x_col is not None and x_col < len(r)) else None)
            self.x.append(xv if xv is not None else float(i))
            self.y.append(yv)

    def locate(self, locator):
        """locator → (行内索引, 文件行号)；解析不了返回 None。

        支持：row N / line N / index N / <表头列名>=<值> / 纯数字行号。
        row N = 第 N 个数据行；line N = 第 N 个文件行。
        """
        if locator is None:
            return None
        text = str(locator).strip()
        if not text:
            return None
        low = text.lower()
        # 行号型
        for key, base in (("row", "data"), ("line", "file"), ("index", "idx")):
            if low.startswith(key + " ") or low.startswith(key + ":"):
                num = "".join(ch for ch in low[len(key):] if ch.isdigit() or ch == "-")
                return self._row_by_number(num, base)
        if low.startswith("l") and low[1:].isdigit():
            return self._row_by_number(low[1:], "file")
        if text.lstrip("-").isdigit():
            return self._row_by_number(text, "file")
        # 列=值 型
        if "=" in text:
            col, _, val = text.partition("=")
            col = col.strip()
            val = val.strip()
            if col.lower() in ("row", "line", "index"):
                return self._row_by_number(val, "data" if col.lower() != "line" else "file")
            if self.header and col in self.col_names:
                ci = self.col_names.index(col)
                for i, r in enumerate(self.rows):
                    if ci < len(r) and str(r[ci]).strip() == val:
                        return i, self.line_of_row[i]
                return None
            return None
        return None

    def _row_by_number(self, num, base):
        try:
            n = int(num)
        except (TypeError, ValueError):
            return None
        if base == "data":
            if 1 <= n <= len(self.rows):
                return n - 1, self.line_of_row[n - 1]
            return None
        if base == "idx":
            if 0 <= n < len(self.rows):
                return n, self.line_of_row[n]
            return None
        # file line
        if self.header:
            if 2 <= n <= len(self.rows) + 1:
                return n - 2, n
            return None
        if 1 <= n <= len(self.rows):
            return n - 1, n
        return None

    def value_at(self, row_idx):
        """按数据行索引取 y 值（对应 self.x/self.y 序可能因跳行错位，直接重取）。"""
        r = self.rows[row_idx]
        return _try_float(r[self.y_col]) if self.y_col < len(r) else None

    def parse_interval(self, interval):
        """'0-19' / '1:20' / 'T0-T7' → (lo, hi) 数据行索引（含）；失败 None。"""
        if interval is None:
            return None
        text = str(interval).strip()
        for sep in ("-", ":", "~", "至", "到"):
            if sep in text:
                a, _, b = text.partition(sep)
                a = "".join(ch for ch in a if ch.isdigit() or ch == "-")
                b = "".join(ch for ch in b if ch.isdigit() or ch == "-")
                try:
                    lo, hi = int(a), int(b)
                except ValueError:
                    return None
                if lo > hi:
                    lo, hi = hi, lo
                if self.header is None and 0 <= lo and hi < len(self.rows):
                    return lo, hi
                # 有表头时 interval 通常指数据行序（0-based 与 row 号都试一下）
                if self.header is not None and 0 <= lo and hi < len(self.rows):
                    return lo, hi
                if 1 <= lo + 1 and hi + 1 <= len(self.rows):
                    return lo, hi
                return None
        return None


def _direction_sign(direction):
    """趋势方向 → 期望斜率符号；无法解析返回 None。"""
    if direction is None:
        return None
    text = str(direction).strip().lower()
    if not text:
        return None
    for w in DIR_POSITIVE:
        if w in text:
            return 1
    for w in DIR_NEGATIVE:
        if w in text:
            return -1
    for w in DIR_FLAT:
        if w in text:
            return 0
    return None


# ================================================================ interp

def _check_trend(env, trend, idx, recalc):
    loc = "trend" if idx == 0 else "trend[%d]" % idx
    if not isinstance(trend, dict):
        add_violation(env, "TREND_BASIS_MISSING", target=loc,
                      expected="trend object", actual=type(trend).__name__)
        return loc
    basis = trend.get("basis")
    if not isinstance(basis, dict):
        add_violation(env, "TREND_BASIS_MISSING", target=loc + ".basis",
                      expected="basis object", actual=basis)
        basis = {}
    for k in ("interval", "control", "fit_method"):
        if not str(basis.get(k) or "").strip():
            add_violation(env, "TREND_BASIS_MISSING", target="%s.basis.%s" % (loc, k),
                          expected="non-empty", actual=basis.get(k))
    # 数据真算：方向 vs 最小二乘斜率符号
    if recalc is not None:
        sign = _direction_sign(trend.get("direction"))
        if sign is None:
            mark_unchecked(env, "%s.direction" % loc,
                           "direction 无法映射为斜率符号，跳过数据真算比对: %r" % trend.get("direction"))
        elif recalc.get("slope") is None:
            mark_unchecked(env, loc, "数据不足以拟合斜率: %s" % recalc.get("error", "?"))
        else:
            slope = recalc["slope"]
            actual_sign = 1 if slope > _EPS else (-1 if slope < -_EPS else 0)
            if sign == 0:
                if abs(slope) > recalc.get("flat_tol", 0.0):
                    add_violation(env, "TREND_DATA_MISMATCH", target=loc + ".direction",
                                  expected="flat (slope≈0)", actual="slope=%.6g" % slope)
            elif actual_sign != sign:
                add_violation(env, "TREND_DATA_MISMATCH", target=loc + ".direction",
                              expected="sign(slope)=%+d" % sign,
                              actual="slope=%.6g" % slope)
    return loc


def _check_anomaly(env, a, idx, series):
    loc = "anomalies[%d]" % idx
    if not isinstance(a, dict):
        add_violation(env, "ANOMALY_UNLOCATED", target=loc,
                      expected="anomaly object", actual=type(a).__name__)
        return loc
    problems = []
    dim = a.get("dimension")
    if not dim or str(dim).strip().lower() not in DIMS:
        problems.append("dimension=%r（须为 sample/batch/channel/timepoint）" % dim)
    if not str(a.get("locator") or "").strip():
        problems.append("locator 为空")
    if a.get("magnitude") is None or _try_float(a.get("magnitude")) is None:
        problems.append("magnitude 缺失或非数值")
    if not str(a.get("threshold") or "").strip():
        problems.append("threshold 为空")
    if not str(a.get("deviation_from") or "").strip():
        problems.append("deviation_from 为空")
    for p in problems:
        add_violation(env, "ANOMALY_UNLOCATED", target=loc, expected="定位完整", actual=p)
    # 数据真算：magnitude vs |读数-基准|
    if series is not None and not series.error and _try_float(a.get("magnitude")) is not None:
        _recheck_anomaly_magnitude(env, a, idx, series)
    return loc


def _recheck_anomaly_magnitude(env, a, idx, series):
    loc = "anomalies[%d]" % idx
    mag = abs(_try_float(a.get("magnitude")))
    dev_from = str(a.get("deviation_from") or "").strip().lower()
    if "median" in dev_from or "中位" in dev_from:
        baseline_kind = "median"
    elif "mean" in dev_from or "average" in dev_from or "均值" in dev_from or "平均" in dev_from:
        baseline_kind = "mean"
    else:
        mark_unchecked(env, "%s.magnitude" % loc,
                       "deviation_from=%r 非 median/mean 口径，幅度真算口径不明确，跳过" % a.get("deviation_from"))
        return
    found = series.locate(a.get("locator"))
    if found is None:
        mark_unchecked(env, "%s.magnitude" % loc,
                       "locator=%r 在 %s 中无法定位，跳过幅度真算" % (a.get("locator"), series.path))
        return
    row_idx, _line = found
    value = series.value_at(row_idx)
    if value is None:
        mark_unchecked(env, "%s.magnitude" % loc, "定位行无数值")
        return
    ys = series.y
    baseline = _median(ys) if baseline_kind == "median" else sum(ys) / len(ys)
    actual = abs(value - baseline)
    denom = max(actual, _EPS)
    rel = abs(actual - mag) / denom
    if rel > 0.10:
        add_violation(env, "ANOMALY_MAGNITUDE_WRONG", target=loc + ".magnitude",
                      expected="≈%.6g (|%s - %s|)" % (actual, series.y_name, baseline_kind),
                      actual=mag, locator=a.get("locator"),
                      relative_error=round(rel, 4))


def _check_candidate(env, c, idx):
    loc = "cause_candidates[%d]" % idx
    if not isinstance(c, dict):
        add_violation(env, "CANDIDATE_NO_EXCLUSION", target=loc,
                      expected="candidate object", actual=type(c).__name__)
        return loc
    if not str(c.get("hypothesis") or "").strip():
        add_violation(env, "CANDIDATE_NO_EXCLUSION", target=loc + ".hypothesis",
                      expected="non-empty", actual=c.get("hypothesis"))
    sup = c.get("supporting_evidence")
    if not sup or (isinstance(sup, list) and not sup):
        add_violation(env, "CANDIDATE_NO_EXCLUSION", target=loc + ".supporting_evidence",
                      expected="≥1 条支撑证据", actual=sup)
    exc = c.get("excluding_evidence")
    if exc is None or (isinstance(exc, (list, tuple, str)) and not exc):
        add_violation(env, "CANDIDATE_NO_EXCLUSION", target=loc + ".excluding_evidence",
                      expected="≥1 条排除证据（可为'已排除X'记录）", actual=exc)
    if not str(c.get("correlation_caveat") or "").strip():
        add_violation(env, "CAVEAT_MISSING", target=loc + ".correlation_caveat",
                      expected="非空（相关误当因果风险说明）", actual=c.get("correlation_caveat"))
    return loc


def _check_candidate_order(env, candidates):
    ranks = []
    for i, c in enumerate(candidates):
        if not isinstance(c, dict):
            continue
        r = STRENGTH_RANK.get(str(c.get("strength") or "").strip().lower())
        if r is None:
            mark_unchecked(env, "cause_candidates[%d].strength" % i,
                           "strength=%r 非法（须 high/medium/low），排序不可判" % c.get("strength"))
            continue
        ranks.append((i, r))
    seq = [r for _, r in ranks]
    if len(seq) >= 2 and seq != sorted(seq, reverse=True):
        add_violation(env, "CANDIDATE_ORDER_WRONG", target="cause_candidates",
                      expected="strength 降序（high>medium>low）",
                      actual=[candidates[i].get("strength") for i, _ in ranks])


def _candidate_ids(candidates):
    """有效候选 id：显式 id 字段 + 位置别名 candidate_0..N。"""
    ids = set()
    for i, c in enumerate(candidates):
        if isinstance(c, dict):
            cid = str(c.get("id") or "").strip()
            if cid:
                ids.add(cid)
            ids.add("candidate_%d" % i)
    return ids


def cmd_interp(env, ns):
    """结果解读核对：五段结构 + 可选 --data 真算复核。输出 interp.json。"""
    result_path = _resolve_input(env, ns, "result")
    data_path = _ns_get(ns, "data")
    result = read_json(result_path)
    if not isinstance(result, dict):
        fail_command("SCHEMA_INVALID", "interp result 顶层必须是对象", {"path": result_path})
    bind_artifact(env, result_path)
    if data_path:
        if not os.path.exists(data_path):
            fail_command("INPUT_NOT_FOUND", "data CSV does not exist: %s" % data_path,
                         {"path": data_path})
        bind_artifact(env, data_path)

    trends = result.get("trend")
    trend_list = trends if isinstance(trends, list) else ([trends] if isinstance(trends, dict) else [])
    if not trend_list:
        mark_unchecked(env, "trend", "result 无 trend 段，趋势判断未核验")
    anomalies = result.get("anomalies")
    if not isinstance(anomalies, list):
        if anomalies is None:
            mark_unchecked(env, "anomalies", "result 无 anomalies 段，异常判断未核验")
        anomalies = []
    candidates = result.get("cause_candidates")
    if not isinstance(candidates, list):
        if candidates is None:
            mark_unchecked(env, "cause_candidates", "result 无 cause_candidates 段，原因分析未核验")
        candidates = []
    rechecks = result.get("recheck_steps")
    if not isinstance(rechecks, list):
        if rechecks is None:
            mark_unchecked(env, "recheck_steps", "result 无 recheck_steps 段，复核计划未核验")
        rechecks = []
    suggestions = result.get("next_experiments")
    if not isinstance(suggestions, list):
        if suggestions is None:
            mark_unchecked(env, "next_experiments", "result 无 next_experiments 段，后续建议未核验")
        suggestions = []

    # ---- 数据真算（铁律 2：不凭字符串） ----
    series = None
    recalc = None
    if data_path:
        series = _Series(data_path)
        if series.error:
            fail_command("DATA_INVALID", series.error, {"path": data_path})
        recalc = {"column": series.y_name, "n_points": len(series.y)}
        slope = _least_squares_slope(series.x, series.y)
        recalc["slope"] = slope
        if slope is not None:
            y_mean = sum(series.y) / len(series.y)
            sst = sum((v - y_mean) ** 2 for v in series.y)
            recalc["flat_tol"] = 0.05 * math.sqrt(sst / max(len(series.y), 1))
        env["metrics"]["data_recalc"] = recalc

    # ---- ① 趋势：basis 三字段 + 方向真算 ----
    for i, t in enumerate(trend_list):
        _check_trend(env, t, i, recalc)
    # ---- ② 异常：维度 + 阈值 + 偏离 + 幅度真算 ----
    for i, a in enumerate(anomalies):
        _check_anomaly(env, a, i, series)
    # ---- ③ 原因候选：证据/排除/排序/风险标注 ----
    for i, c in enumerate(candidates):
        _check_candidate(env, c, i)
    _check_candidate_order(env, candidates)
    # ---- ④ 复核步骤：可执行 ----
    for i, r in enumerate(rechecks):
        loc = "recheck_steps[%d]" % i
        if not isinstance(r, dict):
            add_violation(env, "RECHECK_NOT_EXECUTABLE", target=loc,
                          expected="step object", actual=type(r).__name__)
            continue
        if not str(r.get("action") or "").strip():
            add_violation(env, "RECHECK_NOT_EXECUTABLE", target=loc + ".action",
                          expected="non-empty", actual=r.get("action"))
        for k in ("target_file", "target_field"):
            if not str(r.get(k) or "").strip():
                add_violation(env, "RECHECK_NOT_EXECUTABLE", target="%s.%s" % (loc, k),
                              expected="non-empty", actual=r.get(k))
    # ---- ⑤ 后续建议：依据存在的候选 ----
    ids = _candidate_ids(candidates)
    for i, e in enumerate(suggestions):
        loc = "next_experiments[%d]" % i
        if not isinstance(e, dict):
            add_violation(env, "SUGGESTION_UNGROUNDED", target=loc,
                          expected="suggestion object", actual=type(e).__name__)
            continue
        if not str(e.get("change") or "").strip() or not str(e.get("rationale") or "").strip():
            add_violation(env, "SUGGESTION_UNGROUNDED", target=loc,
                          expected="change+rationale non-empty",
                          actual={"change": e.get("change"), "rationale": e.get("rationale")})
        ref = str(e.get("based_on_candidate") or "").strip()
        if not ref:
            add_violation(env, "SUGGESTION_UNGROUNDED", target=loc + ".based_on_candidate",
                          expected="引用存在的候选 id", actual=e.get("based_on_candidate"))
        elif ids and ref not in ids:
            add_violation(env, "SUGGESTION_UNGROUNDED", target=loc + ".based_on_candidate",
                          expected="one of %s" % sorted(ids), actual=ref)

    env["metrics"].update({
        "trends": len(trend_list),
        "anomalies": len(anomalies),
        "candidates": len(candidates),
        "recheck_steps": len(rechecks),
        "next_experiments": len(suggestions),
        "data_recalc": recalc or {},
    })
    codes = sorted({v["code"] for v in env["violations"]})
    _next_actions_for(env, codes)
    report = {
        "command": "interp",
        "result": os.path.abspath(result_path),
        "data": os.path.abspath(data_path) if data_path else None,
        "ok": env["status"] == "pass",
        "counts": {k: env["metrics"][k] for k in
                   ("trends", "anomalies", "candidates", "recheck_steps", "next_experiments")},
        "data_recalc": dict(recalc or {}),
        "violations": [dict(v) for v in env["violations"]],
        "unchecked": [dict(u) for u in env["unchecked"]],
    }
    _write_report(env, ns, report, "interp.json")


# ================================================================ trace

def _iter_evidence(item):
    """从结论项收集 evidence 条目：dict(source_file, locator) 或 'file#loc' / 'file:loc' 字符串。"""
    out = []
    if not isinstance(item, dict):
        return out
    pools = []
    for key in ("evidence", "supporting_evidence", "excluding_evidence"):
        v = item.get(key)
        if isinstance(v, list):
            pools.extend(v)
    for e in pools:
        if isinstance(e, dict):
            src = e.get("source_file") or e.get("file") or e.get("path")
            loc = (e.get("locator") if e.get("locator") is not None
                   else e.get("line") if e.get("line") is not None else e.get("field"))
            if src:
                out.append((str(src), None if loc is None else str(loc)))
        elif isinstance(e, str):
            src, loc = _split_evidence_string(e)
            if src:
                out.append((src, loc))
    return out


def _split_evidence_string(text):
    """'data.csv#row 8' / 'data.csv:line 9' / 'data.csv' → (src, loc)。"""
    for sep in ("#", ":"):
        if sep in text:
            src, loc = text.split(sep, 1)
            if src.strip():
                return src.strip(), loc.strip()
    return text.strip(), None


def _locate_in_file(path, locator, max_lines=200000):
    """locator → (ok, line_or_field)。行号/row/字段名/列=值 四种定位。"""
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return False, None
    n = len(lines)
    if locator is None or not str(locator).strip():
        return (n > 0), (1 if n else None)
    text = str(locator).strip()
    low = text.lower()
    # row N（数据行，CSV 有表头则 +1）
    if low.startswith("row ") or low.startswith("row:"):
        try:
            r = int("".join(ch for ch in low[4:] if ch.isdigit()))
        except ValueError:
            return False, None
        is_csv = path.lower().endswith(".csv")
        line = r + 1 if is_csv else r
        return (1 <= line <= n), (line if 1 <= line <= n else None)
    # line N / L N / 纯数字
    num = None
    if low.startswith("line ") or low.startswith("line:"):
        digits = "".join(ch for ch in low[5:] if ch.isdigit() or ch == "-")
        num = int(digits) if digits.lstrip("-").isdigit() else None
    elif low.startswith("l") and low[1:].isdigit():
        num = int(low[1:])
    elif text.lstrip("-").isdigit():
        num = int(text)
    if num is not None:
        ok = 1 <= num <= n
        return ok, (num if ok else None)
    # field:xxx / col:xxx / 列=值
    field = None
    for pref in ("field:", "col:", "column:", "字段:"):
        if low.startswith(pref):
            field = text[len(pref):].strip()
            break
    if field is None and "=" in text:
        col, _, val = text.partition("=")
        col, val = col.strip(), val.strip()
        if col.lower() in ("row", "line"):
            return _locate_in_file(path, "%s %s" % (col.lower(), val), max_lines)
        field = col  # 列=值：先按字段名查表头，再查值出现行
        header = lines[0].split(",") if lines else []
        if col in [h.strip() for h in header]:
            ci = [h.strip() for h in header].index(col)
            for li, ln in enumerate(lines[1:], start=2):
                cells = [c.strip() for c in ln.split(",")]
                if ci < len(cells) and cells[ci] == val:
                    return True, li
            return False, None
    if field is None:
        field = text
    # 字段名：查 CSV 表头，否则查文本出现行
    if lines:
        header = [h.strip() for h in lines[0].split(",")]
        if field in header:
            return True, 1
    for li, ln in enumerate(lines, start=1):
        if field in ln:
            return True, li
    return False, None


def _conclusion_label(kind, idx, item):
    if isinstance(item, dict):
        name = item.get("id") or item.get("hypothesis") or item.get("dimension")
        if name:
            return "%s[%d] %s" % (kind, idx, name)
    return "%s[%d]" % (kind, idx)


def cmd_trace(env, ns):
    """解读溯源核对：每条结论回链真实文件 + 可定位 locator。输出 report。"""
    interp_path = _resolve_input(env, ns, "interp")
    root = _ns_get(ns, "source_root")
    if not root:
        fail_command("USAGE_ERROR", "missing --source-root", {"arg": "source_root"})
    if not os.path.isdir(root):
        fail_command("SOURCE_ROOT_NOT_FOUND", "source_root is not a directory: %s" % root,
                     {"path": root})
    interp = read_json(interp_path)
    if not isinstance(interp, dict):
        fail_command("SCHEMA_INVALID", "interp artifact 顶层必须是对象", {"path": interp_path})
    bind_artifact(env, interp_path)
    root_real = os.path.realpath(root)

    # 结论清单：(kind, idx, item)
    conclusions = []
    trend = interp.get("trend")
    if isinstance(trend, list):
        for i, t in enumerate(trend):
            conclusions.append(("trend", i, t))
    elif isinstance(trend, dict):
        conclusions.append(("trend", 0, trend))
    for i, a in enumerate(interp.get("anomalies") or []):
        conclusions.append(("anomaly", i, a))
    for i, c in enumerate(interp.get("cause_candidates") or []):
        conclusions.append(("candidate", i, c))
    if not conclusions:
        mark_unchecked(env, "conclusions", "interp 中无 trend/anomaly/candidate 结论可溯源")

    chains = []
    for kind, idx, item in conclusions:
        label = _conclusion_label(kind, idx, item)
        evid = _iter_evidence(item)
        if not evid:
            add_violation(env, "TRACE_CHAIN_BROKEN", target=label,
                          expected="≥1 条 evidence 回链", actual=0)
            chains.append({"conclusion": label, "verified": False, "file": None, "line": None,
                           "reason": "no evidence backlink"})
            continue
        any_ok = False
        first_bad = None
        for src, loc in evid:
            ap = os.path.realpath(os.path.join(root, src))
            if ap != root_real and not ap.startswith(root_real + os.sep):
                add_violation(env, "TRACE_FILE_MISSING", target=label,
                              expected="file under %s" % root_real, actual=src,
                              locator=loc, reason="path escapes source_root")
                first_bad = first_bad or (src, None)
                continue
            if not os.path.isfile(ap):
                add_violation(env, "TRACE_FILE_MISSING", target=label,
                              expected="exists under source_root", actual=src, locator=loc)
                first_bad = first_bad or (src, None)
                continue
            ok, line = _locate_in_file(ap, loc)
            if not ok:
                add_violation(env, "TRACE_LOCATOR_NOT_FOUND", target=label,
                              expected="locator 可定位（行号在范围内/字段存在）",
                              actual=loc, file=src)
                first_bad = first_bad or (src, line)
                continue
            any_ok = True
            chains.append({"conclusion": label, "verified": True, "file": src, "line": line})
        if not any_ok:
            fb = first_bad or (None, None)
            chains.append({"conclusion": label, "verified": False, "file": fb[0],
                           "line": fb[1], "reason": "all evidence links failed"})

    env["metrics"]["chains"] = {
        "total": len(chains), "verified": sum(1 for c in chains if c["verified"])}
    codes = sorted({v["code"] for v in env["violations"]})
    _next_actions_for(env, codes)
    report = {
        "command": "trace",
        "interp": os.path.abspath(interp_path),
        "source_root": root_real,
        "ok": env["status"] == "pass",
        "chains": [dict(c) for c in chains],
        "counts": dict(env["metrics"]["chains"]),
        "violations": [dict(v) for v in env["violations"]],
        "unchecked": [dict(u) for u in env["unchecked"]],
    }
    _write_report(env, ns, report, "trace_report.json")


__all__ = ["cmd_interp", "cmd_trace", "MODULE_VERSION"]
