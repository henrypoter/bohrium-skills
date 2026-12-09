#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stat.py — sci-figure 科研统计与标定内核（纯 Python 3 标准库）。

本模块是 DSH 插件产品 sci-figure 的共享内核 `stat/core`（见
docs/ENGINE-CONTRACT.md「共享内核」表），由 12 月赛已验证提交代码产品化重构而来：

  - 技术重复聚合、配对整体剔除、算术/几何均值、SD/SEM/CI95(t 分布)、
    非正值 log 口径处理  ← competition-p5/dec-graphics-q8/scripts/stats_core.py
  - 物理像素尺寸单位换算（µm/μm/um/nm…）、显示范围统一（0.5/99.5 百分位）、
    比例尺 length_px = round(物理长度 / 像素尺寸)
                          ← competition-p5/dec-graphics-q7/make_figure.py
  - Cohen's kappa 与已知值 selftest 例程
                          ← competition-p5/dec-plugins-q2/scripts/collab_tool.py
  - 单位换算（Ah→mAh、mg/g）、工步识别（充/放/搁置，中英文关键词）、
    指标口径 cumulative/per_step、缺数据不补造
                          ← competition-p5/dec-graphics-q6/scripts/battery_lib.py

改进：t 分位数由查表升级为不完全 Beta 函数实算（t_ppf），新增 F 分布生存函数
（f_sf，供 ANOVA 类需求）、轴标定三分支闭包（linear/log/height_ratio）、
missing_policy 显式缺失策略、selftest() 已知值守护。

铁律（与 envelope.py / ENGINE-CONTRACT.md 对齐）：
  1. 仅标准库（math / statistics）。禁止 numpy/scipy。
  2. 失败一律 FigkitError（来自 .envelope）；空数组、单样本、None/非数值、
     除零、log 非正值 → 明确 FigkitError 或记入 dropped/warnings，
     绝不抛裸异常，绝不静默置零。
  3. 不做数值静默：类型不符必须记入 dropped/warnings 留痕。
  4. selftest() 已知值守护，任一不符 raise FigkitError('SELFTEST_FAILED', ...)。
