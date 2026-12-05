# -*- coding: utf-8 -*-
"""exportkit.py — C5 交付规格命令：矢量可编辑性/一致性/光栅化/矢量生成/导出/预检。

子命令（figkit.py 派发，签名固定 (env, ns)）：
  check vector       cmd_vector_editable  SVG 可编辑矢量稿核验
  check consistency  cmd_consistency      修复后 figure.svg 与重导出 PNG 逐像素一致
  render             cmd_render           确定性 SVG -> PNG（写 pHYs 真实 dpi）
  vector             cmd_vector           CSV + 标定 meta -> 真矢量 figure.svg
  export             cmd_export           SVG -> TIFF/PDF/EPS（不合规即阻断 + 产出预检）
  preflight          cmd_preflight        TIFF/PDF/EPS 逐字节实测（--verify 重跑对账）

铁律落实：
  * 纯标准库 + 内核（lib.img / lib.vecdoc / lib.envelope），无第三方无网络。
  * 一切 measured 值均来自真实文件字节；测不出就 applicable=False 或
    mark_unchecked，绝不编造。
  * 「只改 dpi 标签无真实像素」-> PIXEL_DPI_MISMATCH 必拦。
  * TIFF/PDF/EPS 解析状态机容忍畸形输入；不可解析一律 FigkitError，绝不 traceback。

复用来源（competition-p5 已验证实现，改写为 FigkitError 风格）：
  dec-graphics-q10 preflight_tool.py  TIFF/PDF/EPS 逐字节预检 16 指标框架
  dec-graphics-q9  digitize.py        CSV/meta 标定 + data-* 锚点 SVG 生成
"""
import csv
import json
import math
import os
import re
import struct
import tempfile
import zlib
import xml.etree.ElementTree as ET

try:  # 包内相对导入（正常路径）
    from .envelope import (FigkitError, add_violation, bind_artifact,
                           fail_command, mark_unchecked, read_json,
                           sha256_file)
    from . import img, vecdoc
    from .stat import axis_calibrate
except ImportError:  # 允许独立脚本方式调试
    from envelope import (FigkitError, add_violation, bind_artifact,
                          fail_command, mark_unchecked, read_json,
                          sha256_file)
    import img
    import vecdoc
    from lib.stat import axis_calibrate

FORMATS = ("tiff", "pdf", "eps")
COLOR_MODES = ("RGB", "CMYK", "GRAY")
TIFF_COMPRESSIONS = {"none": 1, "lzw": 5, "zip": 8, "deflate": 8,
                     "packbits": 32773, "jpeg": 7}
COMPRESSION_NAMES = {1: "none", 5: "lzw", 8: "zip", 32773: "packbits", 7: "jpeg"}
TRANSPARENCY_MODES = ("flatten", "preserve")
MM_PER_PT = 25.4 / 72.0
MAX_ART_BYTES = 256 << 20      # 预检文件字节上限
EXPORT_FONT = "Figkit5x7"      # 内置 Type3 点阵字体名（始终嵌入，确定性）


# ================================================================ 参数助手 ==
def _arg(ns, *names):
    for n in names:
        v = getattr(ns, n, None)
        if v not in (None, ""):
            return v
    return None


def _pos(ns, idx):
    paths = getattr(ns, "paths", None) or []
    return paths[idx] if len(paths) > idx else None


def _need_path(path, what, code="INPUT_NOT_FOUND"):
    if not path:
        fail_command("USAGE_ERROR", "缺少 %s 路径参数" % what)
    if not os.path.isfile(path):
        fail_command(code, "%s 不存在: %s" % (what, path), {"path": path})
    return path


def _read_bytes(path, what="artwork", limit=MAX_ART_BYTES):
    try:
        with open(path, "rb") as fh:
            data = fh.read(limit + 1)
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "无法读取 %s 文件 %s: %s"
                     % (what, path, exc), {"path": path})
    if len(data) > limit:
        fail_command("INPUT_TOO_LARGE", "%s 超过 %d 字节上限" % (path, limit),
                     {"path": path})
    return data


# ============================================================ 规格归一化 ====
def normalize_spec(raw):
    """校验技术要求 JSON -> (spec, errors[])。error 带 code+locator+detail。"""
    errors = []
    if not isinstance(raw, dict):
        fail_command("SPEC_INVALID", "技术要求必须是 JSON object，实测 %s"
                     % type(raw).__name__)
    spec = dict(raw)

    fname = spec.get("file_name")
    if fname is not None and not isinstance(fname, str):
        errors.append({"code": "SPEC_VALUE_INVALID", "locator": "file_name",
                       "detail": "file_name 必须是字符串"})
        fname = None
    ext = fname.rsplit(".", 1)[-1].lower() if fname and "." in fname else ""
    ext_map = {"tif": "tiff", "tiff": "tiff", "pdf": "pdf",
               "eps": "eps", "ps": "eps"}
    fmt = str(spec.get("format") or ext_map.get(ext, "") or "").lower()
    if fmt and fmt not in FORMATS:
        errors.append({"code": "SPEC_FORMAT_UNSUPPORTED", "locator": "format",
                       "detail": "format 必须为 tiff/pdf/eps，实测 %r" % fmt})
        fmt = None
    if fmt and ext and ext_map.get(ext) != fmt:
        errors.append({"code": "SPEC_NAME_FORMAT_MISMATCH",
                       "locator": "file_name",
                       "detail": "扩展名 .%s 与 format=%s 张冠李戴" % (ext, fmt)})
    spec["format"] = fmt or None

    for key in ("width_mm", "height_mm", "dpi", "min_line_width_pt",
                "expected_text_count"):
        v = spec.get(key)
        if v is not None and (not isinstance(v, (int, float))
                              or isinstance(v, bool) or v <= 0):
            errors.append({"code": "SPEC_VALUE_INVALID", "locator": key,
                           "detail": "%s 必须为正数，实测 %r" % (key, v)})
            spec[key] = None

    comp = spec.get("compression")
    if comp is not None:
        comp = str(comp).lower()
        if comp not in TIFF_COMPRESSIONS:
            errors.append({"code": "SPEC_VALUE_INVALID", "locator": "compression",
                           "detail": "未知 TIFF 压缩 %r" % comp})
            comp = None
        spec["compression"] = comp

    cm = spec.get("color_mode")
    if cm is not None:
        cm = str(cm).upper()
        if cm not in COLOR_MODES:
            errors.append({"code": "SPEC_VALUE_INVALID", "locator": "color_mode",
                           "detail": "color_mode 必须为 RGB/CMYK/GRAY，实测 %r" % cm})
            cm = None
        spec["color_mode"] = cm

    tr = spec.get("transparency")
    if tr is not None:
        tr = str(tr).lower()
        if tr not in TRANSPARENCY_MODES:
            errors.append({"code": "SPEC_VALUE_INVALID", "locator": "transparency",
                           "detail": "transparency 必须为 flatten/preserve"})
            tr = None
        spec["transparency"] = tr

    mfs = spec.get("max_file_size_kb")
    if mfs is not None and (not isinstance(mfs, (int, float)) or mfs <= 0):
        errors.append({"code": "SPEC_VALUE_INVALID",
                       "locator": "max_file_size_kb",
                       "detail": "max_file_size_kb 必须为正数"})
        spec["max_file_size_kb"] = None

    tol = spec.get("tolerance") if isinstance(spec.get("tolerance"), dict) else {}

    def _tol(key, default):
        v = tol.get(key, default)
        try:
            v = float(v)
            if not math.isfinite(v) or v < 0:
                raise ValueError
            return v
        except (TypeError, ValueError):
            errors.append({"code": "SPEC_VALUE_INVALID",
                           "locator": "tolerance." + key,
                           "detail": "容差必须为非负数值，实测 %r" % (tol.get(key),)})
            return float(default)

    spec["tolerance"] = {
        "size_mm": _tol("size_mm", 0.6),
        "dpi_ratio": _tol("dpi_ratio", 0.01),
        "line_width_pt": _tol("line_width_pt", 0.05),
        "border_ratio": _tol("border_ratio", 0.002),
    }
    return spec, errors


def _load_spec(ns, required):
    """从 --spec/--config 读技术要求；required=True 时缺省即报错。"""
    path = _arg(ns, "spec", "config")
    if not path:
        if required:
            fail_command("SPEC_MISSING", "本命令需要 --spec 技术要求 JSON")
        spec, _ = normalize_spec({})
        return spec, None
    raw = read_json(path)
    spec, errors = normalize_spec(raw)
    if errors:
        fail_command("SPEC_INVALID", "技术要求 %s 有 %d 处错误: %s"
                     % (path, len(errors), errors[0]["detail"]),
                     {"errors": errors})
    return spec, path


# ============================================================ TIFF 实测 ====
_TIFF_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4,
                   10: 8, 11: 4, 12: 8}


def _tiff_values(data, bo, typ, cnt, raw4):
    fmt = {1: "B", 2: "c", 3: "H", 4: "I", 5: "II", 6: "b", 8: "h", 9: "i"}.get(typ)
    if fmt is None:
        return []  # 未识别字段类型：跳过该标签而非崩溃（畸形 TIFF 防御）
    size = _TIFF_TYPE_SIZE.get(typ, 1) * cnt
    if size <= 4:
        buf = raw4
    else:
        (off,) = struct.unpack(bo + "I", raw4)
        if off > len(data):
            fail_command("TIFF_IFD_BROKEN", "标签数据偏移越界 (off=%d)" % off)
        buf = data[off:off + size]
    if len(buf) < size:
        fail_command("TIFF_IFD_BROKEN", "标签数据越界/截断")
    if typ == 5:
        return [struct.unpack(bo + "II", buf[i * 8:i * 8 + 8])
                for i in range(cnt)]
    return list(struct.unpack(bo + fmt * cnt, buf[:size]))


def parse_tiff_info(data):
    """逐字节解析 TIFF 头与 IFD -> 实测信息。畸形 -> FigkitError。"""
    if len(data) < 8 or data[:2] not in (b"II", b"MM"):
        fail_command("FILE_UNREADABLE", "不是合法 TIFF 字节序头")
    bo = "<" if data[:2] == b"II" else ">"
    magic, ifd_off = struct.unpack(bo + "HI", data[2:8])
    if magic != 42:
        fail_command("FILE_UNREADABLE", "TIFF magic 号错误 (%d)" % magic)
    if ifd_off + 2 > len(data):
        fail_command("TIFF_IFD_BROKEN", "IFD 偏移越界（文件可能被截断）")
    (n,) = struct.unpack(bo + "H", data[ifd_off:ifd_off + 2])
    if ifd_off + 2 + 12 * n > len(data):
        fail_command("TIFF_IFD_BROKEN", "IFD 条目数越界（文件可能被截断）")
    tags = {}
    for i in range(n):
        e = data[ifd_off + 2 + i * 12: ifd_off + 14 + i * 12]
        tag, typ, cnt = struct.unpack(bo + "HHI", e[:8])
        tags[tag] = _tiff_values(data, bo, typ, cnt, e[8:12])

    def _first(tag, default):
        vals = tags.get(tag) or []
        return vals[0] if vals else default

    w = int(_first(256, 0) or 0)
    h = int(_first(257, 0) or 0)
    if w <= 0 or h <= 0:
        fail_command("TIFF_IFD_BROKEN", "缺 ImageWidth/ImageLength")
    comp = _first(259, 1)
    photo = _first(262, 2)
    spp = _first(277, 1)
    bits = tags.get(258) or [1]
    res_unit = _first(296, 2)
    xres = _first(282, (0, 1))
    yres = _first(283, (0, 1))
    xdpi = xres[0] / xres[1] if isinstance(xres, tuple) and xres[1] else 0.0
    ydpi = yres[0] / yres[1] if isinstance(yres, tuple) and yres[1] else 0.0
    if res_unit == 3:    # 厘米 → dpi
        xdpi, ydpi = xdpi * 2.54, ydpi * 2.54
    elif res_unit == 1:  # 无单位
        xdpi = ydpi = 0.0
    offs = tags.get(273, [])
    cnts = tags.get(279, [])
    for o, c in zip(offs, cnts):
        if o + c > len(data):
            fail_command("TIFF_IFD_BROKEN",
                         "像素条带越界 (offset=%d count=%d 文件=%d，可能截断)"
                         % (o, c, len(data)))
    color = {0: "GRAY", 1: "GRAY", 2: "RGB", 5: "CMYK"}.get(
        photo, "OTHER:%d" % photo)
    info = {"width_px": w, "height_px": h, "bits_per_sample": bits,
            "compression": COMPRESSION_NAMES.get(comp, "unknown:%d" % comp),
            "photometric": photo, "color_mode": color, "samples_per_pixel": spp,
            "alpha": bool(tags.get(338)), "dpi_x": xdpi, "dpi_y": ydpi,
            "res_unit": res_unit,
            "transparency_used": bool(tags.get(338)), "smask": False,
            "fonts": [], "image_count": 0, "min_line_width_pt": None,
            "points": [], "text_pos": [], "text_blocks": 0, "text_shows": 0,
            "page_box": None, "parse_warnings": []}
    if xdpi:
        info["width_mm"] = w / xdpi * 25.4
    if ydpi:
        info["height_mm"] = h / ydpi * 25.4
    return info


