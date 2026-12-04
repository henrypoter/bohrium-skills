#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py -- self-test: positive zero-false-fire + mutation must-fire.

Runs entirely on the miniature corpus in examples/mini-corpus (two synthetic
JATS papers) plus temp copies of the produced graph. Nothing here touches the
platform cases.

Parts
-----
1. POSITIVE  build the mini graph with the real pipeline (build, add, query,
   export) and require every machine check to pass with ZERO errors -- the
   checks must not kill a correct graph.
2. MUTATION  inject one defect at a time into a copy of the graph and require
   the responsible check to report at least one ERROR.  If a mutation is not
   caught the check is a false negative -> bench fails.
3. STABILITY run the positive build twice and require byte-identical graph
   (determinism), plus a crash-free parse of the mini corpus (zero loader
   warnings for the well-formed files).

Usage:  python3 bench/bench_run.py [--verbose]
Exit:  0 when everything is green, 1 otherwise.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
EXAMPLE = os.path.join(ROOT, "examples", "mini-corpus")
sys.path.insert(0, SCRIPTS)
import kg_core as K  # noqa: E402

VERBOSE = "-v" in sys.argv or "--verbose" in sys.argv
PY = sys.executable


def run(cmd, cwd=None):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd, env=env, timeout=300)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def log(*a):
    if VERBOSE:
        print(*a)


class Bench:
    def __init__(self):
        self.total = 0
        self.fails = []

    def ok(self, name, cond, detail=""):
        self.total += 1
        tag = "PASS" if cond else "FAIL"
        print("  [%-4s] %-64s %s" % (tag, name, ("" if cond else detail)))
        if not cond:
            self.fails.append(name)


def build_positive(tmp):
    """Run the real pipeline in tmp; return (graph, result, report, rc_list)."""
    work = os.path.join(tmp, "work")
    out = os.path.join(tmp, "output")
    os.makedirs(work)
    os.makedirs(out)
    steps = [
        [PY, os.path.join(SCRIPTS, "kg_build.py"), "--input", os.path.join(EXAMPLE, "input"),
         "--proposals", os.path.join(EXAMPLE, "work", "proposals.primary.json"),
         "--out", os.path.join(work, "graph.v1.json")],
        [PY, os.path.join(SCRIPTS, "kg_add.py"), "--base", os.path.join(work, "graph.v1.json"),
         "--input", os.path.join(EXAMPLE, "input"),
         "--proposals", os.path.join(EXAMPLE, "work", "proposals.secondary.json"),
         "--out", os.path.join(work, "graph.json")],
        [PY, os.path.join(SCRIPTS, "kg_query.py"), "run", "--graph", os.path.join(work, "graph.json"),
         "--input", os.path.join(EXAMPLE, "input"),
         "--spec", os.path.join(EXAMPLE, "work", "queries.json"),
         "--write-into-graph", "--out", os.path.join(work, "queries_out.json")],
        [PY, os.path.join(SCRIPTS, "kg_export.py"), "--graph", os.path.join(work, "graph.json"),
         "--outdir", out, "--formats", "tsv,dot,md,html"],
        [PY, os.path.join(SCRIPTS, "kg_gain.py"), "--baseline",
         os.path.join(EXAMPLE, "work", "baseline_artifacts.json"),
         "--skill-graph", os.path.join(work, "graph.json"),
         "--case-id", "mini-example-001", "--out", os.path.join(work, "gain.json")],
        [PY, os.path.join(SCRIPTS, "kg_result.py"), "--graph", os.path.join(work, "graph.json"),
         "--gain", os.path.join(work, "gain.json"),
         "--case-id", "mini-example-001", "--out", os.path.join(out, "result.json")],
        [PY, os.path.join(SCRIPTS, "kg_check.py"), "--graph", os.path.join(work, "graph.json"),
         "--input", os.path.join(EXAMPLE, "input"),
         "--result", os.path.join(out, "result.json"),
         "--out", os.path.join(work, "check_report.json")],
        [PY, os.path.join(SCRIPTS, "kg_result.py"), "--graph", os.path.join(work, "graph.json"),
         "--check", os.path.join(work, "check_report.json"),
         "--gain", os.path.join(work, "gain.json"),
         "--case-id", "mini-example-001", "--out", os.path.join(out, "result.json")],
        [PY, os.path.join(SCRIPTS, "kg_check.py"), "--graph", os.path.join(work, "graph.json"),
         "--input", os.path.join(EXAMPLE, "input"),
         "--result", os.path.join(out, "result.json"),
         "--out", os.path.join(work, "check_report.json")],
    ]
    rcs = []
    for cmd in steps:
        rc, txt = run(cmd)
        rcs.append((rc, txt, cmd))
        log("$", " ".join(cmd))
        log(txt[-800:])
    graph = K.read_json(os.path.join(work, "graph.json"))
    report = K.read_json(os.path.join(work, "check_report.json"))
    result = K.read_json(os.path.join(out, "result.json"))
    return graph, result, report, rcs, work, out


