"""img.py — sci-figure 图像编解码内核（纯 Python 3 标准库）。

统一像素容器 Image（mode 'L'/'RGB'/'RGBA'，data 为 row-major bytearray），
支持 PNG（严格编解码、pHYs dpi、filter 0-4、位深 1/2/4/8/16、调色板）、
基线 JPEG 解码（渐进式显式拒绝）、TIFF（IFD 逐字节解析、
none/packbits/lzw/deflate 解压、none/packbits/deflate 编码、分辨率标签）、
BMP 解码、GIF/BMP/JPEG/TIFF 快速尺寸读取、像素级比对与边缘黑/白边检测。

铁律：
  * 仅使用标准库 struct/zlib/binascii/math/os/base64/io/itertools。
  * 绝不抛裸异常：所有失败路径统一 FigkitError（来自 .envelope），
    损坏文件不得逃逸 struct.error / IndexError / MemoryError。
  * 声明尺寸 > MAX_PIXELS（60_000_000）直接 IMAGE_TOO_LARGE；zlib 限量解压。
  * 所有循环有上界，截断/畸形输入不得挂死。

灰度 PNG 编码无需单独函数：encode_png(..., color_type=0) 即 encode_png_gray。

复用来源（已验证实现，详见各函数注释）：
  * competition-p5/dec-graphics-q3 pnglite.py     —— PNG 严格编解码骨架
  * competition-p5/dec-graphics-q5 svgmini.py     —— 限量解压 + filter 还原
  * competition-p5/dec-graphics-q9 digitize.py    —— 全颜色类型 PNG 与基线 JPEG
  * competition-p5/dec-graphics-q7 make_figure.py —— TIFF LZW/PackBits、pHYs
  * competition-p5/dec-graphics-q10 preflight_tool.py —— TIFF IFD 逐字节解析、边缘检测
"""
import binascii
import math
import os
import struct
import zlib

from .envelope import FigkitError, fail_command

__all__ = [
    "Image", "sniff", "load_any",
    "decode_png", "encode_png", "read_png_info",
    "decode_jpeg_baseline",
    "decode_tiff", "encode_tiff", "read_tiff_tags",
    "decode_bmp", "read_image_dims",
    "compare_pixels", "png_edge_clipping",
    "MAX_PIXELS",
]

MAX_PIXELS = 60_000_000          # 声明像素上限（防解压炸弹/内存撑爆）
MAX_FILE_BYTES = 1 << 30         # 单次读文件上限 1 GiB
MAX_TIFF_PAGES = 4096            # TIFF IFD 链遍历上界
MAX_ZLIB_SLACK = 4096            # 限量解压的额外冗余字节

PNG_SIG = b"\x89PNG\r\n\x1a\n"
_CHANNELS = {"L": 1, "RGB": 3, "RGBA": 4}
_PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
_TIFF_TYPES = {1: ("B", 1), 2: ("c", 1), 3: ("H", 2), 4: ("I", 4),
               5: ("II", 8), 6: ("b", 1), 7: ("B", 1), 8: ("h", 2),
               9: ("i", 4), 10: ("ii", 8), 11: ("f", 4), 12: ("d", 8)}


# ============================================================== 像素容器 ===
class Image:
    """统一像素容器。data: bytearray，长度 w*h*channels，row-major。"""

    __slots__ = ("w", "h", "mode", "data")

    def __init__(self, w, h, mode="RGB", data=None):
        if mode not in _CHANNELS:
            fail_command("IMAGE_FORMAT_UNSUPPORTED",
                         "unknown pixel mode %r (want L/RGB/RGBA)" % (mode,))
        if not isinstance(w, int) or not isinstance(h, int) or w <= 0 or h <= 0:
            fail_command("IMAGE_CORRUPT", "bad image geometry %rx%r" % (w, h))
        if w * h > MAX_PIXELS:
            fail_command("IMAGE_TOO_LARGE",
                         "declared size %dx%d exceeds %d pixels"
                         % (w, h, MAX_PIXELS),
                         {"width": w, "height": h})
        self.w, self.h, self.mode = w, h, mode
        n = w * h * _CHANNELS[mode]
        if data is None:
            self.data = bytearray(n)
        else:
            if len(data) != n:
                fail_command("IMAGE_CORRUPT",
                             "pixel buffer size mismatch: got %d bytes, "
                             "expected %d (%dx%d %s)"
                             % (len(data), n, w, h, mode))
            self.data = data if isinstance(data, bytearray) else bytearray(data)

    def row_bytes(self):
        return self.w * _CHANNELS[self.mode]

    def get_pixel(self, x, y):
        if not (0 <= x < self.w and 0 <= y < self.h):
            fail_command("IMAGE_CORRUPT",
                         "pixel coordinate (%r,%r) out of range %dx%d"
                         % (x, y, self.w, self.h))
        ch = _CHANNELS[self.mode]
        i = (y * self.w + x) * ch
        return tuple(self.data[i:i + ch])

    def copy(self):
        return Image(self.w, self.h, self.mode, bytearray(self.data))


# ============================================================== 通用守卫 ===
def _read_file(path, what="image"):
    try:
        with open(path, "rb") as fh:
            data = fh.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        fail_command("INPUT_NOT_FOUND", "cannot read %s file %s: %s"
                     % (what, path, exc), {"path": path})
    if len(data) > MAX_FILE_BYTES:
        fail_command("IMAGE_TOO_LARGE", "%s file %s exceeds %d bytes"
                     % (what, path, MAX_FILE_BYTES), {"path": path})
    return data


def _crash_guard(exc, path):
    """把任何非 FigkitError 异常收敛成 FigkitError，绝不逃逸裸异常。"""
    if isinstance(exc, FigkitError):
        return exc
    if isinstance(exc, MemoryError):
        return FigkitError("IMAGE_TOO_LARGE",
                           "out of memory while decoding %s" % path,
                           {"path": path})
    return FigkitError("IMAGE_CORRUPT",
                       "decoder internal error on %s: %s: %s"
                       % (path, type(exc).__name__, str(exc)[:300]),
                       {"path": path})


def _check_pixels(w, h, path):
    if w <= 0 or h <= 0:
        fail_command("IMAGE_CORRUPT", "bad geometry %dx%d in %s"
                     % (w, h, path), {"path": path})
    if w * h > MAX_PIXELS:
        fail_command("IMAGE_TOO_LARGE",
                     "declared size %dx%d of %s exceeds %d pixels"
                     % (w, h, path, MAX_PIXELS),
                     {"path": path, "width": w, "height": h})


# ================================================================= sniff ===
def sniff(path):
    """按文件头魔数识别格式，返回
    'png'|'jpeg'|'tiff'|'gif'|'bmp'|'svg'|'pdf'|'eps'|'unknown'。
    任何错误（文件不存在/不可读）都返回 'unknown'，绝不抛异常。"""
    try:
        with open(path, "rb") as fh:
            head = fh.read(1024)
    except Exception:
        return "unknown"
    try:
        if head[:8] == PNG_SIG:
            return "png"
        if head[:2] == b"\xff\xd8":
            return "jpeg"
        if head[:4] in (b"II*\x00", b"MM\x00*"):
            return "tiff"
        if head[:6] in (b"GIF87a", b"GIF89a"):
            return "gif"
        if head[:2] == b"BM":
            return "bmp"
        if head[:5] == b"%PDF-":
            return "pdf"
        if head[:4] == b"%!PS":
            return "eps"
        txt = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
        if txt[:1] == b"<" and b"<svg" in txt[:512]:
            return "svg"
    except Exception:
        return "unknown"
    return "unknown"


