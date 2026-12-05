# -*- coding: utf-8 -*-
"""vecdoc.py — sci-figure 矢量文档与几何内核（纯 Python 3 标准库）。

公开 API：
  SVG 解析    parse_svg / svg_is_vector_editable
  颜色        normalize_color / color_close / palette_of
  版面几何    seg_intersect / seg_intersects_polyline / rect_overlap /
              point_in_rect / polygon_bbox / node_layout_issues / text_layout_issues
  变换        apply_ctm / parse_transform / clip_segment
  生成        render_svg_to_png / build_svg

铁律落实：
  * 仅用标准库（xml.etree / math / re / struct / zlib / os / collections）。
  * 一切可预期失败经 .envelope 的 FigkitError/fail_command 上报，绝不裸抛
    ElementTree/ValueError；畸形 SVG（截断、非 XML、超深嵌套、1e12 量级坐标、
    inf/NaN）一律 FigkitError 或有界处理，不挂死不崩溃。
  * 所有几何循环都有迭代上界（MAX_* 常量），超限显式 fail_command。
  * 数值比较统一绝对+相对容差（默认 1e-6），见 _close，不用 == 比浮点。

复用来源（competition-p5 已验证实现，按需裁剪改写）：
  dec-graphics-q2 graph_tool.py    线段相交/矩形判定/边穿节点/朝向
  dec-graphics-q1 figure_tool.py   颜色归一化/style 属性对/元素定位器/调色板
  dec-graphics-q5 svgmini.py       5x7 字体/Cohen-Sutherland/光栅化/PNG 编码
  dec-graphics-q9 digitize.py      data-* 锚点 SVG 生成/可编辑文本判定
  dec-graphics-q4 graphics_tool.py em 字宽估算换行/溢出/重叠/字号失衡
"""
import hashlib
import math
import os
import re
import struct
import zlib
import xml.etree.ElementTree as ET

try:  # 包内相对导入（正常路径）
    from .envelope import FigkitError, fail_command
except ImportError:  # 允许独立脚本方式调试
    from envelope import FigkitError, fail_command

__all__ = [
    "parse_svg", "svg_is_vector_editable",
    "normalize_color", "color_close", "palette_of",
    "seg_intersect", "seg_intersects_polyline", "rect_overlap",
    "point_in_rect", "polygon_bbox", "node_layout_issues", "text_layout_issues",
    "apply_ctm", "parse_transform", "clip_segment",
    "render_svg_to_png", "build_svg",
]

# ------------------------------------------------------------------ 常量与上界
ATOL = 1e-6                 # 默认绝对容差
RTOL = 1e-6                 # 默认相对容差
MAX_SVG_BYTES = 64 << 20    # SVG 文本字节上限 64MB
MAX_ELEMENTS = 100_000      # 元素总数上限
MAX_DEPTH = 200             # 元素嵌套深度上限
MAX_PIXELS = 20_000_000     # 光栅化像素上限（约 60MB RGB 缓冲）
MAX_SCALE = 16.0            # render 缩放上限
MAX_COORD = 1e15            # 坐标量级上限（有限但超此值拒绝，防数值爆炸）
MAX_NODES = 1500            # 版面检查节点上限（O(n^2) 有界）
MAX_EDGES = 1500            # 版面检查边上限
MAX_LABELS = 1500           # 版面检查标签上限
MAX_TEXT_ITEMS = 1500       # 文本排版检查条目上限
MAX_SEG_PAIR_CHECKS = 4_000_000  # 边-边线段对比较总上限
MAX_CIRCLE_STEPS = 4096     # 圆描边分段上限
MAX_TEXT_FACTOR = 512       # 点阵字放大倍数上限
MIN_FONT_PT = 6.0           # 字号过小阈值
MAX_FONT_RATIO = 2.0        # 同角色字号失衡阈值
LINE_SPACING = 1.25         # 行距系数
OVERLAP_AREA_TOL = 0.5      # 矩形交叠判定面积阈值（px^2）


# ------------------------------------------------------------------ 数值工具
def _close(a, b, atol=ATOL, rtol=RTOL):
    """绝对+相对容差比较，代替浮点 ==。"""
    return abs(a - b) <= atol + rtol * max(abs(a), abs(b))


def _finite(*vals):
    return all(isinstance(v, (int, float)) and math.isfinite(v) for v in vals)


_NUM_RE = re.compile(
    r"^([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(px|pt|mm|cm|in|em|%)?$")


def _num(v):
    """宽松解析 SVG 数值（容忍单位后缀），失败返回 None，绝不抛异常。"""
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    if not isinstance(v, str):
        return None
    m = _NUM_RE.match(v.strip())
    if not m:
        return None
    x = float(m.group(1))
    return x if math.isfinite(x) else None


def _need_num(v, name):
    x = _num(v)
    if x is None:
        fail_command("GEOMETRY_INPUT_INVALID",
                     "字段 %s 不是有限数值: %r" % (name, v), {"field": name})
    if abs(x) > MAX_COORD:
        fail_command("GEOMETRY_INPUT_INVALID",
                     "字段 %s 坐标量级超上限 %g: %r" % (name, MAX_COORD, v),
                     {"field": name})
    return x


def _pt(p, name="point"):
    try:
        x, y = _need_num(p[0], name + ".x"), _need_num(p[1], name + ".y")
    except (TypeError, IndexError, KeyError):
        fail_command("GEOMETRY_INPUT_INVALID", "点 %s 结构非法: %r" % (name, p))
    return (x, y)


def _rect_norm(r, name="rect"):
    """规范化矩形为 (x0,y0,x1,y1)，x0<=x1, y0<=y1。"""
    try:
        x0, y0, x1, y1 = (_need_num(r[0], name), _need_num(r[1], name),
                          _need_num(r[2], name), _need_num(r[3], name))
    except (TypeError, IndexError):
        fail_command("GEOMETRY_INPUT_INVALID", "矩形 %s 结构非法: %r" % (name, r))
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def _rect_of(obj, name="object"):
    """从 dict 取矩形：优先 'rect'；否则 x,y,w,h（x,y 为中心，graph_tool 约定）。"""
    if isinstance(obj, dict):
        if obj.get("rect") is not None:
            return _rect_norm(obj["rect"], name + ".rect")
        if all(k in obj for k in ("x", "y", "w", "h")):
            x = _need_num(obj["x"], name + ".x")
            y = _need_num(obj["y"], name + ".y")
            w = _need_num(obj["w"], name + ".w")
            h = _need_num(obj["h"], name + ".h")
            if w < 0 or h < 0:
                fail_command("GEOMETRY_INPUT_INVALID",
                             "%s 宽/高为负: %r" % (name, obj))
            return (x - w / 2.0, y - h / 2.0, x + w / 2.0, y + h / 2.0)
        if all(k in obj for k in ("x0", "y0", "x1", "y1")):
            return _rect_norm((obj["x0"], obj["y0"], obj["x1"], obj["y1"]), name)
    if isinstance(obj, (list, tuple)) and len(obj) == 4:
        return _rect_norm(obj, name)
    fail_command("GEOMETRY_INPUT_INVALID", "无法从 %r 取得矩形" % (obj,))


def _fmt(v):
    """确定性数字格式：最多 3 位小数，去尾零。"""
    if not math.isfinite(v):
        fail_command("GEOMETRY_INPUT_INVALID", "输出坐标非有限值: %r" % (v,))
    s = ("%.3f" % v).rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


# ------------------------------------------------------------------ 颜色
NAMED_COLORS = {
    "black": (0, 0, 0), "white": (255, 255, 255), "red": (255, 0, 0),
    "green": (0, 128, 0), "lime": (0, 255, 0), "blue": (0, 0, 255),
    "yellow": (255, 255, 0), "cyan": (0, 255, 255), "aqua": (0, 255, 255),
    "magenta": (255, 0, 255), "fuchsia": (255, 0, 255),
    "gray": (128, 128, 128), "grey": (128, 128, 128),
    "silver": (192, 192, 192), "maroon": (128, 0, 0), "olive": (128, 128, 0),
    "purple": (128, 0, 128), "teal": (0, 128, 128), "navy": (0, 0, 128),
    "orange": (255, 165, 0),
}
_RGB_RE = re.compile(r"^rgba?\(([^)]*)\)$")


def normalize_color(v):
    """'#abc'/'#aabbcc'/'#aabbccdd'/'rgb(...)'/'rgba(...)'/命名色 → (r,g,b)；
    'none'/'currentColor'/'transparent'/无法解析 → None。大小写无关。
    也容忍直接传入 (r,g,b) 序列（钳到 0..255 取整）。"""
    if v is None:
        return None
    if isinstance(v, (tuple, list)) and len(v) >= 3:
        try:
            return tuple(max(0, min(255, int(round(float(c))))) for c in v[:3])
        except (TypeError, ValueError):
            return None
    if not isinstance(v, str):
        return None
    s = v.strip().lower()
    if s in ("none", "currentcolor", "transparent", ""):
        return None
    if s in NAMED_COLORS:
        return NAMED_COLORS[s]
    if s.startswith("#"):
        h = s[1:]
        if re.fullmatch(r"[0-9a-f]{3}", h):
            h = "".join(c * 2 for c in h)
        elif re.fullmatch(r"[0-9a-f]{8}", h):
            h = h[:6]  # 丢 alpha
        elif not re.fullmatch(r"[0-9a-f]{6}", h):
            return None
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    m = _RGB_RE.match(s)
    if m:
        parts = [p.strip() for p in m.group(1).split(",")]
        if len(parts) < 3:
            return None
        out = []
        for p in parts[:3]:
            try:
                if p.endswith("%"):
                    out.append(max(0, min(255, int(round(float(p[:-1]) * 2.55)))))
                else:
                    out.append(max(0, min(255, int(round(float(p))))))
            except ValueError:
                return None
        return tuple(out)
    return None


