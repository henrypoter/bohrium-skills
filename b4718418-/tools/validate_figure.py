#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""validate_figure.py <input_dir> <output_dir> [--only a,b,c] [--json]

Machine checker for challenge-b4718418 (fluorescence figure + scale bar).

Every expectation below is RE-DERIVED from the raw inputs (figure.json,
TIFF pixel data, OME-XML / sidecar-JSON metadata) -- never trusted from
figure_info.json. The artifacts under test (figure.svg / .pdf / .png /
figure_info.json / result.json) must match the re-derivation exactly.

Check groups (each maps to a scoring criterion of the task):
  files       required output files exist and parse
  metadata    dims / bit depth vs TIFF tags; pixel size unit conversion to um
  channels    sample<->channel<->page correspondence + exact panel bitmaps
  range       one identical display range per channel across all samples
  merge       additive pseudocolor merge rule, pixel-exact
  scalebar    length_px == round(requested_um / pixel_size_um); SVG rect,
              label text, raster bar and figure_info all agree
  raster      figure.png is 300 dpi, correct canvas, panel pixels exact,
              no crop / no anisotropic stretch
  info        figure_info.json internal consistency & result.json contract

Exit 0 iff every selected check passes. --json prints a machine summary.
"""
import base64
import json
import os
import re
import struct
import sys
import zlib
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True  # keep the submission package text-only
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import make_figure as mf  # shared deterministic primitives + codecs


def _local(tag):
    return tag.rsplit("}", 1)[-1]


class Checker:
    def __init__(self):
        self.results = []

    def check(self, group, name, ok, detail=""):
        self.results.append({"group": group, "name": name,
                             "ok": bool(ok), "detail": detail})
        return ok

    def fail(self, group, name, detail):
        return self.check(group, name, False, detail)


def derive_expectations(input_dir):
    """Re-derive everything from raw inputs (no trust in outputs)."""
    cfg = mf.load_config(input_dir)
    chan_names = [c["name"] for c in cfg["channels"]]
    colors = {c["name"]: mf.parse_color(c.get("color"), c["name"], i)
              for i, c in enumerate(cfg["channels"])}
    merge_cfg = cfg.get("merge", {})
    merge_enabled = bool(merge_cfg.get("enabled", True))
    merge_name = merge_cfg.get("name", "Merge")

    samples = []
    for scfg in cfg["samples"]:
        path = os.path.join(input_dir, scfg["image"])
        tiff = mf.read_tiff(path)
        meta = mf.load_metadata(path, tiff)
        mapping = mf.resolve_channel_pages(scfg, cfg, meta,
                                           len(tiff["pages"]), scfg["id"])
        samples.append({"id": scfg["id"], "file": scfg["image"],
                        "tiff": tiff, "meta": meta, "mapping": mapping})

    ranges = {}
    explicit = cfg.get("display_range", {})
    for name in chan_names:
        if name in explicit:
            ranges[name] = [float(explicit[name][0]), float(explicit[name][1])]
        else:
            pooled = []
            for s in samples:
                page = s["tiff"]["pages"][s["mapping"][name]]
                pooled.extend(mf.strided_values(page["pixels"], 200000))
            pooled.sort()
            ranges[name] = mf.auto_display_range(pooled)

    for s in samples:
        s["panels"] = []
        rgbs = []
        for name in chan_names:
            page = s["tiff"]["pages"][s["mapping"][name]]
            g8 = mf.normalize8(page["pixels"], *ranges[name])
            rgb = mf.colorize(g8, colors[name])
            rgbs.append(rgb)
            s["panels"].append({"role": "channel", "channel": name,
                                "page": s["mapping"][name],
                                "width": page["width"],
                                "height": page["height"], "rgb": rgb})
        if merge_enabled:
            mw = max(p["width"] for p in s["panels"])
            mh = max(p["height"] for p in s["panels"])
            if all(p["width"] == mw and p["height"] == mh
                   for p in s["panels"]):
                mrgb = mf.merge_additive([p["rgb"] for p in s["panels"]],
                                         mw * mh)
            else:
                mw, mh = s["panels"][0]["width"], s["panels"][0]["height"]
                same = [p["rgb"] for p in s["panels"]
                        if p["width"] == mw and p["height"] == mh]
                mrgb = mf.merge_additive(same, mw * mh)
            s["panels"].append({"role": "merge", "channel": merge_name,
                                "page": None, "width": mw, "height": mh,
                                "rgb": mrgb})
        s["w"], s["h"] = s["panels"][0]["width"], s["panels"][0]["height"]
        px_um = s["meta"]["pixel_size_x_um"]
        requested, length_px = mf.choose_scale_bar(s["w"], px_um,
                                                   cfg.get("scale_bar"))
        s["scale_bar"] = {"requested_um": requested, "length_px": length_px}

    n_cols = len(chan_names) + (1 if merge_enabled else 0)
    layout = mf.compute_layout([(s["w"], s["h"]) for s in samples], n_cols)
    return {"cfg": cfg, "chan_names": chan_names, "colors": colors,
            "merge_enabled": merge_enabled, "merge_name": merge_name,
            "samples": samples, "ranges": ranges, "n_cols": n_cols,
            "layout": layout}


def parse_svg(svg_text):
    root = ET.fromstring(svg_text)
    images, texts, bars = {}, [], []
    for el in root.iter():
        tag = _local(el.tag)
        if tag == "image":
            images[el.attrib.get("id")] = el.attrib
        elif tag == "text":
            texts.append(el)
        elif tag == "rect" and el.attrib.get("class") == "scalebar":
            bars.append(el.attrib)
    return root, images, texts, bars


def run(input_dir, output_dir, only=None):
    ck = Checker()
    sel = set(only.split(",")) if only else None

    def want(group):
        return sel is None or group in sel

    exp = derive_expectations(input_dir)
    samples, ranges = exp["samples"], exp["ranges"]
    chan_names = exp["chan_names"]
    layout = exp["layout"]
    fw, fh = layout["fw"], layout["fh"]

    # ---------------------------------------------------------- files
    paths = {n: os.path.join(output_dir, n)
             for n in ("figure.svg", "figure.pdf", "figure.png",
                       "figure_info.json", "result.json")}
    if want("files"):
        for n, p in paths.items():
            ck.check("files", "exists:" + n, os.path.isfile(p),
                     "" if os.path.isfile(p) else "missing " + p)
    missing = [n for n, p in paths.items() if not os.path.isfile(p)]
    if missing:
        summarize(ck, only)
        return ck
    svg_text = open(paths["figure.svg"], encoding="utf-8").read()
    try:
        info = json.load(open(paths["figure_info.json"], encoding="utf-8"))
        ck.check("files", "parse:figure_info.json", True)
    except ValueError as exc:
        ck.check("files", "parse:figure_info.json", False, str(exc))
        summarize(ck, only)
        return ck
    try:
        result = json.load(open(paths["result.json"], encoding="utf-8"))
        ck.check("files", "parse:result.json", True)
    except ValueError as exc:
        ck.check("files", "parse:result.json", False, str(exc))
        result = {}
    try:
        root, svg_images, svg_texts, svg_bars = parse_svg(svg_text)
        ck.check("files", "parse:figure.svg", True)
    except ET.ParseError as exc:
        ck.check("files", "parse:figure.svg", False, str(exc))
        summarize(ck, only)
        return ck

    # ---------------------------------------------------------- info schema
    if want("info"):
        ck.check("info", "info.challengeskill",
                 info.get("challenge") == mf.CHALLENGE
                 and info.get("skill") == mf.SKILL_NAME)
        ck.check("info", "info.dpi", info.get("figure", {}).get("dpi") == 300)
        ck.check("info", "info.canvas",
                 info.get("figure", {}).get("canvas_px")
                 == {"width": fw, "height": fh},
                 "expected %dx%d" % (fw, fh))
        ck.check("info", "info.layout",
                 info.get("figure", {}).get("layout", {}).get("rows")
                 == len(samples)
                 and info.get("figure", {}).get("layout", {}).get("cols")
                 == exp["n_cols"])
        ck.check("info", "info.samples_count",
                 len(info.get("samples", [])) == len(samples))
        rec_chans = {c["name"]: c for c in info.get("channels", [])}
        ok = set(rec_chans) == set(chan_names)
        ck.check("info", "info.channel_records", ok,
                 "recorded %s expected %s" % (sorted(rec_chans),
                                              sorted(chan_names)))
        ck.check("info", "result.contract",
                 result.get("status") == "success"
                 and result.get("challenge") == mf.CHALLENGE
                 and "gain" in result
                 and "command" in result.get("gain", {}),
                 "result.json must carry platform fields + gain.command")

    # ---------------------------------------------------------- metadata
    if want("metadata"):
        by_id = {s["id"]: s for s in info.get("samples", [])}
        for s in samples:
            rec = by_id.get(s["id"])
            if rec is None:
                ck.fail("metadata", "meta.sample:" + s["id"],
                        "sample missing from figure_info.json")
                continue
            page0 = s["tiff"]["pages"][0]
            im = rec.get("image", {})
            ck.check("metadata", "meta.dims:" + s["id"],
                     im.get("width_px") == page0["width"]
                     and im.get("height_px") == page0["height"],
                     "recorded %sx%s tiff %sx%s"
                     % (im.get("width_px"), im.get("height_px"),
                        page0["width"], page0["height"]))
            ck.check("metadata", "meta.bitdepth:" + s["id"],
                     im.get("bit_depth") == s["meta"]["bit_depth"]
                     and im.get("bit_depth") == page0["bits"],
                     "recorded %s expected %s"
                     % (im.get("bit_depth"), page0["bits"]))
            pps = im.get("physical_pixel_size", {})
            ok = (pps.get("unit") == "um"
                  and abs(pps.get("x", 0) - s["meta"]["pixel_size_x_um"])
                  <= 1e-9 * max(1.0, s["meta"]["pixel_size_x_um"])
                  and abs(pps.get("y", 0) - s["meta"]["pixel_size_y_um"])
                  <= 1e-9 * max(1.0, s["meta"]["pixel_size_y_um"]))
            ck.check("metadata", "meta.pixelsize_um:" + s["id"], ok,
                     "recorded %r expected x=%r y=%r um"
                     % (pps, s["meta"]["pixel_size_x_um"],
                        s["meta"]["pixel_size_y_um"]))

    # ---------------------------------------------------------- channels
    if want("channels"):
        by_id = {s["id"]: s for s in info.get("samples", [])}
        n_panels = sum(len(s["panels"]) for s in samples)
        ck.check("channels", "svg.panel_count",
                 len(svg_images) == n_panels,
                 "svg has %d images, expected %d" % (len(svg_images), n_panels))
        for r, s in enumerate(samples):
            rec = by_id.get(s["id"], {})
            rec_panels = rec.get("panels", [])
            for c, p in enumerate(s["panels"]):
                pid = "panel_s%d_c%d" % (r, c)
                tag = "%s/%s" % (s["id"], p["channel"])
                att = svg_images.get(pid)
                if att is None:
                    ck.fail("channels", "svg.missing:" + pid, "no <image>")
                    continue
                href = att.get("href", "")
                if not href.startswith("data:image/png;base64,"):
                    ck.fail("channels", "svg.embed:" + tag,
                            "image href is not an embedded PNG")
                    continue
                try:
                    w, h, ct, pix, _ = mf.png_decode(
                        base64.b64decode(href.split(",", 1)[1]))
                except Exception as exc:  # noqa: BLE001
                    ck.fail("channels", "svg.embed:" + tag, str(exc))
                    continue
                ck.check("channels", "panel.dims:" + tag,
                         (w, h) == (p["width"], p["height"]),
                         "embedded %dx%d source %dx%d (crop/stretch "
                         "forbidden)" % (w, h, p["width"], p["height"]))
                ck.check("channels", "panel.pixels:" + tag,
                         ct == 2 and pix == p["rgb"],
                         "embedded bitmap must equal channel %s page %s "
                         "normalized+pseudocolored" % (p["channel"], p["page"]))
                if p["role"] == "channel" and c < len(rec_panels):
                    rp = rec_panels[c]
                    ck.check("channels", "mapping:" + tag,
                             rp.get("channel") == p["channel"]
                             and rp.get("page") == p["page"],
                             "figure_info records channel=%r page=%r, "
                             "expected page=%r" % (rp.get("channel"),
                                                   rp.get("page"), p["page"]))

    # ---------------------------------------------------------- display range
    if want("range"):
        rec_chans = {c["name"]: c for c in info.get("channels", [])}
        for name in chan_names:
            rec = rec_chans.get(name, {})
            got = rec.get("display_range")
            want_range = ranges[name]
            ok = (isinstance(got, list) and len(got) == 2
                  and abs(got[0] - want_range[0]) < 1e-9
                  and abs(got[1] - want_range[1]) < 1e-9)
            ck.check("range", "range.value:" + name, ok,
                     "recorded %r expected %r" % (got, want_range))
        by_id = {s["id"]: s for s in info.get("samples", [])}
        for name in chan_names:
            vals = []
            for s in samples:
                for rp in by_id.get(s["id"], {}).get("panels", []):
                    if rp.get("channel") == name:
                        vals.append(tuple(rp.get("display_range") or []))
            uniform = len(set(vals)) == 1 and vals and \
                vals[0] == tuple(ranges[name])
            ck.check("range", "range.uniform:" + name, bool(uniform),
                     "per-sample ranges %r" % (vals,))

    # ---------------------------------------------------------- merge
    if want("merge") and exp["merge_enabled"]:
        for r, s in enumerate(samples):
            pid = "panel_s%d_c%d" % (r, len(s["panels"]) - 1)
            att = svg_images.get(pid)
            ok, detail = False, "missing merge image"
            if att is not None:
                try:
                    w, h, ct, pix, _ = mf.png_decode(
                        base64.b64decode(att["href"].split(",", 1)[1]))
                    exp_rgb = s["panels"][-1]["rgb"]
                    ok = (w, h) == (s["panels"][-1]["width"],
                                    s["panels"][-1]["height"]) \
                        and pix == exp_rgb
                    detail = "merge must be pixel-exact additive composition"
                except Exception as exc:  # noqa: BLE001
                    detail = str(exc)
            ck.check("merge", "merge.additive:" + s["id"], ok, detail)

    # ---------------------------------------------------------- scale bar
    if want("scalebar"):
        by_id = {s["id"]: s for s in info.get("samples", [])}
        ck.check("scalebar", "svg.bar_count",
                 len(svg_bars) == len(samples),
                 "%d bars for %d samples" % (len(svg_bars), len(samples)))
        svg_by_sample = {b.get("data-sample"): b for b in svg_bars}
        for r, s in enumerate(samples):
            sid = s["id"]
            px_um = s["meta"]["pixel_size_x_um"]
            req, lp = s["scale_bar"]["requested_um"], s["scale_bar"]["length_px"]
            rec = by_id.get(sid, {}).get("scale_bar", {})
            ck.check("scalebar", "bar.math:" + sid,
                     rec.get("length_px") == lp
                     and abs(rec.get("requested_length", 0) - req) < 1e-9
                     and abs(rec.get("pixel_size_um", 0) - px_um)
                     < 1e-9 * max(1.0, px_um)
                     and rec.get("unit") == "um",
                     "recorded %r expected length_px=%d req=%r um px=%r um"
                     % (rec, lp, req, px_um))
            ck.check("scalebar", "bar.accuracy:" + sid,
                     abs(rec.get("actual_length", 0) - lp * px_um)
                     <= 1e-9 * max(1.0, lp * px_um)
                     and abs(lp * px_um - req) / req <= 0.05,
                     "actual length must match length_px*pixel_size; "
                     "pixel-rounding deviation from requested <= 5%")
            expected_label = "%s µm" % mf.fmt_len(req)
            ck.check("scalebar", "bar.label:" + sid,
                     rec.get("label") == expected_label,
                     "recorded %r expected %r" % (rec.get("label"),
                                                  expected_label))
            bar = svg_by_sample.get(sid)
            if bar is None:
                ck.fail("scalebar", "bar.svg:" + sid, "no SVG scalebar rect")
            else:
                bp = s["panels"][-1]
                scale_factor = mf.LAYOUT["col_w"] / float(bp["width"])
                bar_r = int(round(lp * scale_factor))
                want_w = bar_r * mf.SVG_SCALE
                got_w = float(bar.get("width", "nan"))
                ck.check("scalebar", "bar.svg:" + sid,
                         abs(got_w - want_w) < 1e-6
                         and bar.get("data-label") == expected_label,
                         "svg width=%r expected %r (=%d px)"
                         % (got_w, want_w, lp))

    # ---------------------------------------------------------- raster png
    if want("raster"):
        try:
            with open(paths["figure.png"], "rb") as fpng:
                w, h, ct, pix, phys = mf.png_decode(fpng.read())
            ck.check("raster", "png.canvas", (w, h) == (fw, fh),
                     "got %dx%d expected %dx%d" % (w, h, fw, fh))
            ppm = phys[0] if phys else None
            ck.check("raster", "png.dpi",
                     ppm == 11811 and phys and phys[2] == 1,
                     "pHYs=%r expected 11811 px/m (300 dpi)" % (phys,))
            ok_bg = True
            bgname = str(exp["cfg"].get("figure", {})
                         .get("background", "black")).lower()
            bg = (255, 255, 255) if bgname == "white" else (0, 0, 0)
            for (px_, py_) in ((2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3)):
                o = (py_ * w + px_) * 3
                if tuple(pix[o:o + 3]) != bg:
                    ok_bg = False
            ck.check("raster", "png.background", ok_bg)
            for r, s in enumerate(samples):
                label_y, panel_y = layout["row_y"][r]
                for c, p in enumerate(s["panels"]):
                    x = mf.LAYOUT["pad"] + c * (mf.LAYOUT["col_w"]
                                                + mf.LAYOUT["pad"])
                    dw, dh = mf.resample_size(p["width"], p["height"])
                    ok, bad = True, None
                    for fx in (0.1, 0.3, 0.5, 0.7, 0.9):
                        for fy in (0.1, 0.3, 0.5, 0.7, 0.9):
                            i = min(dw - 1, int(fx * dw))
                            j = min(dh - 1, int(fy * dh))
                            si, sj = i * p["width"] // dw, \
                                j * p["height"] // dh
                            o = ((panel_y + j) * w + x + i) * 3
                            so = (sj * p["width"] + si) * 3
                            if pix[o:o + 3] != p["rgb"][so:so + 3]:
                                ok, bad = False, (i, j)
                                break
                        if not ok:
                            break
                    ck.check("raster",
                             "png.panel:%s/%s" % (s["id"], p["channel"]),
                             ok, "mismatch at %r" % (bad,))
            # scale bar raster pixels
            for r, s in enumerate(samples):
                _, panel_y = layout["row_y"][r]
                bp = s["panels"][-1]
                bx = mf.LAYOUT["pad"] + (exp["n_cols"] - 1) * \
                    (mf.LAYOUT["col_w"] + mf.LAYOUT["pad"])
                bar_r = int(round(s["scale_bar"]["length_px"]
                                  * mf.LAYOUT["col_w"] / float(bp["width"])))
                _, bdh = mf.resample_size(bp["width"], bp["height"])
                bx1 = bx + mf.LAYOUT["col_w"] - mf.LAYOUT["bar_margin"] - bar_r
                by1 = panel_y + bdh - mf.LAYOUT["bar_margin"] \
                    - mf.LAYOUT["bar_h"]
                bgname = str(exp["cfg"].get("figure", {})
                             .get("background", "black")).lower()
                bcol = (0, 0, 0) if bgname == "white" else (255, 255, 255)
                ok = True
                for fy in (0.25, 0.5, 0.75):
                    for fx in (0.1, 0.5, 0.9):
                        px_ = bx1 + int(fx * (bar_r - 1))
                        py_ = by1 + int(fy * (mf.LAYOUT["bar_h"] - 1))
                        o = (py_ * w + px_) * 3
                        if tuple(pix[o:o + 3]) != bcol:
                            ok = False
                ck.check("raster", "png.bar:" + s["id"], ok,
                         "bar interior must be solid at (%d,%d)+(%d,%d)"
                         % (bx1, by1, bar_r, mf.LAYOUT["bar_h"]))
        except Exception as exc:  # noqa: BLE001
            ck.fail("raster", "png.decode", str(exc))

    # ---------------------------------------------------------- svg structure
    if want("files"):
        ck.check("files", "svg.editable_text",
                 len(svg_texts) >= len(samples),
                 "SVG text must stay editable <text>, found %d"
                 % len(svg_texts))
        labels = {(_local(t.tag), t.attrib.get("class"),
                   (t.text or "").strip()) for t in svg_texts}
        for s in samples:
            want_label = "%s µm" % mf.fmt_len(
                s["scale_bar"]["requested_um"])
            ck.check("files", "svg.bar_label:" + s["id"],
                     any(cls == "scalebar-label" and txt == want_label
                         for (_, cls, txt) in labels),
                     "editable label %r missing in SVG" % want_label)
        vb = root.attrib.get("viewBox", "")
        ck.check("files", "svg.viewbox",
                 vb == "0 0 %g %g" % (fw * mf.SVG_SCALE, fh * mf.SVG_SCALE),
                 "viewBox=%r" % vb)
        with open(paths["figure.pdf"], "rb") as fpdf:
            pdf = fpdf.read()
        ck.check("files", "pdf.structure",
                 pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF"),
                 "bad PDF header/trailer")
        n_img = len(re.findall(rb"/Subtype /Image", pdf))
        n_panels = sum(len(s["panels"]) for s in samples)
        ck.check("files", "pdf.images", n_img == n_panels,
                 "%d image XObjects, expected %d" % (n_img, n_panels))
        m = re.search(rb"/MediaBox \[0 0 ([0-9.]+) ([0-9.]+)\]", pdf)
        ok = bool(m) and abs(float(m.group(1)) - fw * mf.PDF_SCALE) < 1e-6 \
            and abs(float(m.group(2)) - fh * mf.PDF_SCALE) < 1e-6
        ck.check("files", "pdf.mediabox", ok,
                 "MediaBox %r expected %gx%g"
                 % (m.groups() if m else None,
                    fw * mf.PDF_SCALE, fh * mf.PDF_SCALE))

    summarize(ck, only)
    return ck


def summarize(ck, only):
    pass


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    only = None
    as_json = "--json" in argv
    for a in argv:
        if a.startswith("--only="):
            only = a.split("=", 1)[1]
    if len(args) != 2:
        sys.stderr.write("usage: validate_figure.py <input_dir> <output_dir> "
                         "[--only=g1,g2] [--json]\n")
        return 2
    try:
        ck = run(args[0], args[1], only)
    except mf.FigError as exc:
        sys.stderr.write("validator input error: %s\n" % exc)
        return 2
    n_ok = sum(1 for r in ck.results if r["ok"])
    if as_json:
        print(json.dumps({"passed": n_ok, "total": len(ck.results),
                          "checks": ck.results}, indent=2,
                         ensure_ascii=False))
    else:
        for r in ck.results:
            print("%s [%s] %s%s" % ("PASS" if r["ok"] else "FAIL",
                                    r["group"], r["name"],
                                    (" :: " + r["detail"])
                                    if (r["detail"] and not r["ok"]) else ""))
        print("== %d/%d checks passed ==" % (n_ok, len(ck.results)))
    return 0 if n_ok == len(ck.results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
