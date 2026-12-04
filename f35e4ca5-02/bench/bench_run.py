#!/usr/bin/env python3
"""自测：read_tool 证据逐字回链/支持度分档（既有，保留）+ chart_tool 图表解析机检（本轮新增）。

chart_tool 覆盖题面「判断本课题是否做对」三条件：
  1) 读数真算不编造：calibrate 的 linear/log10/category 标定、误差线、比例尺逐点核对；
  2) 证据回原文：audit 把 interpretation quote 在所给图注/正文文本里逐字回查；
  3) 闭环跑通：inspect→calibrate→audit→gain 全链路正向零误杀 + 变异必命中。
"""
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
READ_TOOL = os.path.join(HERE, "..", "scripts", "read_tool.py")
CHART_TOOL = os.path.join(HERE, "..", "scripts", "chart_tool.py")
TMP = tempfile.mkdtemp()
checks = []


def run_tool(tool, *a):
    r = subprocess.run([sys.executable, tool, *a], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        try:
            return r.returncode, json.loads(r.stderr)
        except Exception:
            return r.returncode, {"raw": (r.stdout + r.stderr)[:200]}


def run(*a):
    return run_tool(READ_TOOL, *a)


def crun(*a):
    return run_tool(CHART_TOOL, *a)


def dump(n, o):
    p = os.path.join(TMP, n)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, ensure_ascii=False)
    return p


def write_text(n, s):
    p = os.path.join(TMP, n)
    with open(p, "w", encoding="utf-8") as f:
        f.write(s)
    return p


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def add(n, c, d=""):
    checks.append((n, c, d))


# ---------------- 既有 read_tool 机检（保留，未改动） ----------------
SRC = "我们在45例样本中观察到显著差异。机制研究表明X蛋白起关键作用。"
srcp = write_text("src.txt", SRC)

GOOD = {"case_id": "c1", "status": "issues", "material_version": "v1",
        "answers": [{"id": "A1", "question": "样本量?", "answer": "45例", "support": "full",
                     "evidence": [{"quote": "我们在45例样本中观察到显著差异", "location": "结果第1段"}]},
                    {"id": "A2", "question": "机制?", "answer": "X蛋白", "support": "partial",
                     "evidence": [{"quote": "机制研究表明X蛋白起关键作用", "location": "讨论"}]}],
        "gain": {}, "unchecked": [], "sources": [], "uncertainty": [], "change_log": []}

rc, d = run("support_check", dump("g.json", GOOD), "--text", srcp)
add("support正向:引文都在原文", rc == 0 and d.get("ok"), str(d)[:150])

bad = json.loads(json.dumps(GOOD)); bad["answers"][0]["evidence"] = [{"quote": "这句话原文里没有", "location": "x"}]
rc, d = run("support_check", dump("b1.json", bad), "--text", srcp)
add("support变异:引文不在原文被抓", rc == 1 and d.get("quote_not_in_source"), str(d.get("quote_not_in_source"))[:140])

bad = json.loads(json.dumps(GOOD)); bad["answers"][0]["support"] = "high"
rc, d = run("support_check", dump("b2.json", bad), "--text", srcp)
add("support变异:支持度非法被抓", rc == 1 and d.get("missing_support_level"), str(d.get("missing_support_level")))

bad = json.loads(json.dumps(GOOD)); bad["answers"][0]["evidence"] = []
rc, d = run("support_check", dump("b3.json", bad), "--text", srcp)
add("support变异:full无证据被抓", rc == 1 and any("无证据" in e for e in d.get("errors", [])), str(d.get("errors"))[:140])

rc, d = run("support_check", dump("g.json", GOOD))
add("support无原文:仅结构校验零误杀", rc == 0 and d.get("ok"), str(d)[:150])

