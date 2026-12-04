#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kg_query.py -- answer real questions over the graph, with evidence paths.

Commands (the graph is never edited, every answer carries its evidence):

  entity    --label "GNN" [--type method]     resolve aliases, show node + evidence
  neighbors --node N123 [--depth 2]           subgraph around a node
  path      --from A --to B [--max-hops 4]    shortest evidence chain A->B (BFS)
  compare   --left A --right B [--metric MAE] numbers reported for both sides
  unsupported --a A --b B --type uses         honest "cannot be determined" record
  list      [--type metric]                   inventory of nodes / edges
  run       --spec queries.json --out queries_out.json --write-into-graph graph.json

Exit codes: 0 ok, 1 query returned no results / cannot be determined, 2 usage.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_core as K  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)


class Graph:
    def __init__(self, g):
        self.g = g
        self.nodes = {n["node_id"]: n for n in K.as_list(g.get("nodes"))}
        self.edges = [e for e in K.as_list(g.get("edges"))]
        self.by_label = {}
        for n in self.nodes.values():
            self.by_label.setdefault(K.canon_label(n.get("label", "")), []).append(n["node_id"])
            for a in K.as_list(n.get("aliases")):
                self.by_label.setdefault(K.canon_label(a), []).append(n["node_id"])

    def resolve(self, label, ntype=None):
        canon = K.canon_label(label)
        ids = self.by_label.get(canon, [])
        if not ids:
            for c, lst in self.by_label.items():
                if canon and (canon in c or c in canon):
                    ids += lst
        seen = []
        for i in ids:
            if i in self.nodes and i not in seen and (not ntype or self.nodes[i].get("type") == ntype):
                seen.append(i)
        return seen

    def aliases_of(self, nid):
        out = {self.nodes[nid].get("label", "")}
        for e in self.edges:
            if e.get("type") == "same_as":
                if e.get("from") == nid and e.get("to") in self.nodes:
                    out.add(self.nodes[e["to"]].get("label", ""))
                if e.get("to") == nid and e.get("from") in self.nodes:
                    out.add(self.nodes[e["from"]].get("label", ""))
        return sorted(x for x in out if x)

    def ev_map(self, e):
        return [{"source_id": ev.get("source_id"), "paragraph_id": ev.get("paragraph_id"),
                 "quote": ev.get("quote", ""), "locator_scheme": ev.get("locator_scheme", "")}
                for ev in K.as_list(e.get("evidence"))]

    def adj(self):
        adj = {}
        for e in self.edges:
            if str(e.get("status", "accepted")).lower() in ("rejected",):
                continue
            adj.setdefault(e.get("from"), []).append((e, "fwd"))
            adj.setdefault(e.get("to"), []).append((e, "bwd"))
        return adj


def fmt_node(g, nid):
    n = g.nodes[nid]
    return {"node_id": nid, "label": n.get("label"), "type": n.get("type"),
            "aliases": g.aliases_of(nid), "evidence": g.ev_map(n),
            "origin_scope": n.get("origin_scope"), "source_ids": n.get("source_ids", [])}


def cmd_entity(g, label, ntype=None):
    ids = g.resolve(label, ntype)
    if not ids:
        near = [c for c in g.by_label if K.canon_label(label) and
                K.fuzzy_ratio(K.canon_label(label), c) > 0.6]
        return {"query": "entity", "label": label, "status": "empty",
                "result_count": 0, "results": [],
                "empty_reason": "no node with label '%s'; closest labels: %s"
                                % (label, ", ".join(sorted(set(near))[:6]) or "none")}
    return {"query": "entity", "label": label, "status": "hit", "result_count": len(ids),
            "results": [fmt_node(g, i) for i in ids],
            "evidence": [ev for i in ids for ev in g.ev_map(g.nodes[i])][:6]}


def cmd_neighbors(g, node_id, depth=1):
    if node_id not in g.nodes:
        ids = g.resolve(node_id)
        node_id = ids[0] if ids else None
    if not node_id:
        return {"query": "neighbors", "node": str(node_id), "status": "empty", "result_count": 0,
                "results": [], "empty_reason": "node not found (checked label aliases)"}
    adj = g.adj()
    seen = {node_id}
    frontier = {node_id}
    used_edges = []
    for _ in range(max(1, depth)):
        nxt = set()
        for nid in frontier:
            for e, d in adj.get(nid, []):
                used_edges.append(e)
                other = e["to"] if d == "fwd" else e["from"]
                if other in g.nodes and other not in seen:
                    seen.add(other)
                    nxt.add(other)
        frontier = nxt
    subgraph = {"nodes": [fmt_node(g, i) for i in sorted(seen)],
                "edges": [{"edge_id": e["edge_id"], "type": e.get("type"),
                           "from": e.get("from"), "to": e.get("to"),
                           "evidence_strength": e.get("evidence_strength"),
                           "condition": e.get("condition", ""),
                           "evidence": g.ev_map(e)} for e in used_edges]}
    return {"query": "neighbors", "node": node_id, "depth": depth, "status": "hit" if len(seen) > 1 else "empty",
            "result_count": len(seen), "results": subgraph["nodes"],
            "subgraph": subgraph,
            "empty_reason": "" if len(seen) > 1 else "node has no accepted edges"}


