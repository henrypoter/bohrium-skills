#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kg_extract.py -- deterministic candidate mining over the case materials.

The script does NOT pretend to be an oracle: it produces *candidates* with
verbatim quotes and paragraph ids.  Every candidate carries enough provenance
for the agent to confirm, correct or discard it before it enters the graph.

What it mines
-------------
1. explicit alias / abbreviation pairs   "graph neural network (GNN)"
2. self-declared method sentences        "we propose / use / employ X"
3. comparison & superiority sentences    "X outperforms / beats / is compared with Y"
4. metric + numeric result mentions      "accuracy of 92.3 %", "MAE = 1.5 eV"
5. dataset / task / material mentions    "on the ZINC dataset", "for molecular property prediction"
6. cited-work (second-hand) mentions     "Ref. [12] ...", "... et al."
7. conflict / limitation cue sentences   "however", "in contrast", "remains unclear"
8. author (researcher) mentions

Output: candidate JSON with counts (this is the efficiency gain: no manual
per-paper excerpting).

Usage
-----
    python3 scripts/kg_extract.py --input /input --out /app/work/candidates.json
    python3 scripts/kg_extract.py --input /input --format tsv
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kg_core as K  # noqa: E402

# ---------------------------------------------------------------- patterns

ALIAS_RE = re.compile(r"([A-Za-z][A-Za-z0-9&/\-']{2,60}(?:\s+[A-Za-z][A-Za-z0-9&/\-']{1,40}){0,6})"
                      r"\s*[\(（]\s*([A-Za-z][A-Za-z0-9\-]{1,15})\s*[\)）]")
ALIAS_RE2 = re.compile(r"[\(（]\s*([A-Za-z][A-Za-z0-9\-]{1,15})\s*[\)）]\s*(?:hereafter|abbreviated|denoted|short for)?")
FULL_FORM_RE = re.compile(r"([A-Za-z][A-Za-z0-9&/\-']{2,60}(?:\s+[A-Za-z][A-Za-z0-9&/\-']{1,40}){0,6})"
                          r"\s+([\(（])([A-Za-z][A-Za-z0-9\-]{1,15})([\)）])")
DECLARED_ALIAS_RE = re.compile(r"[\"'“‘]?([A-Za-z][A-Za-z0-9\-]{1,20})[\"'”’]?\s*"
                               r"(?:is|are|was|were|will be)?\s*(?:hereafter|denoted|referred to as|abbreviated as|called|termed|shown as)\s*[\"'“‘]?([A-Za-z][A-Za-z0-9\-]{1,24})", re.I)
SELF_ACTION_RE = re.compile(r"\b(?:we|our (?:method|approach|model|work|study|group|team)|this (?:work|study|paper)|the (?:proposed|proposed method|present work))\s+"
                            r"(?P<verb>propose[sd]?|introduce[sd]?|present[s]?(?:ed)?|develop(?:ed|s)?|design(?:ed|s)?|"
                            r"use[sd]?|us(?:e|ing)|employ(?:ed|s)?|adopt(?:ed|s)?|apply(?:ed|s)?|train(?:ed|s)?|"
                            r"evaluate[sd]?|test(?:ed|s)?|assess(?:ed|ed)?|compare[sd]?|report(?:ed|s)?|build(?:t|s)?|"
                            r"construct(?:ed|s)?|synthes(?:ize|e|ed)|fabricat(?:e|ed)|measure[sd]?|achieve[sd]?|reach(?:ed|es)?|"
                            r"extend[sd]?|improve[sd]?|outperform(?:ed|s)?|surpass(?:ed|es)?|beats?)\b"
                            r"[^.;,]{0,140}", re.I)
COMPARATIVE_RE = re.compile(r"\b(?P<a>[A-Za-z0-9][A-Za-z0-9&/\-'' .]{1,50}?)\s+"
                            r"(?P<cue>outperform(?:s|ed)?|better than|superior to|higher than|lower than|exceed(?:s|ed)?|"
                            r"surpass(?:es|ed)?|beats?|is faster than|more accurate than|performs better than|worse than|"
                            r"inferior to|compared (?:with|to)|versus|vs\.?|against|relative to|in comparison with)\s+"
                            r"(?P<b>[A-Za-z0-9][A-Za-z0-9&/\-'' .]{1,50}?)\s*(?=[,.;:)])", re.I)
