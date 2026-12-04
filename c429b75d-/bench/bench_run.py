#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench：digitize.py 全管线与七道机检的正向零误杀 + 变异必命中。
仅用标准库与临时合成图片/JSON（mksample 现场生成，JPEG 以 base64 文本随包携带），
不包含组织方正式测试答案。运行：python3 bench/bench_run.py"""
import base64
import bisect
import copy
import csv
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "digitize.py")
TMP = tempfile.mkdtemp(prefix="digitize-bench-")
checks = []


def run(*args):
    r = subprocess.run([sys.executable, TOOL, *map(str, args)],
                       capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:300], "stderr": r.stderr[-300:]}


def add(name, condition, detail=""):
    checks.append((name, bool(condition), detail))


def readj(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def writej(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)


def read_csv(path):
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return list(csv.reader(fh))


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows(rows)


def interp(pts, x):
    xs = [p[0] for p in pts]
    i = bisect.bisect_left(xs, x)
    if i == 0:
        return pts[0][1]
    if i >= len(pts):
        return pts[-1][1]
    x0, y0 = pts[i - 1]
    x1, y1 = pts[i]
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def max_line_err(case_dir, out_dir, log_space=False):
    truth = readj(os.path.join(case_dir, "ground_truth.json"))
    rows = read_csv(os.path.join(out_dir, "data.csv"))[1:]
    errs = []
    for s, pts in truth["line"].items():
        for name, x, y in rows:
            if name == s:
                tv = interp(pts, float(x))
                if log_space:
                    errs.append(abs(math.log10(float(y)) - math.log10(tv)))
                else:
                    errs.append(abs(float(y) - tv))
    for s, bars in truth["bar"].items():
        got = {round(float(x), 3): float(y) for name, x, y in rows if name == s}
        for xv, yv in bars:
            errs.append(abs(got.get(round(xv, 3), 1e9) - yv))
    return max(errs) if errs else 1e9


def b64_file(name):
    lines = []
    with open(os.path.join(HERE, name), "r", encoding="utf-8") as fh:
        for ln in fh:
            if not ln.startswith("#"):
                lines.append(ln.strip())
    return base64.b64decode("".join(lines))


# ==================================================================
# 正向：四个案例 + JPEG + audit + gain（零误杀）
# ==================================================================
IN_LIN = os.path.join(TMP, "in-linear")
rc, d = run("mksample", IN_LIN, "--case", "linear")
add("正向:mksample linear 生成样例", rc == 0 and d.get("ok"), str(d))

OUT_LIN = os.path.join(TMP, "out-linear")
rc, d = run(os.path.join(IN_LIN, "sample.png"), os.path.join(IN_LIN, "meta.json"), OUT_LIN)
add("正向:linear 双系列全管线 rc=0 且 status=ok",
    rc == 0 and d.get("ok") and d["result"]["status"] == "ok", str(d)[:400])

rc, d = run("check-meta", os.path.join(IN_LIN, "meta.json"))
add("正向:check-meta 零误杀", rc == 0 and d.get("ok"), str(d))

rc, d = run("check-csv", os.path.join(OUT_LIN, "data.csv"), os.path.join(IN_LIN, "meta.json"))
sp = d.get("series_points", {})
add("正向:check-csv 零误杀且双系列分离(各>500点)",
    rc == 0 and d.get("ok") and sp.get("sample A", 0) > 500 and sp.get("sample B", 0) > 500, str(d))

rc, d = run("check-svg", os.path.join(OUT_LIN, "figure.svg"), os.path.join(IN_LIN, "meta.json"))
add("正向:check-svg 零误杀(文字可编辑+真实矢量)", rc == 0 and d.get("ok"), str(d))

rc, d = run("check-fidelity", os.path.join(IN_LIN, "sample.png"),
            os.path.join(IN_LIN, "meta.json"), os.path.join(OUT_LIN, "data.csv"))
add("正向:check-fidelity 零误杀且命中率>=0.98",
    rc == 0 and d.get("ok") and d.get("ratio", 0) >= 0.98, str(d))

err = max_line_err(IN_LIN, OUT_LIN)
add("正向:linear 恢复数据真值比对 max|err|<=2%%量程(实算 %.4f)" % err,
    err <= 2.0, "max_err=%.4f/100" % err)

# ---- log 轴
IN_LOG, OUT_LOG = os.path.join(TMP, "in-log"), os.path.join(TMP, "out-log")
run("mksample", IN_LOG, "--case", "log")
rc, d = run(os.path.join(IN_LOG, "sample.png"), os.path.join(IN_LOG, "meta.json"), OUT_LOG)
rows = read_csv(os.path.join(OUT_LOG, "data.csv"))[1:]
allpos = all(float(r[2]) > 0 for r in rows)
lerr = max_line_err(IN_LOG, OUT_LOG, log_space=True)
add("正向:log 轴全管线 ok + y 全为正 + 对数空间 max err<=1%% (实算 %.5f)" % lerr,
    rc == 0 and d.get("ok") and d["result"]["status"] == "ok" and allpos and lerr <= 0.03,
    str(d)[:300])

# ---- 高度比例轴
IN_RAT, OUT_RAT = os.path.join(TMP, "in-ratio"), os.path.join(TMP, "out-ratio")
run("mksample", IN_RAT, "--case", "ratio")
rc, d = run(os.path.join(IN_RAT, "sample.png"), os.path.join(IN_RAT, "meta.json"), OUT_RAT)
rerr = max_line_err(IN_RAT, OUT_RAT)
add("正向:高度比例轴全管线 ok + max err<=2%% (实算 %.5f)" % rerr,
    rc == 0 and d.get("ok") and d["result"]["status"] == "ok" and rerr <= 0.02, str(d)[:300])

# ---- 竖棒图
IN_BAR, OUT_BAR = os.path.join(TMP, "in-bar"), os.path.join(TMP, "out-bar")
run("mksample", IN_BAR, "--case", "bar")
rc, d = run(os.path.join(IN_BAR, "sample.png"), os.path.join(IN_BAR, "meta.json"), OUT_BAR)
bar_rows = [r for r in read_csv(os.path.join(OUT_BAR, "data.csv"))[1:] if r[0] == "batch1"]
berr = max_line_err(IN_BAR, OUT_BAR)
add("正向:竖棒图恢复 5 根棒 + 棒高 max err<=2 (实算 %.4f)" % berr,
    rc == 0 and d.get("ok") and len(bar_rows) == 5 and berr <= 2.0, str(d)[:300])

# ---- JPEG（base64 文本夹具，纯标准库解码）
JPG = os.path.join(TMP, "sample.jpg")
with open(JPG, "wb") as fh:
    fh.write(b64_file("sample_jpg_b64.txt"))
OUT_JPG = os.path.join(TMP, "out-jpg")
rc, d = run(JPG, os.path.join(IN_LIN, "meta.json"), OUT_JPG)
fid = d.get("result", {}).get("checks", {}).get("fidelity", {}).get("ratio", 0)
add("正向:JPEG(4:2:0) 纯标准库解码+全管线 ok 且保真>=0.95",
    rc == 0 and d.get("ok") and d["result"]["status"] == "ok" and fid >= 0.95, str(d)[:300])

# ---- audit 正向
rc, d = run("audit", os.path.join(OUT_LIN, "result.json"))
add("正向:audit 合规交付零误杀(含三道机检实算对账)",
    rc == 0 and d.get("ok") and d.get("recheck", {}).get("fidelity_ratio", 0) >= 0.98, str(d))

# ---- gain 正向：同输入快照，基础 Agent vs 本 Skill
res = readj(os.path.join(OUT_LIN, "result.json"))
base = copy.deepcopy(res)
base["gain"].update({"fidelity_ratio": 0.60, "series_recovered": 1,
                     "points_total": 500, "editable_svg": 0})
base_p = os.path.join(TMP, "baseline_result.json")
writej(base_p, base)
rc, d = run("gain", base_p, os.path.join(OUT_LIN, "result.json"))
add("正向:gain 同输入同权限对照机算增量",
    rc == 0 and d.get("ok") and d.get("fair", {}).get("same_snapshot")
    and abs(d["metrics"]["gain.fidelity_ratio"]["delta"]
            - (res["gain"]["fidelity_ratio"] - 0.60)) < 1e-9
    and d["metrics"]["gain.editable_svg"]["delta"] == 1
    and d["result_gain_block"]["measured_by"], str(d))

# ==================================================================
# 变异：必命中
# ==================================================================
CSV_LIN = os.path.join(OUT_LIN, "data.csv")
SVG_LIN = os.path.join(OUT_LIN, "figure.svg")
META_LIN = os.path.join(IN_LIN, "meta.json")
IMG_LIN = os.path.join(IN_LIN, "sample.png")
rows = read_csv(CSV_LIN)

bad = [rows[0][::-1]] + [r[::-1] for r in rows[1:20]]
p = os.path.join(TMP, "m_header.csv")
write_csv(p, bad)
rc, d = run("check-csv", p, META_LIN)
add("变异:表头非逐字 series,x,y 必命中",
    rc == 1 and any(e["code"] == "CSV_HEADER_INVALID" for e in d.get("errors", [])), str(d))

bad = [rows[0]] + [r for r in rows[1:] if r[0] != "sample B"]
p = os.path.join(TMP, "m_noseries.csv")
write_csv(p, bad)
rc, d = run("check-csv", p, META_LIN)
add("变异:丢掉一个系列(未分清)必命中",
    rc == 1 and any(e["code"] == "SERIES_MISSING_IN_CSV" for e in d.get("errors", [])), str(d))

bad = rows + [["ghost", "1.0", "50"]]
p = os.path.join(TMP, "m_ghost.csv")
write_csv(p, bad)
rc, d = run("check-csv", p, META_LIN)
add("变异:多出 meta 未声明系列必命中",
    rc == 1 and any(e["code"] == "SERIES_UNKNOWN" for e in d.get("errors", [])), str(d))

bad = [rows[0]] + [[r[0], r[1], "%.6g" % (float(r[2]) * 1.3)] for r in rows[1:]]
p = os.path.join(TMP, "m_yrange.csv")
write_csv(p, bad)
rc, d = run("check-csv", p, META_LIN)
add("变异:y 超轴范围必命中",
    rc == 1 and any(e["code"] == "Y_OUT_OF_RANGE" for e in d.get("errors", [])), str(d))

log_rows = read_csv(os.path.join(OUT_LOG, "data.csv"))
bad = [log_rows[0]] + [[r[0], r[1], "-5"] for r in log_rows[1:10]]
p = os.path.join(TMP, "m_lognonpos.csv")
write_csv(p, bad)
rc, d = run("check-csv", p, os.path.join(IN_LOG, "meta.json"))
add("变异:对数轴 y<=0 必命中",
    rc == 1 and any(e["code"] == "LOG_NONPOSITIVE" for e in d.get("errors", [])), str(d))

a_rows = [r for r in rows[1:] if r[0] == "sample A"]
b_rows = [r for r in rows[1:] if r[0] == "sample B"]
bad = [rows[0]] + a_rows[::-1] + b_rows
p = os.path.join(TMP, "m_unsorted.csv")
write_csv(p, bad)
rc, d = run("check-csv", p, META_LIN)
add("变异:折线 x 乱序必命中",
    rc == 1 and any(e["code"] == "CSV_X_UNSORTED" for e in d.get("errors", [])), str(d))

# 保真变异：y 整体平移 10% 量程（仍在轴范围内，只有真算能抓）
bad = [rows[0]] + [[r[0], r[1], "%.6g" % (float(r[2]) + 10.0)] for r in rows[1:]]
SHIFT_CSV = os.path.join(TMP, "m_shift.csv")
write_csv(SHIFT_CSV, bad)
rc, d = run("check-fidelity", IMG_LIN, META_LIN, SHIFT_CSV)
add("变异:数据整体平移 10%% 量程保真机检必命中(真算)",
    rc == 1 and any(e["code"] == "FIDELITY_LOW" for e in d.get("errors", [])), str(d))

with open(SVG_LIN, "r", encoding="utf-8") as fh:
    svg = fh.read()

p = os.path.join(TMP, "m_raster.svg")
with open(p, "w", encoding="utf-8") as fh:
    fh.write(svg.replace("</svg>", '<image href="data:image/png;base64,iVBORw0KGgo=" '
                                    'x="0" y="0" width="10" height="10"/></svg>'))
rc, d = run("check-svg", p, META_LIN)
add("变异:位图嵌入冒充矢量必命中(题面严禁)",
    rc == 1 and any(e["code"] == "EMBEDDED_RASTER" for e in d.get("errors", [])), str(d))

p = os.path.join(TMP, "m_noylabel.svg")
with open(p, "w", encoding="utf-8") as fh:
    fh.write("\n".join(ln for ln in svg.split("\n") if 'data-axis="y"' not in ln))
rc, d = run("check-svg", p, META_LIN)
add("变异:y 轴名称文字缺失(转曲/丢失)必命中",
    rc == 1 and any(e["code"] == "AXIS_LABEL_MISSING" for e in d.get("errors", [])), str(d))

p = os.path.join(TMP, "m_color.svg")
with open(p, "w", encoding="utf-8") as fh:
    fh.write(svg.replace('stroke="#1f77b4"', 'stroke="#1f77ff"'))
rc, d = run("check-svg", p, META_LIN)
add("变异:系列颜色偏离 meta 必命中",
    rc == 1 and any(e["code"] == "SERIES_COLOR_MISMATCH" for e in d.get("errors", [])), str(d))

lines = svg.split("\n")
out_lines, skip = [], False
for ln in lines:
    if '<g data-series="sample B"' in ln:
        skip = True
    if not skip:
        out_lines.append(ln)
    if skip and "</g>" in ln:
        skip = False
p = os.path.join(TMP, "m_nogroup.svg")
with open(p, "w", encoding="utf-8") as fh:
    fh.write("\n".join(out_lines))
rc, d = run("check-svg", p, META_LIN)
add("变异:SVG 缺少某系列矢量图元必命中",
    rc == 1 and any(e["code"] == "SERIES_MISSING_IN_SVG" for e in d.get("errors", [])), str(d))

p = os.path.join(TMP, "m_nolegend.svg")
with open(p, "w", encoding="utf-8") as fh:
    fh.write("\n".join(ln for ln in svg.split("\n") if 'data-legend="sample B"' not in ln))
rc, d = run("check-svg", p, META_LIN)
add("变异:图例缺系列名文本必命中",
    rc == 1 and any(e["code"] == "SERIES_LEGEND_MISSING" for e in d.get("errors", [])), str(d))

p = os.path.join(TMP, "m_corrupt.svg")
with open(p, "w", encoding="utf-8") as fh:
    fh.write("<svg xmlns='http://www.w3.org/2000/svg'><text>broken")
rc, d = run("check-svg", p, META_LIN)
add("变异:SVG 损坏不静默吞掉",
    rc == 1 and any(e["code"] == "SVG_CORRUPT" for e in d.get("errors", [])), str(d))

bad_meta = copy.deepcopy(readj(META_LIN))
bad_meta["series"][0].pop("color")
p = os.path.join(TMP, "m_meta.json")
writej(p, bad_meta)
rc, d = run("check-meta", p)
add("变异:meta 缺系列颜色字段必命中",
    rc == 1 and any(e["code"] == "META_FIELD_MISSING" for e in d.get("errors", [])), str(d))

trunc = os.path.join(TMP, "truncated.png")
with open(IMG_LIN, "rb") as fh:
    data = fh.read()
with open(trunc, "wb") as fh:
    fh.write(data[:len(data) // 3])
rc, d = run(trunc, META_LIN, os.path.join(TMP, "out-trunc"))
codes = [e.get("code") for e in d.get("errors", [])] + [i.get("code") for i in d.get("result", {}).get("issues", [])]
add("变异:PNG 截断诚实 failed 不静默(记 result.json)",
    rc == 1 and d.get("status") == "failed"
    and any(c in ("PNG_CORRUPT", "IMAGE_CORRUPT") for c in codes)
    and os.path.isfile(os.path.join(TMP, "out-trunc", "result.json")), str(d)[:300])

prog = os.path.join(TMP, "progressive.jpg")
with open(prog, "wb") as fh:
    fh.write(b64_file("progressive_jpg_b64.txt"))
rc, d = run(prog, META_LIN, os.path.join(TMP, "out-prog"))
codes = [e.get("code") for e in d.get("errors", [])]
add("变异:渐进式 JPEG 明确报 JPEG_UNSUPPORTED",
    rc == 1 and "JPEG_UNSUPPORTED" in codes, str(d)[:300])

# audit 变异：产物哈希造假
res_bad = copy.deepcopy(res)
res_bad["outputs"]["data_csv"]["sha256"] = "0" * 64
p = os.path.join(TMP, "m_res_hash.json")
writej(p, res_bad)
rc, d = run("audit", p)
add("变异:audit 产物 SHA256 造假必命中",
    rc == 1 and any(e["code"] == "ARTIFACT_HASH_MISMATCH" for e in d.get("errors", [])), str(d))

# audit 变异：申报保真率与实算不符（数据已平移，申报仍写 1.0）
OUT_LIE = os.path.join(TMP, "out-lie")
os.makedirs(OUT_LIE)
lie_csv = os.path.join(OUT_LIE, "data.csv")
write_csv(lie_csv, [rows[0]] + [[r[0], r[1], "%.6g" % (float(r[2]) + 10.0)] for r in rows[1:]])
shutil.copy(SVG_LIN, os.path.join(OUT_LIE, "figure.svg"))
res_lie = copy.deepcopy(res)
res_lie["outputs"]["data_csv"]["path"] = lie_csv
res_lie["outputs"]["data_csv"]["sha256"] = hashlib.sha256(open(lie_csv, "rb").read()).hexdigest()
res_lie["outputs"]["figure_svg"]["path"] = os.path.join(OUT_LIE, "figure.svg")
res_lie["outputs"]["figure_svg"]["sha256"] = hashlib.sha256(
    open(os.path.join(OUT_LIE, "figure.svg"), "rb").read()).hexdigest()
p = os.path.join(TMP, "m_res_lie.json")
writej(p, res_lie)
rc, d = run("audit", p)
add("变异:申报保真率与实算不符必命中(禁手改数字迎检)",
    rc == 1 and any(e["code"] == "REPORT_RESULT_MISMATCH"
                    and e.get("field") == "checks.fidelity.ratio"
                    for e in d.get("errors", [])), str(d))

# gain 变异：不同输入快照拒绝比较
res_other = copy.deepcopy(res)
res_other["input"]["snapshot"] = "f" * 64
p = os.path.join(TMP, "m_gain_other.json")
writej(p, res_other)
rc, d = run("gain", base_p, p)
add("变异:gain 不同输入快照拒绝比较",
    rc == 1 and d.get("error") == "GAIN_UNFAIR_COMPARISON", str(d))

# ==================================================================
ok = sum(1 for _, c, _ in checks if c)
for name, c, detail in checks:
    print(("PASS" if c else "FAIL"), name, ("| " + detail if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