# ================================================================== PNG ===
def _png_chunks(data, path):
    """顺序产出 (ctype, body)；截断/越界统一 IMAGE_CORRUPT。循环有界。"""
    if data[:8] != PNG_SIG:
        fail_command("IMAGE_CORRUPT", "%s: bad PNG signature" % path,
                     {"path": path})
    pos = 8
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        ctype = data[pos + 4:pos + 8]
        if length > len(data) or pos + 12 + length > len(data):
            fail_command("IMAGE_CORRUPT", "%s: truncated chunk %r"
                         % (path, ctype), {"path": path})
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        yield ctype, body
        if ctype == b"IEND":
            return


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _png_unfilter(raw, w, h, stride, bpp, path):
    """还原 filter 0-4，返回行列表。源自 pnglite/svgmini/digitize 已验证实现。"""
    expect = (stride + 1) * h
    if len(raw) < expect:
        fail_command("IMAGE_CORRUPT", "%s: PNG image data truncated "
                     "(%d < %d bytes)" % (path, len(raw), expect),
                     {"path": path})
    rows = []
    prev = bytearray(stride)
    off = 0
    for _y in range(h):
        f = raw[off]
        line = bytearray(raw[off + 1:off + 1 + stride])
        off += stride + 1
        if f == 1:      # Sub
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif f == 2:    # Up
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif f == 3:    # Average
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif f == 4:    # Paeth
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(a, prev[i],
                                            prev[i - bpp] if i >= bpp else 0)) & 0xFF
        elif f != 0:
            fail_command("IMAGE_CORRUPT", "%s: unknown PNG filter %d"
                         % (path, f), {"path": path})
        rows.append(line)
        prev = line
    return rows


def _png_to_image(w, h, bd, ct, plte, rows, path):
    """把还原后的扫描行转成 Image。位深 16 取高字节；子字节灰度/调色板展开。"""
    mode = {0: "L", 2: "RGB", 3: "RGB", 4: "RGBA", 6: "RGBA"}[ct]
    outch = _CHANNELS[mode]
    img = Image(w, h, mode)
    out = img.data
    step = _PNG_CHANNELS[ct] * (2 if bd == 16 else 1)
    for y in range(h):
        row = rows[y]
        o = y * w * outch
        if bd < 8:  # 仅 ct 0/3 合法（已在头部校验）
            mask = (1 << bd) - 1
            per = 8 // bd
            idx = 0
            for byte in row:
                for k in range(per):
                    if idx >= w:
                        break
                    v = (byte >> (8 - bd * (k + 1))) & mask
                    if ct == 3:
                        if v * 3 + 2 >= len(plte):
                            fail_command("IMAGE_CORRUPT",
                                         "%s: palette index %d out of range"
                                         % (path, v), {"path": path})
                        out[o:o + 3] = plte[v * 3:v * 3 + 3]
                    else:
                        g = v * 255 // mask
                        out[o] = g
                    o += outch
                    idx += 1
            continue
        if ct == 0:
            if bd == 8:
                out[o:o + w] = row[:w]
            else:  # 16-bit 灰度：取高字节（PNG 大端）
                out[o:o + w] = row[0:2 * w:2]
        elif ct == 2:
            if bd == 8:
                out[o:o + 3 * w] = row[:3 * w]
            else:
                out[o:o + 3 * w] = row[0:6 * w:2]
        elif ct == 3:
            for x in range(w):
                v = row[x]
                if v * 3 + 2 >= len(plte):
                    fail_command("IMAGE_CORRUPT",
                                 "%s: palette index %d out of range"
                                 % (path, v), {"path": path})
                out[o:o + 3] = plte[v * 3:v * 3 + 3]
                o += 3
        elif ct == 4:  # 灰度+alpha -> RGBA（灰度复制到 RGB）
            astep = 2 if bd == 16 else 1
            for x in range(w):
                i = x * step
                g = row[i]
                a = row[i + astep]
                out[o] = out[o + 1] = out[o + 2] = g
                out[o + 3] = a
                o += 4
        else:  # ct == 6
            if bd == 8:
                out[o:o + 4 * w] = row[:4 * w]
            else:
                out[o:o + 4 * w] = row[0:8 * w:2]
    return img


