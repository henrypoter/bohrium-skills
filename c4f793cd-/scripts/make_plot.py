#!/usr/bin/env python3
"""make_plot.py <raw.csv> <design.json> <输出目录>

按题面运行时约定：读取原始数据与实验设计，纯标准库生成
  figure.svg   矢量统计图稿
  figure.png   600 dpi 位图统计图稿（pHYs=23622 px/m）
  caption.txt  英文图注
  stats.json   机器可读统计中间层（供 check_output.py 复核）
  result.json  平台统一约定结果（含 gain 对照字段与真实 SHA-256）

退出码：0 成功；1 输入/设计/数据阻断（JSON error_code）；2 用法错误。
"""
import datetime
import json
import math
import os
import platform
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stats_core as core

# SVG 画布（96 dpi 逻辑像素）；PNG 按 600/96 比例光栅化。
SVG_W, SVG_H = 720, 480
DPI = 600
PNG_SCALE = DPI / 96.0
PNG_W, PNG_H = int(round(SVG_W * PNG_SCALE)), int(round(SVG_H * PNG_SCALE))
# 绘图区（plot-area）：所有数据元素必须落在其中，供截断机检。
PLOT = {"x": 95.0, "y": 45.0, "w": 590.0, "h": 345.0}
PALETTE = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#17becf",
           "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22"]


# ============================================================ 5x7 点阵字体
# 每个字符 7 行 × 5 列，'#' 为墨点；仅用于 PNG 光栅化（SVG 用真实文本）。
def _g(*rows):
    assert len(rows) == 7 and all(len(r) == 5 for r in rows)
    return rows


