#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""statskit.py — D2 统计分析模块（datakit 子命令 recommend / infer，纯标准库）。

recommend：按 design + 样本量 + 分布筛查（偏度/峰度/IQR，是**筛查**而非正态性
证明）推荐检验，并给出数据依据（偏度值/样本量/方差比）与不推荐理由：

  independent_two    正态近似 → welch_t，否则 mann_whitney_u
  independent_multi  正态近似且方差比<=4 → one_way_anova，否则 kruskal_wallis
  paired             差值过筛查 → paired_t，否则 wilcoxon_signed_rank
  one_sample         对 mu0 的差值过筛查 → one_sample_t，否则 wilcoxon_signed_rank

infer：按 recommend 结论执行。输出各组描述统计（n/均值/SD/中位数/IQR）、
检验统计量/自由度/p 值（t、F 一律复用 lib.stat 的 t_cdf/t_ppf/f_sf 不完全
Beta 实算）、效应量（两组 Cohen's d→Hedges' g 小样本校正 + 95% CI；多组 η²；
非参数 rank-biserial 或 approx 标注）、Bonferroni/BH 多重比较校正（spec 指定）、
CI 方法三档标注（t 精确 / 固定种子 bootstrap 2000 次 / approximate）、模板化
结论句与 metrics.explanation（区分统计显著与实际意义：|d|<0.2 即使 p<0.05
也提示实际意义有限）。

违例码：DESIGN_MISMATCH（spec 设计与 CSV 结构冲突）、TEST_DESIGN_MISMATCH
（执行检验与 recommend 结论不符，spec.force 显式跳过）、CI_METHOD_UNSTATED、
N_TOO_SMALL（任一组 n<5 且未声明探索性）、ASSUMPTION_UNCHECKED。