def cmd_path(g, a, b, max_hops=4):
    if a not in g.nodes:
        r = g.resolve(a)
        a = r[0] if r else a
    if b not in g.nodes:
        r = g.resolve(b)
        b = r[0] if r else b
    if a not in g.nodes or b not in g.nodes:
        return {"query": "path", "from": a, "to": b, "status": "empty", "result_count": 0,
                "results": [], "empty_reason": "endpoint not in graph (alias resolution attempted)"}
    adj = g.adj()
    prev = {a: None}
    dq = deque([(a, 0)])
    path_edges = []
    while dq:
        cur, d = dq.popleft()
        if cur == b:
            break
        if d >= max_hops:
            continue
        for e, direc in adj.get(cur, []):
            nxt = e["to"] if direc == "fwd" else e["from"]
            if nxt not in g.nodes or nxt in prev:
                continue
            prev[nxt] = (cur, e, direc)
            dq.append((nxt, d + 1))
    if b not in prev:
        return {"query": "path", "from": a, "to": b, "status": "empty", "result_count": 0, "results": [],
                "empty_reason": "no accepted-edge chain <= %d hops between %s and %s"
                                % (max_hops, a, b)}
    nodes_chain, edges_chain = [b], []
    cur = b
    while prev.get(cur):
        p, e, direc = prev[cur]
        nodes_chain.append(p)
        edges_chain.append({"edge_id": e["edge_id"], "type": e.get("type"),
                            "from": e.get("from"), "to": e.get("to"),
                            "evidence_strength": e.get("evidence_strength"),
                            "condition": e.get("condition", ""),
                            "evidence": g.ev_map(e)})
        cur = p
    nodes_chain.reverse()
    edges_chain.reverse()
    return {"query": "path", "from": a, "to": b, "status": "hit",
            "result_count": len(nodes_chain),
            "results": [fmt_node(g, i) for i in nodes_chain],
            "path_edge_ids": [e["edge_id"] for e in edges_chain],
            "path": {"nodes": nodes_chain, "edges": edges_chain},
            "evidence": [ev for e in edges_chain for ev in e["evidence"]][:6]}


_NUM_IN = re.compile(r"([-+]?\d+(?:\.\d+)?(?:\s*[x×]\s*10\^?[-+]?\d+)?)\s*"
                     r"(%|dBm?|eV|keV|MeV|nm|μm|µm|mm|K\b|s\b|ms|kcal/mol|kJ/mol|mol%|wt%|×)?")


def numbers_near(text, needle):
    """Extract (value, unit, metric-ish context) numbers in a paragraph near needle."""
    out = []
    t = K.norm_ws(text)
    low = t.lower()
    pos = low.find(K.display_normalize(needle).lower()) if needle else 0
    for m in _NUM_IN.finditer(t):
        if m.group(1) == "10" and m.group(2) == "×":
            continue
        ctx = t[max(0, m.start() - 40):m.start()]
        metric = ""
        for tok in re.findall(r"[A-Za-z][A-Za-z0-9/()\-]{2,20}", ctx):
            metric = tok
        dist = abs(m.start() - pos) if needle and pos >= 0 else 0
        out.append({"value": m.group(1), "unit": (m.group(2) or "").strip(),
                    "context": K.norm_ws(t[max(0, m.start() - 60):m.end() + 30]),
                    "metric_guess": metric, "distance_to_label": dist})
    return out


