#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py -- full bench for the fluorescence-figure skill.

  python3 bench/bench_run.py

Suite:
  POSITIVE  4 generated cases spanning the task's variation axes
            (metadata source, unit, bit depth, channel order, sample count,
            image size). make_figure.py must succeed and
            tools/validate_figure.py must pass EVERY check (zero false-kill).
  MUTATION  9 corruptions of a valid output; the validator MUST fail each
            (must-hit), with at least one failed check in the expected group.
  ERROR     3 named failure inputs; make_figure.py must exit with the
            documented exit code.
  GAIN      basic agent vs skill on the same case/permissions; skill must
            pass strictly more checks. Writes result.json with gain block.

Exit 0 iff everything is green.
"""
import base64
import binascii
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BENCH = os.path.dirname(os.path.abspath(__file__))
# Work files (binary TIFF/PNG/PDF artifacts) live OUTSIDE the package so the
# submission stays text-only; override with BENCH_WORK.
WORK = os.environ.get("BENCH_WORK") or os.path.join(
    tempfile.gettempdir(), "b4718418_bench_work")
sys.dont_write_bytecode = True  # keep the submission package text-only
sys.path.insert(0, ROOT)
sys.path.insert(0, BENCH)

import make_figure as mf  # noqa: E402
import casegen  # noqa: E402

MAKE = os.path.join(ROOT, "make_figure.py")
VALIDATOR = os.path.join(ROOT, "tools", "validate_figure.py")
NAIVE = os.path.join(BENCH, "naive_agent.py")
GAIN = os.path.join(BENCH, "compare_gain.py")


def run(cmd, **kw):
    return subprocess.run([sys.executable] + cmd, capture_output=True,
                          text=True, **kw)


def fresh(d):
    if os.path.isdir(d):
        shutil.rmtree(d)
    os.makedirs(d)


# ---------------------------------------------------------------- mutations
def load_info(out):
    with open(os.path.join(out, "figure_info.json"), encoding="utf-8") as fh:
        return json.load(fh)


def save_info(out, info):
    with open(os.path.join(out, "figure_info.json"), "w",
              encoding="utf-8") as fh:
        json.dump(info, fh, indent=2, ensure_ascii=False)


def svg_path(out):
    return os.path.join(out, "figure.svg")


def m01_channel_swap(out):
    info = load_info(out)
    p = info["samples"][0]["panels"]
    p[0]["channel"], p[1]["channel"] = p[1]["channel"], p[0]["channel"]
    save_info(out, info)


def m02_range_break(out):
    info = load_info(out)
    rng = info["samples"][1]["panels"][0]["display_range"]
    rng[1] = rng[1] + 100.0
    save_info(out, info)


def m03_scalebar_wrong(out):
    info = load_info(out)
    sb = info["samples"][0]["scale_bar"]
    sb["length_px"] = int(round(sb["length_px"] * 1.2)) + 3
    save_info(out, info)
    with open(svg_path(out), encoding="utf-8") as fh:
        svg = fh.read()
    import re
    m = re.search(r'(<rect class="scalebar"[^>]*width=")([0-9.]+)(")',
                  svg)
    w = float(m.group(2))
    svg = svg[:m.start(2)] + ("%g" % (w * 1.2 + 3)) + svg[m.end(2):]
    with open(svg_path(out), "w", encoding="utf-8") as fh:
        fh.write(svg)


def m04_unit_error(out):
    info = load_info(out)
    pps = info["samples"][0]["image"]["physical_pixel_size"]
    pps["x"] = pps["x"] * 1000.0  # nm value recorded as um
    pps["y"] = pps["y"] * 1000.0
    save_info(out, info)


def m05_bitdepth_wrong(out):
    info = load_info(out)
    info["samples"][0]["image"]["bit_depth"] = 8
    save_info(out, info)


def _swap_svg_payload(out, id_a, id_b):
    import re
    with open(svg_path(out), encoding="utf-8") as fh:
        svg = fh.read()
    pat = r'(<image id="%s" [^>]*href="data:image/png;base64,)([^"]+)(")'
    ma = re.search(pat % id_a, svg)
    mb = re.search(pat % id_b, svg)
    pa, pb = ma.group(2), mb.group(2)
    svg = svg.replace(pa, "@@TMP@@").replace(pb, pa).replace("@@TMP@@", pb)
    with open(svg_path(out), "w", encoding="utf-8") as fh:
        fh.write(svg)


def m06_panel_swap(out):
    _swap_svg_payload(out, "panel_s0_c0", "panel_s1_c0")


def m09_merge_wrong(out):
    _swap_svg_payload(out, "panel_s0_c0", "panel_s0_c3")


def m07_dpi_wrong(out):
    p = os.path.join(out, "figure.png")
    data = open(p, "rb").read()
    i = data.find(b"pHYs")
    ppm = int(round(96 / 0.0254))
    payload = struct.pack(">IIB", ppm, ppm, 1)
    crc = binascii.crc32(b"pHYs" + payload) & 0xFFFFFFFF
    data = data[:i - 4] + struct.pack(">I", 9) + b"pHYs" + payload \
        + struct.pack(">I", crc) + data[i + 4 + 9 + 4:]
    open(p, "wb").write(data)


def m08_crop_panel(out):
    import re
    with open(svg_path(out), encoding="utf-8") as fh:
        svg = fh.read()
    pat = r'(<image id="panel_s0_c0" [^>]*href="data:image/png;base64,)' \
          r'([^"]+)(")'
    m = re.search(pat, svg)
    w, h, ct, pix, _ = mf.png_decode(base64.b64decode(m.group(2)))
    w2 = int(w * 0.9)  # crop 10% off the right edge (forbidden)
    cropped = bytearray()
    for y in range(h):
        cropped += pix[y * w * 3: y * w * 3 + w2 * 3]
    b64 = base64.b64encode(mf.png_encode(w2, h, bytes(cropped),
                                         color_type=2)).decode()
    svg = svg[:m.start(2)] + b64 + svg[m.end(2):]
    with open(svg_path(out), "w", encoding="utf-8") as fh:
        fh.write(svg)


MUTATIONS = [
    ("M01_channel_swap", m01_channel_swap, {"channels"},
     "figure_info panel channel labels swapped"),
    ("M02_range_break", m02_range_break, {"range"},
     "one sample's display range no longer uniform"),
    ("M03_scalebar_wrong", m03_scalebar_wrong, {"scalebar"},
     "scale bar length_px / SVG width off by 20%"),
    ("M04_unit_error", m04_unit_error, {"metadata"},
     "pixel size recorded with wrong unit conversion"),
    ("M05_bitdepth_wrong", m05_bitdepth_wrong, {"metadata"},
     "bit depth recorded as 8 instead of 16"),
    ("M06_panel_swap", m06_panel_swap, {"channels"},
     "embedded bitmaps of two samples swapped"),
    ("M07_dpi_wrong", m07_dpi_wrong, {"raster"},
     "figure.png pHYs changed to 96 dpi"),
    ("M08_crop_panel", m08_crop_panel, {"channels"},
     "embedded panel cropped by 10% (forbidden)"),
    ("M09_merge_wrong", m09_merge_wrong, {"merge", "channels"},
     "merge panel replaced by a single channel"),
]


# ---------------------------------------------------------------- bench
def main():
    fresh(WORK)
    cases = casegen.build_cases(os.path.join(WORK, "cases"))
    results = {"positive": [], "mutation": [], "error": [], "gain": None}

    # ---------------- positive
    skill_out_P1 = None
    for name, input_dir in sorted(cases.items()):
        out = os.path.join(WORK, "positive", name, "output")
        fresh(os.path.dirname(out))
        p1 = run([MAKE, input_dir, out])
        p2 = run([VALIDATOR, input_dir, out, "--json"]) if p1.returncode == 0 \
            else None
        if p1.returncode != 0:
            results["positive"].append((name, False,
                                        "make_figure rc=%d: %s"
                                        % (p1.returncode,
                                           p1.stderr.strip()[:200])))
        else:
            rep = json.loads(p2.stdout)
            ok = p2.returncode == 0
            detail = "" if ok else "; ".join(
                "%s:%s" % (c["group"], c["name"])
                for c in rep["checks"] if not c["ok"])[:300]
            results["positive"].append(
                (name, ok, "%d/%d checks %s"
                 % (rep["passed"], rep["total"], detail)))
        if name == "P1_ome_um_2x3":
            skill_out_P1 = out

    # ---------------- mutations (on a fresh copy of the valid P1 output)
    base_out = os.path.join(WORK, "mutation", "base_output")
    fresh(os.path.dirname(base_out))
    p = run([MAKE, cases["P1_ome_um_2x3"], base_out])
    assert p.returncode == 0, p.stderr
    for mname, fn, groups, desc in MUTATIONS:
        out = os.path.join(WORK, "mutation", mname, "output")
        fresh(os.path.dirname(out))
        shutil.copytree(base_out, out)
        fn(out)
        p = run([VALIDATOR, cases["P1_ome_um_2x3"], out, "--json"])
        if p.returncode == 0:
            results["mutation"].append((mname, False, "NOT detected: " + desc))
            continue
        rep = json.loads(p.stdout)
        failed_groups = {c["group"] for c in rep["checks"] if not c["ok"]}
        hit = bool(failed_groups & groups)
        results["mutation"].append(
            (mname, hit, "detected in %s (expected %s)"
             % (sorted(failed_groups), sorted(groups))))

    # ---------------- error handling
    # E1: metadata removed (sidecar deleted, no OME, no resolution tags)
    e1_in = os.path.join(WORK, "error", "E1_missing_metadata", "input")
    shutil.copytree(cases["P2_sidecar_nm_3x2"], e1_in)
    for f in os.listdir(e1_in):
        if f.endswith(".json") and f != "figure.json":
            os.remove(os.path.join(e1_in, f))
    p = run([MAKE, e1_in, os.path.join(WORK, "error", "E1_out")])
    results["error"].append(("E1_missing_metadata", p.returncode == 4,
                             "rc=%d (want 4)" % p.returncode))
    # E2: channel not present in image
    e2_in = os.path.join(WORK, "error", "E2_unknown_channel", "input")
    shutil.copytree(cases["P1_ome_um_2x3"], e2_in)
    with open(os.path.join(e2_in, "figure.json"), encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg["channels"][0]["name"] = "BOGUS"
    with open(os.path.join(e2_in, "figure.json"), "w",
              encoding="utf-8") as fh:
        json.dump(cfg, fh)
    p = run([MAKE, e2_in, os.path.join(WORK, "error", "E2_out")])
    results["error"].append(("E2_unknown_channel", p.returncode == 5,
                             "rc=%d (want 5)" % p.returncode))
    # E3: figure.json missing
    e3_in = os.path.join(WORK, "error", "E3_no_config", "input")
    fresh(e3_in)
    p = run([MAKE, e3_in, os.path.join(WORK, "error", "E3_out")])
    results["error"].append(("E3_no_config", p.returncode == 2,
                             "rc=%d (want 2)" % p.returncode))

    # ---------------- gain: basic agent vs skill (same input/permissions)
    naive_out = os.path.join(WORK, "gain", "baseline")
    result_out = os.path.join(WORK, "gain", "result.json")
    fresh(os.path.dirname(naive_out))
    p = run([NAIVE, cases["P1_ome_um_2x3"], naive_out])
    if p.returncode != 0:
        results["gain"] = ("gain", False, "naive agent failed: "
                           + p.stderr.strip()[:200])
    else:
        p = run([GAIN, cases["P1_ome_um_2x3"], naive_out, skill_out_P1,
                 result_out])
        with open(result_out, encoding="utf-8") as fh:
            rep = json.load(fh)
        g = rep["gain"]
        ok = g["gain"] is not None and g["gain"] > 0
        results["gain"] = ("gain", ok,
                           "baseline %d/%d skill %d/%d gain %+d"
                           % (g["baseline_agent"]["passed_checks"],
                              g["baseline_agent"]["total_checks"],
                              g["this_skill"]["passed_checks"],
                              g["this_skill"]["total_checks"], g["gain"]))

    # ---------------- summary
    print("=" * 68)
    n_pos_ok = sum(1 for (_, ok, _) in results["positive"] if ok)
    for name, ok, d in results["positive"]:
        print("POSITIVE %s %-22s %s" % ("PASS" if ok else "FAIL", name, d))
    print("positive: %d/%d (zero false-kill required)"
          % (n_pos_ok, len(results["positive"])))
    n_mut_ok = sum(1 for (_, ok, _) in results["mutation"] if ok)
    for name, ok, d in results["mutation"]:
        print("MUTATION %s %-22s %s" % ("HIT" if ok else "MISS", name, d))
    print("mutation: %d/%d (must-hit required)"
          % (n_mut_ok, len(results["mutation"])))
    n_err_ok = sum(1 for (_, ok, _) in results["error"] if ok)
    for name, ok, d in results["error"]:
        print("ERROR    %s %-22s %s" % ("PASS" if ok else "FAIL", name, d))
    print("error: %d/%d" % (n_err_ok, len(results["error"])))
    gname, gok, gd = results["gain"]
    print("GAIN     %s %-22s %s" % ("PASS" if gok else "FAIL", gname, gd))
    all_ok = (n_pos_ok == len(results["positive"])
              and n_mut_ok == len(results["mutation"])
              and n_err_ok == len(results["error"]) and gok)
    print("=" * 68)
    print("BENCH %s: positive %d/%d, mutation %d/%d, error %d/%d, gain %s"
          % ("OK" if all_ok else "FAILED",
             n_pos_ok, len(results["positive"]),
             n_mut_ok, len(results["mutation"]),
             n_err_ok, len(results["error"]), "PASS" if gok else "FAIL"))
    print("work dir: %s (gain result: %s)"
          % (WORK, os.path.join(WORK, "gain", "result.json")))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