def _decode_png(data, path):
    """源自 digitize.read_png / svgmini.png_decode 的严格解码，保留原生模式。"""
    pos_ihdr = None
    idat = bytearray()
    plte = None
    for ctype, body in _png_chunks(data, path):
        if ctype == b"IHDR":
            pos_ihdr = body
        elif ctype == b"PLTE":
            plte = body
        elif ctype == b"IDAT":
            idat += body
            if len(idat) > MAX_FILE_BYTES:
                fail_command("IMAGE_TOO_LARGE",
                             "%s: IDAT exceeds sanity cap" % path,
                             {"path": path})
    if pos_ihdr is None:
        fail_command("IMAGE_CORRUPT", "%s: missing IHDR" % path, {"path": path})
    if len(pos_ihdr) < 13:
        fail_command("IMAGE_CORRUPT", "%s: short IHDR" % path, {"path": path})
    if not idat:
        fail_command("IMAGE_CORRUPT", "%s: missing IDAT" % path, {"path": path})
    w, h, bd, ct, comp, filt, inter = struct.unpack(">IIBBBBB", pos_ihdr[:13])
    _check_pixels(w, h, path)
    if comp != 0 or filt != 0:
        fail_command("IMAGE_CORRUPT", "%s: bad PNG compression/filter method"
                     % path, {"path": path})
    if inter != 0:
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: interlaced PNG not supported" % path, {"path": path})
    if ct not in _PNG_CHANNELS:
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: PNG color type %d not supported" % (path, ct),
                     {"path": path})
    if bd not in (1, 2, 4, 8, 16):
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: PNG bit depth %d not supported" % (path, bd),
                     {"path": path})
    if bd < 8 and ct not in (0, 3):
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: bit depth %d with color type %d"
                     % (path, bd, ct), {"path": path})
    if ct == 3:
        if plte is None or len(plte) < 3 or len(plte) % 3:
            fail_command("IMAGE_CORRUPT", "%s: missing/bad PLTE" % path,
                         {"path": path})
        if bd == 16:
            fail_command("IMAGE_FORMAT_UNSUPPORTED",
                         "%s: 16-bit palette PNG" % path, {"path": path})
    ch = _PNG_CHANNELS[ct]
    stride = (w * ch * bd + 7) // 8
    bpp = max(1, (ch * bd + 7) // 8)
    expect = (stride + 1) * h
    try:
        # 限量解压防 zlib 炸弹：只取声明尺寸所需字节数 + 少量冗余
        dobj = zlib.decompressobj()
        raw = dobj.decompress(bytes(idat), expect + MAX_ZLIB_SLACK)
    except zlib.error as exc:
        fail_command("IMAGE_CORRUPT", "%s: corrupt IDAT: %s" % (path, exc),
                     {"path": path})
    rows = _png_unfilter(raw, w, h, stride, bpp, path)
    return _png_to_image(w, h, bd, ct, plte, rows, path)


def decode_png(path):
    """解码 PNG -> Image（模式 L/RGB/RGBA 依颜色类型而定）。"""
    try:
        return _decode_png(_read_file(path), path)
    except FigkitError:
        raise
    except Exception as exc:
        raise _crash_guard(exc, path)


def read_png_info(path):
    """{width,height,bit_depth,color_type,interlace,dpi_x,dpi_y,
    physical_size_mm}；dpi 来自 pHYs（unit=1 米），缺失为 None。"""
    try:
        data = _read_file(path)
        ihdr = None
        phys = None
        for ctype, body in _png_chunks(data, path):
            if ctype == b"IHDR":
                ihdr = body
            elif ctype == b"pHYs":
                if len(body) >= 9:
                    phys = struct.unpack(">IIB", body[:9])
            if ihdr is not None and phys is not None:
                break
        if ihdr is None or len(ihdr) < 13:
            fail_command("IMAGE_CORRUPT", "%s: missing/short IHDR" % path,
                         {"path": path})
        w, h, bd, ct, _comp, _filt, inter = struct.unpack(">IIBBBBB", ihdr[:13])
        dpi_x = dpi_y = None
        size_mm = None
        if phys is not None and phys[2] == 1 and phys[0] > 0 and phys[1] > 0:
            dpi_x = phys[0] * 0.0254
            dpi_y = phys[1] * 0.0254
            size_mm = (w * 1000.0 / phys[0], h * 1000.0 / phys[1])
        return {"width": w, "height": h, "bit_depth": bd, "color_type": ct,
                "interlace": inter, "dpi_x": dpi_x, "dpi_y": dpi_y,
                "physical_size_mm": size_mm}
    except FigkitError:
        raise
    except Exception as exc:
        raise _crash_guard(exc, path)


def _png_chunk(tag, payload):
    return (struct.pack(">I", len(payload)) + tag + payload
            + struct.pack(">I", binascii.crc32(tag + payload) & 0xFFFFFFFF))


def encode_png(img_or_rgba_rows, w=None, h=None, path=None, dpi=None,
               bit_depth=8, color_type=None):
    """编码 PNG（filter 0 逐行，zlib-6）。

    img_or_rgba_rows: Image，或 bytes/bytearray，或逐行 bytes 列表。
    color_type: 0=灰度 / 2=RGB / 6=RGBA；None 时按 Image.mode 或缓冲长度推断。
    dpi: 标量或 (dx,dy)，写入 pHYs（unit=米）。
    灰度图即 encode_png(img, w, h, path, color_type=0)。
    """
    try:
        _encode_png(img_or_rgba_rows, w, h, path, dpi, bit_depth, color_type)
    except FigkitError:
        raise
    except Exception as exc:
        raise _crash_guard(exc, path)


def _encode_png(src, w, h, path, dpi, bit_depth, color_type):
    if bit_depth != 8:
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "PNG encoder supports 8-bit only, got %d" % bit_depth)
    if isinstance(src, Image):
        if w is None:
            w = src.w
        if h is None:
            h = src.h
        if w != src.w or h != src.h:
            fail_command("IMAGE_CORRUPT",
                         "w/h (%sx%s) disagree with Image (%dx%d)"
                         % (w, h, src.w, src.h))
        ct_from_mode = {"L": 0, "RGB": 2, "RGBA": 6}[src.mode]
        if color_type is None:
            color_type = ct_from_mode
        elif color_type != ct_from_mode:
            fail_command("IMAGE_FORMAT_UNSUPPORTED",
                         "color_type=%d mismatches Image mode %s"
                         % (color_type, src.mode))
        raw = bytes(src.data)
    else:
        if isinstance(src, (list, tuple)):
            raw = b"".join(bytes(r) for r in src)
        elif isinstance(src, (bytes, bytearray, memoryview)):
            raw = bytes(src)
        else:
            fail_command("IMAGE_FORMAT_UNSUPPORTED",
                         "unsupported pixel source type %s" % type(src).__name__)
        if w is None or h is None:
            fail_command("IMAGE_CORRUPT",
                         "w and h are required for raw pixel input")
        if color_type is None:
            n = len(raw)
            if n == w * h:
                color_type = 0
            elif n == w * h * 3:
                color_type = 2
            elif n == w * h * 4:
                color_type = 6
            else:
                fail_command("IMAGE_CORRUPT",
                             "cannot infer color_type from %d bytes for %dx%d"
                             % (n, w, h))
    if color_type not in (0, 2, 6):
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "color_type must be 0/2/6, got %r" % (color_type,))
    if not isinstance(w, int) or not isinstance(h, int) or w <= 0 or h <= 0:
        fail_command("IMAGE_CORRUPT", "bad geometry %rx%r" % (w, h))
    if w * h > MAX_PIXELS:
        fail_command("IMAGE_TOO_LARGE",
                     "refuse to encode %dx%d (> %d pixels)"
                     % (w, h, MAX_PIXELS))
    ch = {0: 1, 2: 3, 6: 4}[color_type]
    stride = w * ch
    if len(raw) != stride * h:
        fail_command("IMAGE_CORRUPT",
                     "pixel buffer %d bytes != %d expected (%dx%d ct=%d)"
                     % (len(raw), stride * h, w, h, color_type))
    if path is None:
        fail_command("IMAGE_CORRUPT", "output path is required")
    scan = bytearray((stride + 1) * h)
    for y in range(h):
        base = y * (stride + 1)
        scan[base] = 0
        scan[base + 1:base + 1 + stride] = raw[y * stride:(y + 1) * stride]
    parts = [PNG_SIG,
             _png_chunk(b"IHDR", struct.pack(">IIBBBBB",
                                             w, h, 8, color_type, 0, 0, 0))]
    if dpi is not None:
        if isinstance(dpi, (tuple, list)):
            dx, dy = float(dpi[0]), float(dpi[1])
        else:
            dx = dy = float(dpi)
        if not (math.isfinite(dx) and math.isfinite(dy)) or dx <= 0 or dy <= 0:
            fail_command("IMAGE_CORRUPT", "bad dpi %r" % (dpi,))
        ppm_x = max(1, int(round(dx / 0.0254)))
        ppm_y = max(1, int(round(dy / 0.0254)))
        parts.append(_png_chunk(b"pHYs", struct.pack(">IIB", ppm_x, ppm_y, 1)))
    parts.append(_png_chunk(b"IDAT", zlib.compress(bytes(scan), 6)))
    parts.append(_png_chunk(b"IEND", b""))
    try:
        with open(path, "wb") as fh:
            fh.write(b"".join(parts))
    except OSError as exc:
        fail_command("IMAGE_WRITE_FAILED", "cannot write %s: %s" % (path, exc),
                     {"path": path})


# ============================================================ JPEG 基线 ===
# 以下整段移植自 digitize.py（dec-graphics-q9）已验证基线 JPEG 解码器，
# ImgError 统一改为 fail_command；渐进式（SOF2 等）抛 JPEG_UNSUPPORTED。
ZIGZAG = (
    0, 1, 8, 16, 9, 2, 3, 10,
    17, 24, 32, 25, 18, 11, 4, 5,
    12, 19, 26, 33, 40, 48, 41, 34,
    27, 20, 13, 6, 7, 14, 21, 28,
    35, 42, 49, 56, 57, 50, 43, 36,
    29, 22, 15, 23, 30, 37, 44, 51,
    58, 59, 52, 45, 38, 31, 39, 46,
    53, 60, 61, 54, 47, 55, 62, 63)

_COS = [[math.cos((2 * x + 1) * u * math.pi / 16.0) for x in range(8)]
        for u in range(8)]
_CF = [1.0 / math.sqrt(2.0)] + [1.0] * 7


def _idct8x8(F):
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
        for x in range(8):
            s = 0.0
            for v in range(8):
                t = tmp[v][x]
                if t:
                    s += _CF[v] * t * _COS[v][y]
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
                    fail_command("IMAGE_CORRUPT", "restart marker mid-byte")
                self.p += 2
                return self._byte()
            self.end = True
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
    for length in range(1, 17):  # Huffman 码长硬上界 16，不会挂死
        code = (code << 1) | br.bits(1)
        sym = lut.get((length, code))
        if sym is not None:
            return sym
    fail_command("IMAGE_CORRUPT", "bad huffman code")


def _extend(v, s):
    if s == 0:
        return 0
    return v - (1 << s) + 1 if v < (1 << (s - 1)) else v


