#!/usr/bin/env python3
"""Same-input / same-budget gain comparison (stdlib only).

Usage:
  python3 scripts/gain_report.py gain --baseline BASE.json --skill SKILL.json
      [--out /app/work/gain_report.json] [--baseline-requests N]
      [--skill-requests N] [--baseline-seconds S] [--skill-seconds S]

BASE.json / SKILL.json are result.json files produced on the SAME case: the
baseline one by a plain agent (no Skill), the other by this Skill. The command
verifies that the two runs really share the same input identity before it
reports anything, then derives quality and efficiency deltas only from fields
present in the two files. Missing evidence => state=unknown, never an invented
improvement. Copy the printed "compute_command" into the report so reviewers
can re-run it.
"""
import argparse
import json
import os
import sys

GAIN_VERSION = "1.0.0"
QUALITY_METRICS = [
    ("cards_total", "higher", "证据卡数（含定位的取数条目）"),
    ("paragraph_located", "higher", "定位到段落的条目数"),
    ("sentence_located", "higher", "定位到句子的条目数"),
    ("traceable_pct", "higher", "可回链比例 %"),
    ("hard_errors", "lower", "硬错误数（假引文/错位定位/编造数值）"),
    ("advisory_issues", "lower", "判定告警数（强行合并/缺失当否定等）"),
    ("unreported_gap_disclosed", "higher", "显式记录的未报告缺口数"),
    ("conflict_relations", "higher", "结论关系判定条数"),
    ("unresolved_conflicts_disclosed", "higher", "如实保留的无法归因冲突数"),
    ("excluded_docs_declared", "higher", "显式声明的主题/版本排除数"),
    ("contract_complete_pct", "higher", "output_contract 非空字段比例 %"),
]


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def src_map(res):
    out = {}
    for s in res.get("sources", []) or []:
        did = s.get("source_document_id")
        if did:
            out[did] = str(s.get("content_sha256") or "")
    return out


def metrics(res):
    """Pull observable quality counters out of one result.json.

    Unknown values stay None so the comparison reports "not comparable"
    instead of silently treating them as zero.
    """
    gaps = res.get("gaps", []) or []
    relations = res.get("relations", []) or []
    audit = res.get("document_audit", {}) or {}
    trace = res.get("traceability", {}) or {}
    cards = trace.get("cards_total")
    if cards is None:
        cards = res.get("cards")
    p_loc = trace.get("paragraph_located")
    s_loc = trace.get("sentence_located")
    errors = res.get("validation_errors", []) or []
    issues = res.get("validation_issues", []) or []
    contract = res.get("contract", {}) or {}
    m = {
        "cards_total": cards,
        "paragraph_located": p_loc,
        "sentence_located": s_loc,
        "traceable_pct": (round(100.0 * (p_loc or 0) / cards, 1)
                          if cards else None),
        "hard_errors": len(errors) if res.get("validation_errors") is not None
                       else None,
        "advisory_issues": len(issues) if res.get("validation_issues")
                           is not None else None,
        "unreported_gap_disclosed": len(gaps) if res.get("gaps") is not None
                                   else None,
        "conflict_relations": len(relations) if res.get("relations")
                              is not None else None,
        "unresolved_conflicts_disclosed":
            len(audit.get("unresolved_conflicts", [])) if audit else None,
        "excluded_docs_declared":
            len(audit.get("excluded_documents", [])) if audit else None,
        "contract_complete_pct":
            (round(100.0 * sum(1 for v in contract.values()
                               if v not in (None, "", [])) / len(contract), 1)
             if contract else None),
        "status": res.get("status"),
    }
    return m


def same_input(base, skill):
    """Fair-comparison gate: identical case identity and material hashes."""
    reasons = []
    bc, sc = base.get("case_id"), skill.get("case_id")
    if not bc or not sc or bc != sc:
        reasons.append("case_id 不同或缺失: %r vs %r" % (bc, sc))
    bm, sm = src_map(base), src_map(skill)
    if not bm or not sm:
        reasons.append("至少一侧缺少 sources[].content_sha256，无法确认同材料")
    else:
        only_b = sorted(set(bm) - set(sm))
        only_s = sorted(set(sm) - set(bm))
        if only_b or only_s:
            reasons.append("论文集合不同: 仅基线 %s / 仅Skill %s"
                           % (only_b, only_s))
        else:
            diff = sorted(d for d in bm if bm[d] != sm[d])
            if diff:
                reasons.append("同名论文材料内容摘要不一致: %s" % diff)
    return reasons


