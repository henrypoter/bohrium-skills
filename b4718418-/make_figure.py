#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_figure.py <input_dir> <output_dir>

Multi-channel fluorescence microscopy figure composer with physical scale bars.
Pure Python standard library. No third-party packages, no network, no
image-generation models. Microscopy pixel data are never resampled in the
embedded bitmaps, never cropped and never anisotropically stretched.

Pipeline
  1. Read figure.json (layout/config) from <input_dir>.
  2. Read each sample's multi-page grayscale TIFF (8/16-bit int, 32-bit float;
     uncompressed / PackBits / LZW / Deflate).
  3. Resolve physical pixel size + channel names from, in order:
     sidecar JSON <image-base>.json  >  OME-XML in TIFF ImageDescription
     >  TIFF X/YResolution + ResolutionUnit tags.
  4. Map TIFF pages -> configured channels (explicit page_order in config
     >  OME/sidecar channel names  >  config channel order).
  5. Compute ONE display range per channel, shared across all samples
     (explicit in config, or auto 0.5%-99.5% percentile over pooled pixels).
  6. Pseudocolor each channel (fixed color rules), additive Merge.
  7. Scale bar per sample computed from the ACTUAL physical pixel size.
  8. Emit figure.svg (bitmap panels + editable text), figure.pdf,
     figure.png (300 dpi), figure_info.json, result.json.

Exit codes
  0 success | 2 config/input error | 3 unsupported TIFF | 4 metadata error
  5 channel mapping error | 6 scale bar impossible | 7 output write error
"""
import base64
import binascii
import json
import math
import os
import struct
import sys
import zlib
from array import array
import xml.etree.ElementTree as ET

VERSION = "1.0.0"
SKILL_NAME = "fluorescence-figure-scalebar"
CHALLENGE = "challenge-b4718418"

# ---------------------------------------------------------------- errors
class FigError(Exception):
    def __init__(self, msg, code=2):
        super().__init__(msg)
        self.code = code

def die(msg, code=2):
    raise FigError(msg, code)

# ---------------------------------------------------------------- PNG codec
def _png_chunk(tag, payload):
    return (struct.pack(">I", len(payload)) + tag + payload
            + struct.pack(">I", binascii.crc32(tag + payload) & 0xFFFFFFFF))

def png_encode(width, height, pix, color_type=2, dpi=None):
    """pix: bytes, RGB (color_type=2) or gray (color_type=0), 8-bit."""
    stride = width * (3 if color_type == 2 else 1)
    if len(pix) != stride * height:
        die("png_encode: bad pixel buffer size", 1)
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type 0
        raw += pix[y * stride:(y + 1) * stride]
    out = [b"\x89PNG\r\n\x1a\n"]
    out.append(_png_chunk(b"IHDR",
        struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)))
    if dpi is not None:
        ppm = int(round(dpi / 0.0254))
        out.append(_png_chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1)))
    out.append(_png_chunk(b"IDAT", zlib.compress(bytes(raw), 6)))
    out.append(_png_chunk(b"IEND", b""))
    return b"".join(out)

def png_decode(data):
    """Decode a non-interlaced 8-bit gray/RGB PNG -> (w, h, color_type, bytes)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        die("not a PNG file", 1)
    pos = 8
    w = h = None
    ct = None
    idat = bytearray()
    phys = None
    while pos < len(data):
        (ln,) = struct.unpack(">I", data[pos:pos + 4])
        tag = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if tag == b"IHDR":
            w, h, bd, ct, comp, flt, inter = struct.unpack(">IIBBBBB", payload)
            if bd != 8 or ct not in (0, 2) or inter != 0:
                die("unsupported PNG (need 8-bit gray/RGB, no interlace)", 1)
        elif tag == b"pHYs":
            phys = struct.unpack(">IIB", payload)
        elif tag == b"IDAT":
            idat += payload
        elif tag == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    ch = 3 if ct == 2 else 1
    stride = w * ch
    out = bytearray(w * h * ch)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        f = raw[p]
        p += 1
        line = bytearray(raw[p:p + stride])
        p += stride
        if f == 0:
            pass
        elif f == 1:
            for i in range(ch, stride):
                line[i] = (line[i] + line[i - ch]) & 0xFF
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif f == 3:
            for i in range(stride):
                a = line[i - ch] if i >= ch else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif f == 4:
            for i in range(stride):
                a = line[i - ch] if i >= ch else 0
                b = prev[i]
                c = prev[i - ch] if i >= ch else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        else:
            die("unknown PNG filter %d" % f, 1)
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return w, h, ct, bytes(out), phys

# ---------------------------------------------------------------- TIFF codec
def _lzw_decode(data):
    """TIFF LZW: MSB-first codes, Clear=256, EOI=257, 9..12 bits."""
    bitpos = 0
    nbits_total = len(data) * 8

    def get_code(bits):
        nonlocal bitpos
        if bitpos + bits > nbits_total:
            return None
        val = 0
        for _ in range(bits):
            byte = data[bitpos >> 3]
            val = (val << 1) | ((byte >> (7 - (bitpos & 7))) & 1)
            bitpos += 1
        return val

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
    while True:
        code = get_code(bits)
        if code is None or code == 257:
            break
        if code == 256:
            reset()
            continue
        if code in table:
            entry = table[code]
        elif code == next_code and prev is not None:
            entry = prev + prev[:1]
        else:
            die("corrupt LZW stream", 3)
        out += entry
        if prev is not None:
            if next_code < 4096:
                table[next_code] = prev + entry[:1]
                next_code += 1
                if next_code == (1 << bits) - 1 and bits < 12:
                    bits += 1
        prev = entry
    return bytes(out)

def _packbits_decode(data):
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
            out += data[i:i + 1] * (257 - b)
            i += 1
    return bytes(out)

