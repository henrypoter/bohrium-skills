---
name: lit-kg-builder
description: Evidence-first literature knowledge-graph builder for the reading15 task (文献知识图谱构建). Turns the supplied paper materials (JATS XML / markdown / txt, e.g. primary-material.xml + secondary-material.xml) into a verifiable graph of researchers, materials, methods, tasks, datasets, metrics, conclusions and typed relations, where every node and every edge is bound to a VERBATIM quote inside a real source paragraph (JATS paragraph id, never a PDF page number), cross-paper identity merges carry a recorded basis, paper-private samples / dataset instances / model instances / conditions / numeric results are never merged across papers, conflicts and not-reported items are kept explicit, and at least 3 real queries with their evidence paths are executed. Use when the input is one or more scientific papers and the deliverable is a queryable, evidence-auditable knowledge graph with result.json.
---

# lit-kg-builder — evidence-first literature knowledge graph

## When to use / when NOT to use

USE when the case supplies scientific material files (JATS XML, markdown, plain text) and asks for
a literature knowledge graph: entities, relations, aliases, evidence binding, queries, incremental update.

DO NOT use for: general summarisation, translation, PDF-pixel/figure extraction (the case package
contains no PDF pages and no images), or for claiming numeric results that are not written in the
supplied paragraphs. The graph must be built from the actual files, never from remembered
domain knowledge.

## Guarantees (why a result produced this way is auditable)

1. **抽得准** — every node and every edge carries ≥1 evidence slot `{source_id, paragraph_id, quote,
   locator_scheme, voice}`; `kg_check.py` (checks A/B/C/D/E/F) verifies each quote is a verbatim
   substring of the cited paragraph of the cited paper and that the source_id is one of the
   supplied papers.
2. **连得对** — relation types come from a closed vocabulary with per-type lexical cues;
   `kg_check.py` (check G) re-reads the cited paragraph and verifies the sentence states the
   relation in the claimed direction (subject before cue before object, or the documented
   passive form); (check H) requires a type cue and forbids co-occurrence as evidence for
   outperforms/supports/contradicts/reports_result.
3. **对得齐** — alias handling is evidence-based: merge only with a recorded basis
   (`same_canonical_form`, `parenthetical_alias_pair`, `acronym_expansion`,
   `manifest_identity_anchor`, `text_declared_alias`); paper-private objects (samples,
   dataset/model instances, conditions, numeric results, findings) can never be merged across
   papers (`kg_check.py` checks K/L/J).
4. **查得到、回得去** — `kg_query.py` answers questions with result rows, the evidence path
   (edge ids) and the verbatim quotes behind each answer; unanswerable questions return an
   explicit `undetermined` record instead of a guess.
5. **增量更新** — `kg_add.py` adds a new paper without renumbering a single id; every change is
   recorded in `/changes` (added nodes, appended evidence, kept-separate, conflicts,
   node_ids_preserved).
6. **真算不编造** — counters in result.json are recomputed from graph.json by `kg_result.py`
   and `kg_gain.py`; unknown baseline metrics stay `unknown`.

## Inputs

A case directory (usually `/input`) containing material files and optionally
`corpus-manifest.json`, `material.json`, `case.json`. File names decide the `source_id`:
`primary-material.xml` -> `primary`, `secondary-material.xml` -> `secondary`. The root
DOI/title/authors of the manifest belong to the FIRST paper only and are never applied to the
second paper. Paragraph ids are the JATS markup ids; **this case has no PDF page numbers and
you must not present any locator as a page**.

## Pipeline (copy-pasteable; replace /input, /app/work, /app/output)

