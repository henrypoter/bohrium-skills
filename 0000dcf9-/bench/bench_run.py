#!/usr/bin/env python3
"""局部修改与连续版本保护 Skill 自测：正向零误杀 + 变异必命中；纯标准库。

图片全部由本脚本用 scripts/pnglite.py 现场合成到临时目录，不提交任何二进制
夹具，也不包含组织方正式测试案例答案。
"""
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
TOOL = os.path.join(ROOT, "scripts", "edit_tool.py")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import pnglite  # noqa: E402

TMP = tempfile.mkdtemp(prefix="g03-bench-")
IMG = os.path.join(TMP, "images")
OUT = os.path.join(TMP, "output")
os.makedirs(IMG)
os.makedirs(OUT)
checks = []

W, H = 120, 90
A_BOX = [10, 10, 30, 30]    # round1 颜色：灰 -> 红 #C80000
B_BOX = [60, 10, 30, 30]    # round2 形状：灰 -> 绿（像素级形状差异）
R3_BOX = [25, 25, 30, 30]   # round3 材质：与 A 部分重叠（考重叠豁免）
GRAY, RED, GREEN, BLUE = (120, 120, 120), (200, 0, 0), (0, 160, 0), (0, 0, 200)


def add(name, condition, detail=""):
    checks.append((name, bool(condition), detail))


def run(*args):
    r = subprocess.run([sys.executable, TOOL, *map(str, args)],
                       capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:300], "stderr": r.stderr[:300]}


def dump(name, obj, directory=TMP):
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    return path


def sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def base_canvas():
    rgb = bytearray()
    for y in range(H):
        for x in range(W):
            v = 235 - (x + y) % 12  # 轻微渐变背景，防止“全同色”漏检
            rgb += bytes((v, v, v))
    buf = bytes(rgb)
    for box in (A_BOX, B_BOX, [10, 50, 40, 30]):
        buf = pnglite.fill_rect(buf, W, H, box, GRAY)
    return buf


# ---- 合成版本链图片：v0 原图，v1 改色，v2 改形，v3 改材质（含与 v1 重叠区）
v0 = base_canvas()
v1 = pnglite.fill_rect(v0, W, H, A_BOX, RED)
v2 = pnglite.fill_rect(v1, W, H, B_BOX, GREEN)
v3 = pnglite.fill_rect(v2, W, H, R3_BOX, BLUE)
pnglite.write_png(os.path.join(IMG, "v0.png"), W, H, v0)
pnglite.write_png(os.path.join(IMG, "v1.png"), W, H, v1)
pnglite.write_png(os.path.join(IMG, "v2.png"), W, H, v2)
pnglite.write_png(os.path.join(IMG, "v3.png"), W, H, v3)
for name in ("v1.png", "v2.png", "v3.png"):
    with open(os.path.join(IMG, name), "rb") as src, open(os.path.join(OUT, name), "wb") as dst:
        dst.write(src.read())

# 变异图片
v1_leak = bytearray(v1)
i = (80 * W + 100) * 3
v1_leak[i] = (v1_leak[i] + 90) % 256  # 保护区漏改 1 像素
pnglite.write_png(os.path.join(TMP, "v1_leak.png"), W, H, bytes(v1_leak))
v1_blue = pnglite.fill_rect(v0, W, H, A_BOX, BLUE)
pnglite.write_png(os.path.join(TMP, "v1_blue.png"), W, H, v1_blue)
pnglite.write_png(os.path.join(TMP, "small.png"), 100, 80,
                  bytes(100 * 80 * 3))
v3_lost = pnglite.fill_rect(v2, W, H, A_BOX, GRAY)  # round1 已确认红色被回退
v3_lost = pnglite.fill_rect(v3_lost, W, H, R3_BOX, BLUE)
LOST_DIR = os.path.join(TMP, "lost")
os.makedirs(LOST_DIR)
for name, data in (("v0.png", v0), ("v1.png", v1), ("v2.png", v2)):
    pnglite.write_png(os.path.join(LOST_DIR, name), W, H, data)
pnglite.write_png(os.path.join(LOST_DIR, "v3.png"), W, H, v3_lost)

