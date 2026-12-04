#!/usr/bin/env python3
"""确定性生成 examples/minimal 最小示例图稿包（figure.svg + data.json）。

仅维护/重建示例时使用；bench 与 Skill 运行不依赖本脚本。
用法：python3 bench/make_example.py
"""
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "examples", "minimal")

W, H = 960, 420
LX0, LX1, Y0, Y1 = 70, 450, 340, 40      # 左面板绘图区（patterns）
RX0, RX1 = 540, 930                       # 右面板绘图区（cards）
TMIN, TMAX, IMAX = 10.0, 80.0, 100.0

SAMPLES = [
    {"id": "S1", "name": "NCM-111", "color": "#D7263D",
     "pdf_card": "PDF#04-009-8712",
     "peaks": [(18.72, 100.0), (44.36, 80.0), (64.90, 60.0)]},
    {"id": "S2", "name": "LCO-55", "color": "#1B9E77",
     "pdf_card": "PDF#04-015-2140",
     "peaks": [(26.10, 90.0), (47.40, 70.0)]},
]
SIGMA = 0.35


def x_left(t):
    return LX0 + (t - TMIN) / (TMAX - TMIN) * (LX1 - LX0)


def x_right(t):
    return RX0 + (t - TMIN) / (TMAX - TMIN) * (RX1 - RX0)


def y_val(v):
    return Y0 - v / IMAX * (Y0 - Y1)


def pattern(peaks):
    pts = []
    t = TMIN
    while t <= TMAX + 1e-9:
        inten = 2.0 + sum(h * math.exp(-0.5 * ((t - m) / SIGMA) ** 2) for m, h in peaks)
        pts.append([round(t, 2), round(min(inten, IMAX), 2)])
        t += 0.5
    return pts


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_svg(data):
    el = []
    el.append('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
              'viewBox="0 0 %d %d">' % (W, H, W, H))
    el.append('  <rect id="bg" x="0" y="0" width="%d" height="%d" fill="#FFFFFF"/>' % (W, H))
    el.append('  <g id="panel-patterns">')
    el.append('    <text id="panel-title-patterns" x="70" y="24" font-size="14" '
              'fill="#000000">XRD Patterns</text>')
    # 坐标轴与刻度
    el.append('    <line id="axis-x" x1="%d" y1="%d" x2="%d" y2="%d" stroke="#000000" '
              'stroke-width="1"/>' % (LX0, Y0, LX1, Y0))
    el.append('    <line id="axis-y" x1="%d" y1="%d" x2="%d" y2="%d" stroke="#000000" '
              'stroke-width="1"/>' % (LX0, Y0, LX0, Y1))
    for i, t in enumerate(data["axes"]["x"]["ticks"]):
        el.append('    <text id="x-tick-%d" x="%.1f" y="360" font-size="10" fill="#000000" '
                  'text-anchor="middle">%s</text>' % (i, x_left(t), int(t) if float(t).is_integer() else t))
    for i, v in enumerate(data["axes"]["y"]["ticks"]):
        el.append('    <text id="y-tick-%d" x="62" y="%.1f" font-size="10" fill="#000000" '
                  'text-anchor="end">%s</text>' % (i, y_val(v) + 3, int(v) if float(v).is_integer() else v))
    el.append('    <text id="x-axis-label" x="260" y="392" font-size="12" fill="#000000" '
              'text-anchor="middle">%s</text>' % esc(data["axes"]["x"]["label"]))
    el.append('    <text id="y-axis-label" x="16" y="30" font-size="12" '
              'fill="#000000">%s</text>' % esc(data["axes"]["y"]["label"]))
    # 实验曲线（严禁修改区）
    for s in data["samples"]:
        pts = " ".join("%.1f,%.1f" % (x_left(t), y_val(v)) for t, v in s["pattern"])
        el.append('    <polyline id="curve-%s" points="%s" fill="none" stroke="%s" '
                  'stroke-width="1.5"/>' % (s["id"], pts, s["color"]))
    # 峰位标签
    for s in data["samples"]:
        for i, p in enumerate(s["peaks"]):
            el.append('    <text id="peak-label-%s-%d" x="%.1f" y="%.1f" font-size="10" '
                      'fill="#000000">%s</text>'
                      % (s["id"], i, x_left(p["two_theta"]) + 4,
                         max(y_val(p["intensity"]) - 6, 48.0), esc(p["label"])))
    # 图例
    for i, s in enumerate(data["samples"]):
        y = 30 + i * 22
        el.append('    <line id="legend-swatch-%s" x1="300" y1="%d" x2="330" y2="%d" '
                  'stroke="%s" stroke-width="3"/>' % (s["id"], y, y, s["color"]))
        el.append('    <text id="legend-label-%s" x="336" y="%d" font-size="12" '
                  'fill="#000000">%s</text>' % (s["id"], y + 4, esc(s["name"])))
    el.append('  </g>')
    el.append('  <g id="panel-cards">')
    el.append('    <text id="panel-title-cards" x="930" y="24" font-size="14" fill="#000000" '
              'text-anchor="end">Reference Cards</text>')
    el.append('    <line id="axis-x-cards" x1="%d" y1="%d" x2="%d" y2="%d" stroke="#000000" '
              'stroke-width="1"/>' % (RX0, Y0, RX1, Y0))
    for i, s in enumerate(data["samples"]):
        el.append('    <text id="pdf-card-%s" x="540" y="%d" font-size="11" '
                  'fill="#000000">%s</text>' % (s["id"], 50 + i * 18, esc(s["pdf_card"])))
        for j, p in enumerate(s["peaks"]):
            x = x_right(p["two_theta"])
            el.append('    <line id="card-line-%s-%d" x1="%.1f" y1="%d" x2="%.1f" y2="%.1f" '
                      'stroke="%s" stroke-width="2"/>' % (s["id"], j, x, Y0, x,
                                                          Y0 - p["intensity"] * 2, s["color"]))
    el.append('  </g>')
    el.append('</svg>')
    return "\n".join(el) + "\n"


def build_data():
    return {
        "schema": "xrd-figure-pack/v1",
        "figure": {"width": W, "height": H, "layout": "double-panel",
                   "panels": ["patterns", "cards"]},
        "axes": {"x": {"label": "2theta (deg)", "min": TMIN, "max": TMAX,
                       "ticks": [10, 20, 30, 40, 50, 60, 70, 80]},
                 "y": {"label": "Intensity (a.u.)", "min": 0, "max": IMAX,
                       "ticks": [0, 20, 40, 60, 80, 100]}},
        "samples": [
            {"id": s["id"], "name": s["name"], "color": s["color"],
             "pdf_card": s["pdf_card"],
             "peaks": [{"two_theta": m, "intensity": h, "label": "%.2f" % m}
                       for m, h in s["peaks"]],
             "pattern": pattern(s["peaks"])}
            for s in SAMPLES
        ],
    }


def main():
    os.makedirs(OUT, exist_ok=True)
    data = build_data()
    with open(os.path.join(OUT, "data.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT, "figure.svg"), "w", encoding="utf-8") as fh:
        fh.write(build_svg(data))
    print("written: %s" % os.path.abspath(OUT))


if __name__ == "__main__":
    main()
