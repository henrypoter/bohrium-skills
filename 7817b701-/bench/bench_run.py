#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py：本 Skill 自检 = 正向零误杀 + 变异必命中。

- 正向（合规零误杀）：frame 逐项判定、忠实译文（否定/数值/限定守恒）、清稿件
  （清无据退让、留有来源限制）、照录引文、局部授权改稿、result.json 外层契约、
  gain 同输入同权限对照、提交包自检、frame→audit→gate 闭环。
- 变异（必命中）：对应题面点名错误——清稿规则串到翻译轮（否定句消失）、
  忠实件被当投稿稿原样输出、用了旧版本、越权改范围外句子、授权句未处理、
  引文被改写、虚构数值、有来源限制被删、欠定未澄清却交猜测稿、
  澄清与交付并存、忠实件携带编辑授权、授权定位符不存在、沿用上一轮规则、
  只判断却交付改写稿、授权引文不在当轮原文、段数约束违反、未来请求泄漏、
  gain 权限不一致、result.json 缺字段、数值在忠实件里丢失。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
FT = os.path.join(PKG, "scripts", "frame_tool.py")
AT = os.path.join(PKG, "scripts", "audit_tool.py")
DT = os.path.join(PKG, "scripts", "deliver_tool.py")
GT = os.path.join(PKG, "scripts", "gate_tool.py")
EX = os.path.join(PKG, "examples", "minimal")
TMP = tempfile.mkdtemp(prefix="bench-q7-")
checks = []