def color_close(a, b, tol=8):
    """两颜色（字符串或 (r,g,b)）逐通道差均 <= tol 视为相近。"""
    ca, cb = normalize_color(a), normalize_color(b)
    if ca is None or cb is None:
        return ca is None and cb is None
    return all(abs(ca[i] - cb[i]) <= tol for i in range(3))


def palette_of(style_config):
    """从 style_config 提取调色板并归一化为 {(r,g,b), ...} 集合。

    兼容 {"palette": {"colors": [...]}} / {"palette": [...]} / {"colors": [...]}。
    """
    if not isinstance(style_config, dict):
        fail_command("CONFIG_INVALID", "style_config 必须是 dict: %r"
                     % (type(style_config).__name__,))
    raw = style_config.get("palette")
    if isinstance(raw, dict):
        raw = raw.get("colors")
    if raw is None:
        raw = style_config.get("colors")
    out = set()
    for c in raw or []:
        rgb = normalize_color(c)
        if rgb is not None:
            out.add(rgb)
    return out


# ------------------------------------------------------------------ 仿射变换
def _mat_identity():
    return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _mat_mul(m1, m2):
    """m = m1·m2（先施加 m2 后施加 m1，SVG transform 列表语义）。"""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2,
            a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def _mat_apply(m, x, y):
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


_TRANSFORM_RE = re.compile(r"([A-Za-z]+)\s*\(([^)]*)\)")


def parse_transform(attr):
    """解析 transform 属性为 6 元组矩阵列表（translate/scale/rotate/matrix）。

    未知变换函数或参数个数非法 → FigkitError('TRANSFORM_UNSUPPORTED'/'TRANSFORM_INVALID')。
    """
    if not attr:
        return []
    if not isinstance(attr, str):
        fail_command("TRANSFORM_INVALID", "transform 必须是字符串: %r" % (attr,))
    mats = []
    pos = 0
    for m in _TRANSFORM_RE.finditer(attr):
        if attr[pos:m.start()].strip(" ,\t\r\n"):
            fail_command("TRANSFORM_INVALID",
                         "transform 含无法解析的片段: %r" % attr)
        name = m.group(1).lower()
        args = [x for x in re.split(r"[\s,]+", m.group(2).strip()) if x]
        vals = []
        for x in args:
            v = _num(x)
            if v is None:
                fail_command("TRANSFORM_INVALID",
                             "transform %s 参数非有限数值: %r" % (name, x))
            vals.append(v)
        if name == "translate":
            if not 1 <= len(vals) <= 2:
                fail_command("TRANSFORM_INVALID", "translate 参数个数: %d" % len(vals))
            mats.append((1.0, 0.0, 0.0, 1.0, vals[0],
                         vals[1] if len(vals) > 1 else 0.0))
        elif name == "scale":
            if not 1 <= len(vals) <= 2:
                fail_command("TRANSFORM_INVALID", "scale 参数个数: %d" % len(vals))
            sx = vals[0]
            sy = vals[1] if len(vals) > 1 else sx
            mats.append((sx, 0.0, 0.0, sy, 0.0, 0.0))
        elif name == "rotate":
            if len(vals) not in (1, 3):
                fail_command("TRANSFORM_INVALID", "rotate 参数个数: %d" % len(vals))
            rad = math.radians(vals[0])
            cos_a, sin_a = math.cos(rad), math.sin(rad)
            if len(vals) == 3:
                cx, cy = vals[1], vals[2]
                mats.append((cos_a, sin_a, -sin_a, cos_a,
                             cx - cx * cos_a + cy * sin_a,
                             cy - cx * sin_a - cy * cos_a))
            else:
                mats.append((cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0))
        elif name == "matrix":
            if len(vals) != 6:
                fail_command("TRANSFORM_INVALID", "matrix 需要 6 个参数: %d" % len(vals))
            mats.append(tuple(vals))
        else:
            fail_command("TRANSFORM_UNSUPPORTED",
                         "不支持的变换函数 %r（模板子集限 translate/scale/rotate/matrix）"
                         % name, {"transform": attr})
        pos = m.end()
    if attr[pos:].strip(" ,\t\r\n"):
        fail_command("TRANSFORM_INVALID", "transform 含无法解析的尾部: %r" % attr)
    return mats


def apply_ctm(matrix, pt):
    """把点 pt 施加矩阵；matrix 可为单个 6 元组或矩阵列表（按序复合）。"""
    x, y = _pt(pt)
    if isinstance(matrix, (list, tuple)) and matrix and \
            isinstance(matrix[0], (list, tuple)):
        m = _mat_identity()
        for t in matrix:
            if len(t) != 6:
                fail_command("TRANSFORM_INVALID", "矩阵项不是 6 元组: %r" % (t,))
            m = _mat_mul(m, tuple(float(v) for v in t))
    else:
        if not isinstance(matrix, (list, tuple)) or len(matrix) != 6:
            fail_command("TRANSFORM_INVALID", "CTM 不是 6 元组: %r" % (matrix,))
        m = tuple(float(v) for v in matrix)
    if not all(math.isfinite(v) for v in m):
        fail_command("TRANSFORM_INVALID", "CTM 含非有限分量: %r" % (matrix,))
    return _mat_apply(m, x, y)


# ------------------------------------------------------------------ 几何内核
def seg_intersect(p1, p2, p3, p4):
    """线段严格相交判定：返回交点 (x,y) 或 None。共享端点/平行/共线不算。"""
    p1, p2, p3, p4 = _pt(p1, "p1"), _pt(p2, "p2"), _pt(p3, "p3"), _pt(p4, "p4")
    rx, ry = p2[0] - p1[0], p2[1] - p1[1]
    sx, sy = p4[0] - p3[0], p4[1] - p3[1]
    den = rx * sy - ry * sx
    scale = max(abs(rx * sy), abs(ry * sx), 1.0)
    if abs(den) <= ATOL * scale:
        return None  # 平行/共线
    qx, qy = p3[0] - p1[0], p3[1] - p1[1]
    t = (qx * sy - qy * sx) / den
    u = (qx * ry - qy * rx) / den
    if ATOL < t < 1.0 - ATOL and ATOL < u < 1.0 - ATOL:
        return (p1[0] + t * rx, p1[1] + t * ry)
    return None


def seg_intersects_polyline(seg, pts):
    """线段 seg=(p1,p2) 与折线 pts 的严格交点列表 [(x,y), ...]（有界去重）。"""
    p1, p2 = _pt(seg[0], "seg[0]"), _pt(seg[1], "seg[1]")
    if not isinstance(pts, (list, tuple)) or len(pts) > MAX_ELEMENTS:
        fail_command("INPUT_TOO_LARGE", "折线点数非法或超上限: %s"
                     % (len(pts) if isinstance(pts, (list, tuple)) else type(pts)))
    pts = [_pt(p, "pts[%d]" % i) for i, p in enumerate(pts)]
    hits = []
    for a, b in zip(pts, pts[1:]):
        p = seg_intersect(p1, p2, a, b)
        if p is not None and not any(_close(p[0], q[0]) and _close(p[1], q[1])
                                     for q in hits):
            hits.append(p)
    return hits


def rect_overlap(a, b):
    """两矩形交叠面积（px^2），不相交返回 0.0。"""
    a = _rect_norm(a, "a")
    b = _rect_norm(b, "b")
    ow = min(a[2], b[2]) - max(a[0], b[0])
    oh = min(a[3], b[3]) - max(a[1], b[1])
    return max(0.0, ow) * max(0.0, oh)


def point_in_rect(pt, r):
    """点是否落在矩形内（边界按容差外扩）。"""
    x, y = _pt(pt)
    r = _rect_norm(r)
    tol = ATOL + RTOL * max(abs(r[0]), abs(r[1]), abs(r[2]), abs(r[3]), 1.0)
    return r[0] - tol <= x <= r[2] + tol and r[1] - tol <= y <= r[3] + tol


def polygon_bbox(pts):
    """折线/多边形包围盒 (x0,y0,x1,y1)；空列表返回 None。非有限点忽略。"""
    if not pts:
        return None
    xs, ys = [], []
    for p in pts:
        try:
            x, y = float(p[0]), float(p[1])
        except (TypeError, ValueError, IndexError):
            continue
        if math.isfinite(x) and math.isfinite(y):
            xs.append(x)
            ys.append(y)
    if not xs:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def clip_segment(p1, p2, rect):
    """Cohen–Sutherland 线段裁剪。rect=(x0,y0,x1,y1)；返回 ((x0,y0),(x1,y1)) 或 None。"""
    x0, y0 = _pt(p1, "p1")
    x1, y1 = _pt(p2, "p2")
    xmin, ymin, xmax, ymax = _rect_norm(rect)
    INSIDE, LEFT, RIGHT, BOTTOM, TOP = 0, 1, 2, 4, 8

    def code(x, y):
        c = INSIDE
        if x < xmin:
            c |= LEFT
        elif x > xmax:
            c |= RIGHT
        if y < ymin:
            c |= BOTTOM
        elif y > ymax:
            c |= TOP
        return c

    c0, c1 = code(x0, y0), code(x1, y1)
    guard = 0
    while guard < 16:  # 迭代上界（理论上 4 次内收敛）
        guard += 1
        if not (c0 | c1):
            return ((x0, y0), (x1, y1))
        if c0 & c1:
            return None
        c = c0 or c1
        if c & TOP:
            x = x0 + (x1 - x0) * (ymax - y0) / (y1 - y0)
            y = ymax
        elif c & BOTTOM:
            x = x0 + (x1 - x0) * (ymin - y0) / (y1 - y0)
            y = ymin
        elif c & RIGHT:
            y = y0 + (y1 - y0) * (xmax - x0) / (x1 - x0)
            x = xmax
        else:
            y = y0 + (y1 - y0) * (xmin - x0) / (x1 - x0)
            x = xmin
        if c == c0:
            x0, y0 = x, y
            c0 = code(x0, y0)
        else:
            x1, y1 = x, y
            c1 = code(x1, y1)
    return None


