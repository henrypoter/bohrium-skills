#!/usr/bin/env python3
"""stats_core.py — 生物实验样本计数与误差线的核心计算（纯标准库）。

规则逐字对应题面：
- 同一样本的技术重复先按规定聚合（默认均值），再计算样本数和统计结果；
- 配对设计中，缺少任一条件数据的个体整体剔除；
- 线性口径采用算术均值；对数口径先对原始测量取 log10，在该尺度上完成
  技术重复聚合与统计计算，再换回原单位显示（中心值=几何均值）。
误差线类型由 design.json 点名：SD / SEM / CI95（t 分布，双侧 95%）。

被 make_plot.py 与 check_output.py 共同 import，保证"生成"与"复核"
使用同一套可复算公式，不允许两处各写一份。
"""
import csv
import hashlib
import json
import math

SKILL_VERSION = "1.0.0"
DESIGN_VERSION = "design-v1"
SCALE_TYPES = ("linear", "log10")
ERROR_TYPES = ("SD", "SEM", "CI95")
AGGREGATIONS = ("mean",)

# 双侧 95% t 临界值，df=1..30；df>30 线性插值到 1.96（df=∞）。
T975 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
        2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
        2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042]


class CoreError(Exception):
    """带机器可读 error_code 的阻断错误。"""

    def __init__(self, code, message, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.extra = extra

    def as_dict(self):
        d = {"ok": False, "error_code": self.code, "error": self.message}
        d.update(self.extra)
        return d


def t_critical_975(df):
    if df < 1:
        raise CoreError("DESIGN_INVALID", "CI95 needs at least n=2 per group", df=df)
    if df <= 30:
        return T975[df - 1]
    if df >= 1000:
        return 1.96
    # 30 < df < 1000：在 2.042(df=30) 与 1.96(df=inf) 间按 1/df 线性插值
    x0, y0 = 1 / 30.0, T975[29]
    x1, y1 = 0.0, 1.96
    x = 1 / float(df)
    return y1 + (y0 - y1) * (x - x1) / (x0 - x1)


def fmt(x):
    """全链路唯一数字格式化：caption / SVG data 属性 / stats.json 一致。"""
    if x is None:
        return "null"
    return "%.6g" % x


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- design I/O

def load_design(path):
    try:
        with open(path, encoding="utf-8") as fh:
            design = json.load(fh)
    except (OSError, ValueError) as exc:
        raise CoreError("INPUT_INVALID", "design.json 不可解析: %s" % exc)
    if not isinstance(design, dict):
        raise CoreError("DESIGN_INVALID", "design.json 顶层必须是对象")
    cols = design.get("columns")
    if not isinstance(cols, dict):
        raise CoreError("DESIGN_INVALID", "design.columns 缺失")
    for key in ("group", "individual", "value"):
        if not cols.get(key):
            raise CoreError("DESIGN_INVALID", "design.columns.%s 缺失" % key, field=key)
    groups = design.get("groups")
    if not isinstance(groups, list) or len(groups) < 1 or not all(isinstance(g, str) and g for g in groups):
        raise CoreError("DESIGN_INVALID", "design.groups 必须是非空字符串数组")
    scale = design.get("scale", "linear")
    if scale not in SCALE_TYPES:
        raise CoreError("DESIGN_INVALID", "未知处理口径 scale=%r（仅 linear|log10）" % (scale,), field="scale")
    error_bar = design.get("error_bar", "SD")
    if error_bar not in ERROR_TYPES:
        raise CoreError("DESIGN_INVALID", "未知误差线类型 error_bar=%r（仅 SD|SEM|CI95）" % (error_bar,), field="error_bar")
    agg = design.get("replicate_aggregation", "mean")
    if agg not in AGGREGATIONS:
        raise CoreError("DESIGN_INVALID", "未知技术重复聚合方式 %r（仅 mean）" % (agg,), field="replicate_aggregation")
    paired = design.get("paired", False)
    if not isinstance(paired, bool):
        raise CoreError("DESIGN_INVALID", "design.paired 必须是布尔值")
    if paired and len(groups) < 2:
        raise CoreError("DESIGN_INVALID", "配对设计需要至少 2 个条件组别")
    return {
        "columns": cols,
        "groups": groups,
        "paired": paired,
        "scale": scale,
        "error_bar": error_bar,
        "replicate_aggregation": agg,
        "title": design.get("title") or "Biological replicate summary",
        "value_label": design.get("value_label") or cols["value"],
        "design_version": design.get("design_version") or DESIGN_VERSION,
    }


def load_raw(path, design):
    """读取 raw.csv；字段数不齐/NUL 字节按文件损坏处理；坏数值不静默置零。"""
    cols = design["columns"]
    try:
        with open(path, "rb") as fh:
            blob = fh.read()
    except OSError as exc:
        raise CoreError("INPUT_INVALID", "raw.csv 不可读: %s" % exc)
    if b"\x00" in blob:
        raise CoreError("FILE_CORRUPT", "raw.csv 含 NUL 字节，疑似损坏或二进制文件")
    try:
        text = blob.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CoreError("ENCODING_UNKNOWN", "raw.csv 非 UTF-8 编码: %s" % exc)
    rows = list(csv.reader(text.splitlines()))
    if not rows:
        raise CoreError("INPUT_INVALID", "raw.csv 为空")
    header = rows[0]
    for key in ("group", "individual", "value"):
        if cols[key] not in header:
            raise CoreError("COLUMN_MISSING", "raw.csv 缺少 design 点名列 %r" % cols[key], field=cols[key])
    rep_col = cols.get("replicate")
    if rep_col and rep_col not in header:
        raise CoreError("COLUMN_MISSING", "raw.csv 缺少技术重复列 %r" % rep_col, field=rep_col)
    idx = {name: header.index(name) for name in header}
    out, invalid_cells = [], []
    for lineno, row in enumerate(rows[1:], start=2):  # CSV 行号（含表头）
        if not row or all(not c.strip() for c in row):
            continue
        if len(row) != len(header):
            raise CoreError("FILE_CORRUPT", "raw.csv 第 %d 行字段数 %d 与表头 %d 不齐" % (lineno, len(row), len(header)), line=lineno)
        raw_value = row[idx[cols["value"]]].strip()
        try:
            value = float(raw_value)
            if math.isnan(value) or math.isinf(value):
                raise ValueError("non-finite")
        except ValueError:
            invalid_cells.append({"line": lineno, "individual": row[idx[cols["individual"]]].strip(),
                                  "raw_value": raw_value, "reason": "not_a_number"})
            continue
        out.append({
            "line": lineno,
            "group": row[idx[cols["group"]]].strip(),
            "individual": row[idx[cols["individual"]]].strip(),
            "replicate": (row[idx[rep_col]].strip() if rep_col else "1"),
            "value": value,
        })
    if not out:
        raise CoreError("INPUT_INVALID", "raw.csv 无任何数据行")
    return out, invalid_cells


# ---------------------------------------------------------------- statistics

def to_analysis(value, scale, ctx):
    if scale == "log10":
        if value <= 0:
            raise CoreError("LOG_NONPOSITIVE", "log10 口径下非正值", **ctx)
        return math.log10(value)
    return value


def to_display(value, scale):
    return (10.0 ** value) if scale == "log10" else value


def mean(xs):
    return sum(xs) / len(xs)


def sample_sd(xs):
    if len(xs) < 2:
        return None
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def compute_stats(raw_rows, invalid_cells, design):
    """返回 stats dict：技术重复→个体聚合、配对整体剔除、组统计（分析尺度+显示尺度）。"""
    groups = design["groups"]
    scale = design["scale"]
    excluded_nonpositive = []
    unknown_groups = sorted({r["group"] for r in raw_rows} - set(groups))
    if unknown_groups:
        raise CoreError("DESIGN_INVALID", "raw.csv 出现 design.groups 未声明的组别 %r" % unknown_groups,
                        groups=unknown_groups)

    # 1) 分析尺度变换（log10 先取对数，非正值记录剔除，绝不静默置零/丢弃）
    cells = []
    for r in raw_rows:
        try:
            a = to_analysis(r["value"], scale, {})
        except CoreError:
            excluded_nonpositive.append({"line": r["line"], "individual": r["individual"],
                                         "group": r["group"], "value": r["value"]})
            continue
        cells.append(dict(r, analysis=a))

    # 2) 技术重复聚合到独立个体层级（分析尺度上的均值）
    by_gi = {}
    for c in cells:
        by_gi.setdefault((c["group"], c["individual"]), []).append(c["analysis"])
    indiv = {}  # individual -> {group: (analysis_value, n_replicates)}
    for (g, ind), vals in by_gi.items():
        indiv.setdefault(ind, {})[g] = (mean(vals), len(vals))

    # 3) 配对：缺少任一条件数据的个体整体剔除
    excluded_incomplete = []
    kept = {}
    if design["paired"]:
        for ind, per in indiv.items():
            if all(g in per for g in groups):
                kept[ind] = per
            else:
                excluded_incomplete.append({"individual": ind,
                                            "missing": [g for g in groups if g not in per]})
    else:
        kept = indiv

    # 4) 组统计：中心值与误差线在分析尺度计算，再换回原单位显示
    group_stats = []
    any_n1 = False
    for g in groups:
        members = [(ind, per[g]) for ind, per in kept.items() if g in per]
        if not members:
            raise CoreError("EMPTY_GROUP", "组别 %r 聚合/剔除后无任何有效个体" % g, group=g)
        vals = [v for (ind, (v, k)) in members]
        n = len(vals)
        m = mean(vals)
        sd = sample_sd(vals)
        if sd is None:
            any_n1 = True
            err = None
        elif design["error_bar"] == "SD":
            err = sd
        elif design["error_bar"] == "SEM":
            err = sd / math.sqrt(n)
        else:  # CI95
            err = t_critical_975(n - 1) * sd / math.sqrt(n)
        center_disp = to_display(m, scale)
        lower_disp = to_display(m - err, scale) if err is not None else None
        upper_disp = to_display(m + err, scale) if err is not None else None
        group_stats.append({
            "name": g, "n": n,
            "center": center_disp, "error": (to_display(m + err, scale) - center_disp if err is not None else None),
            "error_analysis": err,
            "lower": lower_disp, "upper": upper_disp,
            "individuals": [{"id": ind,
                             "value": to_display(v, scale),
                             "replicates": k} for ind, (v, k) in sorted(members)],
        })

    stats = {
        "stats_version": "stats-v1",
        "scale": scale, "error_bar": design["error_bar"], "paired": design["paired"],
        "replicate_aggregation": design["replicate_aggregation"],
        "center_definition": ("geometric mean (log10 analysis scale, back-transformed)"
                              if scale == "log10" else "arithmetic mean"),
        "groups": group_stats,
        "n_total": sum(g["n"] for g in group_stats),
        "excluded": {
            "invalid_cells": invalid_cells,
            "nonpositive_log": excluded_nonpositive,
            "pair_incomplete": excluded_incomplete,
        },
    }
    if any_n1:
        stats["uncertainty"] = ["at least one group has n=1: error bar not estimable, drawn as none"]
    return stats


# ---------------------------------------------------------------- caption

ERROR_PHRASE = {"SD": "±1 SD", "SEM": "±1 SEM", "CI95": "95% confidence intervals"}


def caption_lines(stats, design):
    """生成英文图注的必备句（逐字模板）。check_output 复核 caption.txt 时
    用同一函数重建必备句并逐字比对，保证图注-图-数据三方一致。"""
    groups = stats["groups"]
    scale = stats["scale"]
    lines = []
    lines.append("%s. %s by %s." % (design["title"], design["value_label"], design["columns"]["group"]))
    n_part = ", ".join("n = %d (%s)" % (g["n"], g["name"]) for g in groups)
    lines.append("Points show individual biological samples "
                 "(technical replicates averaged per individual); %s." % n_part)
    if scale == "log10":
        lines.append("Center lines show the geometric mean (log10 analysis scale, "
                     "back-transformed to original units) and error bars show %s "
                     "computed on the log10 scale." % ERROR_PHRASE[stats["error_bar"]])
    else:
        lines.append("Center lines show the arithmetic mean and error bars show %s "
                     "(linear scale)." % ERROR_PHRASE[stats["error_bar"]])
    if stats["paired"]:
        k = len(stats["excluded"]["pair_incomplete"])
        lines.append("Paired design: gray lines connect measurements from the same "
                     "individual across conditions; individuals missing any condition "
                     "were excluded entirely (%d excluded)." % k)
    ex = stats["excluded"]
    lines.append("Excluded: %d invalid cells, %d non-positive values under log10 scale, "
                 "%d individuals with incomplete pairing."
                 % (len(ex["invalid_cells"]), len(ex["nonpositive_log"]), len(ex["pair_incomplete"])))
    if stats.get("uncertainty"):
        lines.append("Note: " + "; ".join(stats["uncertainty"]) + ".")
    return lines
