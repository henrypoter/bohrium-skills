# -*- coding: utf-8 -*-
"""checks.py — C1 视觉规则统一 / C2 语义正确性 / C3 修改边界 命令实现。

实现 figkit.py 调度器约定的 5 个命令（签名固定为 (env, ns)，就地填充信封）：

  cmd_style   check style   C1：调色板封闭 / 字体族 / 字号 / 描边 /
                            同对象跨图一致（data-object 锚点）/ assets 数量落实
  cmd_graph   check graph   C2：gold 节点/边逐条核对（方向/端点/kind/缺失/编造/
                            删节点/改标签）+ node_layout_issues 版面 +
                            target_layout 朝向/纵横比
  cmd_text    check text    C2：替换逐字回对照表 / 语言版本合规 /
                            单位与科学计数法 lint / text_layout_issues 排版
  cmd_diff    check diff    C3：保护区零漂移 / 编辑区真改 / 目标色真算 /
                            尺寸一致 / 超阈值 32×32 网格定位
  cmd_chain   check chain   C3：版本链 sha256 衔接 / 已确认修改跨轮像素继承
                            （重叠区豁免）/ 版本文件存在

铁律落实：
  * 纯标准库 + lib.envelope / lib.vecdoc / lib.img，绝不重实现底层几何/编解码。
  * 绝不裸异常：一切可预见失败 -> FigkitError / add_violation / mark_unchecked。
  * measured:true 的指标全部来自真实文件字节/像素重算。
  * 每个命令都在 env['next_actions'] 写明脚本失败时 AI 的人工接管步骤。

复用来源（competition-p5 已验证实现，经由 lib 内核复用）：
  dec-graphics-q1 figure_tool.py   调色板封闭/字体字号描边集合（-> cmd_style）
  dec-graphics-q2 graph_tool.py    gold 关系逐条核对/版面机检（-> cmd_graph）
  dec-graphics-q3 pnglite.py       像素比对（-> cmd_diff，经 img.compare_pixels）
  dec-graphics-q4 graphics_tool.py 文本排版实算（-> cmd_text，经 vecdoc）
"""
import json
import os
import re

try:  # 包内相对导入（正常路径）
    from . import envelope, img, vecdoc
    from .envelope import (FigkitError, add_violation, bind_artifact,
                           fail_command, mark_unchecked, read_json,
                           sha256_file)
except ImportError:  # 允许独立脚本方式调试
    import envelope  # noqa: F401
    import img       # noqa: F401
    import vecdoc    # noqa: F401
    from envelope import (FigkitError, add_violation, bind_artifact,
                          fail_command, mark_unchecked, read_json,
                          sha256_file)

__all__ = ["cmd_style", "cmd_graph", "cmd_text", "cmd_diff", "cmd_chain"]

# ------------------------------------------------------------------ 常量
_COLOR_WHITELIST = ("none", "currentcolor", "transparent", "")
_CJK_MIN = 0x2E80            # 与 vecdoc._char_em 一致的 CJK 判定下界
_GRID = 32                   # diff 网格定位维度（compare_pixels 约定）
_MAX_CHAIN_VERSIONS = 64     # 版本链轮数上限
_MAX_MANIFEST_EDITS = 512    # 单轮声明编辑区上限

# 常见单位大小写错误 -> 正确写法（单位 lint，命中即违例）
_BAD_UNITS = {
    "Kg": "kg", "KPa": "kPa", "Kpa": "kPa", "KPA": "kPa", "Mpa": "MPa",
    "Ml": "mL", "ML": "mL", "Ul": "uL", "UL": "uL", "Sec": "s",
    "Hr": "h", "Hrs": "h", "Kev": "keV", "EV": "eV", "Nm": "nm",
}
_SCI_BAD_RES = [
    (re.compile(r"10\s*(?:\^|\*\*)\s*-?\d"),
     "用 10^n 上标或科学计数法（如 1e-3），不要写 10^-3 / 10**-3"),
    (re.compile(r"\d\s+[eE][-+]?\d"),
     "科学计数法 e 前不应有空格（如 1e-3，不是 1 e-3）"),
]


# ==================================================================== 工具
def _ns(ns, name, default=None):
    return getattr(ns, name, default)


def _num(v):
    return vecdoc._num(v)  # 复用内核宽松数值解析，失败返回 None


def _rect_from_seq(r, name="region"):
    """[x,y,w,h] -> (x,y,w,h) ints；非法 -> CONFIG_INVALID。"""
    try:
        x, y, w, h = (int(r[0]), int(r[1]), int(r[2]), int(r[3]))
    except (TypeError, ValueError, IndexError):
        fail_command("CONFIG_INVALID", "%s 结构非法（需要 [x,y,w,h]）: %r"
                     % (name, r))
    if w < 0 or h < 0:
        fail_command("CONFIG_INVALID", "%s 宽/高为负: %r" % (name, r))
    return (x, y, w, h)


