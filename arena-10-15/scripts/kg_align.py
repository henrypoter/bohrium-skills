#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kg_align.py -- entity alignment assistant.

Two modes
---------
--suggest : scan graph.json, propose candidate pairs (cross-paper identical
            canonical labels, acronym/full-form pairs, alias-rule hits,
            same-name conflicts) with an explainable recommendation
            (merge / keep_separate / review) and the *evidence* quotes.
            Writes an alignment proposal JSON (nothing is applied silently).

--apply   : take a reviewed decisions JSON and merge it into the graph's
            /alignment/decisions (dedup on decision_id).  Every merge must
            carry an allowed basis, every keep_separate an allowed reason;
            otherwise the command fails loudly.

Usage
-----
    python3 scripts/kg_align.py --input /input --graph graph.json --suggest --out align_prop.json
    python3 scripts/kg_align.py --graph graph.json --apply reviewed.json --out graph.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_core as K  # noqa: E402
import kg_build as KB  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)


def evidence_first(node):
    for e in node.get("evidence", []):
        return {"source_id": e["source_id"], "paragraph_id": e["paragraph_id"],
                "quote": e["quote"][:160], "locator_scheme": e.get("locator_scheme", "")}
    return {}


def suggest(graph, sources, vocab, aliases):
    idx = K.ProvenanceIndex(sources)
    pairs = []
    nodes = [n for n in K.as_list(graph.get("nodes")) if n.get("evidence")]
    alias_pairs = aliases.get("known_alias_pairs", [])
    generic = {K.canon_label(g) for g in aliases.get("generic_terms_never_identity_evidence", [])}
    priv = set(vocab.get("private_instance_types", []))

    # cross-paper candidates: same canonical label OR acronym/full-form OR vocab alias
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            a, b = nodes[i], nodes[j]
            sa = a["evidence"][0]["source_id"]
            sb = b["evidence"][0]["source_id"]
            if sa == sb:
                continue
            if a.get("type") != b.get("type"):
                continue
            la, lb = a.get("label", ""), b.get("label", "")
            ca, cb = K.canon_label(la), K.canon_label(lb)
            ev_a, ev_b = evidence_first(a), evidence_first(b)
            c = {
                "candidate_id": "P%03d" % (len(pairs) + 1),
                "left": {"node_id": a["node_id"], "label": la, "type": a.get("type"),
                         "source_id": sa, "paragraph_id": ev_a.get("paragraph_id"),
                         "quote": ev_a.get("quote", "")},
                "right": {"node_id": b["node_id"], "label": lb, "type": b.get("type"),
                          "source_id": sb, "paragraph_id": ev_b.get("paragraph_id"),
                          "quote": ev_b.get("quote", "")},
                "triggers": [],
                "recommendation": "review",
                "basis": "",
                "reason": "",
                "conflicts": [],
            }
            if ca == cb and ca:
                c["triggers"].append("same canonical label across papers")
                c["basis"] = "same_canonical_form"
            elif K.acronym_expansion_match(la, lb) or K.acronym_expansion_match(lb, la):
                c["triggers"].append("acronym / full-form match")
                c["basis"] = "acronym_expansion"
            else:
                hit = False
                for x, y in alias_pairs:
                    if K.canon_label(la) == K.canon_label(x) and K.canon_label(lb) == K.canon_label(y):
                        hit = True
                    if K.canon_label(la) == K.canon_label(y) and K.canon_label(lb) == K.canon_label(x):
                        hit = True
                if hit:
                    c["triggers"].append("vocabulary alias pair")
                    c["basis"] = "same_canonical_form"
            if not c["triggers"]:
                continue
            if ca in generic:
                c["recommendation"] = "keep_separate"
                c["reason"] = "generic_term_shared_only"
                c["conflicts"].append("generic method/material term is not identity evidence")
            elif a.get("type") in priv:
                c["recommendation"] = "keep_separate"
                c["reason"] = "same_name_different_object"
                c["conflicts"].append("paper-private type '%s' must not merge without a text anchor"
                                      % a.get("type"))
            elif c["triggers"]:
                ctx = K.compare_candidate_pair(
                    {"source_id": sa, "label": la, "type": a.get("type"),
                     "context": ev_a.get("quote", ""), "attributes": a.get("attributes") or {}},
                    {"source_id": sb, "label": lb, "type": b.get("type"),
                     "context": ev_b.get("quote", ""), "attributes": b.get("attributes") or {}})
                c["conflicts"].extend(ctx.get("conflicts", []))
                c["reasons"] = ctx.get("reasons", [])
                if ctx["action"] == "reject":
                    c["recommendation"] = "keep_separate"
                    c["reason"] = ("numeric_result_conflict" if any("conflict" in x for x in ctx["conflicts"])
                                   else "insufficient_evidence")
                    c["basis"] = ""
                elif ctx["action"] == "merge":
                    c["recommendation"] = "merge"
                else:
                    c["recommendation"] = "review"
            pairs.append(c)
    return pairs


