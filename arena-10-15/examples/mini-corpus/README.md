# Mini-corpus example (illustrative, NOT a platform case)

A two-paper synthetic JATS corpus that exercises every feature of the skill:
explicit alias declarations, cross-paper merges with a basis, a same-name
collision that must NOT be merged, paper-private instances kept separate, an
unresolved cross-paper conflict, a not-reported item, and an unanswerable
query.

| file | role |
|---|---|
| `input/primary-material.xml` | demo paper 1 (JATS XML, 12 citable paragraphs) |
| `input/secondary-material.xml` | demo paper 2 (JATS XML, 11 citable paragraphs) |
| `work/proposals.primary.json` | evidence-bound proposals for paper 1 (input of kg_build) |
| `work/proposals.secondary.json` | proposals for paper 2 (input of kg_add; shows `align_to`) |
| `work/queries.json` | the 5 executed queries (Q04 is deliberately unanswerable) |
| `work/baseline_artifacts.json` | stand-in baseline so kg_gain can be exercised end-to-end |
| `work/graph.v1.json` | graph after paper 1 only (intermediate) |
| `work/graph.json` | final graph after the incremental add |
| `work/check_report.json` | full kg_check report (all 18 checks, 0 errors) |
| `work/gain.json` | measured gain block (delta table) |
| `output/graph.json` | deliverable graph (copy of work/graph.json) |
| `output/result.json` | deliverable result (status success, demo_notice present) |
| `output/nodes.tsv`, `edges.tsv`, `evidence.tsv` | flat exports |
| `output/graph.dot` | Graphviz export (colour per paper) |
| `output/evidence_ledger.md` | markdown evidence ledger |
| `output/report.html` | static review report |

## Re-run it

```bash
S=$(pwd)                                     # the submission root (this repo)
cd examples/mini-corpus
python3 "$S/scripts/kg_extract.py" --input input --out work/candidates.json
python3 "$S/scripts/kg_build.py" --input input \
    --proposals work/proposals.primary.json --out work/graph.v1.json
python3 "$S/scripts/kg_add.py" --base work/graph.v1.json --input input \
    --proposals work/proposals.secondary.json --out work/graph.json
python3 "$S/scripts/kg_query.py" run --graph work/graph.json --input input \
    --spec work/queries.json --write-into-graph --out work/queries_out.json
python3 "$S/scripts/kg_gain.py" --baseline work/baseline_artifacts.json \
    --skill-graph work/graph.json --case-id mini-example-001 --out work/gain.json
# first pass (no check report yet) so result.json exists for the result contract
python3 "$S/scripts/kg_result.py" --graph work/graph.json --gain work/gain.json \
    --case-id mini-example-001 --out output/result.json --demo-note "ILLUSTRATIVE MINI-EXAMPLE"
python3 "$S/scripts/kg_check.py" --graph work/graph.json --input input \
    --result output/result.json --out work/check_report.json
# second pass bakes the measured check totals into result.json, then re-verify
python3 "$S/scripts/kg_result.py" --graph work/graph.json --check work/check_report.json \
    --gain work/gain.json --case-id mini-example-001 --out output/result.json \
    --demo-note "ILLUSTRATIVE MINI-EXAMPLE"
python3 "$S/scripts/kg_check.py" --graph work/graph.json --input input \
    --result output/result.json --out work/check_report.json
cp work/graph.json output/graph.json
python3 "$S/scripts/kg_export.py" --graph work/graph.json --outdir output \
    --formats tsv,dot,md,html
python3 "$S/bench/bench_run.py"              # the acceptance self-test
```

Everything in `work/` and `output/` is machine-produced from `input/` +
`work/proposals*.json` and can be deleted and regenerated.
