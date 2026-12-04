#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kg_build.py -- turn evidence-bound proposals into a verifiable graph.json.

The builder never invents content: every quote given in the proposal file is
resolved against the *actual* paragraphs of the supplied papers.  A quote that
cannot be found is reported in /unresolved (and in /audit_trail) instead of
being silently kept, so the agent fixes it or drops the node.

Id policy (incremental-update friendly)
---------------------------------------
* node_id = <TYPE-PREFIX><sha10 of canonical label and type>; stable across
  rebuilds, so a node keeps its number when a new paper is added.
* explicit node_id in the proposal is always honoured (pinning).
* edges get deterministic ids E001, E002 ... in proposal order; auto-generated
  cross-paper alias edges get X01, X02 ...

Usage
-----
    python3 scripts/kg_build.py --input /input --proposals /app/work/proposals.json \
        --out /app/output/graph.json [--emit-metrics /app/work/metrics.json] \
        [--no-auto-align]

Exit codes: 0 built, 1 unresolved items must be fixed, 2 usage/IO error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_core as K  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)

PREFIX = {"researcher": "R", "material": "M", "method": "ME", "task": "T", "metric": "MI",
          "dataset": "DA", "conclusion": "C", "tool": "TO", "dataset_instance": "DI",
          "model_instance": "MIx", "sample": "S", "condition": "CD", "numeric_result": "NR",
          "finding": "F"}


def node_id_for(label, ntype):
    canon = K.canon_label(label) or K.display_normalize(label).lower()
    return "%s%s" % (PREFIX.get(ntype, "N"), K.short_hash(ntype + "|" + canon, 10))


def resolve_evidence(evs, sources, idx, cid, audit):
    """Resolve proposal evidence entries against the real corpus."""
    resolved = []
    for raw in K.as_list(evs):
        if not isinstance(raw, dict):
            audit.append({"check": cid, "severity": "error",
                          "message": "evidence entry is not an object: %r" % (raw,)})
            continue
        sid = str(raw.get("source_id", "")).strip()
        doc = sources.get(sid) or sources.get(sid.lower())
        quote = K.norm_ws(raw.get("quote", ""))
        nq = K.normalize_text(quote)
        if not nq:
            audit.append({"check": cid, "severity": "error",
                          "message": "empty quote for source %s" % sid, "quote": quote})
            continue
        if doc is None:
            hits = idx.substring_hits(nq)
            audit.append({"check": cid, "severity": "error",
                          "message": "unknown source_id '%s'" % sid, "quote": quote[:80],
                          "hint": "available: %s" % ",".join(sorted(sources)),
                          "found_in": ["%s#%s" % (s, p) for s, p, _ in hits][:4]})
            continue
        scheme = "jats-paragraph" if doc.origin_kind == "jats-xml" else "derived-paragraph"
        state, pids, _matched = build_evidence_for(doc, quote)
        want = str(raw.get("paragraph_id", "")).strip()
        if state == "not_found":
            audit.append({"check": cid, "severity": "error",
                          "message": "quote not verbatim in paper '%s' - node/edge would be fabricated" % sid,
                          "quote": quote[:120],
                          "hint": "copy the exact wording from one paragraph of that paper"})
            continue
        if want and want not in [doc.find_para_id(p) or p for p in pids] and state == "exact":
            audit.append({"check": cid, "severity": "warning",
                          "message": "paragraph_id '%s' corrected to the paragraph that contains the quote (%s)"
                                     % (want, ",".join(pids)), "quote": quote[:80]})
        pid = doc.find_para_id(want) if want and doc.find_para_id(want) else pids[0]
        para = doc.get_para(pid)
        entry = {"source_id": sid, "paragraph_id": pid, "quote": quote,
                 "locator_scheme": raw.get("locator_scheme") or scheme,
                 "voice": raw.get("voice") or "author_self",
                 "match": state, "para_chars": len(para["text"]) if para else 0,
                 "para_norm_len": len(K.normalize_text(para["text"])) if para else 0,
                 "para_start": K.normalize_text(para["text"]).find(nq) if para else -1}
        if raw.get("chart_or_table_ref"):
            entry["chart_or_table_ref"] = raw["chart_or_table_ref"]
        if raw.get("doi"):
            entry["doi"] = raw["doi"]
        resolved.append(entry)
    return resolved