# ---- 案例与计划
CASE = {
    "case_id": "G03-bench-demo",
    "images": [{"version": "v0", "path": "v0.png"}],
    "rounds": [
        {"round": 1, "base_version": "v0", "target": "左上角方块",
         "modification": "将左上角灰色方块改为红色（#C80000），其余内容保持不变",
         "protection": "除左上角方块外的全部区域",
         "edit_type": "color", "region": A_BOX, "expect_color": "#C80000"},
        {"round": 2, "base_version": "v1", "target": "右上角方块",
         "modification": "将右上角方块改为三角形（形状修改），其余区域保持原样",
         "protection": "左上角红色方块及背景",
         "edit_type": "shape", "region": B_BOX},
        {"round": 3, "base_version": "v2", "target": "中部叠加区域",
         "modification": "将中部叠加区域改为金属质感（材质修改）",
         "protection": "未被覆盖的其余区域",
         "edit_type": "material", "region": R3_BOX},
    ],
    "output_contract": {"required_fields": ["case_id", "status", "rounds", "edit_log",
                                            "artifacts", "gain"]},
}
case_path = dump("case.json", CASE)

PLAN = {
    "plan_version": "g03-plan-v1",
    "case_id": CASE["case_id"],
    "rounds": [
        {"round": 1, "base_version": "v0", "output": "v1.png", "edit_type": "color",
         "region": A_BOX, "expect_color": "#C80000", "confirmed": True,
         "directive_quote": "将左上角灰色方块改为红色（#C80000）",
         "target_quote": "左上角方块", "protection_quote": "除左上角方块外的全部区域"},
        {"round": 2, "base_version": "v1", "output": "v2.png", "edit_type": "shape",
         "region": B_BOX, "confirmed": True,
         "directive_quote": "将右上角方块改为三角形（形状修改）",
         "target_quote": "右上角方块", "protection_quote": "左上角红色方块及背景"},
        {"round": 3, "base_version": "v2", "output": "v3.png", "edit_type": "material",
         "region": R3_BOX, "confirmed": True,
         "directive_quote": "将中部叠加区域改为金属质感（材质修改）",
         "target_quote": "中部叠加区域", "protection_quote": "未被覆盖的其余区域"},
    ],
}
plan_path = dump("edit_plan.json", PLAN)

# ---- diff：正向零误杀
rc, d = run("diff", os.path.join(IMG, "v0.png"), os.path.join(IMG, "v1.png"),
            "--region", *A_BOX, "--expect-color", "#C80000")
add("diff正向:颜色修改达标且保护区零漂移", rc == 0 and d.get("changed_in_region") == 900
    and d.get("changed_outside_region") == 0, str(d))
rc, d = run("diff", os.path.join(IMG, "v1.png"), os.path.join(IMG, "v2.png"),
            "--region", *B_BOX)
add("diff正向:形状/材质类（无目标色）只查真改+保护", rc == 0
    and d.get("change_ratio") == 1.0, str(d))

# ---- diff：变异必命中
rc, d = run("diff", os.path.join(IMG, "v0.png"), os.path.join(TMP, "v1_leak.png"),
            "--region", *A_BOX)
add("diff变异:保护区漂移必命中", rc == 1 and d.get("error_code") == "PROTECTED_REGION_CHANGED"
    and d.get("leak_samples"), str(d))
rc, d = run("diff", os.path.join(IMG, "v0.png"), os.path.join(IMG, "v0.png"),
            "--region", *A_BOX)
add("diff变异:未落实修改必命中", rc == 1 and d.get("error_code") == "EDIT_NOT_APPLIED", str(d))
rc, d = run("diff", os.path.join(IMG, "v0.png"), os.path.join(TMP, "v1_blue.png"),
            "--region", *A_BOX, "--expect-color", "#C80000")
add("diff变异:目标色不达标必命中", rc == 1 and d.get("error_code") == "COLOR_TARGET_MISS", str(d))
rc, d = run("diff", os.path.join(IMG, "v0.png"), os.path.join(TMP, "small.png"),
            "--region", *A_BOX)
add("diff变异:尺寸漂移必命中", rc == 1 and d.get("error_code") == "SIZE_MISMATCH", str(d))

