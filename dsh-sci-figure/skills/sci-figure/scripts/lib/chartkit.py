#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""chartkit.py — C4 数据↔图稿一致命令层（纯 Python 3 标准库）。

实现 figkit 的 4 个命令（签名固定 (env, ns)，就地填充 env，绝不 finalize）：

  cmd_stats      stats           原始 CSV + 设计 JSON → 重算描述统计到 ns.out。
                                 技术重复先聚合到独立个体（aggregate_replicates），
                                 口径由 scale 决定（linear=算术 / log10=几何），
                                 非正值单元格、缺条件个体剔除、n<原始行数 全部
                                 warnings 留痕；claims 篡改（n 虚报 / 几何冒充
                                 算术）→ violation。
  cmd_calibrate  calibrate       标定 JSON + 可选像素点 JSON → 像素↔数据换算、
                                 单位归一、比例尺像素、显示范围跨通道一致性。
                                 输出换算结果 + 公式系数；--inverse（meta.inverse）
                                 走 to_pixel 反向换算。
  cmd_data       check data      CSV 独立重算指标（cycle_metrics/summarize/
                                 display_range）↔ SVG data-* 锚点 ↔ ns.result
                                 metrics 逐字段比对；caption 的 n 与口径词逐字
                                 核对；单位换算对账；missing_policy 核对。
                                 任何不一致 → add_violation。
  cmd_fidelity   check fidelity  位图 + 轴标定 + 恢复数据点：把数据点回填到
                                 像素并统计墨迹命中率；命中率 < threshold
                                 （默认 0.85）→ FIDELITY_LOW；图片不可解码 →
                                 mark_unchecked + 人工接管指令，绝不崩。

铁律（与 envelope.py / stat.py 对齐）：
  1. 纯标准库 + 内核 import，禁第三方/网络。
  2. 绝不裸异常逃逸：可预见失败 → violation / unchecked / FigkitError；
     大 CSV / 大文本有显式上限。
  3. measured 必须真实重算（内核函数实算），绝不编造数字。
