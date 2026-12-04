#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""casegen.py -- synthetic test-case generator (pure stdlib).

Writes multi-page grayscale TIFFs (uncompressed, little-endian, one strip
per page, optional OME-XML in ImageDescription of page 0) plus figure.json
and sidecar JSON metadata, covering the variation axes named by the task:
sample count, channel order/combination, image size, pixel size & unit,
bit depth, and metadata storage location.
"""
import json
import math
import os
import random
import struct
from array import array

OME_TEMPLATE = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
    '<Image ID="Image:0" Name="{name}">'
    '<Pixels ID="Pixels:0" DimensionOrder="XYZCT" Type="{otype}" '
    'SizeX="{w}" SizeY="{h}" SizeC="{c}" SizeZ="1" SizeT="1" '
    'PhysicalSizeX="{psx}" PhysicalSizeY="{psy}" '
    'PhysicalSizeXUnit="{unit}" PhysicalSizeYUnit="{unit}">'
    '{channels}'
    '</Pixels></Image></OME>'
)


def synth_image(w, h, bits, seed, n_blobs, base, peak, blob_r):
    """Deterministic synthetic fluorescence field: dark background + blobs."""
    rng = random.Random(seed)
    maxv = (1 << bits) - 1
    noise = max(2, maxv // 500)
    img = array("H" if bits > 8 else "B",
                [max(0, base + rng.randint(-noise, noise))
                 for _ in range(w * h)])
    for _ in range(n_blobs):
        cx, cy = rng.uniform(0.15, 0.85) * w, rng.uniform(0.15, 0.85) * h
        amp = rng.uniform(0.5, 1.0) * peak
        r = blob_r * rng.uniform(0.6, 1.4)
        r2 = 2.0 * r * r
        x0, x1 = max(0, int(cx - 3 * r)), min(w, int(cx + 3 * r) + 1)
        y0, y1 = max(0, int(cy - 3 * r)), min(h, int(cy + 3 * r) + 1)
        for y in range(y0, y1):
            for x in range(x0, x1):
                g = amp * math.exp(-((x - cx) ** 2 + (y - cy) ** 2) / r2)
                idx = y * w + x
                img[idx] = min(maxv, int(img[idx] + g))
    return img


def write_tiff(path, pages, description=None, xres=None, yres=None,
               resunit=None):
    """pages: list of (w, h, bits, array pixels).

    Writes an uncompressed little-endian baseline TIFF with one strip per
    page. File layout: header | IFD_0..IFD_n | extra data (description,
    resolution rationals) | strip pixel data. Strip offsets are patched in
    a final pass once the extra-data length is known."""
    n = len(pages)

    def shorts(v):
        return struct.pack("<H", v) + b"\x00\x00"

    def longs(v):
        return struct.pack("<I", v)

    # entry counts differ per page (description only on page 0), so IFD
    # offsets are cumulative.
    counts = []
    for i in range(n):
        c = 9 + (3 if xres else 0) + (1 if (description and i == 0) else 0)
        counts.append(c)
    ifd_offsets = []
    off = 8
    for c in counts:
        ifd_offsets.append(off)
        off += 2 + 12 * c + 4
    data_off = off

    extra = bytearray()
    ifd_blobs = []
    for i, (w, h, bits, pix) in enumerate(pages):
        raw = pix.tobytes()
        if struct.pack("=H", 1) != struct.pack("<H", 1) and bits == 16:
            p2 = array("H", pix)
            p2.byteswap()
            raw = p2.tobytes()
        entries = [(256, 4, 1, longs(w)), (257, 4, 1, longs(h)),
                   (258, 3, 1, shorts(bits)), (259, 3, 1, shorts(1)),
                   (262, 3, 1, shorts(1))]
        if description is not None and i == 0:
            d = description.encode("utf-8") + b"\x00"
            extra += d
            entries.append((270, 2, len(d),
                            struct.pack("<I", data_off + len(extra) - len(d))))
        if xres:
            extra += struct.pack("<II", int(round(xres * 1000)), 1000)
            entries.append((282, 5, 1,
                            struct.pack("<I", data_off + len(extra) - 8)))
            extra += struct.pack("<II", int(round((yres or xres) * 1000)),
                                 1000)
            entries.append((283, 5, 1,
                            struct.pack("<I", data_off + len(extra) - 8)))
            entries.append((296, 3, 1, shorts(resunit or 3)))
        entries.append((273, 4, 1, longs(0xFFFFFFFF)))  # patched below
        entries += [(277, 3, 1, shorts(1)), (278, 4, 1, longs(h)),
                    (279, 4, 1, longs(len(raw)))]
        entries.sort()
        ifd_blobs.append((entries, raw))

    pos = data_off + len(extra)  # first strip offset
    blob = bytearray()
    for i, (entries, raw) in enumerate(ifd_blobs):
        patched = [(tag, typ, cnt, struct.pack("<I", pos) if tag == 273
                    else vb) for (tag, typ, cnt, vb) in entries]
        pos += len(raw)
        body = bytearray(struct.pack("<H", len(patched)))
        for (tag, typ, cnt, vb) in patched:
            body += struct.pack("<HHI", tag, typ, cnt) + vb
        body += struct.pack("<I", ifd_offsets[i + 1] if i + 1 < n else 0)
        blob += body
    with open(path, "wb") as fh:
        fh.write(b"II*\x00" + struct.pack("<I", 8))
        fh.write(blob)
        fh.write(extra)
        for (_, raw) in ifd_blobs:
            fh.write(raw)


def ome_xml(name, w, h, chan_names, ps, unit, bits):
    otype = {8: "uint8", 16: "uint16", 32: "float"}[bits]
    chans = "".join('<Channel ID="Channel:0:%d" Name="%s" SamplesPerPixel="1"/>'
                    % (i, c) for i, c in enumerate(chan_names))
    return OME_TEMPLATE.format(name=name, w=w, h=h, c=len(chan_names),
                               otype=otype, psx=ps, psy=ps, unit=unit,
                               channels=chans)


def write_case(root, figure, samples):
    """samples: list of dicts(file, pages=[(w,h,bits,array)], description,
    xres, yres, resunit, sidecar=dict|None)."""
    os.makedirs(root, exist_ok=True)
    for s in samples:
        write_tiff(os.path.join(root, s["file"]), s["pages"],
                   description=s.get("description"),
                   xres=s.get("xres"), yres=s.get("yres"),
                   resunit=s.get("resunit"))
        if s.get("sidecar"):
            base = os.path.splitext(s["file"])[0] + ".json"
            with open(os.path.join(root, base), "w",
                      encoding="utf-8") as fh:
                json.dump(s["sidecar"], fh, indent=2)
    with open(os.path.join(root, "figure.json"), "w", encoding="utf-8") as fh:
        json.dump(figure, fh, indent=2, ensure_ascii=False)


def build_cases(root):
    """Build the positive case suite under <root>/<case>/input. Returns names."""
    cases = {}

    # ---- P1: 2 samples x 3 channels, OME-XML metadata, um units, 16-bit
    d = os.path.join(root, "P1_ome_um_2x3", "input")
    chans = ["DAPI", "EGFP", "mCherry"]
    samples = []
    for si, sid in enumerate(("Control", "Treated")):
        pages = []
        for ci, cname in enumerate(chans):
            w, h = 96 + si * 8, 80
            img = synth_image(w, h, 16, seed=100 + si * 10 + ci,
                              n_blobs=18, base=400,
                              peak=40000 - ci * 9000, blob_r=3.0 + ci)
            pages.append((w, h, 16, img))
        samples.append({
            "file": "%s.tif" % sid.lower(), "pages": pages,
            "description": ome_xml(sid, pages[0][0], pages[0][1], chans,
                                   0.108, "µm", 16)})
    write_case(d, {
        "figure": {"background": "black"},
        "samples": [{"id": "Control", "image": "control.tif"},
                    {"id": "Treated", "image": "treated.tif"}],
        "channels": [{"name": "DAPI"}, {"name": "EGFP"},
                     {"name": "mCherry"}],
        "merge": {"enabled": True},
        "scale_bar": {"auto": True}}, samples)
    cases["P1_ome_um_2x3"] = d

    # ---- P2: 3 samples x 2 channels, sidecar JSON, NM units, mixed sizes
    d = os.path.join(root, "P2_sidecar_nm_3x2", "input")
    chans = ["DAPI", "FITC"]
    samples = []
    for si, sid in enumerate(("S1", "S2", "S3")):
        pages = []
        w, h = (120, 90) if si != 1 else (80, 100)  # mixed sizes allowed
        for ci, cname in enumerate(chans):
            img = synth_image(w, h, 16, seed=200 + si * 10 + ci,
                              n_blobs=14, base=300,
                              peak=30000 + si * 5000, blob_r=4.0)
            pages.append((w, h, 16, img))
        samples.append({
            "file": "%s.tif" % sid, "pages": pages,
            "sidecar": {"physical_pixel_size_x": 65.0,
                        "physical_pixel_size_y": 65.0, "unit": "nm",
                        "bit_depth": 16, "channels": chans}})
    write_case(d, {
        "samples": [{"id": "S1", "image": "S1.tif"},
                    {"id": "S2", "image": "S2.tif"},
                    {"id": "S3", "image": "S3.tif"}],
        "channels": [{"name": "DAPI", "color": "blue"},
                     {"name": "FITC", "color": "green"}],
        "merge": {"enabled": True},
        "scale_bar": {"length": 2, "unit": "um"}}, samples)
    cases["P2_sidecar_nm_3x2"] = d

    # ---- P3: 1 sample x 4 channels, OME nm unit, explicit ranges, no merge
    d = os.path.join(root, "P3_ome_nm_1x4", "input")
    chans = ["DAPI", "EGFP", "mCherry", "Cy5"]
    pages = []
    for ci, cname in enumerate(chans):
        img = synth_image(110, 96, 16, seed=300 + ci, n_blobs=20, base=500,
                          peak=45000 - ci * 7000, blob_r=2.5 + 0.5 * ci)
        pages.append((110, 96, 16, img))
    samples = [{"file": "quad.tif", "pages": pages,
                "description": ome_xml("quad", 110, 96, chans, 210.0,
                                       "nm", 16)}]
    write_case(d, {
        "samples": [{"id": "Quad", "image": "quad.tif"}],
        "channels": [{"name": n} for n in chans],
        "merge": {"enabled": False},
        "display_range": {"DAPI": [500, 40000], "EGFP": [500, 38000],
                          "mCherry": [500, 31000], "Cy5": [500, 24000]},
        "scale_bar": {"length": 10, "unit": "um", "color": "white"}},
        samples)
    cases["P3_ome_nm_1x4"] = d

    # ---- P4: 2 samples, scrambled page order via page_order, 8-bit,
    #          TIFF resolution tags as metadata fallback
    d = os.path.join(root, "P4_pageorder_8bit", "input")
    chans = ["FITC", "DAPI"]  # config order; pages are DAPI-first
    samples = []
    for si, sid in enumerate(("A", "B")):
        pages = []
        for ci, cname in enumerate(("DAPI", "FITC")):  # file page order
            img = synth_image(88, 72, 8, seed=400 + si * 10 + ci,
                              n_blobs=16, base=8, peak=200 - ci * 40,
                              blob_r=3.0)
            pages.append((88, 72, 8, img))
        samples.append({"file": "smp%s.tif" % sid, "pages": pages,
                        "xres": 40000.0, "resunit": 3})  # 40000 px/cm
    write_case(d, {
        "samples": [{"id": "A", "image": "smpA.tif",
                     "page_order": ["DAPI", "FITC"]},
                    {"id": "B", "image": "smpB.tif",
                     "page_order": ["DAPI", "FITC"]}],
        "channels": [{"name": "FITC"}, {"name": "DAPI"}],
        "merge": {"enabled": True},
        "scale_bar": {"auto": True}}, samples)
    cases["P4_pageorder_8bit"] = d
    return cases


if __name__ == "__main__":
    import sys
    root = sys.argv[1] if len(sys.argv) > 1 else "bench_work/cases"
    for name, path in build_cases(root).items():
        print("built", name, "->", path)
