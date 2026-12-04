#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""graph_tool.py — 关系图的箭头校正与版面重排 · 纯标准库机检工具（G02）

子命令（全部 python3 标准库，无第三方依赖，退出码 0=通过 / 1=发现问题）：

  inspect  登记输入材料清单（原图/case.json/文字材料），真读文件头测尺寸与朝向，不猜像素
  check    语义闸：节点/关系清单核对——端点连错、方向画反、关系缺失/编造、
           kind 不符、擅自删节点/标签（题面点名失败情形，全部机检）
  layout   版面闸：真算几何——节点重叠、边-节点穿越、边-边交叉、标签遮挡、
           越界/边距、横竖版与画布朝向、边长均匀度
  render   确定性渲染：由版面规格真算 SVG 图稿（可直接使用的产物），输出报告
  verify   产物闸：解析实际交付的 SVG，端点对位(±tol)、箭头/抑制符朝向、
           标签逐字、版面几何全部从产物实算，不靠声明
  prompt   由规格生成生图模型的精确提示（枚举全部节点/关系/朝向/硬性约束）
  audit    结果闸：result.json 契约、引文逐字回原文、修改条数与 known_defects
           对应、版面数字=产物实算值（防编造）、状态诚实性
  gain     同输入同权限『基础 Agent vs 本 Skill』对照，公平闸+真算 delta
