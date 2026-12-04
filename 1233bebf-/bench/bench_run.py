#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py — G02 关系图箭头校正与版面重排 Skill 自测（纯标准库）。

覆盖题面「判断本课题是否做对」判据：
  1) 逐字引文回原文 / 定位到句或字段：audit 把 corrections.evidence_quote 在输入
     原文里逐字回查，known_defects 逐条对账；
  2) 真算不编造：版面几何（重叠/交叉/遮挡/越界/朝向）全部由脚本从规格与实际
     SVG 产物实算，result.layout_report 数字必须等于产物实算值；
  3) 闭环跑通：inspect→check→layout→render→verify→audit→gain 全链路；
  4) 正向零误杀 + 变异必命中（题面点名失败情形：箭头画反、连错对象、关系缺失/
     编造、删节点腾空间、标签改写、横竖版不符、节点重叠、边交叉、边穿节点、
     标签遮挡、越界、状态不诚实、对照不公平）。

运行：python3 bench/bench_run.py   （退出码 0 = 全绿）
"""
import copy
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
TOOL = os.path.join(ROOT, "scripts", "graph_tool.py")
CASE = os.path.join(ROOT, "examples", "minimal_case.json")
SPEC = os.path.join(ROOT, "examples", "minimal_spec.json")
DESC = os.path.join(ROOT, "examples", "minimal_description.txt")
TMP = tempfile.mkdtemp()
checks = []


def run(*a):
    r = subprocess.run([sys.executable, TOOL, *a], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": (r.stdout + r.stderr)[:300]}


def dump(n, o):
    p = os.path.join(TMP, n)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, ensure_ascii=False)
    return p


def add(name, cond, detail=""):
    checks.append((name, bool(cond), detail))


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def make_png(path, w, h):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\xff\xff\xff" * w for _ in range(h))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return path


SPEC_OBJ = json.load(open(SPEC, encoding="utf-8"))


def mut(fn):
    s = copy.deepcopy(SPEC_OBJ)
    fn(s)
    return s


# ---------------- 1) inspect ----------------
png = make_png(os.path.join(TMP, "orig.png"), 1200, 800)
rc, d = run("inspect", "--image", png, "--case", CASE, "--text", DESC)
add("inspect正向:原图/case/原文登记且横竖版差异提示", rc == 0 and d.get("ok")
    and d["items"][0].get("orientation") == "landscape"
    and "portrait" in (d["items"][0].get("action") or ""), str(d)[:160])

broken = os.path.join(TMP, "broken.png")
open(broken, "wb").write(open(png, "rb").read()[:20])
rc, d = run("inspect", "--image", broken)
add("inspect变异:截断PNG必报不可读", rc == 1 and not d.get("ok"), str(d)[:160])

rc, d = run("inspect", "--image", os.path.join(TMP, "missing.png"))
add("inspect变异:材料缺失必报", rc == 1 and not d.get("ok"), str(d)[:160])

# ---------------- 2) check 语义闸 ----------------
rc, d = run("check", SPEC, "--case", CASE)
add("check正向:合规规格零误杀", rc == 0 and d.get("ok") and d.get("relations_checked") == 4, str(d)[:160])

rc, d = run("check", dump("m1.json", mut(lambda s: [
    e.update({"source": "N2", "target": "N5"}) for e in s["edges"] if e["id"] == "R4"])), "--case", CASE)
add("check变异:箭头画反必抓", rc == 1 and any("方向画反" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

rc, d = run("check", dump("m2.json", mut(lambda s: [
    e.update({"target": "N4"}) for e in s["edges"] if e["id"] == "R2"])), "--case", CASE)
add("check变异:连错对象必抓", rc == 1 and any("连错对象" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

rc, d = run("check", dump("m3.json", mut(lambda s: s["edges"].pop(2))), "--case", CASE)
add("check变异:关系缺失必抓", rc == 1 and any("缺失" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

rc, d = run("check", dump("m4.json", mut(lambda s: s["edges"].append(
    {"id": "RX", "source": "N1", "target": "N4", "kind": "arrow"}))), "--case", CASE)
add("check变异:编造关系必抓", rc == 1 and any("编造" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])


def _del_node(s):
    s["nodes"] = [n for n in s["nodes"] if n["id"] != "N5"]
    s["edges"] = [e for e in s["edges"] if e["id"] != "R4"]


rc, d = run("check", dump("m5.json", mut(_del_node)), "--case", CASE)
add("check变异:删节点腾空间必抓", rc == 1 and any("禁止删节点" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

rc, d = run("check", dump("m6.json", mut(lambda s: [
    n.update({"label": "DNA damage"}) for n in s["nodes"] if n["id"] == "N3"])), "--case", CASE)
add("check变异:标签改写必抓", rc == 1 and any("标签被改写" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

rc, d = run("check", dump("m7.json", mut(lambda s: s["edges"].append(
    {"id": "R1", "source": "N1", "target": "N3", "kind": "arrow"}))), "--case", CASE)
add("check变异:重复edge id必抓", rc == 1, str(d)[:160])

rc, d = run("check", dump("m8.json", mut(lambda s: [
    e.update({"kind": "undirected"}) for e in s["edges"] if e["id"] == "R4"])), "--case", CASE)
add("check变异:箭头类型不符必抓", rc == 1 and any("类型不符" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# ---------------- 3) layout 版面闸 ----------------
rc, d = run("layout", SPEC, "--case", CASE)
add("layout正向:零重叠零交叉零遮挡零越界", rc == 0 and d.get("ok")
    and d["metrics"]["edge_crossings"] == 0 and d["metrics"]["node_overlaps"] == 0, str(d)[:160])

rc, d = run("layout", dump("l1.json", mut(lambda s: s["canvas"].update({"width": 1200, "height": 900}))), "--case", CASE)
add("layout变异:横竖版不符必抓", rc == 1 and any("朝向" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

rc, d = run("layout", dump("l2.json", mut(lambda s: [
    n.update({"x": 380, "y": 700}) for n in s["nodes"] if n["id"] == "N5"])), "--case", CASE)
add("layout变异:节点重叠必抓", rc == 1 and any("重叠" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

rc, d = run("layout", dump("l3.json", mut(lambda s: [
    a0.update({"x": 880}) for a0 in s["annotations"]])), "--case", CASE)
add("layout变异:注释越界必抓", rc == 1 and any("越出画布" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# 交叉 fixture（四角对边）
X = {"case_id": "x", "canvas": {"width": 900, "height": 1000, "margin": 40},
     "nodes": [{"id": "A", "label": "AAAA", "x": 100, "y": 100},
               {"id": "B", "label": "BBBB", "x": 800, "y": 100},
               {"id": "C", "label": "CCCC", "x": 100, "y": 900},
               {"id": "D", "label": "DDDD", "x": 800, "y": 900}],
     "edges": [{"id": "E1", "source": "A", "target": "D", "kind": "arrow"},
               {"id": "E2", "source": "B", "target": "C", "kind": "arrow"}]}
rc, d = run("layout", dump("l4.json", X))
add("layout变异:边交叉必抓", rc == 1 and d["metrics"]["edge_crossings"] >= 1, str(d.get("errors"))[:160])

# 边穿无关节点 fixture
Y = {"case_id": "y", "canvas": {"width": 900, "height": 1000, "margin": 40},
     "nodes": [{"id": "A", "label": "AAAA", "x": 100, "y": 500},
               {"id": "B", "label": "BBBB", "x": 800, "y": 500},
               {"id": "M", "label": "MMMM", "x": 450, "y": 500}],
     "edges": [{"id": "E1", "source": "A", "target": "B", "kind": "arrow"}]}
rc, d = run("layout", dump("l5.json", Y))
add("layout变异:边穿无关节点必抓", rc == 1 and any("穿越无关节点" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

Z = copy.deepcopy(Y)
Z["edges"][0]["label_text"] = "促进"
rc, d = run("layout", dump("l6.json", Z))
add("layout变异:标签遮挡节点必抓", rc == 1 and any("遮挡节点" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# ---------------- 4) render ----------------
GOOD_SVG = os.path.join(TMP, "good.svg")
rc, d = run("render", SPEC, "--out", GOOD_SVG, "--case", CASE)
add("render正向:版面合规才渲染并给sha256", rc == 0 and d.get("ok") and os.path.isfile(GOOD_SVG)
    and len(d.get("sha256", "")) == 64, str(d)[:160])

rc, d = run("render", dump("l2.json", mut(lambda s: [
    n.update({"x": 380, "y": 700}) for n in s["nodes"] if n["id"] == "N5"])), "--out", os.path.join(TMP, "no.svg"))
add("render变异:版面不合规拒绝渲染", rc == 1 and not d.get("ok") and not os.path.isfile(os.path.join(TMP, "no.svg")), str(d)[:160])

# ---------------- 5) verify 产物闸 ----------------
svg = open(GOOD_SVG, encoding="utf-8").read()
rc, d = run("verify", "--artifact", GOOD_SVG, "--spec", SPEC, "--case", CASE)
add("verify正向:真实产物零误杀", rc == 0 and d.get("ok"), str(d)[:160])


def svg_mut(name, old, new):
    p = os.path.join(TMP, name)
    open(p, "w", encoding="utf-8").write(svg.replace(old, new, 1))
    return p


rc, d = run("verify", "--artifact", svg_mut("v1.svg", 'data-target="N2"', 'data-target="N4"'),
            "--spec", SPEC, "--case", CASE)
add("verify变异:产物端点不符必抓", rc == 1 and any("端点不符" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

rc, d = run("verify", "--artifact", svg_mut("v2.svg", 'marker-end="url(#inhibit)"', ""),
            "--spec", SPEC, "--case", CASE)
add("verify变异:产物方向标记丢失必抓", rc == 1 and any("标记不符" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

rc, d = run("verify", "--artifact", svg_mut("v3.svg", "DNA 损伤", "DNA 破坏"),
            "--spec", SPEC, "--case", CASE)
add("verify变异:产物标签改写必抓", rc == 1 and any("标签被改写" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

p = os.path.join(TMP, "v4.svg")
open(p, "w", encoding="utf-8").write(re.sub(r'<polyline class="edge" data-id="R3".*?/>\n', "", svg, count=1))
rc, d = run("verify", "--artifact", p, "--spec", SPEC, "--case", CASE)
add("verify变异:产物缺边必抓", rc == 1 and any("缺少 edge" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

portrait = make_png(os.path.join(TMP, "p.png"), 900, 1200)
rc, d = run("verify", "--artifact", portrait, "--spec", SPEC, "--case", CASE)
add("verify正向:竖版位图产物零误杀", rc == 0 and d.get("ok"), str(d)[:160])

land = make_png(os.path.join(TMP, "l.png"), 1200, 900)
rc, d = run("verify", "--artifact", land, "--spec", SPEC, "--case", CASE)
add("verify变异:横版位图冒充竖版必抓", rc == 1 and any("朝向" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# ---------------- 6) prompt ----------------
rc, d = run("prompt", SPEC, "--out", os.path.join(TMP, "prompt.txt"))
ptext = open(os.path.join(TMP, "prompt.txt"), encoding="utf-8").read()
add("prompt正向:节点/关系/朝向/硬约束全部写入", rc == 0 and d.get("ok")
    and all(t in ptext for t in ("紫外线照射", "抗氧化酶", "T形抑制符", "箭头不得画反", "竖版")), str(d)[:160])

# ---------------- 7) audit 结果闸 ----------------
GOOD_RESULT = {
    "case_id": "g02-demo-001", "status": "success",
    "output_files": {"figure": GOOD_SVG, "notes": os.path.join(TMP, "notes.md")},
    "artifacts": {"figure_sha256": sha(GOOD_SVG)},
    "relations_checked": 4,
    "corrections": [
        {"edge_id": "R4", "action": "reverse_arrow", "before": "N2→N5", "after": "N5→N2",
         "evidence_quote": "R4 箭头被画反"},
        {"edge_id": "R2", "action": "fix_endpoint", "before": "N2→N4", "after": "N2→N3",
         "evidence_quote": "R2 的连线终点错误地连到了细胞凋亡节点"}],
    "layout_report": {"node_overlaps": 0, "edge_crossings": 0, "label_occlusions": 0,
                      "out_of_bounds": 0, "orientation": "portrait"},
    "gain": {"status": "baseline_not_provided"},
    "unchecked": [], "uncertainty": [], "change_log": ["rebuilt layout"]}
open(os.path.join(TMP, "notes.md"), "w", encoding="utf-8").write("# 修改说明\n见 corrections。\n")
AUDIT_ARGS = ("--case", CASE, "--spec", SPEC, "--text", DESC)

rc, d = run("audit", "--result", dump("r.json", GOOD_RESULT), *AUDIT_ARGS)
add("audit正向:诚实结果零误杀", rc == 0 and d.get("ok"), str(d)[:200])

bad = copy.deepcopy(GOOD_RESULT); bad["corrections"][0]["evidence_quote"] = "原文没有这句话"
rc, d = run("audit", "--result", dump("r1.json", bad), *AUDIT_ARGS)
add("audit变异:编造引文必抓", rc == 1 and any("引文不在输入原文" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

bad = copy.deepcopy(GOOD_RESULT); bad["layout_report"]["node_overlaps"] = 3
rc, d = run("audit", "--result", dump("r2.json", bad), *AUDIT_ARGS)
add("audit变异:手填版面数字必抓", rc == 1 and any("实算值" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

bad = copy.deepcopy(GOOD_RESULT); bad["output_files"]["figure"] = os.path.join(TMP, "nope.svg")
rc, d = run("audit", "--result", dump("r3.json", bad), *AUDIT_ARGS)
add("audit变异:只声明不交付产物必抓", rc == 1 and any("不存在" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

bad = copy.deepcopy(GOOD_RESULT); bad["corrections"] = bad["corrections"][:1]
rc, d = run("audit", "--result", dump("r4.json", bad), *AUDIT_ARGS)
add("audit变异:漏修已知缺陷必抓", rc == 1 and any("未在 corrections" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

bad = copy.deepcopy(GOOD_RESULT); del bad["gain"]
rc, d = run("audit", "--result", dump("r5.json", bad), *AUDIT_ARGS)
add("audit变异:缺契约字段必抓", rc == 1 and any("缺少必填字段" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

badart = os.path.join(TMP, "badart.svg")
open(badart, "w", encoding="utf-8").write(svg.replace("DNA 损伤", "DNA 破坏"))
bad = copy.deepcopy(GOOD_RESULT)
bad["output_files"]["figure"] = badart
bad["artifacts"]["figure_sha256"] = sha(badart)
rc, d = run("audit", "--result", dump("r6.json", bad), *AUDIT_ARGS)
add("audit变异:产物坏却声明success必抓", rc == 1 and any("状态不诚实" in e for e in d.get("errors", [])), str(d.get("errors"))[:200])

bad = copy.deepcopy(GOOD_RESULT); bad["relations_checked"] = 99
rc, d = run("audit", "--result", dump("r7.json", bad), *AUDIT_ARGS)
add("audit变异:relations_checked与gold不符必抓", rc == 1 and any("relations_checked" in e for e in d.get("errors", [])), str(d.get("errors"))[:160])

# ---------------- 8) gain ----------------
BASE = {"run": {"input_sha256": "h1", "permissions": "default", "model": "deepseek", "budget_seconds": 900},
        "metrics": {"gold_relations": 4, "given_nodes": 5, "relations_correct": 1, "endpoints_correct": 2,
                    "directions_correct": 2, "labels_preserved": 4, "node_overlaps": 2, "edge_crossings": 3,
                    "label_occlusions": 1, "out_of_bounds": 1, "usable_figure": 0,
                    "model_requests": 60, "runtime_seconds": 850}}
SKILL_M = {"run": dict(BASE["run"]),
           "metrics": {"gold_relations": 4, "given_nodes": 5, "relations_correct": 4, "endpoints_correct": 4,
                       "directions_correct": 4, "labels_preserved": 5, "node_overlaps": 0, "edge_crossings": 0,
                       "label_occlusions": 0, "out_of_bounds": 0, "usable_figure": 1,
                       "model_requests": 20, "runtime_seconds": 300}}
rc, d = run("gain", "--baseline", dump("base.json", BASE), "--skill", dump("sk.json", SKILL_M))
add("gain正向:同输入同权限delta真算", rc == 0 and d["delta"]["relations_correct"] == 3
    and abs(d["relation_accuracy"]["gain"] - 0.75) < 1e-9, str(d)[:200])

badsk = copy.deepcopy(SKILL_M); badsk["run"]["input_sha256"] = "h2"
rc, d = run("gain", "--baseline", dump("base.json", BASE), "--skill", dump("sk2.json", badsk))
add("gain变异:不同输入对照必拒", rc == 1 and "不公平" in str(d.get("error", "")), str(d)[:160])

badsk = copy.deepcopy(SKILL_M); badsk["metrics"]["gold_relations"] = 5
rc, d = run("gain", "--baseline", dump("base.json", BASE), "--skill", dump("sk3.json", badsk))
add("gain变异:gold分母不一致必拒", rc == 1 and "分母" in str(d.get("error", "")), str(d)[:160])

# ---------------- 汇总 ----------------
ok = sum(1 for _, c, _ in checks if c)
for n, c, dd in checks:
    print(("PASS" if c else "FAIL"), n, ("| " + dd if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
