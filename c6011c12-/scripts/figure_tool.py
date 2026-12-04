#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""figure_tool.py v1.0.0 — 系列图素材复用与风格统一：纯标准库机检工具。

子命令（退出码 0=通过，1=违例/失败，2=用法错误；结果以 JSON 打印到 stdout）：

  plan     case.json --assets DIR --figures DIR
           对象→素材映射审计：指定对象、可用素材、素材文件/SHA-256、
           每张图 data-object 数量落实、未声明对象、图稿可解析性。
  style    style_config.json FIG.svg [FIG2.svg ...]
           系列图统一性：颜色全部落在已确认调色板、字体族/字号、描边宽度一致；
           违例定位到 图稿文件 + 元素(id 或序号)。
  preserve ORIGINAL.svg OUTPUT.svg [--tags circle,rect,...]
           保留内容：原图全部文本在输出中逐字保留（区分“被篡改”与“丢失”）、
           节点数不变、版式方向(横/竖)不变。
  reuse    style_config.json asset_map.json FIG.svg [FIG2.svg ...]
           新增/替换图稿沿用已确认规则：过 style 全部闸 + data-object 必须在
           asset_map 已登记对象中（未登记即 NEW_OBJECT_UNREGISTERED）。
  audit    result.json --case case.json
           交付契约：output_contract 字段、case_id、产物真实存在且 SHA-256
           匹配、版本字段齐全；并重跑 style/preserve 实算，与 result.json
           申报数字对账（REPORT_RESULT_MISMATCH），禁手改数字迎检。
  gain     baseline_result.json result.json
           同 case_id + 同输入快照才比较，否则 GAIN_UNFAIR_COMPARISON 拒绝；
           机算双方 gain 数值字段差值与图稿哈希覆盖率。
  init     --out DIR
           生成 style_config.json / asset_map.json 模板骨架。