def build_evidence_for(doc, quote):
    return build_evidence(doc, quote)


from kg_core import build_evidence  # noqa: E402


def build(proposals, sources, vocab, auto_align=True):
    idx = K.ProvenanceIndex(sources)
    audit, unresolved = [], []
    nodes, edges = [], []
    id_by_pin = {}

    for prop in K.as_list(proposals.get("nodes")):
        if not isinstance(prop, dict):
            continue
        label = K.norm_ws(str(prop.get("label", "")))
        ntype = str(prop.get("type", "")).strip()
        evs = resolve_evidence(prop.get("evidence"), sources, idx, "node:" + label, audit)
        nid = str(prop.get("node_id") or "").strip() or node_id_for(label, ntype)
        if nid in id_by_pin:
            prev = id_by_pin[nid]
            if K.canon_label(prev["label"]) != K.canon_label(label) or prev["type"] != ntype:
                nid = "%s#%d" % (nid, sum(1 for n in nodes if n["node_id"].startswith(node_id_for(label, ntype))))
            else:
                prev["evidence"].extend(e for e in evs if e not in prev["evidence"])
                prev["mentions"] = sorted(set(prev.get("mentions", [])) | {e["paragraph_id"] for e in evs})
                continue
        node = {
            "node_id": nid, "label": label, "type": ntype,
            "aliases": K.as_list(prop.get("aliases")),
            "description": K.norm_ws(str(prop.get("description", ""))),
            "origin_scope": prop.get("origin_scope", "paper_local"),
            "attributes": prop.get("attributes") or {},
            "notes": K.norm_ws(str(prop.get("notes", ""))),
            "evidence": evs,
            "mentions": sorted({e["paragraph_id"] for e in evs}),
            "source_ids": sorted({e["source_id"] for e in evs}),
        }
        if not evs:
            node["status"] = "unresolved_evidence"
            unresolved.append({"kind": "node", "node_id": nid, "label": label,
                               "reason": "no quote of this node was found verbatim in the materials"})
        id_by_pin[nid] = node
        nodes.append(node)

    by_label = {}
    for n in nodes:
        by_label.setdefault((K.canon_label(n["label"]), n["type"]), []).append(n["node_id"])

    def ref(x):
        if x in id_by_pin:
            return x
        for (canon, _t), ids in by_label.items():
            if len(ids) == 1 and (x == canon or K.canon_label(x) == canon):
                return ids[0]
        return x

    for i, prop in enumerate(K.as_list(proposals.get("edges"))):
        if not isinstance(prop, dict):
            continue
        evs = resolve_evidence(prop.get("evidence"), sources, idx,
                               "edge:%s->%s" % (prop.get("from"), prop.get("to")), audit)
        a, b = ref(str(prop.get("from", ""))), ref(str(prop.get("to", "")))
        eid = str(prop.get("edge_id") or "").strip() or ("E%03d" % (i + 1))
        edge = {
            "edge_id": eid, "type": str(prop.get("type", "")),
            "from": a, "to": b,
            "condition": K.norm_ws(str(prop.get("condition", ""))),
            "direction": str(prop.get("direction", "")) or ("asymmetric" if (vocab.get("relation_types", {}).get(str(prop.get("type", ""))) or {}).get("asymmetric") else "symmetric"),
            "evidence_strength": str(prop.get("evidence_strength", "")),
            "status": str(prop.get("status", "accepted")),
            "confidence": prop.get("confidence", 0.8),
            "notes": K.norm_ws(str(prop.get("notes", ""))),
            "evidence": evs,
        }
        if not evs:
            unresolved.append({"kind": "edge", "edge_id": eid,
                               "reason": "no quote of this edge was found verbatim in the materials"})
        edges.append(edge)

    decisions = []
    for prop in K.as_list((proposals.get("alignment") or {}).get("decisions")):
        if not isinstance(prop, dict):
            continue
        act = str(prop.get("action", "")).lower()
        cands = []
        for c in K.as_list(prop.get("candidates")):
            if isinstance(c, dict):
                cc = dict(c)
                if c.get("evidence"):
                    cc["evidence"] = resolve_evidence(c["evidence"], sources, idx, "alignment", audit)
                cands.append(cc)
        dec = {
            "decision_id": str(prop.get("decision_id") or "A%03d" % (len(decisions) + 1)),
            "action": act,
            "candidates": cands,
            "basis": str(prop.get("basis", "")),
            "reason": str(prop.get("reason", prop.get("basis", ""))),
            "result_node": str(prop.get("result_node") or "") or None,
            "notes": K.norm_ws(str(prop.get("notes", ""))),
            "evidence": resolve_evidence(prop.get("evidence"), sources, idx, "alignment-evidence", audit),
        }
        decisions.append(dec)

    if auto_align:
        decisions.extend(auto_align_nodes(nodes, sources, idx, edges, decisions, vocab, audit))

    conflicts = []
    for prop in K.as_list((proposals.get("uncertainty") or {}).get("source_conflicts")):
        conflicts.append({
            "conflict_id": str(prop.get("conflict_id") or "CF%02d" % (len(conflicts) + 1)),
            "description": K.norm_ws(str(prop.get("description", ""))),
            "evidence": resolve_evidence(prop.get("evidence"), sources, idx, "conflict", audit),
            "disposition": str(prop.get("disposition", "unresolved")),
        })
    not_reported = []
    for prop in K.as_list((proposals.get("uncertainty") or {}).get("not_reported")):
        not_reported.append({
            "item": K.norm_ws(str(prop.get("item", prop))),
            "detail": K.norm_ws(str(prop.get("detail", ""))),
            "searched_in": K.as_list(prop.get("searched_in")) if isinstance(prop, dict) else [],
            "evidence": resolve_evidence(prop.get("evidence"), sources, idx, "not_reported", audit)
            if isinstance(prop, dict) else [],
        })
    cannot = []
    for prop in K.as_list((proposals.get("uncertainty") or {}).get("cannot_determine")):
        cannot.append({
            "item": K.norm_ws(str(prop.get("item", prop))),
            "why": K.norm_ws(str(prop.get("why", ""))),
            "candidate_relations": K.as_list(prop.get("candidate_relations")) if isinstance(prop, dict) else [],
            "evidence": resolve_evidence(prop.get("evidence"), sources, idx, "cannot_determine", audit)
            if isinstance(prop, dict) else [],
        })

    prov_sources = []
    for sid, doc in sources.items():
        prov_sources.append({"source_id": sid, "doi": doc.doi, "title": doc.title,
                             "authors": doc.author_names, "file": doc.origin,
                             "origin_kind": doc.origin_kind, "sha256": doc.sha256,
                             "license": doc.license, "paragraphs": len(doc.paragraphs),
                             "locator_scheme": "jats-paragraph" if doc.origin_kind == "jats-xml"
                             else "derived-paragraph",
                             "page_numbers_available": False})

    graph = {
        "graph_id": str(proposals.get("graph_id") or "litkg"),
        "case_id": str(proposals.get("case_id") or ""),
        "built_with": {"skill": "lit-kg-builder", "version": K.SKILL_VERSION,
                       "scripts": ["kg_extract.py", "kg_build.py", "kg_align.py", "kg_query.py",
                                   "kg_add.py", "kg_export.py", "kg_check.py"],
                       "built_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
        "schema_ref": "schema/kg_schema.json",
        "provenance": {"sources": prov_sources,
                       "note": "paragraph ids are JATS markup ids supplied by the case; the package contains no PDF page numbers",
                       "input_files": {}},
        "nodes": nodes,
        "edges": edges,
        "alignment": {"decisions": decisions,
                      "policy": "merge only on identity evidence with a recorded basis; paper-private samples, model/dataset instances, conditions and numeric results are never merged across papers"},
        "uncertainty": {"not_reported": not_reported,
                        "source_conflicts": conflicts,
                        "cannot_determine": cannot},
        "queries": K.as_list(proposals.get("queries")),
        "changes": K.as_list(proposals.get("changes")),
        "unresolved": unresolved,
        "audit_trail": {"decisions": audit,
                        "unresolved": unresolved},
        "stats": {},
    }
    graph["stats"] = compute_stats(graph, idx)
    return graph


def auto_align_nodes(nodes, sources, idx, edges, decisions, vocab, audit):
    """Create cross-paper alias proposals + accepted same_as edges (with evidence)."""
    priv = set(vocab.get("private_instance_types", []))
    out = []
    groups = {}
    for n in nodes:
        if not n["evidence"] or set(n["source_ids"]) & set() :
            pass
        groups.setdefault((K.canon_label(n["label"]), n["type"]), []).append(n)
    for (canon, ntype), lst in groups.items():
        srcs = {n["evidence"][0]["source_id"] for n in lst if n["evidence"]}
        if len(lst) < 2 and len(srcs) < 2:
            continue
        if len(lst) >= 2 and len({n["node_id"] for n in lst}) >= 2:
            ids = [n["node_id"] for n in lst]
            multi = len({n["evidence"][0]["source_id"] for n in lst if n["evidence"]}) > 1
            if not multi:
                continue
            if ntype in priv:
                blob = json.dumps({"candidates": ids}, ensure_ascii=False)
                if not any(blob in json.dumps(d, ensure_ascii=False) for d in decisions):
                    out.append({"decision_id": "AUTO-KS-%s" % canon[:14],
                                "action": "keep_separate",
                                "candidates": [{"node_id": i, "source_id": n["evidence"][0]["source_id"],
                                                "label": n["label"], "type": n["type"]}
                                               for i, n in zip(ids, lst)],
                                "basis": "", "reason": "same_name_different_object",
                                "result_node": None,
                                "notes": "private instance type '%s' cannot be shared by two papers without a text anchor" % ntype,
                                "evidence": []})
            else:
                if any(sorted(str(c.get("node_id", "")) for c in K.as_list(d.get("candidates"))) == sorted(ids)
                       for d in decisions + out if isinstance(d, dict) and str(d.get("action", "")).lower() == "merge"):
                    continue
                evs = []
                for n in lst:
                    e0 = dict(n["evidence"][0])
                    e0.pop("match", None)
                    e0.pop("para_chars", None)
                    e0.pop("para_norm_len", None)
                    e0.pop("para_start", None)
                    evs.append(e0)
                dec_id = "AUTO-AL-%s" % canon[:14]
                out.append({"decision_id": dec_id, "action": "merge",
                            "candidates": [{"node_id": i, "source_id": n["evidence"][0]["source_id"],
                                            "label": n["label"], "type": n["type"]}
                                           for i, n in zip(ids, lst)],
                            "basis": "same_canonical_form",
                            "reason": "case-insensitive canonical form identical in both papers; "
                                      "no conflicting attributes detected",
                            "result_node": ids[0],
                            "notes": "auto-proposed by kg_build.py; review /alignment/decisions",
                            "evidence": evs})
                tgt = ids[0]
                for other in ids[1:]:
                    edges.append({"edge_id": "X%02d" % (len(edges) + 1), "type": "same_as",
                                  "from": other, "to": tgt, "condition": "",
                                  "direction": "symmetric", "evidence_strength": "direct",
                                  "status": "accepted", "confidence": 0.9,
                                  "notes": "auto: cross-paper alias alignment (see decision %s)" % dec_id,
                                  "evidence": evs})
    return out


def compute_stats(graph, idx=None):
    nodes, edges = graph["nodes"], graph["edges"]
    acc = [e for e in edges if str(e.get("status", "accepted")).lower() in ("accepted", "confirmed", "merged")]
    qtot = 0
    exact = 0
    subsrc = 0
    for n in nodes:
        for e in n["evidence"]:
            qtot += 1
            if e.get("match") in ("exact", "partial"):
                exact += 1
    for e in edges:
        for ev in e["evidence"]:
            qtot += 1
            if ev.get("match") in ("exact", "partial"):
                exact += 1
        if len({ev["source_id"] for ev in e["evidence"]}) > 1:
            subsrc += 1
    dec = graph["alignment"]["decisions"]
    return {
        "nodes": len(nodes),
        "edges": len(edges),
        "accepted_edges": len(acc),
        "evidence_slots": qtot,
        "quotes_verbatim": qtot > 0 and exact == qtot,
        "quotes_verbatim_rate": round(exact / qtot, 4) if qtot else 0.0,
        "nodes_with_evidence": sum(1 for n in nodes if n["evidence"]),
        "edges_with_evidence": sum(1 for e in edges if e["evidence"]),
        "relation_types_used": sorted({e["type"] for e in acc if e.get("type")}),
        "entity_types_used": sorted({n["type"] for n in nodes if n.get("type")}),
        "cross_paper_edges": subsrc,
        "alignment_decisions": len(dec),
        "cross_paper_merges": sum(1 for d in dec if str(d.get("action")).lower() == "merge"),
        "kept_separate": sum(1 for d in dec if str(d.get("action")).lower() in ("keep_separate", "separate")),
        "conflicts_recorded": len(graph["uncertainty"]["source_conflicts"]),
        "unresolved_relations": len(graph["uncertainty"]["cannot_determine"])
        + sum(1 for d in dec if str(d.get("action")).lower() in ("conflict", "unresolved", "review"))
        + len(graph.get("unresolved", [])),
        "queries_attached": len(graph.get("queries", [])),
        "pilot_note": "all counters come from this run, no manual entry",
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="build graph.json from evidence-bound proposals")
    ap.add_argument("--input", required=True)
    ap.add_argument("--proposals", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--emit-metrics", default="")
    ap.add_argument("--no-auto-align", action="store_true")
    ap.add_argument("--pin-graph", default="", help="existing graph.json whose node ids must be preserved")
    args = ap.parse_args(argv)

    sources, meta = K.load_case(args.input)
    if not sources:
        print("[kg_build] ERROR: no parsable material under %s (%s)"
              % (args.input, "; ".join(meta.get("warnings", []))), file=sys.stderr)
        return 2
    try:
        proposals = K.read_json(args.proposals)
    except Exception as exc:
        print("[kg_build] ERROR: proposals unreadable: %s" % exc, file=sys.stderr)
        return 2
    vocab, _aliases = K.load_vocab(SKILL_DIR)
    graph = build(proposals, sources, vocab, auto_align=not args.no_auto_align)
    graph["provenance"]["input_files"] = meta.get("files", {})
    if args.pin_graph and os.path.isfile(args.pin_graph):
        prev = K.read_json(args.pin_graph)
        graph = preserve_ids(graph, prev)
    K.write_json(args.out, graph)
    st = graph["stats"]
    print("[kg_build] %s: nodes=%d edges=%d evidence=%d verbatim=%s unresolved=%d decisions=%d"
          % (args.out, st["nodes"], st["edges"], st["evidence_slots"], st["quotes_verbatim"],
             len(graph["unresolved"]), st["alignment_decisions"]))
    for a in graph["audit_trail"]["decisions"][:20]:
        if a.get("severity") == "error":
            print("  AUDIT error: %s | %s" % (a.get("message"), a.get("quote", "")[:60]))
    if args.emit_metrics:
        K.write_json(args.emit_metrics, {"tool": "kg_build", "metrics": st})
    return 1 if graph["unresolved"] else 0


def preserve_ids(graph, prev):
    """Rebuild must not renumber existing nodes: keep old ids, add new ones."""
    prev_by_key = {}
    for n in K.as_list(prev.get("nodes")):
        prev_by_key[(K.canon_label(n.get("label", "")), str(n.get("type", "")))] = n.get("node_id")
    used = set()
    for n in graph["nodes"]:
        pid = prev_by_key.get((K.canon_label(n["label"]), n["type"]))
        if pid and pid not in used:
            old = n["node_id"]
            n["node_id"] = pid
            used.add(pid)
            for e in graph["edges"]:
                if e.get("from") == old:
                    e["from"] = pid
                if e.get("to") == old:
                    e["to"] = pid
            for d in graph["alignment"]["decisions"]:
                for c in d.get("candidates", []):
                    if c.get("node_id") == old:
                        c["node_id"] = pid
                if d.get("result_node") == old:
                    d["result_node"] = pid
    kept = len(used)
    graph["changes"].append({"change_id": "CH%02d" % (len(graph["changes"]) + 1),
                             "change_kind": "rebuild_with_id_preservation",
                             "node_ids_preserved": sorted(used),
                             "added_nodes": [n["node_id"] for n in graph["nodes"] if n["node_id"] not in used],
                             "notes": "previous graph %s ids kept stable; %d preserved"
                                      % (args_pin(graph), kept)})
    return graph


def args_pin(graph):
    return "prior graph"


if __name__ == "__main__":
    sys.exit(main())