METRIC_NUM_RE = re.compile(r"\b(?P<metric>[A-Za-z][A-Za-z0-9 /()\-]{0,38}?)"
                           r"\s*(?:of|=|:|is|was|reached|achieved|at|to)?\s*"
                           r"(?P<num>[-+−]?\d+(?:\.\d+)?(?:\s*[x×]\s*10\^?[-+]?\d+)?(?:\s*~\s*[-+]?\d+(?:\.\d+)?)?)\s*"
                           r"(?P<unit>[%°]|dBm?|eV|keV|MeV|GeV|nm|μm|µm|mm|cm|m\b|kg|mg|μg|µg|g\b|K\b|ms|ps|ns|s\b|MHz|GHz|THz|kcal/mol|kJ/mol|mol%|wt%|AUC|F1|accuracy|MAE|RMSE|R2|R\^?2|BLEU|ROUGE|EM|IoU|mAP|PPB|kDa|Da|bp|kb|reads|×)?\b")
DATASET_RE = re.compile(r"\b(?:on|using|over|from|in)\s+(?:the\s+)?(?P<name>[A-Z][A-Za-z0-9\-_]{2,28}(?:\s+(?:dataset|corpus|benchmark|suite|collection|cohort|bank))?)\b")
TASK_RE = re.compile(r"\b(?:for|to|toward|tasked with|in the task of|aimed at|applied to|used for)\s+"
                     r"(?P<name>[a-z][a-z0-9 \-]{4,70}?(?:prediction|classification|segmentation|detection|generation|retrieval|translation|"
                     r"summarization|estimation|analysis|screening|diagnosis|synthesis|optimization|planning|recognition|tracking|planning|regression|clustering))\b")
MATERIAL_RE = re.compile(r"\b(?P<name>[A-Z][A-Za-z0-9 ,\-]{3,60}?(?:oxide|carbide|nitride|sulfate|chloride|acetate|alloy|polymer|copolymer|hydrogel|nanoparticles?|nanotubes?|nanosheets?|frameworks?|composite|membrane|electrolyte|ceramic|resin|coating|alloy))s?\b")
ETAL_RE = re.compile(r"\b([A-Z][a-z]{2,20}(?:,?\s+and\s+[A-Z][a-z]{2,20})?)\s+et\s+al\.?", re.I)
BRACKET_CITE_RE = re.compile(r"(?:Ref[s]?\s*|reference\s*)?\[([0-9]{1,3}(?:\s*[,\-–]\s*[0-9]{1,3})*)\]")
CONFLICT_RE = re.compile(r"\b(however|in contrast|on the contrary|contrary to|unlike|whereas|remains unclear|"
                         r"cannot be determined|not reported|was not reported|were not reported|no data|"
                         r"data are not available|discrepanc|inconsistent|contradict|conflict|limitation|uncertain)\b", re.I)
NEGATION_RE = re.compile(r"\b(?:do(?:es)? not|didn't|not use|not employ|never|fails to|cannot)\b", re.I)
NOT_REPORTED_RE = re.compile(r"\b(?P<what>[A-Za-z][A-Za-z0-9 ,\-']{2,80}?)\s+"
                             r"(?:is|are|was|were)\s*(?:not|never)\s+(?:reported|provided|given|stated|measured|available|disclosed|evaluated)\b|"
                             r"\b(?:not|no)\s+(?:reported|provided|available|given|stated)\s+(?:value|data|result|information)s?\b", re.I)
SENT_SPLIT = re.compile(r"(?<=[.;:!?])\s+(?=[A-Z0-9(“\"'])")


def split_sentences(text):
    return [K.norm_ws(s) for s in SENT_SPLIT.split(text) if K.norm_ws(s)]


def surface_ok(surface: str) -> bool:
    s = surface.strip(" .,;:-—()[]'\"“”")
    if not s or len(s) > 60 or len(s) < 2:
        return False
    if re.fullmatch(r"[0-9.,%\s~x×+-]+", s):
        return False
    if re.search(r"\b(?:the|a|an|of|and|for|with|by|in|on|to|is|are|was|were|we|our)\b", s, re.I):
        return False
    return True


def clean_surface(s: str) -> str:
    return K.norm_ws(s).strip(" .,;:-—()[]{}'\"“”<>")


