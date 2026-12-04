#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench：preflight_tool 六个子命令 + export_artwork 端到端的
正向零误杀 + 变异必命中。仅使用标准库在临时目录合成 TIFF/PDF/EPS/JSON
夹具（逐字节构造真实文件），不包含组织方正式测试答案。
e2e 段在 matplotlib/PIL 可用时执行，否则跳过（不影响标准库机检全绿）。"""
import copy
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
TOOL = os.path.join(ROOT, "scripts", "preflight_tool.py")
EXPORT = os.path.join(ROOT, "scripts", "export_artwork.py")
TMP = tempfile.mkdtemp(prefix="preflight-bench-")
checks = []


def run(tool, *args):
    r = subprocess.run([sys.executable, tool, *map(str, args)],
                       capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:400], "stderr": r.stderr[:400]}


def add(name, condition, detail=""):
    checks.append((name, bool(condition), detail))


def dump(name, obj):
    p = os.path.join(TMP, name)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    return p


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


# ============================================================== 夹具构造（纯标准库逐字节）

def build_tiff(path, w, h, dpi=600.0, compression=1, photometric=2, spp=3,
               border=False, truncate=0):
    """小端 TIFF：8bit、单条带、白底；border=True 画 2px 黑框模拟边缘内容被裁。"""
    px = bytearray(b"\xff" * (w * h * spp))
    if border:
        for x in range(w):
            for y in (0, 1, h - 2, h - 1):
                o = (y * w + x) * spp
                px[o:o + spp] = b"\x00" * spp
        for y in range(h):
            for x in (0, 1, w - 2, w - 1):
                o = (y * w + x) * spp
                px[o:o + spp] = b"\x00" * spp
    n_entries = 12
    ifd_off = 8
    data_off = ifd_off + 2 + 12 * n_entries + 4
    bits_off = data_off
    xres_off = bits_off + 2 * spp
    yres_off = xres_off + 8
    px_off = yres_off + 8

    def entry(tag, typ, cnt, val):
        return struct.pack("<HHI", tag, typ, cnt) + val

    def rat(v):
        return struct.pack("<II", int(v * 1000), 1000)

    entries = [
        entry(256, 4, 1, struct.pack("<I", w)),
        entry(257, 4, 1, struct.pack("<I", h)),
        entry(258, 3, spp, struct.pack("<I", bits_off) if spp > 2
              else struct.pack("<HH", 8, 8) + b"\x00\x00"),
        entry(259, 3, 1, struct.pack("<H", compression) + b"\x00\x00"),
        entry(262, 3, 1, struct.pack("<H", photometric) + b"\x00\x00"),
        entry(273, 4, 1, struct.pack("<I", px_off)),
        entry(277, 3, 1, struct.pack("<H", spp) + b"\x00\x00"),
        entry(278, 4, 1, struct.pack("<I", h)),
        entry(279, 4, 1, struct.pack("<I", len(px))),
        entry(282, 5, 1, struct.pack("<I", xres_off)),
        entry(283, 5, 1, struct.pack("<I", yres_off)),
        entry(296, 3, 1, struct.pack("<H", 2) + b"\x00\x00"),
    ]
    out = [b"II", struct.pack("<HI", 42, ifd_off),
           struct.pack("<H", n_entries), b"".join(entries),
           struct.pack("<I", 0),
           struct.pack("<" + "H" * spp, *([8] * spp)), rat(dpi), rat(dpi),
           bytes(px)]
    data = b"".join(out)
    if truncate:
        data = data[:len(data) - truncate]
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def build_pdf(path, width_pt=255.118, height_pt=170.079, *, font="Helvetica",
              embed=True, content_extra="", linewidth=0.7, points_ok=True,
              image=False, transparency=False, eof=True, flate=True,
              color=b"/DeviceRGB CS\n"):
    """最小合法结构 PDF（对象 + MediaBox + 内容流 + %%EOF）。"""
    pts = b"10 10 m %f %f l\n" % (width_pt - 10, height_pt - 10) if points_ok \
        else b"-50 -50 m %f %f l\n" % (width_pt + 80, height_pt + 90)
    extg = b"/GS1 gs\n" if transparency else b""
    img_do = b"q 50 0 0 50 20 20 cm /Im1 Do Q\n" if image else b""
    content = (color + b"%f w\n" % linewidth + pts + b"S\n" + extg + img_do +
               b"q 1 0 0 1 30 30 cm\nBT /F1 8 Tf 0 0 Td (alpha=0.5) Tj ET\nQ\n")
    stream = zlib.compress(content) if flate else content
    filt = b"/Filter /FlateDecode " if flate else b""
    objs = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    xobj = b" /XObject << /Im1 7 0 R >>" if image else b""
    extgr = b" /ExtGState << /GS1 8 0 R >>" if transparency else b""
    objs.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %f %f] "
                 "/Contents 4 0 R /Resources << /Font << /F1 5 0 R >>%s%s >> >>"
                 % (width_pt, height_pt, xobj.decode(), extgr.decode())).encode())
    objs.append(b"<< " + filt + b"/Length " + str(len(stream)).encode() +
                b" >>\nstream\n" + stream + b"\nendstream")
    desc = b" /FontDescriptor 6 0 R" if not embed else b" /FontDescriptor 6 0 R"
    objs.append(("<< /Type /Font /Subtype /Type1 /BaseFont /%s%s >>"
                 % (font, desc.decode())).encode())
    ff = b" /FontFile2 9 0 R" if embed else b""
    objs.append(("<< /Type /FontDescriptor /FontName /%s /Flags 4 /FontBBox "
                 "[0 -200 1000 900] /ItalicAngle 0 /Ascent 800 /Descent -200 "
                 "/CapHeight 700 /StemV 80%s >>" % (font, ff.decode())).encode())
    if image:
        objs.append(b"<< /Type /XObject /Subtype /Image /Width 4 /Height 4 "
                    b"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Length 48 >>\nstream\n"
                    + bytes(48) + b"\nendstream")
    if transparency:
        objs.append(b"<< /Type /ExtGState /ca 0.5 /CA 0.5 >>")
    if embed:
        objs.append(b"<< /Length 64 /Length1 64 >>\nstream\n" + bytes(64) + b"\nendstream")
    body = b"%PDF-1.4\n"
    for i, o in enumerate(objs, 1):
        body += ("%d 0 obj\n" % i).encode() + o + b"\nendobj\n"
    body += b"trailer\n<< /Root 1 0 R >>\nstartxref\n0\n"
    if eof:
        body += b"%%EOF\n"
    with open(path, "wb") as fh:
        fh.write(body)
    return path


def build_eps(path, w_pt=255.118, h_pt=170.079, *, linewidth=0.7,
              color="rgb", image=False, outside=False, text_ops=3, eof=True):
    lines = ["%!PS-Adobe-3.0 EPSF-3.0",
             "%%%%BoundingBox: 0 0 %d %d" % (int(w_pt + 0.5), int(h_pt + 0.5)),
             "%%%%HiResBoundingBox: 0.0 0.0 %f %f" % (w_pt, h_pt),
             "%%BeginProlog",
             "/mpldict 4 dict def",
             "mpldict begin",
             "/m { moveto } bind def",
             "/l { lineto } bind def",
             "/c { curveto } bind def",
             "%%BeginResource: font MyFont",
             "10 dict begin /FontName /MyFont def /FontType 3 def "
             "/CharStrings 1 dict dup begin /.notdef 0 def currentdict end definefont pop",
             "%%EndResource",
             "%%EndProlog",
             "%.3f setlinewidth" % linewidth,
             {"rgb": "0.2 0.4 0.6 setrgbcolor",
              "cmyk": "0.1 0.2 0.3 0.4 setcmykcolor",
              "gray": "0.5 setgray"}[color]]
    if outside:
        lines.append("%.2f %.2f m" % (-40.0, h_pt + 60.0))
        lines.append("10 10 l")
    else:
        lines.append("10 10 m")
        lines.append("%.2f %.2f l" % (w_pt - 10, h_pt - 10))
    lines.append("0 10 20 20 30 40 c")
    for i in range(text_ops):
        lines.append("0 0 m /g%d glyphshow" % i)
    if image:
        lines.append("4 4 8 [4 0 0 -4 0 4] {currentfile 48 string readhexstring pop} image")
    if eof:
        lines.append("showpage")
    with open(path, "w", encoding="latin-1") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


# ============================================================== 固定样例
SPEC_TIFF = {"file_name": "fig1.tiff", "format": "tiff",
             "width_mm": 75.0, "height_mm": 50.0, "dpi": 600,
             "color_mode": "RGB", "compression": "lzw",
             "transparency": "flatten", "max_file_size_kb": 40960}
# 75mm@600dpi = 1771.65 -> 1772 px; 50mm -> 1181 px
tiff_good = build_tiff(os.path.join(TMP, "fig1.tiff"), 1772, 1181,
                       dpi=600.0, compression=5, photometric=2, spp=3)
spec_tiff_p = dump("spec_tiff.json", SPEC_TIFF)

SPEC_PDF = {"file_name": "fig1.pdf", "format": "pdf",
            "width_mm": 90.0, "height_mm": 60.0, "color_mode": "RGB",
            "font_family": "Helvetica", "embed_fonts": True,
            "min_line_width_pt": 0.5, "keep_vector": True,
            "transparency": "flatten", "max_file_size_kb": 2048,
            "expected_text_count": 1}
pdf_good = build_pdf(os.path.join(TMP, "fig1.pdf"))
spec_pdf_p = dump("spec_pdf.json", SPEC_PDF)

SPEC_EPS = {"file_name": "fig1.eps", "format": "eps",
            "width_mm": 90.0, "height_mm": 60.0, "color_mode": "RGB",
            "font_family": "MyFont", "embed_fonts": True,
            "min_line_width_pt": 0.5, "keep_vector": True,
            "transparency": "flatten", "expected_text_count": 3}
eps_good = build_eps(os.path.join(TMP, "fig1.eps"))
spec_eps_p = dump("spec_eps.json", SPEC_EPS)


def metric(d, name):
    for c in d.get("checks", []):
        if c["metric"] == name:
            return c
    return None


def failed_metrics(d):
    return {c["metric"] for c in d.get("checks", [])
            if c.get("applicable") and c.get("pass") is False}


# ============================================================== spec（4）
rc, d = run(TOOL, "spec", spec_tiff_p)
add("spec正向:合法技术要求零误杀", rc == 0 and d.get("ok"), str(d))

bad = copy.deepcopy(SPEC_TIFF); bad["format"] = "png"; bad["file_name"] = "f.png"
rc, d = run(TOOL, "spec", dump("spec_bad_fmt.json", bad))
add("spec变异:不支持的格式必命中",
    rc == 1 and any(e["code"] == "SPEC_FORMAT_UNSUPPORTED" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(SPEC_TIFF); bad["file_name"] = "fig1.pdf"
rc, d = run(TOOL, "spec", dump("spec_bad_name.json", bad))
add("spec变异:file_name与format不一致必命中",
    rc == 1 and any(e["code"] == "SPEC_NAME_FORMAT_MISMATCH" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(SPEC_TIFF); bad["dpi"] = -300
rc, d = run(TOOL, "spec", dump("spec_bad_dpi.json", bad))
add("spec变异:非法dpi必命中",
    rc == 1 and any(e["code"] == "SPEC_VALUE_INVALID" and e["locator"] == "dpi"
                    for e in d.get("errors", [])), str(d))

# ============================================================== check/TIFF（10）
rc, d = run(TOOL, "check", spec_tiff_p, tiff_good)
add("check正向:合规TIFF全部指标零误杀",
    rc == 0 and d.get("all_pass") and not failed_metrics(d), str(failed_metrics(d)) + str(d.get("fatal_errors")))

t = build_tiff(os.path.join(TMP, "dpi300.tiff"), 1772, 1181, dpi=300.0, compression=5)
rc, d = run(TOOL, "check", spec_tiff_p, t)
add("check变异:TIFF分辨率不符必命中", rc == 1 and metric(d, "dpi") and metric(d, "dpi")["pass"] is False
    and metric(d, "dpi")["measured"] == 300.0, str(metric(d, "dpi")))

t = build_tiff(os.path.join(TMP, "fakedpi.tiff"), 886, 591, dpi=600.0, compression=5)
rc, d = run(TOOL, "check", spec_tiff_p, t)
add("check变异:只改dpi标签无真实像素必命中(DPI_TAG_WITHOUT_PIXELS)",
    rc == 1 and metric(d, "pixel_dimensions_match_dpi")["pass"] is False, str(metric(d, "pixel_dimensions_match_dpi")))

t = build_tiff(os.path.join(TMP, "wide.tiff"), 2126, 1181, dpi=600.0, compression=5)  # 90mm宽
rc, d = run(TOOL, "check", spec_tiff_p, t)
add("check变异:TIFF物理尺寸不符必命中", rc == 1 and metric(d, "width_mm")["pass"] is False, str(metric(d, "width_mm")))

t = build_tiff(os.path.join(TMP, "nocomp.tiff"), 1772, 1181, dpi=600.0, compression=1)
rc, d = run(TOOL, "check", spec_tiff_p, t)
add("check变异:TIFF压缩方式不符必命中", rc == 1 and metric(d, "compression")["pass"] is False
    and metric(d, "compression")["measured"] == "none", str(metric(d, "compression")))

t = build_tiff(os.path.join(TMP, "cmyk.tiff"), 1772, 1181, dpi=600.0, compression=5, photometric=5, spp=4)
rc, d = run(TOOL, "check", spec_tiff_p, t)
add("check变异:TIFF颜色模式CMYK当RGB必命中", rc == 1 and metric(d, "color_mode")["pass"] is False
    and metric(d, "color_mode")["measured"] == "CMYK", str(metric(d, "color_mode")))

bad_spec = copy.deepcopy(SPEC_TIFF); bad_spec["max_file_size_kb"] = 1
rc, d = run(TOOL, "check", dump("spec_tiny.json", bad_spec), tiff_good)
add("check变异:文件大小超限必命中", rc == 1 and metric(d, "file_size_bytes")["pass"] is False, str(metric(d, "file_size_bytes")))

t = build_tiff(os.path.join(TMP, "corrupt.tiff"), 1772, 1181, dpi=600.0, compression=5, truncate=9000000)
rc, d = run(TOOL, "check", spec_tiff_p, t)
add("check变异:TIFF截断打不开必命中不静默",
    rc == 1 and d.get("fatal_errors") and metric(d, "file_readable")["pass"] is False, str(d.get("fatal_errors")))

t = build_tiff(os.path.join(TMP, "border.tiff"), 1772, 1181, dpi=600.0, compression=1, border=True)
spec_nc = copy.deepcopy(SPEC_TIFF); spec_nc["compression"] = "none"
rc, d = run(TOOL, "check", dump("spec_nc.json", spec_nc), t)
add("check变异:边缘内容被裁(黑框)必命中",
    rc == 1 and metric(d, "edge_clipping")["pass"] is False and metric(d, "edge_clipping")["measured"] > 0.01,
    str(metric(d, "edge_clipping")))

rc, d = run(TOOL, "check", spec_pdf_p, tiff_good)  # 要求 pdf 但文件是 tiff
add("check变异:文件格式与要求不符(魔数嗅探)必命中",
    rc == 1 and metric(d, "format")["pass"] is False and metric(d, "format")["measured"] == "tiff",
    str(metric(d, "format")))

# ============================================================== check/PDF（10）
rc, d = run(TOOL, "check", spec_pdf_p, pdf_good)
add("check正向:合规PDF全部指标零误杀",
    rc == 0 and d.get("all_pass") and not failed_metrics(d), str(failed_metrics(d)) + str(d.get("fatal_errors")))

p = build_pdf(os.path.join(TMP, "wide.pdf"), width_pt=340.157)  # 120mm
rc, d = run(TOOL, "check", spec_pdf_p, p)
add("check变异:PDF物理尺寸(MediaBox)不符必命中", rc == 1 and metric(d, "width_mm")["pass"] is False, str(metric(d, "width_mm")))

p = build_pdf(os.path.join(TMP, "noembed.pdf"), embed=False)
rc, d = run(TOOL, "check", spec_pdf_p, p)
add("check变异:PDF字体未嵌入必命中", rc == 1 and metric(d, "fonts_embedded")["pass"] is False, str(metric(d, "fonts_embedded")))

p = build_pdf(os.path.join(TMP, "courier.pdf"), font="Courier")
rc, d = run(TOOL, "check", spec_pdf_p, p)
add("check变异:PDF字体族不符必命中", rc == 1 and metric(d, "font_family")["pass"] is False
    and metric(d, "font_family")["measured"] == ["Courier"], str(metric(d, "font_family")))

p = build_pdf(os.path.join(TMP, "hairline.pdf"), linewidth=0.2)
rc, d = run(TOOL, "check", spec_pdf_p, p)
add("check变异:PDF线宽低于下限必命中", rc == 1 and metric(d, "min_line_width_pt")["pass"] is False
    and abs(metric(d, "min_line_width_pt")["measured"] - 0.2) < 1e-6, str(metric(d, "min_line_width_pt")))

p = build_pdf(os.path.join(TMP, "outside.pdf"), points_ok=False)
rc, d = run(TOOL, "check", spec_pdf_p, p)
add("check变异:PDF内容越出页面(边缘裁切)必命中",
    rc == 1 and metric(d, "content_within_page")["pass"] is False, str(metric(d, "content_within_page")))

p = build_pdf(os.path.join(TMP, "raster.pdf"), image=True)
rc, d = run(TOOL, "check", spec_pdf_p, p)
add("check变异:PDF矢量被栅格化必命中", rc == 1 and metric(d, "vector_preserved")["pass"] is False,
    str(metric(d, "vector_preserved")))

p = build_pdf(os.path.join(TMP, "alpha.pdf"), transparency=True)
rc, d = run(TOOL, "check", spec_pdf_p, p)
add("check变异:要求压平但PDF保留透明必命中",
    rc == 1 and metric(d, "transparency")["pass"] is False and metric(d, "transparency")["measured"] == "preserved",
    str(metric(d, "transparency")))

p = build_pdf(os.path.join(TMP, "noeof.pdf"), eof=False)
rc, d = run(TOOL, "check", spec_pdf_p, p)
add("check变异:PDF缺%%EOF打不开必命中不静默",
    rc == 1 and d.get("fatal_errors") and metric(d, "file_readable")["pass"] is False, str(d.get("fatal_errors")))

bad_spec = copy.deepcopy(SPEC_PDF); bad_spec["expected_text_count"] = 5
rc, d = run(TOOL, "check", dump("spec_manytext.json", bad_spec), pdf_good)
add("check变异:PDF文字缺失(文本算子不足)必命中",
    rc == 1 and metric(d, "text_render_ops")["pass"] is False and metric(d, "text_render_ops")["measured"] == 1,
    str(metric(d, "text_render_ops")))

# ============================================================== check/EPS（8）
rc, d = run(TOOL, "check", spec_eps_p, eps_good)
add("check正向:合规EPS全部指标零误杀",
    rc == 0 and d.get("all_pass") and not failed_metrics(d), str(failed_metrics(d)) + str(d.get("fatal_errors")))

p = build_eps(os.path.join(TMP, "wide.eps"), w_pt=340.157)
rc, d = run(TOOL, "check", spec_eps_p, p)
add("check变异:EPS物理尺寸(BoundingBox)不符必命中", rc == 1 and metric(d, "width_mm")["pass"] is False, str(metric(d, "width_mm")))

p = build_eps(os.path.join(TMP, "hairline.eps"), linewidth=0.2)
rc, d = run(TOOL, "check", spec_eps_p, p)
add("check变异:EPS线宽低于下限必命中", rc == 1 and metric(d, "min_line_width_pt")["pass"] is False, str(metric(d, "min_line_width_pt")))

p = build_eps(os.path.join(TMP, "cmyk.eps"), color="cmyk")
rc, d = run(TOOL, "check", spec_eps_p, p)
add("check变异:EPS颜色模式CMYK当RGB必命中", rc == 1 and metric(d, "color_mode")["pass"] is False
    and metric(d, "color_mode")["measured"] == "CMYK", str(metric(d, "color_mode")))

p = build_eps(os.path.join(TMP, "raster.eps"), image=True)
rc, d = run(TOOL, "check", spec_eps_p, p)
add("check变异:EPS矢量被栅格化必命中", rc == 1 and metric(d, "vector_preserved")["pass"] is False,
    str(metric(d, "vector_preserved")))

p = build_eps(os.path.join(TMP, "notext.eps"), text_ops=1)
rc, d = run(TOOL, "check", spec_eps_p, p)
add("check变异:EPS文字缺失(算子不足)必命中",
    rc == 1 and metric(d, "text_render_ops")["pass"] is False and metric(d, "text_render_ops")["measured"] == 1,
    str(metric(d, "text_render_ops")))

p = build_eps(os.path.join(TMP, "outside.eps"), outside=True)
rc, d = run(TOOL, "check", spec_eps_p, p)
add("check变异:EPS内容越出页面框必命中",
    rc == 1 and metric(d, "content_within_page")["pass"] is False, str(metric(d, "content_within_page")))

p = build_eps(os.path.join(TMP, "noeof.eps"), eof=False)
rc, d = run(TOOL, "check", spec_eps_p, p)
add("check变异:EPS截断(无showpage)必命中不静默",
    rc == 1 and d.get("fatal_errors") and metric(d, "file_readable")["pass"] is False, str(d.get("fatal_errors")))

# ============================================================== verify（5）
pre_p = os.path.join(TMP, "preflight_pdf.json")
rc, d = run(TOOL, "check", spec_pdf_p, pdf_good, "--out", pre_p)
rc, d = run(TOOL, "verify", pre_p, pdf_good, "--spec", spec_pdf_p)
add("verify正向:真实预检报告零误杀", rc == 0 and d.get("ok") and d.get("rerun_all_pass"), str(d))

pre = json.load(open(pre_p, encoding="utf-8"))
bad = copy.deepcopy(pre)
for c in bad["checks"]:
    if c["metric"] == "width_mm":
        c["measured"] = 88.888  # 手改实测值迎检（真实实测为 90.0）
rc, d = run(TOOL, "verify", dump("pre_lie1.json", bad), pdf_good, "--spec", spec_pdf_p)
add("verify变异:手改measured必命中", rc == 1 and any(
    p_["code"] == "PREFLIGHT_MEASURED_MISMATCH" for p_ in d.get("problems", [])), str(d.get("problems")))

bad = copy.deepcopy(pre)
bad["all_pass"] = False  # 各单项均通过却汇总 false（汇总数非实测重算）
rc, d = run(TOOL, "verify", dump("pre_lie2.json", bad), pdf_good, "--spec", spec_pdf_p)
add("verify变异:all_pass汇总造假必命中", rc == 1 and any(
    p_["code"] == "PREFLIGHT_ALLPASS_MISMATCH" for p_ in d.get("problems", [])), str(d.get("problems")))

bad = copy.deepcopy(pre)
bad["compatibility_note"] = "verified in Adobe Illustrator 2026"
rc, d = run(TOOL, "verify", dump("pre_lie3.json", bad), pdf_good, "--spec", spec_pdf_p)
add("verify变异:未实测声称外部软件已验证必命中", rc == 1 and any(
    p_["code"] == "CLAIM_WITHOUT_MEASUREMENT" for p_ in d.get("problems", [])), str(d.get("problems")))

bad = copy.deepcopy(pre)
bad["file"]["sha256"] = "0" * 64
rc, d = run(TOOL, "verify", dump("pre_lie4.json", bad), pdf_good, "--spec", spec_pdf_p)
add("verify变异:报告张冠李戴(文件哈希不符)必命中", rc == 1 and any(
    p_["code"] == "PREFLIGHT_FILE_MISMATCH" for p_ in d.get("problems", [])), str(d.get("problems")))

# ============================================================== audit（5）
fig_script = os.path.join(ROOT, "examples", "minimal", "make_figure.py")
RESULT = {"status": "ok", "skill_version": "1.0.0",
          "artifacts": {"file": {"path": pdf_good, "sha256": sha(pdf_good)},
                        "preflight": {"path": pre_p, "sha256": sha(pre_p)}},
          "preflight_summary": {"all_pass": True, "failed_metrics": [],
                                "checks_total": len(pre["checks"]), "fatal_errors": []},
          "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                  "python_version": sys.version.split()[0],
                  "started_at": "2026-12-04T00:00:00Z"},
          "lineage": {"inputs": [
              {"path": fig_script, "sha256": sha(fig_script), "role": "figure_script"},
              {"path": spec_pdf_p, "sha256": sha(spec_pdf_p), "role": "requirements"}]},
          "gain": {"measured_by": "python3 scripts/preflight_tool.py gain b.json r.json"},
          "issues": [], "unchecked": [], "change_log": []}
res_p = dump("result_good.json", RESULT)
rc, d = run(TOOL, "audit", res_p)
add("audit正向:合规交付零误杀", rc == 0 and d.get("ok"), str(d))

bad = copy.deepcopy(RESULT); bad["artifacts"]["file"]["path"] = os.path.join(TMP, "ghost.pdf")
rc, d = run(TOOL, "audit", dump("r_miss.json", bad))
add("audit变异:产物文件缺失必命中", rc == 1 and any(
    e["code"] == "ARTIFACT_MISSING" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(RESULT); bad["artifacts"]["file"]["sha256"] = "0" * 64
rc, d = run(TOOL, "audit", dump("r_hash.json", bad))
add("audit变异:产物SHA256造假必命中", rc == 1 and any(
    e["code"] == "ARTIFACT_HASH_MISMATCH" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(RESULT); bad["preflight_summary"]["failed_metrics"] = ["dpi"]
rc, d = run(TOOL, "audit", dump("r_summ.json", bad))
add("audit变异:result摘要与真实preflight不符必命中", rc == 1 and any(
    e["code"] == "RESULT_PREFLIGHT_MISMATCH" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(RESULT); bad["run"].pop("tool_version")
rc, d = run(TOOL, "audit", dump("r_ver.json", bad))
add("audit变异:缺工具版本字段必命中", rc == 1 and any(
    e["code"] == "VERSION_FIELD_MISSING" for e in d.get("errors", [])), str(d))

# ============================================================== gain（2）
base_r = copy.deepcopy(RESULT)
base_r["preflight_summary"] = {"all_pass": False, "failed_metrics": ["dpi", "compression"]}
rc, d = run(TOOL, "gain", dump("g_base.json", base_r), dump("g_skill.json", RESULT))
add("gain正向:同输入对照机算增量",
    rc == 0 and d.get("ok") and d["metrics"]["failed_count"]["delta"] == -2
    and d["metrics"]["all_pass"]["skill"] is True, str(d))

bad = copy.deepcopy(RESULT)
bad["lineage"]["inputs"][0]["sha256"] = "1" * 64
rc, d = run(TOOL, "gain", dump("g_base2.json", base_r), dump("g_bad.json", bad))
add("gain变异:不同输入快照拒绝比较", rc == 1 and d.get("error") == "GAIN_UNFAIR_COMPARISON", str(d))

# ============================================================== init（1）
init_dir = os.path.join(TMP, "init-out")
rc, d = run(TOOL, "init", "--out", init_dir)
rc2, d2 = run(TOOL, "spec", os.path.join(init_dir, "requirements.json"))
add("init正向:生成模板可直接过spec校验闭环",
    rc == 0 and len(d.get("written", [])) == 3 and rc2 == 0 and d2.get("ok"), str(d) + str(d2))

# ============================================================== e2e（matplotlib/PIL 可用时，4）
try:
    import matplotlib  # noqa
    import PIL  # noqa
    E2E = True
except Exception:
    E2E = False

if E2E:
    ex_req = os.path.join(ROOT, "examples", "minimal", "requirements.json")
    ex_fig = os.path.join(ROOT, "examples", "minimal", "make_figure.py")
    out_t = os.path.join(TMP, "e2e-tiff")
    rc, d = run(EXPORT, ex_req, ex_fig, out_t)
    pre_t = os.path.join(out_t, "preflight.json")
    ok_t = rc == 0 and d.get("status") == "ok" and os.path.exists(pre_t)
    add("e2e正向:TIFF全管线(导出+实测预检)all_pass", ok_t, str(d)[:300])

    rc, d = run(TOOL, "verify", pre_t, os.path.join(out_t, "kinetics.tiff"), "--spec", ex_req)
    add("e2e正向:TIFF预检报告经verify重跑核验真实", rc == 0 and d.get("ok"), str(d)[:300])

    rc, d = run(TOOL, "audit", os.path.join(out_t, "result.json"))
    add("e2e正向:TIFF交付result.json过audit", rc == 0 and d.get("ok"), str(d)[:300])

    spec_pdf_e = dump("req_e2e_pdf.json", dict(json.load(open(ex_req, encoding="utf-8")),
                                               **{"file_name": "k.pdf", "format": "pdf",
                                                  "keep_vector": True, "dpi": None,
                                                  "compression": None}))
    spec_pdf = json.load(open(spec_pdf_e, encoding="utf-8"))
    spec_pdf.pop("dpi", None); spec_pdf.pop("compression", None)
    spec_pdf_e = dump("req_e2e_pdf.json", spec_pdf)
    out_p = os.path.join(TMP, "e2e-pdf")
    rc, d = run(EXPORT, spec_pdf_e, ex_fig, out_p)
    ok_p = rc == 0 and d.get("status") == "ok"
    add("e2e正向:PDF全管线(矢量+字体嵌入实测)all_pass", ok_p, str(d)[:300])

    spec_eps_e = copy.deepcopy(spec_pdf)
    spec_eps_e.update({"file_name": "k.eps", "format": "eps"})
    spec_eps_e = dump("req_e2e_eps.json", spec_eps_e)
    out_e = os.path.join(TMP, "e2e-eps")
    rc, d = run(EXPORT, spec_eps_e, ex_fig, out_e)
    ok_e = rc == 0 and d.get("status") == "ok"
    add("e2e正向:EPS全管线(线宽/页面框/文本算子实测)all_pass", ok_e, str(d)[:300])
else:
    print("SKIP: matplotlib/PIL 不可用，跳过 e2e 段（标准库机检段不受影响）")

# ============================================================== 汇总
ok = sum(1 for _, c, _ in checks if c)
for name, c, detail in checks:
    print(("PASS" if c else "FAIL"), name, ("| " + detail if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
