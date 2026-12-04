#!/usr/bin/env python3
"""XRD 图稿自查与修复 Skill 的 bench：正向零误杀 + 变异必命中，纯标准库。

覆盖：
  A. 正向（无误图稿包）：check 零误报；fix 零改动（逐字节保留）；verify 全绿；
     consistency 一致。
  B. 变异（向 figure.svg 注入题面点名错误）：峰位标签标错、样品名称混淆、
     PDF 卡片编号写错、图例颜色对不上、坐标刻度错误、组合错误 —— 必须
     找全、修对，修复后图稿与正确稿元素级一致，verify 全绿。
  C. 反例闸：篡改 issues.json（记录与实际改动不符）、篡改曲线、用错图导出
     PNG —— verify/consistency 必须失败（退出码非零）。
  D. gain 对照命令：同输入可算、跨输入拒绝。

用法：python3 bench/bench_run.py    退出码 0 = 全绿。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
FIX = os.path.join(ROOT, "fix_figure.py")
AUDIT = os.path.join(ROOT, "scripts", "xrd_audit.py")
EXAMPLE = os.path.join(ROOT, "examples", "minimal")
TMP = tempfile.mkdtemp(prefix="xrd-bench-")
checks = []


def add(name, ok, detail=""):
    checks.append((name, bool(ok), str(detail)[:400]))


def run(script, *args):
    r = subprocess.run([sys.executable, script, *map(str, args)],
                       capture_output=True, text=True)
    out = None
    try:
        out = json.loads(r.stdout)
    except Exception:
        out = {"raw": r.stdout[:300], "stderr": r.stderr[:300]}
    return r.returncode, out


def make_pkg(name, mutations=()):
    """复制最小示例为独立图稿包，按需注入变异（element_id, field, old, new），
    并用包内 tools/svg2png.py 生成输入 figure.png。"""
    pkg = os.path.join(TMP, name)
    shutil.copytree(EXAMPLE, pkg)
    svg_path = os.path.join(pkg, "figure.svg")
    with open(svg_path, encoding="utf-8") as fh:
        svg = fh.read()
    for eid, field, old, new in mutations:
        if field == "text":
            pat = re.compile(r'(<[a-z]+ id="%s"[^>]*>)([^<]*)(</[a-z]+>)' % re.escape(eid))
            svg, n = pat.subn(lambda m: m.group(1) + new + m.group(3), svg)
        else:  # attr
            pat = re.compile(r'(<[a-z]+ id="%s"[^>]*?%s=")([^"]*)(")' %
                             (re.escape(eid), re.escape(field)))
            svg, n = pat.subn(lambda m: m.group(1) + new + m.group(3), svg)
        assert n == 1, "变异未唯一命中: %s %s %s" % (eid, field, old)
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write(svg)
    env = dict(os.environ, XRD_SVGMINI=os.path.join(ROOT, "scripts", "svgmini.py"))
    r = subprocess.run([sys.executable, os.path.join(pkg, "tools", "svg2png.py"),
                        os.path.join(pkg, "figure.svg"), os.path.join(pkg, "figure.png")],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0, "svg2png 失败: %s" % r.stderr
    return pkg


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def states(path):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import xrd_pack as xp
    return xp.snapshot_states(xp.ET.parse(path).getroot())


def diff_count(a, b):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import xrd_pack as xp
    return xp.diff_states(states(a), states(b))


# ------------------------------------------------------------- A. 正向 ---
good = make_pkg("good")
rc, d = run(AUDIT, "check", good)
add("A1 正向:check零误报(退出0)", rc == 0 and d.get("issues_found") == 0, d)

out = os.path.join(TMP, "out-good")
rc, d = run(FIX, good, out)
add("A2 正向:fix退出0且0问题", rc == 0 and d.get("summary", {}).get("issues_found") == 0, d)
with open(os.path.join(good, "figure.svg"), "rb") as fh:
    orig = fh.read()
with open(os.path.join(out, "figure.svg"), "rb") as fh:
    fixed = fh.read()
add("A3 正向:无误稿逐字节保留", orig == fixed)
res = load(os.path.join(out, "result.json"))
add("A4 正向:result摘要与gain字段", res.get("summary", {}).get("issues_found") == 0
    and res.get("gain", {}).get("skill_issues_found") == 0
    and res.get("gain", {}).get("baseline_issues_found") is None
    and "measured_by" in res.get("gain", {}), res.get("gain"))
rc, d = run(AUDIT, "verify", good, out)
add("A5 正向:verify全绿", rc == 0 and d.get("ok"), d)
rc, d = run(AUDIT, "consistency", os.path.join(out, "figure.svg"),
            os.path.join(out, "figure.png"))
add("A6 正向:consistency一致", rc == 0 and d.get("ok"), d)

# ------------------------------------------------------------- B. 变异 ---
MUTS = [
    ("mut-peak", [("peak-label-S1-0", "text", "18.72", "18.90")],
     ["peak_label_mismatch"]),
    ("mut-name", [("legend-label-S1", "text", "NCM-111", "LCO-55"),
                  ("legend-label-S2", "text", "LCO-55", "NCM-111")],
     ["sample_name_mismatch", "sample_name_mismatch"]),
    ("mut-card", [("pdf-card-S1", "text", "PDF#04-009-8712", "PDF#04-009-8172")],
     ["pdf_card_mismatch"]),
    ("mut-color", [("legend-swatch-S2", "stroke", "#1B9E77", "#7570B3")],
     ["legend_color_mismatch"]),
    ("mut-tick", [("x-tick-3", "text", "40", "60")],
     ["tick_mismatch"]),
    ("mut-combo", [("peak-label-S2-1", "text", "47.40", "44.70"),
                   ("pdf-card-S2", "text", "PDF#04-015-2140", "PDF#04-051-2140"),
                   ("y-tick-5", "text", "100", "10")],
     ["peak_label_mismatch", "pdf_card_mismatch", "tick_mismatch"]),
]
for idx, (name, muts, expect_types) in enumerate(MUTS, 1):
    pkg = make_pkg(name, muts)
    o = os.path.join(TMP, "out-" + name)
    rc, d = run(FIX, pkg, o)
    iss = load(os.path.join(o, "issues.json"))["issues"] if rc == 0 else []
    got_types = sorted(i["type"] for i in iss)
    add("B%d 变异%s:找全且类型正确" % (idx, name), rc == 0
        and got_types == sorted(expect_types), {"got": got_types, "expect": expect_types})
    add("B%d 变异%s:全部标记fixed且值=期望" % (idx, name),
        all(i["action"] == "fixed" for i in iss)
        and all(i["expected"] for i in iss), iss)
    add("B%d 变异%s:修复后=正确稿(元素级零差异)" % (idx, name),
        diff_count(os.path.join(EXAMPLE, "figure.svg"), os.path.join(o, "figure.svg")) == [])
    rc2, d2 = run(AUDIT, "verify", pkg, o)
    add("B%d 变异%s:verify全绿" % (idx, name), rc2 == 0 and d2.get("ok"), d2)

# ------------------------------------------------------------- C. 反例闸 ---
# C1: issues.json 虚报一处未发生的修复 -> verify 必须失败
pkg = make_pkg("tamper-report")
o = os.path.join(TMP, "out-tamper-report")
run(FIX, pkg, o)
ij = load(os.path.join(o, "issues.json"))
ij["issues"].append({"id": "ISS-900", "element": "legend-label-S1",
                     "type": "sample_name_mismatch", "found": "X", "expected": "NCM-111",
                     "action": "fixed", "evidence": "data.json:samples[0].name"})
ij["summary"]["issues_found"] = 1
ij["summary"]["issues_fixed"] = 1
with open(os.path.join(o, "issues.json"), "w", encoding="utf-8") as fh:
    json.dump(ij, fh, ensure_ascii=False, indent=2)
rc, d = run(AUDIT, "verify", pkg, o)
add("C1 反例:虚报修复记录->verify失败", rc == 1 and not d.get("ok"), d)

# C2: 篡改输出曲线 -> verify 必须失败
o2 = os.path.join(TMP, "out-tamper-curve")
run(FIX, pkg, o2)
svgp = os.path.join(o2, "figure.svg")
with open(svgp, encoding="utf-8") as fh:
    s = fh.read()
s2 = s.replace('id="curve-S1" points="70.0,334.0', 'id="curve-S1" points="70.0,300.0', 1)
assert s2 != s
with open(svgp, "w", encoding="utf-8") as fh:
    fh.write(s2)
rc, d = run(AUDIT, "verify", pkg, o2)
add("C2 反例:篡改曲线->verify失败", rc == 1 and not d.get("ok"), d)

# C3: PNG 与 SVG 不一致（用变异图导出） -> consistency 必须失败
bad_pkg = make_pkg("tamper-png", [("peak-label-S1-0", "text", "18.72", "99.99")])
rc, d = run(AUDIT, "consistency", os.path.join(EXAMPLE, "figure.svg"),
            os.path.join(bad_pkg, "figure.png"))
add("C3 反例:svg/png不一致->consistency失败", rc == 1 and not d.get("ok")
    and d.get("mismatch_pixels", 0) > 0, d)

# ------------------------------------------------------------- D. gain ---
same_base = dict(res)
same_base["summary"] = {"issues_found": 0, "issues_fixed": 0}
bp = os.path.join(TMP, "baseline_result.json")
with open(bp, "w", encoding="utf-8") as fh:
    json.dump(same_base, fh)
rc, d = run(AUDIT, "gain", bp, os.path.join(out, "result.json"))
add("D1 gain:同输入可计算", rc == 0 and d.get("ok") and d.get("same_input")
    and d["gain"]["issues_found"]["delta"] == 0, d)
other = json.loads(json.dumps(same_base))
other["inputs"][0]["sha256"] = "0" * 64
bp2 = os.path.join(TMP, "baseline_other.json")
with open(bp2, "w", encoding="utf-8") as fh:
    json.dump(other, fh)
rc, d = run(AUDIT, "gain", bp2, os.path.join(out, "result.json"))
add("D2 gain:跨输入拒绝比较", rc == 2 and not d.get("ok"), d)

# ------------------------------------------------------------- 汇总 ---
passed = sum(1 for _n, ok, _d in checks if ok)
for name, ok, detail in checks:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name,
                       "" if ok else "  -> " + detail))
print("BENCH %d/%d" % (passed, len(checks)))
sys.exit(0 if passed == len(checks) else 1)