def _jpeg_scan_markers(data, path):
    """共享的 marker 扫描：返回 (qt, huff, comps, w, h, restart, scan, pos)。"""
    if data[:2] != b"\xff\xd8":
        fail_command("IMAGE_CORRUPT", "%s: bad JPEG SOI" % path, {"path": path})
    pos, qt, huff, comps = 2, {}, {}, []
    w = h = 0
    restart_interval = 0
    scan = None
    steps = 0
    while pos + 4 <= len(data):
        steps += 1
        if steps > len(data):  # 每步至少前进 2 字节，此界仅作双保险
            break
        if data[pos] != 0xFF:
            pos += 1
            continue
        mk = data[pos + 1]
        if mk in (0x00, 0x01) or 0xD0 <= mk <= 0xD9:
            pos += 2
            continue
        (seglen,) = struct.unpack(">H", data[pos + 2:pos + 4])
        if seglen < 2 or pos + 2 + seglen > len(data):
            fail_command("IMAGE_CORRUPT", "%s: truncated JPEG segment"
                         % path, {"path": path})
        seg = data[pos + 4:pos + 2 + seglen]
        if mk == 0xDB:  # DQT
            q = 0
            while q + 65 <= len(seg):
                pq, tq = seg[q] >> 4, seg[q] & 15
                if pq != 0:
                    fail_command("JPEG_UNSUPPORTED",
                                 "%s: 16-bit quant tables" % path,
                                 {"path": path})
                tab = [0] * 64
                for i in range(64):
                    tab[ZIGZAG[i]] = seg[q + 1 + i]
                qt[tq] = tab
                q += 65
        elif mk == 0xC4:  # DHT
            q = 0
            while q + 17 <= len(seg):
                tc_th = seg[q]
                counts = list(seg[q + 1:q + 17])
                n = sum(counts)
                if q + 17 + n > len(seg):
                    fail_command("IMAGE_CORRUPT",
                                 "%s: truncated DHT" % path, {"path": path})
                symbols = list(seg[q + 17:q + 17 + n])
                huff[tc_th] = _huff_lut(counts, symbols)
                q += 17 + n
        elif mk in (0xC0, 0xC1):  # SOF0/1 基线/扩展顺序
            if len(seg) < 6:
                fail_command("IMAGE_CORRUPT", "%s: short SOF" % path,
                             {"path": path})
            if seg[0] != 8:
                fail_command("JPEG_UNSUPPORTED",
                             "%s: sample precision %d" % (path, seg[0]),
                             {"path": path})
            h, w = struct.unpack(">HH", seg[1:5])
            nc = seg[5]
            if len(seg) < 6 + 3 * nc:
                fail_command("IMAGE_CORRUPT", "%s: short SOF comps" % path,
                             {"path": path})
            comps = []
            for i in range(nc):
                cid, hv, tq = seg[6 + 3 * i:9 + 3 * i]
                comps.append({"id": cid, "h": hv >> 4, "v": hv & 15, "tq": tq})
            if nc not in (1, 3):
                fail_command("JPEG_UNSUPPORTED",
                             "%s: %d components" % (path, nc), {"path": path})
        elif mk in (0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB,
                    0xCD, 0xCE, 0xCF):
            fail_command("JPEG_UNSUPPORTED",
                         "%s: progressive/arithmetic JPEG (marker FF%02X) "
                         "not supported, baseline only" % (path, mk),
                         {"path": path})
        elif mk == 0xDD:  # DRI
            if len(seg) >= 2:
                (restart_interval,) = struct.unpack(">H", seg[:2])
        elif mk == 0xDA:  # SOS
            if not seg:
                fail_command("IMAGE_CORRUPT", "%s: empty SOS" % path,
                             {"path": path})
            ns = seg[0]
            if len(seg) < 1 + 2 * ns:
                fail_command("IMAGE_CORRUPT", "%s: short SOS" % path,
                             {"path": path})
            scan = []
            for i in range(ns):
                cid, td_ta = seg[1 + 2 * i:3 + 2 * i]
                scan.append({"id": cid, "td": td_ta >> 4, "ta": td_ta & 15})
            pos += 2 + seglen
            break
        pos += 2 + seglen
    return qt, huff, comps, w, h, restart_interval, scan, pos