rc, d = run("schema", dump("g.json", GOOD))
add("schema正向:合规零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:150])

bad = json.loads(json.dumps(GOOD)); bad.pop("material_version")
rc, d = run("schema", dump("b4.json", bad))
add("schema变异:缺material_version->失败", rc == 1, str(d.get("errors"))[:120])


# ---------------- 新增 chart_tool 机检 ----------------

def make_png(path, w=64, h=48):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\xff\xff\xff" * w for _ in range(h))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    return path


IMG = make_png(os.path.join(TMP, "fig1.png"))
TABLE = write_text("table1.csv", "group,pH,removal\nA,5.0,41.2\nB,7.0,87.3\n")
CAPTION = write_text("caption.txt",
                     "Figure 1. Growth of strain A over 20 s. Error bars show SD (n=3).\n")

# inspect：正向
MANIFEST = os.path.join(TMP, "manifest.json")
rc, d = crun("inspect", "--image", IMG, "--table", TABLE, "--text", CAPTION, "--out", MANIFEST)
add("inspect正向:PNG/表/图注全部登记且可读", rc == 0 and d.get("ok") and d.get("images") == 1, str(d)[:150])

# inspect：变异（图被裁剪/损坏 → 必报）
broken = os.path.join(TMP, "broken.png")
with open(broken, "wb") as f:
    f.write(open(IMG, "rb").read()[:20])
rc, d = crun("inspect", "--image", broken, "--out", os.path.join(TMP, "m2.json"))
add("inspect变异:截断PNG被识别不可读", rc == 1 and not d.get("ok"), str(d)[:150])

# calibrate 标定规格：x 线性(10px→0s, 50px→20s)，y 对数(40px→1e6, 10px→1e2 CFU/mL)
SPEC = {"image_id": "IMAGE1", "panels": [{
    "panel_id": "a", "bbox": [0, 0, 64, 48],
    "axes": {
        "x": {"scale": "linear", "unit": "s", "pixel_anchors": [[10, 0.0], [50, 20.0]],
              "output_decimals": 2, "precision_basis": "两主刻度间距 40px=20s"},
        "y": {"scale": "log10", "unit": "CFU/mL", "pixel_anchors": [[40, 1000000.0], [10, 100.0]],
              "output_decimals": 0, "precision_basis": "每 7.5px 一个数量级"}},
    "series": [{"series_id": "S1", "legend_label": "strain A", "legend_bbox": [1, 1, 5, 3],
                "y_axis": "y",
                "points": [
                    {"point_id": "P1", "pixel": [30, 25], "tolerance_pixels": [1, 1],
                     "y_error_pixels": [20, 30], "error_semantics": "SD"},
                    {"point_id": "P2", "pixel": [50, 10], "tolerance_pixels": [0, 0]}]}],
    "scale_bars": [{"scale_bar_id": "SB1", "pixel_length": 16, "value": 50, "unit": "um",
                    "bbox": [2, 44, 18, 46],
                    "features": [{"feature_id": "cell1", "pixel_length": 8, "bbox": [5, 5, 13, 9]}]}]}]}
specp = dump("spec.json", SPEC)
DIG = os.path.join(TMP, "digitized.json")

# calibrate：正向（真算：线性 (30-10)*0.5=10.0s；对数像素25→1e4；比例尺 8*(50/16)=25.0um）
rc, d = crun("calibrate", "--spec", specp, "--out", DIG, "--manifest", MANIFEST)
dig = json.load(open(DIG, encoding="utf-8")) if rc == 0 else {}
pts = {p["point_id"]: p for p in dig.get("points", [])}
calc_ok = (rc == 0 and d.get("ok") and dig.get("status") == "success"
           and pts.get("P1", {}).get("x") == 10.0 and pts.get("P1", {}).get("y") == 10000.0
           and pts.get("P2", {}).get("y") == 100.0
           and dig.get("measurements", [{}])[0].get("value") == 25.0)
add("calibrate正向:线性+对数标定与比例尺真算正确", calc_ok, str(d)[:180])

# calibrate：变异（对数轴锚点非正 → 必拒）
bad = json.loads(json.dumps(SPEC)); bad["panels"][0]["axes"]["y"]["pixel_anchors"] = [[40, 0.0], [10, 100.0]]
rc, d = crun("calibrate", "--spec", dump("spec_b1.json", bad), "--out", os.path.join(TMP, "x1.json"))
add("calibrate变异:对数轴锚点非正被拒", rc == 1 and "对数" in str(d.get("error", "")), str(d)[:140])

# calibrate：变异（单位不明 → 禁自动标定）
bad = json.loads(json.dumps(SPEC)); bad["panels"][0]["axes"]["x"].pop("unit")
rc, d = crun("calibrate", "--spec", dump("spec_b2.json", bad), "--out", os.path.join(TMP, "x2.json"))
add("calibrate变异:单位不明禁标定", rc == 1 and "单位" in str(d.get("error", "")), str(d)[:140])

# calibrate：变异（point_id 重复 → 必拒，防张冠李戴）
bad = json.loads(json.dumps(SPEC)); bad["panels"][0]["series"][0]["points"][1]["point_id"] = "P1"
rc, d = crun("calibrate", "--spec", dump("spec_b3.json", bad), "--out", os.path.join(TMP, "x3.json"))
add("calibrate变异:重复point_id被拒", rc == 1 and "重复" in str(d.get("error", "")), str(d)[:140])

# calibrate：正向行为（误差线无语义标注 → 不默认 SD，降级 review）
bad = json.loads(json.dumps(SPEC)); bad["panels"][0]["series"][0]["points"][0].pop("error_semantics")
rc, d = crun("calibrate", "--spec", dump("spec_b4.json", bad), "--out", os.path.join(TMP, "x4.json"))
add("calibrate正向:误差线语义未知→pending review", rc == 0 and d.get("status") == "partial" and d.get("reviews") == 1, str(d)[:150])


def build_result():
    """由 digitized 真算结果组装 audit 所需 result.json（Agent 如实回填路径）。"""
    dig = json.load(open(DIG, encoding="utf-8"))
    man = json.load(open(MANIFEST, encoding="utf-8"))
    img = man["images"][0]
    cov_obs = {k: {"status": "observed", "element_ids": [k + "_1"]} for k in
               ("axes", "ticks", "legend", "series", "data_points", "error_bars",
                "scale_bars", "caption", "subpanels", "tables")}
    cov_obs["significance"] = {"status": "not_visible", "element_ids": []}
    return {
        "case_id": "demo-chart-1", "status": "success",
        "figures": [{"image_id": img["id"], "role": "primary", "path": img["path"],
                     "sha256": img["sha256"], "width": img["width"], "height": img["height"]}],
        "tables": [{"table_id": "TABLE1", "status": "extracted",
                    "cells": [{"cell_id": "T1C1", "row": "B", "column": "removal",
                               "raw_value": "87.3", "value": 87.3}]}],
        "axes": [{"axis_id": "ax_x", "scale": "linear", "unit": "s", "status": "readable",
                  "ticks": [{"value": 0}, {"value": 20}]},
                 {"axis_id": "ax_y", "scale": "log10", "unit": "CFU/mL", "status": "readable",
                  "ticks": [{"value": 100}, {"value": 10000}, {"value": 1000000}]}],
        "series": [{"series_id": "S1", "legend_label": "strain A"}],
        "data_points": dig["points"],
        "measurements": dig["measurements"],
        "elements": [{"element_id": "legend_1", "type": "legend", "status": "observed", "bbox": [1, 1, 5, 3]}],
        "coverage": cov_obs,
        "interpretations": [
            {"interp_id": "I1", "statement": "菌株 A 在 20 s 内生长", "basis": "direct", "value": None,
             "evidence": {"quote": "Growth of strain A over 20 s", "location": "caption.txt 第1行",
                          "point_ids": [], "table_cell_ids": []}},
            {"interp_id": "I2", "statement": "P1 比 P2 高 9900 CFU/mL", "basis": "inferred", "value": 9900.0,
             "evidence": {"quote": "", "location": "", "point_ids": ["P1", "P2"], "table_cell_ids": []},
             "calculation": {"expression": "a-b", "inputs": {"a": 10000.0, "b": 100.0},
                             "input_refs": {"a": {"point_id": "P1", "field": "y"},
                                            "b": {"point_id": "P2", "field": "y"}},
                             "result": 9900.0, "tolerance": 1e-9}}],
        "sources": [{"path": man["images"][0]["path"], "sha256": man["images"][0]["sha256"]},
                    {"path": man["tables"][0]["path"], "sha256": man["tables"][0]["sha256"]},
                    {"path": man["texts"][0]["path"], "sha256": man["texts"][0]["sha256"]}],
        "uncertainty": [], "gaps": [],
        "change_records": [{"step": 1, "action": "inspect 登记材料"},
                           {"step": 2, "action": "calibrate 真算数字化"}, {"step": 3, "action": "audit 自检"}],
        "gain": {"status": "baseline_not_provided", "protocol": {"same_input": True, "same_permissions": True},
                 "delta": None}}


RES = dump("result.json", build_result())

# audit：正向（闭环跑通，零误杀）
rc, d = crun("audit", "--result", RES, "--extraction", DIG, "--manifest", MANIFEST)
add("audit正向:完整合规结果零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:200])

# audit：变异（引文不在所给图注 → 必抓）
bad = build_result(); bad["interpretations"][0]["evidence"]["quote"] = "图注里根本没有这句话"
rc, d = crun("audit", "--result", dump("r_b1.json", bad), "--extraction", DIG, "--manifest", MANIFEST)
add("audit变异:interpretation引文编造被抓", rc == 1 and any("quote" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# audit：变异（数字化数值被篡改 → 必抓）
bad = build_result(); bad["data_points"][0]["y"] = 9999.0
rc, d = crun("audit", "--result", dump("r_b2.json", bad), "--extraction", DIG, "--manifest", MANIFEST)
add("audit变异:data_point数值篡改被抓", rc == 1 and any("篡改" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# audit：变异（pending gap 却标 success → 必抓）
bad = build_result()
bad["gaps"] = [{"type": "NO_TICKS", "signal": "y 轴无刻度", "action": "人工补标", "location": "panel a"}]
rc, d = crun("audit", "--result", dump("r_b3.json", bad), "--extraction", DIG, "--manifest", MANIFEST)
add("audit变异:pending_gap却标success被抓", rc == 1 and any("success" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# audit：变异（inferred 算式含未声明/不安全语法 → 必抓，防编造计算）
bad = build_result(); bad["interpretations"][1]["calculation"]["expression"] = "__import__('os')"
rc, d = crun("audit", "--result", dump("r_b4.json", bad), "--extraction", DIG, "--manifest", MANIFEST)
add("audit变异:不安全算式被拒", rc == 1 and any("算式" in e or "不安全" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# audit：变异（inferred 输入与引用点不一致 → 必抓，防张冠李戴）
bad = build_result(); bad["interpretations"][1]["calculation"]["inputs"]["a"] = 12345.0
rc, d = crun("audit", "--result", dump("r_b5.json", bad), "--extraction", DIG, "--manifest", MANIFEST)
add("audit变异:算式输入与引用值不一致被抓", rc == 1 and any("不一致" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# gain：正向（同输入同权限公平对照，delta 真算）
BASE = {"run": {"input_sha256": "h1", "permissions": "default", "model": "deepseek", "budget_seconds": 900},
        "correct_values": 2, "gold_values": 10, "correct_axes": 1, "gold_axes": 4,
        "correct_elements": 3, "gold_elements": 11, "supported_interpretations": 1,
        "total_interpretations": 5, "manual_rechecks": 8, "runtime_seconds": 600}
SKILL_M = dict(BASE, correct_values=9, correct_axes=4, correct_elements=10,
               supported_interpretations=5, manual_rechecks=1, runtime_seconds=300)
rc, d = crun("gain", "--baseline", dump("base.json", BASE), "--skill", dump("skl.json", SKILL_M),
             "--out", os.path.join(TMP, "gain.json"))
delta = d.get("delta", {})
add("gain正向:公平对照delta真算", rc == 0 and abs(delta.get("values_accuracy", 0) - 0.7) < 1e-9
    and delta.get("manual_rechecks") == -7, str(d)[:180])

# gain：变异（输入哈希不同 → 对照不公平必拒）
bad = json.loads(json.dumps(SKILL_M)); bad["run"]["input_sha256"] = "h2"
rc, d = crun("gain", "--baseline", dump("base.json", BASE), "--skill", dump("skl_b.json", bad),
             "--out", os.path.join(TMP, "g2.json"))
add("gain变异:不同输入的对照被拒", rc == 1 and "不公平" in str(d.get("error", "")), str(d)[:140])

ok = sum(1 for _, c, _ in checks if c)
for n, c, dd in checks:
    print(("PASS" if c else "FAIL"), n, ("| " + dd if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
