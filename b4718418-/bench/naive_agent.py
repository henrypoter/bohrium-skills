#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""naive_agent.py <input_dir> <output_dir>

A deliberately "basic agent" baseline for the gain comparison: same input,
same permissions (pure stdlib, offline), but WITHOUT the skill's rules.
It reproduces the classic mistakes named in the task statement:
  - channel order taken blindly from figure.json (metadata/page_order
    ignored)                      -> wrong channel correspondence
  - pixel size assumed 1.0 um/px (metadata not read, units not converted)
                                  -> wrong scale bar + wrong metadata record
  - per-sample min/max autoscale  -> display ranges differ across samples
  - fixed 100 px bar labeled "10 um"
  - bit depth hardcoded to 16
  - PNG written without a pHYs (dpi) chunk
It reuses make_figure's codecs/layout so the comparison isolates RULES,
not coding ability.
"""
import base64
import json
import os
import sys

sys.dont_write_bytecode = True  # keep the submission package text-only
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import make_figure as mf


def build(input_dir, output_dir):
    cfg = mf.load_config(input_dir)
    chan_names = [c["name"] for c in cfg["channels"]]
    colors = {c["name"]: mf.parse_color(c.get("color"), c["name"], i)
              for i, c in enumerate(cfg["channels"])}
    samples = []
    for scfg in cfg["samples"]:
        tiff = mf.read_tiff(os.path.join(input_dir, scfg["image"]))
        pages = tiff["pages"]
        panels = []
        rgbs = []
        ranges = {}
        for ci, name in enumerate(chan_names):
            page = pages[ci]  # naive: config order == page order
            lo, hi = float(min(page["pixels"])), float(max(page["pixels"]))
            ranges[name] = [lo, hi]  # naive: per-sample range
            rgb = mf.colorize(mf.normalize8(page["pixels"], lo, hi),
                              colors[name])
            rgbs.append(rgb)
            panels.append({"role": "channel", "channel": name, "page": ci,
                           "width": page["width"], "height": page["height"],
                           "rgb": rgb})
        mrgb = mf.merge_additive(rgbs, panels[0]["width"]
                                 * panels[0]["height"])
        panels.append({"role": "merge", "channel": "Merge", "page": None,
                       "width": panels[0]["width"],
                       "height": panels[0]["height"], "rgb": mrgb})
        samples.append({"id": scfg["id"], "file": scfg["image"],
                        "bits": pages[0]["bits"], "w": panels[0]["width"],
                        "h": panels[0]["height"], "panels": panels,
                        "ranges": ranges})

    n_cols = len(chan_names) + 1
    layout = mf.compute_layout([(s["w"], s["h"]) for s in samples], n_cols)
    fw, fh_h = layout["fw"], layout["fh"]
    buf = bytearray(bytes((0, 0, 0)) * (fw * fh_h))
    svg_images, svg_bars = [], []
    pdf_panels = []
    info_samples = []
    for r, s in enumerate(samples):
        _, panel_y = layout["row_y"][r]
        rec_panels = []
        for c, p in enumerate(s["panels"]):
            x = mf.LAYOUT["pad"] + c * (mf.LAYOUT["col_w"] + mf.LAYOUT["pad"])
            dw, dh = mf.resample_size(p["width"], p["height"])
            src = p["rgb"]
            for j in range(dh):
                sj = j * p["height"] // dh
                row = bytearray(dw * 3)
                srow = src[sj * p["width"] * 3:(sj + 1) * p["width"] * 3]
                for i in range(dw):
                    si = i * p["width"] // dw
                    row[i * 3:i * 3 + 3] = srow[si * 3:si * 3 + 3]
                buf[(panel_y + j) * fw * 3 + x * 3:
                    (panel_y + j) * fw * 3 + x * 3 + dw * 3] = row
            b64 = base64.b64encode(mf.png_encode(p["width"], p["height"],
                                                 src, color_type=2)).decode()
            svg_images.append(('panel_s%d_c%d' % (r, c), x * mf.SVG_SCALE,
                               panel_y * mf.SVG_SCALE, dw * mf.SVG_SCALE,
                               dh * mf.SVG_SCALE, b64))
            pdf_panels.append((x * mf.PDF_SCALE, panel_y * mf.PDF_SCALE,
                               dw * mf.PDF_SCALE, dh * mf.PDF_SCALE,
                               src, p["width"], p["height"]))
            rec_panels.append({"role": p["role"], "channel": p["channel"],
                               "page": p["page"], "width_px": p["width"],
                               "height_px": p["height"],
                               "display_range": (s["ranges"].get(p["channel"])
                                                 if p["role"] == "channel"
                                                 else None)})
        # naive scale bar: fixed 100 px labeled 10 um, pixel size assumed 1um
        bp = s["panels"][-1]
        bx = mf.LAYOUT["pad"] + (n_cols - 1) * (mf.LAYOUT["col_w"]
                                                + mf.LAYOUT["pad"])
        _, bdh = mf.resample_size(bp["width"], bp["height"])
        bar_r = int(round(100 * mf.LAYOUT["col_w"] / float(bp["width"])))
        bx1 = bx + mf.LAYOUT["col_w"] - mf.LAYOUT["bar_margin"] - bar_r
        by1 = panel_y + bdh - mf.LAYOUT["bar_margin"] - mf.LAYOUT["bar_h"]
        mf.fill_rect(buf, fw, fh_h, bx1, by1, bar_r, mf.LAYOUT["bar_h"],
                     (255, 255, 255))
        svg_bars.append((bx1 * mf.SVG_SCALE, by1 * mf.SVG_SCALE,
                         bar_r * mf.SVG_SCALE,
                         mf.LAYOUT["bar_h"] * mf.SVG_SCALE, s["id"], "10 µm"))
        info_samples.append({
            "id": s["id"], "source_file": s["file"],
            "image": {"width_px": s["w"], "height_px": s["h"],
                      "bit_depth": 16,  # naive: hardcoded
                      "physical_pixel_size": {"x": 1.0, "y": 1.0,
                                              "unit": "um"}},
            "panels": rec_panels,
            "scale_bar": {"requested_length": 10.0, "actual_length": 10.0,
                          "unit": "um", "length_px": 100,
                          "pixel_size_um": 1.0, "label": "10 µm"}})

    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="%g" height="%g" '
             'viewBox="0 0 %g %g">' % (fw * mf.SVG_SCALE, fh_h * mf.SVG_SCALE,
                                       fw * mf.SVG_SCALE, fh_h * mf.SVG_SCALE)]
    for (pid, x, y, w, h, b64) in svg_images:
        parts.append('<image id="%s" x="%g" y="%g" width="%g" height="%g" '
                     'preserveAspectRatio="none" '
                     'href="data:image/png;base64,%s"/>' % (pid, x, y, w, h,
                                                            b64))
    for (x, y, w, h, sid, label) in svg_bars:
        parts.append('<rect class="scalebar" data-sample="%s" data-label="%s" '
                     'x="%g" y="%g" width="%g" height="%g" fill="#FFFFFF"/>'
                     % (sid, label, x, y, w, h))
        parts.append('<text class="scalebar-label" x="%g" y="%g" '
                     'font-size="12" fill="#FFFFFF">%s</text>'
                     % (x, y - 2, label))
    parts.append("</svg>")

    os.makedirs(output_dir, exist_ok=True)
    with open(os.path.join(output_dir, "figure.svg"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(parts))
    with open(os.path.join(output_dir, "figure.pdf"), "wb") as fh:
        fh.write(mf.build_pdf(pdf_panels, [], [], fw * mf.PDF_SCALE,
                              fh_h * mf.PDF_SCALE, (0, 0, 0)))
    with open(os.path.join(output_dir, "figure.png"), "wb") as fh:
        fh.write(mf.png_encode(fw, fh_h, bytes(buf),
                               color_type=2))  # no dpi chunk (naive)
    info = {"skill": "naive-baseline", "challenge": mf.CHALLENGE,
            "figure": {"dpi": 300, "canvas_px": {"width": fw, "height": fh_h},
                       "layout": {"rows": len(samples), "cols": n_cols}},
            "channels": [{"name": n,
                          "display_range": samples[0]["ranges"][n]}
                         for n in chan_names],
            "samples": info_samples}
    with open(os.path.join(output_dir, "figure_info.json"), "w",
              encoding="utf-8") as fh:
        json.dump(info, fh, indent=2)
    with open(os.path.join(output_dir, "result.json"), "w",
              encoding="utf-8") as fh:
        json.dump({"status": "success", "challenge": mf.CHALLENGE,
                   "gain": {"command": ""}}, fh)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.stderr.write("usage: naive_agent.py <input_dir> <output_dir>\n")
        sys.exit(2)
    build(sys.argv[1], sys.argv[2])
