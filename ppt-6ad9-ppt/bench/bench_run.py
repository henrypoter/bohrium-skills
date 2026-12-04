#!/usr/bin/env python3
"""bench_run.py — 本 Skill 全部机检命令的回归基准：正向零误杀 + 变异必命中。
覆盖: deck_tool inspect/lint/apply/audit(--render 可选) | result_tool init-result/check |
      evidence_tool verify(引文逐字回原文/定位锚点/数字真算 derived) |
      gain_tool measure/compare/inject(同输入同权限增益对照) | scripts/selftest.py 全链路。
用法: python3 bench/bench_run.py [--render]   退出码 0=全绿。仅标准库+python-pptx(+soffice)。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
S = os.path.join(HERE, "..")
sys.dont_write_bytecode = True       # 不在 Skill 目录里留 __pycache__
sys.path.insert(0, os.path.join(S, "scripts"))
import deck_tool   # noqa: E402  (复用 _renum_text / _aspect_crop 做纯函数变异用例)

TMP = tempfile.mkdtemp(prefix="deck_bench_")
checks = []
add = lambda n, c, d="": checks.append((n, bool(c), str(d)[:220]))  # noqa: E731


def sh(*a):
    return subprocess.run([sys.executable] + list(a), capture_output=True, text=True)


def jdump(o, p):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, ensure_ascii=False)
    return p


def jload(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


PAPER = ("我们在45例钙钛矿电池中测得平均PCE为23.7%。对照组效率为21.3%。"
         "J-V曲线见图2，短路电流为25.1 mA/cm2。缺陷态密度为1e17 cm-3。"
         "稳定性测试持续1000小时后衰减小于5%。局限：仅实验室小面积器件。")


def main():
    render = "--render" in sys.argv
    tool = os.path.join(S, "scripts", "deck_tool.py")
    restool = os.path.join(S, "scripts", "result_tool.py")
    evtool = os.path.join(S, "scripts", "evidence_tool.py")
    gaintool = os.path.join(S, "scripts", "gain_tool.py")

    # ---------- 夹具: 4 页 deck + 原文 ----------
    import selftest as st
    src = st.fixture(TMP)
    paper = os.path.join(TMP, "paper.txt")
    open(paper, "w", encoding="utf-8").write(PAPER)

    good_plan = {"meta": {"case_id": "bench", "source_deck": src, "max_slides": 6}, "ops": [
        {"op_id": "01", "op": "set_title", "slide": 2, "text": "问题：缺陷密度 1e17 cm-3",
         "evidence": [{"ref": "§1", "locator": "§1 p.1", "quote": "我们在45例钙钛矿电池中测得平均PCE为23.7%"}]},
        {"op_id": "02", "op": "set_body", "slide": 3, "ph_idx": 2,
         "bullets": ["23.7% 对照 21.3%", "提升 2.4 个百分点", "1000 h 衰减<5%"],
         "derived": [{"value": "2.4", "expr": "23.7-21.3"}],
         "evidence": [{"ref": "Fig.2", "locator": "§3 p.4", "quote": "J-V曲线见图2"}]},
        {"op_id": "03", "op": "set_notes", "slide": 3, "text": "先给结论 23.7%，再对照 21.3%，最后交代 1000 h 稳定性。"}]}
    pp = jdump(good_plan, os.path.join(TMP, "plan.json"))
    mapp = os.path.join(TMP, "map.json")
    r = sh(tool, "inspect", src, mapp)
    add("deck inspect 正向", r.returncode == 0 and len(jload(mapp)["slides"]) == 4, r.stdout + r.stderr)

    r = sh(tool, "lint", pp, mapp, os.path.join(TMP, "lint.json"))
    add("deck lint 正向零误杀", r.returncode == 0 and not jload(os.path.join(TMP, "lint.json"))["fails"],
        r.stdout + r.stderr)

    # ---------- result_tool ----------
    case = {"case_id": "bench-c1", "output_contract": {"editable_deck": "x", "evidence_map": "y",
            "render_previews": "z", "change_records": "w"}}
    casep = jdump(case, os.path.join(TMP, "case.json"))
    resp = os.path.join(TMP, "result.json")
    r = sh(restool, "init-result", casep, resp)
    res = jload(resp)
    add("init-result 正向: 契约字段齐全", r.returncode == 0 and res["case_id"] == "bench-c1"
        and set(res["output"]) == set(case["output_contract"]), res)
    r = sh(restool, "check", pp, os.path.join(TMP, "chk.json"))
    add("check 正向零误杀", r.returncode == 0 and not jload(os.path.join(TMP, "chk.json"))["fails"], r.stderr)

    b1 = json.loads(json.dumps(good_plan)); b1["ops"][1].pop("slide")
    r = sh(restool, "check", jdump(b1, os.path.join(TMP, "cb1.json")), os.path.join(TMP, "cb1r.json"))
    add("check 变异: 缺 slide 被抓", r.returncode == 1 and jload(os.path.join(TMP, "cb1r.json"))["fails"])
    b2 = json.loads(json.dumps(good_plan)); b2["ops"] = []
    r = sh(restool, "check", jdump(b2, os.path.join(TMP, "cb2.json")), os.path.join(TMP, "cb2r.json"))
    add("check 变异: 空 ops 被抓", r.returncode == 1)
    b3 = json.loads(json.dumps(good_plan)); b3["ops"][0].pop("evidence", None)
    r = sh(restool, "check", jdump(b3, os.path.join(TMP, "cb3.json")), os.path.join(TMP, "cb3r.json"))
    add("check 变异: 无证据仅 warn 不误杀", r.returncode == 0
        and not jload(os.path.join(TMP, "cb3r.json"))["fails"])
    b4 = json.loads(json.dumps(case)); b4.pop("output_contract")
    r = sh(restool, "init-result", jdump(b4, os.path.join(TMP, "case4.json")), os.path.join(TMP, "res4.json"))
    add("init-result 变异: 无契约时兜底四字段非空", r.returncode == 0
        and len(jload(os.path.join(TMP, "res4.json"))["output"]) >= 4)

    # ---------- evidence_tool verify ----------
    r = sh(evtool, "verify", pp, "--text", paper, "--out", os.path.join(TMP, "ev.json"))
    ev = jload(os.path.join(TMP, "ev.json"))
    add("verify 正向零误杀(引文/锚点/数字/derived)", r.returncode == 0 and ev["ok"]
        and ev["checked_quotes"] >= 2 and ev["checked_numbers"] >= 5, ev)

    def mut(name, fn, ftype):
        b = json.loads(json.dumps(good_plan)); fn(b)
        p = jdump(b, os.path.join(TMP, "mut.json"))
        r = sh(evtool, "verify", p, "--text", paper, "--out", os.path.join(TMP, "mutr.json"))
        rep = jload(os.path.join(TMP, "mutr.json"))
        add("verify 变异必命中: %s" % name, r.returncode == 1 and any(f["type"] == ftype for f in rep["fails"]), rep["fails"])

    mut("引文不在原文", lambda b: b["ops"][0]["evidence"][0].update(quote="原文没有的这句话"), "quote_not_in_source")
    mut("引文被改写(取整)", lambda b: b["ops"][0]["evidence"][0].update(quote="平均PCE为24%"), "quote_not_in_source")
    mut("定位无锚点", lambda b: b["ops"][0]["evidence"][0].update(locator="结果部分"), "locator_imprecise")
    mut("页面数字无出处", lambda b: b["ops"][1]["bullets"].append("峰值 88.8 nm"), "number_not_in_source")
    mut("derived 字面量不在原文", lambda b: b["ops"][1]["derived"].__setitem__(0, {"value": "2.4", "expr": "23.7-20.0"}),
        "derived_literal_not_in_source")
    mut("derived 计算值≠声称值", lambda b: b["ops"][1]["derived"].__setitem__(0, {"value": "3.1", "expr": "23.7-21.3"}),
        "derived_mismatch")
    mut("derived 表达式非法构造", lambda b: b["ops"][1]["derived"].__setitem__(
        0, {"value": "2.4", "expr": "__import__('os').system('echo x')"}), "derived_expr_invalid")

    # ---------- deck lint 变异 ----------
    l1 = json.loads(json.dumps(good_plan)); l1["ops"][0].update(op_id="01")
    l1["ops"].append({"op_id": "01", "op": "set_title", "slide": 2, "text": "dup"})
    r = sh(tool, "lint", jdump(l1, os.path.join(TMP, "lb1.json")), mapp, os.path.join(TMP, "lb1r.json"))
    add("lint 变异必命中: op_id 重复", r.returncode == 1, r.stdout)
    l2 = json.loads(json.dumps(good_plan)); l2["ops"][0].update(op="frobnicate")
    r = sh(tool, "lint", jdump(l2, os.path.join(TMP, "lb2.json")), mapp, os.path.join(TMP, "lb2r.json"))
    add("lint 变异必命中: 未知 op", r.returncode == 1)
    l3 = json.loads(json.dumps(good_plan)); l3["ops"].append(
        {"op_id": "09", "op": "set_image", "slide": 3, "ph_idx": 1, "image": TMP + "/nope.png"})
    r = sh(tool, "lint", jdump(l3, os.path.join(TMP, "lb3.json")), mapp, os.path.join(TMP, "lb3r.json"))
    add("lint 变异必命中: 缺图拦截", r.returncode == 1
        and any("image 不存在" in x for x in jload(os.path.join(TMP, "lb3r.json"))["fails"]))
    l4 = json.loads(json.dumps(good_plan)); l4["meta"]["max_slides"] = 2
    l4["ops"].append({"op_id": "08", "op": "add_slide", "layout": "Title and Content", "after": 3})
    r = sh(tool, "lint", jdump(l4, os.path.join(TMP, "lb4.json")), mapp, os.path.join(TMP, "lb4r.json"))
    add("lint 变异必命中: 页数超限", r.returncode == 1
        and any("超过上限" in x for x in jload(os.path.join(TMP, "lb4r.json"))["fails"]))

    # ---------- apply / audit ----------
    dst = os.path.join(TMP, "out.pptx")
    r = sh(tool, "apply", pp, src, dst, os.path.join(TMP, "cl.json"))
    cl = jload(os.path.join(TMP, "cl.json"))
    add("apply 正向: 3/3 且母版门禁 OK", r.returncode == 0 and cl["ops_applied"] == 3
        and cl["master_guard_ok"], r.stdout + r.stderr)
    r = sh(tool, "audit", pp, dst, os.path.join(TMP, "aud.json"))
    aud = jload(os.path.join(TMP, "aud.json"))
    add("audit 正向: 无 hard fail", r.returncode == 0 and aud["ok"], aud["hard_fails"])
    # 构造确定性变异: 手工破坏页码文本后再 audit
    from pptx import Presentation
    prs = Presentation(dst)
    tb = prs.slides[1].shapes.add_textbox(100000, 6600000, 900000, 300000)
    tb.text_frame.text = "第 9 页 / 共 99 页"
    tam = os.path.join(TMP, "stale.pptx")
    prs.save(tam)
    r = sh(tool, "audit", pp, tam, os.path.join(TMP, "audstale.json"))
    add("audit 变异必命中: 页码未联动 hard fail", r.returncode == 1
        and any("页脚页码未联动" in x for x in jload(os.path.join(TMP, "audstale.json"))["hard_fails"]))

    # ---------- 纯函数回归(不依赖子进程) ----------
    add("页码正则变异: 正文数字不误改", deck_tool._renum_text("复合损失占 60%", 2, 5) is None
        and deck_tool._renum_text("第 3 页 / 共 8 页", 2, 5) == "第 2 页 / 共 5 页")
    add("裁切算法变异: 宽图入方框必裁上下", (lambda c: c[1] > 0 and c[1] == c[3])(
        deck_tool._aspect_crop(300, 300, 600, 200))
        and deck_tool._aspect_crop(300, 300, 300, 300) == (0.0, 0.0, 0.0, 0.0))

    # ---------- gain_tool ----------
    # 模拟"基础 Agent 版" deck: 整段照抄、无证据映射、无讲稿
    base_p = os.path.join(TMP, "base.pptx")
    p2 = Presentation(src)
    p2.slides[1].placeholders[1].text_frame.text = PAPER * 3   # 大段照抄原文, 密度爆表
    for s in p2.slides:
        if s.has_notes_slide:
            s.notes_slide.notes_text_frame.text = ""
    p2.save(base_p)
    bm = os.path.join(TMP, "bm.json")
    sm = os.path.join(TMP, "sm.json")
    emap = jdump({"pages": [
        {"n": 2, "evidence": [{"quote": "我们在45例钙钛矿电池中测得平均PCE为23.7%", "locator": "§1 p.1"}]},
        {"n": 3, "evidence": [{"quote": "J-V曲线见图2", "locator": "§3 p.4"}]},
        {"n": 1, "evidence": []}, {"n": 4, "evidence": []}]}, os.path.join(TMP, "emap.json"))
    r = sh(gaintool, "measure", base_p, bm, "--text", paper, "--template", src)
    bme = jload(bm)
    r = sh(gaintool, "measure", dst, sm, "--evidence", emap, "--text", paper, "--template", src)
    sme = jload(sm)
    add("gain measure 正向: 双侧指标落盘", r.returncode == 0 and "score_base" not in bme
        and bme["slides"] == 4 and sme["evidence_coverage"] > 0, (bme, sme))
    add("gain measure 区分度: 基础版密度劣于 Skill 版",
        bme["max_chars_per_slide"] > sme["max_chars_per_slide"], (bme["max_chars_per_slide"], sme["max_chars_per_slide"]))
    gp = os.path.join(TMP, "gain.json")
    ctrl = jdump({"same_input": "同案例 paper/模板", "same_permissions": "同容器同工具链",
                  "repetitions": 1}, os.path.join(TMP, "ctrl.json"))
    r = sh(gaintool, "compare", "--base", bm, "--skill", sm, "--out", gp, "--control", ctrl)
    g = jload(gp)
    add("gain compare 正向: delta/unknown 语义正确", r.returncode == 0 and "computation_commands" in g
        and all((m["delta"] == "unknown") == (m["base"] == "unknown" or m["skill"] == "unknown")
                for m in g["metrics"]), g["unknown_metrics"])
    add("gain compare: 缺侧数据记 unknown 不编造",
        any(m["metric"] == "render_ok" and m["delta"] == "unknown" for m in g["metrics"]))
    add("gain compare: Skill 版实测不劣于基础版", g["score_delta"] != "unknown" and g["score_delta"] > 0,
        (g["score_base"], g["score_skill"]))
    lie = jdump({"score": 99.9, "metrics": [{"metric": "notes_coverage", "delta": 1.0}], "better": "skill"},
                os.path.join(TMP, "lie.json"))
    r = sh(gaintool, "compare", "--base", bm, "--skill", sm, "--out", os.path.join(TMP, "g2.json"),
           "--claim", lie)
    add("gain compare 变异必命中: 自述与实测不符被抓", r.returncode == 1
        and jload(os.path.join(TMP, "g2.json"))["self_claim_check"] == "FAILED", r.stdout)
    r = sh(gaintool, "inject", "--result", resp, "--gain", gp)
    add("gain inject 正向: result.json 带 gain 块", r.returncode == 0
        and "computation_commands" in jload(resp)["gain"], r.stdout)

    # ---------- 全链路 selftest ----------
    args = [os.path.join(S, "scripts", "selftest.py")] + (["--render"] if render else [])
    r = sh(*args)
    add("selftest 全链路%s" % ("含渲染" if render else ""), r.returncode == 0 and "0 checks failed" in r.stdout,
        r.stdout[-400:] + r.stderr[-200:])

    ok = sum(1 for _, c, _ in checks if c)
    for nm, c, d in checks:
        print(("PASS" if c else "FAIL"), nm, ("" if c else "| " + d))
    print("total %d/%d" % (ok, len(checks)))
    if ok != len(checks):
        print("artifacts kept:", TMP)
    else:
        shutil.rmtree(TMP, ignore_errors=True)
    return 0 if ok == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