def _seg_touch(p1, p2, p3, p4):
    """线段任意接触（含端点与共线重合），供边穿节点判定。"""
    rx, ry = p2[0] - p1[0], p2[1] - p1[1]
    sx, sy = p4[0] - p3[0], p4[1] - p3[1]
    den = rx * sy - ry * sx
    scale = max(abs(rx * sy), abs(ry * sx), 1.0)
    if abs(den) <= ATOL * scale:
        return _seg_overlap_len(p1, p2, p3, p4) > ATOL
    qx, qy = p3[0] - p1[0], p3[1] - p1[1]
    t = (qx * sy - qy * sx) / den
    u = (qx * ry - qy * rx) / den
    return -ATOL <= t <= 1.0 + ATOL and -ATOL <= u <= 1.0 + ATOL


def _seg_overlap_len(p1, p2, p3, p4):
    """共线线段重合长度（graph_tool 移植）。"""
    rx, ry = p2[0] - p1[0], p2[1] - p1[1]
    sx, sy = p4[0] - p3[0], p4[1] - p3[1]
    lr, ls = math.hypot(rx, ry), math.hypot(sx, sy)
    if lr < ATOL or ls < ATOL:
        return 0.0
    if abs(rx * sy - ry * sx) > 1e-6 * lr * ls:
        return 0.0
    dist = abs((p3[0] - p1[0]) * ry - (p3[1] - p1[1]) * rx) / lr
    if dist > 1.0:
        return 0.0
    ux, uy = rx / lr, ry / lr
    b0 = (p3[0] - p1[0]) * ux + (p3[1] - p1[1]) * uy
    b1 = (p4[0] - p1[0]) * ux + (p4[1] - p1[1]) * uy
    return max(0.0, min(lr, max(b0, b1)) - max(0.0, min(b0, b1)))


def _seg_hits_rect(p1, p2, rect, shrink=1.0):
    """线段是否穿越矩形（内缩 shrink 防擦边误报）。"""
    r = (rect[0] + shrink, rect[1] + shrink, rect[2] - shrink, rect[3] - shrink)
    if r[2] <= r[0] or r[3] <= r[1]:
        return point_in_rect(p1, rect) or point_in_rect(p2, rect)
    if point_in_rect(p1, r) or point_in_rect(p2, r):
        return True
    c = [(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])]
    for a, b in ((c[0], c[1]), (c[1], c[2]), (c[2], c[3]), (c[3], c[0])):
        if _seg_touch(p1, p2, a, b):
            return True
    return False


def _orientation_of(w, h):
    if _close(w, h, atol=ATOL, rtol=RTOL):
        return "square"
    return "landscape" if w > h else "portrait"


def node_layout_issues(nodes, edges, labels, canvas, margin=8):
    """节点-边-标签版面几何机检。返回 issue 列表，每项带 code 与定位字段。

    输入约定：
      nodes:  [{id, x, y, w, h}(中心) 或 {id, rect:(x0,y0,x1,y1)}]
      edges:  [{id, source, target, points?（缺省为两端点中心直线）}]
      labels: [{id/text, rect 或 x,y,w,h}]
      canvas: {width, height, orientation?（期望 portrait/landscape/square）}
    code ∈ NODE_OVERLAP / EDGE_CROSSING / EDGE_THROUGH_NODE / LABEL_OCCLUDED /
           OUT_OF_CANVAS / ORIENTATION_MISMATCH
    """
    if not isinstance(canvas, dict):
        fail_command("CANVAS_INVALID", "canvas 必须是 dict: %r" % (canvas,))
    W = _need_num(canvas.get("width"), "canvas.width")
    H = _need_num(canvas.get("height"), "canvas.height")
    if W <= 0 or H <= 0:
        fail_command("CANVAS_INVALID", "画布尺寸非正: %sx%s" % (W, H))
    margin = _need_num(margin, "margin")
    if margin < 0 or margin * 2 >= min(W, H):
        fail_command("CANVAS_INVALID", "margin 非法: %r（画布 %sx%s）" % (margin, W, H))
    nodes = list(nodes or [])
    edges = list(edges or [])
    labels = list(labels or [])
    if len(nodes) > MAX_NODES or len(edges) > MAX_EDGES or len(labels) > MAX_LABELS:
        fail_command("INPUT_TOO_LARGE",
                     "版面规模超上限: nodes=%d edges=%d labels=%d (上限 %d/%d/%d)"
                     % (len(nodes), len(edges), len(labels),
                        MAX_NODES, MAX_EDGES, MAX_LABELS))
    issues = []
    inner = (margin, margin, W - margin, H - margin)

    nmap = {}
    for i, n in enumerate(nodes):
        nid = str(n.get("id", "node%d" % i)) if isinstance(n, dict) else "node%d" % i
        r = _rect_of(n, "node[%s]" % nid)
        cx, cy = (r[0] + r[2]) / 2.0, (r[1] + r[3]) / 2.0
        nmap[nid] = {"id": nid, "rect": r, "cx": cx, "cy": cy}

    # 1) 节点越界
    for nid in sorted(nmap):
        r = nmap[nid]["rect"]
        if (r[0] < inner[0] - ATOL or r[1] < inner[1] - ATOL
                or r[2] > inner[2] + ATOL or r[3] > inner[3] + ATOL):
            issues.append({"code": "OUT_OF_CANVAS", "node": nid,
                           "rect": [round(v, 3) for v in r],
                           "canvas": [W, H], "margin": margin})

    # 2) 节点两两重叠
    nids = sorted(nmap)
    for i in range(len(nids)):
        for j in range(i + 1, len(nids)):
            a, b = nmap[nids[i]], nmap[nids[j]]
            area = rect_overlap(a["rect"], b["rect"])
            if area > OVERLAP_AREA_TOL:
                issues.append({"code": "NODE_OVERLAP",
                               "nodes": [a["id"], b["id"]],
                               "overlap_area": round(area, 3)})

    # 3) 边几何：越界 / 穿无关节点
    elist = []
    for i, e in enumerate(edges):
        eid = str(e.get("id", "edge%d" % i)) if isinstance(e, dict) else "edge%d" % i
        src, tgt = e.get("source"), e.get("target")
        pts = e.get("points")
        if pts:
            pts = [_pt(p, "edge[%s].points" % eid) for p in pts]
        elif src in nmap and tgt in nmap:
            pts = [(nmap[src]["cx"], nmap[src]["cy"]), (nmap[tgt]["cx"], nmap[tgt]["cy"])]
        else:
            fail_command("GEOMETRY_INPUT_INVALID",
                         "edge %s 缺 points 且端点不在 nodes 中: %r→%r"
                         % (eid, src, tgt))
        elist.append({"id": eid, "source": src, "target": tgt, "points": pts})
        for p in pts:
            if not point_in_rect(p, inner):
                issues.append({"code": "OUT_OF_CANVAS", "edge": eid,
                               "point": [round(p[0], 3), round(p[1], 3)],
                               "canvas": [W, H], "margin": margin})
                break
        own = {src, tgt}
        for nid in nids:
            if nid in own:
                continue
            r = nmap[nid]["rect"]
            for a, b in zip(pts, pts[1:]):
                if _seg_hits_rect(a, b, r):
                    issues.append({"code": "EDGE_THROUGH_NODE",
                                   "edge": eid, "node": nid})
                    break

    # 4) 边-边交叉（共享端点的边不计）
    checks = 0
    for i in range(len(elist)):
        for j in range(i + 1, len(elist)):
            ea, eb = elist[i], elist[j]
            if {ea["source"], ea["target"]} & {eb["source"], eb["target"]}:
                continue
            hit = None
            for a1, a2 in zip(ea["points"], ea["points"][1:]):
                for b1, b2 in zip(eb["points"], eb["points"][1:]):
                    checks += 1
                    if checks > MAX_SEG_PAIR_CHECKS:
                        fail_command("INPUT_TOO_LARGE",
                                     "边-边线段对比较超上限 %d" % MAX_SEG_PAIR_CHECKS)
                    p = seg_intersect(a1, a2, b1, b2)
                    if p is not None:
                        hit = p
                        break
                if hit is not None:
                    break
            if hit is not None:
                issues.append({"code": "EDGE_CROSSING",
                               "edges": [ea["id"], eb["id"]],
                               "point": [round(hit[0], 3), round(hit[1], 3)]})

    # 5) 标签遮挡/越界
    lrecs = []
    for i, lab in enumerate(labels):
        lid = str(lab.get("id") or lab.get("text") or "label%d" % i) \
            if isinstance(lab, dict) else "label%d" % i
        r = _rect_of(lab, "label[%s]" % lid)
        lrecs.append({"id": lid, "rect": r})
        if (r[0] < inner[0] - ATOL or r[1] < inner[1] - ATOL
                or r[2] > inner[2] + ATOL or r[3] > inner[3] + ATOL):
            issues.append({"code": "OUT_OF_CANVAS", "label": lid,
                           "rect": [round(v, 3) for v in r],
                           "canvas": [W, H], "margin": margin})
    for i, lab in enumerate(lrecs):
        for nid in nids:
            area = rect_overlap(lab["rect"], nmap[nid]["rect"])
            if area > OVERLAP_AREA_TOL:
                issues.append({"code": "LABEL_OCCLUDED", "label": lab["id"],
                               "against": "node:%s" % nid,
                               "overlap_area": round(area, 3)})
        for j in range(i + 1, len(lrecs)):
            area = rect_overlap(lab["rect"], lrecs[j]["rect"])
            if area > OVERLAP_AREA_TOL:
                issues.append({"code": "LABEL_OCCLUDED", "label": lab["id"],
                               "against": "label:%s" % lrecs[j]["id"],
                               "overlap_area": round(area, 3)})

    # 6) 朝向
    want = (canvas.get("orientation") or "").strip().lower()
    want = {"竖版": "portrait", "横版": "landscape"}.get(want, want)
    if want in ("portrait", "landscape", "square"):
        got = _orientation_of(W, H)
        if got != want:
            issues.append({"code": "ORIENTATION_MISMATCH",
                           "expected": want, "actual": got,
                           "canvas": [W, H]})
    return issues