def tiff_edge_ratio(path):
    """解码 TIFF（内核支持 none/packbits/lzw/deflate）实测边缘带非背景像素占比。

    返回 None 表示不可实测（诚实降级），绝不编造。"""
    try:
        im = img.decode_tiff(path)
    except FigkitError:
        return None
    w, h = im.w, im.h
    ch = {"L": 1, "RGB": 3, "RGBA": 4}[im.mode]
    band = max(2, min(w, h) // 200)
    bg = im.get_pixel(0, 0)[:3]

    def differs(x, y):
        p = im.get_pixel(x, y)
        return any(abs(p[c] - bg[c]) > 12 for c in range(min(ch, 3)))

    total = bad = 0
    for y in list(range(band)) + list(range(h - band, h)):
        for x in range(w):
            total += 1
            bad += 1 if differs(x, y) else 0
    for y in range(band, h - band):
        for x in list(range(band)) + list(range(w - band, w)):
            total += 1
            bad += 1 if differs(x, y) else 0
    return bad / total if total else 0.0


# ============================================================= PDF 实测 ====
_PDF_STR = re.compile(rb"\((?:\\.|[^\\()])*\)")
_PDF_NUM = re.compile(rb"^[+-]?(?:\d+\.?\d*|\.\d+)$")


def _pdf_objects(data):
    return {int(m.group(1)): m.group(3)
            for m in re.finditer(rb"(\d+)\s+(\d+)\s+obj\b(.*?)endobj", data, re.S)}


def _pdf_streams(body, warnings):
    """提取对象体内 stream 数据，FlateDecode 则解压；坏流跳过并留痕，不崩。"""
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", body, re.S):
        raw = m.group(1)
        head = body[:m.start()]
        if b"/FlateDecode" in head:
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                warnings.append("FlateDecode 流解压失败，已跳过该流（可能截断）")
                continue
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
    """图形状态机扫描：线宽/路径点(应用 CTM)/文本块/颜色空间/Do 图像。"""
    toks = _pdf_tokenize(content)
    stack = []
    ctm = (1, 0, 0, 1, 0, 0)
    gs = []
    linewidths, points, text_pos = [], [], []
    text_blocks = text_shows = 0
    colorspaces = set()

    def nums(k):
        vals = stack[-k:]
        del stack[-k:]
        return [float(v) for v in vals]

    last_name = [None]
    for t in toks:
        if _PDF_NUM.match(t):
            stack.append(float(t))
            continue
        if t.startswith(b"/"):
            last_name[0] = t.decode("latin-1")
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
            if lw > 0:  # 0 w 是填充路径 hairline 占位，不计入线宽指标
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
        elif op in ("Tj", "TJ", "'", '"'):
            text_shows += 1
        elif op in ("Td", "TD", "Tm") and len(stack) >= 2:
            v = stack[-2:]
            text_pos.append(_mat_pt(ctm, v[0], v[1]))
        elif op in ("CS", "cs"):
            if last_name[0]:
                colorspaces.add(last_name[0])
        if op not in ("q", "Q", "BT", "ET") and not _PDF_NUM.match(t):
            if op not in ("cm", "w", "m", "l", "c", "v", "y", "re"):
                stack = []
    return {"linewidths": linewidths, "points": points, "text_pos": text_pos,
            "text_blocks": text_blocks, "text_shows": text_shows,
            "colorspaces": colorspaces}


def parse_pdf_info(data):
    """解析 PDF 真实字节 -> 实测信息。截断/无对象 -> FigkitError。"""
    if not data.startswith(b"%PDF-"):
        fail_command("FILE_UNREADABLE", "缺少 %PDF- 文件头")
    if b"%%EOF" not in data[-1024:]:
        fail_command("FILE_UNREADABLE",
                     "缺少 %%EOF 结束标记（文件可能被截断）")
    if b"startxref" not in data[-1024:]:
        fail_command("FILE_UNREADABLE",
                     "缺少 startxref（文件可能被截断）")
    objs = _pdf_objects(data)
    if not objs:
        fail_command("FILE_UNREADABLE", "未解析到任何 PDF 对象")
    mb = re.search(rb"/MediaBox\s*\[\s*([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+"
                   rb"([+-]?[\d.]+)\s+([+-]?[\d.]+)\s*\]", data)
    if not mb:
        fail_command("FILE_UNREADABLE", "缺少 /MediaBox 页面尺寸")
    box = [float(v) for v in mb.groups()]

    fonts = []
    for num, body in objs.items():
        if b"/Type" in body and re.search(rb"/Type\s*/Font\b", body):
            name_m = re.search(rb"/BaseFont\s*/([^\s/>\[\]()]+)", body)
            name = name_m.group(1).decode("latin-1") if name_m \
                else "unnamed@%d" % num
            if re.match(r"^[A-Z]{6}\+", name):
                name = name[7:]
            is_type3 = bool(re.search(rb"/Subtype\s*/Type3", body))
            embedded = is_type3
            cand = [body]
            desc = re.search(rb"/DescendantFonts\s*\[([^\]]*)\]", body)
            if desc:
                for r in re.findall(rb"(\d+)\s+0\s+R", desc.group(1)):
                    cand.append(objs.get(int(r), b""))
            for cb in list(cand):
                dm = re.search(rb"/FontDescriptor\s+(\d+)\s+0\s+R", cb)
                if dm and int(dm.group(1)) in objs:
                    cand.append(objs[int(dm.group(1))])
            embedded = embedded or any(re.search(rb"/FontFile\d?\b", cb)
                                       for cb in cand)
            fonts.append({"name": name, "embedded": embedded,
                          "type": "Type3" if is_type3 else "other"})

    image_objs = [n for n, b in objs.items()
                  if re.search(rb"/Subtype\s*/Image\b", b)]
    smask = bool(re.search(rb"/SMask\b", data))

    warnings = []
    contents = b""
    for num, body in objs.items():
        if re.search(rb"/Type\s*/Page[^s]", body):
            cont = re.search(rb"/Contents\s*(\[[^\]]*\]|\d+\s+0\s+R)", body)
            if cont:
                for r in re.findall(rb"(\d+)\s+0\s+R", cont.group(1)):
                    streams = _pdf_streams(objs.get(int(r), b""), warnings)
                    contents += b"\n".join(streams)
    scan = _pdf_scan_content(contents)
    ca_vals = [float(v) for v in re.findall(rb"/ca\s+([\d.]+)", data)]
    cs_all = set(scan["colorspaces"])
    cs_all.update("/" + s.decode("latin-1") for s in
                  re.findall(rb"/(DeviceRGB|DeviceCMYK|DeviceGray)\b", data))
    color_mode = ("CMYK" if "/DeviceCMYK" in cs_all else
                  "GRAY" if "/DeviceGray" in cs_all and "/DeviceRGB" not in cs_all
                  else "RGB")
    return {"width_mm": (box[2] - box[0]) * MM_PER_PT,
            "height_mm": (box[3] - box[1]) * MM_PER_PT,
            "mediabox": box, "fonts": fonts, "image_count": len(image_objs),
            "smask": smask,
            "transparency_used": smask or any(v < 1.0 for v in ca_vals),
            "color_mode": color_mode,
            "min_line_width_pt": (min(scan["linewidths"])
                                  if scan["linewidths"] else None),
            "points": scan["points"], "text_pos": scan["text_pos"],
            "text_blocks": scan["text_blocks"], "text_shows": scan["text_shows"],
            "page_box": (box[0], box[1], box[2], box[3]),
            "parse_warnings": warnings}


# ============================================================= EPS 实测 ====
def parse_eps_info(data):
    """解析 EPS 文本 -> 实测信息。缺头/缺 BoundingBox/截断 -> FigkitError。"""
    text = data.decode("latin-1")
    if not text.startswith("%!PS-Adobe"):
        fail_command("FILE_UNREADABLE", "缺少 %!PS-Adobe 文件头")
    bb = re.search(r"%%HiResBoundingBox:\s*([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+"
                   r"([+-]?[\d.]+)\s+([+-]?[\d.]+)", text) or \
        re.search(r"%%BoundingBox:\s*([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+"
                  r"([+-]?[\d.]+)\s+([+-]?[\d.]+)", text)
    if not bb:
        fail_command("FILE_UNREADABLE", "缺少 %%BoundingBox")
    box = [float(v) for v in bb.groups()]
    if "showpage" not in text and "%%Trailer" not in text:
        fail_command("FILE_UNREADABLE",
                     "缺少 showpage/%%Trailer（文件可能被截断）")

    prolog_end = text.find("%%EndProlog")
    trailer = text.find("%%Trailer")
    body = text[prolog_end if prolog_end >= 0 else 0:
                trailer if trailer >= 0 else len(text)]

    fonts = []
    for m in re.finditer(r"/FontName\s*/([^\s]+)", text):
        fonts.append({"name": m.group(1), "embedded": True, "type": "resource"})
    if not fonts:
        for m in re.finditer(r"/([^\s/()]+)\s+findfont", body):
            fonts.append({"name": m.group(1), "embedded": False,
                          "type": "referenced"})

    # 去掉行内过程定义 {...}（其中的 m/l 在调用点坐标系执行，不能按字面解析）
    body_scan = re.sub(r"\{(?:[^{}]|\{[^{}]*\})*\}", " ", body)
    linewidths, points, text_shows = [], [], 0
    stack = []
    ctm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    gs = []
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
            continue  # 字面名，保留栈供后续算子消费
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
            a = math.radians(nums(1)[0])
            c, s = math.cos(a), math.sin(a)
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
            "transparency_used": False,  # EPS 无透明度模型，只能压平
            "color_mode": color_mode,
            "min_line_width_pt": min(linewidths) if linewidths else None,
            "points": points, "text_pos": [],
            "text_blocks": 0, "text_shows": text_shows,
            "page_box": (box[0], box[1], box[2], box[3]),
            "parse_warnings": []}


def sniff_art(data):
    if data[:2] in (b"II", b"MM") and data[2:4] in (b"*\x00", b"\x00*"):
        return "tiff"
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"%!PS-Adobe"):
        return "eps"
    if data[:8] == img.PNG_SIG:
        return "png"
    return "unknown"


def measure_artwork(path):
    """读真实字节并按魔数解析 -> (kind, info, data)。不可解析 -> FigkitError。"""
    data = _read_bytes(path)
    kind = sniff_art(data)
    try:
        if kind == "tiff":
            return kind, parse_tiff_info(data), data
        if kind == "pdf":
            return kind, parse_pdf_info(data), data
        if kind == "eps":
            return kind, parse_eps_info(data), data
        if kind == "png":
            pn = img.read_png_info(path)
            info = {"width_px": pn["width"], "height_px": pn["height"],
                    "dpi_x": pn["dpi_x"] or 0.0, "dpi_y": pn["dpi_y"] or 0.0,
                    "color_mode": {0: "GRAY", 2: "RGB", 3: "RGB", 4: "GRAY",
                                   6: "RGB"}.get(pn["color_type"], "RGB"),
                    "compression": "deflate(png)", "photometric": None,
                    "alpha": pn["color_type"] in (4, 6),
                    "transparency_used": pn["color_type"] in (4, 6),
                    "smask": False, "fonts": [], "image_count": 1,
                    "min_line_width_pt": None, "points": [], "text_pos": [],
                    "text_blocks": 0, "text_shows": 0, "page_box": None,
                    "parse_warnings": []}
            if pn["dpi_x"]:
                info["width_mm"] = pn["width"] / pn["dpi_x"] * 25.4
                info["height_mm"] = pn["height"] / pn["dpi_y"] * 25.4
            return kind, info, data
    except FigkitError:
        raise
    except Exception as exc:  # 任何非预期异常收敛成 FigkitError，绝不 traceback
        raise FigkitError("PARSE_ERROR", "%s 解析内部错误: %s: %s"
                          % (path, type(exc).__name__, str(exc)[:300]),
                          {"path": path})
    fail_command("FILE_UNREADABLE",
                 "%s: 无法识别的文件格式（魔数非 TIFF/PDF/EPS/PNG）" % path,
                 {"path": path})


# ============================================================ 预检主逻辑 ====
def _chk(metric, required, measured, passed, applicable=True, evidence=""):
    return {"metric": metric, "required": required, "measured": measured,
            "pass": (None if not applicable else bool(passed)),
            "applicable": applicable, "evidence": evidence}


# 指标 -> 违例码
METRIC_CODES = {
    "file_readable": "FILE_UNREADABLE",
    "format": "FORMAT_MISMATCH",
    "width_mm": "SIZE_MISMATCH",
    "height_mm": "SIZE_MISMATCH",
    "dpi": "DPI_MISMATCH",
    "pixel_dimensions_match_dpi": "PIXEL_DPI_MISMATCH",
    "color_mode": "COLOR_MODE_MISMATCH",
    "compression": "COMPRESSION_MISMATCH",
    "font_family": "FONT_FAMILY_MISMATCH",
    "fonts_embedded": "FONTS_NOT_EMBEDDED",
    "min_line_width_pt": "LINE_WIDTH_TOO_THIN",
    "vector_preserved": "VECTOR_LOST",
    "transparency": "TRANSPARENCY_MISMATCH",
    "file_size_bytes": "FILE_TOO_LARGE",
    "edge_clipping": "EDGE_CLIPPING",
    "content_within_page": "EDGE_CLIPPING",
    "text_render_ops": "TEXT_MISSING",
}


