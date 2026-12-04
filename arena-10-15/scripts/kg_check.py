#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kg_check.py -- machine verification of a literature knowledge graph.

Every check below is derived from the task statement of reading15
(literature knowledge graph construction).  A check FAILS the run only when a
hard requirement of the task is violated, so the command can be used verbatim
as the acceptance gate of the workflow.

Usage
-----
    python3 scripts/kg_check.py --graph /app/output/graph.json \
        --input /input --result /app/output/result.json \
        [--out /app/output/check_report.json] [--strict]

Exit codes
----------
    0  all checks pass (warnings allowed unless --strict)
    1  at least one error-severity finding
    2  usage / IO problem (missing graph file, unreadable input dir ...)

Checks
------
A_node_evidence            every substantive node carries >=1 evidence slot
B_edge_evidence            every accepted edge carries >=1 evidence slot
C_quote_verbatim           quote must appear verbatim (normalised) in the cited paragraph
D_source_id_binding        evidence source_id must exist and must be the paragraph's paper
E_paragraph_locatable      paragraph_id must exist in that paper (JATS paragraph id, not page)
F_no_fabricated_quote      quote not present in *any* supplied paragraph -> fabrication
G_direction_consistency    no opposite-direction pair accepted on the same node pair;
                           asymmetric relation needs surface order evidence
H_type_cue_consistency     relation type supported by a lexical cue inside the quote
I_no_generic_backoff       generic 'related_to' forbidden where a typed cue exists
J_no_duplicate_nodes       same canonical label+type inside one paper -> duplicate node
K_merge_basis_recorded     cross-paper merge recorded with an allowed basis
L_private_instance_isolation  paper-private objects/numbers never merged across papers
M_conflict_unresolved_recorded  source conflicts / candidate relations recorded, not dropped
N_coverage_contract        required entity families, edge fields, evidence fields covered
O_locator_scheme_honesty   no invented PDF pages; ids labelled as JATS paragraphs
P_query_contract           >=3 executed queries, each with hits + evidence or honest empty
Q_result_contract          result.json carries case_id, status, sources, uncertainty, gain
R_change_record            graph records add/merge/conflict dispositions (incremental update)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_core as K  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)

EVIDENCE_REQUIRED = ("source_id", "paragraph_id", "quote", "locator_scheme")
NUMERIC_RE = re.compile(r"(?:[0-9]\.?|[^0-9])[.,][0-9]{1,6}")
CUE_NEG_PREFIX = re.compile(r"(?:not|never|no|rarely|fail(?:s|ed)?\s+to)\s+$", re.I)


class Report:
    def __init__(self):
        self.checks = {}   # id -> {status, findings[], stats}
        self.order = []
        self.routed = {}   # findings emitted by verify_evidence for other checks

    def route(self, fnds):
        """Move findings to the check that owns the violated requirement."""
        keep = []
        for f in fnds:
            cid = f["check"]
            if cid in ("C_quote_verbatim", "D_source_id_binding", "E_paragraph_locatable",
                       "F_no_fabricated_quote", "O_locator_scheme_honesty"):
                self.routed.setdefault(cid, []).append(f)
            else:
                keep.append(f)
        return keep

    def add(self, cid, findings, stats=None, status=None):
        errs = sum(1 for f in findings if f["severity"] == "error")
        warns = sum(1 for f in findings if f["severity"] == "warning")
        info = sum(1 for f in findings if f["severity"] == "info")
        st = status or ("fail" if errs else ("warn" if warns else "pass"))
        self.checks[cid] = {"status": st, "errors": errs, "warnings": warns,
                            "infos": info, "findings": findings,
                            "stats": stats or {}}
        self.order.append(cid)

    def as_dict(self):
        out = {}
        for cid in self.order:
            c = self.checks[cid]
            out[cid] = {"status": c["status"], "errors": c["errors"], "warnings": c["warnings"],
                        "infos": c.get("info", c.get("infos", 0)), "stats": c["stats"],
                        "findings": c["findings"]}
        return out


def F(cid, severity, message, ptr="", hint=""):
    return {"check": cid, "severity": severity, "message": message,
            "json_pointer": ptr, "fix_hint": hint}


def load_graph(path):
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------
# evidence slot verification (checks C, D, E, F, O)
# ---------------------------------------------------------------------------