_TIFF_TYPES = {1: ("B", 1), 2: ("c", 1), 3: ("H", 2), 4: ("I", 4),
               5: ("II", 8), 6: ("b", 1), 7: ("B", 1), 8: ("h", 2),
               9: ("i", 4), 10: ("ii", 8), 11: ("f", 4), 12: ("d", 8)}

def read_tiff(path):
    """Return {'pages': [page,...]}; page = dict(width,height,bits,sample_format,
    pixels(array), description, xres, yres, resunit)."""
    with open(path, "rb") as fh:
        data = fh.read()
    if len(data) < 8:
        die("not a TIFF file: %s" % path, 3)
    if data[:2] == b"II":
        en = "<"
    elif data[:2] == b"MM":
        en = ">"
    else:
        die("not a TIFF file (bad byte order): %s" % path, 3)
    magic, ifd_off = struct.unpack(en + "HI", data[2:8])
    if magic != 42:
        die("unsupported TIFF variant (magic=%d, BigTIFF not supported): %s"
            % (magic, path), 3)
    pages = []
    while ifd_off:
        (nent,) = struct.unpack(en + "H", data[ifd_off:ifd_off + 2])
        tags = {}
        for k in range(nent):
            e = data[ifd_off + 2 + 12 * k: ifd_off + 14 + 12 * k]
            tag, typ, cnt = struct.unpack(en + "HHI", e[:8])
            if typ not in _TIFF_TYPES:
                continue
            fmt, size = _TIFF_TYPES[typ]
            total = size * cnt
            if total <= 4:
                raw = e[8:8 + 4][:total]
            else:
                (voff,) = struct.unpack(en + "I", e[8:12])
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
        (ifd_off,) = struct.unpack(en + "I",
            data[ifd_off + 2 + 12 * nent: ifd_off + 6 + 12 * nent])
        w = int(tags.get(256, 0))
        h = int(tags.get(257, 0))
        bits = tags.get(258, 8)
        if isinstance(bits, list):
            bits = bits[0]
        spp = tags.get(277, 1)
        if isinstance(spp, list):
            spp = spp[0]
        if w <= 0 or h <= 0:
            die("TIFF page without dimensions: %s" % path, 3)
        if spp != 1:
            die("expected single-sample grayscale TIFF page "
                "(SamplesPerPixel=%d): %s" % (spp, path), 3)
        if tags.get(284, 1) == 2:
            die("planar-config TIFF not supported: %s" % path, 3)
        offs = tags.get(273)
        cnts = tags.get(279)
        if offs is None or cnts is None:
            if tags.get(324) is not None:
                die("tiled TIFF not supported (need strips): %s" % path, 3)
            die("TIFF page missing strip offsets: %s" % path, 3)
        if not isinstance(offs, list):
            offs, cnts = [offs], [cnts]
        compression = tags.get(259, 1)
        payload = b"".join(data[o:o + c] for o, c in zip(offs, cnts))
        if compression == 1:
            raw = payload
        elif compression in (8, 32946):
            try:
                raw = zlib.decompress(payload)
            except zlib.error:
                raw = zlib.decompress(payload, -15)
        elif compression == 32773:
            raw = _packbits_decode(payload)
        elif compression == 5:
            raw = _lzw_decode(payload)
        else:
            die("unsupported TIFF compression %d: %s" % (compression, path), 3)
        sfmt = tags.get(339, 1)
        if isinstance(sfmt, list):
            sfmt = sfmt[0]
        npix = w * h
        if bits == 8:
            pix = array("B", raw[:npix])
        elif bits == 16 and sfmt in (1, 2):
            pix = array("H", raw[:npix * 2])
            if (en == ">") == (sys.byteorder == "little"):
                pix.byteswap()
        elif bits == 32 and sfmt == 3:
            pix = array("f", raw[:npix * 4])
            if (en == ">") == (sys.byteorder == "little"):
                pix.byteswap()
        else:
            die("unsupported TIFF bit depth %s / sample format %s: %s"
                % (bits, sfmt, path), 3)
        if len(pix) < npix:
            die("truncated TIFF pixel data: %s" % path, 3)
        pages.append({
            "width": w, "height": h, "bits": int(bits),
            "sample_format": int(sfmt), "pixels": pix,
            "description": tags.get(270),
            "xres": tags.get(282), "yres": tags.get(283),
            "resunit": tags.get(296),
        })
    if not pages:
        die("no image pages in TIFF: %s" % path, 3)
    return {"pages": pages}

# ---------------------------------------------------------------- metadata
UNIT_TO_UM = {
    "nm": 1e-3, "nanometer": 1e-3, "nanometre": 1e-3,
    "um": 1.0, "µm": 1.0, "μm": 1.0, "micron": 1.0,
    "micrometer": 1.0, "micrometre": 1.0,
    "mm": 1e3, "millimeter": 1e3, "millimetre": 1e3,
    "cm": 1e4, "centimeter": 1e4,
    "in": 25400.0, "inch": 25400.0,
}

def unit_to_um(unit, where):
    if unit is None:
        return None
    key = str(unit).strip().lower().replace("\\u", "µ")
    key = {"µm": "µm", "μm": "µm"}.get(key, key)
    if key in UNIT_TO_UM:
        return UNIT_TO_UM[key]
    return None

def _xml_local(tag):
    return tag.rsplit("}", 1)[-1]