仅使用 Python 3 标准库。所有路径解析：相对路径相对 result/case 所在目录。
"""
import argparse
import difflib
import hashlib
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

TOOL_VERSION = "1.0.0"
SKILL_VERSION = "1.0.0"

DEFAULT_NODE_TAGS = ["circle", "rect", "ellipse", "polygon", "polyline", "line", "path", "use"]
COLOR_ATTRS = ("fill", "stroke", "stop-color", "flood-color")
SPECIAL_COLORS = {"none", "transparent"}
DEFAULT_REQUIRED_FIELDS = ["case_id", "status", "figures", "style_config", "asset_map", "gain"]
STATUS_SET = {"ok", "issues", "partial", "failed"}

HEX3_RE = re.compile(r"^#[0-9a-f]{3}$")
HEX6_RE = re.compile(r"^#[0-9a-f]{6}$")
HEX8_RE = re.compile(r"^#[0-9a-f]{8}$")
RGB_RE = re.compile(r"^rgba?\(([^)]+)\)$")
NAMED_RE = re.compile(r"^[a-zA-Z]+$")
NUM_RE = re.compile(r"^([-+]?[0-9]*\.?[0-9]+)\s*(pt|px|mm|cm|in|em|%)?$")

DEFAULT_STYLE_CONFIG = {
    "style_version": "style-v1",
    "palette": {"colors": ["#ffffff", "#1f77b4", "#2ca02c", "#333333"],
                "allow_gradients": False, "allow_named": False},
    "fonts": {"families": ["Helvetica"], "sizes_pt": [12], "tolerance_pt": 0.5},
    "strokes": {"widths_pt": [2], "tolerance_pt": 0.05},
    "icons": {"rule": "same object same asset: 所有图稿中同一 data-object 必须使用 asset_map 登记的同一素材画法"}
}
DEFAULT_ASSET_MAP = {
    "map_version": "map-v1",
    "objects": {
        "example-object": {"asset": "example_icon.svg", "semantic": "对象的科学含义（逐字来自 case 输入）"}
    }
}


# ---------------------------------------------------------------- 基础工具

def emit(payload, rc):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return rc


def load_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh), None
    except (OSError, ValueError) as exc:
        return None, str(exc)


def sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def lname(tag):
    return tag.rsplit("}", 1)[-1]


def parse_svg(path):
    """返回 (root, error)。error 非空即图稿损坏/不可解析。"""
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError, UnicodeDecodeError, ValueError) as exc:
        return None, str(exc)
    if lname(root.tag) != "svg":
        return None, "root element is not <svg>"
    return root, None


def resolve(base, path):
    if path is None:
        return None
    return path if os.path.isabs(path) else os.path.join(base, path)


def element_locator(el, index):
    eid = el.get("id")
    return "%s#%s" % (lname(el.tag), eid) if eid else "%s[%d]" % (lname(el.tag), index)


def style_attr_pairs(el):
    pairs = {}
    for part in (el.get("style") or "").split(";"):
        if ":" in part:
            key, val = part.split(":", 1)
            pairs[key.strip().lower()] = val.strip()
    return pairs


def normalize_color(value):
    """返回 (kind, normalized)；kind ∈ hex/named/special/urlref/invalid。"""
    v = value.strip().lower()
    if v.startswith("url("):
        return ("urlref", v)
    if v in SPECIAL_COLORS:
        return ("special", v)
    if HEX3_RE.match(v):
        return ("hex", "#" + "".join(ch * 2 for ch in v[1:]))
    if HEX6_RE.match(v):
        return ("hex", v)
    if HEX8_RE.match(v):
        return ("hex", v[:7])
    m = RGB_RE.match(v)
    if m:
        parts = [p.strip() for p in m.group(1).split(",")]
        if len(parts) >= 3:
            try:
                rgb = tuple(max(0, min(255, int(float(p)))) for p in parts[:3])
                return ("hex", "#%02x%02x%02x" % rgb)
            except ValueError:
                pass
        return ("invalid", v)
    if NAMED_RE.match(v):
        return ("named", v)
    return ("invalid", v)


def parse_number(raw):
    m = NUM_RE.match(raw.strip())
    if not m:
        return None
    return float(m.group(1))


def collect_visuals(root):
    """遍历 SVG，收集颜色/字体/描边/文本/元素计数，全部带元素定位。"""
    colors, fonts, strokes, texts = [], [], [], []
    counts = {}
    for idx, el in enumerate(root.iter()):
        tag = lname(el.tag)
        counts[tag] = counts.get(tag, 0) + 1
        loc = element_locator(el, idx)
        sp = style_attr_pairs(el)
        for attr in COLOR_ATTRS:
            raw = el.get(attr) or sp.get(attr)
            if raw:
                colors.append({"attr": attr, "raw": raw, "locator": loc})
        fam = el.get("font-family") or sp.get("font-family")
        if fam:
            fonts.append({"attr": "font-family", "raw": fam, "locator": loc})
        size = el.get("font-size") or sp.get("font-size")
        if size:
            fonts.append({"attr": "font-size", "raw": size, "locator": loc})
        sw = el.get("stroke-width") or sp.get("stroke-width")
        if sw:
            strokes.append({"raw": sw, "locator": loc})
        if tag == "text":
            content = "".join(el.itertext()).strip()
            if content:
                texts.append({"text": content, "locator": loc})
    return {"colors": colors, "fonts": fonts, "strokes": strokes,
            "texts": texts, "counts": counts}


def orientation(root):
    w = h = None
    vb = root.get("viewBox")
    if vb:
        parts = vb.replace(",", " ").split()
        if len(parts) == 4:
            try:
                w, h = float(parts[2]), float(parts[3])
            except ValueError:
                w = h = None
    if w is None:
        w = parse_number(root.get("width") or "")
        h = parse_number(root.get("height") or "")
    if not w or not h:
        return None
    if abs(w - h) < 1e-9:
        return "square"
    return "landscape" if w > h else "portrait"


def count_objects(root, object_id):
    return sum(1 for el in root.iter() if el.get("data-object") == object_id)


# ---------------------------------------------------------------- style 核心

def check_style(config, figure_paths):
    """返回 {"ok","errors","violations","summary"}；violations 定位到图稿+元素。"""
    errors, violations = [], []
    palette_raw = (config.get("palette") or {}).get("colors")
    fams = {f.strip().strip("'\"").lower()
            for f in (config.get("fonts") or {}).get("families", [])}
    if not palette_raw:
        errors.append({"code": "CONFIG_INVALID", "field": "palette.colors",
                       "detail": "调色板为空或缺失"})
    if not fams:
        errors.append({"code": "CONFIG_INVALID", "field": "fonts.families",
                       "detail": "允许字体族为空或缺失"})
    if errors:
        return {"ok": False, "errors": errors, "violations": violations, "summary": {}}
    palette = {normalize_color(c)[1] for c in palette_raw}
    allow_gradients = bool(config["palette"].get("allow_gradients", False))
    allow_named = bool(config["palette"].get("allow_named", False))
    sizes = [float(s) for s in (config.get("fonts") or {}).get("sizes_pt", [])]
    size_tol = float((config.get("fonts") or {}).get("tolerance_pt", 0.5))
    widths = [float(w) for w in (config.get("strokes") or {}).get("widths_pt", [])]
    width_tol = float((config.get("strokes") or {}).get("tolerance_pt", 0.05))
    seen_colors, seen_fonts = set(), set()
    for fp in figure_paths:
        root, err = parse_svg(fp)
        if err:
            violations.append({"code": "FIGURE_CORRUPT", "figure": fp, "detail": err})
            continue
        vis = collect_visuals(root)
        for c in vis["colors"]:
            kind, norm = normalize_color(c["raw"])
            seen_colors.add(norm)
            if kind == "special":
                continue
            if kind == "urlref":
                if not allow_gradients:
                    violations.append({"code": "GRADIENT_NOT_DECLARED", "figure": fp,
                                       "locator": c["locator"], "value": c["raw"],
                                       "detail": "渐变未在 palette.allow_gradients 声明"})
                continue
            if kind == "invalid":
                violations.append({"code": "COLOR_INVALID", "figure": fp,
                                   "locator": c["locator"], "value": c["raw"]})
                continue
            if kind == "named" and not allow_named:
                violations.append({"code": "COLOR_OFF_PALETTE", "figure": fp,
                                   "locator": c["locator"], "value": c["raw"],
                                   "detail": "命名颜色未声明(allow_named=false)"})
                continue
            if norm not in palette:
                violations.append({"code": "COLOR_OFF_PALETTE", "figure": fp,
                                   "locator": c["locator"], "value": c["raw"],
                                   "expected": sorted(palette)})
        for f in vis["fonts"]:
            if f["attr"] == "font-family":
                first = f["raw"].split(",")[0].strip().strip("'\"").lower()
                seen_fonts.add(first)
                if first not in fams:
                    violations.append({"code": "FONT_FAMILY_NOT_ALLOWED", "figure": fp,
                                       "locator": f["locator"], "value": f["raw"],
                                       "expected": sorted(fams)})
            else:
                val = parse_number(f["raw"])
                if val is None:
                    violations.append({"code": "FONT_SIZE_INVALID", "figure": fp,
                                       "locator": f["locator"], "value": f["raw"]})
                elif sizes and not any(abs(val - s) <= size_tol for s in sizes):
                    violations.append({"code": "FONT_SIZE_NOT_ALLOWED", "figure": fp,
                                       "locator": f["locator"], "value": f["raw"],
                                       "expected": sizes})
        for s in vis["strokes"]:
            val = parse_number(s["raw"])
            if val is None:
                violations.append({"code": "STROKE_WIDTH_INVALID", "figure": fp,
                                   "locator": s["locator"], "value": s["raw"]})
            elif widths and not any(abs(val - w) <= width_tol for w in widths):
                violations.append({"code": "STROKE_WIDTH_NOT_ALLOWED", "figure": fp,
                                   "locator": s["locator"], "value": s["raw"],
                                   "expected": widths})
    summary = {
        "figures_checked": len(figure_paths),
        "violations": len(violations),
        "palette_violations": sum(1 for v in violations
                                  if v["code"] in ("COLOR_OFF_PALETTE", "COLOR_INVALID",
                                                   "GRADIENT_NOT_DECLARED")),
        "font_violations": sum(1 for v in violations if v["code"].startswith("FONT")),
        "stroke_violations": sum(1 for v in violations if v["code"].startswith("STROKE")),
        "colors_seen": sorted(seen_colors),
        "fonts_seen": sorted(seen_fonts),
    }
    return {"ok": not errors and not violations, "errors": errors,
            "violations": violations, "summary": summary}


# ---------------------------------------------------------------- preserve 核心

def check_preserve(original, output, tags, check_orientation=True):
    """原图科学内容在输出图中逐字保留、节点数与版式方向不变。"""
    root_o, err_o = parse_svg(original)
    if err_o:
        return {"ok": False, "error_code": "PRESERVE_INPUT_CORRUPT",
                "side": "original", "detail": err_o}
    root_n, err_n = parse_svg(output)
    if err_n:
        return {"ok": False, "error_code": "PRESERVE_INPUT_CORRUPT",
                "side": "output", "detail": err_n}
    vo, vn = collect_visuals(root_o), collect_visuals(root_n)
    out_texts = [t["text"] for t in vn["texts"]]
    missing, altered = [], []
    for t in vo["texts"]:
        if t["text"] in out_texts:
            continue
        close = difflib.get_close_matches(t["text"], out_texts, n=1, cutoff=0.55)
        if close:
            altered.append({"code": "PRESERVED_TEXT_ALTERED",
                            "locator": "%s:%s" % (os.path.basename(original), t["locator"]),
                            "original": t["text"], "actual": close[0]})
        else:
            missing.append({"code": "PRESERVED_TEXT_MISSING",
                            "locator": "%s:%s" % (os.path.basename(original), t["locator"]),
                            "text": t["text"]})
    node_mismatch = []
    node_counts = {}
    for tag in tags:
        co, cn = vo["counts"].get(tag, 0), vn["counts"].get(tag, 0)
        node_counts[tag] = [co, cn]
        if co != cn:
            node_mismatch.append({"code": "NODE_COUNT_MISMATCH", "tag": tag,
                                  "original": co, "output": cn})
    orient = {"original": orientation(root_o), "output": orientation(root_n)}
    orient_bad = (check_orientation and orient["original"] and orient["output"]
                  and orient["original"] != orient["output"])
    ok = not (missing or altered or node_mismatch or orient_bad)
    return {"ok": ok, "texts_checked": len(vo["texts"]),
            "texts_missing": len(missing), "texts_altered": len(altered),
            "missing": missing, "altered": altered,
            "node_counts": node_counts, "node_count_mismatches": len(node_mismatch),
            "node_mismatch": node_mismatch,
            "orientation": orient,
            "orientation_changed": bool(orient_bad)}


# ---------------------------------------------------------------- 子命令

def cmd_plan(args):
    case, err = load_json(args.case)
    if err:
        return emit({"ok": False, "error_code": "INPUT_INVALID", "detail": err}, 1)
    errors = []
    case_id = case.get("case_id")
    if not case_id:
        errors.append({"code": "CASE_ID_MISSING", "detail": "case.json 缺 case_id"})
    objects = case.get("objects", [])
    seen_ids = set()
    for o in objects:
        oid = o.get("id")
        if not oid:
            errors.append({"code": "OBJECT_ID_MISSING", "detail": "对象缺 id"})
            continue
        if oid in seen_ids:
            errors.append({"code": "DUPLICATE_OBJECT_ID", "object": oid})
        seen_ids.add(oid)
    base = os.path.dirname(os.path.abspath(args.case))
    assets_dir = args.assets or base
    figures_dir = args.figures or base
    available = set(case.get("available_assets", []))
    assets_checked = 0
    for o in objects:
        oid, asset = o.get("id"), o.get("asset")
        if not oid:
            continue
        if not asset:
            errors.append({"code": "ASSET_NOT_MAPPED", "object": oid,
                           "detail": "指定对象未映射素材"})
            continue
        if asset not in available:
            errors.append({"code": "OBJECT_ASSET_NOT_AVAILABLE", "object": oid,
                           "asset": asset,
                           "detail": "映射素材不在案例 available_assets 清单"})
            continue
        ap = os.path.join(assets_dir, asset)
        if not os.path.isfile(ap):
            errors.append({"code": "ASSET_FILE_MISSING", "object": oid,
                           "asset": asset, "expected_path": ap})
            continue
        assets_checked += 1
        want = o.get("sha256")
        if want:
            got = sha256_file(ap)
            if got != want:
                errors.append({"code": "ASSET_HASH_MISMATCH", "object": oid,
                               "asset": asset, "expected": want, "actual": got})
        _, perr = parse_svg(ap)
        if perr:
            errors.append({"code": "ASSET_CORRUPT", "object": oid,
                           "asset": asset, "detail": perr})
    roots = {}
    figures_checked = 0
    for fig in case.get("figures", []):
        fp = os.path.join(figures_dir, fig)
        if not os.path.isfile(fp):
            errors.append({"code": "FIGURE_MISSING", "figure": fig,
                           "expected_path": fp})
            continue
        root, perr = parse_svg(fp)
        if perr:
            errors.append({"code": "FIGURE_CORRUPT", "figure": fig, "detail": perr})
            continue
        roots[fig] = root
        figures_checked += 1
    for o in objects:
        oid = o.get("id")
        for fig, want in (o.get("count_per_figure") or {}).items():
            if fig not in roots:
                continue
            got = count_objects(roots[fig], oid)
            if got != want:
                errors.append({"code": "OBJECT_COUNT_MISMATCH", "object": oid,
                               "figure": fig, "expected": want, "actual": got,
                               "locator": "%s:data-object=\"%s\"" % (fig, oid)})
    for fig, root in roots.items():
        for idx, el in enumerate(root.iter()):
            do = el.get("data-object")
            if do and do not in seen_ids:
                errors.append({"code": "UNDECLARED_OBJECT", "figure": fig,
                               "object": do, "locator": element_locator(el, idx),
                               "detail": "图稿出现案例未声明的对象"})
    out = {"ok": not errors, "case_id": case_id,
           "objects_checked": len(objects), "assets_checked": assets_checked,
           "figures_checked": figures_checked, "errors": errors}
    return emit(out, 0 if not errors else 1)


def cmd_style(args):
    config, err = load_json(args.style_config)
    if err:
        return emit({"ok": False, "error_code": "INPUT_INVALID", "detail": err}, 1)
    res = check_style(config, args.figures)
    res["style_version"] = config.get("style_version")
    return emit(res, 0 if res["ok"] else 1)


def cmd_preserve(args):
    tags = [t.strip() for t in args.tags.split(",")] if args.tags else DEFAULT_NODE_TAGS
    res = check_preserve(args.original, args.output, tags)
    return emit(res, 0 if res.get("ok") else 1)


def cmd_reuse(args):
    config, err = load_json(args.style_config)
    if err:
        return emit({"ok": False, "error_code": "INPUT_INVALID", "detail": err}, 1)
    amap, err = load_json(args.asset_map)
    if err:
        return emit({"ok": False, "error_code": "INPUT_INVALID", "detail": err}, 1)
    registered = set((amap.get("objects") or {}).keys())
    res = check_style(config, args.figures)
    violations = list(res["violations"])
    for fp in args.figures:
        root, perr = parse_svg(fp)
        if perr:
            continue  # 已被 check_style 记为 FIGURE_CORRUPT
        for idx, el in enumerate(root.iter()):
            do = el.get("data-object")
            if do and do not in registered:
                violations.append({"code": "NEW_OBJECT_UNREGISTERED", "figure": fp,
                                   "locator": element_locator(el, idx), "object": do,
                                   "detail": "新增/替换图稿引入 asset_map 未登记对象，"
                                             "须先确认素材并登记后再出图"})
    ok = not res["errors"] and not violations
    out = {"ok": ok,
           "reuse_of": {"style_version": config.get("style_version"),
                        "map_version": amap.get("map_version")},
           "registered_objects": sorted(registered),
           "figures_checked": len(args.figures),
           "errors": res["errors"], "violations": violations}
    return emit(out, 0 if ok else 1)


def cmd_audit(args):
    result, err = load_json(args.result)
    if err:
        return emit({"ok": False, "error_code": "INPUT_INVALID", "detail": err}, 1)
    base = os.path.dirname(os.path.abspath(args.result))
    errors = []
    case = None
    if args.case:
        case, err = load_json(args.case)
        if err:
            return emit({"ok": False, "error_code": "INPUT_INVALID",
                         "detail": "case: " + err}, 1)
    required = DEFAULT_REQUIRED_FIELDS
    if case:
        required = (case.get("output_contract") or {}).get("required_fields") or required
    for field in required:
        if field not in result:
            errors.append({"code": "CONTRACT_FIELD_MISSING", "field": field,
                           "detail": "不满足案例 output_contract 规定的输出字段"})
    if case and result.get("case_id") != case.get("case_id"):
        errors.append({"code": "CASE_ID_MISMATCH",
                       "expected": case.get("case_id"),
                       "actual": result.get("case_id")})
    if result.get("status") not in STATUS_SET:
        errors.append({"code": "STATUS_INVALID", "actual": result.get("status"),
                       "expected": sorted(STATUS_SET)})
    # ---- 图稿产物：存在 + 哈希 + 可解析
    fig_entries = result.get("figures") or []
    if "figures" in required and not fig_entries:
        errors.append({"code": "FIGURES_EMPTY",
                       "detail": "契约要求 figures 但结果未列出任何图稿"})
    fig_paths = []
    for fe in fig_entries:
        p = resolve(base, fe.get("path"))
        if not p or not os.path.isfile(p):
            errors.append({"code": "ARTIFACT_MISSING",
                           "path": fe.get("path"), "type": "figure"})
            continue
        want = fe.get("sha256")
        got = sha256_file(p)
        if want and want != got:
            errors.append({"code": "ARTIFACT_HASH_MISMATCH", "path": fe.get("path"),
                           "expected": want, "actual": got})
        _, perr = parse_svg(p)
        if perr:
            errors.append({"code": "FIGURE_CORRUPT", "path": fe.get("path"),
                           "detail": perr})
        fig_paths.append(p)
    # ---- 样式配置与素材映射产物
    config_obj = None
    for key in ("style_config", "asset_map"):
        entry = result.get(key) or {}
        p = resolve(base, entry.get("path"))
        if not p or not os.path.isfile(p):
            errors.append({"code": "ARTIFACT_MISSING",
                           "path": entry.get("path"), "type": key})
            continue
        want = entry.get("sha256")
        got = sha256_file(p)
        if want and want != got:
            errors.append({"code": "ARTIFACT_HASH_MISMATCH", "path": entry.get("path"),
                           "expected": want, "actual": got})
        obj, jerr = load_json(p)
        if jerr:
            errors.append({"code": "ARTIFACT_CORRUPT", "path": entry.get("path"),
                           "detail": jerr})
        elif key == "style_config":
            config_obj = obj
            if not (entry.get("style_version") or obj.get("style_version")):
                errors.append({"code": "VERSION_FIELD_MISSING",
                               "field": "style_config.style_version"})
    # ---- 运行版本字段
    run = result.get("run") or {}
    for field in ("skill_version", "tool_version", "style_version"):
        if not run.get(field):
            errors.append({"code": "VERSION_FIELD_MISSING", "field": "run." + field})
    # ---- 输入血缘哈希
    for inp in (result.get("lineage") or {}).get("inputs", []):
        p = resolve(base, inp.get("path"))
        if not p or not os.path.isfile(p):
            errors.append({"code": "INPUT_NOT_FOUND", "path": inp.get("path")})
            continue
        want = inp.get("sha256")
        got = sha256_file(p)
        if want and want != got:
            errors.append({"code": "INPUT_HASH_MISMATCH", "path": inp.get("path"),
                           "expected": want, "actual": got})
    # ---- 闭环实算 1：风格违例数 = 实跑 style
    style_recheck = {}
    if config_obj is not None and fig_paths:
        res = check_style(config_obj, fig_paths)
        style_recheck = res["summary"]
        claimed_block = result.get("style_audit")
        if claimed_block is None:
            errors.append({"code": "STYLE_AUDIT_MISSING",
                           "detail": "result.json 缺 style_audit 申报块"})
        else:
            claimed = claimed_block.get("violations")
            actual = res["summary"]["violations"]
            if claimed != actual:
                errors.append({"code": "REPORT_RESULT_MISMATCH",
                               "field": "style_audit.violations",
                               "claimed": claimed, "actual": actual})
    # ---- 闭环实算 2：保留文本缺失数 = 实跑 preserve
    preserve_recheck = {"figures_with_original": 0, "texts_missing_actual": 0}
    pairs = [(fe, resolve(base, fe.get("original")))
             for fe in fig_entries if fe.get("original")]
    if pairs:
        block = result.get("preservation")
        if block is None:
            errors.append({"code": "PRESERVATION_AUDIT_MISSING",
                           "detail": "figures 声明了 original 但 result.json 缺 preservation 申报块"})
        actual_missing = 0
        for fe, op in pairs:
            preserve_recheck["figures_with_original"] += 1
            if not op or not os.path.isfile(op):
                errors.append({"code": "INPUT_NOT_FOUND", "path": fe.get("original")})
                continue
            p = resolve(base, fe.get("path"))
            if not p or not os.path.isfile(p):
                continue  # ARTIFACT_MISSING 已记录
            pres = check_preserve(op, p, DEFAULT_NODE_TAGS)
            if pres.get("ok"):
                continue
            actual_missing += pres.get("texts_missing", 0) + pres.get("texts_altered", 0)
            actual_missing += pres.get("node_count_mismatches", 0)
            actual_missing += 1 if pres.get("orientation_changed") else 0
        preserve_recheck["texts_missing_actual"] = actual_missing
        if block is not None:
            claimed = block.get("texts_missing")
            if claimed != actual_missing:
                errors.append({"code": "REPORT_RESULT_MISMATCH",
                               "field": "preservation.texts_missing",
                               "claimed": claimed, "actual": actual_missing})
    # ---- gain 块：有数值必须有机算命令
    gain = result.get("gain") or {}
    has_numbers = any(isinstance(v, (int, float)) and not isinstance(v, bool)
                      for v in gain.values())
    if has_numbers and not gain.get("measured_by"):
        errors.append({"code": "GAIN_NOT_MEASURED",
                       "detail": "gain 含数值但缺 measured_by 计算命令；"
                                 "未实测字段必须保持 null"})
    out = {"ok": not errors, "case_id": result.get("case_id"),
           "required_fields": required, "figures_checked": len(fig_paths),
           "style_recheck": style_recheck, "preserve_recheck": preserve_recheck,
           "errors": errors}
    return emit(out, 0 if not errors else 1)


def cmd_gain(args):
    base_r, e1 = load_json(args.baseline)
    skill_r, e2 = load_json(args.skill)
    if e1 or e2:
        return emit({"ok": False, "error": "GAIN_INPUT_INVALID",
                     "detail": e1 or e2}, 1)
    if base_r.get("case_id") != skill_r.get("case_id"):
        return emit({"ok": False, "error": "GAIN_UNFAIR_COMPARISON",
                     "reason": "case_id 不同，禁止比较",
                     "baseline": base_r.get("case_id"),
                     "skill": skill_r.get("case_id")}, 1)
    snap_b = (base_r.get("lineage") or {}).get("snapshot")
    snap_s = (skill_r.get("lineage") or {}).get("snapshot")
    if not snap_b or snap_b != snap_s:
        return emit({"ok": False, "error": "GAIN_UNFAIR_COMPARISON",
                     "reason": "输入快照不同或缺失，禁止比较",
                     "baseline": snap_b, "skill": snap_s}, 1)
    metrics = {}

    def numeric_items(d):
        return {k: v for k, v in d.items()
                if isinstance(v, (int, float)) and not isinstance(v, bool)}

    gb, gs = numeric_items(base_r.get("gain") or {}), numeric_items(skill_r.get("gain") or {})
    for k in sorted(set(gb) & set(gs)):
        metrics["gain." + k] = {"baseline": gb[k], "skill": gs[k],
                                "delta": gs[k] - gb[k]}

    def hashed_ratio(r):
        figs = r.get("figures") or []
        if not figs:
            return 0
        return sum(1 for f in figs if f.get("sha256")) / len(figs)

    for name, fn in (("evidence.figures_hashed_ratio", hashed_ratio),
                     ("unchecked.count", lambda r: len(r.get("unchecked") or []))):
        vb, vs = fn(base_r), fn(skill_r)
        metrics[name] = {"baseline": vb, "skill": vs, "delta": vs - vb}
    block = {"measured_by": "python3 scripts/figure_tool.py gain "
                            "baseline_result.json result.json",
             "fair": {"same_case_id": True, "same_snapshot": True},
             "deltas": {k: v["delta"] for k, v in metrics.items()},
             "note": "耗时/返工轮次须来自平台同预算实测，未实测保持 null，禁止自报"}
    return emit({"ok": True, "fair": block["fair"], "metrics": metrics,
                 "result_gain_block": block}, 0)


def cmd_init(args):
    os.makedirs(args.out, exist_ok=True)
    written = []
    for name, obj in (("style_config.json", DEFAULT_STYLE_CONFIG),
                      ("asset_map.json", DEFAULT_ASSET_MAP)):
        p = os.path.join(args.out, name)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=2)
        written.append(p)
    return emit({"ok": True, "written": written,
                 "note": "模板骨架；请按 case 输入替换调色板/字体/对象映射后再使用"}, 0)


def main(argv=None):
    ap = argparse.ArgumentParser(description="系列图素材复用与风格统一机检工具（纯标准库）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="对象→素材映射与数量落实审计")
    p.add_argument("case")
    p.add_argument("--assets", default=None, help="素材目录，默认 case 所在目录")
    p.add_argument("--figures", default=None, help="图稿目录，默认 case 所在目录")
    p.set_defaults(fn=cmd_plan)

    p = sub.add_parser("style", help="系列图配色/字体/描边统一检查")
    p.add_argument("style_config")
    p.add_argument("figures", nargs="+")
    p.set_defaults(fn=cmd_style)

    p = sub.add_parser("preserve", help="保留内容逐字与节点数/版式检查")
    p.add_argument("original")
    p.add_argument("output")
    p.add_argument("--tags", default=None,
                   help="逗号分隔的节点元素标签，默认 " + ",".join(DEFAULT_NODE_TAGS))
    p.set_defaults(fn=cmd_preserve)

    p = sub.add_parser("reuse", help="新增/替换图稿沿用已确认素材与样式规则")
    p.add_argument("style_config")
    p.add_argument("asset_map")
    p.add_argument("figures", nargs="+")
    p.set_defaults(fn=cmd_reuse)

    p = sub.add_parser("audit", help="交付契约 + 哈希 + 风格/保留实算对账")
    p.add_argument("result")
    p.add_argument("--case", default=None)
    p.set_defaults(fn=cmd_audit)

    p = sub.add_parser("gain", help="同输入同权限增益对照")
    p.add_argument("baseline")
    p.add_argument("skill")
    p.set_defaults(fn=cmd_gain)

    p = sub.add_parser("init", help="生成 style_config/asset_map 模板")
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_init)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