def verify_evidence(slot, idx, sources, cid, findings, ctx):
    """Verify one evidence slot; return True when it is sound.

    Findings are filed under the check that OWNS the violated requirement:
      C_quote_verbatim      wording is not the exact wording of the source
      D_source_id_binding   quote belongs to another paper than claimed
      E_paragraph_locatable paragraph id unknown / not where the quote sits
      F_no_fabricated_quote quote exists in no supplied paragraph at all
      O_locator_scheme_honesty  invented page-like locator
      cid (A/B/K/M/P)      structural problems of the slot itself
    """
    def emit(owner, message, hint=""):
        findings.append(F(owner, "error", message, ctx, hint))

    ptr = ctx + "/evidence[%d]" % slot.get("_i", 0)
    missing = [k for k in EVIDENCE_REQUIRED if not str(slot.get(k, "")).strip()]
    if missing:
        emit(cid, "evidence slot missing field(s): %s" % ",".join(missing),
             "fill source_id/paragraph_id/quote/locator_scheme")
        return False
    sid, pid = str(slot["source_id"]).strip(), str(slot["paragraph_id"]).strip()
    quote_n = K.normalize_text(slot["quote"])
    if not quote_n:
        emit(cid, "empty quote", "quote the source wording")
        return False
    doc = sources.get(sid) or sources.get(sid.lower())
    if doc is None:
        hits_any = idx.substring_hits(quote_n)
        owners = sorted({"%s#%s" % (s_, p_) for s_, p_, _ in hits_any})
        if owners:
            emit("D_source_id_binding",
                 "source_id '%s' is not a supplied paper; this quote lives in %s"
                 % (sid, ", ".join(owners[:3])),
                 "bind the evidence to the paper that really contains the quote")
        else:
            emit("F_no_fabricated_quote",
                 "quote of unknown source '%s' appears in no supplied paragraph: %s"
                 % (sid, K.norm_ws(str(slot.get("quote", "")))[:80]),
                 "only quote text that exists in the supplied materials")
        return False
    real_pid = doc.find_para_id(pid)
    if real_pid is None:
        in_same = idx.substring_hits(quote_n, source_id=sid)
        found = sorted({p_ for _, p_, _ in in_same})
        emit("E_paragraph_locatable",
             "paragraph_id '%s' does not exist in paper '%s'" % (pid, sid),
             "cite a real paragraph id of that paper (e.g. %s)"
             % (found[0] if found else (doc.para_ids()[0] if doc.paragraphs else "?")))
        if found:
            emit("E_paragraph_locatable",
                 "the quote lives in paragraph %s of '%s', not in '%s'" % (found[0], sid, pid),
                 "fix paragraph_id to the paragraph containing the quote")
        return False
    para = doc.get_para(real_pid)
    full_n = K.normalize_text(para["text"])
    sound = True
    if quote_n == full_n or quote_n in full_n:
        pass                     # verbatim: whole paragraph or contiguous substring
    else:
        hits_sub = idx.substring_hits(quote_n)
        hits_fuzz = idx.fuzzy_hits(quote_n, source_id=sid)
        same_other = sorted({p_ for _, p_, _ in idx.substring_hits(quote_n, source_id=sid)})
        other_doc = sorted({"%s#%s" % (s_, p_) for s_, p_, _ in hits_sub})
        if same_other:
            emit("E_paragraph_locatable",
                 "quote is verbatim but sits in paragraph %s of '%s', not in the cited '%s'"
                 % (", ".join(same_other[:3]), sid, real_pid),
                 "point paragraph_id at the paragraph that contains the quote")
            sound = False
        elif other_doc:
            emit("D_source_id_binding",
                 "quote is verbatim but belongs to %s, not to '%s#%s'"
                 % (", ".join(other_doc[:3]), sid, real_pid),
                 "re-bind the evidence to the paper that contains this wording")
            sound = False
        elif hits_fuzz:
            emit("C_quote_verbatim",
                 "quote is not verbatim (closest paragraph of '%s' scores %.2f, wording differs)"
                 % (sid, hits_fuzz[0][2]),
                 "copy the exact wording; no paraphrase, no changed numbers")
            sound = False
        else:
            emit("F_no_fabricated_quote",
                 "quote found in no provided paragraph (fabricated evidence): %s"
                 % K.norm_ws(str(slot.get("quote", "")))[:80],
                 "remove the claim or cite a paragraph that states it")
            sound = False
    # locator honesty (check O)
    scheme = str(slot.get("locator_scheme", ""))
    if scheme not in ("jats-paragraph", "derived-paragraph", "manifest-field", "table-field"):
        emit("O_locator_scheme_honesty", "unknown locator_scheme '%s'" % scheme,
             "use jats-paragraph for JATS ids (never a PDF page number)")
        sound = False
    if "page" in slot or "pdf_page" in slot:
        emit("O_locator_scheme_honesty",
             "locator carries a page field although the case provides no PDF page numbers",
             "drop page and keep paragraph_id (JATS id)")
        sound = False
    if doc.origin_kind == "jats-xml" and scheme == "derived-paragraph":
        findings.append(F("O_locator_scheme_honesty", "warning",
                          "paper '%s' is JATS XML; its paragraph ids are original markup ids" % sid,
                          ctx, "set locator_scheme=jats-paragraph"))
    return sound


# ---------------------------------------------------------------------------
# main checks
# ---------------------------------------------------------------------------

