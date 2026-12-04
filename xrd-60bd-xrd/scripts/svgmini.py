#!/usr/bin/env python3
"""svgmini：纯标准库迷你 SVG 光栅化器 + PNG 编解码器。

用途（XRD 双面板图稿模板子集）：
  1) 把 figure.svg 渲染成 PNG（tools/svg2png.py 的渲染内核）；
  2) 解码 PNG 并与 SVG 光栅化结果逐像素比对，机检“矢量图与位图是否一致”。

支持子集：rect / line / polyline / polygon / circle / path(M,L,H,V,Z 及小写相对)
/ text（内置 5x7 ASCII 点阵字体，小写按大写渲染）/ g 与元素上的
transform="translate(...) / scale(...)" 组合。属性：stroke、fill、stroke-width、
font-size、text-anchor(start|middle|end)。不支持的路径命令会报错而非静默跳过。

命令：
  python3 svgmini.py render  in.svg out.png [--scale N]
  python3 svgmini.py compare figure.svg figure.png      # SVG 与 PNG 一致性
  python3 svgmini.py compare a.png b.png                # PNG 与 PNG
退出码：0=成功/一致；1=不一致；2=用法或输入错误。
"""
import json
import re
import struct
import sys
import zlib
import xml.etree.ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"

# ---------------------------------------------------------------- 5x7 字体 ---
# 列主序，每字 5 列，每列一个字节，bit0=最上一行。覆盖数字、大写字母与常用符号。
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
_UNKNOWN = [0x7F, 0x41, 0x41, 0x41, 0x7F]

NAMED_COLORS = {
    "black": (0, 0, 0), "white": (255, 255, 255), "red": (255, 0, 0),
    "green": (0, 128, 0), "blue": (0, 0, 255), "gray": (128, 128, 128),
    "grey": (128, 128, 128), "none": None,
}


def parse_color(value):
    """#rgb / #rrggbb / 少量命名色 -> (r,g,b) 或 None（none/缺失/无法解析）。"""
    if value is None:
        return None
    v = value.strip().lower()
    if v in NAMED_COLORS:
        return NAMED_COLORS[v]
    m = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", v)
    if not m:
        return None
    h = m.group(1)
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


# ------------------------------------------------------------- 仿射变换 ---
def mat_identity():
    return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mat_mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2,
            a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def mat_parse(transform):
    m = mat_identity()
    if not transform:
        return m
    for name, args in re.findall(r"(translate|scale)\s*\(([^)]*)\)", transform):
        nums = [float(x) for x in re.split(r"[\s,]+", args.strip()) if x]
        if name == "translate":
            t = (1.0, 0.0, 0.0, 1.0, nums[0], nums[1] if len(nums) > 1 else 0.0)
        else:
            sx = nums[0]
            sy = nums[1] if len(nums) > 1 else sx
            t = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        m = mat_mul(m, t)
    return m


def mat_apply(m, x, y):
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


