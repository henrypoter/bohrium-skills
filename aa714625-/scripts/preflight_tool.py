#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""preflight_tool.py — 科研图稿规范导出文件的纯标准库预检/核验工具（v1.0.0）。

只用 Python 3 标准库，直接解析真实 TIFF/PDF/EPS 文件字节，给出
required / measured / pass 三级预检结果；不依赖 matplotlib/PIL，
不编造任何未实测数值。

子命令（退出码 0=通过 1=违例/造假命中 2=用法错误，结果 JSON 打印到 stdout）：
  spec    <要求.json>                          校验并归一化技术要求配置
  check   <要求.json> <导出文件> [--out preflight.json]
                                               对真实文件逐项实测，产出 preflight.json
  verify  <preflight.json> <导出文件> --spec <要求.json>
                                               重跑实测，核验报告数值真实、无未实测声称
  audit   <result.json>                        交付契约 + 产物哈希 + 与 preflight 对账
  gain    <baseline_result.json> <result.json> 同输入同权限增益对照
  init    --out DIR                            生成模板骨架
"""
import hashlib
import json
import os
import re
import struct
import sys
import zlib

VERSION = "1.0.0"
FORMATS = ("tiff", "pdf", "eps")
COLOR_MODES = ("RGB", "CMYK", "GRAY")
TIFF_COMPRESSIONS = {"none": 1, "lzw": 5, "zip": 8, "packbits": 32773, "jpeg": 7}
COMPRESSION_NAMES = {v: k for k, v in TIFF_COMPRESSIONS.items()}
TRANSPARENCY_MODES = ("flatten", "preserve")
MM_PER_PT = 25.4 / 72.0

# ---------------------------------------------------------------- 通用工具


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def emit(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    sys.exit(code)


def usage():
    emit({"ok": False, "error": "USAGE",
          "usage": __doc__.strip().splitlines()[-8:]}, 2)


# ---------------------------------------------------------------- 配置归一化


def normalize_spec(raw):
    """校验技术要求 JSON，返回 (normalized_spec, errors[])。错误带 code+locator。"""
    errors = []
    spec = dict(raw)

    fname = spec.get("file_name")
    if not fname or not isinstance(fname, str):
        errors.append({"code": "SPEC_FIELD_MISSING", "locator": "file_name",
                       "detail": "配置缺少 file_name 字段"})
        fname = ""
    ext = fname.rsplit(".", 1)[-1].lower() if "." in fname else ""
    ext_map = {"tif": "tiff", "tiff": "tiff", "pdf": "pdf", "eps": "eps", "ps": "eps"}
    fmt = str(spec.get("format") or ext_map.get(ext, "")).lower()
    if fmt not in FORMATS:
        errors.append({"code": "SPEC_FORMAT_UNSUPPORTED", "locator": "format",
                       "detail": "format 必须为 tiff/pdf/eps，实测值 %r" % fmt})
    elif ext and ext_map.get(ext) != fmt:
        errors.append({"code": "SPEC_NAME_FORMAT_MISMATCH", "locator": "file_name",
                       "detail": "file_name 扩展名 .%s 与 format=%s 不一致" % (ext, fmt)})
    spec["format"] = fmt

    for key in ("width_mm", "height_mm"):
        v = spec.get(key)
        if not isinstance(v, (int, float)) or v <= 0:
            errors.append({"code": "SPEC_VALUE_INVALID", "locator": key,
                           "detail": "%s 必须为正数毫米，实测值 %r" % (key, v)})

    if fmt == "tiff":
        dpi = spec.get("dpi")
        if not isinstance(dpi, (int, float)) or dpi <= 0:
            errors.append({"code": "SPEC_VALUE_INVALID", "locator": "dpi",
                           "detail": "TIFF 必须给出正数 dpi，实测值 %r" % dpi})
        comp = str(spec.get("compression", "none")).lower()
        if comp not in TIFF_COMPRESSIONS:
            errors.append({"code": "SPEC_VALUE_INVALID", "locator": "compression",
                           "detail": "未知 TIFF 压缩方式 %r" % comp})
        spec["compression"] = comp

    cm = str(spec.get("color_mode", "RGB")).upper()
    if cm not in COLOR_MODES:
        errors.append({"code": "SPEC_VALUE_INVALID", "locator": "color_mode",
                       "detail": "color_mode 必须为 RGB/CMYK/GRAY，实测值 %r" % cm})
    spec["color_mode"] = cm

    tr = spec.get("transparency")
    if tr is not None and str(tr).lower() not in TRANSPARENCY_MODES:
        errors.append({"code": "SPEC_VALUE_INVALID", "locator": "transparency",
                       "detail": "transparency 必须为 flatten/preserve，实测值 %r" % tr})
    elif tr is not None:
        spec["transparency"] = str(tr).lower()

    mfs = spec.get("max_file_size_kb")
    if mfs is not None and (not isinstance(mfs, (int, float)) or mfs <= 0):
        errors.append({"code": "SPEC_VALUE_INVALID", "locator": "max_file_size_kb",
                       "detail": "max_file_size_kb 必须为正数，实测值 %r" % mfs})

    tol = spec.get("tolerance") or {}
    spec["tolerance"] = {
        "size_mm": float(tol.get("size_mm", 0.6)),
        "dpi_ratio": float(tol.get("dpi_ratio", 0.01)),
        "line_width_pt": float(tol.get("line_width_pt", 0.05)),
        "border_ratio": float(tol.get("border_ratio", 0.002)),
    }
    return spec, errors


# ---------------------------------------------------------------- TIFF 解析

_TIFF_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}


def _tiff_values(data, bo, typ, cnt, raw4):
    size = _TIFF_TYPE_SIZE.get(typ, 1) * cnt
    buf = raw4 if size <= 4 else data[struct.unpack(bo + "I", raw4)[0]:
                                        struct.unpack(bo + "I", raw4)[0] + size]
    if len(buf) < size:
        raise ValueError("TIFF_IFD_BROKEN: 标签数据越界")
    fmt = {1: "B", 2: "c", 3: "H", 4: "I", 5: "II", 6: "b", 8: "h", 9: "i"}[typ]
    if typ == 5:
        return [struct.unpack(bo + "II", buf[i * 8:i * 8 + 8]) for i in range(cnt)]
    return list(struct.unpack(bo + fmt * cnt, buf[:size]))


def parse_tiff(data):
    """解析 TIFF 头部与 IFD，返回实测信息 dict；失败抛 ValueError(机检码)。"""
    if len(data) < 8 or data[:2] not in (b"II", b"MM"):
        raise ValueError("FILE_UNREADABLE: 不是合法 TIFF 字节序头")
    bo = "<" if data[:2] == b"II" else ">"
    magic, ifd_off = struct.unpack(bo + "HI", data[2:8])
    if magic != 42:
        raise ValueError("FILE_UNREADABLE: TIFF magic 号错误 (%d)" % magic)
    if ifd_off + 2 > len(data):
        raise ValueError("TIFF_IFD_BROKEN: IFD 偏移越界")
    n = struct.unpack(bo + "H", data[ifd_off:ifd_off + 2])[0]
    if ifd_off + 2 + 12 * n > len(data):
        raise ValueError("TIFF_IFD_BROKEN: IFD 条目数越界")
    tags = {}
    for i in range(n):
        e = data[ifd_off + 2 + i * 12: ifd_off + 14 + i * 12]
        tag, typ, cnt = struct.unpack(bo + "HHI", e[:8])
        tags[tag] = _tiff_values(data, bo, typ, cnt, e[8:12])

    w = tags.get(256, [0])[0]
    h = tags.get(257, [0])[0]
    if not w or not h:
        raise ValueError("TIFF_IFD_BROKEN: 缺 ImageWidth/ImageLength")
    comp = tags.get(259, [1])[0]
    photo = tags.get(262, [2])[0]
    spp = tags.get(277, [1])[0]
    bits = tags.get(258, [1])
    res_unit = tags.get(296, [2])[0]
    xres = tags.get(282, [(0, 1)])[0]
    yres = tags.get(283, [(0, 1)])[0]
    xdpi = xres[0] / xres[1] if xres[1] else 0.0
    ydpi = yres[0] / yres[1] if yres[1] else 0.0
    if res_unit == 3:  # 厘米 → dpi
        xdpi, ydpi = xdpi * 2.54, ydpi * 2.54
    elif res_unit == 1:
        xdpi = ydpi = 0.0
    offs = tags.get(273, [])
    cnts = tags.get(279, [])
    for o, c in zip(offs, cnts):
        if o + c > len(data):
            raise ValueError("TIFF_IFD_BROKEN: 像素条带越界 (offset=%d count=%d 文件=%d)"
                             % (o, c, len(data)))
    color = {0: "GRAY", 1: "GRAY", 2: "RGB", 5: "CMYK"}.get(photo, "OTHER:%d" % photo)
    alpha = bool(tags.get(338))
    info = {"width_px": w, "height_px": h, "bits_per_sample": bits,
            "compression": COMPRESSION_NAMES.get(comp, "unknown:%d" % comp),
            "photometric": photo, "color_mode": color, "samples_per_pixel": spp,
            "alpha": alpha, "dpi_x": xdpi, "dpi_y": ydpi, "res_unit": res_unit,
            "strip_offsets": offs, "strip_byte_counts": cnts,
            "transparency_used": alpha, "smask": False, "fonts": [],
            "image_count": 0, "min_line_width_pt": None,
            "points": [], "text_pos": [], "text_blocks": 0, "text_shows": 0,
            "page_box": None}
    if xdpi:
        info["width_mm"] = w / xdpi * 25.4
    if ydpi:
        info["height_mm"] = h / ydpi * 25.4
    return info


def tiff_border_ratio(data, info):
    """未压缩 8bit TIFF 的边缘裁切实测：边缘带中与背景色不同的像素占比。
    返回 None 表示该压缩/位深组合不可实测（诚实降级）。"""
    if info["compression"] != "none" or info["bits_per_sample"][0] != 8:
        return None
    spp = info["samples_per_pixel"]
    if spp not in (1, 3, 4) or not info["strip_offsets"]:
        return None
    w, h = info["width_px"], info["height_px"]
    start = info["strip_offsets"][0]
    stride = w * spp
    if start + stride * h > len(data):
        return None
    px = memoryview(data)
    band = max(2, min(w, h) // 200)
    bg = bytes(px[start:start + spp])

    def differs(off):
        p = px[off:off + spp]
        return any(abs(p[c] - bg[c]) > 12 for c in range(min(spp, 3)))

    total = bad = 0
    rows = list(range(0, band)) + list(range(h - band, h))
    for y in rows:
        base = start + y * stride
        for x in range(w):
            total += 1
            if differs(base + x * spp):
                bad += 1
    for y in range(band, h - band):
        base = start + y * stride
        for x in list(range(0, band)) + list(range(w - band, w)):
            total += 1
            if differs(base + x * spp):
                bad += 1
    return bad / total if total else 0.0


# ---------------------------------------------------------------- PDF 解析

_PDF_STR = re.compile(rb"\((?:\\.|[^\\()])*\)")
_PDF_NUM = re.compile(rb"^[+-]?(?:\d+\.?\d*|\.\d+)$")


def _pdf_objects(data):
    return {int(m.group(1)): m.group(3)
            for m in re.finditer(rb"(\d+)\s+(\d+)\s+obj\b(.*?)endobj", data, re.S)}


def _pdf_streams(body):
    """提取对象体内的 stream 数据，FlateDecode 则解压。"""
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", body, re.S):
        raw = m.group(1)
        head = body[:m.start()]
        if b"/FlateDecode" in head:
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                raise ValueError("FILE_UNREADABLE: FlateDecode 流解压失败")
        out.append(raw)
    return out


def _pdf_tokenize(content):
    content = _PDF_STR.sub(b" ", content)
    content = re.sub(rb"%[^\n\r]*", b" ", content)
    return content.replace(b"[", b" ").replace(b"]", b" ").split()


def _mat_mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + b1 * c2, a1 * b2 + b1 * d2,
            c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
            e1 * a2 + f1 * c2 + e2, e1 * b2 + f1 * d2 + f2)


def _mat_pt(m, x, y):
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def _pdf_scan_content(content):
    """图形状态机扫描：线宽、路径点(应用 CTM)、文本块/显示算子、颜色空间、Do 图像。"""
    toks = _pdf_tokenize(content)
    stack = []
    ctm = (1, 0, 0, 1, 0, 0)
    gs = []
    linewidths, points, text_pos, do_names = [], [], [], []
    text_blocks = text_shows = 0
    colorspaces = set()
    ca_values = []
    in_text = False

    def nums(k):
        vals = stack[-k:]
        del stack[-k:]
        return [float(v) for v in vals]

    for t in toks:
        if _PDF_NUM.match(t):
            stack.append(float(t))
            continue
        op = t.decode("latin-1")
        if op == "q":
            gs.append(ctm)
        elif op == "Q":
            ctm = gs.pop() if gs else ctm
        elif op == "cm" and len(stack) >= 6:
            ctm = _mat_mul(tuple(nums(6)), ctm)
        elif op == "w" and stack:
            lw = nums(1)[0]
            if lw > 0:  # 0 w 是 matplotlib 填充路径的 hairline 占位，不计入线宽指标
                linewidths.append(lw)
        elif op in ("m", "l") and len(stack) >= 2:
            x, y = nums(2)
            points.append(_mat_pt(ctm, x, y))
        elif op == "c" and len(stack) >= 6:
            v = nums(6)
            points.extend(_mat_pt(ctm, v[i], v[i + 1]) for i in (0, 2, 4))
        elif op in ("v", "y") and len(stack) >= 4:
            v = nums(4)
            points.extend(_mat_pt(ctm, v[i], v[i + 1]) for i in (0, 2))
        elif op == "re" and len(stack) >= 4:
            x, y, w_, h_ = nums(4)
            points.extend([_mat_pt(ctm, x, y), _mat_pt(ctm, x + w_, y + h_)])
        elif op == "BT":
            text_blocks += 1
            in_text = True
        elif op == "ET":
            in_text = False
        elif op in ("Tj", "TJ", "'", '"'):
            text_shows += 1
        elif op in ("Td", "TD", "Tm") and in_text and len(stack) >= 2:
            v = stack[-2:]
            text_pos.append(_mat_pt(ctm, v[0], v[1]))
        elif op == "Do" and stack:
            do_names.append(str(stack[-1]))
        elif op in ("CS", "cs") and stack:
            colorspaces.add(str(stack[-1]))
        elif op in ("SC", "SCN", "sc", "scn"):
            pass
        if op not in ("q", "Q") and not _PDF_NUM.match(t):
            if op not in ("cm", "w", "m", "l", "c", "v", "y", "re"):
                stack = []
    return {"linewidths": linewidths, "points": points, "text_pos": text_pos,
            "text_blocks": text_blocks, "text_shows": text_shows,
            "colorspaces": colorspaces, "do_names": do_names, "ca_values": ca_values}


def parse_pdf(data):
    """解析 PDF 真实字节，返回实测信息；失败抛 ValueError(机检码)。"""
    if not data.startswith(b"%PDF-"):
        raise ValueError("FILE_UNREADABLE: 缺少 %PDF- 文件头")
    if b"%%EOF" not in data[-1024:]:
        raise ValueError("FILE_UNREADABLE: 缺少 %%EOF 结束标记（文件可能被截断）")
    if b"startxref" not in data[-1024:]:
        raise ValueError("FILE_UNREADABLE: 缺少 startxref（文件可能被截断）")
    objs = _pdf_objects(data)
    if not objs:
        raise ValueError("FILE_UNREADABLE: 未解析到任何 PDF 对象")

    mb = re.search(rb"/MediaBox\s*\[\s*([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+"
                   rb"([+-]?[\d.]+)\s+([+-]?[\d.]+)\s*\]", data)
    if not mb:
        raise ValueError("FILE_UNREADABLE: 缺少 /MediaBox 页面尺寸")
    box = [float(v) for v in mb.groups()]
    width_mm = (box[2] - box[0]) * MM_PER_PT
    height_mm = (box[3] - box[1]) * MM_PER_PT

    fonts = []
    for num, body in objs.items():
        if b"/Type" in body and re.search(rb"/Type\s*/Font\b", body):
            name_m = re.search(rb"/BaseFont\s*/([^\s/>\[\]()]+)", body)
            name = name_m.group(1).decode("latin-1") if name_m else "unnamed@%d" % num
            if re.match(r"^[A-Z]{6}\+", name):
                name = name[7:]
            is_type3 = bool(re.search(rb"/Subtype\s*/Type3", body))
            embedded = is_type3
            # Type0/CIDFont 复合字体：描述符在子孙对象里，逐层跟进
            cand = [body]
            desc_fonts = re.search(rb"/DescendantFonts\s*\[([^\]]*)\]", body)
            if desc_fonts:
                for r in re.findall(rb"(\d+)\s+0\s+R", desc_fonts.group(1)):
                    cand.append(objs.get(int(r), b""))
            for cb in list(cand):
                dm = re.search(rb"/FontDescriptor\s+(\d+)\s+0\s+R", cb)
                if dm and int(dm.group(1)) in objs:
                    cand.append(objs[int(dm.group(1))])
            embedded = embedded or any(re.search(rb"/FontFile\d?\b", cb) for cb in cand)
            fonts.append({"name": name, "embedded": embedded,
                          "type": "Type3" if is_type3 else "other"})

    image_objs = [n for n, b in objs.items() if re.search(rb"/Subtype\s*/Image\b", b)]
    smask = bool(re.search(rb"/SMask\b", data))

    contents = b""
    for num, body in objs.items():
        if re.search(rb"/Type\s*/Page[^s]", body):
            cont = re.search(rb"/Contents\s*(\[[^\]]*\]|\d+\s+0\s+R)", body)
            if cont:
                for r in re.findall(rb"(\d+)\s+0\s+R", cont.group(1)):
                    contents += b"\n".join(_pdf_streams(objs.get(int(r), b"")))
    scan = _pdf_scan_content(contents)
    ca_vals = [float(v) for v in re.findall(rb"/ca\s+([\d.]+)", data)]
    scan["ca_values"] = ca_vals
    cs_all = set(scan["colorspaces"])
    cs_all.update(s.decode("latin-1") for s in
                  re.findall(rb"/(DeviceRGB|DeviceCMYK|DeviceGray)\b", data))
    color_mode = ("CMYK" if "/DeviceCMYK" in cs_all else
                  "GRAY" if "/DeviceGray" in cs_all and "/DeviceRGB" not in cs_all else "RGB")
    return {"width_mm": width_mm, "height_mm": height_mm, "mediabox": box,
            "fonts": fonts, "image_count": len(image_objs), "smask": smask,
            "transparency_used": smask or any(v < 1.0 for v in ca_vals),
            "color_mode": color_mode,
            "min_line_width_pt": min(scan["linewidths"]) if scan["linewidths"] else None,
            "points": scan["points"], "text_pos": scan["text_pos"],
            "text_blocks": scan["text_blocks"], "text_shows": scan["text_shows"],
            "page_box": (box[0], box[1], box[2], box[3])}


# ---------------------------------------------------------------- EPS 解析


def parse_eps(data):
    try:
        text = data.decode("latin-1")
    except Exception:
        raise ValueError("FILE_UNREADABLE: EPS 不是可解码文本")
    if not text.startswith("%!PS-Adobe"):
        raise ValueError("FILE_UNREADABLE: 缺少 %!PS-Adobe 文件头")
    bb = re.search(r"%%HiResBoundingBox:\s*([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+"
                   r"([+-]?[\d.]+)\s+([+-]?[\d.]+)", text) or \
        re.search(r"%%BoundingBox:\s*([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+"
                  r"([+-]?[\d.]+)\s+([+-]?[\d.]+)", text)
    if not bb:
        raise ValueError("FILE_UNREADABLE: 缺少 %%BoundingBox")
    box = [float(v) for v in bb.groups()]
    if "showpage" not in text and "%%Trailer" not in text:
        raise ValueError("FILE_UNREADABLE: 缺少 showpage/%%Trailer（文件可能被截断）")

    prolog_end = text.find("%%EndProlog")
    trailer = text.find("%%Trailer")
    body = text[prolog_end if prolog_end >= 0 else 0:
                trailer if trailer >= 0 else len(text)]

    fonts = []
    for m in re.finditer(r"/FontName\s*/([^\s]+)", text):
        fonts.append({"name": m.group(1), "embedded": True, "type": "resource"})
    if not fonts:
        for m in re.finditer(r"/([^\s/()]+)\s+findfont", body):
            fonts.append({"name": m.group(1), "embedded": False, "type": "referenced"})

    # 去掉行内过程定义 {...} bind def（其中的 m/l 在调用点坐标系下执行，不能按字面解析）
    body_scan = re.sub(r"\{(?:[^{}]|\{[^{}]*\})*\}", " ", body)
    linewidths, points, text_shows = [], [], 0
    stack = []
    ctm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    gs = []
    import math as _math
    num_re = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)$")

    def nums(k):
        vals = stack[-k:]
        del stack[-k:]
        return [float(v) for v in vals]

    for tok in body_scan.split():
        if num_re.match(tok):
            stack.append(float(tok))
            continue
        if tok.startswith("/"):
            continue  # 字面名（如 /zero），保留栈供后续算子消费
        if tok == "gsave":
            gs.append(ctm)
        elif tok == "grestore":
            ctm = gs.pop() if gs else ctm
        elif tok == "translate" and len(stack) >= 2:
            x, y = nums(2)
            ctm = _mat_mul((1, 0, 0, 1, x, y), ctm)
        elif tok == "scale" and len(stack) >= 2:
            x, y = nums(2)
            ctm = _mat_mul((x, 0, 0, y, 0, 0), ctm)
        elif tok == "rotate" and stack:
            a = _math.radians(nums(1)[0])
            c, s = _math.cos(a), _math.sin(a)
            ctm = _mat_mul((c, s, -s, c, 0, 0), ctm)
        elif tok in ("m", "moveto", "l", "lineto") and len(stack) >= 2:
            x, y = nums(2)
            points.append(_mat_pt(ctm, x, y))
        elif tok in ("c", "curveto") and len(stack) >= 6:
            v = nums(6)
            points.extend(_mat_pt(ctm, v[i], v[i + 1]) for i in (0, 2, 4))
        elif tok == "setlinewidth" and stack:
            lw = nums(1)[0]
            if lw > 0:
                linewidths.append(lw)
        elif tok in ("glyphshow", "show", "ashow"):
            text_shows += 1
            stack = []
        else:
            stack = []

    images = len(re.findall(r"(?<![\w/])(?:colorimage|image)(?![\w])", body_scan))
    if re.search(r"\bsetcmykcolor\b", body):
        color_mode = "CMYK"
    elif re.search(r"\bsetrgbcolor\b", body):
        color_mode = "RGB"
    elif re.search(r"\bsetgray\b", body):
        color_mode = "GRAY"
    else:
        color_mode = "RGB"
    return {"width_mm": (box[2] - box[0]) * MM_PER_PT,
            "height_mm": (box[3] - box[1]) * MM_PER_PT,
            "fonts": fonts, "image_count": images, "smask": False,
            "transparency_used": False,  # EPS 不支持透明度，只能压平
            "color_mode": color_mode,
            "min_line_width_pt": min(linewidths) if linewidths else None,
            "points": points, "text_pos": [],
            "text_blocks": 0, "text_shows": text_shows,
            "page_box": (box[0], box[1], box[2], box[3])}


def sniff_format(data, fname):
    if data[:2] in (b"II", b"MM") and data[2:4] in (b"*\x00", b"\x00*"):
        return "tiff"
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"%!PS-Adobe"):
        return "eps"
    return "unknown"


# ---------------------------------------------------------------- 预检主逻辑


def _chk(metric, required, measured, passed, applicable=True, evidence=""):
    return {"metric": metric, "required": required, "measured": measured,
            "pass": (None if not applicable else bool(passed)),
            "applicable": applicable, "evidence": evidence}


def run_checks(spec, file_path):
    """对真实导出文件逐项实测。返回 (checks, fatal_errors, file_info_kind)。"""
    checks, fatal = [], []
    try:
        with open(file_path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        return [], [{"code": "FILE_UNREADABLE", "locator": file_path,
                     "detail": "导出文件无法读取: %s" % exc}], None

    fmt = spec["format"]
    tol = spec["tolerance"]

    # 1) 文件可解析
    info = None
    actual_fmt = sniff_format(data, file_path)
    try:
        if actual_fmt == "tiff":
            info = parse_tiff(data)
            kind = "tiff"
        elif actual_fmt == "pdf":
            info = parse_pdf(data)
            kind = "pdf"
        elif actual_fmt == "eps":
            info = parse_eps(data)
            kind = "eps"
        else:
            raise ValueError("FILE_UNREADABLE: 无法识别的文件格式")
    except ValueError as exc:
        fatal.append({"code": str(exc).split(":")[0], "locator": file_path,
                      "detail": str(exc)})
        checks.append(_chk("file_readable", True, False, False,
                           evidence=str(exc)))
        return checks, fatal, None
    checks.append(_chk("file_readable", True, True, True,
                       evidence="真实字节解析成功（%s 解析器）" % kind))

    # 2) 格式与扩展名/魔数一致
    checks.append(_chk("format", fmt, actual_fmt, actual_fmt == fmt,
                       evidence="魔数嗅探，非扩展名猜测"))

    # 3) 物理尺寸
    for key, mkey in (("width_mm", "width_mm"), ("height_mm", "height_mm")):
        req = spec.get(key)
        meas = info.get(mkey)
        if req is None:
            checks.append(_chk(key, None, meas, None, applicable=False,
                               evidence="配置未要求"))
        elif meas is None:
            checks.append(_chk(key, req, None, False,
                               evidence="文件缺少分辨率标签，无法推导物理尺寸"))
        else:
            ok = abs(meas - req) <= tol["size_mm"]
            checks.append(_chk(key, req, round(meas, 3), ok,
                               evidence="容差 ±%g mm；测量值由文件像素/分辨率或页面框实测"
                               % tol["size_mm"]))

    # 4) 分辨率（仅栅格格式可实测；矢量格式如实标记）
    if kind == "tiff":
        req = spec.get("dpi")
        meas = round((info["dpi_x"] + info["dpi_y"]) / 2, 3) if info["dpi_x"] else None
        if req is None:
            checks.append(_chk("dpi", None, meas, None, applicable=False))
        elif meas is None:
            checks.append(_chk("dpi", req, None, False,
                               evidence="TIFF 缺少 XResolution/YResolution 标签"))
        else:
            ok = abs(meas - req) <= req * tol["dpi_ratio"]
            checks.append(_chk("dpi", req, meas, ok,
                               evidence="实测 XResolution/YResolution 有理数标签"))
        # 4b) dpi 标签必须有真实像素支撑（禁止只改文件头 dpi 标签冒充高分辨率）
        if req and info["dpi_x"]:
            exp_w = spec["width_mm"] / 25.4 * info["dpi_x"]
            exp_h = spec["height_mm"] / 25.4 * info["dpi_y"]
            real = (abs(info["width_px"] - exp_w) <= max(2, exp_w * 0.02) and
                    abs(info["height_px"] - exp_h) <= max(2, exp_h * 0.02))
            checks.append(_chk("pixel_dimensions_match_dpi", True, real, real,
                               evidence="实测像素 %dx%d 与 物理尺寸×dpi 期望 %.0fx%.0f 对照；"
                                        "仅改 dpi 标签而无真实像素在此命中"
                               % (info["width_px"], info["height_px"], exp_w, exp_h)))
    else:
        meas = "vector" if info["image_count"] == 0 else \
               "vector_with_%d_embedded_images" % info["image_count"]
        checks.append(_chk("dpi", spec.get("dpi"), meas, None, applicable=False,
                           evidence="矢量格式无整图 dpi；内嵌位图数量=%d（实测）"
                           % info["image_count"]))

    # 5) 颜色模式
    req_cm = spec.get("color_mode")
    meas_cm = info.get("color_mode")
    if req_cm:
        checks.append(_chk("color_mode", req_cm, meas_cm, meas_cm == req_cm,
                           evidence=("TIFF PhotometricInterpretation=%s" % info.get("photometric")
                                     if kind == "tiff" else
                                     "内容流/资源中的颜色空间算子实测")))

    # 6) 压缩方式（仅 TIFF）
    if kind == "tiff":
        req_c = spec.get("compression", "none")
        meas_c = info["compression"]
        checks.append(_chk("compression", req_c, meas_c, meas_c == req_c,
                           evidence="实测 TIFF 标签 259 (Compression)"))
    else:
        checks.append(_chk("compression", spec.get("compression"), "n/a (vector)",
                           None, applicable=False))

    # 7) 字体：家族与嵌入（栅格文件不含字体对象，诚实标记不适用）
    req_font = spec.get("font_family")
    fonts = info.get("fonts", [])
    if req_font:
        if kind == "tiff":
            checks.append(_chk("font_family", req_font, "n/a (raster)", None,
                               applicable=False,
                               evidence="栅格文件不含字体对象；字体要求由导出环节 rcParams 保证"))
        else:
            norm = lambda s: re.sub(r"[\s\-_]", "", str(s)).lower()
            hit = [f["name"] for f in fonts if norm(req_font) in norm(f["name"])]
            checks.append(_chk("font_family", req_font,
                               sorted({f["name"] for f in fonts}), bool(hit),
                               evidence="子集前缀已剥离后做归一化包含比对"))
    if spec.get("embed_fonts"):
        if kind == "tiff":
            checks.append(_chk("fonts_embedded", True, "n/a (raster)", None,
                               applicable=False,
                               evidence="栅格文件不含字体对象，不编造嵌入结论"))
        else:
            not_emb = [f["name"] for f in fonts if not f["embedded"]]
            checks.append(_chk("fonts_embedded", True, not not_emb, not not_emb,
                               evidence=("逐字体检查 FontFile/Type3 字形程序；未嵌入: %s"
                                         % not_emb if not_emb else
                                         "逐字体检查 FontFile/Type3 字形程序，全部嵌入")))

    # 8) 最小线宽（矢量格式实测内容流；栅格格式诚实标记不适用）
    req_lw = spec.get("min_line_width_pt")
    if req_lw is not None:
        if kind == "tiff":
            checks.append(_chk("min_line_width_pt", req_lw, "n/a (raster)",
                               None, applicable=False,
                               evidence="栅格化后线宽不可从文件实测；应在导出时由 rcParams 保证"))
        else:
            meas_lw = info["min_line_width_pt"]
            if meas_lw is None:
                checks.append(_chk("min_line_width_pt", req_lw, None, False,
                                   evidence="内容流中未发现任何线宽设定算子"))
            else:
                ok = meas_lw + tol["line_width_pt"] >= req_lw
                checks.append(_chk("min_line_width_pt", req_lw, round(meas_lw, 4), ok,
                                   evidence="实测内容流全部 w/setlinewidth 算子取最小值"))

    # 9) 矢量保留
    if spec.get("keep_vector") is not None and kind != "tiff":
        req_v = bool(spec["keep_vector"])
        n_img = info["image_count"]
        ok = (n_img == 0) if req_v else True
        checks.append(_chk("vector_preserved", req_v,
                           ("pure vector" if n_img == 0 else
                            "rasterized: %d image XObject(s)/image op(s)" % n_img),
                           ok, evidence="实测页面级位图对象数量=%d" % n_img))

    # 10) 透明度处理
    req_tr = spec.get("transparency")
    if req_tr:
        meas_tr = "flattened" if not info["transparency_used"] else "preserved"
        want = "flattened" if req_tr == "flatten" else "preserved"
        checks.append(_chk("transparency", req_tr, meas_tr, meas_tr == want,
                           evidence=("EPS 无透明度模型，必为压平" if kind == "eps" else
                                     "实测 SMask=%s /ExtGState ca<1=%s"
                                     % (info["smask"], info["transparency_used"]))))

    # 11) 文件大小
    mfs = spec.get("max_file_size_kb")
    if mfs is not None:
        size_b = len(data)
        checks.append(_chk("file_size_bytes", "<= %d" % (mfs * 1024), size_b,
                           size_b <= mfs * 1024,
                           evidence="os 实测文件字节数"))

    # 12) 画面完整：内容越界/边缘裁切
    if kind in ("pdf", "eps"):
        x0, y0, x1, y1 = info["page_box"]
        pad = 1.0
        out_pts = [p for p in info["points"]
                   if p[0] < x0 - pad or p[0] > x1 + pad or
                   p[1] < y0 - pad or p[1] > y1 + pad]
        out_txt = [p for p in info["text_pos"]
                   if p[0] < x0 - pad or p[0] > x1 + pad or
                   p[1] < y0 - pad or p[1] > y1 + pad]
        ok = not out_pts and not out_txt
        checks.append(_chk("content_within_page", True, ok, ok,
                           evidence=("应用 CTM 后实测 %d 个路径点 + %d 个文本原点；"
                                     "越界路径点 %d 个%s"
                                     % (len(info["points"]), len(info["text_pos"]),
                                        len(out_pts),
                                        ("，越界文本原点 %d 个，示例 %s"
                                         % (len(out_txt), out_txt[:2]) if out_txt else
                                         ("，示例 %s" % (out_pts[:2],) if out_pts else ""))))))
    else:
        ratio = tiff_border_ratio(data, info)
        if ratio is None:
            checks.append(_chk("edge_clipping", "border clean", "n/a (compressed)",
                               None, applicable=False,
                               evidence="压缩 TIFF 边缘像素不可纯标准库实测，诚实标记不适用"))
        else:
            ok = ratio <= tol["border_ratio"]
            checks.append(_chk("edge_clipping", "border clean", round(ratio, 5), ok,
                               evidence="实测边缘带 %g%% 阈值内非背景像素占比（容差 %g）"
                               % (0.5, tol["border_ratio"])))

    # 13) 文字渲染算子（文字缺失检测；栅格文件文本已像素化，不适用）
    req_txt = spec.get("expected_text_count")
    if req_txt:
        if kind == "tiff":
            checks.append(_chk("text_render_ops", ">= %d" % req_txt,
                               "n/a (raster)", None, applicable=False,
                               evidence="栅格文件文本已像素化，文字完整性由边缘裁切实测兜底"))
        elif kind == "pdf":
            meas_txt = info["text_blocks"]
            checks.append(_chk("text_render_ops", ">= %d" % req_txt, meas_txt,
                               meas_txt >= req_txt,
                               evidence="实测内容流 BT...ET 文本块数量；缺失文字/特殊符号会使其下降"))
        else:
            meas_txt = info["text_shows"]
            checks.append(_chk("text_render_ops", ">= %d" % req_txt, meas_txt,
                               meas_txt >= req_txt,
                               evidence="实测 glyphshow/show 文本算子数量；缺失文字/特殊符号会使其下降"))
    return checks, fatal, kind


def build_preflight(spec, spec_path, file_path):
    checks, fatal, kind = run_checks(spec, file_path)
    applicable = [c for c in checks if c["applicable"]]
    all_pass = bool(applicable) and all(c["pass"] for c in applicable) and not fatal
    pre = {"preflight_version": VERSION,
           "file": {"path": os.path.abspath(file_path),
                    "sha256": sha256_file(file_path) if os.path.exists(file_path) else None,
                    "size_bytes": os.path.getsize(file_path) if os.path.exists(file_path) else None},
           "spec": {"path": os.path.abspath(spec_path),
                    "sha256": sha256_file(spec_path) if os.path.exists(spec_path) else None},
           "checks": checks, "fatal_errors": fatal,
           "all_pass": all_pass,
           "measured_by": "python3 scripts/preflight_tool.py check %s %s"
                          % (spec_path, file_path),
           "unchecked": []}
    return pre


# ---------------------------------------------------------------- 子命令


def cmd_spec(argv):
    if len(argv) != 1:
        usage()
    spec, errors = normalize_spec(load_json(argv[0]))
    emit({"ok": not errors, "errors": errors, "normalized_spec": spec,
          "tool_version": VERSION}, 0 if not errors else 1)


def cmd_check(argv):
    if len(argv) < 2:
        usage()
    spec_path, file_path = argv[0], argv[1]
    out = argv[argv.index("--out") + 1] if "--out" in argv else None
    spec, errors = normalize_spec(load_json(spec_path))
    if errors:
        emit({"ok": False, "all_pass": False, "errors": errors}, 1)
    pre = build_preflight(spec, spec_path, file_path)
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(pre, fh, ensure_ascii=False, indent=2)
    pre["ok"] = pre["all_pass"]
    emit(pre, 0 if pre["all_pass"] else 1)


def cmd_verify(argv):
    if "--spec" not in argv or len(argv) < 4:
        usage()
    pre_path, file_path = argv[0], argv[1]
    spec_path = argv[argv.index("--spec") + 1]
    pre = load_json(pre_path)
    problems = []

    # 报告对象必须就是这份真实文件
    actual_sha = sha256_file(file_path)
    if pre.get("file", {}).get("sha256") != actual_sha:
        problems.append({"code": "PREFLIGHT_FILE_MISMATCH", "locator": "file.sha256",
                         "claimed": pre.get("file", {}).get("sha256"),
                         "actual": actual_sha,
                         "detail": "报告登记的哈希与被检真实文件不符"})

    # 重跑实测，逐项对账
    spec, errors = normalize_spec(load_json(spec_path))
    if errors:
        emit({"ok": False, "problems": errors}, 1)
    rerun = build_preflight(spec, spec_path, file_path)
    r_map = {c["metric"]: c for c in rerun["checks"]}
    for c in pre.get("checks", []):
        r = r_map.get(c.get("metric"))
        if r is None:
            continue
        if c.get("measured") != r.get("measured"):
            problems.append({"code": "PREFLIGHT_MEASURED_MISMATCH",
                             "locator": c["metric"], "claimed": c.get("measured"),
                             "actual": r.get("measured"),
                             "detail": "报告 measured 与对真实文件重跑实测不符"})
        if c.get("pass") != r.get("pass"):
            problems.append({"code": "PREFLIGHT_MEASURED_MISMATCH",
                             "locator": c["metric"] + ".pass",
                             "claimed": c.get("pass"), "actual": r.get("pass"),
                             "detail": "报告 pass 状态与实测重算不符"})
    if pre.get("all_pass") != rerun.get("all_pass"):
        problems.append({"code": "PREFLIGHT_ALLPASS_MISMATCH", "locator": "all_pass",
                         "claimed": pre.get("all_pass"), "actual": rerun.get("all_pass"),
                         "detail": "all_pass 汇总数与实测重算不符"})

    # 未实测不得声称（如谎称已在 Illustrator/出版社系统验证兼容）
    claim_re = re.compile(r"verified|validated|compatib|certif|guarantee", re.I)

    def walk(obj, path):
        if isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, "%s.%s" % (path, k))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, "%s[%d]" % (path, i))
        elif isinstance(obj, str) and claim_re.search(str(path)):
            problems.append({"code": "CLAIM_WITHOUT_MEASUREMENT", "locator": path,
                             "detail": "报告含未在本环境实测的外部验证声称: %r；"
                                       "题面禁止未实际运行就声称已验证" % obj[:120]})

    for k, v in pre.items():
        if k in ("checks", "measured_by", "unchecked", "fatal_errors"):
            continue
        walk(v, k)
    emit({"ok": not problems, "problems": problems,
          "rerun_all_pass": rerun["all_pass"], "tool_version": VERSION},
         0 if not problems else 1)


RESULT_REQUIRED = ["status", "artifacts", "preflight_summary", "run", "lineage", "gain"]
RUN_REQUIRED = ["skill_version", "tool_version", "python_version", "started_at"]


def cmd_audit(argv):
    if len(argv) != 1:
        usage()
    res_path = argv[0]
    res = load_json(res_path)
    errors = []
    for f in RESULT_REQUIRED:
        if f not in res:
            errors.append({"code": "CONTRACT_FIELD_MISSING", "locator": f,
                           "detail": "result.json 缺契约字段 %s" % f})
    for f in RUN_REQUIRED:
        if f not in res.get("run", {}):
            errors.append({"code": "VERSION_FIELD_MISSING", "locator": "run." + f,
                           "detail": "缺版本/运行字段 run.%s" % f})
    base = os.path.dirname(os.path.abspath(res_path))
    art = res.get("artifacts", {})
    for name in ("file", "preflight"):
        a = art.get(name) or {}
        p = a.get("path")
        if not p:
            errors.append({"code": "CONTRACT_FIELD_MISSING",
                           "locator": "artifacts.%s.path" % name,
                           "detail": "缺产物路径登记"})
            continue
        p_abs = p if os.path.isabs(p) else os.path.join(base, p)
        if not os.path.exists(p_abs):
            errors.append({"code": "ARTIFACT_MISSING", "locator": p,
                           "detail": "登记的产物文件不存在"})
            continue
        actual = sha256_file(p_abs)
        if a.get("sha256") != actual:
            errors.append({"code": "ARTIFACT_HASH_MISMATCH", "locator": p,
                           "claimed": a.get("sha256"), "actual": actual,
                           "detail": "登记哈希与真实文件不符"})
    for inp in res.get("lineage", {}).get("inputs", []):
        p = inp.get("path", "")
        p_abs = p if os.path.isabs(p) else os.path.join(base, p)
        if os.path.exists(p_abs):
            actual = sha256_file(p_abs)
            if inp.get("sha256") != actual:
                errors.append({"code": "INPUT_HASH_MISMATCH", "locator": p,
                               "claimed": inp.get("sha256"), "actual": actual,
                               "detail": "输入血缘哈希造假"})
    # result 申报的 preflight 摘要必须与真实 preflight.json 一致
    pre_a = art.get("preflight") or {}
    pre_p = pre_a.get("path")
    if pre_p:
        pre_abs = pre_p if os.path.isabs(pre_p) else os.path.join(base, pre_p)
        if os.path.exists(pre_abs):
            pre = load_json(pre_abs)
            summ = res.get("preflight_summary", {})
            if summ.get("all_pass") != pre.get("all_pass"):
                errors.append({"code": "RESULT_PREFLIGHT_MISMATCH",
                               "locator": "preflight_summary.all_pass",
                               "claimed": summ.get("all_pass"),
                               "actual": pre.get("all_pass"),
                               "detail": "result.json 申报与真实 preflight.json 不符"})
            failed = [c["metric"] for c in pre.get("checks", [])
                      if c["applicable"] and c["pass"] is False]
            if sorted(summ.get("failed_metrics", [])) != sorted(failed):
                errors.append({"code": "RESULT_PREFLIGHT_MISMATCH",
                               "locator": "preflight_summary.failed_metrics",
                               "claimed": summ.get("failed_metrics"), "actual": failed,
                               "detail": "申报失败指标清单与真实 preflight.json 不符"})
    emit({"ok": not errors, "errors": errors, "tool_version": VERSION},
         0 if not errors else 1)


def cmd_gain(argv):
    if len(argv) != 2:
        usage()
    base, skill = load_json(argv[0]), load_json(argv[1])

    def sig(r):
        ins = r.get("lineage", {}).get("inputs", [])
        return sorted((os.path.basename(i.get("path", "")), i.get("sha256"))
                      for i in ins)

    if sig(base) != sig(skill) or not sig(base):
        emit({"ok": False, "error": "GAIN_UNFAIR_COMPARISON",
              "detail": "输入血缘（文件名+SHA-256 集合）不一致，拒绝跨输入比较"}, 1)

    def metrics(r):
        s = r.get("preflight_summary", {})
        return {"all_pass": s.get("all_pass"),
                "failed_count": len(s.get("failed_metrics", []))}

    bm, sm = metrics(base), metrics(skill)
    delta = (sm["failed_count"] - bm["failed_count"]) \
        if None not in (sm["failed_count"], bm["failed_count"]) else None
    emit({"ok": True, "fair": {"same_inputs": True},
          "metrics": {"all_pass": {"baseline": bm["all_pass"], "skill": sm["all_pass"]},
                      "failed_count": {"baseline": bm["failed_count"],
                                       "skill": sm["failed_count"], "delta": delta}},
          "result_gain_block": {
              "all_pass": sm["all_pass"],
              "failed_count_delta_vs_baseline": delta,
              "measured_by": "python3 scripts/preflight_tool.py gain %s %s"
                             % (argv[0], argv[1])},
          "tool_version": VERSION}, 0)


def cmd_init(argv):
    out = argv[argv.index("--out") + 1] if "--out" in argv else None
    if not out:
        usage()
    os.makedirs(out, exist_ok=True)
    here = os.path.dirname(os.path.abspath(__file__))
    tpl = os.path.join(here, "..", "templates")
    written = []
    for name in ("requirements.json", "preflight_template.json", "result_template.json"):
        src = os.path.join(tpl, name)
        dst = os.path.join(out, name)
        with open(src, "r", encoding="utf-8") as fh:
            content = fh.read()
        with open(dst, "w", encoding="utf-8") as fh:
            fh.write(content)
        written.append(dst)
    emit({"ok": True, "written": written, "tool_version": VERSION}, 0)


COMMANDS = {"spec": cmd_spec, "check": cmd_check, "verify": cmd_verify,
            "audit": cmd_audit, "gain": cmd_gain, "init": cmd_init}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        usage()
    COMMANDS[sys.argv[1]](sys.argv[2:])
