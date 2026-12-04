#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文字修正与中英双语排版 Skill bench：正向零误杀 + 变异必命中。

全部夹具运行时合成于临时目录（含纯标准库编码的 PNG），仅使用 Python 3 标准库。
用法：python3 bench/bench_run.py
"""
import copy
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "graphics_tool.py")
TMP = tempfile.mkdtemp(prefix="g04-bench-")
checks = []


def run(*args):
    r = subprocess.run([sys.executable, TOOL, *map(str, args)], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:400], "stderr": r.stderr[:400]}


def dump(name, obj):
    path = os.path.join(TMP, name)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    return path


def add(name, condition, detail=""):
    checks.append((name, bool(condition), detail))


def sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


# ------------------------------------------------------------ PNG 合成（标准库）
def png_write(path, w, h, rgb):
    """rgb: bytes/bytearray，长度 w*h*3，写 8-bit RGB、filter 0 的 PNG。"""
    def chunk(ctype, data):
        return (struct.pack(">I", len(data)) + ctype + data
                + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF))
    raw = b"".join(b"\x00" + bytes(rgb[y * w * 3:(y + 1) * w * 3]) for y in range(h))
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n")
        fh.write(chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)))
        fh.write(chunk(b"IDAT", zlib.compress(raw)))
        fh.write(chunk(b"IEND", b""))


W, H = 240, 180
LABEL_BOXES = {"L1": {"x": 5, "y": 5, "w": 110, "h": 32},
               "L2": {"x": 5, "y": 42, "w": 110, "h": 32},
               "L3": {"x": 5, "y": 160, "w": 110, "h": 18}}
PROTECTED = {"x": 120, "y": 40, "w": 90, "h": 100}


def base_pixels():
    px = bytearray([200] * (W * H * 3))
    # 保护图形区：红色“曲线”渐变块（不可改动区）
    for y in range(PROTECTED["y"], PROTECTED["y"] + PROTECTED["h"]):
        for x in range(PROTECTED["x"], PROTECTED["x"] + PROTECTED["w"]):
            off = (y * W + x) * 3
            px[off], px[off + 1], px[off + 2] = 220, (x * 7) % 60, (y * 5) % 60
    # 标签区：深色“旧文字”块
    for box in LABEL_BOXES.values():
        for y in range(box["y"], box["y"] + box["h"]):
            for x in range(box["x"], box["x"] + box["w"]):
                off = (y * W + x) * 3
                px[off], px[off + 1], px[off + 2] = 40, 40, 40
    return px


def edit_labels(px):
    px = bytearray(px)
    for box in LABEL_BOXES.values():
        for y in range(box["y"], box["y"] + box["h"]):
            for x in range(box["x"], box["x"] + box["w"]):
                off = (y * W + x) * 3
                px[off], px[off + 1], px[off + 2] = 255, 250, 240
    return px


orig_png = os.path.join(TMP, "original.png")
good_png = os.path.join(TMP, "edited.png")
png_write(orig_png, W, H, base_pixels())
png_write(good_png, W, H, edit_labels(base_pixels()))
bad_px = edit_labels(base_pixels())
for y in range(60, 100):  # 保护区内改一块：模拟生图模型改坏曲线
    for x in range(150, 190):
        off = (y * W + x) * 3
        bad_px[off], bad_px[off + 1], bad_px[off + 2] = 0, 0, 255
bad_png = os.path.join(TMP, "edited_bad.png")
png_write(bad_png, W, H, bad_px)
small_png = os.path.join(TMP, "small.png")
png_write(small_png, 100, 100, bytearray([128] * (100 * 100 * 3)))

# ------------------------------------------------------------ 案例 spec
SPEC = {
    "case_id": "g04-demo",
    "language_version": "bilingual",
    "canvas": {"width": W, "height": H},
    "font_requirements": {"family": "Arial", "min_pt": 6, "base_pt": 8},
    "labels": [
        {"id": "L1", "locator": "axis.x.title", "role": "label",
         "box": LABEL_BOXES["L1"], "original_text": "Concentraction (mg/L)", "target_ref": "G1"},
        {"id": "L2", "locator": "legend.item[0]", "role": "label",
         "box": LABEL_BOXES["L2"], "original_text": "Tempereture", "target_ref": "G2"},
        {"id": "L3", "locator": "annotation.right", "role": "label", "keep_language": "en",
         "box": LABEL_BOXES["L3"], "original_text": "Presure", "target_ref": "G3"},
    ],
    "glossary": [
        {"id": "G1", "en": "Concentration (mg/L)", "zh": "浓度 (mg/L)"},
        {"id": "G2", "en": "Temperature (°C)", "zh": "温度 (°C)"},
        {"id": "G3", "en": "Pressure (kPa)", "zh": "压力 (kPa)"},
    ],
    "protected_regions": [{"id": "curve1", "box": PROTECTED}],
    "constraints": {"min_font_pt": 6, "max_font_ratio": 2.0},
}
spec_p = dump("spec.json", SPEC)

LAYOUT = {"case_id": "g04-demo", "canvas": {"width": W, "height": H},
          "labels": [{"id": "L1", "role": "label", "box": LABEL_BOXES["L1"],
                      "text": "浓度 (mg/L)\nConcentration (mg/L)", "font_pt": 8},
                     {"id": "L2", "role": "label", "box": LABEL_BOXES["L2"],
                      "text": "温度 (°C)\nTemperature (°C)", "font_pt": 8},
                     {"id": "L3", "role": "label", "box": LABEL_BOXES["L3"],
                      "text": "Pressure (kPa)", "font_pt": 8}],
          "protected_regions": [{"id": "curve1", "box": PROTECTED}],
          "constraints": {"min_font_pt": 6, "max_font_ratio": 2.0}}
layout_p = dump("layout.json", LAYOUT)

# ------------------------------------------------------------ plan / verify
rc, d = run("plan", spec_p)
l1 = next((x for x in d.get("labels", []) if x["id"] == "L1"), {})
l3 = next((x for x in d.get("labels", []) if x["id"] == "L3"), {})
add("plan正向:双语逐字来自对照表且来源可定位",
    rc == 0 and l1.get("replacement_text") == "浓度 (mg/L)\nConcentration (mg/L)"
    and l1.get("source") == "glossary.G1.bilingual", str(d)[:400])
add("plan正向:keep_language=en 在双语案例中保持英文",
    rc == 0 and l3.get("replacement_text") == "Pressure (kPa)" and l3.get("language_forced"), str(d)[:400])

spec_ref_missing = copy.deepcopy(SPEC)
spec_ref_missing["labels"][0]["target_ref"] = "GX"
rc, d = run("plan", dump("spec-ref-missing.json", spec_ref_missing))
add("plan变异:对照表缺条目必阻断并提问",
    rc == 1 and any(b["code"] == "GLOSSARY_REF_MISSING" and b.get("question")
                    for b in d.get("blockers", [])), str(d)[:400])

spec_lang_missing = copy.deepcopy(SPEC)
spec_lang_missing["language_version"] = "zh"
del spec_lang_missing["glossary"][0]["zh"]
rc, d = run("plan", dump("spec-lang-missing.json", spec_lang_missing))
add("plan变异:条目缺所需语言必命中",
    rc == 1 and any(b["code"] == "GLOSSARY_LANGUAGE_MISSING" for b in d.get("blockers", [])), str(d)[:400])

spec_sym = copy.deepcopy(SPEC)
spec_sym["glossary"][1]["en"] = "Temperature x10^3 (degC)"
rc, d = run("plan", dump("spec-sym.json", spec_sym))
l2w = next((x for x in d.get("labels", []) if x["id"] == "L2"), {})
add("plan正向:单位/科学计数法 lint 仅警告不阻断",
    rc == 0 and len(l2w.get("symbol_warnings", [])) >= 1, str(d)[:400])

rc, plan = run("plan", spec_p)
plan_p = dump("plan.json", plan)
rc, d = run("verify", spec_p, plan_p)
add("verify正向:机生成计划复核零误杀", rc == 0 and d.get("ok") and d.get("checked_labels") == 3, str(d)[:400])

bad = copy.deepcopy(plan)
bad["labels"][0]["replacement_text"] = "浓度\nConcentration"  # 删掉单位限定语
rc, d = run("verify", spec_p, dump("plan-drop.json", bad))
add("verify变异:删改科学限定语/单位必命中",
    rc == 1 and any(e["code"] == "REPLACEMENT_NOT_VERBATIM" and e["id"] == "L1"
                    for e in d.get("errors", [])), str(d)[:400])

spec_en = copy.deepcopy(SPEC)
spec_en["language_version"] = "en"
rc, plan_en = run("plan", dump("spec-en.json", spec_en))
bad = copy.deepcopy(plan_en)
bad["labels"][0]["replacement_text"] = "浓度 (mg/L)"  # 应英文却用中文
rc, d = run("verify", dump("spec-en.json", spec_en), dump("plan-zh-in-en.json", bad))
add("verify变异:语言版本违规必命中",
    rc == 1 and any(e["code"] in ("REPLACEMENT_NOT_VERBATIM", "LANGUAGE_VIOLATION")
                    for e in d.get("errors", [])), str(d)[:400])

bad = copy.deepcopy(plan)
bad["labels"][1].pop("source", None)
rc, d = run("verify", spec_p, dump("plan-nosource.json", bad))
add("verify变异:替换文字无来源定位必命中",
    rc == 1 and any(e["code"] == "SOURCE_NOT_TRACEABLE" for e in d.get("errors", [])), str(d)[:400])

bad = copy.deepcopy(plan)
bad["labels"][2]["original_text"] = "Pressure"  # 原文引用造假
rc, d = run("verify", spec_p, dump("plan-orig.json", bad))
add("verify变异:原文引用与案例不符必命中",
    rc == 1 and any(e["code"] == "ORIGINAL_QUOTE_MISMATCH" for e in d.get("errors", [])), str(d)[:400])

bad = copy.deepcopy(plan)
bad["labels"] = bad["labels"][:2]
rc, d = run("verify", spec_p, dump("plan-missing.json", bad))
add("verify变异:漏改标签必命中",
    rc == 1 and any(e["code"] == "LABEL_MISSING" and e["id"] == "L3" for e in d.get("errors", [])), str(d)[:400])

# ------------------------------------------------------------ layout
rc, d = run("layout", layout_p)
add("layout正向:换行/字号/位置合规零误杀",
    rc == 0 and d.get("metrics", {}).get("overlap_count") == 0
    and d["metrics"]["overflow_count"] == 0, str(d)[:400])

lay = copy.deepcopy(LAYOUT)
lay["labels"][1]["box"] = {"x": 10, "y": 10, "w": 110, "h": 32}  # 与 L1 重叠
rc, d = run("layout", dump("layout-overlap.json", lay))
add("layout变异:标签重叠必命中",
    rc == 1 and any(i["code"] == "LABEL_OVERLAP" for i in d.get("issues", [])), str(d)[:400])

lay = copy.deepcopy(LAYOUT)
lay["labels"][0]["box"] = {"x": 130, "y": 50, "w": 110, "h": 32}  # 压到曲线区
rc, d = run("layout", dump("layout-occlusion.json", lay))
add("layout变异:遮挡关键图形必命中并给面积",
    rc == 1 and any(i["code"] == "PROTECTED_OCCLUSION" and i.get("overlap_area", 0) > 0
                    for i in d.get("issues", [])), str(d)[:400])

lay = copy.deepcopy(LAYOUT)
lay["labels"][0]["box"] = {"x": 5, "y": 5, "w": 60, "h": 12}
lay["labels"][0]["text"] = "Concentration of potassium permanganate solution (mg/L)"
rc, d = run("layout", dump("layout-overflow.json", lay))
add("layout变异:长标签溢出必命中并给修复建议",
    rc == 1 and any(i["code"] == "TEXT_OVERFLOW" and i.get("suggestion")
                    for i in d.get("issues", [])), str(d)[:400])

lay = copy.deepcopy(LAYOUT)
lay["labels"][2]["font_pt"] = 4
rc, d = run("layout", dump("layout-smallfont.json", lay))
add("layout变异:字号低于下限必命中",
    rc == 1 and any(i["code"] == "FONT_TOO_SMALL" for i in d.get("issues", [])), str(d)[:400])

lay = copy.deepcopy(LAYOUT)
lay["labels"][0]["font_pt"] = 18
lay["labels"][0]["box"] = {"x": 5, "y": 2, "w": 110, "h": 36}
lay["labels"][0]["text"] = "OK"
rc, d = run("layout", dump("layout-imbalance.json", lay))
add("layout变异:同角色字号失衡必命中",
    rc == 1 and any(i["code"] == "FONT_IMBALANCE" for i in d.get("issues", [])), str(d)[:400])

lay = copy.deepcopy(LAYOUT)
lay["labels"][0]["box"] = {"x": 230, "y": 5, "w": 30, "h": 12}
rc, d = run("layout", dump("layout-outside.json", lay))
add("layout变异:标签盒越出画布必命中",
    rc == 1 and any(i["code"] == "OUT_OF_CANVAS" for i in d.get("issues", [])), str(d)[:400])

lay = copy.deepcopy(LAYOUT)
lay["labels"] = [{"id": "LX", "role": "label", "box": {"x": 5, "y": 5, "w": 40, "h": 24},
                  "text": "Temperature (°C)", "font_pt": 8}]
fixed_p = os.path.join(TMP, "layout-fixed.json")
rc, d = run("layout", dump("layout-fixme.json", lay), "--fix", "--out", fixed_p)
rc2, d2 = run("layout", fixed_p) if os.path.exists(fixed_p) else (9, {})
add("layout正向:--fix 缩字号修复溢出且重检通过",
    rc == 0 and any(c["action"] == "shrink_font" for c in d.get("changes", []))
    and rc2 == 0, str(d)[:400] + str(d2)[:200])

# ------------------------------------------------------------ diff（像素保护）
rc, d = run("diff", orig_png, good_png, "--mask", spec_p, "--ratio", "0.01",
            "--report", os.path.join(TMP, "diff.json"))
add("diff正向:仅标签区改动零误杀",
    rc == 0 and d.get("ok") and d.get("changed_pixel_ratio", 1) <= 0.01, str(d)[:400])
good_ratio = d.get("changed_pixel_ratio", 0.0)

rc, d = run("diff", orig_png, bad_png, "--mask", spec_p, "--ratio", "0.01")
add("diff变异:非目标图形被改必命中并定位到网格",
    rc == 1 and d.get("error_code") == "NON_TARGET_MODIFIED" and d.get("worst_cells"), str(d)[:400])

rc, d = run("diff", orig_png, small_png, "--mask", spec_p)
add("diff变异:画布尺寸被改必命中",
    rc == 1 and d.get("error_code") == "SIZE_MISMATCH", str(d)[:400])

# ------------------------------------------------------------ result.json / schema / audit
input_sha = hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode("utf-8")).hexdigest()
RESULT = {
    "case_id": "g04-demo", "status": "ok", "language_version": "bilingual",
    "labels": [
        {"id": "L1", "original_text": "Concentraction (mg/L)",
         "final_text": "浓度 (mg/L)\nConcentration (mg/L)",
         "source": "glossary.G1.bilingual", "verified": True},
        {"id": "L2", "original_text": "Tempereture",
         "final_text": "温度 (°C)\nTemperature (°C)",
         "source": "glossary.G2.bilingual", "verified": True},
        {"id": "L3", "original_text": "Presure", "final_text": "Pressure (kPa)",
         "source": "glossary.G3.en", "verified": True},
    ],
    "artifacts": [{"path": "edited.png", "sha256": sha256(good_png), "type": "edited_image"}],
    "layout_report": {"overlap_count": 0, "occlusion_count": 0, "overflow_count": 0,
                      "min_font_pt": 8},
    "preservation": {"changed_pixel_ratio": good_ratio, "threshold": 0.01,
                     "original_sha256": sha256(orig_png), "edited_sha256": sha256(good_png)},
    "metrics": {"text_accuracy": 1.0, "language_compliance": 1.0, "layout_issues": 0,
                "non_target_changed_ratio": good_ratio},
    "lineage": {"input_sha256": input_sha},
    "gain": {"baseline": None, "skill": {"text_accuracy": 1.0}, "delta": None,
             "measured_by": None, "note": "未做同预算对照，机检命令见 SKILL.md"},
    "unchecked": [], "change_log": [], "sources": ["case.json"],
}
result_p = dump("result.json", RESULT)

rc, d = run("schema", result_p)
add("schema正向:合规 result 零误杀", rc == 0 and d.get("ok"), str(d)[:400])

bad = copy.deepcopy(RESULT)
bad.pop("gain")
rc, d = run("schema", dump("result-nogain.json", bad))
add("schema变异:缺 gain 对照块必命中",
    rc == 1 and any("gain" in e["field"] for e in d.get("errors", [])), str(d)[:400])

bad = copy.deepcopy(RESULT)
bad["labels"][0].pop("source")
rc, d = run("schema", dump("result-nosource.json", bad))
add("schema变异:标签缺 source 必命中",
    rc == 1 and any("source" in e["field"] for e in d.get("errors", [])), str(d)[:400])

bad = copy.deepcopy(RESULT)
bad["artifacts"][0]["sha256"] = "abc"
rc, d = run("schema", dump("result-badsha.json", bad))
add("schema变异:artifact 哈希格式非法必命中",
    rc == 1 and any("sha256" in e["field"] for e in d.get("errors", [])), str(d)[:400])

audit_args = [result_p, "--spec", spec_p, "--layout", layout_p,
              "--original", orig_png, "--edited", good_png]
rc, d = run("audit", *audit_args)
add("audit正向:全链路闭环(逐字+哈希+layout+像素)零误杀", rc == 0 and d.get("ok"), str(d)[:400])

bad = copy.deepcopy(RESULT)
bad["labels"][0]["final_text"] = "浓度\nConcentration"
rc, d = run("audit", dump("result-final-bad.json", bad), "--spec", spec_p)
add("audit变异:最终文字与对照表不符必命中",
    rc == 1 and any(e["code"] == "FINAL_TEXT_NOT_VERBATIM" for e in d.get("errors", [])), str(d)[:400])

bad = copy.deepcopy(RESULT)
bad["artifacts"][0]["sha256"] = "0" * 64
rc, d = run("audit", dump("result-hash-bad.json", bad), "--spec", spec_p)
add("audit变异:artifact 哈希造假必命中",
    rc == 1 and any(e["code"] == "ARTIFACT_HASH_MISMATCH" for e in d.get("errors", [])), str(d)[:400])

bad = copy.deepcopy(RESULT)
bad["layout_report"]["overlap_count"] = 2
rc, d = run("audit", dump("result-layclaim-bad.json", bad), "--spec", spec_p,
            "--layout", layout_p)
add("audit变异:layout 声明数字与实算不符必命中",
    rc == 1 and any(e["code"] == "LAYOUT_CLAIM_MISMATCH" for e in d.get("errors", [])), str(d)[:400])

bad = copy.deepcopy(RESULT)
bad["preservation"]["changed_pixel_ratio"] = 0.5
rc, d = run("audit", dump("result-pres-bad.json", bad), "--spec", spec_p,
            "--original", orig_png, "--edited", good_png)
add("audit变异:像素保护比率虚报必命中",
    rc == 1 and any(e["code"] == "PRESERVATION_CLAIM_MISMATCH" for e in d.get("errors", [])), str(d)[:400])

bad = copy.deepcopy(RESULT)
bad["language_version"] = "zh"
rc, d = run("audit", dump("result-lang-bad.json", bad), "--spec", spec_p)
add("audit变异:语言版本与案例要求不符必命中",
    rc == 1 and any(e["code"] == "LANGUAGE_VERSION_MISMATCH" for e in d.get("errors", [])), str(d)[:400])

# ------------------------------------------------------------ gain
baseline = copy.deepcopy(RESULT)
baseline["metrics"] = {"text_accuracy": 0.6, "language_compliance": 0.5,
                       "layout_issues": 3, "non_target_changed_ratio": 0.05}
rc, d = run("gain", dump("baseline.json", baseline), result_p)
add("gain正向:同输入同权限对照计算增量",
    rc == 0 and d.get("ok") and d.get("fair", d.get("result_gain_block", {}).get("fair", {})).get("same_input")
    and d["result_gain_block"]["delta"]["text_accuracy"] == 0.4
    and d["result_gain_block"]["measured_by"], str(d)[:400])

bad = copy.deepcopy(RESULT)
bad["lineage"]["input_sha256"] = "f" * 64
rc, d = run("gain", dump("baseline2.json", baseline), dump("result-other-input.json", bad))
add("gain变异:不同输入拒绝比较",
    rc == 1 and d.get("error_code") == "GAIN_UNFAIR_COMPARISON", str(d)[:400])

# ------------------------------------------------------------ 汇总
ok = sum(1 for _, c, _ in checks if c)
for name, condition, detail in checks:
    print(("PASS" if condition else "FAIL"), name, ("| " + detail if not condition else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
