#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench：figure_tool 七个子命令的正向零误杀 + 变异必命中。
仅使用标准库与临时合成 SVG/JSON，不包含组织方正式测试答案。"""
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "figure_tool.py")
TMP = tempfile.mkdtemp(prefix="figure-bench-")
checks = []


def run(*args):
    r = subprocess.run([sys.executable, TOOL, *map(str, args)],
                       capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:300], "stderr": r.stderr[:300]}


def text(name, content):
    path = os.path.join(TMP, name)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(content)
    return path


def dump(name, obj):
    return text(name, json.dumps(obj, ensure_ascii=False))


def add(name, condition, detail=""):
    checks.append((name, bool(condition), detail))


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


# ------------------------------------------------------------------ 固定样例
ASSET_ENZYME = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                '<circle cx="12" cy="12" r="10" fill="#1f77b4"/></svg>\n')
ASSET_MEMBRANE = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                  '<rect x="2" y="9" width="20" height="6" fill="#2ca02c"/></svg>\n')

# 统一后图稿：颜色全部在调色板、Helvetica 12、stroke-width 2
FIG_A = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300">
  <rect id="bg" x="0" y="0" width="400" height="300" fill="#ffffff"/>
  <circle id="enz1" data-object="enzyme" cx="110" cy="120" r="18" fill="#1f77b4" stroke="#333333" stroke-width="2"/>
  <circle id="enz2" data-object="enzyme" cx="210" cy="120" r="18" fill="#1f77b4" stroke="#333333" stroke-width="2"/>
  <rect id="mem1" data-object="membrane" x="40" y="210" width="320" height="18" fill="#2ca02c" stroke="#333333" stroke-width="2"/>
  <text id="lab1" x="110" y="80" font-family="Helvetica" font-size="12" fill="#333333">enzyme A</text>
  <text id="lab2" x="60" y="260" font-family="Helvetica" font-size="12" fill="#333333">kcat = 0.5 s-1</text>
</svg>
"""
FIG_B = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300">
  <rect id="bg" x="0" y="0" width="400" height="300" fill="#ffffff"/>
  <circle id="enz1" data-object="enzyme" cx="160" cy="130" r="18" fill="#1f77b4" stroke="#333333" stroke-width="2"/>
  <rect id="mem1" data-object="membrane" x="40" y="210" width="320" height="18" fill="#2ca02c" stroke="#333333" stroke-width="2"/>
  <text id="lab1" x="160" y="90" font-family="Helvetica" font-size="12" fill="#333333">enzyme A</text>
  <text id="lab2" x="60" y="260" font-family="Helvetica" font-size="12" fill="#333333">Km = 12 umol/L</text>
</svg>
"""
# 原图：风格不统一（异色异字体），但科学内容（文本/节点数/版式）相同
ORIG_A = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300">
  <rect id="bg" x="0" y="0" width="400" height="300" fill="#f5f5f5"/>
  <circle id="e1" cx="110" cy="120" r="18" fill="#d62728"/>
  <circle id="e2" cx="210" cy="120" r="18" fill="#d62728"/>
  <rect id="m1" x="40" y="210" width="320" height="18" fill="#9467bd"/>
  <text id="lab1" x="110" y="80" font-family="Times New Roman" font-size="14">enzyme A</text>
  <text id="lab2" x="60" y="260" font-family="Times New Roman" font-size="14">kcat = 0.5 s-1</text>
</svg>
"""
ORIG_B = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300">
  <rect id="bg" x="0" y="0" width="400" height="300" fill="#f5f5f5"/>
  <circle id="e1" cx="160" cy="130" r="18" fill="#d62728"/>
  <rect id="m1" x="40" y="210" width="320" height="18" fill="#9467bd"/>
  <text id="lab1" x="160" y="90" font-family="Times New Roman" font-size="14">enzyme A</text>
  <text id="lab2" x="60" y="260" font-family="Times New Roman" font-size="14">Km = 12 umol/L</text>