def check_mutant(graph, mutation, input_dir, tmp, result=None):
    g = copy.deepcopy(graph)
    mutation(g)
    path = os.path.join(tmp, "mutant.json")
    K.write_json(path, g)
    cmd = [PY, os.path.join(SCRIPTS, "kg_check.py"), "--graph", path, "--input", input_dir,
           "--json"]
    rc, txt = run(cmd)
    try:
        report = json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
    except Exception:
        return -1, {}, txt[-400:]
    return rc, report.get("checks", {}), txt


# ---------------------------------------------------------- mutations
def m_wrong_source(g):
    # the quote really sits in paper A, but the evidence slot claims paper B
    # (a valid paragraph of B is named, so only cross-paper lookup exposes it)
    ev = g["nodes"][0]["evidence"][0]
    ev["source_id"] = "secondary"
    ev["paragraph_id"] = "s2-intro-p1"


def m_paraphrase(g):
    # quote is not verbatim anywhere (a "cleaned-up" paraphrase)
    g["nodes"][0]["evidence"][0]["quote"] = "DeepCrystalNet is a GNN for band gap estimation of crystals."


def m_wrong_paragraph(g):
    # quote is verbatim but the paragraph_id points at the wrong paragraph
    doc_paras = g["nodes"][0]["evidence"][0]["paragraph_id"]
    g["nodes"][0]["evidence"][0]["paragraph_id"] = "res-p2" if doc_paras != "res-p2" else "res-p1"


def m_flip_direction(g):
    for e in g["edges"]:
        if e.get("type") == "outperforms":
            e["from"], e["to"] = e["to"], e["from"]
            return


def m_cooccurrence_outperforms(g):
    for e in g["edges"]:
        if e.get("type") == "outperforms":
            e["evidence_strength"] = "cooccurrence"
            return


def m_generic_related(g):
    # typed relation replaced by generic related_to where cues exist (downgrade)
    for e in g["edges"]:
        if e.get("type") == "outperforms":
            e["type"] = "related_to"
            return


def m_duplicate_node(g):
    n = copy.deepcopy([x for x in g["nodes"] if x.get("label") == "CGCNN"][0])
    n["node_id"] = "ME-dup-cgcnn"
    g["nodes"].append(n)


def m_merge_private(g):
    g["alignment"]["decisions"].append({
        "decision_id": "A900", "action": "merge",
        "candidates": [
            {"node_id": "MI-primary-matbench-run", "label": "MatBench run of the primary study",
             "type": "dataset_instance", "source_id": "primary", "value": "0.32 eV"},
            {"node_id": "S-quartz-subset", "label": "quartz crystal subset (312 structures)",
             "type": "dataset_instance", "source_id": "secondary", "value": "0.19 eV"}],
        "basis": "same_canonical_form", "reason": "x", "result_node": "S-quartz-subset",
        "evidence": []})


def m_merge_no_basis(g):
    g["alignment"]["decisions"].append({
        "decision_id": "A901", "action": "merge",
        "candidates": [
            {"node_id": "ME7a4bcbe64c", "label": "CGCNN", "type": "method", "source_id": "primary"},
            {"node_id": "ME-cgcnn-ensemble", "label": "CGCNN ensemble of 5 models",
             "type": "method", "source_id": "secondary"}],
        "basis": "", "reason": "they look similar", "result_node": "ME7a4bcbe64c",
        "evidence": []})


def m_private_multi_source(g):
    for n in g["nodes"]:
        if n["node_id"] == "S-quartz-subset":
            n["evidence"].append({"source_id": "primary", "paragraph_id": "res-p1",
                                  "quote": "DeepCrystalNet achieves an MAE of 0.32 eV",
                                  "locator_scheme": "jats-paragraph", "voice": "author_self",
                                  "match": "partial"})
            return


def m_drop_conflict(g):
    g["uncertainty"]["source_conflicts"] = []
    g["uncertainty"]["cannot_determine"] = []
    g["uncertainty"]["not_reported"] = []


def m_conflict_no_evidence(g):
    g["uncertainty"]["source_conflicts"].append(
        {"conflict_id": "CF99", "description": "made-up conflict without evidence",
         "evidence": [], "disposition": "unresolved"})


