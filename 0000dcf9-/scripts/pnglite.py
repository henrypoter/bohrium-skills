#!/usr/bin/env python3
"""pnglite：纯标准库 PNG 编解码（供局部修改机检做像素级真算）。

- 解码：8-bit、非隔行，颜色类型 0（灰度）/2（RGB）/6（RGBA），过滤器 0-4 全支持，
  统一输出 RGB 字节串；不支持的位深/隔行/调色板直接报错，不静默猜。
- 编码：8-bit RGB、逐行 filter 0、zlib 压缩，任何环境可复跑。
仅依赖 zlib/struct/binascii，无第三方库。
"""
import binascii
import struct
import zlib

PNG_SIG = b"\x89PNG\r\n\x1a\n"
_CHANNELS = {0: 1, 2: 3, 6: 4}


class PNGError(ValueError):
    """无法严格解码/编码时抛出，调用方据此降级而不是猜测像素。"""


def _chunks(data):
    if data[:8] != PNG_SIG:
        raise PNGError("not a PNG file (bad signature)")
    pos = 8
    while pos + 12 <= len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        crc = data[pos + 8 + length:pos + 12 + length]
        if len(body) != length or len(crc) != 4:
            raise PNGError("truncated chunk")
        if binascii.crc32(ctype + body) & 0xFFFFFFFF != struct.unpack(">I", crc)[0]:
            raise PNGError("CRC mismatch in chunk %r" % ctype)
        yield ctype, body
        pos += 12 + length
        if ctype == b"IEND":
            return


def read_png(path):
    """返回 (width, height, rgb_bytes)；逐像素 3 字节 RGB，行优先。"""
    with open(path, "rb") as fh:
        data = fh.read()
    width = height = bitdepth = ctype = interlace = None
    idat = bytearray()
    for kind, body in _chunks(data):
        if kind == b"IHDR":
            width, height, bitdepth, ctype, _comp, _filt, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
    if width is None:
        raise PNGError("missing IHDR")
    if bitdepth != 8:
        raise PNGError("unsupported bit depth %d (only 8-bit)" % bitdepth)
    if ctype not in _CHANNELS:
        raise PNGError("unsupported color type %d (palette etc. not handled)" % ctype)
    if interlace:
        raise PNGError("interlaced PNG not supported")
    channels = _CHANNELS[ctype]
    stride = width * channels
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        raise PNGError("corrupt IDAT: %s" % exc)
    if len(raw) < (stride + 1) * height:
        raise PNGError("truncated image data")
    out = bytearray()
    prev = bytearray(stride)
    pos = 0
    for _y in range(height):
        ftype = raw[pos]
        pos += 1
        line = bytearray(raw[pos:pos + stride])
        pos += stride
        if ftype == 1:  # Sub
            for x in range(channels, stride):
                line[x] = (line[x] + line[x - channels]) & 0xFF
        elif ftype == 2:  # Up
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 0xFF
        elif ftype == 3:  # Average
            for x in range(stride):
                a = line[x - channels] if x >= channels else 0
                line[x] = (line[x] + ((a + prev[x]) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            for x in range(stride):
                a = line[x - channels] if x >= channels else 0
                b = prev[x]
                c = prev[x - channels] if x >= channels else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[x] = (line[x] + pr) & 0xFF
        elif ftype != 0:
            raise PNGError("unknown filter type %d" % ftype)
        out += line
        prev = line
    if ctype == 2:
        return width, height, bytes(out)
    rgb = bytearray(width * height * 3)
    if ctype == 6:  # RGBA -> drop alpha
        for i in range(width * height):
            rgb[3 * i:3 * i + 3] = out[4 * i:4 * i + 3]
    else:  # grayscale -> replicate
        for i in range(width * height):
            rgb[3 * i] = rgb[3 * i + 1] = rgb[3 * i + 2] = out[i]
    return width, height, bytes(rgb)


def write_png(path, width, height, rgb):
    """rgb：长度为 width*height*3 的 RGB 字节串；filter 0 逐行写入。"""
    if len(rgb) != width * height * 3:
        raise PNGError("rgb buffer size mismatch")
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(ctype, body):
        return (struct.pack(">I", len(body)) + ctype + body
                + struct.pack(">I", binascii.crc32(ctype + body) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    with open(path, "wb") as fh:
        fh.write(PNG_SIG)
        fh.write(chunk(b"IHDR", ihdr))
        fh.write(chunk(b"IDAT", zlib.compress(bytes(raw), 9)))
        fh.write(chunk(b"IEND", b""))


def pixel(rgb, width, x, y):
    i = (y * width + x) * 3
    return rgb[i], rgb[i + 1], rgb[i + 2]


def fill_rect(rgb, width, height, box, color):
    """在 RGB 字节串副本上把 [x,y,w,h] 填成 color，返回新字节串（机检/示例造图用）。"""
    x, y, w, h = box
    buf = bytearray(rgb)
    for yy in range(max(0, y), min(height, y + h)):
        for xx in range(max(0, x), min(width, x + w)):
            i = (yy * width + xx) * 3
            buf[i:i + 3] = bytes(color)
    return bytes(buf)