```bash
S=/skills/weekly-skill           # where the skill is installed
IN=/input                        # case input dir
W=/app/work                      # scratch
O=/app/output                    # deliverables
mkdir -p "$W" "$O"

# 0. inventory: what can be cited at all
python3 "$S/scripts/kg_extract.py" --input "$IN" --out "$W/candidates.json" --format md

# 1. write proposals for the first paper (nodes/edges/uncertainty with VERBATIM quotes;
#    template: templates/proposals.template.json)
$EDITOR "$W/proposals.primary.json"
python3 "$S/scripts/kg_build.py" --input "$IN" --proposals "$W/proposals.primary.json" \
    --out "$W/graph.v1.json"
#    -> exit code 1 means some quote is not verbatim: fix the proposals, do NOT hand-patch graph.json

# 2. (optional but recommended) alignment suggestions across papers
python3 "$S/scripts/kg_align.py" --graph "$W/graph.v1.json" --input "$IN" --suggest \
    --out "$W/align_suggest.json"

# 3. add the second paper incrementally (ids stay stable, merges/conflicts are recorded)
$EDITOR "$W/proposals.secondary.json"
python3 "$S/scripts/kg_add.py" --base "$W/graph.v1.json" --input "$IN" \
    --proposals "$W/proposals.secondary.json" --out "$W/graph.json"

# 4. run at least 3 real queries; one SHOULD be unanswerable so the output proves honest handling
$EDITOR "$W/queries.json"      # template: templates/queries.template.json
python3 "$S/scripts/kg_query.py" run --graph "$W/graph.json" --input "$IN" \
    --spec "$W/queries.json" --write-into-graph --out "$W/queries_out.json"

# 5. acceptance gate: every hard requirement of the task is one check
python3 "$S/scripts/kg_check.py" --graph "$W/graph.json" --input "$IN" \
    --result "$O/result.json" --out "$W/check_report.json"
#    -> must end with 'TOTAL errors=0' before you may ship; warnings are listed with fix hints

# 6. gain comparison (needs a baseline artifact from the same case; unknowns stay unknown)
python3 "$S/scripts/kg_gain.py" --baseline "$W/baseline_artifacts.json" \
    --skill-graph "$W/graph.json" --skill-check "$W/check_report.json" \
    --case-id <case_id> --out "$W/gain.json"

# 7. assemble result.json (all counters recomputed from the graph)
python3 "$S/scripts/kg_result.py" --graph "$W/graph.json" --check "$W/check_report.json" \
    --gain "$W/gain.json" --case-id <case_id> --out "$O/result.json"

# 8. readable exports for reviewers
python3 "$S/scripts/kg_export.py" --graph "$W/graph.json" --outdir "$O" --formats tsv,dot,md,html
```

If step 5 fails, fix the PROPOSALS and rebuild — graph.json is always machine-produced.

## Failure modes and what to do (all detected by machine checks)

| signal | check | concrete action |
|---|---|---|
| 文献缺失: material file unreadable / empty / no citable blocks | loader warning in kg_extract (exit 2) | keep status=partial, name the file in uncertainty.not_reported, continue with the readable paper |
| PDF 无法解析: case provides no PDF pixels / tables unreadable | loader falls back to text blocks; O error if a page locator is claimed | build only from the parsed paragraphs; record out_of_scope for figures/supplements |
| 实体同名: same surface, different objects (e.g. two samples) | J/L error | keep both nodes, record keep_separate with an allowed reason |
| 关系证据冲突: relation stated in the opposite direction, or two papers disagree | G error; M conflict records | flip from/to, or keep the paper's direction and record the conflict in /uncertainty/source_conflicts |
| 查询无结果: no accepted edge answers the question | P error (empty answer without reason) | return status=undetermined with the missing-evidence note (kg_query.py unsupported) |
| quote not verbatim (exit 1 in kg_build) | audit / C-F | re-copy the exact wording from the paragraph; never paraphrase |
| quote belongs to the other paper | D | the paragraph lookup shows the right source_id/paragraph_id; fix it there |
| no cue of the claimed relation type | H error | the wording supports another type (or only co-occurrence); change the type or drop the edge |
| merge without basis / keep_separate without reason | K error | pick a basis/reason from the closed lists in schema/kg_schema.json |
| co-occurrence used as evidence for outperforms/supports/contradicts | H error | downgrade evidence_strength or cite the sentence stating the relation |
| missing entity family (researcher/method/material/tool/task/dataset/metric/conclusion) | N error | add evidence-bound nodes or record in not_reported |
| result.json counters typed by hand | Q error | regenerate with kg_result.py; unknown baseline metrics stay 'unknown' |

## Files

- `scripts/kg_core.py`  loader (JATS/markdown/txt/json), provenance index, alias/value/direction primitives
- `scripts/kg_extract.py`  candidate mining over the real paragraphs (alias pairs, actions, comparisons, metrics, conflicts, not-reported)
- `scripts/kg_build.py`  proposals -> graph.json with verbatim-quote resolution, deterministic ids, auto alignment
- `scripts/kg_align.py`  cross-paper candidate pairs with recommendation + evidence; apply reviewed decisions
- `scripts/kg_add.py`  incremental update: new paper in, no id renumbering, merges/conflicts recorded
- `scripts/kg_query.py`  entity / neighbors / path / compare / unsupported / list with evidence paths
- `scripts/kg_export.py`  tsv / Graphviz dot / markdown ledger / static html report
- `scripts/kg_check.py`  15 machine checks A..R (the acceptance gate; see docs/README.md for the full list)
- `scripts/kg_gain.py`  measured base-vs-skill comparison; `scripts/kg_result.py` result.json assembly
- `schema/kg_schema.json`  entity/relation vocabularies, cue sets, merge bases, coverage contract
- `schema/vocab/alias_rules.json`  alias vocabulary and same-name guards
- `templates/`  proposals / queries / result schema / gain protocol templates
- `examples/mini-corpus/`  a complete, runnable miniature case (see docs/README.md)

## Budget hints (64 model requests / 900 s)

Spend model calls on reading the paragraphs and writing proposals; the scripts do the mining,
binding, querying, exporting and verifying deterministically. Save graph.json after step 3,
result.json after step 7, then improve: the artifacts are re-verifiable at every step.
