#!/usr/bin/env python3
"""check_output.py — 题面判据的机器复核闸（纯标准库）。

命令：
  verify <raw.csv> <design.json> <输出目录>
      从输入独立复算，对 figure.svg / figure.png / caption.txt / stats.json /
      result.json 做四方对账。退出码 0 通过；1 判据失败（JSON errors 列表，
      每条含 code 与定位）；2 用法错误。
  gain <baseline_result.json> <skill_result.json>
      同 case_id + 同输入 SHA-256 集才允许比较，否则 GAIN_UNFAIR_COMPARISON。
      输出可直接并入 result.json.gain 的指标块。

判据 ↔ 题面对应：
  样本汇总和配对关系  → POINT_COUNT/POINT_MISSING/PAIRLINK/RESULT_STATS
  均值和误差线按规则  → CENTER/ERRORBAR/STATS_MISMATCH（线性=算术，对数=几何）
  点/均值/误差线/图注一致 → CAPTION_*（逐字必备句 + n 数字正则）
  元素完整可见不截断  → ELEMENT_CLIPPED / 各类 *_MISSING / PNG 尺寸与 dpi
"""
import json
import math
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stats_core as core

REL_TOL = 1e-5  # data-* 属性经 %.6g 序列化，容差须大于 1e-6
GAIN_CMD = "python3 scripts/check_output.py gain baseline_result.json result.json"


def close(a, b, tol=REL_TOL):
    if a is None or b is None:
        return a is b
    return math.isclose(float(a), float(b), rel_tol=tol, abs_tol=1e-12)


