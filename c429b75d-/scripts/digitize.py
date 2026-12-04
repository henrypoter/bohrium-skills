#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""digitize.py — 曲线图片的数据恢复与可编辑重绘（纯标准库单文件工具，v1.0.0）。

平台约定调用：  python3 digitize.py <图片> <meta.json> <输出目录>
子命令：
  run <图片> <meta.json> <输出目录>     全管线：解码→标定→系列分离→data.csv/figure.svg/result.json
  check-meta <meta.json>                元数据完整性机检
  check-csv <data.csv> <meta.json>      数据表机检（表头/系列分离/范围/对数正值/排序）
  check-svg <figure.svg> <meta.json>    可编辑性机检（禁位图/真实矢量/文字可编辑/颜色/图例/轴范围）
  check-fidelity <图片> <meta.json> <data.csv> [--tol PX] [--min RATIO]
                                        像素回填保真机检（标定与数据的真算复核）
  audit <result.json>                   交付契约 + 哈希 + 申报数字实算对账
  gain <baseline_result.json> <skill_result.json>   同输入同权限增益对照
  mksample <输出目录> --case linear|log|ratio|bar   生成自测样例（PNG + meta.json + 真值）

仅使用 Python 3 标准库。所有子命令向 stdout 打印 JSON，约定退出码 0=通过 / 1=违例或错误 / 2=用法错误。
"""
import csv
import datetime
import hashlib
import json
import math
import os
import struct
import sys
import zlib
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

TOOL_VERSION = "1.0.0"
CHALLENGE = "challenge-c429b75d"
COLOR_THR2 = 80 * 80  # 系列颜色归类阈值（平方距离，最近色优先）


class ImgError(Exception):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def eprint_json(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=1) + "\n")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for blk in iter(lambda: fh.read(1 << 16), b""):
            h.update(blk)
    return h.hexdigest()


# ======================================================================
# 图像解码：PNG（zlib 解压 + 5 种滤波）与 JPEG（基线 DCT，纯标准库）
# ======================================================================

def read_png(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ImgError("PNG_CORRUPT", "bad PNG signature")
    pos, idat, plte, ihdr = 8, bytearray(), None, None
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        ctype = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        if len(chunk) < length:
            raise ImgError("PNG_CORRUPT", "truncated chunk %r" % ctype)
        if ctype == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"PLTE":
            plte = chunk
        elif ctype == b"IDAT":
            idat += chunk
        elif ctype == b"IEND":
            break
        pos += 12 + length
    if ihdr is None or not idat:
        raise ImgError("PNG_CORRUPT", "missing IHDR/IDAT")
    w, h, bd, ct, comp, filt, inter = ihdr
    if w <= 0 or h <= 0:
        raise ImgError("PNG_CORRUPT", "bad geometry")
    if comp != 0 or filt != 0:
        raise ImgError("PNG_CORRUPT", "bad compression/filter method")
    if inter != 0:
        raise ImgError("PNG_UNSUPPORTED", "interlaced PNG not supported")
    chmap = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    if ct not in chmap:
        raise ImgError("PNG_UNSUPPORTED", "color type %d" % ct)
    ch = chmap[ct]
    if ct == 3 and plte is None:
        raise ImgError("PNG_CORRUPT", "palette missing")
    if bd not in (1, 2, 4, 8, 16):
        raise ImgError("PNG_UNSUPPORTED", "bit depth %d" % bd)
    if bd < 8 and ct not in (0, 3):
        raise ImgError("PNG_UNSUPPORTED", "bit depth %d with color type %d" % (bd, ct))
    if bd == 16 and ct == 3:
        raise ImgError("PNG_UNSUPPORTED", "16-bit palette")
    try:
        raw = zlib.decompress(bytes(idat))
    except Exception as exc:
        raise ImgError("PNG_CORRUPT", "zlib: %s" % exc)
    stride = (w * ch * bd + 7) // 8
    bpp = max(1, (ch * bd + 7) // 8)
    if len(raw) < (stride + 1) * h:
        raise ImgError("PNG_CORRUPT", "image data truncated")
    out_rows, prev = [], bytearray(stride)
    off = 0
    for _y in range(h):
        f = raw[off]
        line = bytearray(raw[off + 1:off + 1 + stride])
        off += stride + 1
        if f == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif f == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif f == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        elif f != 0:
            raise ImgError("PNG_CORRUPT", "bad filter %d" % f)
        out_rows.append(line)
        prev = line
    px = bytearray(w * h * 3)
    for y in range(h):
        row = out_rows[y]
        o = y * w * 3
        if bd < 8:  # 灰度/调色板的子字节采样
            mask = (1 << bd) - 1
            per = 8 // bd
            idx = 0
            for byte in row:
                for k in range(per):
                    if idx >= w:
                        break
                    v = (byte >> (8 - bd * (k + 1))) & mask
                    if ct == 3:
                        px[o] = plte[v * 3]
                        px[o + 1] = plte[v * 3 + 1]
                        px[o + 2] = plte[v * 3 + 2]
                    else:
                        g = v * 255 // mask
                        px[o] = px[o + 1] = px[o + 2] = g
                    o += 3
                    idx += 1
            continue
        step = ch * (2 if bd == 16 else 1)
        for x in range(w):
            i = x * step
            if ct == 0:
                g = row[i]
                px[o] = px[o + 1] = px[o + 2] = g
            elif ct == 2:
                if bd == 8:
                    px[o], px[o + 1], px[o + 2] = row[i], row[i + 1], row[i + 2]
                else:
                    px[o], px[o + 1], px[o + 2] = row[i], row[i + 2], row[i + 4]
            elif ct == 3:
                v = row[i]
                px[o], px[o + 1], px[o + 2] = plte[v * 3], plte[v * 3 + 1], plte[v * 3 + 2]
            elif ct == 4:
                g, a = row[i], row[i + (2 if bd == 16 else 1)]
                g = (g * a + 255 * (255 - a)) // 255
                px[o] = px[o + 1] = px[o + 2] = g
            else:  # ct == 6
                if bd == 8:
                    r, g, b, a = row[i], row[i + 1], row[i + 2], row[i + 3]
                else:
                    r, g, b, a = row[i], row[i + 2], row[i + 4], row[i + 6]
                px[o] = (r * a + 255 * (255 - a)) // 255
                px[o + 1] = (g * a + 255 * (255 - a)) // 255
                px[o + 2] = (b * a + 255 * (255 - a)) // 255
            o += 3
    return w, h, px


ZIGZAG = (
    0, 1, 8, 16, 9, 2, 3, 10,
    17, 24, 32, 25, 18, 11, 4, 5,
    12, 19, 26, 33, 40, 48, 41, 34,
    27, 20, 13, 6, 7, 14, 21, 28,
    35, 42, 49, 56, 57, 50, 43, 36,
    29, 22, 15, 23, 30, 37, 44, 51,
    58, 59, 52, 45, 38, 31, 39, 46,
    53, 60, 61, 54, 47, 55, 62, 63)

_COS = [[math.cos((2 * x + 1) * u * math.pi / 16.0) for x in range(8)] for u in range(8)]
_CF = [1.0 / math.sqrt(2.0)] + [1.0] * 7


def _idct8x8(F):
    """两次一维 IDCT；F 为自然序（行优先）64 系数，返回 64 个像素值。"""
    tmp = [[0.0] * 8 for _ in range(8)]
    for v in range(8):
        Fv = F[v * 8:v * 8 + 8]
        tv = tmp[v]
        for x in range(8):
            s = 0.0
            for u in range(8):
                fu = Fv[u]
                if fu:
                    s += _CF[u] * fu * _COS[u][x]
            tv[x] = s
    out = [0] * 64
    for y in range(8):
        cy = _COS  # alias
        for x in range(8):
            s = 0.0
            for v in range(8):
                t = tmp[v][x]
                if t:
                    s += _CF[v] * t * cy[v][y]
            val = int(round(0.25 * s)) + 128
            out[y * 8 + x] = 0 if val < 0 else (255 if val > 255 else val)
    return out


class _JBits(object):
    """JPEG 熵编码位流：处理 0xFF00 填充与 RSTn 重启标记。"""

    def __init__(self, data, pos):
        self.d = data
        self.p = pos
        self.buf = 0
        self.nb = 0
        self.end = False

    def _byte(self):
        if self.end:
            return 0
        d = self.d
        if self.p >= len(d):
            self.end = True
            return 0
        b = d[self.p]
        if b == 0xFF:
            b2 = d[self.p + 1] if self.p + 1 < len(d) else 0xD9
            if b2 == 0x00:
                self.p += 2
                return 0xFF
            if 0xD0 <= b2 <= 0xD7:
                if self.nb != 0:
                    raise ImgError("JPEG_CORRUPT", "restart marker mid-byte")
                self.p += 2
                return self._byte()
            self.end = True  # 下一个 marker：扫描结束
            return 0
        self.p += 1
        return b

    def bits(self, n):
        while self.nb < n:
            self.buf = (self.buf << 8) | self._byte()
            self.nb += 8
        self.nb -= n
        return (self.buf >> self.nb) & ((1 << n) - 1)

    def restart_align(self):
        self.buf = 0
        self.nb = 0


def _huff_lut(counts, symbols):
    lut, code, k = {}, 0, 0
    for length in range(1, 17):
        for _ in range(counts[length - 1]):
            lut[(length, code)] = symbols[k]
            k += 1
            code += 1
        code <<= 1
    return lut


def _huffdec(lut, br):
    code = 0
    for length in range(1, 17):
        code = (code << 1) | br.bits(1)
        sym = lut.get((length, code))
        if sym is not None:
            return sym
    raise ImgError("JPEG_CORRUPT", "bad huffman code")


def _extend(v, s):
    if s == 0:
        return 0
    return v - (1 << s) + 1 if v < (1 << (s - 1)) else v


def read_jpeg(data):
    if data[:2] != b"\xff\xd8":
        raise ImgError("JPEG_CORRUPT", "bad SOI")
    pos, qt, huff, comps = 2, {}, {}, []
    w = h = 0
    restart_interval = 0
    scan = None
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            pos += 1
            continue
        mk = data[pos + 1]
        if mk in (0x00, 0x01) or 0xD0 <= mk <= 0xD8:
            pos += 2
            continue
        (seglen,) = struct.unpack(">H", data[pos + 2:pos + 4])
        seg = data[pos + 4:pos + 2 + seglen]
        if len(seg) < seglen - 2:
            raise ImgError("JPEG_CORRUPT", "truncated segment")
        if mk == 0xDB:  # DQT
            q = 0
            while q < len(seg):
                pq, tq = seg[q] >> 4, seg[q] & 15
                if pq != 0:
                    raise ImgError("JPEG_UNSUPPORTED", "16-bit quant tables")
                tab = [0] * 64  # 段内为 zigzag 序，转存为自然序
                for i in range(64):
                    tab[ZIGZAG[i]] = seg[q + 1 + i]
                qt[tq] = tab
                q += 65
        elif mk == 0xC4:  # DHT
            q = 0
            while q < len(seg):
                tc_th = seg[q]
                counts = list(seg[q + 1:q + 17])
                n = sum(counts)
                symbols = list(seg[q + 17:q + 17 + n])
                huff[tc_th] = _huff_lut(counts, symbols)
                q += 17 + n
        elif mk in (0xC0, 0xC1):  # SOF0/1 基线/扩展顺序
            if seg[0] != 8:
                raise ImgError("JPEG_UNSUPPORTED", "sample precision %d" % seg[0])
            h, w = struct.unpack(">HH", seg[1:5])
            nc = seg[5]
            comps = []
            for i in range(nc):
                cid, hv, tq = seg[6 + 3 * i:9 + 3 * i]
                comps.append({"id": cid, "h": hv >> 4, "v": hv & 15, "tq": tq})
            if nc not in (1, 3):
                raise ImgError("JPEG_UNSUPPORTED", "%d components" % nc)
        elif mk in (0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB,
                    0xCD, 0xCE, 0xCF):
            raise ImgError("JPEG_UNSUPPORTED",
                           "progressive/arith JPEG (marker FF%02X)" % mk)
        elif mk == 0xDD:  # DRI
            (restart_interval,) = struct.unpack(">H", seg[:2])
        elif mk == 0xDA:  # SOS
            ns = seg[0]
            scan = []
            for i in range(ns):
                cid, td_ta = seg[1 + 2 * i:3 + 2 * i]
                scan.append({"id": cid, "td": td_ta >> 4, "ta": td_ta & 15})
            pos += 2 + seglen
            break
        pos += 2 + seglen
    if scan is None or not comps:
        raise ImgError("JPEG_CORRUPT", "no scan found")
    if w <= 0 or h <= 0:
        raise ImgError("JPEG_CORRUPT", "bad geometry")
    hmax = max(c["h"] for c in comps)
    vmax = max(c["v"] for c in comps)
    for c in comps:
        if c["h"] not in (1, 2, 4) or c["v"] not in (1, 2, 4):
            raise ImgError("JPEG_UNSUPPORTED", "sampling %dx%d" % (c["h"], c["v"]))
        if c["tq"] not in qt:
            raise ImgError("JPEG_CORRUPT", "missing quant table")
    mcux = (w + 8 * hmax - 1) // (8 * hmax)
    mcuy = (h + 8 * vmax - 1) // (8 * vmax)
    for c in comps:
        c["pw"] = mcux * 8 * c["h"]
        c["ph"] = mcuy * 8 * c["v"]
        c["plane"] = [[0] * c["pw"] for _ in range(c["ph"])]
        c["dc"] = 0
    cmap = {c["id"]: c for c in comps}
    br = _JBits(data, pos)
    mcu = 0
    for my in range(mcuy):
        for mx in range(mcux):
            if restart_interval and mcu and mcu % restart_interval == 0:
                br.restart_align()
                for c in comps:
                    c["dc"] = 0
            for sc in scan:
                c = cmap[sc["id"]]
                dclut = huff.get(sc["td"])
                aclut = huff.get(0x10 | sc["ta"])
                if dclut is None or aclut is None:
                    raise ImgError("JPEG_CORRUPT", "missing huffman table")
                qtab = qt[c["tq"]]
                for vv in range(c["v"]):
                    for hh in range(c["h"]):
                        s = _huffdec(dclut, br)
                        c["dc"] += _extend(br.bits(s), s)
                        coef = [0] * 64
                        coef[0] = c["dc"] * qtab[0]
                        k = 1
                        while k < 64:
                            rs = _huffdec(aclut, br)
                            r, s = rs >> 4, rs & 15
                            if s == 0:
                                if r == 15:
                                    k += 16
                                    continue
                                break
                            k += r
                            if k > 63:
                                raise ImgError("JPEG_CORRUPT", "AC index overflow")
                            z = ZIGZAG[k]
                            coef[z] = _extend(br.bits(s), s) * qtab[z]
                            k += 1
                        block = _idct8x8(coef)
                        x0 = (mx * c["h"] + hh) * 8
                        y0 = (my * c["v"] + vv) * 8
                        plane = c["plane"]
                        for by in range(8):
                            row = plane[y0 + by]
                            base = by * 8
                            for bx in range(8):
                                row[x0 + bx] = block[base + bx]
            mcu += 1
    px = bytearray(w * h * 3)
    if len(comps) == 1:
        c = comps[0]
        for y in range(h):
            sy = y * c["v"] // vmax
            row = c["plane"][sy]
            o = y * w * 3
            for x in range(w):
                g = row[x * c["h"] // hmax]
                px[o] = px[o + 1] = px[o + 2] = g
                o += 3
    else:
        yc, cb, cr = comps[0], comps[1], comps[2]
        for y in range(h):
            o = y * w * 3
            yy = y * yc["v"] // vmax
            by = y * cb["v"] // vmax
            ry = y * cr["v"] // vmax
            yrow, brow, rrow = yc["plane"][yy], cb["plane"][by], cr["plane"][ry]
            for x in range(w):
                Y = yrow[x * yc["h"] // hmax]
                cbv = brow[x * cb["h"] // hmax] - 128
                crv = rrow[x * cr["h"] // hmax] - 128
                r = Y + 1.402 * crv
                g = Y - 0.344136 * cbv - 0.714136 * crv
                b = Y + 1.772 * cbv
                px[o] = 0 if r < 0 else (255 if r > 255 else int(r + 0.5))
                px[o + 1] = 0 if g < 0 else (255 if g > 255 else int(g + 0.5))
                px[o + 2] = 0 if b < 0 else (255 if b > 255 else int(b + 0.5))
                o += 3
    return w, h, px


def load_image(path):
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        raise ImgError("IMAGE_MISSING", str(exc))
    if len(data) < 16:
        raise ImgError("IMAGE_CORRUPT", "file too small")
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h, px = read_png(data)
        fmt = "png"
    elif data[:2] == b"\xff\xd8":
        w, h, px = read_jpeg(data)
        fmt = "jpeg"
    else:
        raise ImgError("IMAGE_FORMAT_UNSUPPORTED", "only PNG/JPG supported")
    return {"width": w, "height": h, "px": px, "format": fmt}


# ======================================================================
# 元数据 meta.json
# ======================================================================

NAMED_COLORS = {
    "red": (255, 0, 0), "green": (0, 128, 0), "blue": (0, 0, 255),
    "black": (0, 0, 0), "white": (255, 255, 255), "orange": (255, 165, 0),
    "purple": (128, 0, 128), "brown": (165, 42, 42), "gray": (128, 128, 128),
    "grey": (128, 128, 128), "yellow": (255, 255, 0), "cyan": (0, 255, 255),
    "magenta": (255, 0, 255), "pink": (255, 192, 203), "olive": (128, 128, 0),
    "teal": (0, 128, 128), "navy": (0, 0, 128), "lime": (0, 255, 0),
    "darkred": (139, 0, 0), "darkblue": (0, 0, 139), "darkgreen": (0, 100, 0),
}


class MetaError(Exception):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def parse_color(s):
    if not isinstance(s, str):
        raise MetaError("META_COLOR_INVALID", "color must be string: %r" % (s,))
    t = s.strip().lower()
    if t in NAMED_COLORS:
        return NAMED_COLORS[t]
    if t.startswith("#"):
        t = t[1:]
    if len(t) == 3:
        try:
            return tuple(int(c * 2, 16) for c in t)
        except ValueError:
            pass
    if len(t) == 6:
        try:
            return (int(t[0:2], 16), int(t[2:4], 16), int(t[4:6], 16))
        except ValueError:
            pass
    raise MetaError("META_COLOR_INVALID", "unparseable color: %r" % s)


def hex_color(rgb):
    return "#%02x%02x%02x" % rgb


def load_meta(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            meta = json.load(fh)
    except OSError as exc:
        raise MetaError("META_MISSING", str(exc))
    except ValueError as exc:
        raise MetaError("META_CORRUPT", "JSON: %s" % exc)
    validate_meta(meta)
    return meta


def validate_meta(meta):
    if not isinstance(meta, dict):
        raise MetaError("META_INVALID", "meta must be a JSON object")
    for axis in ("x_axis", "y_axis"):
        if axis not in meta or not isinstance(meta[axis], dict):
            raise MetaError("META_FIELD_MISSING", axis)
        a = meta[axis]
        for field in ("type", "name"):
            if field not in a:
                raise MetaError("META_FIELD_MISSING", "%s.%s" % (axis, field))
        if a["type"] not in ("linear", "log", "ratio"):
            raise MetaError("META_AXIS_TYPE_INVALID", "%s.type=%r" % (axis, a["type"]))
        if not isinstance(a["name"], str) or not a["name"]:
            raise MetaError("META_FIELD_MISSING", "%s.name empty" % axis)
    if meta["x_axis"]["type"] != "linear":
        raise MetaError("META_AXIS_TYPE_INVALID", "x 轴按题面限定为线性轴")
    for axis in ("x_axis", "y_axis"):
        a = meta[axis]
        lo = a.get("min", 0.0 if a["type"] == "ratio" else None)
        hi = a.get("max", 1.0 if a["type"] == "ratio" else None)
        if lo is None or hi is None:
            raise MetaError("META_FIELD_MISSING", "%s.min/max" % axis)
        if not (isinstance(lo, (int, float)) and isinstance(hi, (int, float))):
            raise MetaError("META_FIELD_INVALID", "%s.min/max not numeric" % axis)
        if not hi > lo:
            raise MetaError("META_FIELD_INVALID", "%s.min>=max" % axis)
        if a["type"] == "log" and lo <= 0:
            raise MetaError("META_FIELD_INVALID", "log 轴 min 必须为正")
        a["min"], a["max"] = float(lo), float(hi)
    series = meta.get("series")
    if not isinstance(series, list) or not series:
        raise MetaError("META_FIELD_MISSING", "series 不能为空")
    names = set()
    for i, s in enumerate(series):
        for field in ("name", "color", "type"):
            if field not in s:
                raise MetaError("META_FIELD_MISSING", "series[%d].%s" % (i, field))
        if s["type"] not in ("line", "bar"):
            raise MetaError("META_SERIES_TYPE_INVALID", "series[%d].type=%r" % (i, s["type"]))
        if s["name"] in names:
            raise MetaError("META_SERIES_DUPLICATE", s["name"])
        names.add(s["name"])
        s["rgb"] = parse_color(s["color"])
    if "plot_area_px" in meta:
        pa = meta["plot_area_px"]
        if (not isinstance(pa, list) or len(pa) != 4
                or not all(isinstance(v, (int, float)) for v in pa)
                or not (pa[2] > pa[0] and pa[3] > pa[1])):
            raise MetaError("META_FIELD_INVALID", "plot_area_px 需为 [x0,y0,x1,y1]")


def check_meta_cmd(meta_path):
    try:
        meta = load_meta(meta_path)
    except MetaError as exc:
        return 1, {"ok": False, "errors": [{"code": exc.code, "detail": exc.detail}]}
    return 0, {"ok": True, "series": [s["name"] for s in meta["series"]],
               "x_axis": meta["x_axis"]["type"], "y_axis": meta["y_axis"]["type"],
               "plot_area_px": meta.get("plot_area_px")}


# ======================================================================
# 坐标标定：像素 ↔ 数值（线性 / 对数 / 按坐标框高度比例）
# ======================================================================

def detect_plot_box(px, w, h):
    """深色坐标框自动检测；失败抛 ImgError('PLOT_BOX_NOT_FOUND')。"""
    dark = 100
    rowcnt = [0] * h
    colcnt = [0] * w
    for y in range(h):
        base = y * w * 3
        c = 0
        for x in range(w):
            i = base + x * 3
            if px[i] < dark and px[i + 1] < dark and px[i + 2] < dark:
                c += 1
        rowcnt[y] = c
    for x in range(w):
        c = 0
        for y in range(h):
            i = (y * w + x) * 3
            if px[i] < dark and px[i + 1] < dark and px[i + 2] < dark:
                c += 1
        colcnt[x] = c
    rows = [y for y in range(h) if rowcnt[y] >= 0.5 * w]
    cols = [x for x in range(w) if colcnt[x] >= 0.5 * h]
    if rows and cols:
        box = (min(cols), min(rows), max(cols), max(rows))
    else:
        xs = [x for x in range(w) if colcnt[x] > 0]
        ys = [y for y in range(h) if rowcnt[y] > 0]
        if not xs or not ys:
            raise ImgError("PLOT_BOX_NOT_FOUND",
                           "未检测到坐标框；请在 meta.json 提供 plot_area_px")
        box = (min(xs), min(ys), max(xs), max(ys))
    if box[2] - box[0] < 20 or box[3] - box[1] < 20:
        raise ImgError("PLOT_BOX_NOT_FOUND",
                       "坐标框过小 %s；请在 meta.json 提供 plot_area_px" % (box,))
    return box


class Calib(object):
    """plot box 像素 ↔ 轴数值。x 线性；y 线性/对数/高度比例。"""

    def __init__(self, box, meta):
        self.x0, self.y0, self.x1, self.y1 = [float(v) for v in box]
        self.xmin, self.xmax = meta["x_axis"]["min"], meta["x_axis"]["max"]
        self.ytype = meta["y_axis"]["type"]
        self.ymin, self.ymax = meta["y_axis"]["min"], meta["y_axis"]["max"]
        if self.ytype == "log":
            self.l0, self.l1 = math.log10(self.ymin), math.log10(self.ymax)

    def x_val(self, col):
        return self.xmin + (col - self.x0) / (self.x1 - self.x0) * (self.xmax - self.xmin)

    def y_val(self, row):
        frac = (self.y1 - row) / (self.y1 - self.y0)
        if self.ytype == "log":
            return 10.0 ** (self.l0 + frac * (self.l1 - self.l0))
        return self.ymin + frac * (self.ymax - self.ymin)

    def x_col(self, val):
        return self.x0 + (val - self.xmin) / (self.xmax - self.xmin) * (self.x1 - self.x0)

    def y_row(self, val):
        if self.ytype == "log":
            frac = (math.log10(val) - self.l0) / (self.l1 - self.l0)
        else:
            frac = (val - self.ymin) / (self.ymax - self.ymin)
        return self.y1 - frac * (self.y1 - self.y0)


# ======================================================================
# 系列分离与数据提取
# ======================================================================

def classify_pixel(px, i, series_rgb):
    """返回最近系列下标；距离超阈值返回 -1。"""
    r, g, b = px[i], px[i + 1], px[i + 2]
    best, bi = COLOR_THR2, -1
    for si, (sr, sg, sb) in enumerate(series_rgb):
        d2 = (r - sr) ** 2 + (g - sg) ** 2 + (b - sb) ** 2
        if d2 < best:
            best, bi = d2, si
    return bi


def extract_series(img, meta, box, uncertainty):
    w, h, px = img["width"], img["height"], img["px"]
    series = meta["series"]
    srgb = [s["rgb"] for s in series]
    for i in range(len(series)):
        for j in range(i + 1, len(series)):
            a, b = srgb[i], srgb[j]
            d2 = sum((a[k] - b[k]) ** 2 for k in range(3))
            if d2 < 100 * 100:
                uncertainty.append(
                    "系列 %r 与 %r 颜色相近（RGB 距离 %.0f），重叠像素按最近色归类，可能互相污染"
                    % (series[i]["name"], series[j]["name"], math.sqrt(d2)))
    cal = Calib(box, meta)
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    out = {s["name"]: [] for s in series}
    hits = {s["name"]: 0 for s in series}
    for col in range(x0 + 1, x1):
        base = col * 3
        colhits = {}
        for row in range(y0 + 1, y1):
            si = classify_pixel(px, (row * w) * 3 + base, srgb)
            if si >= 0:
                colhits.setdefault(si, []).append(row)
                hits[series[si]["name"]] += 1
        for si, rows in colhits.items():
            s = series[si]
            if s["type"] == "line":
                rows.sort()
                med = rows[len(rows) // 2] if len(rows) % 2 else 0.5 * (rows[len(rows) // 2 - 1] + rows[len(rows) // 2])
                out[s["name"]].append((cal.x_val(col), cal.y_val(med)))
    for si, s in enumerate(series):
        if s["type"] != "bar":
            continue
        # 竖棒：连续列分组 → 棒中心 x 与棒顶 y
        cols = []
        for col in range(x0 + 1, x1):
            base = col * 3
            found = False
            for row in range(y0 + 1, y1):
                si2 = classify_pixel(px, (row * w) * 3 + base, srgb)
                if si2 == si:
                    found = True
                    break
            if found:
                cols.append(col)
        bars = []
        for col in cols:
            if bars and col - bars[-1][1] <= 1:
                bars[-1][1] = col
            else:
                bars.append([col, col])
        points = []
        for a, b in bars:
            top = y1
            for col in range(a, b + 1):
                base = col * 3
                for row in range(y0 + 1, y1):
                    if classify_pixel(px, (row * w) * 3 + base, srgb) == si:
                        if row < top:
                            top = row
                        break
            points.append((cal.x_val(0.5 * (a + b)), cal.y_val(top)))
        out[s["name"]] = points
    return out, hits, cal


# ======================================================================
# 输出：data.csv（表头固定 series,x,y）
# ======================================================================

def fmt_num(v):
    return "%.6g" % v


def write_csv(path, points_by_series, order):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["series", "x", "y"])
        for name in order:
            for x, y in points_by_series[name]:
                wr.writerow([name, fmt_num(x), fmt_num(y)])


def read_csv_rows(path):
    with open(path, "r", encoding="utf-8", newline="") as fh:
        rdr = csv.reader(fh)
        rows = list(rdr)
    return rows


# ======================================================================
# 输出：figure.svg（文字可编辑 + 真实矢量图元；严禁嵌入位图）
# ======================================================================

SVG_W, SVG_H = 800, 600
SVG_BOX = (80.0, 40.0, 760.0, 520.0)  # x0,y0,x1,y1


def _svg_ticks(meta):
    xt = [meta["x_axis"]["min"] + i * (meta["x_axis"]["max"] - meta["x_axis"]["min"]) / 5.0
          for i in range(6)]
    ya = meta["y_axis"]
    if ya["type"] == "log":
        k0, k1 = math.ceil(math.log10(ya["min"])), math.floor(math.log10(ya["max"]))
        yt = [10.0 ** k for k in range(int(k0), int(k1) + 1)]
        for v in (ya["min"], ya["max"]):
            if all(abs(v - t) > 1e-12 * max(1.0, abs(t)) for t in yt):
                yt.append(v)
        yt.sort()
    else:
        yt = [ya["min"] + i * (ya["max"] - ya["min"]) / 5.0 for i in range(6)]
    return xt, yt


def render_svg(path, meta, points_by_series):
    xa, ya = meta["x_axis"], meta["y_axis"]
    x0, y0, x1, y1 = SVG_BOX

    def sx(v):
        return x0 + (v - xa["min"]) / (xa["max"] - xa["min"]) * (x1 - x0)

    def sy(v):
        if ya["type"] == "log":
            f = (math.log10(v) - math.log10(ya["min"])) / (math.log10(ya["max"]) - math.log10(ya["min"]))
        else:
            f = (v - ya["min"]) / (ya["max"] - ya["min"])
        return y1 - f * (y1 - y0)

    xt, yt = _svg_ticks(meta)
    L = []
    L.append('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" '
             'width="%d" height="%d">' % (SVG_W, SVG_H, SVG_W, SVG_H))
    L.append('<rect x="0" y="0" width="%d" height="%d" fill="#ffffff"/>' % (SVG_W, SVG_H))
    L.append('<rect x="%g" y="%g" width="%g" height="%g" fill="none" '
             'stroke="#000000" stroke-width="1.5"/>' % (x0, y0, x1 - x0, y1 - y0))
    for t in xt:
        px = sx(t)
        L.append('<line x1="%.2f" y1="%g" x2="%.2f" y2="%g" stroke="#000000" stroke-width="1"/>' % (px, y1, px, y1 + 6))
        L.append('<text x="%.2f" y="%g" font-family="Helvetica" font-size="12" '
                 'text-anchor="middle" fill="#000000">%s</text>' % (px, y1 + 20, xml_escape(fmt_num(t))))
    for t in yt:
        py = sy(t)
        L.append('<line x1="%g" y1="%.2f" x2="%g" y2="%.2f" stroke="#000000" stroke-width="1"/>' % (x0 - 6, py, x0, py))
        L.append('<text x="%g" y="%.2f" font-family="Helvetica" font-size="12" '
                 'text-anchor="end" fill="#000000">%s</text>' % (x0 - 8, py + 4, xml_escape(fmt_num(t))))
    L.append('<text x="%.2f" y="%d" font-family="Helvetica" font-size="15" text-anchor="middle" '
             'fill="#000000" data-axis="x">%s</text>' % ((x0 + x1) / 2, SVG_H - 20, xml_escape(xa["name"])))
    L.append('<text x="20" y="%.2f" font-family="Helvetica" font-size="15" text-anchor="middle" '
             'fill="#000000" data-axis="y" transform="rotate(-90 20 %.2f)">%s</text>'
             % ((y0 + y1) / 2, (y0 + y1) / 2, xml_escape(ya["name"])))
    # 数据图元：折线 polyline / 竖棒 rect，均为真实矢量，禁止 <image>
    for s in meta["series"]:
        name, color = s["name"], hex_color(s["rgb"])
        pts = points_by_series.get(name, [])
        L.append('<g data-series="%s" data-type="%s">' % (xml_escape(name), s["type"]))
        if s["type"] == "line":
            if len(pts) >= 2:
                pstr = " ".join("%.2f,%.2f" % (sx(px_), sy(py_)) for px_, py_ in pts)
                L.append('<polyline data-role="data" points="%s" fill="none" stroke="%s" '
                         'stroke-width="2"/>' % (pstr, color))
            for px_, py_ in pts[:0]:
                pass
        else:
            xs = sorted(px_ for px_, _ in pts)
            gap = min((xs[i + 1] - xs[i] for i in range(len(xs) - 1)), default=1.0)
            bw = 0.6 * abs(sx(xa["min"] + gap) - sx(xa["min"])) if len(xs) > 1 else 20.0
            for px_, py_ in pts:
                cx, top = sx(px_), sy(py_)
                L.append('<rect data-role="data" x="%.2f" y="%.2f" width="%.2f" height="%.2f" '
                         'fill="%s"/>' % (cx - bw / 2, top, bw, y1 - top, color))
        L.append('</g>')
    # 图例：色块 + 可编辑文本
    lx = x1 - 150
    for i, s in enumerate(meta["series"]):
        ly = y0 + 16 + i * 20
        L.append('<rect x="%g" y="%g" width="14" height="10" fill="%s"/>' % (lx, ly - 9, hex_color(s["rgb"])))
        L.append('<text x="%g" y="%g" font-family="Helvetica" font-size="12" fill="#000000" '
                 'data-legend="%s">%s</text>' % (lx + 20, ly, xml_escape(s["name"]), xml_escape(s["name"])))
    L.append('</svg>')
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(L) + "\n")


# ======================================================================
# 机检：check-csv / check-svg / check-fidelity
# ======================================================================

def check_csv(csv_path, meta):
    errors = []
    try:
        rows = read_csv_rows(csv_path)
    except OSError as exc:
        return {"ok": False, "errors": [{"code": "CSV_MISSING", "detail": str(exc)}]}
    if not rows:
        return {"ok": False, "errors": [{"code": "CSV_EMPTY", "detail": "no rows"}]}
    if rows[0] != ["series", "x", "y"]:
        errors.append({"code": "CSV_HEADER_INVALID",
                       "detail": "表头必须逐字为 series,x,y，实际 %r" % (rows[0],)})
    spec = {s["name"]: s for s in meta["series"]}
    seen = {}
    xmin, xmax = meta["x_axis"]["min"], meta["x_axis"]["max"]
    ymin, ymax = meta["y_axis"]["min"], meta["y_axis"]["max"]
    xtol = 0.01 * (xmax - xmin)
    ytol = 0.02 * (ymax - ymin) if meta["y_axis"]["type"] != "log" else None
    for ln, row in enumerate(rows[1:], start=2):
        if len(row) != 3:
            errors.append({"code": "CSV_ROW_INVALID", "locator": "line %d" % ln,
                           "detail": repr(row)})
            continue
        name, xs, ys = row
        if name not in spec:
            errors.append({"code": "SERIES_UNKNOWN", "locator": "line %d" % ln,
                           "detail": "系列 %r 不在 meta.json" % name})
            continue
        try:
            x, y = float(xs), float(ys)
        except ValueError:
            errors.append({"code": "CSV_VALUE_NONNUMERIC", "locator": "line %d" % ln,
                           "detail": repr(row)})
            continue
        if not (math.isfinite(x) and math.isfinite(y)):
            errors.append({"code": "CSV_VALUE_NONNUMERIC", "locator": "line %d" % ln,
                           "detail": "non-finite"})
            continue
        if not (xmin - xtol <= x <= xmax + xtol):
            errors.append({"code": "X_OUT_OF_RANGE", "locator": "line %d" % ln,
                           "detail": "x=%g 超出 [%g,%g]" % (x, xmin, xmax)})
        if meta["y_axis"]["type"] == "log":
            if y <= 0:
                errors.append({"code": "LOG_NONPOSITIVE", "locator": "line %d" % ln,
                               "detail": "对数轴 y 必须为正，实际 %g" % y})
            elif not (ymin * 0.9 <= y <= ymax * 1.1):
                errors.append({"code": "Y_OUT_OF_RANGE", "locator": "line %d" % ln,
                               "detail": "y=%g 超出 [%g,%g]" % (y, ymin, ymax)})
        else:
            if not (ymin - ytol <= y <= ymax + ytol):
                errors.append({"code": "Y_OUT_OF_RANGE", "locator": "line %d" % ln,
                               "detail": "y=%g 超出 [%g,%g]" % (y, ymin, ymax)})
        seen.setdefault(name, []).append((x, y))
    for name, s in spec.items():
        pts = seen.get(name, [])
        if not pts:
            errors.append({"code": "SERIES_MISSING_IN_CSV",
                           "detail": "系列 %r 在 data.csv 中没有数据行（系列未分清）" % name})
            continue
        need = 2 if s["type"] == "line" else 1
        if len(pts) < need:
            errors.append({"code": "SERIES_TOO_SPARSE",
                           "detail": "系列 %r 仅 %d 个点" % (name, len(pts))})
        if s["type"] == "line":
            xs = [p[0] for p in pts]
            if any(xs[i + 1] < xs[i] - 1e-12 for i in range(len(xs) - 1)):
                errors.append({"code": "CSV_X_UNSORTED",
                               "detail": "系列 %r 折线 x 未按升序" % name})
    return {"ok": not errors, "errors": errors,
            "series_points": {k: len(v) for k, v in seen.items()}}


def _localname(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def check_svg(svg_path, meta):
    errors = []
    try:
        with open(svg_path, "r", encoding="utf-8") as fh:
            raw = fh.read()
    except OSError as exc:
        return {"ok": False, "errors": [{"code": "SVG_MISSING", "detail": str(exc)}]}
    if "data:image" in raw or "base64" in raw:
        errors.append({"code": "EMBEDDED_RASTER",
                       "detail": "检测到 data:image/base64，严禁位图嵌入冒充矢量重绘"})
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        return {"ok": False, "errors": [{"code": "SVG_CORRUPT", "detail": str(exc)}]}
    elems = list(root.iter())
    texts = []
    series_elems = {}
    for el in elems:
        tag = _localname(el.tag)
        if tag == "image":
            errors.append({"code": "EMBEDDED_RASTER",
                           "detail": "检出 <image> 元素，严禁位图嵌入冒充矢量重绘"})
        if tag == "text":
            texts.append((el.text or "").strip())
        ds = el.attrib.get("data-series")
        if ds and tag in ("polyline", "path", "rect", "line", "circle", "ellipse",
                          "polygon", "g"):
            series_elems.setdefault(ds, []).append(el)
    textset = set(texts)
    for axis, key in (("x", "x_axis"), ("y", "y_axis")):
        want = meta[key]["name"]
        if want not in textset:
            errors.append({"code": "AXIS_LABEL_MISSING",
                           "detail": "%s 轴名称 %r 未作为可编辑 <text> 出现（文字可能被转曲）"
                           % (axis, want)})
    for v, label in ((meta["x_axis"]["min"], "xmin"), (meta["x_axis"]["max"], "xmax"),
                     (meta["y_axis"]["min"], "ymin"), (meta["y_axis"]["max"], "ymax")):
        if fmt_num(v) not in textset:
            errors.append({"code": "AXIS_RANGE_MISMATCH",
                           "detail": "轴范围端点 %s=%s 未在刻度文本中出现" % (label, fmt_num(v))})
    for s in meta["series"]:
        name = s["name"]
        els = series_elems.get(name, [])
        data_els = [e for e in els if _localname(e.tag) != "g"]
        if not data_els:
            for e in els:  # data-series 标在 <g> 上：取子图元
                data_els = [c for c in e.iter()
                            if _localname(c.tag) in ("polyline", "path", "rect", "line",
                                                     "polygon", "circle", "ellipse")]
        if not data_els:
            errors.append({"code": "SERIES_MISSING_IN_SVG",
                           "detail": "系列 %r 没有对应的数据矢量图元" % name})
            continue
        want_rgb = s["rgb"]
        col_ok = False
        for e in data_els:
            attr = "stroke" if s["type"] == "line" else "fill"
            val = e.attrib.get(attr)
            if not val:
                continue
            try:
                got = parse_color(val)
            except MetaError:
                continue
            if max(abs(got[k] - want_rgb[k]) for k in range(3)) <= 8:
                col_ok = True
                break
        if not col_ok:
            errors.append({"code": "SERIES_COLOR_MISMATCH",
                           "detail": "系列 %r 图元颜色与 meta 指定 %s 不符" % (name, s["color"])})
        if name not in textset:
            errors.append({"code": "SERIES_LEGEND_MISSING",
                           "detail": "图例缺少系列名 %r 的可编辑文本" % name})
    return {"ok": not errors, "errors": errors, "text_count": len(texts),
            "series_in_svg": sorted(series_elems)}


def fidelity_check(img, meta, csv_path, tol=3.0, min_ratio=0.75, min_series=0.5):
    """把 data.csv 逐点按标定回填为像素，核验落点邻域确为该系列颜色。真算，不采信申报。"""
    rows = read_csv_rows(csv_path)
    if not rows or rows[0] != ["series", "x", "y"]:
        return {"ok": False, "errors": [{"code": "CSV_HEADER_INVALID",
                                         "detail": "表头必须逐字为 series,x,y"}]}
    if "plot_area_px" in meta:
        box = [float(v) for v in meta["plot_area_px"]]
    else:
        box = detect_plot_box(img["px"], img["width"], img["height"])
    cal = Calib(box, meta)
    spec = {s["name"]: i for i, s in enumerate(meta["series"])}
    srgb = [s["rgb"] for s in meta["series"]]
    w, h, px = img["width"], img["height"], img["px"]
    per = {s["name"]: [0, 0] for s in meta["series"]}  # name -> [hit, total]
    for row in rows[1:]:
        if len(row) != 3 or row[0] not in spec:
            continue
        try:
            xv, yv = float(row[1]), float(row[2])
        except ValueError:
            continue
        si = spec[row[0]]
        if meta["y_axis"]["type"] == "log" and yv <= 0:
            per[row[0]][1] += 1
            continue
        col = int(round(cal.x_col(xv)))
        r0 = int(round(cal.y_row(yv)))
        hit = False
        for dy in range(-int(tol), int(tol) + 1):
            for dx in range(-int(tol), int(tol) + 1):
                xx, yy = col + dx, r0 + dy
                if 0 <= xx < w and 0 <= yy < h:
                    if classify_pixel(px, (yy * w + xx) * 3, srgb) == si:
                        hit = True
                        break
            if hit:
                break
        per[row[0]][0] += 1 if hit else 0
        per[row[0]][1] += 1
    errors, ratios = [], {}
    tot_h = tot_n = 0
    for s in meta["series"]:
        hh, nn = per[s["name"]]
        tot_h += hh
        tot_n += nn
        ratios[s["name"]] = (hh / nn) if nn else None
        if nn == 0:
            errors.append({"code": "SERIES_MISSING_IN_CSV",
                           "detail": "系列 %r 无数据点" % s["name"]})
        elif hh / nn < min_series:
            errors.append({"code": "FIDELITY_LOW",
                           "detail": "系列 %r 回填命中率 %.3f < %.2f（标定或数据不实）"
                           % (s["name"], hh / nn, min_series)})
    overall = (tot_h / tot_n) if tot_n else 0.0
    if tot_n and overall < min_ratio:
        errors.append({"code": "FIDELITY_LOW",
                       "detail": "整体回填命中率 %.3f < %.2f" % (overall, min_ratio)})
    return {"ok": not errors, "errors": errors, "ratio": overall,
            "per_series": ratios, "points": tot_n, "tol_px": tol}


# ======================================================================
# run：全管线
# ======================================================================

def run_pipeline(image_path, meta_path, outdir):
    os.makedirs(outdir, exist_ok=True)
    result = {
        "challenge": CHALLENGE,
        "status": "failed",
        "tool": {"name": "digitize.py", "version": TOOL_VERSION},
        "input": {"image": os.path.abspath(image_path), "meta": os.path.abspath(meta_path)},
        "outputs": {},
        "calibration": {},
        "series_report": [],
        "checks": {},
        "gain": {"measured_by": "python3 scripts/digitize.py gain baseline_result.json result.json"},
        "uncertainty": ["恢复结果是对图片的估读，不等于找回已经丢失的原始测量记录"],
        "issues": [],
        "run": {"tool_version": TOOL_VERSION,
                "python_version": sys.version.split()[0],
                "started_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "random_seed": 0},
    }

    def dump():
        with open(os.path.join(outdir, "result.json"), "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=1)
        result["outputs"]["result_json"] = os.path.abspath(os.path.join(outdir, "result.json"))

    try:
        with open(image_path, "rb") as fh:
            img_sha = hashlib.sha256(fh.read()).hexdigest()
        with open(meta_path, "rb") as fh:
            meta_sha = hashlib.sha256(fh.read()).hexdigest()
        result["input"]["image_sha256"] = img_sha
        result["input"]["meta_sha256"] = meta_sha
        result["input"]["snapshot"] = hashlib.sha256(
            (img_sha + meta_sha).encode("ascii")).hexdigest()
        img = load_image(image_path)
        meta = load_meta(meta_path)
    except (ImgError, MetaError) as exc:
        result["issues"].append({"code": exc.code, "detail": exc.detail})
        dump()
        return 1, {"ok": False, "status": "failed",
                   "errors": [{"code": exc.code, "detail": exc.detail}],
                   "result": result}
    if "plot_area_px" in meta:
        box = [float(v) for v in meta["plot_area_px"]]
        box_src = "meta.plot_area_px"
    else:
        try:
            box = detect_plot_box(img["px"], img["width"], img["height"])
            box_src = "auto-detect"
        except ImgError as exc:
            result["issues"].append({"code": exc.code, "detail": exc.detail})
            dump()
            return 1, {"ok": False, "status": "failed",
                       "errors": [{"code": exc.code, "detail": exc.detail}],
                       "result": result}
    points, hits, cal = extract_series(img, meta, box, result["uncertainty"])
    result["calibration"] = {
        "plot_area_px": box, "source": box_src,
        "x": {"type": "linear", "min": meta["x_axis"]["min"], "max": meta["x_axis"]["max"]},
        "y": {"type": meta["y_axis"]["type"], "min": meta["y_axis"]["min"],
              "max": meta["y_axis"]["max"]},
        "mapping": "x=xmin+(col-x0)/(x1-x0)*(xmax-xmin); "
                   "y: linear→ymin+frac*(ymax-ymin), log→10^(log10(ymin)+frac*Δlog10), "
                   "ratio→坐标框高度比例 frac=(y1-row)/(y1-y0)"}
    csv_path = os.path.join(outdir, "data.csv")
    svg_path = os.path.join(outdir, "figure.svg")
    order = [s["name"] for s in meta["series"]]
    write_csv(csv_path, points, order)
    render_svg(svg_path, meta, points)
    result["outputs"]["data_csv"] = {"path": os.path.abspath(csv_path),
                                     "sha256": sha256_file(csv_path)}
    result["outputs"]["figure_svg"] = {"path": os.path.abspath(svg_path),
                                       "sha256": sha256_file(svg_path)}
    for s in meta["series"]:
        name = s["name"]
        result["series_report"].append({
            "name": name, "type": s["type"], "color": s["color"],
            "pixels_matched": hits[name], "points": len(points[name])})
        if not points[name]:
            result["issues"].append({
                "code": "SERIES_PIXELS_NOT_FOUND",
                "detail": "系列 %r 未匹配到任何像素（颜色 %s）" % (name, s["color"])})
    # 内建三道机检，结果写入 result.json（audit 会重跑对账）
    c_csv = check_csv(csv_path, meta)
    c_svg = check_svg(svg_path, meta)
    c_fid = fidelity_check(img, meta, csv_path)
    result["checks"] = {"csv": c_csv, "svg": c_svg, "fidelity": c_fid}
    result["gain"].update({
        "fidelity_ratio": c_fid.get("ratio", 0.0),
        "series_recovered": sum(1 for s in meta["series"] if points[s["name"]]),
        "series_total": len(meta["series"]),
        "points_total": sum(len(v) for v in points.values()),
        "editable_svg": 1 if c_svg["ok"] else 0,
    })
    bad = bool(result["issues"]) or not (c_csv["ok"] and c_svg["ok"] and c_fid["ok"])
    result["status"] = "partial" if bad else "ok"
    if result["issues"] and any(i.get("code") == "SERIES_PIXELS_NOT_FOUND"
                                for i in result["issues"]):
        result["status"] = "partial"
    dump()
    return (1 if bad else 0), {"ok": not bad, "status": result["status"],
                               "result": result}


# ======================================================================
# audit / gain
# ======================================================================

CONTRACT_FIELDS = ["challenge", "status", "input", "outputs", "calibration",
                   "checks", "gain", "run"]


def audit(result_path):
    errors = []
    try:
        with open(result_path, "r", encoding="utf-8") as fh:
            res = json.load(fh)
    except (OSError, ValueError) as exc:
        return 1, {"ok": False, "errors": [{"code": "RESULT_CORRUPT", "detail": str(exc)}]}
    for f in CONTRACT_FIELDS:
        if f not in res:
            errors.append({"code": "CONTRACT_FIELD_MISSING", "field": f})
    if errors:
        return 1, {"ok": False, "errors": errors}
    if res.get("challenge") != CHALLENGE:
        errors.append({"code": "CHALLENGE_MISMATCH", "actual": res.get("challenge")})
    if res.get("status") not in ("ok", "partial", "failed"):
        errors.append({"code": "STATUS_INVALID", "actual": res.get("status")})
    inp = res.get("input", {})
    image_p, meta_p = inp.get("image"), inp.get("meta")
    for key, path in (("image", image_p), ("meta", meta_p)):
        if not path or not os.path.isfile(path):
            errors.append({"code": "INPUT_MISSING", "field": key, "path": path})
    if not errors:
        if sha256_file(image_p) != inp.get("image_sha256"):
            errors.append({"code": "INPUT_HASH_MISMATCH", "field": "image"})
        if sha256_file(meta_p) != inp.get("meta_sha256"):
            errors.append({"code": "INPUT_HASH_MISMATCH", "field": "meta"})
    outs = res.get("outputs", {})
    csv_p = (outs.get("data_csv") or {}).get("path")
    svg_p = (outs.get("figure_svg") or {}).get("path")
    for key, path in (("data_csv", csv_p), ("figure_svg", svg_p)):
        if not path or not os.path.isfile(path):
            errors.append({"code": "ARTIFACT_MISSING", "field": key, "path": path})
    if errors:
        return 1, {"ok": False, "errors": errors}
    if sha256_file(csv_p) != outs["data_csv"].get("sha256"):
        errors.append({"code": "ARTIFACT_HASH_MISMATCH", "field": "data_csv"})
    if sha256_file(svg_p) != outs["figure_svg"].get("sha256"):
        errors.append({"code": "ARTIFACT_HASH_MISMATCH", "field": "figure_svg"})
    if errors:
        return 1, {"ok": False, "errors": errors}
    # 申报数字实算对账：重跑三道机检，与 result.json 申报值比对
    try:
        meta = load_meta(meta_p)
        img = load_image(image_p)
    except (MetaError, ImgError) as exc:
        return 1, {"ok": False, "errors": [{"code": exc.code, "detail": exc.detail}]}
    claimed = res.get("checks", {})
    actual = {"csv": check_csv(csv_p, meta), "svg": check_svg(svg_p, meta),
              "fidelity": fidelity_check(img, meta, csv_p)}
    for name in ("csv", "svg", "fidelity"):
        c_ok = bool((claimed.get(name) or {}).get("ok"))
        a_ok = actual[name]["ok"]
        if c_ok != a_ok:
            errors.append({"code": "REPORT_RESULT_MISMATCH",
                           "field": "checks.%s.ok" % name,
                           "claimed": c_ok, "actual": a_ok})
    c_ratio = (claimed.get("fidelity") or {}).get("ratio")
    a_ratio = actual["fidelity"]["ratio"]
    if c_ratio is None or abs(c_ratio - a_ratio) > 1e-9:
        errors.append({"code": "REPORT_RESULT_MISMATCH", "field": "checks.fidelity.ratio",
                       "claimed": c_ratio, "actual": a_ratio})
    g = res.get("gain", {})
    if not g.get("measured_by"):
        errors.append({"code": "CONTRACT_FIELD_MISSING", "field": "gain.measured_by"})
    if "fidelity_ratio" in g and abs(g["fidelity_ratio"] - a_ratio) > 1e-9:
        errors.append({"code": "REPORT_RESULT_MISMATCH", "field": "gain.fidelity_ratio",
                       "claimed": g.get("fidelity_ratio"), "actual": a_ratio})
    for f in ("tool_version", "python_version"):
        if f not in res.get("run", {}):
            errors.append({"code": "VERSION_FIELD_MISSING", "field": "run.%s" % f})
    return (0 if not errors else 1), {
        "ok": not errors, "errors": errors,
        "recheck": {"csv_ok": actual["csv"]["ok"], "svg_ok": actual["svg"]["ok"],
                    "fidelity_ratio": a_ratio}}


def gain(baseline_path, skill_path):
    try:
        with open(baseline_path, "r", encoding="utf-8") as fh:
            base = json.load(fh)
        with open(skill_path, "r", encoding="utf-8") as fh:
            skill = json.load(fh)
    except (OSError, ValueError) as exc:
        return 1, {"ok": False, "error": "RESULT_CORRUPT", "detail": str(exc)}
    fair = (base.get("challenge") == skill.get("challenge")
            and (base.get("input") or {}).get("snapshot")
            and base.get("input", {}).get("snapshot") == skill.get("input", {}).get("snapshot"))
    if not fair:
        return 1, {"ok": False, "error": "GAIN_UNFAIR_COMPARISON",
                   "detail": "challenge 或 input.snapshot 不一致，拒绝比较（须同输入同权限）"}
    metrics = {}
    for key in ("fidelity_ratio", "series_recovered", "points_total", "editable_svg"):
        b = (base.get("gain") or {}).get(key)
        s = (skill.get("gain") or {}).get(key)
        if isinstance(b, (int, float)) and isinstance(s, (int, float)):
            metrics["gain.%s" % key] = {"baseline": b, "skill": s, "delta": s - b}
    block = dict(skill.get("gain") or {})
    block["measured_by"] = "python3 scripts/digitize.py gain %s %s" % (
        baseline_path, skill_path)
    return 0, {"ok": True, "fair": {"same_snapshot": True,
                                    "challenge": base.get("challenge")},
               "metrics": metrics, "result_gain_block": block}


# ======================================================================
# mksample：纯标准库合成自测样例（PNG 写出 + meta + 真值）
# ======================================================================

def write_png(path, w, h, px):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        raw += px[y * w * 3:(y + 1) * w * 3]
    comp = zlib.compress(bytes(raw), 6)

    def chunk(tag, payload):
        c = struct.pack(">I", len(payload)) + tag + payload
        return c + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
                 + chunk(b"IDAT", comp) + chunk(b"IEND", b""))


def _set_px(px, w, h, x, y, color):
    if 0 <= x < w and 0 <= y < h:
        i = (y * w + x) * 3
        px[i], px[i + 1], px[i + 2] = color


def _draw_col(px, w, h, col, row, color, half=1):
    for dy in range(-half, half + 1):
        _set_px(px, w, h, col, row + dy, color)


def mksample(outdir, case):
    os.makedirs(outdir, exist_ok=True)
    W, H = 640, 480
    box = (60, 40, 600, 420)
    px = bytearray(b"\xff" * (W * H * 3))
    for x in range(box[0], box[2] + 1):  # 坐标框
        _set_px(px, W, H, x, box[1], (0, 0, 0))
        _set_px(px, W, H, x, box[3], (0, 0, 0))
    for y in range(box[1], box[3] + 1):
        _set_px(px, W, H, box[0], y, (0, 0, 0))
        _set_px(px, W, H, box[2], y, (0, 0, 0))
    truth = {"case": case, "line": {}, "bar": {}}
    cal_holder = {}

    def draw_line(fn, color, meta_x, meta_y):
        cal = Calib(box, {"x_axis": meta_x, "y_axis": meta_y})
        cal_holder["cal"] = cal
        pts = []
        for col in range(box[0] + 1, box[2]):
            xv = cal.x_val(col)
            yv = fn(xv)
            row = int(round(cal.y_row(yv)))
            _draw_col(px, W, H, col, row, color)
            pts.append([round(xv, 6), round(yv, 6)])
        return pts

    if case == "linear":
        meta = {"x_axis": {"type": "linear", "min": 0, "max": 10, "name": "time (s)"},
                "y_axis": {"type": "linear", "min": 0, "max": 100, "name": "signal (a.u.)"},
                "series": [{"name": "sample A", "color": "#d62728", "type": "line"},
                           {"name": "sample B", "color": "#1f77b4", "type": "line"}]}
        truth["line"]["sample A"] = draw_line(
            lambda x: 50 + 25 * math.sin(x * 1.2), (214, 39, 40), meta["x_axis"], meta["y_axis"])
        truth["line"]["sample B"] = draw_line(
            lambda x: 12 + 7.5 * x, (31, 119, 180), meta["x_axis"], meta["y_axis"])
    elif case == "log":
        meta = {"x_axis": {"type": "linear", "min": 0, "max": 6, "name": "dose (uM)"},
                "y_axis": {"type": "log", "min": 1, "max": 1000, "name": "response"},
                "series": [{"name": "growth", "color": "#2ca02c", "type": "line"}]}
        truth["line"]["growth"] = draw_line(
            lambda x: 10.0 ** (0.5 + 0.35 * x), (44, 160, 44), meta["x_axis"], meta["y_axis"])
    elif case == "ratio":
        meta = {"x_axis": {"type": "linear", "min": 0, "max": 24, "name": "hour"},
                "y_axis": {"type": "ratio", "min": 0, "max": 1, "name": "fraction of max"},
                "series": [{"name": "decay", "color": "#9467bd", "type": "line"}]}
        truth["line"]["decay"] = draw_line(
            lambda x: math.exp(-x / 8.0), (148, 103, 189), meta["x_axis"], meta["y_axis"])
    elif case == "bar":
        meta = {"x_axis": {"type": "linear", "min": 0, "max": 6, "name": "group"},
                "y_axis": {"type": "linear", "min": 0, "max": 100, "name": "count"},
                "series": [{"name": "batch1", "color": "#ff7f0e", "type": "bar"}]}
        heights = [30, 55, 80, 62, 40]
        cal = Calib(box, {"x_axis": meta["x_axis"], "y_axis": meta["y_axis"]})
        for i, hv in enumerate(heights):
            xv = i + 1.0
            cx = int(round(cal.x_col(xv)))
            top = int(round(cal.y_row(hv)))
            for col in range(cx - 14, cx + 15):
                for row in range(top, box[3]):
                    _set_px(px, W, H, col, row, (255, 127, 14))
            truth["bar"].setdefault("batch1", []).append([round(xv, 6), round(hv, 6)])
    else:
        raise MetaError("META_INVALID", "unknown case %r" % case)
    img_p = os.path.join(outdir, "sample.png")
    meta_p = os.path.join(outdir, "meta.json")
    truth_p = os.path.join(outdir, "ground_truth.json")
    write_png(img_p, W, H, px)
    with open(meta_p, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    with open(truth_p, "w", encoding="utf-8") as fh:
        json.dump(truth, fh, ensure_ascii=False, indent=1)
    return 0, {"ok": True, "case": case, "image": img_p, "meta": meta_p,
               "ground_truth": truth_p}


# ======================================================================
# CLI
# ======================================================================

USAGE = __doc__


def main(argv):
    if len(argv) < 2:
        sys.stderr.write(USAGE)
        return 2
    cmd = argv[1]
    args = argv[2:]
    if cmd not in ("run", "check-meta", "check-csv", "check-svg", "check-fidelity",
                   "audit", "gain", "mksample"):
        # 平台约定：digitize.py <图片> <meta.json> <输出目录>
        if len(argv) == 4:
            cmd, args = "run", argv[1:]
        else:
            sys.stderr.write(USAGE)
            return 2
    try:
        if cmd == "run":
            rc, out = run_pipeline(args[0], args[1], args[2])
        elif cmd == "check-meta":
            rc, out = check_meta_cmd(args[0])
        elif cmd == "check-csv":
            meta = load_meta(args[1])
            out = check_csv(args[0], meta)
            rc = 0 if out["ok"] else 1
        elif cmd == "check-svg":
            meta = load_meta(args[1])
            out = check_svg(args[0], meta)
            rc = 0 if out["ok"] else 1
        elif cmd == "check-fidelity":
            tol = float(args[args.index("--tol") + 1]) if "--tol" in args else 3.0
            pos = [a for a in args[:3]]
            meta = load_meta(pos[1])
            img = load_image(pos[0])
            out = fidelity_check(img, meta, pos[2], tol=tol)
            rc = 0 if out["ok"] else 1
        elif cmd == "audit":
            rc, out = audit(args[0])
        elif cmd == "gain":
            rc, out = gain(args[0], args[1])
        elif cmd == "mksample":
            case = args[args.index("--case") + 1] if "--case" in args else "linear"
            rc, out = mksample(args[0], case)
        else:
            sys.stderr.write(USAGE)
            return 2
    except (ImgError, MetaError) as exc:
        eprint_json({"ok": False, "errors": [{"code": exc.code, "detail": exc.detail}]})
        return 1
    except IndexError:
        sys.stderr.write(USAGE)
        return 2
    eprint_json(out)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