def run_preflight_checks(spec, path):
    """对真实导出文件逐项实测 -> (checks, kind)。解析失败抛 FigkitError。"""
    data = _read_bytes(path)
    tol = spec["tolerance"]
    actual = sniff_art(data)
    kind, info, _data = measure_artwork(path)
    checks = [_chk("file_readable", True, True, True,
                   evidence="真实字节解析成功（%s 解析器）" % kind)]

    # 1) 格式与要求一致（魔数嗅探，非扩展名猜测）
    req_fmt = spec.get("format")
    if req_fmt:
        checks.append(_chk("format", req_fmt, actual, actual == req_fmt,
                           evidence="魔数嗅探，非扩展名猜测"))
    else:
        checks.append(_chk("format", None, actual, None, applicable=False,
                           evidence="配置未要求格式"))

    # 2) 物理尺寸
    for key in ("width_mm", "height_mm"):
        req = spec.get(key)
        meas = info.get(key)
        if req is None:
            checks.append(_chk(key, None, meas, None, applicable=False,
                               evidence="配置未要求"))
        elif meas is None:
            checks.append(_chk(key, req, None, False,
                               evidence="文件缺少分辨率标签，无法推导物理尺寸"))
        else:
            ok = abs(meas - req) <= tol["size_mm"]
            checks.append(_chk(key, req, round(meas, 3), ok,
                               evidence="容差 ±%g mm；由文件像素/分辨率或页面框实测"
                               % tol["size_mm"]))

    # 3) 分辨率 + dpi 标签必须有真实像素支撑（只改标签冒充高分辨率在此命中）
    if kind in ("tiff", "png"):
        req = spec.get("dpi")
        meas = round((info["dpi_x"] + info["dpi_y"]) / 2, 3) \
            if info.get("dpi_x") else None
        if req is None:
            checks.append(_chk("dpi", None, meas, None, applicable=False))
        elif meas is None:
            checks.append(_chk("dpi", req, None, False,
                               evidence="缺少分辨率标签"))
        else:
            ok = abs(meas - req) <= req * tol["dpi_ratio"]
            checks.append(_chk("dpi", req, meas, ok,
                               evidence="实测分辨率有理数标签"))
        if spec.get("width_mm") and spec.get("height_mm") and info.get("dpi_x"):
            exp_w = spec["width_mm"] / 25.4 * info["dpi_x"]
            exp_h = spec["height_mm"] / 25.4 * info["dpi_y"]
            real = (abs(info["width_px"] - exp_w) <= max(2, exp_w * 0.02)
                    and abs(info["height_px"] - exp_h) <= max(2, exp_h * 0.02))
            checks.append(_chk(
                "pixel_dimensions_match_dpi", True, real, real,
                evidence="实测像素 %dx%d 与 物理尺寸×dpi 期望 %.0fx%.0f 对照；"
                         "仅改 dpi 标签而无真实像素在此命中"
                         % (info["width_px"], info["height_px"], exp_w, exp_h)))
    else:
        n_img = info["image_count"]
        checks.append(_chk("dpi", spec.get("dpi"),
                           "vector" if n_img == 0 else
                           "vector_with_%d_embedded_images" % n_img,
                           None, applicable=False,
                           evidence="矢量格式无整图 dpi；内嵌位图数量=%d（实测）"
                           % n_img))

    # 4) 颜色模式
    req_cm = spec.get("color_mode")
    if req_cm:
        checks.append(_chk("color_mode", req_cm, info.get("color_mode"),
                           info.get("color_mode") == req_cm,
                           evidence=("TIFF PhotometricInterpretation=%s"
                                     % info.get("photometric") if kind == "tiff"
                                     else "内容流/资源中的颜色空间算子实测")))

    # 5) 压缩方式（仅 TIFF 有标签）
    if kind == "tiff":
        req_c = spec.get("compression") or "none"
        meas_c = info["compression"]
        comp_alias = {"deflate": "zip"}  # 同一压缩法的两个俗名
        same = meas_c == req_c or comp_alias.get(req_c) == meas_c
        checks.append(_chk("compression", req_c, meas_c, same,
                           evidence="实测 TIFF 标签 259 (Compression)"))
    else:
        checks.append(_chk("compression", spec.get("compression"),
                           "n/a (%s)" % kind, None, applicable=False))

    # 6) 字体家族与嵌入（栅格文件不含字体对象，诚实标记不适用）
    req_font = spec.get("font_family")
    fonts = info.get("fonts", [])
    if req_font:
        if kind in ("tiff", "png"):
            checks.append(_chk("font_family", req_font, "n/a (raster)", None,
                               applicable=False,
                               evidence="栅格文件不含字体对象"))
        else:
            norm = lambda s: re.sub(r"[\s\-_]", "", str(s)).lower()
            hit = [f["name"] for f in fonts
                   if norm(req_font) in norm(f["name"])]
            if not hit and norm(req_font) == "sansserif":
                # Figkit5x7 是无衬线点阵字体，接受通用族名 sans-serif
                hit = [f["name"] for f in fonts
                       if norm(f["name"]) == norm(EXPORT_FONT)]
            checks.append(_chk("font_family", req_font,
                               sorted({f["name"] for f in fonts}), bool(hit),
                               evidence="子集前缀剥离后归一化包含比对"))
    if spec.get("embed_fonts"):
        if kind in ("tiff", "png"):
            checks.append(_chk("fonts_embedded", True, "n/a (raster)", None,
                               applicable=False,
                               evidence="栅格文件不含字体对象，不编造嵌入结论"))
        else:
            not_emb = [f["name"] for f in fonts if not f["embedded"]]
            checks.append(_chk("fonts_embedded", True, not not_emb, not not_emb,
                               evidence=("逐字体检查 FontFile/Type3 字形程序；"
                                         "未嵌入: %s" % not_emb) if not_emb else
                               "逐字体检查 FontFile/Type3 字形程序，全部嵌入"))

    # 7) 最小线宽（矢量格式实测内容流；栅格不适用）
    req_lw = spec.get("min_line_width_pt")
    if req_lw is not None:
        if kind in ("tiff", "png"):
            checks.append(_chk("min_line_width_pt", req_lw, "n/a (raster)",
                               None, applicable=False,
                               evidence="栅格化后线宽不可从文件实测"))
        else:
            meas_lw = info["min_line_width_pt"]
            if meas_lw is None:
                checks.append(_chk("min_line_width_pt", req_lw, None, False,
                                   evidence="内容流中未发现任何线宽设定算子"))
            else:
                ok = meas_lw + tol["line_width_pt"] >= req_lw
                checks.append(_chk("min_line_width_pt", req_lw,
                                   round(meas_lw, 4), ok,
                                   evidence="实测全部 w/setlinewidth 算子取最小值"))

    # 8) 矢量保留
    if spec.get("keep_vector") is not None and kind in ("pdf", "eps"):
        req_v = bool(spec["keep_vector"])
        n_img = info["image_count"]
        ok = (n_img == 0) if req_v else True
        checks.append(_chk("vector_preserved", req_v,
                           ("pure vector" if n_img == 0 else
                            "rasterized: %d image object(s)" % n_img),
                           ok, evidence="实测页面级位图对象数量=%d" % n_img))

    # 9) 透明度处理
    req_tr = spec.get("transparency")
    if req_tr:
        meas_tr = "flattened" if not info["transparency_used"] else "preserved"
        want = "flattened" if req_tr == "flatten" else "preserved"
        checks.append(_chk("transparency", req_tr, meas_tr, meas_tr == want,
                           evidence=("EPS 无透明度模型，必为压平" if kind == "eps"
                                     else "实测 SMask=%s /ExtGState ca<1=%s"
                                     % (info.get("smask"),
                                        info["transparency_used"]))))

    # 10) 文件大小
    mfs = spec.get("max_file_size_kb")
    if mfs is not None:
        size_b = len(data)
        checks.append(_chk("file_size_bytes", "<= %d" % (mfs * 1024), size_b,
                           size_b <= mfs * 1024,
                           evidence="实测文件字节数"))

    # 11) 画面完整：内容越界 / 边缘裁切
    if kind in ("pdf", "eps"):
        x0, y0, x1, y1 = info["page_box"]
        pad = 1.0
        out_pts = [p for p in info["points"]
                   if p[0] < x0 - pad or p[0] > x1 + pad
                   or p[1] < y0 - pad or p[1] > y1 + pad]
        out_txt = [p for p in info["text_pos"]
                   if p[0] < x0 - pad or p[0] > x1 + pad
                   or p[1] < y0 - pad or p[1] > y1 + pad]
        ok = not out_pts and not out_txt
        checks.append(_chk("content_within_page", True, ok, ok,
                           evidence="应用 CTM 后实测 %d 路径点 + %d 文本原点；"
                                    "越界路径点 %d 个、文本原点 %d 个"
                           % (len(info["points"]), len(info["text_pos"]),
                              len(out_pts), len(out_txt))))
    elif kind == "tiff":
        ratio = tiff_edge_ratio(path)
        if ratio is None:
            checks.append(_chk("edge_clipping", "border clean",
                               "n/a (undecodable)", None, applicable=False,
                               evidence="该压缩/位深组合不可纯标准库实测，诚实降级"))
        else:
            ok = ratio <= tol["border_ratio"]
            checks.append(_chk("edge_clipping", "border clean",
                               round(ratio, 5), ok,
                               evidence="实测边缘带非背景像素占比（容差 %g）"
                               % tol["border_ratio"]))
    elif kind == "png":
        try:
            clip = img.png_edge_clipping(path)
            # 边缘裁切的真实信号是「某边出现纯黑条带」（裁切框/误染黑边）；
            # 纯白边是图稿的正常背景，绝不能判为裁切，否则任何白底图都误报。
            black_sides = clip["black_border_sides"]
            checks.append(_chk("edge_clipping", "no black crop frame",
                               {"white_sides": clip["white_border_sides"],
                                "black_sides": black_sides},
                               not black_sides,
                               evidence="png_edge_clipping 四边 %dpx 边缘带实测；"
                                        "黑边 %s（白边为背景，不计裁切）"
                               % (clip["bands"], black_sides or "无")))
        except FigkitError:
            checks.append(_chk("edge_clipping", "border clean", "n/a", None,
                               applicable=False, evidence="PNG 解码失败，诚实降级"))

    # 12) 文字渲染算子（文字缺失检测）
    req_txt = spec.get("expected_text_count")
    if req_txt:
        if kind in ("tiff", "png"):
            checks.append(_chk("text_render_ops", ">= %d" % req_txt,
                               "n/a (raster)", None, applicable=False,
                               evidence="栅格文件文本已像素化"))
        elif kind == "pdf":
            checks.append(_chk("text_render_ops", ">= %d" % req_txt,
                               info["text_blocks"],
                               info["text_blocks"] >= req_txt,
                               evidence="实测 BT...ET 文本块数量"))
        else:
            checks.append(_chk("text_render_ops", ">= %d" % req_txt,
                               info["text_shows"],
                               info["text_shows"] >= req_txt,
                               evidence="实测 glyphshow/show 文本算子数量"))
    return checks, kind, info


def preflight_report(spec, spec_path, file_path, checks, kind):
    applicable = [c for c in checks if c["applicable"]]
    all_pass = bool(applicable) and all(c["pass"] for c in applicable)
    return {"preflight_version": "1.0.0",
            "file": {"path": os.path.abspath(file_path),
                     "sha256": sha256_file(file_path),
                     "size_bytes": os.path.getsize(file_path)},
            "spec": {"path": os.path.abspath(spec_path) if spec_path else None,
                     "sha256": sha256_file(spec_path) if spec_path else None},
            "checks": checks,
            "failed_metrics": [c["metric"] for c in applicable
                               if c["pass"] is False],
            "all_pass": all_pass,
            "measured_by": "python3 figkit.py preflight --file %s%s"
                           % (file_path,
                              " --spec %s" % spec_path if spec_path else "")}


def _checks_to_env(env, report, target):
    """把预检失败项落成违例，全部指标写入 metrics。"""
    for c in report["checks"]:
        if c["applicable"] and c["pass"] is False:
            code = METRIC_CODES.get(c["metric"], "PREFLIGHT_FAILED")
            add_violation(env, code, target=target,
                          expected=c["required"], actual=c["measured"],
                          metric=c["metric"], evidence=c["evidence"])
    env["metrics"]["preflight"] = {
        "all_pass": report["all_pass"],
        "failed_metrics": report["failed_metrics"],
        "n_checks": len(report["checks"]),
        "checks": report["checks"],
    }