"""
import math
import statistics

try:  # 包内引用（figkit 引擎）
    from .envelope import FigkitError, fail_command
except ImportError:  # 允许脱离包上下文直接运行 selftest
    from envelope import FigkitError, fail_command

__all__ = [
    "summarize", "t_ppf", "t_cdf", "f_sf",
    "aggregate_replicates", "paired_analysis",
    "cohens_kappa",
    "UNIT_FACTORS", "convert", "pixel_size", "scalebar_pixels",
    "axis_calibrate", "display_range",
    "classify_steps", "cycle_metrics", "missing_policy",
    "selftest",
]

MODULE_VERSION = "1.0.0"

# 双侧 95% t 临界值表（df=1..30），来自 dec-graphics-q8 stats_core.py。
# 仅用于 selftest 与 t_ppf 交叉校验；生产路径一律走不完全 Beta 实算。
T975 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
        2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
        2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042]


# ================================================================ 基础工具

def _warn_once(warnings, msg):
    if msg not in warnings:
        warnings.append(msg)


def _to_finite_float(v):
    """尽力把单元格解析为有限浮点数。返回 (value, None) 或 (None, reason)。

    绝不静默置零：None/空串/缺失记号/非数值/非有限值都带 reason 返回。
    bool 是 int 的子类，但语义上不是测量值，明确拒绝。
    """
    if v is None:
        return None, "none_value"
    if isinstance(v, bool):
        return None, "bool_not_numeric"
    if isinstance(v, (int, float)):
        x = float(v)
    elif isinstance(v, str):
        t = v.strip()
        if t.lower() in ("", "na", "n/a", "-", "--", "null", "none", "nan"):
            return None, "missing_token"
        try:
            x = float(t.replace(",", ""))
        except ValueError:
            return None, "not_a_number"
    else:
        return None, "not_a_number"
    if math.isnan(x) or math.isinf(x):
        return None, "non_finite"
    return x, None


def _require_finite(x, code, what):
    v, reason = _to_finite_float(x)
    if v is None:
        raise FigkitError(code, "%s 不是有限数值（%s）: %r" % (what, reason, x),
                          {"what": what, "value": repr(x), "reason": reason})
    return v


def _mean(xs):
    return sum(xs) / len(xs)


def _sample_sd(xs):
    """样本标准差（n-1）；n<2 返回 None（不可估计，不是 0）。"""
    if len(xs) < 2:
        return None
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


# ================================================================ 分布函数
# t / F 分布：正则化不完全 Beta 函数 I_x(a,b) 实算（Numerical Recipes betacf
# 连分式），不查表、不依赖第三方库。

def _betacf(a, b, x):
    """不完全 Beta 的连分式部分（Lentz 算法）。"""
    max_iter, eps, fpmin = 300, 3.0e-14, 1.0e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def _betai(a, b, x):
    """正则化不完全 Beta 函数 I_x(a, b)。"""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    bt = math.exp(lbeta + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def t_cdf(t, df):
    """Student t 分布累积分布函数 P(T <= t)，自由度 df>0。"""
    df = _require_finite(df, "T_DF_INVALID", "自由度 df")
    if df <= 0:
        raise FigkitError("T_DF_INVALID", "t 分布自由度必须为正: %r" % df, {"df": df})
    t = _require_finite(t, "T_VALUE_INVALID", "t 值")
    x = df / (df + t * t)
    ib = _betai(df / 2.0, 0.5, x)
    return 1.0 - 0.5 * ib if t >= 0 else 0.5 * ib


def t_ppf(p, df):
    """Student t 分布分位函数（CDF 反函数），不完全 Beta 实算 + 二分求逆。

    已知值守护（selftest 必核）：t_ppf(0.5, *) == 0、
    t_ppf(0.75, df=1) == 1.0（Cauchy）、t_ppf(0.975, df=3) ≈ 3.182、
    df→∞ 时 t_ppf(0.975) → 1.96。
    """
    p = _require_finite(p, "T_P_INVALID", "概率 p")
    df = _require_finite(df, "T_DF_INVALID", "自由度 df")
    if not 0.0 < p < 1.0:
        raise FigkitError("T_P_INVALID", "t 分位概率必须在 (0,1) 开区间: %r" % p,
                          {"p": p})
    if df <= 0:
        raise FigkitError("T_DF_INVALID", "t 分布自由度必须为正: %r" % df, {"df": df})
    if p == 0.5:
        return 0.0
    if p < 0.5:
        return -t_ppf(1.0 - p, df)
    lo, hi = 0.0, 1.0
    for _ in range(100):
        if t_cdf(hi, df) >= p:
            break
        lo, hi = hi, hi * 2.0
    else:
        raise FigkitError("T_PPF_NO_BRACKET",
                          "t 分位求逆未能夹住 p=%r (df=%r)" % (p, df), {"p": p, "df": df})
    for _ in range(120):
        mid = 0.5 * (lo + hi)
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-13 * (1.0 + mid):
            break
    return 0.5 * (lo + hi)


def f_sf(x, df1, df2):
    """F 分布生存函数 P(F > x)（ANOVA 类需求）。sf = I_{df2/(df2+df1*x)}(df2/2, df1/2)。"""
    x = _require_finite(x, "F_VALUE_INVALID", "F 统计量")
    df1 = _require_finite(df1, "F_DF_INVALID", "自由度 df1")
    df2 = _require_finite(df2, "F_DF_INVALID", "自由度 df2")
    if df1 <= 0 or df2 <= 0:
        raise FigkitError("F_DF_INVALID", "F 分布自由度必须为正: %r, %r" % (df1, df2),
                          {"df1": df1, "df2": df2})
    if x < 0:
        raise FigkitError("F_VALUE_INVALID", "F 统计量不能为负: %r" % x, {"x": x})
    if x == 0:
        return 1.0
    return _betai(df2 / 2.0, df1 / 2.0, df2 / (df2 + df1 * x))


# ================================================================ 描述统计

_AGGS = ("mean", "geomean", "median")
_SPREADS = ("sd", "sem", "ci95", "none")


def summarize(values, agg="mean", spread="sem"):
    """一组测量值的描述统计。

    agg:    'mean' | 'geomean' | 'median'
            geomean 要求全部使用值为正，否则 raise FigkitError('NONPOSITIVE_FOR_GEOMEAN')；
            geomean 口径下 SD/SEM/CI95 在 log10 分析尺度计算，CI 换回原始单位
            （不对称误差线，中心=几何均值）。
    spread: 'sd' | 'sem' | 'ci95' | 'none' —— 选择 spread_interval 的口径；
            sd/sem/ci95 各字段无论如何都会给出（不可估计时为 None + warnings）。

    返回 dict:
      n, mean, geomean, median, sd, sem,
      ci95_low, ci95_high, ci95_error_bar ([down, up] 偏移量或 None),
      min, max, used（实际使用的有限数值）, dropped（留痕：被剔除的单元格）,
      agg, spread, spread_interval ([lo, hi] 绝对区间或 None), warnings
    """
    if agg not in _AGGS:
        raise FigkitError("AGG_UNKNOWN", "未知聚合口径 agg=%r（支持 %s）" % (agg, "/".join(_AGGS)),
                          {"agg": agg})
    if spread not in _SPREADS:
        raise FigkitError("SPREAD_UNKNOWN",
                          "未知离散度 spread=%r（支持 %s）" % (spread, "/".join(_SPREADS)),
                          {"spread": spread})
    try:
        seq = list(values)
    except TypeError:
        raise FigkitError("VALUES_INVALID", "values 必须是可迭代序列: %r" % type(values).__name__)

    used, dropped = [], []
    for i, v in enumerate(seq):
        x, reason = _to_finite_float(v)
        if x is None:
            dropped.append({"index": i, "value": repr(v), "reason": reason})
        else:
            used.append(x)
    if not used:
        raise FigkitError("EMPTY_VALUES",
                          "没有可用的有限数值（输入 %d 个全部无效）" % len(seq),
                          {"dropped": dropped})

    warnings = []
    n = len(used)
    mean = _mean(used)
    med = statistics.median(used)
    sd = _sample_sd(used)
    sem = sd / math.sqrt(n) if sd is not None else None
    if sd is None:
        _warn_once(warnings, "n=1：SD/SEM/CI95 不可估计（需要 n>=2），相关字段为 None")

    positives = all(x > 0 for x in used)
    if positives:
        logs = [math.log10(x) for x in used]
        log_mean = _mean(logs)
        geomean = 10.0 ** log_mean
        sd_log = _sample_sd(logs)
        sem_log = sd_log / math.sqrt(n) if sd_log is not None else None
    else:
        geomean, sd_log, sem_log = None, None, None
        if agg != "geomean":
            _warn_once(warnings, "存在非正值，geomean 字段为 None（log10 口径不可用）")

    if agg == "geomean":
        bad = [{"index": i, "value": x} for i, x in enumerate(used) if x <= 0]
        if bad:
            raise FigkitError(
                "NONPOSITIVE_FOR_GEOMEAN",
                "几何均值要求全部值为正；%d 个非正值（log10 口径无法处理，绝不静默置零）" % len(bad),
                {"offenders": bad, "n": n})
        center = geomean
    elif agg == "median":
        center = med
    else:
        center = mean

    # CI95（t 分布，双侧 95%）：geomean 口径在 log10 尺度上算再换回原单位
    # ci95 字段与 spread 选择无关，可估计时一律给出
    ci95_low = ci95_high = ci95_error_bar = None
    if n >= 2:
        tcrit = t_ppf(0.975, n - 1)
        if agg == "geomean":
            half = tcrit * sem_log
            ci95_low = 10.0 ** (log_mean - half)
            ci95_high = 10.0 ** (log_mean + half)
            ci95_error_bar = [geomean - ci95_low, ci95_high - geomean]  # 不对称
        else:
            half = tcrit * sem
            ci95_low = mean - half
            ci95_high = mean + half
            ci95_error_bar = [half, half]
            if agg == "median":
                _warn_once(warnings,
                           "agg='median'：CI95 基于 t 方法围绕算术均值计算（中位数无解析 CI）")
    elif spread == "ci95":
        _warn_once(warnings, "n<2：CI95 不可估计，ci95_* 字段为 None")

    if spread == "sd":
        spread_interval = [center - sd, center + sd] if sd is not None and agg != "geomean" else (
            [10.0 ** (log_mean - sd_log), 10.0 ** (log_mean + sd_log)]
            if agg == "geomean" and sd_log is not None else None)
    elif spread == "sem":
        spread_interval = [center - sem, center + sem] if sem is not None and agg != "geomean" else (
            [10.0 ** (log_mean - sem_log), 10.0 ** (log_mean + sem_log)]
            if agg == "geomean" and sem_log is not None else None)
    elif spread == "ci95":
        spread_interval = [ci95_low, ci95_high] if ci95_low is not None else None
    else:
        spread_interval = None

    out = {
        "n": n, "mean": mean, "geomean": geomean, "median": med,
        "sd": sd, "sem": sem,
        "ci95_low": ci95_low, "ci95_high": ci95_high,
        "ci95_error_bar": ci95_error_bar,
        "min": min(used), "max": max(used),
        "used": used, "dropped": dropped,
        "agg": agg, "spread": spread, "spread_interval": spread_interval,
        "warnings": warnings,
    }
    if agg == "geomean":
        out["analysis_scale"] = "log10"
        out["sd_log10"] = sd_log
        out["sem_log10"] = sem_log
        out["center_definition"] = "geometric mean (log10 analysis scale, back-transformed)"
    return out


# ================================================================ 重复与配对

def aggregate_replicates(rows, group_key, rep_key, value_key, analysis_scale="linear"):
    """技术重复先在分析尺度聚合到独立个体层级，再按组收集。

    rows:  dict 列表；rep_key 标识**独立个体/生物学重复**，同一 (group, rep)
           下的多行视为技术重复，先取均值（log 口径先取 log10 再平均）。
    analysis_scale: 'linear'（算术均值）| 'log'/'log10'
           （log10 均值 → 几何均值，换回原单位；非正值记录剔除，绝不静默置零）。

    返回 {'groups': [{'name', 'n', 'values', 'aggregated_from'}...],
          'warnings', 'dropped', 'analysis_scale'}
    其中 n == 独立个体数，绝不是原始行数。
    """
    scale = str(analysis_scale or "linear").strip().lower().replace("-", "").replace("_", "")
    warnings, dropped = [], []
    if scale in ("log", "log10", "lg"):
        scale = "log10"
    elif scale != "linear":
        _warn_once(warnings, "未知分析尺度 %r，已回退 linear" % (analysis_scale,))
        scale = "linear"

    try:
        seq = list(rows)
    except TypeError:
        raise FigkitError("ROWS_INVALID", "rows 必须是可迭代的 dict 序列")
    if not seq:
        raise FigkitError("EMPTY_VALUES", "rows 为空，无行可聚合")

    buckets = {}      # (group, rep) -> [analysis_value, ...]
    bucket_raw = {}   # (group, rep) -> [raw_value, ...]
    group_order, rep_order = [], {}
    for i, row in enumerate(seq):
        if not isinstance(row, dict):
            dropped.append({"row": i, "reason": "row_not_mapping", "value": repr(row)[:80]})
            continue
        missing_keys = [k for k in (group_key, rep_key, value_key) if k not in row]
        if missing_keys:
            dropped.append({"row": i, "reason": "key_missing", "keys": list(missing_keys)})
            continue
        g = str(row[group_key]).strip()
        r = str(row[rep_key]).strip()
        if not g or not r:
            dropped.append({"row": i, "reason": "empty_group_or_replicate"})
            continue
        x, reason = _to_finite_float(row[value_key])
        if x is None:
            dropped.append({"row": i, "group": g, "replicate": r,
                            "value": repr(row[value_key]), "reason": reason})
            continue
        if scale == "log10":
            if x <= 0:
                dropped.append({"row": i, "group": g, "replicate": r,
                                "value": x, "reason": "nonpositive_log"})
                continue
            x = math.log10(x)
        key = (g, r)
        if key not in buckets:
            buckets[key] = []
            bucket_raw[key] = []
            if g not in rep_order:
                rep_order[g] = []
                group_order.append(g)
            rep_order[g].append(r)
        buckets[key].append(x)
        bucket_raw[key].append(row[value_key])
    if dropped:
        _warn_once(warnings, "%d 行因缺键/非数值/log 非正值被剔除（详见 dropped）" % len(dropped))
    if not buckets:
        raise FigkitError("EMPTY_VALUES", "全部行均无效，无个体可聚合", {"dropped": dropped})

    groups = []
    for g in group_order:
        values, aggregated_from = [], []
        for r in rep_order[g]:
            vals = buckets[(g, r)]
            m = _mean(vals)                      # 分析尺度上的技术重复均值
            v = 10.0 ** m if scale == "log10" else m  # 换回原单位
            values.append(v)
            aggregated_from.append({
                "replicate": r, "n_raw": len(vals),
                "raw_values": bucket_raw[(g, r)],
                "value": v,
            })
        groups.append({
            "name": g,
            "n": len(values),                    # 独立个体数，绝非原始行数
            "values": values,
            "aggregated_from": aggregated_from,
        })
    return {"groups": groups, "warnings": warnings, "dropped": dropped,
            "analysis_scale": scale,
            "center_definition": ("geometric mean of technical replicates "
                                  "(log10 scale, back-transformed)"
                                  if scale == "log10" else "arithmetic mean")}


def paired_analysis(rows, subject_key, cond_keys, value_key=None):
    """配对设计：缺任一条件的个体整体剔除并在 dropped 留痕。

    两种数据形态：
      宽表 —— cond_keys=['pre','post']，每个条件是一列，个体可有多行
             （同体同条件多行=技术重复，先均值聚合并记 warning）；
      长表 —— cond_keys={'column': 'cond', 'levels': ['A','B']}，
             配合 value_key 指定取值列。

    返回 {'n', 'conditions', 'subjects', 'values'（按条件对齐）、
          'differences' / 'differences_summary'（两条件时：cond[1]-cond[0]）、
          'dropped', 'warnings'}
    """
    warnings = []
    if isinstance(cond_keys, dict):
        cond_col = cond_keys.get("column")
        conditions = [str(c) for c in (cond_keys.get("levels") or [])]
        if not cond_col or not conditions or value_key is None:
            raise FigkitError(
                "PAIRED_SPEC_INVALID",
                "长表配对需要 cond_keys={'column':..,'levels':[..]} 且给出 value_key")
        wide = False
    else:
        conditions = [str(c) for c in (cond_keys or [])]
        wide = True
    if len(conditions) < 2:
        raise FigkitError("PAIRED_SPEC_INVALID",
                          "配对设计至少需要 2 个条件: %r" % (conditions,))

    try:
        seq = list(rows)
    except TypeError:
        raise FigkitError("ROWS_INVALID", "rows 必须是可迭代的 dict 序列")

    per = {}          # subject -> {cond: [values]}
    subject_order = []
    dropped = []
    for i, row in enumerate(seq):
        if not isinstance(row, dict) or subject_key not in row:
            dropped.append({"row": i, "reason": "row_not_mapping_or_subject_missing"})
            continue
        subj = str(row[subject_key]).strip()
        if not subj:
            dropped.append({"row": i, "reason": "empty_subject"})
            continue
        if subj not in per:
            per[subj] = {}
            subject_order.append(subj)
        if wide:
            for c in conditions:
                if c not in row:
                    continue  # 该列缺失 → 后续按缺条件整体剔除
                x, reason = _to_finite_float(row[c])
                if x is None:
                    dropped.append({"row": i, "subject": subj, "condition": c,
                                    "value": repr(row[c]), "reason": reason})
                    continue
                per[subj].setdefault(c, []).append(x)
        else:
            if cond_col not in row:
                dropped.append({"row": i, "subject": subj, "reason": "cond_column_missing"})
                continue
            c = str(row[cond_col]).strip()
            if c not in conditions:
                dropped.append({"row": i, "subject": subj, "condition": c,
                                "reason": "condition_not_in_levels"})
                continue
            x, reason = _to_finite_float(row.get(value_key))
            if x is None:
                dropped.append({"row": i, "subject": subj, "condition": c,
                                "value": repr(row.get(value_key)), "reason": reason})
                continue
            per[subj].setdefault(c, []).append(x)

    kept, aligned = [], {c: [] for c in conditions}
    for subj in subject_order:
        got = per[subj]
        missing = [c for c in conditions if not got.get(c)]
        if missing:
            dropped.append({"subject": subj, "reason": "missing_conditions",
                            "missing": missing})
            _warn_once(warnings,
                       "配对个体 %r 缺条件 %s，已整体剔除" % (subj, missing))
            continue
        for c in conditions:
            vals = got[c]
            if len(vals) > 1:
                _warn_once(warnings,
                           "个体 %r 条件 %r 有 %d 行，已按技术重复取均值"
                           % (subj, c, len(vals)))
            aligned[c].append(_mean(vals))
        kept.append(subj)
    if not kept:
        raise FigkitError("PAIRED_EMPTY",
                          "所有个体都缺至少一个条件，无配对样本可用",
                          {"dropped": dropped})

    out = {
        "n": len(kept), "conditions": conditions, "subjects": kept,
        "values": aligned, "dropped": dropped, "warnings": warnings,
        "format": "wide" if wide else "long",
    }
    if len(conditions) == 2:
        diffs = [b - a for a, b in zip(aligned[conditions[0]], aligned[conditions[1]])]
        out["differences"] = diffs
        out["differences_definition"] = "%s - %s" % (conditions[1], conditions[0])
        out["differences_summary"] = summarize(diffs, agg="mean", spread="ci95")
    return out


# ================================================================ 分类一致性

def cohens_kappa(a, b):
    """两名评分者/两次标注的 Cohen's kappa。

    返回 {'kappa', 'n', 'agreement', 'confusion', 'note'}。
    长度不一致 → FigkitError('KAPPA_LENGTH_MISMATCH')；空序列 → EMPTY_VALUES。
    标签分布退化（pe=1）且未全一致时 kappa 未定义 → kappa=None + note。
    """
    la, lb = list(a), list(b)
    if len(la) != len(lb):
        raise FigkitError("KAPPA_LENGTH_MISMATCH",
                          "两列标注长度不一致: %d vs %d" % (len(la), len(lb)),
                          {"len_a": len(la), "len_b": len(lb)})
    n = len(la)
    if n == 0:
        raise FigkitError("EMPTY_VALUES", "kappa 需要至少 1 对标注")
    po = sum(1 for x, y in zip(la, lb) if x == y) / n
    labels = sorted({str(x) for x in la} | {str(x) for x in lb})
    confusion = {x: {y: 0 for y in labels} for x in labels}
    for x, y in zip(la, lb):
        confusion[str(x)][str(y)] += 1
    pe = 0.0
    for lab in labels:
        pa = sum(1 for x in la if str(x) == lab) / n
        pb = sum(1 for y in lb if str(y) == lab) / n
        pe += pa * pb
    note = None
    if abs(1.0 - pe) < 1e-15:
        if abs(po - 1.0) < 1e-15:
            kappa = 1.0
            note = "完全一致（pe=1 退化情形按 kappa=1 报告）"
        else:
            kappa = None
            note = "标签分布退化（pe=1），kappa 未定义，以一致率 %.6g 为准" % po
    else:
        kappa = (po - pe) / (1.0 - pe)
    return {"kappa": kappa, "n": n, "agreement": po,
            "confusion": confusion, "note": note}


# ================================================================ 单位与标定

# 换算因子：统一到各自 base（length→m，mass→g，charge→Ah，energy→Wh）。
# µm 两种 Unicode 写法（U+00B5 微符号 / U+03BC 希腊 mu）与 um 均合法。
UNIT_FACTORS = {
    "length": {"pm": 1e-12, "nm": 1e-9,
               "um": 1e-6, "µm": 1e-6, "μm": 1e-6,
               "mm": 1e-3, "cm": 1e-2, "m": 1.0},
    "mass": {"ng": 1e-9, "ug": 1e-6, "µg": 1e-6, "μg": 1e-6,
             "mg": 1e-3, "g": 1.0, "kg": 1e3},
    "charge": {"mAh": 1e-3, "Ah": 1.0},
    "energy": {"mWh": 1e-3, "Wh": 1.0},
}
_UNIT_BASE = {"length": "m", "mass": "g", "charge": "Ah", "energy": "Wh"}


def _norm_unit_key(unit):
    """单位字符串归一：去空白、希腊 mu → 微符号。返回 (原串, 归一键)。"""
    s = str(unit).strip().replace("\\u", "µ").replace("μ", "µ")
    return s, s


def _resolve_unit(unit, kind):
    """在给定 kind 内解析单位，返回 (canonical, factor) 或 None。"""
    s, _ = _norm_unit_key(unit)
    factors = UNIT_FACTORS[kind]
    if s in factors:
        return s, factors[s]
    low = s.lower()
    for k, f in factors.items():
        if k.lower() == low:
            return k, f
    return None


def _unit_kind_of(unit):
    """返回单位所属 kind 列表（用于 UNIT_UNKNOWN / UNIT_INCOMPATIBLE 诊断）。"""
    return [k for k in UNIT_FACTORS if _resolve_unit(unit, k) is not None]


def convert(value, from_unit, to_unit, kind=None):
    """单位换算。返回 {'value', 'from_unit', 'to_unit', 'kind', 'base', 'factor'}。

    kind: 'length'|'mass'|'charge'|'energy'；None 时自动推断（须唯一）。
    单位不认识 → FigkitError('UNIT_UNKNOWN')；
    两单位不属于同一量纲 → FigkitError('UNIT_INCOMPATIBLE')；
    数值不可解析 → FigkitError('VALUE_NOT_NUMERIC')。绝不静默置零。
    """
    x = _require_finite(value, "VALUE_NOT_NUMERIC", "待换算值")
    kinds = list(UNIT_FACTORS) if kind is None else [str(kind)]
    if kind is not None and str(kind) not in UNIT_FACTORS:
        raise FigkitError("UNIT_KIND_UNKNOWN", "未知量纲 kind=%r（支持 %s）"
                          % (kind, "/".join(UNIT_FACTORS)), {"kind": kind})
    hits = []
    for k in kinds:
        fa = _resolve_unit(from_unit, k)
        fb = _resolve_unit(to_unit, k)
        if fa is not None and fb is not None:
            hits.append((k, fa, fb))
    if not hits:
        ka, kb = _unit_kind_of(from_unit), _unit_kind_of(to_unit)
        if not ka:
            raise FigkitError("UNIT_UNKNOWN", "无法识别 from_unit=%r" % (from_unit,),
                              {"unit": str(from_unit)})
        if not kb:
            raise FigkitError("UNIT_UNKNOWN", "无法识别 to_unit=%r" % (to_unit,),
                              {"unit": str(to_unit)})
        raise FigkitError("UNIT_INCOMPATIBLE",
                          "单位不兼容：%r (%s) ↔ %r (%s) 不属于同一量纲"
                          % (from_unit, "/".join(ka), to_unit, "/".join(kb)),
                          {"from_unit": str(from_unit), "to_unit": str(to_unit),
                           "from_kinds": ka, "to_kinds": kb})
    if len(hits) > 1:
        raise FigkitError("UNIT_KIND_AMBIGUOUS",
                          "单位对匹配到多个量纲 %s，请显式指定 kind"
                          % [h[0] for h in hits],
                          {"kinds": [h[0] for h in hits]})
    k, (canon_a, fa), (canon_b, fb) = hits[0]
    result = x * fa / fb
    return {"value": result, "from_unit": canon_a, "to_unit": canon_b,
            "kind": k, "base": _UNIT_BASE[k], "factor": fa / fb}


def pixel_size(pixel_dim_um_or_nm, value):
    """元数据像素物理尺寸归一到 µm，返回 float。

    pixel_dim_um_or_nm: 单位字符串（'um'/'µm'/'μm'/'nm'/'mm' 等长度单位）。
    单位无法识别 → FigkitError('UNIT_UNKNOWN')；非正值/非数值 →
    FigkitError('PIXEL_SIZE_INVALID')（与 q7 的 non-positive pixel size 拦截一致）。
    """
    res = _resolve_unit(pixel_dim_um_or_nm, "length")
    if res is None:
        raise FigkitError("UNIT_UNKNOWN",
                          "无法识别像素尺寸单位 %r（需为长度单位）" % (pixel_dim_um_or_nm,),
                          {"unit": str(pixel_dim_um_or_nm)})
    canon, factor = res
    x, reason = _to_finite_float(value)
    if x is None or x <= 0:
        raise FigkitError("PIXEL_SIZE_INVALID",
                          "像素物理尺寸必须为正数: %r（%s）"
                          % (value, reason or "non_positive"),
                          {"value": repr(value), "unit": canon})
    return x * (factor / UNIT_FACTORS["length"]["um"])  # → µm（同单位时比例精确为 1）


def scalebar_pixels(length_physical_um, pixel_size_um, scale=1.0):
    """比例尺像素长度：round(物理长度 / 像素尺寸 × 显示缩放)。

    与 q7 choose_scale_bar 同源：length_px = int(round(requested_um / px_um))。
    pixel_size<=0 → FigkitError('PIXEL_SIZE_INVALID')；
    物理长度或缩放非正 → FigkitError('SCALEBAR_LENGTH_INVALID')。
    """
    px_um = _require_finite(pixel_size_um, "PIXEL_SIZE_INVALID", "像素尺寸(µm)")
    if px_um <= 0:
        raise FigkitError("PIXEL_SIZE_INVALID",
                          "像素尺寸必须为正: %r µm" % pixel_size_um,
                          {"pixel_size_um": pixel_size_um})
    length = _require_finite(length_physical_um, "SCALEBAR_LENGTH_INVALID", "比例尺物理长度(µm)")
    s = _require_finite(scale, "SCALEBAR_LENGTH_INVALID", "显示缩放 scale")
    if length <= 0 or s <= 0:
        raise FigkitError("SCALEBAR_LENGTH_INVALID",
                          "比例尺物理长度与缩放必须为正: length=%r scale=%r"
                          % (length_physical_um, scale),
                          {"length_physical_um": length_physical_um, "scale": scale})
    return int(round(length / px_um * s))


def axis_calibrate(pix_min, pix_max, val_min, val_max, kind="linear"):
    """像素坐标 ↔ 数据坐标标定（q7/q9 的 calibrate 内核）。

    kind:
      'linear'       线性轴：v 在 [val_min, val_max] 上随像素线性变化；
      'log'          对数轴：在 log10(val) 上线性，要求 val_min/val_max 同为正数；
      'height_ratio' 高度比轴（条形图坐标框，像素 y 向下）：pix_max 为基线
                     （val_min），pix_min 为框顶（val_max）。

    返回 {'kind', 'pix_min', 'pix_max', 'val_min', 'val_max',
          'coefficients', 'to_data'(闭包), 'to_pixel'(闭包)}。
    像素端点相等或值域退化 → FigkitError('CALIBRATION_DEGENERATE')；
    log 口径非正值 → FigkitError('LOG_NONPOSITIVE')。
    """
    p0 = _require_finite(pix_min, "CALIBRATION_INVALID", "pix_min")
    p1 = _require_finite(pix_max, "CALIBRATION_INVALID", "pix_max")
    v0 = _require_finite(val_min, "CALIBRATION_INVALID", "val_min")
    v1 = _require_finite(val_max, "CALIBRATION_INVALID", "val_max")
    if p1 == p0:
        raise FigkitError("CALIBRATION_DEGENERATE",
                          "像素端点相同，无法标定: %r" % pix_min,
                          {"pix_min": pix_min, "pix_max": pix_max})
    if v1 == v0:
        raise FigkitError("CALIBRATION_DEGENERATE",
                          "数据端点相同，无法标定: %r" % val_min,
                          {"val_min": val_min, "val_max": val_max})
    kind = str(kind or "linear").strip().lower()

    if kind == "linear":
        a = (v1 - v0) / (p1 - p0)
        b = v0 - a * p0

        def to_data(px):
            return a * _require_finite(px, "CALIBRATION_INVALID", "px") + b

        def to_pixel(v):
            return (_require_finite(v, "CALIBRATION_INVALID", "value") - b) / a

        coef = {"slope": a, "intercept": b}
    elif kind == "log":
        if v0 <= 0 or v1 <= 0:
            raise FigkitError("LOG_NONPOSITIVE",
                              "log 轴标定要求 val_min/val_max 同为正数: %r, %r"
                              % (val_min, val_max),
                              {"val_min": val_min, "val_max": val_max})
        l0, l1 = math.log10(v0), math.log10(v1)
        a = (l1 - l0) / (p1 - p0)
        b = l0 - a * p0

        def to_data(px):
            return 10.0 ** (a * _require_finite(px, "CALIBRATION_INVALID", "px") + b)

        def to_pixel(v):
            x = _require_finite(v, "CALIBRATION_INVALID", "value")
            if x <= 0:
                raise FigkitError("LOG_NONPOSITIVE",
                                  "log 轴上非正值无像素坐标: %r" % v, {"value": v})
            return (math.log10(x) - b) / a

        coef = {"slope_log10": a, "intercept_log10": b, "base": 10}
    elif kind == "height_ratio":
        span_p, span_v = p1 - p0, v1 - v0

        def to_data(px):
            x = _require_finite(px, "CALIBRATION_INVALID", "px")
            return v0 + (p1 - x) * span_v / span_p

        def to_pixel(v):
            x = _require_finite(v, "CALIBRATION_INVALID", "value")
            return p1 - (x - v0) * span_p / span_v

        coef = {"baseline_px": p1, "top_px": p0,
                "value_per_px": span_v / span_p, "direction": "y_down"}
    else:
        raise FigkitError("CALIBRATION_KIND_UNKNOWN",
                          "未知标定分支 kind=%r（linear/log/height_ratio）" % kind,
                          {"kind": kind})
    return {"kind": kind, "pix_min": p0, "pix_max": p1,
            "val_min": v0, "val_max": v1,
            "coefficients": coef, "to_data": to_data, "to_pixel": to_pixel}


def _percentile(sorted_vals, p):
    """线性插值百分位（与 q7 percentile 一致）。"""
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (p / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac


def _auto_range(vals, lo_pct, hi_pct):
    """q7 auto_display_range：百分位范围，退化时兜底 hi=lo+1。"""
    s = sorted(vals)
    lo, hi = _percentile(s, lo_pct), _percentile(s, hi_pct)
    if not hi > lo:
        lo, hi = float(s[0]), float(s[-1])
    if not hi > lo:
        hi = lo + 1.0
    return [lo, hi]


def display_range(values, mode="per_channel", lo_pct=0.5, hi_pct=99.5):
    """显示范围统一（跨样品同通道一致性，q7 语义）。

    values: 扁平数值序列（单通道，命名 'all'）或 {通道名: 数值序列}。
    mode:   'per_channel' 各通道各自汇总（同通道跨样品须共用同一范围）；
            'global'      全部通道合并出一个全局范围并应用到每通道。
    返回 {'mode', 'ranges': {name: [lo, hi]}, 'percentiles', 'uniform', 'warnings'}。
    """
    if mode not in ("per_channel", "global"):
        raise FigkitError("DISPLAY_MODE_UNKNOWN",
                          "未知显示范围模式 mode=%r（per_channel/global）" % mode,
                          {"mode": mode})
    lo_pct = _require_finite(lo_pct, "PERCENTILE_INVALID", "lo_pct")
    hi_pct = _require_finite(hi_pct, "PERCENTILE_INVALID", "hi_pct")
    if not 0 <= lo_pct < hi_pct <= 100:
        raise FigkitError("PERCENTILE_INVALID",
                          "百分位需满足 0<=lo<hi<=100: %r, %r" % (lo_pct, hi_pct))
    warnings = []

    if isinstance(values, dict):
        channels = {str(k): list(v) for k, v in values.items()}
    else:
        try:
            channels = {"all": list(values)}
        except TypeError:
            raise FigkitError("VALUES_INVALID", "values 必须是序列或 {通道: 序列} 字典")
    cleaned = {}
    for name, seq in channels.items():
        kept = []
        for i, v in enumerate(seq):
            x, reason = _to_finite_float(v)
            if x is None:
                _warn_once(warnings,
                           "通道 %r 第 %d 个值无效（%s），已剔除: %r"
                           % (name, i, reason, v))
            else:
                kept.append(x)
        if not kept:
            _warn_once(warnings, "通道 %r 无有效值，范围为 None" % name)
        cleaned[name] = kept

    ranges = {}
    if mode == "global":
        pooled = [x for seq in cleaned.values() for x in seq]
        if not pooled:
            raise FigkitError("EMPTY_VALUES", "所有通道均无有效值，无法确定显示范围")
        rng = _auto_range(pooled, lo_pct, hi_pct)
        for name, seq in cleaned.items():
            ranges[name] = list(rng) if seq else None
    else:
        for name, seq in cleaned.items():
            ranges[name] = _auto_range(seq, lo_pct, hi_pct) if seq else None
    return {"mode": mode, "ranges": ranges, "percentiles": [lo_pct, hi_pct],
            "uniform": mode == "global", "warnings": warnings}


# ================================================================ 图表指标
# 工步识别与循环指标：源自 dec-graphics-q6 battery_lib.py（缺数据不补造）。

_STEP_KEYWORDS = {
    # 顺序即优先级：rest → dchg → chg（'discharge' 含 'charge'，必须先判放电）
    "rest": ("rest", "搁置", "ocv", "静置"),
    "dchg": ("dchg", "discharge", "放电"),
    "chg": ("chg", "charge", "充电"),
}
_STEP_COL_CANDIDATES = ("step", "step_type", "step type", "step mode",
                        "record type", "mode", "工步", "工步类型", "工步模式")


def _classify_label(text, rules):
    """工步字符串 → 'chg'/'dchg'/'rest'/None（无法识别）。"""
    t = "".join(str(text).strip().lower().split())
    if not t:
        return None
    for label in ("rest", "dchg", "chg"):
        if any(k in t for k in rules[label]):
            return label
    return None


def classify_steps(rows, rules=None):
    """充/放/搁置工步识别（中英文关键词；'discharge' 先于 'charge' 判定）。

    rows:  字符串列表，或 dict 列表（此时由 rules={'key': 列名} 指定列，
           否则在常见工步列名中自动探测，探测失败 → FigkitError('STEP_KEY_MISSING')）。
    rules: 可选 {'chg': [关键词], 'dchg': [...], 'rest': [...], 'key': 列名}，
           关键词按小写去空白后做子串匹配。
    返回 {'labels': ['chg'|'dchg'|'rest'|None...], 'counts', 'unknown_indices',
          'key', 'warnings'}。无法识别的工步记 None 并列入 unknown_indices，绝不猜测。
    """
    merged = {k: tuple(v) for k, v in _STEP_KEYWORDS.items()}
    key = None
    if rules:
        if not isinstance(rules, dict):
            raise FigkitError("RULES_INVALID", "rules 必须是 dict 或 None")
        for label in ("chg", "dchg", "rest"):
            if label in rules:
                kw = rules[label]
                if not isinstance(kw, (list, tuple)) or not kw:
                    raise FigkitError("RULES_INVALID",
                                      "rules[%r] 必须是非空关键词列表" % label)
                merged[label] = tuple(str(k).strip().lower().replace(" ", "")
                                      for k in kw)
        key = rules.get("key")

    try:
        seq = list(rows)
    except TypeError:
        raise FigkitError("ROWS_INVALID", "rows 必须是可迭代序列")
    warnings = []
    if seq and isinstance(seq[0], dict):
        if key is None:
            probe = seq[0]
            lower = {str(k).strip().lower(): k for k in probe}
            for cand in _STEP_COL_CANDIDATES:
                if cand in lower:
                    key = lower[cand]
                    break
            if key is None:
                raise FigkitError(
                    "STEP_KEY_MISSING",
                    "无法在行中定位工步列；请在 rules={'key': 列名} 中显式指定"
                    "（已尝试 %s）" % (", ".join(_STEP_COL_CANDIDATES),),
                    {"columns": [str(k) for k in probe]})
            _warn_once(warnings, "工步列自动探测为 %r" % key)
        texts = [r.get(key) if isinstance(r, dict) else None for r in seq]
    else:
        texts = seq

    labels, unknown = [], []
    for i, t in enumerate(texts):
        lab = _classify_label(t, merged) if t is not None else None
        labels.append(lab)
        if lab is None:
            unknown.append(i)
    if unknown:
        _warn_once(warnings, "%d 行工步无法识别（labels 中记 None，未做猜测）" % len(unknown))
    counts = {"chg": labels.count("chg"), "dchg": labels.count("dchg"),
              "rest": labels.count("rest"), "unknown": len(unknown)}
    return {"labels": labels, "counts": counts, "unknown_indices": unknown,
            "key": key, "warnings": warnings}


def cycle_metrics(rows, config):
    """充放电循环指标（q6 compute 的行数据版；缺数据置 None + issues，绝不补造）。

    config（dict）:
      cycle_key                       循环号列（默认 'cycle'）
      charge_key + discharge_key      双列模式（充/放电容量分列）；或
      value_key + step_key            单列模式（容量 + 工步类型）
      capacity_unit                   'mAh'|'Ah'|'mAh/g'（默认 'mAh'）
      active_material_mass_g 或 active_material_mass={'value','unit':'g'|'mg'}
                                      活性物质量；缺省时比容量字段为 None
      capacity_type                   'discharge'|'charge'（默认 'discharge'）
      coulombic_efficiency            'discharge_over_charge'(Qd/Qc，默认)
                                      |'charge_over_discharge'(Qc/Qd)
      capacity_recording              'cumulative'(取 max，默认)|'per_step'(求和)
      base_cycle                      保持率基准循环号；缺省 = 首个有效循环
      cycle_numbering                 'as_recorded'(默认)|'reindex_from_first'

    返回 {'cycles': [...], 'missing_cycles', 'null_ce_cycles', 'units',
          'config_echo', 'issues'}；每个循环条目含 charge/discharge 的
          绝对容量(mAh)与比容量(mAh/g)、coulombic_efficiency_pct、retention_pct。
    """
    cfg = dict(config or {})
    cycle_key = cfg.get("cycle_key", "cycle")
    charge_key, discharge_key = cfg.get("charge_key"), cfg.get("discharge_key")
    value_key, step_key = cfg.get("value_key"), cfg.get("step_key")
    dual = bool(charge_key and discharge_key)
    single = bool(value_key and step_key)
    if not dual and not single:
        raise FigkitError("CYCLE_COLUMNS_MISSING",
                          "需要 charge_key+discharge_key 双列，或 value_key+step_key 单列组合",
                          {"config_keys": sorted(cfg)})
    cap_unit = cfg.get("capacity_unit", "mAh")
    if cap_unit not in ("mAh", "Ah", "mAh/g"):
        raise FigkitError("CONFIG_INVALID",
                          "capacity_unit 仅支持 mAh/Ah/mAh/g: %r" % cap_unit)
    capacity_type = cfg.get("capacity_type", "discharge")
    if capacity_type not in ("discharge", "charge"):
        raise FigkitError("CONFIG_INVALID", "capacity_type: %r" % capacity_type)
    ce_def = cfg.get("coulombic_efficiency", "discharge_over_charge")
    if ce_def not in ("discharge_over_charge", "charge_over_discharge"):
        raise FigkitError("CONFIG_INVALID", "coulombic_efficiency: %r" % ce_def)
    recording = cfg.get("capacity_recording", "cumulative")
    if recording not in ("cumulative", "per_step"):
        raise FigkitError("CONFIG_INVALID", "capacity_recording: %r" % recording)
    numbering = cfg.get("cycle_numbering", "as_recorded")
    if numbering not in ("as_recorded", "reindex_from_first"):
        raise FigkitError("CONFIG_INVALID", "cycle_numbering: %r" % numbering)
    base_cycle = cfg.get("base_cycle")
    if base_cycle is not None:
        bc, reason = _to_finite_float(base_cycle)
        if bc is None or bc != int(bc) or bc < 1:
            raise FigkitError("CONFIG_INVALID",
                              "base_cycle 需为正整数: %r" % (base_cycle,))
        base_cycle = int(bc)

    mass_g = None
    mass = cfg.get("active_material_mass", None)
    if isinstance(cfg.get("active_material_mass_g"), (int, float)) \
            and not isinstance(cfg.get("active_material_mass_g"), bool):
        mass_g = float(cfg["active_material_mass_g"])
    elif isinstance(mass, dict) and isinstance(mass.get("value"), (int, float)):
        mass_g = float(mass["value"]) if mass.get("unit", "g") == "g" \
            else float(mass["value"]) / 1000.0
    if mass_g is not None and mass_g <= 0:
        raise FigkitError("CONFIG_INVALID", "活性物质量必须为正: %r" % mass_g)

    try:
        seq = list(rows)
    except TypeError:
        raise FigkitError("ROWS_INVALID", "rows 必须是可迭代的 dict 序列")

    per, issues = {}, []
    skipped_rows = bad_cells = unclassified = step_conflicts = 0
    for i, row in enumerate(seq):
        if not isinstance(row, dict) or cycle_key not in row:
            skipped_rows += 1
            continue
        cv, reason = _to_finite_float(row.get(cycle_key))
        if cv is None or cv != int(cv) or cv < 1:
            skipped_rows += 1
            continue
        cyc = int(cv)
        slot = per.setdefault(cyc, {"charge": [], "discharge": []})
        if dual:
            chgv, s1 = _to_finite_float(row.get(charge_key))
            dcgv, s2 = _to_finite_float(row.get(discharge_key))
            if s1 in ("not_a_number", "non_finite", "bool_not_numeric") \
                    or s2 in ("not_a_number", "non_finite", "bool_not_numeric"):
                bad_cells += 1
            direction = None
            if chgv is not None:
                slot["charge"].append(chgv)
                direction = "charge"
            if dcgv is not None:
                slot["discharge"].append(dcgv)
                direction = direction or "discharge"
            if step_key and direction:
                cls = _classify_label(row.get(step_key), _STEP_KEYWORDS)
                cls_dir = {"chg": "charge", "dchg": "discharge"}.get(cls)
                if cls_dir and (chgv is None) != (dcgv is None) and cls_dir != direction:
                    step_conflicts += 1
        else:
            capv, s1 = _to_finite_float(row.get(value_key))
            if s1 in ("not_a_number", "non_finite", "bool_not_numeric"):
                bad_cells += 1
            if capv is None:
                continue
            cls = _classify_label(row.get(step_key), _STEP_KEYWORDS)
            if cls == "chg":
                slot["charge"].append(capv)
            elif cls == "dchg":
                slot["discharge"].append(capv)
            elif cls == "rest":
                pass
            else:
                unclassified += 1
    if not per:
        raise FigkitError("EMPTY_VALUES",
                          "没有可用的循环记录（循环号/容量列全部缺失或不可解析）")

    to_mah = (lambda v: v * 1000.0) if cap_unit == "Ah" else (lambda v: v)
    already_specific = cap_unit == "mAh/g"
    pick = max if recording == "cumulative" else sum  # q6 口径

    cycles_raw = []
    for cyc in sorted(per):
        chg = pick(per[cyc]["charge"]) if per[cyc]["charge"] else None
        dcg = pick(per[cyc]["discharge"]) if per[cyc]["discharge"] else None
        if already_specific:
            chg_mah = dcg_mah = None
            chg_sp, dcg_sp = chg, dcg  # 已是比容量，不反推绝对容量
        else:
            chg_mah = to_mah(chg) if chg is not None else None
            dcg_mah = to_mah(dcg) if dcg is not None else None
            chg_sp = chg_mah / mass_g if (chg_mah is not None and mass_g) else None
            dcg_sp = dcg_mah / mass_g if (dcg_mah is not None and mass_g) else None
        cycles_raw.append({
            "recorded_cycle": cyc,
            "charge_capacity_mah": chg_mah,
            "discharge_capacity_mah": dcg_mah,
            "charge_specific_mah_g": chg_sp,
            "discharge_specific_mah_g": dcg_sp,
        })

    def needed_value(c):
        v = c["%s_specific_mah_g" % capacity_type]
        if v is None:
            v = c["%s_capacity_mah" % capacity_type]
        return v

    valid = [c for c in cycles_raw if needed_value(c) is not None]
    if not valid:
        raise FigkitError("EMPTY_VALUES",
                          "按 capacity_type=%s 没有任何有效循环" % capacity_type)
    rec_min = min(c["recorded_cycle"] for c in cycles_raw)
    rec_max = max(c["recorded_cycle"] for c in cycles_raw)
    have = {c["recorded_cycle"] for c in valid}
    missing = [n for n in range(rec_min, rec_max + 1) if n not in have]

    # 库仑效率：严格按配置定义；缺一侧 → None 并显式列出，绝不填 100
    null_ce = []
    for c in cycles_raw:
        qc = c["charge_capacity_mah"] if c["charge_capacity_mah"] is not None \
            else c["charge_specific_mah_g"]
        qd = c["discharge_capacity_mah"] if c["discharge_capacity_mah"] is not None \
            else c["discharge_specific_mah_g"]
        if qc and qd:
            c["coulombic_efficiency_pct"] = (qd / qc * 100.0
                                             if ce_def == "discharge_over_charge"
                                             else qc / qd * 100.0)
        else:
            c["coulombic_efficiency_pct"] = None
            if c in valid:
                null_ce.append(c["recorded_cycle"])

    # 容量保持率：基准严格服从配置；基准无效则全部置 None 并记 issue，不换口径
    base_rec = valid[0]["recorded_cycle"] if base_cycle is None else base_cycle
    base_row = next((c for c in valid if c["recorded_cycle"] == base_rec), None)
    base_invalid = base_row is None
    base_val = needed_value(base_row) if base_row else None
    for c in cycles_raw:
        v = needed_value(c)
        c["retention_pct"] = (v / base_val * 100.0
                              if (v is not None and base_val) else None)

    if numbering == "reindex_from_first":
        out_no = {c["recorded_cycle"]: i + 1 for i, c in enumerate(valid)}
    else:
        out_no = {c["recorded_cycle"]: c["recorded_cycle"] for c in valid}
    out_cycles = []
    for c in valid:
        d = dict(c)
        d["cycle"] = out_no[c["recorded_cycle"]]
        out_cycles.append(d)

    if missing:
        issues.append("缺失循环（按配置口径无有效记录，未补造）：%s" % missing)
    if null_ce:
        issues.append("库仑效率缺一侧容量，置 null 的循环：%s" % null_ce)
    if step_conflicts:
        issues.append("工步类型与容量列方向冲突行数：%d（以容量列方向为准）" % step_conflicts)
    if unclassified:
        issues.append("无法识别工步类型而跳过的容量行数：%d" % unclassified)
    if bad_cells:
        issues.append("不可解析的容量单元格数：%d" % bad_cells)
    if skipped_rows:
        issues.append("循环号缺失/非法而跳过的行数：%d" % skipped_rows)
    if base_invalid:
        issues.append("保持率基准循环 %s 无有效记录，retention 全部置 null（未改换口径）"
                      % base_rec)
    if mass_g is None and not already_specific:
        issues.append("未提供活性物质量，比容量字段为 null（绝对容量仍有效）")

    return {
        "mode": "dual_columns" if dual else "single_column",
        "cycles": out_cycles,
        "valid_cycles_recorded": [c["recorded_cycle"] for c in valid],
        "missing_cycles": missing,
        "null_ce_cycles": null_ce,
        "units": {"mass_g": mass_g, "capacity": "mAh", "specific": "mAh/g"},
        "config_echo": {
            "capacity_type": capacity_type,
            "coulombic_efficiency": ce_def,
            "retention_base": ("first" if base_cycle is None else "cycle %d" % base_cycle),
            "capacity_recording": recording,
            "cycle_numbering": numbering,
            "capacity_unit": cap_unit,
            "active_material_mass_g": mass_g,
        },
        "annotation": {
            "base_recorded_cycle": base_rec,
            "base_cycle": out_no.get(base_rec),
            "base_invalid": base_invalid,
        },
        "issues": issues,
    }


def missing_policy(rows, key, policy="skip"):
    """缺失数据处理策略；缺数据绝不补造（interpolate_none 只填显式 None）。

    policy:
      'skip'              剔除缺 key/非数值行，记入 dropped；
      'fail'              首个缺失即 raise FigkitError('MISSING_VALUE')；
      'interpolate_none'  保留该行并把该键显式置 None，记入 missing。
    返回 {'rows', 'dropped', 'missing', 'policy', 'n_in', 'n_out'}。
    """
    if policy not in ("skip", "fail", "interpolate_none"):
        raise FigkitError("POLICY_UNKNOWN",
                          "未知缺失策略 policy=%r（skip/fail/interpolate_none）" % policy,
                          {"policy": policy})
    try:
        seq = list(rows)
    except TypeError:
        raise FigkitError("ROWS_INVALID", "rows 必须是可迭代序列")

    kept, dropped, missing = [], [], []
    for i, row in enumerate(seq):
        if not isinstance(row, dict):
            dropped.append({"row": i, "reason": "row_not_mapping", "value": repr(row)[:80]})
            if policy == "fail":
                raise FigkitError("MISSING_VALUE",
                                  "第 %d 行不是 dict，policy='fail' 阻断" % i, {"row": i})
            continue
        v, reason = _to_finite_float(row.get(key))
        if v is None:
            item = {"row": i, "key": key, "value": repr(row.get(key)), "reason": reason}
            if policy == "fail":
                raise FigkitError(
                    "MISSING_VALUE",
                    "第 %d 行键 %r 缺失/非数值（%s），policy='fail' 阻断，绝不补造"
                    % (i, key, reason), item)
            if policy == "skip":
                dropped.append(item)
                continue
            row = dict(row)
            row[key] = None  # 显式 null：保留位置但不编造数值
            missing.append(item)
        kept.append(row)
    return {"rows": kept, "dropped": dropped, "missing": missing,
            "policy": policy, "n_in": len(seq), "n_out": len(kept)}


# ================================================================ selftest

def selftest():
    """已知值守护：任一不符 raise FigkitError('SELFTEST_FAILED', ...)。

    覆盖：t 分布分位（含与 q8 T975 表逐一对照）、F 分布生存函数、
    summarize 手算值、geomean 与不对称 CI95、技术重复聚合 n、配对剔除、
    kappa 已知例、单位换算往返与 µm 三种写法、比例尺已知例、
    轴标定 log/height_ratio 往返、显示范围百分位、工步识别、
    循环指标已知例、missing_policy 三策略、AM-GM 关系。
    """
    checks = []

    def chk(name, ok):
        checks.append({"name": name, "pass": bool(ok)})

    def approx(x, y, tol):
        return x is not None and abs(x - y) <= tol

    # --- t 分位已知值 ---
    chk("t(0.5, df=5)==0", t_ppf(0.5, 5) == 0.0)
    chk("t(0.75, df=1)==1.0 (Cauchy)", approx(t_ppf(0.75, 1), 1.0, 1e-9))
    chk("t(0.975, df=1)≈12.706", approx(t_ppf(0.975, 1), 12.706, 1e-3))
    chk("t(0.975, df=3)≈3.182", approx(t_ppf(0.975, 3), 3.182, 1e-3))
    chk("t(0.975, df=30)≈2.042", approx(t_ppf(0.975, 30), 2.042, 1e-3))
    chk("t(0.975, df=1e5)≈1.96", approx(t_ppf(0.975, 100000), 1.959964, 1e-3))
    chk("t_ppf 与 q8 T975 表全表一致(df=1..30)",
        all(approx(t_ppf(0.975, df), T975[df - 1], 1e-3) for df in range(1, 31)))
    chk("t 对称性 t(0.25,df=1)==-1.0", approx(t_ppf(0.25, 1), -1.0, 1e-9))
    # --- F 分布已知值：F(1,1) 的中位数为 1 ---
    chk("f_sf(1, df1=1, df2=1)==0.5", approx(f_sf(1.0, 1, 1), 0.5, 1e-9))
    chk("f_sf(0, *)==1", f_sf(0.0, 3, 7) == 1.0)

    # --- summarize 手算核对：[2,4,6,8]，t(0.975,df=3)=3.182 ---
    s = summarize([2, 4, 6, 8], agg="mean", spread="ci95")
    chk("summarize mean==5", s["mean"] == 5.0 and s["n"] == 4)
    chk("summarize sd==2.5819888975", approx(s["sd"], 2.581988897471611, 1e-12))
    chk("summarize sem==sd/2", approx(s["sem"], 1.2909944487358056, 1e-12))
    t3 = t_ppf(0.975, 3)
    chk("summarize ci95==mean±t*sem",
        approx(s["ci95_low"], 5.0 - t3 * s["sem"], 1e-9)
        and approx(s["ci95_high"], 5.0 + t3 * s["sem"], 1e-9)
        and approx(s["ci95_error_bar"][0], t3 * s["sem"], 1e-9))
    chk("summarize 单样本 sd/sem/ci95 为 None",
        (lambda r: r["sd"] is None and r["sem"] is None
         and r["ci95_error_bar"] is None and r["n"] == 1)(summarize([7])))
    chk("summarize 剔除 None/非数值并留痕",
        (lambda r: r["n"] == 2 and len(r["dropped"]) == 2)(summarize([1, None, "x", 3])))
    try:
        summarize([])
        chk("summarize 空数组 → EMPTY_VALUES", False)
    except FigkitError as e:
        chk("summarize 空数组 → EMPTY_VALUES", e.code == "EMPTY_VALUES")

    # --- geomean：已知值 + 不对称 CI95 正确回原单位 ---
    g = summarize([1, 10, 100], agg="geomean", spread="ci95")
    chk("geomean([1,10,100])==10", approx(g["geomean"], 10.0, 1e-12))
    half_log = t_ppf(0.975, 2) * (1.0 / math.sqrt(3))  # log10 值 [0,1,2] 的 sem=1/√3
    chk("geomean CI95 回原单位（不对称）",
        approx(g["ci95_low"], 10.0 ** (1.0 - half_log), 1e-9)
        and approx(g["ci95_high"], 10.0 ** (1.0 + half_log), 1e-9)
        and g["ci95_error_bar"][0] < g["ci95_error_bar"][1])
    try:
        summarize([1, 0, 10], agg="geomean")
        chk("geomean 非正值 → NONPOSITIVE_FOR_GEOMEAN", False)
    except FigkitError as e:
        chk("geomean 非正值 → NONPOSITIVE_FOR_GEOMEAN",
            e.code == "NONPOSITIVE_FOR_GEOMEAN")
    chk("AM-GM: geomean([2,4,8]) < mean([2,4,8])",
        summarize([2, 4, 8])["geomean"] < summarize([2, 4, 8])["mean"])

    # --- 技术重复聚合：3 个体×2 技术重复 → n==3（不是 6） ---
    rows = [{"group": "A", "mouse": m, "value": v}
            for m, vv in (("m1", (2.0, 4.0)), ("m2", (4.0, 6.0)), ("m3", (6.0, 8.0)))
            for v in vv]
    agg = aggregate_replicates(rows, "group", "mouse", "value")
    chk("aggregate_replicates n==3（非 6）",
        agg["groups"][0]["n"] == 3
        and agg["groups"][0]["values"] == [3.0, 5.0, 7.0])
    agg_log = aggregate_replicates(
        [{"g": "A", "id": "i1", "v": 1.0}, {"g": "A", "id": "i1", "v": 100.0},
         {"g": "A", "id": "i2", "v": -5.0}],
        "g", "id", "v", analysis_scale="log10")
    chk("aggregate log 口径：几何均值 + 非正值剔除留痕",
        agg_log["groups"][0]["n"] == 1
        and approx(agg_log["groups"][0]["values"][0], 10.0, 1e-12)
        and any(d["reason"] == "nonpositive_log" for d in agg_log["dropped"]))

    # --- 配对：缺条件个体整体剔除并留痕 ---
    pr = paired_analysis(
        [{"sub": "s1", "pre": 1.0, "post": 3.0},
         {"sub": "s2", "pre": 2.0, "post": 5.0},
         {"sub": "s3", "pre": 9.0}],
        "sub", ["pre", "post"])
    chk("paired_analysis 剔除缺条件个体",
        pr["n"] == 2 and pr["subjects"] == ["s1", "s2"]
        and any(d.get("subject") == "s3"
                and d["reason"] == "missing_conditions" for d in pr["dropped"])
        and pr["differences"] == [2.0, 3.0])
    pl = paired_analysis(
        [{"sub": "s1", "cond": "A", "val": 1}, {"sub": "s1", "cond": "B", "val": 4},
         {"sub": "s2", "cond": "A", "val": 2}],
        "sub", {"column": "cond", "levels": ["A", "B"]}, value_key="val")
    chk("paired_analysis 长表形态", pl["n"] == 1 and pl["values"]["B"] == [4.0])

    # --- kappa 已知例（q2 selftest 同源：po=0.75, pe=0.5 → 0.5） ---
    ka = cohens_kappa(["include", "exclude", "include", "exclude"],
                      ["include", "include", "include", "exclude"])
    chk("kappa 已知值 0.5", approx(ka["kappa"], 0.5, 1e-12) and ka["n"] == 4)
    chk("kappa 完全一致==1.0",
        cohens_kappa(["i", "i", "x"], ["i", "i", "x"])["kappa"] == 1.0)
    import random
    rnd = random.Random(20261205)
    ra = [rnd.choice("ab") for _ in range(400)]
    rb = [rnd.choice("ab") for _ in range(400)]
    chk("kappa 独立随机≈0 (|k|<0.15)", abs(cohens_kappa(ra, rb)["kappa"]) < 0.15)
    try:
        cohens_kappa([1], [1, 2])
        chk("kappa 长度不一致 → KAPPA_LENGTH_MISMATCH", False)
    except FigkitError as e:
        chk("kappa 长度不一致 → KAPPA_LENGTH_MISMATCH",
            e.code == "KAPPA_LENGTH_MISMATCH")

    # --- 单位换算：已知值 + 往返 + µm 三种写法 ---
    chk("convert('1','Ah','mAh')==1000",
        convert("1", "Ah", "mAh")["value"] == 1000.0)
    chk("convert 往返 Ah→mAh→Ah",
        approx(convert(convert(2.5, "Ah", "mAh")["value"], "mAh", "Ah")["value"],
               2.5, 1e-12))
    chk("'µm'/'um'/'μm' 三种写法等价",
        pixel_size("µm", 0.1) == pixel_size("um", 0.1) == pixel_size("μm", 0.1) == 0.1)
    chk("convert mg→g 与 nm→µm",
        convert(500, "mg", "g")["value"] == 0.5
        and approx(convert(100, "nm", "µm")["value"], 0.1, 1e-12))
    chk("convert mWh→Wh", convert("2500", "mWh", "Wh")["value"] == 2.5)
    try:
        convert(1, "mg", "nm")
        chk("convert 跨量纲 → UNIT_INCOMPATIBLE", False)
    except FigkitError as e:
        chk("convert 跨量纲 → UNIT_INCOMPATIBLE", e.code == "UNIT_INCOMPATIBLE")
    try:
        convert(1, "furlong", "m")
        chk("convert 未知单位 → UNIT_UNKNOWN", False)
    except FigkitError as e:
        chk("convert 未知单位 → UNIT_UNKNOWN", e.code == "UNIT_UNKNOWN")

    # --- 像素尺寸与比例尺已知例 ---
    chk("pixel_size('nm',100)==0.1 µm", approx(pixel_size("nm", 100), 0.1, 1e-15))
    chk("scalebar_pixels(2.0, 0.1)==20", scalebar_pixels(2.0, 0.1) == 20)
    chk("scalebar_pixels 带缩放 ×2", scalebar_pixels(2.0, 0.1, scale=2.0) == 40)
    for bad in (0.0, -0.1):
        try:
            scalebar_pixels(2.0, bad)
            chk("pixel_size<=0 → PIXEL_SIZE_INVALID", False)
        except FigkitError as e:
            chk("pixel_size<=0 → PIXEL_SIZE_INVALID", e.code == "PIXEL_SIZE_INVALID")
    try:
        pixel_size("nm", 0)
        chk("pixel_size 非正值 → PIXEL_SIZE_INVALID", False)
    except FigkitError as e:
        chk("pixel_size 非正值 → PIXEL_SIZE_INVALID", e.code == "PIXEL_SIZE_INVALID")

    # --- 轴标定：linear/log/height_ratio 往返一致 ---
    lin = axis_calibrate(100, 500, 0.0, 8.0, kind="linear")
    chk("axis linear 端点与往返",
        approx(lin["to_data"](100), 0.0, 1e-12)
        and approx(lin["to_data"](500), 8.0, 1e-12)
        and approx(lin["to_data"](lin["to_pixel"](3.3)), 3.3, 1e-9))
    lg = axis_calibrate(100, 500, 1.0, 10000.0, kind="log")
    chk("axis log 中点==几何中值 & 往返",
        approx(lg["to_data"](300), 100.0, 1e-9)
        and approx(lg["to_pixel"](100.0), 300.0, 1e-9)
        and approx(lg["to_data"](lg["to_pixel"](37.5)), 37.5, 1e-9))
    try:
        axis_calibrate(0, 100, -1, 100, kind="log")
        chk("axis log 非正值 → LOG_NONPOSITIVE", False)
    except FigkitError as e:
        chk("axis log 非正值 → LOG_NONPOSITIVE", e.code == "LOG_NONPOSITIVE")
    hr = axis_calibrate(50, 450, 0.0, 200.0, kind="height_ratio")
    chk("axis height_ratio 基线/框顶 & 往返",
        approx(hr["to_data"](450), 0.0, 1e-12)
        and approx(hr["to_data"](50), 200.0, 1e-12)
        and approx(hr["to_pixel"](hr["to_data"](123)), 123.0, 1e-9))

    # --- 显示范围（q7 0.5/99.5 百分位） ---
    dr = display_range(list(range(101)))
    chk("display_range 已知百分位 [0.5, 99.5]",
        dr["ranges"]["all"] == [0.5, 99.5])
    drg = display_range({"ch1": [0.0, 10.0], "ch2": [100.0, 200.0]}, mode="global")
    chk("display_range global 全通道同范围",
        drg["ranges"]["ch1"] == drg["ranges"]["ch2"])

    # --- 工步识别（中英文关键词） ---
    cs = classify_steps(["CCCV Chg", "DCHG", "Rest", "搁置", "恒流放电", "mystery"])
    chk("classify_steps 充/放/搁置/未知",
        cs["labels"] == ["chg", "dchg", "rest", "rest", "dchg", None]
        and cs["counts"] == {"chg": 1, "dchg": 2, "rest": 2, "unknown": 1})

    # --- 循环指标已知例：Ah→mAh、比容量、CE、retention、missing ---
    cm = cycle_metrics(
        [{"cycle": 1, "chg": 0.200, "dchg": 0.180},
         {"cycle": 2, "chg": 0.190, "dchg": 0.170},
         {"cycle": 4, "chg": 0.150, "dchg": 0.140}],
        {"charge_key": "chg", "discharge_key": "dchg", "cycle_key": "cycle",
         "capacity_unit": "Ah", "active_material_mass": {"value": 10, "unit": "mg"}})
    c1, c4 = cm["cycles"][0], cm["cycles"][-1]
    chk("cycle_metrics Ah→mAh 与比容量",
        approx(c1["charge_capacity_mah"], 200.0, 1e-9)
        and approx(c1["discharge_specific_mah_g"], 18000.0, 1e-9))
    chk("cycle_metrics CE=Qd/Qc & retention & missing_cycles",
        approx(c1["coulombic_efficiency_pct"], 90.0, 1e-9)
        and approx(c4["retention_pct"], 140.0 / 180.0 * 100.0, 1e-9)
        and cm["missing_cycles"] == [3])
    cm2 = cycle_metrics(
        [{"cycle": 1, "cap": 100.0, "step": "chg"}, {"cycle": 1, "cap": 95.0, "step": "dchg"},
         {"cycle": 2, "cap": 98.0, "step": "chg"}],
        {"value_key": "cap", "step_key": "step", "cycle_key": "cycle",
         "capacity_type": "charge"})
    chk("cycle_metrics 单列模式 & 缺侧 CE=null",
        cm2["cycles"][1]["coulombic_efficiency_pct"] is None
        and cm2["null_ce_cycles"] == [2]
        and cm2["cycles"][0]["coulombic_efficiency_pct"] == 95.0)

    # --- missing_policy 三策略 ---
    mp_rows = [{"a": 1}, {"a": None}, {"b": 2}, {"a": "bad"}]
    mp_skip = missing_policy(mp_rows, "a", policy="skip")
    chk("missing_policy skip", mp_skip["n_out"] == 1 and len(mp_skip["dropped"]) == 3)
    mp_none = missing_policy(mp_rows, "a", policy="interpolate_none")
    chk("missing_policy interpolate_none 显式 null 不补造",
        mp_none["n_out"] == 4 and mp_none["rows"][1]["a"] is None
        and len(mp_none["missing"]) == 3)
    try:
        missing_policy(mp_rows, "a", policy="fail")
        chk("missing_policy fail → MISSING_VALUE", False)
    except FigkitError as e:
        chk("missing_policy fail → MISSING_VALUE", e.code == "MISSING_VALUE")

    failed = [c for c in checks if not c["pass"]]
    if failed:
        raise FigkitError(
            "SELFTEST_FAILED",
            "stat 内核自检失败 %d/%d 项: %s"
            % (len(failed), len(checks), [c["name"] for c in failed]),
            {"failed": failed})
    return {"ok": True, "version": MODULE_VERSION, "n_checks": len(checks),
            "checks": checks}


if __name__ == "__main__":
    import json as _json
    try:
        print(_json.dumps(selftest(), ensure_ascii=False, indent=1))
    except FigkitError as e:
        print(_json.dumps({"ok": False, "error_code": e.code,
                           "message": e.message, "detail": e.detail},
                          ensure_ascii=False, indent=1))
        raise SystemExit(1)