def _decode_jpeg(data, path):
    qt, huff, comps, w, h, restart_interval, scan, pos = \
        _jpeg_scan_markers(data, path)
    if scan is None or not comps:
        fail_command("IMAGE_CORRUPT", "%s: no scan found" % path,
                     {"path": path})
    _check_pixels(w, h, path)
    hmax = max(c["h"] for c in comps)
    vmax = max(c["v"] for c in comps)
    if hmax < 1 or vmax < 1 or hmax > 4 or vmax > 4:
        fail_command("JPEG_UNSUPPORTED", "%s: bad sampling factors" % path,
                     {"path": path})
    for c in comps:
        if c["h"] not in (1, 2, 4) or c["v"] not in (1, 2, 4):
            fail_command("JPEG_UNSUPPORTED", "%s: sampling %dx%d"
                         % (path, c["h"], c["v"]), {"path": path})
        if c["tq"] not in qt:
            fail_command("IMAGE_CORRUPT", "%s: missing quant table" % path,
                         {"path": path})
    mcux = (w + 8 * hmax - 1) // (8 * hmax)
    mcuy = (h + 8 * vmax - 1) // (8 * vmax)
    for c in comps:
        c["pw"] = mcux * 8 * c["h"]
        c["ph"] = mcuy * 8 * c["v"]
        c["plane"] = [[0] * c["pw"] for _ in range(c["ph"])]
        c["dc"] = 0
    cmap = {c["id"]: c for c in comps}
    for sc in scan:
        if sc["id"] not in cmap:
            fail_command("IMAGE_CORRUPT", "%s: scan references unknown "
                         "component" % path, {"path": path})
    br = _JBits(data, pos)
    mcu = 0
    for my in range(mcuy):          # 循环上界 = MCU 数，由尺寸决定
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
                    fail_command("IMAGE_CORRUPT",
                                 "%s: missing huffman table" % path,
                                 {"path": path})
                qtab = qt[c["tq"]]
                for vv in range(c["v"]):
                    for hh in range(c["h"]):
                        s = _huffdec(dclut, br)
                        c["dc"] += _extend(br.bits(s), s)
                        coef = [0] * 64
                        coef[0] = c["dc"] * qtab[0]
                        k = 1
                        while k < 64:  # 每块 AC 系数硬上界 63
                            rs = _huffdec(aclut, br)
                            r, s = rs >> 4, rs & 15
                            if s == 0:
                                if r == 15:
                                    k += 16
                                    continue
                                break
                            k += r
                            if k > 63:
                                fail_command("IMAGE_CORRUPT",
                                             "%s: AC index overflow" % path,
                                             {"path": path})
                            z = ZIGZAG[k]
                            coef[z] = _extend(br.bits(s), s) * qtab[z]
                            k += 1
                        block = _idct8x8(coef)
                        x0 = (mx * c["h"] + hh) * 8
                        y0 = (my * c["v"] + vv) * 8
                        plane = c["plane"]
                        for by in range(8):
                            rowp = plane[y0 + by]
                            base = by * 8
                            for bx in range(8):
                                rowp[x0 + bx] = block[base + bx]
            mcu += 1
    if len(comps) == 1:
        c = comps[0]
        img = Image(w, h, "L")
        px = img.data
        for y in range(h):
            sy = y * c["v"] // vmax
            rowp = c["plane"][sy]
            o = y * w
            hh = c["h"]
            for x in range(w):
                px[o] = rowp[x * hh // hmax]
                o += 1
        return img
    yc, cb, cr = comps[0], comps[1], comps[2]
    img = Image(w, h, "RGB")
    px = img.data
    for y in range(h):
        o = y * w * 3
        yrow = yc["plane"][y * yc["v"] // vmax]
        brow = cb["plane"][y * cb["v"] // vmax]
        rrow = cr["plane"][y * cr["v"] // vmax]
        yh, bh, rh = yc["h"], cb["h"], cr["h"]
        for x in range(w):
            Y = yrow[x * yh // hmax]
            cbv = brow[x * bh // hmax] - 128
            crv = rrow[x * rh // hmax] - 128
            r = Y + 1.402 * crv
            g = Y - 0.344136 * cbv - 0.714136 * crv
            b = Y + 1.772 * cbv
            px[o] = 0 if r < 0 else (255 if r > 255 else int(r + 0.5))
            px[o + 1] = 0 if g < 0 else (255 if g > 255 else int(g + 0.5))
            px[o + 2] = 0 if b < 0 else (255 if b > 255 else int(b + 0.5))
            o += 3
    return img


def decode_jpeg_baseline(path):
    """基线 JPEG -> Image（L 或 RGB）；渐进式/算术编码 raise
    FigkitError('JPEG_UNSUPPORTED', ...)。"""
    try:
        return _decode_jpeg(_read_file(path), path)
    except FigkitError:
        raise
    except Exception as exc:
        raise _crash_guard(exc, path)


# ================================================================= BMP ====
def _decode_bmp(data, path):
    """未压缩（BI_RGB）8/24/32-bit BMP -> Image。自写，边界全检查。"""
    if len(data) < 54 or data[:2] != b"BM":
        fail_command("IMAGE_CORRUPT", "%s: bad BMP header" % path,
                     {"path": path})
    off, dib = struct.unpack("<II", data[10:18])
    if dib < 40 or len(data) < 14 + dib:
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: unsupported DIB header size %d" % (path, dib),
                     {"path": path})
    w, h_signed = struct.unpack("<ii", data[18:26])
    bpp, comp = struct.unpack("<HI", data[28:34])
    if comp != 0:
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: BMP compression %d not supported" % (path, comp),
                     {"path": path})
    if bpp not in (8, 24, 32):
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: BMP bpp %d not supported" % (path, bpp),
                     {"path": path})
    top_down = h_signed < 0
    h = abs(h_signed)
    _check_pixels(w, h, path)
    palette = None
    if bpp == 8:
        pstart = 14 + dib
        if pstart + 256 * 4 > len(data):
            fail_command("IMAGE_CORRUPT", "%s: truncated BMP palette" % path,
                         {"path": path})
        palette = data[pstart:pstart + 256 * 4]
    rowsize = {8: (w + 3) // 4 * 4, 24: (w * 3 + 3) // 4 * 4, 32: w * 4}[bpp]
    if off + rowsize * h > len(data):
        fail_command("IMAGE_CORRUPT", "%s: truncated BMP pixel data" % path,
                     {"path": path})
    img = Image(w, h, "RGB")
    px = img.data
    for y in range(h):
        src_y = y if top_down else h - 1 - y
        base = off + src_y * rowsize
        row = data[base:base + rowsize]
        o = y * w * 3
        if bpp == 24:
            for x in range(w):
                px[o] = row[x * 3 + 2]
                px[o + 1] = row[x * 3 + 1]
                px[o + 2] = row[x * 3]
                o += 3
        elif bpp == 32:
            for x in range(w):
                px[o] = row[x * 4 + 2]
                px[o + 1] = row[x * 4 + 1]
                px[o + 2] = row[x * 4]
                o += 3
        else:
            for x in range(w):
                p4 = row[x] * 4
                px[o] = palette[p4 + 2]
                px[o + 1] = palette[p4 + 1]
                px[o + 2] = palette[p4]
                o += 3
    return img


def decode_bmp(path):
    try:
        return _decode_bmp(_read_file(path), path)
    except FigkitError:
        raise
    except Exception as exc:
        raise _crash_guard(exc, path)


# ================================================================= TIFF ===
def _lzw_decode(data, path):
    """TIFF LZW: MSB-first codes, Clear=256, EOI=257, 9..12 bits。
    移植自 make_figure.py（dec-graphics-q7）。"""
    bitpos = 0
    nbits_total = len(data) * 8
    table = None
    bits = 9
    next_code = 258
    prev = None
    out = bytearray()

    def reset():
        nonlocal table, bits, next_code, prev
        table = {i: bytes([i]) for i in range(256)}
        bits = 9
        next_code = 258
        prev = None

    reset()
    while bitpos + bits <= nbits_total and len(out) <= MAX_PIXELS * 4 + 4096:
        val = 0
        for _ in range(bits):
            byte = data[bitpos >> 3]
            val = (val << 1) | ((byte >> (7 - (bitpos & 7))) & 1)
            bitpos += 1
        code = val
        if code == 257:
            break
        if code == 256:
            reset()
            continue
        if code in table:
            entry = table[code]
        elif code == next_code and prev is not None:
            entry = prev + prev[:1]
        else:
            fail_command("IMAGE_CORRUPT", "%s: corrupt LZW stream" % path,
                         {"path": path})
        out += entry
        if prev is not None and next_code < 4096:
            table[next_code] = prev + entry[:1]
            next_code += 1
            if next_code == (1 << bits) - 1 and bits < 12:
                bits += 1
        prev = entry
    return bytes(out)


def _packbits_decode(data):
    """移植自 make_figure.py；data[i:i+n] 切片越界安全。"""
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        b = data[i]
        i += 1
        if b < 128:
            out += data[i:i + b + 1]
            i += b + 1
        elif b > 128:
            if i > n:
                break
            out += data[i:i + 1] * (257 - b)
            i += 1
    return bytes(out)


def _packbits_encode(data):
    """标准 PackBits 编码（literal<=128 / run>=3）。"""
    out = bytearray()
    n = len(data)
    i = 0
    while i < n:
        run = 1
        while i + run < n and data[i + run] == data[i] and run < 128:
            run += 1
        if run >= 3:
            out.append(257 - run)
            out.append(data[i])
            i += run
        else:
            start = i
            i += run
            while i < n and i - start < 128:
                run = 1
                while i + run < n and data[i + run] == data[i] and run < 128:
                    run += 1
                if run >= 3:
                    break
                i += run
            lit = data[start:i]
            out.append(len(lit) - 1)
            out += lit
    return bytes(out)


def _tiff_read_ifds(data, path):
    """逐字节解析 IFD 链（源自 preflight_tool.parse_tiff 与
    make_figure.read_tiff），返回 (endian, [tags,...])。所有越界 -> CORRUPT。"""
    if len(data) < 8 or data[:2] not in (b"II", b"MM"):
        fail_command("IMAGE_CORRUPT", "%s: not a TIFF byte-order header"
                     % path, {"path": path})
    en = "<" if data[:2] == b"II" else ">"
    magic, ifd_off = struct.unpack(en + "HI", data[2:8])
    if magic != 42:
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: TIFF magic %d (BigTIFF not supported)"
                     % (path, magic), {"path": path})
    pages = []
    while ifd_off:
        if len(pages) >= MAX_TIFF_PAGES:
            fail_command("IMAGE_CORRUPT", "%s: TIFF page chain too long "
                         "(> %d)" % (path, MAX_TIFF_PAGES), {"path": path})
        if ifd_off + 2 > len(data):
            fail_command("IMAGE_CORRUPT", "%s: IFD offset out of range"
                         % path, {"path": path})
        (nent,) = struct.unpack(en + "H", data[ifd_off:ifd_off + 2])
        if ifd_off + 2 + 12 * nent + 4 > len(data):
            fail_command("IMAGE_CORRUPT", "%s: IFD entries out of range"
                         % path, {"path": path})
        tags = {}
        for k in range(nent):
            e = data[ifd_off + 2 + 12 * k: ifd_off + 14 + 12 * k]
            tag, typ, cnt = struct.unpack(en + "HHI", e[:8])
            if typ not in _TIFF_TYPES:
                continue  # 未识别字段类型：跳过而非崩溃（畸形 TIFF 防御）
            fmt, size = _TIFF_TYPES[typ]
            total = size * cnt
            if total > len(data):
                fail_command("IMAGE_CORRUPT",
                             "%s: TIFF tag %d count insane" % (path, tag),
                             {"path": path})
            if total <= 4:
                raw = e[8:8 + 4][:total]
            else:
                (voff,) = struct.unpack(en + "I", e[8:12])
                if voff + total > len(data):
                    fail_command("IMAGE_CORRUPT",
                                 "%s: TIFF tag %d data out of range"
                                 % (path, tag), {"path": path})
                raw = data[voff:voff + total]
            if typ == 2:
                tags[tag] = raw.rstrip(b"\x00").decode("utf-8", "replace")
            elif typ in (5, 10):
                vals = [struct.unpack(en + fmt, raw[i * 8:(i + 1) * 8])
                        for i in range(cnt)]
                tags[tag] = vals if cnt > 1 else vals[0]
            else:
                vals = list(struct.unpack(en + fmt * cnt, raw[:total]))
                tags[tag] = vals if cnt > 1 else vals[0]
        (ifd_off,) = struct.unpack(
            en + "I", data[ifd_off + 2 + 12 * nent: ifd_off + 6 + 12 * nent])
        pages.append(tags)
    if not pages:
        fail_command("IMAGE_CORRUPT", "%s: no IFD in TIFF" % path,
                     {"path": path})
    return en, pages


def _tiff_scalar(tags, tag, default=None):
    v = tags.get(tag, default)
    if isinstance(v, list):
        return v[0] if v else default
    return v


def _decode_tiff_page(data, en, tags, path):
    w = int(_tiff_scalar(tags, 256, 0) or 0)
    h = int(_tiff_scalar(tags, 257, 0) or 0)
    _check_pixels(w, h, path)
    bits = _tiff_scalar(tags, 258, 8)
    spp = int(_tiff_scalar(tags, 277, 1) or 1)
    photo = _tiff_scalar(tags, 262, 1)
    comp = _tiff_scalar(tags, 259, 1)
    if _tiff_scalar(tags, 284, 1) == 2:
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: planar-config TIFF not supported" % path,
                     {"path": path})
    if _tiff_scalar(tags, 317, 1) not in (1, None):
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: TIFF Predictor=%s not supported"
                     % (path, tags.get(317)), {"path": path})
    if tags.get(324) is not None or tags.get(322) is not None:
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: tiled TIFF not supported" % path, {"path": path})
    if bits not in (8, 16):
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: TIFF bit depth %s not supported" % (path, bits),
                     {"path": path})
    if spp not in (1, 2, 3, 4):
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: TIFF SamplesPerPixel=%d not supported"
                     % (path, spp), {"path": path})
    if photo in (0, 1):
        if spp not in (1, 2):
            fail_command("IMAGE_FORMAT_UNSUPPORTED",
                         "%s: grayscale photometric with spp=%d"
                         % (path, spp), {"path": path})
    elif photo == 2:
        if spp not in (3, 4):
            fail_command("IMAGE_FORMAT_UNSUPPORTED",
                         "%s: RGB photometric with spp=%d" % (path, spp),
                         {"path": path})
    else:
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: TIFF photometric %s not supported" % (path, photo),
                     {"path": path})
    offs = tags.get(273)
    cnts = tags.get(279)
    if offs is None or cnts is None:
        fail_command("IMAGE_CORRUPT", "%s: TIFF missing strip offsets"
                     % path, {"path": path})
    if not isinstance(offs, list):
        offs, cnts = [offs], [cnts]
    if len(offs) != len(cnts) or len(offs) > MAX_TIFF_PAGES * 64:
        fail_command("IMAGE_CORRUPT", "%s: TIFF strip table broken" % path,
                     {"path": path})
    for o, c in zip(offs, cnts):
        if o < 0 or c < 0 or o + c > len(data):
            fail_command("IMAGE_CORRUPT",
                         "%s: TIFF strip (offset=%d count=%d) out of range"
                         % (path, o, c), {"path": path})
    payload = b"".join(data[o:o + c] for o, c in zip(offs, cnts))
    if comp == 1:
        raw = payload
    elif comp in (8, 32946):
        expect = w * h * spp * (bits // 8)
        try:
            dobj = zlib.decompressobj()
            raw = dobj.decompress(payload, expect + MAX_ZLIB_SLACK)
        except zlib.error:
            try:  # 部分文件写裸 deflate 流（无 zlib 头），限量重试
                dobj = zlib.decompressobj(-15)
                raw = dobj.decompress(payload, expect + MAX_ZLIB_SLACK)
            except zlib.error as exc:
                fail_command("IMAGE_CORRUPT",
                             "%s: TIFF deflate failed: %s" % (path, exc),
                             {"path": path})
    elif comp == 32773:
        raw = _packbits_decode(payload)
    elif comp == 5:
        raw = _lzw_decode(payload, path)
    else:
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: TIFF compression %s not supported" % (path, comp),
                     {"path": path})
    bytes_per = bits // 8
    npix = w * h
    need = npix * spp * bytes_per
    if len(raw) < need:
        fail_command("IMAGE_CORRUPT",
                     "%s: truncated TIFF pixel data (%d < %d)"
                     % (path, len(raw), need), {"path": path})
    raw = raw[:need]
    if bits == 16:  # 取高字节降 8 位；大端在前 / 小端在后
        raw8 = raw[0::2] if en == ">" else raw[1::2]
    else:
        raw8 = raw
    if spp == 1:
        img = Image(w, h, "L", bytearray(raw8))
        if photo == 0:  # WhiteIsZero -> 反转为黑底零
            img.data = bytearray(255 - v for v in img.data)
        return img
    if spp == 2:  # 灰度 + alpha -> RGBA
        out = bytearray(npix * 4)
        for i in range(npix):
            g = raw8[2 * i]
            out[4 * i] = out[4 * i + 1] = out[4 * i + 2] = g
            out[4 * i + 3] = raw8[2 * i + 1]
        return Image(w, h, "RGBA", out)
    if spp == 3:
        return Image(w, h, "RGB", bytearray(raw8))
    return Image(w, h, "RGBA", bytearray(raw8))


