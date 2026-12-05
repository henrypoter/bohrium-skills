#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py — sci-figure / figkit 回归 bench（黑盒）。

用法:
    python3 bench/bench_run.py

设计铁律:
  * 纯标准库; 只经 subprocess 调 scripts/figkit.py, 绝不 import 引擎内部函数。
  * 全部夹具在临时目录现场合成 (自含, 不依赖 samples/), 跑完清理。
  * 每个命令至少 1 个正向零误杀 + 1 个变异必命中 (声明必须命中的拦截码)。
  * 每次调用断言: 退出码 / status / violations code / stderr 无 "Traceback"。
  * 末尾打印 "PASS x/y" 并 exit(0/1)。

覆盖 (19 命令):
  check style / check graph / check text / check diff / check chain /
  check vector / check consistency / check data / check fidelity /
  stats / calibrate / render / vector / export / preflight /
  audit / gain / spec / selftest
"""
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
FIGKIT = os.path.normpath(os.path.join(HERE, "..", "scripts", "figkit.py"))

RESULTS = []   # [(name, ok, detail)]
FX = {}        # 共享夹具路径 (tmpdir 内)


# ----------------------------------------------------------------- 小内核
def write_png(path, w, h, pixels):
    """最小 PNG 编码器 (RGB8, 纯 zlib/struct), 供 diff/chain/fidelity 夹具。"""
    raw = b"".join(b"\x00" + bytes(pixels[y * w * 3:(y + 1) * w * 3])
                   for y in range(h))

    def chunk(typ, data):
        return (struct.pack(">I", len(data)) + typ + data
                + struct.pack(">I", zlib.crc32(typ + data) & 0xffffffff))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
                 + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def canvas(w, h, color=(255, 255, 255)):
    return bytearray(bytes(color) * (w * h))


def fill_rect(px, w, rect, color):
    x, y, rw, rh = rect
    for yy in range(y, y + rh):
        for xx in range(x, x + rw):
            i = (yy * w + xx) * 3
            px[i:i + 3] = bytes(color)


def patch_tiff_dpi(src, dst, new_dpi):
    """只改 TIFF XResolution/YResolution 有理数标签, 像素一个不动
    (模拟「只改 dpi 标签冒充高分辨率」)。"""
    data = bytearray(open(src, "rb").read())
    bo = "<" if data[:2] == b"II" else ">"
    _magic, ifd_off = struct.unpack(bo + "HI", data[2:8])
    n, = struct.unpack(bo + "H", data[ifd_off:ifd_off + 2])
    patched = 0
    for i in range(n):
        e = ifd_off + 2 + i * 12
        tag, typ, cnt = struct.unpack(bo + "HHI", data[e:e + 8])
        if tag in (282, 283) and typ == 5 and cnt == 1:
            off, = struct.unpack(bo + "I", data[e + 8:e + 12])
            struct.pack_into(bo + "II", data, off, new_dpi, 1)
            patched += 1
    if patched != 2:
        raise AssertionError("TIFF 分辨率标签定位失败 (patched=%d)" % patched)
    with open(dst, "wb") as fh:
        fh.write(bytes(data))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for blk in iter(lambda: fh.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def wjson(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    return path


def wtext(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


# ----------------------------------------------------------------- 调用封装
def run_fig(args):
    """黑盒调用 figkit; 返回 (rc, envelope|None, stderr)。Traceback 即失败。"""
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run([sys.executable, FIGKIT] + [str(a) for a in args],
                          capture_output=True, text=True, cwd=FX["tmp"],
                          env=env, timeout=300)
    if "Traceback" in proc.stderr:
        raise AssertionError("stderr 出现 Traceback: %s" % proc.stderr[:400])
    env_out = None
    out = proc.stdout.strip()
    if out:
        try:
            env_out = json.loads(out)
        except ValueError:
            raise AssertionError("stdout 不是 JSON 信封: %s" % out[:300])
    return proc.returncode, env_out, proc.stderr


def codes_of(env):
    return [v.get("code") for v in (env or {}).get("violations", [])]


def expect(args, rc, status=None, must=(), name=""):
    """调用并断言: 退出码 / status / 必中拦截码; 返回信封。"""
    got_rc, env, _err = run_fig(args)
    assert got_rc == rc, "%s: 退出码 %d != %d (env=%s)" % (
        name, got_rc, rc, json.dumps(env, ensure_ascii=False)[:400])
    if status is not None:
        assert env and env.get("status") == status, \
            "%s: status=%r != %r" % (name, (env or {}).get("status"), status)
    if rc in (0, 1):
        assert env is not None, "%s: 缺 JSON 信封" % name
    got = set(codes_of(env))
    for c in must:
        assert c in got, "%s: 必中码 %s 未命中 (violations=%s)" % (
            name, c, sorted(got))
    if status == "pass":
        assert not codes_of(env), "%s: 正向零误杀失败, violations=%s" % (
            name, codes_of(env))
    return env


# ----------------------------------------------------------------- 用例注册
def case(name):
    def deco(fn):
        RESULTS.append([name, fn])
        return fn
    return deco


def fx_path(*parts):
    return os.path.join(FX["tmp"], *parts)


# ============================================================ 夹具现场合成
def build_fixtures():
    tmp = FX["tmp"]

    # ---- stats / check data: 3 独立个体 × 2 技术重复
    wtext(fx_path("raw.csv"),
          "group,subject,rep,value\n"
          "Control,S1,r1,2.1\nControl,S1,r2,2.3\n"
          "Control,S2,r1,3.0\nControl,S2,r2,3.2\n"
          "Control,S3,r1,4.1\nControl,S3,r2,3.9\n")
    wjson(fx_path("design.json"),
          {"columns": {"group": "group", "replicate": "subject",
                       "value": "value"},
           "scale": "linear", "error_bar": "sem"})
    # 每组个体均值: (2.2, 3.1, 4.0) -> mean 3.1, geomean = (2.2*3.1*4.0)^(1/3)
    FX["group_mean"] = 3.1
    FX["group_geomean"] = (2.2 * 3.1 * 4.0) ** (1.0 / 3.0)
    d = json.load(open(fx_path("design.json")))
    d["claims"] = {"groups": {"Control": {"n": 6}}}          # n 虚报
    wjson(fx_path("design_badn.json"), d)
    d = json.load(open(fx_path("design.json")))
    d["claims"] = {"groups": {"Control": {"mean": FX["group_geomean"]}}}
    wjson(fx_path("design_geo.json"), d)                     # 几何冒充算术
    wtext(fx_path("caption.txt"),
          "Mean response, n = 3 independent subjects, arithmetic mean.\n")
    wtext(fx_path("caption_bad.txt"),
          "n = 6 per group, geometric mean shown.\n")
    wjson(fx_path("result_tampered.json"),
          {"metrics": {"summary": {"groups": {"Control": {"n": 3,
                                                         "mean": 9.99}}}}})

    # ---- vector / render / export 源数据
    wtext(fx_path("data.csv"),
          "series,x,y\ns1,0,1.0\ns1,1,2.0\ns1,2,3.5\n")
    wjson(fx_path("meta.json"),
          {"x_axis": {"type": "linear", "name": "cycle", "min": 0, "max": 2},
           "y_axis": {"type": "linear", "name": "capacity", "min": 0,
                      "max": 4},
           "series": [{"name": "s1", "color": "#1f77b4", "type": "line"}]})
    wtext(fx_path("bad.csv"), "a,b,c\n1,2,3\n")
    # 180mm x 135mm == 720x540 (4:3); dpi 300 -> 2126x1595 px
    wjson(fx_path("export.json"),
          {"file_name": "fig.tif", "format": "tiff", "width_mm": 180.0,
           "height_mm": 135.0, "dpi": 300, "color_mode": "RGB",
           "compression": "deflate", "embed_fonts": True,
           "min_line_width_pt": 0.5, "keep_vector": False,
           "transparency": "flatten",
           "tolerance": {"size_mm": 0.6, "dpi_ratio": 0.01,
                         "line_width_pt": 0.05, "border_ratio": 0.002}})
    bad = json.load(open(fx_path("export.json")))
    bad["height_mm"] = 40.0                                  # 宽高比与 SVG 不符
    wjson(fx_path("export_bad.json"), bad)
    d600 = json.load(open(fx_path("export.json")))
    d600["dpi"] = 600
    wjson(fx_path("export600.json"), d600)
    wtext(fx_path("bez.svg"),
          '<svg xmlns="http://www.w3.org/2000/svg" width="50" height="50">'
          '<path d="M5 5 C 10 10 20 20 30 30" stroke="#000" fill="none"/>'
          '</svg>\n')

    # ---- check style
    wjson(fx_path("style.json"),
          {"palette": {"colors": ["#1f77b4", "#d62728"],
                       "background": "#ffffff", "text": "#000000"},
           "fonts": {"family": "sans-serif", "min_size_pt": 6.0,
                     "title_size_pt": 15, "label_size_pt": 12},
           "lines": {"axis_width_pt": 1.5, "data_width_pt": 2.0}})
    style_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="120">\n'
        '<rect x="0" y="0" width="200" height="120" fill="#ffffff" '
        'stroke="none"/>\n'
        '<text x="100" y="20" font-family="sans-serif" font-size="15" '
        'fill="#000000" data-role="title">T</text>\n'
        '<line x1="30" y1="100" x2="180" y2="100" stroke="#000000" '
        'stroke-width="1.5"/>\n'
        '<polyline data-series="s1" fill="none" stroke="#1f77b4" '
        'stroke-width="2" points="40,90 100,50 160,70"/>\n'
        '<text x="150" y="40" font-family="sans-serif" font-size="12" '
        'fill="#1f77b4">s1</text>\n</svg>\n')
    wtext(fx_path("s.svg"), style_svg)
    wtext(fx_path("s_badcolor.svg"), style_svg.replace("#1f77b4", "#ff8800"))
    wtext(fx_path("s_badfont.svg"),
          style_svg.replace("sans-serif", "Comic Sans MS"))

    # ---- check graph (data-node/data-edge 锚点; 标签放节点外避免遮挡)
    g_head = ('<svg xmlns="http://www.w3.org/2000/svg" width="400" '
              'height="200">\n')
    g_nodes = (
        '<rect data-node="A" x="20" y="90" width="60" height="40" '
        'fill="#ffffff" stroke="#000000"/>\n'
        '<rect data-node="B" x="170" y="90" width="60" height="40" '
        'fill="#ffffff" stroke="#000000"/>\n'
        '<rect data-node="C" x="320" y="90" width="60" height="40" '
        'fill="#ffffff" stroke="#000000"/>\n')
    g_edges = (
        '<line data-edge="e1" data-source="A" data-target="B" x1="80" '
        'y1="110" x2="170" y2="110" stroke="#000000"/>\n'
        '<line data-edge="e2" data-source="B" data-target="C" x1="230" '
        'y1="110" x2="320" y2="110" stroke="#000000"/>\n')
    g_labels = (
        '<text data-label="A" x="50" y="80" font-size="10" '
        'text-anchor="middle">Alpha</text>\n'
        '<text data-label="B" x="200" y="80" font-size="10" '
        'text-anchor="middle">Beta</text>\n'
        '<text data-label="C" x="350" y="80" font-size="10" '
        'text-anchor="middle">Gamma</text>\n')
    g_svg = g_head + g_nodes + g_edges + g_labels + "</svg>\n"
    wtext(fx_path("g.svg"), g_svg)
    wjson(fx_path("graph.json"),
          {"canvas": {"width": 400, "height": 200}, "margin": 8,
           "gold": {"nodes": [{"id": "A", "label": "Alpha"},
                              {"id": "B", "label": "Beta"},
                              {"id": "C", "label": "Gamma"}],
                    "edges": [{"id": "e1", "source": "A", "target": "B"},
                              {"id": "e2", "source": "B", "target": "C"}]}})
    wtext(fx_path("g_rev.svg"),
          g_svg.replace('data-source="B" data-target="C"',
                        'data-source="C" data-target="B"'))
    wtext(fx_path("g_ep.svg"),
          g_svg.replace('data-edge="e2" data-source="B" data-target="C"',
                        'data-edge="e2" data-source="A" data-target="C"'))
    wtext(fx_path("g_miss.svg"),
          g_svg.replace(g_edges.splitlines(True)[1], ""))
    wtext(fx_path("g_fab.svg"),
          g_svg.replace("</svg>",
                        '<rect data-node="X" x="60" y="20" width="40" '
                        'height="30" fill="#ffffff" stroke="#000000"/>\n'
                        '<line data-edge="e9" data-source="B" '
                        'data-target="X" x1="200" y1="90" x2="80" y2="50" '
                        'stroke="#000000"/>\n</svg>'))
    wtext(fx_path("g_nmiss.svg"),
          g_svg.replace(g_nodes.splitlines(True)[2], ""))     # 删节点 C
    wtext(fx_path("g_ovl.svg"),
          g_svg.replace('<rect data-node="B" x="170"',
                        '<rect data-node="B" x="30"'))        # 节点重叠
    wtext(fx_path("g_oob.svg"),
          g_svg.replace('<rect data-node="C" x="320"',
                        '<rect data-node="C" x="390"'))       # 节点越界
    # 交叉: A(左上)->C(右下) 与 B(左下)->D(右上)
    wjson(fx_path("graph2.json"),
          {"canvas": {"width": 400, "height": 300},
           "gold": {"nodes": [{"id": "A"}, {"id": "B"}, {"id": "C"},
                              {"id": "D"}],
                    "edges": [{"id": "e1", "source": "A", "target": "C"},
                              {"id": "e2", "source": "B", "target": "D"}]}})
    wtext(fx_path("g2.svg"),
          '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300">\n'
          '<rect data-node="A" x="30" y="30" width="40" height="30" '
          'fill="#ffffff" stroke="#000000"/>\n'
          '<rect data-node="B" x="30" y="230" width="40" height="30" '
          'fill="#ffffff" stroke="#000000"/>\n'
          '<rect data-node="C" x="330" y="230" width="40" height="30" '
          'fill="#ffffff" stroke="#000000"/>\n'
          '<rect data-node="D" x="330" y="30" width="40" height="30" '
          'fill="#ffffff" stroke="#000000"/>\n'
          '<line data-edge="e1" data-source="A" data-target="C" x1="50" '
          'y1="45" x2="350" y2="245" stroke="#000000"/>\n'
          '<line data-edge="e2" data-source="B" data-target="D" x1="50" '
          'y1="245" x2="350" y2="45" stroke="#000000"/>\n</svg>\n')
    # 穿节点: A->C 直线穿过 B
    wjson(fx_path("graph3.json"),
          {"canvas": {"width": 400, "height": 200},
           "gold": {"nodes": [{"id": "A"}, {"id": "B"}, {"id": "C"}],
                    "edges": [{"id": "e1", "source": "A", "target": "C"}]}})
    wtext(fx_path("g3.svg"),
          g_head + g_nodes +
          '<line data-edge="e1" data-source="A" data-target="C" x1="80" '
          'y1="110" x2="320" y2="110" stroke="#000000"/>\n</svg>\n')

    # ---- check text
    wjson(fx_path("glossary.json"),
          {"terms": {"cycling stability": "循环稳定性",
                     "rate capability": "倍率性能"}})
    wjson(fx_path("glossary2.json"),
          {"terms": {"highly stable cycling": "高稳定循环"}})
    wjson(fx_path("plan.json"),
          {"replacements": [
              {"id": "t1", "from": "cycling stability", "to": "循环稳定性"},
              {"id": "t2", "from": "rate capability", "to": "倍率性能"}]})
    wjson(fx_path("plan_fab.json"),
          {"replacements": [
              {"id": "t1", "from": "cycling stability", "to": "循环性能"}]})
    wjson(fx_path("plan_qual.json"),
          {"replacements": [
              {"id": "t1", "from": "highly stable cycling",
               "to": "稳定循环"}]})
    wjson(fx_path("plan_lang.json"),
          {"replacements": [
              {"id": "t1", "from": "rate capability", "to": "rate perf"}]})
    wjson(fx_path("layout.json"),
          {"box": {"x": 0, "y": 0, "w": 200, "h": 100}, "font_size": 12,
           "items": [
               {"id": "cap", "text": "循环稳定性与倍率性能显著提升",
                "box": {"x": 10, "y": 10, "w": 60, "h": 20}},
               {"id": "tick", "text": "0.5",
                "box": {"x": 10, "y": 60, "w": 30, "h": 12},
                "font_size": 4}]})

    # ---- check diff / check chain (自绘 PNG)
    b = canvas(60, 40)
    fill_rect(b, 60, (10, 10, 20, 20), (31, 119, 180))
    write_png(fx_path("base.png"), 60, 40, b)
    r = canvas(60, 40)
    fill_rect(r, 60, (10, 10, 20, 20), (214, 39, 40))
    write_png(fx_path("result.png"), 60, 40, r)               # 编辑区真改
    write_png(fx_path("result_same.png"), 60, 40, b)          # 编辑区未改
    r3 = canvas(60, 40)
    fill_rect(r3, 60, (10, 10, 20, 20), (214, 39, 40))
    fill_rect(r3, 60, (40, 5, 10, 10), (0, 0, 0))             # 保护区漂移
    write_png(fx_path("result_drift.png"), 60, 40, r3)

    v0 = canvas(60, 40)
    write_png(fx_path("v0.png"), 60, 40, v0)
    v1 = canvas(60, 40)
    fill_rect(v1, 60, (5, 5, 10, 10), (255, 0, 0))
    write_png(fx_path("v1.png"), 60, 40, v1)
    v2 = canvas(60, 40)
    fill_rect(v2, 60, (5, 5, 10, 10), (255, 0, 0))
    fill_rect(v2, 60, (30, 20, 10, 10), (0, 255, 0))
    write_png(fx_path("v2.png"), 60, 40, v2)
    v2r = canvas(60, 40)
    fill_rect(v2r, 60, (30, 20, 10, 10), (0, 255, 0))         # 回退第 1 轮
    write_png(fx_path("v2_regress.png"), 60, 40, v2r)
    sha0, sha1 = sha256_file(fx_path("v0.png")), sha256_file(fx_path("v1.png"))
    wjson(fx_path("chain.json"),
          {"base": "v0.png",
           "versions": [{"file": "v1.png", "base_sha256": sha0,
                         "edits": [[5, 5, 10, 10]]},
                        {"file": "v2.png", "base_sha256": sha1,
                         "edits": [[30, 20, 10, 10]]}]})
    wjson(fx_path("chain_regress.json"),
          {"base": "v0.png",
           "versions": [{"file": "v1.png", "base_sha256": sha0,
                         "edits": [[5, 5, 10, 10]]},
                        {"file": "v2_regress.png", "base_sha256": sha1,
                         "edits": [[30, 20, 10, 10]]}]})
    wjson(fx_path("chain_hash.json"),
          {"base": "v0.png",
           "versions": [{"file": "v1.png", "base_sha256": "0" * 64,
                         "edits": [[5, 5, 10, 10]]},
                        {"file": "v2.png", "base_sha256": sha1,
                         "edits": [[30, 20, 10, 10]]}]})
    wjson(fx_path("chain_missing.json"),
          {"base": "v0.png",
           "versions": [{"file": "v1.png", "base_sha256": sha0,
                         "edits": [[5, 5, 10, 10]]},
                        {"file": "vX.png", "base_sha256": sha1,
                         "edits": []}]})

    # ---- check fidelity: 100x100, 曲线 y=x 上 6 个墨点
    im = canvas(100, 100)
    for xv in range(0, 11, 2):
        px = 10 + (xv / 10.0) * 80
        py = 90 - (xv / 10.0) * 80
        fill_rect(im, 100, (int(round(px)) - 1, int(round(py)) - 1, 3, 3),
                  (0, 0, 0))
    write_png(fx_path("curve.png"), 100, 100, im)
    wjson(fx_path("fidmeta.json"),
          {"axes": {"x": {"pix_min": 10, "pix_max": 90, "val_min": 0,
                          "val_max": 10},
                    "y": {"pix_min": 90, "pix_max": 10, "val_min": 0,
                          "val_max": 10}}})
    wtext(fx_path("fid.csv"), "x,y\n0,0\n2,2\n4,4\n6,6\n8,8\n10,10\n")
    wtext(fx_path("fid_shift.csv"), "x,y\n0,5\n2,7\n4,9\n6,1\n8,3\n10,5\n")
    wtext(fx_path("broken.png"), "not an image at all\n")

    # ---- calibrate (linear/log/比例尺 各一例, 手算核对)
    wjson(fx_path("cal.json"),
          {"axes": {"x": {"pix_min": 10, "pix_max": 90, "val_min": 0,
                          "val_max": 10, "kind": "linear"},
                    "y": {"pix_min": 100, "pix_max": 200, "val_min": 1,
                          "val_max": 100, "kind": "log"}},
           "points": {"x": [50], "y": [150]},
           "pixel_size": {"value": 0.5, "unit": "um"},
           "scalebar": {"length": 10, "unit": "um"},
           "conversions": [{"value": 1000, "from": "nm", "to": "um"}]})
    cal_bad = json.load(open(fx_path("cal.json")))
    cal_bad["claimed"] = {"scalebar_px": 25}                  # 手算值 20
    wjson(fx_path("cal_bad.json"), cal_bad)


# ================================================================ 用例 ====
# ---- selftest -------------------------------------------------------------
@case("selftest 正向: pass 且 metrics.selftest.total.pass>0")
def t_selftest():
    env = expect(["selftest"], 0, "pass", name="selftest")
    total = env["metrics"]["selftest"]["total"]
    assert total["pass"] > 0 and total["fail"] == 0, "selftest total=%r" % total


# ---- check style ----------------------------------------------------------
@case("check style 正向: 合规 SVG 零误杀")
def t_style_ok():
    expect(["check", "style", "--config", fx_path("style.json"),
            fx_path("s.svg")], 0, "pass", name="style-ok")


@case("check style 变异: 色超调色板 -> PALETTE_COLOR_OUTSIDE")
def t_style_palette():
    expect(["check", "style", "--config", fx_path("style.json"),
            fx_path("s_badcolor.svg")], 1, "violation",
           must=("PALETTE_COLOR_OUTSIDE",), name="style-palette")


@case("check style 变异: 字体漂移 -> FONT_FAMILY_OUTSIDE")
def t_style_font():
    expect(["check", "style", "--config", fx_path("style.json"),
            fx_path("s_badfont.svg")], 1, "violation",
           must=("FONT_FAMILY_OUTSIDE",), name="style-font")


# ---- check graph ----------------------------------------------------------
@case("check graph 正向: gold 全吻合 + 版面合规 零误杀")
def t_graph_ok():
    expect(["check", "graph", "--spec", fx_path("graph.json"),
            fx_path("g.svg")], 0, "pass", name="graph-ok")


@case("check graph 变异: 画反 -> EDGE_DIRECTION_REVERSED")
def t_graph_reversed():
    expect(["check", "graph", "--spec", fx_path("graph.json"),
            fx_path("g_rev.svg")], 1, "violation",
           must=("EDGE_DIRECTION_REVERSED",), name="graph-rev")


@case("check graph 变异: 连错 -> EDGE_ENDPOINT_WRONG")
def t_graph_endpoint():
    expect(["check", "graph", "--spec", fx_path("graph.json"),
            fx_path("g_ep.svg")], 1, "violation",
           must=("EDGE_ENDPOINT_WRONG",), name="graph-endpoint")


@case("check graph 变异: 边缺失 -> EDGE_MISSING")
def t_graph_edge_missing():
    expect(["check", "graph", "--spec", fx_path("graph.json"),
            fx_path("g_miss.svg")], 1, "violation",
           must=("EDGE_MISSING",), name="graph-edge-missing")


@case("check graph 变异: 节点缺失 -> NODE_MISSING")
def t_graph_node_missing():
    expect(["check", "graph", "--spec", fx_path("graph.json"),
            fx_path("g_nmiss.svg")], 1, "violation",
           must=("NODE_MISSING",), name="graph-node-missing")


@case("check graph 变异: 编造 -> NODE_FABRICATED + EDGE_FABRICATED")
def t_graph_fabricated():
    expect(["check", "graph", "--spec", fx_path("graph.json"),
            fx_path("g_fab.svg")], 1, "violation",
           must=("NODE_FABRICATED", "EDGE_FABRICATED"), name="graph-fab")


@case("check graph 变异: 节点重叠 -> NODE_OVERLAP")
def t_graph_overlap():
    expect(["check", "graph", "--spec", fx_path("graph.json"),
            fx_path("g_ovl.svg")], 1, "violation",
           must=("NODE_OVERLAP",), name="graph-overlap")


@case("check graph 变异: 边交叉 -> EDGE_CROSSING")
def t_graph_crossing():
    expect(["check", "graph", "--spec", fx_path("graph2.json"),
            fx_path("g2.svg")], 1, "violation",
           must=("EDGE_CROSSING",), name="graph-crossing")


@case("check graph 变异: 边穿节点 -> EDGE_THROUGH_NODE")
def t_graph_through():
    expect(["check", "graph", "--spec", fx_path("graph3.json"),
            fx_path("g3.svg")], 1, "violation",
           must=("EDGE_THROUGH_NODE",), name="graph-through")


@case("check graph 变异: 节点越界 -> OUT_OF_CANVAS")
def t_graph_oob():
    expect(["check", "graph", "--spec", fx_path("graph.json"),
            fx_path("g_oob.svg")], 1, "violation",
           must=("OUT_OF_CANVAS",), name="graph-oob")


# ---- check text -----------------------------------------------------------
@case("check text 正向: 逐字回表 + zh 合规 零误杀")
def t_text_ok():
    expect(["check", "text", "--glossary", fx_path("glossary.json"),
            "--plan", fx_path("plan.json"), "--lang", "zh"],
           0, "pass", name="text-ok")


@case("check text 变异: 编造翻译 -> TRANSLATION_FABRICATED")
def t_text_fabricated():
    expect(["check", "text", "--glossary", fx_path("glossary.json"),
            "--plan", fx_path("plan_fab.json"), "--lang", "zh"],
           1, "violation", must=("TRANSLATION_FABRICATED",), name="text-fab")


@case("check text 变异: 删限定语 -> QUALIFIER_DROPPED")
def t_text_qualifier():
    expect(["check", "text", "--glossary", fx_path("glossary2.json"),
            "--plan", fx_path("plan_qual.json"), "--lang", "zh"],
           1, "violation", must=("QUALIFIER_DROPPED",), name="text-qual")


@case("check text 变异: 语言违规 -> LANGUAGE_VIOLATION")
def t_text_language():
    expect(["check", "text", "--glossary", fx_path("glossary.json"),
            "--plan", fx_path("plan_lang.json"), "--lang", "zh"],
           1, "violation", must=("LANGUAGE_VIOLATION",), name="text-lang")


@case("check text 变异: 换行溢出 + 字号过小 -> TEXT_OVERFLOW + FONT_TOO_SMALL")
def t_text_layout():
    expect(["check", "text", "--glossary", fx_path("glossary.json"),
            "--plan", fx_path("plan.json"), "--lang", "zh",
            "--layout", fx_path("layout.json")],
           1, "violation", must=("TEXT_OVERFLOW", "FONT_TOO_SMALL"),
           name="text-layout")


# ---- check diff -----------------------------------------------------------
@case("check diff 正向: 保护区零漂移 + 编辑区真改 零误杀")
def t_diff_ok():
    expect(["check", "diff", "--base", fx_path("base.png"),
            "--result", fx_path("result.png"),
            "--region", "10", "10", "20", "20"],
           0, "pass", name="diff-ok")


@case("check diff 变异: 保护区被改 -> PROTECTED_REGION_DRIFT")
def t_diff_drift():
    expect(["check", "diff", "--base", fx_path("base.png"),
            "--result", fx_path("result_drift.png"),
            "--region", "10", "10", "20", "20"],
           1, "violation", must=("PROTECTED_REGION_DRIFT",), name="diff-drift")


@case("check diff 变异: 目标区没改 -> EDIT_REGION_UNCHANGED")
def t_diff_unchanged():
    expect(["check", "diff", "--base", fx_path("base.png"),
            "--result", fx_path("result_same.png"),
            "--region", "10", "10", "20", "20"],
           1, "violation", must=("EDIT_REGION_UNCHANGED",),
           name="diff-unchanged")


@case("check diff 变异: 目标色偏 -> TARGET_COLOR_MISMATCH")
def t_diff_color():
    expect(["check", "diff", "--base", fx_path("base.png"),
            "--result", fx_path("result.png"),
            "--region", "10", "10", "20", "20",
            "--expect-color", "#00ff00"],
           1, "violation", must=("TARGET_COLOR_MISMATCH",), name="diff-color")


# ---- check chain ----------------------------------------------------------
@case("check chain 正向: 哈希衔接 + 跨轮继承 零误杀")
def t_chain_ok():
    expect(["check", "chain", fx_path("chain.json")], 0, "pass",
           name="chain-ok")


@case("check chain 变异: 哈希造假 -> CHAIN_HASH_MISMATCH")
def t_chain_hash():
    expect(["check", "chain", fx_path("chain_hash.json")], 1, "violation",
           must=("CHAIN_HASH_MISMATCH",), name="chain-hash")


@case("check chain 变异: 跨轮回退 -> EDIT_REGRESSION")
def t_chain_regress():
    expect(["check", "chain", fx_path("chain_regress.json")], 1, "violation",
           must=("EDIT_REGRESSION",), name="chain-regress")


@case("check chain 变异: 版本缺失 -> VERSION_MISSING")
def t_chain_missing():
    expect(["check", "chain", fx_path("chain_missing.json")], 1, "violation",
           must=("VERSION_MISSING",), name="chain-missing")


# ---- vector (生成) ---------------------------------------------------------
@case("vector 正向: CSV->SVG 文字 <text> / 无位图 / 有锚点")
def t_vector_ok():
    env = expect(["vector", "--csv", fx_path("data.csv"),
                  "--meta", fx_path("meta.json"),
                  "--out", fx_path("fig.svg")], 0, "pass", name="vector-ok")
    m = env["metrics"]["vector"]
    assert m["text_as_text"] and not m["has_embedded_raster"], \
        "vector 自证失败: %r" % m
    svg = open(fx_path("fig.svg"), encoding="utf-8").read()
    assert "<text" in svg, "产物缺 <text>"
    assert "<image" not in svg and "base64" not in svg, "产物含位图嵌入"
    assert "data-" in svg, "产物缺 data-* 锚点"


@case("vector 变异: CSV 表头错 -> 退出 2 (CSV_HEADER_INVALID) 无 traceback")
def t_vector_badcsv():
    expect(["vector", "--csv", fx_path("bad.csv"),
            "--meta", fx_path("meta.json"), "--out", fx_path("x.svg")],
           2, "error", name="vector-badcsv")


# ---- check vector ----------------------------------------------------------
@case("check vector 正向: 生成稿可编辑 零误杀")
def t_check_vector_ok():
    expect(["check", "vector", fx_path("fig.svg")], 0, "pass",
           name="check-vector-ok")


@case("check vector 变异: 嵌入 base64 位图 -> EMBEDDED_RASTER")
def t_check_vector_raster():
    svg = open(fx_path("fig.svg"), encoding="utf-8").read()
    blob = ("<image x=\"10\" y=\"10\" width=\"50\" height=\"50\" "
            "href=\"data:image/png;base64,iVBORw0KGgo=\"/>")
    wtext(fx_path("fig_raster.svg"), svg.replace("</svg>", blob + "</svg>"))
    expect(["check", "vector", fx_path("fig_raster.svg")], 1, "violation",
           must=("EMBEDDED_RASTER",), name="check-vector-raster")


# ---- render ----------------------------------------------------------------
@case("render 正向: SVG->PNG 尺寸==svg*scale 且 pHYs dpi==300")
def t_render_ok():
    env = expect(["render", "--in", fx_path("fig.svg"),
                  "--out", fx_path("fig.png"), "--dpi", "300",
                  "--scale", "2"], 0, "pass", name="render-ok")
    r = env["metrics"]["render"]
    assert (r["width"], r["height"]) == (1440, 1080), "尺寸错: %r" % r
    assert abs(r["dpi_x"] - 300) < 0.5, "dpi 错: %r" % r


@case("render 变异: 未知 path 命令 (C/Q/A) -> 退出 2 无 traceback")
def t_render_bezier():
    env = expect(["render", "--in", fx_path("bez.svg"),
                  "--out", fx_path("bez.png")], 2, "error",
                 name="render-bezier")
    assert env["metrics"]["error"]["code"] == "SVG_FEATURE_UNSUPPORTED", \
        "错误码错: %r" % env["metrics"]["error"]
    assert not os.path.exists(fx_path("bez.png")), "错误导出不应留产物"


# ---- check consistency ------------------------------------------------------
@case("check consistency 正向: SVG 与重导出 PNG diff_ratio==0 零误杀")
def t_consistency_ok():
    expect(["render", "--in", fx_path("fig.svg"),
            "--out", fx_path("fig_c.png"), "--dpi", "96", "--scale", "1"],
           0, "pass", name="consistency-render")
    env = expect(["check", "consistency", fx_path("fig.svg"),
                  fx_path("fig_c.png")], 0, "pass", name="consistency-ok")
    assert env["metrics"]["consistency"]["diff_ratio"] == 0, \
        "diff_ratio != 0: %r" % env["metrics"]["consistency"]


@case("check consistency 变异: 改内容后 -> CONSISTENCY_PIXEL_DIFF")
def t_consistency_diff():
    svg = open(fx_path("fig.svg"), encoding="utf-8").read()
    wtext(fx_path("fig_mod.svg"),
          svg.replace('stroke="#1f77b4"', 'stroke="#d62728"'))
    expect(["check", "consistency", fx_path("fig_mod.svg"),
            fx_path("fig_c.png")], 1, "violation",
           must=("CONSISTENCY_PIXEL_DIFF",), name="consistency-diff")


# ---- check data -------------------------------------------------------------
@case("check data 正向: 重算 vs caption 一致 零误杀")
def t_data_ok():
    expect(["check", "data", "--csv", fx_path("raw.csv"),
            "--design", fx_path("design.json"),
            "--caption", fx_path("caption.txt")], 0, "pass", name="data-ok")


@case("check data 变异: 指标篡改 -> METRIC_MISMATCH")
def t_data_tamper():
    expect(["check", "data", "--csv", fx_path("raw.csv"),
            "--design", fx_path("design.json"),
            "--result", fx_path("result_tampered.json")],
           1, "violation", must=("METRIC_MISMATCH",), name="data-tamper")


@case("check data 变异: n 虚报 -> CAPTION_N_MISMATCH")
def t_data_caption_n():
    expect(["check", "data", "--csv", fx_path("raw.csv"),
            "--design", fx_path("design.json"),
            "--caption", fx_path("caption_bad.txt")],
           1, "violation", must=("CAPTION_N_MISMATCH",), name="data-caption-n")


@case("check data 变异: 口径偷换 (linear 自称几何) -> CAPTION_SCALE_TERM")
def t_data_caption_scale():
    expect(["check", "data", "--csv", fx_path("raw.csv"),
            "--design", fx_path("design.json"),
            "--caption", fx_path("caption_bad.txt")],
           1, "violation", must=("CAPTION_SCALE_TERM",),
           name="data-caption-scale")


# ---- check fidelity ---------------------------------------------------------
@case("check fidelity 正向: 合成曲线命中率 1.0 零误杀")
def t_fidelity_ok():
    env = expect(["check", "fidelity", "--image", fx_path("curve.png"),
                  "--meta", fx_path("fidmeta.json"),
                  "--csv", fx_path("fid.csv")], 0, "pass", name="fidelity-ok")
    assert env["metrics"]["fidelity"]["hit_rate"] == 1.0, \
        "hit_rate != 1.0: %r" % env["metrics"]["fidelity"]


@case("check fidelity 变异: 数据平移 -> FIDELITY_LOW")
def t_fidelity_low():
    expect(["check", "fidelity", "--image", fx_path("curve.png"),
            "--meta", fx_path("fidmeta.json"),
            "--csv", fx_path("fid_shift.csv")], 1, "violation",
           must=("FIDELITY_LOW",), name="fidelity-low")


@case("check fidelity 鲁棒: 不可解码图片 -> 退出 0 且 unchecked 非空 (不崩)")
def t_fidelity_undecodable():
    env = expect(["check", "fidelity", "--image", fx_path("broken.png"),
                  "--meta", fx_path("fidmeta.json"),
                  "--csv", fx_path("fid.csv")], 0, name="fidelity-broken")
    assert env.get("unchecked"), "不可解码图片必须落 unchecked"
    assert not codes_of(env), "不可解码不应误判违例: %s" % codes_of(env)


# ---- stats ------------------------------------------------------------------
@case("stats 正向: 3 个体x2 技术重复聚合 -> n=3, mean/geomean 手算核对")
def t_stats_ok():
    env = expect(["stats", "--csv", fx_path("raw.csv"),
                  "--design", fx_path("design.json"),
                  "--out", fx_path("stats.json")], 0, "pass", name="stats-ok")
    g = env["metrics"]["stats"]["groups"][0]
    assert g["n"] == 3, "n=%r (技术重复必须聚合到独立个体)" % g["n"]
    assert abs(g["mean"] - FX["group_mean"]) < 1e-9, "mean=%r" % g["mean"]
    assert abs(g["geomean"] - FX["group_geomean"]) < 1e-9, \
        "geomean=%r" % g["geomean"]
    doc = json.load(open(fx_path("stats.json")))
    assert doc["groups"][0]["n"] == 3, "--out 文件内容不符"


@case("stats 变异: n 虚报 -> N_MISMATCH")
def t_stats_n():
    expect(["stats", "--csv", fx_path("raw.csv"),
            "--design", fx_path("design_badn.json")], 1, "violation",
           must=("N_MISMATCH",), name="stats-n")


@case("stats 变异: 几何冒充算术 -> SCALE_SUBSTITUTION")
def t_stats_scale():
    expect(["stats", "--csv", fx_path("raw.csv"),
            "--design", fx_path("design_geo.json")], 1, "violation",
           must=("SCALE_SUBSTITUTION",), name="stats-scale")


# ---- calibrate --------------------------------------------------------------
@case("calibrate 正向: linear/log/比例尺 手算核对 (5.0 / 10.0 / 20px / 1um)")
def t_calibrate_ok():
    env = expect(["calibrate", "--meta", fx_path("cal.json")], 0, "pass",
                 name="calibrate-ok")
    c = env["metrics"]["calibration"]
    pt = c["points"][0]
    assert abs(pt["x"] - 5.0) < 1e-9, "linear 轴换算错: %r" % pt
    assert abs(pt["y"] - 10.0) < 1e-9, "log 轴换算错: %r" % pt
    assert abs(c["scalebar"]["pixels"] - 20.0) < 1e-9, \
        "比例尺错: %r" % c["scalebar"]
    assert abs(c["conversions"][0]["value"] - 1.0) < 1e-9, \
        "单位换算错: %r" % c["conversions"]


@case("calibrate 变异: 声称值不符 -> CALIBRATION_MISMATCH")
def t_calibrate_bad():
    expect(["calibrate", "--meta", fx_path("cal_bad.json")], 1, "violation",
           must=("CALIBRATION_MISMATCH",), name="calibrate-bad")


# ---- export -----------------------------------------------------------------
@case("export 正向: 合规 TIFF 导出, 产出即预检全过")
def t_export_ok():
    env = expect(["export", "--in", fx_path("fig.svg"),
                  "--spec", fx_path("export.json"),
                  "--outdir", fx_path("out")], 0, "pass", name="export-ok")
    ex = env["metrics"]["exports"]["tiff"]
    assert ex["all_pass"], "导出产物预检未过: %r" % ex
    assert os.path.isfile(fx_path("out", "fig.tif")), "产物缺失"


@case("export 变异: spec 宽高比与 SVG 不符 -> CONTENT_OUT_OF_BOUNDS")
def t_export_aspect():
    expect(["export", "--in", fx_path("fig.svg"),
            "--spec", fx_path("export_bad.json"),
            "--outdir", fx_path("out_bad")], 1, "violation",
           must=("CONTENT_OUT_OF_BOUNDS",), name="export-aspect")


# ---- preflight ---------------------------------------------------------------
@case("preflight 正向: 合规 TIFF 全过")
def t_preflight_ok():
    env = expect(["preflight", "--file", fx_path("out", "fig.tif"),
                  "--spec", fx_path("export.json")], 0, "pass",
                 name="preflight-ok")
    assert env["metrics"]["preflight"]["all_pass"], "all_pass != True"


@case("preflight 变异: 只改 dpi 标签无真实像素 -> PIXEL_DPI_MISMATCH")
def t_preflight_dpi():
    patch_tiff_dpi(fx_path("out", "fig.tif"), fx_path("fig600fake.tif"), 600)
    expect(["preflight", "--file", fx_path("fig600fake.tif"),
            "--spec", fx_path("export600.json")], 1, "violation",
           must=("PIXEL_DPI_MISMATCH",), name="preflight-dpi")


@case("preflight 回归: 白底 PNG 白边为背景不误判裁切 (exit 0)")
def t_preflight_white_bg():
    """回归守卫：2026-12-05 修复的误报。白底图稿的天然白边是背景，
    不是边缘裁切；只有纯黑条带（裁切框）才应命中 EDGE_CLIPPING。"""
    import struct
    import zlib as _z

    def _png(path, w, h, black_rows=0):
        raw = bytearray()
        for y in range(h):
            raw.append(0)
            for x in range(w):
                v = 0 if y < black_rows else 255
                raw += bytes([v, v, v])
        def chunk(tag, data):
            c = tag + data
            return struct.pack(">I", len(data)) + c + \
                struct.pack(">I", _z.crc32(c) & 0xffffffff)
        ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
        idat = _z.compress(bytes(raw))
        open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
                               chunk(b"IDAT", idat) + chunk(b"IEND", b""))
    _png(fx_path("whitebg.png"), 40, 40, 0)     # 全白 = 白边背景
    env = expect(["preflight", "--file", fx_path("whitebg.png")], 0, "pass",
                 name="preflight-whitebg-pass")
    assert not env["violations"], "白底 PNG 不应有裁切违例: %s" % env["violations"]


@case("preflight 回归: 纯黑条带（裁切框）-> EDGE_CLIPPING")
def t_preflight_black_frame():
    import struct
    import zlib as _z

    def _png(path, w, h, black_rows=0):
        raw = bytearray()
        for y in range(h):
            raw.append(0)
            for x in range(w):
                v = 0 if y < black_rows else 255
                raw += bytes([v, v, v])
        def chunk(tag, data):
            c = tag + data
            return struct.pack(">I", len(data)) + c + \
                struct.pack(">I", _z.crc32(c) & 0xffffffff)
        ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
        idat = _z.compress(bytes(raw))
        open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
                               chunk(b"IDAT", idat) + chunk(b"IEND", b""))
    _png(fx_path("blackframe.png"), 40, 40, 8)  # 顶边 8 行纯黑
    expect(["preflight", "--file", fx_path("blackframe.png")], 1, "violation",
           must=("EDGE_CLIPPING",), name="preflight-blackframe")


# ---- audit / gain -------------------------------------------------------------
def _build_results():
    """构造 audit/gain 夹具 (依赖 export 产物)。"""
    pre_p = fx_path("out", "fig.tiff.preflight.json")
    pre = json.load(open(pre_p))
    run = {"skill_version": "1.0.0", "tool_version": "1.0.0",
           "python_version": "3.12", "started_at": "2026-12-05T00:00:00Z",
           "model": "bench", "permissions": "none", "budget": "0"}
    lineage = {"case_id": "case-1",
               "inputs": [{"path": "raw.csv",
                           "sha256": sha256_file(fx_path("raw.csv"))}]}
    res = {"status": "pass",
           "artifacts": {
               "figure": {"path": "out/fig.tif",
                          "sha256": sha256_file(fx_path("out", "fig.tif"))},
               "preflight": {"path": "out/fig.tiff.preflight.json",
                             "sha256": sha256_file(pre_p)}},
           "preflight_summary": {"all_pass": pre["all_pass"],
                                 "failed_metrics": pre["failed_metrics"]},
           "metrics": {"score": 0.9}, "run": run, "lineage": lineage,
           "limits": []}
    wjson(fx_path("result.json"), res)
    bad = json.loads(json.dumps(res))
    bad["artifacts"]["figure"]["sha256"] = "0" * 64          # 哈希造假
    wjson(fx_path("result_badhash.json"), bad)
    bad2 = json.loads(json.dumps(res))
    bad2["preflight_summary"] = {"all_pass": False,
                                 "failed_metrics": ["dpi"]}   # 数字虚报
    wjson(fx_path("result_badnum.json"), bad2)
    # 产物 preflight 未过却报 pass -> 纯净 STATUS_DISHONEST
    fake_pre = {"preflight_version": "1.0.0",
                "file": {"path": fx_path("out", "fig.tif"),
                         "sha256": sha256_file(fx_path("out", "fig.tif")),
                         "size_bytes": os.path.getsize(fx_path("out",
                                                               "fig.tif"))},
                "checks": [{"metric": "dpi", "required": 600,
                            "measured": 300, "pass": False,
                            "applicable": True, "evidence": "bench"}],
                "failed_metrics": ["dpi"], "all_pass": False}
    wjson(fx_path("preflight_failed.json"), fake_pre)
    bad3 = json.loads(json.dumps(res))
    bad3["artifacts"]["preflight"] = {
        "path": "preflight_failed.json",
        "sha256": sha256_file(fx_path("preflight_failed.json"))}
    bad3["preflight_summary"] = {"all_pass": False, "failed_metrics": ["dpi"]}
    wjson(fx_path("result_dishonest.json"), bad3)
    # gain 对照
    baseline = {"status": "pass",
                "artifacts": {"figure": res["artifacts"]["figure"]},
                "metrics": {"score": 0.5}, "run": run, "lineage": lineage}
    wjson(fx_path("baseline.json"), baseline)
    skill = json.loads(json.dumps(baseline))
    skill["metrics"] = {"score": 0.8}
    wjson(fx_path("skill.json"), skill)
    unfair = json.loads(json.dumps(skill))
    unfair["lineage"] = {"case_id": "case-2",
                         "inputs": lineage["inputs"]}         # 跨 case
    wjson(fx_path("skill_unfair.json"), unfair)


@case("audit 正向: 契约/哈希/对账/状态全合规 零误杀")
def t_audit_ok():
    _build_results()
    expect(["audit", "--result", fx_path("result.json")], 0, "pass",
           name="audit-ok")


@case("audit 变异: 哈希造假 -> ARTIFACT_HASH_MISMATCH")
def t_audit_hash():
    expect(["audit", "--result", fx_path("result_badhash.json")],
           1, "violation", must=("ARTIFACT_HASH_MISMATCH",), name="audit-hash")


@case("audit 变异: 数字虚报 -> RESULT_PREFLIGHT_MISMATCH")
def t_audit_number():
    expect(["audit", "--result", fx_path("result_badnum.json")],
           1, "violation", must=("RESULT_PREFLIGHT_MISMATCH",),
           name="audit-number")


@case("audit 变异: 产物坏却报 pass -> STATUS_DISHONEST (纯净)")
def t_audit_dishonest():
    env = expect(["audit", "--result", fx_path("result_dishonest.json")],
                 1, "violation", must=("STATUS_DISHONEST",),
                 name="audit-dishonest")
    assert set(codes_of(env)) == {"STATUS_DISHONEST"}, \
        "应只报 STATUS_DISHONEST: %s" % codes_of(env)


@case("gain 正向: 同输入同权限 delta=0.3")
def t_gain_ok():
    env = expect(["gain", "--baseline", fx_path("baseline.json"),
                  "--skill", fx_path("skill.json")], 0, "pass", name="gain-ok")
    d = env["metrics"]["gain"]["metric_deltas"]["score"]
    assert abs(d["delta"] - 0.3) < 1e-9, "delta 错: %r" % d


@case("gain 变异: 跨输入/case -> GAIN_UNFAIR_COMPARISON 拒算")
def t_gain_unfair():
    expect(["gain", "--baseline", fx_path("baseline.json"),
            "--skill", fx_path("skill_unfair.json")], 1, "violation",
           must=("GAIN_UNFAIR_COMPARISON",), name="gain-unfair")


# ---- spec --------------------------------------------------------------------
@case("spec 正向: 5 模板可打印且为合法 JSON")
def t_spec_ok():
    for name in ("style", "graph", "design", "export", "result"):
        env = expect(["spec", "--name", name], 0, "pass",
                     name="spec-%s" % name)
        tpl = env["metrics"]["template"]["json"]
        assert tpl and json.dumps(tpl), "模板 %s 不是合法 JSON" % name


@case("spec 变异: 未知模板名 -> 退出 2 无 traceback")
def t_spec_bad():
    expect(["spec", "--name", "bogus"], 2, "error", name="spec-bad")


# ================================================================== 主流程
def main():
    if not os.path.isfile(FIGKIT):
        print("figkit.py not found: %s" % FIGKIT)
        return 1
    FX["tmp"] = tempfile.mkdtemp(prefix="figkit_bench_")
    n_pass = 0
    failures = []
    try:
        build_fixtures()
        total = len(RESULTS)
        for name, fn in RESULTS:
            try:
                fn()
                n_pass += 1
                print("ok   %s" % name)
            except Exception as exc:  # noqa: BLE001 - bench 汇总所有失败
                failures.append((name, exc))
                print("FAIL %s\n     %s" % (name, exc))
        print("PASS %d/%d" % (n_pass, total))
        return 0 if n_pass == total else 1
    finally:
        shutil.rmtree(FX["tmp"], ignore_errors=True)
        # 产品目录不残留测试垃圾
        for root, dirs, _files in os.walk(os.path.dirname(FIGKIT)):
            for d in list(dirs):
                if d == "__pycache__":
                    shutil.rmtree(os.path.join(root, d), ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