"""
import csv
import json
import math
import os
import re

try:  # 包内引用（figkit 引擎）
    from .envelope import (FigkitError, add_violation, bind_artifact,
                           fail_command, mark_unchecked, read_json)
    from . import stat as _stat
    from . import vecdoc as _vecdoc
    from . import img as _img
except ImportError:  # 允许脱离包上下文直接调试
    from envelope import (FigkitError, add_violation, bind_artifact,
                          fail_command, mark_unchecked, read_json)
    import stat as _stat
    import vecdoc as _vecdoc
    import img as _img

__all__ = ["cmd_stats", "cmd_calibrate", "cmd_data", "cmd_fidelity"]

# ---------------------------------------------------------------- 防护上限
MAX_CSV_BYTES = 1 << 28          # CSV 文件 256 MiB 上限
MAX_CSV_ROWS = 500000            # CSV 行数上限
MAX_TEXT_BYTES = 1 << 24         # caption 等文本 16 MiB 上限
MAX_FIDELITY_POINTS = 50000      # fidelity 回填数据点上限
MAX_SEARCH_RADIUS = 25           # fidelity 墨迹搜索半径上限（px）
DEFAULT_FIDELITY_THRESHOLD = 0.85
DEFAULT_TOL = 1e-6               # 数值比对默认相对容差
INK_DELTA = 32                   # 墨迹判定：与背景的最大通道差阈值


# ================================================================ 通用助手

def _read_csv_rows(path, what="CSV"):
    """读 CSV 为 dict 行；超大/不可读/无表头一律 FigkitError，绝不裸异常。"""
    if not path:
        fail_command("INPUT_NOT_FOUND", "%s 路径未提供" % what)
    if not os.path.isfile(path):
        fail_command("INPUT_NOT_FOUND", "%s 不存在: %s" % (what, path),
                     {"path": path})
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "无法 stat %s: %s" % (path, exc))
    if size > MAX_CSV_BYTES:
        fail_command("INPUT_TOO_LARGE",
                     "%s 超过 %d 字节上限（%d 字节）"
                     % (path, MAX_CSV_BYTES, size),
                     {"path": path, "bytes": size})
    rows = []
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                fail_command("CSV_INVALID", "%s 无表头或为空" % path,
                             {"path": path})
            for row in reader:
                rows.append(dict(row))
                if len(rows) > MAX_CSV_ROWS:
                    fail_command("INPUT_TOO_LARGE",
                                 "%s 行数超过上限 %d" % (path, MAX_CSV_ROWS),
                                 {"path": path})
    except UnicodeDecodeError:
        fail_command("ENCODING_UNKNOWN", "%s 不是有效 UTF-8" % path,
                     {"path": path})
    except csv.Error as exc:
        fail_command("CSV_INVALID", "%s 解析失败: %s" % (path, exc),
                     {"path": path})
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "无法读取 %s: %s" % (path, exc))
    if not rows:
        fail_command("EMPTY_VALUES", "%s 没有数据行" % path, {"path": path})
    return rows


def _read_text(path, what="caption"):
    if not os.path.isfile(path):
        fail_command("INPUT_NOT_FOUND", "%s 不存在: %s" % (what, path),
                     {"path": path})
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "无法 stat %s: %s" % (path, exc))
    if size > MAX_TEXT_BYTES:
        fail_command("INPUT_TOO_LARGE",
                     "%s 超过 %d 字节上限" % (path, MAX_TEXT_BYTES))
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_TEXT_BYTES + 1)
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "无法读取 %s: %s" % (path, exc))
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        fail_command("ENCODING_UNKNOWN", "%s 不是有效 UTF-8" % path)


def _flatten(obj, prefix="", out=None):
    """嵌套 dict/list → {点分路径: 标量}，用于逐字段对账。"""
    if out is None:
        out = {}
    if isinstance(obj, dict):
        if not obj and prefix:
            out[prefix.rstrip(".")] = {}
        for k, v in obj.items():
            _flatten(v, "%s%s." % (prefix, k), out)
    elif isinstance(obj, (list, tuple)):
        if not obj and prefix:
            out[prefix.rstrip(".")] = []
        for i, v in enumerate(obj):
            _flatten(v, "%s%d." % (prefix, i), out)
    else:
        out[prefix.rstrip(".")] = obj
    return out


def _num_or_none(v):
    try:
        if isinstance(v, bool):
            return None
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _close(a, b, tol=DEFAULT_TOL):
    """相对容差比对（NaN/None 安全）。"""
    xa, xb = _num_or_none(a), _num_or_none(b)
    if xa is None or xb is None:
        return a == b
    return abs(xa - xb) <= tol * max(1.0, abs(xa), abs(xb))


def _get(ns, name, default=None):
    return getattr(ns, name, None) or default


def _load_json_arg(env, path, what, required=True):
    """读 JSON 参数文件；bind_artifact 留痕（存在时）。"""
    if not path:
        if required:
            fail_command("INPUT_NOT_FOUND", "%s 路径未提供" % what)
        return None
    data = read_json(path, required=required)
    if data is not None:
        bind_artifact(env, path, must_exist=False)
    return data


def _norm_scale(scale):
    s = str(scale or "linear").strip().lower().replace("-", "").replace("_", "")
    return "log10" if s in ("log", "log10", "lg") else "linear"


def _scale_agg(scale):
    """口径铁律：linear=算术均值，log10=几何均值。绝不混用。"""
    return "geomean" if _norm_scale(scale) == "log10" else "mean"


def _next_actions_stats(env):
    env["next_actions"].append(
        "人工接管：1) 用电子表格打开 CSV，按 replicate 列去重数清每组的独立个体数 n；"
        "2) 技术重复先按个体取均值（log10 口径先取 log10 再平均）；"
        "3) 用核外工具（如 R/scipy）重算 mean/geomean、SD/SEM/CI95 并与图面核对；"
        "4) 非正值单元格不得静默置零，须在图注说明剔除规则；"
        "5) 把人工复核结论与限制记入 result.json.limits。")


# ================================================================ stats ====

def cmd_stats(env, ns):
    """stats：原始数据 + 设计 JSON → 独立重算描述统计并输出到 ns.out。

    ns.csv    原始数据 CSV（长表：group/replicate/value 列，列名由 design 指定）
    ns.design 设计 JSON：
        columns:  {"group":..,"replicate":..,"value":..}
        paired:   {"subject":..,"conditions":[..] 或 {"column":..,"levels":[..]},
                   "value":..(长表时必填)}     —— 配对设计，缺条件个体整体剔除
        scale:    "linear" | "log10"           —— 口径：linear=算术 / log10=几何
        error_bar:"sd"|"sem"|"ci95"|"none"
        agg:      可选；若与 scale 推导口径冲突 → AGG_SCALE_CONFLICT
        claims:   {"groups": {"<组名>": {"n":..,"mean":..,...}}} 可选对照声明
    ns.out    stats 结果 JSON 输出路径
    ns.tol    数值比对容差（默认 1e-6 相对）
    """
    tol = _get(ns, "tol", None) or DEFAULT_TOL
    csv_path = _get(ns, "csv")
    rows = _read_csv_rows(csv_path, "原始数据 CSV")
    bind_artifact(env, csv_path, must_exist=False)
    design = _load_json_arg(env, _get(ns, "design"), "设计 JSON") or {}
    if not isinstance(design, dict):
        fail_command("CONFIG_INVALID", "设计 JSON 必须是对象: %r"
                     % type(design).__name__)

    columns = design.get("columns") or {}
    if not isinstance(columns, dict):
        fail_command("CONFIG_INVALID", "design.columns 必须是对象")
    group_key = str(columns.get("group", "group"))
    rep_key = str(columns.get("replicate", columns.get("subject", "replicate")))
    value_key = str(columns.get("value", "value"))
    scale = _norm_scale(design.get("scale", "linear"))
    spread = str(design.get("error_bar", "sem")).strip().lower()
    paired = design.get("paired")

    # 口径守卫：显式 agg 与 scale 推导口径冲突 → 违例（口径偷换拦截点之一）
    agg = _scale_agg(scale)
    explicit_agg = design.get("agg")
    if explicit_agg is not None and str(explicit_agg).strip().lower() != agg:
        add_violation(env, "AGG_SCALE_CONFLICT", target="design.agg",
                      expected="%s（由 scale=%s 推导）" % (agg, scale),
                      actual=explicit_agg,
                      locator="design.agg")

    warnings = []
    groups_out = []
    n_check = {"raw_rows": len(rows)}

    if paired:
        # ---- 配对设计：缺任一条件的个体整体剔除并留痕
        if not isinstance(paired, dict):
            fail_command("CONFIG_INVALID", "design.paired 必须是对象")
        subject_key = str(paired.get("subject", rep_key))
        conds = paired.get("conditions")
        p_value_key = paired.get("value")
        pa = _stat.paired_analysis(rows, subject_key, conds, p_value_key)
        warnings.extend(pa.get("warnings", []))
        dropped_subjects = [d for d in pa.get("dropped", [])
                            if d.get("reason") == "missing_conditions"]
        if dropped_subjects:
            warnings.append("缺条件个体整体剔除 %d 个：%s"
                            % (len(dropped_subjects),
                               [d.get("subject") for d in dropped_subjects]))
        n_check["paired_subjects_in"] = len({str(r.get(subject_key))
                                             for r in rows
                                             if isinstance(r, dict)})
        n_check["paired_subjects_kept"] = pa["n"]
        for cond in pa["conditions"]:
            vals = pa["values"][cond]
            s = _stat.summarize(vals, agg=agg, spread=spread)
            warnings.extend(s.get("warnings", []))
            groups_out.append({
                "name": cond, "n": s["n"],
                "center": s["geomean"] if agg == "geomean" else (
                    s["median"] if agg == "median" else s["mean"]),
                "mean": s["mean"], "geomean": s["geomean"], "median": s["median"],
                "sd": s["sd"], "sem": s["sem"],
                "ci95_low": s["ci95_low"], "ci95_high": s["ci95_high"],
                "ci95_error_bar": s["ci95_error_bar"],
                "spread_interval": s["spread_interval"],
                "values": s["used"], "dropped_cells": s["dropped"],
            })
        if pa.get("differences_summary") is not None:
            ds = pa["differences_summary"]
            env["metrics"]["paired_differences"] = {
                "definition": pa.get("differences_definition"),
                "n": ds["n"], "mean": ds["mean"],
                "ci95_low": ds["ci95_low"], "ci95_high": ds["ci95_high"],
            }
    else:
        # ---- 成组设计：技术重复先聚合到独立个体，再按口径 summarize
        agg_res = _stat.aggregate_replicates(rows, group_key, rep_key,
                                             value_key, analysis_scale=scale)
        warnings.extend(agg_res.get("warnings", []))
        nonpos = [d for d in agg_res.get("dropped", [])
                  if d.get("reason") == "nonpositive_log"]
        if nonpos:
            warnings.append("log10 口径剔除非正值单元格 %d 个（绝不静默置零）：%s"
                            % (len(nonpos),
                               ["%s/%s=%r" % (d.get("group"), d.get("replicate"),
                                              d.get("value")) for d in nonpos]))
        # ⑤ 校验 n == 独立个体数（直接从原始行去重重数，独立于聚合结果）
        distinct = {}
        raw_per_group = {}
        for r in rows:
            if not isinstance(r, dict):
                continue
            g = str(r.get(group_key, "")).strip()
            rep = str(r.get(rep_key, "")).strip()
            if not g or not rep:
                continue
            distinct.setdefault(g, set()).add(rep)
            raw_per_group[g] = raw_per_group.get(g, 0) + 1
        for g in agg_res["groups"]:
            name = g["name"]
            expected_n = len(distinct.get(name, set()))
            if g["n"] != expected_n:
                add_violation(env, "N_MISMATCH", target="group:%s" % name,
                              expected="独立个体数 %d" % expected_n,
                              actual=g["n"], locator="aggregate_replicates")
            if g["n"] < raw_per_group.get(name, 0):
                warnings.append(
                    "组 %r：原始 %d 行 → n=%d 独立个体（技术重复已聚合，"
                    "n 绝不是原始行数）" % (name, raw_per_group[name], g["n"]))
            s = _stat.summarize(g["values"], agg=agg, spread=spread)
            warnings.extend(s.get("warnings", []))
            groups_out.append({
                "name": name, "n": s["n"],
                "center": s["geomean"] if agg == "geomean" else s["mean"],
                "mean": s["mean"], "geomean": s["geomean"], "median": s["median"],
                "sd": s["sd"], "sem": s["sem"],
                "ci95_low": s["ci95_low"], "ci95_high": s["ci95_high"],
                "ci95_error_bar": s["ci95_error_bar"],
                "spread_interval": s["spread_interval"],
                "values": s["used"], "dropped_cells": s["dropped"],
                "aggregated_from": g["aggregated_from"],
            })
        n_check["independent_individuals"] = {g: len(v)
                                              for g, v in distinct.items()}

    # ---- claims 对账：n 虚报 / 几何冒充算术 在这里命中
    claims = design.get("claims") or {}
    n_claim_groups = 0
    for g in groups_out:
        c = (claims.get("groups") or {}).get(g["name"])
        if not isinstance(c, dict):
            continue
        n_claim_groups += 1
        for field in ("n", "mean", "geomean", "median", "sd", "sem",
                      "ci95_low", "ci95_high"):
            if field not in c:
                continue
            claimed, actual = c[field], g.get(field)
            if _close(claimed, actual, tol):
                continue
            code = "N_MISMATCH" if field == "n" else "METRIC_MISMATCH"
            extra = {}
            # 口径偷换诊断：claimed mean 命中 geomean（或反之）→ 几何冒充算术
            if field == "mean" and _close(claimed, g.get("geomean"), tol):
                code = "SCALE_SUBSTITUTION"
                extra["note"] = ("声明的 mean 等于几何均值而非算术均值："
                                 "几何冒充算术（口径偷换）")
            elif field == "geomean" and _close(claimed, g.get("mean"), tol):
                code = "SCALE_SUBSTITUTION"
                extra["note"] = ("声明的 geomean 等于算术均值："
                                 "算术冒充几何（口径偷换）")
            add_violation(env, code, target="claims.groups.%s.%s"
                          % (g["name"], field),
                          expected=actual, actual=claimed,
                          locator="design.claims", **extra)
    if claims and not n_claim_groups:
        warnings.append("design.claims 未匹配到任何组名，claims 对账跳过")

    # ---- 汇总输出
    stats_doc = {
        "tool": "figkit", "command": "stats",
        "design_echo": {"scale": scale, "agg": agg, "error_bar": spread,
                        "columns": {"group": group_key, "replicate": rep_key,
                                    "value": value_key},
                        "paired": bool(paired),
                        "center_definition":
                            "geometric mean (log10 analysis scale)"
                            if agg == "geomean" else "arithmetic mean"},
        "groups": groups_out,
        "n_check": n_check,
        "warnings": warnings,
    }
    env["metrics"]["stats"] = stats_doc
    env["metrics"]["warnings"] = warnings
    if warnings:
        env["metrics"]["warning_count"] = len(warnings)

    out_path = _get(ns, "out")
    if out_path:
        try:
            with open(out_path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(stats_doc, ensure_ascii=False, indent=2))
            env["metrics"]["stats_out"] = os.path.abspath(out_path)
        except OSError as exc:
            mark_unchecked(env, "stats_out",
                           "无法写出 %s: %s（结果仍在本信封 metrics.stats 内）"
                           % (out_path, exc))
            env["next_actions"].append(
                "人工接管：检查 --out 路径目录权限/磁盘后重跑；"
                "或直接从本信封 metrics.stats 抄取结果。")

    nv = len(env["violations"])
    env["summary"] = ("stats 完成：%d 组，scale=%s agg=%s spread=%s，%d 条警告"
                      "%s" % (len(groups_out), scale, agg, spread,
                              len(warnings),
                              "，%d 处违例" % nv if nv else ""))
    if nv:
        _next_actions_stats(env)
    return env


# ============================================================ calibrate ====

def _axis_from_spec(spec, what):
    if not isinstance(spec, dict):
        fail_command("CONFIG_INVALID", "%s 轴标定必须是对象" % what)
    try:
        return _stat.axis_calibrate(spec.get("pix_min"), spec.get("pix_max"),
                                    spec.get("val_min"), spec.get("val_max"),
                                    kind=spec.get("kind", "linear"))
    except FigkitError as exc:
        raise FigkitError(exc.code, "%s 轴标定失败：%s" % (what, exc.message),
                          exc.detail)


def cmd_calibrate(env, ns):
    """calibrate：标定 JSON + 可选像素点 JSON → 换算结果 + 公式系数。

    ns.meta  标定 JSON：
        axes:         {"x": {pix_min,pix_max,val_min,val_max,kind}, "y": {...}}
        points:       {"x": [...], "y": [...]}     待换算点（与 ns.paths[0] 二选一）
        inverse:      true → 数据→像素（to_pixel）；缺省 像素→数据（to_data）
        pixel_size:   {"value":..,"unit":"nm|um|µm|mm|..."}   → µm 归一
        scalebar:     {"length":..,"unit":..,"scale":1.0}      → 比例尺像素长
        conversions:  [{"value":..,"from":..,"to":..,"kind":..}] 单位归一
        display_range:{"values": [..] 或 {通道:[..]}, "mode": "per_channel|global",
                       "lo_pct":0.5,"hi_pct":99.5}             跨通道一致性
        claimed:      可选声明值对账（scalebar_px / points 等），不符 → violation
    ns.paths[0] 可选像素点 JSON（{"x":[...],"y":[...]} 或 [[x,y],...]）
    ns.tol   数值比对容差
    """
    tol = _get(ns, "tol", None) or DEFAULT_TOL
    meta = _load_json_arg(env, _get(ns, "meta"), "标定 JSON") or {}
    if not isinstance(meta, dict):
        fail_command("CONFIG_INVALID", "标定 JSON 必须是对象")
    inverse = bool(meta.get("inverse", False))
    out = {"inverse": inverse,
           "direction": "data->pixel" if inverse else "pixel->data"}

    # ① 轴标定（linear/log/height_ratio）+ 公式系数
    axes = {}
    calibs = {}
    for name in ("x", "y"):
        spec = (meta.get("axes") or {}).get(name)
        if spec is None:
            continue
        cal = _axis_from_spec(spec, name)
        calibs[name] = cal
        axes[name] = {"kind": cal["kind"],
                      "pix_min": cal["pix_min"], "pix_max": cal["pix_max"],
                      "val_min": cal["val_min"], "val_max": cal["val_max"],
                      "coefficients": cal["coefficients"]}
    out["axes"] = axes

    # 待换算点：ns.paths[0] 优先，其次 meta.points
    points = None
    paths = _get(ns, "paths", None) or []
    if paths:
        pts_doc = _load_json_arg(env, paths[0], "像素点 JSON")
        points = pts_doc
    if points is None:
        points = meta.get("points")
    converted = []
    if points is not None and calibs:
        if isinstance(points, dict):
            xs = points.get("x") or []
            ys = points.get("y") or []
        elif isinstance(points, list):
            xs = [p[0] for p in points]
            ys = [p[1] for p in points]
        else:
            fail_command("CONFIG_INVALID", "像素点 JSON 必须是对象或点列表")
        if len(xs) != len(ys):
            fail_command("CONFIG_INVALID",
                         "点列长度不一致: x=%d y=%d" % (len(xs), len(ys)))
        if len(xs) > MAX_FIDELITY_POINTS:
            fail_command("INPUT_TOO_LARGE", "点数超过上限 %d"
                         % MAX_FIDELITY_POINTS)
        for i, (px, py) in enumerate(zip(xs, ys)):
            rec = {"index": i, "input": [px, py]}
            try:
                if "x" in calibs:
                    rec["x"] = (calibs["x"]["to_pixel"](px) if inverse
                                else calibs["x"]["to_data"](px))
                if "y" in calibs:
                    rec["y"] = (calibs["y"]["to_pixel"](py) if inverse
                                else calibs["y"]["to_data"](py))
            except FigkitError as exc:
                rec["error"] = {"code": exc.code, "message": exc.message}
            converted.append(rec)
        out["points"] = converted

    # ② 像素物理尺寸归一 + 单位换算
    px_um = None
    ps = meta.get("pixel_size")
    if isinstance(ps, dict):
        px_um = _stat.pixel_size(ps.get("unit", "um"), ps.get("value"))
        out["pixel_size_um"] = px_um
        out["pixel_size_echo"] = {"value": ps.get("value"),
                                  "unit": ps.get("unit")}
    convs = []
    for i, cv in enumerate(meta.get("conversions") or []):
        if not isinstance(cv, dict):
            fail_command("CONFIG_INVALID", "conversions[%d] 必须是对象" % i)
        res = _stat.convert(cv.get("value"), cv.get("from"), cv.get("to"),
                            kind=cv.get("kind"))
        convs.append(res)
    if convs:
        out["conversions"] = convs

    # ③ 比例尺像素长度（物理长度先归一到 µm，再 scalebar_pixels）
    sb = meta.get("scalebar")
    if isinstance(sb, dict):
        if sb.get("unit"):
            cres = _stat.convert(sb.get("length"), sb.get("unit"), "um",
                                 kind="length")
            length_um = cres["value"]
        else:
            length_um = sb.get("length")  # 无单位时按 µm 解释
        px_for_bar = px_um
        if px_for_bar is None and sb.get("pixel_size"):
            px_for_bar = _stat.pixel_size(sb["pixel_size"].get("unit", "um"),
                                          sb["pixel_size"].get("value"))
        if px_for_bar is None:
            fail_command("CONFIG_INVALID",
                         "比例尺需要 pixel_size（meta.pixel_size 或 "
                         "scalebar.pixel_size）")
        sb_px = _stat.scalebar_pixels(length_um, px_for_bar,
                                      scale=sb.get("scale", 1.0))
        out["scalebar"] = {"length_um": length_um, "pixel_size_um": px_for_bar,
                           "scale": sb.get("scale", 1.0), "pixels": sb_px}

    # ⑤ 显示范围跨通道一致性
    dr = meta.get("display_range")
    if isinstance(dr, dict):
        res = _stat.display_range(dr.get("values"),
                                  mode=dr.get("mode", "per_channel"),
                                  lo_pct=dr.get("lo_pct", 0.5),
                                  hi_pct=dr.get("hi_pct", 99.5))
        ranges = res["ranges"]
        uniq = {json.dumps(v, sort_keys=True) for v in ranges.values()
                if v is not None}
        res["cross_channel_consistent"] = len(uniq) <= 1
        if not res["cross_channel_consistent"]:
            res.setdefault("warnings", []).append(
                "各通道显示范围不一致：跨样品同通道比较会失真，"
                "建议 mode='global' 或显式统一范围")
        out["display_range"] = res

    # claimed 对账（可选）：值不符 → violation
    claimed = meta.get("claimed") or {}
    if isinstance(claimed, dict):
        if "scalebar_px" in claimed and "scalebar" in out:
            if not _close(claimed["scalebar_px"],
                          out["scalebar"]["pixels"], tol):
                add_violation(env, "CALIBRATION_MISMATCH",
                              target="claimed.scalebar_px",
                              expected=out["scalebar"]["pixels"],
                              actual=claimed["scalebar_px"],
                              locator="meta.claimed")
        if "pixel_size_um" in claimed and px_um is not None:
            if not _close(claimed["pixel_size_um"], px_um, tol):
                add_violation(env, "CALIBRATION_MISMATCH",
                              target="claimed.pixel_size_um",
                              expected=px_um, actual=claimed["pixel_size_um"],
                              locator="meta.claimed")
        for pc in claimed.get("points") or []:
            idx = pc.get("index")
            if idx is None or idx >= len(converted):
                continue
            for ax in ("x", "y"):
                if ax in pc and ax in converted[idx]:
                    if not _close(pc[ax], converted[idx][ax], tol):
                        add_violation(env, "CALIBRATION_MISMATCH",
                                      target="claimed.points[%d].%s"
                                      % (idx, ax),
                                      expected=converted[idx][ax],
                                      actual=pc[ax],
                                      locator="meta.claimed")

    env["metrics"]["calibration"] = out
    nv = len(env["violations"])
    env["summary"] = ("calibrate 完成：axes=%s，points=%d，scalebar=%s，"
                      "conversions=%d%s"
                      % (sorted(axes), len(converted),
                         ("%d px" % out["scalebar"]["pixels"])
                         if "scalebar" in out else "n/a",
                         len(convs),
                         "，%d 处违例" % nv if nv else ""))
    if nv:
        env["next_actions"].append(
            "人工接管：1) 用直尺/软件量取图幅上两已知刻度间距像素数，"
            "手工建立 v=a*p+b 并核对 slope/intercept；"
            "2) 比例尺用 物理长度/像素尺寸 手算像素长；"
            "3) 单位换算查表复核；4) 结论与限制记入 result.json.limits。")
    return env


# ============================================================== data ======

_CAPTION_N_RE = re.compile(r"[nNＮｎ]\s*[=＝]\s*(\d+)")
_GEO_TERMS = ("几何平均", "几何均值", "geometric mean", "geomean",
              "geometric_mean")
_ARITH_TERMS = ("算术平均", "算术均值", "arithmetic mean")


def _recompute_metrics(rows, design, env, tol=DEFAULT_TOL):
    """按 design 独立重算指标。返回 (metrics_dict, warnings)。

    支持的 design 形态（可组合）：
      {"columns": {...}, "scale":..,"error_bar":..}   → 成组/配对 summarize
      {"cycle": {...cycle_metrics 配置...}}            → 循环指标
      {"display": {"values_from": 列名, "channel": 列名(可选), ...}} → 显示范围
      {"missing": {"key":..,"policy":..}}              → 缺失处理核对
      {"conversions": [...]}                           → 单位换算对账
    """
    metrics, warnings = {}, []

    if design.get("columns") or design.get("paired"):
        columns = design.get("columns") or {}
        group_key = str(columns.get("group", "group"))
        rep_key = str(columns.get("replicate",
                                  columns.get("subject", "replicate")))
        value_key = str(columns.get("value", "value"))
        scale = _norm_scale(design.get("scale", "linear"))
        agg = _scale_agg(scale)
        spread = str(design.get("error_bar", "sem")).strip().lower()
        if design.get("paired"):
            p = design["paired"]
            pa = _stat.paired_analysis(
                rows, str(p.get("subject", rep_key)),
                p.get("conditions"), p.get("value"))
            warnings.extend(pa.get("warnings", []))
            cond_stats = {}
            for cond in pa["conditions"]:
                s = _stat.summarize(pa["values"][cond], agg=agg, spread=spread)
                warnings.extend(s.get("warnings", []))
                cond_stats[cond] = {k: s[k] for k in
                                    ("n", "mean", "geomean", "sd", "sem",
                                     "ci95_low", "ci95_high")}
            metrics["paired"] = {"n": pa["n"], "conditions": pa["conditions"],
                                 "stats": cond_stats,
                                 "dropped_subjects":
                                     [d for d in pa.get("dropped", [])
                                      if d.get("reason") == "missing_conditions"]}
        else:
            agg_res = _stat.aggregate_replicates(rows, group_key, rep_key,
                                                 value_key,
                                                 analysis_scale=scale)
            warnings.extend(agg_res.get("warnings", []))
            gstats = {}
            for g in agg_res["groups"]:
                s = _stat.summarize(g["values"], agg=agg, spread=spread)
                warnings.extend(s.get("warnings", []))
                gstats[g["name"]] = {k: s[k] for k in
                                     ("n", "mean", "geomean", "sd", "sem",
                                      "ci95_low", "ci95_high")}
            metrics["summary"] = {"scale": scale, "agg": agg,
                                  "spread": spread, "groups": gstats,
                                  "dropped": agg_res.get("dropped", [])}

    if design.get("cycle"):
        cyc = _stat.cycle_metrics(rows, design["cycle"])
        metrics["cycle"] = cyc
        if cyc.get("issues"):
            warnings.extend(cyc["issues"])

    if design.get("display"):
        d = design["display"]
        vcol = str(d.get("values_from", d.get("value", "value")))
        ccol = d.get("channel")
        if ccol:
            chans = {}
            for r in rows:
                if not isinstance(r, dict):
                    continue
                x = _num_or_none(r.get(vcol))
                if x is None:
                    continue
                chans.setdefault(str(r.get(ccol)), []).append(x)
            values = chans
        else:
            values = [x for x in (_num_or_none(r.get(vcol)) for r in rows)
                      if x is not None]
        dr = _stat.display_range(values, mode=d.get("mode", "per_channel"),
                                 lo_pct=d.get("lo_pct", 0.5),
                                 hi_pct=d.get("hi_pct", 99.5))
        metrics["display_range"] = dr

    if design.get("missing"):
        m = design["missing"]
        mp = _stat.missing_policy(rows, str(m.get("key", "value")),
                                  policy=m.get("policy", "skip"))
        metrics["missing"] = {"policy": mp["policy"], "n_in": mp["n_in"],
                              "n_out": mp["n_out"],
                              "dropped": len(mp["dropped"]),
                              "missing": len(mp["missing"])}
        expect = m.get("expect_n_out")
        if expect is not None and mp["n_out"] != int(expect):
            add_violation(env, "MISSING_POLICY_MISMATCH",
                          target="missing.n_out",
                          expected=int(expect), actual=mp["n_out"],
                          locator="design.missing")

    for i, cv in enumerate(design.get("conversions") or []):
        if not isinstance(cv, dict):
            continue
        res = _stat.convert(cv.get("value"), cv.get("from"), cv.get("to"),
                            kind=cv.get("kind"))
        metrics.setdefault("conversions", []).append(res)
        if "claimed" in cv and not _close(res["value"], cv["claimed"], tol):
            add_violation(env, "UNIT_MISMATCH",
                          target="conversions[%d]" % i,
                          expected=res["value"], actual=cv["claimed"],
                          locator="design.conversions")
    return metrics, warnings


def cmd_data(env, ns):
    """check data：CSV 独立重算 ↔ SVG data-* 锚点 ↔ result metrics ↔ caption。

    ns.csv     源数据 CSV（必填）
    ns.figure  figure.svg（可选；存在则对账 data-* 锚点）
    ns.design  设计/配置 JSON（决定重算口径；见 _recompute_metrics）
               另支持:
                 anchor_map: {"<锚点键>": "<metrics 点分路径>"}  显式锚点映射
                 caption:    {"required_any": [...], "forbidden": [...]}
    ns.result  既有 result JSON（可选；其 metrics 逐字段对账）
    ns.caption 图注文本（可选；n 与口径词逐字核对）
    ns.tol     数值容差（默认 1e-6 相对）
    """
    tol = _get(ns, "tol", None) or DEFAULT_TOL
    csv_path = _get(ns, "csv")
    rows = _read_csv_rows(csv_path, "源数据 CSV")
    bind_artifact(env, csv_path, must_exist=False)
    design = (_load_json_arg(env, _get(ns, "design"), "设计 JSON",
                             required=False)
              or _load_json_arg(env, _get(ns, "config"), "配置 JSON",
                                required=False)
              or _load_json_arg(env, _get(ns, "spec"), "规格 JSON",
                                required=False)
              or {})
    if not isinstance(design, dict):
        fail_command("CONFIG_INVALID", "设计/配置 JSON 必须是对象")

    # ① 从 CSV 独立重算（绝不复用图面/result 里的数）
    measured, warnings = _recompute_metrics(rows, design, env, tol)
    flat = _flatten(measured)
    env["metrics"]["measured"] = measured
    if warnings:
        env["metrics"]["warnings"] = warnings

    # ②a SVG data-* 锚点对账
    figure = _get(ns, "figure")
    if figure:
        if not os.path.isfile(figure):
            fail_command("INPUT_NOT_FOUND", "figure SVG 不存在: %s" % figure,
                         {"path": figure})
        bind_artifact(env, figure, must_exist=False)
        info = _vecdoc.parse_svg(figure)
        anchor_map = design.get("anchor_map") or {}
        n_anchors = 0
        n_checked = 0
        for value, entries in sorted(info.get("anchors", {}).items()):
            for ent in entries:
                n_anchors += 1
                attr = ent.get("attr") or ""
                key = attr[5:] if attr.startswith("data-") else attr
                mkey = anchor_map.get(key) or anchor_map.get(attr) \
                    or key.replace("-", "_")
                if mkey not in flat:
                    # 再试把锚点键直接当点分路径
                    if key in flat:
                        mkey = key
                    else:
                        mark_unchecked(
                            env, "anchor:%s" % attr,
                            "锚点值 %r 无对应重算指标（键 %r 不在 measured 内），"
                            "无法机器核对" % (value, mkey))
                        continue
                n_checked += 1
                expected = flat[mkey]
                xv = _num_or_none(value)
                if xv is not None and _num_or_none(expected) is not None:
                    ok = _close(xv, expected, tol)
                else:
                    ok = str(value).strip() == str(expected).strip()
                if not ok:
                    add_violation(env, "METRIC_MISMATCH",
                                  target="svg:%s" % attr,
                                  expected=expected, actual=value,
                                  locator=ent.get("locator", ""))
        env["metrics"]["svg_anchors"] = {"total": n_anchors,
                                         "checked": n_checked}

    # ②b ns.result metrics 逐字段对账
    result_path = _get(ns, "result")
    if result_path:
        rdoc = _load_json_arg(env, result_path, "result JSON", required=False)
        if isinstance(rdoc, dict):
            rmetrics = rdoc.get("metrics", rdoc)
            rflat = _flatten(rmetrics) if isinstance(rmetrics, (dict, list)) \
                else {}
            n_cmp = 0
            for k, v in sorted(rflat.items()):
                if isinstance(v, (dict, list)):
                    continue
                if k not in flat:
                    mark_unchecked(
                        env, "result:%s" % k,
                        "result 字段 %r 在本次重算指标中无对应项，"
                        "无法机器核对（值 %r）" % (k, v))
                    continue
                n_cmp += 1
                exp = flat[k]
                if _num_or_none(v) is not None and _num_or_none(exp) is not None:
                    ok = _close(v, exp, tol)
                else:
                    ok = str(v).strip() == str(exp).strip()
                if not ok:
                    add_violation(env, "METRIC_MISMATCH",
                                  target="result.metrics.%s" % k,
                                  expected=exp, actual=v,
                                  locator=result_path)
            env["metrics"]["result_fields_checked"] = n_cmp

    # ③ caption：n 逐字核对 + 口径词互斥
    caption_path = _get(ns, "caption")
    if caption_path:
        text = _read_text(caption_path, "caption")
        bind_artifact(env, caption_path, must_exist=False)
        cap_report = {"n_mentions": [], "term_check": {}}
        # n 虚报核对：caption 中每个 n=<数> 必须等于某个重算出的独立个体数
        computed_ns = set()
        for k, v in flat.items():
            if (k.endswith(".n") or k == "n") and isinstance(v, int):
                computed_ns.add(v)
        if "summary" in measured:
            for g in (measured["summary"].get("groups") or {}).values():
                if isinstance(g.get("n"), int):
                    computed_ns.add(g["n"])
        if "paired" in measured and isinstance(measured["paired"].get("n"), int):
            computed_ns.add(measured["paired"]["n"])
        mentions = [int(m) for m in _CAPTION_N_RE.findall(text)]
        cap_report["n_mentions"] = mentions
        cap_report["computed_n_values"] = sorted(computed_ns)
        if mentions and computed_ns:
            for m in mentions:
                if m not in computed_ns:
                    add_violation(env, "CAPTION_N_MISMATCH",
                                  target="caption",
                                  expected="n ∈ %s" % sorted(computed_ns),
                                  actual="n=%d" % m,
                                  locator=caption_path)
        elif mentions and not computed_ns:
            mark_unchecked(env, "caption:n",
                           "本次重算口径不含独立个体数 n，caption 中的 "
                           "n 提及 %s 无法机器核对" % mentions)

        # 口径词互斥：scale=log10 必须自称几何且不得自称算术；linear 反之
        low = text.lower()
        has_geo = any(t in low for t in _GEO_TERMS) or \
            any(t in text for t in ("几何平均", "几何均值"))
        has_arith = any(t in low for t in _ARITH_TERMS) or \
            any(t in text for t in ("算术平均", "算术均值"))
        scale = _norm_scale(design.get("scale", "")) \
            if design.get("scale") else None
        cap_conf = design.get("caption") or {}
        forbidden = list(cap_conf.get("forbidden") or [])
        required_any = list(cap_conf.get("required_any") or [])
        if scale == "log10":
            forbidden += [t for t in _ARITH_TERMS] + ["算术平均", "算术均值"]
            if has_arith:
                add_violation(env, "CAPTION_SCALE_TERM", target="caption",
                              expected="log10 口径须表述为几何平均",
                              actual="出现算术平均类措辞",
                              locator=caption_path)
        elif scale == "linear":
            forbidden += [t for t in _GEO_TERMS] + ["几何平均", "几何均值"]
            if has_geo:
                add_violation(env, "CAPTION_SCALE_TERM", target="caption",
                              expected="linear 口径须表述为算术平均",
                              actual="出现几何平均类措辞",
                              locator=caption_path)
        for t in forbidden:
            if t.lower() in low or t in text:
                add_violation(env, "CAPTION_TERM_FORBIDDEN", target="caption",
                              expected="不得出现 %r" % t, actual=t,
                              locator=caption_path)
        if required_any and not any(t.lower() in low or t in text
                                    for t in required_any):
            add_violation(env, "CAPTION_TERM_MISSING", target="caption",
                          expected="至少出现其一: %s" % required_any,
                          actual="均未出现", locator=caption_path)
        cap_report["term_check"] = {"geometric_terms": has_geo,
                                    "arithmetic_terms": has_arith,
                                    "scale": scale}
        env["metrics"]["caption"] = cap_report

    nv = len(env["violations"])
    nu = len(env["unchecked"])
    env["summary"] = ("check data 完成：重算指标键 %d 个，%d 处违例，%d 项未检"
                      % (len(flat), nv, nu))
    if nv or nu:
        env["next_actions"].append(
            "人工接管：1) 打开源 CSV 用独立工具（电子表格/R/python）按 design "
            "口径重算被点名指标；2) 在 SVG 中按 locator 找到 data-* 锚点逐一"
            "核对数值；3) caption 的 n 必须与独立个体数一致，log10 口径必须写"
            "几何平均、linear 必须写算术平均，二者互斥；4) 单位换算查表复核；"
            "5) 无法确认的项保持 unchecked 并记入 result.json.limits，"
            "绝不为通过检查而改数。")
    return env


# =========================================================== fidelity ======

def _corner_background(im):
    """四角像素众数作背景色。"""
    pts = [(0, 0), (im.w - 1, 0), (0, im.h - 1), (im.w - 1, im.h - 1)]
    freq = {}
    for x, y in pts:
        try:
            p = im.get_pixel(x, y)
        except FigkitError:
            continue
        freq[p] = freq.get(p, 0) + 1
    if not freq:
        return None
    return max(freq.items(), key=lambda kv: kv[1])[0]


def _is_ink(px, bg):
    if bg is None:
        return False
    if len(px) != len(bg):
        return True
    return max(abs(int(a) - int(b)) for a, b in zip(px, bg)) > INK_DELTA


def _hit_near(im, cx, cy, bg, radius):
    """(cx,cy) 半径 radius 内是否有墨迹像素（逐圈扩展，命中即停）。"""
    x0 = int(round(cx))
    y0 = int(round(cy))
    for r in range(0, radius + 1):
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if max(abs(dx), abs(dy)) != r:
                    continue
                x, y = x0 + dx, y0 + dy
                if 0 <= x < im.w and 0 <= y < im.h:
                    if _is_ink(im.get_pixel(x, y), bg):
                        return True, (x, y)
    return False, None


def cmd_fidelity(env, ns):
    """check fidelity：恢复数据点回填像素，统计墨迹命中率。

    ns.image     位图（png/jpeg/tiff/bmp）
    ns.meta      标定 JSON：{"axes": {"x": {...}, "y": {...}},
                            "columns": {"x":..,"y":..},
                            "tolerance_px": 可选搜索半径}
    ns.csv       恢复数据 CSV（x/y 两列数据坐标）
    ns.threshold 命中率阈值（默认 0.85）→ 低于则 FIDELITY_LOW
    ns.tol       像素搜索半径（默认 3，最大 25）
    """
    threshold = _get(ns, "threshold", None)
    threshold = float(threshold) if threshold is not None \
        else DEFAULT_FIDELITY_THRESHOLD
    radius = _get(ns, "tol", None)
    radius = int(round(radius)) if radius is not None else 3
    radius = max(0, min(radius, MAX_SEARCH_RADIUS))

    meta = _load_json_arg(env, _get(ns, "meta"), "标定 JSON") or {}
    if not isinstance(meta, dict):
        fail_command("CONFIG_INVALID", "标定 JSON 必须是对象")
    axes = meta.get("axes") or {}
    calib_x = _axis_from_spec(axes.get("x"), "x")
    calib_y = _axis_from_spec(axes.get("y"), "y")
    cols = meta.get("columns") or {}
    x_key = str(cols.get("x", "x"))
    y_key = str(cols.get("y", "y"))

    csv_path = _get(ns, "csv")
    rows = _read_csv_rows(csv_path, "恢复数据 CSV")
    bind_artifact(env, csv_path, must_exist=False)
    if len(rows) > MAX_FIDELITY_POINTS:
        fail_command("INPUT_TOO_LARGE",
                     "恢复数据点 %d 超过上限 %d"
                     % (len(rows), MAX_FIDELITY_POINTS))

    image_path = _get(ns, "image")
    if not image_path:
        fail_command("INPUT_NOT_FOUND", "缺少 --image 位图路径")

    # 图片不可解码 → mark_unchecked + 人工接管，绝不崩
    try:
        im = _img.load_any(image_path)
    except FigkitError as exc:
        mark_unchecked(env, "image:%s" % image_path,
                       "位图不可解码（%s: %s）；像素级保真度未检"
                       % (exc.code, exc.message))
        env["metrics"]["fidelity"] = {"hit_rate": None,
                                      "threshold": threshold,
                                      "reason": exc.code}
        env["summary"] = ("check fidelity 未完成：位图不可解码（%s），"
                          "已标记人工接管" % exc.code)
        env["next_actions"].append(
            "人工接管：1) 用看图软件打开 %s 确认文件是否损坏/格式是否为 "
            "png/jpeg/tiff/bmp；2) 若损坏，回到矢量稿重新导出位图（记录导出 "
            "DPI）；3) 人工在图上抽查至少 10 个数据点，核对像素位置与恢复数据"
            "是否吻合（容差 ±%d px）；4) 把人工核对结论与限制记入 "
            "result.json.limits，不得仅凭本脚本结论放行。"
            % (image_path, radius))
        return env
    except Exception as exc:  # 兜底：任何解码侧意外都不许崩
        mark_unchecked(env, "image:%s" % image_path,
                       "位图解码出现意外错误（%s: %s）；像素级保真度未检"
                       % (type(exc).__name__, str(exc)[:200]))
        env["metrics"]["fidelity"] = {"hit_rate": None,
                                      "threshold": threshold,
                                      "reason": "DECODE_UNEXPECTED"}
        env["summary"] = "check fidelity 未完成：位图解码意外错误，已标记人工接管"
        env["next_actions"].append(
            "人工接管：用系统看图工具确认 %s 是否可打开；可打开则改用 PNG 重新"
            "导出后重跑本命令；不可打开则回到源文件重新导出。"
            % image_path)
        return env
    bind_artifact(env, image_path, must_exist=False)

    bg = _corner_background(im)
    hits, misses = [], []
    for i, row in enumerate(rows):
        xv = _num_or_none(row.get(x_key))
        yv = _num_or_none(row.get(y_key))
        if xv is None or yv is None:
            misses.append({"index": i, "reason": "non_numeric",
                           "x": row.get(x_key), "y": row.get(y_key)})
            continue
        try:
            px = calib_x["to_pixel"](xv)
            py = calib_y["to_pixel"](yv)
        except FigkitError as exc:
            misses.append({"index": i, "reason": exc.code,
                           "x": xv, "y": yv})
            continue
        if not (0 <= px < im.w and 0 <= py < im.h):
            misses.append({"index": i, "reason": "out_of_canvas",
                           "pixel": [round(px, 2), round(py, 2)]})
            continue
        ok, at = _hit_near(im, px, py, bg, radius)
        if ok:
            hits.append({"index": i, "pixel": [round(px, 2), round(py, 2)],
                         "ink_at": list(at)})
        else:
            misses.append({"index": i, "reason": "no_ink_within_%dpx" % radius,
                           "pixel": [round(px, 2), round(py, 2)]})

    total = len(hits) + len(misses)
    hit_rate = (len(hits) / total) if total else None
    env["metrics"]["fidelity"] = {
        "image": {"path": os.path.abspath(image_path),
                  "width": im.w, "height": im.h, "mode": im.mode},
        "threshold": threshold, "search_radius_px": radius,
        "points_total": total, "points_hit": len(hits),
        "points_missed": len(misses), "hit_rate": hit_rate,
        "background": list(bg) if bg else None,
        "misses_sample": misses[:50],
        "axes_coefficients": {"x": calib_x["coefficients"],
                              "y": calib_y["coefficients"]},
    }
    if hit_rate is None:
        mark_unchecked(env, "fidelity", "没有可回填的数据点")
        env["summary"] = "check fidelity 未完成：无有效数据点"
        env["next_actions"].append(
            "人工接管：确认恢复数据 CSV 的 x/y 列（meta.columns）与数值是否为"
            "有限数；修正后重跑。")
        return env
    if hit_rate < threshold:
        add_violation(env, "FIDELITY_LOW", target=image_path,
                      expected="hit_rate >= %.4f" % threshold,
                      actual=round(hit_rate, 6),
                      locator="metrics.fidelity")
        env["summary"] = ("check fidelity 命中违例：命中率 %.4f < 阈值 %.4f"
                          "（%d/%d 点命中）"
                          % (hit_rate, threshold, len(hits), total))
        env["next_actions"].append(
            "人工接管：1) 核对 meta 轴标定端点（pix_min/pix_max ↔ val_min/"
            "val_max）是否与图幅实际刻度一致；2) 抽查 metrics.fidelity."
            "misses_sample 中的像素坐标，确认曲线真实位置；3) 若数据整体平移/"
            "缩放，说明图稿与数据脱节，须回到源数据重绘图稿，不得手改数据迎合"
            "图面；4) 结论记入 result.json.limits。")
    else:
        env["summary"] = ("check fidelity 通过：命中率 %.4f ≥ 阈值 %.4f"
                          "（%d/%d 点命中）"
                          % (hit_rate, threshold, len(hits), total))
    return env
