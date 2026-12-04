#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py — 正向零误杀 + 变异必命中（纯标准库，临时合成数据）。

正向（必须全过，退出码 0）：
  P1 英文双列工步级 CSV + mg 质量：plot/verify/schema/intake 全绿
  P2 中文循环汇总 CSV + g 质量 + 非默认口径（base_cycle 2 / charge / Qc/Qd）
  P3 局部缺失（整循环缺行 + 单侧空单元格）：缺失列出不补造，verify 仍绿
  P4 单列容量+工步列 + Ah 单位换算
  P5 gain 对照：本 Skill 满分、模拟基础 Agent 低分，gain>0
变异（必须命中，退出码 1 且原因命中关键词）：
  M1 充放颠倒  M2 质量单位错(1000×)  M3 保持率基准错  M4 库仑效率定义错
  M5 缺失循环被补造  M6 图注保持率被改  M7 表头不可识别  M8 result 缺 metrics
  M9 用错配置复核（口径不符）
"""
import copy
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PLOT = os.path.join(ROOT, "scripts", "plot_cycles.py")
CHECK = os.path.join(ROOT, "scripts", "skill_check.py")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import battery_lib as lib  # noqa: E402

TMP = tempfile.mkdtemp(prefix="battery-bench-")
checks = []


def add(name, ok, detail=""):
    checks.append((name, bool(ok), str(detail)[:220]))


def run(tool, *args):
    r = subprocess.run([sys.executable, tool, *map(str, args)],
                       capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:300], "stderr": r.stderr[:300]}


def text(name, content):
    p = os.path.join(TMP, name)
    with open(p, "w", encoding="utf-8", newline="") as fh:
        fh.write(content)
    return p


def dumpj(name, obj):
    p = os.path.join(TMP, name)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    return p


def chg(n):
    return round(1.520 - 0.004 * n, 4)


def dcg(n):
    return round(chg(n) * 0.975, 4)


# ---------- 合成数据 ----------
def csv_english_dual(cycles=15, skip_rows=(), empty_dcg=()):
    lines = ["Cycle Index,Step Type,Chg. Cap.(mAh),DChg. Cap.(mAh)"]
    for n in range(1, cycles + 1):
        if n in skip_rows:
            continue
        lines.append("%d,CC Chg,%.4f," % (n, chg(n)))
        d = "" if n in empty_dcg else "%.4f" % dcg(n)
        lines.append("%d,CC DChg,,%s" % (n, d))
    return "\n".join(lines) + "\n"


CFG1 = {"case_id": "p1", "active_material_mass": {"value": 15.0, "unit": "mg"},
        "target_cycles": [1, 8, 15], "retention": {"base": "first"},
        "capacity_type": "discharge", "coulombic_efficiency": "discharge_over_charge",
        "cycle_numbering": "as_recorded", "figure": {"width_px": 800}}

CFG2 = {"case_id": "p2", "active_material_mass": {"value": 0.02, "unit": "g"},
        "target_cycles": [2, 6, 10], "retention": {"base_cycle": 2},
        "capacity_type": "charge", "coulombic_efficiency": "charge_over_discharge",
        "cycle_numbering": "reindex_from_first", "figure": {"width_px": 640}}

CFG4 = {"case_id": "p4", "active_material_mass": {"value": 2.0, "unit": "g"},
        "target_cycles": [1, 6], "retention": {"base": "first"},
        "capacity_type": "discharge", "coulombic_efficiency": "discharge_over_charge",
        "figure": {"width_px": 700}}

csv1 = text("p1.csv", csv_english_dual())
cfg1 = dumpj("cfg1.json", CFG1)
out1 = os.path.join(TMP, "out1")

lines = ["循环号,充电容量(mAh),放电容量(mAh)"]
for n in range(1, 11):
    lines.append("%d,%.4f,%.4f" % (n, chg(n), dcg(n)))
csv2 = text("p2.csv", "\n".join(lines) + "\n")
cfg2 = dumpj("cfg2.json", CFG2)
out2 = os.path.join(TMP, "out2")

csv3 = text("p3.csv", csv_english_dual(skip_rows=(5,), empty_dcg=(9,)))
out3 = os.path.join(TMP, "out3")

lines = ["cycle,mode,capacity(Ah)"]
for n in range(1, 7):
    lines.append("%d,charge,%.6f" % (n, chg(n) / 1000.0))
    lines.append("%d,discharge,%.6f" % (n, dcg(n) / 1000.0))
csv4 = text("p4.csv", "\n".join(lines) + "\n")
cfg4 = dumpj("cfg4.json", CFG4)
out4 = os.path.join(TMP, "out4")

# ---------- 正向：零误杀 ----------
rc, d = run(PLOT, csv1, cfg1, out1)
add("P1.plot:英文双列mg跑通", rc == 0 and d.get("ok") and d["status"] == "done", d)
rc, d = run(CHECK, "verify", csv1, cfg1, out1)
add("P1.verify:正向零误杀", rc == 0 and d.get("ok") and d.get("checked_cycles") == 15, d)
rc, d = run(CHECK, "schema", os.path.join(out1, "result.json"))
add("P1.schema:结构合规", rc == 0 and d.get("ok"), d)
rc, d = run(CHECK, "intake", csv1, cfg1)
add("P1.intake:映射可解析", rc == 0 and d.get("mode") == "dual_columns", d)

rc, d = run(PLOT, csv2, cfg2, out2)
add("P2.plot:中文汇总g跑通", rc == 0 and d.get("ok"), d)
rc, d = run(CHECK, "verify", csv2, cfg2, out2)
add("P2.verify:非默认口径零误杀", rc == 0 and d.get("ok"), d)
res2 = json.load(open(os.path.join(out2, "result.json"), encoding="utf-8"))
m2 = res2["metrics"]
add("P2.口径:charge+Qc/Qd+base2+重编号",
    m2["config_echo"]["capacity_type"] == "charge"
    and m2["config_echo"]["coulombic_efficiency"] == "charge_over_discharge"
    and m2["cycles"][0]["cycle"] == 1 and m2["cycles"][0]["recorded_cycle"] == 1
    and m2["cycles"][0]["retention_pct"] is not None
    and m2["cycles"][1]["retention_pct"] == 100.0,
    m2["cycles"][:2])

rc, d = run(PLOT, csv3, cfg1, out3)
add("P3.plot:缺失数据可跑(status=issues)",
    rc == 0 and d.get("ok") and d.get("status") == "issues" and d.get("missing_cycles") == [5, 9], d)
rc, d = run(CHECK, "verify", csv3, cfg1, out3)
add("P3.verify:缺失不补造仍零误杀", rc == 0 and d.get("ok"), d)
svg3 = open(os.path.join(out3, "figure.svg"), encoding="utf-8").read()
add("P3.figure:缺失循环无数据点",
    'data-cycle="5"' not in svg3 and 'data-cycle="9"' not in svg3
    and svg3.count('class="pt-cap"') == 13, svg3.count('class="pt-cap"'))

rc, d = run(PLOT, csv4, cfg4, out4)
add("P4.plot:单列+Ah单位跑通", rc == 0 and d.get("ok"), d)
rc, d = run(CHECK, "verify", csv4, cfg4, out4)
add("P4.verify:Ah→mAh换算零误杀", rc == 0 and d.get("ok"), d)

# P5 gain：模拟『基础 Agent』典型错误结果（质量按 mg 直接除=1000×偏差、
# CE 定义取反、保持率基准用首循环、补造缺失循环）
truth = lib.compute(csv2, lib.load_config(cfg2))
base_cycles = []
for c in truth["cycles"]:
    g = dict(c)
    g["charge_specific_mah_g"] = round(c["charge_capacity_mah"] / 20.0, 4)   # 错:mg当g
    g["discharge_specific_mah_g"] = round((c["discharge_capacity_mah"] or 0) / 20.0, 4)
    qd, qc = c["discharge_capacity_mah"], c["charge_capacity_mah"]
    g["coulombic_efficiency_pct"] = round(qd / qc * 100, 2)                  # 错:定义取反
    g["retention_pct"] = round(qc / truth["cycles"][0]["charge_capacity_mah"] * 100, 2)  # 错:基准
    base_cycles.append(g)
base_cycles.append({"cycle": 99, "recorded_cycle": 99, "charge_capacity_mah": 1.5,
                    "discharge_capacity_mah": 1.4, "charge_specific_mah_g": 75.0,
                    "discharge_specific_mah_g": 70.0,
                    "coulombic_efficiency_pct": 93.3, "retention_pct": 98.0})  # 错:补造
baseline = {"case_id": "p2", "status": "done",
            "metrics": {"cycles": base_cycles, "missing_cycles": [],
                        "null_ce_cycles": [], "units": truth["units"]}}
baseline_p = dumpj("baseline_result.json", baseline)
rc, d = run(CHECK, "gain", csv2, cfg2, baseline_p, os.path.join(out2, "result.json"))
add("P5.gain:对照可算且skill>baseline",
    rc == 0 and d.get("gain", 0) > 0 and d["skill"]["mean"] == 1.0
    and d["baseline"]["mean"] < 1.0, d)

# ---------- 变异：必命中 ----------
res1 = json.load(open(os.path.join(out1, "result.json"), encoding="utf-8"))

def mutate_verify(name, fn, keyword, src_csv=csv1, src_cfg=cfg1, src_out=out1, tag=""):
    r2 = copy.deepcopy(res1 if src_out is out1 else
                       json.load(open(os.path.join(src_out, "result.json"), encoding="utf-8")))
    svg = open(os.path.join(src_out, "figure.svg"), encoding="utf-8").read()
    outm = os.path.join(TMP, "mut" + tag)
    os.makedirs(outm, exist_ok=True)
    r2, svg2 = fn(r2, svg)
    json.dump(r2, open(os.path.join(outm, "result.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    open(os.path.join(outm, "figure.svg"), "w", encoding="utf-8").write(svg2)
    rc, d = run(CHECK, "verify", src_csv, src_cfg, outm)
    hit = rc == 1 and not d.get("ok") and \
        any(keyword in m for m in d.get("mismatches", []))
    add(name, hit, d.get("mismatches", d))

def m1(r, s):
    for c in r["metrics"]["cycles"]:
        c["charge_specific_mah_g"], c["discharge_specific_mah_g"] = \
            c["discharge_specific_mah_g"], c["charge_specific_mah_g"]
    return r, s
mutate_verify("M1:充放颠倒被抓", m1, "specific", tag="1")

def m2(r, s):
    for c in r["metrics"]["cycles"]:
        c["discharge_specific_mah_g"] = round(c["discharge_specific_mah_g"] * 1000, 4)
        c["charge_specific_mah_g"] = round(c["charge_specific_mah_g"] * 1000, 4)
    return r, s
mutate_verify("M2:质量单位错1000×被抓", m2, "specific", tag="2")

def m3(r, s):
    base = r["metrics"]["cycles"][1]["discharge_specific_mah_g"]
    for c in r["metrics"]["cycles"]:
        c["retention_pct"] = round(c["discharge_specific_mah_g"] / base * 100, 2)
    return r, s
mutate_verify("M3:保持率基准错被抓", m3, "retention", tag="3")

def m4(r, s):
    for c in r["metrics"]["cycles"]:
        qc, qd = c["charge_capacity_mah"], c["discharge_capacity_mah"]
        c["coulombic_efficiency_pct"] = round(qc / qd * 100, 2)
    return r, s
mutate_verify("M4:库仑效率定义错被抓", m4, "coulombic", tag="4")

def m5(r, s):
    r["metrics"]["cycles"].append(
        {"cycle": 5, "recorded_cycle": 5, "charge_capacity_mah": 1.5,
         "discharge_capacity_mah": 1.46, "charge_specific_mah_g": 100.0,
         "discharge_specific_mah_g": 97.3, "coulombic_efficiency_pct": 97.3,
         "retention_pct": 98.4})
    r["metrics"]["cycles"].sort(key=lambda c: c["cycle"])
    r["metrics"]["missing_cycles"] = [9]
    s = s.replace("</svg>", '<circle class="pt-cap" data-cycle="5" '
                  'data-specific="97.3000" cx="1" cy="1" r="3"/></svg>')
    return r, s
mutate_verify("M5:缺失循环被补造被抓", m5, "", src_out=out3, tag="5")

def m6(r, s):
    import re as _re
    s = _re.sub(r'(data-kind="retention" data-cycle="15" data-value=")[\d.]+(")',
                r"\g<1>50.00\g<2>", s)
    s = s.replace("Retention @cycle 15: ", "Retention @cycle 15: 50.00 (was ")
    return r, s
mutate_verify("M6:图注保持率被改被抓", m6, "标注", tag="6")

rc, d = run(CHECK, "intake", text("bad.csv", "foo,bar,baz\n1,2,3\n4,5,6\n"), cfg1)
add("M7:表头不可识别即失败", rc == 1 and not d.get("ok"), d)

r8 = copy.deepcopy(res1)
r8.pop("metrics")
rc, d = run(CHECK, "schema", dumpj("m8.json", r8))
add("M8:result缺metrics被抓", rc == 1 and any("metrics" in e for e in d.get("errors", [])), d)

rc, d = run(CHECK, "verify", csv1, cfg2, out1)
add("M9:复核配置不符必失败", rc == 1 and not d.get("ok"), d)

# ---------- 汇总 ----------
passed = sum(1 for _, ok, _ in checks if ok)
print("=" * 60)
for name, ok, detail in checks:
    print("%s %s" % ("PASS" if ok else "FAIL", name))
    if not ok:
        print("     ->", detail)
print("=" * 60)
print("BENCH: %d/%d PASS" % (passed, len(checks)))
sys.exit(0 if passed == len(checks) else 1)