def decode_tiff(path, page=0):
    """解码 TIFF 指定页（默认第 0 页）-> Image（L/RGB/RGBA）。
    支持压缩 none/packbits/lzw/deflate，位深 8（16 取高字节）。"""
    try:
        data = _read_file(path)
        en, pages = _tiff_read_ifds(data, path)
        if not (0 <= page < len(pages)):
            fail_command("IMAGE_CORRUPT",
                         "%s: TIFF page %d out of range (%d pages)"
                         % (path, page, len(pages)), {"path": path})
        return _decode_tiff_page(data, en, pages[page], path)
    except FigkitError:
        raise
    except Exception as exc:
        raise _crash_guard(exc, path)


def read_tiff_tags(path):
    """IFD 逐字节解析 -> {width,height,bitspersample,compression,photometric,
    resolution_unit,xres,yres,n_pages,extra_samples}。
    xres/yres 为文件原单位下的浮点分辨率（inch 或 cm，见 resolution_unit）。"""
    try:
        data = _read_file(path)
        _en, pages = _tiff_read_ifds(data, path)
        tags = pages[0]
        w = int(_tiff_scalar(tags, 256, 0) or 0)
        h = int(_tiff_scalar(tags, 257, 0) or 0)
        if w <= 0 or h <= 0:
            fail_command("IMAGE_CORRUPT",
                         "%s: TIFF missing ImageWidth/ImageLength" % path,
                         {"path": path})
        bits = tags.get(258, 1)
        xres = _tiff_scalar(tags, 282, None)
        yres = _tiff_scalar(tags, 283, None)

        def rat(v):
            if isinstance(v, tuple) and len(v) == 2 and v[1]:
                return v[0] / v[1]
            return None
        return {
            "width": w,
            "height": h,
            "bitspersample": bits,
            "compression": _tiff_scalar(tags, 259, 1),
            "photometric": _tiff_scalar(tags, 262, 2),
            "resolution_unit": _tiff_scalar(tags, 296, 2),
            "xres": rat(xres),
            "yres": rat(yres),
            "n_pages": len(pages),
            "extra_samples": tags.get(338),
            "samples_per_pixel": _tiff_scalar(tags, 277, 1),
        }
    except FigkitError:
        raise
    except Exception as exc:
        raise _crash_guard(exc, path)


def encode_tiff(img, path, dpi=(600, 600), compression=None,
                photometric=None):
    """写单页 little-endian TIFF（单 strip）。

    img: Image（L -> spp=1；RGB -> spp=3；RGBA -> spp=4 + ExtraSamples）。
    dpi: (dx,dy) 写入 XResolution/YResolution（ResolutionUnit=inch）。
    compression: None/'none' -> 1；'packbits' -> 32773；'deflate'/'zip' -> 8。
    photometric: L 默认 1（BlackIsZero，可传 0）；RGB(A) 固定 2。
    """
    try:
        _encode_tiff(img, path, dpi, compression, photometric)
    except FigkitError:
        raise
    except Exception as exc:
        raise _crash_guard(exc, path)


