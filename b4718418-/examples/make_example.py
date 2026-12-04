#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_example.py -- generate the minimal example input and run the skill.

  python3 examples/make_example.py

Creates examples/minimal_case/input (figure.json + one 2-page 16-bit TIFF
with OME-XML metadata), runs make_figure.py into
examples/minimal_case/output, then validates the result.
Only text files live in the repo; the TIFF is generated on demand.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True  # keep the submission package text-only
sys.path.insert(0, os.path.join(ROOT, "bench"))
import casegen  # noqa: E402

# generated binaries (TIFF/PNG/PDF) live outside the package (text-only rule)
BASE = os.environ.get("EXAMPLE_WORK") or os.path.join(
    tempfile.gettempdir(), "b4718418_example")
IN = os.path.join(BASE, "minimal_case", "input")
OUT = os.path.join(BASE, "minimal_case", "output")


def main():
    chans = ["DAPI", "EGFP"]
    pages = []
    for ci, _ in enumerate(chans):
        img = casegen.synth_image(64, 48, 16, seed=7 + ci, n_blobs=12,
                                  base=350, peak=32000 - ci * 8000,
                                  blob_r=2.6 + ci)
        pages.append((64, 48, 16, img))
    casegen.write_case(IN, {
        "samples": [{"id": "Demo", "image": "demo.tif"}],
        "channels": [{"name": "DAPI"}, {"name": "EGFP"}],
        "merge": {"enabled": True},
        "scale_bar": {"length": 2, "unit": "um"}},
        [{"file": "demo.tif", "pages": pages,
          "description": casegen.ome_xml("demo", 64, 48, chans, 0.13,
                                         "µm", 16)}])
    print("input ->", IN)
    rc = subprocess.call([sys.executable,
                          os.path.join(ROOT, "make_figure.py"), IN, OUT])
    if rc != 0:
        return rc
    rc = subprocess.call([sys.executable,
                          os.path.join(ROOT, "tools", "validate_figure.py"),
                          IN, OUT])
    print("output ->", OUT)
    return rc


if __name__ == "__main__":
    sys.exit(main())