def cmd_compare(g, left, right, metric="", sources=None):
    ids_l, ids_r = g.resolve(left), g.resolve(right)
    if not ids_l or not ids_r:
        return {"query": "compare", "left": left, "right": right, "status": "empty", "result_count": 0,
                "results": [], "empty_reason": "one side missing: left=%s right=%s" % (bool(ids_l), bool(ids_r))}
    l, r = ids_l[0], ids_r[0]
    def side(nid):
        node = g.nodes[nid]
        rows = []
        for ev in node.get("evidence", []):
            doc = sources.get(ev["source_id"]) if sources else None
            para = doc.get_para(doc.find_para_id(ev["paragraph_id"])) if doc else None
            text = para["text"] if para else ev.get("quote", "")
            rows.extend(numbers_near(text, node.get("label", "")))
        # also look at incoming/outgoing edges for numeric conditions
        for e in g.edges:
            if e.get("from") == nid or e.get("to") == nid:
                for ev in e.get("evidence", []):
                    doc = sources.get(ev["source_id"]) if sources else None
                    para = doc.get_para(doc.find_para_id(ev["paragraph_id"])) if doc else None
                    if para:
                        for row in numbers_near(para["text"], node.get("label", "")):
                            row["via_edge"] = e["edge_id"]
                            rows.append(row)
        return rows
    rows_l, rows_r = side(l), side(r)
    if metric:
        mlow = metric.lower()
        rows_l = [x for x in rows_l if mlow in x["context"].lower() or mlow in x["metric_guess"].lower()]
        rows_r = [x for x in rows_r if mlow in x["context"].lower() or mlow in x["metric_guess"].lower()]
    def best(rows):
        rows = [x for x in rows if x["value"]]
        rows.sort(key=lambda x: (x["metric_guess"] == "", x["distance_to_label"]))
        return rows[:4]
    res = {"left": {"node_id": l, "label": g.nodes[l]["label"], "reported": best(rows_l)},
           "right": {"node_id": r, "label": g.nodes[r]["label"], "reported": best(rows_r)}}
    verdict = "undetermined"
    if rows_l and rows_r:
        pl = K.parse_value(best(rows_l)[0]["value"] + " " + best(rows_l)[0]["unit"])
        pr = K.parse_value(best(rows_r)[0]["value"] + " " + best(rows_r)[0]["unit"])
        if pl and pr and pl[2] == pr[2] and pl[0] != pr[0]:
            verdict = ("left_higher" if pl[0] > pr[0] else "right_higher")
        elif pl and pr and pl[0] == pr[0] and pl[2] == pr[2]:
            verdict = "same"
    return {"query": "compare", "left": left, "right": right, "metric": metric,
            "status": "hit" if (rows_l or rows_r) else "empty", "result_count": 2,
            "results": [res], "verdict": verdict,
            "verdict_note": "numbers are read from the cited paragraphs only; no inference from figures/tables",
            "empty_reason": "" if (rows_l or rows_r) else "no numeric values near the two labels in cited paragraphs"}


def cmd_unsupported(g, a, b, rtype, condition=""):
    ids_a, ids_b = g.resolve(a), g.resolve(b)
    if not ids_a or not ids_b:
        return {"query": "unsupported", "a": a, "b": b, "type": rtype, "status": "empty",
                "result_count": 0, "results": [],
                "empty_reason": "entity not in graph: %s" % (a if not ids_a else b)}
    a_id, b_id = ids_a[0], ids_b[0]
    rel = [e for e in g.edges
           if str(e.get("status", "accepted")).lower() in ("accepted", "confirmed", "merged")
           and ((e.get("from"), e.get("to")) == (a_id, b_id) or (e.get("from"), e.get("to")) == (b_id, a_id))]
    if not rel:
        return {"query": "unsupported", "a": a, "b": b, "type": rtype, "status": "undetermined",
                "result_count": 0, "results": [],
                "undetermined": {"relation": {"type": rtype, "from": a_id, "to": b_id},
                                 "why": "no accepted edge and no verbatim sentence in the supplied paragraphs "
                                        "states this relation; co-occurrence alone is not evidence",
                                 "needed": "a paragraph quote with a lexical cue of '%s' linking the two entities"
                                           % rtype}}
    cl = (condition or "").lower()
    if rtype:
        same = [e for e in rel if str(e.get("type")) == rtype]
    else:
        same = rel
    exact = [e for e in same if not cl or cl in str(e.get("condition", "")).lower()]
    if exact:
        return {"query": "unsupported", "a": a, "b": b, "type": rtype, "condition": condition,
                "status": "hit", "result_count": len(exact),
                "results": [{"edge_id": e["edge_id"], "type": e["type"], "from": e["from"], "to": e["to"],
                             "condition": e.get("condition", ""), "evidence": g.ev_map(e)} for e in exact],
                "evidence": [ev for e in exact for ev in g.ev_map(e)][:4]}
    return {"query": "unsupported", "a": a, "b": b, "type": rtype, "condition": condition,
            "status": "undetermined", "result_count": 0, "results": [],
            "undetermined": {
                "why": "edges between the two entities exist but under different conditions; the graph does "
                       "not state '%s' for the requested condition '%s'" % (rtype, condition),
                "existing": [{"edge_id": e["edge_id"], "type": e["type"], "from": e["from"], "to": e["to"],
                              "condition": e.get("condition", ""), "evidence": g.ev_map(e)} for e in same][:4],
                "needed": "a paragraph quote stating the relation under the requested condition"},
            "evidence": [ev for e in same for ev in g.ev_map(e)][:4]}