# ------------------------------------------------------------------ 文本排版
def _char_em(ch):
    """em 字宽估计（graphics_tool 移植）：CJK=1.0，窄字符=0.30，数字=0.56。"""
    o = ord(ch)
    if o >= 0x2E80:
        return 1.0
    if ch == " ":
        return 0.30
    if ch in "iIlj.,;:'!|()[]/°":
        return 0.30
    if ch in "mwMW":
        return 0.85
    if ch.isdigit():
        return 0.56
    return 0.52


def _tokenize(line):
    """CJK 逐字可断；拉丁按词不断词；空格为独立可丢弃 token。"""
    tokens, buf = [], ""
    for ch in line:
        if ord(ch) >= 0x2E80 or ch == " ":
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(ch)
        else:
            buf += ch
    if buf:
        tokens.append(buf)
    return tokens


def _wrap_measure(text, font_px, width_px):
    """返回 (行数, 需要高度px, 不可断超宽token列表)。"""
    lines = 0
    unbreakable = []
    for raw in str(text).split("\n"):
        tokens = _tokenize(raw)
        cur = 0.0
        lines += 1
        for tok in tokens:
            w = sum(_char_em(c) for c in tok) * font_px
            if tok.strip() == "":
                if cur + w <= width_px:
                    cur += w
                continue
            if w > width_px:
                unbreakable.append(tok)
            if cur > 0 and cur + w > width_px:
                lines += 1
                cur = w
            else:
                cur += w
    return lines, lines * font_px * LINE_SPACING, unbreakable


def _box4(box, name="box"):
    """box 统一为 (x, y, w, h)。接受 dict{x,y,w,h} 或 4 元组（视为 x,y,w,h）。"""
    if isinstance(box, dict):
        return (_need_num(box.get("x", 0), name + ".x"),
                _need_num(box.get("y", 0), name + ".y"),
                _need_num(box.get("w", 0), name + ".w"),
                _need_num(box.get("h", 0), name + ".h"))
    if isinstance(box, (list, tuple)) and len(box) == 4:
        return tuple(_need_num(v, name) for v in box)
    fail_command("GEOMETRY_INPUT_INVALID", "%s 结构非法: %r" % (name, box))


def text_layout_issues(items, box, font_size, role_sizes=None, max_overlap=0.0):
    """文本排版实算：换行/溢出/重叠/字号过小/同角色失衡/越界，每项带定位。

    items: [{id?, text, box:{x,y,w,h}, font_size?, role?}]
    box:   画布盒 {x,y,w,h} 或 (x,y,w,h)
    font_size: 条目缺省字号
    role_sizes: {role: 期望字号 或 (lo,hi) 或 [允许值...]}，偏差超容差报 FONT_SIZE_MISMATCH
    max_overlap: 文本盒允许的最大两两交叠面积
    code ∈ TEXT_OVERFLOW / TEXT_OVERLAP / FONT_TOO_SMALL / FONT_IMBALANCE /
           FONT_SIZE_MISMATCH / OUT_OF_BOUNDS
    """
    bx, by, bw, bh = _box4(box, "canvas")
    base_fs = _need_num(font_size, "font_size")
    if base_fs <= 0:
        fail_command("GEOMETRY_INPUT_INVALID", "font_size 非正: %r" % font_size)
    max_overlap = float(max_overlap or 0.0)
    items = list(items or [])
    if len(items) > MAX_TEXT_ITEMS:
        fail_command("INPUT_TOO_LARGE", "文本条目超上限 %d: %d"
                     % (MAX_TEXT_ITEMS, len(items)))
    issues = []
    recs = []
    for i, it in enumerate(items):
        iid = str(it.get("id", "text%d" % i)) if isinstance(it, dict) else "text%d" % i
        text = str(it.get("text", ""))
        ib = _box4(it.get("box", {}), "text[%s].box" % iid)
        fs = _num(it.get("font_size")) or base_fs
        role = str(it.get("role", "label"))
        recs.append({"id": iid, "text": text, "box": ib, "fs": fs, "role": role})
        # 越界
        if (ib[0] < bx - ATOL or ib[1] < by - ATOL
                or ib[0] + ib[2] > bx + bw + ATOL or ib[1] + ib[3] > by + bh + ATOL):
            issues.append({"code": "OUT_OF_BOUNDS", "id": iid,
                           "box": [round(v, 3) for v in ib],
                           "canvas": [bx, by, bw, bh]})
        # 字号过小
        if fs < MIN_FONT_PT - ATOL:
            issues.append({"code": "FONT_TOO_SMALL", "id": iid,
                           "font_size": fs, "min_font_size": MIN_FONT_PT})
        # 换行/溢出
        nlines, need_h, unbreakable = _wrap_measure(text, fs, max(ib[2], 0.0))
        tol_h = ATOL + RTOL * max(ib[3], 1.0)
        if need_h > ib[3] + tol_h or unbreakable:
            issues.append({"code": "TEXT_OVERFLOW", "id": iid,
                           "needed_height": round(need_h, 3),
                           "box_height": round(ib[3], 3), "lines": nlines,
                           "unbreakable_tokens": unbreakable[:8]})
    # 两两重叠
    for i in range(len(recs)):
        for j in range(i + 1, len(recs)):
            a, b = recs[i]["box"], recs[j]["box"]
            area = rect_overlap((a[0], a[1], a[0] + a[2], a[1] + a[3]),
                                (b[0], b[1], b[0] + b[2], b[1] + b[3]))
            if area > max_overlap + ATOL:
                issues.append({"code": "TEXT_OVERLAP",
                               "ids": [recs[i]["id"], recs[j]["id"]],
                               "overlap_area": round(area, 3)})
    # 同角色字号失衡
    by_role = {}
    for r in recs:
        by_role.setdefault(r["role"], []).append((r["id"], r["fs"]))
    for role in sorted(by_role):
        fonts = [fs for _, fs in by_role[role]]
        if len(fonts) > 1 and min(fonts) > 0 \
                and max(fonts) / min(fonts) > MAX_FONT_RATIO + RTOL:
            issues.append({"code": "FONT_IMBALANCE", "role": role,
                           "font_sizes": sorted(fonts),
                           "max_ratio": MAX_FONT_RATIO})
    # role_sizes 期望匹配
    if role_sizes:
        for r in recs:
            spec = role_sizes.get(r["role"])
            if spec is None:
                continue
            ok = True
            if isinstance(spec, (int, float)):
                ok = _close(r["fs"], float(spec), atol=0.5, rtol=0.05)
            elif isinstance(spec, (list, tuple)) and len(spec) == 2 \
                    and all(isinstance(v, (int, float)) for v in spec):
                ok = float(spec[0]) - 0.5 - ATOL <= r["fs"] <= float(spec[1]) + 0.5 + ATOL
            elif isinstance(spec, (list, tuple)):
                ok = any(_close(r["fs"], float(s), atol=0.5, rtol=0.05) for s in spec)
            if not ok:
                issues.append({"code": "FONT_SIZE_MISMATCH", "id": r["id"],
                               "role": r["role"], "font_size": r["fs"],
                               "expected": spec})
    return issues


# ------------------------------------------------------------------ SVG 解析
COLOR_ATTRS = ("fill", "stroke", "stop-color", "flood-color", "color")
_STYLE_INHERIT = ("stroke", "fill", "stroke-width", "font-size",
                  "font-family", "text-anchor")
_PATH_TOKEN = re.compile(r"[MmLlHhVvZzCcSsQqTtAa]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_PATH_ARGC = {"C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}


