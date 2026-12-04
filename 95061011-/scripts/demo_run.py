#!/usr/bin/env python3
"""Run the whole Skill once on synthetic materials, in-place, stdlib only.

  python3 scripts/demo_run.py [--keep]     # writes demo_work/ + demo_out/

Purpose: anyone (or the evaluator) can verify that every documented command
actually executes end to end without real papers or network access. The
materials and values below are SYNTHETIC fixtures, not official case results,
and the gain section honestly reports not_measured because no baseline run of
the same synthetic case was recorded here.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

TEXTS = {
    "P1.txt": ("We synthesized g-C3N4 nanosheets by thermal polymerization.\n\n"
               "The degradation of methyl orange (20 mg/L) under visible light "
               "reached 92.4% removal in 60 min.\n"),
    "P2.txt": ("TiO2 P25 was used as received.\n\n"
               "The pseudo-first-order rate constant for methyl orange "
               "(10 mg/L) under UV light was 0.031 min-1.\n"),
    "P3.txt": ("Hydrothermal ZnO rods were tested against urban traffic noise.\n\n"
               "Sound pressure levels dropped by 3.1 dB at 500 Hz.\n"),
}

CARDS = [
    {"source_document_id": "P1", "field": "metric_value", "value": "92.4",
     "unit": "%", "context": "MO 20 mg/L, visible light 60 min",
     "paragraph_id": "P1::p002", "sentence_id": "P1::p002::s01",
     "quote": "reached 92.4% removal in 60 min", "confidence": "direct",
     "value_state": "reported-positive",
     "caliber": {"task": "photocatalytic degradation", "metric": "removal rate",
                 "unit": "%", "object": "methyl orange 20 mg/L",
                 "condition": "visible light 60 min",
                 "budget": "catalyst 0.5 g/L"}},
    {"source_document_id": "P1", "field": "method", "value": "thermal polymerization",
     "paragraph_id": "P1::p001", "quote": "by thermal polymerization",
     "confidence": "direct", "value_state": "reported-positive"},
    {"source_document_id": "P2", "field": "metric_value", "value": "0.031",
     "unit": "min-1", "context": "MO 10 mg/L, UV",
     "paragraph_id": "P2::p002", "sentence_id": "P2::p002::s01",
     "quote": "under UV light was 0.031 min-1", "confidence": "direct",
     "value_state": "reported-positive",
     "caliber": {"task": "photocatalytic degradation",
                 "metric": "pseudo-first-order rate constant", "unit": "min-1",
                 "object": "methyl orange 10 mg/L", "condition": "UV"}},
]

RELATIONS = [
    {"dimension": "metric", "relation": "noncomparable", "documents": ["P1", "P2"],
     "blocking_dims": ["metric", "unit", "condition"],
     "explanation": "P1 报告去除率 %（可见光 60 min），P2 报告准一级速率常数 min-1"
                    "（UV），metric/unit/condition 三个口径不同，禁合并或排名",
     "evidence": [{"source_document_id": "P1", "paragraph_id": "P1::p002"},
                  {"source_document_id": "P2", "paragraph_id": "P2::p002"}]},
]

META = {
    "case_id": "synthetic-demo-run", "status": "success",
    "status_reason": "包内合成自检，非正式案例结果",
    "contract_fields": {}, "uncertainty": [], "change_records": [],
    "document_assessments": [
        {"source_document_id": "P1", "relevance": "relevant",
         "version_state": "selected"},
        {"source_document_id": "P2", "relevance": "relevant",
         "version_state": "selected"},
        {"source_document_id": "P3", "relevance": "irrelevant",
         "version_state": "only", "reason": "研究对象是城市交通噪声，与光催化降解"
                                            "不是同一研究问题",
         "paragraph_id": "P3::p001"}],
    "visual_gaps": [],
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(ROOT, "demo_work"))
    ap.add_argument("--out", default=os.path.join(ROOT, "demo_out"))
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    work, out = args.dir, args.out
    if os.path.exists(work):
        shutil.rmtree(work)
    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(os.path.join(work, "text"))
    os.makedirs(out)
    for name, body in TEXTS.items():
        with open(os.path.join(work, "text", name), "w", encoding="utf-8") as f:
            f.write(body)
    with open(os.path.join(work, "evidence_cards.jsonl"), "w",
              encoding="utf-8") as f:
        for c in CARDS:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    json.dump(RELATIONS, open(os.path.join(work, "relations.json"), "w",
                              encoding="utf-8"), ensure_ascii=False)
    json.dump(META, open(os.path.join(work, "case_meta.json"), "w",
                         encoding="utf-8"), ensure_ascii=False)

    steps = [
        ("index", [sys.executable, os.path.join(ROOT, "scripts", "index_corpus.py"),
                   "--text-dir", os.path.join(work, "text"),
                   "--out", os.path.join(work, "corpus_index.json")]),
        ("audit", [sys.executable, os.path.join(ROOT, "scripts", "intake_audit.py"),
                   "audit", "--work", work]),
        ("validate", [sys.executable, os.path.join(ROOT, "scripts",
                                                   "validate_and_render.py"),
                      "validate", "--work", work]),
        ("render", [sys.executable, os.path.join(ROOT, "scripts",
                                                 "validate_and_render.py"),
                    "render", "--work", work]),
        ("verify", [sys.executable, os.path.join(ROOT, "scripts",
                                                 "validate_and_render.py"),
                    "verify", "--work", work, "--sample", "100",
                    "--text-dir", os.path.join(work, "text")]),
        ("snapshot", [sys.executable, os.path.join(ROOT, "scripts", "recheck.py"),
                      "snapshot", "--work", work]),
        ("result", [sys.executable, os.path.join(ROOT, "scripts",
                                                 "validate_and_render.py"),
                    "result", "--work", work, "--out", out]),
    ]
    codes = {}
    for label, argv in steps:
        proc = subprocess.run(argv, capture_output=True, text=True)
        codes[label] = proc.returncode
        print("%-9s exit=%d" % (label, proc.returncode))
        if proc.returncode != 0:
            print(proc.stdout[-500:] or proc.stderr[-500:])
    result_path = os.path.join(out, "result.json")
    summary = {}
    if os.path.exists(result_path):
        res = json.load(open(result_path, encoding="utf-8"))
        summary = {"case_id": res.get("case_id"), "status": res.get("status"),
                   "run_id": res.get("run_id"),
                   "traceability": res.get("traceability"),
                   "gain_state": res.get("gain", {}).get("state"),
                   "excluded_documents":
                       res.get("document_audit", {}).get("excluded_documents"),
                   "gaps": len(res.get("gaps", [])),
                   "artifacts": sorted(os.listdir(out))}
    print(json.dumps({"codes": codes,
                      "closed_loop_ok": all(v == 0 for v in codes.values()),
                      "result": summary}, ensure_ascii=False, indent=1))
    if not args.keep:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(out, ignore_errors=True)
    return 0 if all(v == 0 for v in codes.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
