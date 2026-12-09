#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py — slide-maker deckkit 引擎黑盒回归（纯标准库，独立可跑）。

覆盖 12 命令，每命令：
  * 正向零误杀：exit 0 / status=pass / violations 为空
  * 变异必命中：exit 1 / status=violation / 必中码 ⊆ violations
  * 鲁棒性：缺文件 / 坏 JSON → exit 2 + status=error + stderr 无 Traceback
    （spec 用未知模板名探测，selftest 无输入项，改为冒烟数断言）

所有夹具在 tempfile.TemporaryDirectory 内现造，不依赖产品 samples/。
引擎只经 subprocess 调用（黑盒），绝不 import lib。

用法：python3 bench/bench_run.py ；结束打印 PASS x/y 并以 0/1 退出。
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DECKKIT = os.path.normpath(os.path.join(HERE, "..", "scripts", "deckkit.py"))

RESULTS = []  # [(name, ok, detail)]


# ---------------------------------------------------------------- 基础工具

def record(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print("%s %s %s" % ("PASS" if ok else "FAIL", name,
                        ("- " + detail) if detail else ""))


def run_engine(args, cwd=None):
    """黑盒调引擎：返回 (exit_code, envelope_or_None, stderr)。"""
    p = subprocess.run([sys.executable, DECKKIT] + list(args),
                       capture_output=True, text=True, cwd=cwd)
    env = None
    try:
        env = json.loads(p.stdout)
    except ValueError:
        pass
    return p.returncode, env, p.stderr


def no_traceback(stderr):
    return "Traceback" not in stderr and "traceback" not in stderr


def check_positive(name, args, cwd=None):
    code, env, err = run_engine(args, cwd)
    ok = (code == 0 and env is not None and env.get("status") == "pass"
          and not env.get("violations") and no_traceback(err))
    detail = "" if ok else "exit=%r status=%r viol=%r stderr=%r" % (
        code, env and env.get("status"),
        env and [v.get("code") for v in env.get("violations", [])], err[:120])
    record(name, ok, detail)
    return env


def check_mutation(name, args, expect_codes, cwd=None):
    code, env, err = run_engine(args, cwd)
    got = {v.get("code") for v in (env or {}).get("violations", [])}
    missing = set(expect_codes) - got
    ok = (code == 1 and env is not None
          and env.get("status") == "violation" and not missing
          and no_traceback(err))
    detail = "" if ok else "exit=%r status=%r missing=%r got=%r stderr=%r" % (
        code, env and env.get("status"), sorted(missing), sorted(got), err[:120])
    record(name, ok, detail)
    return env


def check_error(name, args, expect_code=None, cwd=None):
    code, env, err = run_engine(args, cwd)
    ecode = ((env or {}).get("metrics", {}).get("error", {}) or {}).get("code")
    ok = (code == 2 and env is not None and env.get("status") == "error"
          and (expect_code is None or ecode == expect_code)
          and no_traceback(err))
    detail = "" if ok else "exit=%r status=%r error_code=%r stderr=%r" % (
        code, env and env.get("status"), ecode, err[:120])
    record(name, ok, detail)
    return env


def wjson(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    return path


def wtext(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


# ---------------------------------------------------------------- 夹具

PAPER = (
    "光催化分解水制氢研究（bench 夹具）\n\n摘要\n本文制备 Pt/CZS 固溶体，"
    "产氢速率 420 µmol·h⁻¹·g⁻¹（Fig. 1），AQY 按式(1)计算为 26.8%，"
    "对比数据见 Table 1。\n1 引言\n固溶体能带可调。\n2 方法\n水热 180 °C，"
    "式(1)：AQY = 2N_H2/N_photon。\n3 结果\nFig. 1 产氢速率，Table 1 文献对比。\n"
    "参考文献\n[1] Nature, 1972.\n"
)

THEME = {"layouts": ["title", "content", "section"],
         "font_scale": {"title": [28, 44], "body": [14, 24]},
         "palette": ["#1F4E79", "#C00000"], "max_title_chars": 60,
         "footer_required": True}


def slide(i, role, title, claim, bullets, refs=None, figures=None, notes=None,
          transition="下一页", layout="content", page=None, fonts=None):
    return {
        "id": "s%d" % i, "role": role, "title": title, "claim": claim,
        "bullets": [{"text": b, "level": 1} for b in bullets],
        "refs": refs or [], "notes": notes or ("讲解备注：%s 页补充说明，不复述页面文字。" % title),
        "transition": transition, "layout": layout,
        "page_number": i if page is None else page, "title_y": 30.0,
        "footer": "答辩 · 第%d页" % (i if page is None else page),
        "fonts": fonts or {"title": 32, "body": 18},
        "figures": figures or [],
    }


def good_deck():
    return {"slides": [
        slide(1, "problem", "研究问题：可见光制氢瓶颈",
              "固溶体载流子复合快，产氢活性不足",
              ["太阳能制氢是清洁能源关键路径", "CdS 光腐蚀、ZnS 带隙过宽"]),
        slide(2, "method", "方法：两步制备",
              "水热合成固溶体后光沉积 Pt",
              ["水热 180 度 12 小时得固溶体", "光沉积 Pt 助催化剂", "产氢按式(1)算量子效率"],
              refs=[{"kind": "equation", "id": "式(1)", "locator": "论文 2 节",
                     "caption": "AQY 计算式", "redrawn": False}]),
        slide(3, "evidence", "证据：活性提升",
              "产氢速率提升 3.5 倍",
              ["产氢速率 420 µmol·h⁻¹·g⁻¹ 见 Fig. 1", "循环 20 小时保持 92%"],
              refs=[{"kind": "figure", "id": "Fig. 1", "locator": "论文 3 节 p.4",
                     "caption": "产氢速率对比 420 µmol·h⁻¹·g⁻¹",
                     "unit": "µmol·h⁻¹·g⁻¹", "redrawn": False}],
              figures=[{"id": "Fig. 1", "orig_w": 800, "orig_h": 600,
                        "disp_w": 400, "disp_h": 300, "aspect_lock": True}]),
        slide(4, "conclusion", "结论：高效稳定制氢",
              "Pt 电子陷阱策略实现 420 µmol·h⁻¹·g⁻¹ 稳定产氢",
              ["速率提升 3.5 倍", "AQY 26.8%", "20 小时稳定"],
              transition=""),
    ]}


def good_versions():
    return {"versions": [
        {"version": 1, "changelog": {"what": "初稿", "why": "首版"},
         "rollback_to": None, "diff_summary": "首版"},
        {"version": 2, "changelog": {"what": "拆证据页", "why": "密度过高"},
         "rollback_to": 1, "diff_summary": "s3 拆两页"},
        {"version": 3, "changelog": {"what": "统一字号", "why": "预答辩反馈"},
         "rollback_to": 2, "diff_summary": "正文统一 18pt"},
    ]}


def make_result(td, art_path, art_hash, violations=0):
    return {
        "status": "pass",
        "artifacts": {"storyline": {"path": os.path.basename(art_path),
                                    "sha256": art_hash}},
        "metrics": {"five_points": {
            "storyline_complete": {"evidence": os.path.basename(art_path)},
            "density_controlled": {"evidence": os.path.basename(art_path)},
            "evidence_retained": {"evidence": os.path.basename(art_path)},
            "version_comparable": {"evidence": os.path.basename(art_path)},
            "layout_consistent": {"evidence": os.path.basename(art_path)}},
            "slides_checked": 4, "violations_total": violations,
            "external_verified": None},
        "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                "python_version": "3.x", "model": "bench-fixture",
                "permissions": "sandbox", "budget": "12-commands"},
        "lineage": {"case_id": "bench-case",
                    "inputs": [{"path": "deck.json",
                                "sha256": sha(os.path.join(td, "deck.json"))}]},
        "gain": {"measured_by": "deckkit gain", "baseline_not_provided": True},
        "limits": [],
    }


# ---------------------------------------------------------------- 各命令用例

def t_storyline(td):
    check_positive("storyline/ok",
                   ["storyline", "--deck", os.path.join(td, "deck.json"),
                    "--paper", os.path.join(td, "paper.txt")])
    bad = good_deck()
    bad["slides"] = [s for s in bad["slides"] if s["role"] != "conclusion"]
    p = wjson(os.path.join(td, "deck_no_concl.json"), bad)
    check_mutation("storyline/missing-conclusion",
                   ["storyline", "--deck", p,
                    "--paper", os.path.join(td, "paper.txt")],
                   ["ROLE_MISSING"])
    check_error("storyline/missing-file",
                ["storyline", "--deck", os.path.join(td, "nope.json")],
                "INPUT_NOT_FOUND")
    check_error("storyline/bad-json",
                ["storyline", "--deck", os.path.join(td, "broken.json")],
                "JSON_INVALID")


def t_density(td):
    check_positive("density/ok", ["density", "--deck", os.path.join(td, "deck.json")])
    bad = good_deck()
    bad["slides"][0]["bullets"] = [{"text": "要点%d" % i, "level": 1}
                                   for i in range(9)]
    p = wjson(os.path.join(td, "deck_dense.json"), bad)
    check_mutation("density/9-bullets", ["density", "--deck", p],
                   ["DENSITY_OVERLOAD"])
    check_error("density/missing-file",
                ["density", "--deck", os.path.join(td, "nope.json")],
                "INPUT_NOT_FOUND")
    check_error("density/bad-json",
                ["density", "--deck", os.path.join(td, "broken.json")],
                "JSON_INVALID")


def t_figref(td):
    check_positive("figref/ok",
                   ["figref", "--deck", os.path.join(td, "deck.json"),
                    "--paper", os.path.join(td, "paper.txt")])
    bad = good_deck()
    bad["slides"][2]["refs"] = [{"kind": "figure", "id": "Fig. 7",
                                 "locator": "论文 3 节",
                                 "caption": "不存在的图", "redrawn": False}]
    p = wjson(os.path.join(td, "deck_badref.json"), bad)
    check_mutation("figref/ghost-figure",
                   ["figref", "--deck", p,
                    "--paper", os.path.join(td, "paper.txt")],
                   ["REF_NOT_IN_PAPER"])
    check_error("figref/missing-file",
                ["figref", "--deck", os.path.join(td, "deck.json"),
                 "--paper", os.path.join(td, "nope.txt")],
                "INPUT_NOT_FOUND")
    check_error("figref/bad-json",
                ["figref", "--deck", os.path.join(td, "broken.json"),
                 "--paper", os.path.join(td, "paper.txt")],
                "JSON_INVALID")


def t_notes(td):
    check_positive("notes/ok", ["notes", "--deck", os.path.join(td, "deck.json")])
    bad = good_deck()
    s = bad["slides"][0]
    s["notes"] = s["title"] + " " + " ".join(b["text"] for b in s["bullets"])
    p = wjson(os.path.join(td, "deck_dupnotes.json"), bad)
    check_mutation("notes/duplicate-slide", ["notes", "--deck", p],
                   ["NOTES_DUPLICATE_SLIDE"])
    check_error("notes/missing-file",
                ["notes", "--deck", os.path.join(td, "nope.json")],
                "INPUT_NOT_FOUND")
    check_error("notes/bad-json",
                ["notes", "--deck", os.path.join(td, "broken.json")],
                "JSON_INVALID")


def t_iterate(td):
    check_positive("iterate/ok",
                   ["iterate", "--versions", os.path.join(td, "versions.json")])
    bad = good_versions()
    del bad["versions"][1]["changelog"]
    p = wjson(os.path.join(td, "versions_nochg.json"), bad)
    check_mutation("iterate/no-changelog", ["iterate", "--versions", p],
                   ["CHANGELOG_MISSING"])
    check_error("iterate/missing-file",
                ["iterate", "--versions", os.path.join(td, "nope.json")],
                "INPUT_NOT_FOUND")
    check_error("iterate/bad-json",
                ["iterate", "--versions", os.path.join(td, "broken.json")],
                "JSON_INVALID")


def t_template(td):
    check_positive("template/ok",
                   ["template", "--deck", os.path.join(td, "deck.json"),
                    "--theme", os.path.join(td, "theme.json")])
    bad = good_deck()
    bad["slides"][1]["layout"] = "weird-layout"
    p = wjson(os.path.join(td, "deck_badlayout.json"), bad)
    check_mutation("template/unknown-layout",
                   ["template", "--deck", p,
                    "--theme", os.path.join(td, "theme.json")],
                   ["LAYOUT_UNKNOWN"])
    check_error("template/missing-file",
                ["template", "--deck", os.path.join(td, "deck.json"),
                 "--theme", os.path.join(td, "nope.json")],
                "INPUT_NOT_FOUND")
    check_error("template/bad-json",
                ["template", "--deck", os.path.join(td, "broken.json"),
                 "--theme", os.path.join(td, "theme.json")],
                "JSON_INVALID")


def t_batch(td):
    check_positive("batch/ok", ["batch", "--deck", os.path.join(td, "deck.json")])
    bad = good_deck()
    bad["slides"][2]["page_number"] = 7   # 1,2,7,4 → 缺 3
    p = wjson(os.path.join(td, "deck_gap.json"), bad)
    check_mutation("batch/page-gap", ["batch", "--deck", p],
                   ["PAGE_NUMBER_GAP"])
    check_error("batch/missing-file",
                ["batch", "--deck", os.path.join(td, "nope.json")],
                "INPUT_NOT_FOUND")
    check_error("batch/bad-json",
                ["batch", "--deck", os.path.join(td, "broken.json")],
                "JSON_INVALID")


def t_figfit(td):
    check_positive("figfit/ok", ["figfit", "--deck", os.path.join(td, "deck.json")])
    bad = good_deck()
    bad["slides"][2]["figures"] = [{"id": "Fig. 1", "orig_w": 800, "orig_h": 600,
                                    "disp_w": 500, "disp_h": 250,
                                    "aspect_lock": False}]
    p = wjson(os.path.join(td, "deck_distort.json"), bad)
    check_mutation("figfit/aspect-distorted", ["figfit", "--deck", p],
                   ["ASPECT_DISTORTED"])
    check_error("figfit/missing-file",
                ["figfit", "--deck", os.path.join(td, "nope.json")],
                "INPUT_NOT_FOUND")
    check_error("figfit/bad-json",
                ["figfit", "--deck", os.path.join(td, "broken.json")],
                "JSON_INVALID")


def t_audit(td):
    rep = os.path.join(td, "storyline_report.json")
    wjson(rep, {"ok": True, "n": 4})
    res = wjson(os.path.join(td, "result.json"),
                make_result(td, rep, sha(rep)))
    check_positive("audit/ok", ["audit", "--result", res])
    # 篡改：报告改 1 字节，result 仍登记原哈希且 status=pass
    with open(rep, "ab") as fh:
        fh.write(b" ")
    check_mutation("audit/tampered", ["audit", "--result", res],
                   ["ARTIFACT_HASH_MISMATCH", "STATUS_DISHONEST"])
    check_error("audit/missing-file",
                ["audit", "--result", os.path.join(td, "nope.json")],
                "INPUT_NOT_FOUND")
    check_error("audit/bad-json",
                ["audit", "--result", os.path.join(td, "broken.json")],
                "JSON_INVALID")


def t_gain(td):
    rep = os.path.join(td, "storyline_report.json")
    base = wjson(os.path.join(td, "baseline.json"),
                 make_result(td, rep, sha(rep), violations=7))
    skill = wjson(os.path.join(td, "skill.json"),
                  make_result(td, rep, sha(rep), violations=0))
    check_positive("gain/ok", ["gain", "--baseline", base, "--skill", skill])
    # 跨输入：skill 侧输入哈希不同 → 不公平对照必拦
    unfair = make_result(td, rep, sha(rep), violations=0)
    unfair["lineage"]["inputs"] = [{"path": "deck.json", "sha256": "0" * 64}]
    bad = wjson(os.path.join(td, "skill_unfair.json"), unfair)
    check_mutation("gain/unfair-comparison",
                   ["gain", "--baseline", base, "--skill", bad],
                   ["GAIN_UNFAIR_COMPARISON"])
    check_error("gain/missing-file",
                ["gain", "--baseline", os.path.join(td, "nope.json"),
                 "--skill", skill],
                "INPUT_NOT_FOUND")
    check_error("gain/bad-json",
                ["gain", "--baseline", os.path.join(td, "broken.json"),
                 "--skill", skill],
                "JSON_INVALID")


def t_spec(td):
    for name in ("deck", "theme", "versions", "result"):
        code, env, err = run_engine(["spec", "--name", name])
        tpl = (env or {}).get("metrics", {}).get("template")
        ok = (code == 0 and env is not None and env.get("status") == "pass"
              and isinstance(tpl, dict) and bool(tpl) and no_traceback(err))
        record("spec/%s" % name, ok,
               "" if ok else "exit=%r status=%r" % (code, env and env.get("status")))
    check_error("spec/unknown-template", ["spec", "--name", "nope"],
                "TEMPLATE_UNKNOWN")


def t_selftest(td):
    code, env, err = run_engine(["selftest"])
    total = ((env or {}).get("metrics", {}).get("selftest", {})
             .get("total", {}) or {})
    ok = (code == 0 and env is not None and env.get("status") == "pass"
          and total.get("pass", 0) > 0 and total.get("fail", 1) == 0
          and no_traceback(err))
    record("selftest/pass-and-smoke", ok,
           "" if ok else "exit=%r total=%r" % (code, total))


# ---------------------------------------------------------------- main

def main():
    if not os.path.exists(DECKKIT):
        print("deckkit not found: %s" % DECKKIT)
        return 1
    with tempfile.TemporaryDirectory(prefix="deckkit_bench_") as td:
        wtext(os.path.join(td, "paper.txt"), PAPER)
        wjson(os.path.join(td, "deck.json"), good_deck())
        wjson(os.path.join(td, "theme.json"), THEME)
        wjson(os.path.join(td, "versions.json"), good_versions())
        wtext(os.path.join(td, "broken.json"), '{"slides": [broken')

        t_storyline(td)
        t_density(td)
        t_figref(td)
        t_notes(td)
        t_iterate(td)
        t_template(td)
        t_batch(td)
        t_figfit(td)
        t_audit(td)
        t_gain(td)
        t_spec(td)
        t_selftest(td)

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    total = len(RESULTS)
    print("PASS %d/%d" % (passed, total))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