def mine_paragraph(sid, para, doc):
    """Return candidate dicts for one paragraph."""
    out = []
    pid = para["paragraph_id"]
    text = para["text"]
    for sent in split_sentences(text):
        low = sent.lower()

        # 1. alias pairs ------------------------------------------------
        for m in FULL_FORM_RE.finditer(sent):
            full, acr = clean_surface(m.group(1)), clean_surface(m.group(3))
            if K.acronym_expansion_match(acr, full):
                out.append(dict(kind="alias_pair", source_id=sid, paragraph_id=pid, quote=sent,
                                short=acr, full=full, basis="parenthetical_alias_pair"))
        for m in DECLARED_ALIAS_RE.finditer(sent):
            a, b = clean_surface(m.group(1)), clean_surface(m.group(2))
            out.append(dict(kind="alias_pair", source_id=sid, paragraph_id=pid, quote=sent,
                            short=b, full=a, basis="text_declared_alias"))

        # 2. self-declared actions -------------------------------------
        for m in SELF_ACTION_RE.finditer(sent):
            obj = sent[m.start():m.end()]
            out.append(dict(kind="action_mention", source_id=sid, paragraph_id=pid, quote=sent,
                            verb=m.group("verb").lower(), span=clean_surface(obj),
                            voice="author_self"))

        # 3. comparisons ------------------------------------------------
        for m in COMPARATIVE_RE.finditer(sent):
            a, b, cue = clean_surface(m.group("a")), clean_surface(m.group("b")), m.group("cue").lower()
            if surface_ok(a) and surface_ok(b):
                kind = "superiority" if any(k in cue for k in
                                            ("outperform", "better", "superior", "exceed", "surpass", "beat",
                                             "more accurate", "faster")) else "comparison"
                neg = bool(NEGATION_RE.search(sent[max(0, m.start() - 40):m.start() + 1]))
                out.append(dict(kind=kind, source_id=sid, paragraph_id=pid, quote=sent,
                                left=a, right=b, cue=cue, negated=neg))

        # 4. metric + number --------------------------------------------
        for m in METRIC_NUM_RE.finditer(sent):
            metric = clean_surface(m.group("metric"))
            if not surface_ok(metric) or len(metric) < 3:
                continue
            out.append(dict(kind="metric_value", source_id=sid, paragraph_id=pid, quote=sent,
                            metric=metric, value=K.norm_ws(m.group("num")),
                            unit=clean_surface(m.group("unit") or "")))

        # 5. datasets / tasks / materials --------------------------------
        for m in DATASET_RE.finditer(sent):
            nm = clean_surface(m.group("name"))
            if surface_ok(nm) and not nm.lower().startswith(("fig", "table", "eq")):
                out.append(dict(kind="dataset_mention", source_id=sid, paragraph_id=pid, quote=sent,
                                label=nm))
        for m in TASK_RE.finditer(sent):
            nm = clean_surface(m.group("name"))
            if surface_ok(nm):
                out.append(dict(kind="task_mention", source_id=sid, paragraph_id=pid, quote=sent, label=nm))
        for m in MATERIAL_RE.finditer(sent):
            nm = clean_surface(m.group("name"))
            if surface_ok(nm):
                out.append(dict(kind="material_mention", source_id=sid, paragraph_id=pid, quote=sent, label=nm))

        # 6. second-hand / cited work ------------------------------------
        for m in ETAL_RE.finditer(sent):
            out.append(dict(kind="cited_work", source_id=sid, paragraph_id=pid, quote=sent,
                            researcher=clean_surface(m.group(1)), voice="cited_report"))
        for m in BRACKET_CITE_RE.finditer(sent):
            out.append(dict(kind="citation_marker", source_id=sid, paragraph_id=pid, quote=sent,
                            marker="[%s]" % m.group(1)))

        # 7. conflicts / limits ------------------------------------------
        if CONFLICT_RE.search(sent):
            out.append(dict(kind="conflict_cue", source_id=sid, paragraph_id=pid, quote=sent,
                            cue=CONFLICT_RE.search(sent).group(1).lower()))
        for m in NOT_REPORTED_RE.finditer(sent):
            out.append(dict(kind="not_reported", source_id=sid, paragraph_id=pid, quote=sent,
                            what=clean_surface(m.group("what") or "")))

        # 8. authors ------------------------------------------------------
        if doc.author_names:
            for nm in doc.author_names:
                if nm and len(nm) > 3 and nm.lower() in low:
                    out.append(dict(kind="author_mention", source_id=sid, paragraph_id=pid, quote=sent,
                                    researcher=nm, voice="author_self"))
    return out