def check_graph(graph, sources, meta, vocab, aliases, strict_generic=True):
    rep = Report()
    idx = K.ProvenanceIndex(sources)
    nodes = K.as_list(graph.get("nodes"))
    edges = K.as_list(graph.get("edges"))
    alignment = graph.get("alignment") or {}
    decisions = K.as_list(alignment.get("decisions"))
    queries = K.as_list(graph.get("queries"))
    changes = K.as_list(graph.get("changes"))
    ent_types = set(vocab.get("entity_types", {}))
    rel = vocab.get("relation_types", {})
    priv = set(vocab.get("private_instance_types", []))
    bases = set(vocab.get("merge_bases", []))
    keep_reasons = set(vocab.get("keep_separate_reasons", []))
    forbidden_strength = set(vocab.get("cooccurrence_forbidden_types", []))
    node_by_id = {}
    for n in nodes:
        nid = str(n.get("node_id", "")).strip()
        if nid:
            node_by_id.setdefault(nid, n)

    # ---- A: node evidence ------------------------------------------------
    fnds, bad = [], 0
    for i, n in enumerate(nodes):
        ptr = "/nodes[%d]" % i
        if not str(n.get("node_id", "")).strip():
            fnds.append(F("A_node_evidence", "error", "node without node_id", ptr, "assign stable ids"))
            bad += 1
            continue
        if str(n.get("type", "")) and str(n.get("type")) not in ent_types:
            fnds.append(F("A_node_evidence", "error", "node type '%s' not in schema entity_types"
                          % n.get("type"), ptr + "/type", "pick one of %s" % ",".join(sorted(ent_types))))
        evs = K.as_list(n.get("evidence"))
        if not evs:
            fnds.append(F("A_node_evidence", "error",
                          "node '%s' (%s) has no evidence slot" % (n.get("node_id"), n.get("label")),
                          ptr, "bind the node to a paragraph quote of the paper where it appears"))
            bad += 1
            continue
        ok_any = False
        for j, ev in enumerate(evs):
            if not isinstance(ev, dict):
                fnds.append(F("A_node_evidence", "error",
                              "node '%s' evidence entry %d is not an object with "
                              "source_id/paragraph_id/quote" % (n.get("node_id"), j), ptr,
                              "an evidence slot must be an object, not a bare paragraph id"))
                continue
            ev = dict(ev)
            ev["_i"] = j
            if verify_evidence(ev, idx, sources, "A_node_evidence", fnds, ptr):
                ok_any = True
        if not ok_any:
            bad += 1
    rep.add("A_node_evidence", rep.route(fnds), {"nodes": len(nodes),
                                                 "nodes_without_sound_evidence": bad})

    # ---- B: edge evidence ------------------------------------------------
    fnds, bad = [], 0
    for i, e in enumerate(edges):
        ptr = "/edges[%d]" % i
        st = str(e.get("status", "accepted")).lower()
        evs = K.as_list(e.get("evidence"))
        if st in ("rejected",) and not evs:
            continue
        if not evs:
            fnds.append(F("B_edge_evidence", "error",
                          "edge '%s' (%s: %s -> %s) has no evidence slot"
                          % (e.get("edge_id"), e.get("type"), e.get("from"), e.get("to")),
                          ptr, "every edge needs paper/段落/原文片段 or must be dropped"))
            bad += 1
            continue
        ok_any = False
        for j, ev in enumerate(evs):
            if not isinstance(ev, dict):
                fnds.append(F("B_edge_evidence", "error",
                              "edge '%s' evidence entry %d is not an object" % (e.get("edge_id"), j),
                              ptr, "an evidence slot must be an object, not a bare paragraph id"))
                continue
            ev = dict(ev)
            ev["_i"] = j
            if verify_evidence(ev, idx, sources, "B_edge_evidence", fnds, ptr):
                ok_any = True
        if not ok_any:
            bad += 1
    rep.add("B_edge_evidence", rep.route(fnds), {"edges": len(edges),
                                                 "edges_without_sound_evidence": bad})

    # ---- G: direction consistency ---------------------------------------
    fnds = []
    seen_pairs = {}
    for i, e in enumerate(edges):
        ptr = "/edges[%d]" % i
        st = str(e.get("status", "accepted")).lower()
        if st not in ("accepted", "confirmed", "merged"):
            continue
        t = str(e.get("type", ""))
        a, b = str(e.get("from", "")), str(e.get("to", ""))
        if not a or not b:
            fnds.append(F("G_direction_consistency", "error", "edge missing endpoints", ptr, ""))
            continue
        if a == b:
            fnds.append(F("G_direction_consistency", "error", "self-loop edge %s->%s" % (a, b), ptr,
                          "a relation must connect two distinct nodes"))
        key = tuple(sorted((a, b)))
        seen_pairs.setdefault(key, []).append((i, t, a, b))
        spec = rel.get(t)
        if spec and spec.get("asymmetric") and len(e.get("evidence") or []) >= 1:
            ev0 = (e.get("evidence") or [{}])[0]
            doc = sources.get(ev0.get("source_id"))
            para = doc.get_para(doc.find_para_id(ev0.get("paragraph_id"))) if doc else None
            if para:
                sa = node_by_id.get(a, {}) or {}
                sb = node_by_id.get(b, {}) or {}
                na = (sa.get("label", "") or a, sb.get("label", "") or b)
                verdict, win = K.direction_verdict(na[0], na[1], sa.get("aliases"),
                                                   sb.get("aliases"), spec, para["text"])
                if verdict == "reversed":
                    fnds.append(F("G_direction_consistency", "error",
                                  "paragraph states the relation in the OPPOSITE direction for '%s' %s->%s"
                                  % (t, na[0], na[1]), ptr,
                                  "flip from/to or record the paragraph's direction as a separate edge; "
                                  "surface window: %s" % win[:100]))
                elif verdict == "not-mentioned":
                    fnds.append(F("G_direction_consistency", "info",
                                  "at least one endpoint surface absent from the cited paragraph: "
                                  "direction cannot be verified from this quote", ptr,
                                  "prefer quoting the sentence that names both entities"))
                elif verdict == "no-cue":
                    fnds.append(F("G_direction_consistency", "warning",
                                  "no directional cue for '%s' near the two entity surfaces in the "
                                  "cited paragraph" % t, ptr,
                                  "cite the sentence where the subject acts on the object, or downgrade "
                                  "evidence_strength to inferred/cooccurrence"))
    for key, lst in seen_pairs.items():
        types = {t for _, t, _, _ in lst}
        for (_, t1, a1, b1) in lst:
            inv = K.opposite_type(t1)
            if inv and inv in types:
                for (i2, t2, a2, b2) in lst:
                    if t2 == inv and (a2, b2) == (b1, a1):
                        fnds.append(F("G_direction_consistency", "error",
                                      "opposite relations '%s'(%s->%s) and '%s'(%s->%s) both accepted on the same node pair"
                                      % (t1, a1, b1, t2, a2, b2), "/edges[%d]" % i2,
                                      "keep one direction with evidence, mark the other as conflict/unresolved"))
    rep.add("G_direction_consistency", fnds, {"edge_pairs": len(seen_pairs)})

    # ---- H: type / cue / strength consistency ---------------------------
    fnds = []
    for i, e in enumerate(edges):
        ptr = "/edges[%d]" % i
        t = str(e.get("type", ""))
        st = str(e.get("status", "accepted")).lower()
        strength = str(e.get("evidence_strength", "")).lower()
        if st in ("rejected", "conflict", "unresolved", "candidate"):
            continue
        if t and t not in rel:
            fnds.append(F("H_type_cue_consistency", "error", "relation type '%s' not in schema" % t, ptr,
                          "declare the type in schema/kg_schema.json first"))
            continue
        spec = rel.get(t, {})
        cues = [c.lower() for c in spec.get("cues", [])] + [c.lower() for c in spec.get("inverse_cues", [])]
        evs = K.as_list(e.get("evidence"))
        blob = []
        for ev in evs:
            doc = sources.get(ev.get("source_id"))
            if doc:
                pid = doc.find_para_id(ev.get("paragraph_id"))
                para = doc.get_para(pid)
                if para:
                    blob.append(K.normalize_text(para["text"]))
                    blob.append(K.normalize_text(ev.get("quote", "")))
        joined = " || ".join(blob)
        hit = [c for c in cues if c and c.replace(" ", "") in joined.replace(" ", "")]
        negated = False
        if not hit:
            negated = bool(re.search(r"(not|never|no|rarely|fails?\s+to|difficult)\s+\w{0,12}(use|employ|apply|support|outperform|evaluat|compar)", joined))
        if t == "same_as":
            fnds.append(F("H_type_cue_consistency", "error",
                          "hand-authored 'same_as' edge: identity must come from alignment decisions",
                          ptr, "record the merge in /alignment/decisions with a merge basis instead"))
        elif not hit and not negated and spec.get("asymmetric"):
            fnds.append(F("H_type_cue_consistency", "error",
                          "relation '%s' has no lexical cue of its type in the cited quote/paragraph" % t, ptr,
                          "choose the type the wording supports, or quote the sentence stating it"))
        elif negated and not hit:
            fnds.append(F("H_type_cue_consistency", "warning",
                          "quote contains a negated cue for '%s' - verify polarity" % t, ptr,
                          "if the paper denies the relation, use contradicts or drop the edge"))
        if strength == "cooccurrence" and t in forbidden_strength:
            fnds.append(F("H_type_cue_consistency", "error",
                          "evidence_strength=cooccurrence used for '%s' (co-occurrence is not direct evidence)" % t,
                          ptr, "cite the sentence stating the relation or downgrade the relation type"))
        if strength and strength not in set(vocab.get("evidence_strength", [])):
            fnds.append(F("H_type_cue_consistency", "error", "unknown evidence_strength '%s'" % strength, ptr, ""))
        if not strength:
            fnds.append(F("H_type_cue_consistency", "error", "edge has no evidence_strength", ptr,
                          "label direct / reported_secondhand / inferred / cooccurrence"))
    rep.add("H_type_cue_consistency", fnds, {"typed_relations": len(rel)})

    # ---- I: generic backoff --------------------------------------------
    fnds = []
    for i, e in enumerate(edges):
        t = str(e.get("type", ""))
        if not K.is_generic_type(t):
            continue
        st = str(e.get("status", "accepted")).lower()
        if st in ("rejected", "conflict", "unresolved", "candidate"):
            continue
        notes = str(e.get("notes", "")) + " " + str(e.get("condition", ""))
        supported = []
        for ev in K.as_list(e.get("evidence")):
            doc = sources.get(ev.get("source_id"))
            if not doc:
                continue
            pid = doc.find_para_id(ev.get("paragraph_id"))
            para = doc.get_para(pid)
            if not para:
                continue
            na = node_by_id.get(str(e.get("from", "")), {}) or {}
            nb = node_by_id.get(str(e.get("to", "")), {}) or {}
            for spec_name, spec in rel.items():
                if K.is_generic_type(spec_name) or spec_name == "same_as":
                    continue
                for x, y, ax, ay in ((na, nb, na.get("aliases"), nb.get("aliases")),
                                     (nb, na, nb.get("aliases"), na.get("aliases"))):
                    v, _w = K.direction_verdict(x.get("label", ""), y.get("label", ""),
                                                ax or [], ay or [], spec, para["text"])
                    if v == "consistent":
                        supported.append(spec_name)
                        break
        supported = sorted(set(supported))
        if supported and "generic-only" not in notes:
            fnds.append(F("I_no_generic_backoff", "error",
                          "generic relation '%s' although the cited paragraph supports the specific type(s) %s"
                          % (t, ",".join(supported[:4])), "/edges[%d]" % i,
                          "use the relation type the wording states; generic edges hide the evidence"))
        elif not supported and "generic-only" not in notes:
            fnds.append(F("I_no_generic_backoff", "warning",
                          "generic relation '%s' without a recorded reason for staying generic" % t,
                          "/edges[%d]" % i,
                          "add notes='generic-only: ...' or record the relation as candidate"))
    rep.add("I_no_generic_backoff", fnds, {"generic_edges": sum(1 for e in edges if K.is_generic_type(str(e.get("type", ""))))})

    # ---- J: duplicate nodes --------------------------------------------
    fnds = []
    buckets = {}
    for n in nodes:
        canon = K.canon_label(n.get("label", ""))
        if not canon:
            continue
        buckets.setdefault((canon, str(n.get("type", ""))), []).append(n)
        for alias in K.as_list(n.get("aliases")):
            ac = K.canon_label(alias)
            if ac and ac != canon:
                buckets.setdefault((ac, str(n.get("type", ""))), []).append(n)
    for (canon, typ), lst in buckets.items():
        if len(lst) < 2:
            continue
        ids = [str(x.get("node_id")) for x in lst]
        pairs_by_src = {}
        for x in lst:
            for ev in K.as_list(x.get("evidence")) or K.as_list(x.get("mentions")):
                pairs_by_src.setdefault(ev.get("source_id"), []).append(x.get("node_id"))
        same_paper_dups = {s: sorted(set(v)) for s, v in pairs_by_src.items() if len(set(v)) > 1}
        if same_paper_dups:
            fnds.append(F("J_no_duplicate_nodes", "error",
                          "duplicate nodes for '%s' (%s) inside the same paper %s"
                          % (lst[0].get("label"), typ, same_paper_dups),
                          "/nodes", "merge into one node id and keep every paragraph as evidence"))
        elif len(ids) > 1:
            linked = False
            for d in decisions:
                blob = json.dumps(d, ensure_ascii=False)
                if all(("%s" % i) in blob for i in ids):
                    linked = True
            if not linked:
                fnds.append(F("J_no_duplicate_nodes", "warning",
                              "nodes %s share canonical label '%s' across papers without an alignment decision"
                              % (",".join(ids), canon), "/alignment/decisions",
                              "record merge / keep-separate / conflict explicitly"))
    rep.add("J_no_duplicate_nodes", fnds, {"canonical_labels": len(buckets)})

    # ---- K: merge basis -----------------------------------------------
    fnds = []
    merged_n = kept_n = conflicted_n = 0
    for i, d in enumerate(decisions):
        ptr = "/alignment/decisions[%d]" % i
        act = str(d.get("action", "")).lower()
        cands = K.as_list(d.get("candidates"))
        for c in cands:
            if isinstance(c, dict) and c.get("node_id") and c["node_id"] not in node_by_id:
                fnds.append(F("K_merge_basis_recorded", "error",
                              "decision %s references node '%s' that is not in the graph"
                              % (d.get("decision_id"), c["node_id"]), ptr,
                              "alignment decisions must point at real node ids"))
        if act in ("merge", "merged"):
            merged_n += 1
            basis = str(d.get("basis", ""))
            if basis not in bases:
                fnds.append(F("K_merge_basis_recorded", "error",
                              "merge decision without an allowed basis (got '%s')" % basis, ptr,
                              "basis in %s" % ",".join(sorted(bases))))
            srcs = {c.get("source_id") for c in cands if isinstance(c, dict)}
            if len(srcs) < 2:
                fnds.append(F("K_merge_basis_recorded", "warning",
                              "merge decision covers a single paper only", ptr,
                              "cross-paper alignment needs candidates from two source_ids"))
            if not K.as_list(d.get("evidence")):
                fnds.append(F("K_merge_basis_recorded", "error", "merge without paragraph evidence", ptr,
                              "quote the sentence declaring the alias (parenthetical, 'also known as', ...)"))
            else:
                for j, ev in enumerate(K.as_list(d.get("evidence"))):
                    ev2 = dict(ev)
                    ev2["_i"] = j
                    verify_evidence(ev2, idx, sources, "K_merge_basis_recorded", fnds, ptr)
        elif act in ("keep_separate", "keep-separate", "separate"):
            kept_n += 1
            r = str(d.get("reason", ""))
            if r not in keep_reasons:
                fnds.append(F("K_merge_basis_recorded", "error",
                              "keep_separate without an allowed reason (got '%s')" % r, ptr,
                              "reason in %s" % ",".join(sorted(keep_reasons))))
        elif act in ("conflict", "unresolved", "review"):
            conflicted_n += 1
            if not (d.get("reason") or d.get("notes")):
                fnds.append(F("K_merge_basis_recorded", "error", "conflict decision without explanation", ptr,
                              "state which sources disagree and what cannot be decided"))
    rep.add("K_merge_basis_recorded", rep.route(fnds),
            {"decisions": len(decisions), "merges": merged_n, "keep_separate": kept_n,
             "conflicts": conflicted_n})

    # ---- L: private instance isolation --------------------------------
    fnds = []
    priv_nodes = [n for n in nodes if str(n.get("type", "")) in priv]
    for n in priv_nodes:
        evs = K.as_list(n.get("evidence")) or K.as_list(n.get("mentions"))
        srcs = sorted({ev.get("source_id") for ev in evs if ev.get("source_id")})
        if len(srcs) > 1:
            fnds.append(F("L_private_instance_isolation", "error",
                          "paper-private node '%s' (%s) bound to several papers %s"
                          % (n.get("node_id"), n.get("type"), srcs),
                          "/nodes", "create one node per paper; cross-paper identity needs an anchor in the text"))
    # numeric merge detection
    for i, d in enumerate(decisions):
        act = str(d.get("action", "")).lower()
        if act not in ("merge", "merged"):
            continue
        cands = K.as_list(d.get("candidates"))
        srcs = {c.get("source_id") for c in cands if isinstance(c, dict)}
        if len(srcs) < 2:
            continue
        vals = []
        for c in cands:
            for key in ("value", "result", "numeric_result"):
                if c.get(key):
                    vals.append(str(c[key]))
            for k, v in (c.get("attributes") or {}).items():
                if is_numeric_blob(v):
                    vals.append("%s=%s" % (k, v))
        distinct = {v for v in vals if v}
        merged_node = node_by_id.get(str(d.get("result_node", "")), {})
        mtype = str(merged_node.get("type", ""))
        if len(distinct) >= 2 and (mtype in priv or has_conflicting_numbers(distinct)):
            fnds.append(F("L_private_instance_isolation", "error",
                          "cross-paper merge combines different reported numbers/results %s into one node '%s'"
                          % (sorted(distinct)[:4], d.get("result_node")),
                          "/alignment/decisions[%d]" % i,
                          "keep the per-paper nodes and link them with a comparison edge instead"))
    # generic-term merge guard
    guard_terms = {t.lower() for t in aliases.get("generic_terms_never_identity_evidence", [])}
    for i, d in enumerate(decisions):
        if str(d.get("action", "")).lower() not in ("merge", "merged"):
            continue
        labels = [K.canon_label(c.get("label", "")) for c in K.as_list(d.get("candidates")) if isinstance(c, dict)]
        for lab in labels:
            if lab and lab in {K.canon_label(g) for g in guard_terms}:
                fnds.append(F("L_private_instance_isolation", "error",
                              "generic method/material term '%s' merged across papers without a same-object anchor" % lab,
                              "/alignment/decisions[%d]" % i,
                              "shared generic terminology is not identity evidence; keep separate nodes"))
                break
    rep.add("L_private_instance_isolation", fnds, {"private_nodes": len(priv_nodes)})

    # ---- M: conflicts / undetermined recorded --------------------------
    fnds = []
    stats = {}
    unc = graph.get("uncertainty") or {}
    for key in ("not_reported", "source_conflicts", "cannot_determine"):
        items = K.as_list(unc.get(key))
        stats[key] = len(items)
    total_und = sum(stats.values())
    n_papers = len(sources)
    if total_und == 0:
        sev = "error" if n_papers >= 2 else "warning"
        fnds.append(F("M_conflict_unresolved_recorded", sev,
                      "no not_reported / source_conflicts / cannot_determine entries recorded although "
                      "%d paper(s) were processed" % n_papers,
                      "/uncertainty", "state what the papers do not report, and keep disagreements "
                      "unresolved instead of dropping them"))
    for key in ("source_conflicts", "cannot_determine"):
        for j, item in enumerate(K.as_list(unc.get(key))):
            if isinstance(item, dict):
                evs = K.as_list(item.get("evidence"))
                if not evs:
                    fnds.append(F("M_conflict_unresolved_recorded", "error",
                                  "/uncertainty/%s[%d] has no evidence slots" % (key, j),
                                  "/uncertainty/%s[%d]" % (key, j), "cite both conflicting passages"))
                else:
                    for k, ev in enumerate(evs):
                        ev2 = dict(ev)
                        ev2["_i"] = k
                        verify_evidence(ev2, idx, sources, "M_conflict_unresolved_recorded", fnds,
                                        "/uncertainty/%s[%d]" % (key, j))
        if key == "source_conflicts":
            for j, item in enumerate(K.as_list(unc.get(key))):
                srcs = {ev.get("source_id") for ev in K.as_list(item.get("evidence")) if isinstance(ev, dict)}
                if len(srcs) < 2:
                    fnds.append(F("M_conflict_unresolved_recorded", "warning",
                                  "recorded conflict cites only %s" % (sorted(srcs) or "no source"),
                                  "/uncertainty/source_conflicts[%d]" % j,
                                  "a cross-paper conflict should cite the passage of each side"))
    # candidate relations that were dropped silently? (edges with status candidate)
    cand = [e for e in edges if str(e.get("status", "")).lower() in ("candidate", "unresolved")]
    stats["candidate_edges"] = len(cand)
    rep.add("M_conflict_unresolved_recorded", rep.route(fnds), stats)

    # ---- N: coverage contract -----------------------------------------
    fnds = []
    cov = vocab.get("coverage_matrix", {})
    fam_members = cov.get("family_members", {})
    present_fams = set()
    for n in nodes:
        t = str(n.get("type", ""))
        for fam, members in fam_members.items():
            if t in members:
                present_fams.add(fam)
    missing = [f for f in cov.get("required_entity_families", []) if f not in present_fams]
    if missing:
        fnds.append(F("N_coverage_contract", "error", "entity families not represented in the graph: %s" % missing,
                      "/nodes", "add evidence-bound nodes for the missing families (task requires them)"))
    req_edge = cov.get("required_edge_fields", [])
    for i, e in enumerate(edges):
        miss = [k for k in req_edge if e.get(k) in (None, "", [])]
        if miss:
            fnds.append(F("N_coverage_contract", "error", "edge '%s' missing field(s) %s" % (e.get("edge_id"), miss),
                          "/edges[%d]" % i, "fill type/from/to/condition/evidence_strength/evidence/status"))
    typed = {str(e.get("type")) for e in edges} - {"", None}
    if len(typed) < 2:
        fnds.append(F("N_coverage_contract", "warning", "graph uses only %d relation type(s)" % len(typed), "/edges",
                      "the task expects several relation types (uses / compares / outperforms / supports ...)"))
    rep.add("N_coverage_contract", fnds, {"families_present": sorted(present_fams),
                                          "relation_types_used": sorted(t for t in typed if t)})

    # ---- O: locator honesty (graph-wide) -------------------------------
    fnds = []
    prov = graph.get("provenance") or {}
    src_meta = {s.get("source_id"): s for s in K.as_list(prov.get("sources"))}
    for sid, doc in sources.items():
        if sid not in src_meta:
            fnds.append(F("O_locator_scheme_honesty", "warning",
                          "paper '%s' is not listed in /provenance/sources" % sid, "/provenance/sources",
                          "record source_id, doi, file and sha256 for every paper"))
    for sid, entry in src_meta.items():
        if entry.get("page") or entry.get("pdf_page"):
            fnds.append(F("O_locator_scheme_honesty", "error",
                          "provenance entry '%s' claims PDF pages although the package provides none" % sid,
                          "/provenance/sources", "use paragraph ids and say so"))
    blob = json.dumps(graph, ensure_ascii=False)
    for m in re.finditer(r"(?:PDF\s*page|page\s*no\.|页码)\s*[:：]?\s*\d+", blob, re.I):
        fnds.append(F("O_locator_scheme_honesty", "error",
                      "artifact claims a PDF page number ('%s') - the case provides JATS paragraph ids only"
                      % m.group(0)[:40], "/provenance", "replace with paragraph_id locators"))
    fnds += rep.routed.pop("O_locator_scheme_honesty", [])
    rep.add("O_locator_scheme_honesty", fnds, {"papers_provenanced": len(src_meta)})
    for cid in ("C_quote_verbatim", "D_source_id_binding", "E_paragraph_locatable",
                "F_no_fabricated_quote"):
        rep.add(cid, rep.routed.pop(cid, []),
                {"requirement": {"C_quote_verbatim": "quotes must be the exact wording of the source",
                                 "D_source_id_binding": "each quote must be bound to the paper that contains it",
                                 "E_paragraph_locatable": "each quote must resolve to a real paragraph id",
                                 "F_no_fabricated_quote": "no quote may exist only in the model's head"}[cid]})

    # ---- P: query contract --------------------------------------------
    fnds = []
    qmin = int(vocab.get("query_min_count", 3))
    if len(queries) < qmin:
        fnds.append(F("P_query_contract", "error", "only %d query/queries executed, task requires >= %d"
                      % (len(queries), qmin), "/queries", "run kg_query.py with at least 3 queries"))
    for i, q in enumerate(queries):
        ptr = "/queries[%d]" % i
        if not str(q.get("query", "")).strip():
            fnds.append(F("P_query_contract", "error", "query without text", ptr, ""))
        res = K.as_list(q.get("results"))
        for r in res:
            for eid in K.as_list(r.get("path_edge_ids")) if isinstance(r, dict) else []:
                if not any(str(e.get("edge_id")) == str(eid) for e in edges):
                    fnds.append(F("P_query_contract", "error",
                                  "query result cites edge_id '%s' which is not in the graph" % eid, ptr,
                                  "re-run the query after the graph changed"))
            if isinstance(r, dict) and r.get("evidence"):
                for j, ev in enumerate(K.as_list(r.get("evidence"))):
                    if isinstance(ev, dict):
                        ev2 = dict(ev)
                        ev2["_i"] = j
                        verify_evidence(ev2, idx, sources, "P_query_contract", fnds, ptr)
        if not res:
            und = q.get("undetermined") if isinstance(q.get("undetermined"), dict) else {}
            reason = str(q.get("empty_reason", "") or und.get("why", "")).strip()
            if not reason:
                fnds.append(F("P_query_contract", "error",
                              "query returned no result and records no empty_reason/undetermined.why", ptr,
                              "say why the graph cannot answer (missing entity/relation)"))
            if str(q.get("status", "")).lower() not in ("empty", "no_result", "undetermined"):
                fnds.append(F("P_query_contract", "error",
                              "empty query must carry status empty/no_result/undetermined", ptr, ""))
        else:
            if str(q.get("executed", "")).lower() not in ("true", "1", "yes") and q.get("executed") is not True:
                fnds.append(F("P_query_contract", "error",
                              "non-empty query not marked executed=true (results must come from a real run)", ptr,
                              "run scripts/kg_query.py and paste its output"))
    rep.add("P_query_contract", rep.route(fnds), {"queries": len(queries)})

    # ---- R: change record (incremental update) ------------------------
    fnds = []
    if not changes:
        fnds.append(F("R_change_record", "warning", "no /changes entries: incremental-update dispositions are not recorded",
                      "/changes", "log added_nodes / merged_nodes / conflicts / kept_separate / node_ids_preserved"))
    else:
        seen_add = seen_pres = False
        all_ids = set(node_by_id)
        accounted = set()
        for i, c in enumerate(changes):
            accounted |= {str(x) for x in K.as_list(c.get("node_ids_preserved"))}
            accounted |= {str(x) for x in K.as_list(c.get("preserved_node_ids"))}
            accounted |= {str(x) for x in K.as_list(c.get("unchanged_node_ids"))}
            accounted |= {str(x) for x in K.as_list(c.get("added_nodes"))}
            accounted |= {str(x) for x in K.as_list(c.get("merged_nodes"))}
            keys = set(c.keys())
            if {"added_nodes"} & keys:
                seen_add = True
            if {"node_ids_preserved", "preserved_node_ids", "unchanged_node_ids"} & keys:
                seen_pres = True
            for field in ("added_nodes", "merged_nodes", "conflicts", "kept_separate"):
                for v in K.as_list(c.get(field)):
                    if isinstance(v, str) and v not in node_by_id and v.startswith("N"):
                        fnds.append(F("R_change_record", "error",
                                      "/changes[%d].%s references unknown node '%s'" % (i, field, v),
                                      "/changes[%d]" % i, "reference ids that exist in the exported graph"))
        if not seen_pres:
            fnds.append(F("R_change_record", "error",
                          "change record does not show that pre-existing node ids were preserved",
                          "/changes", "add node_ids_preserved (stable ids across rebuilds)"))
        if not seen_add:
            fnds.append(F("R_change_record", "error", "change record has no added_nodes list", "/changes",
                          "record which nodes the new paper introduced"))
        missing_ids = sorted(all_ids - accounted)
        if missing_ids:
            fnds.append(F("R_change_record", "error",
                          "node ids present in the graph but absent from the change record: %s "
                          "(renumbered or lost during the update)" % missing_ids[:8],
                          "/changes", "every node must be listed as preserved or added; ids never change"))
    rep.add("R_change_record", fnds, {"changes": len(changes)})

    return rep