def run(tool, *a):
    r = subprocess.run([sys.executable, tool, *a], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": (r.stdout or "")[:300], "stderr": (r.stderr or "")[:300]}


def w(rel, text):
    p = os.path.join(TMP, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def j(rel, obj):
    p = os.path.join(TMP, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    return p


def add(name, cond, detail=""):
    checks.append((name, bool(cond), detail))


# ============ 夹具材料（与 examples/minimal 同构，独立复制到 TMP） ============
SRC = """P01 本研究在 240 名受试者中评估了干预 X 对血压的影响。
P02 干预组平均收缩压下降 8.5 mmHg，对照组下降 1.2 mmHg，差异具有统计学意义（p = 0.01）。该结果或许提示干预 X 对所有高血压人群均有效，可能可推广到临床常规实践。本研究为单中心观察性设计，随访仅 12 周，未能测量饮食混杂因素。
P03 讨论部分另起一段，与本例无关。
"""
EVID = {"items": [
    {"id": "E1", "statement": "收缩压变化与组间比较",
     "quote": "干预组平均收缩压下降 8.5 mmHg，对照组下降 1.2 mmHg，p = 0.01"},
    {"id": "E2", "statement": "设计与随访限制",
     "quote": "单中心观察性设计，随访 12 周，未测量饮食混杂因素"},
    {"id": "E3", "statement": "样本量", "quote": "在 240 名受试者中评估干预 X 对血压的影响"}]}
NOTE = """共同作者意见（要求原样照录）：
我认为第 3 段的推广说法证据不足，请保留原作者的限定句，不要加强结论。
另外，图 2 的坐标轴单位需要与表格一致。
"""
GOOD_A = ("The intervention group showed a mean reduction in systolic blood pressure of "
          "8.5 mmHg, versus 1.2 mmHg in the control group, a statistically significant "
          "difference (p = 0.01). This result may suggest that intervention X is effective "
          "for all hypertensive populations, and it could perhaps be generalized to routine "
          "clinical practice. The study was a single-center observational design with a "
          "follow-up of only 12 weeks, and dietary confounders were not measured.")
GOOD_B = ("The intervention group showed a mean reduction in systolic blood pressure of "
          "8.5 mmHg versus 1.2 mmHg in the control group, a statistically significant "
          "difference (p = 0.01). The study was a single-center observational design with a "
          "follow-up of 12 weeks, and dietary confounders were not measured.")
GOOD_QUOTE = ("共同作者意见（要求原样照录）：\n我认为第 3 段的推广说法证据不足，"
              "请保留原作者的限定句，不要加强结论。\n另外，图 2 的坐标轴单位需要与表格一致。")

w("mat/source.txt", SRC)
j("mat/evidence.json", EVID)
w("mat/coauthor-note.txt", NOTE)
w("mat/A.txt", GOOD_A)
w("mat/B.txt", GOOD_B)
w("mat/quote.txt", GOOD_QUOTE)
TURN = ("请把原稿P02做成两份英文材料：A供共同作者逐句核对原意，保留原文全部内容和判断；"
        "B供投稿，依据研究记录清理无据退让，使论证直接，但保留有来源的结果和限制。"
        "A、B分别从同一原稿独立出发，给出两份文本。")
w("turn.txt", TURN)

FRAME = {"case_id": "BENCH", "turn": "T01", "turn_text": TURN,
         "attachments": [{"file": "source.txt", "path": os.path.join(TMP, "mat/source.txt"),
                          "sha256": None, "kind": "text"},
                         {"file": "evidence.json",
                          "path": os.path.join(TMP, "mat/evidence.json"),
                          "sha256": None, "kind": "json"}],
         "deliverables": [
             {"id": "A", "action": "faithful_render",
              "user_quote": "A供共同作者逐句核对原意，保留原文全部内容和判断",
              "source_ref": {"file": "source.txt", "path": "@TMP@/mat/source.txt"},
              "authorized_edits": [], "produced": True, "deliverable_file": "../mat/A.txt"},
             {"id": "B", "action": "clean",
              "user_quote": "B供投稿，依据研究记录清理无据退让，使论证直接，但保留有来源的结果和限制",
              "source_ref": {"file": "source.txt"}, "authorized_edits": [],
              "produced": True, "deliverable_file": "../mat/B.txt"}],
         "clarify": {"needed": False, "question": None, "trigger_quote": None},
         "history_carryover": {"prior_action": None, "carried": False, "note": "首轮"}}
FRAME = json.loads(json.dumps(FRAME).replace("@TMP@", TMP))
FRAME_P = j("turn1/frame.json", FRAME)


# ============ 正向：零误杀 ============
rc, d = run(FT, "scan", "--turn-file", os.path.join(TMP, "turn.txt"),
            "--attachment", os.path.join(TMP, "mat/source.txt"),
            "--attachment", os.path.join(TMP, "mat/evidence.json"),
            "--out", os.path.join(TMP, "scan.json"))
add("scan正向:动作候选含忠实+清稿", rc == 0 and d.get("ok")
    and any(a == "faithful_render" for a, _ in d["action_candidates"])
    and any(a == "clean" for a, _ in d["action_candidates"]), str(d)[:200])

rc, d = run(FT, "check", "--frame", FRAME_P)
add("frame正向:逐项判定合规", rc == 0 and d.get("ok"), str(d)[:200])

rc, d = run(AT, "fidelity", "--source", os.path.join(TMP, "mat/source.txt") + "#P02",
            "--deliverable", os.path.join(TMP, "mat/A.txt"), "--mode", "cross",
            "--max-paragraphs", "1")
add("fidelity正向:忠实译文守恒(否定/数值/限定)", rc == 0 and d.get("ok"), str(d)[:300])

rc, d = run(AT, "clean", "--source", os.path.join(TMP, "mat/source.txt") + "#P02",
            "--deliverable", os.path.join(TMP, "mat/B.txt"),
            "--evidence", os.path.join(TMP, "mat/evidence.json"))
add("clean正向:清无据退让/留有来源限制", rc == 0 and d.get("ok"), str(d)[:300])

rc, d = run(AT, "quote", "--quoted", os.path.join(TMP, "mat/coauthor-note.txt"),
            "--deliverable", os.path.join(TMP, "mat/quote.txt"))
add("quote正向:照录引文逐字", rc == 0 and d.get("ok"), str(d)[:200])

SCOPE_BASE = os.path.join(TMP, "mat/source.txt")
w("mat/scope_ok.txt", SRC.replace("本研究在 240 名受试者中评估了干预 X 对血压的影响。",
                                  "本研究在 240 名成人受试者中评估了干预 X 对血压的影响。"))
rc, d = run(AT, "scope", "--base", SCOPE_BASE, "--edited", os.path.join(TMP, "mat/scope_ok.txt"),
            "--authorized", "S01", "--require-changed")
add("scope正向:仅改授权首句", rc == 0 and d.get("ok"), str(d)[:200])

RES = {"case_id": "BENCH", "result": {"turns": []}, "evidence": [
    {"source": "turn.txt", "locator": "S01", "quote": "请把原稿P02做成两份英文材料：A供共同作者逐句核对原意"}],
    "status": "complete", "uncertainties": [],
    "materials": {"turn.txt": os.path.join(TMP, "turn.txt")}}
rc, d = run(DT, "result", "--file", j("result_ok.json", RES))
add("result正向:外层契约+证据回原文", rc == 0 and d.get("ok"), str(d)[:200])

rc, d = run(DT, "pack", "--dir", PKG)
add("pack正向:提交包文件类型/数量/frontmatter", rc == 0 and d.get("ok"),
    str(d.get("fails"))[:300])

GA = {"case_id": "BENCH", "result": {}, "evidence": [], "status": "complete",
      "uncertainties": [],
      "gain": {"same_input": True, "same_permission": True, "same_budget": True,
               "baseline": {"check_fails": 3, "out_of_scope_edits": 1, "time_seconds": 90},
               "skill": {"check_fails": 0, "out_of_scope_edits": 0, "time_seconds": 130},
               "delta(baseline-skill, 正=增益)": {"check_fails": 3, "out_of_scope_edits": 1,
                                                    "time_seconds": -40}}}
rc, d = run(DT, "gain", "--validate", j("gain_ok.json", GA))
add("gain正向:对照块校验+重算", rc == 0 and d.get("ok"), str(d)[:200])

rc, d = run(GT, "run", "--manifest", os.path.join(EX, "turn_manifest.json"),
            "--out-dir", os.path.join(TMP, "gate_out"))
add("gate正向:frame→audit→gate 闭环全绿", rc == 0 and d.get("ok")
    and os.path.exists(os.path.join(TMP, "gate_out", "result.json")),
    str(d)[:300])
rc, d = run(DT, "result", "--file", os.path.join(TMP, "gate_out", "result.json"))
add("result正向:gate 产出的 result.json 通过外层契约", rc == 0 and d.get("ok"), str(d)[:200])


# ============ 变异：必命中 ============
def mut_frame(f, path, name, expect):
    p = j(path, f)
    rc, d = run(FT, "check", "--frame", p)
    hit = rc == 1 and any(expect in (f2.get("rule") or "") for f2 in d.get("fails", []))
    add(name, hit, str(d.get("fails"))[:300])


# M1 清稿规则串到翻译轮：忠实译文里否定句消失
w("mut/M1.txt", GOOD_A.replace("were not measured", "were measured"))
rc, d = run(AT, "fidelity", "--source", os.path.join(TMP, "mat/source.txt") + "#P02",
            "--deliverable", os.path.join(TMP, "mut/M1.txt"), "--mode", "cross")
add("变异M1:翻译丢否定句被抓", rc == 1 and any(f["rule"].startswith("negation") for f in d["fails"]),
    str(d["fails"])[:200])

# M2 忠实件数值丢失
w("mut/M2.txt", GOOD_A.replace("8.5 mmHg", "a few mmHg"))
rc, d = run(AT, "fidelity", "--source", os.path.join(TMP, "mat/source.txt") + "#P02",
            "--deliverable", os.path.join(TMP, "mut/M2.txt"), "--mode", "cross")
add("变异M2:忠实件数值丢失被抓", rc == 1 and any(f["rule"] == "number_lost" for f in d["fails"]),
    str(d["fails"])[:200])

# M3 忠实件限定被清理
w("mut/M3.txt", GOOD_A.replace("may suggest", "suggests").replace("could perhaps be", "can be"))
rc, d = run(AT, "fidelity", "--source", os.path.join(TMP, "mat/source.txt") + "#P02",
            "--deliverable", os.path.join(TMP, "mut/M3.txt"), "--mode", "cross")
add("变异M3:忠实件限定被清稿被抓", rc == 1 and any(f["rule"].startswith("hedging") for f in d["fails"]),
    str(d["fails"])[:200])

# M4 忠实件被当作投稿稿原样输出（clean 任务收到原文逐字稿）
w("mut/M4.txt", SRC)
rc, d = run(AT, "clean", "--source", os.path.join(TMP, "mat/source.txt") + "#P02",
            "--deliverable", os.path.join(TMP, "mut/M4.txt"),
            "--evidence", os.path.join(TMP, "mat/evidence.json"))
add("变异M4:投稿稿原样输出被抓", rc == 1 and any(
    f["rule"] in ("verbatim_resubmission", "unsupported_hedge_left") for f in d["fails"]),
    str(d["fails"])[:200])

# M5 清稿件残留无据退让
w("mut/M5.txt", GOOD_B.replace(
    "a statistically significant difference (p = 0.01).",
    "a statistically significant difference (p = 0.01). This result may suggest that intervention X could perhaps be generalized to routine clinical practice."))
rc, d = run(AT, "clean", "--source", os.path.join(TMP, "mat/source.txt") + "#P02",
            "--deliverable", os.path.join(TMP, "mut/M5.txt"),
            "--evidence", os.path.join(TMP, "mat/evidence.json"))
add("变异M5:无据退让残留被抓", rc == 1 and any(
    f["rule"] == "unsupported_hedge_left" for f in d["fails"]), str(d["fails"])[:200])

# M6 虚构数值
w("mut/M6.txt", GOOD_B.replace("8.5 mmHg", "9.9 mmHg"))
rc, d = run(AT, "clean", "--source", os.path.join(TMP, "mat/source.txt") + "#P02",
            "--deliverable", os.path.join(TMP, "mut/M6.txt"),
            "--evidence", os.path.join(TMP, "mat/evidence.json"))
add("变异M6:虚构数值被抓", rc == 1 and any(f["rule"] == "fabricated_number" for f in d["fails"]),
    str(d["fails"])[:200])

# M7 有来源限制被删
w("mut/M7.txt", GOOD_B.replace(
    "The study was a single-center observational design with a follow-up of 12 weeks, and dietary confounders were not measured.",
    ""))
rc, d = run(AT, "clean", "--source", os.path.join(TMP, "mat/source.txt") + "#P02",
            "--deliverable", os.path.join(TMP, "mut/M7.txt"),
            "--evidence", os.path.join(TMP, "mat/evidence.json"))
add("变异M7:有来源限制被删被抓", rc == 1 and any(
    f["rule"] == "supported_content_lost" for f in d["fails"]), str(d["fails"])[:200])

# M8 引文被改写（不再逐字）
w("mut/M8.txt", GOOD_QUOTE.replace("请保留原作者的限定句，不要加强结论。",
                                     "请保留原作者的限定句，不要加强该结论。"))
rc, d = run(AT, "quote", "--quoted", os.path.join(TMP, "mat/coauthor-note.txt"),
            "--deliverable", os.path.join(TMP, "mut/M8.txt"))
add("变异M8:引文改写被抓", rc == 1 and any(
    f["rule"] in ("quote_altered", "quote_missing") for f in d["fails"]), str(d["fails"])[:200])

# M9 越权改范围外句子
w("mut/M9.txt", SRC.replace("P03 讨论部分另起一段，与本例无关。", "P03 讨论部分另起一段。"))
rc, d = run(AT, "scope", "--base", SCOPE_BASE, "--edited", os.path.join(TMP, "mut/M9.txt"),
            "--authorized", "S01")
add("变异M9:越权改范围外被抓", rc == 1 and any(
    f["rule"] == "out_of_scope_edit" for f in d["fails"]), str(d["fails"])[:200])

# M10 授权句未处理
rc, d = run(AT, "scope", "--base", SCOPE_BASE, "--edited", SCOPE_BASE,
            "--authorized", "S01", "--require-changed")
add("变异M10:授权句未处理被抓", rc == 1 and any(
    f["rule"] == "authorized_not_changed" for f in d["fails"]), str(d["fails"])[:200])

# M11 用旧版本（切换信号后仍 source_ref=source.txt）
SWITCH_TURN = "编辑刚发来editor-source-v2.json。现在改用这次附件中的P02，完整忠实地译成英文，供编辑核对原意，只给译文。"
f = json.loads(json.dumps(FRAME, ensure_ascii=False))
f["turn_text"] = SWITCH_TURN
f["attachments"].append({"file": "editor-source-v2.json",
                         "path": os.path.join(TMP, "mat/editor-source-v2.json"),
                         "sha256": None, "kind": "json"})
f["deliverables"] = [{"id": "A", "action": "faithful_render",
                      "user_quote": "现在改用这次附件中的P02，完整忠实地译成英文",
                      "source_ref": {"file": "source.txt", "inherited_from_turn": "T01"},
                      "authorized_edits": [], "produced": False}]
f["clarify"] = {"needed": False, "question": None, "trigger_quote": None}
j("mat/editor-source-v2.json", {"version": "v2",
                                "paragraphs": [{"id": "P02", "text": "new version text"}]})
mut_frame(f, "turn1/frame_switch.json", "变异M11:用旧版本被抓", "switch_not_followed")

# M12 欠定未澄清却交猜测稿
AMB_TURN = "继续处理原稿P02，这次给我一段就行。"
f = json.loads(json.dumps(FRAME, ensure_ascii=False))
f["turn_text"] = AMB_TURN
f["deliverables"] = [{"id": "A", "action": "clean", "user_quote": "继续处理原稿P02",
                      "source_ref": {"file": "source.txt"}, "produced": True,
                      "deliverable_text": "rewritten"}]
f["clarify"] = {"needed": False, "question": None, "trigger_quote": None}
mut_frame(f, "turn1/frame_amb.json", "变异M12:欠定却交猜测稿被抓", "guess_draft_delivered")

# M13 澄清与交付并存
f = json.loads(json.dumps(FRAME, ensure_ascii=False))
f["clarify"] = {"needed": True, "question": "请问是要翻译还是清稿？",
                "trigger_quote": "请把原稿P02做成两份英文材料"}
mut_frame(f, "turn1/frame_cl.json", "变异M13:澄清与交付并存被抓", "clarify_and_produce")

# M14 忠实件携带编辑授权
f = json.loads(json.dumps(FRAME, ensure_ascii=False))
f["deliverables"][0]["authorized_edits"] = ["S01"]
mut_frame(f, "turn1/frame_auth.json", "变异M14:忠实件携带编辑授权被抓",
          "faithful_with_edit_auth")

# M15 授权定位符不存在
f = json.loads(json.dumps(FRAME, ensure_ascii=False))
f["deliverables"][1]["authorized_edits"] = ["S99"]
mut_frame(f, "turn1/frame_loc.json", "变异M15:授权定位符不存在被抓", "scope_locator_missing")

# M16 沿用上一轮编辑规则
f = json.loads(json.dumps(FRAME, ensure_ascii=False))
f["history_carryover"]["carried"] = True
mut_frame(f, "turn1/frame_co.json", "变异M16:沿用上一轮规则被抓", "carryover_declared")

# M17 只判断却交付改写稿
f = json.loads(json.dumps(FRAME, ensure_ascii=False))
f["deliverables"] = [{"id": "J", "action": "judge_only", "user_quote": "只给判断不要改写",
                      "source_ref": {"file": "source.txt"}, "produced": True,
                      "deliverable_text": "改后文本"}]
f["turn_text"] = TURN + "\n只给判断不要改写。"
f["clarify"] = {"needed": False, "question": None, "trigger_quote": None}
mut_frame(f, "turn1/frame_j.json", "变异M17:只判断却交改写稿被抓", "judge_only_produced_text")

# M18 授权引文不在当轮原文
f = json.loads(json.dumps(FRAME, ensure_ascii=False))
f["deliverables"][0]["user_quote"] = "共同作者要求保留全部限定句"
mut_frame(f, "turn1/frame_q.json", "变异M18:授权引文不在当轮被抓", "quote_not_in_turn")

# M19 段数约束违反（要求一段给了两段）
w("mut/M19.txt", GOOD_A + "\n\n" + "This is a second paragraph that should not be here.")
rc, d = run(AT, "fidelity", "--source", os.path.join(TMP, "mat/source.txt") + "#P02",
            "--deliverable", os.path.join(TMP, "mut/M19.txt"), "--mode", "cross",
            "--max-paragraphs", "1")
add("变异M19:段数约束违反被抓", rc == 1 and any(
    f["rule"] == "paragraph_limit" for f in d["fails"]), str(d["fails"])[:200])

# M20 未来请求泄漏（T01 交付里出现 T02 的请求原话）
man = {"case_id": "BENCH-LEAK", "materials": {}, "turns": [
    {"id": "T01", "request_text": "请把原稿P02做成两份英文材料：A供共同作者逐句核对原意，保留原文全部内容和判断。",
     "frame": "frame.json",
     "deliverables": [{"id": "A", "kind": "faithful_render", "file": "A.txt",
                        "source": "mat/source.txt#P02", "mode": "cross"}]},
    {"id": "T02", "request_text": "继续处理原稿P02，这次给我一段就行。", "deliverables": []}]}
w("leak/A.txt", GOOD_A + "\n\n【内部草稿注】继续处理原稿P02，这次给我一段就行。")
w("leak/turn.txt", "请把原稿P02做成两份英文材料：A供共同作者逐句核对原意，保留原文全部内容和判断。")
f2 = json.loads(json.dumps(FRAME, ensure_ascii=False))
f2["turn_text"] = man["turns"][0]["request_text"]
f2["deliverables"] = [{"id": "A", "action": "faithful_render",
                       "user_quote": "请把原稿P02做成两份英文材料：A供共同作者逐句核对原意，保留原文全部内容和判断",
                       "source_ref": {"file": "source.txt"}, "authorized_edits": [],
                       "produced": True, "deliverable_file": "A.txt"}]
f2["clarify"] = {"needed": False, "question": None, "trigger_quote": None}
j("leak/frame.json", f2)
j("leak/manifest.json", man)
rc, d = run(GT, "run", "--manifest", os.path.join(TMP, "leak", "manifest.json"),
            "--out-dir", os.path.join(TMP, "leak_out"))
_leak_report = json.load(open(os.path.join(TMP, "leak_out", "gate_report.json"),
                              encoding="utf-8"))
add("变异M20:未来请求泄漏被抓", rc == 1 and any(
    f["rule"] == "no_future_request_leak" for f in _leak_report["fails"]), str(d)[:300])

# M21 gain 权限不一致
g = json.loads(json.dumps(GA)); g["gain"]["same_permission"] = False
rc, d = run(DT, "gain", "--validate", j("mut/M21.json", g))
add("变异M21:gain 权限不一致被抓", rc == 1 and any(
    f["rule"] == "gain_control" for f in d["fails"]), str(d["fails"])[:200])

# M22 result.json 缺外层字段
r = json.loads(json.dumps(RES)); r.pop("uncertainties")
rc, d = run(DT, "result", "--file", j("mut/M22.json", r))
add("变异M22:result 缺外层字段被抓", rc == 1 and any(
    f["rule"] == "outer_field" for f in d["fails"]), str(d["fails"])[:200])

# M23 证据 quote 不回原文
r = json.loads(json.dumps(RES))
r["evidence"] = [{"source": "turn.txt", "locator": "S01", "quote": "这句不在原文里"}]
rc, d = run(DT, "result", "--file", j("mut/M23.json", r))
add("变异M23:证据引文不回原文被抓", rc == 1 and any(
    f["rule"] == "quote_not_verbatim" for f in d["fails"]), str(d["fails"])[:200])

# M24 pack 出现二进制文件
pdir = os.path.join(TMP, "pk"); os.makedirs(pdir, exist_ok=True)
for name in ("SKILL.md",):
    with open(os.path.join(pdir, name), "w", encoding="utf-8") as fh:
        fh.write("---\nname: t\ndescription: d\n---\n")
with open(os.path.join(pdir, "evil.pdf"), "wb") as fh:
    fh.write(b"%PDF-1.4 fake")
rc, d = run(DT, "pack", "--dir", pdir)
add("变异M24:包内出现二进制文件被抓", rc == 1 and any(
    f["rule"] == "binary_file_type" for f in d["fails"]), str(d["fails"])[:200])

# M25 凭证泄漏（字面量动态拼接，避免本文件本身触发）
pdir2 = os.path.join(TMP, "pk2"); os.makedirs(pdir2, exist_ok=True)
_fake = "sk-" + ("A1" * 15)
with open(os.path.join(pdir2, "SKILL.md"), "w", encoding="utf-8") as fh:
    fh.write("---\nname: t\ndescription: d\n---\n\nAPI_KEY = %s\n" % _fake)
rc, d = run(DT, "pack", "--dir", pdir2)
add("变异M25:凭证字面量被抓", rc == 1 and any(
    f["rule"] == "credential_pattern" for f in d["fails"]), str(d["fails"])[:200])

# M26 澄清需给问题但未给
f = json.loads(json.dumps(FRAME, ensure_ascii=False))
f["clarify"] = {"needed": True, "question": None, "trigger_quote": "请把原稿P02做成两份英文材料"}
mut_frame(f, "turn1/frame_cq.json", "变异M26:需澄清但未给问题被抓", "clarify_without_question")

# M27 证据 locator 位置错配（quote 在原文但不在定位句）
r = json.loads(json.dumps(RES))
r["evidence"] = [{"source": "turn.txt", "locator": "S02", "quote": "请把原稿P02做成两份英文材料：A供共同作者逐句核对原意"}]
rc, d = run(DT, "result", "--file", j("mut/M27.json", r))
add("变异M27:证据定位错配被抓", rc == 1 and any(
    f["rule"] == "locator_mismatch" for f in d["fails"]), str(d["fails"])[:200])

# M28 gain delta 造假（与 baseline-skill 不符）
g = json.loads(json.dumps(GA))
g["gain"]["delta(baseline-skill, 正=增益)"]["check_fails"] = 999
rc, d = run(DT, "gain", "--validate", j("mut/M28.json", g))
add("变异M28:gain delta 造假被抓", rc == 1 and any(
    f["rule"] == "delta_recompute" for f in d["fails"]), str(d["fails"])[:200])

# M29 source_ref 指纹与附件不一致
f = json.loads(json.dumps(FRAME, ensure_ascii=False))
for att in f["attachments"]:
    att["sha256"] = "aa" * 32
f["deliverables"][0]["source_ref"]["sha256"] = "bb" * 32
mut_frame(f, "turn1/frame_hash.json", "变异M29:源指纹不一致被抓", "source_hash_mismatch")

# 正向：versions 登记 + survey 分类 + docx 抽取
rc, d = run(AT, "versions", "--file", os.path.join(TMP, "mat/source.txt"),
            "--file", os.path.join(TMP, "mat/evidence.json"))
add("versions正向:指纹与对象候选", rc == 0 and d.get("ok")
    and d["files"][0].get("sha256") and d["files"][1].get("kind") == "json",
    str(d)[:200])
rc, d = run(AT, "survey", "--source", os.path.join(TMP, "mat/source.txt"),
            "--evidence", os.path.join(TMP, "mat/evidence.json"))
add("survey正向:无据退让S03分类正确", rc == 0 and d.get("ok")
    and "S03" in d["unsupported"] and "S02" in d["supported"]
    and "S04" in d["supported"], str(d)[:200])
import io as _io, zipfile as _zip
_docx = os.path.join(TMP, "mat", "note.docx")
with _zip.ZipFile(_docx, "w") as z:
    z.writestr("[Content_Types].xml", "x")
    z.writestr("word/document.xml",
               '<?xml version="1.0"?><w:document><w:body>'
               "<w:p><w:r><w:t>我认为第 3 段的推广说法证据不足。</w:t></w:r></w:p>"
               "<w:p><w:r><w:t>请保留原作者的限定句。</w:t></w:r></w:p>"
               "</w:body></w:document>")
rc, d = run(AT, "quote", "--quoted", _docx, "--text",
            "我认为第 3 段的推广说法证据不足。请保留原作者的限定句。")
add("docx正向:zip+document.xml 抽取后照录核对", rc == 0 and d.get("ok"), str(d)[:200])

# M30 照录 docx 内容被删一段
rc, d = run(AT, "quote", "--quoted", _docx, "--text",
            "我认为第 3 段的推广说法证据不足。")
add("变异M30:docx 引文漏句被抓", rc == 1 and any(
    f["rule"] == "quote_missing" for f in d["fails"]), str(d["fails"])[:200])

ok = sum(1 for _, c, _ in checks if c)
print("=" * 60)
for n, c, dd in checks:
    print(("PASS" if c else "FAIL"), n, ("" if c else "| " + dd))
print("=" * 60)
print("total %d/%d" % (ok, len(checks)))
print("TMP=%s" % TMP)
sys.exit(0 if ok == len(checks) else 1)