def run_extract(sources, top_surface=40):
    cands = []
    per_kind = {}
    for sid, doc in sources.items():
        for para in doc.paragraphs:
            for c in mine_paragraph(sid, para, doc):
                cands.append(c)
                per_kind[c["kind"]] = per_kind.get(c["kind"], 0) + 1
    # frequency table of surfaces (helps the agent pick real entities)
    freq = {}
    for c in cands:
        for k in ("label", "short", "full", "left", "right", "metric", "researcher", "span"):
            v = c.get(k)
            if isinstance(v, str) and surface_ok(v):
                key = K.canon_label(v)
                e = freq.setdefault(key, {"canonical": key, "surfaces": {}, "type_hint": "",
                                          "mentions": 0, "sources": set(), "paragraphs": set()})
                e["surfaces"][v] = e["surfaces"].get(v, 0) + 1
                e["mentions"] += 1
                e["sources"].add(c["source_id"])
                e["paragraphs"].add("%s#%s" % (c["source_id"], c["paragraph_id"]))
                hint = {"alias_pair": "method", "action_mention": "method", "dataset_mention": "dataset",
                        "task_mention": "task", "material_mention": "material", "metric_value": "metric",
                        "cited_work": "researcher", "author_mention": "researcher",
                        "superiority": "conclusion", "comparison": "method"}.get(c["kind"], "")
                if hint and not e["type_hint"]:
                    e["type_hint"] = hint
    ranked = sorted(freq.values(), key=lambda x: -x["mentions"])[:top_surface]
    for e in ranked:
        e["sources"] = sorted(e["sources"])
        e["paragraphs"] = sorted(e["paragraphs"])[:8]
    return cands, per_kind, ranked


def main(argv=None):
    ap = argparse.ArgumentParser(description="mine graph candidates from case materials")
    ap.add_argument("--input", required=True, help="case input directory")
    ap.add_argument("--out", default="", help="write candidate JSON here")
    ap.add_argument("--format", choices=["json", "tsv", "md"], default="json")
    ap.add_argument("--top", type=int, default=40)
    args = ap.parse_args(argv)

    sources, meta = K.load_case(args.input)
    if not sources:
        print("[kg_extract] ERROR: no parsable material under %s" % args.input, file=sys.stderr)
        print("[kg_extract] loader warnings: %s" % "; ".join(meta.get("warnings", [])), file=sys.stderr)
        return 2
    cands, per_kind, ranked = run_extract(sources, args.top)
    payload = {
        "tool": "kg_extract", "version": K.SKILL_VERSION,
        "input": os.path.abspath(args.input),
        "sources": [{"source_id": sid, "doi": d.doi, "title": d.title,
                     "paragraphs": len(d.paragraphs), "origin": d.origin,
                     "origin_kind": d.origin_kind, "sha256": d.sha256} for sid, d in sources.items()],
        "loader_warnings": meta.get("warnings", []),
        "candidate_counts": per_kind,
        "total_candidates": len(cands),
        "candidates": cands,
        "frequent_surfaces": ranked,
        "note": "candidates are lexical proposals with verbatim quotes; confirm or discard each before writing graph.json",
    }
    if args.out:
        K.write_json(args.out, payload)
        print("[kg_extract] wrote %s (%d candidates, %d frequent surfaces)"
              % (args.out, len(cands), len(ranked)))
    if args.format == "tsv":
        print("kind\tsource_id\tparagraph_id\tfield\tvalue\tquote")
        for c in cands:
            fld = next((k for k in ("label", "short", "full", "left", "right", "metric",
                                    "researcher", "span", "cue", "what") if c.get(k)), "")
            print("%s\t%s\t%s\t%s\t%s\t%s" % (c["kind"], c["source_id"], c["paragraph_id"], fld,
                                              K.norm_ws(str(c.get(fld, ""))), c["quote"][:100]))
    elif args.format == "md":
        print("# candidate inventory (%d)\n" % len(cands))
        for kind, n in sorted(per_kind.items()):
            print("- %-16s %d" % (kind, n))
        print("\n## frequent surfaces\n")
        for e in ranked:
            print("- **%s** (%s) mentions=%d sources=%s surfaces=%s"
                  % (max(e["surfaces"], key=e["surfaces"].get), e["type_hint"] or "?", e["mentions"],
                     ",".join(e["sources"]), ", ".join(list(e["surfaces"])[:4])))
    if not args.out and args.format == "json":
        print(json.dumps(payload, ensure_ascii=False)[:4000])
        print("\n... truncated; use --out to save the full candidate file")
    return 0


if __name__ == "__main__":
    sys.exit(main())