def apply_decisions(graph, decisions, vocab):
    bases = set(vocab.get("merge_bases", []))
    reasons = set(vocab.get("keep_separate_reasons", []))
    have = {d.get("decision_id") for d in graph["alignment"]["decisions"]}
    errors = []
    added = 0
    for d in K.as_list(decisions):
        act = str(d.get("action", "")).lower()
        did = str(d.get("decision_id") or "MAN-%03d" % (len(graph["alignment"]["decisions"]) + added + 1))
        if did in have:
            continue
        if act in ("merge", "merged") and str(d.get("basis", "")) not in bases:
            errors.append("decision %s: merge needs a basis in %s (got '%s')"
                          % (did, sorted(bases), d.get("basis", "")))
        if act in ("keep_separate", "separate") and str(d.get("reason", "")) not in reasons:
            errors.append("decision %s: keep_separate needs a reason in %s (got '%s')"
                          % (did, sorted(reasons), d.get("reason", "")))
        if errors:
            continue
        dd = dict(d)
        dd["decision_id"] = did
        graph["alignment"]["decisions"].append(dd)
        added += 1
    return added, errors


def main(argv=None):
    ap = argparse.ArgumentParser(description="entity alignment assistant")
    ap.add_argument("--graph", required=True)
    ap.add_argument("--input", default="", help="case input dir (needed for --suggest)")
    ap.add_argument("--suggest", action="store_true")
    ap.add_argument("--apply", default="", help="reviewed decisions JSON to merge in")
    ap.add_argument("--out", default="", help="where to write the result")
    ap.add_argument("--threshold", type=float, default=0.0)
    args = ap.parse_args(argv)

    graph = K.read_json(args.graph)
    vocab, aliases = K.load_vocab(SKILL_DIR)

    if args.suggest:
        if not args.input:
            print("[kg_align] ERROR: --suggest needs --input", file=sys.stderr)
            return 2
        sources, _ = K.load_case(args.input)
        pairs = suggest(graph, sources, vocab, aliases)
        payload = {"tool": "kg_align", "mode": "suggest", "graph": os.path.abspath(args.graph),
                   "candidate_pairs": pairs,
                   "instructions": "review each pair: set action=merge/keep_separate/conflict, fill basis/reason, then run --apply"}
        out = args.out or args.graph.replace(".json", ".align-suggest.json")
        K.write_json(out, payload)
        n_merge = sum(1 for p in pairs if p["recommendation"] == "merge")
        n_keep = sum(1 for p in pairs if p["recommendation"] == "keep_separate")
        print("[kg_align] %d candidate pairs -> merge:%d keep:%d review:%d  -> %s"
              % (len(pairs), n_merge, n_keep, len(pairs) - n_merge - n_keep, out))
        for p in pairs:
            print("  %s  %-22s [%s#%s]  <->  %-22s [%s#%s]  -> %s (%s)"
                  % (p["candidate_id"], p["left"]["label"][:22], p["left"]["source_id"],
                     p["left"]["paragraph_id"], p["right"]["label"][:22],
                     p["right"]["source_id"], p["right"]["paragraph_id"],
                     p["recommendation"], "; ".join(p["triggers"]) or ",".join(p["conflicts"][:1])))
        return 0

    if args.apply:
        try:
            payload = K.read_json(args.apply)
        except Exception as exc:
            print("[kg_align] ERROR: cannot read apply file: %s" % exc, file=sys.stderr)
            return 2
        decisions = payload.get("decisions", payload if isinstance(payload, list) else [])
        added, errors = apply_decisions(graph, decisions, vocab)
        out = args.out or args.graph
        K.write_json(out, graph)
        for e in errors:
            print("[kg_align] ERROR: %s" % e, file=sys.stderr)
        print("[kg_align] applied %d decision(s) -> %s (total %d)"
              % (added, out, len(graph["alignment"]["decisions"])))
        return 1 if errors else 0

    print("[kg_align] nothing to do: pass --suggest or --apply", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