def safe_float(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------- SVG 解析
def localname(tag):
    return tag.rsplit("}", 1)[-1]


def parse_svg(path, errors):
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        errors.append({"code": "SVG_PARSE_ERROR", "detail": str(exc)[:200]})
        return None
    items = {"point": [], "pairlink": [], "center": [], "errorbar": [], "plot_area": None}
    try:
        _collect_svg_items(root, items)
    except (TypeError, ValueError) as exc:
        errors.append({"code": "SVG_PARSE_ERROR", "detail": "坐标属性不可解析: %s" % str(exc)[:160]})
        return None
    return items


def _collect_svg_items(root, items):
    for el in root.iter():
        cls = el.get("class", "")
        if el.get("id") == "plot-area":
            items["plot_area"] = {k: float(el.get(k)) for k in ("x", "y", "width", "height")}
        if localname(el.tag) == "circle" and cls == "point":
            items["point"].append({"group": el.get("data-group"), "individual": el.get("data-individual"),
                                   "value": el.get("data-value"),
                                   "cx": float(el.get("cx")), "cy": float(el.get("cy"))})
        elif localname(el.tag) == "line":
            rec = {"x1": float(el.get("x1")), "y1": float(el.get("y1")),
                   "x2": float(el.get("x2")), "y2": float(el.get("y2"))}
            if cls == "pairlink":
                rec["individual"] = el.get("data-individual")
                items["pairlink"].append(rec)
            elif cls == "center":
                rec.update({"group": el.get("data-group"), "value": el.get("data-value")})
                items["center"].append(rec)
            elif cls == "errorbar":
                rec.update({"group": el.get("data-group"), "lower": el.get("data-lower"),
                            "upper": el.get("data-upper")})
                items["errorbar"].append(rec)


def check_geometry(items, errors):
    pa = items.get("plot_area")
    if not pa:
        errors.append({"code": "PLOT_AREA_MISSING", "detail": "figure.svg 缺少 id=plot-area 的绘图区声明"})
        return
    x0, y0 = pa["x"], pa["y"]
    x1, y1 = x0 + pa["width"], y0 + pa["height"]
    eps = 0.5
    for p in items["point"]:
        if not (x0 - eps <= p["cx"] <= x1 + eps and y0 - eps <= p["cy"] <= y1 + eps):
            errors.append({"code": "ELEMENT_CLIPPED",
                           "detail": "数据点 %s/%s 越出绘图区 (cx=%.2f, cy=%.2f)" % (
                               p["group"], p["individual"], p["cx"], p["cy"])})
    for key in ("pairlink", "center", "errorbar"):
        for rec in items[key]:
            for (x, y) in ((rec["x1"], rec["y1"]), (rec["x2"], rec["y2"])):
                if not (x0 - eps <= x <= x1 + eps and y0 - eps <= y <= y1 + eps):
                    errors.append({"code": "ELEMENT_CLIPPED",
                                   "detail": "%s 元素端点越出绘图区 (%.2f, %.2f)" % (key, x, y)})


def check_svg(items, stats, errors):
    groups = {g["name"]: g for g in stats["groups"]}
    # 1) 数据点：数量 == 有效 n，逐个体值一致（技术重复不得当独立样本多画）
    for name, g in groups.items():
        pts = [p for p in items["point"] if p["group"] == name]
        if len(pts) != g["n"]:
            errors.append({"code": "POINT_COUNT_MISMATCH",
                           "detail": "组 %s 图中点数 %d != 有效样本数 n=%d" % (name, len(pts), g["n"])})
        by_id = {}
        for p in pts:
            by_id.setdefault(p["individual"], []).append(p)
        for ind in g["individuals"]:
            got = by_id.get(ind["id"])
            if not got:
                errors.append({"code": "POINT_MISSING",
                               "detail": "组 %s 个体 %s 的数据点缺失" % (name, ind["id"])})
                continue
            parsed = []
            for p in got:
                try:
                    parsed.append(float(p["value"]))
                except (TypeError, ValueError):
                    parsed.append(None)
            if not any(pv is not None and close(pv, ind["value"]) for pv in parsed):
                errors.append({"code": "POINT_VALUE_MISMATCH",
                               "detail": "组 %s 个体 %s 图中值 %s != 复算值 %s" % (
                                   name, ind["id"], got[0]["value"], core.fmt(ind["value"]))})
        extra = set(by_id) - {i["id"] for i in g["individuals"]}
        if extra:
            errors.append({"code": "POINT_EXTRA", "detail": "组 %s 多出个体 %s 的点" % (name, sorted(extra))})
    # 2) 中心值
    centers = {}
    for c in items["center"]:
        centers.setdefault(c["group"], []).append(c)
    for name, g in groups.items():
        cs = centers.get(name, [])
        if len(cs) != 1:
            errors.append({"code": "CENTER_MISSING", "detail": "组 %s 中心线数量 %d != 1" % (name, len(cs))})
        elif not close(safe_float(cs[0]["value"]), g["center"]):
            errors.append({"code": "CENTER_MISMATCH",
                           "detail": "组 %s 图中心值 %s != 复算 %s（口径 %s）" % (
                               name, cs[0]["value"], core.fmt(g["center"]), stats["center_definition"])})
    # 3) 误差线
    ebs = {}
    for e in items["errorbar"]:
        ebs.setdefault(e["group"], []).append(e)
    for name, g in groups.items():
        es = ebs.get(name, [])
        if g["error_analysis"] is None:
            continue  # n=1：按契约不画误差线，图注已注明
        if len(es) != 1:
            errors.append({"code": "ERRORBAR_MISSING", "detail": "组 %s 误差线数量 %d != 1" % (name, len(es))})
        else:
            e = es[0]
            if not close(safe_float(e["lower"]), g["lower"]) or not close(safe_float(e["upper"]), g["upper"]):
                errors.append({"code": "ERRORBAR_MISMATCH",
                               "detail": "组 %s 误差线 [%s, %s] != 复算 [%s, %s]（类型 %s）" % (
                                   name, e["lower"], e["upper"], core.fmt(g["lower"]),
                                   core.fmt(g["upper"]), stats["error_bar"])})
    # 4) 配对连线：每个被保留个体至少一段连线，剔除个体不得出现
    if stats["paired"]:
        kept_ids = {ind["id"] for g in stats["groups"] for ind in g["individuals"]}
        linked = {r["individual"] for r in items["pairlink"]}
        for ind in sorted(kept_ids - linked):
            errors.append({"code": "PAIRLINK_MISSING", "detail": "配对个体 %s 缺少跨条件连线" % ind})
        for ind in sorted(linked - kept_ids):
            errors.append({"code": "PAIRLINK_EXTRA", "detail": "连线指向未保留个体 %s（配对剔除未生效？）" % ind})


# ---------------------------------------------------------------- caption
def check_caption(path, stats, design, errors):
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        errors.append({"code": "ARTIFACT_MISSING", "detail": "caption.txt 不存在"})
        return
    norm = re.sub(r"\s+", " ", text)
    for line in core.caption_lines(stats, design):
        if re.sub(r"\s+", " ", line) not in norm:
            errors.append({"code": "CAPTION_SENTENCE_MISMATCH",
                           "detail": "caption 缺少必备句: %s" % line[:120]})
    # n 数字逐一正则核对（题面：图注中的样本数与图一致）
    for g in stats["groups"]:
        m = re.findall(r"n = (\d+) \(%s\)" % re.escape(g["name"]), norm)
        if not m:
            errors.append({"code": "CAPTION_N_MISMATCH", "detail": "caption 未声明组 %s 的 n" % g["name"]})
        elif any(int(x) != g["n"] for x in m):
            errors.append({"code": "CAPTION_N_MISMATCH",
                           "detail": "caption 中组 %s n=%s != 复算 n=%d" % (g["name"], m, g["n"])})
    # 统计口径关键词不得互相矛盾
    center_kw = "geometric mean" if stats["scale"] == "log10" else "arithmetic mean"
    wrong_kw = "arithmetic mean" if stats["scale"] == "log10" else "geometric mean"
    if center_kw not in norm:
        errors.append({"code": "CAPTION_CENTER_MISMATCH", "detail": "caption 缺少中心值口径 %r" % center_kw})
    if wrong_kw in norm:
        errors.append({"code": "CAPTION_CENTER_MISMATCH", "detail": "caption 误用口径 %r" % wrong_kw})
    err_phrase = core.ERROR_PHRASE[stats["error_bar"]]
    if err_phrase not in norm:
        errors.append({"code": "CAPTION_ERROR_TYPE_MISMATCH",
                       "detail": "caption 未说明误差线含义 %r" % err_phrase})
    if "technical replicates averaged per individual" not in norm:
        errors.append({"code": "CAPTION_AGGREGATION_MISSING",
                       "detail": "caption 未说明技术重复聚合口径"})
    if stats["paired"] and "Paired design" not in norm:
        errors.append({"code": "CAPTION_PAIRING_MISSING", "detail": "配对设计但 caption 未说明配对与连线"})


# ---------------------------------------------------------------- PNG/result
def png_header(path):
    with open(path, "rb") as fh:
        blob = fh.read(128)
    if blob[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    width, height = struct.unpack(">II", blob[16:24])
    dpi = None
    off = 8  # 逐 chunk 遍历找 pHYs
    while off + 12 <= len(blob):
        length = struct.unpack(">I", blob[off:off + 4])[0]
        tag = blob[off + 4:off + 8]
        if tag == b"pHYs" and length >= 9:
            ppm = struct.unpack(">I", blob[off + 8:off + 12])[0]
            dpi = ppm * 0.0254
            break
        if tag == b"IDAT":
            break
        off += 12 + length
    return width, height, dpi


def check_png(path, errors):
    try:
        w, h, dpi = png_header(path)
    except (OSError, ValueError, struct.error) as exc:
        errors.append({"code": "PNG_INVALID", "detail": str(exc)[:120]})
        return
    exp_w, exp_h = 4500, 3000  # 720x480 @96dpi × 600/96
    if (w, h) != (exp_w, exp_h):
        errors.append({"code": "PNG_SIZE_MISMATCH", "detail": "figure.png 尺寸 %dx%d != %dx%d" % (w, h, exp_w, exp_h)})
    if dpi is None or abs(dpi - 600) > 1:
        errors.append({"code": "PNG_DPI_MISMATCH", "detail": "figure.png pHYs dpi=%s != 600" % dpi})


def stats_equal(got, exp, errors, where):
    """stats.json / result.json.stats_summary 与独立复算对账。"""
    if got.get("scale") != exp["scale"] or got.get("error_bar") != exp["error_bar"] \
            or bool(got.get("paired")) != exp["paired"]:
        errors.append({"code": "STATS_MISMATCH", "detail": "%s 口径字段与复算不符" % where})
    gmap = {g["name"]: g for g in got.get("groups", [])}
    for g in exp["groups"]:
        gg = gmap.get(g["name"])
        if gg is None:
            errors.append({"code": "STATS_MISMATCH", "detail": "%s 缺组 %s" % (where, g["name"])})
            continue
        if gg.get("n") != g["n"]:
            errors.append({"code": "STATS_MISMATCH",
                           "detail": "%s 组 %s n=%s != %d" % (where, g["name"], gg.get("n"), g["n"])})
        for field in ("center", "lower", "upper"):
            if field in gg and not close(gg.get(field), g[field]):
                errors.append({"code": "STATS_MISMATCH",
                               "detail": "%s 组 %s %s=%s != 复算 %s" % (
                                   where, g["name"], field, gg.get(field), core.fmt(g[field]))})


def verify(raw_path, design_path, outdir):
    errors = []
    try:
        design = core.load_design(design_path)
        raw_rows, invalid_cells = core.load_raw(raw_path, design)
        stats = core.compute_stats(raw_rows, invalid_cells, design)
    except core.CoreError as exc:
        return 1, {"ok": False, "errors": [exc.as_dict()]}

    # stats.json 对账
    stats_path = os.path.join(outdir, "stats.json")
    if not os.path.exists(stats_path):
        errors.append({"code": "ARTIFACT_MISSING", "detail": "stats.json 不存在"})
    else:
        stats_equal(read_json(stats_path), stats, errors, "stats.json")

    # SVG 复核 + 截断扫描
    svg_path = os.path.join(outdir, "figure.svg")
    if not os.path.exists(svg_path):
        errors.append({"code": "ARTIFACT_MISSING", "detail": "figure.svg 不存在"})
    else:
        items = parse_svg(svg_path, errors)
        if items:
            check_svg(items, stats, errors)
            check_geometry(items, errors)

    # PNG（600 dpi 位图）
    png_path = os.path.join(outdir, "figure.png")
    if not os.path.exists(png_path):
        errors.append({"code": "ARTIFACT_MISSING", "detail": "figure.png 不存在"})
    else:
        check_png(png_path, errors)

    # caption.txt 逐字必备句 + n 数字
    check_caption(os.path.join(outdir, "caption.txt"), stats, design, errors)

    # result.json 契约与哈希
    result_path = os.path.join(outdir, "result.json")
    if not os.path.exists(result_path):
        errors.append({"code": "ARTIFACT_MISSING", "detail": "result.json 不存在"})
    else:
        result = read_json(result_path)
        for field in ("case_id", "status", "stats_summary", "lineage", "run", "gain", "artifacts"):
            if field not in result:
                errors.append({"code": "RESULT_FIELD_MISSING", "detail": "result.json 缺字段 %s" % field})
        if "stats_summary" in result:
            stats_equal(result["stats_summary"], stats, errors, "result.json.stats_summary")
        for a in result.get("artifacts", []):
            p = a.get("path", "")
            if not os.path.exists(p):
                errors.append({"code": "ARTIFACT_MISSING", "detail": "artifacts 指向不存在文件 %s" % p})
            elif core.sha256_file(p) != a.get("sha256"):
                errors.append({"code": "ARTIFACT_HASH_MISMATCH", "detail": "artifacts 哈希造假 %s" % p})
        for vfield in ("skill_version", "tool_version", "python_version", "started_at"):
            if vfield not in result.get("run", {}):
                errors.append({"code": "VERSION_FIELD_MISSING", "detail": "run 缺 %s" % vfield})

    report = {"ok": not errors, "errors": errors,
              "checks": {"groups": len(stats["groups"]), "n_total": stats["n_total"],
                         "points_checked": sum(g["n"] for g in stats["groups"])}}
    return (0 if not errors else 1), report


# ---------------------------------------------------------------- gain
def gain(baseline_path, skill_path):
    base = read_json(baseline_path)
    skill = read_json(skill_path)
    fair = {"same_case_id": base.get("case_id") == skill.get("case_id")}

    def input_hashes(r):
        return sorted(i.get("sha256", "") for i in r.get("lineage", {}).get("inputs", []))

    fair["same_inputs"] = bool(input_hashes(base)) and input_hashes(base) == input_hashes(skill)
    if not (fair["same_case_id"] and fair["same_inputs"]):
        return 1, {"ok": False, "error": "GAIN_UNFAIR_COMPARISON", "fair": fair,
                   "detail": "case_id 或输入 SHA-256 集不一致，拒绝比较"}
    metrics = {}
    for key in set(base.get("gain", {})) | set(skill.get("gain", {})):
        bv, sv = base.get("gain", {}).get(key), skill.get("gain", {}).get(key)
        if isinstance(bv, (int, float)) and isinstance(sv, (int, float)):
            metrics["gain.%s" % key] = {"baseline": bv, "skill": sv, "delta": sv - bv}
    # 机算可核验代理指标：验证通过项数与排除记录完整性
    metrics["exclusions_recorded"] = {"baseline": sum(base.get("exclusions", {}).values())
                                      if isinstance(base.get("exclusions"), dict) else None,
                                      "skill": sum(skill.get("exclusions", {}).values())
                                      if isinstance(skill.get("exclusions"), dict) else None}
    block = dict(metrics)
    block["measured_by"] = GAIN_CMD
    return 0, {"ok": True, "fair": fair, "metrics": metrics, "result_gain_block": block}


def main(argv):
    if len(argv) < 2:
        sys.stderr.write("usage: check_output.py verify <raw.csv> <design.json> <outdir>\n"
                         "       check_output.py gain <baseline_result.json> <result.json>\n")
        return 2
    cmd = argv[1]
    try:
        if cmd == "verify" and len(argv) == 5:
            rc, report = verify(argv[2], argv[3], argv[4])
        elif cmd == "gain" and len(argv) == 4:
            rc, report = gain(argv[2], argv[3])
        else:
            sys.stderr.write("usage error\n")
            return 2
    except core.CoreError as exc:
        rc, report = 1, exc.as_dict()
    sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
