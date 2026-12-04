#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kg_gain.py -- measurable gain: base Agent vs this Skill on the same input.

The comparison is computed from *artifacts of the two runs*, not from prose:

    python3 scripts/kg_gain.py \
        --baseline /path/to/baseline_artifacts.json \
        --skill-graph /app/output/graph.json \
        --skill-check /app/output/check_report.json \
        --out /app/output/gain.json

baseline_artifacts.json is any JSON describing what the un-skilled agent
produced on the SAME case (same papers, same permissions).  Accepted shapes:

    {"graph": {...graph.json...}}
    {"metrics": {"nodes": N, "edges": M, ...}}
    {"result": {...result.json with graph_quality...}}

All fields the baseline did not produce are reported as null (unknown), never
as 0, so the gain block is honest.  The command that recomputes the comparison
is embedded in the output (gain.comparison_command).
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_core as K  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)


def metrics_from_graph(graph, check=None):
    nodes = K.as_list(graph.get("nodes"))
    edges = K.as_list(graph.get("edges"))
    dec = K.as_list((graph.get("alignment") or {}).get("decisions"))
    n_evid = sum(len(n.get("evidence", [])) for n in nodes)
    e_evid = sum(len(e.get("evidence", [])) for e in edges)
    total_q = n_evid + e_evid
    exact = sum(1 for n in nodes for e in n.get("evidence", []) if e.get("match") in ("exact", "partial"))
    exact += sum(1 for e in edges for ev in e.get("evidence", []) if ev.get("match") in ("exact", "partial"))
    typed = {e.get("type") for e in edges if e.get("type") and e.get("type") != "same_as"}
    und = graph.get("uncertainty") or {}
    m = {
        "nodes": len(nodes),
        "edges": len(edges),
        "evidence_slots": total_q,
        "quotes_verbatim_rate": round(exact / total_q, 4) if total_q else None,
        "nodes_with_evidence": sum(1 for n in nodes if n.get("evidence")),
        "edges_with_evidence": sum(1 for e in edges if e.get("evidence")),
        "relation_types_used": len(typed),
        "alignment_decisions": len(dec),
        "cross_paper_merges": sum(1 for d in dec if str(d.get("action", "")).lower() == "merge"),
        "conflicts_recorded": len(K.as_list(und.get("source_conflicts"))),
        "not_reported_recorded": len(K.as_list(und.get("not_reported"))),
        "cannot_determine_recorded": len(K.as_list(und.get("cannot_determine"))),
        "queries_executed": sum(1 for q in K.as_list(graph.get("queries")) if q.get("executed")),
        "duplicate_node_suspects": None,
    }
    if check:
        c = check.get("checks", {})
        m["check_errors"] = sum(v.get("errors", 0) for v in c.values())
        m["check_warnings"] = sum(v.get("warnings", 0) for v in c.values())
        dup = c.get("J_no_duplicate_nodes", {})
        m["duplicate_node_suspects"] = dup.get("errors", 0)
    return m


def extract_baseline(payload):
    """Return (metrics dict, provenance note)."""
    if not isinstance(payload, dict):
        return {}, "unusable baseline payload"
    if isinstance(payload.get("metrics"), dict):
        return dict(payload["metrics"]), "metrics provided by baseline artifact"
    if isinstance(payload.get("graph"), dict):
        return metrics_from_graph(payload["graph"]), "recomputed from baseline graph.json"
    if isinstance(payload.get("result"), dict):
        gq = payload["result"].get("graph_quality") or {}
        keys = ("nodes", "edges", "evidence_slots", "quotes_verbatim_rate", "nodes_with_evidence",
                "edges_with_evidence", "relation_types_used", "alignment_decisions",
                "cross_paper_merges", "conflicts_recorded", "not_reported_recorded",
                "cannot_determine_recorded", "queries_executed", "duplicate_node_suspects",
                "check_errors", "check_warnings")
        return {k: gq[k] for k in keys if k in gq}, \
            "taken from baseline result.json/graph_quality"
    if isinstance(payload.get("graph_quality"), dict):
        return extract_baseline({"result": payload})[0], "taken from graph_quality"
    return {}, "no recognizable baseline metrics"


DELTA_KEYS = [
    "nodes", "edges", "evidence_slots", "quotes_verbatim_rate", "nodes_with_evidence",
    "edges_with_evidence", "relation_types_used", "alignment_decisions",
    "cross_paper_merges", "conflicts_recorded", "not_reported_recorded",
    "cannot_determine_recorded", "queries_executed", "duplicate_node_suspects",
    "check_errors", "check_warnings",
]


def delta(base, skill):
    out = {}
    for k in DELTA_KEYS:
        b, s = base.get(k), skill.get(k)
        if isinstance(b, (int, float)) and isinstance(s, (int, float)):
            out[k] = {"baseline": b, "skill": s, "diff": round(s - b, 4),
                      "rel": (round((s - b) / b, 4) if b else None)}
        else:
            out[k] = {"baseline": b if b is not None else "unknown",
                      "skill": s if s is not None else "unknown", "diff": None, "rel": None}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="compute the measured gain block")
    ap.add_argument("--baseline", default="", help="baseline artifacts JSON (may be empty -> unknown)")
    ap.add_argument("--skill-graph", required=True)
    ap.add_argument("--skill-check", default="", help="kg_check report JSON for the skill run")
    ap.add_argument("--case-id", default="")
    ap.add_argument("--effort", default="", help="optional JSON with measured effort counters")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)

    graph = K.read_json(args.skill_graph)
    check = None
    if args.skill_check and os.path.isfile(args.skill_check):
        check = K.read_json(args.skill_check)
    skill_m = metrics_from_graph(graph, check)

    base_m, base_note = {}, "no baseline artifact provided -> baseline metrics unknown"
    if args.baseline and os.path.isfile(args.baseline):
        base_m, base_note = extract_baseline(K.read_json(args.baseline))

    cmd = ("python3 scripts/kg_gain.py --baseline %s --skill-graph %s %s--out gain.json"
           % (args.baseline or "<baseline_artifacts.json>", args.skill_graph,
              ("--skill-check %s " % args.skill_check) if args.skill_check else ""))

    effort = {}
    if args.effort and os.path.isfile(args.effort):
        effort = K.read_json(args.effort)

    gain = {
        "method": "same-case comparison: identical papers, identical task statement; "
                  "baseline = agent without this skill; skill_agent = agent with this skill; "
                  "metrics recomputed from the produced artifacts by scripts/kg_gain.py",
        "conditions": {"same_input": True, "same_permissions": True,
                       "case_id": args.case_id or graph.get("case_id", ""),
                       "baseline_source": base_note},
        "baseline": {"metrics": base_m or None},
        "skill_agent": {"metrics": skill_m},
        "delta": delta(base_m, skill_m) if base_m else {k: {"baseline": "unknown", "skill": skill_m.get(k), "diff": None, "rel": None} for k in DELTA_KEYS},
        "effort_counters": effort or None,
        "comparison_command": cmd,
        "caveats": ["metrics the baseline did not record are reported as unknown, never fabricated",
                    "quality numbers describe graph artifacts, not benchmark scores"],
    }
    if args.out:
        K.write_json(args.out, gain)
    print("[kg_gain] baseline: %s" % base_note)
    print("%-28s %12s %12s %10s" % ("metric", "baseline", "skill", "diff"))
    for k in DELTA_KEYS:
        row = gain["delta"].get(k, {})
        print("%-28s %12s %12s %10s" % (k, row.get("baseline"), row.get("skill"),
                                        row.get("diff") if row.get("diff") is not None else "-"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