# --------------------------------------------------------------- 像素缓冲 ---
class Canvas:
    def __init__(self, width, height):
        self.w = width
        self.h = height
        self.px = bytearray(b"\xff" * width * height * 3)  # 白底 RGB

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
        row = (y * self.w + x0) * 3
        self.px[row:row + (x1 - x0 + 1) * 3] = bytes(color) * (x1 - x0 + 1)

    def line(self, x0, y0, x1, y1, color, width=1):
        x0, y0, x1, y1 = int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1))
        half = max(0, int(round(width / 2.0)) - (0 if width % 2 else 0))
        half = max(0, (width - 1) // 2)
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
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
        y_min, y_max = int(round(min(ys))), int(round(max(ys)))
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
        if fill is not None:
            iy = int(round(r))
            for dy in range(-iy, iy + 1):
                dx = int(round((r * r - dy * dy) ** 0.5)) if r * r >= dy * dy else 0
                self.hline(int(round(cx - dx)), int(round(cx + dx)), int(round(cy + dy)), fill)
        if stroke is not None:
            steps = max(24, int(6.2832 * r * 2))
            import math
            prev = None
            for i in range(steps + 1):
                t = 6.283185307179586 * i / steps
                p = (cx + r * math.cos(t), cy + r * math.sin(t))
                if prev is not None:
                    self.line(prev[0], prev[1], p[0], p[1], stroke, width)
                prev = p

    def text(self, x, y, s, color, font_size=8, anchor="start"):
        factor = max(1, int(round(font_size / 8.0)))
        adv = 6 * factor
        width_px = max(0, len(s) * adv - factor)
        if anchor == "middle":
            x -= width_px / 2.0
        elif anchor == "end":
            x -= width_px
        cx = int(round(x))
        top = int(round(y)) - 7 * factor  # y 为基线
        for ch in s:
            glyph = FONT5x7.get(ch, FONT5x7.get(ch.upper(), _UNKNOWN))
            for col in range(5):
                bits = glyph[col]
                for row in range(7):
                    if bits >> row & 1:
                        for dy in range(factor):
                            for dx in range(factor):
                                self.set(cx + col * factor + dx, top + row * factor + dy, color)
            cx += adv


# --------------------------------------------------------------- 路径解析 ---
_PATH_TOKEN = re.compile(r"[MmLlHhVvZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def parse_path(d):
    """解析 M/L/H/V/Z（含小写相对）为折线点列；其他命令报错。"""
    tokens = _PATH_TOKEN.findall(d or "")
    pts = []
    i = 0
    cmd = None
    x = y = 0.0
    x0 = y0 = 0.0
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
            raise ValueError("path 以数字开头")
        rel = cmd.islower()
        c = cmd.upper()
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
            raise ValueError("svgmini 不支持路径命令 %r（模板子集限 M/L/H/V/Z）" % cmd)
    return pts


# ----------------------------------------------------------------- 渲染 ---
def _local(tag):
    return tag.split("}")[-1]


def render_svg(svg_path, scale=2):
    """返回 (Canvas, width_user, height_user)。"""
    tree = ET.parse(svg_path)
    root = tree.getroot()
    try:
        w_user = float(root.get("width"))
        h_user = float(root.get("height"))
    except (TypeError, ValueError):
        vb = (root.get("viewBox") or "").split()
        if len(vb) != 4:
            raise ValueError("SVG 缺少 width/height/viewBox，无法确定位图尺寸")
        w_user, h_user = float(vb[2]), float(vb[3])
    canvas = Canvas(int(round(w_user * scale)), int(round(h_user * scale)))
    sm = (float(scale), 0.0, 0.0, float(scale), 0.0, 0.0)
    _render_element(root, canvas, mat_mul(sm, mat_identity()), {})
    return canvas, w_user, h_user


def _render_element(el, canvas, mat, inherited):
    style = dict(inherited)
    for k in ("stroke", "fill", "stroke-width", "font-size", "text-anchor"):
        if el.get(k) is not None:
            style[k] = el.get(k)
    mat = mat_mul(mat, mat_parse(el.get("transform")))
    kind = _local(el.tag)
    stroke = parse_color(style.get("stroke"))
    fill = parse_color(style.get("fill"))
    try:
        sw = float(style.get("stroke-width", 1))
    except (TypeError, ValueError):
        sw = 1.0
    a, b, c, d, e, f = mat
    sw_dev = max(1, int(round(sw * (abs(a * d - b * c) ** 0.5 or 1.0))))

    def P(x, y):
        return mat_apply(mat, float(x), float(y))

    if kind in ("svg", "g"):
        for child in el:
            _render_element(child, canvas, mat, style)
    elif kind == "rect":
        x, y = float(el.get("x", 0)), float(el.get("y", 0))
        w, h = float(el.get("width", 0)), float(el.get("height", 0))
        pts = [P(x, y), P(x + w, y), P(x + w, y + h), P(x, y + h)]
        if fill is not None:
            canvas.fill_polygon(pts, fill)
        if stroke is not None:
            canvas.polyline(pts, stroke, sw_dev, close=True)
    elif kind == "line":
        if stroke is not None:
            canvas.line(*P(el.get("x1", 0), el.get("y1", 0)),
                        *P(el.get("x2", 0), el.get("y2", 0)), stroke, sw_dev)
    elif kind in ("polyline", "polygon"):
        nums = [float(v) for v in re.split(r"[\s,]+", (el.get("points") or "").strip()) if v]
        pts = [P(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
        if kind == "polygon" and fill is not None:
            canvas.fill_polygon(pts, fill)
        if stroke is not None:
            canvas.polyline(pts, stroke, sw_dev, close=(kind == "polygon"))
    elif kind == "circle":
        cx, cy = P(el.get("cx", 0), el.get("cy", 0))
        r = float(el.get("r", 0)) * (abs(a * d - b * c) ** 0.5 or 1.0)
        canvas.circle(cx, cy, r, stroke, fill, sw_dev)
    elif kind == "path":
        pts = [P(x, y) for x, y in parse_path(el.get("d", ""))]
        if fill is not None and len(pts) > 2:
            canvas.fill_polygon(pts, fill)
        if stroke is not None:
            canvas.polyline(pts, stroke, sw_dev)
    elif kind == "text":
        try:
            fs = float(style.get("font-size", 8))
        except (TypeError, ValueError):
            fs = 8.0
        sx = (abs(a * d - b * c) ** 0.5) or 1.0
        x, y = P(el.get("x", 0), el.get("y", 0))
        color = fill if fill is not None else (0, 0, 0)
        canvas.text(x, y, (el.text or "").strip(), color,
                    font_size=fs * sx, anchor=style.get("text-anchor", "start"))
    # 其他元素（title/desc/defs 等）忽略但不算错误。


# -------------------------------------------------------------- PNG 编码 ---
def png_encode(canvas):
    """RGB8、filter 0，逐行。返回 PNG 字节串。"""
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", canvas.w, canvas.h, 8, 2, 0, 0, 0)
    raw = bytearray()
    stride = canvas.w * 3
    for y in range(canvas.h):
        raw.append(0)
        raw += canvas.px[y * stride:(y + 1) * stride]
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def png_write(canvas, path):
    with open(path, "wb") as fh:
        fh.write(png_encode(canvas))


# -------------------------------------------------------------- PNG 解码 ---
def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def png_decode(path):
    """解码 8-bit RGB(2)/RGBA(6) 非交错 PNG，返回 (w, h, RGB bytearray)。"""
    with open(path, "rb") as fh:
        blob = fh.read()
    if blob[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("不是 PNG 文件: %s" % path)
    pos = 8
    idat = bytearray()
    w = h = bit_depth = color_type = interlace = None
    while pos < len(blob):
        (length,) = struct.unpack(">I", blob[pos:pos + 4])
        tag = blob[pos + 4:pos + 8]
        data = blob[pos + 8:pos + 8 + length]
        pos += 12 + length
        if tag == b"IHDR":
            w, h, bit_depth, color_type, _comp, _filt, interlace = struct.unpack(">IIBBBBB", data)
        elif tag == b"IDAT":
            idat += data
        elif tag == b"IEND":
            break
    if bit_depth != 8 or color_type not in (2, 6) or interlace != 0:
        raise ValueError("仅支持 8-bit RGB/RGBA 非交错 PNG（得到 depth=%s type=%s interlace=%s）"
                         % (bit_depth, color_type, interlace))
    ch = 3 if color_type == 2 else 4
    raw = zlib.decompress(bytes(idat))
    stride = w * ch
    out = bytearray(w * h * 3)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        f = raw[p]
        p += 1
        line = bytearray(raw[p:p + stride])
        p += stride
        if f == 1:
            for i in range(ch, stride):
                line[i] = (line[i] + line[i - ch]) & 0xFF
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif f == 3:
            for i in range(stride):
                left = line[i - ch] if i >= ch else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif f == 4:
            for i in range(stride):
                left = line[i - ch] if i >= ch else 0
                ul = prev[i - ch] if i >= ch else 0
                line[i] = (line[i] + _paeth(left, prev[i], ul)) & 0xFF
        elif f != 0:
            raise ValueError("未知 PNG filter %d" % f)
        base = y * w * 3
        if ch == 3:
            out[base:base + stride] = line
        else:
            for x in range(w):
                out[base + x * 3:base + x * 3 + 3] = line[x * 4:x * 4 + 3]
        prev = line
    return w, h, out


# ------------------------------------------------------------ 一致性比对 ---
def compare_svg_png(svg_path, png_path, scale=2):
    """光栅化 SVG 并与 PNG 逐像素比对，返回报告 dict。"""
    canvas, w_user, h_user = render_svg(svg_path, scale=scale)
    pw, ph, ppix = png_decode(png_path)
    report = {"svg": svg_path, "png": png_path, "scale": scale,
              "svg_size": [canvas.w, canvas.h], "png_size": [pw, ph],
              "mismatch_pixels": None, "ok": False}
    if (canvas.w, canvas.h) != (pw, ph):
        report["error"] = "尺寸不一致"
        return report
    diff = 0
    spix = canvas.px
    for i in range(0, len(spix), 3):
        if spix[i] != ppix[i] or spix[i + 1] != ppix[i + 1] or spix[i + 2] != ppix[i + 2]:
            diff += 1
    report["mismatch_pixels"] = diff
    report["ok"] = diff == 0
    return report


def compare_png_png(a_path, b_path):
    wa, ha, pa = png_decode(a_path)
    wb, hb, pb = png_decode(b_path)
    report = {"png_a": a_path, "png_b": b_path, "size_a": [wa, ha], "size_b": [wb, hb],
              "mismatch_pixels": None, "ok": False}
    if (wa, ha) != (wb, hb):
        report["error"] = "尺寸不一致"
        return report
    diff = sum(1 for i in range(0, len(pa), 3)
               if pa[i] != pb[i] or pa[i + 1] != pb[i + 1] or pa[i + 2] != pb[i + 2])
    report["mismatch_pixels"] = diff
    report["ok"] = diff == 0
    return report


# ------------------------------------------------------------------ CLI ---
def cli_render(argv):
    if len(argv) < 2:
        sys.stderr.write("用法: svgmini.py render in.svg out.png [--scale N]\n")
        return 2
    scale = 2
    if "--scale" in argv:
        i = argv.index("--scale")
        scale = int(argv[i + 1])
    canvas, _w, _h = render_svg(argv[0], scale=scale)
    png_write(canvas, argv[1])
    json.dump({"ok": True, "png": argv[1], "size": [canvas.w, canvas.h], "scale": scale},
              sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


def cli_compare(argv):
    if len(argv) != 2:
        sys.stderr.write("用法: svgmini.py compare <figure.svg|a.png> <b.png>\n")
        return 2
    a, b = argv
    if a.lower().endswith(".svg"):
        report = compare_svg_png(a, b)
    else:
        report = compare_png_png(a, b)
    json.dump(report, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0 if report["ok"] else 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        sys.stderr.write("用法: svgmini.py <render|compare> ...\n")
        return 2
    cmd, rest = argv[0], argv[1:]
    try:
        if cmd == "render":
            return cli_render(rest)
        if cmd == "compare":
            return cli_compare(rest)
        sys.stderr.write("未知命令 %r\n" % cmd)
        return 2
    except Exception as exc:  # 输入错误要显式失败，不静默
        json.dump({"ok": False, "error": str(exc)}, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
