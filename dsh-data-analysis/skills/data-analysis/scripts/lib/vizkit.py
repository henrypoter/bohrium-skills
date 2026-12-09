# -*- coding: utf-8 -*-
"""vizkit.py — data-analysis 可视化内核（纯 Python 3 标准库）：D3 可视化模块。

三个子命令（签名统一 (env, ns)，由 datakit.py 分发）：

  vizspec    按 purpose + 数据类型推荐图型（含不推荐理由），并从 CSV 真算
             每组 n/mean/SD/SEM/CI95（口径与 stat.summarize 完全一致），
             产出 chart_spec.json。
  render     把 chart_spec.json 渲染为发表级 SVG（85mm 单栏、≥7pt 字号、
             误差线明确标注 sd/sem/ci95、显著性括号、内嵌 width/height/
             viewBox + data-* 锚点），渲染后回读 SVG 自校验数字一致性
             （RENDER_DATA_INCONSISTENT 必拦）。
  readability 按图表 manifest 机检：单栏宽度换算字号、色盲（红绿对必查，
             Machado 模拟）+ 灰度亮度差、误差线定义、类别数、轴标目/单位/
             图例齐全。

铁律：
  1. 仅标准库（json/os/re/csv/math/hashlib/datetime）+ 包内 vecdoc/stat/envelope。
  2. 一切可预期失败走 FigkitError/fail_command，绝不裸抛异常。
  3. 绘图统计量一律来自 CSV 实算并经 stat.summarize（t 分布 CI95），
     绝不写死、绝不静默置零。
  4. 渲染后回读 SVG 校验与 spec.data 一致；色盲违例给出具体混淆色对。

复用来源（competition-p5/dec-analysis-q3 visual_tool.py，60/60 bench 已验证）：
  - cmd_recommend 的选型/拒用理由骨架（recommend）
  - build_plot_data 的分桶/五数概括/直方图分箱（vizspec 抽取）
  - nice_ticks / fmt / quantile / render_scene 版面模板（render）
  - deuteranopia 思路升级为 Machado(2009) protan/deutan 模拟（readability）
"""
import csv
import json
import math
import os
import re
from datetime import datetime, timezone

try:  # 包内相对导入（正常路径）
    from .envelope import (FigkitError, add_violation, bind_artifact,
                           fail_command, mark_unchecked, read_json, sha256_file)
    from . import stat as _stat
    from . import vecdoc
except ImportError:  # 允许独立脚本方式调试
    from envelope import (FigkitError, add_violation, bind_artifact,  # noqa: E402
                          fail_command, mark_unchecked, read_json, sha256_file)
    import stat as _stat  # noqa: E402
    import vecdoc  # noqa: E402

__all__ = ["cmd_vizspec", "cmd_render", "cmd_readability"]

MODULE_VERSION = "1.0.0"

# ---------------------------------------------------------------- 常量与上界
PALETTE = ["#0072B2", "#D55E00", "#009E73", "#CC79A7",
           "#E69F00", "#56B4E9", "#F0E442", "#999999"]  # Okabe-Ito（CVD 安全）
ERR_TYPES = ("sd", "sem", "ci95")
PURPOSES = ("distribution", "comparison", "correlation", "trend", "composition")
RENDERABLE = ("bar", "box", "scatter", "line", "hist")

MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "-", "--", "."}
COL_WIDTH_MM = 85.0          # 单栏宽度
MIN_FONT_PT = 7.0            # 85mm 单栏下最小可读字号（标题≥7pt 等效）
MAX_CATEGORIES = 8           # 单图类别数上限
MAX_PIE_CATEGORIES = 6       # 构成图饼图/堆叠条建议上限

# CVD 模拟（Machado et al. 2009, severity=1.0），用于 protan/deutan 混淆判定
_CVD_MATRICES = {
    "protan": ((0.152286, 1.052583, -0.204868),
               (0.114503, 0.786281, 0.099216),
               (-0.003882, -0.048116, 1.051998)),
    "deutan": ((0.367322, 0.860646, -0.227968),
               (0.280085, 0.672501, 0.047413),
               (-0.011820, 0.042940, 0.968881)),
}
CVD_RG_RATIO = 0.35      # 红绿对：模拟后距离缩到正常的 35% 以下即判混淆
CVD_ABS_TOL = 40.0       # 任意色对模拟绝对距离下限
GRAY_LUM_DELTA = 20.0    # 灰度可辨的最小亮度差（Rec.709）
RGB_NORMAL_TOL = 40.0    # 正常视觉下即过近的色距


# ================================================================ 基础工具