def is_numeric_blob(text):
    return bool(NUMERIC_RE.search(str(text or ""))) or bool(re.search(r"\d", str(text or "")))


def has_conflicting_numbers(vals):
    parsed = []
    for v in vals:
        m = re.search(r"([-+]?\d+(?:\.\d+)?)", str(v).replace("−", "-"))
        if m:
            parsed.append(float(m.group(1)))
    return len(set(parsed)) > 1


# ---------------------------------------------------------------------------
# result.json contract (Q)
# ---------------------------------------------------------------------------

def check_result(result, graph, rep, strict=False):
    fnds = []
    if result is None:
        fnds.append(F("Q_result_contract", "error", "result.json not provided/found", "",
                      "write /app/output/result.json with the fields required by the case"))
        rep.add("Q_result_contract", fnds, {})
        return
    req = ["case_id", "status", "sources", "uncertainty", "graph_quality", "gain", "change_record"]
    for k in req:
        if k not in result:
            fnds.append(F("Q_result_contract", "error", "result.json missing required field '%s'" % k,
                          "/%s" % k, "see templates/result.schema.json"))
    st = str(result.get("status", "")).lower()
    if st not in ("success", "partial", "cannot_judge", "refused", "failed"):
        fnds.append(F("Q_result_contract", "error", "status '%s' not in success|partial|cannot_judge|refused" % st,
                      "/status", "report the honest run state"))
    if st in ("partial", "cannot_judge", "refused", "failed") and not str(result.get("status_detail", "")).strip():
        fnds.append(F("Q_result_contract", "error", "non-success status without reason/limits", "/status_detail",
                      "state the cause and where a human can take over"))
    srcs = K.as_list(result.get("sources"))
    if not srcs:
        fnds.append(F("Q_result_contract", "error", "no sources recorded", "/sources",
                      "list every paper with source_id, doi, file, sha256"))
    ids = {s.get("source_id") for s in srcs if isinstance(s, dict)}
    gsrc = {ev.get("source_id") for n in K.as_list(graph.get("nodes"))
            for ev in (K.as_list(n.get("evidence")) or K.as_list(n.get("mentions"))) if isinstance(ev, dict)}
    gsrc |= {ev.get("source_id") for e in K.as_list(graph.get("edges"))
             for ev in K.as_list(e.get("evidence")) if isinstance(ev, dict)}
    gsrc.discard(None)
    unknown = gsrc - ids
    if unknown:
        fnds.append(F("Q_result_contract", "error",
                      "graph cites source_ids absent from result.sources: %s" % sorted(unknown), "/sources",
                      "declare the paper-level identity of every source used"))
    gq = result.get("graph_quality") or {}
    for k in ("nodes", "edges", "evidence_slots", "quotes_verbatim", "nodes_with_evidence",
              "edges_with_evidence", "queries_executed", "alignment_decisions",
              "cross_paper_merges", "conflicts_recorded", "unresolved_relations"):
        if k not in gq:
            fnds.append(F("Q_result_contract", "error", "graph_quality missing counter '%s'" % k,
                          "/graph_quality/%s" % k, "produce it with kg_build.py --emit-metrics"))
    if gq.get("quotes_verbatim") is False:
        fnds.append(F("Q_result_contract", "error", "graph_quality.quotes_verbatim=false", "/graph_quality",
                      "fix the quotes: no result may be shipped with non-verbatim evidence"))
    gain = result.get("gain") or {}
    for k in ("baseline", "skill_agent", "delta", "comparison_command", "conditions", "method"):
        if k not in gain:
            fnds.append(F("Q_result_contract", "error", "gain missing '%s'" % k, "/gain/%s" % k,
                          "copy templates/gain_protocol.json and fill it with measured numbers"))
    if not str(gain.get("comparison_command", "")).strip():
        fnds.append(F("Q_result_contract", "error", "gain.comparison_command empty", "/gain/comparison_command",
                      "record the exact command that recomputes the comparison"))
    for side in ("baseline", "skill_agent"):
        m = (gain.get(side) or {}).get("metrics")
        if not isinstance(m, dict) or "nodes" not in m or "quotes_verbatim_rate" not in m:
            fnds.append(F("Q_result_contract", "error", "gain.%s.metrics incomplete" % side,
                          "/gain/%s/metrics" % side, "measure with scripts/kg_gain.py --compare"))
    unc = result.get("uncertainty") or {}
    if not isinstance(unc, dict):
        fnds.append(F("Q_result_contract", "error", "uncertainty must be an object", "/uncertainty", ""))
    else:
        for k in ("not_reported", "unresolved_conflicts", "cannot_determine", "out_of_scope"):
            if k not in unc:
                fnds.append(F("Q_result_contract", "error", "uncertainty missing '%s'" % k, "/uncertainty/%s" % k,
                              "list what the materials do not report instead of guessing"))
    if not result.get("change_record"):
        fnds.append(F("Q_result_contract", "error", "change_record empty", "/change_record",
                      "record the incremental update disposition (adds/merges/conflicts/preserved ids)"))
    rep.add("Q_result_contract", fnds, {"required_fields": len(req)})