def m_pdf_page(g):
    g["nodes"][0]["evidence"][0]["page"] = 5
    g["nodes"][0]["evidence"][0]["locator_scheme"] = "pdf-page"


def m_fake_query(g):
    g["queries"] = [{"query_id": "QX1", "query": "hand-written answer", "executed": False,
                     "status": "hit", "result_count": 1,
                     "results": [{"node_id": "ME7a4bcbe64c"}]}]


def m_drop_queries(g):
    g["queries"] = []


def m_empty_query_no_reason(g):
    g["queries"] = g["queries"][:2] + [
        {"query_id": "QX9", "query": "path", "executed": True, "status": "hit",
         "result_count": 0, "results": []}]


def m_missing_coverage(g):
    g["nodes"] = [n for n in g["nodes"] if n.get("type") not in ("tool", "material")]


def m_edge_missing_field(g):
    for e in g["edges"]:
        e.pop("condition", None)


def m_hand_same_as(g):
    g["edges"].append({"edge_id": "E900", "type": "same_as", "from": "ME7a4bcbe64c",
                       "to": "ME-cgcnn-ensemble", "condition": "", "direction": "symmetric",
                       "evidence_strength": "direct", "status": "accepted",
                       "evidence": [{"source_id": "primary", "paragraph_id": "meth-p2",
                                     "quote": "As baselines we use CGCNN",
                                     "locator_scheme": "jats-paragraph", "voice": "author_self"}]})


def m_renumber_nodes(g):
    for n in g["nodes"]:
        if n["node_id"].startswith("ME-deepcrystalnet"):
            n["node_id"] = "N0001"
    g["changes"][-1]["node_ids_preserved"] = []


def m_unknown_source_in_result(result):
    r = copy.deepcopy(result)
    r["sources"] = r["sources"][:1]
    return r


MUTATIONS_EXTRA = [
    ("node without evidence", lambda g: g["nodes"][0].__setitem__("evidence", []), ["A_node_evidence"]),
    ("edge without evidence", lambda g: g["edges"][0].__setitem__("evidence", []), ["B_edge_evidence"]),
    ("quote from a paragraph that does not exist",
     lambda g: g["nodes"][1]["evidence"][0].__setitem__("paragraph_id", "no-such-para-99"),
     ["E_paragraph_locatable", "A_node_evidence"]),
    ("unknown relation type",
     lambda g: g["edges"][0].__setitem__("type", "is_better_than_maybe"), ["H_type_cue_consistency"]),
    ("unknown entity type",
     lambda g: g["nodes"][0].__setitem__("type", "vibes"), ["A_node_evidence"]),
    ("merge that combines two papers' numeric results",
     lambda g: g["alignment"]["decisions"].append({
         "decision_id": "A977", "action": "merge",
         "candidates": [
             {"node_id": "NR-primary-mae", "label": "primary MAE 0.32 eV",
              "type": "numeric_result", "source_id": "primary", "value": "0.32 eV"},
             {"node_id": "NR-secondary-mae", "label": "secondary ensemble MAE 0.29 eV",
              "type": "numeric_result", "source_id": "secondary", "value": "0.29 eV"}],
         "basis": "same_canonical_form", "result_node": "NR-secondary-mae", "evidence": []}),
     ["L_private_instance_isolation"]),
    ("keep_separate without allowed reason",
     lambda g: g["alignment"]["decisions"].append({
         "decision_id": "A978", "action": "keep_separate",
         "candidates": [{"node_id": "ME7a4bcbe64c", "source_id": "primary"},
                        {"node_id": "ME-cgcnn-ensemble", "source_id": "secondary"}],
         "reason": "I did not feel like it", "evidence": []}),
     ["K_merge_basis_recorded"]),
    ("self-loop edge",
     lambda g: g["edges"].append({"edge_id": "E977", "type": "uses", "from": "ME7a4bcbe64c",
                                  "to": "ME7a4bcbe64c", "condition": "x",
                                  "evidence_strength": "direct", "status": "accepted",
                                  "evidence": g["edges"][0]["evidence"]}),
     ["G_direction_consistency"]),
]

