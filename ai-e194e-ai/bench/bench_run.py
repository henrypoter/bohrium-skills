#!/usr/bin/env python3
"""bench_run.py — 保真改写 Skill 自测：正向零误杀 + 变异必命中（纯标准库）。

闭环：make_demo_docx 生成合成案例 docx → docx_extract 抽取编号高亮目标 →
构造正向输出（含 keep 例外、删除登记路径）→ fidelity_check 全量机检。
正向样本必须 0 fail（零误杀）；每个变异样本必须触发指定 fail 检查（必命中）。

运行：python3 bench/bench_run.py   （在 submission/ 任意位置均可）
退出码：0 全绿；1 有未通过项。
"""
import copy
import json
import os
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True  # 不在提交包内生成 __pycache__/.pyc

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import make_demo_docx  # noqa: E402

EXTRACT = os.path.join(SCRIPTS, "docx_extract.py")
CHECK = os.path.join(SCRIPTS, "fidelity_check.py")
GAIN = os.path.join(SCRIPTS, "gain.py")
CONFIG = os.path.join(ROOT, "config", "case_config.json")

TMP = tempfile.mkdtemp(prefix="fidelity_bench_")
RESULTS = []


def add(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))


def run(*args):
    r = subprocess.run([sys.executable, *args], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": (r.stdout + r.stderr)[:200]}


def dump(name, obj):
    p = os.path.join(TMP, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    return p


def fail_checks(report_path):
    rep = json.load(open(report_path, encoding="utf-8"))
    return [i["check"] for i in rep["issues"] if i["level"] == "fail"]


# ---------------------------------------------------------- 1. 造案例并抽取
paras = make_demo_docx.DEMO_PARAGRAPHS
P = ["".join(t for t, _ in runs) for runs in paras]  # 各段全文
DOCX = os.path.join(TMP, "demo.docx")
make_demo_docx.write_docx(DOCX, paras)
EXT = os.path.join(TMP, "demo_extracted.json")
rc, d = run(EXTRACT, DOCX, "--out", EXT)
ext = json.load(open(EXT, encoding="utf-8"))
add("抽取:docx闭环解析",
    rc == 0 and ext.get("target_ids") == ["E01", "E02", "E03"]
    and ext["targets"]["E02"]["highlighted_spans"]
    and "65%" in ext["targets"]["E02"]["highlighted_spans"][0]
    and ext["targets"]["E01"]["paragraph_index"] == 2
    and ext["targets"]["E03"]["paragraph_index"] == 5
    and set(ext["unnumbered_paragraphs"]) == {0, 1, 4}
    and len(ext.get("docx_sha256", "")) == 64,
    str(d)[:160])

SHA = ext["docx_sha256"]

# ---------------------------------------------------------- 2. 正向输出
GOOD = {
    "case_id": "DEMO",
    "result": {"rewrites": [
        {"target_id": "E01", "action": "keep",
         "keep_reason": "该段已直接交代技术路线与未开展状态，信息清楚，"
                        "按保留例外原样保留。",
         "replacement": P[2],
         "evidence": {"source_paragraph_index": 2, "quoted_original": P[2]},
         "checklist": {
             "facts_preserved": ["3 个风场", "12 台风机", "85% 目标检出率",
                                 "GB/T 29544"],
             "citations_preserved": [], "open_items": [], "risk_flags": []}},
        {"target_id": "E02", "action": "rewrite",
         "replacement": "已有研究表明，图像识别将叶片裂纹检出率从 65% 提升至 "
                        "78%（张明等，2021），另见 [3]；本方案引入红外通道，"
                        "预期可进一步提高稳定性，该推断尚待实验验证。",
         "evidence": {"source_paragraph_index": 3,
                      "quoted_original": "已有研究表明，图像识别可将叶片裂纹"
                                         "检出率从 65% 提升至 78%（张明等，2021）"},
         "checklist": {
             "facts_preserved": ["65%", "78%", "红外通道"],
             "citations_preserved": ["（张明等，2021）", "[3]"],
             "open_items": [], "risk_flags": []}},
        {"target_id": "E03", "action": "rewrite",
         "replacement": "验收条件尚未冻结：连续 30 天试运行且误报率低于 2%，"
                        "方可进入下一阶段；阶段顺序不可调整。",
         "evidence": {"source_paragraph_index": 5,
                      "quoted_original": "连续 30 天试运行且误报率低于 2% "
                                         "方可进入下一阶段"},
         "checklist": {
             "facts_preserved": ["30 天", "2%", "阶段顺序不可调整"],
             "citations_preserved": [], "open_items": [],
             "risk_flags": ["误报率阈值为待冻结值，改写未改变其状态"]}},
    ]},
    "evidence": [{"type": "docx_extract", "path": EXT, "docx_sha256": SHA}],
    "status": "success",
    "uncertainties": ["DEMO 为合成示例案例，非正式固定案例。"],
    "run_meta": {"model": "bench-synthetic", "time_seconds": 60, "requests": 4},
}


def check_output(obj, tag):
    op = dump(tag + ".json", obj)
    rp = os.path.join(TMP, tag + "_report.json")
    rc, d = run(CHECK, "check", "--extract", EXT, "--output", op,
                "--report", rp, "--config", CONFIG)
    return rc, d, rp


rc, d, rp = check_output(GOOD, "good")
add("正向:保真改写全绿（keep例外+改写）", rc == 0 and d.get("ok"), str(d)[:160])

# 正向：独有数字被删但已登记 open_items（压缩路径，warn 不算 fail）
v = copy.deepcopy(GOOD)
v["result"]["rewrites"][1]["replacement"] = (
    "已有研究表明，图像识别可将叶片裂纹检出率提升至 78%（张明等，2021），"
    "另见 [3]；本方案引入红外通道，预期可进一步提高稳定性，该推断尚待实验验证。")
v["result"]["rewrites"][1]["checklist"]["open_items"] = [
    "原段独有数字 65%（提升前基线）在压缩中删除，待复核确认"]
rc, d, rp2 = check_output(v, "good_compress")
rep2 = json.load(open(rp2, encoding="utf-8"))
add("正向:独有数字删除已登记→warn不fail",
    rc == 0 and d.get("ok")
    and any(i["check"] == "dropped_number_listed" for i in rep2["issues"]),
    str(d)[:160])

# 正向：schema 子命令
rc, d = run(CHECK, "schema", dump("good_schema.json", GOOD))
add("正向:schema子命令通过", rc == 0 and d.get("ok"), str(d)[:160])

# 正向：gain 对照（同输入同权限两次真实运行的合成记录 → 可复算）
bdir = os.path.join(TMP, "base_run"); sdir = os.path.join(TMP, "skill_run")
os.makedirs(bdir); os.makedirs(sdir)
json.dump({"case_id": "DEMO", "run_meta": {"time_seconds": 120}},
          open(os.path.join(bdir, "result.json"), "w", encoding="utf-8"))
json.dump({"summary": {"fail": 2, "warn": 3}},
          open(os.path.join(bdir, "fidelity_report.json"), "w", encoding="utf-8"))
json.dump({"case_id": "DEMO", "run_meta": {"time_seconds": 90}},
          open(os.path.join(sdir, "result.json"), "w", encoding="utf-8"))
json.dump({"summary": {"fail": 0, "warn": 1}},
          open(os.path.join(sdir, "fidelity_report.json"), "w", encoding="utf-8"))
GAINJ = os.path.join(TMP, "gain.json")
rc, d = run(GAIN, "compare", "--baseline", bdir, "--skill", sdir,
            "--out", GAINJ)
gain = json.load(open(GAINJ, encoding="utf-8")) if rc == 0 else {}
good_gain = copy.deepcopy(GOOD)
good_gain["gain"] = gain
rc2, d2 = run(GAIN, "verify", dump("good_gain.json", good_gain))
add("正向:gain对照块计算+校验",
    rc == 0 and gain.get("delta", {}).get("check_fails") == 2
    and gain.get("delta", {}).get("time_seconds") == 30
    and rc2 == 0 and d2.get("ok"),
    (str(d) + str(d2))[:160])

# 正向：提交包合法性（文件类型/数量/大小/无符号链接）
ALLOWED = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex",
           ".py", ".sh", ".js", ".html", ".css", ".svg"}
bad_files, n_files, total = [], 0, 0
for dp, _, fns in os.walk(ROOT):
    if "__pycache__" in dp.split(os.sep):
        continue  # 运行期缓存，不属于提交包
    for fn in fns:
        fp = os.path.join(dp, fn)
        n_files += 1
        total += os.path.getsize(fp)
        ext = os.path.splitext(fn)[1].lower()
        if os.path.islink(fp) or (ext not in ALLOWED and fn != "LICENSE"):
            bad_files.append(fp)
add("正向:提交包文件类型合法",
    not bad_files and n_files <= 50 and total <= 2 * 1024 * 1024,
    "files=%d bytes=%d bad=%s" % (n_files, total, bad_files[:3]))


# ---------------------------------------------------------- 3. 变异必命中
def mut(name, edit, expect):
    v = copy.deepcopy(GOOD)
    edit(v)
    rc, d, rp = check_output(v, "mut_" + name)
    got = set(fail_checks(rp))
    ok = rc == 1 and all(e in got for e in expect)
    add("变异:%s→%s" % (name, "/".join(expect)), ok,
        "got=%s" % sorted(got)[:6])


def rw(v, i):
    return v["result"]["rewrites"][i]


mut("M1新增数字", lambda v: rw(v, 1).__setitem__(
    "replacement", rw(v, 1)["replacement"] + "，准确率可达 90%"),
    ["number_added"])

mut("M2篡改数字", lambda v: rw(v, 1).__setitem__(
    "replacement", rw(v, 1)["replacement"].replace("78%", "79%")),
    ["number_added", "dropped_number_unlisted"])

mut("M3丢失引文", lambda v: rw(v, 1).__setitem__(
    "replacement", rw(v, 1)["replacement"].replace("（张明等，2021）", "")),
    ["citation_missing"])

mut("M4编造引文", lambda v: rw(v, 1).__setitem__(
    "replacement", rw(v, 1)["replacement"] + "(Li, 2022)"),
    ["citation_added"])

mut("M5计划写成已完成", lambda v: rw(v, 2).__setitem__(
    "replacement", "验收条件已冻结：连续 30 天试运行且误报率低于 2%，已验证可行。"),
    ["claim_strength_introduced", "status_marker_dropped"])

mut("M6有限扩大为普遍", lambda v: rw(v, 1).__setitem__(
    "replacement", rw(v, 1)["replacement"] + "，该方法普遍适用于所有机型"),
    ["universal_claim_introduced"])

mut("M7拔高强论断", lambda v: rw(v, 1).__setitem__(
    "replacement", rw(v, 1)["replacement"] + "，显著优于人工巡检"),
    ["claim_strength_introduced", "comparative_introduced"])

mut("M8缺编号段", lambda v: v["result"]["rewrites"].pop(2),
    ["missing_target"])

mut("M9越界编号", lambda v: v["result"]["rewrites"].append(
    dict(copy.deepcopy(v["result"]["rewrites"][0]), target_id="E09")),
    ["unknown_target"])

mut("M10引文不逐字", lambda v: rw(v, 1)["evidence"].__setitem__(
    "quoted_original", "图像识别可将叶片裂纹检出率从 65% 提升到 78%"),
    ["quote_not_in_source"])

mut("M11引文落在未编号段", lambda v: rw(v, 1)["evidence"].__setitem__(
    "quoted_original", "本报告由项目组编写，供内部评审使用。"),
    ["scope_violation"])

mut("M12删独有数字不登记", lambda v: rw(v, 1).__setitem__(
    "replacement", "已有研究表明，图像识别可将叶片裂纹检出率提升至 78%"
                   "（张明等，2021），另见 [3]；本方案引入红外通道，"
                   "预期可进一步提高稳定性，该推断尚待实验验证。"),
    ["dropped_number_unlisted"])

mut("M13缺统一外层字段", lambda v: v.pop("uncertainties"),
    ["schema_missing_field"])

mut("M14核对表缺字段", lambda v: rw(v, 1)["checklist"].pop("open_items"),
    ["checklist_schema"])

mut("M15锁定段被改", lambda v: rw(v, 2).__setitem__(
    "replacement", rw(v, 2)["replacement"].replace("阶段顺序不可调整",
                                                   "阶段顺序可协商调整")),
    ["locked_span_modified"])

mut("M16状态取值非法", lambda v: v.__setitem__("status", "done"),
    ["status_invalid"])

mut("M17新增比较词", lambda v: (rw(v, 0).__setitem__("action", "rewrite"),
                                rw(v, 0).__setitem__(
    "replacement", rw(v, 0)["replacement"] + "，成本低于人工巡检方案")),
    ["comparative_introduced"])

# 变异：gain delta 被篡改（不可复算必被抓）
tg = copy.deepcopy(good_gain)
tg["gain"]["delta"]["check_fails"] = 99
rc, d = run(GAIN, "verify", dump("bad_gain.json", tg))
add("变异:M18gain篡改→不可复算被抓", rc == 1 and not d.get("ok"), str(d)[:160])

# 变异：无编号目标 docx 抽取必须报错而不是编造
nodocx = os.path.join(TMP, "notarget.docx")
make_demo_docx.write_docx(nodocx, [[("普通段落，没有任何编号。", False)]])
rc, d = run(EXTRACT, nodocx, "--out", os.path.join(TMP, "nt.json"))
add("变异:M19无编号目标→如实报错", rc == 2 and "no_numbered_targets" in
    str(d), str(d)[:160])

# ---------------------------------------------------------- 汇总
fails = [r for r in RESULTS if not r[1]]
for name, ok, detail in RESULTS:
    print("%s %s  %s" % ("PASS" if ok else "FAIL", name,
                         "" if ok else detail))
print("=" * 60)
print("BENCH: %d/%d 通过（正向零误杀 + 变异必命中）"
      % (len(RESULTS) - len(fails), len(RESULTS)))
sys.exit(1 if fails else 0)
