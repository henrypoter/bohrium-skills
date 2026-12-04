#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kg_add.py -- incremental update: add a paper without renumbering anything.

Rules
-----
* every node id of the base graph is preserved (node_ids_preserved);
* a new node whose canonical label+type already exists in the SAME paper only
  appends evidence to the existing node (no duplicate node created);
* a new node whose label matches a node of ANOTHER paper is not merged blindly:
  private instance types (samples, dataset/model instances, conditions, numeric
  results, findings) are recorded as kept_separate; shared concepts get an
  explicit alignment decision with a basis, and a same_as edge when accepted;
* relations that disagree with the base graph are recorded as conflicts
  (/uncertainty/source_conflicts + /changes[..].conflicts) instead of overwriting.

Usage
-----
    python3 scripts/kg_add.py --base graph.json --input /input --proposals new.json \
        --out graph.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_core as K  # noqa: E402
import kg_build as KB  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)


def main(argv=None):
    ap = argparse.ArgumentParser(description="incremental graph update")
    ap.add_argument("--base", required=True)
    ap.add_argument("--input", required=True)
    ap.add_argument("--proposals", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-auto-align", action="store_true")
    args = ap.parse_args(argv)

    base = K.read_json(args.base)
    sources, meta = K.load_case(args.input)
    if not sources:
        print("[kg_add] ERROR: no parsable material under %s" % args.input, file=sys.stderr)
        return 2
    vocab, aliases = K.load_vocab(SKILL_DIR)
    priv = set(vocab.get("private_instance_types", []))
    proposals = K.read_json(args.proposals)

    new_graph = KB.build(proposals, sources, vocab, auto_align=False)
    base_nodes = {n["node_id"]: n for n in base["nodes"]}
    preexisting_ids = set(base_nodes)
    added, appended, conflicts, kept_sep = [], [], [], []

    key_index = {}
    for n in base["nodes"]:
        for ev in n.get("evidence", []):
            key_index.setdefault((K.canon_label(n["label"]), n["type"], ev["source_id"]), []).append(n["node_id"])
        key_index.setdefault((K.canon_label(n["label"]), n["type"], "*"), []).append(n["node_id"])

    prop_by_id = {str(x.get("node_id", "")): x for x in K.as_list(proposals.get("nodes"))}
    for n in new_graph["nodes"]:
        srcs = {ev["source_id"] for ev in n["evidence"]}
        # explicit alignment requested by the agent: align_to / merge_into an existing node
        tgt_id = str(prop_by_id.get(n["node_id"], {}).get("align_to", "") or
                     prop_by_id.get(n["node_id"], {}).get("merge_into", "")).strip()
        if tgt_id and tgt_id in base_nodes and tgt_id != n["node_id"]:
            tgt = base_nodes[tgt_id]
            for ev in n["evidence"]:
                if ev not in tgt["evidence"]:
                    tgt["evidence"].append(ev)
            tgt["mentions"] = sorted({e["paragraph_id"] for e in tgt["evidence"]})
            tgt["source_ids"] = sorted({e["source_id"] for e in tgt["evidence"]})
            for al in K.as_list(prop_by_id.get(n["node_id"], {}).get("aliases")):
                if al not in tgt.setdefault("aliases", []):
                    tgt["aliases"].append(al)
            appended.append({"node_id": tgt_id, "from_new_id": n["node_id"],
                             "evidence_appended": len(n["evidence"]), "note": "explicit align_to"})
            if not any(d.get("decision_id") == "INC-AL-%s" % tgt_id
                       for d in base["alignment"]["decisions"]):
                base["alignment"]["decisions"].append({
                    "decision_id": "INC-AL-%s" % tgt_id,
                    "action": "merge",
                    "candidates": [{"node_id": tgt_id, "label": tgt["label"], "type": tgt["type"],
                                    "source_id": s2} for s2 in tgt["source_ids"]],
                    "basis": str(prop_by_id.get(n["node_id"], {}).get("align_basis", "same_canonical_form")),
                    "reason": str(prop_by_id.get(n["node_id"], {}).get("align_reason",
                                "identical canonical label and type; evidence of both papers bound to one node")),
                    "result_node": tgt_id,
                    "notes": "recorded by kg_add.py from the proposals' align_to field",
                    "evidence": tgt["evidence"][:2]})
            continue
        same_paper = key_index.get((K.canon_label(n["label"]), n["type"],
                                    next(iter(srcs), "*"))) or []
        same_paper = [x for x in same_paper]
        if same_paper:
            tgt = base_nodes[same_paper[0]]
            for ev in n["evidence"]:
                if ev not in tgt["evidence"]:
                    tgt["evidence"].append(ev)
            tgt["mentions"] = sorted({e["paragraph_id"] for e in tgt["evidence"]})
            tgt["source_ids"] = sorted({e["source_id"] for e in tgt["evidence"]})
            appended.append({"node_id": tgt["node_id"], "from_new_id": n["node_id"],
                             "evidence_appended": len(n["evidence"])})
            continue
        if n["node_id"] in base_nodes:
            tgt = base_nodes[n["node_id"]]
            tgt_srcs = {ev["source_id"] for ev in tgt.get("evidence", [])}
            if n["type"] in priv and srcs and tgt_srcs and srcs != tgt_srcs:
                # NEVER merge paper-private objects across papers on an id collision:
                # same surface, different physical/logical object -> new id + keep_separate.
                new_id = "%s~%s" % (n["node_id"], next(iter(srcs), "x"))
                n = dict(n)
                n["node_id"] = new_id
                n["notes"] = (n.get("notes", "") + " | kept separate from %s: paper-private object"
                              % tgt["node_id"]).strip(" |")
                base["nodes"].append(n)
                base_nodes[new_id] = n
                added.append(new_id)
                kept_sep.append({"new_node": new_id, "existing_node": tgt["node_id"],
                                 "label": n["label"], "reason": "same_name_different_object"})
                base["alignment"]["decisions"].append({
                    "decision_id": "INC-KS-%s" % new_id,
                    "action": "keep_separate",
                    "candidates": [{"node_id": tgt["node_id"], "label": tgt["label"],
                                    "source_id": sorted(tgt_srcs)[0], "type": tgt["type"]},
                                   {"node_id": new_id, "label": n["label"],
                                    "source_id": sorted(srcs)[0], "type": n["type"]}],
                    "basis": "", "reason": "same_name_different_object",
                    "notes": "id collision on a paper-private type across papers is evidence of "
                             "different objects, not of identity",
                    "evidence": []})
                continue
            cross_paper = bool(srcs and tgt_srcs and not (srcs & tgt_srcs))
            appended.append({"node_id": n["node_id"], "from_new_id": n["node_id"],
                             "evidence_appended": len(n["evidence"]),
                             "note": "id collision, evidence merged"})
            for ev in n["evidence"]:
                if ev not in tgt["evidence"]:
                    tgt["evidence"].append(ev)
            tgt["mentions"] = sorted({e["paragraph_id"] for e in tgt["evidence"]})
            tgt["source_ids"] = sorted({e["source_id"] for e in tgt["evidence"]})
            if cross_paper:
                base["alignment"]["decisions"].append({
                    "decision_id": "INC-AL-%s" % n["node_id"],
                    "action": "merge",
                    "candidates": [{"node_id": n["node_id"], "label": tgt["label"],
                                    "source_id": s, "type": tgt["type"]}
                                   for s in sorted(tgt["source_ids"])],
                    "basis": "same_canonical_form",
                    "reason": "identical canonical label and entity type in both papers; evidence "
                              "of both papers bound to one node",
                    "result_node": n["node_id"],
                    "notes": "recorded by kg_add.py when the new paper's evidence was bound to the "
                             "existing node; review basis or split with kg_align.py",
                    "evidence": tgt["evidence"][:2]})
            continue
        base["nodes"].append(n)
        base_nodes[n["node_id"]] = n
        added.append(n["node_id"])
        cross = key_index.get((K.canon_label(n["label"]), n["type"], "*"), [])
        cross = [c for c in cross if base_nodes[c]["node_id"] != n["node_id"] and
                 {e["source_id"] for e in base_nodes[c]["evidence"]} != srcs]
        for c in cross:
            if n["type"] in priv or base_nodes[c]["type"] in priv:
                kept_sep.append({"new_node": n["node_id"], "existing_node": c,
                                 "label": n["label"],
                                 "reason": "same_name_different_object"})
                d = {"decision_id": "INC-KS-%s-%s" % (c, n["node_id"]),
                     "action": "keep_separate",
                     "candidates": [{"node_id": c, "label": base_nodes[c]["label"],
                                     "source_id": base_nodes[c]["evidence"][0]["source_id"],
                                     "type": base_nodes[c]["type"]},
                                    {"node_id": n["node_id"], "label": n["label"],
                                     "source_id": next(iter(srcs), ""), "type": n["type"]}],
                     "basis": "", "reason": "same_name_different_object",
                     "notes": "paper-private object: the second paper reports its own sample/instance; "
                              "shared generic wording is not identity evidence",
                     "evidence": []}
                if not any(x.get("decision_id") == d["decision_id"] for x in base["alignment"]["decisions"]):
                    base["alignment"]["decisions"].append(d)
            else:
                d = {"decision_id": "INC-AL-%s-%s" % (c, n["node_id"]),
                     "action": "review",
                     "candidates": [{"node_id": c, "label": base_nodes[c]["label"],
                                     "source_id": base_nodes[c]["evidence"][0]["source_id"],
                                     "type": base_nodes[c]["type"]},
                                    {"node_id": n["node_id"], "label": n["label"],
                                     "source_id": next(iter(srcs), ""), "type": n["type"]}],
                     "basis": "same_canonical_form", "reason": "",
                     "notes": "kg_add.py proposes cross-paper identity: confirm basis or mark conflict",
                     "evidence": [n["evidence"][0]] if n["evidence"] else []}
                if not any(x.get("decision_id") == d["decision_id"] for x in base["alignment"]["decisions"]):
                    base["alignment"]["decisions"].append(d)

    base_ids = {e["edge_id"] for e in base["edges"]}
    for e in new_graph["edges"]:
        if e["edge_id"] in base_ids:
            tgt = [x for x in base["edges"] if x["edge_id"] == e["edge_id"]][0]
            if str(tgt.get("type")) != str(e.get("type")) or \
               (tgt.get("from"), tgt.get("to")) != (e.get("from"), e.get("to")):
                conflicts.append({"edge_id": e["edge_id"],
                                  "base": {"type": tgt.get("type"), "from": tgt.get("from"), "to": tgt.get("to")},
                                  "incoming": {"type": e.get("type"), "from": e.get("from"), "to": e.get("to")},
                                  "disposition": "base kept, incoming recorded as conflict"})
                base["uncertainty"]["source_conflicts"].append({
                    "conflict_id": "CF-INC-%02d" % (len(base["uncertainty"]["source_conflicts"]) + 1),
                    "description": "edge id %s restated differently by the new paper: %s vs %s"
                                   % (e["edge_id"], json.dumps({"t": tgt.get("type")}, ensure_ascii=False),
                                      json.dumps({"t": e.get("type")}, ensure_ascii=False)),
                    "evidence": (tgt.get("evidence", [])[:1] + e.get("evidence", [])[:1]),
                    "disposition": "unresolved"})
            else:
                for ev in e["evidence"]:
                    if ev not in tgt["evidence"]:
                        tgt["evidence"].append(ev)
            continue
        # relation-level conflict: opposite direction between the two papers
        for t in base["edges"]:
            if K.opposite_type(str(t.get("type"))) == str(e.get("type")) and \
               ((t.get("from"), t.get("to")) == (e.get("to"), e.get("from"))):
                conflicts.append({"edge_id": e["edge_id"], "conflicts_with": t["edge_id"],
                                  "disposition": "both kept, recorded as unresolved conflict"})
                base["uncertainty"]["source_conflicts"].append({
                    "conflict_id": "CF-INC-%02d" % (len(base["uncertainty"]["source_conflicts"]) + 1),
                    "description": "papers disagree: %s %s->%s vs %s %s->%s"
                                   % (t.get("type"), t.get("from"), t.get("to"),
                                      e.get("type"), e.get("from"), e.get("to")),
                    "evidence": (t.get("evidence", [])[:1] + e.get("evidence", [])[:1]),
                    "disposition": "unresolved"})
        base["edges"].append(e)

    # merge uncertainty from the incoming proposals (evidence already resolved)
    for key in ("not_reported", "source_conflicts", "cannot_determine"):
        for item in K.as_list(new_graph["uncertainty"].get(key)):
            if item not in base["uncertainty"].get(key, []):
                base["uncertainty"].setdefault(key, []).append(item)
    # merge hand-recorded alignment decisions from the incoming proposals
    have_dec = {d.get("decision_id") for d in base["alignment"]["decisions"]}
    for d in K.as_list(new_graph["alignment"].get("decisions")):
        if d.get("decision_id") not in have_dec:
            base["alignment"]["decisions"].append(d)

    # provenance / stats refresh
    prov_ids = {s["source_id"] for s in base["provenance"]["sources"]}
    for sid, doc in sources.items():
        if sid not in prov_ids:
            base["provenance"]["sources"].append({
                "source_id": sid, "doi": doc.doi, "title": doc.title, "authors": doc.author_names,
                "file": doc.origin, "origin_kind": doc.origin_kind, "sha256": doc.sha256,
                "license": doc.license, "paragraphs": len(doc.paragraphs),
                "locator_scheme": "jats-paragraph" if doc.origin_kind == "jats-xml" else "derived-paragraph",
                "page_numbers_available": False})
    base["provenance"]["input_files"].update(meta.get("files", {}))

    base["changes"].append({
        "change_id": "CH%02d" % (len(base["changes"]) + 1),
        "change_kind": "incremental_update",
        "at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "added_paper_source_ids": sorted(sources.keys()),
        "added_nodes": added,
        "merged_nodes": [a["node_id"] for a in appended],
        "kept_separate": kept_sep,
        "conflicts": conflicts,
        "node_ids_preserved": sorted(preexisting_ids),
        "notes": "existing node/edge ids are untouched; %d nodes added, %d evidence sets appended, "
                 "%d kept-separate, %d conflicts recorded" % (len(added), len(appended), len(kept_sep), len(conflicts)),
    })
    idx = K.ProvenanceIndex(sources)
    base["stats"] = KB.compute_stats(base, idx)
    K.write_json(args.out, base)
    print("[kg_add] added_nodes=%d appended_evidence=%d kept_separate=%d conflicts=%d -> %s"
          % (len(added), len(appended), len(kept_sep), len(conflicts), args.out))
    print("[kg_add] node ids preserved: %d (no renumbering)" % len(base["changes"][-1]["node_ids_preserved"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