</svg>
"""

ASSETS_DIR = os.path.join(TMP, "assets")
FIGS_DIR = os.path.join(TMP, "figures")
ORIG_DIR = os.path.join(TMP, "originals")
for d in (ASSETS_DIR, FIGS_DIR, ORIG_DIR):
    os.makedirs(d)

enzyme_p = text(os.path.join("assets", "enzyme_icon.svg"), ASSET_ENZYME)
membrane_p = text(os.path.join("assets", "membrane_icon.svg"), ASSET_MEMBRANE)
fig_a = text(os.path.join("figures", "figA.svg"), FIG_A)
fig_b = text(os.path.join("figures", "figB.svg"), FIG_B)
orig_a = text(os.path.join("originals", "origA.svg"), ORIG_A)
orig_b = text(os.path.join("originals", "origB.svg"), ORIG_B)

STYLE = {"style_version": "style-v1",
         "palette": {"colors": ["#ffffff", "#1f77b4", "#2ca02c", "#333333"],
                     "allow_gradients": False, "allow_named": False},
         "fonts": {"families": ["Helvetica"], "sizes_pt": [12], "tolerance_pt": 0.5},
         "strokes": {"widths_pt": [2], "tolerance_pt": 0.05}}
style_p = dump("style_config.json", STYLE)

ASSET_MAP = {"map_version": "map-v1",
             "objects": {"enzyme": {"asset": "enzyme_icon.svg", "semantic": "酶分子"},
                         "membrane": {"asset": "membrane_icon.svg", "semantic": "细胞膜"}}}
amap_p = dump("asset_map.json", ASSET_MAP)

CASE = {"case_id": "bench-case-01",
        "objects": [
            {"id": "enzyme", "semantic": "酶分子", "asset": "enzyme_icon.svg",
             "sha256": sha(enzyme_p),
             "count_per_figure": {"figA.svg": 2, "figB.svg": 1}},
            {"id": "membrane", "semantic": "细胞膜", "asset": "membrane_icon.svg",
             "sha256": sha(membrane_p),
             "count_per_figure": {"figA.svg": 1, "figB.svg": 1}}],
        "available_assets": ["enzyme_icon.svg", "membrane_icon.svg"],
        "figures": ["figA.svg", "figB.svg"],
        "output_contract": {"required_fields":
                            ["case_id", "status", "figures", "style_config",
                             "asset_map", "gain", "run", "lineage"]}}
case_p = dump("case.json", CASE)

# ------------------------------------------------------------------ plan（7）
rc, d = run("plan", case_p, "--assets", ASSETS_DIR, "--figures", FIGS_DIR)
add("plan正向:对象/素材/数量落实零误杀",
    rc == 0 and d.get("ok") and d.get("objects_checked") == 2
    and d.get("assets_checked") == 2 and d.get("figures_checked") == 2, str(d))

bad = copy.deepcopy(CASE)
bad["objects"][0]["asset"] = "ghost.svg"
rc, d = run("plan", dump("case-ghost.json", bad), "--assets", ASSETS_DIR, "--figures", FIGS_DIR)
add("plan变异:素材不在可用清单必命中",
    rc == 1 and any(e["code"] == "OBJECT_ASSET_NOT_AVAILABLE" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(CASE)
bad["available_assets"].append("ghost.svg")
bad["objects"][0]["asset"] = "ghost.svg"
bad["objects"][0].pop("sha256")
rc, d = run("plan", dump("case-miss.json", bad), "--assets", ASSETS_DIR, "--figures", FIGS_DIR)
add("plan变异:素材文件缺失必命中",
    rc == 1 and any(e["code"] == "ASSET_FILE_MISSING" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(CASE)
bad["objects"][0]["sha256"] = "0" * 64
rc, d = run("plan", dump("case-hash.json", bad), "--assets", ASSETS_DIR, "--figures", FIGS_DIR)
add("plan变异:素材SHA256造假必命中",
    rc == 1 and any(e["code"] == "ASSET_HASH_MISMATCH" for e in d.get("errors", [])), str(d))

fig_a_less = text(os.path.join("figures", "figA_less.svg"),
                  FIG_A.replace('<circle id="enz2" data-object="enzyme" cx="210" cy="120" r="18" fill="#1f77b4" stroke="#333333" stroke-width="2"/>\n  ', ""))
bad = copy.deepcopy(CASE)
bad["figures"] = ["figA_less.svg", "figB.svg"]
bad["objects"][0]["count_per_figure"] = {"figA_less.svg": 2, "figB.svg": 1}
bad["objects"][1]["count_per_figure"] = {"figA_less.svg": 1, "figB.svg": 1}
rc, d = run("plan", dump("case-count.json", bad), "--assets", ASSETS_DIR, "--figures", FIGS_DIR)
add("plan变异:指定对象数量未落实必命中且定位",
    rc == 1 and any(e["code"] == "OBJECT_COUNT_MISMATCH" and e.get("actual") == 1
                    and "figA_less.svg" in e.get("locator", "") for e in d.get("errors", [])), str(d))

fig_a_extra = text(os.path.join("figures", "figA_extra.svg"),
                   FIG_A.replace("</svg>", '  <circle id="x1" data-object="virus" cx="300" cy="60" r="10" fill="#1f77b4"/>\n</svg>'))
bad = copy.deepcopy(CASE)
bad["figures"] = ["figA_extra.svg", "figB.svg"]
for o in bad["objects"]:
    o["count_per_figure"] = {k.replace("figA.svg", "figA_extra.svg"): v
                             for k, v in o["count_per_figure"].items()}
rc, d = run("plan", dump("case-extra.json", bad), "--assets", ASSETS_DIR, "--figures", FIGS_DIR)
add("plan变异:图稿出现未声明对象必命中",
    rc == 1 and any(e["code"] == "UNDECLARED_OBJECT" and e.get("object") == "virus"
                    for e in d.get("errors", [])), str(d))

text(os.path.join("figures", "broken.svg"), "<svg xmlns='http://www.w3.org/2000/svg'><rect")
bad = copy.deepcopy(CASE)
bad["figures"] = ["broken.svg", "figB.svg"]
for o in bad["objects"]:
    o["count_per_figure"] = {"figB.svg": o["count_per_figure"]["figB.svg"]}
rc, d = run("plan", dump("case-corrupt.json", bad), "--assets", ASSETS_DIR, "--figures", FIGS_DIR)
add("plan变异:图稿损坏不静默吞掉",
    rc == 1 and any(e["code"] == "FIGURE_CORRUPT" for e in d.get("errors", [])), str(d))

# ------------------------------------------------------------------ style（7）
rc, d = run("style", style_p, fig_a, fig_b)
add("style正向:统一图稿零误杀",
    rc == 0 and d.get("ok") and d.get("summary", {}).get("figures_checked") == 2
    and d["summary"]["violations"] == 0, str(d))

fig_rogue = text("fig_rogue.svg", FIG_A.replace('fill="#1f77b4" stroke', 'fill="#ff0000" stroke', 1))
rc, d = run("style", style_p, fig_rogue, fig_b)
add("style变异:调色板外颜色必命中并定位到元素",
    rc == 1 and any(v["code"] == "COLOR_OFF_PALETTE" and "circle#enz1" in v.get("locator", "")
                    for v in d.get("violations", [])), str(d))

fig_style_attr = text("fig_style_attr.svg",
                      FIG_A.replace('fill="#1f77b4"', 'style="fill:#ff0000"', 1))
rc, d = run("style", style_p, fig_style_attr)
add("style变异:style属性内违规颜色同样必命中",
    rc == 1 and any(v["code"] == "COLOR_OFF_PALETTE" for v in d.get("violations", [])), str(d))

fig_font = text("fig_font.svg", FIG_A.replace('font-family="Helvetica"', 'font-family="Comic Sans MS"', 1))
rc, d = run("style", style_p, fig_font)
add("style变异:字体族不统一必命中",
    rc == 1 and any(v["code"] == "FONT_FAMILY_NOT_ALLOWED" for v in d.get("violations", [])), str(d))

fig_fsize = text("fig_fsize.svg", FIG_A.replace('font-size="12"', 'font-size="30"', 1))
rc, d = run("style", style_p, fig_fsize)
add("style变异:字号不统一必命中",
    rc == 1 and any(v["code"] == "FONT_SIZE_NOT_ALLOWED" for v in d.get("violations", [])), str(d))

fig_stroke = text("fig_stroke.svg", FIG_A.replace('stroke-width="2"', 'stroke-width="5"', 1))
rc, d = run("style", style_p, fig_stroke)
add("style变异:描边宽度不一致必命中",
    rc == 1 and any(v["code"] == "STROKE_WIDTH_NOT_ALLOWED" for v in d.get("violations", [])), str(d))

fig_none = text("fig_none.svg",
                FIG_A.replace("</svg>", '  <circle id="hollow" cx="320" cy="60" r="10" fill="none" stroke="#333333" stroke-width="2"/>\n</svg>'))
rc, d = run("style", style_p, fig_none)
add("style正向:fill=none 特殊值不误杀",
    rc == 0 and d.get("ok"), str(d))

# ------------------------------------------------------------------ preserve（6）
rc, d = run("preserve", orig_a, fig_a)
add("preserve正向:文本逐字保留+节点数+版式零误杀",
    rc == 0 and d.get("ok") and d.get("texts_checked") == 2
    and d.get("texts_missing") == 0 and d.get("node_count_mismatches") == 0, str(d))

fig_altered = text("fig_altered.svg", FIG_A.replace("kcat = 0.5 s-1", "kcat = 0.6 s-1"))
rc, d = run("preserve", orig_a, fig_altered)
add("preserve变异:科学数值被篡改必命中(区分篡改/丢失)",
    rc == 1 and any(a["code"] == "PRESERVED_TEXT_ALTERED" and a.get("original") == "kcat = 0.5 s-1"
                    and a.get("actual") == "kcat = 0.6 s-1" for a in d.get("altered", [])), str(d))

fig_dropped = text("fig_dropped.svg",
                   FIG_A.replace('  <text id="lab2" x="60" y="260" font-family="Helvetica" font-size="12" fill="#333333">kcat = 0.5 s-1</text>\n', ""))
rc, d = run("preserve", orig_a, fig_dropped)
add("preserve变异:保留标签丢失必命中并逐字给出原文",
    rc == 1 and any(m["code"] == "PRESERVED_TEXT_MISSING" and m.get("text") == "kcat = 0.5 s-1"
                    for m in d.get("missing", [])), str(d))

fig_node = text("fig_node.svg",
                FIG_A.replace("</svg>", '  <circle id="extra" cx="300" cy="60" r="8" fill="#1f77b4"/>\n</svg>'))
rc, d = run("preserve", orig_a, fig_node)
add("preserve变异:节点数改变必命中",
    rc == 1 and any(m["code"] == "NODE_COUNT_MISMATCH" and m.get("tag") == "circle"
                    and m.get("original") == 2 and m.get("output") == 3
                    for m in d.get("node_mismatch", [])), str(d))

fig_portrait = text("fig_portrait.svg", FIG_A.replace('viewBox="0 0 400 300"', 'viewBox="0 0 300 400"'))
rc, d = run("preserve", orig_a, fig_portrait)
add("preserve变异:版式方向被翻转必命中",
    rc == 1 and d.get("orientation_changed") and d.get("orientation", {}).get("output") == "portrait", str(d))

fig_corrupt_out = text("fig_corrupt_out.svg", "<svg><text>not closed")
rc, d = run("preserve", orig_a, fig_corrupt_out)
add("preserve变异:输出图损坏必命中不静默",
    rc == 1 and d.get("error_code") == "PRESERVE_INPUT_CORRUPT" and d.get("side") == "output", str(d))

# ------------------------------------------------------------------ reuse（3）
FIG_NEW = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300">
  <rect id="bg" x="0" y="0" width="400" height="300" fill="#ffffff"/>
  <circle id="enz1" data-object="enzyme" cx="140" cy="140" r="18" fill="#1f77b4" stroke="#333333" stroke-width="2"/>
  <text id="lab1" x="140" y="100" font-family="Helvetica" font-size="12" fill="#333333">enzyme A</text>
</svg>
"""
fig_new = text("fig_new.svg", FIG_NEW)
rc, d = run("reuse", style_p, amap_p, fig_new)
add("reuse正向:新增图稿沿用已确认规则零误杀",
    rc == 0 and d.get("ok") and d.get("reuse_of", {}).get("style_version") == "style-v1", str(d))

