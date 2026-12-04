#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kg_export.py -- export the graph to readable, reviewable formats.

Formats
-------
* json   (canonical graph.json, already the native form)
* tsv    (nodes.tsv / edges.tsv / evidence.tsv - spreadsheet friendly)
* dot    (Graphviz: solid=accepted, dashed=candidate/conflict; colour per paper)
* md     (human-readable evidence ledger)
* html   (self-contained static report: nodes, edges, evidence, queries,
          alignment decisions, uncertainty, change log - no JS, no network)

Usage
-----
    python3 scripts/kg_export.py --graph graph.json --input /input \
        --formats dot,tsv,md,html --outdir /app/output
"""

from __future__ import annotations

import argparse
import html as _html
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_core as K  # noqa: E402


def esc(s):
    return _html.escape(str(s or ""), quote=True)


def tsv_export(graph, outdir):
    nodes = K.as_list(graph.get("nodes"))
    edges = K.as_list(graph.get("edges"))
    with open(os.path.join(outdir, "nodes.tsv"), "w", encoding="utf-8") as fh:
        fh.write("node_id\tlabel\ttype\taliases\tsource_ids\tparagraphs\tstatus\n")
        for n in nodes:
            fh.write("%s\t%s\t%s\t%s\t%s\t%s\t%s\n" % (
                n.get("node_id"), K.norm_ws(n.get("label", "")), n.get("type"),
                "|".join(K.as_list(n.get("aliases"))),
                "|".join(sorted({e["source_id"] for e in n.get("evidence", [])})),
                "|".join(sorted({e["paragraph_id"] for e in n.get("evidence", [])})),
                n.get("status", "accepted")))
    with open(os.path.join(outdir, "edges.tsv"), "w", encoding="utf-8") as fh:
        fh.write("edge_id\ttype\tfrom\tto\tcondition\tevidence_strength\tstatus\tsource_ids\tparagraphs\n")
        for e in edges:
            fh.write("%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n" % (
                e.get("edge_id"), e.get("type"), e.get("from"), e.get("to"),
                K.norm_ws(e.get("condition", "")), e.get("evidence_strength", ""),
                e.get("status", ""), "|".join(sorted({ev["source_id"] for ev in e.get("evidence", [])})),
                "|".join(sorted({ev["paragraph_id"] for ev in e.get("evidence", [])}))))
    with open(os.path.join(outdir, "evidence.tsv"), "w", encoding="utf-8") as fh:
        fh.write("owner_kind\towner_id\tsource_id\tparagraph_id\tlocator_scheme\tvoice\tmatch\tquote\n")
        for kind, coll, key in (("node", nodes, "node_id"), ("edge", edges, "edge_id")):
            for item in coll:
                for ev in item.get("evidence", []):
                    fh.write("%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n" % (
                        kind, item.get(key), ev.get("source_id"), ev.get("paragraph_id"),
                        ev.get("locator_scheme", ""), ev.get("voice", ""), ev.get("match", ""),
                        K.norm_ws(ev.get("quote", "")).replace("\t", " ")))
    return ["nodes.tsv", "edges.tsv", "evidence.tsv"]


def dot_export(graph, outdir):
    nodes = {n["node_id"]: n for n in K.as_list(graph.get("nodes"))}
    edges = K.as_list(graph.get("edges"))
    palette = {"primary": "#1f77b4", "secondary": "#d62728", "third": "#2ca02c"}
    lines = ["digraph litkg {", "  rankdir=LR;", "  node [fontname=Helvetica fontsize=10];",
             "  edge [fontname=Helvetica fontsize=8];"]
    for nid, n in nodes.items():
        srcs = sorted({e["source_id"] for e in n.get("evidence", [])})
        col = palette.get(srcs[0], "#555555") if len(srcs) == 1 else "#6a3d9a"
        label = "%s\\n(%s)" % (K.display_normalize(n.get("label", "")).replace('"', "'"), n.get("type", ""))
        lines.append('  "%s" [label="%s" color="%s" penwidth=2];' % (nid, label, col))
    for e in edges:
        st = str(e.get("status", "accepted")).lower()
        style = "solid" if st in ("accepted", "confirmed") else ("dashed" if st == "candidate" else "dotted")
        lbl = "%s%s" % (e.get("type", ""), (" [" + e.get("evidence_strength", "") + "]") if e.get("evidence_strength") else "")
        lines.append('  "%s" -> "%s" [label="%s" style=%s];' % (e.get("from"), e.get("to"), lbl.replace('"', "'"), style))
    lines.append("}")
    path = os.path.join(outdir, "graph.dot")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return ["graph.dot"]


def md_export(graph, outdir):
    nodes = K.as_list(graph.get("nodes"))
    edges = K.as_list(graph.get("edges"))
    by_id = {n["node_id"]: n for n in nodes}
    L = []
    L.append("# evidence ledger -- %s\n" % graph.get("graph_id", "litkg"))
    L.append("schema: %s | nodes=%d edges=%d\n" % (graph.get("schema_ref", ""), len(nodes), len(edges)))
    L.append("> locator note: %s\n" % (graph.get("provenance", {}).get("note", "")))
    L.append("\n## papers\n")
    for s in graph.get("provenance", {}).get("sources", []):
        L.append("- **%s** doi=%s title=%s paragraphs=%d sha256=%s license=%s"
                 % (s.get("source_id"), s.get("doi") or "-", s.get("title") or "-",
                    s.get("paragraphs", 0), (s.get("sha256") or "")[:12], s.get("license") or "-"))
    L.append("\n## nodes\n")
    for n in nodes:
        L.append("### %s  `%s` (%s)" % (n.get("label"), n.get("node_id"), n.get("type")))
        for ev in n.get("evidence", []):
            L.append("- %s#%s (%s, %s) \"%s\""
                     % (ev.get("source_id"), ev.get("paragraph_id"),
                        ev.get("locator_scheme", ""), ev.get("voice", ""), ev.get("quote", "")))
        if n.get("notes"):
            L.append("  - note: %s" % n["notes"])
    L.append("\n## edges\n")
    for e in edges:
        a, b = by_id.get(e.get("from"), {}), by_id.get(e.get("to"), {})
        L.append("### %s: %s --%s--> %s  (%s, %s)" % (
            e.get("edge_id"), a.get("label", e.get("from")), e.get("type"),
            b.get("label", e.get("to")), e.get("evidence_strength", ""), e.get("status", "")))
        if e.get("condition"):
            L.append("- condition: %s" % e["condition"])
        for ev in e.get("evidence", []):
            L.append("- %s#%s (%s) \"%s\""
                     % (ev.get("source_id"), ev.get("paragraph_id"), ev.get("locator_scheme", ""),
                        ev.get("quote", "")))
    L.append("\n## alignment decisions\n")
    for d in graph.get("alignment", {}).get("decisions", []):
        L.append("- **%s** action=%s basis=%s reason=%s -> %s"
                 % (d.get("decision_id"), d.get("action"), d.get("basis") or "-",
                    d.get("reason") or "-", d.get("result_node") or "-"))
        for c in K.as_list(d.get("candidates")):
            L.append("    - %s (%s, %s)" % (c.get("label") or c.get("node_id"), c.get("source_id"), c.get("type")))
    L.append("\n## uncertainty\n")
    for key in ("not_reported", "source_conflicts", "cannot_determine"):
        L.append("### %s" % key)
        for it in K.as_list(graph.get("uncertainty", {}).get(key)):
            L.append("- %s" % (it.get("item") or it.get("description") or json.dumps(it, ensure_ascii=False)))
    L.append("\n## queries\n")
    for q in K.as_list(graph.get("queries")):
        L.append("- **%s** %s -> %s (%d results) %s"
                 % (q.get("query_id"), q.get("question") or q.get("query"),
                    q.get("status"), q.get("result_count", 0), q.get("empty_reason", "")))
    L.append("\n## changes\n")
    for c in K.as_list(graph.get("changes")):
        L.append("- **%s** %s added=%s preserved=%d conflicts=%s"
                 % (c.get("change_id"), c.get("change_kind"),
                    ",".join(K.as_list(c.get("added_nodes"))[:6]),
                    len(K.as_list(c.get("node_ids_preserved"))),
                    len(K.as_list(c.get("conflicts")))))
    path = os.path.join(outdir, "evidence_ledger.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    return ["evidence_ledger.md"]


def html_export(graph, outdir):
    nodes = K.as_list(graph.get("nodes"))
    edges = K.as_list(graph.get("edges"))
    by_id = {n["node_id"]: n for n in nodes}
    h = []
    h.append("<!doctype html><meta charset='utf-8'><title>litkg report</title>")
    h.append("<style>body{font-family:system-ui,Arial;max-width:1100px;margin:2em auto;padding:0 1em}"
             "table{border-collapse:collapse;width:100%;margin:1em 0}td,th{border:1px solid #ccc;"
             "padding:4px 8px;font-size:13px;vertical-align:top}th{background:#f0f0f0}"
             ".q{color:#444;font-style:italic}.tag{background:#eef;border-radius:3px;padding:0 4px}"
             ".warn{color:#a33}.ok{color:#173}code{background:#f6f6f6;padding:1px 4px}</style>")
    h.append("<h1>literature knowledge graph &mdash; evidence report</h1>")
    h.append("<p>graph_id <code>%s</code> &middot; built %s &middot; %d nodes, %d edges</p>"
             % (esc(graph.get("graph_id")), esc(graph.get("built_with", {}).get("built_at_utc", "")),
                len(nodes), len(edges)))
    h.append("<p class='warn'>%s</p>" % esc(graph.get("provenance", {}).get("note", "")))
    h.append("<h2>papers</h2><table><tr><th>source_id</th><th>doi</th><th>title</th><th>file</th>"
             "<th>sha256</th><th>paragraphs</th><th>license</th></tr>")
    for s in graph.get("provenance", {}).get("sources", []):
        h.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td><code>%s</code></td><td>%d</td><td>%s</td></tr>"
                 % (esc(s.get("source_id")), esc(s.get("doi")), esc(s.get("title")), esc(s.get("file")),
                    esc((s.get("sha256") or "")[:16]), s.get("paragraphs", 0), esc(s.get("license"))))
    h.append("</table>")
    h.append("<h2>nodes</h2><table><tr><th>id</th><th>label</th><th>type</th><th>aliases</th>"
             "<th>evidence (paper#paragraph &middot; locator &middot; voice)</th></tr>")
    for n in nodes:
        evs = "<br>".join("%s#%s &middot; %s &middot; %s<br><span class='q'>%s</span>"
                          % (esc(ev.get("source_id")), esc(ev.get("paragraph_id")),
                             esc(ev.get("locator_scheme", "")), esc(ev.get("voice", "")),
                             esc(ev.get("quote", "")[:220])) for ev in n.get("evidence", []))
        h.append("<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                 % (esc(n.get("node_id")), esc(n.get("label")), esc(n.get("type")),
                    esc(", ".join(K.as_list(n.get("aliases")))), evs))
    h.append("</table>")
    h.append("<h2>edges</h2><table><tr><th>id</th><th>relation</th><th>from</th><th>to</th>"
             "<th>condition</th><th>strength</th><th>status</th><th>evidence</th></tr>")
    for e in edges:
        evs = "<br>".join("%s#%s <span class='q'>%s</span>"
                          % (esc(ev.get("source_id")), esc(ev.get("paragraph_id")),
                             esc(ev.get("quote", "")[:200])) for ev in e.get("evidence", []))
        h.append("<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
                 "<td>%s</td><td>%s</td><td>%s</td></tr>"
                 % (esc(e.get("edge_id")), esc(e.get("type")), esc(e.get("from")),
                    esc(e.get("to")), esc(e.get("condition", "")), esc(e.get("evidence_strength", "")),
                    esc(e.get("status", "")), evs))
    h.append("</table>")
    h.append("<h2>alignment decisions</h2><table><tr><th>id</th><th>action</th><th>basis/reason</th>"
             "<th>candidates</th><th>result</th></tr>")
    for d in graph.get("alignment", {}).get("decisions", []):
        cand = "<br>".join("%s [%s#%s] <span class='q'>%s</span>"
                           % (esc(c.get("label") or c.get("node_id")), esc(c.get("source_id", "")),
                              esc(c.get("paragraph_id", "")), esc(c.get("quote", "")[:120]))
                           for c in K.as_list(d.get("candidates")))
        h.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                 % (esc(d.get("decision_id")), esc(d.get("action")),
                    esc(d.get("basis") or d.get("reason")), cand, esc(d.get("result_node"))))
    h.append("</table>")
    h.append("<h2>uncertainty</h2><ul>")
    for key in ("not_reported", "source_conflicts", "cannot_determine"):
        for it in K.as_list(graph.get("uncertainty", {}).get(key)):
            h.append("<li><span class='tag'>%s</span> %s</li>"
                     % (esc(key), esc(it.get("item") or it.get("description") or json.dumps(it, ensure_ascii=False))))
    h.append("</ul>")
    h.append("<h2>executed queries</h2><table><tr><th>id</th><th>question</th><th>cmd</th><th>status</th><th>results</th><th>evidence</th></tr>")
    for q in K.as_list(graph.get("queries")):
        evs = "<br>".join("%s#%s <span class='q'>%s</span>"
                          % (esc(ev.get("source_id")), esc(ev.get("paragraph_id")),
                             esc(ev.get("quote", "")[:150])) for ev in K.as_list(q.get("evidence")))
        h.append("<tr><td>%s</td><td>%s</td><td><code>%s</code></td><td>%s</td><td>%d</td><td>%s</td></tr>"
                 % (esc(q.get("query_id")), esc(q.get("question") or q.get("query")),
                    esc(json.dumps({k: q.get(k) for k in ("label", "node", "from", "to", "a", "b", "type") if q.get(k) is not None}, ensure_ascii=False)),
                    esc(q.get("status")), q.get("result_count", 0), evs))
    h.append("</table>")
    h.append("<h2>change log</h2><ul>")
    for c in K.as_list(graph.get("changes")):
        h.append("<li><b>%s</b> %s &middot; added=%s &middot; preserved=%d &middot; conflicts=%d</li>"
                 % (esc(c.get("change_id")), esc(c.get("change_kind")),
                    esc(",".join(K.as_list(c.get("added_nodes"))[:8])),
                    len(K.as_list(c.get("node_ids_preserved"))), len(K.as_list(c.get("conflicts")))))
    h.append("</ul><hr><p class='ok'>generated by kg_export.py (pure stdlib). all quotes are verbatim substrings of the cited paragraphs.</p>")
    path = os.path.join(outdir, "report.html")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(h))
    return ["report.html"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="export the graph to readable formats")
    ap.add_argument("--graph", required=True)
    ap.add_argument("--input", default="")
    ap.add_argument("--formats", default="tsv,dot,md,html")
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args(argv)
    graph = K.read_json(args.graph)
    os.makedirs(args.outdir, exist_ok=True)
    made = []
    fmts = {f.strip() for f in args.formats.split(",") if f.strip()}
    if "json" in fmts:
        K.write_json(os.path.join(args.outdir, "graph.json"), graph)
        made.append("graph.json")
    if "tsv" in fmts:
        made += tsv_export(graph, args.outdir)
    if "dot" in fmts:
        made += dot_export(graph, args.outdir)
    if "md" in fmts:
        made += md_export(graph, args.outdir)
    if "html" in fmts:
        made += html_export(graph, args.outdir)
    print("[kg_export] wrote %d file(s) into %s: %s" % (len(made), args.outdir, ", ".join(made)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