# ------------------------------------------------------------ cmd_preflight
def cmd_preflight(env, ns):
    """逐字节实测 art.(tif|pdf|eps|png)；--verify 时对已有 preflight 重跑对账。"""
    file_path = _need_path(_arg(ns, "file") or _pos(ns, 1) or _pos(ns, 0),
                           "artwork")
    spec, spec_path = _load_spec(ns, required=False)
    if spec.get("format") is None and not spec_path:
        spec["format"] = None  # 无 spec：纯实测模式

    if getattr(ns, "verify", False):
        return _preflight_verify(env, ns, file_path, spec, spec_path)

    checks, kind, _info = run_preflight_checks(spec, file_path)
    report = preflight_report(spec, spec_path, file_path, checks, kind)
    _checks_to_env(env, report, file_path)
    env["metrics"]["format"] = kind
    env["metrics"]["file"] = report["file"]
    # 完整报告随信封携带（--out 时信封会覆写同名文件，报告经此保留）
    env["metrics"]["preflight_report"] = report
    out = _arg(ns, "out")
    if out:
        try:
            with open(out, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(report, ensure_ascii=False, indent=2))
        except OSError as exc:
            fail_command("FILE_UNWRITABLE", "preflight 写出失败 %s: %s"
                         % (out, exc))
        bind_artifact(env, out)
    bind_artifact(env, file_path)
    env["summary"] = ("preflight %s: %s" %
                      (kind, "all pass" if report["all_pass"] else
                       "failed: %s" % ",".join(report["failed_metrics"])))
    if not report["all_pass"]:
        env["next_actions"] += [
            "按 violations 逐项修复导出参数后重新导出（不要用文本编辑器改文件头"
            "冒充合规，pixel_dimensions_match_dpi 会再次命中）",
            "修复后重跑: python3 figkit.py preflight --file %s%s" %
            (file_path, " --spec %s" % spec_path if spec_path else ""),
            "若某项 measured 为 n/a（applicable=false），人工在目标排版软件中"
            "核实并在 result.json.limits 声明该项未实测",
        ]


_CLAIM_KEY_RE = re.compile(r"verified|validated|compatib|certif|guarantee", re.I)
_CLAIM_VAL_RE = re.compile(
    r"(?i)(illustrator|photoshop|acrobat|inkscape|publisher|出版社|排版软件)"
    r"[^。\n]{0,40}(验证|确认|兼容|通过|verif|valid|compat|certif)"
    r"|(验证|确认|兼容|通过|verif\w*|valid\w*|compat\w*|certif\w*)"
    r"[^。\n]{0,40}(illustrator|photoshop|acrobat|inkscape|publisher|出版社)")
_NEGATION_RE = re.compile(r"(?i)未[^。\n]{0,12}(验证|实测|核实)|尚未|未经|"
                          r"not\s+verified|unverified|could\s+not\s+verify")