FONT = {
    " ": _g(".....", ".....", ".....", ".....", ".....", ".....", "....."),
    "0": _g(".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."),
    "1": _g("..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."),
    "2": _g(".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"),
    "3": _g(".###.", "#...#", "....#", "..##.", "....#", "#...#", ".###."),
    "4": _g("...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."),
    "5": _g("#####", "#....", "####.", "....#", "....#", "#...#", ".###."),
    "6": _g("..##.", ".#...", "#....", "####.", "#...#", "#...#", ".###."),
    "7": _g("#####", "....#", "...#.", "..#..", "..#..", "..#..", "..#.."),
    "8": _g(".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."),
    "9": _g(".###.", "#...#", "#...#", ".####", "....#", "...#.", ".##.."),
    "A": _g(".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "B": _g("####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."),
    "C": _g(".###.", "#...#", "#....", "#....", "#....", "#...#", ".###."),
    "D": _g("###..", "#..#.", "#...#", "#...#", "#...#", "#..#.", "###.."),
    "E": _g("#####", "#....", "#....", "####.", "#....", "#....", "#####"),
    "F": _g("#####", "#....", "#....", "####.", "#....", "#....", "#...."),
    "G": _g(".###.", "#...#", "#....", "#.###", "#...#", "#...#", ".####"),
    "H": _g("#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "I": _g(".###.", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."),
    "J": _g("..###", "...#.", "...#.", "...#.", "...#.", "#..#.", ".##.."),
    "K": _g("#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"),
    "L": _g("#....", "#....", "#....", "#....", "#....", "#....", "#####"),
    "M": _g("#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"),
    "N": _g("#...#", "##..#", "##..#", "#.#.#", "#..##", "#..##", "#...#"),
    "O": _g(".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "P": _g("####.", "#...#", "#...#", "####.", "#....", "#....", "#...."),
    "Q": _g(".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"),
    "R": _g("####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"),
    "S": _g(".####", "#....", "#....", ".###.", "....#", "....#", "####."),
    "T": _g("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."),
    "U": _g("#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "V": _g("#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."),
    "W": _g("#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", "#...#"),
    "X": _g("#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"),
    "Y": _g("#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."),
    "Z": _g("#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"),
    "a": _g(".....", ".....", ".###.", "....#", ".####", "#...#", ".####"),
    "b": _g("#....", "#....", "####.", "#...#", "#...#", "#...#", "####."),
    "c": _g(".....", ".....", ".####", "#....", "#....", "#....", ".####"),
    "d": _g("....#", "....#", ".####", "#...#", "#...#", "#...#", ".####"),
    "e": _g(".....", ".....", ".###.", "#...#", "#####", "#....", ".###."),
    "f": _g("..##.", ".#..#", ".#...", "###..", ".#...", ".#...", ".#..."),
    "g": _g(".....", ".....", ".####", "#...#", ".####", "....#", ".###."),
    "h": _g("#....", "#....", "####.", "#...#", "#...#", "#...#", "#...#"),
    "i": _g("..#..", ".....", ".##..", "..#..", "..#..", "..#..", ".###."),
    "j": _g("...#.", ".....", "..##.", "...#.", "...#.", "#..#.", ".##.."),
    "k": _g("#....", "#....", "#..#.", "#.#..", "##...", "#.#..", "#..#."),
    "l": _g(".##..", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."),
    "m": _g(".....", ".....", "##.#.", "#.#.#", "#.#.#", "#...#", "#...#"),
    "n": _g(".....", ".....", "####.", "#...#", "#...#", "#...#", "#...#"),
    "o": _g(".....", ".....", ".###.", "#...#", "#...#", "#...#", ".###."),
    "p": _g(".....", ".....", "####.", "#...#", "####.", "#....", "#...."),
    "q": _g(".....", ".....", ".####", "#...#", ".####", "....#", "....#"),
    "r": _g(".....", ".....", "#.##.", "##..#", "#....", "#....", "#...."),
    "s": _g(".....", ".....", ".####", "#....", ".###.", "....#", "####."),
    "t": _g(".#...", ".#...", "###..", ".#...", ".#...", ".#..#", "..##."),
    "u": _g(".....", ".....", "#...#", "#...#", "#...#", "#...#", ".####"),
    "v": _g(".....", ".....", "#...#", "#...#", "#...#", ".#.#.", "..#.."),
    "w": _g(".....", ".....", "#...#", "#...#", "#.#.#", "#.#.#", ".#.#."),
    "x": _g(".....", ".....", "#...#", ".#.#.", "..#..", ".#.#.", "#...#"),
    "y": _g(".....", ".....", "#...#", "#...#", ".####", "....#", ".###."),
    "z": _g(".....", ".....", "#####", "...#.", "..#..", ".#...", "#####"),
    ".": _g(".....", ".....", ".....", ".....", ".....", ".##..", ".##.."),
    ",": _g(".....", ".....", ".....", ".....", ".##..", ".##..", ".#..."),
    "-": _g(".....", ".....", ".....", "#####", ".....", ".....", "....."),
    "+": _g(".....", "..#..", "..#..", "#####", "..#..", "..#..", "....."),
    "=": _g(".....", ".....", "#####", ".....", "#####", ".....", "....."),
    ":": _g(".....", ".##..", ".##..", ".....", ".##..", ".##..", "....."),
    ";": _g(".....", ".##..", ".##..", ".....", ".##..", ".##..", ".#..."),
    "(": _g("...#.", "..#..", ".#...", ".#...", ".#...", "..#..", "...#."),
    ")": _g(".#...", "..#..", "...#.", "...#.", "...#.", "..#..", ".#..."),
    "/": _g("....#", "....#", "...#.", "..#..", ".#...", "#....", "#...."),
    "%": _g("##..#", "##..#", "...#.", "..#..", ".#...", "#..##", "#..##"),
    "_": _g(".....", ".....", ".....", ".....", ".....", ".....", "#####"),
    "'": _g("..#..", "..#..", ".#...", ".....", ".....", ".....", "....."),
    "^": _g("..#..", ".#.#.", "#...#", ".....", ".....", ".....", "....."),
}


def text_width(s, scale):
    return len(s) * 6 * scale


# ============================================================ PNG 光栅化
class Canvas:
    def __init__(self, w, h, bg=(255, 255, 255)):
        self.w, self.h = w, h
        self.buf = bytearray(w * h * 3)
        for i in range(0, len(self.buf), 3):
            self.buf[i:i + 3] = bytes(bg)

    @staticmethod
    def _rgb(color):
        color = color.lstrip("#")
        return (int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16))

    def px(self, x, y, rgb):
        if 0 <= x < self.w and 0 <= y < self.h:
            o = (y * self.w + x) * 3
            self.buf[o:o + 3] = bytes(rgb)

    def rect(self, x0, y0, x1, y1, color):
        rgb = self._rgb(color)
        for y in range(max(0, int(y0)), min(self.h, int(y1) + 1)):
            for x in range(max(0, int(x0)), min(self.w, int(x1) + 1)):
                self.px(x, y, rgb)

    def circle(self, cx, cy, r, color, fill=True):
        rgb = self._rgb(color)
        r2 = r * r
        inner = (r - 1.2) * (r - 1.2)
        for y in range(int(cy - r) - 1, int(cy + r) + 2):
            for x in range(int(cx - r) - 1, int(cx + r) + 2):
                d2 = (x - cx) ** 2 + (y - cy) ** 2
                if (fill and d2 <= r2) or (not fill and inner <= d2 <= r2):
                    self.px(x, y, rgb)

    def line(self, x0, y0, x1, y1, color, width=1):
        rgb = self._rgb(color)
        dx, dy = x1 - x0, y1 - y0
        steps = int(max(abs(dx), abs(dy))) or 1
        half = max(0, width // 2)
        for i in range(steps + 1):
            x = int(round(x0 + dx * i / steps))
            y = int(round(y0 + dy * i / steps))
            for oy in range(-half, half + 1):
                for ox in range(-half, half + 1):
                    self.px(x + ox, y + oy, rgb)

    def text(self, x, y, s, color, scale=2, anchor="start"):
        rgb = self._rgb(color)
        s = str(s)
        if anchor == "middle":
            x -= text_width(s, scale) // 2
        elif anchor == "end":
            x -= text_width(s, scale)
        for ch in s:
            glyph = FONT.get(ch, FONT.get("?"))
            if glyph is None:
                glyph = FONT[" "]
            for gy, row in enumerate(glyph):
                for gx, bit in enumerate(row):
                    if bit == "#":
                        for sy in range(scale):
                            for sx in range(scale):
                                self.px(int(x) + gx * scale + sx, int(y) + gy * scale + sy, rgb)
            x += 6 * scale


def write_png(path, canvas):
    """最小 PNG 编码器：8-bit RGB + pHYs(600dpi)。纯 zlib/struct。"""
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff))

    raw = bytearray()
    stride = canvas.w * 3
    for yy in range(canvas.h):
        raw.append(0)
        raw += canvas.buf[yy * stride:(yy + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", canvas.w, canvas.h, 8, 2, 0, 0, 0)
    ppm = int(round(DPI / 0.0254))  # 600 dpi = 23622 px/m
    phys = struct.pack(">IIB", ppm, ppm, 1)
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"pHYs", phys)
                 + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


# ============================================================ 图元布局
def nice_ticks(vmin, vmax, count=6):
    span = vmax - vmin
    if span <= 0:
        return [vmin]
    step = 10 ** math.floor(math.log10(span / count))
    for mult in (1, 2, 5, 10):
        if span / (step * mult) <= count:
            step *= mult
            break
    t0 = math.ceil(vmin / step) * step
    ticks = []
    t = t0
    while t <= vmax + 1e-12:
        ticks.append(t)
        t += step
    return ticks


def build_scene(stats, design):
    """生成统一图元列表：("circle"|"line"|"text", props)。SVG 与 PNG 共用。"""
    scale = design["scale"]
    groups = stats["groups"]
    x0, y0, w, h = PLOT["x"], PLOT["y"], PLOT["w"], PLOT["h"]
    x1, y1 = x0 + w, y0 + h

    # y 范围（分析尺度），含误差线端点；padding 8% 防截断。
    avals = []
    for g in groups:
        for ind in g["individuals"]:
            avals.append(core.to_analysis(ind["value"], scale, {}))
        if g["lower"] is not None:
            avals.append(core.to_analysis(g["lower"], scale, {}))
        if g["upper"] is not None:
            avals.append(core.to_analysis(g["upper"], scale, {}))
    amin, amax = min(avals), max(avals)
    pad = (amax - amin) * 0.08
    if pad <= 0:
        pad = max(abs(amin) * 0.1, 0.1 if scale == "linear" else 0.05)
    amin, amax = amin - pad, amax + pad

    def ypix(a):
        return y1 - (a - amin) / (amax - amin) * h

    gw = w / len(groups)
    gx = {g["name"]: x0 + (i + 0.5) * gw for i, g in enumerate(groups)}
    prims = []
    # 坐标轴
    prims.append(("line", {"cls": "axis", "x1": x0, "y1": y0, "x2": x0, "y2": y1, "stroke": "#000000", "width": 1.2}))
    prims.append(("line", {"cls": "axis", "x1": x0, "y1": y1, "x2": x1, "y2": y1, "stroke": "#000000", "width": 1.2}))
    # y 刻度（显示单位标注）
    if scale == "log10":
        lo, hi = math.floor(amin), math.ceil(amax)
        ticks = []
        for k in range(lo, hi + 1):
            for m in (1, 2, 5):
                a = k + math.log10(m)
                if amin <= a <= amax:
                    lbl = ("1" if k == 0 else ("10" if k == 1 else "10^%d" % k)) if m == 1 \
                        else core.fmt(m * 10 ** k)
                    ticks.append((a, lbl))
        if not ticks:
            ticks = [(amin, core.fmt(core.to_display(amin, scale))), (amax, core.fmt(core.to_display(amax, scale)))]
    else:
        ticks = [(core.to_analysis(t, scale, {}), core.fmt(t)) for t in nice_ticks(core.to_display(amin, scale), core.to_display(amax, scale))]
        ticks = [(a, lbl) for a, lbl in ticks if amin - 1e-12 <= a <= amax + 1e-12]
    for a, lbl in ticks:
        y = ypix(a)
        prims.append(("line", {"cls": "tick", "x1": x0 - 5, "y1": y, "x2": x0, "y2": y, "stroke": "#000000", "width": 1}))
        prims.append(("text", {"cls": "ticklabel", "x": x0 - 8, "y": y + 4, "text": lbl, "size": 11, "anchor": "end", "fill": "#000000"}))
    for g in groups:
        prims.append(("text", {"cls": "grouplabel", "x": gx[g["name"]], "y": y1 + 18, "text": g["name"], "size": 12, "anchor": "middle", "fill": "#000000"}))
    prims.append(("text", {"cls": "title", "x": (x0 + x1) / 2, "y": 25, "text": design["title"], "size": 14, "anchor": "middle", "fill": "#000000"}))
    ylab = design["value_label"] + (" (log10 scale)" if scale == "log10" else "")
    prims.append(("text", {"cls": "ylabel", "x": 18, "y": (y0 + y1) / 2, "text": ylab, "size": 12, "anchor": "middle", "fill": "#000000", "rotate": -90}))
    prims.append(("text", {"cls": "xlabel", "x": (x0 + x1) / 2, "y": SVG_H - 18, "text": design["columns"]["group"], "size": 12, "anchor": "middle", "fill": "#000000"}))

    # 个体确定性抖动：sha256(individual) → [-0.18, 0.18] * 组宽；
    # 同一个体在各组共用同一抖动，保证配对连线端点精确落在数据点上。
    def xpos(group_name, ind_id):
        hh = int(core.hashlib.sha256(ind_id.encode("utf-8")).hexdigest()[:8], 16)
        return gx[group_name] + ((hh % 1000) / 1000.0 - 0.5) * 0.36 * gw

    # 配对连线（先画线，后画点，避免线遮点）
    if stats["paired"]:
        per_ind = {}
        for g in groups:
            for ind in g["individuals"]:
                per_ind.setdefault(ind["id"], {})[g["name"]] = ind["value"]
        for ind_id, per in sorted(per_ind.items()):
            xs = [xpos(name, ind_id) for name in design["groups"] if name in per]
            ys = [ypix(core.to_analysis(per[name], scale, {})) for name in design["groups"] if name in per]
            for i in range(len(xs) - 1):
                prims.append(("line", {"cls": "pairlink", "individual": ind_id,
                                       "x1": xs[i], "y1": ys[i], "x2": xs[i + 1], "y2": ys[i + 1],
                                       "stroke": "#999999", "width": 1}))

    # 个体数据点
    for gi, g in enumerate(groups):
        color = PALETTE[gi % len(PALETTE)]
        for ind in g["individuals"]:
            cx = xpos(g["name"], ind["id"])
            cy = ypix(core.to_analysis(ind["value"], scale, {}))
            prims.append(("circle", {"cls": "point", "group": g["name"], "individual": ind["id"],
                                     "value": core.fmt(ind["value"]),
                                     "cx": cx, "cy": cy, "r": 4.0, "fill": color}))

    # 中心值横杠 + 误差线（竖线 + 端帽）
    for gi, g in enumerate(groups):
        color = PALETTE[gi % len(PALETTE)]
        cxx = gx[g["name"]]
        cyv = ypix(core.to_analysis(g["center"], scale, {}))
        prims.append(("line", {"cls": "center", "group": g["name"], "value": core.fmt(g["center"]),
                               "x1": cxx - 18, "y1": cyv, "x2": cxx + 18, "y2": cyv,
                               "stroke": "#000000", "width": 2.5}))
        if g["error_analysis"] is not None:
            ylo = ypix(core.to_analysis(g["lower"], scale, {}))
            yhi = ypix(core.to_analysis(g["upper"], scale, {}))
            prims.append(("line", {"cls": "errorbar", "group": g["name"],
                                   "lower": core.fmt(g["lower"]), "upper": core.fmt(g["upper"]),
                                   "x1": cxx, "y1": ylo, "x2": cxx, "y2": yhi,
                                   "stroke": color, "width": 2}))
            prims.append(("line", {"cls": "errorbar-cap", "group": g["name"],
                                   "x1": cxx - 9, "y1": ylo, "x2": cxx + 9, "y2": ylo, "stroke": color, "width": 2}))
            prims.append(("line", {"cls": "errorbar-cap", "group": g["name"],
                                   "x1": cxx - 9, "y1": yhi, "x2": cxx + 9, "y2": yhi, "stroke": color, "width": 2}))
    return prims


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def render_svg(prims, stats):
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
           'data-skill="bio-replicate-stats-plot" data-version="%s" data-scale="%s" data-error-bar="%s">'
           % (SVG_W, SVG_H, SVG_W, SVG_H, core.SKILL_VERSION, stats["scale"], stats["error_bar"])]
    out.append('<rect x="0" y="0" width="%d" height="%d" fill="#ffffff"/>' % (SVG_W, SVG_H))
    out.append('<rect id="plot-area" x="%s" y="%s" width="%s" height="%s" fill="none" stroke="none"/>'
               % (core.fmt(PLOT["x"]), core.fmt(PLOT["y"]), core.fmt(PLOT["w"]), core.fmt(PLOT["h"])))
    for kind, p in prims:
        if kind == "line":
            attrs = 'x1="%.3f" y1="%.3f" x2="%.3f" y2="%.3f" stroke="%s" stroke-width="%s"' % (
                p["x1"], p["y1"], p["x2"], p["y2"], p["stroke"], core.fmt(p["width"]))
            data = ""
            if p["cls"] == "pairlink":
                data = ' data-individual="%s"' % esc(p["individual"])
            elif p["cls"] == "center":
                data = ' data-group="%s" data-value="%s"' % (esc(p["group"]), p["value"])
            elif p["cls"] == "errorbar":
                data = ' data-group="%s" data-lower="%s" data-upper="%s"' % (esc(p["group"]), p["lower"], p["upper"])
            elif p["cls"] == "errorbar-cap":
                data = ' data-group="%s"' % esc(p["group"])
            out.append('<line class="%s" %s%s/>' % (p["cls"], attrs, data))
        elif kind == "circle":
            out.append('<circle class="point" data-group="%s" data-individual="%s" data-value="%s" '
                       'cx="%.3f" cy="%.3f" r="%s" fill="%s" stroke="#ffffff" stroke-width="0.8"/>'
                       % (esc(p["group"]), esc(p["individual"]), p["value"], p["cx"], p["cy"],
                          core.fmt(p["r"]), p["fill"]))
        elif kind == "text":
            rot = ""
            if p.get("rotate"):
                rot = ' transform="rotate(%s %s %s)"' % (p["rotate"], core.fmt(p["x"]), core.fmt(p["y"]))
            out.append('<text class="%s" x="%s" y="%s" font-size="%s" text-anchor="%s" '
                       'fill="%s" font-family="Helvetica, Arial, sans-serif"%s>%s</text>'
                       % (p["cls"], core.fmt(p["x"]), core.fmt(p["y"]), core.fmt(p["size"]),
                          p["anchor"], p["fill"], rot, esc(p["text"])))
    out.append("</svg>")
    return "\n".join(out) + "\n"


def render_png(prims, path):
    cv = Canvas(PNG_W, PNG_H)

    def sx(x):
        return x * PNG_SCALE

    for kind, p in prims:
        if kind == "line":
            cv.line(sx(p["x1"]), sx(p["y1"]), sx(p["x2"]), sx(p["y2"]), p["stroke"],
                    width=max(1, int(round(p["width"] * PNG_SCALE))))
        elif kind == "circle":
            cv.circle(sx(p["cx"]), sx(p["cy"]), p["r"] * PNG_SCALE, p["fill"], fill=True)
            cv.circle(sx(p["cx"]), sx(p["cy"]), p["r"] * PNG_SCALE, "#ffffff", fill=False)
        elif kind == "text":
            scale = max(2, int(round(p["size"] * PNG_SCALE / 7.0)))
            x, y = sx(p["x"]), sx(p["y"]) - 7 * scale  # SVG y 为基线 → 转字顶
            if p.get("rotate"):
                # 纵轴标题：竖排（自上而下）近似旋转文本
                for i, ch in enumerate(p["text"]):
                    cv.text(x, y + i * 8 * scale, ch, p["fill"], scale=scale, anchor="middle")
            else:
                cv.text(x, y, p["text"], p["fill"], scale=scale, anchor=p["anchor"])
    write_png(path, cv)


# ============================================================ main
def main(argv):
    if len(argv) != 4:
        sys.stderr.write("usage: make_plot.py <raw.csv> <design.json> <输出目录>\n")
        return 2
    raw_path, design_path, outdir = argv[1], argv[2], argv[3]
    try:
        design = core.load_design(design_path)
        raw_rows, invalid_cells = core.load_raw(raw_path, design)
        stats = core.compute_stats(raw_rows, invalid_cells, design)
    except core.CoreError as exc:
        sys.stdout.write(json.dumps(exc.as_dict(), ensure_ascii=False, indent=2) + "\n")
        return 1

    os.makedirs(outdir, exist_ok=True)
    prims = build_scene(stats, design)
    svg_path = os.path.join(outdir, "figure.svg")
    png_path = os.path.join(outdir, "figure.png")
    cap_path = os.path.join(outdir, "caption.txt")
    stats_path = os.path.join(outdir, "stats.json")
    result_path = os.path.join(outdir, "result.json")

    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write(render_svg(prims, stats))
    render_png(prims, png_path)
    caption = "\n".join(core.caption_lines(stats, design)) + "\n"
    with open(cap_path, "w", encoding="utf-8") as fh:
        fh.write(caption)
    stats_out = dict(stats)
    stats_out["title"] = design["title"]
    stats_out["value_label"] = design["value_label"]
    with open(stats_path, "w", encoding="utf-8") as fh:
        json.dump(stats_out, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    result = {
        "case_id": os.path.basename(os.path.abspath(outdir)),
        "status": "complete",
        "task": "bio-replicate-stats-plot",
        "skill": {"name": "bio-replicate-stats-plot", "version": core.SKILL_VERSION},
        "stats_summary": {
            "scale": stats["scale"], "error_bar": stats["error_bar"], "paired": stats["paired"],
            "n_total": stats["n_total"],
            "groups": [{"name": g["name"], "n": g["n"], "center": g["center"],
                        "lower": g["lower"], "upper": g["upper"]} for g in stats["groups"]],
        },
        "exclusions": {k: len(v) for k, v in stats["excluded"].items()},
        "lineage": {"snapshot": None,
                    "inputs": [{"path": os.path.abspath(raw_path), "sha256": core.sha256_file(raw_path)},
                               {"path": os.path.abspath(design_path), "sha256": core.sha256_file(design_path)}]},
        "run": {"skill_version": core.SKILL_VERSION, "tool_version": core.SKILL_VERSION,
                "python_version": platform.python_version(),
                "started_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "random_seed": 0},
        "gain": {"baseline_accuracy": None, "skill_accuracy": None, "rework_rounds_saved": None,
                 "measured_by": "python3 scripts/check_output.py gain baseline_result.json result.json"},
        "artifacts": [],
        "unchecked": [], "sources": [os.path.abspath(raw_path), os.path.abspath(design_path)],
        "uncertainty": stats.get("uncertainty", []), "change_log": [],
    }
    for path, typ in ((svg_path, "figure_svg"), (png_path, "figure_png_600dpi"),
                      (cap_path, "caption_txt"), (stats_path, "stats_json")):
        result["artifacts"].append({"path": os.path.abspath(path),
                                    "sha256": core.sha256_file(path), "type": typ})
    with open(result_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    sys.stdout.write(json.dumps({"ok": True, "outdir": os.path.abspath(outdir),
                                 "n_total": stats["n_total"],
                                 "groups": [{"name": g["name"], "n": g["n"]} for g in stats["groups"]],
                                 "artifacts": [a["path"] for a in result["artifacts"]]},
                                ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