复用来源：competition-p5/dec-analysis-q2/submission/scripts/stats_tool.py
（75/75 bench 的 recommend/infer 逻辑与 gamma_q），p 值/分位数复用 lib.stat。
"""
import csv
import io
import json
import math
import os
import random
import statistics
import sys
import tempfile

try:  # 包内引用（datakit 以 lib.statskit 导入）
    from .envelope import (FigkitError, add_violation, bind_artifact,
                           fail_command, mark_unchecked, read_json,
                           sha256_file)
    from . import stat as _stat
except ImportError:  # 允许脱离包上下文直接导入（调试/自验）
    _HERE = os.path.dirname(os.path.abspath(__file__))
    if _HERE not in sys.path:
        sys.path.insert(0, _HERE)
    import importlib.util as _ilu

    from envelope import (FigkitError, add_violation, bind_artifact,
                          fail_command, mark_unchecked, read_json,
                          sha256_file)
    _spec = _ilu.spec_from_file_location(
        "dsh_stat_kernel", os.path.join(_HERE, "stat.py"))
    _stat = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_stat)

__all__ = ["cmd_recommend", "cmd_infer"]

MODULE_VERSION = "1.0.0"
Z975 = 1.959963984540054
BOOT_REPS = 2000
DEFAULT_SEED = 20261209
VARIANCE_RATIO_MAX = 4.0
SKEW_MAX = 1.0
KURT_MAX = 3.0
MIN_N_SCREEN = 8     # 分布筛查要求的最小 n（小样本不做低功效正态性"证明"）
MIN_N_INFER = 5      # 推断要求的最小 n，低于此必须声明探索性
_DESIGNS = ("independent_two", "independent_multi", "paired", "one_sample")
_TESTS_ALLOWED = {
    "independent_two": ("welch_t", "mann_whitney_u"),
    "independent_multi": ("one_way_anova", "kruskal_wallis"),
    "paired": ("paired_t", "wilcoxon_signed_rank"),
    "one_sample": ("one_sample_t", "wilcoxon_signed_rank"),
}
_MISSING_TOKENS = ("", "na", "n/a", "-", "--", "null", "none", "nan")


# ================================================================ 基础工具

def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _num(v):
    """尽力解析有限浮点；失败返回 None（绝不静默置零）。"""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        x = float(v)
    else:
        t = str(v).strip()
        if t.lower() in _MISSING_TOKENS:
            return None
        try:
            x = float(t.replace(",", ""))
        except ValueError:
            return None
    return x if math.isfinite(x) else None


def _fmt(x):
    return "%.4g" % x if _finite(x) else "NA"


def _clamp01(p):
    return max(0.0, min(1.0, p))


def _quantile(values, p):
    s = sorted(values)
    if not s:
        return None
    k = (len(s) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def _describe(values):
    """描述统计：n/均值/SD/中位数/Q1/Q3/IQR/偏度/超额峰度/IQR 离群计数。"""
    n = len(values)
    if n == 0:
        return {"n": 0}
    mean = statistics.fmean(values)
    sd = statistics.stdev(values) if n > 1 else None
    q1, med, q3 = _quantile(values, .25), _quantile(values, .5), _quantile(values, .75)
    iqr = q3 - q1
    skew = exk = None
    if n > 2 and sd:
        skew = sum(((x - mean) / sd) ** 3 for x in values) / n
        exk = sum(((x - mean) / sd) ** 4 for x in values) / n - 3.0
    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    return {"n": n, "mean": mean, "sd": sd, "median": med,
            "q1": q1, "q3": q3, "iqr": iqr,
            "min": min(values), "max": max(values),
            "skewness": skew, "excess_kurtosis": exk,
            "iqr_outliers": sum(1 for x in values if x < lo or x > hi)}


def _screen(values):
    """分布筛查（偏度/峰度/IQR 视角的**筛查**，不是正态性证明）。

    规则（与已验证参考实现一致）：n>=8；SD>0 可估计；|偏度|<=1；
    |超额峰度|<=3。任一不满足即按"未过参数法筛查"处理。
    """
    d = _describe(values)
    reasons = []
    if d["n"] < MIN_N_SCREEN:
        reasons.append("n=%d<%d：小样本不用低功效正态性检验证明参数法合理，按未过筛查处理"
                       % (d["n"], MIN_N_SCREEN))
    if not d.get("sd"):
        reasons.append("SD 为 0 或不可估计：t/ANOVA 分母可能为 0")
    if d.get("skewness") is not None and abs(d["skewness"]) > SKEW_MAX:
        reasons.append("|偏度|=%.4g>%.3g" % (d["skewness"], SKEW_MAX))
    if d.get("excess_kurtosis") is not None and abs(d["excess_kurtosis"]) > KURT_MAX:
        reasons.append("|超额峰度|=%.4g>%.3g" % (d["excess_kurtosis"], KURT_MAX))
    return {"parametric_screen_pass": not reasons, "reasons": reasons,
            "n": d["n"], "skewness": d.get("skewness"),
            "excess_kurtosis": d.get("excess_kurtosis"),
            "iqr_outliers": d.get("iqr_outliers"),
            "declaration": "这是分布筛查（偏度/峰度/IQR），不是正态性的证明"}


def _ranks(values):
    """平均秩 + 结大小列表（移植自已验证参考实现）。"""
    ordered = sorted((x, i) for i, x in enumerate(values))
    result = [0.0] * len(values)
    ties = []
    i = 0
    while i < len(ordered):
        j = i + 1
        while j < len(ordered) and ordered[j][0] == ordered[i][0]:
            j += 1
        rank = (i + 1 + j) / 2.0
        for _, idx in ordered[i:j]:
            result[idx] = rank
        if j - i > 1:
            ties.append(j - i)
        i = j
    return result, ties


# ================================================================ χ² 生存函数
# Kruskal–Wallis 的 p 值需要 χ² sf；lib.stat 只提供 t/F，故移植已验证参考
# 实现 stats_tool.py 的 gamma_q（正则化上不完全伽马函数 Q(a,x)）。

def _gamma_q(a, x):
    if x < 0 or a <= 0:
        raise FigkitError("GAMMA_INVALID", "gamma 参数非法: a=%r x=%r" % (a, x))
    if x == 0:
        return 1.0
    if x < a + 1:
        term = total = 1.0 / a
        for n in range(1, 1000):
            term *= x / (a + n)
            total += term
            if abs(term) < abs(total) * 3e-14:
                break
        return 1.0 - total * math.exp(-x + a * math.log(x) - math.lgamma(a))
    b = x + 1 - a
    c = 1e300
    d = 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        if abs(d) < 1e-300:
            d = 1e-300
        c = b + an / c
        if abs(c) < 1e-300:
            c = 1e-300
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 3e-14:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def _chi2_sf(x, df):
    """χ²(df) 生存函数：sf = Q(df/2, x/2)。"""
    if x <= 0:
        return 1.0
    return _clamp01(_gamma_q(df / 2.0, x / 2.0))


# ================================================================ bootstrap

def _bootstrap_ci(groups, fn, seed, reps=BOOT_REPS):
    """组内有放回百分位 bootstrap（纯 Python，random.Random(seed) 固定种子）。

    返回 ([lo, hi] 或 None, 有效重采样次数)。有效次数不足一半 → None
    （调用方必须改标 approximate 或说明不可得，绝不假装精确）。
    """
    rng = random.Random(seed)
    names = [g for g in groups if groups[g]]
    if not names:
        return None, 0
    vals = []
    for _ in range(reps):
        rs = {g: [groups[g][rng.randrange(len(groups[g]))]
                  for _ in range(len(groups[g]))] for g in names}
        try:
            v = fn(rs)
        except (ValueError, ZeroDivisionError, statistics.StatisticsError,
                FigkitError, OverflowError):
            continue
        if _finite(v):
            vals.append(v)
    if len(vals) < max(50, reps // 2):
        return None, len(vals)
    return [_quantile(vals, .025), _quantile(vals, .975)], len(vals)


def _eta_squared(groups):
    names = list(groups)
    allv = [x for g in names for x in groups[g]]
    if not allv:
        return None
    grand = statistics.fmean(allv)
    ssb = sum(len(groups[g]) * (statistics.fmean(groups[g]) - grand) ** 2 for g in names)
    sst = sum((x - grand) ** 2 for x in allv)
    return ssb / sst if sst else 0.0


def _rank_biserial(a, b):
    n0, n1 = len(a), len(b)
    if not n0 or not n1:
        return None
    rr, _ = _ranks(list(a) + list(b))
    u0 = sum(rr[:n0]) - n0 * (n0 + 1) / 2.0
    return 2.0 * u0 / (n0 * n1) - 1.0


def _epsilon_squared(groups):
    h, df, _, _ = _kruskal_core(groups)
    names = list(groups)
    n = sum(len(groups[g]) for g in names)
    k = len(names)
    if n <= k:
        return 0.0
    return max(0.0, min(1.0, (h - k + 1) / (n - k)))


def _kruskal_core(groups):
    """H 统计量（含结校正）、df、χ² p、ε²。移植自已验证参考实现。"""
    names = list(groups)
    allv = [x for g in names for x in groups[g]]
    rr, ties = _ranks(allv)
    n = len(allv)
    offsets, off = {}, 0
    for g in names:
        offsets[g] = off
        off += len(groups[g])
    h = 0.0
    for g in names:
        part = rr[offsets[g]:offsets[g] + len(groups[g])]
        h += sum(part) ** 2 / len(part)
    h = 12.0 * h / (n * (n + 1)) - 3 * (n + 1)
    corr = 1.0 - sum(t ** 3 - t for t in ties) / (n ** 3 - n) if n > 1 else 1.0
    if corr > 0:
        h /= corr
    df = len(names) - 1
    p = _chi2_sf(h, df) if h > 0 else 1.0
    eps = max(0.0, min(1.0, (h - len(names) + 1) / (n - len(names)))) if n > len(names) else 0.0
    return h, df, p, eps


# ================================================================ 输入读取

def _resolve_csv(ns):
    path = getattr(ns, "csv", None)
    if not path:
        paths = getattr(ns, "paths", None) or []
        path = paths[0] if paths else None
    if not path:
        fail_command("INPUT_NOT_FOUND",
                     "需要 --csv DATA.csv（或位置参数给出 CSV 路径）")
    return path


def _load_spec(ns):
    path = getattr(ns, "spec", None)
    if not path:
        fail_command("SPEC_REQUIRED", "需要 --spec analysis.json")
    spec = read_json(path)
    if not isinstance(spec, dict):
        fail_command("SPEC_INVALID", "analysis spec 顶层必须是 JSON 对象",
                     {"path": path})
    design = spec.get("design")
    if design not in _DESIGNS:
        fail_command("SPEC_INVALID",
                     "design 必须是 %s 之一: %r" % ("/".join(_DESIGNS), design),
                     {"design": design})
    alpha = _num(spec.get("alpha", 0.05))
    if alpha is None or not 0 < alpha < 1:
        fail_command("SPEC_INVALID", "alpha 必须在 (0,1) 开区间: %r"
                     % (spec.get("alpha"),))
    spec = dict(spec)
    spec["alpha"] = alpha
    if spec.get("mu0") is not None:
        mu0 = _num(spec.get("mu0"))
        if mu0 is None:
            fail_command("SPEC_INVALID", "mu0 必须是有限数值: %r" % (spec.get("mu0"),))
        spec["mu0"] = mu0
    corr = spec.get("correction")
    if corr is not None and str(corr).lower() not in ("bonferroni", "bh", "none"):
        fail_command("SPEC_INVALID",
                     "correction 仅支持 bonferroni/bh/none: %r" % (corr,))
    if corr and str(corr).lower() != "none":
        spec["correction"] = str(corr).lower()
    else:
        spec["correction"] = None
    force = spec.get("force")
    if force is not None and force not in _TESTS_ALLOWED[design]:
        fail_command("SPEC_INVALID",
                     "spec.force=%r 与 design=%s 不兼容（允许 %s）"
                     % (force, design, "/".join(_TESTS_ALLOWED[design])))
    return spec


def _resolve_seed(ns, spec):
    s = getattr(ns, "seed", None)
    if s is None:
        s = spec.get("seed", DEFAULT_SEED)
    try:
        return int(s)
    except (TypeError, ValueError):
        fail_command("SPEC_INVALID", "seed 必须为整数: %r" % (s,))


def _load_csv_rows(path):
    if not os.path.exists(path):
        fail_command("INPUT_NOT_FOUND", "%s does not exist" % path, {"path": path})
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (path, exc),
                     {"path": path})
    if b"\x00" in raw[:4096] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        fail_command("FILE_CORRUPT", "CSV 含 NUL 字节: %s" % path, {"path": path})
    attempts = ["utf-16"] if raw.startswith((b"\xff\xfe", b"\xfe\xff")) \
        else ["utf-8-sig", "gb18030"]
    last = None
    for enc in attempts:
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError as exc:
            last = exc
            continue
        try:
            reader = csv.DictReader(io.StringIO(text, newline=""))
            fields = reader.fieldnames
            if not fields or len(fields) != len(set(fields)):
                fail_command("FILE_CORRUPT", "CSV 表头为空或重复: %s" % path)
            rows = [dict(r) for r in reader]
        except csv.Error as exc:
            fail_command("FILE_CORRUPT", "CSV 解析失败 %s: %s" % (path, exc))
        if not rows:
            fail_command("EMPTY_TABLE", "CSV 无数据行: %s" % path)
        return rows, [str(f) for f in fields], enc
    fail_command("ENCODING_UNKNOWN", "CSV 严格解码失败 %s: %s" % (path, last))


def _write_json(path, obj):
    target = os.path.abspath(path)
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".statskit-",
                               dir=os.path.dirname(target) or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=2, allow_nan=False)
            fh.write("\n")
        os.replace(tmp, target)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


# ================================================================ 数据抽取

def _need_columns(env, spec, fields, cols):
    """spec 声明的列必须在 CSV 中存在，否则 DESIGN_MISMATCH（结构冲突）。"""
    ok = True
    for key, col in cols:
        if not col:
            add_violation(env, "DESIGN_MISMATCH", target="spec.%s" % key,
                          expected="spec 中给出 %s 列名" % key,
                          actual="缺失", locator="spec")
            ok = False
        elif col not in fields:
            add_violation(env, "DESIGN_MISMATCH", target=col,
                          expected="CSV 中存在列 %r" % col,
                          actual="CSV 列: %s" % ", ".join(fields),
                          locator="spec.%s" % key)
            ok = False
    return ok


def _extract(env, spec, rows, fields):
    """按 design 把 CSV 抽成 groups / differences；结构冲突 → None（已记违例）。

    返回 {'kind', 'groups', 'group_names', 'differences', 'difference_label',
           'aligned', 'dropped', 'descriptives', 'mu0'}。
    """
    design = spec["design"]
    vcol = spec.get("value")
    dropped = []
    if design in ("independent_two", "independent_multi"):
        gcol = spec.get("groups")
        if not _need_columns(env, spec, fields, (("value", vcol), ("groups", gcol))):
            return None
        groups, totals = {}, {}
        for i, row in enumerate(rows):
            g = str(row.get(gcol, "") or "").strip()
            x = _num(row.get(vcol))
            if not g:
                dropped.append({"row": i + 2, "reason": "empty_group"})
                continue
            totals[g] = totals.get(g, 0) + 1
            if x is None:
                dropped.append({"row": i + 2, "group": g, "reason": "value_not_numeric",
                                "value": repr(row.get(vcol))[:60]})
                continue
            groups.setdefault(g, []).append(x)
        names = sorted(groups)
        if design == "independent_two" and len(totals) != 2:
            add_violation(env, "DESIGN_MISMATCH", target=gcol,
                          expected="independent_two 需要 CSV 中恰好 2 个组",
                          actual="%d 个组: %s" % (len(totals), sorted(totals)))
            return None
        if design == "independent_multi" and len(totals) < 3:
            add_violation(env, "DESIGN_MISMATCH", target=gcol,
                          expected="independent_multi 需要 CSV 中 >=3 个组",
                          actual="%d 个组: %s（两组请改用 independent_two）"
                          % (len(totals), sorted(totals)))
            return None
        if len(names) < 2:
            add_violation(env, "DESIGN_MISMATCH", target=gcol,
                          expected="至少 2 个组含有效数值",
                          actual="%d 个组" % len(names))
            return None
        return {"kind": "independent", "groups": {g: groups[g] for g in names},
                "group_names": names, "differences": None,
                "difference_label": None, "aligned": None, "dropped": dropped,
                "descriptives": {g: _describe(groups[g]) for g in names},
                "mu0": None}
    if design == "paired":
        gcol, pcol = spec.get("groups"), spec.get("paired_id")
        if not _need_columns(env, spec, fields,
                             (("value", vcol), ("groups", gcol), ("paired_id", pcol))):
            return None
        levels = sorted({str(r.get(gcol, "") or "").strip() for r in rows
                         if str(r.get(gcol, "") or "").strip()})
        if len(levels) != 2:
            add_violation(env, "DESIGN_MISMATCH", target=gcol,
                          expected="paired 需要 groups 列恰好 2 个水平",
                          actual="%d 个水平: %s" % (len(levels), levels))
            return None
        try:
            pa = _stat.paired_analysis(rows, pcol,
                                       {"column": gcol, "levels": levels}, vcol)
        except FigkitError as exc:
            add_violation(env, "DESIGN_MISMATCH", target=pcol,
                          expected="每个 paired_id 在两个条件下各至少一个有效值",
                          actual=exc.message)
            return None
        diffs = list(pa["differences"])
        label = pa.get("differences_definition") or ("%s - %s" % (levels[1], levels[0]))
        desc = {c: _describe(pa["values"][c]) for c in pa["conditions"]}
        desc[label] = _describe(diffs)
        return {"kind": "differences", "groups": None,
                "group_names": [label], "differences": diffs,
                "difference_label": label,
                "aligned": {c: pa["values"][c] for c in pa["conditions"]},
                "dropped": dropped + list(pa.get("dropped") or []),
                "pair_exclusions": [d for d in (pa.get("dropped") or [])
                                    if d.get("reason") == "missing_conditions"],
                "descriptives": desc, "mu0": None,
                "paired_warnings": pa.get("warnings") or []}
    # one_sample
    if not _need_columns(env, spec, fields, (("value", vcol),)):
        return None
    mu0 = spec.get("mu0", 0.0)
    observed = []
    for i, row in enumerate(rows):
        x = _num(row.get(vcol))
        if x is None:
            dropped.append({"row": i + 2, "reason": "value_not_numeric",
                            "value": repr(row.get(vcol))[:60]})
        else:
            observed.append(x)
    if not observed:
        add_violation(env, "DESIGN_MISMATCH", target=vcol,
                      expected="value 列含至少 1 个有效数值",
                      actual="全部缺失/非数值")
        return None
    diffs = [x - mu0 for x in observed]
    label = "%s - %.6g" % (vcol, mu0)
    return {"kind": "differences", "groups": None, "group_names": [label],
            "differences": diffs, "difference_label": label,
            "aligned": {vcol: observed}, "dropped": dropped,
            "descriptives": {vcol: _describe(observed), label: _describe(diffs)},
            "mu0": mu0}


# ================================================================ 推荐逻辑

def _variance_screen(groups):
    variances = {g: (statistics.variance(v) if len(v) > 1 else None)
                 for g, v in groups.items()}
    pos = [v for v in variances.values() if v and v > 0]
    ratio = (max(pos) / min(pos)) if pos else None
    return {"group_variances": variances,
            "max_min_ratio": ratio,
            "homogeneity_screen_pass": (ratio is not None
                                        and ratio <= VARIANCE_RATIO_MAX),
            "rule": "max/min<=%.3g 启发式仅用于 ANOVA；Welch t 不要求方差齐性"
                    % VARIANCE_RATIO_MAX}


def _recommend(spec, data):
    """推荐检验：返回 {'test','reasons','not_recommended','screens',...}。"""
    design = spec["design"]
    if design in ("independent_two", "independent_multi"):
        groups = data["groups"]
        screens = {g: _screen(v) for g, v in groups.items()}
        var = _variance_screen(groups)
        parametric = all(s["parametric_screen_pass"] for s in screens.values())
        ratio = var["max_min_ratio"]
        evidence = "; ".join(
            "%s(n=%d, 偏度=%s, 超额峰度=%s, IQR离群=%s)"
            % (g, screens[g]["n"], _fmt(screens[g]["skewness"]),
               _fmt(screens[g]["excess_kurtosis"]), screens[g]["iqr_outliers"])
            for g in groups)
        failed = [g for g in groups if not screens[g]["parametric_screen_pass"]]
        reasons, not_rec = [], []
        if design == "independent_two":
            if parametric:
                test = "welch_t"
                reasons.append("两组均通过分布筛查（%s）" % evidence)
                reasons.append("方差比 max/min=%s：Welch t 不要求方差齐性，此处仅作证据记录"
                               % _fmt(ratio))
                not_rec.append({"test": "mann_whitney_u",
                                "reason": "分布筛查已通过，无需放弃参数法功效；"
                                          "若对筛查存疑可改秩检验"})
            else:
                test = "mann_whitney_u"
                reasons.append("组 %s 未过参数法筛查（%s）"
                               % ("/".join(failed), evidence))
                reasons.append("未过原因: %s" % "; ".join(
                    "%s: %s" % (g, "; ".join(screens[g]["reasons"])) for g in failed))
                not_rec.append({"test": "welch_t",
                                "reason": "至少一组分布筛查未过（偏度/峰度/n<8/零方差），"
                                          "t 标准误口径不可靠"})
        else:
            if parametric and var["homogeneity_screen_pass"]:
                test = "one_way_anova"
                reasons.append("全部 %d 组通过分布筛查（%s）" % (len(groups), evidence))
                reasons.append("方差比 max/min=%s <= %.3g，通过 ANOVA 方差齐性启发式"
                               % (_fmt(ratio), VARIANCE_RATIO_MAX))
                not_rec.append({"test": "kruskal_wallis",
                                "reason": "参数法筛查与方差比均通过，无需降格为秩检验"})
            else:
                test = "kruskal_wallis"
                if not parametric:
                    reasons.append("组 %s 未过参数法筛查（%s）"
                                   % ("/".join(failed), evidence))
                if not var["homogeneity_screen_pass"]:
                    reasons.append("方差比 max/min=%s > %.3g，ANOVA 方差齐性启发式未过"
                                   % (_fmt(ratio), VARIANCE_RATIO_MAX))
                not_rec.append({"test": "one_way_anova",
                                "reason": "分布筛查或方差比未过，F 检验口径不可靠；"
                                          "Kruskal–Wallis 为备选"})
        return {"test": test, "reasons": reasons, "not_recommended": not_rec,
                "screens": screens, "variance_screen": var,
                "alpha": spec["alpha"],
                "declaration": "分布筛查不是正态性证明；推荐基于 design+样本量+筛查，"
                               "最终选择需结合领域惯例人工确认"}
    # paired / one_sample：对差值做筛查
    diffs = data["differences"]
    screen = _screen(diffs)
    parametric = screen["parametric_screen_pass"]
    label = data["difference_label"]
    if design == "paired":
        test = "paired_t" if parametric else "wilcoxon_signed_rank"
        alt = "wilcoxon_signed_rank" if parametric else "paired_t"
    else:
        test = "one_sample_t" if parametric else "wilcoxon_signed_rank"
        alt = "wilcoxon_signed_rank" if parametric else "one_sample_t"
    evidence = ("差值(%s): n=%d, 偏度=%s, 超额峰度=%s, IQR离群=%s"
                % (label, screen["n"], _fmt(screen["skewness"]),
                   _fmt(screen["excess_kurtosis"]), screen["iqr_outliers"]))
    if parametric:
        reasons = ["差值通过分布筛查（%s）" % evidence]
        not_rec = [{"test": alt, "reason": "差值筛查已通过，无需放弃参数法功效"}]
    else:
        reasons = ["差值未过参数法筛查（%s）" % evidence,
                   "未过原因: %s" % "; ".join(screen["reasons"])]
        not_rec = [{"test": alt, "reason": "差值筛查未过，t 标准误口径不可靠；"
                                           "Wilcoxon signed-rank 为备选"}]
    dvar = statistics.variance(diffs) if len(diffs) > 1 else None
    return {"test": test, "reasons": reasons, "not_recommended": not_rec,
            "screens": {"differences": screen},
            "variance_screen": {"difference_variance": dvar,
                                "note": "零差值方差排除 t 检验"},
            "alpha": spec["alpha"],
            "declaration": "分布筛查不是正态性证明；推荐基于 design+样本量+筛查，"
                           "最终选择需结合领域惯例人工确认"}


# ================================================================ 检验内核

def _hedges_J(df):
    return 1.0 - 3.0 / (4.0 * df - 1.0)


def _welch_t(a, b, names):
    n0, n1 = len(a), len(b)
    m0, m1 = statistics.fmean(a), statistics.fmean(b)
    v0, v1 = statistics.variance(a), statistics.variance(b)
    diff = m0 - m1
    se2 = v0 / n0 + v1 / n1
    if se2 <= 0:
        fail_command("ZERO_VARIANCE",
                     "两组方差均为 0，Welch t 分母为 0；请改用秩检验")
    se = math.sqrt(se2)
    df = se2 ** 2 / ((v0 / n0) ** 2 / (n0 - 1) + (v1 / n1) ** 2 / (n1 - 1))
    t = diff / se
    p = _clamp01(2.0 * (1.0 - _stat.t_cdf(abs(t), df)))
    tcrit = _stat.t_ppf(0.975, df)
    sp2 = ((n0 - 1) * v0 + (n1 - 1) * v1) / (n0 + n1 - 2)
    d = diff / math.sqrt(sp2)
    J = _hedges_J(n0 + n1 - 2)
    g = J * d
    se_g = J * math.sqrt((n0 + n1) / (n0 * n1)
                         + d * d / (2.0 * (n0 + n1 - 2)))
    return {
        "test": {"name": "welch_t", "statistic": t, "df": df, "p_value": p,
                 "direction": "%s - %s" % (names[0], names[1])},
        "effect": {"name": "hedges_g", "value": g,
                   "ci": [g - Z975 * se_g, g + Z975 * se_g],
                   "ci_method": "approximate (normal-theory SE, Hedges-Olkin)",
                   "cohens_d": d, "correction_J": J},
        "estimate": {"name": "mean_difference", "value": diff,
                     "ci": [diff - tcrit * se, diff + tcrit * se],
                     "ci_method": "t_exact (Welch t interval)"},
        "methods": {
            "welch_t.statistic": "t=(mean1-mean2)/sqrt(v1/n1+v2/n2)",
            "welch_t.df": "Welch–Satterthwaite: se2^2/((v1/n1)^2/(n1-1)+(v2/n2)^2/(n2-1))",
            "welch_t.p_value": "双侧 p=2*(1-t_cdf(|t|,df))；t_cdf 复用 lib.stat 不完全 Beta 实算",
            "hedges_g": "d=(mean1-mean2)/sp（sp 为合并 SD）；g=J*d，J=1-3/(4(n1+n2-2)-1) 小样本校正",
            "hedges_g.ci": "g±1.96*SE，SE=J*sqrt((n1+n2)/(n1*n2)+d^2/(2(n1+n2-2)))，正态近似（approximate）",
            "mean_difference.ci": "diff±t_ppf(0.975,df)*SE；t_ppf 复用 lib.stat，t 精确",
        }}


def _mann_whitney(a, b, names, seed):
    n0, n1 = len(a), len(b)
    combined = list(a) + list(b)
    rr, ties = _ranks(combined)
    u0 = sum(rr[:n0]) - n0 * (n0 + 1) / 2.0
    mean_u = n0 * n1 / 2.0
    n = n0 + n1
    # σ²_U = n0*n1/12 * ((n+1) - Σ(t³-t)/(n(n-1)))（结校正；与 scipy 口径一致。
    # 已验证参考实现 stats_tool.py 此处为 /24，是标准方差的一半，本模块修正为 /12）
    var_u = n0 * n1 / 12.0 * (n + 1 - sum(t ** 3 - t for t in ties) / (n * (n - 1)))
    sd_u = math.sqrt(var_u) if var_u > 0 else 0.0
    du = u0 - mean_u
    cc = .5 * (1 if du > 0 else -1 if du < 0 else 0)
    z = (du - cc) / sd_u if sd_u > 0 else 0.0
    p = math.erfc(abs(z) / math.sqrt(2.0)) if sd_u > 0 else 1.0
    rb = _rank_biserial(a, b)
    groups = {names[0]: list(a), names[1]: list(b)}
    rb_ci, reps_rb = _bootstrap_ci(
        groups, lambda g: _rank_biserial(g[names[0]], g[names[1]]), seed)
    med_diff = _quantile(a, .5) - _quantile(b, .5)
    md_ci, reps_md = _bootstrap_ci(
        groups, lambda g: _quantile(g[names[0]], .5) - _quantile(g[names[1]], .5),
        seed + 1)
    rb_method = ("bootstrap(seed=%d, reps=%d, percentile)" % (seed, reps_rb)
                 if rb_ci is not None else "approximate（bootstrap 有效重采样不足，CI 不可得）")
    md_method = ("bootstrap(seed=%d, reps=%d, percentile)" % (seed + 1, reps_md)
                 if md_ci is not None else "approximate（bootstrap 有效重采样不足，CI 不可得）")
    return {
        "test": {"name": "mann_whitney_u", "statistic": u0, "df": None,
                 "p_value": p, "z_approximation": z,
                 "tie_correction": True, "continuity_correction": True,
                 "direction": "%s - %s" % (names[0], names[1])},
        "effect": {"name": "rank_biserial_correlation", "value": rb,
                   "ci": rb_ci, "ci_method": rb_method,
                   "note": "rank-biserial=2U1/(n1n2)-1；正值偏向第一组取值更大（approx 量纲）"},
        "estimate": {"name": "median_difference", "value": med_diff,
                     "ci": md_ci, "ci_method": md_method},
        "randomness": {"seed": seed, "bootstrap_reps": BOOT_REPS,
                       "effective_reps": {"effect": reps_rb, "estimate": reps_md}},
        "methods": {
            "mann_whitney_u.statistic": "U1=R1-n1(n1+1)/2（合并秩，平均秩处理结）",
            "mann_whitney_u.p_value": "正态近似 z（结校正+连续性校正 0.5），p=erfc(|z|/sqrt(2))，双侧",
            "rank_biserial_correlation": "2*U1/(n1*n2)-1",
            "bootstrap": "random.Random(seed) 组内有放回 %d 次，百分位 2.5%%/97.5%%" % BOOT_REPS,
        }}


def _one_way_anova(groups, seed):
    names = list(groups)
    allv = [x for g in names for x in groups[g]]
    n, k = len(allv), len(names)
    grand = statistics.fmean(allv)
    ssb = sum(len(groups[g]) * (statistics.fmean(groups[g]) - grand) ** 2 for g in names)
    ssw = sum((x - statistics.fmean(groups[g])) ** 2 for g in names for x in groups[g])
    dfb, dfw = k - 1, n - k
    if ssw <= 0:
        fail_command("ZERO_VARIANCE",
                     "组内平方和为 0，ANOVA 分母为 0；请改用 Kruskal–Wallis")
    f = (ssb / dfb) / (ssw / dfw)
    p = _clamp01(_stat.f_sf(f, dfb, dfw))
    eta2 = _eta_squared(groups)
    eta_ci, reps = _bootstrap_ci(groups, _eta_squared, seed)
    eta_method = ("bootstrap(seed=%d, reps=%d, percentile)" % (seed, reps)
                  if eta_ci is not None else "approximate（bootstrap 有效重采样不足，CI 不可得）")
    means, mean_cis = {}, {}
    for g in names:
        vals = groups[g]
        m = statistics.fmean(vals)
        means[g] = m
        if len(vals) > 1:
            se = statistics.stdev(vals) / math.sqrt(len(vals))
            tc = _stat.t_ppf(0.975, len(vals) - 1)
            mean_cis[g] = [m - tc * se, m + tc * se]
        else:
            mean_cis[g] = None
    return {
        "test": {"name": "one_way_anova", "statistic": f, "df": [dfb, dfw],
                 "p_value": p},
        "effect": {"name": "eta_squared", "value": eta2, "ci": eta_ci,
                   "ci_method": eta_method,
                   "note": "η²=SSB/SST：组间变异占总变异比例"},
        "estimate": {"name": "group_means", "value": means, "ci": mean_cis,
                     "ci_method": "t_exact (one-group t intervals, per group)"},
        "randomness": {"seed": seed, "bootstrap_reps": BOOT_REPS,
                       "effective_reps": {"effect": reps}},
        "methods": {
            "one_way_anova.statistic": "F=(SSB/(k-1))/(SSW/(n-k))",
            "one_way_anova.p_value": "p=f_sf(F, k-1, n-k)；f_sf 复用 lib.stat 不完全 Beta 实算",
            "eta_squared": "SSB/SST",
            "bootstrap": "random.Random(seed) 组内有放回 %d 次，百分位 2.5%%/97.5%%" % BOOT_REPS,
        }}


def _kruskal_wallis(groups, seed):
    names = list(groups)
    h, df, p, eps = _kruskal_core(groups)
    eps_ci, reps = _bootstrap_ci(groups, _epsilon_squared, seed)
    eps_method = ("bootstrap(seed=%d, reps=%d, percentile)" % (seed, reps)
                  if eps_ci is not None else "approximate（bootstrap 有效重采样不足，CI 不可得）")
    medians = {g: _quantile(v, .5) for g, v in groups.items()}
    return {
        "test": {"name": "kruskal_wallis", "statistic": h, "df": df,
                 "p_value": p, "tie_correction": True},
        "effect": {"name": "epsilon_squared", "value": eps, "ci": eps_ci,
                   "ci_method": eps_method,
                   "note": "ε²=(H-k+1)/(n-k)，截断到[0,1]；approx 量纲"},
        "estimate": {"name": "group_medians", "value": medians, "ci": None,
                     "ci_method": "approximate（未假设位置平移，不构造中位数差 CI；"
                                  "以效应量 CI 与各组描述分位数为准）"},
        "randomness": {"seed": seed, "bootstrap_reps": BOOT_REPS,
                       "effective_reps": {"effect": reps}},
        "methods": {
            "kruskal_wallis.statistic": "H=12/(n(n+1))*Σ(Ri²/ni)-3(n+1)，含结校正",
            "kruskal_wallis.p_value": "p=χ²_sf(H, k-1)=Q((k-1)/2, H/2)（gamma 连分式/级数实算，移植自已验证参考实现）",
            "epsilon_squared": "(H-k+1)/(n-k)，截断[0,1]",
            "bootstrap": "random.Random(seed) 组内有放回 %d 次，百分位 2.5%%/97.5%%" % BOOT_REPS,
        }}


def _ttest_differences(diffs, test_name, label):
    n = len(diffs)
    mean = statistics.fmean(diffs)
    sd = statistics.stdev(diffs)
    if sd == 0:
        fail_command("ZERO_VARIANCE",
                     "差值方差为 0，t 检验分母为 0；请改用 wilcoxon_signed_rank")
    se = sd / math.sqrt(n)
    t = mean / se
    df = n - 1
    p = _clamp01(2.0 * (1.0 - _stat.t_cdf(abs(t), df)))
    tcrit = _stat.t_ppf(0.975, df)
    dz = mean / sd
    J = _hedges_J(df)
    g = J * dz
    se_g = J * math.sqrt(1.0 / n + dz * dz / (2.0 * df))
    return {
        "test": {"name": test_name, "statistic": t, "df": df, "p_value": p,
                 "direction": label},
        "effect": {"name": "hedges_dz", "value": g,
                   "ci": [g - Z975 * se_g, g + Z975 * se_g],
                   "ci_method": "approximate (normal-theory SE)",
                   "cohens_dz": dz, "correction_J": J},
        "estimate": {"name": "mean_difference", "value": mean,
                     "ci": [mean - tcrit * se, mean + tcrit * se],
                     "ci_method": "t_exact (paired/one-sample t interval)"},
        "methods": {
            "%s.statistic" % test_name: "t=mean(d)/(sd(d)/sqrt(n))，d 为差值",
            "%s.p_value" % test_name: "双侧 p=2*(1-t_cdf(|t|,n-1))；t_cdf 复用 lib.stat",
            "hedges_dz": "dz=mean(d)/sd(d)；g=J*dz，J=1-3/(4(n-1)-1)",
            "hedges_dz.ci": "g±1.96*SE，SE=J*sqrt(1/n+dz^2/(2(n-1)))，正态近似（approximate）",
            "mean_difference.ci": "mean±t_ppf(0.975,n-1)*SE；t_ppf 复用 lib.stat，t 精确",
        }}


def _wilcoxon(diffs, label, seed):
    n = len(diffs)
    nz = [x for x in diffs if x != 0]
    m = len(nz)
    rr, ties = _ranks([abs(x) for x in nz])
    wplus = sum(r for r, x in zip(rr, nz) if x > 0)
    total = m * (m + 1) / 2.0
    wminus = total - wplus
    var = m * (m + 1) * (2 * m + 1) / 24.0 - sum(t ** 3 - t for t in ties) / 48.0
    delta = wplus - total / 2.0
    cc = .5 * (1 if delta > 0 else -1 if delta < 0 else 0)
    z = (delta - cc) / math.sqrt(var) if var > 0 else 0.0
    p = math.erfc(abs(z) / math.sqrt(2.0)) if (m > 0 and var > 0) else 1.0
    rb = (wplus - wminus) / total if total else 0.0
    se_rb = math.sqrt((2.0 * m + 1.0) / (3.0 * m * (m + 1.0))) if m else None
    rb_ci = ([max(-1.0, rb - Z975 * se_rb), min(1.0, rb + Z975 * se_rb)]
             if se_rb else None)
    med = _quantile(diffs, .5)
    med_ci, reps = _bootstrap_ci({"d": list(diffs)},
                                 lambda g: _quantile(g["d"], .5), seed)
    med_method = ("bootstrap(seed=%d, reps=%d, percentile；差值中位数的描述性区间)"
                  % (seed, reps) if med_ci is not None
                  else "approximate（bootstrap 有效重采样不足，CI 不可得）")
    return {
        "test": {"name": "wilcoxon_signed_rank", "statistic": wplus, "df": None,
                 "p_value": p, "nonzero_differences": m,
                 "zero_differences": n - m, "z_approximation": z,
                 "tie_correction": True, "continuity_correction": True,
                 "direction": label},
        "effect": {"name": "matched_pairs_rank_biserial", "value": rb,
                   "ci": rb_ci,
                   "ci_method": "approximate (normal-theory SE under tie-adjusted W)",
                   "note": "(W+ - W-)/(W+ + W-)；approx 量纲"},
        "estimate": {"name": "median_difference", "value": med,
                     "ci": med_ci, "ci_method": med_method},
        "randomness": {"seed": seed, "bootstrap_reps": BOOT_REPS,
                       "effective_reps": {"estimate": reps}},
        "warning": "非参数区间是近似/bootstrap 区间；不把 Wilcoxon 自动解释为中位数检验",
        "methods": {
            "wilcoxon_signed_rank.statistic": "W+=正差值|d|秩和（剔除零差值，平均秩处理结）",
            "wilcoxon_signed_rank.p_value": "正态近似 z（结校正+连续性校正 0.5），p=erfc(|z|/sqrt(2))，双侧",
            "matched_pairs_rank_biserial": "(W+ - W-)/(W+ + W-)",
            "bootstrap": "random.Random(seed) 对差值有放回 %d 次，百分位 2.5%%/97.5%%" % BOOT_REPS,
        }}


# ================================================================ 多重比较

def _adjust_pvalues(pvals, method):
    """Bonferroni 或 Benjamini–Hochberg 校正，返回与输入等长的调整后 p。"""
    m = len(pvals)
    if method == "bonferroni":
        return [min(1.0, p * m) for p in pvals]
    order = sorted(range(m), key=lambda i: pvals[i])
    adj = [None] * m
    running = 1.0
    for rank in range(m - 1, -1, -1):
        i = order[rank]
        running = min(running, pvals[i] * m / (rank + 1))
        adj[i] = min(1.0, running)
    return adj


def _pairwise(spec, data, screens, seed):
    """多组全部两两配对检验 + 多重比较校正（spec.pairwise 开启时）。"""
    names = data["group_names"]
    groups = data["groups"]
    items = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = groups[names[i]], groups[names[j]]
            ok = (screens[names[i]]["parametric_screen_pass"]
                  and screens[names[j]]["parametric_screen_pass"])
            if ok and len(a) > 1 and len(b) > 1:
                core = _welch_t(a, b, (names[i], names[j]))
            else:
                core = _mann_whitney(a, b, (names[i], names[j]),
                                     seed + 1000 + i * 97 + j)
            items.append({"pair": [names[i], names[j]],
                          "test": core["test"], "effect": core["effect"],
                          "estimate": core["estimate"]})
    if not items:
        return [], {"method": "not_applicable", "family_size": 0}
    method = spec.get("correction") or "bonferroni"
    raw = [it["test"]["p_value"] for it in items]
    adj = _adjust_pvalues(raw, method)
    for it, pa in zip(items, adj):
        it["test"]["p_raw"] = it["test"]["p_value"]
        it["test"]["p_adjusted"] = pa
        it["test"]["adjustment"] = method
        it["test"]["significance_uses"] = "p_adjusted"
    return items, {"method": method, "family_size": len(items),
                   "family": "全部两两配对（family 定义需人工确认）",
                   "p_adjust_rule": ("min(1, p*m)" if method == "bonferroni"
                                     else "BH: adj_p(i)=min_{j>=i}(m/j*p_(j))，单调化")}


# ================================================================ 结论与审计

def _sentence(test_name, names, core):
    """模板化结论句："{A} vs {B}: t(df)=x, p=y, d=z, 95%CI[...]"。"""
    t = core["test"]
    e = core["effect"]
    ci = e.get("ci")
    ci_s = ("[%s, %s]" % (_fmt(ci[0]), _fmt(ci[1]))
            if isinstance(ci, list) and len(ci) == 2
            and all(_finite(x) for x in ci) else "[CI 不可得]")
    join = " vs ".join(names)
    p_s = _fmt(t.get("p_value"))
    stat_s = _fmt(t.get("statistic"))
    eff_s = _fmt(e.get("value"))
    if test_name == "welch_t":
        return "%s: t(%.2f)=%s, p=%s, g=%s, 95%%CI%s" % (
            join, t["df"], stat_s, p_s, eff_s, ci_s)
    if test_name in ("paired_t", "one_sample_t"):
        return "%s: t(%d)=%s, p=%s, dz=%s, 95%%CI%s" % (
            join, t["df"], stat_s, p_s, eff_s, ci_s)
    if test_name == "mann_whitney_u":
        return "%s: U=%s, p=%s, rank-biserial=%s, 95%%CI%s (bootstrap)" % (
            join, stat_s, p_s, eff_s, ci_s)
    if test_name == "one_way_anova":
        return "%s: F(%d,%d)=%s, p=%s, η²=%s, 95%%CI%s" % (
            join, t["df"][0], t["df"][1], stat_s, p_s, eff_s, ci_s)
    if test_name == "kruskal_wallis":
        return "%s: H(%d)=%s, p=%s, ε²=%s(approx), 95%%CI%s" % (
            join, t["df"], stat_s, p_s, eff_s, ci_s)
    if test_name == "wilcoxon_signed_rank":
        return "%s: W+=%s, p=%s, rank-biserial=%s, 95%%CI%s (approx/bootstrap)" % (
            join, stat_s, p_s, eff_s, ci_s)
    return "%s: %s=%s, p=%s" % (join, test_name, stat_s, p_s)


def _explanation(test_name, p, alpha, effect, significant, forced, rec_test):
    """区分统计显著与实际意义；写入 metrics.explanation。"""
    parts = []
    parts.append("p=%s %s α=%.4g：%s"
                 % (_fmt(p), "<" if significant else ">=",
                    alpha, "达到统计显著阈值" if significant else
                    "未达到统计显著阈值（不等于证明无效）"))
    mag = abs(effect["value"]) if _finite(effect.get("value")) else None
    if significant and mag is not None and mag < 0.2 \
            and effect.get("name") in ("hedges_g", "hedges_dz"):
        parts.append("|%s|=%s<0.2：即使 p<0.05，效应量微小，实际意义有限；"
                     "统计显著 ≠ 实际重要" % (effect["name"], _fmt(mag)))
    elif mag is not None and effect.get("name") in ("hedges_g", "hedges_dz"):
        band = ("小" if mag < 0.5 else "中" if mag < 0.8 else "大")
        parts.append("|%s|=%s（约%s效应，Cohen 启发式）；实际意义仍需领域阈值判断"
                     % (effect["name"], _fmt(mag), band))
    if forced and forced != rec_test:
        parts.append("注意：检验 %s 由 spec.force 显式指定，偏离推荐 %s，"
                     "已按铁律记录" % (forced, rec_test))
    parts.append("p 值不表示效应大小，也不是因果证明；分布筛查不证明正态性；"
                 "CI 不是个体取值范围")
    return "；".join(parts)


def _audit_ci_labels(env, result):
    """CI_METHOD_UNSTATED：每个 effect/estimate（含 pairwise）必须有 ci_method。"""
    def chk(entry, path):
        if not isinstance(entry, dict):
            return
        if not entry.get("ci_method"):
            add_violation(env, "CI_METHOD_UNSTATED", target=path,
                          expected="ci_method 标注：t_exact / bootstrap(seed) / approximate",
                          actual="缺失")

    chk(result.get("effect"), "effect")
    chk(result.get("estimate"), "estimate")
    for i, pw in enumerate(result.get("pairwise") or []):
        chk(pw.get("effect"), "pairwise[%d].effect" % i)
        chk(pw.get("estimate"), "pairwise[%d].estimate" % i)


def _audit_assumptions(env, rec):
    """ASSUMPTION_UNCHECKED：检验前必须完成分布筛查。"""
    screens = rec.get("screens")
    if not screens or any(s is None for s in screens.values()):
        add_violation(env, "ASSUMPTION_UNCHECKED", target="distribution_screen",
                      expected="检验前完成偏度/峰度/IQR 分布筛查",
                      actual="筛查缺失")


def _small_n_guard(env, spec, data):
    """N_TOO_SMALL / 探索性标注。返回 exploratory(bool)。n<3 不崩，仅标记。"""
    if data["kind"] == "independent":
        nsizes = {g: len(v) for g, v in data["groups"].items()}
    else:
        nsizes = {data["difference_label"]: len(data["differences"])}
    min_n = min(nsizes.values()) if nsizes else 0
    exploratory = bool(spec.get("exploratory")) or min_n < MIN_N_INFER
    if min_n < MIN_N_INFER:
        if not spec.get("exploratory"):
            add_violation(env, "N_TOO_SMALL", target="sample_size",
                          expected="每组 n>=%d 或 spec.exploratory=true" % MIN_N_INFER,
                          actual="最小 n=%d（%s）"
                          % (min_n, ", ".join("%s:%d" % kv for kv in nsizes.items())))
        mark_unchecked(env, "p 值与置信区间",
                       "最小样本量 n=%d<%d：结果仅作探索性参考"
                       % (min_n, MIN_N_INFER))
    if min_n < 3:
        mark_unchecked(env, "推断结论",
                       "n<3：检验力极低，仅探索性描述，不作推断依据")
    return exploratory, min_n


def _persist(env, ns, out_obj, default_name):
    """写 ns.out（或 outdir/default_name）；都没有则全量进 metrics。"""
    out = getattr(ns, "out", None)
    if not out and getattr(ns, "outdir", None):
        out = os.path.join(ns.outdir, default_name)
    if out:
        target = _write_json(out, out_obj)
        bind_artifact(env, target)
        return target
    mark_unchecked(env, "输出文件",
                   "未提供 --out/--outdir，完整结果仅写入 metrics.result")
    env["metrics"]["result"] = out_obj
    return None


# ================================================================ 命令实现

def cmd_recommend(env, ns):
    """按 design + 样本量 + 分布筛查推荐检验（ns.csv + ns.spec）。"""
    csv_path = _resolve_csv(ns)
    spec = _load_spec(ns)
    rows, fields, enc = _load_csv_rows(csv_path)
    env["next_actions"].extend([
        "人工确认推荐检验与领域惯例一致后再执行 infer（推荐不是裁定）",
        "若分布筛查结论与直方图/Q-Q 图直觉冲突，以图形人工复核为准",
        "确认后执行: python3 datakit.py infer --csv <csv> --spec <spec> --out result.json",
    ])
    data = _extract(env, spec, rows, fields)
    if data is None:
        env["summary"] = "spec 设计与 CSV 结构冲突（DESIGN_MISMATCH），未给出推荐"
        env["next_actions"].insert(
            0, "按 violations 修正 spec 的 design/列名或补齐 CSV 结构后重跑 recommend")
        return
    rec = _recommend(spec, data)
    _audit_assumptions(env, rec)
    exploratory, min_n = _small_n_guard(env, spec, data)
    out_obj = {
        "tool": "datakit/statskit", "statskit_version": MODULE_VERSION,
        "command": "recommend", "status": "completed",
        "input": {"csv": os.path.abspath(csv_path),
                  "csv_sha256": sha256_file(csv_path),
                  "csv_encoding": enc,
                  "spec": os.path.abspath(getattr(ns, "spec")),
                  "spec_sha256": sha256_file(getattr(ns, "spec"))},
        "design": spec["design"], "alpha": spec["alpha"],
        "exploratory": exploratory, "min_group_n": min_n,
        "groups": data["group_names"],
        "descriptive_statistics": data["descriptives"],
        "screening": rec["screens"],
        "variance_screen": rec["variance_screen"],
        "recommendation": {"test": rec["test"], "reasons": rec["reasons"],
                           "not_recommended": rec["not_recommended"],
                           "declaration": rec["declaration"]},
        "dropped": data["dropped"],
        "methods": {
            "screening": "偏度/峰度/IQR 筛查（n>=%d, |skew|<=%.3g, |excess_kurt|<=%.3g, SD>0）"
                         % (MIN_N_SCREEN, SKEW_MAX, KURT_MAX),
            "variance_ratio": "max/min 组方差比，阈值 %.3g（仅 ANOVA 分支使用）"
                              % VARIANCE_RATIO_MAX,
        },
    }
    env["metrics"].update({
        "design": spec["design"], "alpha": spec["alpha"],
        "recommended_test": rec["test"],
        "reasons": rec["reasons"],
        "not_recommended": rec["not_recommended"],
        "screening": rec["screens"],
        "variance_screen": rec["variance_screen"],
        "descriptive_statistics": data["descriptives"],
        "exploratory": exploratory,
        "methods": out_obj["methods"],
    })
    _persist(env, ns, out_obj, "recommend.json")
    env["summary"] = "推荐检验: %s（design=%s, %s）" % (
        rec["test"], spec["design"],
        ", ".join("%s n=%d" % (g, (data["descriptives"][g] or {}).get("n", 0))
                  for g in data["group_names"][:6]))


def cmd_infer(env, ns):
    """按 recommend 结论执行检验，输出 result.json（ns.out）。"""
    csv_path = _resolve_csv(ns)
    spec = _load_spec(ns)
    seed = _resolve_seed(ns, spec)
    rows, fields, enc = _load_csv_rows(csv_path)
    env["next_actions"].extend([
        "人工核对 result.json 中 methods 的计算口径与 screening 结论是否符合领域要求",
        "统计显著不等于实际重要：请领域专家设定最小重要效应阈值后复核 effect",
        "多重比较族定义（全部两两配对）需人工确认",
        "交付前把 result.json 作为工件绑定到 datakit.py audit",
    ])
    data = _extract(env, spec, rows, fields)
    if data is None:
        env["summary"] = "spec 设计与 CSV 结构冲突（DESIGN_MISMATCH），未执行检验"
        env["next_actions"].insert(
            0, "按 violations 修正 spec 的 design/列名或补齐 CSV 结构后重跑 infer")
        return
    rec = _recommend(spec, data)
    _audit_assumptions(env, rec)
    exploratory, min_n = _small_n_guard(env, spec, data)

    forced = spec.get("force")
    chosen = forced or rec["test"]
    if forced and forced != rec["test"]:
        mark_unchecked(env, "检验选择",
                       "spec.force=%s 显式偏离推荐 %s（按铁律记录，不阻断）"
                       % (forced, rec["test"]))
    # TEST_DESIGN_MISMATCH：与既有 recommend 结论（--analysis）不符且未 force
    prior_path = getattr(ns, "analysis", None)
    if prior_path:
        prior = read_json(prior_path)
        prior_test = None
        if isinstance(prior, dict):
            prior_test = ((prior.get("recommendation") or {}).get("test")
                          or ((prior.get("metrics") or {}).get("recommended_test")))
        if prior_test and prior_test != chosen and not forced:
            add_violation(env, "TEST_DESIGN_MISMATCH", target="test",
                          expected="执行 %s（recommend 结论，见 %s）"
                          % (prior_test, prior_path),
                          actual=chosen, locator="spec.force",
                          note="如需偏离，请在 spec 中显式设置 force")

    # 可计算性守卫：每组至少 2 个值才能估计方差
    if data["kind"] == "independent":
        too_thin = [g for g in data["group_names"] if len(data["groups"][g]) < 2]
    else:
        too_thin = [data["difference_label"]] if len(data["differences"]) < 2 else []
    if too_thin:
        add_violation(env, "SAMPLE_TOO_SMALL", target=",".join(too_thin),
                      expected="每组至少 2 个有效观测以估计方差",
                      actual="n<2")
        mark_unchecked(env, "检验统计量", "n<2：仅输出描述统计，不执行检验")
        result = {
            "tool": "datakit/statskit", "statskit_version": MODULE_VERSION,
            "command": "infer", "status": "descriptive_only",
            "design": spec["design"], "alpha": spec["alpha"],
            "exploratory": True, "groups": data["group_names"],
            "descriptive_statistics": data["descriptives"],
            "screening": rec["screens"], "recommendation": {
                "test": rec["test"], "reasons": rec["reasons"],
                "not_recommended": rec["not_recommended"]},
            "dropped": data["dropped"],
        }
        env["metrics"].update({"status": "descriptive_only",
                               "descriptive_statistics": data["descriptives"],
                               "explanation": "样本量不足（n<2），仅输出描述统计，"
                                              "未执行检验"})
        _persist(env, ns, result, "result.json")
        env["summary"] = "样本量不足（n<2），仅输出描述统计"
        return

    # 执行检验
    if chosen == "welch_t":
        names = data["group_names"]
        core = _welch_t(data["groups"][names[0]], data["groups"][names[1]], names)
    elif chosen == "mann_whitney_u":
        names = data["group_names"]
        core = _mann_whitney(data["groups"][names[0]], data["groups"][names[1]],
                             names, seed)
    elif chosen == "one_way_anova":
        core = _one_way_anova(data["groups"], seed)
    elif chosen == "kruskal_wallis":
        core = _kruskal_wallis(data["groups"], seed)
    elif chosen in ("paired_t", "one_sample_t"):
        core = _ttest_differences(data["differences"], chosen,
                                  data["difference_label"])
    elif chosen == "wilcoxon_signed_rank":
        core = _wilcoxon(data["differences"], data["difference_label"], seed)
    else:
        fail_command("TEST_UNKNOWN", "未知检验: %r" % chosen)

    # 多重比较（仅多组且 spec.pairwise 开启）
    pairwise, multiplicity = [], {"method": "not_applicable", "family_size": 0}
    if spec["design"] == "independent_multi" and spec.get("pairwise"):
        pairwise, multiplicity = _pairwise(spec, data, rec["screens"], seed)
    elif spec.get("pairwise"):
        mark_unchecked(env, "pairwise",
                       "pairwise 仅对 independent_multi 有意义，当前 design=%s，已忽略"
                       % spec["design"])

    p = core["test"]["p_value"]
    alpha = spec["alpha"]
    significant = _finite(p) and p < alpha
    names = data["group_names"]
    sentence = _sentence(chosen, names, core)
    explanation = _explanation(chosen, p, alpha, core["effect"],
                               bool(significant), forced, rec["test"])

    result = {
        "tool": "datakit/statskit", "statskit_version": MODULE_VERSION,
        "command": "infer", "status": "completed",
        "input": {"csv": os.path.abspath(csv_path),
                  "csv_sha256": sha256_file(csv_path),
                  "csv_encoding": enc,
                  "spec": os.path.abspath(getattr(ns, "spec")),
                  "spec_sha256": sha256_file(getattr(ns, "spec"))},
        "design": spec["design"], "alpha": alpha,
        "exploratory": exploratory, "min_group_n": min_n,
        "forced": bool(forced), "force": forced,
        "groups": names,
        "mu0": data.get("mu0"),
        "difference_label": data.get("difference_label"),
        "descriptive_statistics": data["descriptives"],
        "screening": rec["screens"],
        "variance_screen": rec["variance_screen"],
        "recommendation": {"test": rec["test"], "reasons": rec["reasons"],
                           "not_recommended": rec["not_recommended"],
                           "declaration": rec["declaration"]},
        "test": core["test"],
        "effect": core["effect"],
        "estimate": core["estimate"],
        "pairwise": pairwise,
        "multiplicity": multiplicity,
        "conclusion": sentence,
        "statistically_significant": bool(significant),
        "explanation": explanation,
        "methods": core.get("methods") or {},
        "randomness": core.get("randomness") or {"seed": seed, "bootstrap_reps": 0},
        "dropped": data["dropped"],
        "warnings": ([core["warning"]] if core.get("warning") else [])
                    + list(data.get("paired_warnings") or []),
        "limitations": ["结论仅适用于当前 spec 口径、设计与已记录剔除规则",
                        "CI 不是个体取值范围",
                        "分布筛查不证明正态性；p 值不是因果证明"],
    }
    _audit_ci_labels(env, result)
    _persist(env, ns, result, "result.json")
    env["metrics"].update({
        "design": spec["design"], "alpha": alpha, "seed": seed,
        "recommended_test": rec["test"], "executed_test": chosen,
        "forced": bool(forced),
        "test": core["test"], "effect": core["effect"],
        "estimate": core["estimate"],
        "descriptive_statistics": data["descriptives"],
        "screening": rec["screens"],
        "pairwise": pairwise, "multiplicity": multiplicity,
        "conclusion": sentence,
        "statistically_significant": bool(significant),
        "explanation": explanation,
        "exploratory": exploratory,
        "methods": core.get("methods") or {},
    })
    env["summary"] = sentence