def _claim_scan(obj, path, problems, skip_keys=()):
    """未实测声称外部验证 -> CLAIM_WITHOUT_MEASUREMENT。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in skip_keys:
                continue
            _claim_scan(v, "%s.%s" % (path, k), problems, skip_keys)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _claim_scan(v, "%s[%d]" % (path, i), problems, skip_keys)
    elif isinstance(obj, str):
        hit = None
        if _CLAIM_KEY_RE.search(str(path)):
            hit = "key:%s" % path
        elif _CLAIM_VAL_RE.search(obj) and not _NEGATION_RE.search(obj):
            hit = "value"
        if hit:
            problems.append({"code": "CLAIM_WITHOUT_MEASUREMENT",
                             "locator": path,
                             "detail": "含未在本环境实测的外部验证声称: %r"
                             % obj[:120]})


def _preflight_verify(env, ns, file_path, spec, spec_path):
    """--verify：对已有 preflight 报告重跑实测并对账，数字不符即违例。"""
    pre_path = _arg(ns, "result") or _pos(ns, 0)
    if not pre_path or pre_path == file_path:
        pre_path = _arg(ns, "out")
    if not pre_path:
        fail_command("USAGE_ERROR",
                     "--verify 需要已有 preflight 报告路径（--result 或位置参数）")
    pre = read_json(pre_path)
    # 容忍信封形态（figkit --out 写的是信封，报告在 metrics.preflight_report）
    if isinstance(pre, dict) and pre.get("tool") == "figkit":
        pre = (pre.get("metrics") or {}).get("preflight_report") or pre
    if not isinstance(pre, dict) or "checks" not in pre:
        fail_command("PREFLIGHT_REPORT_INVALID",
                     "%s 不是有效的 preflight 报告" % pre_path)
    actual_sha = sha256_file(file_path)
    if pre.get("file", {}).get("sha256") != actual_sha:
        add_violation(env, "PREFLIGHT_FILE_MISMATCH", target=pre_path,
                      expected=pre.get("file", {}).get("sha256"),
                      actual=actual_sha,
                      locator="file.sha256")
    checks, kind, _info = run_preflight_checks(spec, file_path)
    rerun = preflight_report(spec, spec_path, file_path, checks, kind)
    r_map = {c["metric"]: c for c in rerun["checks"]}
    for c in pre.get("checks", []):
        r = r_map.get(c.get("metric"))
        if r is None:
            continue
        if c.get("measured") != r.get("measured"):
            add_violation(env, "PREFLIGHT_MEASURED_MISMATCH", target=pre_path,
                          expected=r.get("measured"), actual=c.get("measured"),
                          locator=c.get("metric"))
        if c.get("pass") != r.get("pass"):
            add_violation(env, "PREFLIGHT_MEASURED_MISMATCH", target=pre_path,
                          expected=r.get("pass"), actual=c.get("pass"),
                          locator=(c.get("metric") or "?") + ".pass")
    if pre.get("all_pass") != rerun.get("all_pass"):
        add_violation(env, "PREFLIGHT_ALLPASS_MISMATCH", target=pre_path,
                      expected=rerun.get("all_pass"),
                      actual=pre.get("all_pass"), locator="all_pass")
    problems = []
    _claim_scan({k: v for k, v in pre.items()
                 if k not in ("checks", "measured_by", "unchecked",
                              "fatal_errors", "evidence")},
                "preflight", problems)
    for p in problems:
        add_violation(env, p["code"], target=pre_path, locator=p["locator"],
                      actual=p["detail"])
    env["metrics"]["rerun_all_pass"] = rerun["all_pass"]
    env["summary"] = ("verify %s: %s" % (pre_path, "对账一致"
                                         if not env["violations"] else
                                         "%d 处不符" % len(env["violations"])))
    if env["violations"]:
        env["next_actions"].append(
            "报告数字与重跑实测不符：以重跑结果为准修正报告；"
            "若系文件被替换，重新导出并重跑 preflight")


# ------------------------------------------------------ cmd_vector_editable
def _svg_path_of(ns):
    return _need_path(_arg(ns, "figure") or _pos(ns, 0), "figure.svg")


def cmd_vector_editable(env, ns):
    """SVG 可编辑矢量稿核验：真 <text>/无位图嵌入/矢量图元/data-* 锚点/最小字号。"""
    path = _svg_path_of(ns)
    if img.sniff(path) != "svg":
        add_violation(env, "FORMAT_MISMATCH", target=path,
                      expected="svg", actual=img.sniff(path))
        env["summary"] = "not an SVG file"
        return
    info = vecdoc.svg_is_vector_editable(path)
    parsed = vecdoc.parse_svg(path)
    cfg = {}
    cfg_path = _arg(ns, "spec", "config")
    if cfg_path:
        cfg = read_json(cfg_path) or {}
    min_font = cfg.get("min_font_size_pt", vecdoc.MIN_FONT_PT)

    env["metrics"]["editable"] = {
        "text_as_text": info["text_as_text"],
        "has_embedded_raster": info["has_embedded_raster"],
        "data_elements": info["data_elements"],
        "min_font_size": info["min_font_size"],
        "n_texts": len(parsed["texts"]),
        "n_paths": len(parsed["paths"]),
        "notes": info["notes"],
    }
    if not info["text_as_text"]:
        add_violation(env, "TEXT_OUTLINED", target=path,
                      expected="文字为可编辑 <text> 元素",
                      actual="未发现含内容的 <text>（疑似文字转曲）")
    if info["has_embedded_raster"]:
        add_violation(env, "EMBEDDED_RASTER", target=path,
                      expected="无位图嵌入",
                      actual="检出 <image>/data:image/base64 内嵌位图")
    vector_tags = {"path", "rect", "line", "circle", "ellipse",
                   "polyline", "polygon"}
    n_vec = sum(1 for e in parsed["elements"]
                if e["tag"] in vector_tags)
    if n_vec == 0:
        add_violation(env, "VECTOR_PRIMITIVE_MISSING", target=path,
                      expected="曲线/图形为矢量图元",
                      actual="未发现任何 path/rect/line/polyline 等矢量图元")
    env["metrics"]["editable"]["n_vector_primitives"] = n_vec
    if info["data_elements"] == 0:
        add_violation(env, "DATA_ANCHOR_MISSING", target=path,
                      expected="存在 data-* 语义锚点",
                      actual="未发现任何 data-* 属性")
    if info["min_font_size"] is not None and info["min_font_size"] < min_font:
        add_violation(env, "FONT_TOO_SMALL", target=path,
                      expected=">= %g pt" % min_font,
                      actual=info["min_font_size"])
    env["summary"] = ("%s: %d texts, %d primitives, %d anchors"
                      % ("editable" if not env["violations"] else "violations",
                         len(parsed["texts"]), n_vec, info["data_elements"]))
    if env["violations"]:
        env["next_actions"] += [
            "文字转曲：回到绘图脚本用 <text> 重排文字（figkit.py vector 可从 "
            "CSV 重新生成可编辑图），不要手动描路径",
            "位图嵌入：删除 <image>/data:image，用矢量图元重绘该部分",
            "锚点缺失：为数据图元补 data-series/data-role 等语义锚点",
        ]


# --------------------------------------------------------- cmd_consistency
def cmd_consistency(env, ns):
    """修复后 figure.svg 与重导出 figure.png 内容一致（SVG 光栅化逐像素比对）。"""
    svg = _need_path(_arg(ns, "base", "figure") or _pos(ns, 0), "base svg")
    png = _arg(ns, "result", "image") or _pos(ns, 1)
    png = _need_path(png, "result png")
    try:
        pinfo = img.read_png_info(png)
        png_img = img.decode_png(png)
    except FigkitError as exc:
        mark_unchecked(env, "consistency",
                       "PNG 不可解码: %s (%s)" % (png, exc.code))
        env["summary"] = "unchecked: PNG 不可解码"
        env["next_actions"].append(
            "人工打开 %s 确认是否损坏；重新导出 PNG 后重跑本命令" % png)
        return
    parsed = vecdoc.parse_svg(svg)
    sw = parsed["root_attrs"]["width"]
    sh = parsed["root_attrs"]["height"]
    if not sw or not sh:
        fail_command("SVG_PARSE_ERROR", "%s 缺少 width/height" % svg)
    scale = pinfo["width"] / float(sw)
    exp_h = sh * scale
    if abs(pinfo["height"] - exp_h) > max(1.0, exp_h * 0.01):
        add_violation(env, "CONSISTENCY_SIZE_MISMATCH", target=png,
                      expected="%gx%g (svg %gx%g x scale %.4f)"
                               % (pinfo["width"], exp_h, sw, sh, scale),
                      actual="%dx%d" % (pinfo["width"], pinfo["height"]))
        env["summary"] = "size mismatch"
        env["next_actions"].append(
            "以同一 scale 重导出 PNG（figkit.py render --scale %g）后重跑" % scale)
        return
    with tempfile.TemporaryDirectory(prefix="figkit_cons_") as td:
        tmp_png = os.path.join(td, "rerender.png")
        vecdoc.render_svg_to_png(svg, tmp_png, scale=scale,
                                 dpi=pinfo["dpi_x"] or 96)
        r_img = img.decode_png(tmp_png)
    cmp_res = img.compare_pixels(r_img, png_img)
    tol = getattr(ns, "tol", None)
    tol = 0.0 if tol is None else float(tol)
    env["metrics"]["consistency"] = {
        "scale": scale, "size_match": cmp_res["size_match"],
        "diff_count": cmp_res["diff_count"],
        "diff_ratio": cmp_res["diff_ratio"],
        "bbox": cmp_res["bbox"], "tolerance": tol,
    }
    if not cmp_res["size_match"]:
        add_violation(env, "CONSISTENCY_SIZE_MISMATCH", target=png,
                      expected=cmp_res.get("size_a"),
                      actual=cmp_res.get("size_b"))
    elif (cmp_res["diff_ratio"] or 0.0) > tol:
        add_violation(env, "CONSISTENCY_PIXEL_DIFF", target=png,
                      expected="diff_ratio <= %g" % tol,
                      actual=cmp_res["diff_ratio"],
                      locator=str(cmp_res["bbox"]))
        env["next_actions"].append(
            "PNG 与 SVG 已不一致：以 figure.svg 为准重导出 PNG"
            "（figkit.py render --in %s --out %s），禁止手工改 PNG" % (svg, png))
    env["summary"] = ("consistent (diff_ratio=%s)" % cmp_res["diff_ratio"]
                      if not env["violations"] else "inconsistent")


# ---------------------------------------------------------------- cmd_render
def cmd_render(env, ns):
    """确定性 SVG -> PNG：写 pHYs 真实 dpi，产物 bind_artifact。"""
    svg = _need_path(_arg(ns, "infile") or _pos(ns, 0), "input svg")
    out = _arg(ns, "out")
    if not out:
        out = os.path.splitext(svg)[0] + ".png"
    scale = _arg(ns, "scale") or 2.0
    dpi = _arg(ns, "dpi") or 300
    # SVG 特性不支持 -> render_svg_to_png 抛 SVG_FEATURE_UNSUPPORTED，不崩
    res = vecdoc.render_svg_to_png(svg, out, scale=scale, dpi=dpi)
    info = img.read_png_info(out)
    env["metrics"]["render"] = {
        "width": info["width"], "height": info["height"],
        "dpi_x": info["dpi_x"], "dpi_y": info["dpi_y"],
        "scale": res["scale"], "elements_rendered": res["elements_rendered"],
        "bytes": res["bytes"],
    }
    if info["dpi_x"] is None or abs(info["dpi_x"] - dpi) > 0.5:
        add_violation(env, "DPI_WRITE_MISMATCH", target=out,
                      expected=dpi, actual=info["dpi_x"])
    bind_artifact(env, out)
    env["summary"] = "rendered %dx%d @ %ddpi -> %s" % (
        info["width"], info["height"], dpi, out)
    env["next_actions"].append(
        "需要打印级位图请用 --dpi 600；需要编辑部规格文件用 figkit.py export")


# ---------------------------------------------------------------- cmd_vector
_TICK_FMT = "%g"


def _fmt_tick(v):
    s = _TICK_FMT % v
    return s


def _load_vector_meta(path):
    meta = read_json(path)
    if not isinstance(meta, dict):
        fail_command("META_INVALID", "meta 必须是 JSON object")
    for axis in ("x_axis", "y_axis"):
        a = meta.get(axis)
        if not isinstance(a, dict):
            fail_command("META_FIELD_MISSING", "meta 缺 %s" % axis)
        for f in ("type", "name"):
            if f not in a:
                fail_command("META_FIELD_MISSING", "meta 缺 %s.%s" % (axis, f))
        if a["type"] not in ("linear", "log", "ratio"):
            fail_command("META_AXIS_TYPE_INVALID",
                         "%s.type=%r（linear/log/ratio）" % (axis, a["type"]))
        lo = a.get("min", 0.0 if a["type"] == "ratio" else None)
        hi = a.get("max", 1.0 if a["type"] == "ratio" else None)
        if lo is None or hi is None:
            fail_command("META_FIELD_MISSING", "meta 缺 %s.min/max" % axis)
        try:
            lo, hi = float(lo), float(hi)
        except (TypeError, ValueError):
            fail_command("META_FIELD_INVALID", "%s.min/max 非数值" % axis)
        if not (math.isfinite(lo) and math.isfinite(hi)) or not hi > lo:
            fail_command("META_FIELD_INVALID", "%s.min>=max 或非有限" % axis)
        if a["type"] == "log" and lo <= 0:
            fail_command("META_FIELD_INVALID", "log 轴 min 必须为正")
        a["min"], a["max"] = lo, hi
    series = meta.get("series")
    if not isinstance(series, list) or not series:
        fail_command("META_FIELD_MISSING", "meta.series 不能为空")
    names = set()
    for i, s in enumerate(series):
        for f in ("name", "color", "type"):
            if f not in s:
                fail_command("META_FIELD_MISSING", "series[%d].%s" % (i, f))
        if s["type"] not in ("line", "bar"):
            fail_command("META_SERIES_TYPE_INVALID",
                         "series[%d].type=%r" % (i, s["type"]))
        if s["name"] in names:
            fail_command("META_SERIES_DUPLICATE", s["name"])
        names.add(s["name"])
        rgb = vecdoc.normalize_color(s["color"])
        if rgb is None:
            fail_command("META_COLOR_INVALID", "series[%d].color=%r"
                         % (i, s["color"]))
        s["hex"] = "#%02x%02x%02x" % rgb
    return meta


def _read_series_csv(path, meta):
    rows = []
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as fh:
            for row in csv.reader(fh):
                rows.append(row)
    except OSError as exc:
        fail_command("INPUT_NOT_FOUND", "无法读取 CSV %s: %s" % (path, exc))
    if not rows:
        fail_command("CSV_EMPTY", "%s 没有数据行" % path)
    if [c.strip() for c in rows[0]] != ["series", "x", "y"]:
        fail_command("CSV_HEADER_INVALID",
                     "表头必须逐字为 series,x,y，实际 %r" % (rows[0],))
    spec = {s["name"]: s for s in meta["series"]}
    out = {s["name"]: [] for s in meta["series"]}
    xa, ya = meta["x_axis"], meta["y_axis"]
    for ln, row in enumerate(rows[1:], start=2):
        if not row or all(not c.strip() for c in row):
            continue
        if len(row) != 3:
            fail_command("CSV_ROW_INVALID", "第 %d 行应为 3 列: %r"
                         % (ln, row))
        name, xs, ys = row[0].strip(), row[1].strip(), row[2].strip()
        if name not in spec:
            fail_command("SERIES_UNKNOWN",
                         "第 %d 行系列 %r 不在 meta.json" % (ln, name))
        try:
            x, y = float(xs), float(ys)
        except ValueError:
            fail_command("CSV_VALUE_NONNUMERIC", "第 %d 行非数值: %r"
                         % (ln, row))
        if not (math.isfinite(x) and math.isfinite(y)):
            fail_command("CSV_VALUE_NONNUMERIC", "第 %d 行非有限值" % ln)
        if ya["type"] == "log" and y <= 0:
            fail_command("LOG_NONPOSITIVE", "第 %d 行对数轴 y 必须为正: %g"
                         % (ln, y))
        out[name].append((x, y))
    for name, pts in out.items():
        need = 2 if spec[name]["type"] == "line" else 1
        if len(pts) < need:
            fail_command("SERIES_TOO_SPARSE",
                         "系列 %r 仅 %d 个点（需 >= %d）" % (name, len(pts), need))
    return out, xa, ya


def cmd_vector(env, ns):
    """从 CSV + 标定 meta 生成真矢量 figure.svg（文字 <text>，禁位图嵌入）。"""
    csv_path = _need_path(_arg(ns, "csv") or _pos(ns, 0), "data csv")
    meta_path = _need_path(_arg(ns, "meta") or _pos(ns, 1), "calibration meta")
    out = _arg(ns, "out") or _pos(ns, 2)
    if not out:
        fail_command("USAGE_ERROR", "vector 需要 --out figure.svg")
    meta = _load_vector_meta(meta_path)
    points, xa, ya = _read_series_csv(csv_path, meta)

    W = float(meta.get("svg_width", 720))
    H = float(meta.get("svg_height", 540))
    x0, y0, x1, y1 = 70.0, 30.0, W - 40.0, H - 70.0
    if not (x1 > x0 and y1 > y0):
        fail_command("GEOMETRY_INPUT_INVALID", "画布 %gx%g 放不下绘图区"
                     % (W, H))

    def kind_of(a):
        return "log" if a["type"] == "log" else "linear"

    cal_x = axis_calibrate(x0, x1, xa["min"], xa["max"], kind=kind_of(xa))
    cal_y = axis_calibrate(y1, y0, ya["min"], ya["max"], kind=kind_of(ya))
    sx, sy = cal_x["to_pixel"], cal_y["to_pixel"]

    def ticks(a, cal, lo_px, hi_px):
        if a["type"] == "log":
            k0 = math.ceil(math.log10(a["min"]))
            k1 = math.floor(math.log10(a["max"]))
            ts = [10.0 ** k for k in range(int(k0), int(k1) + 1)]
            for v in (a["min"], a["max"]):
                if all(abs(v - t) > 1e-12 * max(1.0, abs(t)) for t in ts):
                    ts.append(v)
            ts.sort()
        else:
            ts = [a["min"] + i * (a["max"] - a["min"]) / 5.0 for i in range(6)]
        return ts

    xt, yt = ticks(xa, cal_x, x0, x1), ticks(ya, cal_y, y1, y0)
    elements = [{
        "tag": "rect", "x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0,
        "fill": "none", "stroke": "#000000", "stroke_width": 1.5,
        "data": {"role": "plot-area", "x-range": "%g:%g" % (xa["min"], xa["max"]),
                 "y-range": "%g:%g" % (ya["min"], ya["max"])}}]
    texts = []
    for t in xt:
        px = sx(t)
        elements.append({"tag": "line", "x1": px, "y1": y1, "x2": px,
                         "y2": y1 + 6, "stroke": "#000000", "stroke_width": 1,
                         "data": {"role": "tick", "axis": "x",
                                  "value": _fmt_tick(t)}})
        texts.append({"content": _fmt_tick(t), "x": px, "y": y1 + 20,
                      "font_size": 12, "anchor": "middle", "fill": "#000000",
                      "data": {"role": "tick-label", "axis": "x"}})
    for t in yt:
        py = sy(t)
        elements.append({"tag": "line", "x1": x0 - 6, "y1": py, "x2": x0,
                         "y2": py, "stroke": "#000000", "stroke_width": 1,
                         "data": {"role": "tick", "axis": "y",
                                  "value": _fmt_tick(t)}})
        texts.append({"content": _fmt_tick(t), "x": x0 - 8, "y": py + 4,
                      "font_size": 12, "anchor": "end", "fill": "#000000",
                      "data": {"role": "tick-label", "axis": "y"}})
    texts.append({"content": xa["name"], "x": (x0 + x1) / 2, "y": H - 20,
                  "font_size": 15, "anchor": "middle", "fill": "#000000",
                  "data": {"axis": "x", "role": "axis-title"}})
    # y 轴标题横排在绘图区左上（确定性光栅化不支持旋转字形，竖排会溢出左缘）
    texts.append({"content": ya["name"], "x": x0, "y": y0 - 10,
                  "font_size": 15, "anchor": "start", "fill": "#000000",
                  "data": {"axis": "y", "role": "axis-title"}})

    for s in meta["series"]:
        name, color = s["name"], s["hex"]
        pts = points.get(name, [])
        children = []
        if s["type"] == "line":
            sp = sorted(pts)
            children.append({
                "tag": "polyline",
                "points": [(sx(px_), sy(py_)) for px_, py_ in sp],
                "fill": "none", "stroke": color, "stroke_width": 2,
                "data": {"role": "data", "series": name, "n": len(sp)}})
        else:
            xs = sorted(px_ for px_, _ in pts)
            gap = min((xs[i + 1] - xs[i] for i in range(len(xs) - 1)),
                      default=1.0)
            bw = 0.6 * abs(sx(xa["min"] + gap) - sx(xa["min"])) \
                if len(xs) > 1 else 20.0
            base = sy(max(ya["min"], 0.0) if ya["type"] != "log" else ya["min"])
            for px_, py_ in pts:
                cx, top = sx(px_), sy(py_)
                children.append({
                    "tag": "rect", "x": cx - bw / 2, "y": min(top, base),
                    "width": bw, "height": abs(base - top), "fill": color,
                    "data": {"role": "data", "series": name,
                             "x": _fmt_tick(px_), "y": _fmt_tick(py_)}})
        elements.append({"tag": "g", "children": children,
                         "data": {"series": name, "type": s["type"]}})

    lx = x1 - 150
    for i, s in enumerate(meta["series"]):
        ly = y0 + 16 + i * 20
        elements.append({"tag": "rect", "x": lx, "y": ly - 9, "width": 14,
                         "height": 10, "fill": s["hex"],
                         "data": {"role": "legend-swatch", "series": s["name"]}})
        texts.append({"content": s["name"], "x": lx + 20, "y": ly,
                      "font_size": 12, "fill": "#000000",
                      "data": {"legend": s["name"], "role": "legend-label"}})

    svg_text = vecdoc.build_svg(
        W, H, elements, texts,
        meta={"background": "#ffffff", "title": meta.get("title", "figure"),
              "generator": "figkit vector",
              "source-csv-sha256": sha256_file(csv_path)})
    try:
        with open(out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(svg_text)
    except OSError as exc:
        fail_command("FILE_UNWRITABLE", "SVG 写出失败 %s: %s" % (out, exc))

    # 自证：生成稿必须过自己这关（可编辑性）
    proof = vecdoc.svg_is_vector_editable(out)
    env["metrics"]["vector"] = {
        "out": os.path.abspath(out), "canvas": [W, H],
        "series": {s["name"]: len(points[s["name"]]) for s in meta["series"]},
        "text_as_text": proof["text_as_text"],
        "has_embedded_raster": proof["has_embedded_raster"],
        "data_elements": proof["data_elements"],
        "n_texts": len(texts) + 1,
    }
    if not proof["text_as_text"] or proof["has_embedded_raster"]:
        add_violation(env, "TOOL_INTERNAL_ERROR", target=out,
                      expected="自生成 SVG 必过可编辑性自证",
                      actual=proof["notes"])
    bind_artifact(env, out)
    env["summary"] = "vector figure -> %s (%d series, %d texts)" % (
        out, len(meta["series"]), len(texts) + 1)
    env["next_actions"].append(
        "导出投稿格式: python3 figkit.py export --in %s --spec export.json "
        "--outdir out/；改样式请改 meta/CSV 后重跑，勿手改 SVG 后忘记重导出"
        % out)


# ------------------------------------------------------- SVG -> 图元 抽取 ==
_SUBSET_TAGS = {"svg", "g", "rect", "line", "circle", "ellipse",
                "polyline", "polygon", "path", "text", "title", "desc",
                "metadata", "defs"}
_STYLE_KEYS = ("fill", "stroke", "stroke-width", "opacity", "fill-opacity",
               "stroke-opacity", "font-size", "font-family", "text-anchor")


def _lname(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _style_of(el, inherited):
    style = dict(inherited)
    sp = el.get("style") or ""
    for pair in sp.split(";"):
        if ":" in pair:
            k, v = pair.split(":", 1)
            style[k.strip()] = v.strip()
    for k in _STYLE_KEYS:
        if el.get(k) is not None:
            style[k] = el.get(k)
    return style


def _num_or(v, default=0.0):
    try:
        f = float(str(v).replace("px", "").replace("pt", ""))
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def walk_svg_primitives(svg_path):
    """把 SVG 模板子集展开为平铺图元（应用 CTM 与样式继承）。

    返回 {width,height,primitives,raster_found,opacity_used}。
    子集外元素/属性 -> FigkitError('SVG_FEATURE_UNSUPPORTED')，绝不静默。"""
    try:
        with open(svg_path, "rb") as fh:
            raw = fh.read(vecdoc.MAX_SVG_BYTES + 1)
    except OSError as exc:
        fail_command("INPUT_NOT_FOUND", "无法读取 SVG %s: %s" % (svg_path, exc))
    if len(raw) > vecdoc.MAX_SVG_BYTES:
        fail_command("INPUT_TOO_LARGE", "SVG 超过 %d 字节"
                     % vecdoc.MAX_SVG_BYTES)
    try:
        root = ET.fromstring(raw.decode("utf-8", "ignore"))
    except ET.ParseError as exc:
        fail_command("SVG_PARSE_ERROR", "%s 不是合法 XML: %s" % (svg_path, exc))
    if _lname(root.tag) != "svg":
        fail_command("SVG_PARSE_ERROR", "%s 根元素不是 <svg>" % svg_path)

    prims = []
    state = {"raster": False, "opacity": False, "count": 0}

    def visit(el, ctm, inherited):
        kind = _lname(el.tag)
        if kind in ("title", "desc", "metadata", "defs"):
            return
        if kind == "image":
            state["raster"] = True
            return
        if kind not in _SUBSET_TAGS:
            fail_command("SVG_FEATURE_UNSUPPORTED",
                         "元素 <%s> 不在导出子集内" % kind, {"tag": kind})
        for a in ("marker-start", "marker-end", "marker-mid", "clip-path",
                  "mask", "filter"):
            if el.get(a) is not None:
                fail_command("SVG_FEATURE_UNSUPPORTED",
                             "属性 %s 不在导出子集内" % a, {"tag": kind})
        state["count"] += 1
        if state["count"] > vecdoc.MAX_ELEMENTS:
            fail_command("INPUT_TOO_LARGE", "SVG 元素数超上限")
        style = _style_of(el, inherited)
        for m in vecdoc.parse_transform(el.get("transform")):
            ctm = _mat_mul(ctm, m)

        def P(x, y):
            return _mat_pt(ctm, float(x), float(y))

        op = _num_or(style.get("opacity"), 1.0)
        fop = _num_or(style.get("fill-opacity"), 1.0)
        sop = _num_or(style.get("stroke-opacity"), 1.0)
        if min(op, fop, sop) < 1.0:
            state["opacity"] = True
        stroke = vecdoc.normalize_color(style.get("stroke"))
        fill = vecdoc.normalize_color(style.get("fill"))
        sw = _num_or(style.get("stroke-width"), 1.0)
        a, b, c, d, _e, _f = ctm
        det = (abs(a * d - b * c) ** 0.5) or 1.0

        if kind in ("svg", "g"):
            for child in el:
                visit(child, ctm, style)
        elif kind == "rect":
            x = _num_or(el.get("x")); y = _num_or(el.get("y"))
            w = _num_or(el.get("width")); h = _num_or(el.get("height"))
            pts = [P(x, y), P(x + w, y), P(x + w, y + h), P(x, y + h)]
            prims.append({"kind": "polygon", "pts": pts, "closed": True,
                          "fill": fill, "stroke": stroke,
                          "sw": sw * det, "opacity": op,
                          "fill_opacity": fop, "stroke_opacity": sop})
        elif kind == "line":
            pts = [P(_num_or(el.get("x1")), _num_or(el.get("y1"))),
                   P(_num_or(el.get("x2")), _num_or(el.get("y2")))]
            prims.append({"kind": "polyline", "pts": pts, "closed": False,
                          "fill": None, "stroke": stroke, "sw": sw * det,
                          "opacity": op, "fill_opacity": fop,
                          "stroke_opacity": sop})
        elif kind in ("polyline", "polygon"):
            nums = []
            for tok in re.split(r"[\s,]+", (el.get("points") or "").strip()):
                if tok:
                    nums.append(_num_or(tok, float("nan")))
            if len(nums) % 2 or any(math.isnan(v) for v in nums):
                fail_command("SVG_PARSE_ERROR",
                             "%s points 非法: %r" % (kind, el.get("points")))
            pts = [P(nums[i], nums[i + 1])
                   for i in range(0, len(nums) - 1, 2)]
            prims.append({"kind": "polygon" if kind == "polygon" else "polyline",
                          "pts": pts, "closed": kind == "polygon",
                          "fill": fill if kind == "polygon" else
                          (fill if fill and len(pts) > 2 else None),
                          "stroke": stroke, "sw": sw * det, "opacity": op,
                          "fill_opacity": fop, "stroke_opacity": sop})
        elif kind in ("circle", "ellipse"):
            cx = _num_or(el.get("cx")); cy = _num_or(el.get("cy"))
            if kind == "circle":
                rx = ry = _num_or(el.get("r"))
            else:
                rx = _num_or(el.get("rx")); ry = _num_or(el.get("ry"))
            k = 0.5522847498307936
            seg = [(rx, 0, rx, k * ry, k * rx, ry, 0, ry),
                   (0, ry, -k * rx, ry, -rx, k * ry, -rx, 0),
                   (-rx, 0, -rx, -k * ry, -k * rx, -ry, 0, -ry),
                   (0, -ry, k * rx, -ry, rx, -k * ry, rx, 0)]
            bez = []
            for x_s, y_s, c1x, c1y, c2x, c2y, x_e, y_e in seg:
                bez.append((P(cx + c1x, cy + c1y), P(cx + c2x, cy + c2y),
                            P(cx + x_e, cy + y_e)))
            prims.append({"kind": "bezier", "start": P(cx + rx, cy),
                          "segs": bez, "fill": fill, "stroke": stroke,
                          "sw": sw * det, "opacity": op,
                          "fill_opacity": fop, "stroke_opacity": sop})
        elif kind == "path":
            d = el.get("d") or ""
            pts = [P(x, y) for x, y in vecdoc._parse_path_strict(d)]
            closed = bool(re.search(r"[Zz]\s*$", d.strip()))
            prims.append({"kind": "path", "pts": pts, "closed": closed,
                          "fill": fill, "stroke": stroke, "sw": sw * det,
                          "opacity": op, "fill_opacity": fop,
                          "stroke_opacity": sop})
        elif kind == "text":
            for child in el:
                fail_command("SVG_FEATURE_UNSUPPORTED",
                             "<text> 内的 <%s> 不在导出子集内" % _lname(child.tag))
            fs = _num_or(style.get("font-size"), 8.0) or 8.0
            x, y = P(_num_or(el.get("x")), _num_or(el.get("y")))
            # 分解 CTM 的旋转角（仅对"均匀缩放+旋转"矩阵可靠，否则按 0 处理）
            angle = 0.0
            if abs(a - d) <= 1e-9 * (1 + abs(a)) \
                    and abs(c + b) <= 1e-9 * (1 + abs(b)):
                angle = math.atan2(b, a)
            content = (el.text or "").strip()
            if content:
                prims.append({"kind": "text", "content": content, "x": x,
                              "y": y, "font_size": fs * det,
                              "anchor": style.get("text-anchor", "start"),
                              "angle": angle,
                              "fill": fill if fill is not None else (0, 0, 0),
                              "opacity": op})

    visit(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), {})
    w = _num_or(root.get("width"), 0.0)
    h = _num_or(root.get("height"), 0.0)
    if (w <= 0 or h <= 0) and root.get("viewBox"):
        parts = [p for p in re.split(r"[\s,]+", root.get("viewBox").strip()) if p]
        if len(parts) == 4:
            w, h = _num_or(parts[2]), _num_or(parts[3])
    if w <= 0 or h <= 0:
        fail_command("SVG_PARSE_ERROR",
                     "SVG 缺少合法 width/height/viewBox，无法确定页面尺寸")
    return {"width": w, "height": h, "primitives": prims,
            "raster_found": state["raster"],
            "opacity_used": state["opacity"]}


def _flatten(rgb, alpha):
    """透明度压平到白底。"""
    if alpha >= 1.0:
        return rgb
    return tuple(int(round(alpha * c + (1 - alpha) * 255)) for c in rgb)


# ---------------------------------------------------------- Type3 字体 =====
def _glyph_ops_rectfill(bitmap):
    """5x7 点阵 -> PostScript rectfill 算子串（100 单位格）。"""
    ops = []
    for c in range(5):
        col = bitmap[c]
        for r in range(7):
            if col >> r & 1:
                ops.append("%d %d 100 100 rectfill" % (c * 100, (6 - r) * 100))
    return ops


def _glyph_name(ch):
    return "g%02X" % ord(ch) if ch else "gXX"


def _font_glyph_map():
    """{glyph_name: bitmap}，含未知字符空心框。"""
    m = {_glyph_name(ch): bmp for ch, bmp in vecdoc.FONT5x7.items()}
    m["gXX"] = vecdoc._UNKNOWN_GLYPH
    return m


def _encode_text_codes(s):
    """文本 -> 字体码序列（32..126 直用，小写映射大写字形，其余 127=未知框）。"""
    codes = []
    for c in s:
        o = ord(c)
        if 32 <= o <= 126:
            codes.append(o)
        else:
            codes.append(127)
    return codes


def _pdf_escape(codes):
    out = []
    for c in codes:
        if c in (0x28, 0x29, 0x5C):
            out.append("\\" + chr(c))
        elif 32 <= c <= 126:
            out.append(chr(c))
        else:
            out.append("\\%03o" % c)
    return "".join(out)


# ------------------------------------------------------------ PDF 生成 =====
def build_pdf(prims, page_w, page_h, color_mode="RGB"):
    """把平铺图元写成单页 PDF（Type3 内嵌字体，确定性字节，无时间戳）。"""
    def Y(y):
        return page_h - y

    def color_ops(rgb, stroke_op):
        r, g, b = (c / 255.0 for c in rgb)
        if color_mode == "GRAY":
            gval = (0.299 * r + 0.587 * g + 0.114 * b)
            return "/DeviceGray %s %.4f %s" % ("CS" if stroke_op else "cs",
                                               gval, "SC" if stroke_op else "sc")
        if color_mode == "CMYK":
            k = 1 - max(r, g, b)
            if k >= 1.0:
                c_ = m_ = y_ = 0.0
            else:
                c_ = (1 - r - k) / (1 - k)
                m_ = (1 - g - k) / (1 - k)
                y_ = (1 - b - k) / (1 - k)
            return "/DeviceCMYK %s %.4f %.4f %.4f %.4f %s" % (
                "CS" if stroke_op else "cs", c_, m_, y_, k,
                "SC" if stroke_op else "sc")
        return "/DeviceRGB %s %.4f %.4f %.4f %s" % (
            "CS" if stroke_op else "cs", r, g, b,
            "SC" if stroke_op else "sc")

    body = []

    def emit_paint(p, path_ops):
        ops = []
        if p["fill"] is not None:
            ops.append(color_ops(_flatten(p["fill"],
                                          p["opacity"] * p["fill_opacity"]),
                                 False))
        if p["stroke"] is not None and p["sw"] > 0:
            ops.append(color_ops(_flatten(p["stroke"],
                                          p["opacity"] * p["stroke_opacity"]),
                                 True))
            ops.append("%.4f w" % p["sw"])
        ops.extend(path_ops)
        do_fill = p["fill"] is not None
        do_stroke = p["stroke"] is not None and p["sw"] > 0
        if do_fill and do_stroke:
            ops.append("B")
        elif do_fill:
            ops.append("f")
        elif do_stroke:
            ops.append("S")
        else:
            ops.append("n")
        body.append(" ".join(ops))

    for p in prims:
        if p["kind"] in ("polyline", "polygon", "path"):
            if not p["pts"]:
                continue
            ops = ["%.3f %.3f m" % (p["pts"][0][0], Y(p["pts"][0][1]))]
            for x, y in p["pts"][1:]:
                ops.append("%.3f %.3f l" % (x, Y(y)))
            if p["closed"]:
                ops.append("h")
            emit_paint(p, ops)
        elif p["kind"] == "bezier":
            ops = ["%.3f %.3f m" % (p["start"][0], Y(p["start"][1]))]
            for c1, c2, e in p["segs"]:
                ops.append("%.3f %.3f %.3f %.3f %.3f %.3f c"
                           % (c1[0], Y(c1[1]), c2[0], Y(c2[1]),
                              e[0], Y(e[1])))
            ops.append("h")
            emit_paint(p, ops)
        elif p["kind"] == "text":
            codes = _encode_text_codes(p["content"])
            if not codes:
                continue
            fs = p["font_size"]
            width_pt = 0.6 * fs * len(codes)
            ang = p.get("angle", 0.0)
            dx, dy = math.cos(ang), math.sin(ang)
            shift = 0.0
            if p["anchor"] == "middle":
                shift = width_pt / 2.0
            elif p["anchor"] == "end":
                shift = width_pt
            x = p["x"] - dx * shift
            y = p["y"] - dy * shift
            rgb = _flatten(p["fill"], p["opacity"])
            if ang:
                # PDF y 轴向上：SVG 中 θ 旋转对应 PDF 中 -θ
                ca, sa = math.cos(-ang), math.sin(-ang)
                tm = "%.5f %.5f %.5f %.5f %.3f %.3f Tm" % (
                    ca, sa, -sa, ca, x, Y(y))
            else:
                tm = "1 0 0 1 %.3f %.3f Tm" % (x, Y(y))
            body.append("BT /F1 %.3f Tf %s %s (%s) Tj ET"
                        % (fs, color_ops(rgb, False), tm,
                           _pdf_escape(codes)))
    content = ("\n".join(body) + "\n").encode("latin-1")

    # ---- 对象装配：1 Catalog 2 Pages 3 Page 4 Font 5 Encoding? 6.. CharProcs,
    #  最后 Contents
    glyphs = _font_glyph_map()
    glyph_names = sorted(glyphs)
    charproc_obj = {name: 5 + i for i, name in enumerate(glyph_names)}
    contents_obj = 5 + len(glyph_names)
    n_obj = contents_obj

    def obj(num, payload):
        return b"%d 0 obj\n" % num + payload + b"\nendobj\n"

    objs = []
    objs.append(obj(1, b"<< /Type /Catalog /Pages 2 0 R >>"))
    objs.append(obj(2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"))
    objs.append(obj(3, ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.3f %.3f] "
                        "/Resources << /Font << /F1 4 0 R >> >> "
                        "/Contents %d 0 R >>"
                        % (page_w, page_h, contents_obj)).encode("latin-1")))
    # 编码：码 32..127 -> 字形名（小写->大写字形，未知->gXX）
    names = []
    for c in range(32, 128):
        ch = chr(c) if c < 127 else None
        key = None
        if ch and ch in vecdoc.FONT5x7:
            key = ch
        elif ch and ch.upper() in vecdoc.FONT5x7:
            key = ch.upper()
        names.append("/%s" % (_glyph_name(key) if key else "gXX"))
    widths = " ".join(["600"] * (127 - 32 + 1))
    charprocs_ref = " ".join("/%s %d 0 R" % (n, charproc_obj[n])
                             for n in glyph_names)
    font_dict = ("<< /Type /Font /Subtype /Type3 /Name /F1 "
                 "/BaseFont /%s /FontBBox [0 0 600 700] "
                 "/FontMatrix [0.001 0 0 0.001 0 0] "
                 "/CharProcs << %s >> "
                 "/Encoding << /Type /Encoding /Differences [32 %s] >> "
                 "/FirstChar 32 /LastChar 127 /Widths [%s] >>"
                 % (EXPORT_FONT, charprocs_ref, " ".join(names), widths))
    objs.append(obj(4, font_dict.encode("latin-1")))
    for name in glyph_names:
        ops = ["600 0 0 0 600 700 d1"] + _glyph_ops_rectfill(glyphs[name])
        stream = ("\n".join(ops) + "\n").encode("latin-1")
        objs.append(obj(charproc_obj[name],
                        b"<< /Length %d >>\nstream\n" % len(stream)
                        + stream + b"endstream"))
    objs.append(obj(contents_obj,
                    b"<< /Length %d >>\nstream\n" % len(content)
                    + content + b"endstream"))

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0] * (n_obj + 1)
    for o in objs:
        num = int(o.split(b" ", 1)[0])
        offsets[num] = len(out)
        out += o
    xref_pos = len(out)
    out += b"xref\n0 %d\n" % (n_obj + 1)
    out += b"0000000000 65535 f \n"
    for i in range(1, n_obj + 1):
        out += b"%010d 00000 n \n" % offsets[i]
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (n_obj + 1, xref_pos))
    return bytes(out)


# ------------------------------------------------------------ EPS 生成 =====
def build_eps(prims, page_w, page_h, color_mode="RGB"):
    """把平铺图元写成 EPS（内嵌 Type3 字库，确定性字节）。"""
    def Y(y):
        return page_h - y

    def color_ps(rgb):
        r, g, b = (c / 255.0 for c in rgb)
        if color_mode == "GRAY":
            return "%.4f setgray" % (0.299 * r + 0.587 * g + 0.114 * b)
        if color_mode == "CMYK":
            k = 1 - max(r, g, b)
            if k >= 1.0:
                c_ = m_ = y_ = 0.0
            else:
                c_ = (1 - r - k) / (1 - k)
                m_ = (1 - g - k) / (1 - k)
                y_ = (1 - b - k) / (1 - k)
            return "%.4f %.4f %.4f %.4f setcmykcolor" % (c_, m_, y_, k)
        return "%.4f %.4f %.4f setrgbcolor" % (r, g, b)

    glyphs = _font_glyph_map()
    prolog = ["%%BeginProlog"]
    prolog.append("/FigkitEncoding 256 array def")
    prolog.append("0 1 255 { FigkitEncoding exch /.notdef put } for")
    for c in range(32, 128):
        ch = chr(c) if c < 127 else None
        key = ch if ch and ch in vecdoc.FONT5x7 else (
            ch.upper() if ch and ch.upper() in vecdoc.FONT5x7 else None)
        prolog.append("FigkitEncoding %d /%s put"
                      % (c, _glyph_name(key) if key else "gXX"))
    prolog.append("/FigkitCP %d dict def" % (len(glyphs) + 1))
    prolog.append("FigkitCP begin")
    for name, bmp in sorted(glyphs.items()):
        ops = " ".join(["600 0 0 0 600 700 setcachedevice"]
                       + _glyph_ops_rectfill(bmp))
        prolog.append("/%s { %s } bind def" % (name, ops))
    prolog.append("/.notdef { 600 0 0 0 600 700 setcachedevice } bind def")
    prolog.append("end")
    prolog.append("/FigkitFont 10 dict dup begin")
    prolog.append("/FontType 3 def")
    prolog.append("/FontName /%s def" % EXPORT_FONT)
    prolog.append("/FontMatrix [0.001 0 0 0.001 0 0] def")
    prolog.append("/FontBBox [0 0 600 700] def")
    prolog.append("/Encoding FigkitEncoding def")
    prolog.append("/CharProcs FigkitCP def")
    prolog.append("/BuildChar { 1 index /Encoding get exch get "
                  "1 index /CharProcs get exch get exec pop } bind def")
    prolog.append("end definefont pop")
    prolog.append("%%EndProlog")

    body = []
    for p in prims:
        if p["kind"] in ("polyline", "polygon", "path"):
            if not p["pts"]:
                continue
            ops = ["newpath %.3f %.3f moveto"
                   % (p["pts"][0][0], Y(p["pts"][0][1]))]
            for x, y in p["pts"][1:]:
                ops.append("%.3f %.3f lineto" % (x, Y(y)))
            if p["closed"]:
                ops.append("closepath")
            _eps_paint(p, ops, body, color_ps)
        elif p["kind"] == "bezier":
            ops = ["newpath %.3f %.3f moveto"
                   % (p["start"][0], Y(p["start"][1]))]
            for c1, c2, e in p["segs"]:
                ops.append("%.3f %.3f %.3f %.3f %.3f %.3f curveto"
                           % (c1[0], Y(c1[1]), c2[0], Y(c2[1]),
                              e[0], Y(e[1])))
            ops.append("closepath")
            _eps_paint(p, ops, body, color_ps)
        elif p["kind"] == "text":
            codes = _encode_text_codes(p["content"])
            if not codes:
                continue
            fs = p["font_size"]
            width_pt = 0.6 * fs * len(codes)
            ang = p.get("angle", 0.0)
            dx, dy = math.cos(ang), math.sin(ang)
            shift = 0.0
            if p["anchor"] == "middle":
                shift = width_pt / 2.0
            elif p["anchor"] == "end":
                shift = width_pt
            x = p["x"] - dx * shift
            y = p["y"] - dy * shift
            rgb = _flatten(p["fill"], p["opacity"])
            rot = (" %.3f %.3f translate %.4f rotate 0 0 moveto"
                   % (x, Y(y), math.degrees(-ang))) if ang else \
                " %.3f %.3f moveto" % (x, Y(y))
            body.append("gsave /%s findfont %.3f scalefont setfont %s%s "
                        "(%s) show grestore"
                        % (EXPORT_FONT, fs, color_ps(rgb), rot,
                           _pdf_escape(codes)))
    lines = ["%!PS-Adobe-3.0 EPSF-3.0",
             "%%%%BoundingBox: 0 0 %d %d"
             % (int(math.ceil(page_w)), int(math.ceil(page_h))),
             "%%%%HiResBoundingBox: 0 0 %.3f %.3f" % (page_w, page_h),
             "%%Creator: figkit export (deterministic)",
             "%%EndComments"]
    lines += prolog
    lines += body
    lines += ["%%Trailer", "showpage", "%%EOF"]
    return ("\n".join(lines) + "\n").encode("latin-1")


def _eps_paint(p, path_ops, body, color_ps):
    do_fill = p["fill"] is not None
    do_stroke = p["stroke"] is not None and p["sw"] > 0
    if do_fill and do_stroke:  # 先 fill（gsave 保住路径）再 stroke
        body.append("gsave %s %s fill grestore"
                    % (color_ps(_flatten(p["fill"],
                                         p["opacity"] * p["fill_opacity"])),
                       " ".join(path_ops)))
        body.append("%s %.4f setlinewidth %s stroke"
                    % (color_ps(_flatten(p["stroke"],
                                         p["opacity"] * p["stroke_opacity"])),
                       p["sw"], " ".join(path_ops)))
    elif do_fill:
        body.append("%s %s fill"
                    % (color_ps(_flatten(p["fill"],
                                         p["opacity"] * p["fill_opacity"])),
                       " ".join(path_ops)))
    elif do_stroke:
        body.append("%s %.4f setlinewidth %s stroke"
                    % (color_ps(_flatten(p["stroke"],
                                         p["opacity"] * p["stroke_opacity"])),
                       p["sw"], " ".join(path_ops)))


# ---------------------------------------------------------------- cmd_export
def cmd_export(env, ns):
    """SVG -> TIFF/PDF/EPS 按技术要求导出；不合规即阻断；产出逐字节预检。"""
    svg = _need_path(_arg(ns, "infile") or _pos(ns, 0), "input svg")
    spec, spec_path = _load_spec(ns, required=True)
    outdir = _arg(ns, "outdir", "out")
    if not outdir:
        fail_command("USAGE_ERROR", "export 需要 --outdir")
    if not spec.get("format") or not spec.get("width_mm") \
            or not spec.get("height_mm"):
        fail_command("SPEC_FIELD_MISSING",
                     "export 规格必须含 format/width_mm/height_mm")
    if spec["format"] == "tiff" and not spec.get("dpi"):
        fail_command("SPEC_FIELD_MISSING", "TIFF 导出必须给出 dpi")

    formats = spec.get("formats")
    if not formats:
        formats = [spec["format"]]
    formats = [str(f).lower() for f in formats]
    for f in formats:
        if f not in FORMATS:
            fail_command("SPEC_FORMAT_UNSUPPORTED", "format=%r" % f)

    base = spec.get("file_name") or \
        os.path.splitext(os.path.basename(svg))[0] + "." + formats[0]
    base_stem = base.rsplit(".", 1)[0]
    try:
        os.makedirs(outdir, exist_ok=True)
    except OSError as exc:
        fail_command("FILE_UNWRITABLE", "无法创建输出目录 %s: %s"
                     % (outdir, exc))

    # --- 导出前合规预检（不合规即阻断，不写文件）---
    edit = vecdoc.svg_is_vector_editable(svg)
    blocked = []
    if edit["has_embedded_raster"]:
        add_violation(env, "EMBEDDED_RASTER", target=svg,
                      expected="无位图嵌入",
                      actual="检出 <image>/data:image/base64，禁止位图冒充矢量")
        blocked.append("EMBEDDED_RASTER")
    doc = walk_svg_primitives(svg)
    if doc["raster_found"]:
        add_violation(env, "EMBEDDED_RASTER", target=svg,
                      expected="无 <image> 元素", actual="检出 <image>")
        blocked.append("EMBEDDED_RASTER")
    page_w_pt = spec["width_mm"] / MM_PER_PT
    page_h_pt = spec["height_mm"] / MM_PER_PT
    s = page_w_pt / doc["width"]  # 页面点 / SVG 用户单位
    # 越界（按导出后页面坐标判定）
    pad = 1.0
    out_pts = []
    for p in doc["primitives"]:
        pts = p.get("pts") or ([(p["x"], p["y"])] if p["kind"] == "text"
                               else ([p["start"]] if p["kind"] == "bezier"
                                     else []))
        for x, y in pts:
            px, py = x * s, y * s
            if px < -pad or px > page_w_pt + pad \
                    or py < -pad or py > page_h_pt + pad:
                out_pts.append((round(px, 2), round(py, 2)))
    if out_pts:
        add_violation(env, "CONTENT_OUT_OF_BOUNDS", target=svg,
                      expected="内容在 %.1fx%.1f pt 页面内"
                               % (page_w_pt, page_h_pt),
                      actual="%d 个越界点，示例 %s" % (len(out_pts),
                                                     out_pts[:3]))
        blocked.append("CONTENT_OUT_OF_BOUNDS")
    # 线宽（导出后 pt = 用户单位 × s）
    req_lw = spec.get("min_line_width_pt")
    sws = [p["sw"] * s for p in doc["primitives"]
           if p.get("stroke") is not None and p.get("sw")]
    if req_lw is not None and sws:
        min_lw = min(sws)
        if min_lw + spec["tolerance"]["line_width_pt"] < req_lw:
            add_violation(env, "LINE_WIDTH_TOO_THIN", target=svg,
                          expected=">= %g pt" % req_lw,
                          actual=round(min_lw, 4),
                          evidence="导出后最细线宽 = min(stroke-width) × 缩放")
            blocked.append("LINE_WIDTH_TOO_THIN")
    # 字体可用性：只有内置 Type3 点阵字体可保证嵌入
    req_font = spec.get("font_family")
    if req_font:
        norm = lambda v: re.sub(r"[\s\-_]", "", str(v)).lower()
        if norm(req_font) not in (norm(EXPORT_FONT), "sansserif"):
            add_violation(env, "FONT_UNAVAILABLE", target=svg,
                          expected="可嵌入字体 %s" % EXPORT_FONT,
                          actual=req_font,
                          evidence="纯标准库导出器只有内置 Type3 字体；"
                                   "指定商业字体请走人工导出链路")
            blocked.append("FONT_UNAVAILABLE")
    if doc["opacity_used"] and spec.get("transparency") == "preserve":
        for f in formats:
            if f == "eps":
                add_violation(env, "TRANSPARENCY_UNSUPPORTED", target=svg,
                              expected="EPS 不支持透明度保留",
                              actual="图稿含 opacity<1")
                blocked.append("TRANSPARENCY_UNSUPPORTED")

    exports = {}
    if not blocked:
        for fmt in formats:
            out_path = os.path.join(outdir, "%s.%s"
                                    % (base_stem,
                                       "tif" if fmt == "tiff" else fmt))
            if fmt == "tiff":
                comp = spec.get("compression") or "none"
                if comp == "lzw":
                    add_violation(env, "EXPORT_UNSUPPORTED", target=out_path,
                                  expected="none/packbits/deflate",
                                  actual="lzw",
                                  evidence="内核 TIFF 编码器不支持 lzw；"
                                           "请改用 deflate 或人工导出")
                    continue
                cm = spec.get("color_mode") or "RGB"
                if cm == "CMYK":
                    add_violation(env, "EXPORT_UNSUPPORTED", target=out_path,
                                  expected="RGB/GRAY TIFF", actual="CMYK",
                                  evidence="内核 TIFF 编码器不支持 CMYK；"
                                           "请人工在 Photoshop/Illustrator 转换")
                    continue
                dpi = float(spec["dpi"])
                px_w = max(1, int(round(spec["width_mm"] / 25.4 * dpi)))
                scale = px_w / doc["width"]
                if scale > vecdoc.MAX_SCALE:
                    add_violation(env, "EXPORT_UNSUPPORTED", target=out_path,
                                  expected="scale <= %g" % vecdoc.MAX_SCALE,
                                  actual=round(scale, 3),
                                  evidence="物理尺寸×dpi 超出确定性光栅化上限")
                    continue
                with tempfile.TemporaryDirectory(
                        prefix="figkit_exp_") as td:
                    tmp_png = os.path.join(td, "raster.png")
                    vecdoc.render_svg_to_png(svg, tmp_png, scale=scale, dpi=dpi)
                    im = img.decode_png(tmp_png)
                if cm == "GRAY" and im.mode != "L":
                    ch = 3 if im.mode == "RGB" else 4
                    g = bytearray(im.w * im.h)
                    for i in range(im.w * im.h):
                        base = i * ch
                        r, gg, b = (im.data[base], im.data[base + 1],
                                    im.data[base + 2])
                        g[i] = int(round(0.299 * r + 0.587 * gg + 0.114 * b))
                    im = img.Image(im.w, im.h, "L", g)
                img.encode_tiff(im, out_path, dpi=(dpi, dpi),
                                compression=comp)
            elif fmt == "pdf":
                blob = build_pdf(_scale_prims(doc["primitives"], s),
                                 page_w_pt, page_h_pt,
                                 color_mode=spec.get("color_mode") or "RGB")
                try:
                    with open(out_path, "wb") as fh:
                        fh.write(blob)
                except OSError as exc:
                    fail_command("FILE_UNWRITABLE", "PDF 写出失败: %s" % exc)
            else:
                blob = build_eps(_scale_prims(doc["primitives"], s),
                                 page_w_pt, page_h_pt,
                                 color_mode=spec.get("color_mode") or "RGB")
                try:
                    with open(out_path, "wb") as fh:
                        fh.write(blob)
                except OSError as exc:
                    fail_command("FILE_UNWRITABLE", "EPS 写出失败: %s" % exc)

            # --- 产出即预检：不合规产物不得静默交付 ---
            fspec = dict(spec)
            fspec["format"] = fmt
            checks, kind, _i = run_preflight_checks(fspec, out_path)
            report = preflight_report(fspec, spec_path, out_path, checks, kind)
            pre_path = os.path.join(outdir, "%s.%s.preflight.json"
                                    % (base_stem, fmt))
            try:
                with open(pre_path, "w", encoding="utf-8") as fh:
                    fh.write(json.dumps(report, ensure_ascii=False, indent=2))
            except OSError as exc:
                fail_command("FILE_UNWRITABLE", "preflight 写出失败: %s" % exc)
            exports[fmt] = {"path": os.path.abspath(out_path),
                            "preflight": os.path.abspath(pre_path),
                            "all_pass": report["all_pass"],
                            "failed_metrics": report["failed_metrics"]}
            if not report["all_pass"]:
                _checks_to_env(env, report, out_path)
            bind_artifact(env, out_path)
            bind_artifact(env, pre_path)

    env["metrics"]["exports"] = exports
    env["metrics"]["page_pt"] = [round(page_w_pt, 3), round(page_h_pt, 3)]
    env["metrics"]["scale_pt_per_unit"] = round(s, 6)
    if blocked:
        env["summary"] = "export blocked: %s" % ",".join(sorted(set(blocked)))
        env["next_actions"] += [
            "阻断原因见 violations；先修复 figure.svg 或放宽 spec，再重跑 export",
            "字体/CMYK/LZW 等超出纯标准库导出能力时：人工在 Illustrator/"
            "Inkscape 打开 figure.svg 导出，再用 figkit.py preflight 实测产物",
        ]
    elif not exports:
        env["summary"] = "nothing exported"
    else:
        bad = [f for f, e in exports.items() if not e["all_pass"]]
        env["summary"] = "exported %s%s" % (
            ",".join(exports), ("; preflight FAILED: %s" % ",".join(bad))
            if bad else "; preflight all pass")
        if bad:
            env["next_actions"].append(
                "产物已写出但预检未过：按 violations 修复后重新导出，"
                "禁止把未过预检的文件交付")


# ============================================================ 自检辅助 ======
def _selftest_roundtrip(tmpdir):
    """exportkit 自身的已知值守护（供 deliver.cmd_selftest 调用）。

    返回 (checks, failed)：checks=[{name,pass}]。"""
    checks = []

    def chk(name, ok):
        checks.append({"name": name, "pass": bool(ok)})

    # SVG -> PNG 尺寸/dpi 往返
    svg = os.path.join(tmpdir, "st.svg")
    svg_text = vecdoc.build_svg(
        100, 80,
        [{"tag": "line", "x1": 10, "y1": 10, "x2": 90, "y2": 70,
          "stroke": "#000000", "stroke_width": 1.5,
          "data": {"role": "data", "series": "s1"}}],
        [{"content": "AB 12", "x": 50, "y": 40, "font_size": 10,
          "anchor": "middle", "data": {"role": "label"}}],
        meta={"background": "#ffffff"})
    with open(svg, "w", encoding="utf-8") as fh:
        fh.write(svg_text)
    png = os.path.join(tmpdir, "st.png")
    res = vecdoc.render_svg_to_png(svg, png, scale=2.0, dpi=300)
    chk("render 尺寸==svg*scale", res["width"] == 200 and res["height"] == 160)
    info = img.read_png_info(png)
    chk("pHYs dpi≈300", info["dpi_x"] is not None
        and abs(info["dpi_x"] - 300) < 0.5)

    # 可编辑性判定已知例
    ed = vecdoc.svg_is_vector_editable(svg)
    chk("可编辑 SVG 零误杀", ed["text_as_text"]
        and not ed["has_embedded_raster"] and ed["data_elements"] >= 2)

    # 导出 PDF/EPS 自产自检（预检必须通过）
    doc = walk_svg_primitives(svg)
    spec, errs = normalize_spec({
        "format": "pdf", "width_mm": 25.4, "height_mm": 20.32,
        "color_mode": "RGB", "embed_fonts": True, "keep_vector": True,
        "min_line_width_pt": 0.5, "expected_text_count": 1,
        "transparency": "flatten"})
    chk("normalize_spec 无误", not errs)
    pw, ph = 25.4 / MM_PER_PT, 20.32 / MM_PER_PT
    scale = pw / doc["width"]
    prims = _scale_prims(doc["primitives"], scale)
    pdf = os.path.join(tmpdir, "st.pdf")
    with open(pdf, "wb") as fh:
        fh.write(build_pdf(prims, pw, ph))
    checks_pdf, kind_pdf, _ = run_preflight_checks(spec, pdf)
    applicable = [c for c in checks_pdf if c["applicable"]]
    chk("自产 PDF 预检全过", kind_pdf == "pdf"
        and all(c["pass"] for c in applicable))
    eps = os.path.join(tmpdir, "st.eps")
    spec_eps = dict(spec)
    spec_eps["format"] = "eps"
    with open(eps, "wb") as fh:
        fh.write(build_eps(prims, pw, ph))
    checks_eps, kind_eps, _ = run_preflight_checks(spec_eps, eps)
    applicable = [c for c in checks_eps if c["applicable"]]
    chk("自产 EPS 预检全过", kind_eps == "eps"
        and all(c["pass"] for c in applicable))

    # 畸形输入 -> FigkitError 不崩
    for name, blob in (("随机字节", bytes(range(256)) * 4),
                       ("截断 PDF", b"%PDF-1.4\n1 0 obj\n<<"),
                       ("截断 TIFF", b"II*\x00")):
        p = os.path.join(tmpdir, "bad.bin")
        with open(p, "wb") as fh:
            fh.write(blob)
        try:
            measure_artwork(p)
            chk("畸形输入 %s -> FigkitError" % name, False)
        except FigkitError:
            chk("畸形输入 %s -> FigkitError" % name, True)
    failed = [c for c in checks if not c["pass"]]
    return checks, failed


def _scale_prims(prims, s):
    out = []
    for p in prims:
        q = dict(p)
        if "pts" in p:
            q["pts"] = [(x * s, y * s) for x, y in p["pts"]]
        if p["kind"] == "bezier":
            q["start"] = (p["start"][0] * s, p["start"][1] * s)
            q["segs"] = [((a[0] * s, a[1] * s), (b[0] * s, b[1] * s),
                          (c[0] * s, c[1] * s)) for a, b, c in p["segs"]]
        if p["kind"] == "text":
            q["x"], q["y"] = p["x"] * s, p["y"] * s
            q["font_size"] = p["font_size"] * s
        if "sw" in p:
            q["sw"] = p["sw"] * s
        out.append(q)
    return out