def _parse_ome(xml_text, where):
    try:
        root = ET.fromstring(xml_text.strip().lstrip("﻿"))
    except ET.ParseError:
        return None
    for el in root.iter():
        if _xml_local(el.tag) != "Pixels":
            continue
        a = el.attrib
        out = {}
        def f(k):
            try:
                return float(a[k])
            except (KeyError, ValueError):
                return None
        psx, psy = f("PhysicalSizeX"), f("PhysicalSizeY")
        if psx:
            out["physical_pixel_size_x"] = psx
            out["unit_x"] = a.get("PhysicalSizeXUnit")
        if psy:
            out["physical_pixel_size_y"] = psy
            out["unit_y"] = a.get("PhysicalSizeYUnit")
        typ = a.get("Type", "")
        out["bit_depth"] = {"uint8": 8, "uint16": 16, "uint32": 32,
                            "int16": 16, "float": 32}.get(typ)
        names = []
        for ch in el:
            if _xml_local(ch.tag) == "Channel":
                names.append(ch.attrib.get("Name") or ch.attrib.get("ID"))
        if names:
            out["channels"] = names
        return out if out else None
    return None

def load_metadata(image_path, tiff):
    """Resolve metadata. Priority: sidecar JSON > OME-XML > TIFF resolution tags.
    Returns dict(pixel_size_x_um, pixel_size_y_um, bit_depth, channel_names,
    source)."""
    base = os.path.splitext(image_path)[0]
    sidecar = base + ".json"
    meta = {}
    src = None
    if os.path.isfile(sidecar):
        try:
            with open(sidecar, "r", encoding="utf-8") as fh:
                js = json.load(fh)
        except (OSError, ValueError) as exc:
            die("cannot parse sidecar metadata %s: %s" % (sidecar, exc), 4)
        meta = dict(js)
        src = "sidecar-json"
    if "physical_pixel_size_x" not in meta:
        desc = tiff["pages"][0].get("description")
        if desc and "<" in desc:
            ome = _parse_ome(desc, image_path)
            if ome:
                meta.update({k: v for k, v in ome.items() if k not in meta})
                src = src or "ome-xml"
    page0 = tiff["pages"][0]
    # unit keys from OME: unit_x / unit_y; from sidecar: unit
    ux = meta.get("unit_x") or meta.get("unit")
    uy = meta.get("unit_y") or meta.get("unit")
    psx = meta.get("physical_pixel_size_x")
    psy = meta.get("physical_pixel_size_y", psx)
    if psx is None and page0.get("xres") and page0.get("resunit") in (2, 3):
        try:
            num, den = page0["xres"]
            ppi = num / den
            per_um = 25400.0 if page0["resunit"] == 2 else 10000.0
            psx = per_um / ppi
            num, den = (page0.get("yres") or page0["xres"])
            psy = per_um / (num / den)
            meta["pixel_size_already_um"] = True
            src = src or "tiff-resolution-tags"
        except (TypeError, ZeroDivisionError):
            pass
    if psx is None:
        die("no physical pixel size for %s (no sidecar JSON, no OME-XML "
            "PhysicalSizeX, no TIFF resolution tags)" % image_path, 4)
    if meta.get("pixel_size_already_um"):
        px_um, py_um = float(psx), float(psy)
    else:
        fx = unit_to_um(ux, image_path)
        fy = unit_to_um(uy, image_path)
        if fx is None or fy is None:
            die("unknown physical size unit %r/%r for %s" % (ux, uy, image_path), 4)
        px_um, py_um = float(psx) * fx, float(psy) * fy
    if px_um <= 0 or py_um <= 0:
        die("non-positive physical pixel size for %s" % image_path, 4)
    bits = meta.get("bit_depth") or page0["bits"]
    names = meta.get("channels")
    if names is not None and not isinstance(names, list):
        names = [names]
    return {"pixel_size_x_um": px_um, "pixel_size_y_um": py_um,
            "bit_depth": int(bits),
            "channel_names": names, "source": src or "unknown"}

# ---------------------------------------------------------------- colors
NAMED_COLORS = {
    "blue": (0, 0, 255), "green": (0, 255, 0), "red": (255, 0, 0),
    "magenta": (255, 0, 255), "cyan": (0, 255, 255),
    "yellow": (255, 255, 0), "white": (255, 255, 255),
    "gray": (255, 255, 255), "grey": (255, 255, 255),
}
CHANNEL_DEFAULT_RULES = [
    (("DAPI", "HOECHST", "BFP"), "blue"),
    (("GFP", "EGFP", "FITC", "ALEXA488", "AF488"), "green"),
    (("CHERRY", "RFP", "TRITC", "CY3", "ALEXA568", "AF568", "RHOD"), "red"),
    (("CY5", "ALEXA647", "AF647", "APC"), "magenta"),
]
COLOR_CYCLE = ["green", "red", "blue", "magenta", "cyan", "yellow"]

def default_color_for(channel_name, index):
    up = (channel_name or "").upper()
    for keys, cname in CHANNEL_DEFAULT_RULES:
        if any(k in up for k in keys):
            return cname
    return COLOR_CYCLE[index % len(COLOR_CYCLE)]

def parse_color(spec, channel_name, index):
    if spec is None:
        spec = default_color_for(channel_name, index)
    if isinstance(spec, str):
        s = spec.strip().lower()
        if s in NAMED_COLORS:
            return NAMED_COLORS[s]
        if s.startswith("#") and len(s) == 7:
            try:
                return tuple(int(s[i:i + 2], 16) for i in (1, 3, 5))
            except ValueError:
                pass
    die("unknown color %r for channel %r" % (spec, channel_name), 2)