fig_new_unreg = text("fig_new_unreg.svg",
                     FIG_NEW.replace("</svg>", '  <circle id="x" data-object="lipid" cx="200" cy="200" r="8" fill="#1f77b4"/>\n</svg>'))
rc, d = run("reuse", style_p, amap_p, fig_new_unreg)
add("reuse变异:新增图稿引入未登记对象必命中",
    rc == 1 and any(v["code"] == "NEW_OBJECT_UNREGISTERED" and v.get("object") == "lipid"
                    for v in d.get("violations", [])), str(d))

fig_new_rogue = text("fig_new_rogue.svg", FIG_NEW.replace('fill="#1f77b4"', 'fill="#ff0000"'))
rc, d = run("reuse", style_p, amap_p, fig_new_rogue)
add("reuse变异:新增图稿偏离已确认调色板必命中",
    rc == 1 and any(v["code"] == "COLOR_OFF_PALETTE" for v in d.get("violations", [])), str(d))

# ------------------------------------------------------------------ audit（9）
RESULT = {"case_id": "bench-case-01", "status": "ok",
          "figures": [{"path": fig_a, "original": orig_a, "sha256": sha(fig_a)},
                      {"path": fig_b, "original": orig_b, "sha256": sha(fig_b)}],
          "style_config": {"path": style_p, "sha256": sha(style_p), "style_version": "style-v1"},
          "asset_map": {"path": amap_p, "sha256": sha(amap_p), "map_version": "map-v1"},
          "style_audit": {"figures_checked": 2, "violations": 0,
                          "palette_violations": 0, "font_violations": 0, "stroke_violations": 0},
          "preservation": {"figures_checked": 2, "texts_checked": 4, "texts_missing": 0,
                           "node_count_mismatches": 0, "orientation_ok": True},
          "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                  "style_version": "style-v1", "python_version": sys.version.split()[0],
                  "started_at": "2026-12-04T00:00:00Z", "random_seed": 0},
          "lineage": {"snapshot": "snap-bench-01",
                      "inputs": [{"path": case_p, "sha256": sha(case_p)}]},
          "gain": {"style_violations": 0, "preserved_ratio": 1.0,
                   "measured_by": "python3 scripts/figure_tool.py gain baseline_result.json result.json"},
          "unchecked": [], "sources": [case_p], "uncertainty": [], "change_log": []}