def cmd_list(g, ntype=None):
    nodes = [fmt_node(g, i) for i, n in g.nodes.items() if not ntype or n.get("type") == ntype]
    return {"query": "list", "type": ntype or "*", "status": "hit" if nodes else "empty",
            "result_count": len(nodes), "results": nodes,
            "empty_reason": "" if nodes else "no nodes of this type"}


def run_spec(g, spec, sources):
    out = []
    if isinstance(spec, dict):
        spec = spec.get("queries") or spec.get("results") or []
    for i, q in enumerate(K.as_list(spec)):
        if not isinstance(q, dict):
            continue
        cmd = q.get("cmd", "entity")
        qid = str(q.get("query_id") or "Q%02d" % (i + 1))
        t0 = time.time()
        if cmd == "entity":
            r = cmd_entity(g, q.get("label", ""), q.get("type"))
        elif cmd == "neighbors":
            r = cmd_neighbors(g, q.get("node", ""), int(q.get("depth", 1)))
        elif cmd == "path":
            r = cmd_path(g, q.get("from", ""), q.get("to", ""), int(q.get("max_hops", 4)))
        elif cmd == "compare":
            r = cmd_compare(g, q.get("left", ""), q.get("right", ""), q.get("metric", ""), sources)
        elif cmd == "unsupported":
            r = cmd_unsupported(g, q.get("a", ""), q.get("b", ""), q.get("type", ""),
                                q.get("condition", ""))
        elif cmd == "list":
            r = cmd_list(g, q.get("type"))
        else:
            r = {"query": cmd, "status": "error", "error": "unknown cmd '%s'" % cmd}
        r["query_id"] = qid
        r["question"] = q.get("question", "")
        r["executed"] = True
        r["elapsed_ms"] = int((time.time() - t0) * 1000)
        out.append(r)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="query the evidence-bound graph")
    ap.add_argument("cmd", choices=["entity", "neighbors", "path", "compare",
                                    "unsupported", "list", "run"])
    ap.add_argument("--graph", required=True)
    ap.add_argument("--input", default="", help="case input dir (needed by compare)")
    ap.add_argument("--label", default="")
    ap.add_argument("--type", default="")
    ap.add_argument("--node", default="")
    ap.add_argument("--from", dest="from_", default="")
    ap.add_argument("--to", default="")
    ap.add_argument("--a", default="")
    ap.add_argument("--b", default="")
    ap.add_argument("--metric", default="")
    ap.add_argument("--condition", default="")
    ap.add_argument("--depth", type=int, default=1)
    ap.add_argument("--max-hops", type=int, default=4)
    ap.add_argument("--spec", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--write-into-graph", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    g = Graph(K.read_json(args.graph))
    sources = None
    if args.cmd in ("compare",) or args.input:
        sources, _ = K.load_case(args.input) if args.input else (None, None)

    if args.cmd == "run":
        if not args.spec:
            print("[kg_query] --run needs --spec", file=sys.stderr)
            return 2
        results = run_spec(g, K.read_json(args.spec), sources)
        payload = {"tool": "kg_query", "graph": os.path.abspath(args.graph),
                   "n_queries": len(results),
                   "results": results}
        if args.write_into_graph:
            graph = K.read_json(args.graph)
            graph["queries"] = payload["results"]
            K.write_json(args.graph, graph)
            print("[kg_query] wrote %d executed queries into graph.queries" % len(results))
        if args.out:
            K.write_json(args.out, payload)
        n_hit = sum(1 for r in results if r.get("status") == "hit")
        print("[kg_query] executed %d queries: hit=%d empty=%d undetermined=%d"
              % (len(results), n_hit,
                 sum(1 for r in results if r.get("status") == "empty"),
                 sum(1 for r in results if r.get("status") == "undetermined")))
        for r in results:
            print("  %-4s %-11s %-12s %s" % (r.get("query_id"), r.get("query"), r.get("status"),
                                             (r.get("question") or "")[:70]))
        return 0 if n_hit else 1

    dispatch = {"entity": lambda: cmd_entity(g, args.label, args.type or None),
                "neighbors": lambda: cmd_neighbors(g, args.node or args.label, args.depth),
                "path": lambda: cmd_path(g, args.from_, args.to, args.max_hops),
                "compare": lambda: cmd_compare(g, args.a or args.from_, args.b or args.to, args.metric, sources),
                "unsupported": lambda: cmd_unsupported(g, args.a, args.b, args.type or "related_to",
                                                       args.metric or args.condition),
                "list": lambda: cmd_list(g, args.type or None)}
    res = dispatch[args.cmd]()
    if args.out:
        K.write_json(args.out, res)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("status") == "hit" else 1


if __name__ == "__main__":
    sys.exit(main())