# ---------------------------------------------------------------------------
# cli
# ---------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description="verify a literature knowledge graph against the case materials")
    ap.add_argument("--graph", required=True, help="graph.json produced by kg_build/kg_add/kg_align")
    ap.add_argument("--input", required=True, help="case input directory (materials)")
    ap.add_argument("--result", default="", help="result.json to validate (optional)")
    ap.add_argument("--out", default="", help="write JSON report here")
    ap.add_argument("--strict", action="store_true", help="warnings also fail")
    ap.add_argument("--json", action="store_true", help="print machine-readable report to stdout")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.graph):
        print("[kg_check] ERROR: graph file not found: %s" % args.graph, file=sys.stderr)
        return 2
    try:
        graph = load_graph(args.graph)
    except Exception as exc:
        print("[kg_check] ERROR: graph is not valid JSON: %s" % exc, file=sys.stderr)
        return 2
    sources, meta = K.load_case(args.input)
    if not sources:
        print("[kg_check] ERROR: no parsable material under %s" % args.input, file=sys.stderr)
        return 2
    vocab, aliases = K.load_vocab(SKILL_DIR)
    rep = check_graph(graph, sources, meta, vocab, aliases, strict_generic=args.strict)
    result = None
    if args.result:
        try:
            result = load_graph(args.result)
        except Exception as exc:
            print("[kg_check] ERROR: result.json unreadable: %s" % exc, file=sys.stderr)
            return 2
    check_result(result, graph, rep, strict=args.strict)

    out = {"tool": "kg_check", "version": K.SKILL_VERSION, "graph": os.path.abspath(args.graph),
           "input": os.path.abspath(args.input), "status": "pass",
           "totals": {}, "checks": rep.as_dict(),
           "input_digest": {k: v for k, v in sorted(meta.get("files", {}).items())},
           "warnings_from_loader": meta.get("warnings", [])}
    errs = sum(c["errors"] for c in out["checks"].values())
    warns = sum(c["warnings"] for c in out["checks"].values())
    out["totals"] = {"checks": len(out["checks"]), "errors": errs, "warnings": warns,
                     "passed": sum(1 for c in out["checks"].values() if c["status"] == "pass"),
                     "failed": sum(1 for c in out["checks"].values() if c["status"] == "fail")}
    out["status"] = "fail" if errs else ("warn" if warns else "pass")
    if args.strict and warns:
        out["status"] = "fail"

    if args.out:
        K.write_json(args.out, out)
    if args.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print("kg_check report  (%s)" % out["graph"])
        print("%-34s %-6s %5s %5s" % ("check", "status", "err", "warn"))
        for cid, c in out["checks"].items():
            print("%-34s %-6s %5d %5d" % (cid, c["status"], c["errors"], c["warnings"]))
            for f in c["findings"][:12]:
                print("    - [%s] %s %s" % (f["severity"], f["message"], f["json_pointer"]))
                if f.get("fix_hint"):
                    print("      hint: %s" % f["fix_hint"])
            if len(c["findings"]) > 12:
                print("    ... %d more findings" % (len(c["findings"]) - 12))
        print("TOTAL errors=%d warnings=%d -> %s" % (errs, warns, out["status"]))
    return 1 if out["status"] == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
