#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kg_result.py -- assemble result.json from real run artifacts.

Everything written into result.json is either (a) copied from the graph /
check report / gain JSON produced by the other scripts of this skill, or
(b) a case-level field the agent must fill in.  Counters are never typed by
hand: they are recomputed from graph.json at assembly time, so result.json
cannot claim more evidence than the graph actually holds.

Usage
-----
    python3 scripts/kg_result.py --graph /app/output/graph.json \
        --check /app/output/check_report.json --gain /app/output/gain.json \
        --case-id <case_id> --out /app/output/result.json \
        [--queries /app/work/queries_out.json] [--status-note "..."]

Exit code 1 when the check report says fail (an honest partial is still
written, with limits stated).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_core as K  # noqa: E402
import kg_gain as KG  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)


def _merge_artifacts(graph_path, artifact_args):
    out = {"graph_json": graph_path}
    for item in K.as_list(artifact_args):
        parts = str(item).split("=", 1)
        if len(parts) == 2 and parts[0].strip():
            out[parts[0].strip()] = parts[1].strip()
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="assemble result.json")
    ap.add_argument("--graph", required=True)
    ap.add_argument("--check", default="")
    ap.add_argument("--gain", default="")
    ap.add_argument("--case-id", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--queries", default="", help="kg_query run output (optional)")
    ap.add_argument("--input", default="", help="case input dir (for source listing)")
    ap.add_argument("--status-note", default="")
    ap.add_argument("--demo-note", default="", help="marks the file as an illustrative example, never a platform case")
    ap.add_argument("--artifact", action="append", default=[],
                   help="extra deliverable: key=path (e.g. graph_json=/app/output/graph.json)")
    args = ap.parse_args(argv)

    graph = K.read_json(args.graph)
    check = K.read_json(args.check) if args.check and os.path.isfile(args.check) else None
    gain = K.read_json(args.gain) if args.gain and os.path.isfile(args.gain) else None
    if gain is None:
        gain = {"method": "no gain artifact: run scripts/kg_gain.py",
                "conditions": {"same_input": True, "same_permissions": True,
                               "case_id": args.case_id or graph.get("case_id", "")},
                "baseline": {"metrics": None}, "delta": {},
                "comparison_command": "python3 scripts/kg_gain.py --baseline <baseline_artifacts.json> "
                                      "--skill-graph %s --skill-check <check.json> --out gain.json" % args.graph}

    metrics = KG.metrics_from_graph(graph, check)
    st = graph.get("stats", {})
    unresolved = K.as_list(graph.get("unresolved"))
    errors = sum(v.get("errors", 0) for v in (check or {}).get("checks", {}).values()) if check else None
    warnings = sum(v.get("warnings", 0) for v in (check or {}).get("checks", {}).values()) if check else None

    status = "success"
    if check is None:
        status = "partial"
    elif errors:
        status = "partial"
    elif metrics["nodes"] == 0:
        status = "cannot_judge"

    notes = [args.status_note] if args.status_note else []
    if status != "success":
        notes.append("limits: check errors=%s unresolved_items=%d; see /uncertainty and graph.unresolved"
                     % (errors, len(unresolved)))
    notes.append("locators are JATS paragraph ids from the case XML; the package provides no PDF page numbers")

    queries = K.as_list(graph.get("queries"))
    if args.queries and os.path.isfile(args.queries):
        queries = K.as_list(K.read_json(args.queries).get("results"))

    sources_out = []
    for s in graph.get("provenance", {}).get("sources", []):
        sources_out.append({k: s.get(k) for k in
                            ("source_id", "doi", "title", "file", "origin_kind", "sha256",
                             "license", "paragraphs", "locator_scheme", "page_numbers_available")})

    result = {
        **({"demo_notice": args.demo_note} if args.demo_note else {}),
        "skill": {"name": "lit-kg-builder", "version": K.SKILL_VERSION,
                  "entry": "SKILL.md", "scripts": sorted(os.listdir(os.path.join(SKILL_DIR, "scripts")))},
        "case_id": args.case_id or graph.get("case_id", ""),
        "status": status,
        "status_detail": " | ".join(x for x in notes if x),
        "artifacts": _merge_artifacts(args.graph, args.artifact),
        "sources": sources_out,
        "reading_result": {
            "nodes": graph.get("nodes", []),
            "edges": graph.get("edges", []),
            "alignment_decisions": graph.get("alignment", {}).get("decisions", []),
            "queries": queries,
            "summary": {
                "nodes": metrics["nodes"], "edges": metrics["edges"],
                "relation_types_used": metrics["relation_types_used"],
                "cross_paper_merges": metrics["cross_paper_merges"],
                "kept_separate": st.get("kept_separate"),
                "queries_executed": metrics["queries_executed"],
            },
        },
        "evidence_and_boundaries": {
            "evidence_slots": metrics["evidence_slots"],
            "quotes_verbatim_rate": metrics["quotes_verbatim_rate"],
            "locator_note": "paragraph ids are the JATS <p id=...> ids of the supplied XML, not PDF pages",
            "not_reported": [x.get("item") for x in K.as_list(graph.get("uncertainty", {}).get("not_reported"))],
            "cannot_determine": [x.get("item") for x in K.as_list(graph.get("uncertainty", {}).get("cannot_determine"))],
            "source_conflicts": [x.get("description") for x in
                                 K.as_list(graph.get("uncertainty", {}).get("source_conflicts"))],
            "out_of_scope": ["image pixels, supplementary files, underlying clinical/experimental data "
                             "(not contained in the case package)"],
        },
        "graph_quality": {
            "nodes": metrics["nodes"],
            "edges": metrics["edges"],
            "evidence_slots": metrics["evidence_slots"],
            "quotes_verbatim": metrics["quotes_verbatim_rate"] == 1.0,
            "quotes_verbatim_rate": metrics["quotes_verbatim_rate"],
            "nodes_with_evidence": metrics["nodes_with_evidence"],
            "edges_with_evidence": metrics["edges_with_evidence"],
            "relation_types_used": metrics["relation_types_used"],
            "alignment_decisions": metrics["alignment_decisions"],
            "cross_paper_merges": metrics["cross_paper_merges"],
            "conflicts_recorded": metrics["conflicts_recorded"],
            "unresolved_relations": metrics["cannot_determine_recorded"] + len(unresolved),
            "queries_executed": metrics["queries_executed"],
            "check_errors": errors, "check_warnings": warnings,
        },
        "uncertainty": {
            "not_reported": K.as_list(graph.get("uncertainty", {}).get("not_reported")),
            "unresolved_conflicts": K.as_list(graph.get("uncertainty", {}).get("source_conflicts")),
            "cannot_determine": K.as_list(graph.get("uncertainty", {}).get("cannot_determine")),
            "out_of_scope": ["pixel data of figures", "supplementary material",
                             "underlying clinical/experimental records", "PDF page numbers"],
        },
        "gain": gain,
        "change_record": graph.get("changes", []),
        "verification": {
            "commands": [
                "python3 scripts/kg_build.py --input /input --proposals work/proposals.json --out output/graph.json",
                "python3 scripts/kg_add.py --base output/graph.json --input /input --proposals work/secondary.json --out output/graph.json",
                "python3 scripts/kg_query.py run --graph output/graph.json --input /input --spec work/queries.json --write-into-graph",
                "python3 scripts/kg_export.py --graph output/graph.json --outdir output --formats tsv,dot,md,html",
                "python3 scripts/kg_check.py --graph output/graph.json --input /input --result output/result.json --out output/check_report.json",
            ],
            "check_report": args.check or None,
            "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        },
    }
    K.write_json(args.out, result)
    print("[kg_result] %s status=%s nodes=%d edges=%d verbatim=%s check_errors=%s"
          % (args.out, status, metrics["nodes"], metrics["edges"],
             metrics["quotes_verbatim_rate"], errors))
    if status != "success" and check is not None and errors:
        print("[kg_result] NOTE: graph still has %d check error(s) - fix them or keep status=partial "
              "with the limits stated in status_detail" % errors, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
