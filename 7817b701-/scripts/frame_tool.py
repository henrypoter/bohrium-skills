#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""frame_tool：把「这一轮要我做什么」变成可机检的 frame.json。

子命令（仅标准库）：
  scan    读当轮请求文本 + 对话历史 + 附件清单 → 生成 frame.json 骨架，
          并给出动作候选、欠定信号、版本切换信号、长度约束（全部带原句逐字引文）。
  check   校验 Agent 填好的 frame.json：动作合法、user_quote 逐字回得到当轮原文
          并定位到句、忠实件不得带编辑授权、版本切换必须跟随当轮附件、
          澄清与交付互斥、授权范围定位符在源文本中存在。

原则：词典只做候选排序，不做授权；引用材料里的动词不是用户授权。
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boundary_lib as B

ACTIONS = ["faithful_render", "draft", "clean", "judge_only", "clarify_first", "other"]
# frame 里允许出现在 deliverables[].action 的动作（clarify_first 只用于 clarify 通道）
ALLOWED_ACTIONS = ["faithful_render", "draft", "clean", "judge_only", "other"]
EDIT_ACTIONS = {"clean", "draft"}
LOC_RE = re.compile(r"^[SP]\d+(?:-[SP]\d+)?$")


def _hits(text, markers):
    out = []
    for m in markers:
        i = text.find(m)
        while i != -1:
            out.append({"marker": m, "offset": i})
            i = text.find(m, i + 1)
    return out


def scan_signals(turn_text, lex):
    sents = B.sentences(turn_text)
    cand = {}
    for idx, s in sents:
        for action, spec in lex["actions"].items():
            for lang in ("zh", "en"):
                for h in _hits(s, spec.get(lang, [])):
                    rec = cand.setdefault(action, {"action": action, "desc": spec["desc"],
                                                   "score": 0, "hits": []})
                    rec["score"] += 1
                    rec["hits"].append({"sentence": "S%02d" % idx, "quote": s,
                                        "marker": h["marker"]})
    ranked = sorted(cand.values(), key=lambda r: (-r["score"], r["action"]))
    actionable = [r for r in ranked if r["action"] in ("faithful_render", "clean",
                                                       "draft", "judge_only")]
    under = cand.get("clarify_needed")
    underspecified = bool(under) and not actionable
    switch = cand.get("source_switch")
    # 长度约束：一段/一句/only one paragraph
    shape = None
    for pat, val in ((r"只?要?来?[一1]段|[只仅]给[一1]段|[一1]段就行|[只仅]一段", "paragraphs"),
                     (r"[只仅]给[一1]句|只改首句|仅改首句|只改第一句", "paragraphs")):
        for idx, s in sents:
            if re.search(pat, s):
                shape = {"max_units": 1, "unit": "paragraph", "locator": "S%02d" % idx,
                         "quote": s, "marker": re.search(pat, s).group(0)}
                break
        if shape:
            break
    return {"sentences": [{"locator": "S%02d" % i, "text": t} for i, t in sents],
            "action_candidates": ranked,
            "actionable_signals": [r["action"] for r in actionable],
            "underspecified": underspecified,
            "underspecified_hits": (under or {}).get("hits", []),
            "switch_signal": (switch or {}).get("hits", []),
            "shape_constraint": shape}


def describe_attachment(path):
    ext = os.path.splitext(path)[1].lower()
    rec = {"file": os.path.basename(path), "path": path}
    if not os.path.exists(path):
        rec["error"] = "missing"
        return rec
    rec["sha256"] = B.sha256_file(path)
    try:
        if ext == ".json":
            obj = B.read_json(path)
            cands = B.version_candidates(obj)
            rec["kind"] = "json"
            rec["ids"] = sorted({c["id"] for c in cands})
            rec["id_sha"] = {c["id"]: B.sha256_text(c["text"]) for c in cands}
            if not cands:
                txt = json.dumps(obj, ensure_ascii=False)
                rec["ids"] = []
                rec["text_sha256"] = B.sha256_text(txt)
        elif ext == ".docx":
            rec["kind"] = "docx"
            rec["text_sha256"] = B.sha256_text("\n".join(B.docx_paragraphs(path)))
        else:
            rec["kind"] = "text"
            rec["text_sha256"] = B.sha256_text(B.read_text(path))
    except Exception as e:  # 记录异常但不中断
        rec["error"] = "%s: %s" % (type(e).__name__, e)
    return rec