# ---- plan：正向 + 变异
rc, d = run("plan", case_path, plan_path, "--image-dir", IMG, "--asset-root", TMP)
add("plan正向:逐字引文/底图/类型/区域零误杀", rc == 0 and d.get("rounds") == 3, str(d))
bad = copy.deepcopy(PLAN)
bad["rounds"][0]["directive_quote"] = "把方块改成蓝色"
rc, d = run("plan", case_path, dump("p-quote.json", bad))
add("plan变异:引文非逐字必命中", rc == 1 and d.get("error_code") == "QUOTE_NOT_VERBATIM", str(d))
bad = copy.deepcopy(PLAN)
bad["rounds"][1]["edit_type"] = "text_layout"
rc, d = run("plan", case_path, dump("p-scope.json", bad))
add("plan变异:G04文字排版越界必命中", rc == 1 and d.get("error_code") == "EDIT_TYPE_OUT_OF_SCOPE", str(d))
bad = copy.deepcopy(PLAN)
bad["rounds"][2]["edit_type"] = "replace"
bad["rounds"][2]["replacement_asset"] = "metal_texture.png"
rc, d = run("plan", case_path, dump("p-asset.json", bad), "--asset-root", TMP)
add("plan变异:替换素材缺失必命中", rc == 1 and d.get("error_code") == "MATERIAL_FILE_MISSING", str(d))
bad = copy.deepcopy(PLAN)
bad["rounds"][0]["region"] = [200, 200, 30, 30]
rc, d = run("plan", case_path, dump("p-bounds.json", bad), "--image-dir", IMG)
add("plan变异:编辑区域越界必命中", rc == 1 and d.get("error_code") == "REGION_OUT_OF_BOUNDS", str(d))

# ---- chain：正向 + 变异
chain_plan = copy.deepcopy(PLAN)
for pr in chain_plan["rounds"]:
    pr["output_sha256"] = sha256(os.path.join(IMG, pr["output"]))
    base = "v0.png" if pr["base_version"] == "v0" else "%s.png" % pr["base_version"]
    pr["base_sha256"] = sha256(os.path.join(IMG, base))
chain_path = dump("edit_plan_chain.json", chain_plan)
rc, d = run("chain", case_path, chain_path, "--image-dir", IMG)
add("chain正向:版本链+哈希+已确认修改继承(含重叠豁免)", rc == 0
    and d.get("inheritance_checks") == 3, str(d))
bad = copy.deepcopy(chain_plan)
bad["rounds"][1]["base_version"] = "v0"
rc, d = run("chain", case_path, dump("c-base.json", bad), "--image-dir", IMG)
add("chain变异:选错底图必命中", rc == 1 and d.get("error_code") == "WRONG_BASE_VERSION", str(d))
bad = copy.deepcopy(chain_plan)
bad["rounds"][2]["output"] = "v9.png"
rc, d = run("chain", case_path, dump("c-missing.json", bad), "--image-dir", IMG)
add("chain变异:版本文件缺失必命中", rc == 1 and d.get("error_code") == "VERSION_FILE_MISSING", str(d))
bad = copy.deepcopy(chain_plan)
bad["rounds"][0]["output_sha256"] = "0" * 64
rc, d = run("chain", case_path, dump("c-hash.json", bad), "--image-dir", IMG)
add("chain变异:版本哈希造假必命中", rc == 1 and d.get("error_code") == "HASH_MISMATCH", str(d))
rc, d = run("chain", case_path, plan_path, "--image-dir", LOST_DIR)  # 无记录哈希，直达继承检查
add("chain变异:已确认修改被回退必命中", rc == 1 and d.get("error_code") == "CONFIRMED_EDIT_LOST"
    and d.get("lost_round") == 1, str(d))

# ---- 交付物：修改记录 + result.json
log_text = """# 修改记录（bench 合成示例）
## round-1
底图 v0 -> v1.png；修改：将左上角灰色方块改为红色（#C80000）；diff 真算通过。
## round-2
底图 v1 -> v2.png；修改：将右上角方块改为三角形（形状修改）；继承 round-1。
## round-3
底图 v2 -> v3.png；修改：将中部叠加区域改为金属质感（材质修改）；继承 round-1/2。
"""
log_path = os.path.join(OUT, "edit_log.md")
with open(log_path, "w", encoding="utf-8") as fh:
    fh.write(log_text)