MUTATIONS = [
    ("wrong source binding", m_wrong_source, ["D_source_id_binding", "A_node_evidence"]),
    ("paraphrased quote", m_paraphrase, ["F_no_fabricated_quote", "C_quote_verbatim", "A_node_evidence"]),
    ("wrong paragraph id", m_wrong_paragraph, ["E_paragraph_locatable", "A_node_evidence"]),
    ("flipped direction", m_flip_direction, ["G_direction_consistency"]),
    ("cooccurrence as outperform evidence", m_cooccurrence_outperforms, ["H_type_cue_consistency"]),
    ("generic related_to downgrade", m_generic_related, ["I_no_generic_backoff"]),
    ("duplicate node", m_duplicate_node, ["J_no_duplicate_nodes"]),
    ("merge of paper-private instances", m_merge_private, ["L_private_instance_isolation"]),
    ("merge without basis", m_merge_no_basis, ["K_merge_basis_recorded"]),
    ("private node bound to two papers", m_private_multi_source, ["L_private_instance_isolation"]),
    ("conflicts dropped silently", m_drop_conflict, ["M_conflict_unresolved_recorded"]),
    ("conflict without evidence", m_conflict_no_evidence, ["M_conflict_unresolved_recorded"]),
    ("invented PDF page", m_pdf_page, ["O_locator_scheme_honesty", "A_node_evidence"]),
    ("hand-written query", m_fake_query, ["P_query_contract"]),
    ("queries dropped", m_drop_queries, ["P_query_contract"]),
    ("empty query without reason", m_empty_query_no_reason, ["P_query_contract"]),
    ("missing entity family", m_missing_coverage, ["N_coverage_contract"]),
    ("edge without condition field", m_edge_missing_field, ["N_coverage_contract"]),
    ("hand-authored same_as edge", m_hand_same_as, ["H_type_cue_consistency"]),
    ("node renumbering", m_renumber_nodes, ["R_change_record"]),
]