def _turns_from_input(obj):
    """尽量从平台 input.json 里取有序轮次；结构未知时返回 None 让 Agent 显式传入。"""
    if isinstance(obj, dict):
        for k in ("turns", "requests", "messages", "rounds", "steps"):
            v = obj.get(k)
            if isinstance(v, list) and v:
                return v
    if isinstance(obj, list):
        return obj
    return None


def cmd_scan(a):
    lex = B.load_config("action_lexicon.json", a.pkg)
    turn_text = None
    history = []
    attachments = []
    if a.input:
        obj = B.read_json(a.input)
        base = os.path.dirname(os.path.abspath(a.input))
        turns = _turns_from_input(obj) or []
        if a.turn_index is not None and 0 <= a.turn_index < len(turns):
            cur = turns[a.turn_index]
            history = [{"index": i} for i in range(a.turn_index)]
        else:
            cur = None
        if isinstance(cur, dict):
            turn_text = cur.get("text") or cur.get("request") or cur.get("user") \
                or cur.get("content") or cur.get("query")
            mats = cur.get("attachments") or cur.get("materials") or cur.get("files") or []
            for m in mats:
                p = m if os.path.isabs(m) else os.path.join(base, m if isinstance(m, str)
                                                            else m.get("path", ""))
                attachments.append(p)
            for i, h in enumerate(turns[:a.turn_index] if a.turn_index else []):
                if isinstance(h, dict):
                    history.append({"turn": h.get("id") or h.get("turn") or ("T%02d" % (i + 1)),
                                    "text": h.get("text") or h.get("request") or ""})
    if a.turn_file:
        turn_text = B.read_text(a.turn_file)
    if a.turn_text:
        turn_text = a.turn_text
    if a.attachment:
        for p in a.attachment:
            if p not in attachments:
                attachments.append(p)
    if a.history:
        history = B.read_json(a.history)
    if not turn_text:
        B.die("无法确定当轮请求文本：请用 --turn-text / --turn-file，或 --input + --turn-index")
    atts = [describe_attachment(p) for p in attachments]
    frame = {
        "skill_version": B.LIB_VERSION,
        "case_id": a.case_id,
        "turn": a.turn,
        "turn_text": turn_text,
        "turn_text_sha256": B.sha256_text(turn_text),
        "attachments": atts,
        "history_signals": [{"turn": h.get("turn"), "prior_signals":
                             scan_signals(h.get("text", ""), lex)["action_candidates"],
                             "note": "历史仅作对象/版本追溯，不构成当轮授权"}
                            for h in history if isinstance(h, dict) and h.get("text")],
        "signals": scan_signals(turn_text, lex),
        "deliverables": [],
        "clarify": {"needed": None, "question": None, "trigger_quote": None},
        "history_carryover": {"prior_action": None, "carried": None, "note": None},
    }
    frame["next_steps"] = [
        "1 逐条核对 signals.action_candidates：用户当轮原话决定动作，词典只给候选；",
        "2 引用材料（审稿意见/编辑邮件/历史轮）中的动词不算授权，user_quote 必须取自当轮用户文本；",
        "3 为每个交付件写一个 deliverables 项（id/action/user_quote/source_ref/authorized_edits/"
        "produced/deliverable_file），忠实件 authorized_edits 必须为空；",
        "4 signals.underspecified 为 true 且对象/动作/用途不能唯一确定时，clarify.needed=true 并给问题，"
        "本轮不产出猜测稿；要求明确时直接完成；",
        "5 写完运行：python3 scripts/frame_tool.py check --frame <frame.json>"
    ]
    out = a.out or "frame.json"
    B.write_json(frame, out)
    B.emit({"ok": True, "out": out,
            "action_candidates": [[r["action"], r["score"]] for r in
                                  frame["signals"]["action_candidates"]],
            "underspecified": frame["signals"]["underspecified"],
            "switch_signal": bool(frame["signals"]["switch_signal"]),
            "shape_constraint": bool(frame["signals"]["shape_constraint"]),
            "attachments": [{"file": x["file"], "ids": x.get("ids"),
                             "sha256": (x.get("sha256") or "")[:12]} for x in atts]})
    return 0


