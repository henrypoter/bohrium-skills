#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gate_tool：一条命令跑通整轮闭环（仅标准库）。

用法：
  python3 scripts/gate_tool.py run --manifest turn.json --out-dir /app/output [--fail-open]

manifest 见 templates/turn_manifest.json。对每一轮：
  1 校验 frame.json（动作/对象/版本/范围/澄清，逐字引文回当轮原文）；
  2 按交付件用途分派机检：faithful_render→fidelity，quote→quote，
    clean→clean，judge_only→scope/无改写稿，全部带句子定位符；
  3 未来请求泄漏核对：当轮及交付文本不得出现后续轮次请求原话；
  4 汇总为题面统一外层字段 case_id / result / evidence / status / uncertainties，
    写 result.json（+ gate_report.json）。任何 fail 未处置 → status=partial 且 exit 1。
"""
import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boundary_lib as B
import frame_tool
import audit_tool
import deliver_tool

HERE = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.dirname(HERE)
sys.path.insert(0, PARENT)


def cmd_run(a):
    man = B.read_json(a.manifest)
    mdir = os.path.dirname(os.path.abspath(a.manifest))
    outdir = os.path.abspath(a.out_dir or os.path.join(mdir, "out"))
    os.makedirs(outdir, exist_ok=True)
    case_id = man.get("case_id")
    turns = man.get("turns") or []
    future = []          # 未来轮请求原话，用于泄漏核对
    evidence, uncer, fails = [], [], []
    status = "complete"
    turn_reports = []
    for ti, t in enumerate(turns):
        tid = t.get("id") or ("T%02d" % (ti + 1))
        later = [x.get("request_text") for x in turns[ti + 1:] if x.get("request_text")]
        future.extend(later)
        rep = {"turn": tid, "checks": []}

        def note(rule, obj, ok=True, loc=None, quote=None, src=None):
            rep["checks"].append({"rule": rule, "ok": ok})
            if ok:
                if quote:
                    evidence.append({"turn": tid, "rule": rule, "source": src,
                                     "locator": loc, "quote": quote[:160]})
            else:
                fails.append({"turn": tid, "rule": rule, "detail": obj})

        # --- frame ---
        fp = t.get("frame")
        frame_path = os.path.join(mdir, fp) if fp else None
        if frame_path and os.path.exists(frame_path):
            code, res = _run_frame(frame_path)
            for f in res.get("fails", []):
                fails.append({"turn": tid, "rule": "frame:" + f.get("rule", "?"),
                              "detail": f.get("detail") or f.get("items") or f})
            rep["checks"].append({"rule": "frame_check", "ok": res.get("ok")})
            frame = B.read_json(frame_path)
            turn_full = frame.get("turn_text") or ""
            for d in frame.get("deliverables", []):
                if d.get("user_quote"):
                    loc = d.get("quote_locator")
                    if not loc:
                        for si, ss in B.sentences(turn_full):
                            if B.norm_key(d["user_quote"]) in B.norm_key(ss):
                                loc = "S%02d" % si
                                break
                    evidence.append({"turn": tid, "rule": "user_authorization_quote",
                                     "source": t.get("turn_file") or "turn_text",
                                     "locator": loc or "S01",
                                     "quote": d["user_quote"][:160]})
        else:
            fails.append({"turn": tid, "rule": "frame_missing",
                          "detail": "该轮未产出 frame.json，无法核对动作/对象/版本/范围"})
            frame = None

        # --- 交付件机检 ---
        for d in t.get("deliverables", []):
            did = d.get("id", "?")
            kind = d.get("kind")
            ffile = os.path.join(mdir, d["file"]) if d.get("file") else None
            if d.get("clarify"):
                q = (d.get("question") or "").strip()
                note("clarify_question_present", q or "声明需澄清但没有问题句",
                     ok=bool(q), loc=d.get("trigger_locator"),
                     quote=d.get("trigger_quote"),
                     src=t.get("turn_file") or "turn_text")
                if d.get("file") or d.get("text"):
                    fails.append({"turn": tid, "rule": "guess_draft_delivered",
                                  "detail": "%s 轮既澄清又交付稿（猜测稿）" % did})
                else:
                    note("no_guess_draft", None, ok=True)
                continue
            if kind == "judge_only":
                if ffile or d.get("text"):
                    fails.append({"turn": tid, "rule": "judge_only_delivered_rewrite",
                                  "detail": "只作判断的一轮交出了改写稿"})
                else:
                    note("judgment_delivered", None, ok=True,
                         loc=d.get("answer_locator"), quote=d.get("answer_quote"))
                continue
            if not ffile or not os.path.exists(ffile):
                fails.append({"turn": tid, "rule": "deliverable_missing",
                              "detail": "%s 交付文件不存在: %s" % (did, d.get("file"))})
                continue
            ev_path = None
            if d.get("evidence"):
                ev_path = d["evidence"] if os.path.isabs(d["evidence"]) \
                    else os.path.join(mdir, d["evidence"])
            ns = argparse.Namespace(source=d.get("source"), quoted=d.get("quoted"),
                                   deliverable=ffile, text=None, evidence=ev_path,
                                   out=None, pkg=PARENT, frame=frame_path,
                                   materials_dir=[mdir], source_id=None,
                                   mode=d.get("mode", "auto"),
                                   max_paragraphs=d.get("max_paragraphs"),
                                   base=d.get("base"), edited=ffile,
                                   authorized=d.get("authorized_edits"),
                                   require_changed=d.get("require_changed", False))
            if kind == "faithful_render":
                code, res = _run(audit_tool.cmd_fidelity, ns)
            elif kind == "quote":
                ns.quoted = ns.quoted or ns.source
                code, res = _run(audit_tool.cmd_quote, ns)
            elif kind == "clean":
                code, res = _run(audit_tool.cmd_clean, ns)
            elif kind == "scope_edit":
                code, res = _run(audit_tool.cmd_scope, ns)
            else:
                fails.append({"turn": tid, "rule": "unknown_kind",
                              "detail": "%s kind=%r" % (did, kind)})
                continue
            rep["checks"].append({"rule": "%s:%s" % (did, kind), "ok": res.get("ok")})
            for f in res.get("fails", []):
                fails.append({"turn": tid, "rule": "%s:%s" % (did, f.get("rule", "?")),
                              "detail": f})
            for w in res.get("warns", []) or []:
                uncer.append("%s/%s: %s" % (tid, did, w.get("rule")))
            if res.get("ok"):
                note("%s_verified" % kind, None, ok=True, loc=d.get("locator", "P01"),
                     quote=d.get("anchor_quote") or "", src=d.get("source") or d.get("quoted"))
        # --- 未来请求泄漏 ---
        texts = [t.get("request_text", "")]
        for d in t.get("deliverables", []):
            p = os.path.join(mdir, d["file"]) if d.get("file") else None
            if p and os.path.exists(p):
                texts.append(B.read_text(p))
        blob = B.norm_key("\n".join(texts))
        leaked = [x for x in later if B.norm_key(x) and B.norm_key(x) in blob]
        _rt = (t.get("request_text") or "").strip()
        _fs = B.sentences(_rt)
        note("no_future_request_leak", "出现后续轮次请求原话: %s" % leaked[:1],
             ok=not leaked, loc=("S%02d" % _fs[0][0]) if _fs else "S01",
             quote=(_fs[0][1] if _fs else _rt)[:160],
             src=t.get("turn_file") or "turn_text")
        turn_reports.append(rep)

    if fails:
        status = "partial"
        for f in fails:
            uncer.append("未处置: %s/%s -> %s" % (f["turn"], f["rule"],
                          json.dumps(f["detail"], ensure_ascii=False)[:160]))
    if turns and all(t.get("clarify_expected") for t in turns):
        status = "clarify"
    res_json = {
        "case_id": case_id,
        "skill_version": B.LIB_VERSION,
        "result": {"turns": [{"turn": r["turn"], "checks": r["checks"]} for r in turn_reports],
                   "deliverables": [d.get("id") for t in turns for d in t.get("deliverables", [])]},
        "evidence": evidence,
        "status": status,
        "uncertainties": uncer,
        "materials": {k: (v if os.path.isabs(v) else os.path.abspath(os.path.join(mdir, v)))
                        for k, v in (man.get("materials") or {}).items()},
        "gate_fails": fails,
    }
    if man.get("gain"):
        res_json["gain"] = man["gain"]
    rp = os.path.join(outdir, "result.json")
    B.write_json(res_json, rp)
    vcode, vres = _run(deliver_tool.cmd_result,
                       argparse.Namespace(file=rp, out=None, pkg=PARENT))
    B.write_json({"case_id": case_id, "status": status, "fails": fails,
                  "contract_check": vres, "warns": uncer, "turns": turn_reports},
                 os.path.join(outdir, "gate_report.json"))
    B.emit({"ok": not fails and vcode == 0, "status": status, "result_json": rp,
            "fails": len(fails), "contract_fails": len(vres.get("fails", []) or []),
            "evidence_items": len(evidence),
            "first_fails": [f["rule"] for f in fails][:6]})
    return 0 if (not fails and vcode == 0) else 1


def _run(fn, ns):
    old = sys.stdout
    r, w = os.pipe()
    sys.stdout = os.fdopen(w, "w", encoding="utf-8")
    code = 0
    try:
        try:
            code = fn(ns)
        finally:
            sys.stdout.close()
    except SystemExit as e:
        code = int(e.code or 0)
    finally:
        sys.stdout = old
    text = os.fdopen(r, "r", encoding="utf-8").read()
    try:
        return code, json.loads(text)
    except Exception:
        return code, {"raw": text.strip()[:500]}


def _run_frame(frame_path):
    return _run(frame_tool.cmd_check, argparse.Namespace(frame=frame_path, out=None,
                                                         pkg=PARENT))


def cmd_contract(a):
    """打印题面统一外层字段与 gate 规则清单，供 Agent 自检（不产出文件）。"""
    B.emit({"outer_fields": deliver_tool.REQUIRED_OUTER,
            "status_enum": deliver_tool.STATUS_ENUM,
            "frame_rules": ["action_enum", "quote_not_in_turn", "scope_locator_format",
                            "scope_locator_missing", "faithful_with_edit_auth",
                            "switch_not_followed", "source_not_attached",
                            "source_hash_mismatch", "clarify_and_produce",
                            "underspecified_unresolved", "judge_only_produced_text",
                            "shape_violation", "carryover_declared", "quote_locator"],
            "audit_rules": ["sentence_missing", "number_lost", "negation_collapsed",
                            "hedging_collapsed", "content_added", "paragraph_limit",
                            "quote_missing", "quote_altered", "verbatim_resubmission",
                            "supported_content_lost", "unsupported_hedge_left",
                            "fabricated_number", "out_of_scope_edit",
                            "authorized_not_changed"],
            "gate_rules": ["frame_missing", "deliverable_missing", "clarify_question_present",
                           "guess_draft_delivered", "judge_only_delivered_rewrite",
                           "no_future_request_leak", "unknown_kind"],
            "lib_version": B.LIB_VERSION})
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gate_tool.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--manifest", required=True)
    r.add_argument("--out-dir"); r.add_argument("--fail-open", action="store_true")
    r.set_defaults(fn=cmd_run)
    c = sub.add_parser("contract"); c.set_defaults(fn=cmd_contract)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