def _to_float(value):
    """尽力解析为有限 float；失败返回 None（绝不抛异常、绝不静默置零）。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        x = float(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _read_csv_rows(path):
    """读取 CSV（utf-8-sig → gb18030 回退），返回 (rows, fields)。

    空表头/重复列名/空表一律 fail_command，绝不裸抛 csv.Error/UnicodeDecodeError。
    """
    if not path or not os.path.isfile(path):
        fail_command("INPUT_NOT_FOUND", "CSV 不存在: %s" % path, {"path": path})
    last = None
    for enc in ("utf-8-sig", "gb18030"):
        try:
            with open(path, encoding=enc, newline="") as fh:
                reader = csv.DictReader(fh)
                fields = reader.fieldnames
                if not fields or len(fields) != len(set(fields)) \
                        or any(not str(f).strip() for f in fields):
                    fail_command("CSV_HEADER_INVALID",
                                 "%s 表头为空/含重复列名: %r" % (path, fields))
                rows = list(reader)
            if not rows:
                fail_command("CSV_EMPTY", "%s 没有任何数据行" % path, {"path": path})
            if any(None in r for r in rows):
                fail_command("CSV_ROW_MISMATCH",
                             "%s 存在超出表头宽度的行" % path, {"path": path})
            return rows, list(fields)
        except UnicodeDecodeError as exc:
            last = exc
    fail_command("ENCODING_UNKNOWN", "%s 解码失败（utf-8/gb18030 均不行）: %s"
                 % (path, last), {"path": path})


def _column_kind(rows, col):
    """列类型判定：numeric | datetime | categorical | empty。"""
    vals = [str(r.get(col, "")).strip() for r in rows]
    vals = [v for v in vals if v.lower() not in MISSING_TOKENS]
    if not vals:
        return "empty"
    if all(_to_float(v) is not None for v in vals):
        return "numeric"
    ok_date = True
    for v in vals:
        try:
            datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            ok_date = False
            break
    return "datetime" if ok_date else "categorical"


def _quantile(values, p):
    """线性插值分位数（visual_tool quantile，bench 已验证口径）。"""
    s = sorted(values)
    if len(s) == 1:
        return float(s[0])
    k = (len(s) - 1) * p
    lo = int(math.floor(k))
    hi = min(lo + 1, len(s) - 1)
    return float(s[lo]) + (float(s[hi]) - float(s[lo])) * (k - lo)


def _nice_ticks(low, high, count=5, include_zero=False):
    """1/2/5×10^k 友好刻度（visual_tool nice_ticks）。"""
    if include_zero:
        low = min(0.0, low)
    if low == high:
        low -= 0.5
        high += 0.5
    raw = (high - low) / count
    power = 10.0 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
    step = min((1, 2, 5, 10), key=lambda m: abs(m * power - raw)) * power
    start = math.floor(low / step) * step
    end = math.ceil(high / step) * step
    ticks = []
    for i in range(int(round((end - start) / step)) + 1):
        v = start + i * step
        if low - 1e-12 <= v <= high + 1e-12:
            ticks.append(round(v, 12))
    return ticks, [start, end]


def _fmt(value):
    """刻度数字格式（visual_tool fmt）。"""
    v = float(value)
    if abs(v) >= 1e5 or (abs(v) < 1e-3 and v != 0):
        return "%.2g" % v
    return ("%.6f" % v).rstrip("0").rstrip(".") or "0"


def _axis_title(name, unit=""):
    return ("%s [%s]" % (name, unit)) if unit else str(name)


def _esc_unit(s):
    return str(s or "")


# ================================================================ 选型内核

def _recommend(purpose, xkind, ykind, has_group, n_cat, err_declared):
    """按 purpose + 数据类型给 (chart_type, reason, rejected[(chart, reason)])。

    返回 None 表示字段类型与 purpose 不匹配（调用方报 CHART_DATA_MISMATCH）。
    逻辑骨架复用 visual_tool.cmd_recommend（60/60 bench）。
    """
    pie = ("pie", "饼图用角度/面积编码，人眼对长度/位置的判读远优于角度，"
                  "不利于精确比较且类别稍多即不可读")
    d3 = ("3d", "3D 透视引入虚假深度、遮挡与畸变，发表图一律不用")
    if purpose == "correlation":
        if xkind == "numeric" and ykind == "numeric":
            return ("scatter",
                    "两个连续变量用位置编码，叠加最小二乘回归线呈现相关方向与强度",
                    [pie, d3])
        return None
    if purpose == "trend":
        if xkind in ("numeric", "datetime") and ykind == "numeric":
            return ("line",
                    "有序时间/连续 x 用线段表达顺序与走势；不得改画无序并列柱",
                    [pie, ("unordered_bar", "趋势是有序数据，并列柱无法表达先后顺序")])
        return None
    if purpose == "comparison":
        if xkind == "categorical" and ykind == "numeric":
            if err_declared:
                return ("bar",
                        "无序类别比较用长度编码且基线为 0；均值±误差线（已声明 %s）"
                        "直观给出中心趋势与不确定度" % err_declared,
                        [pie, d3, ("truncated_bar", "柱状图截断非零基线会夸大组间差异")])
            return ("box",
                    "分组分布用箱线图（Q1/median/Q3 + 1.5×IQR 须线）保留全部样本"
                    "信息并标注 n；声明误差线口径后可改画均值±误差柱",
                    [pie, d3, ("truncated_bar", "柱状图截断非零基线会夸大组间差异")])
        return None
    if purpose == "distribution":
        if ykind == "numeric":
            grouped = has_group or (xkind == "categorical")
            if grouped:
                return ("box",
                        "分组样本用五数概括呈现分布形态并保留样本量，优于只画均值",
                        [pie, d3])
            return ("hist",
                    "单连续变量用等宽 bin 直方图显示分布形状；bin 数取 √n",
                    [pie, d3])
        return None
    if purpose == "composition":
        if xkind == "categorical" and ykind == "numeric":
            return ("stacked_bar",
                    "构成用堆叠长度（共享基线）而非饼图角度；各类别份额可精确判读",
                    [pie, d3])
        return None
    return None


# ================================================================ 数据抽取

def _extract_grouped(rows, x, y, group):
    """bar/box：按 (x 类别 [, group 系列]) 分桶，返回 (entries, excluded)。

    统计量全部经 stat.summarize（t 分布 CI95，与统计口径一致），绝不手写。
    """
    buckets = {}
    order = []
    excluded = 0
    for i, row in enumerate(rows):
        raw = str(row.get(y, "")).strip()
        if raw.lower() in MISSING_TOKENS:
            excluded += 1
            continue
        val = _to_float(raw)
        if val is None:
            fail_command("CSV_VALUE_INVALID",
                         "第 %d 行 %s=%r 不是有限数值（未声明缺失），不得绘图"
                         % (i + 2, y, row.get(y)), {"row": i + 2, "column": y})
        cat = str(row.get(x, "")).strip() if x else "All"
        grp = str(row.get(group, "")).strip() if group else None
        label = cat if grp is None else "%s / %s" % (cat, grp)
        if label not in buckets:
            buckets[label] = {"group": label, "category": cat, "series": grp,
                              "values": []}
            order.append(label)
        buckets[label]["values"].append(val)
    if not buckets:
        fail_command("EMPTY_VALUES", "清洗后没有可绘制数据（y 全部缺失）")
    entries = []
    for label in order:
        b = buckets[label]
        vals = b["values"]
        s = _stat.summarize(vals, agg="mean", spread="sem")
        q1, med, q3 = _quantile(vals, .25), _quantile(vals, .5), _quantile(vals, .75)
        iqr = q3 - q1
        inliers = [v for v in vals if q1 - 1.5 * iqr <= v <= q3 + 1.5 * iqr]
        outliers = [v for v in vals if v not in inliers]
        entries.append({
            "group": label, "category": b["category"], "series": b["series"],
            "n": s["n"], "mean": s["mean"], "sd": s["sd"], "sem": s["sem"],
            "ci95_lo": s["ci95_low"], "ci95_hi": s["ci95_high"],
            "min": s["min"], "max": s["max"],
            "q1": q1, "median": med, "q3": q3,
            "whisker_lo": min(inliers) if inliers else s["min"],
            "whisker_hi": max(inliers) if inliers else s["max"],
            "outliers": outliers,
        })
    return entries, excluded


def _extract_points(rows, x, y, group):
    """scatter/trend：逐行取 (x, y [, group])，x 为数值或 ISO 时间。"""
    entries, excluded = [], 0
    xkind = _column_kind(rows, x)
    for i, row in enumerate(rows):
        rawx = str(row.get(x, "")).strip()
        rawy = str(row.get(y, "")).strip()
        if rawx.lower() in MISSING_TOKENS or rawy.lower() in MISSING_TOKENS:
            excluded += 1
            continue
        valy = _to_float(rawy)
        if valy is None:
            fail_command("CSV_VALUE_INVALID",
                         "第 %d 行 %s=%r 不是有限数值" % (i + 2, y, row.get(y)))
        if xkind == "datetime":
            try:
                xval = datetime.fromisoformat(rawx.replace("Z", "+00:00"))
                xval = xval.replace(tzinfo=timezone.utc).timestamp() \
                    if xval.tzinfo is None else xval.timestamp()
            except ValueError:
                fail_command("CSV_VALUE_INVALID", "第 %d 行 %s=%r 不是合法时间"
                             % (i + 2, x, rawx))
            xraw = rawx
        else:
            xval = _to_float(rawx)
            if xval is None:
                fail_command("CSV_VALUE_INVALID", "第 %d 行 %s=%r 不是有限数值"
                             % (i + 2, x, rawx))
            xraw = xval
        entries.append({"group": str(row.get(group)).strip() if group else "all",
                        "x": xval, "x_raw": xraw, "y": valy})
    if not entries:
        fail_command("EMPTY_VALUES", "清洗后没有可绘制点（x/y 缺失过多）")
    entries.sort(key=lambda e: (e["group"], e["x"]))
    return entries, excluded, xkind


def _extract_hist(rows, y, bins=None):
    """hist：等宽分箱，bin 数默认 ceil(√n)（visual_tool 口径）。"""
    vals = []
    excluded = 0
    for row in rows:
        raw = str(row.get(y, "")).strip()
        if raw.lower() in MISSING_TOKENS:
            excluded += 1
            continue
        v = _to_float(raw)
        if v is None:
            fail_command("CSV_VALUE_INVALID", "%s=%r 不是有限数值" % (y, row.get(y)))
        vals.append(v)
    if not vals:
        fail_command("EMPTY_VALUES", "没有可绘制数值")
    bins = int(bins) if bins else max(1, math.ceil(math.sqrt(len(vals))))
    if not 1 <= bins <= 200:
        fail_command("BINS_INVALID", "bins 须在 1..200: %r" % bins, {"bins": bins})
    low, high = min(vals), max(vals)
    if low == high:
        low, high = low - 0.5, high + 0.5
    width = (high - low) / bins
    entries = []
    for i in range(bins):
        left = low + i * width
        right = high if i == bins - 1 else low + (i + 1) * width
        count = sum(1 for v in vals if (left <= v < right) or (i == bins - 1 and v == high))
        entries.append({"bin": i + 1, "bin_start": left, "bin_end": right,
                        "count": count})
    return entries, excluded


def _extract_stacked(rows, x, y, group):
    """composition：按类别（[, 系列]）求和构成堆叠条。"""
    totals = {}
    order = []
    excluded = 0
    for row in rows:
        raw = str(row.get(y, "")).strip()
        if raw.lower() in MISSING_TOKENS:
            excluded += 1
            continue
        v = _to_float(raw)
        if v is None:
            fail_command("CSV_VALUE_INVALID", "%s=%r 不是有限数值" % (y, row.get(y)))
        cat = str(row.get(x, "")).strip()
        grp = str(row.get(group, "")).strip() if group else None
        key = (cat, grp)
        if key not in totals:
            totals[key] = 0.0
            order.append(key)
        totals[key] += v
    return ([{"category": c, "series": g, "value": totals[(c, g)]}
             for c, g in order], excluded)


def _make_caption(chart_type, entries, labels, excluded):
    names = {"bar": "均值±误差柱图", "box": "箱线图", "scatter": "散点图",
             "line": "折线图", "hist": "直方图", "stacked_bar": "堆叠条图"}
    n_text = "; ".join("n(%s)=%d" % (e["group"], e["n"])
                       for e in entries if "n" in e)
    err = labels.get("error_bar_def")
    err_text = "; 误差线=±%s" % err.upper() if err else ""
    parts = ["%s：x=%s，y=%s" % (names.get(chart_type, chart_type),
                                labels.get("x_title") or "-",
                                _axis_title(labels.get("y_title") or "-",
                                            labels.get("unit") or ""))]
    if n_text:
        parts.append(n_text)
    parts.append("排除缺失=%d" % excluded)
    if err_text:
        parts.append(err_text.strip("; "))
    if chart_type == "box":
        parts.append("箱线=Q1/median/Q3，须线=1.5×IQR 内极值")
    return "；".join(parts) + "。"


# ================================================================ cmd_vizspec

def cmd_vizspec(env, ns):
    """viz.json（purpose/x/y/group/error）+ CSV → chart_spec.json（真算统计量）。"""
    csv_path = getattr(ns, "csv", None) or (ns.paths[0] if ns.paths else None)
    spec_path = getattr(ns, "spec", None) or (ns.paths[1] if len(ns.paths) > 1 else None)
    if not csv_path:
        fail_command("INPUT_MISSING", "缺少 --csv（输入数据表）")
    if not spec_path:
        fail_command("INPUT_MISSING", "缺少 --spec（viz.json 选型说明）")
    viz = read_json(spec_path)
    if not isinstance(viz, dict):
        fail_command("SPEC_INVALID", "viz.json 顶层必须是对象: %r" % type(viz).__name__)
    purpose = str(viz.get("purpose") or "").strip().lower()
    if purpose not in PURPOSES:
        fail_command("PURPOSE_UNKNOWN",
                     "purpose 必须是 %s 之一: %r" % ("/".join(PURPOSES), purpose),
                     {"purpose": purpose})
    x, y, group = viz.get("x"), viz.get("y"), viz.get("group")
    err = viz.get("error")
    err_norm = str(err).strip().lower() if err is not None else None
    rows, fields = _read_csv_rows(csv_path)
    for col in (x, y, group):
        if col and col not in fields:
            fail_command("COLUMN_NOT_FOUND", "字段不存在: %r（实际列: %s）"
                         % (col, ", ".join(fields)), {"column": col})
    xkind = _column_kind(rows, x) if x else None
    ykind = _column_kind(rows, y) if y else None

    # CHART_DATA_MISMATCH：spec 说分类但列是连续（或反之的硬性冲突）
    if purpose in ("comparison", "composition") and x and xkind != "categorical":
        add_violation(env, "CHART_DATA_MISMATCH", target="x:%s" % x,
                      expected="categorical（%s 目的要求 x 为类别列）" % purpose,
                      actual=xkind, locator=csv_path)
    if y and ykind != "numeric" and purpose != "composition":
        add_violation(env, "CHART_DATA_MISMATCH", target="y:%s" % y,
                      expected="numeric（连续测量值）", actual=ykind, locator=csv_path)

    err_declared = err_norm if err_norm in ERR_TYPES else None
    rec = _recommend(purpose, xkind, ykind, group is not None,
                     len({str(r.get(x)).strip() for r in rows}) if x else 0,
                     err_declared)
    chart_type = reason = rejected = None
    if rec:
        chart_type, reason, rejected = rec

    n_cat = len({str(r.get(x)).strip() for r in rows}) if x else 0
    if purpose == "composition" and n_cat > MAX_PIE_CATEGORIES:
        add_violation(env, "PIE_CATEGORY_OVERFLOW", target="x:%s" % x,
                      expected="类别数 ≤ %d 才可用饼图/单堆叠条" % MAX_PIE_CATEGORIES,
                      actual=n_cat,
                      recommendation="改用分面或按明确规则归并，不硬塞单图")
    # ERROR_BAR_UNDEFINED：比较/柱图含误差线但 viz.json 未声明 sd/sem/ci95
    if purpose == "comparison" and err_declared is None:
        add_violation(env, "ERROR_BAR_UNDEFINED", target="viz.error",
                      expected="|".join(ERR_TYPES),
                      actual=err,
                      note="bar 图必须声明误差线口径；可改声明 error 后重跑，"
                           "或采用不需误差线的箱线图")

    # 从 CSV 抽取绘图数据（统计量一律走 stat.summarize 实算）
    xkind_eff = xkind
    if chart_type in ("bar", "box"):
        entries, excluded = _extract_grouped(rows, x, y, group)
    elif chart_type == "hist":
        entries, excluded = _extract_hist(rows, y, viz.get("bins"))
    elif chart_type in ("scatter", "line"):
        entries, excluded, xkind_eff = _extract_points(rows, x, y, group)
    elif chart_type == "stacked_bar":
        entries, excluded = _extract_stacked(rows, x, y, group)
    elif chart_type is None:
        entries, excluded = [], 0
        mark_unchecked(env, "plot_data",
                       "字段类型与 purpose 不匹配（CHART_DATA_MISMATCH），未抽取数据")
    else:
        fail_command("CHART_TYPE_UNSUPPORTED", "vizspec 暂不支持图型: %r" % chart_type)

    groups = sorted({e.get("group", "all") for e in entries}) if entries else []
    if len(groups) > MAX_CATEGORIES:
        add_violation(env, "CATEGORY_OVERLOAD", target="groups",
                      expected="≤ %d 组" % MAX_CATEGORIES, actual=len(groups),
                      recommendation="先分面或按明确规则归并后再绘图")

    labels = {
        "x_title": str(x) if x else ("bin" if chart_type == "hist" else ""),
        "y_title": str(y) if y else "count",
        "unit": _esc_unit(viz.get("unit")),
        "error_bar_def": err_declared,
        "caption": "",
    }
    labels["caption"] = _make_caption(chart_type or "undetermined", entries,
                                      labels, excluded) if entries else ""
    if viz.get("title"):
        labels["title"] = str(viz["title"])

    chart_spec = {
        "spec_version": MODULE_VERSION,
        "chart_type": chart_type,
        "purpose": purpose,
        "source_csv": os.path.abspath(csv_path),
        "recommendation": {
            "recommended": chart_type,
            "reason": reason,
            "rejected": [{"chart": c, "reason": r} for c, r in (rejected or [])],
        },
        "data": entries,
        "encoding": {
            "x": {"field": x, "type": xkind_eff},
            "y": {"field": y, "type": ykind},
            "group": {"field": group} if group else None,
            "error_bar": err_declared,
        },
        "labels": labels,
        "excluded_rows": excluded,
        "n_rows": len(rows),
    }
    if viz.get("significance"):
        chart_spec["significance"] = viz["significance"]

    out = getattr(ns, "out", None) or os.path.join(os.path.dirname(os.path.abspath(spec_path)),
                                                   "chart_spec.json")
    try:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(chart_spec, fh, ensure_ascii=False, indent=2, allow_nan=False)
    except OSError as exc:
        fail_command("FILE_UNWRITABLE", "chart_spec 写出失败 %s: %s" % (out, exc))
    bind_artifact(env, out)

    env["metrics"].update({
        "rows": len(rows), "groups": len(groups), "excluded_rows": excluded,
        "recommended": chart_type, "purpose": purpose,
    })
    env["summary"] = ("vizspec → %s（%s），%d 组，chart_spec: %s"
                      % (chart_type, purpose, len(groups), out))
    env["next_actions"].extend([
        "人工确认推荐图型与被拒图型理由符合期刊/题面要求（recommendation 字段）",
        "若 ERROR_BAR_UNDEFINED：在 viz.json 声明 error=sd|sem|ci95 后重跑 vizspec，"
        "或确认改用箱线图",
        "核对 labels.caption 中 n/误差线口径，再交给 render 渲染 SVG",
    ])
    return env


# ================================================================ cmd_render

def _pt_px(pt, dpi):
    return pt * dpi / 72.0


def _group_color_map(groups):
    return {g: PALETTE[i % len(PALETTE)] for i, g in enumerate(groups)}


def _err_extent(entry, err_def):
    """按声明口径取误差线半宽；不可估计返回 None（绝不静默置 0）。"""
    if err_def == "sd":
        return entry.get("sd")
    if err_def == "sem":
        return entry.get("sem")
    if err_def == "ci95":
        lo, hi, m = entry.get("ci95_lo"), entry.get("ci95_hi"), entry.get("mean")
        if lo is None or hi is None or m is None:
            return None
        return max(m - lo, hi - m)
    return None


def _build_bar(spec, W, H, dpi, font):
    """均值±误差柱图 → (elements, texts, verify_pairs, y_info)。"""
    data = spec["data"]
    err_def = spec["labels"].get("error_bar_def")
    groups = [e["group"] for e in data]
    colors = _group_color_map(sorted(set(groups)))
    left, right = math.ceil(W * .16), math.ceil(W * .05)
    top, bottom = math.ceil(H * .18), math.ceil(H * .26)
    pw, ph = W - left - right, H - top - bottom
    yvals = []
    for e in data:
        yvals.append(float(e["mean"]))
        ext = _err_extent(e, err_def) if err_def else None
        if ext is not None:
            yvals.extend([float(e["mean"]) - ext, float(e["mean"]) + ext])
    ylow, yhigh = min(0.0, min(yvals)), max(0.0, max(yvals))
    if spec.get("significance"):  # 显著性括号预留头部空间（落在绘图区内，不撞图例）
        yhigh += (yhigh - ylow or 1.0) * 0.18 * len(spec["significance"])
    yticks, ydom = _nice_ticks(ylow, yhigh, include_zero=True)
    yp = lambda v: top + ph - (v - ydom[0]) / (ydom[1] - ydom[0]) * ph
    slot = pw / max(1, len(groups))
    bw = slot * .62
    elements, texts, verify = [], [], []
    for tick in yticks:
        elements.append({"tag": "line", "x1": left, "y1": yp(tick),
                         "x2": left + pw, "y2": yp(tick), "stroke": "#DDDDDD",
                         "stroke_width": max(1, dpi / 300)})
        texts.append({"content": _fmt(tick), "x": left - 8, "y": yp(tick),
                      "font_size": font["tick"], "anchor": "end", "fill": "#000000"})
    elements.append({"tag": "line", "x1": left, "y1": top, "x2": left, "y2": top + ph,
                     "stroke": "#000000", "stroke_width": max(1.5, dpi / 150)})
    elements.append({"tag": "line", "x1": left, "y1": top + ph, "x2": left + pw,
                     "y2": top + ph, "stroke": "#000000", "stroke_width": max(1.5, dpi / 150)})
    max_err_top = 0.0
    for i, e in enumerate(data):
        cx = left + (i + .5) * slot
        x0 = cx - bw / 2
        y0, y1 = yp(0), yp(float(e["mean"]))
        color = colors[e["group"]]
        ext = _err_extent(e, err_def) if err_def else None
        lo_v = hi_v = None
        if ext is not None:
            lo_v, hi_v = float(e["mean"]) - ext, float(e["mean"]) + ext
            max_err_top = max(max_err_top, hi_v)
        else:
            max_err_top = max(max_err_top, float(e["mean"]))
        verify.append((e["group"], float(e["mean"]), lo_v, hi_v))
        elements.append({"tag": "rect", "x": x0, "y": min(y0, y1), "width": bw,
                         "height": abs(y1 - y0), "fill": color,
                         "data": {"role": "bar", "group": e["group"],
                                  "verify": "group=%s;;mean=%.6f;;lo=%s;;hi=%s"
                                  % (e["group"], float(e["mean"]),
                                     "%.6f" % lo_v if lo_v is not None else "none",
                                     "%.6f" % hi_v if hi_v is not None else "none")}})
        if ext is not None:
            ex = cx
            for yy in (yp(lo_v), yp(hi_v)):
                elements.append({"tag": "line", "x1": ex - bw * .18, "y1": yy,
                                 "x2": ex + bw * .18, "y2": yy, "stroke": "#000000",
                                 "stroke_width": max(1.5, dpi / 150)})
            elements.append({"tag": "line", "x1": ex, "y1": yp(lo_v), "x2": ex,
                             "y2": yp(hi_v), "stroke": "#000000",
                             "stroke_width": max(1.5, dpi / 150),
                             "data": {"role": "error-bar", "group": e["group"],
                                      "err_type": err_def}})
        texts.append({"content": str(e["group"]), "x": cx, "y": top + ph + font["tick"] * 1.2,
                      "font_size": font["tick"], "anchor": "middle", "fill": "#000000"})
        texts.append({"content": "n=%d" % e["n"], "x": cx,
                      "y": top + ph + font["tick"] * 2.2,
                      "font_size": font["tick"] * .9, "anchor": "middle",
                      "fill": "#444444"})
    # 图例（颜色→组），并明确标注误差线类型
    lx = left
    for gname in sorted(set(groups)):
        elements.append({"tag": "rect", "x": lx, "y": top - font["label"] * 1.6,
                         "width": font["label"] * .9, "height": font["label"] * .9,
                         "fill": colors[gname]})
        texts.append({"content": str(gname), "x": lx + font["label"] * 1.2,
                      "y": top - font["label"] * .8, "font_size": font["label"] * .9,
                      "fill": "#000000"})
        lx += font["label"] * (len(str(gname)) * .62 + 2.2)
    if err_def:
        texts.append({"content": "error bars = ±%s" % err_def.upper(),
                      "x": left + pw, "y": top - font["label"] * .8,
                      "font_size": font["label"] * .9, "anchor": "end",
                      "fill": "#000000", "data": {"role": "error-type-label"}})
    y_info = {"yp": yp, "top": top, "ph": ph, "pw": pw, "left": left,
              "slots": {g: left + (i + .5) * slot for i, g in enumerate(groups)},
              "max_err_top": max_err_top, "ydom": ydom}
    return elements, texts, verify, y_info


def _build_box(spec, W, H, dpi, font):
    data = spec["data"]
    groups = [e["group"] for e in data]
    colors = _group_color_map(sorted(set(groups)))
    left, right = math.ceil(W * .16), math.ceil(W * .05)
    top, bottom = math.ceil(H * .18), math.ceil(H * .26)
    pw, ph = W - left - right, H - top - bottom
    yvals = []
    for e in data:
        yvals.extend([float(e["q1"]), float(e["median"]), float(e["q3"]),
                      float(e["whisker_lo"]), float(e["whisker_hi"])] + e["outliers"])
    ylow, yhigh = min(yvals), max(yvals)
    if spec.get("significance"):
        yhigh += (yhigh - ylow or 1.0) * 0.18 * len(spec["significance"])
    yticks, ydom = _nice_ticks(ylow, yhigh)
    yp = lambda v: top + ph - (v - ydom[0]) / (ydom[1] - ydom[0]) * ph
    slot = pw / max(1, len(groups))
    bw = slot * .5
    elements, texts, verify = [], [], []
    for tick in yticks:
        elements.append({"tag": "line", "x1": left, "y1": yp(tick), "x2": left + pw,
                         "y2": yp(tick), "stroke": "#DDDDDD",
                         "stroke_width": max(1, dpi / 300)})
        texts.append({"content": _fmt(tick), "x": left - 8, "y": yp(tick),
                      "font_size": font["tick"], "anchor": "end", "fill": "#000000"})
    elements.append({"tag": "line", "x1": left, "y1": top, "x2": left, "y2": top + ph,
                     "stroke": "#000000", "stroke_width": max(1.5, dpi / 150)})
    elements.append({"tag": "line", "x1": left, "y1": top + ph, "x2": left + pw,
                     "y2": top + ph, "stroke": "#000000", "stroke_width": max(1.5, dpi / 150)})
    for i, e in enumerate(data):
        cx = left + (i + .5) * slot
        color = colors[e["group"]]
        verify.append((e["group"], float(e["median"]), float(e["q1"]), float(e["q3"])))
        elements.append({"tag": "line", "x1": cx, "y1": yp(float(e["whisker_lo"])),
                         "x2": cx, "y2": yp(float(e["whisker_hi"])), "stroke": "#000000",
                         "stroke_width": max(1.2, dpi / 200)})
        for wv in (e["whisker_lo"], e["whisker_hi"]):
            elements.append({"tag": "line", "x1": cx - bw * .25, "y1": yp(float(wv)),
                             "x2": cx + bw * .25, "y2": yp(float(wv)), "stroke": "#000000",
                             "stroke_width": max(1.2, dpi / 200)})
        elements.append({"tag": "rect", "x": cx - bw / 2, "y": yp(float(e["q3"])),
                         "width": bw, "height": yp(float(e["q1"])) - yp(float(e["q3"])),
                         "fill": color,
                         "data": {"role": "box", "group": e["group"],
                                  "verify": "group=%s;;median=%.6f;;q1=%.6f;;q3=%.6f"
                                  % (e["group"], float(e["median"]),
                                     float(e["q1"]), float(e["q3"]))}})
        elements.append({"tag": "line", "x1": cx - bw / 2, "y1": yp(float(e["median"])),
                         "x2": cx + bw / 2, "y2": yp(float(e["median"])),
                         "stroke": "#000000", "stroke_width": max(2, dpi / 120)})
        for ov in e["outliers"]:
            elements.append({"tag": "circle", "cx": cx, "cy": yp(float(ov)),
                             "r": max(2, dpi / 200), "fill": "none",
                             "stroke": color, "stroke_width": max(1, dpi / 300)})
        texts.append({"content": str(e["group"]), "x": cx, "y": top + ph + font["tick"] * 1.2,
                      "font_size": font["tick"], "anchor": "middle", "fill": "#000000"})
        texts.append({"content": "n=%d" % e["n"], "x": cx,
                      "y": top + ph + font["tick"] * 2.2,
                      "font_size": font["tick"] * .9, "anchor": "middle",
                      "fill": "#444444"})
    lx = left
    for gname in sorted(set(groups)):
        elements.append({"tag": "rect", "x": lx, "y": top - font["label"] * 1.6,
                         "width": font["label"] * .9, "height": font["label"] * .9,
                         "fill": colors[gname]})
        texts.append({"content": str(gname), "x": lx + font["label"] * 1.2,
                      "y": top - font["label"] * .8, "font_size": font["label"] * .9,
                      "fill": "#000000"})
        lx += font["label"] * (len(str(gname)) * .62 + 2.2)
    texts.append({"content": "box = Q1/median/Q3, whisker = 1.5×IQR",
                  "x": left + pw, "y": top - font["label"] * .8,
                  "font_size": font["label"] * .9, "anchor": "end", "fill": "#000000"})
    y_info = {"yp": yp, "top": top, "ph": ph, "pw": pw, "left": left,
              "slots": {g: left + (i + .5) * slot for i, g in enumerate(groups)},
              "max_err_top": yhigh, "ydom": ydom}
    return elements, texts, verify, y_info


def _build_scatter(spec, W, H, dpi, font):
    data = spec["data"]
    groups = sorted({e["group"] for e in data})
    colors = _group_color_map(groups)
    shapes = ["circle", "square", "diamond", "triangle"]
    left, right = math.ceil(W * .16), math.ceil(W * .05)
    top, bottom = math.ceil(H * .18), math.ceil(H * .26)
    pw, ph = W - left - right, H - top - bottom
    xs = [float(e["x"]) for e in data]
    ys = [float(e["y"]) for e in data]
    xticks, xdom = _nice_ticks(min(xs), max(xs))
    yticks, ydom = _nice_ticks(min(ys), max(ys))
    xp = lambda v: left + (v - xdom[0]) / (xdom[1] - xdom[0]) * pw
    yp = lambda v: top + ph - (v - ydom[0]) / (ydom[1] - ydom[0]) * ph
    elements, texts, verify = [], [], []
    for tick in yticks:
        elements.append({"tag": "line", "x1": left, "y1": yp(tick), "x2": left + pw,
                         "y2": yp(tick), "stroke": "#DDDDDD",
                         "stroke_width": max(1, dpi / 300)})
        texts.append({"content": _fmt(tick), "x": left - 8, "y": yp(tick),
                      "font_size": font["tick"], "anchor": "end", "fill": "#000000"})
    for tick in xticks:
        texts.append({"content": _fmt(tick), "x": xp(tick), "y": top + ph + font["tick"] * 1.2,
                      "font_size": font["tick"], "anchor": "middle", "fill": "#000000"})
    elements.append({"tag": "line", "x1": left, "y1": top, "x2": left, "y2": top + ph,
                     "stroke": "#000000", "stroke_width": max(1.5, dpi / 150)})
    elements.append({"tag": "line", "x1": left, "y1": top + ph, "x2": left + pw,
                     "y2": top + ph, "stroke": "#000000", "stroke_width": max(1.5, dpi / 150)})
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((v - mx) ** 2 for v in xs)
    slope = sum((a - mx) * (b - my) for a, b in zip(xs, ys)) / sxx if sxx > 0 else 0.0
    intercept = my - slope * mx
    x0, x1 = xdom[0], xdom[1]
    elements.append({"tag": "line", "x1": xp(x0), "y1": yp(slope * x0 + intercept),
                     "x2": xp(x1), "y2": yp(slope * x1 + intercept), "stroke": "#000000",
                     "stroke_width": max(1.5, dpi / 150), "stroke_dasharray": "%g,%g"
                     % (dpi / 40, dpi / 60),
                     "data": {"role": "regression-line",
                              "verify": "slope=%.6f;;intercept=%.6f" % (slope, intercept)}})
    for e in data:
        shape = shapes[groups.index(e["group"]) % len(shapes)]
        r = max(2.5, dpi / 120)
        cx, cy = xp(float(e["x"])), yp(float(e["y"]))
        verify.append((float(e["x"]), float(e["y"])))
        el = {"fill": colors[e["group"]], "stroke": colors[e["group"]],
              "data": {"role": "point", "group": e["group"],
                       "verify": "x=%.6f;;y=%.6f" % (float(e["x"]), float(e["y"]))}}
        if shape == "square":
            el.update({"tag": "rect", "x": cx - r, "y": cy - r, "width": 2 * r, "height": 2 * r})
        elif shape == "diamond":
            el.update({"tag": "polygon", "points": [(cx, cy - r), (cx + r, cy),
                                                    (cx, cy + r), (cx - r, cy)]})
        elif shape == "triangle":
            el.update({"tag": "polygon", "points": [(cx, cy - r), (cx + r, cy + r),
                                                    (cx - r, cy + r)]})
        else:
            el.update({"tag": "circle", "cx": cx, "cy": cy, "r": r})
        elements.append(el)
    lx = left
    for gname in groups:
        elements.append({"tag": "circle", "cx": lx + font["label"] * .45,
                         "cy": top - font["label"] * 1.15, "r": font["label"] * .45,
                         "fill": colors[gname]})
        texts.append({"content": str(gname), "x": lx + font["label"] * 1.2,
                      "y": top - font["label"] * .8, "font_size": font["label"] * .9,
                      "fill": "#000000"})
        lx += font["label"] * (len(str(gname)) * .62 + 2.2)
    return elements, texts, verify, {"xp": xp, "yp": yp, "top": top, "ph": ph,
                                     "pw": pw, "left": left, "slots": {}}


def _build_line(spec, W, H, dpi, font):
    data = spec["data"]
    groups = sorted({e["group"] for e in data})
    colors = _group_color_map(groups)
    left, right = math.ceil(W * .16), math.ceil(W * .05)
    top, bottom = math.ceil(H * .18), math.ceil(H * .26)
    pw, ph = W - left - right, H - top - bottom
    xs = [float(e["x"]) for e in data]
    ys = [float(e["y"]) for e in data]
    x_is_date = isinstance(data[0].get("x_raw"), str)
    xticks, xdom = _nice_ticks(min(xs), max(xs), count=4 if x_is_date else 5)
    yticks, ydom = _nice_ticks(min(ys), max(ys))
    xp = lambda v: left + (v - xdom[0]) / (xdom[1] - xdom[0]) * pw
    yp = lambda v: top + ph - (v - ydom[0]) / (ydom[1] - ydom[0]) * ph
    elements, texts, verify = [], [], []
    for tick in yticks:
        elements.append({"tag": "line", "x1": left, "y1": yp(tick), "x2": left + pw,
                         "y2": yp(tick), "stroke": "#DDDDDD",
                         "stroke_width": max(1, dpi / 300)})
        texts.append({"content": _fmt(tick), "x": left - 8, "y": yp(tick),
                      "font_size": font["tick"], "anchor": "end", "fill": "#000000"})
    for tick in xticks:
        if x_is_date:
            label = datetime.fromtimestamp(tick, timezone.utc).date().isoformat()
        else:
            label = _fmt(tick)
        texts.append({"content": label, "x": xp(tick), "y": top + ph + font["tick"] * 1.2,
                      "font_size": font["tick"], "anchor": "middle", "fill": "#000000"})
    elements.append({"tag": "line", "x1": left, "y1": top, "x2": left, "y2": top + ph,
                     "stroke": "#000000", "stroke_width": max(1.5, dpi / 150)})
    elements.append({"tag": "line", "x1": left, "y1": top + ph, "x2": left + pw,
                     "y2": top + ph, "stroke": "#000000", "stroke_width": max(1.5, dpi / 150)})
    slots = {}
    for gname in groups:
        pts = [(xp(float(e["x"])), yp(float(e["y"])))
               for e in data if e["group"] == gname]
        for e in data:
            if e["group"] == gname:
                verify.append((float(e["x"]), float(e["y"])))
        elements.append({"tag": "polyline", "points": pts, "fill": "none",
                         "stroke": colors[gname], "stroke_width": max(2, dpi / 120),
                         "data": {"role": "series-line", "group": gname}})
        for (px, py), e in zip(pts, [e for e in data if e["group"] == gname]):
            elements.append({"tag": "circle", "cx": px, "cy": py,
                             "r": max(2.5, dpi / 120), "fill": colors[gname],
                             "data": {"role": "point", "group": gname,
                                      "verify": "x=%.6f;;y=%.6f"
                                      % (float(e["x"]), float(e["y"]))}})
        slots[gname] = pts[0][0] if pts else left
    lx = left
    for gname in groups:
        elements.append({"tag": "line", "x1": lx, "y1": top - font["label"] * 1.15,
                         "x2": lx + font["label"] * 1.1, "y2": top - font["label"] * 1.15,
                         "stroke": colors[gname], "stroke_width": max(2, dpi / 120)})
        texts.append({"content": str(gname), "x": lx + font["label"] * 1.4,
                      "y": top - font["label"] * .8, "font_size": font["label"] * .9,
                      "fill": "#000000"})
        lx += font["label"] * (len(str(gname)) * .62 + 3.0)
    return elements, texts, verify, {"xp": xp, "yp": yp, "top": top, "ph": ph,
                                     "pw": pw, "left": left, "slots": slots}


def _build_hist(spec, W, H, dpi, font):
    data = spec["data"]
    left, right = math.ceil(W * .16), math.ceil(W * .05)
    top, bottom = math.ceil(H * .18), math.ceil(H * .26)
    pw, ph = W - left - right, H - top - bottom
    counts = [int(e["count"]) for e in data]
    yticks, ydom = _nice_ticks(0, max(counts), include_zero=True)
    low = min(float(e["bin_start"]) for e in data)
    high = max(float(e["bin_end"]) for e in data)
    xticks, xdom = _nice_ticks(low, high)
    xp = lambda v: left + (v - xdom[0]) / (xdom[1] - xdom[0]) * pw
    yp = lambda v: top + ph - (v - ydom[0]) / (ydom[1] - ydom[0]) * ph
    elements, texts, verify = [], [], []
    for tick in yticks:
        elements.append({"tag": "line", "x1": left, "y1": yp(tick), "x2": left + pw,
                         "y2": yp(tick), "stroke": "#DDDDDD",
                         "stroke_width": max(1, dpi / 300)})
        texts.append({"content": _fmt(tick), "x": left - 8, "y": yp(tick),
                      "font_size": font["tick"], "anchor": "end", "fill": "#000000"})
    for tick in xticks:
        texts.append({"content": _fmt(tick), "x": xp(tick), "y": top + ph + font["tick"] * 1.2,
                      "font_size": font["tick"], "anchor": "middle", "fill": "#000000"})
    elements.append({"tag": "line", "x1": left, "y1": top, "x2": left, "y2": top + ph,
                     "stroke": "#000000", "stroke_width": max(1.5, dpi / 150)})
    elements.append({"tag": "line", "x1": left, "y1": top + ph, "x2": left + pw,
                     "y2": top + ph, "stroke": "#000000", "stroke_width": max(1.5, dpi / 150)})
    color = PALETTE[0]
    for e in data:
        x0, x1 = xp(float(e["bin_start"])) + 1, xp(float(e["bin_end"])) - 1
        y0, y1 = yp(0), yp(int(e["count"]))
        verify.append((int(e["bin"]), int(e["count"])))
        elements.append({"tag": "rect", "x": x0, "y": min(y0, y1), "width": max(1, x1 - x0),
                         "height": abs(y1 - y0), "fill": color,
                         "data": {"role": "bin", "verify": "bin=%d;;count=%d"
                                  % (int(e["bin"]), int(e["count"]))}})
    return elements, texts, verify, {"xp": xp, "yp": yp, "top": top, "ph": ph,
                                     "pw": pw, "left": left, "slots": {}}


_BUILDERS = {"bar": _build_bar, "box": _build_box, "scatter": _build_scatter,
             "line": _build_line, "hist": _build_hist}

_VERIFY_RE = re.compile(r"^group=(.*);;mean=([-0-9.eE]+);;lo=([-0-9.eE]+|none);;"
                        r"hi=([-0-9.eE]+|none)$")
_VERIFY_BOX_RE = re.compile(r"^group=(.*);;median=([-0-9.eE]+);;q1=([-0-9.eE]+);;"
                            r"q3=([-0-9.eE]+)$")
_VERIFY_PT_RE = re.compile(r"^x=([-0-9.eE]+);;y=([-0-9.eE]+)$")
_VERIFY_BIN_RE = re.compile(r"^bin=(\d+);;count=(\d+)$")


def _close(a, b, tol=1e-3):
    return abs(a - b) <= tol + 1e-6 * max(abs(a), abs(b))


def _verify_svg(env, svg_path, spec):
    """渲染后回读 SVG 自校验：几何头、字号下限、数字与 spec.data 一致。

    任何不符 → RENDER_DATA_INCONSISTENT / FONT_SIZE_TOO_SMALL 违例（必拦）。
    """
    info = vecdoc.parse_svg(svg_path)
    ra = info["root_attrs"]
    if not ra.get("width") or not ra.get("height") or not ra.get("viewBox"):
        add_violation(env, "RENDER_DATA_INCONSISTENT", target="svg.header",
                      expected="width/height/viewBox 齐备",
                      actual={"width": ra.get("width"), "height": ra.get("height"),
                              "viewBox": ra.get("viewBox")}, locator=svg_path)
    dpi = float(spec.get("dpi", 300))
    min_px = _pt_px(MIN_FONT_PT, dpi)
    sizes = [s for s in info["font_sizes"] if s]
    if sizes and min(sizes) < min_px - 1e-9:
        add_violation(env, "FONT_SIZE_TOO_SMALL", target="svg.font",
                      expected="≥ %.1fpt (%.2f px @%g dpi)" % (MIN_FONT_PT, min_px, dpi),
                      actual="%.2f px" % min(sizes), locator=svg_path)

    chart = spec.get("chart_type")
    data = spec.get("data") or []
    anchors = {}
    for value, occ in info["anchors"].items():
        anchors.setdefault(value, occ)

    def _loc(value):
        occ = anchors.get(value)
        return occ[0]["locator"] if occ else ""

    if chart == "bar":
        for e in data:
            ext = _err_extent(e, spec["labels"].get("error_bar_def")) \
                if spec["labels"].get("error_bar_def") else None
            lo_v = "%.6f" % (float(e["mean"]) - ext) if ext is not None else "none"
            hi_v = "%.6f" % (float(e["mean"]) + ext) if ext is not None else "none"
            key = "group=%s;;mean=%.6f;;lo=%s;;hi=%s" % (e["group"], float(e["mean"]), lo_v, hi_v)
            if key not in anchors:
                add_violation(env, "RENDER_DATA_INCONSISTENT",
                              target="bar:%s" % e["group"],
                              expected="mean/lo/hi 与 chart_spec.data 一致",
                              actual="SVG 无匹配锚点（疑似渲染值被篡改或与 data 不符）",
                              locator=_loc(key) or svg_path)
    elif chart == "box":
        for e in data:
            key = "group=%s;;median=%.6f;;q1=%.6f;;q3=%.6f" % (
                e["group"], float(e["median"]), float(e["q1"]), float(e["q3"]))
            if key not in anchors:
                add_violation(env, "RENDER_DATA_INCONSISTENT",
                              target="box:%s" % e["group"],
                              expected="median/q1/q3 与 chart_spec.data 一致",
                              actual="SVG 无匹配锚点", locator=_loc(key) or svg_path)
    elif chart in ("scatter", "line"):
        expected = sorted((float(e["x"]), float(e["y"])) for e in data)
        got = []
        for value in anchors:
            m = _VERIFY_PT_RE.match(value)
            if m:
                got.append((float(m.group(1)), float(m.group(2))))
        got.sort()
        if len(got) != len(expected) or not all(
                _close(a, c) and _close(b, d)
                for (a, b), (c, d) in zip(got, expected)):
            add_violation(env, "RENDER_DATA_INCONSISTENT", target="points",
                          expected="%d 个点坐标与 chart_spec.data 一致" % len(expected),
                          actual="%d 个锚点" % len(got), locator=svg_path)
    elif chart == "hist":
        expected = sorted((int(e["bin"]), int(e["count"])) for e in data)
        got = []
        for value in anchors:
            m = _VERIFY_BIN_RE.match(value)
            if m:
                got.append((int(m.group(1)), int(m.group(2))))
        if sorted(got) != expected:
            add_violation(env, "RENDER_DATA_INCONSISTENT", target="bins",
                          expected=expected, actual=sorted(got), locator=svg_path)


def _wrap_text(text, width_chars=96):
    words, lines, cur = str(text).split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width_chars and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return lines or [""]


def cmd_render(env, ns):
    """chart_spec.json（vizspec 产物）→ 发表级 SVG（ns.out），渲染后自校验。"""
    spec_path = getattr(ns, "spec", None) or (ns.paths[0] if ns.paths else None)
    if not spec_path:
        fail_command("INPUT_MISSING", "缺少 --spec（chart_spec.json 路径）")
    spec = read_json(spec_path)
    if not isinstance(spec, dict):
        fail_command("SPEC_INVALID", "chart_spec 顶层必须是对象")
    chart = spec.get("chart_type")
    if chart not in RENDERABLE:
        fail_command("CHART_TYPE_UNSUPPORTED",
                     "render 支持 %s；当前 chart_type=%r（stacked_bar 选型可用 vizspec 记录，"
                     "渲染请拆成分面柱图或联系维护者扩展）" % ("/".join(RENDERABLE), chart),
                     {"chart_type": chart})
    data = spec.get("data") or []
    if not data:
        fail_command("SPEC_EMPTY", "chart_spec.data 为空，无可渲染数据")
    labels = spec.get("labels") or {}
    err_def = labels.get("error_bar_def")
    if chart == "bar" and err_def not in ERR_TYPES:
        add_violation(env, "ERROR_BAR_UNDEFINED", target="labels.error_bar_def",
                      expected="|".join(ERR_TYPES),
                      actual=err_def,
                      note="柱图必须声明误差线口径才能标注误差线；请回 vizspec 声明 error")
    if chart == "bar" and err_def in ERR_TYPES:
        for e in data:
            if e.get("n", 0) < 2:
                mark_unchecked(env, "error_bar:%s" % e.get("group"),
                               "n<2：SD/SEM/CI95 不可估计，该组未画误差线（绝不静默置零）")

    # 显著性标记：spec 显式携带 p 值时才画（绝不自行计算或编造 p）
    sigs = spec.get("significance") or []
    for s in sigs:
        p = _to_float(s.get("p"))
        if p is None or not 0.0 <= p <= 1.0:
            fail_command("P_VALUE_INVALID", "显著性 p 必须在 [0,1]: %r" % s.get("p"),
                         {"significance": s})
        if chart not in ("bar", "box"):
            fail_command("SIGNIFICANCE_UNSUPPORTED",
                         "显著性括号仅支持 bar/box 图，当前 %r" % chart)

    try:
        width_mm = float(spec.get("width_mm", COL_WIDTH_MM))
        height_mm = float(spec.get("height_mm", 60))
        dpi = int(spec.get("dpi", 300))
    except (TypeError, ValueError):
        fail_command("SPEC_INVALID", "width_mm/height_mm/dpi 非数值: %r %r %r"
                     % (spec.get("width_mm"), spec.get("height_mm"), spec.get("dpi")))
    if not 40 <= width_mm <= 300 or not 40 <= height_mm <= 300:
        fail_command("EXPORT_SIZE_INVALID", "发表级导出要求宽高 40..300mm: %gx%gmm"
                     % (width_mm, height_mm))
    if dpi < 300:
        fail_command("DPI_TOO_LOW", "发表级导出要求 dpi>=300: %r" % dpi)
    W = int(round(width_mm / 25.4 * dpi))
    H = int(round(height_mm / 25.4 * dpi))
    if W * H > 40_000_000:
        fail_command("EXPORT_TOO_LARGE", "画布超过 4000 万像素，请缩小导出尺寸")

    font = {
        "title": _pt_px(float(spec.get("title_pt", 9) or 9), dpi),
        "label": _pt_px(7.5, dpi),
        "tick": math.ceil(_pt_px(MIN_FONT_PT, dpi)),
        "caption": _pt_px(MIN_FONT_PT, dpi),
    }
    if float(spec.get("min_font_pt", MIN_FONT_PT)) < MIN_FONT_PT:
        add_violation(env, "FONT_SIZE_TOO_SMALL", target="min_font_pt",
                      expected="≥ %.1fpt（85mm 单栏可读下限）" % MIN_FONT_PT,
                      actual=spec.get("min_font_pt"), locator=spec_path)

    elements, texts, _verify, y_info = _BUILDERS[chart](spec, W, H, dpi, font)

    # 轴标目（含单位）与标题
    x_title = _axis_title(labels.get("x_title") or "x", labels.get("unit") or "")
    unit = labels.get("unit") or ""
    if chart == "scatter" or chart == "line":
        x_title = _axis_title(labels.get("x_title") or "x", "")
    y_title = _axis_title(labels.get("y_title") or "y", unit if chart != "scatter" else unit)
    cap_chars = max(40, int(y_info["pw"] / (font["caption"] * 0.52)))
    cap_lines = _wrap_text(labels.get("caption") or "", cap_chars)
    texts.append({"content": x_title, "x": y_info["left"] + y_info["pw"] / 2,
                  "y": y_info["top"] + y_info["ph"] + font["tick"] * 3.3,
                  "font_size": font["label"],
                  "anchor": "middle", "fill": "#000000",
                  "data": {"role": "axis-title-x"}})
    texts.append({"content": y_title, "x": font["label"] * 1.2, "y": font["label"] * 1.4,
                  "font_size": font["label"], "fill": "#000000",
                  "data": {"role": "axis-title-y"}})
    title = labels.get("title") or "%s (%s)" % (chart, labels.get("y_title") or "y")
    texts.append({"content": str(title), "x": y_info["left"], "y": font["title"] * 1.6,
                  "font_size": font["title"], "fill": "#000000",
                  "data": {"role": "chart-title"}})

    # 显著性括号（bar/box）：括号 + p 值文本
    slots = y_info.get("slots") or {}
    for k, s in enumerate(sigs):
        gpair = [g for g in (s.get("groups") or []) if g in slots]
        if len(gpair) < 2:
            add_violation(env, "RENDER_DATA_INCONSISTENT", target="significance",
                          expected="significance.groups 均存在于图中",
                          actual=s.get("groups"), locator=spec_path)
            continue
        p = _to_float(s.get("p"))
        lab = str(s.get("label") or "*")
        x0, x1 = slots[gpair[0]], slots[gpair[-1]]
        ytop = y_info["yp"](y_info["max_err_top"]) - font["label"] * (2.2 + 1.6 * k)
        elements.append({"tag": "line", "x1": x0, "y1": ytop, "x2": x0,
                         "y2": ytop + font["label"] * .7, "stroke": "#000000",
                         "stroke_width": max(1.2, dpi / 200)})
        elements.append({"tag": "line", "x1": x1, "y1": ytop, "x2": x1,
                         "y2": ytop + font["label"] * .7, "stroke": "#000000",
                         "stroke_width": max(1.2, dpi / 200)})
        elements.append({"tag": "line", "x1": x0, "y1": ytop, "x2": x1, "y2": ytop,
                         "stroke": "#000000", "stroke_width": max(1.2, dpi / 200),
                         "data": {"role": "significance-bracket", "p": "%g" % p}})
        texts.append({"content": "%s (p = %g)" % (lab, p), "x": (x0 + x1) / 2,
                      "y": ytop - font["label"] * .3, "font_size": font["label"] * .9,
                      "anchor": "middle", "fill": "#000000",
                      "data": {"role": "significance-label"}})

    # 图注（caption 含误差线定义与 n），换行宽度按实际绘图区像素宽换算
    if labels.get("caption"):
        for i, line in enumerate(cap_lines):
            texts.append({"content": line, "x": y_info["left"],
                          "y": y_info["top"] + y_info["ph"] + font["tick"] * 3.3
                          + (i + 1) * font["caption"] * 1.15,
                          "font_size": font["caption"], "fill": "#333333",
                          "data": {"role": "caption"} if i == 0 else {}})

    # 铁律：任何文本字号不得低于单栏 7pt 等效（含图例/下标小字）
    for t in texts:
        if t.get("font_size") is not None and t["font_size"] < font["tick"]:
            t["font_size"] = font["tick"]

    svg = vecdoc.build_svg(W, H, elements, texts,
                           meta={"background": "#FFFFFF", "title": str(title),
                                 "chart": chart, "width_mm": "%g" % width_mm,
                                 "height_mm": "%g" % height_mm, "dpi": "%d" % dpi,
                                 "min_font_pt": "%.1f" % MIN_FONT_PT,
                                 "source_sha256": sha256_file(spec_path)})
    out = getattr(ns, "out", None) or os.path.join(
        os.path.dirname(os.path.abspath(spec_path)), chart + ".svg")
    try:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(svg)
    except OSError as exc:
        fail_command("FILE_UNWRITABLE", "SVG 写出失败 %s: %s" % (out, exc))

    # 渲染后回读校验（数字一致性必拦；篡改/不符即 RENDER_DATA_INCONSISTENT）
    _verify_svg(env, out, spec)
    bind_artifact(env, out)

    env["metrics"].update({
        "chart_type": chart, "width_px": W, "height_px": H, "dpi": dpi,
        "width_mm": width_mm, "min_font_pt": MIN_FONT_PT,
        "elements": len(elements), "texts": len(texts),
        "svg_bytes": os.path.getsize(out),
    })
    env["summary"] = "render → %s (%dx%d px @%d dpi, %gmm 单栏): %s" % (
        chart, W, H, dpi, width_mm, out)
    env["next_actions"].extend([
        "人工目检 SVG：柱高/箱线五数/散点坐标与 chart_spec.data 一致，"
        "误差线类型标注（sd/sem/ci95）正确",
        "若 RENDER_DATA_INCONSISTENT：禁止使用该 SVG，修复 spec 或重渲染后再用",
        "用 readability 机检色觉/灰度/字号，通过后随稿提交 SVG 与 chart_spec.json",
    ])
    return env


# ================================================================ cmd_readability

def _luminance(rgb_t):
    r, g, b = rgb_t
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _simulate_cvd(rgb_t, kind):
    m = _CVD_MATRICES[kind]
    r, g, b = [c / 255.0 for c in rgb_t]
    out = []
    for row in m:
        v = row[0] * r + row[1] * g + row[2] * b
        out.append(max(0.0, min(255.0, v * 255.0)))
    return tuple(out)


def _rgb_dist(a, b):
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def _hex(rgb_t):
    return "#%02X%02X%02X" % tuple(int(round(c)) for c in rgb_t)


def _rg_opponent(a, b):
    """红绿对手轴两侧（一红一绿）且饱和度足够 → 必查色对。"""
    da, db = a[0] - a[1], b[0] - b[1]
    return da * db < 0 and abs(da) >= 30 and abs(db) >= 30


def _check_colors(env, svg_path, colors_raw):
    """CVD + 灰度检查；返回 (pairs_report, violation_count)。

    红绿对必查（Machado protan/deutan 模拟，模拟距离 < 35% 正常距离即混淆）；
    任意对模拟距离 < 40 且亮度差 < 20 也报；灰度亮度差 < 20 单独报。
    违例给出具体混淆色对（hex + 距离数值），绝不黑箱。
    """
    colors = []
    for c in colors_raw or []:
        rgb_t = vecdoc.normalize_color(c)
        if rgb_t is not None and rgb_t not in [x[1] for x in colors]:
            colors.append((str(c), rgb_t))
    pairs, codes = [], []
    for i in range(len(colors)):
        for j in range(i + 1, len(colors)):
            name_a, ca = colors[i]
            name_b, cb = colors[j]
            normal = _rgb_dist(ca, cb)
            lum_delta = abs(_luminance(ca) - _luminance(cb))
            sims = {k: _rgb_dist(_simulate_cvd(ca, k), _simulate_cvd(cb, k))
                    for k in _CVD_MATRICES}
            rg = _rg_opponent(ca, cb)
            pair = {"pair": [_hex(ca), _hex(cb)],
                    "normal_distance": round(normal, 2),
                    "cvd_distance": {k: round(v, 2) for k, v in sims.items()},
                    "luminance_delta": round(lum_delta, 2),
                    "red_green_pair": rg}
            confused = None
            if rg and (min(sims.values()) < CVD_RG_RATIO * normal
                       or min(sims.values()) < CVD_ABS_TOL):
                confused = min(sims, key=sims.get)
            elif normal < RGB_NORMAL_TOL and min(sims.values()) < CVD_ABS_TOL:
                confused = "normal"
            if confused:
                pair["confused_under"] = confused
                pairs.append(pair)
                if "COLOR_NOT_CVD_SAFE" not in codes:
                    codes.append("COLOR_NOT_CVD_SAFE")
                add_violation(env, "COLOR_NOT_CVD_SAFE",
                              target="colors:%s~%s" % (_hex(ca), _hex(cb)),
                              expected="色盲模拟（protan/deutan）下可区分；"
                                       "红绿对模拟距离 ≥ %.0f%% 正常距离"
                                       % (CVD_RG_RATIO * 100),
                              actual="混淆于 %s：正常 %.1f → 模拟 %.1f"
                                     % (confused, normal, min(sims.values())),
                              locator=svg_path, confusing_pair=pair)
            if lum_delta < GRAY_LUM_DELTA:
                pairs.append(pair)
                if "GRAYSCALE_AMBIGUOUS" not in codes:
                    codes.append("GRAYSCALE_AMBIGUOUS")
                add_violation(env, "GRAYSCALE_AMBIGUOUS",
                              target="grayscale:%s~%s" % (_hex(ca), _hex(cb)),
                              expected="灰度亮度差 ≥ %.0f（Rec.709）" % GRAY_LUM_DELTA,
                              actual="亮度差 %.1f" % lum_delta, locator=svg_path,
                              confusing_pair=pair)
    return pairs, codes


_NUMERIC_TEXT_RE = re.compile(r"^[\s\-+0-9.eE°,./:;×x*]+$")


def _check_labels(env, svg_path, info, labels):
    """轴标目/单位/图例齐全性；返回缺失项列表。"""
    texts = [t["content"] for t in info["texts"] if t.get("content")]
    missing = []
    if labels:
        for key in ("x_title", "y_title", "unit"):
            want = str(labels.get(key) or "").strip()
            if want and not any(want in t or t in want for t in texts):
                missing.append(key)
        if missing:
            add_violation(env, "LABEL_MISSING", target="labels:%s" % ",".join(missing),
                          expected="轴标目/单位在 SVG 文本中出现",
                          actual="SVG 文本未包含 %s" % ",".join(missing),
                          locator=svg_path)
        return missing
    # 无 labels 声明时兜底：非纯数字文本至少 3 个（标题/x 标目/y 标目）
    non_numeric = [t for t in texts if not _NUMERIC_TEXT_RE.match(t)]
    if len(non_numeric) < 3:
        missing.append("axis_titles")
        add_violation(env, "LABEL_MISSING", target="axis_titles",
                      expected="≥3 个非刻度文本（标题+双轴标目+图例）",
                      actual="%d 个" % len(non_numeric), locator=svg_path)
    return missing


def cmd_readability(env, ns):
    """图表 manifest → 字号/色盲/灰度/误差线/类别数/标目机检 → 报告 JSON。"""
    man_path = getattr(ns, "manifest", None) or (ns.paths[0] if ns.paths else None)
    if not man_path:
        fail_command("INPUT_MISSING", "缺少 --manifest（图表 manifest JSON）")
    manifest = read_json(man_path)
    if not isinstance(manifest, dict) or not isinstance(manifest.get("charts"), list):
        fail_command("MANIFEST_INVALID", "manifest 顶层必须是含 charts 列表的对象")
    base = os.path.dirname(os.path.abspath(man_path))
    report_charts = []

    for idx, chart in enumerate(manifest["charts"]):
        svg_rel = chart.get("svg_path")
        if not svg_rel:
            fail_command("MANIFEST_INVALID", "charts[%d] 缺 svg_path" % idx)
        svg_path = svg_rel if os.path.isabs(str(svg_rel)) else os.path.join(base, str(svg_rel))
        ctype = str(chart.get("type") or "")
        width_mm = float(chart.get("width_mm") or COL_WIDTH_MM)
        entry = {"svg_path": svg_path, "type": ctype, "width_mm": width_mm,
                 "violations": []}

        info = vecdoc.parse_svg(svg_path)  # 缺文件/坏 SVG → FigkitError exit 2
        # ① 最小字号 vs 单栏宽度换算
        root_w = info["root_attrs"].get("width") or (
            info["root_attrs"].get("viewBox") or [0, 0, 0, 0])[2]
        sizes = [s for s in info["font_sizes"] if s]
        if sizes and root_w:
            pt_per_unit = (width_mm / 25.4 * 72.0) / root_w
            min_font_pt = min(sizes) * pt_per_unit
            entry["min_font_pt"] = round(min_font_pt, 2)
            if min_font_pt < MIN_FONT_PT - 1e-9:
                entry["violations"].append("FONT_TOO_SMALL")
                add_violation(env, "FONT_TOO_SMALL", target="font:%s" % svg_path,
                              expected="≥ %.1fpt @%.0fmm 单栏" % (MIN_FONT_PT, width_mm),
                              actual="%.2fpt" % min_font_pt, locator=svg_path)
        else:
            mark_unchecked(env, "font_size:%s" % svg_path,
                           "SVG 无可解析字号/宽度，字号检查跳过")

        # ② 色盲（红绿对必查，RGB 距离判混淆）+ 灰度亮度差
        pairs, color_codes = _check_colors(env, svg_path, chart.get("colors") or [])
        entry["color_pairs"] = pairs
        for cc in color_codes:
            if cc not in entry["violations"]:
                entry["violations"].append(cc)

        # ③ 误差线定义非空
        err_bar = chart.get("error_bar")
        if ctype in ("bar", "box") and not err_bar:
            entry["violations"].append("ERROR_BAR_UNDEFINED")
            add_violation(env, "ERROR_BAR_UNDEFINED", target="error_bar:%s" % svg_path,
                          expected="sd|sem|ci95（柱/箱图必须声明误差线口径）",
                          actual=err_bar, locator=svg_path)
        entry["error_bar"] = err_bar

        # ④ 类别数
        n_cat = int(chart.get("categories") or 0)
        entry["categories"] = n_cat
        if n_cat > MAX_CATEGORIES:
            entry["violations"].append("CATEGORY_OVERLOAD")
            add_violation(env, "CATEGORY_OVERLOAD", target="categories:%s" % svg_path,
                          expected="≤ %d 类/单图" % MAX_CATEGORIES, actual=n_cat,
                          locator=svg_path,
                          recommendation="分面或按明确规则归并后再绘")

        # ⑤ 轴标目/单位/图例齐全
        entry["labels_missing"] = _check_labels(
            env, svg_path, info, chart.get("labels"))
        report_charts.append(entry)

    passed = sum(1 for c in report_charts if not c["violations"])
    report = {
        "report_version": MODULE_VERSION,
        "col_width_mm": COL_WIDTH_MM,
        "min_font_pt": MIN_FONT_PT,
        "max_categories": MAX_CATEGORIES,
        "charts": report_charts,
        "charts_passed": passed,
        "charts_total": len(report_charts),
        "status": "pass" if passed == len(report_charts) else "violation",
    }
    out = getattr(ns, "out", None) or os.path.join(base, "readability_report.json")
    try:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2, allow_nan=False)
    except OSError as exc:
        fail_command("FILE_UNWRITABLE", "readability 报告写出失败 %s: %s" % (out, exc))
    bind_artifact(env, out)

    env["metrics"].update({"charts": len(report_charts), "passed": passed})
    env["summary"] = "readability: %d/%d 图通过 → %s" % (passed, len(report_charts), out)
    env["next_actions"].extend([
        "COLOR_NOT_CVD_SAFE：更换为 Okabe-Ito 调色板（如 #0072B2/#D55E00/#009E73），"
        "或叠加形状/线型双编码后重渲染",
        "GRAYSCALE_AMBIGUOUS：拉大亮度差（如深蓝 vs 橙黄），灰度打印仍可辨",
        "FONT_TOO_SMALL：字号提升至单栏 %.0fmm 下 ≥%.0fpt 后重渲染" % (COL_WIDTH_MM, MIN_FONT_PT),
        "CATEGORY_OVERLOAD/ERROR_BAR_UNDEFINED：分面/归并、声明误差线口径后重跑 "
        "vizspec → render → readability",
        "人工最终目检通过后，SVG 方可随稿提交",
    ])
    return env