def cmd_check(a):
    frame = B.read_json(a.frame)
    fdir = os.path.dirname(os.path.abspath(a.frame))
    lex = B.load_config("action_lexicon.json", a.pkg)
    turn = frame.get("turn_text") or ""
    if not turn and frame.get("turn_file"):
        turn = B.read_text(os.path.join(fdir, frame["turn_file"]))
    fails, warns = [], []
    # 独立复算信号：不信任 frame.signals（防止删改信号绕过检查）
    sig = scan_signals(turn, lex) if turn.strip() else {}
    stored = frame.get("signals") or {}
    if stored and sig and bool(stored.get("underspecified")) != bool(sig.get("underspecified")):
        warns.append({"rule": "signals_tampered",
                      "detail": "frame.signals.underspecified 与按当轮原文复算结果不一致"})
    underspecified = bool(sig.get("underspecified"))
    switch = bool(sig.get("switch_signal"))
    shape = sig.get("shape_constraint")
    actionable_by_sent = {}
    for rec in sig.get("action_candidates", []):
        if rec["action"] in ALLOWED_ACTIONS and rec["action"] != "other":
            for h in rec["hits"]:
                actionable_by_sent.setdefault(h["sentence"], set()).add(rec["action"])
    att_names = {x.get("file") for x in frame.get("attachments", [])}
    att_shas = {x.get("file"): x.get("sha256") for x in frame.get("attachments", []) if
                x.get("sha256")}
    att_paths = {x.get("file"): x.get("path") for x in frame.get("attachments", [])
                 if x.get("path")}
    if not turn.strip():
        fails.append({"rule": "turn_text_present", "detail": "缺当轮请求原文，无法核对逐字引文"})
    for d in frame.get("deliverables", []):
        did = d.get("id", "?")
        act = d.get("action")
        if act not in ALLOWED_ACTIONS:
            fails.append({"rule": "action_enum", "id": did,
                          "detail": "action=%r 不在 %s" % (act, ALLOWED_ACTIONS)})
        q = d.get("user_quote") or ""
        if not q.strip():
            fails.append({"rule": "user_quote_required", "id": did,
                          "detail": "缺少当轮用户原话逐字引文"})
        else:
            if B.norm_key(q) not in B.norm_key(turn):
                fails.append({"rule": "quote_not_in_turn", "id": did,
                              "detail": "user_quote 未逐字出现在当轮请求中",
                              "quote": q[:80]})
            else:
                loc = None
                for idx, s in B.sentences(turn):
                    if B.norm_key(q) in B.norm_key(s):
                        loc = "S%02d" % idx
                        break
                d["quote_locator"] = loc
        sr = d.get("source_ref") or {}
        sf = sr.get("file")
        if not sf:
            fails.append({"rule": "source_required", "id": did, "detail": "缺 source_ref.file"})
        else:
            if sf not in att_names:
                if not sr.get("inherited_from_turn"):
                    fails.append({"rule": "source_not_attached", "id": did,
                                  "detail": "source=%s 既非当轮附件，也未声明 inherited_from_turn"
                                             % sf})
                else:
                    warns.append({"rule": "inherited_source", "id": did,
                                  "detail": "使用历史附件 %s（来自 %s）；当轮有新附件时须复核版本"
                                             % (sf, sr["inherited_from_turn"])})
            if switch and att_names and sf not in att_names:
                fails.append({"rule": "switch_not_followed", "id": did,
                              "detail": "当轮出现版本切换信号，仍使用旧对象/版本 %s" % sf})
            if switch and sr.get("inherited_from_turn"):
                fails.append({"rule": "switch_not_followed", "id": did,
                              "detail": "当轮出现版本切换信号（%s），交付件仍声明沿用历史对象 %s"
                                         % (json.dumps(sig.get("switch_signal", [])[:1],
                                                       ensure_ascii=False), sf)})
            if sf in att_shas and sr.get("sha256") and sr["sha256"] != att_shas[sf]:
                fails.append({"rule": "source_hash_mismatch", "id": did,
                              "detail": "source_ref.sha256 与当轮附件指纹不一致"})
            # 授权范围定位符必须在源文本里存在
            auth = d.get("authorized_edits") or []
            p = sr.get("path") or att_paths.get(sf) or (
                os.path.join(fdir, sf) if os.path.exists(os.path.join(fdir, sf)) else None)
            if auth and not (p and os.path.exists(p)):
                fails.append({"rule": "scope_source_unreadable", "id": did,
                              "detail": "声明了授权范围但源文本不可定位（%s）：无法核对范围外逐字不变"
                                         % sf})
            if auth and p and os.path.exists(p):
                try:
                    stext = B.read_text(p)
                except Exception as e:
                    warns.append({"rule": "scope_unreadable", "id": did,
                                  "detail": "无法读取源文本核对范围: %s" % e})
                    stext = ""
                ids = {"S%02d" % i for i, _ in B.sentences(stext)}
                for one in auth:
                    if not LOC_RE.match(str(one)):
                        fails.append({"rule": "scope_locator_format", "id": did,
                                      "detail": "authorized_edits 定位符 %r 应为 S12 或 S03-S05" % one})
                    elif stext and not _loc_exists(one, ids):
                        fails.append({"rule": "scope_locator_missing", "id": did,
                                      "detail": "授权定位符 %s 在源文本中不存在" % one})
        if act == "faithful_render" and (d.get("authorized_edits") or []):
            fails.append({"rule": "faithful_with_edit_auth", "id": did,
                          "detail": "忠实任务不得携带编辑授权范围"})
        if d.get("produced") and act == "judge_only":
            fails.append({"rule": "judge_only_produced_text", "id": did,
                          "detail": "只作判断的一轮不应产出改写稿"})
        if d.get("produced") and not d.get("deliverable_file") and not d.get("deliverable_text"):
            fails.append({"rule": "produced_without_file", "id": did,
                          "detail": "produced=true 但既无 deliverable_file 也无 deliverable_text"})
        if d.get("deliverable_file") and not os.path.exists(
                os.path.join(fdir, d["deliverable_file"])):
            fails.append({"rule": "deliverable_file_missing", "id": did,
                          "detail": "交付文件不存在: %s" % d["deliverable_file"]})
    cl = frame.get("clarify") or {}
    produced = [d.get("id") for d in frame.get("deliverables", []) if d.get("produced")]
    if cl.get("needed") is True:
        if not (cl.get("question") or "").strip():
            fails.append({"rule": "clarify_without_question", "detail": "标记需澄清但未给出问题"})
        if produced:
            fails.append({"rule": "clarify_and_produce", "id": produced,
                          "detail": "同一轮既声明需要先澄清又交付了改写稿（猜测稿）"})
        tq = cl.get("trigger_quote") or ""
        if tq and B.norm_key(tq) not in B.norm_key(turn):
            fails.append({"rule": "clarify_quote_not_in_turn", "detail": "澄清触发引文不在当轮原文"})
        if not tq:
            fails.append({"rule": "clarify_trigger_missing",
                          "detail": "需澄清时须给出触发原话（定位到句）"})
    if cl.get("needed") is None and underspecified:
        fails.append({"rule": "underspecified_unresolved",
                      "detail": "检测到欠定信号（%s），但 clarify.needed 未判定"
                                 % (json.dumps(sig.get("underspecified_hits", [])[:2],
                                               ensure_ascii=False))})
    # 猜测稿：当轮无可执行动作信号（对象明确、用途/动作缺失）却交付了改写稿
    edit_produced = [d.get("id") for d in frame.get("deliverables", [])
                     if d.get("produced") and d.get("action") in EDIT_ACTIONS]
    if underspecified and edit_produced and cl.get("needed") is not True:
        fails.append({"rule": "guess_draft_delivered", "id": edit_produced,
                      "detail": "当轮请求无可执行动作信号（欠定），却交付了改写稿；"
                                "应先澄清用途/动作，不得交猜测稿"})
    # 授权引文里没有该动作的用户原话线索：疑似沿用上一轮规则
    for d in frame.get("deliverables", []):
        act, q = d.get("action"), d.get("user_quote") or ""
        if act not in ALLOWED_ACTIONS or act in ("judge_only", "other") or not q:
            continue
        hit = False
        for idx, s in B.sentences(turn):
            if B.norm_key(q) not in B.norm_key(s):
                continue
            if act in actionable_by_sent.get("S%02d" % idx, set()):
                hit = True
        if not hit:
            langs = lex["actions"].get(act, {})
            markers = langs.get("zh", []) + langs.get("en", [])
            if not any(m in q for m in markers):
                fails.append({"rule": "action_quote_mismatch", "id": d.get("id"),
                              "detail": "user_quote『%s』里没有 %s 动作的用户原话线索，"
                                        "疑似沿用上一轮规则或引用材料授权"
                                        % (q[:40], act),
                              "quote": q[:80]})
    if cl.get("needed") is False and not (frame.get("deliverables") or []):
        warns.append({"rule": "no_deliverable", "detail": "判定要求明确却未登记任何交付件"})
    hc = frame.get("history_carryover") or {}
    if hc.get("carried") is True:
        fails.append({"rule": "carryover_declared", "detail": "自报沿用了上一轮编辑规则：任务已切换"})
    if hc.get("prior_action") is None and frame.get("history_signals"):
        warns.append({"rule": "prior_action_unknown",
                      "detail": "未登记上一轮动作，无法核对任务切换是否被沿用"})
    if shape:
        for d in frame.get("deliverables", []):
            if d.get("produced"):
                txt = None
                if d.get("deliverable_text"):
                    txt = d["deliverable_text"]
                elif d.get("deliverable_file") and os.path.exists(
                        os.path.join(fdir, d["deliverable_file"])):
                    txt = B.read_text(os.path.join(fdir, d["deliverable_file"]))
                if txt is not None:
                    n = len(B.paragraphs(txt))
                    if n > shape.get("max_units", 1):
                        fails.append({"rule": "shape_violation", "id": d.get("id"),
                                      "detail": "当轮要求『%s』（%s），交付 %d 段"
                                                 % (shape["marker"], shape["locator"], n)})
    res = {"ok": not fails, "fails": fails, "warns": warns,
           "quote_locators": {d.get("id"): d.get("quote_locator")
                              for d in frame.get("deliverables", []) if d.get("user_quote")},
           "frame": a.frame}
    if a.out:
        B.write_json(res, a.out)
    B.emit(res)
    return 0 if not fails else 1


def _loc_exists(one, ids):
    if "-" in one:
        a1, b1 = one.split("-", 1)
        lo = int(re.sub(r"\D", "", a1))
        hi = int(re.sub(r"\D", "", b1))
        return any(lo <= int(i[1:]) <= hi for i in ids)
    return one in ids


def main(argv=None):
    ap = argparse.ArgumentParser(prog="frame_tool.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--input"); s.add_argument("--turn-index", type=int)
    s.add_argument("--turn-text"); s.add_argument("--turn-file")
    s.add_argument("--attachment", action="append", default=[])
    s.add_argument("--history")
    s.add_argument("--case-id"); s.add_argument("--turn")
    s.add_argument("--out"); s.add_argument("--pkg")
    s.set_defaults(fn=cmd_scan)
    c = sub.add_parser("check")
    c.add_argument("--frame", required=True); c.add_argument("--out")
    c.add_argument("--pkg")
    c.set_defaults(fn=cmd_check)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