def good_result():
    rounds = []
    for pr in PLAN["rounds"]:
        rounds.append({
            "round": pr["round"], "base_version": pr["base_version"],
            "output": pr["output"], "sha256": sha256(os.path.join(OUT, pr["output"])),
            "directive_quote": pr["directive_quote"],
            "checks": {"diff": {"ok": True, "changed_outside_region": 0},
                       "inherited": True},
            "before_after": "edit_log.md#round-%d" % pr["round"]})
    return {
        "case_id": CASE["case_id"], "status": "ok", "rounds": rounds,
        "edit_log": "edit_log.md",
        "artifacts": [{"path": n, "sha256": sha256(os.path.join(OUT, n)),
                       "type": "edited_image"} for n in ("v1.png", "v2.png", "v3.png")]
                      + [{"path": "edit_log.md", "sha256": sha256(log_path), "type": "edit_log"}],
        "lineage": {"inputs": [{"path": "v0.png", "sha256": sha256(os.path.join(IMG, "v0.png"))}]},
        "gain": {"rounds_diff_passed": None, "protected_violation_pixels": None,
                 "measured_by": "python3 scripts/edit_tool.py gain baseline_result.json result.json"},
        "unchecked": [], "sources": ["case.json"], "change_log": []}


result_path = dump("result.json", good_result(), OUT)
rc, d = run("audit", result_path, "--case", case_path, "--plan", plan_path, "--dir", OUT)
add("audit正向:字段/哈希/引文/真算/记录零误杀", rc == 0 and d.get("rounds") == 3, str(d))
bad = good_result()
bad["artifacts"][0]["sha256"] = "0" * 64
rc, d = run("audit", dump("a-hash.json", bad, OUT), "--case", case_path, "--plan", plan_path, "--dir", OUT)
add("audit变异:产物哈希造假必命中", rc == 1 and any(
    e["code"] == "ARTIFACT_HASH_MISMATCH" for e in d.get("errors", [])), str(d))
bad = good_result()
bad["rounds"][1]["directive_quote"] = "改一下形状"
rc, d = run("audit", dump("a-quote.json", bad, OUT), "--case", case_path, "--plan", plan_path, "--dir", OUT)
add("audit变异:交付引文非逐字必命中", rc == 1 and any(
    e["code"] == "QUOTE_NOT_VERBATIM" for e in d.get("errors", [])), str(d))
bad = good_result()
bad.pop("gain")
rc, d = run("audit", dump("a-field.json", bad, OUT), "--case", case_path, "--plan", plan_path, "--dir", OUT)
add("audit变异:缺gain字段必命中", rc == 1 and any(
    e["code"] == "FIELD_MISSING" for e in d.get("errors", [])), str(d))
bad = good_result()
bad_log = os.path.join(OUT, "edit_log_short.md")
with open(bad_log, "w", encoding="utf-8") as fh:
    fh.write(log_text.split("## round-3")[0])
bad["edit_log"] = "edit_log_short.md"
bad["artifacts"] = [a for a in bad["artifacts"] if a["type"] == "edited_image"]
rc, d = run("audit", dump("a-log.json", bad, OUT), "--case", case_path, "--plan", plan_path, "--dir", OUT)
add("audit变异:修改记录缺轮次小节必命中", rc == 1 and any(
    e["code"] == "LOG_SECTION_MISSING" for e in d.get("errors", [])), str(d))

# ---- gain：同输入同权限对照
baseline = good_result()
baseline["rounds"][2]["checks"]["diff"]["ok"] = False
baseline["rounds"][1]["checks"]["diff"]["changed_outside_region"] = 15
baseline["unchecked"] = ["round3 diff 未通过"]
rc, d = run("gain", dump("baseline_result.json", baseline), result_path)
add("gain正向:同输入对照计算机检增量", rc == 0 and d.get("fair", {}).get("same_input_hashes")
    and d["metrics"]["delta"]["rounds_diff_passed"] == 1
    and d["metrics"]["delta"]["protected_violation_pixels"] == -15
    and d["result_gain_block"]["measured_by"], str(d))
unfair = copy.deepcopy(baseline)
unfair["lineage"]["inputs"][0]["sha256"] = "f" * 64
rc, d = run("gain", dump("unfair.json", unfair), result_path)
add("gain变异:不同输入拒绝比较", rc == 1 and d.get("error_code") == "GAIN_UNFAIR_COMPARISON", str(d))

ok = sum(1 for _, condition, _ in checks if condition)
for name, condition, detail in checks:
    print(("PASS" if condition else "FAIL"), name, ("| " + detail if not condition else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