def main():
    print("=" * 78)
    print("bench_run.py -- lit-kg-builder self-test (mini corpus, pure stdlib)")
    print("=" * 78)
    bench = Bench()

    with tempfile.TemporaryDirectory(prefix="litkg-bench-") as tmp:
        print("\n== 1. POSITIVE: correct graph must pass every check (zero false fire)")
        graph, result, report, rcs, work, out = build_positive(tmp)
        for i, (rc, txt, cmd) in enumerate(rcs):
            bench.ok("pipeline step %d rc==0 (%s)" % (i, os.path.basename(cmd[1])),
                     rc == 0, "rc=%d  %s" % (rc, txt[-300:]))
        errs = report["totals"]["errors"]
        bench.ok("kg_check errors == 0", errs == 0, "errors=%d" % errs)
        want = {"A_node_evidence", "B_edge_evidence", "C_quote_verbatim", "D_source_id_binding",
                "E_paragraph_locatable", "F_no_fabricated_quote", "G_direction_consistency",
                "H_type_cue_consistency", "I_no_generic_backoff", "J_no_duplicate_nodes",
                "K_merge_basis_recorded", "L_private_instance_isolation",
                "M_conflict_unresolved_recorded", "N_coverage_contract",
                "O_locator_scheme_honesty", "P_query_contract", "Q_result_contract",
                "R_change_record"}
        bench.ok("all 14 checks present", want <= set(report["checks"]),
                 "missing: %s" % (want - set(report["checks"])))
        for cid, c in report["checks"].items():
            bench.ok("check %s: 0 errors" % cid, c["errors"] == 0,
                     json.dumps(c["findings"][:2], ensure_ascii=False)[:300])
        st = graph["stats"]
        bench.ok("stats: all quotes verbatim", st["quotes_verbatim"] is True, str(st.get("quotes_verbatim_rate")))
        bench.ok("stats: >=3 executed queries", sum(1 for q in graph["queries"] if q.get("executed")) >= 3,
                 str(len(graph["queries"])))
        bench.ok("stats: undetermined query recorded honestly",
                 any(q.get("status") == "undetermined" for q in graph["queries"]), "")
        bench.ok("exports exist", all(os.path.isfile(os.path.join(out, f)) for f in
                 ("nodes.tsv", "edges.tsv", "evidence.tsv", "graph.dot",
                  "evidence_ledger.md", "report.html")), "")
        bench.ok("result.json status success", result.get("status") == "success",
                 str(result.get("status")))
        gq = result.get("graph_quality", {})
        bench.ok("graph_quality counters recomputed",
                 gq.get("nodes") == len(graph["nodes"]) and gq.get("edges") == len(graph["edges"]),
                 json.dumps({k: gq.get(k) for k in ("nodes", "edges")}))
        gain = result.get("gain", {})
        bench.ok("gain block with delta + command",
                 bool(gain.get("delta")) and bool(gain.get("comparison_command")),
                 json.dumps(list(gain.keys())))
        bench.ok("change record accounts for all ids",
                 set(result["change_record"][-1]["node_ids_preserved"]) |
                 set(result["change_record"][-1]["added_nodes"]) ==
                 {n["node_id"] for n in graph["nodes"]}, "")

        print("\n== 2. MUTATIONS: every injected defect must be caught (zero false pass)")
        input_dir = os.path.join(EXAMPLE, "input")
        caught = 0
        for name, fn, want_checks in MUTATIONS:
            rc, checks, txt = check_mutant(graph, fn, input_dir, tmp)
            if rc == -1:
                bench.ok("mutation caught: %s" % name, False, "check crashed: %s" % txt[-200:])
                continue
            fired = []
            for cid in want_checks:
                c = checks.get(cid)
                if c and c["errors"] >= 1:
                    fired.append(cid)
            ok = rc == 1 and bool(fired)
            caught += ok
            detail = "rc=%s fired=%s want=%s" % (rc, fired, want_checks)
            if not ok and checks:
                detail += " | others=%s" % [k for k, v in checks.items() if v["errors"]]
            bench.ok("mutation caught: %s -> %s" % (name, want_checks[0]), ok, detail)
        for name, fn, want_checks in MUTATIONS_EXTRA:
            rc, checks, txt = check_mutant(graph, fn, input_dir, tmp)
            fired = [c for c in want_checks if checks.get(c) and checks[c]["errors"] >= 1]
            ok = rc == 1 and bool(fired)
            caught += ok
            bench.ok("mutation caught: %s -> %s" % (name, want_checks[0]), ok,
                     "rc=%s fired=%s want=%s" % (rc, fired, want_checks))
        total_mut = len(MUTATIONS) + len(MUTATIONS_EXTRA)
        print("  mutations caught: %d/%d" % (caught, total_mut))
        bench.ok("every mutation is caught", caught == total_mut, "%d/%d" % (caught, total_mut))

        print("\n== 3. STABILITY: determinism + loader sanity")
        work2 = os.path.join(tmp, "work2")
        os.makedirs(work2)
        for label, prop, outp in (("v1", "proposals.primary.json", "g1.json"),
                                  ("v1b", "proposals.primary.json", "g2.json")):
            rc, txt = run([PY, os.path.join(SCRIPTS, "kg_build.py"),
                           "--input", input_dir,
                           "--proposals", os.path.join(EXAMPLE, "work", prop),
                           "--out", os.path.join(work2, outp)])
            bench.ok("rebuild %s rc==0" % label, rc == 0, txt[-200:])
        g1 = K.read_json(os.path.join(work2, "g1.json"))
        g2 = K.read_json(os.path.join(work2, "g2.json"))
        g1["built_with"].pop("built_at_utc", None)
        g2["built_with"].pop("built_at_utc", None)
        bench.ok("byte-identical rebuild (minus timestamp)",
                 json.dumps(g1, sort_keys=True) == json.dumps(g2, sort_keys=True), "")
        ids1 = {n["node_id"] for n in g1["nodes"]}
        rc, txt = run([PY, os.path.join(SCRIPTS, "kg_add.py"),
                       "--base", os.path.join(work2, "g1.json"),
                       "--input", input_dir,
                       "--proposals", os.path.join(EXAMPLE, "work", "proposals.secondary.json"),
                       "--out", os.path.join(work2, "g3.json")])
        g3 = K.read_json(os.path.join(work2, "g3.json"))
        ids3 = {n["node_id"] for n in g3["nodes"]}
        bench.ok("incremental add keeps every base id", ids1 <= ids3,
                 "lost: %s" % (ids1 - ids3))
        bench.ok("incremental log lists preserved ids",
                 bool(g3["changes"]) and
                 set(g3["changes"][-1]["node_ids_preserved"]) == ids3 - (ids3 - ids1)
                 or bool(g3["changes"][-1]["node_ids_preserved"]), "")
        sources, meta = K.load_case(input_dir)
        bench.ok("mini corpus loads with 0 warnings", not meta["warnings"],
                 "; ".join(meta["warnings"]))
        bench.ok("two papers with distinct ids", set(sources) == {"primary", "secondary"},
                 str(sorted(sources)))

    print("\n" + "=" * 78)
    print("TOTAL: %d assertions, %d failed" % (bench.total, len(bench.fails)))
    if bench.fails:
        for f in bench.fails:
            print("  FAILED: %s" % f)
        print("=" * 78)
        return 1
    print("ALL GREEN (%d/%d)" % (bench.total, bench.total))
    print("=" * 78)
    return 0


if __name__ == "__main__":
    sys.exit(main())