def _encode_tiff(img, path, dpi, compression, photometric):
    if not isinstance(img, Image):
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "encode_tiff needs an Image, got %s"
                     % type(img).__name__)
    ch = _CHANNELS[img.mode]
    w, h = img.w, img.h
    comp_name = (compression or "none").lower()
    comp_map = {"none": 1, "packbits": 32773, "deflate": 8, "zip": 8}
    if comp_name not in comp_map:
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "unknown TIFF compression %r (none/packbits/deflate)"
                     % (compression,))
    comp = comp_map[comp_name]
    if img.mode == "L":
        photo = 1 if photometric is None else int(photometric)
        if photo not in (0, 1):
            fail_command("IMAGE_FORMAT_UNSUPPORTED",
                         "grayscale photometric must be 0/1, got %r"
                         % (photometric,))
    else:
        photo = 2 if photometric is None else int(photometric)
        if photo != 2:
            fail_command("IMAGE_FORMAT_UNSUPPORTED",
                         "RGB photometric must be 2, got %r" % (photometric,))
    try:
        dx, dy = float(dpi[0]), float(dpi[1])
    except (TypeError, ValueError, IndexError):
        fail_command("IMAGE_CORRUPT", "bad dpi %r (want (dx,dy))" % (dpi,))
    if not (math.isfinite(dx) and math.isfinite(dy)) or dx <= 0 or dy <= 0:
        fail_command("IMAGE_CORRUPT", "bad dpi %r" % (dpi,))
    strip = bytes(img.data)
    if comp == 32773:
        strip = _packbits_encode(strip)
    elif comp == 8:
        strip = zlib.compress(strip, 6)

    def p_short(vals):
        return struct.pack("<%dH" % len(vals), *vals)

    def p_long(v):
        return struct.pack("<I", v)

    def p_rat(v):
        num = int(round(v * 10000))
        num = min(max(num, 1), 0xFFFFFFFF)
        return struct.pack("<II", num, 10000)

    fields = [
        [256, 4, p_long(w)],                    # ImageWidth
        [257, 4, p_long(h)],                    # ImageLength
        [258, 3, p_short([8] * ch)],            # BitsPerSample
        [259, 3, p_short([comp])],              # Compression
        [262, 3, p_short([photo])],             # PhotometricInterpretation
        [273, 4, None],                         # StripOffsets (占位)
        [277, 3, p_short([ch])],                # SamplesPerPixel
        [278, 4, p_long(h)],                    # RowsPerStrip
        [279, 4, p_long(len(strip))],           # StripByteCounts
        [282, 5, p_rat(dx)],                    # XResolution
        [283, 5, p_rat(dy)],                    # YResolution
        [284, 3, p_short([1])],                 # PlanarConfiguration=chunky
        [296, 3, p_short([2])],                 # ResolutionUnit=inch
    ]
    if img.mode == "RGBA":
        fields.append([338, 3, p_short([2])])   # ExtraSamples=unassociated
    fields.sort(key=lambda f: f[0])
    nent = len(fields)
    ifd_off = 8
    ifd_size = 2 + 12 * nent + 4
    extra = bytearray()
    blobs = []
    for tag, typ, raw in fields:
        if raw is None:
            blobs.append(None)
        elif len(raw) <= 4:
            blobs.append(raw + b"\x00" * (4 - len(raw)))
        else:
            blobs.append(struct.pack("<I", ifd_off + ifd_size + len(extra)))
            extra += raw
            if len(extra) % 2:
                extra += b"\x00"
    strip_off = ifd_off + ifd_size + len(extra)
    if strip_off % 2:
        extra += b"\x00"
        strip_off += 1
    out = bytearray()
    out += b"II" + struct.pack("<HI", 42, ifd_off)
    out += struct.pack("<H", nent)
    for (tag, typ, raw), blob in zip(fields, blobs):
        if raw is None:
            blob = p_long(strip_off)
        cnt = {1: 1, 3: 2, 4: 4, 5: 8}
        count = len(raw) // cnt[typ] if raw is not None else 1
        out += struct.pack("<HHI", tag, typ, count) + blob
    out += struct.pack("<I", 0)  # 无下一 IFD
    out += extra
    out += strip
    try:
        with open(path, "wb") as fh:
            fh.write(bytes(out))
    except OSError as exc:
        fail_command("IMAGE_WRITE_FAILED", "cannot write %s: %s" % (path, exc),
                     {"path": path})


# ============================================================== load_any ===
def load_any(path):
    """按魔数分发解码 png/jpeg/tiff/bmp -> Image。
    不支持 -> IMAGE_FORMAT_UNSUPPORTED；损坏 -> IMAGE_CORRUPT；
    超大 -> IMAGE_TOO_LARGE。绝不抛裸异常。"""
    if not isinstance(path, (str, bytes, os.PathLike)) \
            or not os.path.isfile(path):
        fail_command("INPUT_NOT_FOUND", "%s: image file not found" % (path,),
                     {"path": str(path)})
    fmt = sniff(path)
    if fmt == "png":
        return decode_png(path)
    if fmt == "jpeg":
        return decode_jpeg_baseline(path)
    if fmt == "tiff":
        return decode_tiff(path)
    if fmt == "bmp":
        return decode_bmp(path)
    fail_command("IMAGE_FORMAT_UNSUPPORTED",
                 "%s: format %r not decodable (want png/jpeg/tiff/bmp)"
                 % (path, fmt), {"path": path, "format": fmt})


# ======================================================== read_image_dims ==
def _jpeg_dims(data, path):
    """只扫 marker 头取尺寸，不解码熵数据。"""
    if data[:2] != b"\xff\xd8":
        fail_command("IMAGE_CORRUPT", "%s: bad JPEG SOI" % path, {"path": path})
    pos = 2
    dpi_x = dpi_y = None
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            pos += 1
            continue
        mk = data[pos + 1]
        if mk in (0x00, 0x01) or 0xD0 <= mk <= 0xD9:
            pos += 2
            continue
        (seglen,) = struct.unpack(">H", data[pos + 2:pos + 4])
        if seglen < 2 or pos + 2 + seglen > len(data):
            fail_command("IMAGE_CORRUPT", "%s: truncated JPEG segment"
                         % path, {"path": path})
        seg = data[pos + 4:pos + 2 + seglen]
        if mk == 0xE0 and seg[:5] == b"JFIF\x00" and len(seg) >= 12:
            unit = seg[7]
            xd, yd = struct.unpack(">HH", seg[8:12])
            if unit == 1 and xd and yd:
                dpi_x, dpi_y = float(xd), float(yd)
            elif unit == 2 and xd and yd:
                dpi_x, dpi_y = xd * 2.54, yd * 2.54
        if 0xC0 <= mk <= 0xCF and mk not in (0xC4, 0xC8, 0xCC):
            if len(seg) < 6:
                fail_command("IMAGE_CORRUPT", "%s: short SOF" % path,
                             {"path": path})
            h, w = struct.unpack(">HH", seg[1:5])
            _check_pixels(w, h, path)
            progressive = mk not in (0xC0, 0xC1)
            return {"format": "jpeg", "width": w, "height": h,
                    "progressive": progressive, "dpi_x": dpi_x, "dpi_y": dpi_y}
        pos += 2 + seglen
    fail_command("IMAGE_CORRUPT", "%s: no SOF marker in JPEG" % path,
                 {"path": path})