def _lname(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _locator(el, index):
    eid = el.get("id")
    return "%s#%s" % (_lname(el.tag), eid) if eid else "%s[%d]" % (_lname(el.tag), index)


def _style_pairs(el):
    pairs = {}
    for part in (el.get("style") or "").split(";"):
        if ":" in part:
            key, val = part.split(":", 1)
            pairs[key.strip().lower()] = val.strip()
    return pairs


def _load_svg_root(path_or_text):
    """读入并解析 SVG，返回 (root_element, raw_text)。一切失败 → SVG_PARSE_ERROR。"""
    if hasattr(path_or_text, "read"):
        try:
            raw = path_or_text.read()
        except OSError as exc:
            fail_command("FILE_UNREADABLE", "SVG 读取失败: %s" % exc)
        if isinstance(raw, bytes):
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                fail_command("ENCODING_UNKNOWN", "SVG 不是合法 UTF-8")
        else:
            text = raw
    elif isinstance(path_or_text, (str, os.PathLike)):
        s = str(path_or_text)
        if "<" in s or len(s) > 512:
            text = s  # 视为内联 SVG 文本
        else:
            if not os.path.isfile(s):
                fail_command("INPUT_NOT_FOUND", "SVG 文件不存在: %s" % s, {"path": s})
            if os.path.getsize(s) > MAX_SVG_BYTES:
                fail_command("INPUT_TOO_LARGE", "SVG 超过 %d 字节上限: %s"
                             % (MAX_SVG_BYTES, s))
            try:
                with open(s, "rb") as fh:
                    text = fh.read(MAX_SVG_BYTES + 1).decode("utf-8-sig")
            except UnicodeDecodeError:
                fail_command("ENCODING_UNKNOWN", "SVG 不是合法 UTF-8: %s" % s)
            except OSError as exc:
                fail_command("FILE_UNREADABLE", "SVG 读取失败 %s: %s" % (s, exc))
    else:
        fail_command("SVG_PARSE_ERROR", "不支持的输入类型: %s" % type(path_or_text))
    if len(text) > MAX_SVG_BYTES:
        fail_command("INPUT_TOO_LARGE", "SVG 文本超过 %d 字符上限" % MAX_SVG_BYTES)
    # 实体膨胀（billion laughs）防御：拒绝 DTD/ENTITY
    if "<!ENTITY" in text or "<!DOCTYPE" in text:
        fail_command("SVG_PARSE_ERROR",
                     "SVG 含 DOCTYPE/ENTITY 声明，为防实体膨胀拒绝解析")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        fail_command("SVG_PARSE_ERROR", "XML 解析失败: %s" % exc)
    except RecursionError:
        fail_command("SVG_PARSE_ERROR", "XML 嵌套过深（疑似恶意输入）")
    if _lname(root.tag) != "svg":
        fail_command("SVG_PARSE_ERROR", "根元素不是 <svg>: <%s>" % _lname(root.tag))
    return root, text


def _path_points_tolerant(d):
    """容错提取 path 折线点：M/L/H/V/Z 精确；C/S/Q/T/A 只取终点并置 has_curves。"""
    d = d or ""
    tokens = _PATH_TOKEN.findall(d)
    rest = _PATH_TOKEN.sub("", d)
    if re.search(r"[A-Za-z]", rest):
        fail_command("SVG_PARSE_ERROR", "path d 含无法解析的字符: %r" % d[:200])
    pts = []
    has_curves = False
    i, cmd = 0, None
    x = y = x0 = y0 = 0.0
    guard = 0
    while i < len(tokens):
        guard += 1
        if guard > MAX_ELEMENTS * 8:
            fail_command("INPUT_TOO_LARGE", "path 命令数超上限")
        t = tokens[i]
        if re.fullmatch(r"[A-Za-z]", t):
            cmd = t
            i += 1
            if cmd in "Zz":
                pts.append((x0, y0))
                x, y = x0, y0
            continue
        if cmd is None:
            fail_command("SVG_PARSE_ERROR", "path 以数字开头: %r" % d[:200])
        rel = cmd.islower()
        c = cmd.upper()
        try:
            if c == "M":
                nx, ny = float(tokens[i]), float(tokens[i + 1])
                i += 2
                if rel:
                    nx, ny = x + nx, y + ny
                x, y = nx, ny
                x0, y0 = x, y
                pts.append((x, y))
                cmd = "l" if rel else "L"
            elif c == "L":
                nx, ny = float(tokens[i]), float(tokens[i + 1])
                i += 2
                if rel:
                    nx, ny = x + nx, y + ny
                x, y = nx, ny
                pts.append((x, y))
            elif c == "H":
                nx = float(tokens[i])
                i += 1
                x = x + nx if rel else nx
                pts.append((x, y))
            elif c == "V":
                ny = float(tokens[i])
                i += 1
                y = y + ny if rel else ny
                pts.append((x, y))
            elif c in _PATH_ARGC:
                has_curves = True
                n = _PATH_ARGC[c]
                args = tokens[i:i + n]
                if len(args) < n:
                    fail_command("SVG_PARSE_ERROR", "path 命令 %s 参数不足" % c)
                i += n
                nx, ny = float(args[-2]), float(args[-1])
                if rel:
                    nx, ny = x + nx, y + ny
                x, y = nx, ny
                pts.append((x, y))
            else:
                fail_command("SVG_PARSE_ERROR", "未知 path 命令 %r" % cmd)
        except (ValueError, IndexError):
            fail_command("SVG_PARSE_ERROR", "path d 数值解析失败: %r" % d[:200])
    for p in pts:
        if not _finite(p[0], p[1]):
            fail_command("SVG_PARSE_ERROR", "path 含非有限坐标: %r" % d[:200])
    return pts, has_curves


def parse_svg(path_or_text):
    """解析 SVG（路径/文本/文件对象均可），返回结构化 dict。

    失败一律 FigkitError('SVG_PARSE_ERROR', ...)，绝不抛 ElementTree 裸异常。
    """
    root, _raw = _load_svg_root(path_or_text)

    # root_attrs
    vb_raw = root.get("viewBox")
    viewbox = None
    if vb_raw:
        parts = [p for p in re.split(r"[\s,]+", vb_raw.strip()) if p]
        if len(parts) != 4:
            fail_command("SVG_PARSE_ERROR", "viewBox 需要 4 个数值: %r" % vb_raw)
        vals = []
        for p in parts:
            v = _num(p)
            if v is None:
                fail_command("SVG_PARSE_ERROR",
                             "viewBox 含非有限数值: %r" % vb_raw)
            vals.append(v)
        viewbox = vals
    width = _num(root.get("width"))
    height = _num(root.get("height"))
    if root.get("width") is not None and width is None:
        fail_command("SVG_PARSE_ERROR", "width 非有限数值: %r" % root.get("width"))
    if root.get("height") is not None and height is None:
        fail_command("SVG_PARSE_ERROR", "height 非有限数值: %r" % root.get("height"))
    if width is None and viewbox:
        width = viewbox[2]
    if height is None and viewbox:
        height = viewbox[3]

    out = {
        "root_attrs": {"viewBox": viewbox, "width": width, "height": height},
        "elements": [], "texts": [], "paths": [], "rects": [], "images": [],
        "markers": [], "anchors": {},
        "line_widths": set(), "font_families": set(), "font_sizes": set(),
        "colors": [],
    }
    root_rec = {"tag": "svg", "attrs": dict(root.attrib), "children": [],
                "locator": "svg[0]"}
    out["elements"].append(root_rec)

    # 迭代 DFS：显式栈 + 深度/总数上界（绝不依赖递归深度）
    stack = [(root, 0, _mat_identity(), {}, root_rec, 0)]
    count = 1
    while stack:
        el, depth, ctm, inherited, rec, my_index = stack.pop()
        style = dict(inherited)
        sp = _style_pairs(el)
        for k in _STYLE_INHERIT:
            if sp.get(k) is not None:
                style[k] = sp[k]
            if el.get(k) is not None:
                style[k] = el.get(k)
        try:
            own_mats = parse_transform(el.get("transform"))
        except FigkitError:
            raise
        ctm2 = ctm
        for m in own_mats:
            ctm2 = _mat_mul(ctm2, m)

        tag = _lname(el.tag)
        loc = rec["locator"]

        # 颜色收集（属性 + style 内）
        for attr in COLOR_ATTRS:
            raw = el.get(attr)
            if raw:
                out["colors"].append({"value": raw, "where": attr, "locator": loc})
            if sp.get(attr):
                out["colors"].append({"value": sp[attr],
                                      "where": "style:" + attr, "locator": loc})
        # 线宽/字体收集
        sw = el.get("stroke-width") or sp.get("stroke-width")
        if sw is not None:
            v = _num(sw)
            if v is not None:
                out["line_widths"].add(v)
        fs = el.get("font-size") or sp.get("font-size")
        if fs is not None:
            v = _num(fs)
            if v is not None:
                out["font_sizes"].add(v)
        fam = el.get("font-family") or sp.get("font-family")
        if fam:
            out["font_families"].add(fam.strip())
        # data-* 锚点
        for k, v in el.attrib.items():
            if k.startswith("data-"):
                out["anchors"].setdefault(v, []).append(
                    {"tag": tag, "locator": loc, "attr": k, "id": el.get("id")})

        if tag == "text":
            content = "".join(el.itertext()).strip()
            rx = _num(el.get("x")) or 0.0
            ry = _num(el.get("y")) or 0.0
            cx, cy = _mat_apply(ctm2, rx, ry)
            out["texts"].append({
                "content": content, "x": cx, "y": cy,
                "font_size": _num(style.get("font-size")),
                "font_family": (style.get("font-family") or "").split(",")[0].strip() or None,
                "fill": style.get("fill"),
                "anchor": style.get("text-anchor", "start"),
                "locator": loc,
            })
        elif tag == "path":
            d = el.get("d") or ""
            pts, has_curves = _path_points_tolerant(d)
            out["paths"].append({
                "d": d, "points": pts, "has_curves": has_curves,
                "stroke": style.get("stroke"),
                "stroke_width": _num(style.get("stroke-width")),
                "fill": style.get("fill"), "locator": loc,
            })
        elif tag == "rect":
            out["rects"].append({
                "x": _num(el.get("x")) or 0.0, "y": _num(el.get("y")) or 0.0,
                "width": _num(el.get("width")), "height": _num(el.get("height")),
                "fill": style.get("fill"), "stroke": style.get("stroke"),
                "stroke_width": _num(style.get("stroke-width")),
                "locator": loc,
            })
        elif tag == "image":
            out["images"].append(loc)
        elif tag == "marker":
            out["markers"].append({"id": el.get("id"), "locator": loc,
                                   "attrs": dict(el.attrib)})

        children = list(el)
        for ci in range(len(children) - 1, -1, -1):
            child = children[ci]
            count += 1
            if count > MAX_ELEMENTS:
                fail_command("INPUT_TOO_LARGE",
                             "SVG 元素数超上限 %d" % MAX_ELEMENTS)
            if depth + 1 > MAX_DEPTH:
                fail_command("SVG_PARSE_ERROR",
                             "SVG 嵌套深度超上限 %d" % MAX_DEPTH)
            crec = {"tag": _lname(child.tag), "attrs": dict(child.attrib),
                    "children": [], "locator": _locator(child, count)}
            rec["children"].append(crec)
            out["elements"].append(crec)
            stack.append((child, depth + 1, ctm2, style, crec, count))
    return out


def svg_is_vector_editable(path):
    """判定 SVG 是否为可编辑矢量稿：文字仍是 <text>、无内嵌位图、data 锚点数。"""
    info = parse_svg(path)
    raw = ""
    if isinstance(path, (str, os.PathLike)) and os.path.isfile(str(path)):
        try:
            with open(str(path), "rb") as fh:
                raw = fh.read(MAX_SVG_BYTES).decode("utf-8", "ignore")
        except OSError:
            raw = ""
    notes = []
    text_els = [t for t in info["texts"] if t["content"]]
    text_as_text = len(text_els) > 0
    if not text_as_text:
        notes.append("no_text_elements: 未发现任何含内容的 <text>，文字可能已转曲")
    has_raster = bool(info["images"]) or "data:image" in raw or "base64," in raw
    if info["images"]:
        notes.append("embedded_raster: 检出 <image> 元素 %d 个" % len(info["images"]))
    if "data:image" in raw or "base64," in raw:
        notes.append("embedded_raster: 检出 data:image/base64 内嵌位图痕迹")
    data_elements = sum(len(v) for v in info["anchors"].values())
    if data_elements == 0:
        notes.append("no_data_anchors: 未发现 data-* 语义锚点")
    sizes = [t["font_size"] for t in info["texts"] if t["font_size"] is not None]
    min_font = min(sizes) if sizes else None
    if min_font is not None and min_font < MIN_FONT_PT:
        notes.append("tiny_font: 最小字号 %.2f 低于 %.1f" % (min_font, MIN_FONT_PT))
    if info["paths"] and not text_els:
        n_curve = sum(1 for p in info["paths"] if p.get("has_curves"))
        if n_curve:
            notes.append("outline_suspect: 无 <text> 但存在 %d 条含曲线 path，"
                         "疑似文字转曲" % n_curve)
    return {
        "text_as_text": text_as_text,
        "has_embedded_raster": has_raster,
        "data_elements": data_elements,
        "min_font_size": min_font,
        "notes": notes,
    }


# ------------------------------------------------------------------ 光栅化
# 5x7 列主序点阵字体（svgmini 移植）：bit0=最上一行，小写按大写渲染。
FONT5x7 = {
    " ": [0x00, 0x00, 0x00, 0x00, 0x00],
    "0": [0x3E, 0x51, 0x49, 0x45, 0x3E], "1": [0x00, 0x42, 0x7F, 0x40, 0x00],
    "2": [0x42, 0x61, 0x51, 0x49, 0x46], "3": [0x21, 0x41, 0x45, 0x4B, 0x31],
    "4": [0x18, 0x14, 0x12, 0x7F, 0x10], "5": [0x27, 0x45, 0x45, 0x45, 0x39],
    "6": [0x3C, 0x4A, 0x49, 0x49, 0x30], "7": [0x01, 0x71, 0x09, 0x05, 0x03],
    "8": [0x36, 0x49, 0x49, 0x49, 0x36], "9": [0x06, 0x49, 0x49, 0x29, 0x1E],
    "A": [0x7E, 0x11, 0x11, 0x11, 0x7E], "B": [0x7F, 0x49, 0x49, 0x49, 0x36],
    "C": [0x3E, 0x41, 0x41, 0x41, 0x22], "D": [0x7F, 0x41, 0x41, 0x22, 0x1C],
    "E": [0x7F, 0x49, 0x49, 0x49, 0x41], "F": [0x7F, 0x09, 0x09, 0x09, 0x01],
    "G": [0x3E, 0x41, 0x49, 0x49, 0x7A], "H": [0x7F, 0x08, 0x08, 0x08, 0x7F],
    "I": [0x00, 0x41, 0x7F, 0x41, 0x00], "J": [0x20, 0x40, 0x41, 0x3F, 0x01],
    "K": [0x7F, 0x08, 0x14, 0x22, 0x41], "L": [0x7F, 0x40, 0x40, 0x40, 0x40],
    "M": [0x7F, 0x02, 0x0C, 0x02, 0x7F], "N": [0x7F, 0x04, 0x08, 0x10, 0x7F],
    "O": [0x3E, 0x41, 0x41, 0x41, 0x3E], "P": [0x7F, 0x09, 0x09, 0x09, 0x06],
    "Q": [0x3E, 0x41, 0x51, 0x21, 0x5E], "R": [0x7F, 0x09, 0x19, 0x29, 0x46],
    "S": [0x46, 0x49, 0x49, 0x49, 0x31], "T": [0x01, 0x01, 0x7F, 0x01, 0x01],
    "U": [0x3F, 0x40, 0x40, 0x40, 0x3F], "V": [0x1F, 0x20, 0x40, 0x20, 0x1F],
    "W": [0x3F, 0x40, 0x38, 0x40, 0x3F], "X": [0x63, 0x14, 0x08, 0x14, 0x63],
    "Y": [0x07, 0x08, 0x70, 0x08, 0x07], "Z": [0x61, 0x51, 0x49, 0x45, 0x43],
    "-": [0x08, 0x08, 0x08, 0x08, 0x08], "#": [0x14, 0x7F, 0x14, 0x7F, 0x14],
    ".": [0x00, 0x60, 0x60, 0x00, 0x00], ":": [0x00, 0x36, 0x36, 0x00, 0x00],
    "/": [0x20, 0x10, 0x08, 0x04, 0x02], "(": [0x00, 0x1C, 0x22, 0x41, 0x00],
    ")": [0x00, 0x41, 0x22, 0x1C, 0x00], "_": [0x40, 0x40, 0x40, 0x40, 0x40],
    "=": [0x14, 0x14, 0x14, 0x14, 0x14], ",": [0x00, 0x50, 0x30, 0x00, 0x00],
    "+": [0x08, 0x08, 0x3E, 0x08, 0x08], "%": [0x23, 0x13, 0x08, 0x64, 0x62],
    "<": [0x08, 0x14, 0x22, 0x41, 0x00], ">": [0x00, 0x41, 0x22, 0x14, 0x08],
    "'": [0x00, 0x05, 0x03, 0x00, 0x00], '"': [0x00, 0x07, 0x00, 0x07, 0x00],
}
_UNKNOWN_GLYPH = [0x7F, 0x41, 0x41, 0x41, 0x7F]


class _Canvas:
    """白底 RGB 像素缓冲；所有绘制经裁剪有界，超大坐标不会挂死。"""

    def __init__(self, width, height):
        self.w = width
        self.h = height
        self.px = bytearray(b"\xff" * width * height * 3)

    def set(self, x, y, color):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.px[i:i + 3] = bytes(color)

    def brush(self, x, y, half, color):
        for dy in range(-half, half + 1):
            for dx in range(-half, half + 1):
                self.set(x + dx, y + dy, color)

    def hline(self, x0, x1, y, color):
        if y < 0 or y >= self.h:
            return
        if x0 > x1:
            x0, x1 = x1, x0
        x0 = max(0, x0)
        x1 = min(self.w - 1, x1)
        if x1 < x0:
            return
        row = (y * self.w + x0) * 3
        self.px[row:row + (x1 - x0 + 1) * 3] = bytes(color) * (x1 - x0 + 1)

    def line(self, x0, y0, x1, y1, color, width=1):
        if not _finite(x0, y0, x1, y1):
            return
        m = max(self.w, self.h)
        seg = clip_segment((x0, y0), (x1, y1), (-m, -m, self.w + m, self.h + m))
        if seg is None:
            return
        (x0, y0), (x1, y1) = seg
        x0, y0, x1, y1 = (int(round(x0)), int(round(y0)),
                          int(round(x1)), int(round(y1)))
        half = max(0, min(m, (int(width) - 1) // 2))
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:  # Bresenham：步数 <= dx+dy，已被裁剪有界
            self.brush(x0, y0, half, color)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def polyline(self, pts, color, width=1, close=False):
        for i in range(len(pts) - 1):
            self.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], color, width)
        if close and len(pts) > 2:
            self.line(pts[-1][0], pts[-1][1], pts[0][0], pts[0][1], color, width)

    def fill_polygon(self, pts, color):
        if len(pts) < 3:
            return
        ys = [p[1] for p in pts]
        if not _finite(min(ys), max(ys)):
            return
        m = max(self.w, self.h)
        y_min = max(int(round(min(ys))), -m)
        y_max = min(int(round(max(ys))), self.h + m)
        n = len(pts)
        for y in range(y_min, y_max + 1):
            xs = []
            for i in range(n):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % n]
                if (y1 <= y < y2) or (y2 <= y < y1):
                    xs.append(x1 + (y - y1) * (x2 - x1) / float(y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.hline(int(round(xs[i])), int(round(xs[i + 1])), y, color)

    def circle(self, cx, cy, r, stroke, fill, width=1):
        if not _finite(cx, cy, r) or r < 0:
            return
        m = max(self.w, self.h)
        r = min(r, 4.0 * m + 100.0)  # 超大半径裁剪
        if fill is not None:
            iy = int(round(r))
            lo = max(-iy, int(round(-cy)) - m)
            hi = min(iy, int(round(self.h - cy)) + m)
            for dy in range(lo, hi + 1):
                dx = int(round((r * r - dy * dy) ** 0.5)) if r * r >= dy * dy else 0
                self.hline(int(round(cx - dx)), int(round(cx + dx)),
                           int(round(cy + dy)), fill)
        if stroke is not None:
            steps = max(24, min(MAX_CIRCLE_STEPS, int(6.2832 * r * 2)))
            prev = None
            for i in range(steps + 1):
                t = 6.283185307179586 * i / steps
                p = (cx + r * math.cos(t), cy + r * math.sin(t))
                if prev is not None:
                    self.line(prev[0], prev[1], p[0], p[1], stroke, width)
                prev = p

    def text(self, x, y, s, color, font_size=8, anchor="start"):
        if not _finite(x, y, font_size) or font_size <= 0:
            return
        factor = max(1, min(MAX_TEXT_FACTOR, int(round(font_size / 8.0))))
        adv = 6 * factor
        width_px = max(0, len(s) * adv - factor)
        if anchor == "middle":
            x -= width_px / 2.0
        elif anchor == "end":
            x -= width_px
        cx = int(round(x))
        top = int(round(y)) - 7 * factor  # y 为基线
        for ch in s:
            if not (cx + 5 * factor < 0 or cx > self.w
                    or top > self.h or top + 7 * factor < 0):
                glyph = FONT5x7.get(ch, FONT5x7.get(ch.upper(), _UNKNOWN_GLYPH))
                for col in range(5):
                    bits = glyph[col]
                    for row in range(7):
                        if bits >> row & 1:
                            for dy in range(factor):
                                for dx in range(factor):
                                    self.set(cx + col * factor + dx,
                                             top + row * factor + dy, color)
            cx += adv


_RENDER_SUBSET = ("svg", "g", "rect", "line", "circle", "polyline", "path",
                  "text", "defs", "title", "desc", "metadata")
_PATH_TOKEN_STRICT = re.compile(
    r"[MmLlHhVvZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _parse_path_strict(d):
    """严格子集 path 解析：仅 M/L/H/V/Z（含小写相对），其他命令显式拒绝。"""
    d = d or ""
    rest = _PATH_TOKEN_STRICT.sub("", d)
    bad = re.findall(r"[A-Za-z]", rest)
    if bad:
        fail_command("SVG_FEATURE_UNSUPPORTED",
                     "不支持的路径命令 %r（模板子集限 M/L/H/V/Z）" % bad[0],
                     {"d": d[:200]})
    tokens = _PATH_TOKEN_STRICT.findall(d)
    pts = []
    i, cmd = 0, None
    x = y = x0 = y0 = 0.0
    while i < len(tokens):
        t = tokens[i]
        if re.fullmatch(r"[A-Za-z]", t):
            cmd = t
            i += 1
            if cmd in "Zz":
                pts.append((x0, y0))
                x, y = x0, y0
            continue
        if cmd is None:
            fail_command("SVG_PARSE_ERROR", "path 以数字开头: %r" % d[:200])
        rel = cmd.islower()
        c = cmd.upper()
        try:
            if c == "M":
                nx, ny = float(tokens[i]), float(tokens[i + 1])
                i += 2
                if rel:
                    nx, ny = x + nx, y + ny
                x, y = nx, ny
                x0, y0 = x, y
                pts.append((x, y))
                cmd = "l" if rel else "L"
            elif c == "L":
                nx, ny = float(tokens[i]), float(tokens[i + 1])
                i += 2
                if rel:
                    nx, ny = x + nx, y + ny
                x, y = nx, ny
                pts.append((x, y))
            elif c == "H":
                nx = float(tokens[i])
                i += 1
                x = x + nx if rel else nx
                pts.append((x, y))
            elif c == "V":
                ny = float(tokens[i])
                i += 1
                y = y + ny if rel else ny
                pts.append((x, y))
            else:
                fail_command("SVG_FEATURE_UNSUPPORTED",
                             "不支持的路径命令 %r（模板子集限 M/L/H/V/Z）" % cmd,
                             {"d": d[:200]})
        except (ValueError, IndexError):
            fail_command("SVG_PARSE_ERROR", "path d 数值解析失败: %r" % d[:200])
    return pts


def _render_color(raw, where):
    """渲染用颜色解析；url(#...) 渐变引用显式报不支持。"""
    if raw is None:
        return None
    if isinstance(raw, str) and raw.strip().lower().startswith("url("):
        fail_command("SVG_FEATURE_UNSUPPORTED",
                     "%s=%r 渐变/图案引用不在模板子集内" % (where, raw))
    return normalize_color(raw)


def _render_element(el, canvas, mat, inherited, counter):
    kind = _lname(el.tag)
    if kind in ("title", "desc", "metadata", "defs"):
        return  # 不参与渲染；defs 子树整体跳过
    if kind not in _RENDER_SUBSET:
        fail_command("SVG_FEATURE_UNSUPPORTED",
                     "元素 <%s> 不在渲染子集 %s 内" % (kind, "/".join(_RENDER_SUBSET)),
                     {"tag": kind})
    for a in ("marker-start", "marker-end", "marker-mid", "clip-path", "mask", "filter"):
        if el.get(a) is not None:
            fail_command("SVG_FEATURE_UNSUPPORTED",
                         "属性 %s 不在渲染子集内" % a, {"tag": kind})
    style = dict(inherited)
    sp = _style_pairs(el)
    for k in _STYLE_INHERIT:
        if sp.get(k) is not None:
            style[k] = sp[k]
        if el.get(k) is not None:
            style[k] = el.get(k)
    for m in parse_transform(el.get("transform")):
        mat = _mat_mul(mat, m)
    stroke = _render_color(style.get("stroke"), "stroke")
    fill = _render_color(style.get("fill"), "fill")
    sw = _num(style.get("stroke-width"))
    sw = 1.0 if sw is None else sw
    a, b, c, d, e, f = mat
    det_scale = (abs(a * d - b * c) ** 0.5) or 1.0
    sw_dev = max(1, int(round(sw * det_scale)))

    def P(x, y):
        return _mat_apply(mat, float(x), float(y))

    if kind in ("svg", "g"):
        for child in el:
            counter[0] += 1
            if counter[0] > MAX_ELEMENTS:
                fail_command("INPUT_TOO_LARGE", "渲染元素数超上限 %d" % MAX_ELEMENTS)
            _render_element(child, canvas, mat, style, counter)
    elif kind == "rect":
        x = _num(el.get("x")) or 0.0
        y = _num(el.get("y")) or 0.0
        w = _num(el.get("width")) or 0.0
        h = _num(el.get("height")) or 0.0
        if w < 0 or h < 0:
            fail_command("SVG_PARSE_ERROR", "rect 宽/高为负: %sx%s" % (w, h))
        pts = [P(x, y), P(x + w, y), P(x + w, y + h), P(x, y + h)]
        if fill is not None:
            canvas.fill_polygon(pts, fill)
        if stroke is not None:
            canvas.polyline(pts, stroke, sw_dev, close=True)
    elif kind == "line":
        if stroke is not None:
            canvas.line(*P(_num(el.get("x1")) or 0.0, _num(el.get("y1")) or 0.0),
                        *P(_num(el.get("x2")) or 0.0, _num(el.get("y2")) or 0.0),
                        stroke, sw_dev)
    elif kind == "polyline":
        nums = []
        for tok in re.split(r"[\s,]+", (el.get("points") or "").strip()):
            if not tok:
                continue
            v = _num(tok)
            if v is None:
                fail_command("SVG_PARSE_ERROR", "polyline points 含非数值: %r" % tok)
            nums.append(v)
        if len(nums) % 2:
            fail_command("SVG_PARSE_ERROR", "polyline points 个数为奇数")
        pts = [P(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
        if fill is not None and len(pts) > 2:
            canvas.fill_polygon(pts + [pts[0]], fill)
        if stroke is not None:
            canvas.polyline(pts, stroke, sw_dev)
    elif kind == "circle":
        cx, cy = P(_num(el.get("cx")) or 0.0, _num(el.get("cy")) or 0.0)
        r = (_num(el.get("r")) or 0.0) * det_scale
        canvas.circle(cx, cy, r, stroke, fill, sw_dev)
    elif kind == "path":
        pts = [P(x, y) for x, y in _parse_path_strict(el.get("d", ""))]
        closed = bool(re.search(r"[Zz]\s*$", (el.get("d") or "").strip()))
        if fill is not None and len(pts) > 2:
            canvas.fill_polygon(pts + [pts[0]], fill)
        if stroke is not None:
            canvas.polyline(pts, stroke, sw_dev, close=closed)
    elif kind == "text":
        for child in el:
            fail_command("SVG_FEATURE_UNSUPPORTED",
                         "<text> 内的 <%s> 不在渲染子集内" % _lname(child.tag))
        fs = _num(style.get("font-size")) or 8.0
        x, y = P(_num(el.get("x")) or 0.0, _num(el.get("y")) or 0.0)
        color = fill if fill is not None else (0, 0, 0)
        canvas.text(x, y, (el.text or "").strip(), color,
                    font_size=fs * det_scale,
                    anchor=style.get("text-anchor", "start"))


def _png_encode(canvas, dpi):
    """RGB8 filter-0 PNG 编码，含 pHYs（dpi）块。"""
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", canvas.w, canvas.h, 8, 2, 0, 0, 0)
    ppm = max(1, int(round(dpi / 0.0254)))
    phys = struct.pack(">IIB", ppm, ppm, 1)
    raw = bytearray()
    stride = canvas.w * 3
    for y in range(canvas.h):
        raw.append(0)
        raw += canvas.px[y * stride:(y + 1) * stride]
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"pHYs", phys)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def render_svg_to_png(svg_path, png_path, scale=2.0, dpi=300):
    """把 SVG 模板子集光栅化为 PNG。返回 {png,width,height,scale,dpi,elements,sha256}。

    支持元素子集：rect/line/circle/polyline/path(仅 M/L/H/V/Z 折线段)/text
    （5x7 点阵字体）。子集外特性（曲线 C/Q/A、ellipse、image、marker、渐变
    引用、clip-path 等）一律 FigkitError('SVG_FEATURE_UNSUPPORTED')，绝不静默。
    """
    try:
        scale = float(scale)
    except (TypeError, ValueError):
        fail_command("GEOMETRY_INPUT_INVALID", "scale 非数值: %r" % (scale,))
    if not math.isfinite(scale) or not 0.01 <= scale <= MAX_SCALE:
        fail_command("GEOMETRY_INPUT_INVALID",
                     "scale=%r 超出允许范围 0.01..%g" % (scale, MAX_SCALE))
    try:
        dpi = float(dpi)
    except (TypeError, ValueError):
        fail_command("GEOMETRY_INPUT_INVALID", "dpi 非数值: %r" % (dpi,))
    if not math.isfinite(dpi) or not 1 <= dpi <= 2400:
        fail_command("GEOMETRY_INPUT_INVALID", "dpi=%r 超出允许范围 1..2400" % dpi)
    root, _raw = _load_svg_root(svg_path)
    w_user = _num(root.get("width"))
    h_user = _num(root.get("height"))
    if w_user is None or h_user is None:
        vb = root.get("viewBox")
        parts = [p for p in re.split(r"[\s,]+", (vb or "").strip()) if p]
        if len(parts) == 4:
            w_user = _num(parts[2])
            h_user = _num(parts[3])
    if w_user is None or h_user is None or w_user <= 0 or h_user <= 0:
        fail_command("SVG_PARSE_ERROR",
                     "SVG 缺少合法的 width/height/viewBox，无法确定位图尺寸")
    w_dev, h_dev = int(round(w_user * scale)), int(round(h_user * scale))
    if w_dev < 1 or h_dev < 1 or w_dev * h_dev > MAX_PIXELS:
        fail_command("INPUT_TOO_LARGE",
                     "位图尺寸 %dx%d 非法或超过上限 %d 像素"
                     % (w_dev, h_dev, MAX_PIXELS))
    canvas = _Canvas(w_dev, h_dev)
    sm = (scale, 0.0, 0.0, scale, 0.0, 0.0)
    counter = [0]
    _render_element(root, canvas, sm, {}, counter)
    blob = _png_encode(canvas, dpi)
    try:
        with open(png_path, "wb") as fh:
            fh.write(blob)
    except OSError as exc:
        fail_command("FILE_UNWRITABLE", "PNG 写出失败 %s: %s" % (png_path, exc))
    return {"png": os.path.abspath(png_path), "width": w_dev, "height": h_dev,
            "scale": scale, "dpi": dpi, "elements_rendered": counter[0],
            "bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}


# ------------------------------------------------------------------ SVG 生成
_ELEM_TAGS = ("rect", "line", "circle", "ellipse", "polyline", "polygon",
              "path", "g", "text")


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _attr_name(k):
    return k.replace("_", "-")


def _emit_element(el, out):
    if not isinstance(el, dict):
        fail_command("ELEMENT_INVALID", "element 必须是 dict: %r" % (el,))
    tag = el.get("tag") or el.get("type")
    if tag not in _ELEM_TAGS:
        fail_command("ELEMENT_UNSUPPORTED",
                     "不支持的生成元素 %r（允许 %s）" % (tag, "/".join(_ELEM_TAGS)))
    attrs = []
    for k, v in el.items():
        if k in ("tag", "type", "data", "children", "content", "text"):
            continue
        if v is None:
            continue
        if k == "points" and isinstance(v, (list, tuple)):
            v = " ".join("%s,%s" % (_fmt(float(p[0])), _fmt(float(p[1]))) for p in v)
        elif isinstance(v, float):
            v = _fmt(v)
        attrs.append('%s="%s"' % (_attr_name(k), esc(v)))
    data = el.get("data") or {}
    for k, v in data.items():
        attrs.append('data-%s="%s"' % (esc(str(k)), esc(v)))
    children = el.get("children") or []
    body = el.get("content") if tag == "text" else None
    open_tag = "<%s%s" % (tag, (" " + " ".join(attrs)) if attrs else "")
    if not children and body is None:
        out.append(open_tag + "/>")
        return
    out.append(open_tag + ">")
    if body is not None:
        out.append(esc(body))
    for c in children:
        _emit_element(c, out)
    out.append("</%s>" % tag)


def build_svg(width, height, elements, texts, meta=None):
    """生成带 data-* 锚点的可编辑 SVG 字符串（文字一律 <text>，严禁内嵌位图）。

    elements: [{tag/type, 几何与样式属性..., data:{k:v}, children:[...]}]
    texts:    [{content, x, y, font_size?, font_family?, fill?, anchor?, data?}]
    meta:     {background?, font_family?, title?, "data-*": ...}（挂到根元素）
    """
    W = _need_num(width, "width")
    H = _need_num(height, "height")
    if W <= 0 or H <= 0:
        fail_command("GEOMETRY_INPUT_INVALID", "画布尺寸非正: %sx%s" % (W, H))
    meta = dict(meta or {})
    default_font = meta.pop("font_family", "sans-serif")
    background = meta.pop("background", None)
    title = meta.pop("title", None)
    root_extra = []
    for k, v in meta.items():
        kk = k if str(k).startswith("data-") else "data-%s" % _attr_name(str(k))
        root_extra.append('%s="%s"' % (kk, esc(v)))
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="%s" height="%s" '
           'viewBox="0 0 %s %s" font-family="%s"%s>'
           % (_fmt(W), _fmt(H), _fmt(W), _fmt(H), esc(default_font),
              (" " + " ".join(root_extra)) if root_extra else "")]
    if title:
        out.append("<title>%s</title>" % esc(title))
    if background:
        out.append('<rect x="0" y="0" width="%s" height="%s" fill="%s" '
                   'data-role="background"/>' % (_fmt(W), _fmt(H), esc(background)))
    for el in elements or []:
        buf = []
        _emit_element(el, buf)
        out.append("".join(buf))
    for i, t in enumerate(texts or []):
        if not isinstance(t, dict):
            fail_command("ELEMENT_INVALID", "texts[%d] 必须是 dict: %r" % (i, t))
        content = t.get("content", t.get("text", ""))
        if content is None or str(content) == "":
            fail_command("ELEMENT_INVALID", "texts[%d] content 为空" % i)
        x = _fmt(_need_num(t.get("x", 0), "texts[%d].x" % i))
        y = _fmt(_need_num(t.get("y", 0), "texts[%d].y" % i))
        attrs = ['x="%s"' % x, 'y="%s"' % y]
        fs = _num(t.get("font_size"))
        if fs is not None:
            attrs.append('font-size="%s"' % _fmt(fs))
        fam = t.get("font_family")
        if fam:
            attrs.append('font-family="%s"' % esc(fam))
        fill = t.get("fill")
        if fill:
            attrs.append('fill="%s"' % esc(fill))
        anchor = t.get("anchor")
        if anchor:
            attrs.append('text-anchor="%s"' % esc(anchor))
        for k, v in (t.get("data") or {}).items():
            attrs.append('data-%s="%s"' % (esc(str(k)), esc(v)))
        out.append("<text %s>%s</text>" % (" ".join(attrs), esc(content)))
    out.append("</svg>")
    return "\n".join(out) + "\n"