result_p = dump("result_good.json", RESULT)

rc, d = run("audit", result_p, "--case", case_p)
add("audit正向:合规交付零误杀(含style/preserve实算对账)",
    rc == 0 and d.get("ok") and d.get("figures_checked") == 2
    and d.get("style_recheck", {}).get("violations") == 0, str(d))

bad = copy.deepcopy(RESULT)
bad.pop("gain")
rc, d = run("audit", dump("r_nofield.json", bad), "--case", case_p)
add("audit变异:缺output_contract字段必命中",
    rc == 1 and any(e["code"] == "CONTRACT_FIELD_MISSING" and e.get("field") == "gain"
                    for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(RESULT)
bad["case_id"] = "other-case"
rc, d = run("audit", dump("r_caseid.json", bad), "--case", case_p)
add("audit变异:case_id不符必命中",
    rc == 1 and any(e["code"] == "CASE_ID_MISMATCH" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(RESULT)
bad["figures"][0]["sha256"] = "0" * 64
rc, d = run("audit", dump("r_hash.json", bad), "--case", case_p)
add("audit变异:图稿SHA256造假必命中",
    rc == 1 and any(e["code"] == "ARTIFACT_HASH_MISMATCH" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(RESULT)
bad["figures"][0]["path"] = fig_rogue
bad["figures"][0]["sha256"] = sha(fig_rogue)  # 哈希是真的，但申报 violations=0 与实算不符
rc, d = run("audit", dump("r_stylelie.json", bad), "--case", case_p)
add("audit变异:申报风格违例数与实算不符必命中",
    rc == 1 and any(e["code"] == "REPORT_RESULT_MISMATCH"
                    and e.get("field") == "style_audit.violations"
                    and e.get("claimed") == 0 and e.get("actual") == 1
                    for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(RESULT)
bad["figures"][0]["path"] = fig_dropped
bad["figures"][0]["sha256"] = sha(fig_dropped)  # 保留内容实际缺 1 条，申报 0
rc, d = run("audit", dump("r_preslie.json", bad), "--case", case_p)
add("audit变异:申报保留缺失数与实算不符必命中",
    rc == 1 and any(e["code"] == "REPORT_RESULT_MISMATCH"
                    and e.get("field") == "preservation.texts_missing"
                    and e.get("claimed") == 0 and e.get("actual") == 1
                    for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(RESULT)
bad["run"].pop("tool_version")
rc, d = run("audit", dump("r_version.json", bad), "--case", case_p)
add("audit变异:缺工具版本字段必命中",
    rc == 1 and any(e["code"] == "VERSION_FIELD_MISSING" and e.get("field") == "run.tool_version"
                    for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(RESULT)
bad["lineage"]["inputs"][0]["sha256"] = "0" * 64
rc, d = run("audit", dump("r_inhash.json", bad), "--case", case_p)
add("audit变异:输入血缘SHA256造假必命中",
    rc == 1 and any(e["code"] == "INPUT_HASH_MISMATCH" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(RESULT)
bad["figures"][0]["path"] = os.path.join(TMP, "no-such-figure.svg")
rc, d = run("audit", dump("r_missing.json", bad), "--case", case_p)
add("audit变异:图稿产物缺失必命中",
    rc == 1 and any(e["code"] == "ARTIFACT_MISSING" for e in d.get("errors", [])), str(d))

# ------------------------------------------------------------------ gain（3）
BASE = copy.deepcopy(RESULT)
BASE["gain"] = {"style_violations": 4, "preserved_ratio": 0.5}
SKILLR = copy.deepcopy(RESULT)
SKILLR["gain"] = {"style_violations": 0, "preserved_ratio": 1.0}
rc, d = run("gain", dump("g_base.json", BASE), dump("g_skill.json", SKILLR))
add("gain正向:同输入对照计算机算增量",
    rc == 0 and d.get("ok") and d.get("fair", {}).get("same_snapshot")
    and d["metrics"]["gain.style_violations"]["delta"] == -4
    and d["result_gain_block"]["measured_by"], str(d))

bad = copy.deepcopy(SKILLR)
bad["lineage"]["snapshot"] = "snap-other"
rc, d = run("gain", dump("g_base2.json", BASE), dump("g_bad.json", bad))
add("gain变异:不同输入快照拒绝比较",
    rc == 1 and d.get("error") == "GAIN_UNFAIR_COMPARISON", str(d))

bad = copy.deepcopy(SKILLR)
bad["case_id"] = "other-case"
rc, d = run("gain", dump("g_base3.json", BASE), dump("g_bad2.json", bad))
add("gain变异:不同case_id拒绝比较",
    rc == 1 and d.get("error") == "GAIN_UNFAIR_COMPARISON", str(d))

# ------------------------------------------------------------------ init（1）
init_dir = os.path.join(TMP, "init-out")
rc, d = run("init", "--out", init_dir)
gen_style = os.path.join(init_dir, "style_config.json")
rc2, d2 = run("style", gen_style, fig_a, fig_b)
add("init正向:生成模板可直接驱动style检查闭环",
    rc == 0 and d.get("ok") and len(d.get("written", [])) == 2
    and rc2 == 0 and d2.get("ok"), str(d) + str(d2))

# ------------------------------------------------------------------ 汇总
ok = sum(1 for _, c, _ in checks if c)
for name, c, detail in checks:
    print(("PASS" if c else "FAIL"), name, ("| " + detail if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