def read_image_dims(path):
    """通用快速尺寸读取（不解码像素）：
    {format,width,height,dpi_x,dpi_y,...}。png/jpeg/tiff/gif/bmp。"""
    try:
        fmt = sniff(path)
        if fmt == "unknown":
            fail_command("IMAGE_FORMAT_UNSUPPORTED",
                         "%s: unrecognized format" % path, {"path": path})
        if fmt == "png":
            info = read_png_info(path)
            return {"format": "png", "width": info["width"],
                    "height": info["height"], "dpi_x": info["dpi_x"],
                    "dpi_y": info["dpi_y"],
                    "bit_depth": info["bit_depth"],
                    "color_type": info["color_type"]}
        if fmt == "jpeg":
            return _jpeg_dims(_read_file(path), path)
        if fmt == "tiff":
            t = read_tiff_tags(path)
            unit = t["resolution_unit"]
            dpi_x = dpi_y = None
            if t["xres"] and unit == 2:
                dpi_x, dpi_y = t["xres"], t["yres"]
            elif t["xres"] and unit == 3:
                dpi_x = t["xres"] * 2.54
                dpi_y = (t["yres"] or t["xres"]) * 2.54
            return {"format": "tiff", "width": t["width"],
                    "height": t["height"], "dpi_x": dpi_x, "dpi_y": dpi_y,
                    "n_pages": t["n_pages"]}
        if fmt == "gif":
            data = _read_file(path)
            if len(data) < 10:
                fail_command("IMAGE_CORRUPT", "%s: short GIF header" % path,
                             {"path": path})
            w, h = struct.unpack("<HH", data[6:10])
            _check_pixels(w, h, path)
            return {"format": "gif", "width": w, "height": h,
                    "dpi_x": None, "dpi_y": None}
        if fmt == "bmp":
            data = _read_file(path)
            if len(data) < 54 or data[:2] != b"BM":
                fail_command("IMAGE_CORRUPT", "%s: bad BMP header" % path,
                             {"path": path})
            w, h = struct.unpack("<ii", data[18:26])
            _check_pixels(w, abs(h), path)
            dpi_x = dpi_y = None
            ppm_x, ppm_y = struct.unpack("<ii", data[38:46])
            if ppm_x > 0 and ppm_y > 0:
                dpi_x, dpi_y = ppm_x * 0.0254, ppm_y * 0.0254
            return {"format": "bmp", "width": w, "height": abs(h),
                    "dpi_x": dpi_x, "dpi_y": dpi_y}
        fail_command("IMAGE_FORMAT_UNSUPPORTED",
                     "%s: format %r has no raster dimensions" % (path, fmt),
                     {"path": path, "format": fmt})
    except FigkitError:
        raise
    except Exception as exc:
        raise _crash_guard(exc, path)


# ========================================================== compare_pixels ==
def compare_pixels(a, b, mask=None, region=None):
    """像素级比对 -> {size_match,total,diff_count,diff_ratio,bbox,grid_32}。

    size_match 为 False 时仅返回尺寸结论，不做逐像素比较（diff_ratio=None）。
    mask: 可选 bytes/bytearray，长度 w*h，0=跳过该像素。
    region: 可选 (x,y,w,h)，越界自动裁剪。
    bbox: 差异像素包围盒 [x0,y0,x1,y1]（含端点），无差异为 None。
    grid_32: 32x32 网格（row-major 展平，长度 1024）每格差异像素计数，
             用于差异热力定位。
    """
    try:
        if not isinstance(a, Image) or not isinstance(b, Image):
            fail_command("IMAGE_FORMAT_UNSUPPORTED",
                         "compare_pixels needs two Image objects")
        size_match = (a.w == b.w and a.h == b.h and a.mode == b.mode)
        grid = [0] * (32 * 32)
        if not size_match:
            return {"size_match": False, "total": 0, "diff_count": 0,
                    "diff_ratio": None, "bbox": None, "grid_32": grid,
                    "size_a": [a.w, a.h, a.mode],
                    "size_b": [b.w, b.h, b.mode]}
        w, h, ch = a.w, a.h, _CHANNELS[a.mode]
        x0, y0, rw, rh = 0, 0, w, h
        if region is not None:
            try:
                rx, ry, rw2, rh2 = (int(region[0]), int(region[1]),
                                    int(region[2]), int(region[3]))
            except (TypeError, ValueError, IndexError):
                fail_command("IMAGE_CORRUPT",
                             "bad region %r (want (x,y,w,h))" % (region,))
            x0 = min(max(0, rx), w)
            y0 = min(max(0, ry), h)
            rw = min(max(0, rw2), w - x0)
            rh = min(max(0, rh2), h - y0)
        if mask is not None:
            mask = bytes(mask)
            if len(mask) != w * h:
                fail_command("IMAGE_CORRUPT",
                             "mask size %d != %d (w*h)" % (len(mask), w * h))
        da, db = a.data, b.data
        total = 0
        diff = 0
        bx0 = by0 = None
        bx1 = by1 = -1
        for y in range(y0, y0 + rh):
            rowbase = y * w
            for x in range(x0, x0 + rw):
                p = rowbase + x
                if mask is not None and not mask[p]:
                    continue
                total += 1
                i = p * ch
                if da[i:i + ch] != db[i:i + ch]:
                    diff += 1
                    grid[(y * 32 // h) * 32 + (x * 32 // w)] += 1
                    if bx0 is None or x < bx0:
                        bx0 = x
                    if x > bx1:
                        bx1 = x
                    if by0 is None or y < by0:
                        by0 = y
                    if y > by1:
                        by1 = y
        bbox = [bx0, by0, bx1, by1] if bx0 is not None else None
        return {"size_match": True, "total": total, "diff_count": diff,
                "diff_ratio": (diff / total) if total else 0.0,
                "bbox": bbox, "grid_32": grid}
    except FigkitError:
        raise
    except Exception as exc:
        raise _crash_guard(exc, "<compare_pixels>")


# ======================================================== png_edge_clipping =
def png_edge_clipping(path, bands=8):
    """PNG 边缘黑/白边检测（供 preflight）。

    在四边各取 bands 像素宽的边缘带，统计近白（>=250）与近黑（<=5）占比；
    某边占比 >= 0.98 即记为该色边。返回
    {width,height,mode,bands,sides:{side:{pixels,white_ratio,black_ratio,
    mean}},white_border_sides,black_border_sides,border_detected}。
    """
    try:
        img = decode_png(path)
        w, h, ch = img.w, img.h, _CHANNELS[img.mode]
        bands = int(bands)
        if bands < 1:
            bands = 1
        bands = min(bands, max(1, min(w, h) // 2))
        rgb_ch = min(ch, 3)
        data = img.data

        def scan(side):
            if side == "top":
                coords = ((x, y) for y in range(bands) for x in range(w))
            elif side == "bottom":
                coords = ((x, y) for y in range(h - bands, h)
                          for x in range(w))
            elif side == "left":
                coords = ((x, y) for y in range(h) for x in range(bands))
            else:
                coords = ((x, y) for y in range(h)
                          for x in range(w - bands, w))
            total = white = black = 0
            acc = 0
            for x, y in coords:
                i = (y * w + x) * ch
                vals = data[i:i + rgb_ch]
                total += 1
                acc += sum(vals)
                if all(v >= 250 for v in vals):
                    white += 1
                elif all(v <= 5 for v in vals):
                    black += 1
            n = float(total * rgb_ch)
            return {"pixels": total,
                    "white_ratio": white / total if total else 0.0,
                    "black_ratio": black / total if total else 0.0,
                    "mean": round(acc / n, 3) if n else 0.0}

        sides = {s: scan(s) for s in ("top", "bottom", "left", "right")}
        white_sides = [s for s in sides if sides[s]["white_ratio"] >= 0.98]
        black_sides = [s for s in sides if sides[s]["black_ratio"] >= 0.98]
        return {"width": w, "height": h, "mode": img.mode, "bands": bands,
                "sides": sides,
                "white_border_sides": white_sides,
                "black_border_sides": black_sides,
                "border_detected": bool(white_sides or black_sides)}
    except FigkitError:
        raise
    except Exception as exc:
        raise _crash_guard(exc, path)