def _style_sig_from_attrs(attrs):
    """从元素 attrs（含 style 串）提取风格签名 {prop: 归一化值}。"""
    sp = {}
    for part in (attrs.get("style") or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            sp[k.strip().lower()] = v.strip()
    sig = {}
    for prop in ("fill", "stroke", "stroke-width", "font-size", "font-family"):
        raw = attrs.get(prop)
        if raw is None:
            raw = sp.get(prop)
        if raw is None:
            continue
        if prop in ("fill", "stroke"):
            sig[prop] = vecdoc.normalize_color(raw)
        elif prop in ("stroke-width", "font-size"):
            sig[prop] = _num(raw)
        else:
            sig[prop] = raw.split(",")[0].strip().strip("'\"").lower()
    return sig


def _palette_index(palette_set, tol):
    """返回判定函数 color_rgb -> bool（在调色板内）。"""
    if tol and tol > 0:
        pal = sorted(palette_set)
        return lambda rgb: any(
            all(abs(rgb[i] - p[i]) <= tol for i in range(3)) for p in pal)
    return lambda rgb: rgb in palette_set


def _has_cjk(s):
    return any(ord(c) >= _CJK_MIN for c in s)


def _has_latin(s):
    return any(("a" <= c.lower() <= "z") for c in s)


def _grid_top_cells(grid, w, h, topk=5):
    """从 compare_pixels 的 32×32 网格取差异最多的若干格 -> 像素矩形列表。"""
    cells = []
    for i, c in enumerate(grid or []):
        if c:
            gy, gx = divmod(i, _GRID)
            cells.append((c, gx, gy))
    cells.sort(reverse=True)
    out = []
    for c, gx, gy in cells[:topk]:
        x0 = gx * w // _GRID
        y0 = gy * h // _GRID
        x1 = (gx + 1) * w // _GRID
        y1 = (gy + 1) * h // _GRID
        out.append({"cell": [gx, gy], "diff_pixels": c,
                    "rect": [x0, y0, max(x1 - x0, 1), max(y1 - y0, 1)]})
    return out


def _as_rgb(im):
    """Image -> RGB Image（L 扩展 / RGBA 丢 alpha），供跨模式像素比对。"""
    if im.mode == "RGB":
        return im
    n = im.w * im.h
    out = bytearray(n * 3)
    if im.mode == "L":
        for i in range(n):
            out[3 * i] = out[3 * i + 1] = out[3 * i + 2] = im.data[i]
    else:  # RGBA
        d = im.data
        for i in range(n):
            out[3 * i] = d[4 * i]
            out[3 * i + 1] = d[4 * i + 1]
            out[3 * i + 2] = d[4 * i + 2]
    return img.Image(im.w, im.h, "RGB", out)


def _try_load_image(env, path, item):
    """解码图片；失败 -> mark_unchecked 并返回 None（绝不抛栈）。"""
    try:
        return img.load_any(path)
    except FigkitError as exc:
        mark_unchecked(env, item, "cannot decode %s: [%s] %s"
                       % (path, exc.code, exc.message))
        return None
    except Exception as exc:  # 双保险：内核已兜底，这里再兜一层
        mark_unchecked(env, item, "unexpected decode failure on %s: %s: %s"
                       % (path, type(exc).__name__, str(exc)[:200]))
        return None


# ==================================================================== style
def cmd_style(env, ns):
    """C1 视觉规则统一：调色板/字体/字号/描边/跨图一致/assets 落实。"""
    env["next_actions"].append(
        "若本脚本失败或漏检：人工打开每个 SVG，逐项核对 style.json 的 "
        "palette/fonts/font_sizes/stroke_widths；跨图用 data-object 锚点比对同名 "
        "对象属性；assets 逐个数 data-asset/data-object 出现次数，并把人工结论写入 "
        "result.json（measured 标 false 并注明人工核对）。")
    cfg_path = _ns(ns, "config") or _ns(ns, "spec")
    if not cfg_path:
        fail_command("INPUT_NOT_FOUND", "check style 需要 --config style.json")
    cfg = read_json(cfg_path)
    if not isinstance(cfg, dict):
        fail_command("CONFIG_INVALID", "style.json 必须是 JSON 对象: %s" % cfg_path)
    bind_artifact(env, cfg_path, must_exist=False)

    # 模板形态归一：spec 模板的 palette 是 dict（colors/background/text 都属允许色），
    # fonts 是 dict（family 为字体族，*_size_pt 为合法字号），lines 是 dict（*_width_pt 为合法描边）。
    palette = vecdoc.palette_of(cfg)          # 复用内核：调色板提取+归一化
    _pal_raw = cfg.get("palette")
    if isinstance(_pal_raw, dict):            # background/text 也是合法色
        for extra in ("background", "text"):
            if _pal_raw.get(extra):
                rgb = vecdoc.normalize_color(_pal_raw.get(extra))
                if rgb is not None:
                    palette.add(rgb)
    color_tol = _num(cfg.get("color_tol")) or 0
    in_palette = _palette_index(palette, color_tol)

    fonts_raw = cfg.get("fonts") or cfg.get("font_families") or []
    sizes_from_fonts = []
    if isinstance(fonts_raw, dict):           # {family, min_size_pt, *_size_pt}
        fam = fonts_raw.get("family")
        fonts_cfg = [fam] if fam else []
        for k, v in fonts_raw.items():
            if k.endswith("_size_pt"):
                num = _num(v)
                if num is not None and num not in sizes_from_fonts:
                    sizes_from_fonts.append(num)
    else:
        fonts_cfg = fonts_raw if isinstance(fonts_raw, list) else []
    fonts_ok = {str(f).split(",")[0].strip().strip("'\"").lower()
                for f in fonts_cfg if f}
    sizes_cfg = [_num(v) for v in (cfg.get("font_sizes") or [])]
    sizes_cfg = [v for v in sizes_cfg if v is not None]
    if not sizes_cfg:                         # 模板没给 font_sizes 时从 fonts.*_size_pt 推导
        sizes_cfg = list(sizes_from_fonts)

    widths_raw = cfg.get("stroke_widths") or cfg.get("line_widths")
    if widths_raw is None and isinstance(cfg.get("lines"), dict):
        widths_raw = [v for k, v in cfg["lines"].items() if k.endswith("_width_pt")]
    widths_cfg = [_num(v) for v in (widths_raw or [])]
    widths_cfg = [v for v in widths_cfg if v is not None]
    assets_cfg = cfg.get("assets") or {}
    if not isinstance(assets_cfg, dict):
        fail_command("CONFIG_INVALID", "style.json 的 assets 必须是对象: %r"
                     % (assets_cfg,))

    paths = list(_ns(ns, "paths", []) or [])
    if not paths:
        fail_command("INPUT_NOT_FOUND", "check style 需要至少一个 SVG 路径")
    if not palette:
        mark_unchecked(env, "palette",
                       "style.json 未提供可解析的 palette，调色板封闭性未检")
    if not fonts_cfg:
        mark_unchecked(env, "fonts", "style.json 未提供 fonts，字体族未检")

    stats = {"files": 0, "colors_checked": 0, "fonts_checked": 0,
             "sizes_checked": 0, "widths_checked": 0}
    obj_seen = {}        # data-object -> {file: signature}
    asset_count = {k: 0 for k in assets_cfg}

    for path in paths:
        if not os.path.isfile(str(path)):
            mark_unchecked(env, str(path), "文件不存在，跳过该图")
            continue
        try:
            info = vecdoc.parse_svg(path)
        except FigkitError as exc:
            mark_unchecked(env, str(path), "SVG 解析失败: [%s] %s"
                           % (exc.code, exc.message))
            continue
        stats["files"] += 1
        bind_artifact(env, path, must_exist=False)

        # ① 调色板封闭性（属性 + style 内，3/6/8 位 hex 与 rgb() 已归一）
        for rec in info["colors"]:
            stats["colors_checked"] += 1
            raw = rec["value"]
            rgb = vecdoc.normalize_color(raw)
            if rgb is None:
                if str(raw).strip().lower() in _COLOR_WHITELIST:
                    continue  # none/currentColor/transparent 白名单
                add_violation(env, "COLOR_UNPARSEABLE", target=str(path),
                              expected="palette 内可解析颜色",
                              actual=raw, locator=rec["locator"])
                continue
            if palette and not in_palette(rgb):
                add_violation(env, "PALETTE_COLOR_OUTSIDE", target=str(path),
                              expected="palette 内颜色",
                              actual={"raw": raw, "rgb": list(rgb)},
                              locator=rec["locator"], where=rec["where"])

        # ② 字体族 / 字号 / 描边宽度
        if fonts_ok:
            for fam in sorted(info["font_families"]):
                for part in str(fam).split(","):
                    f = part.strip().strip("'\"").lower()
                    if not f:
                        continue
                    stats["fonts_checked"] += 1
                    if f not in fonts_ok:
                        add_violation(env, "FONT_FAMILY_OUTSIDE",
                                      target=str(path), expected=sorted(fonts_ok),
                                      actual=part.strip())
        if sizes_cfg:
            for fs in sorted(info["font_sizes"]):
                stats["sizes_checked"] += 1
                if not any(abs(fs - s) <= 0.51 for s in sizes_cfg):
                    add_violation(env, "FONT_SIZE_OUTSIDE", target=str(path),
                                  expected=sizes_cfg, actual=fs)
        if widths_cfg:
            for wd in sorted(info["line_widths"]):
                stats["widths_checked"] += 1
                if not any(abs(wd - s) <= 0.051 for s in widths_cfg):
                    add_violation(env, "STROKE_WIDTH_OUTSIDE", target=str(path),
                                  expected=widths_cfg, actual=wd)

        # ③ 同对象跨图一致（data-object 锚点）
        for rec in info["elements"]:
            attrs = rec.get("attrs") or {}
            key = attrs.get("data-object")
            if not key:
                continue
            sig = _style_sig_from_attrs(attrs)
            obj_seen.setdefault(key, {})[os.path.basename(str(path))] = {
                "sig": sig, "locator": rec.get("locator", "")}
        # ④ assets 数量落实
        for key, hits in info["anchors"].items():
            if key in asset_count:
                asset_count[key] += sum(
                    1 for hh in hits
                    if hh.get("attr") in ("data-asset", "data-object"))

    if stats["files"] == 0:
        fail_command("INPUT_NOT_FOUND",
                     "没有任何 SVG 可解析（全部缺失或破损），详见 unchecked")
    # ③ 汇总跨图一致性
    for key in sorted(obj_seen):
        per_file = obj_seen[key]
        if len(per_file) < 2:
            continue
        baseline_file = sorted(per_file)[0]
        base_sig = per_file[baseline_file]["sig"]
        for fname in sorted(per_file):
            if fname == baseline_file:
                continue
            sig = per_file[fname]["sig"]
            for prop in sorted(set(base_sig) | set(sig)):
                v0, v1 = base_sig.get(prop), sig.get(prop)
                if v0 is None and v1 is None:
                    continue
                same = (v0 == v1) if not isinstance(v0, float) \
                    or not isinstance(v1, float) else (
                        v0 is not None and v1 is not None
                        and abs(v0 - v1) <= 1e-6)
                if not same:
                    add_violation(env, "OBJECT_STYLE_INCONSISTENT", target=key,
                                  expected={baseline_file: v0},
                                  actual={fname: v1}, locator=prop)

    # ④ 汇总 assets 数量
    for key in sorted(assets_cfg):
        spec = assets_cfg[key]
        want = spec.get("count") if isinstance(spec, dict) else spec
        want = _num(want)
        if want is None:
            mark_unchecked(env, "assets:%s" % key,
                           "assets 期望值不是数字: %r" % (spec,))
            continue
        got = asset_count.get(key, 0)
        if got != int(want):
            add_violation(env, "ASSET_COUNT_MISMATCH", target=key,
                          expected=int(want), actual=got)

    env["metrics"] = {"measured": True, "checked": stats,
                      "palette_size": len(palette),
                      "objects_tracked": len(obj_seen),
                      "assets_expected": {k: assets_cfg[k] for k in assets_cfg},
                      "assets_found": asset_count}
    if env["status"] == "pass":
        env["summary"] = "style: %d 个文件视觉规则统一" % stats["files"]


# ==================================================================== graph
def _node_rect_from_attrs(tag, attrs):
    """按标签类型从属性取节点矩形 (x0,y0,x1,y1)；取不到返回 None。"""
    if tag == "rect":
        x, y = _num(attrs.get("x")) or 0.0, _num(attrs.get("y")) or 0.0
        w, h = _num(attrs.get("width")), _num(attrs.get("height"))
        if w is None or h is None:
            return None
        return (x, y, x + w, y + h)
    if tag == "circle":
        cx, cy, r = (_num(attrs.get("cx")), _num(attrs.get("cy")),
                     _num(attrs.get("r")))
        if cx is None or cy is None or r is None:
            return None
        return (cx - r, cy - r, cx + r, cy + r)
    if tag == "ellipse":
        cx, cy, rx, ry = (_num(attrs.get("cx")), _num(attrs.get("cy")),
                          _num(attrs.get("rx")), _num(attrs.get("ry")))
        if None in (cx, cy, rx, ry):
            return None
        return (cx - rx, cy - ry, cx + rx, cy + ry)
    if tag == "text":
        x, y = _num(attrs.get("x")) or 0.0, _num(attrs.get("y")) or 0.0
        fs = _num(attrs.get("font-size")) or 10.0
        return (x, y - fs, x + 4 * fs, y + 0.25 * fs)
    return None


def _apply_own_transform(rect, attrs, env, locator):
    """节点/边元素自身的 transform 作用到矩形四角（祖先变换不支持的降级）。"""
    tr = attrs.get("transform")
    if not tr:
        return rect
    try:
        mats = vecdoc.parse_transform(tr)
    except FigkitError as exc:
        mark_unchecked(env, locator, "transform 解析失败: %s" % exc.message)
        return rect
    x0, y0, x1, y1 = rect
    pts = [vecdoc.apply_ctm(mats, p)
           for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    bb = vecdoc.polygon_bbox(pts)
    return bb or rect


def _polyline_points_attr(s):
    out = []
    for part in re.split(r"[\s,]+", (s or "").strip()):
        if not part:
            continue
        v = _num(part)
        if v is None:
            return None
        out.append(v)
    if len(out) < 4 or len(out) % 2:
        return None
    return [(out[i], out[i + 1]) for i in range(0, len(out), 2)]


def _graph_from_svg(env, info):
    """从 parse_svg 结果提取节点/边/标签（data-node/data-edge/data-label 锚点）。"""
    nodes, edges, labels = {}, [], []
    paths_by_loc = {p["locator"]: p for p in info["paths"]}
    text_by_loc = {t["locator"]: t for t in info["texts"]}
    for rec in info["elements"]:
        attrs = rec.get("attrs") or {}
        tag, loc = rec.get("tag"), rec.get("locator", "")
        nid = attrs.get("data-node")
        if nid:
            r = _node_rect_from_attrs(tag, attrs)
            if r is None:
                mark_unchecked(env, "node:%s" % nid,
                               "无法从 <%s> 属性取得节点矩形" % tag)
            else:
                r = _apply_own_transform(r, attrs, env, loc)
                nodes[str(nid)] = {"rect": r, "locator": loc}
        eid = attrs.get("data-edge")
        if eid:
            src = attrs.get("data-source") or attrs.get("data-from")
            tgt = attrs.get("data-target") or attrs.get("data-to")
            kind = attrs.get("data-kind") or attrs.get("data-edge-kind")
            pts = None
            if tag == "line":
                vals = [_num(attrs.get(k)) for k in ("x1", "y1", "x2", "y2")]
                if None not in vals:
                    pts = [(vals[0], vals[1]), (vals[2], vals[3])]
            elif tag in ("polyline", "polygon"):
                pts = _polyline_points_attr(attrs.get("points"))
            elif tag == "path":
                prec = paths_by_loc.get(loc)
                pts = list(prec["points"]) if prec else None
            edges.append({"id": str(eid),
                          "source": str(src) if src is not None else None,
                          "target": str(tgt) if tgt is not None else None,
                          "kind": kind, "points": pts, "locator": loc})
        lab_of = attrs.get("data-label") or attrs.get("data-label-for")
        if lab_of and tag == "text":
            t = text_by_loc.get(loc)
            content = t["content"] if t else ""
            fs = (t.get("font_size") if t else None) or 10.0
            x = t["x"] if t else (_num(attrs.get("x")) or 0.0)
            y = t["y"] if t else (_num(attrs.get("y")) or 0.0)
            # em 字宽估计（复用内核 _char_em）构造标签盒
            wpx = sum(vecdoc._char_em(c) for c in content) * fs
            anchor = (t.get("anchor") if t else "start") or "start"
            if anchor == "middle":
                x -= wpx / 2.0
            elif anchor == "end":
                x -= wpx
            labels.append({"id": str(lab_of), "text": content,
                           "rect": (x, y - fs, x + wpx, y + 0.3 * fs),
                           "locator": loc})
    return nodes, edges, labels


def _edge_key(s, t):
    return (str(s), str(t))


def _allowed_pairs(spec, key):
    out = set()
    ac = spec.get("allowed_changes") or {}
    for e in ac.get(key) or []:
        if isinstance(e, dict):
            out.add(_edge_key(e.get("source"), e.get("target")))
        elif isinstance(e, (list, tuple)) and len(e) == 2:
            out.add(_edge_key(e[0], e[1]))
    return out


def _allowed_nodes(spec, key):
    ac = spec.get("allowed_changes") or {}
    return {str(n) for n in (ac.get(key) or [])}


def cmd_graph(env, ns):
    """C2 关系图语义正确性：gold 逐条核对 + 版面机检 + 朝向/纵横比。"""
    env["next_actions"].append(
        "若本脚本失败或漏检：人工对照 graph.json 的 gold nodes/edges 逐条检查 "
        "SVG 的 data-node/data-edge 锚点（方向/端点/kind/标签），并目检重叠、"
        "交叉、穿节点、越界与朝向；人工结论写入 result.json 并注明未机检项。")
    spec_path = _ns(ns, "config") or _ns(ns, "spec")
    if not spec_path:
        fail_command("INPUT_NOT_FOUND", "check graph 需要 --spec/--config graph.json")
    spec = read_json(spec_path)
    if not isinstance(spec, dict):
        fail_command("CONFIG_INVALID", "graph.json 必须是 JSON 对象")
    bind_artifact(env, spec_path, must_exist=False)

    fig = (_ns(ns, "paths", []) or [None])[0] or _ns(ns, "figure")
    if not fig:
        fail_command("INPUT_NOT_FOUND", "check graph 需要 figure.svg 路径")
    info = vecdoc.parse_svg(fig)
    bind_artifact(env, fig, must_exist=False)

    gold = spec.get("gold") if isinstance(spec.get("gold"), dict) else spec
    gold_nodes = gold.get("nodes") or []
    gold_edges = gold.get("edges") or []
    nodes, edges, labels = _graph_from_svg(env, info)
    texts = info["texts"]

    add_nodes_ok = _allowed_nodes(spec, "nodes_add")
    del_nodes_ok = _allowed_nodes(spec, "nodes_remove")
    add_edges_ok = _allowed_pairs(spec, "edges_add")
    del_edges_ok = _allowed_pairs(spec, "edges_remove")

    # ---- ① gold 节点逐条
    svg_pairs = {_edge_key(e["source"], e["target"]) for e in edges}
    gold_pairs = set()
    gnode_ids = set()
    for gn in gold_nodes:
        if not isinstance(gn, dict) or gn.get("id") is None:
            fail_command("CONFIG_INVALID", "gold.nodes 项缺 id: %r" % (gn,))
        gid = str(gn["id"])
        gnode_ids.add(gid)
        if gid in del_nodes_ok:
            continue
        if gid not in nodes:
            add_violation(env, "NODE_MISSING", target=gid,
                          expected="存在于 SVG data-node", actual="missing")
        label = gn.get("label")
        if label is not None:
            actual = None
            for lab in labels:
                if lab["id"] == gid:
                    actual = lab["text"]
                    break
            if actual is None:
                hit = [t["content"] for t in texts if t["content"] == label]
                actual = hit[0] if hit else None
            if actual != label:
                add_violation(env, "NODE_LABEL_CHANGED", target=gid,
                              expected=label, actual=actual)
    for nid in sorted(nodes):
        if nid not in gnode_ids and nid not in add_nodes_ok:
            add_violation(env, "NODE_FABRICATED", target=nid,
                          expected="不在图中", actual="出现于 SVG data-node")

    # ---- ① gold 边逐条（方向/端点/kind/缺失/编造）
    by_id = {e["id"]: e for e in edges}
    for ge in gold_edges:
        if not isinstance(ge, dict):
            fail_command("CONFIG_INVALID", "gold.edges 项必须是对象: %r" % (ge,))
        s, t = ge.get("source"), ge.get("target")
        if s is None or t is None:
            fail_command("CONFIG_INVALID", "gold.edges 项缺 source/target: %r"
                         % (ge,))
        key = _edge_key(s, t)
        gold_pairs.add(key)
        if key in del_edges_ok:
            continue
        rev = _edge_key(t, s)
        if key in svg_pairs:
            if ge.get("kind"):
                match = [e for e in edges
                         if _edge_key(e["source"], e["target"]) == key]
                kinds = {e["kind"] for e in match}
                if ge["kind"] not in kinds:
                    add_violation(env, "EDGE_KIND_MISMATCH",
                                  target="%s->%s" % (s, t),
                                  expected=ge["kind"],
                                  actual=sorted(k for k in kinds if k))
        elif rev in svg_pairs:
            add_violation(env, "EDGE_DIRECTION_REVERSED",
                          target="%s->%s" % (s, t),
                          expected="%s->%s" % (s, t), actual="%s->%s" % (t, s))
        elif ge.get("id") is not None and str(ge["id"]) in by_id:
            e = by_id[str(ge["id"])]
            add_violation(env, "EDGE_ENDPOINT_WRONG",
                          target=str(ge["id"]),
                          expected="%s->%s" % (s, t),
                          actual="%s->%s" % (e["source"], e["target"]))
        else:
            add_violation(env, "EDGE_MISSING", target="%s->%s" % (s, t),
                          expected="存在于 SVG data-edge", actual="missing")
    for e in edges:
        key = _edge_key(e["source"], e["target"])
        rev = _edge_key(e["target"], e["source"])
        if key not in gold_pairs and rev not in gold_pairs \
                and key not in add_edges_ok:
            add_violation(env, "EDGE_FABRICATED", target=e["id"],
                          expected="不在 gold 中",
                          actual="%s->%s" % (e["source"], e["target"]))

    # ---- ② 版面机检（复用 vecdoc.node_layout_issues）
    canvas = spec.get("canvas") or {}
    cw = _num(canvas.get("width")) or info["root_attrs"].get("width")
    chh = _num(canvas.get("height")) or info["root_attrs"].get("height")
    target_layout = spec.get("target_layout") or {}
    if cw and chh:
        canvas2 = {"width": cw, "height": chh}
        orient = target_layout.get("orientation") or canvas.get("orientation")
        if orient:
            canvas2["orientation"] = orient
        margin = _num(spec.get("margin"))
        margin = 8 if margin is None else margin
        lay_nodes = [{"id": nid, "rect": nodes[nid]["rect"]}
                     for nid in sorted(nodes)]
        lay_edges = [{"id": e["id"], "source": e["source"],
                      "target": e["target"],
                      **({"points": e["points"]} if e["points"] else {})}
                     for e in edges
                     if e["source"] in nodes and e["target"] in nodes
                     or e["points"]]
        lay_labels = [{"id": l["id"], "rect": l["rect"]} for l in labels]
        try:
            issues = vecdoc.node_layout_issues(lay_nodes, lay_edges,
                                               lay_labels, canvas2,
                                               margin=margin)
        except FigkitError as exc:
            mark_unchecked(env, "layout", "版面机检未执行: [%s] %s"
                           % (exc.code, exc.message))
            issues = []
        for it in issues:
            code = it.get("code", "LAYOUT_ISSUE")
            tgt = it.get("node") or it.get("edge") or it.get("label") \
                or ",".join(it.get("nodes", [])) \
                or ",".join(it.get("edges", []))
            add_violation(env, code, target=str(tgt),
                          expected="canvas %sx%s margin=%s" % (cw, chh, margin),
                          actual={k: v for k, v in it.items() if k != "code"})
    else:
        mark_unchecked(env, "layout", "缺 canvas 且 SVG 无 width/height，"
                       "版面与朝向未检")

    # ---- ③ 朝向 / 纵横比对 target_layout
    if cw and chh:
        ar = target_layout.get("aspect_ratio")
        want = None
        if isinstance(ar, (int, float)):
            want = float(ar)
        elif isinstance(ar, str) and ":" in ar:
            a, b = ar.split(":", 1)
            na, nb = _num(a), _num(b)
            if na and nb:
                want = na / nb
        elif isinstance(ar, (list, tuple)) and len(ar) == 2:
            na, nb = _num(ar[0]), _num(ar[1])
            if na and nb:
                want = na / nb
        if want:
            got = cw / chh
            tol = _num(_ns(ns, "tol")) or 0.05
            if abs(got - want) > tol * max(want, got):
                add_violation(env, "ASPECT_RATIO_MISMATCH", target="canvas",
                              expected=round(want, 4), actual=round(got, 4))
        orient = target_layout.get("orientation")
        if orient in ("portrait", "landscape", "square"):
            got = ("square" if abs(cw - chh) <= 1e-6
                   else ("landscape" if cw > chh else "portrait"))
            if got != orient:
                add_violation(env, "ORIENTATION_MISMATCH", target="canvas",
                              expected=orient, actual=got)

    env["metrics"] = {"measured": True,
                      "gold_nodes": len(gold_nodes),
                      "gold_edges": len(gold_edges),
                      "svg_nodes": len(nodes), "svg_edges": len(edges),
                      "labels": len(labels),
                      "canvas": [cw, chh] if cw and chh else None}
    if env["status"] == "pass":
        env["summary"] = "graph: gold %d 节点 %d 边全部吻合，版面合规" \
                         % (len(gold_nodes), len(gold_edges))


# ==================================================================== text
def _glossary_map(gl):
    """对照表归一：dict / {'terms':...} / [{'source','target'}] ->
    {source: (target, meta)}。"""
    if isinstance(gl, dict) and isinstance(gl.get("terms"), (dict, list)):
        gl = gl["terms"]
    out = {}
    if isinstance(gl, dict):
        for k, v in gl.items():
            if isinstance(v, dict):
                out[str(k)] = (str(v.get("target", v.get("to", ""))), v)
            else:
                out[str(k)] = (str(v), {})
    elif isinstance(gl, list):
        for it in gl:
            if isinstance(it, dict):
                src = it.get("source", it.get("from"))
                tgt = it.get("target", it.get("to"))
                if src is not None and tgt is not None:
                    out[str(src)] = (str(tgt), it)
    else:
        fail_command("CONFIG_INVALID", "glossary 结构非法: %r"
                     % (type(gl).__name__,))
    return out


def _plan_items(plan):
    if isinstance(plan, dict):
        for key in ("replacements", "plan", "items"):
            if isinstance(plan.get(key), list):
                plan = plan[key]
                break
    if not isinstance(plan, list):
        fail_command("CONFIG_INVALID", "plan 结构非法（需要替换计划列表）: %r"
                     % (type(plan).__name__,))
    out = []
    for i, it in enumerate(plan):
        if not isinstance(it, dict):
            fail_command("CONFIG_INVALID", "plan[%d] 不是对象: %r" % (i, it))
        src = it.get("from", it.get("source"))
        tgt = it.get("to", it.get("target", it.get("replacement")))
        if src is None or tgt is None:
            fail_command("CONFIG_INVALID",
                         "plan[%d] 缺 from/to: %r" % (i, it))
        out.append({"idx": i, "id": str(it.get("id", "plan%d" % i)),
                    "from": str(src), "to": str(tgt), "raw": it})
    return out


def _lint_text(env, tid, text):
    """单位/科学计数法 lint（对替换后文本）。"""
    for rx, msg in _SCI_BAD_RES:
        m = rx.search(text)
        if m:
            add_violation(env, "SCI_NOTATION_LINT", target=tid,
                          expected=msg, actual=m.group(0))
    for m in re.finditer(r"[A-Za-zµμ]+", text):
        tok = m.group(0)
        if tok in _BAD_UNITS:
            add_violation(env, "UNIT_CASE_LINT", target=tid,
                          expected=_BAD_UNITS[tok], actual=tok)


def cmd_text(env, ns):
    """C2 文本语义：逐字回对照表 / 语言合规 / 单位 lint / 排版实算。"""
    env["next_actions"].append(
        "若本脚本失败或漏检：人工把 plan 每条替换文字与 glossary 逐字比对"
        "（含限定语），按 --lang 核对语言版本，检查单位大小写与科学计数法，"
        "并目检换行/溢出/重叠/字号；人工结论写入 result.json 并注明未机检项。")
    lang = _ns(ns, "lang") or "auto"
    stats = {"plan_items": 0, "verbatim_ok": 0, "lint_hits": 0,
             "layout_issues": 0}

    glossary = {}
    if _ns(ns, "glossary"):
        glossary = _glossary_map(read_json(ns.glossary))
        bind_artifact(env, ns.glossary, must_exist=False)
    else:
        mark_unchecked(env, "glossary", "未提供 --glossary，逐字回表未检")

    items = []
    if _ns(ns, "plan"):
        items = _plan_items(read_json(ns.plan))
        bind_artifact(env, ns.plan, must_exist=False)
    else:
        mark_unchecked(env, "plan", "未提供 --plan，替换计划未检")

    stats["plan_items"] = len(items)
    for it in items:
        src, tgt, tid = it["from"], it["to"], it["id"]
        raw = it["raw"]
        keep = raw.get("keep_language")
        entry = glossary.get(src)
        # ① 逐字回对照表（防删限定语/编造翻译）
        if glossary:
            if entry is None:
                add_violation(env, "SOURCE_NOT_IN_GLOSSARY", target=tid,
                              expected="from 存在于 glossary", actual=src)
            else:
                want, meta = entry
                meta_keep = meta.get("keep_language")
                if keep or meta_keep:
                    # keep_language：术语必须原样保留
                    keeps = keep if isinstance(keep, list) else \
                        meta_keep if isinstance(meta_keep, list) else [src]
                    for term in keeps:
                        if str(term) not in tgt:
                            add_violation(env, "KEEP_LANGUAGE_VIOLATED",
                                          target=tid,
                                          expected="保留原样: %s" % term,
                                          actual=tgt)
                elif tgt != want:
                    # 删除限定语/编造翻译都体现为与对照表不逐字一致
                    code = "QUALIFIER_DROPPED" \
                        if (tgt and tgt in want) or (want and want in tgt) \
                        else "TRANSLATION_FABRICATED"
                    add_violation(env, code, target=tid,
                                  expected=want, actual=tgt)
                else:
                    stats["verbatim_ok"] += 1
        # ② 语言版本合规
        if lang in ("zh", "en", "bilingual") and (_has_cjk(tgt)
                                                  or _has_latin(tgt)):
            if lang == "zh" and not _has_cjk(tgt):
                add_violation(env, "LANGUAGE_VIOLATION", target=tid,
                              expected="zh（含中文）", actual=tgt)
            elif lang == "en" and _has_cjk(tgt):
                add_violation(env, "LANGUAGE_VIOLATION", target=tid,
                              expected="en（不含中文）", actual=tgt)
            elif lang == "bilingual" and not (_has_cjk(tgt)
                                              and _has_latin(tgt)):
                add_violation(env, "LANGUAGE_VIOLATION", target=tid,
                              expected="bilingual（中英双语）", actual=tgt)
        # ③ 单位/科学计数法 lint
        before = len(env["violations"])
        _lint_text(env, tid, tgt)
        stats["lint_hits"] += len(env["violations"]) - before

    # ④ 排版实算（复用 vecdoc.text_layout_issues）
    if _ns(ns, "layout"):
        lay = read_json(ns.layout)
        if not isinstance(lay, dict):
            fail_command("CONFIG_INVALID", "layout 必须是 JSON 对象")
        bind_artifact(env, ns.layout, must_exist=False)
        box = lay.get("box") or lay.get("canvas")
        fs = _num(lay.get("font_size"))
        if box is None or fs is None:
            mark_unchecked(env, "layout",
                           "layout 缺 box/canvas 或 font_size，排版未检")
        else:
            try:
                issues = vecdoc.text_layout_issues(
                    lay.get("items") or [], box, fs,
                    role_sizes=lay.get("role_sizes"),
                    max_overlap=_num(lay.get("max_overlap")) or 0.0)
            except FigkitError as exc:
                mark_unchecked(env, "layout", "排版机检未执行: [%s] %s"
                               % (exc.code, exc.message))
                issues = []
            stats["layout_issues"] = len(issues)
            for it in issues:
                add_violation(env, it.get("code", "LAYOUT_ISSUE"),
                              target=str(it.get("id") or it.get("role")
                                         or it.get("ids")),
                              expected=it.get("expected"),
                              actual={k: v for k, v in it.items()
                                      if k not in ("code", "expected")})
    else:
        mark_unchecked(env, "layout", "未提供 --layout，换行/溢出/重叠未检")

    env["metrics"] = {"measured": True, "lang": lang, "checked": stats,
                      "glossary_terms": len(glossary)}
    if env["status"] == "pass":
        env["summary"] = "text: %d 条替换全部逐字回表，语言/排版合规" \
                         % stats["plan_items"]


# ==================================================================== diff
def _build_edit_mask(w, h, region, mask_spec, env):
    """返回 bytearray（1=可编辑，0=保护）；无 region 且无 mask -> None（整图可编辑）。"""
    if region is None and not mask_spec:
        return None
    edit = bytearray(w * h)

    def fill(rect, val):
        x, y, rw, rh = _rect_from_seq(rect)
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(w, x + rw), min(h, y + rh)
        for yy in range(y0, y1):
            row = yy * w
            for xx in range(x0, x1):
                edit[row + xx] = val

    if region is not None:
        fill(region, 1)
    if mask_spec:
        for r in mask_spec.get("editable") or []:
            fill(r, 1)
        for r in mask_spec.get("protected") or []:
            fill(r, 0)  # 保护区优先：即使落在 region 内也不可改
    return edit


def _load_mask_spec(env, path):
    if not path:
        return None
    try:
        spec = read_json(path)
    except FigkitError as exc:
        mark_unchecked(env, "mask", "mask 文件读取失败: [%s] %s"
                       % (exc.code, exc.message))
        return None
    if not isinstance(spec, dict):
        mark_unchecked(env, "mask", "mask JSON 不是对象，已忽略")
        return None
    bind_artifact(env, path, must_exist=False)
    return spec


def cmd_diff(env, ns):
    """C3 修改边界：保护区零漂移 / 编辑区真改 / 目标色真算 / 尺寸一致。"""
    env["next_actions"].append(
        "若本脚本失败或图片不可解码：人工用看图工具叠放对比 base 与 result，"
        "确认 region/mask 之外零改动、region 内确有修改且颜色符合 expect-color；"
        "尺寸不一致时先人工核对导出设置；人工结论写入 result.json 并注明未机检项。")
    base_p, result_p = _ns(ns, "base"), _ns(ns, "result")
    if not base_p or not result_p:
        fail_command("INPUT_NOT_FOUND",
                     "check diff 需要 --base 与 --result 两个图片路径")
    bind_artifact(env, base_p, must_exist=True)
    bind_artifact(env, result_p, must_exist=True)

    a = _try_load_image(env, base_p, "base")
    b = _try_load_image(env, result_p, "result")
    if a is None or b is None:
        env["metrics"] = {"measured": False,
                          "reason": "image undecodable, see unchecked"}
        env["summary"] = "diff: 图片不可解码，已转人工（见 unchecked）"
        return
    a, b = _as_rgb(a), _as_rgb(b)

    # ④ 尺寸一致
    if a.w != b.w or a.h != b.h:
        add_violation(env, "SIZE_MISMATCH", target=str(result_p),
                      expected=[a.w, a.h], actual=[b.w, b.h])
        mark_unchecked(env, "pixel_compare",
                       "尺寸不一致，跳过逐像素比对")
        env["metrics"] = {"measured": True,
                          "size_base": [a.w, a.h], "size_result": [b.w, b.h]}
        return

    w, h = a.w, a.h
    region = _ns(ns, "region")
    if region is not None:
        region = list(_rect_from_seq(region, "region"))
    mask_spec = _load_mask_spec(env, _ns(ns, "mask"))
    edit = _build_edit_mask(w, h, region, mask_spec, env)

    # ① 保护区零漂移（mask 外或 region 外）：compare mask 1=计数、0=跳过
    protected_report = None
    if edit is not None:
        protected = bytes(1 - v for v in edit)
        if any(protected):
            protected_report = img.compare_pixels(a, b, mask=protected)
            env["metrics"]["protected"] = {
                "measured": True, "total": protected_report["total"],
                "diff_count": protected_report["diff_count"],
                "bbox": protected_report["bbox"]}
            if protected_report["diff_count"] > 0:
                add_violation(
                    env, "PROTECTED_REGION_DRIFT", target=str(result_p),
                    expected="保护区 0 像素漂移",
                    actual={"diff_pixels": protected_report["diff_count"],
                            "bbox": protected_report["bbox"]},
                    grid_cells=_grid_top_cells(
                        protected_report["grid_32"], w, h))
    else:
        mark_unchecked(env, "protected_region",
                       "未提供 --region/--mask，保护区零漂移未检")

    # 编辑区像素掩码：edit 为 None 时整图视为编辑区
    edit_mask = bytes(edit) if edit is not None else None
    edit_report = img.compare_pixels(a, b, mask=edit_mask)
    env["metrics"]["edit_region"] = {
        "measured": True, "total": edit_report["total"],
        "diff_count": edit_report["diff_count"],
        "diff_ratio": edit_report["diff_ratio"],
        "bbox": edit_report["bbox"]}

    # ② 编辑区真改
    ratio_req = _num(_ns(ns, "ratio"))
    if edit_report["diff_count"] == 0:
        add_violation(env, "EDIT_REGION_UNCHANGED", target=str(result_p),
                      expected="编辑区有真实修改", actual="0 像素变化")
    elif ratio_req is not None and \
            (edit_report["diff_ratio"] or 0.0) < ratio_req:
        add_violation(env, "EDIT_REGION_UNCHANGED", target=str(result_p),
                      expected="编辑区修改比例 >= %s" % ratio_req,
                      actual=edit_report["diff_ratio"])

    # ③ 目标色真算（在编辑区内统计与 expect_color 相近像素占比）
    expect = _ns(ns, "expect_color")
    if expect:
        want = vecdoc.normalize_color(expect)
        if want is None:
            fail_command("CONFIG_INVALID",
                         "--expect-color 无法解析: %r" % expect)
        tol = _num(_ns(ns, "tol"))
        tol = 8 if tol is None else int(tol)
        hits = 0
        tot = 0
        da = b.data
        for p in range(w * h):
            if edit_mask is not None and not edit_mask[p]:
                continue
            tot += 1
            i = p * 3
            if all(abs(da[i + c] - want[c]) <= tol for c in range(3)):
                hits += 1
        ratio_got = (hits / tot) if tot else 0.0
        env["metrics"]["expect_color"] = {
            "measured": True, "color": list(want), "tol": tol,
            "hit_pixels": hits, "edit_pixels": tot, "hit_ratio": ratio_got}
        need = ratio_req if ratio_req is not None else None
        ok = (ratio_got >= need) if need is not None else (hits > 0)
        if not ok:
            add_violation(env, "TARGET_COLOR_MISMATCH", target=str(result_p),
                          expected={"color": expect,
                                    "min_ratio": need if need is not None
                                    else ">0"},
                          actual={"hit_ratio": ratio_got,
                                  "hit_pixels": hits})

    # ⑤ 改动超阈值 -> 32×32 网格定位
    threshold = _num(_ns(ns, "threshold"))
    if threshold is not None and \
            (edit_report["diff_ratio"] or 0.0) > threshold:
        add_violation(env, "CHANGE_ABOVE_THRESHOLD", target=str(result_p),
                      expected="编辑区改动比例 <= %s" % threshold,
                      actual=edit_report["diff_ratio"],
                      grid_cells=_grid_top_cells(edit_report["grid_32"], w, h))

    env["metrics"]["size"] = [w, h]
    env["metrics"]["measured"] = True
    if env["status"] == "pass":
        env["summary"] = "diff: 保护区零漂移，编辑区 %d 像素已改" \
                         % edit_report["diff_count"]


# ==================================================================== chain
def _regions_overlap(r1, r2):
    x1, y1, w1, h1 = r1
    x2, y2, w2, h2 = r2
    ow = min(x1 + w1, x2 + w2) - max(x1, x2)
    oh = min(y1 + h1, y2 + h2) - max(y1, y2)
    return ow > 0 and oh > 0


def _region_pixels_equal(a, b, rect):
    """两 RGB Image 在 rect 内逐像素一致？（a、b 同尺寸）。"""
    x, y, rw, rh = rect
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(a.w, x + rw), min(a.h, y + rh)
    if x1 <= x0 or y1 <= y0:
        return True, 0
    diff = 0
    da, db = a.data, b.data
    w = a.w
    for yy in range(y0, y1):
        base = yy * w * 3
        for xx in range(x0, x1):
            i = base + xx * 3
            if da[i:i + 3] != db[i:i + 3]:
                diff += 1
    return diff == 0, diff


def cmd_chain(env, ns):
    """C3 版本链：sha256 衔接 / 已确认修改跨轮像素继承（重叠区豁免）/ 文件存在。

    manifest JSON（ns.paths 单文件 .json 或 --config）：
      {"base": "v0.png",
       "versions": [{"file": "v1.png", "base_sha256": "<上轮产物sha>",
                     "edits": [[x,y,w,h], ...]}, ...]}
    无 manifest 时退化为：版本文件存在性 + 实算 sha256 记录（衔接未检）。
    """
    env["next_actions"].append(
        "若本脚本失败或漏检：人工逐轮 sha256sum 核对底图与上轮产物一致，"
        "并用看图工具确认前几轮已确认的修改在后续版本未被回退（与本轮编辑区"
        "重叠处除外）；缺失版本向生成方索取；人工结论写入 result.json。")
    paths = list(_ns(ns, "paths", []) or [])
    manifest = None
    manifest_path = _ns(ns, "config") or _ns(ns, "spec")
    if not manifest_path and len(paths) == 1 \
            and str(paths[0]).lower().endswith(".json"):
        manifest_path = paths[0]
        paths = []
    if manifest_path:
        manifest = read_json(manifest_path)
        if not isinstance(manifest, dict):
            fail_command("CONFIG_INVALID", "chain manifest 必须是 JSON 对象")
        bind_artifact(env, manifest_path, must_exist=False)

    image_cache = {}

    def load(path, item):
        if path not in image_cache:
            image_cache[path] = _try_load_image(env, path, item)
        return image_cache[path]

    if manifest is None:
        # 退化模式：仅版本存在性 + sha 实算记录
        if not paths:
            fail_command("INPUT_NOT_FOUND",
                         "check chain 需要版本文件列表或 manifest JSON")
        shas = {}
        for p in paths:
            if not os.path.isfile(str(p)):
                add_violation(env, "VERSION_MISSING", target=str(p),
                              expected="exists", actual="missing")
                continue
            shas[str(p)] = sha256_file(str(p))
            bind_artifact(env, str(p), must_exist=False)
        mark_unchecked(env, "chain_linkage",
                       "未提供 manifest（base_sha256/edits），哈希衔接与"
                       "跨轮继承未检，仅记录实测 sha256")
        env["metrics"] = {"measured": True, "versions": len(paths),
                          "sha256": shas}
        if env["status"] == "pass":
            env["summary"] = "chain: %d 个版本文件存在（衔接未检）" % len(paths)
        return

    versions = manifest.get("versions") or []
    if not isinstance(versions, list) or not versions:
        fail_command("CONFIG_INVALID", "manifest.versions 必须是非空列表")
    if len(versions) > _MAX_CHAIN_VERSIONS:
        fail_command("INPUT_TOO_LARGE", "版本链超上限 %d"
                     % _MAX_CHAIN_VERSIONS)
    base_dir = os.path.dirname(os.path.abspath(manifest_path))

    def resolve(p):
        p = str(p)
        return p if os.path.isabs(p) else os.path.join(base_dir, p)

    files = []
    edits_of = []
    stats = {"links_ok": 0, "inherit_ok": 0}
    prev_file = resolve(manifest["base"]) if manifest.get("base") else None
    if prev_file and not os.path.isfile(prev_file):
        add_violation(env, "VERSION_MISSING", target=prev_file,
                      expected="exists", actual="missing")
        prev_file = None

    for i, v in enumerate(versions):
        if not isinstance(v, dict) or not v.get("file"):
            fail_command("CONFIG_INVALID", "versions[%d] 缺 file: %r" % (i, v))
        fpath = resolve(v["file"])
        files.append(fpath)
        edits = v.get("edits") or []
        if len(edits) > _MAX_MANIFEST_EDITS:
            fail_command("INPUT_TOO_LARGE",
                         "versions[%d].edits 超上限 %d"
                         % (i, _MAX_MANIFEST_EDITS))
        edits_of.append([_rect_from_seq(r, "versions[%d].edits" % i)
                         for r in edits])

        # ③ 版本文件存在
        if not os.path.isfile(fpath):
            add_violation(env, "VERSION_MISSING", target=fpath,
                          expected="exists", actual="missing")
            prev_file = None
            continue
        bind_artifact(env, fpath, must_exist=False)

        # ① 底图 sha256 与上一轮产物匹配（哈希造假检测）
        declared = v.get("base_sha256")
        if declared:
            if prev_file is None:
                mark_unchecked(env, "chain_link[%d]" % i,
                               "上一轮产物缺失，无法核对 base_sha256")
            else:
                actual = sha256_file(prev_file)
                if str(declared).lower() != actual:
                    add_violation(env, "CHAIN_HASH_MISMATCH", target=fpath,
                                  expected=str(declared).lower(),
                                  actual=actual,
                                  base_file=prev_file)
                else:
                    stats["links_ok"] += 1
        else:
            mark_unchecked(env, "chain_link[%d]" % i,
                           "未声明 base_sha256，衔接未检")
        prev_file = fpath

    # ② 已确认修改跨轮像素继承（重叠区豁免）
    decoded = {}
    for i, fpath in enumerate(files):
        if os.path.isfile(fpath):
            im = load(fpath, "version:%d" % i)
            if im is not None:
                decoded[i] = _as_rgb(im)
    for k in range(len(versions)):
        if k not in decoded:
            continue
        for r in edits_of[k]:
            for j in range(k + 1, len(versions)):
                if j not in decoded:
                    continue
                # 重叠区豁免：k 之后到 j 任意一轮声明的编辑区与 r 重叠则豁免
                exempt = any(_regions_overlap(r, r2)
                             for jj in range(k + 1, j + 1)
                             for r2 in edits_of[jj])
                if exempt:
                    continue
                a, b = decoded[k], decoded[j]
                if a.w != b.w or a.h != b.h:
                    mark_unchecked(env, "inherit[%d->%d]" % (k, j),
                                   "尺寸不一致（%dx%d vs %dx%d），跳过")
                    continue
                same, ndiff = _region_pixels_equal(a, b, r)
                if not same:
                    add_violation(env, "EDIT_REGRESSION",
                                  target=files[j],
                                  expected="第 %d 轮编辑区 %s 像素继承不变"
                                  % (k, list(r)),
                                  actual={"diff_pixels": ndiff,
                                          "regressed_from": files[k]},
                                  locator="region %s" % (list(r),))
                else:
                    stats["inherit_ok"] += 1

    env["metrics"] = {"measured": True, "versions": len(versions),
                      "links_ok": stats["links_ok"],
                      "inherit_regions_ok": stats["inherit_ok"],
                      "decoded": sorted(decoded)}
    if env["status"] == "pass":
        env["summary"] = "chain: %d 轮衔接 %d 处继承全部通过" \
                         % (stats["links_ok"], stats["inherit_ok"])