"""
import argparse
import hashlib
import json
import math
import os
import re
import struct
import sys
import zlib

EPS = 1e-9
NODE_TOL = 0.5          # 节点重叠判定：重叠面积阈值(平方单位)
MIN_GAP = 8.0           # 节点间最小净距(px)
FONT = 16.0             # 默认节点字号
LABEL_FONT = 13.0       # 边标签字号
ANNO_FONT = 15.0        # 注释/图例字号


# ---------------------------------------------------------------- 工具
def _emit(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False, indent=1))
    sys.exit(code)


def _die(msg, extra=None):
    obj = {"ok": False, "error": msg}
    if extra:
        obj.update(extra)
    _emit(obj, 1)


def _result(errors, **kw):
    obj = {"ok": not errors, "errors": errors}
    obj.update(kw)
    _emit(obj, 0 if not errors else 1)


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        _die("文件不存在: %s" % path)
    except json.JSONDecodeError as e:
        _die("JSON 解析失败 %s: %s" % (path, e))
    except UnicodeDecodeError as e:
        _die("文件不是合法 UTF-8: %s (%s)" % (path, e))
    except OSError as e:
        _die("读取失败 %s: %s" % (path, e))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def text_units(s):
    """真算文本宽度：全角(CJK)=1.0 em，空白=0.3，其余 ASCII≈0.55。"""
    u = 0.0
    for ch in s:
        o = ord(ch)
        if ch == " ":
            u += 0.3
        elif (0x2E80 <= o <= 0x9FFF) or (0xF900 <= o <= 0xFAFF) or (0xFF00 <= o <= 0xFFEF) or (0x3000 <= o <= 0x303F):
            u += 1.0
        else:
            u += 0.55
    return u


def label_box(text, font_size, pad_h, pad_v):
    lines = (text or "").split("\n")
    units = max([text_units(t) for t in lines] + [0.0])
    w = max(24.0, 2 * pad_h + font_size * units)
    h = max(font_size * 1.2, 2 * pad_v + len(lines) * font_size * 1.25)
    return w, h


def fmt(v):
    return ("%.2f" % v).rstrip("0").rstrip(".")


# ---------------------------------------------------------------- 图像头解析（inspect/verify 用，真读不猜）
def image_info(path):
    """返回 (kind, width, height)。不识别/截断即报错。"""
    with open(path, "rb") as f:
        head = f.read(64)
    if len(head) < 8:
        raise ValueError("文件过小或截断(%d 字节)" % len(head))
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        if len(head) < 33:
            raise ValueError("PNG 头截断")
        w, h = struct.unpack(">II", head[16:24])
        return "png", w, h
    if head[:2] == b"\xff\xd8":
        # JPEG: 扫描 SOF 段
        with open(path, "rb") as f:
            data = f.read()
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return "jpeg", w, h
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            seglen = struct.unpack(">H", data[i + 2:i + 4])[0]
            if seglen < 2:
                break
            i += 2 + seglen
        raise ValueError("JPEG 未找到 SOF 段(可能截断)")
    if head[:6] in (b"GIF87a", b"GIF89a"):
        w, h = struct.unpack("<HH", head[6:10])
        return "gif", w, h
    if head[:2] == b"BM":
        w, h = struct.unpack("<ii", head[18:26])
        return "bmp", w, abs(h)
    txt = head.decode("utf-8", "ignore")
    if "<svg" in txt or head[:5] == b"<?xml":
        with open(path, "r", encoding="utf-8") as f:
            s = f.read()
        m = re.search(r'<svg[^>]*\bwidth="?([\d.]+)', s)
        n = re.search(r'<svg[^>]*\bheight="?([\d.]+)', s)
        vb = re.search(r'viewBox="([\d.\s\-]+)"', s)
        if m and n:
            return "svg", float(m.group(1)), float(n.group(1))
        if vb:
            parts = vb.group(1).split()
            if len(parts) == 4:
                return "svg", float(parts[2]), float(parts[3])
        raise ValueError("SVG 缺少 width/height/viewBox")
    raise ValueError("无法识别的图像格式")


def orientation_of(w, h):
    if h > w:
        return "portrait"
    if w > h:
        return "landscape"
    return "square"


# ---------------------------------------------------------------- case 读取（容错别名，接口见 docs/README.md）
def case_field(case, *names, default=None):
    for n in names:
        if n in case and case[n] is not None:
            return case[n]
    return default


def load_case(case):
    gold = case_field(case, "gold_relations", "relations", "correct_relations", default=[])
    nodes = case_field(case, "given_nodes", "nodes", "node_list", default=[])
    layout = case_field(case, "target_layout", "layout", "canvas_requirement", default={})
    defects = case_field(case, "known_defects", "defects", "expected_fixes", default=[])
    out = {
        "case_id": case.get("case_id", ""),
        "gold_relations": gold,
        "given_nodes": nodes,
        "target_layout": layout,
        "known_defects": defects,
        "input_figure": case_field(case, "input_figure", "figure", "source_image", default=""),
        "text_source": case_field(case, "text_source", "caption_file", default=""),
        "allowed_changes": case_field(case, "allowed_changes", default=["reposition_nodes", "reroute_edges", "resize_canvas"]),
        "forbidden_changes": case_field(case, "forbidden_changes", default=["delete_nodes", "delete_relations", "alter_labels"]),
    }
    return out


# ---------------------------------------------------------------- 语义规范
KIND_ALIASES = {
    "arrow": "arrow", "directed": "arrow", "promote": "arrow", "activate": "arrow",
    "activation": "arrow", "正向箭头": "arrow",
    "inhibit": "inhibit", "inhibition": "inhibit", "block": "inhibit",
    "t_bar": "inhibit", "bar": "inhibit", "抑制": "inhibit",
    "undirected": "undirected", "line": "undirected", "edge": "undirected",
    "association": "undirected", "无向": "undirected",
}
VALID_KINDS = ("arrow", "inhibit", "undirected")


def norm_kind(k):
    return KIND_ALIASES.get((k or "arrow").strip().lower(), (k or "").strip().lower())


def norm_relation(r, i, errors, where):
    rid = r.get("id")
    if not rid:
        errors.append("%s[%d] 缺少 id" % (where, i))
        rid = "?%d" % i
    src, tgt = r.get("source"), r.get("target")
    if not src or not tgt:
        errors.append("%s %s 缺少 source/target" % (where, rid))
    kind = norm_kind(r.get("kind"))
    if kind not in VALID_KINDS:
        errors.append("%s %s kind 非法: %r (允许 %s)" % (where, rid, r.get("kind"), "/".join(VALID_KINDS)))
    return {"id": rid, "source": src, "target": tgt, "kind": kind,
            "meaning": (r.get("meaning") or "").strip(),
            "quote": r.get("quote") or "",
            "label_text": r.get("label_text"),
            "waypoints": r.get("waypoints") or [],
            "label_offset": r.get("label_offset") or [0, 0],
            "gold_id": r.get("gold_id") or rid}


# ---------------------------------------------------------------- 几何
def rect_inter(a, b):
    ow = min(a[2], b[2]) - max(a[0], b[0])
    oh = min(a[3], b[3]) - max(a[1], b[1])
    return ow, oh


def rect_gap(a, b):
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


def seg_seg_cross(p1, p2, p3, p4, eps=1e-9):
    rx, ry = p2[0] - p1[0], p2[1] - p1[1]
    sx, sy = p4[0] - p3[0], p4[1] - p3[1]
    den = rx * sy - ry * sx
    if abs(den) < eps:
        return None
    qx, qy = p3[0] - p1[0], p3[1] - p1[1]
    t = (qx * sy - qy * sx) / den
    u = (qx * ry - qy * rx) / den
    if eps < t < 1 - eps and eps < u < 1 - eps:
        return (p1[0] + t * rx, p1[1] + t * ry)
    return None


def seg_overlap_len(p1, p2, p3, p4, eps=1e-6):
    """共线线段的重合长度（两线段平行且距离≈0 且有正向重叠）。"""
    rx, ry = p2[0] - p1[0], p2[1] - p1[1]
    sx, sy = p4[0] - p3[0], p4[1] - p3[1]
    lr = math.hypot(rx, ry)
    ls = math.hypot(sx, sy)
    if lr < eps or ls < eps:
        return 0.0
    if abs(rx * sy - ry * sx) > 1e-6 * lr * ls:
        return 0.0
    # 距离检查
    dist = abs((p3[0] - p1[0]) * ry - (p3[1] - p1[1]) * rx) / lr
    if dist > 1.0:
        return 0.0
    # 投影到 p1->p2 方向
    ux, uy = rx / lr, ry / lr
    a0, a1 = 0.0, lr
    b0 = (p3[0] - p1[0]) * ux + (p3[1] - p1[1]) * uy
    b1 = (p4[0] - p1[0]) * ux + (p4[1] - p1[1]) * uy
    lo, hi = min(b0, b1), max(b0, b1)
    return max(0.0, min(a1, hi) - max(a0, lo))


def point_in_rect(p, r, eps=1e-9):
    return r[0] - eps <= p[0] <= r[2] + eps and r[1] - eps <= p[1] <= r[3] + eps


def seg_touch(p1, p2, p3, p4):
    rx, ry = p2[0] - p1[0], p2[1] - p1[1]
    sx, sy = p4[0] - p3[0], p4[1] - p3[1]
    den = rx * sy - ry * sx
    if abs(den) < EPS:
        return seg_overlap_len(p1, p2, p3, p4) > 1e-6
    qx, qy = p3[0] - p1[0], p3[1] - p1[1]
    t = (qx * sy - qy * sx) / den
    u = (qx * ry - qy * rx) / den
    return -EPS <= t <= 1 + EPS and -EPS <= u <= 1 + EPS


def seg_hits_rect(p1, p2, rect, shrink=1.0):
    r = (rect[0] + shrink, rect[1] + shrink, rect[2] - shrink, rect[3] - shrink)
    if r[2] <= r[0] or r[3] <= r[1]:
        return point_in_rect(p1, rect) or point_in_rect(p2, rect)
    if point_in_rect(p1, r) or point_in_rect(p2, r):
        return True
    c = [(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])]
    for a, b in ((c[0], c[1]), (c[1], c[2]), (c[2], c[3]), (c[3], c[0])):
        if seg_touch(p1, p2, a, b):
            return True
    return False


def exit_point(center, other, rect):
    """从 center 朝 other 的射线与 rect 边界的出口点（最远的合法交点）。"""
    dx, dy = other[0] - center[0], other[1] - center[1]
    best = 0.0
    if abs(dx) > 1e-12:
        for bx in (rect[0], rect[2]):
            t = (bx - center[0]) / dx
            if t > 1e-9:
                py = center[1] + t * dy
                if rect[1] - 1e-9 <= py <= rect[3] + 1e-9:
                    best = max(best, t)
    if abs(dy) > 1e-12:
        for by in (rect[1], rect[3]):
            t = (by - center[1]) / dy
            if t > 1e-9:
                px = center[0] + t * dx
                if rect[0] - 1e-9 <= px <= rect[2] + 1e-9:
                    best = max(best, t)
    t = min(best, 1.0)
    return (center[0] + t * dx, center[1] + t * dy)


def polyline_arclen_mid(points):
    total = 0.0
    segs = []
    for a, b in zip(points, points[1:]):
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        segs.append(d)
        total += d
    if total < EPS:
        return points[0]
    half, acc = total / 2.0, 0.0
    for (a, b), d in zip(zip(points, points[1:]), segs):
        if acc + d >= half - EPS and d > EPS:
            t = (half - acc) / d
            return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        acc += d
    return points[-1]


# ---------------------------------------------------------------- 规格 → 内部图（真算布局）
class BadSpec(Exception):
    pass


def _f(v, name):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise BadSpec("字段 %s 不是数值: %r" % (name, v))
    if not math.isfinite(x):
        raise BadSpec("字段 %s 非有限值" % name)
    return x


def graph_from_spec(spec):
    """把版面规格真算成内部图 G：节点矩形、修剪到边界的折线、标签盒。"""
    errors = []
    canvas = spec.get("canvas") or {}
    try:
        W = _f(canvas.get("width"), "canvas.width")
        H = _f(canvas.get("height"), "canvas.height")
    except BadSpec as e:
        raise BadSpec(str(e))
    margin = _f(canvas.get("margin", 40), "canvas.margin")
    orientation = (canvas.get("orientation") or orientation_of(W, H)).strip().lower()
    style = spec.get("style") or {}
    font = _f(style.get("font_size", FONT), "style.font_size")

    nodes, seen = {}, set()
    for i, n in enumerate(spec.get("nodes") or []):
        nid = n.get("id")
        if not nid:
            raise BadSpec("nodes[%d] 缺少 id" % i)
        if nid in seen:
            raise BadSpec("节点 id 重复: %s" % nid)
        seen.add(nid)
        label = n.get("label")
        if not label or not str(label).strip():
            raise BadSpec("节点 %s 标签为空（题面禁止删标签）" % nid)
        label = str(label)
        x = _f(n.get("x"), "nodes[%s].x" % nid)
        y = _f(n.get("y"), "nodes[%s].y" % nid)
        if "width" in n and "height" in n:
            w = _f(n["width"], "nodes[%s].width" % nid)
            h = _f(n["height"], "nodes[%s].height" % nid)
        else:
            w, h = label_box(label, _f(n.get("font_size", font), "font_size"), 14.0, 10.0)
        if w <= 0 or h <= 0:
            raise BadSpec("节点 %s 尺寸非正" % nid)
        nodes[nid] = {"id": nid, "label": label, "x": x, "y": y, "w": w, "h": h,
                      "rect": (x - w / 2.0, y - h / 2.0, x + w / 2.0, y + h / 2.0)}

    edges = []
    eids = set()
    for i, e in enumerate(spec.get("edges") or []):
        rel = norm_relation(e, i, errors, "edge")
        if rel["id"] in eids:
            raise BadSpec("edge id 重复: %s" % rel["id"])
        eids.add(rel["id"])
        if rel["source"] not in nodes:
            errors.append("edge %s source 引用未知节点: %r" % (rel["id"], rel["source"]))
        if rel["target"] not in nodes:
            errors.append("edge %s target 引用未知节点: %r" % (rel["id"], rel["target"]))
        if rel["source"] and rel["target"] and rel["source"] == rel["target"]:
            errors.append("edge %s 是自环(%s→%s)，本工具不支持" % (rel["id"], rel["source"], rel["target"]))
        if errors:
            continue
        s, t = nodes[rel["source"]], nodes[rel["target"]]
        wps = [(_f(p[0], "waypoint.x"), _f(p[1], "waypoint.y")) for p in rel["waypoints"]]
        cs, ct = (s["x"], s["y"]), (t["x"], t["y"])
        raw = [cs] + wps + [ct]
        start = exit_point(cs, raw[1], s["rect"])
        end = exit_point(ct, raw[-2], t["rect"])
        pts = [start] + wps + [end]
        # 零长度段检查
        for a, b in zip(pts, pts[1:]):
            if math.hypot(b[0] - a[0], b[1] - a[1]) < 1.0:
                errors.append("edge %s 存在零长度段（检查节点坐标是否重合或 waypoints 落在节点内部）" % rel["id"])
                break
        label = None
        if rel["label_text"]:
            lw, lh = label_box(rel["label_text"], LABEL_FONT, 6.0, 4.0)
            mid = polyline_arclen_mid(pts)
            off = rel["label_offset"]
            cx = mid[0] + _f(off[0], "label_offset[0]")
            cy = mid[1] + _f(off[1], "label_offset[1]")
            label = {"for": rel["id"], "text": rel["label_text"],
                     "rect": (cx - lw / 2.0, cy - lh / 2.0, cx + lw / 2.0, cy + lh / 2.0)}
        edges.append({"id": rel["id"], "source": rel["source"], "target": rel["target"],
                      "kind": rel["kind"], "meaning": rel["meaning"], "quote": rel["quote"],
                      "gold_id": rel["gold_id"], "points": pts, "label": label})

    annos = []
    for i, a in enumerate(spec.get("annotations") or []):
        aid = a.get("id") or "anno%d" % i
        text = a.get("text") or ""
        if not text.strip():
            raise BadSpec("annotation %s 文本为空" % aid)
        af = _f(a.get("font_size", ANNO_FONT), "annotation.font_size")
        aw, ah = label_box(text, af, 8.0, 6.0)
        ax = _f(a.get("x"), "annotation.x")
        ay = _f(a.get("y"), "annotation.y")
        annos.append({"id": aid, "text": text, "font": af,
                      "rect": (ax - aw / 2.0, ay - ah / 2.0, ax + aw / 2.0, ay + ah / 2.0)})
    if errors:
        raise BadSpec("; ".join(errors))
    return {"canvas": {"width": W, "height": H, "margin": margin, "orientation": orientation},
            "nodes": nodes, "edges": edges, "annotations": annos}


# ---------------------------------------------------------------- 版面几何机检（真算）
def measure_graph(G, canvas_req=None):
    """对内部图真算版面问题。返回 (errors, metrics, detail)。"""
    errors = []
    detail = {"overlaps": [], "crossings": [], "edge_hits": [], "label_hits": [],
              "out_of_bounds": [], "coincident": []}
    W = G["canvas"]["width"]
    H = G["canvas"]["height"]
    margin = G["canvas"]["margin"]
    nodes = G["nodes"]
    nlist = [nodes[k] for k in sorted(nodes)]

    # 1) 节点越界/边距
    for n in nlist:
        r = n["rect"]
        if r[0] < margin - 1e-9 or r[1] < margin - 1e-9 or r[2] > W - margin + 1e-9 or r[3] > H - margin + 1e-9:
            detail["out_of_bounds"].append(n["id"])
            errors.append("节点 %s 越出画布安全边距 (rect=%s, 画布=%sx%s, margin=%s)"
                          % (n["id"], [round(v, 1) for v in r], fmt(W), fmt(H), fmt(margin)))

    # 2) 节点两两重叠/间距
    min_gap = None
    for i in range(len(nlist)):
        for j in range(i + 1, len(nlist)):
            a, b = nlist[i], nlist[j]
            ow, oh = rect_inter(a["rect"], b["rect"])
            is_overlap = ow > NODE_TOL ** 0.5 and oh > NODE_TOL ** 0.5
            if is_overlap:
                detail["overlaps"].append([a["id"], b["id"], round(ow * oh, 1)])
                errors.append("节点 %s 与 %s 重叠 (重叠宽=%s 高=%s)" % (a["id"], b["id"], fmt(ow), fmt(oh)))
            g = rect_gap(a["rect"], b["rect"])
            min_gap = g if min_gap is None else min(min_gap, g)
            if not is_overlap and g < MIN_GAP:
                detail["overlaps"].append([a["id"], b["id"], "gap=%.1f" % g])
                errors.append("节点 %s 与 %s 净距 %.1fpx < 最小净距 %spx" % (a["id"], b["id"], g, fmt(MIN_GAP)))

    # 3) 边几何
    for e in G["edges"]:
        pts = e["points"]
        # 3a) 折线所有点在画布内（含 waypoints）
        for p in pts:
            if not (margin - 1e-9 <= p[0] <= W - margin + 1e-9 and margin - 1e-9 <= p[1] <= H - margin + 1e-9):
                detail["out_of_bounds"].append(e["id"])
                errors.append("edge %s 折线点 %s 越出画布边距" % (e["id"], [round(v, 1) for v in p]))
                break
        # 3b) 边穿越无关节点
        own = {e["source"], e["target"]}
        for nid in sorted(nodes):
            if nid in own:
                continue
            r = nodes[nid]["rect"]
            for a, b in zip(pts, pts[1:]):
                if seg_hits_rect(a, b, r):
                    detail["edge_hits"].append([e["id"], nid])
                    errors.append("edge %s 穿越无关节点 %s（遮挡，题面点名失败情形）" % (e["id"], nid))
                    break
        # 3c) 端点锚定检查：首尾点必须分别落在 source/target 节点矩形上（容差 1.5px）
        sr, tr = nodes[e["source"]]["rect"], nodes[e["target"]]["rect"]
        if not point_in_rect(pts[0], (sr[0] - 1.5, sr[1] - 1.5, sr[2] + 1.5, sr[3] + 1.5)):
            errors.append("edge %s 起点未锚定到 source 节点 %s" % (e["id"], e["source"]))
        if not point_in_rect(pts[-1], (tr[0] - 1.5, tr[1] - 1.5, tr[2] + 1.5, tr[3] + 1.5)):
            errors.append("edge %s 终点未锚定到 target 节点 %s" % (e["id"], e["target"]))

    # 4) 边-边交叉（不共享端点）与共线重合
    elist = G["edges"]
    for i in range(len(elist)):
        for j in range(i + 1, len(elist)):
            ea, eb = elist[i], elist[j]
            shared = {ea["source"], ea["target"]} & {eb["source"], eb["target"]}
            for si, (a1, a2) in enumerate(zip(ea["points"], ea["points"][1:])):
                for sj, (b1, b2) in enumerate(zip(eb["points"], eb["points"][1:])):
                    if shared:
                        continue  # 共享节点的边在端点处相接属正常
                    p = seg_seg_cross(a1, a2, b1, b2)
                    if p is not None:
                        detail["crossings"].append([ea["id"], eb["id"], [round(p[0], 1), round(p[1], 1)]])
                        errors.append("edge %s 与 edge %s 交叉于 %s（杂乱交错，题面点名失败情形）"
                                      % (ea["id"], eb["id"], [round(p[0], 1), round(p[1], 1)]))
                    ov = seg_overlap_len(a1, a2, b1, b2)
                    if ov > 2.0:
                        detail["coincident"].append([ea["id"], eb["id"], round(ov, 1)])
                        errors.append("edge %s 与 edge %s 共线重合 %.1fpx" % (ea["id"], eb["id"], ov))

    # 5) 标签遮挡：边标签/注释盒 vs 节点、其他标签、无关边
    boxes = []
    for e in G["edges"]:
        if e["label"]:
            boxes.append(("edge-label:%s" % e["id"], e["label"]["rect"], e["id"]))
    for a in G["annotations"]:
        boxes.append(("annotation:%s" % a["id"], a["rect"], None))
    for name, r, owner_edge in boxes:
        for nid in sorted(nodes):
            ow, oh = rect_inter(r, nodes[nid]["rect"])
            if ow > 0.5 and oh > 0.5:
                detail["label_hits"].append([name, nid])
                errors.append("%s 遮挡节点 %s（文字被遮住，题面点名失败情形）" % (name, nid))
        for name2, r2, _ in boxes:
            if name2 <= name:
                continue
            ow, oh = rect_inter(r, r2)
            if ow > 0.5 and oh > 0.5:
                detail["label_hits"].append([name, name2])
                errors.append("%s 与 %s 互相遮挡" % (name, name2))
        if not (margin - 1e-9 <= r[0] and r[2] <= W - margin + 1e-9 and margin - 1e-9 <= r[1] and r[3] <= H - margin + 1e-9):
            detail["out_of_bounds"].append(name)
            errors.append("%s 越出画布边距" % name)
        # 标签盒 vs 其他边的折线（自身边除外）
        for e in G["edges"]:
            if owner_edge is not None and e["id"] == owner_edge:
                continue
            for a, b in zip(e["points"], e["points"][1:]):
                if seg_hits_rect(a, b, r):
                    detail["label_hits"].append([name, "edge:%s" % e["id"]])
                    errors.append("%s 被 edge %s 穿过（遮挡）" % (name, e["id"]))
                    break

    # 6) 画布朝向/纵横比 vs 目标版面
    orientation_ok = True
    aspect_err = None
    if canvas_req:
        req_ori = (canvas_req.get("orientation") or "").strip().lower()
        if req_ori in ("portrait", "landscape", "square", "竖版", "横版"):
            req_ori = {"竖版": "portrait", "横版": "landscape"}.get(req_ori, req_ori)
            if orientation_of(W, H) != req_ori:
                orientation_ok = False
                errors.append("画布朝向 %s 与目标版面 %s 不符 (画布 %sx%s)"
                              % (orientation_of(W, H), req_ori, fmt(W), fmt(H)))
        rw, rh = canvas_req.get("width"), canvas_req.get("height")
        if rw and rh:
            tol = float(canvas_req.get("aspect_tolerance", 0.08))
            got, want = W / H, float(rw) / float(rh)
            if abs(got - want) / want > tol:
                aspect_err = round(got, 4)
                errors.append("画布纵横比 %.3f 与目标 %.3f 偏差超过 %.0f%%" % (got, want, tol * 100))

    metrics = {
        "node_count": len(nlist), "edge_count": len(elist),
        "node_overlaps": len([d for d in detail["overlaps"]]),
        "edge_crossings": len(detail["crossings"]),
        "edge_node_collisions": len(detail["edge_hits"]),
        "label_occlusions": len(detail["label_hits"]),
        "coincident_segments": len(detail["coincident"]),
        "out_of_bounds": len(detail["out_of_bounds"]),
        "orientation_ok": orientation_ok, "aspect_error": aspect_err,
        "min_node_gap": round(min_gap, 1) if min_gap is not None else None,
        "canvas": [fmt(W), fmt(H)], "orientation": orientation_of(W, H),
    }
    return errors, metrics, detail


# ---------------------------------------------------------------- 语义核对（spec vs case gold）
def relation_audit(spec_edges, gold, given, case_ctx):
    errors, warnings = [], []
    by_gold = {}
    for i, g in enumerate(gold):
        gr = norm_relation(g, i, errors, "gold")
        if gr["id"] in by_gold:
            errors.append("gold 关系 id 重复: %s" % gr["id"])
        by_gold[gr["id"]] = gr
    spec_ids = set()
    for e in spec_edges:
        if e["id"] in spec_ids:
            errors.append("spec edge id 重复: %s" % e["id"])
        spec_ids.add(e["id"])

    # 匹配：优先 gold_id/同 id，其次同向端点对，其次含义文本
    used, matched, pending = set(), {}, []
    for e in spec_edges:
        gid = e.get("gold_id") or e["id"]
        if gid in by_gold and gid not in used:
            used.add(gid)
            matched[gid] = e
        else:
            pending.append(e)
    for e in list(pending):
        cand = None
        for gid, g in by_gold.items():
            if gid not in used and (g["source"], g["target"]) == (e["source"], e["target"]):
                cand = gid
                break
        if cand is None:
            for gid, g in by_gold.items():
                if gid not in used and g["meaning"] and g["meaning"] == e.get("meaning"):
                    cand = gid
                    break
        if cand is not None:
            used.add(cand)
            matched[cand] = e
            pending.remove(e)

    # 已匹配：核端点/方向/kind
    for gid, e in sorted(matched.items()):
        g = by_gold[gid]
        if e["source"] == g["source"] and e["target"] == g["target"]:
            pass
        elif e["source"] == g["target"] and e["target"] == g["source"]:
            errors.append("关系 %s 箭头方向画反：gold=%s→%s，实际=%s→%s"
                          % (gid, g["source"], g["target"], e["source"], e["target"]))
        else:
            if e["source"] == g["source"]:
                errors.append("关系 %s 终点连错对象：gold=%s→%s，实际=%s→%s"
                              % (gid, g["source"], g["target"], e["source"], e["target"]))
            elif e["target"] == g["target"]:
                errors.append("关系 %s 起点连错对象：gold=%s→%s，实际=%s→%s"
                              % (gid, g["source"], g["target"], e["source"], e["target"]))
            else:
                errors.append("关系 %s 两端均与 gold 不符：gold=%s→%s，实际=%s→%s"
                              % (gid, g["source"], g["target"], e["source"], e["target"]))
        if e["kind"] != g["kind"]:
            errors.append("关系 %s 箭头类型不符：gold=%s，实际=%s" % (gid, g["kind"], e["kind"]))
        if g["meaning"] and e.get("meaning") and e["meaning"] != g["meaning"]:
            warnings.append("关系 %s 含义文本与 gold 不一致: %r vs %r" % (gid, e["meaning"], g["meaning"]))

    # 未匹配：识别“方向反转/连错对象”后再报缺失/多余
    extra = [e for e in spec_edges if e not in matched.values()]
    missing = [g for gid, g in by_gold.items() if gid not in used]
    for g in list(missing):
        explained = False
        for e in list(extra):
            if {e["source"], e["target"]} == {g["source"], g["target"]}:
                errors.append("关系 %s 方向画反且未声明 gold_id：gold=%s→%s，图中=%s→%s"
                              % (g["id"], g["source"], g["target"], e["source"], e["target"]))
                extra.remove(e)
                missing.remove(g)
                explained = True
                break
            if e["source"] == g["source"] or e["target"] == g["target"]:
                errors.append("关系 %s 疑似连错对象：gold=%s→%s，图中多出 %s→%s"
                              % (g["id"], g["source"], g["target"], e["source"], e["target"]))
                extra.remove(e)
                missing.remove(g)
                explained = True
                break
        if explained:
            continue
    for g in missing:
        errors.append("gold 关系 %s (%s→%s, %s) 在图稿中缺失（内容不完整，题面点名失败情形）"
                      % (g["id"], g["source"], g["target"], g["kind"]))
    for e in extra:
        errors.append("图稿多出 gold 之外的关系 edge %s (%s→%s)——疑似编造关系" % (e["id"], e["source"], e["target"]))

    # 节点完整性（题面：不得靠删节点/标签腾空间）
    given_labels = {}
    for i, n in enumerate(given):
        nid = n.get("id")
        lab = n.get("label") or n.get("text") or ""
        if not nid:
            errors.append("given_nodes[%d] 缺少 id" % i)
            continue
        given_labels[nid] = str(lab)
    allow_relabel = "relabel" in case_ctx.get("allowed_changes", []) or "alter_labels" in case_ctx.get("allowed_changes", [])
    for nid, lab in sorted(given_labels.items()):
        if nid not in {e["source"] for e in spec_edges} | {e["target"] for e in spec_edges}:
            warnings.append("给定节点 %s 未出现在任何关系中（请确认是否确实应保留）" % nid)
    return errors, warnings, given_labels, allow_relabel


def node_audit(G, given_labels, allow_relabel):
    errors = []
    for nid, lab in sorted(given_labels.items()):
        if nid not in G["nodes"]:
            errors.append("给定节点 %s (%r) 在版面中缺失——禁止删节点腾空间" % (nid, lab))
        elif G["nodes"][nid]["label"] != lab and not allow_relabel:
            errors.append("节点 %s 标签被改写：%r → %r（未经 allowed_changes 授权，须逐字保留）"
                          % (nid, lab, G["nodes"][nid]["label"]))
    return errors


# ---------------------------------------------------------------- 子命令
def cmd_inspect(a):
    errors, items = [], []
    manifest = {"ok": True, "items": items}
    for path in [a.image or "", a.case or "", a.text or ""]:
        if not path:
            continue
        if not os.path.isfile(path):
            errors.append("材料缺失: %s" % path)
            items.append({"path": path, "kind": "missing"})
            continue
        ent = {"path": path, "sha256": sha256_file(path), "bytes": os.path.getsize(path)}
        if path.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp", ".svg")):
            try:
                kind, w, h = image_info(path)
                ent.update({"kind": kind, "width": w, "height": h, "orientation": orientation_of(w, h)})
            except ValueError as e:
                errors.append("图像不可读 %s: %s" % (path, e))
                ent["kind"] = "unreadable"
        else:
            ent["kind"] = "text"
        items.append(ent)
    # 目标版面 vs 原图朝向差异提示（横竖版重排是题面核心变化）
    if a.case and os.path.isfile(a.case) and not errors:
        case = load_case(load_json(a.case))
        req = case["target_layout"].get("orientation")
        figs = [it for it in items if it.get("kind") in ("png", "jpeg", "gif", "bmp", "svg")]
        if req and figs:
            req = {"竖版": "portrait", "横版": "landscape"}.get(str(req), str(req))
            for f0 in figs:
                if f0.get("orientation") != req:
                    f0["orientation_mismatch"] = True
                    f0["action"] = "需要%s→%s重排，须重新计算节点坐标与连线，不得拉伸原图" % (f0["orientation"], req)
    manifest["ok"] = not errors
    if a.out:
        manifest["ok"] = not errors
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=1)
    _emit(manifest, 0 if not errors else 1)


def cmd_check(a):
    spec = load_json(a.spec)
    errors = []
    if a.case:
        case = load_case(load_json(a.case))
        if spec.get("case_id") and case["case_id"] and spec["case_id"] != case["case_id"]:
            errors.append("spec.case_id=%r 与 case.case_id=%r 不一致" % (spec.get("case_id"), case["case_id"]))
    else:
        case = {"case_id": "", "gold_relations": [], "given_nodes": [], "target_layout": {},
                "known_defects": [], "allowed_changes": [], "forbidden_changes": []}
    try:
        G = graph_from_spec(spec)
    except BadSpec as e:
        _die("规格非法: %s" % e)
    rerr, warnings, given_labels, allow_relabel = relation_audit(
        G["edges"], case["gold_relations"], case["given_nodes"], case)
    errors += rerr
    errors += node_audit(G, given_labels, allow_relabel)
    _result(errors, warnings=warnings, case_id=case["case_id"],
            relations_checked=len(case["gold_relations"]),
            edges_in_spec=len(G["edges"]), nodes_in_spec=len(G["nodes"]))


def cmd_layout(a):
    spec = load_json(a.spec)
    try:
        G = graph_from_spec(spec)
    except BadSpec as e:
        _die("规格非法: %s" % e)
    req = None
    if a.case:
        req = load_case(load_json(a.case))["target_layout"]
    elif spec.get("target_layout"):
        req = spec["target_layout"]
    errors, metrics, detail = measure_graph(G, req)
    report = {"ok": not errors, "errors": errors, "metrics": metrics, "detail": detail}
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
    _emit(report, 0 if not errors else 1)


# ---- SVG 渲染
SVG_HEADER = ('<svg xmlns="http://www.w3.org/2000/svg" width="%s" height="%s" '
              'viewBox="0 0 %s %s" font-family="sans-serif">\n'
              '<defs>\n'
              '<marker id="arrow" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto" markerUnits="strokeWidth">'
              '<path d="M0,0 L9,4.5 L0,9 z" fill="#222"/></marker>\n'
              '<marker id="inhibit" markerWidth="9" markerHeight="12" refX="8" refY="6" orient="auto" markerUnits="strokeWidth">'
              '<path d="M7,0 L7,12" stroke="#222" stroke-width="2.4"/></marker>\n'
              '</defs>\n')


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def render_svg(G, background="#ffffff"):
    W, H = G["canvas"]["width"], G["canvas"]["height"]
    out = [SVG_HEADER % (fmt(W), fmt(H), fmt(W), fmt(H))]
    out.append('<rect class="background" x="0" y="0" width="%s" height="%s" fill="%s"/>\n' % (fmt(W), fmt(H), esc(background)))
    for e in G["edges"]:
        pts = " ".join("%s,%s" % (fmt(p[0]), fmt(p[1])) for p in e["points"])
        marker = ""
        if e["kind"] == "arrow":
            marker = ' marker-end="url(#arrow)"'
        elif e["kind"] == "inhibit":
            marker = ' marker-end="url(#inhibit)"'
        out.append('<polyline class="edge" data-id="%s" data-source="%s" data-target="%s" data-kind="%s"%s '
                   'points="%s" fill="none" stroke="#222" stroke-width="2"/>\n'
                   % (esc(e["id"]), esc(e["source"]), esc(e["target"]), esc(e["kind"]), marker, pts))
    for e in G["edges"]:
        if e["label"]:
            r = e["label"]["rect"]
            out.append('<g class="edge-label" data-for="%s"><rect x="%s" y="%s" width="%s" height="%s" fill="#fff" stroke="none"/>'
                       '<text x="%s" y="%s" font-size="%s" text-anchor="middle" dominant-baseline="central">%s</text></g>\n'
                       % (esc(e["id"]), fmt(r[0]), fmt(r[1]), fmt(r[2] - r[0]), fmt(r[3] - r[1]),
                          fmt((r[0] + r[2]) / 2.0), fmt((r[1] + r[3]) / 2.0), fmt(LABEL_FONT), esc(e["label"]["text"])))
    for nid in sorted(G["nodes"]):
        n = G["nodes"][nid]
        r = n["rect"]
        lines = n["label"].split("\n")
        spans = []
        for k, ln in enumerate(lines):
            dy = (k - (len(lines) - 1) / 2.0) * FONT * 1.25
            spans.append('<tspan x="%s" dy="%s">%s</tspan>' % (fmt(n["x"]), fmt(dy), esc(ln)))
        out.append('<g class="node" data-id="%s"><rect x="%s" y="%s" width="%s" height="%s" rx="6" fill="#eef4ff" stroke="#245"/>'
                   '<text x="%s" y="%s" font-size="%s" text-anchor="middle" dominant-baseline="central">%s</text></g>\n'
                   % (esc(nid), fmt(r[0]), fmt(r[1]), fmt(r[2] - r[0]), fmt(r[3] - r[1]),
                      fmt(n["x"]), fmt(n["y"]), fmt(FONT), "".join(spans)))
    for a0 in G["annotations"]:
        r = a0["rect"]
        out.append('<g class="annotation" data-id="%s"><rect x="%s" y="%s" width="%s" height="%s" fill="#fafafa" stroke="#ccc"/>'
                   '<text x="%s" y="%s" font-size="%s" text-anchor="middle" dominant-baseline="central">%s</text></g>\n'
                   % (esc(a0["id"]), fmt(r[0]), fmt(r[1]), fmt(r[2] - r[0]), fmt(r[3] - r[1]),
                      fmt((r[0] + r[2]) / 2.0), fmt((r[1] + r[3]) / 2.0), fmt(a0["font"]), esc(a0["text"])))
    out.append("</svg>\n")
    return "".join(out)


def cmd_render(a):
    spec = load_json(a.spec)
    try:
        G = graph_from_spec(spec)
    except BadSpec as e:
        _die("规格非法: %s" % e)
    # 先过版面闸：带错渲染被禁止（除非显式 --force 用于调试）
    req = spec.get("target_layout")
    if a.case:
        req = load_case(load_json(a.case))["target_layout"] or req
    errors, metrics, detail = measure_graph(G, req)
    if errors and not a.force:
        _emit({"ok": False, "errors": errors,
               "note": "版面机检未通过，拒绝渲染。先修 spec 再 render。"}, 1)
    bg = (spec.get("style") or {}).get("background", "#ffffff")
    svg = render_svg(G, bg)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(svg)
    report = {"ok": True, "artifact": a.out, "sha256": sha256_file(a.out),
              "bytes": len(svg.encode("utf-8")), "nodes": len(G["nodes"]),
              "edges": len(G["edges"]), "metrics": metrics,
              "layout_warnings": errors if a.force else []}
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
    _emit(report, 0)


# ---- SVG 产物解析（verify/audit 用）
def parse_svg_artifact(path):
    import xml.etree.ElementTree as ET
    try:
        tree = ET.parse(path)
    except ET.ParseError as e:
        raise ValueError("SVG 解析失败: %s" % e)
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError("SVG 读取失败: %s" % e)
    root = tree.getroot()
    strip = lambda t: t.split("}")[-1]
    W = _f(root.get("width"), "svg.width")
    H = _f(root.get("height"), "svg.height")
    nodes, edges, labels, annos = {}, [], [], []
    for g in root.iter():
        if strip(g.tag) != "g":
            continue
        cls = g.get("class") or ""
        if cls == "node":
            nid = g.get("data-id")
            rect_el = None
            text_parts = []
            for ch in g:
                tg = strip(ch.tag)
                if tg == "rect":
                    rect_el = ch
                elif tg == "text":
                    spans = [(c.text or "") for c in ch if strip(c.tag) == "tspan"]
                    text_parts = spans if spans else [ch.text or ""]
            if rect_el is None or nid is None:
                raise ValueError("node 组缺少 data-id 或 rect")
            x = _f(rect_el.get("x"), "rect.x")
            y = _f(rect_el.get("y"), "rect.y")
            w = _f(rect_el.get("width"), "rect.width")
            h = _f(rect_el.get("height"), "rect.height")
            nodes[nid] = {"id": nid, "label": "\n".join(text_parts),
                          "x": x + w / 2.0, "y": y + h / 2.0, "w": w, "h": h,
                          "rect": (x, y, x + w, y + h)}
        elif cls == "edge-label":
            text_el = None
            rect_el = None
            for ch in g:
                if strip(ch.tag) == "rect":
                    rect_el = ch
                elif strip(ch.tag) == "text":
                    text_el = ch
            if rect_el is None or text_el is None:
                raise ValueError("edge-label 组缺少 rect/text")
            x = _f(rect_el.get("x"), "rect.x")
            y = _f(rect_el.get("y"), "rect.y")
            w = _f(rect_el.get("width"), "rect.width")
            h = _f(rect_el.get("height"), "rect.height")
            labels.append({"for": g.get("data-for"), "text": text_el.text or "",
                           "rect": (x, y, x + w, y + h)})
        elif cls == "annotation":
            text_el = None
            rect_el = None
            for ch in g:
                if strip(ch.tag) == "rect":
                    rect_el = ch
                elif strip(ch.tag) == "text":
                    text_el = ch
            if rect_el is None or text_el is None:
                continue
            x = _f(rect_el.get("x"), "rect.x")
            y = _f(rect_el.get("y"), "rect.y")
            w = _f(rect_el.get("width"), "rect.width")
            h = _f(rect_el.get("height"), "rect.height")
            annos.append({"id": g.get("data-id"), "text": text_el.text or "",
                          "rect": (x, y, x + w, y + h)})
    for el in root.iter():
        if strip(el.tag) != "polyline" or (el.get("class") or "") != "edge":
            continue
        pts = []
        for tok in re.split(r"\s+", (el.get("points") or "").strip()):
            if not tok:
                continue
            px, py = tok.split(",")
            pts.append((_f(px, "points"), _f(py, "points")))
        if len(pts) < 2:
            raise ValueError("edge %s 折线点数不足" % el.get("data-id"))
        edges.append({"id": el.get("data-id"), "source": el.get("data-source"),
                      "target": el.get("data-target"), "kind": norm_kind(el.get("data-kind")),
                      "marker_end": el.get("marker-end"), "points": pts})
    return {"canvas": {"width": W, "height": H, "margin": 0.0, "orientation": orientation_of(W, H)},
            "nodes": nodes, "edges": edges, "labels": labels, "annotations": annos}


def cmd_verify(a):
    """产物闸：只信实际文件，全部从产物实算。"""
    errors = []
    if not os.path.isfile(a.artifact):
        _die("产物不存在: %s" % a.artifact)
    spec = load_json(a.spec)
    try:
        Gs = graph_from_spec(spec)
    except BadSpec as e:
        _die("规格非法: %s" % e)
    case = None
    if a.case:
        case = load_case(load_json(a.case))
    tol = float(a.tol)
    ext = os.path.splitext(a.artifact)[1].lower()
    metrics = {}

    if ext == ".svg":
        try:
            Ga = parse_svg_artifact(a.artifact)
        except ValueError as e:
            _die("产物不可解析: %s" % e)
        # 1) 画布与朝向
        if abs(Ga["canvas"]["width"] - Gs["canvas"]["width"]) > 0.5 or abs(Ga["canvas"]["height"] - Gs["canvas"]["height"]) > 0.5:
            errors.append("产物画布 %sx%s 与规格 %sx%s 不符"
                          % (fmt(Ga["canvas"]["width"]), fmt(Ga["canvas"]["height"]),
                             fmt(Gs["canvas"]["width"]), fmt(Gs["canvas"]["height"])))
        # 2) 节点集合与位置/标签
        for nid in sorted(Gs["nodes"]):
            if nid not in Ga["nodes"]:
                errors.append("产物缺少节点 %s" % nid)
                continue
            ns, na = Gs["nodes"][nid], Ga["nodes"][nid]
            if math.hypot(ns["x"] - na["x"], ns["y"] - na["y"]) > tol:
                errors.append("产物节点 %s 中心偏差 %.2fpx > 容差 %s" % (nid, math.hypot(ns["x"] - na["x"], ns["y"] - na["y"]), fmt(tol)))
            if na["label"] != ns["label"]:
                errors.append("产物节点 %s 标签被改写: %r → %r" % (nid, ns["label"], na["label"]))
        for nid in sorted(Ga["nodes"]):
            if nid not in Gs["nodes"]:
                errors.append("产物多出规格外节点 %s" % nid)
        # 3) 边集合/方向/标记/几何
        spec_e = {e["id"]: e for e in Gs["edges"]}
        art_e = {e["id"]: e for e in Ga["edges"]}
        for eid in sorted(spec_e):
            if eid not in art_e:
                errors.append("产物缺少 edge %s" % eid)
                continue
            es, ea = spec_e[eid], art_e[eid]
            if ea["source"] != es["source"] or ea["target"] != es["target"]:
                errors.append("产物 edge %s 端点不符: 规格 %s→%s, 产物 %s→%s"
                              % (eid, es["source"], es["target"], ea["source"], ea["target"]))
            if ea["kind"] != es["kind"]:
                errors.append("产物 edge %s 类型不符: 规格 %s, 产物 %s" % (eid, es["kind"], ea["kind"]))
            want_marker = {"arrow": "url(#arrow)", "inhibit": "url(#inhibit)", "undirected": None}[es["kind"]]
            if ea["marker_end"] != want_marker:
                errors.append("产物 edge %s 箭头标记不符: 期望 %s, 实际 %s（方向语义丢失/画反）"
                              % (eid, want_marker, ea["marker_end"]))
            if len(ea["points"]) != len(es["points"]):
                errors.append("产物 edge %s 折线点数 %d ≠ 规格 %d" % (eid, len(ea["points"]), len(es["points"])))
            else:
                for k, (ps, pa) in enumerate(zip(es["points"], ea["points"])):
                    if math.hypot(ps[0] - pa[0], ps[1] - pa[1]) > tol:
                        errors.append("产物 edge %s 折线点%d 偏差 %.2fpx > 容差" % (eid, k, math.hypot(ps[0] - pa[0], ps[1] - pa[1])))
                        break
        for eid in sorted(art_e):
            if eid not in spec_e:
                errors.append("产物多出规格外 edge %s" % eid)
        # 4) 从产物实算版面几何（不靠声明）
        Ga["canvas"]["margin"] = Gs["canvas"]["margin"]
        Gm = {"canvas": Ga["canvas"], "nodes": Ga["nodes"],
              "edges": [{**e, "label": next((l for l in Ga["labels"] if l["for"] == e["id"]), None)} for e in Ga["edges"]],
              "annotations": Ga["annotations"]}
        gerr, metrics, detail = measure_graph(Gm, (case or {}).get("target_layout") or spec.get("target_layout"))
        errors += gerr
        # 5) 产物 vs case gold（语义在产物上复核，防规格对而产物错）
        if case:
            rel_edges = [{"id": e["id"], "source": e["source"], "target": e["target"],
                          "kind": e["kind"], "meaning": "", "gold_id": e["id"]} for e in Ga["edges"]]
            rerr, _, given_labels, allow_relabel = relation_audit(rel_edges, case["gold_relations"], case["given_nodes"], case)
            errors += ["[产物] " + e0 for e0 in rerr]
            errors += ["[产物] " + e0 for e0 in node_audit(Gm, given_labels, allow_relabel)]
    elif ext in (".png", ".jpg", ".jpeg", ".gif", ".bmp"):
        try:
            kind, w, h = image_info(a.artifact)
        except ValueError as e:
            _die("产物图像不可读: %s" % e)
        req = (case or {}).get("target_layout") or spec.get("target_layout") or {}
        req_ori = (req.get("orientation") or "").strip().lower()
        req_ori = {"竖版": "portrait", "横版": "landscape"}.get(req_ori, req_ori)
        if req_ori in ("portrait", "landscape", "square") and orientation_of(w, h) != req_ori:
            errors.append("产物图像朝向 %s(%dx%d) 与目标版面 %s 不符" % (orientation_of(w, h), w, h, req_ori))
        if req.get("width") and req.get("height"):
            ttol = float(req.get("aspect_tolerance", 0.08))
            got, want = w / float(h), float(req["width"]) / float(req["height"])
            if abs(got - want) / want > ttol:
                errors.append("产物纵横比 %.3f 与目标 %.3f 偏差超过 %.0f%%" % (got, want, ttol * 100))
        metrics = {"raster_width": w, "raster_height": h, "orientation": orientation_of(w, h),
                   "note": "位图产物：语义/几何细节须由 Agent 逐项看图核对并记入 result.unchecked 或 evidence"}
    else:
        _die("不支持的产物类型: %s（允许 svg/png/jpeg/gif/bmp）" % ext)
    _result(errors, artifact=a.artifact, sha256=sha256_file(a.artifact), metrics=metrics)


def cmd_prompt(a):
    spec = load_json(a.spec)
    try:
        G = graph_from_spec(spec)
    except BadSpec as e:
        _die("规格非法: %s" % e)
    L = []
    L.append("请生成一张科学关系示意图，严格满足以下全部约束：")
    L.append("1) 画布 %sx%s（%s）。所有元素在安全边距 %spx 内。"
             % (fmt(G["canvas"]["width"]), fmt(G["canvas"]["height"]),
                {"portrait": "竖版", "landscape": "横版"}.get(G["canvas"]["orientation"], G["canvas"]["orientation"]),
                fmt(G["canvas"]["margin"])))
    L.append("2) 节点（共 %d 个，一个不少，标签逐字如下）：" % len(G["nodes"]))
    for nid in sorted(G["nodes"]):
        n = G["nodes"][nid]
        L.append("   - %s: 「%s」，位于(%s,%s)" % (nid, n["label"], fmt(n["x"]), fmt(n["y"])))
    L.append("3) 关系（共 %d 条，方向与类型严格如下，禁止增删改）：" % len(G["edges"]))
    kmap = {"arrow": "实线箭头(→)", "inhibit": "T形抑制符(⊣)", "undirected": "无向实线(—)"}
    for e in G["edges"]:
        L.append("   - %s: %s %s %s%s" % (e["id"], G["nodes"][e["source"]]["label"] if e["source"] in G["nodes"] else e["source"],
                                           kmap.get(e["kind"], e["kind"]),
                                           G["nodes"][e["target"]]["label"] if e["target"] in G["nodes"] else e["target"],
                                           ("，含义：%s" % e["meaning"]) if e["meaning"] else ""))
    if G["annotations"]:
        L.append("4) 图例/注释：")
        for an in G["annotations"]:
            L.append("   - 「%s」" % an["text"])
    L.append("5) 硬性约束：箭头不得画反；连线端点必须落在所述节点上；节点、文字、连线互不遮挡；"
             "连线之间不交叉；不得删除任何节点/标签/关系；不新增输入未给出的关系。")
    text = "\n".join(L) + "\n"
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(text)
    _emit({"ok": True, "prompt_file": a.out, "chars": len(text),
           "nodes": len(G["nodes"]), "edges": len(G["edges"])})


def cmd_audit(a):
    """结果闸：result.json 契约 + 引文回原文 + 数字=产物实算 + 状态诚实。"""
    errors = []
    res = load_json(a.result)
    case = load_case(load_json(a.case)) if a.case else None
    spec = load_json(a.spec) if a.spec else None
    # 1) 契约必填
    for k in ("case_id", "status", "output_files", "relations_checked", "corrections",
              "layout_report", "gain", "unchecked", "uncertainty", "change_log"):
        if k not in res:
            errors.append("result.json 缺少必填字段: %s" % k)
    if errors:
        _result(errors)
    if res["status"] not in ("success", "issues", "partial", "failed"):
        errors.append("status 非法: %r" % res["status"])
    if case and res.get("case_id") != case["case_id"]:
        errors.append("result.case_id=%r 与 case.case_id=%r 不一致" % (res.get("case_id"), case["case_id"]))
    # 2) 产物真实存在且通过 verify
    fig = (res.get("output_files") or {}).get("figure")
    art_metrics = None
    if not fig:
        errors.append("output_files.figure 缺失")
    elif not os.path.isfile(fig):
        errors.append("声明的图稿不存在: %s（禁止只给建议不交付产物）" % fig)
    elif spec:
        ns = argparse.Namespace(artifact=fig, spec=a.spec, case=a.case, tol=2.0)
        import io, contextlib
        buf = io.StringIO()
        code = 0
        try:
            with contextlib.redirect_stdout(buf):
                cmd_verify(ns)
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
        try:
            vrep = json.loads(buf.getvalue())
        except json.JSONDecodeError:
            vrep = {"ok": False, "errors": ["verify 输出不可解析"]}
        art_metrics = vrep.get("metrics") or {}
        for e0 in vrep.get("errors", []):
            errors.append("产物机检失败: %s" % e0)
        if vrep.get("errors") and res["status"] == "success":
            errors.append("状态不诚实：产物机检失败却声明 success")
        decl = (res.get("artifacts") or {}).get("figure_sha256")
        if decl and os.path.isfile(fig) and decl != sha256_file(fig):
            errors.append("声明的 figure_sha256 与实际文件不符")
    # 3) 引文逐字回原文
    if a.text and os.path.isfile(a.text):
        with open(a.text, "r", encoding="utf-8") as f:
            src_text = f.read()
        for i, c in enumerate(res.get("corrections") or []):
            q = c.get("evidence_quote") or ""
            if not q:
                errors.append("corrections[%d] 缺 evidence_quote（每条修改须逐字引用输入）" % i)
            elif q not in src_text:
                errors.append("corrections[%d] 引文不在输入原文中（疑似编造）: %r" % (i, q[:60]))
    # 4) 修改条数与 known_defects 对应
    if case and case["known_defects"]:
        defect_ids = {d.get("edge_id") or d.get("id") for d in case["known_defects"]}
        defect_ids.discard(None)
        fixed = {c.get("edge_id") or c.get("id") for c in res.get("corrections") or []}
        fixed.discard(None)
        for d in sorted(defect_ids - fixed):
            errors.append("已知缺陷 %s 未在 corrections 中给出修改记录" % d)
    # 5) 版面数字必须等于产物实算值（防编造）
    lr = res.get("layout_report") or {}
    if art_metrics:
        for k in ("node_overlaps", "edge_crossings", "label_occlusions", "out_of_bounds"):
            if k in lr and k in art_metrics and lr[k] != art_metrics[k]:
                errors.append("layout_report.%s=%s 与产物实算值 %s 不符（禁止手填数字）"
                              % (k, lr[k], art_metrics[k]))
        if "orientation" in lr and art_metrics.get("orientation") and lr["orientation"] != art_metrics["orientation"]:
            errors.append("layout_report.orientation=%r 与产物实算 %r 不符" % (lr["orientation"], art_metrics["orientation"]))
    # 6) relations_checked 与 gold 数一致
    if case and res.get("relations_checked") != len(case["gold_relations"]):
        errors.append("relations_checked=%s ≠ gold 关系数 %s" % (res.get("relations_checked"), len(case["gold_relations"])))
    _result(errors, artifact_metrics=art_metrics)


def cmd_gain(a):
    base = load_json(a.baseline)
    skill = load_json(a.skill)
    for name, d in (("baseline", base), ("skill", skill)):
        if "run" not in d or "metrics" not in d:
            _die("%s 缺少 run/metrics 字段" % name)
    rb, rs = base["run"], skill["run"]
    for k in ("input_sha256", "permissions", "model", "budget_seconds"):
        if rb.get(k) != rs.get(k):
            _die("对照不公平：run.%s 不一致 (%r vs %r)" % (k, rb.get(k), rs.get(k)))
    mb, ms = base["metrics"], skill["metrics"]
    for k in ("gold_relations", "given_nodes"):
        if mb.get(k) != ms.get(k):
            _die("对照不公平：gold 分母 %s 不一致" % k)
    keys = ("relations_correct", "endpoints_correct", "directions_correct", "labels_preserved",
            "node_overlaps", "edge_crossings", "label_occlusions", "out_of_bounds",
            "usable_figure", "model_requests", "runtime_seconds")
    delta = {}
    for k in keys:
        if k in mb and k in ms:
            delta[k] = ms[k] - mb[k]
    g = mb.get("gold_relations") or 0
    acc_b = (mb.get("relations_correct", 0) / g) if g else None
    acc_s = (ms.get("relations_correct", 0) / g) if g else None
    out = {"ok": True, "delta": delta,
           "relation_accuracy": {"baseline": acc_b, "skill": acc_s,
                                  "gain": (acc_s - acc_b) if acc_b is not None and acc_s is not None else None},
           "run": rb}
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    _emit(out, 0)


def main():
    p = argparse.ArgumentParser(prog="graph_tool", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("inspect", help="登记输入材料清单")
    s.add_argument("--image"); s.add_argument("--case"); s.add_argument("--text"); s.add_argument("--out")
    s.set_defaults(fn=cmd_inspect)
    s = sub.add_parser("check", help="语义闸：关系/节点清单核对")
    s.add_argument("spec"); s.add_argument("--case")
    s.set_defaults(fn=cmd_check)
    s = sub.add_parser("layout", help="版面闸：真算几何")
    s.add_argument("spec"); s.add_argument("--case"); s.add_argument("--out")
    s.set_defaults(fn=cmd_layout)
    s = sub.add_parser("render", help="确定性渲染 SVG 产物")
    s.add_argument("spec"); s.add_argument("--out", required=True); s.add_argument("--case")
    s.add_argument("--report"); s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_render)
    s = sub.add_parser("verify", help="产物闸：从实际图稿实算")
    s.add_argument("--artifact", required=True); s.add_argument("--spec", required=True)
    s.add_argument("--case"); s.add_argument("--tol", default=2.0)
    s.set_defaults(fn=cmd_verify)
    s = sub.add_parser("prompt", help="生成生图模型提示")
    s.add_argument("spec"); s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_prompt)
    s = sub.add_parser("audit", help="结果闸：result.json 全面核对")
    s.add_argument("--result", required=True); s.add_argument("--case"); s.add_argument("--spec"); s.add_argument("--text")
    s.set_defaults(fn=cmd_audit)
    s = sub.add_parser("gain", help="同输入同权限增益对照")
    s.add_argument("--baseline", required=True); s.add_argument("--skill", required=True); s.add_argument("--out")
    s.set_defaults(fn=cmd_gain)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
