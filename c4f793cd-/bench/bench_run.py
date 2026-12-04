#!/usr/bin/env python3
"""bench：正向零误杀 + 变异必命中。仅用标准库与临时合成数据。

正向：3 个合成案例（线性非配对 SD / 对数配对 SEM 含剔除 / 线性配对 CI95 三组）
      make_plot 成功且 verify 全过、关键数字独立复算一致、gain 公平对照可用。
变异：对产物做定向篡改（n 篡改、点多画=技术重复当独立样本、删连线、
      截断越界、caption 口径偷换、哈希造假等），verify 必须命中对应 error_code；
      对输入做非法设计，make_plot 必须以指定 error_code 阻断。
"""
import csv
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
MAKE = os.path.join(HERE, "..", "scripts", "make_plot.py")
CHECK = os.path.join(HERE, "..", "scripts", "check_output.py")
TMP = tempfile.mkdtemp(prefix="bioplot-bench-")
checks = []


def invoke(tool, *args):
    r = subprocess.run([sys.executable, tool, *map(str, args)], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except ValueError:
        return r.returncode, {"raw": r.stdout[:300], "stderr": r.stderr[-300:]}


def add(name, condition, detail=""):
    checks.append((name, bool(condition), detail))


def text(path, content):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(content)
    return path


def dump(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    return path


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def has_code(report, code):
    return any(e.get("code") == code or e.get("error_code") == code for e in report.get("errors", [])) \
        or report.get("error_code") == code or report.get("error") == code


# ---------------------------------------------------------------- 案例数据
CASE1_CSV = """group,mouse_id,replicate,value
Control,M1,1,10.2
Control,M1,2,9.8
Control,M1,3,10.0
Control,M2,1,12.5
Control,M2,2,12.1
Control,M2,3,12.9
Control,M3,1,11.0
Control,M3,2,10.6
Control,M3,3,11.4
Control,M4,1,9.0
Control,M4,2,9.4
Control,M4,3,8.6
DrugA,M5,1,15.2
DrugA,M5,2,14.8
DrugA,M5,3,15.6
DrugA,M6,1,13.0
DrugA,M6,2,13.4
DrugA,M6,3,12.6
DrugA,M7,1,16.1
DrugA,M7,2,15.7
DrugA,M7,3,16.5
DrugA,M8,1,14.0
DrugA,M8,2,13.6
DrugA,M8,3,14.4
"""
CASE1_DESIGN = {"design_version": "design-v1", "title": "Case1 linear unpaired SD",
                "columns": {"group": "group", "individual": "mouse_id", "replicate": "replicate", "value": "value"},
                "groups": ["Control", "DrugA"], "paired": False, "scale": "linear",
                "error_bar": "SD", "replicate_aggregation": "mean", "value_label": "Response (a.u.)"}

CASE2_CSV = """group,subject_id,replicate,value
Untreated,S1,1,100
Untreated,S1,2,-3
Untreated,S2,1,120
Untreated,S2,2,110
Untreated,S3,1,90
Untreated,S3,2,95
Untreated,S4,1,200
Untreated,S4,2,210
Untreated,S5,1,150
Untreated,S5,2,160
Treated,S1,1,300
Treated,S1,2,330
Treated,S2,1,280
Treated,S2,2,290
Treated,S3,1,350
Treated,S3,2,340
Treated,S4,1,500
Treated,S4,2,520
"""
CASE2_DESIGN = {"design_version": "design-v1", "title": "Case2 log10 paired SEM",
                "columns": {"group": "group", "individual": "subject_id", "replicate": "replicate", "value": "value"},
                "groups": ["Untreated", "Treated"], "paired": True, "scale": "log10",
                "error_bar": "SEM", "replicate_aggregation": "mean", "value_label": "CFU/mL"}

CASE3_ROWS = []
for subj, base in (("P1", 10), ("P2", 11), ("P3", 14)):
    for gi, gname in enumerate(("G1", "G2", "G3")):
        CASE3_ROWS.append("%s,%s,1,%d" % (gname, subj, base + gi * 10))
        CASE3_ROWS.append("%s,%s,2,%d" % (gname, subj, base + 2 + gi * 10))
CASE3_CSV = "group,subject_id,replicate,value\n" + "\n".join(CASE3_ROWS) + "\n"
CASE3_DESIGN = {"design_version": "design-v1", "title": "Case3 linear paired CI95",
                "columns": {"group": "group", "individual": "subject_id", "replicate": "replicate", "value": "value"},
                "groups": ["G1", "G2", "G3"], "paired": True, "scale": "linear",
                "error_bar": "CI95", "replicate_aggregation": "mean", "value_label": "Score"}


def setup_case(tag, csv_text, design):
    cdir = os.path.join(TMP, tag)
    os.makedirs(cdir, exist_ok=True)
    raw = text(os.path.join(cdir, "raw.csv"), csv_text)
    des = dump(os.path.join(cdir, "design.json"), design)
    out = os.path.join(cdir, "out")
    return raw, des, out


def independent_stats(csv_path, design):
    """bench 自带的最小独立复算（不 import stats_core），用于真算核对。"""
    with open(csv_path, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    cols, scale = design["columns"], design["scale"]
    by_gi = {}
    excluded_nonpos = 0
    for r in rows:
        v = float(r[cols["value"]])
        if scale == "log10":
            if v <= 0:
                excluded_nonpos += 1
                continue
            v = math.log10(v)
        by_gi.setdefault((r[cols["group"]], r[cols["individual"]]), []).append(v)
    indiv = {}
    for (g, i), vs in by_gi.items():
        indiv.setdefault(i, {})[g] = sum(vs) / len(vs)
    if design["paired"]:
        indiv = {i: per for i, per in indiv.items() if all(g in per for g in design["groups"])}
    out = {}
    for g in design["groups"]:
        vals = [per[g] for per in indiv.values() if g in per]
        m = sum(vals) / len(vals)
        sd = math.sqrt(sum((x - m) ** 2 for x in vals) / (len(vals) - 1)) if len(vals) > 1 else None
        back = (10 ** m) if scale == "log10" else m
        out[g] = {"n": len(vals), "center": back, "sd_analysis": sd, "mean_analysis": m}
    return out, excluded_nonpos, len(indiv)


# ---------------------------------------------------------------- 正向
raw1, des1, out1 = setup_case("case1", CASE1_CSV, CASE1_DESIGN)
rc, d = invoke(MAKE, raw1, des1, out1)
add("case1正向:make_plot成功", rc == 0 and d.get("ok"), str(d)[:200])
rc, d = invoke(CHECK, "verify", raw1, des1, out1)
add("case1正向:verify零误杀", rc == 0 and d.get("ok"), str(d)[:300])
exp1, _, _ = independent_stats(raw1, CASE1_DESIGN)
st1 = load(os.path.join(out1, "stats.json"))
add("case1正向:n为独立个体数(非技术重复数)",
    [g["n"] for g in st1["groups"]] == [4, 4] and exp1["Control"]["n"] == 4, str(st1["groups"])[:200])
add("case1正向:算术均值独立复算一致",
    math.isclose(st1["groups"][0]["center"], exp1["Control"]["center"], rel_tol=1e-9)
    and math.isclose(st1["groups"][1]["center"], exp1["DrugA"]["center"], rel_tol=1e-9),
    str(st1["groups"][0]["center"]))
sd_exp = exp1["Control"]["sd_analysis"]
add("case1正向:SD误差线独立复算一致",
    math.isclose(st1["groups"][0]["upper"], exp1["Control"]["center"] + sd_exp, rel_tol=1e-9)
    and math.isclose(st1["groups"][0]["lower"], exp1["Control"]["center"] - sd_exp, rel_tol=1e-9),
    str(st1["groups"][0]))

raw2, des2, out2 = setup_case("case2", CASE2_CSV, CASE2_DESIGN)
rc, d = invoke(MAKE, raw2, des2, out2)
add("case2正向:make_plot成功(log10配对SEM)", rc == 0 and d.get("ok"), str(d)[:200])
rc, d = invoke(CHECK, "verify", raw2, des2, out2)
add("case2正向:verify零误杀", rc == 0 and d.get("ok"), str(d)[:300])
exp2, exp2_nonpos, exp2_kept = independent_stats(raw2, CASE2_DESIGN)
st2 = load(os.path.join(out2, "stats.json"))
add("case2正向:配对缺条件个体整体剔除",
    [g["n"] for g in st2["groups"]] == [4, 4]
    and len(st2["excluded"]["pair_incomplete"]) == 1
    and st2["excluded"]["pair_incomplete"][0]["individual"] == "S5", str(st2["excluded"])[:200])
add("case2正向:log10非正值剔除留痕",
    len(st2["excluded"]["nonpositive_log"]) == 1 and exp2_nonpos == 1, str(st2["excluded"])[:200])
add("case2正向:几何均值独立复算一致",
    math.isclose(st2["groups"][0]["center"], exp2["Untreated"]["center"], rel_tol=1e-9)
    and st2["groups"][0]["center"] < exp2["Untreated"]["center"] + 1e-9
    and not math.isclose(st2["groups"][0]["center"],
                         sum([100, 115.0, 92.5, 205.0]) / 4, rel_tol=1e-6),
    "geo=%r" % st2["groups"][0]["center"])
with open(os.path.join(out2, "caption.txt"), encoding="utf-8") as fh:
    cap2 = fh.read()
add("case2正向:caption口径与配对说明齐全",
    "geometric mean" in cap2 and "Paired design" in cap2 and "±1 SEM" in cap2
    and "1 excluded" in cap2, cap2[:200])
with open(os.path.join(out2, "figure.svg"), encoding="utf-8") as fh:
    svg2 = fh.read()
add("case2正向:配对连线数=保留个体数", svg2.count('class="pairlink"') == 4,
    str(svg2.count('class="pairlink"')))
add("case2正向:误差线对数尺度不对称(回原单位)",
    abs((st2["groups"][0]["upper"] - st2["groups"][0]["center"])
        - (st2["groups"][0]["center"] - st2["groups"][0]["lower"])) > 1e-6,
    str(st2["groups"][0]))

raw3, des3, out3 = setup_case("case3", CASE3_CSV, CASE3_DESIGN)
rc, d = invoke(MAKE, raw3, des3, out3)
add("case3正向:make_plot成功(三组CI95)", rc == 0 and d.get("ok"), str(d)[:200])
rc, d = invoke(CHECK, "verify", raw3, des3, out3)
add("case3正向:verify零误杀", rc == 0 and d.get("ok"), str(d)[:300])
exp3, _, _ = independent_stats(raw3, CASE3_DESIGN)
st3 = load(os.path.join(out3, "stats.json"))
sem3 = exp3["G1"]["sd_analysis"] / math.sqrt(3)
add("case3正向:CI95用t临界值(df=2→4.303)",
    math.isclose(st3["groups"][0]["error_analysis"], 4.303 * sem3, rel_tol=1e-9),
    str(st3["groups"][0]["error_analysis"]))
with open(os.path.join(out3, "figure.svg"), encoding="utf-8") as fh:
    svg3 = fh.read()
add("case3正向:三组配对每个体两段连线", svg3.count('class="pairlink"') == 6,
    str(svg3.count('class="pairlink"')))

# gain 正向：同 case_id + 同输入哈希
res1 = load(os.path.join(out1, "result.json"))
base1 = json.loads(json.dumps(res1))
base1["gain"] = {"accuracy": 0.5}
skill1 = json.loads(json.dumps(res1))
skill1["gain"] = {"accuracy": 0.9}
pb = dump(os.path.join(TMP, "gain-base.json"), base1)
ps = dump(os.path.join(TMP, "gain-skill.json"), skill1)
rc, d = invoke(CHECK, "gain", pb, ps)
add("gain正向:同输入对照计算增量", rc == 0 and d.get("ok") and d["fair"]["same_inputs"]
    and abs(d["metrics"]["gain.accuracy"]["delta"] - 0.4) < 1e-12
    and d["result_gain_block"]["measured_by"], str(d)[:200])

# ---------------------------------------------------------------- 变异：产物篡改必命中
def clone(tag, src_out):
    dst = os.path.join(TMP, tag)
    shutil.copytree(src_out, dst)
    return dst


def mutate_file(outdir, name, old, new, count=1):
    p = os.path.join(outdir, name)
    with open(p, encoding="utf-8") as fh:
        s = fh.read()
    assert old in s, "mutation anchor missing: %s in %s" % (old[:60], name)
    s = s.replace(old, new, count)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(s)


def expect(tag, src_out, raw, des, code, mutate=None, remove=None):
    dst = clone(tag, src_out)
    if mutate:
        mutate(dst)
    if remove:
        os.remove(os.path.join(dst, remove))
    rc, d = invoke(CHECK, "verify", raw, des, dst)
    add(tag, rc == 1 and has_code(d, code), str(d)[:300])


def m_result_n(dst):
    p = os.path.join(dst, "result.json")
    r = load(p)
    r["stats_summary"]["groups"][0]["n"] = 999
    dump(p, r)


expect("变异:result的n篡改→STATS_MISMATCH", out1, raw1, des1, "STATS_MISMATCH", m_result_n)


def m_hash(dst):
    p = os.path.join(dst, "result.json")
    r = load(p)
    r["artifacts"][0]["sha256"] = "0" * 64
    dump(p, r)


expect("变异:artifact哈希造假→ARTIFACT_HASH_MISMATCH", out1, raw1, des1, "ARTIFACT_HASH_MISMATCH", m_hash)


def m_del_point(dst):
    p = os.path.join(dst, "figure.svg")
    with open(p, encoding="utf-8") as fh:
        lines = fh.readlines()
    kept = [l for l in lines if 'class="point"' not in l or "M1" not in l]
    assert len(kept) == len(lines) - 1
    with open(p, "w", encoding="utf-8") as fh:
        fh.writelines(kept)


expect("变异:图中删一个数据点→POINT_MISSING", out1, raw1, des1, "POINT_MISSING", m_del_point)


def m_point_value(dst):
    mutate_file(dst, "figure.svg", 'data-individual="M2" data-value="12.5"',
                'data-individual="M2" data-value="99.9"')


expect("变异:点的值篡改→POINT_VALUE_MISMATCH", out1, raw1, des1, "POINT_VALUE_MISMATCH", m_point_value)


def m_extra_points(dst):
    # 技术重复被当成独立样本：Control 组多画 3 个“重复点”
    p = os.path.join(dst, "figure.svg")
    with open(p, encoding="utf-8") as fh:
        s = fh.read()
    extra = ('<circle class="point" data-group="Control" data-individual="M1" data-value="10" '
             'cx="200" cy="300" r="4" fill="#1f77b4"/>\n'
             '<circle class="point" data-group="Control" data-individual="M1" data-value="10" '
             'cx="205" cy="300" r="4" fill="#1f77b4"/>\n'
             '<circle class="point" data-group="Control" data-individual="M1" data-value="10" '
             'cx="210" cy="300" r="4" fill="#1f77b4"/>\n')
    s = s.replace("</svg>", extra + "</svg>")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(s)


expect("变异:技术重复当独立样本多画→POINT_COUNT_MISMATCH", out1, raw1, des1,
       "POINT_COUNT_MISMATCH", m_extra_points)


def m_clip(dst):
    mutate_file(dst, "figure.svg", 'data-individual="M3"', 'data-individual="M3"', 1)
    p = os.path.join(dst, "figure.svg")
    with open(p, encoding="utf-8") as fh:
        s = fh.read()
    # 把 M3 的点移到绘图区之外（plot-area y0=45）
    i = s.index('data-individual="M3"')
    j = s.index("cy=", i)
    k = s.index('"', j + 5) + 1
    s = s[:j] + 'cy="9.000"' + s[k:]
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(s)


expect("变异:数据点错误截断/越界→ELEMENT_CLIPPED", out1, raw1, des1, "ELEMENT_CLIPPED", m_clip)


def m_unpair(dst):
    p = os.path.join(dst, "figure.svg")
    with open(p, encoding="utf-8") as fh:
        lines = fh.readlines()
    kept = [l for l in lines if 'class="pairlink"' not in l or 'data-individual="S2"' not in l]
    assert len(kept) == len(lines) - 1
    with open(p, "w", encoding="utf-8") as fh:
        fh.writelines(kept)


expect("变异:配对连线缺失→PAIRLINK_MISSING", out2, raw2, des2, "PAIRLINK_MISSING", m_unpair)


def m_no_errorbar(dst):
    p = os.path.join(dst, "figure.svg")
    with open(p, encoding="utf-8") as fh:
        lines = fh.readlines()
    kept = [l for l in lines if not ('class="errorbar"' in l and 'data-group="DrugA"' in l)]
    assert len(kept) == len(lines) - 1
    with open(p, "w", encoding="utf-8") as fh:
        fh.writelines(kept)


expect("变异:误差线缺失→ERRORBAR_MISSING", out1, raw1, des1, "ERRORBAR_MISSING", m_no_errorbar)


def _find_svg_line(s, *tokens):
    start = 0
    while True:
        i = s.find("<line", start)
        assert i >= 0, "anchor line not found: %r" % (tokens,)
        j = s.index("/>", i) + 2
        if all(t in s[i:j] for t in tokens):
            return i, j
        start = j


def m_errorbar_value(dst):
    p = os.path.join(dst, "figure.svg")
    with open(p, encoding="utf-8") as fh:
        s = fh.read()
    i, j = _find_svg_line(s, 'class="errorbar"', 'data-group="Control"')
    seg = s[i:j]
    a = seg.index('data-upper="') + len('data-upper="')
    b = seg.index('"', a)
    seg = seg[:a] + "999" + seg[b:]
    s = s[:i] + seg + s[j:]
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(s)


expect("变异:误差线端点算错→ERRORBAR_MISMATCH", out1, raw1, des1, "ERRORBAR_MISMATCH", m_errorbar_value)


def m_center(dst):
    p = os.path.join(dst, "figure.svg")
    with open(p, encoding="utf-8") as fh:
        s = fh.read()
    i, j = _find_svg_line(s, 'class="center"', 'data-group="Control"')
    seg = s[i:j]
    a = seg.index('data-value="') + len('data-value="')
    b = seg.index('"', a)
    seg = seg[:a] + "123.456" + seg[b:]
    s = s[:i] + seg + s[j:]
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(s)


expect("变异:中心值与规则不符→CENTER_MISMATCH", out1, raw1, des1, "CENTER_MISMATCH", m_center)

expect("变异:caption的n虚报→CAPTION_N_MISMATCH", out1, raw1, des1, "CAPTION_N_MISMATCH",
       lambda dst: mutate_file(dst, "caption.txt", "n = 4 (Control)", "n = 12 (Control)"))
expect("变异:caption误差线含义说错→CAPTION_ERROR_TYPE_MISMATCH", out1, raw1, des1,
       "CAPTION_ERROR_TYPE_MISMATCH",
       lambda dst: mutate_file(dst, "caption.txt", "±1 SD", "±1 SEM"))
expect("变异:caption几何均值偷换算术→CAPTION_CENTER_MISMATCH", out2, raw2, des2,
       "CAPTION_CENTER_MISMATCH",
       lambda dst: mutate_file(dst, "caption.txt", "geometric mean", "arithmetic mean"))
expect("变异:caption漏说技术重复聚合→CAPTION_AGGREGATION_MISSING", out1, raw1, des1,
       "CAPTION_AGGREGATION_MISSING",
       lambda dst: mutate_file(dst, "caption.txt",
                               "(technical replicates averaged per individual); ", ""))
expect("变异:配对caption漏配对说明→CAPTION_PAIRING_MISSING", out2, raw2, des2,
       "CAPTION_PAIRING_MISSING",
       lambda dst: mutate_file(dst, "caption.txt", "Paired design", "Design note"))


def m_stats_json(dst):
    p = os.path.join(dst, "stats.json")
    s = load(p)
    s["groups"][1]["center"] = 0.12345
    dump(p, s)


expect("变异:stats.json中心值篡改→STATS_MISMATCH", out1, raw1, des1, "STATS_MISMATCH", m_stats_json)
expect("变异:figure.png缺失→ARTIFACT_MISSING", out1, raw1, des1, "ARTIFACT_MISSING",
       remove="figure.png")


def m_run_version(dst):
    p = os.path.join(dst, "result.json")
    r = load(p)
    r["run"].pop("tool_version")
    dump(p, r)


expect("变异:run缺工具版本→VERSION_FIELD_MISSING", out1, raw1, des1, "VERSION_FIELD_MISSING", m_run_version)

# gain 变异：输入哈希不同拒绝比较
skill_bad = json.loads(json.dumps(skill1))
skill_bad["lineage"]["inputs"][0]["sha256"] = "f" * 64
rc, d = invoke(CHECK, "gain", pb, dump(os.path.join(TMP, "gain-bad.json"), skill_bad))
add("变异:gain不同输入拒绝比较", rc == 1 and d.get("error") == "GAIN_UNFAIR_COMPARISON", str(d)[:200])

# ---------------------------------------------------------------- 变异：输入/设计阻断
def expect_make(tag, csv_text, design, code):
    raw, des, out = setup_case(tag, csv_text, design)
    rc, d = invoke(MAKE, raw, des, out)
    add(tag, rc == 1 and d.get("error_code") == code, str(d)[:250])


bad_design = dict(CASE1_DESIGN, error_bar="range")
expect_make("变异:未知误差线类型→DESIGN_INVALID", CASE1_CSV, bad_design, "DESIGN_INVALID")
bad_design = dict(CASE1_DESIGN, scale="log2")
expect_make("变异:未知处理口径→DESIGN_INVALID", CASE1_CSV, bad_design, "DESIGN_INVALID")
bad_design = dict(CASE1_DESIGN, groups=["Control", "DrugA", "Ghost"])
expect_make("变异:空组→EMPTY_GROUP", CASE1_CSV, bad_design, "EMPTY_GROUP")
bad_design = dict(CASE1_DESIGN, columns={"group": "group", "individual": "mouse_id",
                                         "replicate": "replicate", "value": "nosuch"})
expect_make("变异:design点名列缺失→COLUMN_MISSING", CASE1_CSV, bad_design, "COLUMN_MISSING")
expect_make("变异:raw出现未声明组→DESIGN_INVALID",
            CASE1_CSV + "DrugB,M9,1,5.0\n", CASE1_DESIGN, "DESIGN_INVALID")
expect_make("变异:对数口径全组非正值→EMPTY_GROUP",
            "group,subject_id,replicate,value\nA,S1,1,-1\nA,S2,1,0\nB,S3,1,10\nB,S4,1,20\n",
            {"design_version": "design-v1",
             "columns": {"group": "group", "individual": "subject_id", "replicate": "replicate", "value": "value"},
             "groups": ["A", "B"], "paired": False, "scale": "log10", "error_bar": "SD"},
            "EMPTY_GROUP")
expect_make("变异:字段数不齐按文件损坏→FILE_CORRUPT",
            "group,subject_id,replicate,value\nA,S1,1,5,EXTRA\nB,S2,1,6\n",
            {"design_version": "design-v1",
             "columns": {"group": "group", "individual": "subject_id", "replicate": "replicate", "value": "value"},
             "groups": ["A", "B"], "paired": False, "scale": "linear", "error_bar": "SD"},
            "FILE_CORRUPT")
expect_make("变异:配对只有单组→DESIGN_INVALID",
            "group,subject_id,replicate,value\nA,S1,1,5\nA,S2,1,6\n",
            {"design_version": "design-v1",
             "columns": {"group": "group", "individual": "subject_id", "replicate": "replicate", "value": "value"},
             "groups": ["A"], "paired": True, "scale": "linear", "error_bar": "SD"},
            "DESIGN_INVALID")
bad_n = os.path.join(TMP, "nul.csv")
with open(bad_n, "wb") as fh:
    fh.write(b"group,subject_id,replicate,value\nA,S1,1,5\x00\n")
rc, d = invoke(MAKE, bad_n, dump(os.path.join(TMP, "nul-design.json"), CASE1_DESIGN), os.path.join(TMP, "nul-out"))
add("变异:NUL字节损坏→FILE_CORRUPT", rc == 1 and d.get("error_code") == "FILE_CORRUPT", str(d)[:200])

# 坏数值不静默置零：单个坏单元格被记录剔除，其余正常出图
BADCELL_CSV = ("group,mouse_id,replicate,value\nControl,M1,1,10\nControl,M1,2,abc\n"
               "Control,M2,1,12\nControl,M2,2,11\nDrugA,M3,1,15\nDrugA,M3,2,14\nDrugA,M4,1,13\nDrugA,M4,2,16\n")
rawb, desb, outb = setup_case("badcell", BADCELL_CSV, CASE1_DESIGN)
rc, d = invoke(MAKE, rawb, desb, outb)
stb = load(os.path.join(outb, "stats.json")) if rc == 0 else {}
add("正向:坏数值单元格记录剔除不置零",
    rc == 0 and len(stb["excluded"]["invalid_cells"]) == 1
    and stb["excluded"]["invalid_cells"][0]["raw_value"] == "abc"
    and stb["groups"][0]["n"] == 2, str(d)[:200])
rc, d = invoke(CHECK, "verify", rawb, desb, outb)
add("正向:含剔除记录的输出verify零误杀", rc == 0 and d.get("ok"), str(d)[:200])

# ---------------------------------------------------------------- 汇总
ok = sum(1 for _, c, _ in checks if c)
for name, condition, detail in checks:
    print(("PASS" if condition else "FAIL"), name, ("| " + detail if not condition else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