# ---------------------------------------------------------------- stats/render
def strided_values(pixels, budget):
    """Deterministic even stride sampling of an array to <= budget values."""
    n = len(pixels)
    if n <= budget:
        return list(pixels)
    stride = max(1, n // budget)
    return list(pixels[::stride])

def percentile(sorted_vals, p):
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (p / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac

def auto_display_range(pooled_sorted):
    lo = percentile(pooled_sorted, 0.5)
    hi = percentile(pooled_sorted, 99.5)
    if not hi > lo:
        lo, hi = (float(pooled_sorted[0]), float(pooled_sorted[-1])) \
            if pooled_sorted else (0.0, 1.0)
    if not hi > lo:
        hi = lo + 1.0
    return [lo, hi]

def normalize8(pixels, lo, hi):
    """Map raw values through [lo,hi] -> 0..255, round half up, clamp."""
    if not hi > lo:
        hi = lo + 1.0
    scale = 255.0 / (hi - lo)
    out = bytearray(len(pixels))
    for i, v in enumerate(pixels):
        t = (float(v) - lo) * scale
        if t <= 0.0:
            out[i] = 0
        elif t >= 255.0:
            out[i] = 255
        else:
            out[i] = int(t + 0.5)
    return bytes(out)

def colorize(gray8, rgb):
    r, g, b = rgb
    out = bytearray(len(gray8) * 3)
    out[0::3] = bytes((v * r) // 255 for v in gray8)
    out[1::3] = bytes((v * g) // 255 for v in gray8)
    out[2::3] = bytes((v * b) // 255 for v in gray8)
    return bytes(out)

def merge_additive(rgb_list, npix):
    out = bytearray(npix * 3)
    for rgb in rgb_list:
        for i in range(npix * 3):
            s = out[i] + rgb[i]
            out[i] = 255 if s > 255 else s
    return bytes(out)

# ---------------------------------------------------------------- bitmap font
FONT = {
 "0": ["01110","10001","10011","10101","11001","10001","01110"],
 "1": ["00100","01100","00100","00100","00100","00100","01110"],
 "2": ["01110","10001","00001","00110","01000","10000","11111"],
 "3": ["01110","10001","00001","00110","00001","10001","01110"],
 "4": ["00010","00110","01010","10010","11111","00010","00010"],
 "5": ["11111","10000","11110","00001","00001","10001","01110"],
 "6": ["00110","01000","10000","11110","10001","10001","01110"],
 "7": ["11111","00001","00010","00100","01000","01000","01000"],
 "8": ["01110","10001","10001","01110","10001","10001","01110"],
 "9": ["01110","10001","10001","01111","00001","00010","01100"],
 "A": ["01110","10001","10001","11111","10001","10001","10001"],
 "B": ["11110","10001","10001","11110","10001","10001","11110"],
 "C": ["01110","10001","10000","10000","10000","10001","01110"],
 "D": ["11110","10001","10001","10001","10001","10001","11110"],
 "E": ["11111","10000","10000","11110","10000","10000","11111"],
 "F": ["11111","10000","10000","11110","10000","10000","10000"],
 "G": ["01110","10001","10000","10111","10001","10001","01111"],
 "H": ["10001","10001","10001","11111","10001","10001","10001"],
 "I": ["01110","00100","00100","00100","00100","00100","01110"],
 "J": ["00001","00001","00001","00001","00001","10001","01110"],
 "K": ["10001","10010","10100","11000","10100","10010","10001"],
 "L": ["10000","10000","10000","10000","10000","10000","11111"],
 "M": ["10001","11011","10101","10101","10001","10001","10001"],
 "N": ["10001","11001","10101","10011","10001","10001","10001"],
 "O": ["01110","10001","10001","10001","10001","10001","01110"],
 "P": ["11110","10001","10001","11110","10000","10000","10000"],
 "Q": ["01110","10001","10001","10001","10101","10010","01101"],
 "R": ["11110","10001","10001","11110","10100","10010","10001"],
 "S": ["01111","10000","10000","01110","00001","00001","11110"],
 "T": ["11111","00100","00100","00100","00100","00100","00100"],
 "U": ["10001","10001","10001","10001","10001","10001","01110"],
 "V": ["10001","10001","10001","10001","10001","01010","00100"],
 "W": ["10001","10001","10001","10101","10101","10101","01010"],
 "X": ["10001","10001","01010","00100","01010","10001","10001"],
 "Y": ["10001","10001","01010","00100","00100","00100","00100"],
 "Z": ["11111","00001","00010","00100","01000","10000","11111"],
 " ": ["00000"]*7,
 ".": ["00000","00000","00000","00000","00000","01100","01100"],
 "-": ["00000","00000","00000","01110","00000","00000","00000"],
 "_": ["00000","00000","00000","00000","00000","00000","11111"],
 ":": ["00000","01100","01100","00000","01100","01100","00000"],
 "|": ["00100"]*7,
 "µ": ["00000","00000","10010","10010","10010","11101","10000"],
}

def draw_text(buf, fw, fh, x0, y0, text, scale, color):
    r, g, b = color
    cx = x0
    for ch in text:
        glyph = FONT.get(ch.upper()) if ch != "µ" else FONT["µ"]
        if glyph is None:
            glyph = FONT[" "]
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit != "1":
                    continue
                for sy in range(scale):
                    py = y0 + gy * scale + sy
                    if py < 0 or py >= fh:
                        continue
                    base = (py * fw + cx + gx * scale) * 3
                    for sx in range(scale):
                        px = cx + gx * scale + sx
                        if 0 <= px < fw:
                            buf[base + sx * 3: base + sx * 3 + 3] = bytes((r, g, b))
        cx += 6 * scale
    return cx

def fill_rect(buf, fw, fh, x0, y0, w, h, color):
    r, g, b = color
    row = bytes((r, g, b)) * max(0, w)
    for y in range(max(0, y0), min(fh, y0 + h)):
        xa, xb = max(0, x0), min(fw, x0 + w)
        if xa < xb:
            buf[(y * fw + xa) * 3:(y * fw + xa) * 3 + (xb - xa) * 3] = \
                row[: (xb - xa) * 3]

# ---------------------------------------------------------------- layout
# Raster-first geometry at 300 dpi. SVG units = raster * 0.32 (96/300);
# PDF points = raster * 0.24 (72/300). All exact.
LAYOUT = {"pad": 100, "label_h": 90, "col_w": 800,
          "bar_h": 16, "bar_margin": 40, "bar_label_scale": 8,
          "panel_label_scale": 8}
SVG_SCALE = 0.32
PDF_SCALE = 0.24
DPI = 300

def resample_size(w, h):
    """Panel display size in raster pixels: fixed column width, aspect kept."""
    dw = LAYOUT["col_w"]
    dh = max(1, int(round(dw * h / float(w))))
    return dw, dh

def compute_layout(sample_dims, n_cols):
    """sample_dims: list of (w,h) per sample (rows). Returns geometry dict."""
    pad, label_h = LAYOUT["pad"], LAYOUT["label_h"]
    rows = len(sample_dims)
    row_h = []
    for (w, h) in sample_dims:
        _, dh = resample_size(w, h)
        row_h.append(dh)
    fw = pad + n_cols * (LAYOUT["col_w"] + pad)
    fh = pad + sum(label_h + rh + pad for rh in row_h)
    ys = []
    y = pad
    for rh in row_h:
        ys.append((y, y + label_h))  # (label_y, panel_y)
        y += label_h + rh + pad
    return {"fw": fw, "fh": fh, "row_h": row_h, "row_y": ys}

# ---------------------------------------------------------------- scale bar
NICE_MANTISSA = (1.0, 2.0, 5.0)

def choose_scale_bar(width_px, px_um, cfg):
    """Return (requested_um, length_px). Honors explicit config, else auto."""
    if cfg and cfg.get("length") is not None:
        val = float(cfg["length"])
        unit = cfg.get("unit", "um")
        f = unit_to_um(unit, "scale_bar")
        if f is None:
            die("unknown scale bar unit %r" % unit, 2)
        requested = val * f
    else:
        target = width_px * px_um / 5.0
        requested = None
        for exp in range(-3, 6):
            for m in NICE_MANTISSA:
                cand = m * (10.0 ** exp)
                if cand <= target:
                    requested = cand if requested is None else max(requested, cand)
        if requested is None:
            die("cannot choose scale bar: field of view too small "
                "(%g um)" % (width_px * px_um), 6)
    length_px = int(round(requested / px_um))
    if length_px < 4 or length_px > int(width_px * 0.6):
        die("scale bar %g um -> %d px does not fit %d px-wide image"
            % (requested, length_px, width_px), 6)
    return requested, length_px

def fmt_len(x):
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return ("%g" % x)

# ---------------------------------------------------------------- config
def load_config(input_dir):
    path = os.path.join(input_dir, "figure.json")
    if not os.path.isfile(path):
        die("figure.json not found in %s" % input_dir, 2)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (OSError, ValueError) as exc:
        die("cannot parse figure.json: %s" % exc, 2)
    if not isinstance(cfg.get("samples"), list) or not cfg["samples"]:
        die("figure.json: 'samples' must be a non-empty list", 2)
    if not isinstance(cfg.get("channels"), list) or not cfg["channels"]:
        die("figure.json: 'channels' must be a non-empty list", 2)
    for s in cfg["samples"]:
        if not s.get("id") or not s.get("image"):
            die("figure.json: each sample needs 'id' and 'image'", 2)
    for c in cfg["channels"]:
        if not c.get("name"):
            die("figure.json: each channel needs a 'name'", 2)
    return cfg

def resolve_channel_pages(sample_cfg, cfg, meta, n_pages, sample_id):
    """Return dict channel_name -> page index."""
    chans = [c["name"] for c in cfg["channels"]]
    order = sample_cfg.get("page_order")
    if order:
        mapping = {}
        for i, name in enumerate(order):
            if name in chans:
                if i >= n_pages:
                    die("sample %s: page_order references page %d but image "
                        "has %d pages" % (sample_id, i, n_pages), 5)
                mapping[name] = i
    elif meta.get("channel_names"):
        names = meta["channel_names"]
        lower = {str(n).lower(): i for i, n in enumerate(names)}
        mapping = {}
        for name in chans:
            idx = lower.get(name.lower())
            if idx is not None and idx < n_pages:
                mapping[name] = idx
    else:
        mapping = {name: i for i, name in enumerate(chans)}
    missing = [n for n in chans if n not in mapping]
    if missing:
        die("sample %s: cannot locate channel(s) %s among %d page(s); "
            "provide per-sample page_order or metadata channel names"
            % (sample_id, missing, n_pages), 5)
    return mapping

# ---------------------------------------------------------------- PDF writer
def _pdf_escape(text):
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")

def build_pdf(panels, texts, bars, fw, fh, bg):
    """panels: list of (x,y,w,h, rgb_bytes, iw, ih) in PDF points (y from top).
    texts: (x,y, size, color, str); bars: (x,y,w,h,color). y measured from top;
    converted internally."""
    objects = []

    def add(body):
        objects.append(body)
        return len(objects)

    n_pages = add(None)          # 1 pages tree (placeholder)
    page = add(None)             # 2
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    img_ids = []
    for (_, _, _, _, rgb, iw, ih) in panels:
        comp = zlib.compress(rgb, 6)
        body = (b"<< /Type /XObject /Subtype /Image "
                + ("/Width %d /Height %d /ColorSpace /DeviceRGB "
                   "/BitsPerComponent 8 /Filter /FlateDecode /Length %d >>"
                   % (iw, ih, len(comp))).encode("ascii")
                + b"\nstream\n" + comp + b"\nendstream")
        img_ids.append(add(body))
    content = add(None)
    # page tree now that kids known
    objects[n_pages - 1] = ("<< /Type /Pages /Kids [%d 0 R] /Count 1 >>"
                            % page).encode("ascii")
    res = ("<< /Font << /F1 %d 0 R >> /XObject << " % font
           + " ".join("/Im%d %d 0 R" % (i, oid)
                      for i, oid in enumerate(img_ids))
           + " >> >>")
    objects[page - 1] = ("<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %g %g] "
                         "/Resources %s /Contents %d 0 R >>"
                         % (n_pages, fw, fh, res, content)).encode("ascii")
    ops = []
    ops.append("%g %g %g rg 0 0 %g %g re f" % (bg[0] / 255, bg[1] / 255,
                                               bg[2] / 255, fw, fh))
    for i, (x, y, w, h, _, _, _) in enumerate(panels):
        yb = fh - y - h
        ops.append("q %g 0 0 %g %g %g cm /Im%d Do Q" % (w, h, x, yb, i))
    for (x, y, size, color, text) in texts:
        yb = fh - y
        ops.append("BT /F1 %g Tf %g %g %g rg %g %g Td (%s) Tj ET"
                   % (size, color[0] / 255, color[1] / 255, color[2] / 255,
                      x, yb, _pdf_escape(text)))
    for (x, y, w, h, color) in bars:
        yb = fh - y - h
        ops.append("%g %g %g rg %g %g %g %g re f"
                   % (color[0] / 255, color[1] / 255, color[2] / 255,
                      x, yb, w, h))
    stream = "\n".join(ops).encode("latin-1", "replace")
    objects[content - 1] = (b"<< /Length %d >>\nstream\n" % len(stream)
                            + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += ("%d 0 obj\n" % i).encode("ascii") + body + b"\nendobj\n"
    xref = len(out)
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
            ).encode("ascii")
    for off in offsets[1:]:
        out += ("%010d 00000 n \n" % off).encode("ascii")
    out += ("trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objects) + 1, n_pages, xref)).encode("ascii")
    return bytes(out)

# ---------------------------------------------------------------- main build
def build(input_dir, output_dir):
    cfg = load_config(input_dir)
    chan_cfgs = cfg["channels"]
    chan_names = [c["name"] for c in chan_cfgs]
    colors = {c["name"]: parse_color(c.get("color"), c["name"], i)
              for i, c in enumerate(chan_cfgs)}
    color_hex = {n: "#%02X%02X%02X" % colors[n] for n in chan_names}
    merge_cfg = cfg.get("merge", {})
    merge_enabled = bool(merge_cfg.get("enabled", True))
    merge_name = merge_cfg.get("name", "Merge")
    bgname = str(cfg.get("figure", {}).get("background", "black")).lower()
    bg = (255, 255, 255) if bgname == "white" else (0, 0, 0)
    fg = (0, 0, 0) if bgname == "white" else (255, 255, 255)
    bar_color = parse_color(cfg.get("scale_bar", {}).get("color", "white")
                            if bgname != "white" else
                            cfg.get("scale_bar", {}).get("color", "black"),
                            "scale_bar", 0)

    # ---- read samples
    samples = []
    for scfg in cfg["samples"]:
        sid = scfg["id"]
        path = os.path.join(input_dir, scfg["image"])
        if not os.path.isfile(path):
            die("sample %s: image file not found: %s" % (sid, path), 2)
        tiff = read_tiff(path)
        meta = load_metadata(path, tiff)
        mapping = resolve_channel_pages(scfg, cfg, meta,
                                        len(tiff["pages"]), sid)
        samples.append({"id": sid, "file": scfg["image"], "tiff": tiff,
                        "meta": meta, "mapping": mapping, "cfg": scfg})

    # ---- per-channel uniform display range (identical across samples)
    ranges = {}
    explicit = cfg.get("display_range", {})
    for name in chan_names:
        if name in explicit:
            lo, hi = explicit[name]
            lo, hi = float(lo), float(hi)
            if not hi > lo:
                die("display_range for %s must satisfy hi > lo" % name, 2)
            ranges[name] = [lo, hi]
        else:
            pooled = []
            for s in samples:
                page = s["tiff"]["pages"][s["mapping"][name]]
                pooled.extend(strided_values(page["pixels"], 200000))
            pooled.sort()
            ranges[name] = auto_display_range(pooled)

    # ---- panels: pseudocolored channels + additive merge
    for s in samples:
        s["panels"] = []
        rgb_chans = []
        w = h = None
        for name in chan_names:
            page = s["tiff"]["pages"][s["mapping"][name]]
            if w is None:
                w, h = page["width"], page["height"]
            g8 = normalize8(page["pixels"], *ranges[name])
            rgb = colorize(g8, colors[name])
            rgb_chans.append(rgb)
            s["panels"].append({"role": "channel", "channel": name,
                                "page": s["mapping"][name],
                                "width": page["width"], "height": page["height"],
                                "rgb": rgb})
        if merge_enabled:
            mw = max(p["width"] for p in s["panels"])
            mh = max(p["height"] for p in s["panels"])
            if all(p["width"] == mw and p["height"] == mh
                   for p in s["panels"]):
                mrgb = merge_additive([p["rgb"] for p in s["panels"]], mw * mh)
            else:  # differing sizes: merge the first-channel-sized canvas
                mw, mh = s["panels"][0]["width"], s["panels"][0]["height"]
                same = [p["rgb"] for p in s["panels"]
                        if p["width"] == mw and p["height"] == mh]
                mrgb = merge_additive(same, mw * mh)
            s["panels"].append({"role": "merge", "channel": merge_name,
                                "page": None, "width": mw, "height": mh,
                                "rgb": mrgb})
        s["w"], s["h"] = s["panels"][0]["width"], s["panels"][0]["height"]

        # ---- scale bar per sample (physical pixel size of THIS sample)
        px_um = s["meta"]["pixel_size_x_um"]
        requested, length_px = choose_scale_bar(s["w"], px_um,
                                                cfg.get("scale_bar"))
        s["scale_bar"] = {"requested_um": requested, "length_px": length_px,
                          "actual_um": length_px * px_um}

    n_cols = len(chan_names) + (1 if merge_enabled else 0)
    layout = compute_layout([(s["w"], s["h"]) for s in samples], n_cols)
    fw, fh = layout["fw"], layout["fh"]

    # ---- raster (300 dpi) + collect SVG/PDF primitives
    buf = bytearray(bytes(bg) * (fw * fh))
    svg_images, svg_texts, svg_bars = [], [], []
    pdf_panels, pdf_texts, pdf_bars = [], [], []
    png_meta = []
    bar_panel_index = n_cols - 1  # merge (or last channel when merge disabled)

    for r, s in enumerate(samples):
        label_y, panel_y = layout["row_y"][r]
        rowh = layout["row_h"][r]
        for c, panel in enumerate(s["panels"]):
            x = LAYOUT["pad"] + c * (LAYOUT["col_w"] + LAYOUT["pad"])
            dw, dh = resample_size(panel["width"], panel["height"])
            # raster: nearest-neighbor upscale into buffer
            w0, h0 = panel["width"], panel["height"]
            src = panel["rgb"]
            for j in range(dh):
                sj = j * h0 // dh
                row = bytearray(dw * 3)
                srow = src[sj * w0 * 3:(sj + 1) * w0 * 3]
                for i in range(dw):
                    si = i * w0 // dw
                    row[i * 3:i * 3 + 3] = srow[si * 3:si * 3 + 3]
                buf[(panel_y + j) * fw * 3 + x * 3:
                    (panel_y + j) * fw * 3 + x * 3 + dw * 3] = row
            # panel label
            label = "%s | %s" % (s["id"], panel["channel"])
            draw_text(buf, fw, fh, x, label_y + 10, label,
                      LAYOUT["panel_label_scale"], fg)
            # original-resolution PNG for SVG embed (bitmap preserved)
            png_bytes = png_encode(w0, h0, src, color_type=2)
            b64 = base64.b64encode(png_bytes).decode("ascii")
            sx, sy = x * SVG_SCALE, panel_y * SVG_SCALE
            sw, sh = dw * SVG_SCALE, dh * SVG_SCALE
            pid = "panel_s%d_c%d" % (r, c)
            svg_images.append((pid, sx, sy, sw, sh, b64))
            svg_texts.append((sx, (label_y + 10) * SVG_SCALE,
                              8 * LAYOUT["panel_label_scale"] * 0.28, fg,
                              label, "panel-label"))
            pdf_panels.append((x * PDF_SCALE, panel_y * PDF_SCALE,
                               dw * PDF_SCALE, dh * PDF_SCALE, src, w0, h0))
            pdf_texts.append((x * PDF_SCALE,
                              (label_y + 10 + 7 * 8) * PDF_SCALE,
                              8 * LAYOUT["panel_label_scale"] * 0.21, fg,
                              label))
            png_meta.append((pid, x, panel_y, dw, dh, w0, h0))

        # ---- scale bar on the bar panel of this sample
        bp = s["panels"][bar_panel_index]
        bx = LAYOUT["pad"] + bar_panel_index * (LAYOUT["col_w"] + LAYOUT["pad"])
        bw_px = bp["width"]
        scale_factor = LAYOUT["col_w"] / float(bw_px)  # raster px per image px
        bar_r = int(round(s["scale_bar"]["length_px"] * scale_factor))
        _, bdh = resample_size(bw_px, bp["height"])
        bx1 = bx + LAYOUT["col_w"] - LAYOUT["bar_margin"] - bar_r
        by1 = panel_y + bdh - LAYOUT["bar_margin"] - LAYOUT["bar_h"]
        fill_rect(buf, fw, fh, bx1, by1, bar_r, LAYOUT["bar_h"], bar_color)
        bar_text = "%s µm" % fmt_len(s["scale_bar"]["requested_um"])
        draw_text(buf, fw, fh, bx1, by1 - 8 * LAYOUT["bar_label_scale"] - 6,
                  bar_text, LAYOUT["bar_label_scale"], bar_color)
        s["scale_bar"]["raster"] = {"x": bx1, "y": by1, "w": bar_r,
                                    "h": LAYOUT["bar_h"], "label": bar_text,
                                    "color": "#%02X%02X%02X" % bar_color}
        svg_bars.append((bx1 * SVG_SCALE, by1 * SVG_SCALE, bar_r * SVG_SCALE,
                         LAYOUT["bar_h"] * SVG_SCALE, bar_color, s["id"],
                         bar_text))
        pdf_bars.append((bx1 * PDF_SCALE, by1 * PDF_SCALE, bar_r * PDF_SCALE,
                         LAYOUT["bar_h"] * PDF_SCALE, bar_color))
        svg_texts.append((bx1 * SVG_SCALE,
                          (by1 - 6) * SVG_SCALE, 12.0, bar_color,
                          bar_text, "scalebar-label"))
        pdf_texts.append((bx1 * PDF_SCALE, (by1 - 8) * PDF_SCALE,
                          9.0, bar_color, bar_text))

    # ---- figure.svg
    def svg_color(c):
        return "#%02X%02X%02X" % c
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" '
             'width="%g" height="%g" viewBox="0 0 %g %g">'
             % (fw * SVG_SCALE, fh * SVG_SCALE,
                fw * SVG_SCALE, fh * SVG_SCALE),
             '<rect id="background" x="0" y="0" width="%g" height="%g" '
             'fill="%s"/>' % (fw * SVG_SCALE, fh * SVG_SCALE, svg_color(bg))]
    for (pid, x, y, w, h, b64) in svg_images:
        parts.append('<image id="%s" x="%g" y="%g" width="%g" height="%g" '
                     'preserveAspectRatio="none" '
                     'href="data:image/png;base64,%s"/>' % (pid, x, y, w, h, b64))
    for (x, y, size, color, text, cls) in svg_texts:
        parts.append('<text class="%s" x="%g" y="%g" font-family="Helvetica" '
                     'font-size="%g" fill="%s">%s</text>'
                     % (cls, x, y, size, svg_color(color),
                        text.replace("&", "&amp;").replace("<", "&lt;")))
    for (x, y, w, h, color, sid, label) in svg_bars:
        parts.append('<rect class="scalebar" data-sample="%s" '
                     'data-label="%s" x="%g" y="%g" width="%g" height="%g" '
                     'fill="%s"/>' % (sid, label, x, y, w, h,
                                      svg_color(color)))
    parts.append("</svg>")
    svg_data = "\n".join(parts)

    # ---- figure.pdf
    pdf_data = build_pdf(pdf_panels, pdf_texts, pdf_bars,
                         fw * PDF_SCALE, fh * PDF_SCALE, bg)

    # ---- figure.png (300 dpi)
    png_data = png_encode(fw, fh, bytes(buf), color_type=2, dpi=DPI)

    # ---- figure_info.json
    info = {
        "skill": SKILL_NAME, "version": VERSION, "challenge": CHALLENGE,
        "figure": {"dpi": DPI,
                   "canvas_px": {"width": fw, "height": fh},
                   "layout": {"rows": len(samples), "cols": n_cols,
                              "col_order": chan_names +
                              ([merge_name] if merge_enabled else [])},
                   "background": bgname},
        "channels": [{"name": n, "color": color_hex[n],
                      "display_range": ranges[n]} for n in chan_names],
        "merge": {"enabled": merge_enabled, "name": merge_name,
                  "rule": "additive"},
        "samples": [],
    }
    for r, s in enumerate(samples):
        m = s["meta"]
        entry = {
            "id": s["id"], "source_file": s["file"],
            "image": {"width_px": s["w"], "height_px": s["h"],
                      "bit_depth": m["bit_depth"],
                      "physical_pixel_size": {"x": m["pixel_size_x_um"],
                                              "y": m["pixel_size_y_um"],
                                              "unit": "um"},
                      "metadata_source": m["source"]},
            "panels": [{"role": p["role"], "channel": p["channel"],
                        "page": p["page"],
                        "width_px": p["width"], "height_px": p["height"],
                        "display_range": (ranges[p["channel"]]
                                          if p["role"] == "channel" else None),
                        "color": (color_hex[p["channel"]]
                                  if p["role"] == "channel" else None)}
                       for p in s["panels"]],
            "scale_bar": {"requested_length": s["scale_bar"]["requested_um"],
                          "actual_length": s["scale_bar"]["actual_um"],
                          "unit": "um",
                          "length_px": s["scale_bar"]["length_px"],
                          "pixel_size_um": m["pixel_size_x_um"],
                          "on_panel": s["panels"][bar_panel_index]["channel"],
                          "label": s["scale_bar"]["raster"]["label"],
                          "raster_rect": s["scale_bar"]["raster"]},
        }
        info["samples"].append(entry)
    info["consistency"] = {"display_range_per_channel_uniform": True,
                           "full_field_of_view": True,
                           "aspect_ratio_preserved": True}

    # ---- result.json (platform-uniform + gain comparison block)
    result = {
        "status": "success",
        "challenge": CHALLENGE,
        "tool": {"name": "make_figure.py", "version": VERSION,
                 "skill": SKILL_NAME},
        "input_dir": os.path.abspath(input_dir),
        "output_dir": os.path.abspath(output_dir),
        "outputs": {"figure_svg": "figure.svg", "figure_pdf": "figure.pdf",
                    "figure_png": "figure.png",
                    "figure_info": "figure_info.json"},
        "summary": {"samples": len(samples), "channels": len(chan_names),
                    "merge": merge_enabled, "panels": len(samples) * n_cols,
                    "dpi": DPI},
        "gain": {
            "comparison": "basic agent (no skill) vs this skill; same input, "
                          "same permissions (pure stdlib, offline)",
            "command": "python3 bench/compare_gain.py <case_input_dir> "
                       "<baseline_out_dir> <skill_out_dir> <result_json_out>",
            "baseline_agent": {"passed_checks": None, "total_checks": None},
            "this_skill": {"passed_checks": None, "total_checks": None},
            "gain": None,
            "note": "filled by bench/compare_gain.py; checks counted by "
                    "tools/validate_figure.py",
        },
    }

    # ---- write outputs
    try:
        os.makedirs(output_dir, exist_ok=True)
        def w(name, data, binary=False):
            mode = "wb" if binary else "w"
            kw = {} if binary else {"encoding": "utf-8"}
            with open(os.path.join(output_dir, name), mode, **kw) as fh:
                fh.write(data)
        w("figure.svg", svg_data)
        w("figure.pdf", pdf_data, binary=True)
        w("figure.png", png_data, binary=True)
        w("figure_info.json", json.dumps(info, indent=2, ensure_ascii=False))
        w("result.json", json.dumps(result, indent=2, ensure_ascii=False))
    except OSError as exc:
        die("cannot write outputs to %s: %s" % (output_dir, exc), 7)
    return result

def main(argv):
    if len(argv) != 3:
        sys.stderr.write("usage: make_figure.py <input_dir> <output_dir>\n")
        return 2
    try:
        build(argv[1], argv[2])
    except FigError as exc:
        sys.stderr.write("error[%d]: %s\n" % (exc.code, exc))
        return exc.code
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