def build(base, skill, extra):
    reasons = same_input(base, skill)
    mb, ms = metrics(base), metrics(skill)
    per_doc, improved, worse, unknown = [], 0, 0, 0
    for key, direction, desc in QUALITY_METRICS:
        b, s = mb.get(key), ms.get(key)
        if b is None or s is None:
            unknown += 1
            per_doc.append({"metric": key, "desc": desc, "baseline": b,
                            "skill": s, "delta": None, "verdict": "unknown"})
            continue
        delta = round(s - b, 2) if isinstance(b, (int, float)) else None
        if delta is None or delta == 0:
            verdict = "equal"
        elif (delta > 0) == (direction == "higher"):
            verdict = "better"
            improved += 1
        else:
            verdict = "worse"
            worse += 1
        per_doc.append({"metric": key, "desc": desc, "direction": direction,
                        "baseline": b, "skill": s, "delta": delta,
                        "verdict": verdict})
    eff = {}
    for name, bk, sk in (("model_requests", "baseline_requests", "skill_requests"),
                         ("wall_seconds", "baseline_seconds", "skill_seconds")):
        b, s = extra.get(bk), extra.get(sk)
        if b is None or s is None:
            eff[name] = {"baseline": b, "skill": s, "delta": None,
                         "verdict": "unknown",
                         "note": "未记录，不虚构运行成本"}
        else:
            d = round(s - b, 2)
            eff[name] = {"baseline": b, "skill": s, "delta": d,
                         "verdict": "better" if d < 0 else
                                    ("worse" if d > 0 else "equal")}
    comparable = not reasons
    quality_verdict = ("not_comparable" if not comparable else
                       "quality_gain_observed" if (improved > worse and unknown
                                                   <= improved) else
                       "no_measured_gain" if improved <= worse else "mixed")
    return {
        "gain_version": GAIN_VERSION,
        "state": "measured" if comparable else "invalid_comparison",
        "comparable": comparable,
        "comparability_blockers": reasons,
        "fairness": {
            "same_case_id": bool(comparable),
            "same_paper_set_and_content_sha256": bool(comparable),
            "same_budget_declared": all(extra.get(k) is not None for k in
                                        ("baseline_requests", "skill_requests")),
            "note": "白板/基础 Agent 结果由平台提供；本命令只做同输入同口径的算术比较，"
                    "不宣称替代平台对照。",
        },
        "conditions": {
            "baseline_label": base.get("skill_version") and "skill" or
                              "baseline_agent",
            "skill_label": "multi-doc-compare %s" % (skill.get("skill_version")
                                                     or "unknown"),
            "baseline_run_id": base.get("run_id"), "skill_run_id":
                skill.get("run_id"),
        },
        "metrics": {"per_metric": per_doc,
                    "better": improved, "worse": worse, "unknown": unknown},
        "efficiency": eff,
        "verdict": quality_verdict,
        "evidence_pointers": [
            {"metric": row["metric"], "baseline": row["baseline"],
             "skill": row["skill"], "delta": row["delta"]}
            for row in per_doc if row["verdict"] in ("better", "worse")],
        "input_manifest": {
            "baseline": {"case_id": base.get("case_id"),
                         "sources": src_map(base)},
            "skill": {"case_id": skill.get("case_id"),
                      "sources": src_map(skill)}},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    g = sub.add_parser("gain")
    g.add_argument("--baseline", required=True)
    g.add_argument("--skill", required=True)
    g.add_argument("--out", default=None)
    g.add_argument("--baseline-requests", type=int, default=None)
    g.add_argument("--skill-requests", type=int, default=None)
    g.add_argument("--baseline-seconds", type=float, default=None)
    g.add_argument("--skill-seconds", type=float, default=None)
    args = ap.parse_args()
    try:
        base, skill = load(args.baseline), load(args.skill)
    except (OSError, ValueError) as exc:
        print(json.dumps({"gain_version": GAIN_VERSION, "ok": False,
                          "state": "error", "error": str(exc)},
                         ensure_ascii=False))
        return 1
    extra = {"baseline_requests": args.baseline_requests,
             "skill_requests": args.skill_requests,
             "baseline_seconds": args.baseline_seconds,
             "skill_seconds": args.skill_seconds}
    report = build(base, skill, extra)
    cmd = ("python3 scripts/gain_report.py gain --baseline %s --skill %s"
           % (args.baseline, args.skill)
           + ("".join(" --%s %s" % (f.replace("_", "-"), v)
                      for f, v in extra.items() if v is not None)))
    report["compute_command"] = cmd
    report["ok"] = report["state"] == "measured"
    path = args.out or os.path.join(os.path.dirname(os.path.abspath(
        args.skill)) or ".", "gain_report.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    report["written"] = path
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
