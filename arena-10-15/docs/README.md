# lit-kg-builder — reference

Pure-standard-library workflow that turns supplied paper files into an
**evidence-bound, queryable literature knowledge graph** and a result.json that
a reviewer can re-verify with one command. No third-party packages, no network,
no prepared answers.

## 1. Data model (graph.json)

```
graph
├── provenance.sources[]   source_id, doi, title, file, sha256, paragraphs,
│                          locator_scheme, page_numbers_available=false
├── nodes[]                node_id, label, type, aliases[], origin_scope,
│   │                      attributes{}, notes
│   └── evidence[]         source_id, paragraph_id, quote(verbatim),
│                          locator_scheme, voice, match
├── edges[]                edge_id, type, from, to, condition,
│   │                      evidence_strength, status, confidence, notes
│   └── evidence[]         same shape as node evidence
├── alignment.decisions[]  decision_id, action(merge|keep_separate|conflict),
│                          candidates[], basis|reason, result_node, evidence[]
├── uncertainty            not_reported[] | source_conflicts[] | cannot_determine[]
├── queries[]              executed query records (from kg_query.py)
├── changes[]              incremental-update log
├── unresolved[]           items rejected by the quote resolver
└── stats{}                counters recomputed at build time
```

`node_id` = type prefix + 10-char sha1 of `canonical_label|type`, so the same
entity gets the same id in every rebuild and the number never changes when a new
paper arrives (`kg_add.py` additionally pins base ids via `node_ids_preserved`).

## 2. Vocabularies

`schema/kg_schema.json` defines the closed sets that the machine checks enforce:

* entity types: researcher, material, method, task, dataset, metric, conclusion,
  tool + the paper-private instance types dataset_instance, model_instance,
  sample, condition, numeric_result, finding (never merged across papers);
* relation types with `asymmetric`, `cues`, `forward_cues`, `reverse_cues`
  (uses, proposes, compares_with, outperforms, supports, contradicts,
  evaluates_on, measured_by, reports_result, cites, applied_to, studies,
  related_to, same_as);
* evidence strengths: direct, reported_secondhand, inferred, cooccurrence
  (cooccurrence is forbidden for outperforms/supports/contradicts/reports_result);
* merge bases and keep-separate reasons (closed lists);
* coverage matrix: required entity families, required edge/evidence fields;
* locator schemes and the forbidden `pdf_page` fields.

`schema/vocab/alias_rules.json` carries known alias pairs, generic terms that
are never identity evidence, and same-name collision guards.

## 3. Machine checks (`kg_check.py`) — the acceptance gate

| id | requirement from the task statement | severity behaviour |
|---|---|---|
| A_node_evidence | 每个实质节点有证据槽 | error |
| B_edge_evidence | 每条边有证据槽 | error |
| C_quote_verbatim | 逐字引文回原文 | error |
| D_source_id_binding | 论文标识正确（跨篇不错绑） | error |
| E_paragraph_locatable | 定位到真实段落 | error |
| F_no_fabricated_quote | 不存在凭空引文 | error |
| G_direction_consistency | 关系方向与原文一致；反向/自环 | error / warning |
| H_type_cue_consistency | 关系类型有词面依据；证据强度合规 | error |
| I_no_generic_backoff | 不用 related_to 顶替可判定的类型 | warning |
| J_no_duplicate_nodes | 同篇不重复节点；跨篇同名需处置 | error / warning |
| K_merge_basis_recorded | 合并有依据、不合并有原因 | error |
| L_private_instance_isolation | 不同论文的样品/实例/数值不得合并 | error |
| M_conflict_unresolved_recorded | 冲突与未报告项被记录 | error / warning |
| N_coverage_contract | 实体族、边字段、证据字段齐全 | error |
| O_locator_scheme_honesty | 不虚构 PDF 页码 | error |
| P_query_contract | ≥3 真实查询，结果带证据或说明为何无结果 | error |
| Q_result_contract | result.json 契约 + gain 对照字段 | error |
| R_change_record | 增量更新的编号保留与处置记录 | error / warning |

Output: per-check status + findings with `json_pointer` and `fix_hint`, plus the
sha256 of every input file, so the report is reproducible. Exit code 1 on any
error; `--strict` also fails on warnings.

## 4. Evidence matching rule

`normalize_text()` = NFKC → drop whitespace runs → drop punctuation/symbols →
case-fold (script-preserving). A quote passes when the normalised quote is the
whole paragraph (`exact`) or a contiguous substring of it (`partial`). Tag
boundaries are irrelevant (`<italic>graph neural</italic> network` normalises to
the same string as the plain text), while digits, Greek letters and units must
match — so a rewritten number is a failure, not a pass. `fuzzy` (difflib ≥0.85)
is reported but never treated as verbatim, and `not_found` becomes an
`unresolved` item that blocks the build.

## 5. Direction verification (check G)

For an asymmetric relation A→B the verifier looks inside the **cue's own
sentence** of the cited paragraph. A forward cue (e.g. `outperforms`) must have
A's surface as its nearest left entity and B's as nearest right (documented
passive/multi-word forms such as `was outperformed by` or `compared with` swap
the roles); a reverse cue (`used by`) inverts them. Result:

* `consistent` → pass;
* `reversed` → **error** (the paragraph states the opposite direction: flip the
  edge or record a conflict);
* `no-cue` → warning (cite the sentence that states the relation, or downgrade
  evidence_strength);
* `not-mentioned` → info (one endpoint surface is absent from the cited
  paragraph; the direction is unverifiable from that quote).

## 6. Alignment policy (checks J/K/L)

Merge is allowed only on identity evidence with one of the recorded bases.
Shared generic wording ("machine learning", "aqueous solution", "5-fold
cross-validation") is explicitly *not* identity evidence. Paper-private types
(dataset_instance, model_instance, sample, condition, numeric_result, finding)
are refused cross-paper merges even when labels are identical, because the two
papers necessarily ran different samples/splits/conditions. A same-name
collision (e.g. `MD` = molecular dynamics vs a cohort label) is resolved by the
expansion in the paragraph; if ambiguous the pair goes to `review`, never
silently merged. `kg_build.py` auto-proposes decisions for identical canonical
labels across papers so nothing stays implicit; `kg_align.py --suggest` lists
candidates with the quotes and a recommendation, `--apply` refuses decisions
without a valid basis/reason.

## 7. Incremental update (`kg_add.py`)

Base graph + new-paper proposals → same file: base node ids and edge ids are
untouched (`node_ids_preserved`), a new mention of an existing entity appends
evidence to the existing node (`align_to`), a new paper-private object becomes a
new node with a `keep_separate` decision, a restated relation that disagrees with
the base graph is added to `/uncertainty/source_conflicts` and recorded in
`/changes[].conflicts` instead of overwriting. `kg_build.py --pin-graph`
re-derives ids from a previous export for the same effect on a full rebuild.

## 8. Queries (`kg_query.py`)

`entity` (alias-aware resolution), `neighbors` (depth-n subgraph), `path`
(shortest accepted-edge chain, returns `path_edge_ids`), `compare` (numbers read
from the cited paragraphs only, with `verdict` incl. `undetermined`),
`unsupported` (explicit "cannot be determined" record, with existing
conditional edges shown), `list`. Every record carries `executed=true`,
`elapsed_ms`, the answer rows and the evidence slots behind them, so a reviewer
can jump from an answer back to paragraph quotes.

## 9. Exports (`kg_export.py`)

`nodes.tsv`, `edges.tsv`, `evidence.tsv` (flat, spreadsheet-joinable),
`graph.dot` (colour per paper, dashed for candidate/conflict),
`evidence_ledger.md`, `report.html` (static, self-contained: papers with
sha256, nodes, edges, alignment decisions, uncertainty, executed queries,
change log).

## 10. Gain measurement (`kg_gain.py`)

Recomputes 16 graph-quality metrics *from the artifacts of both runs with the
same code*, and writes `delta` plus `comparison_command`. Accepts the baseline
as a graph.json, a result.json or an explicit metrics block; fields the baseline
did not produce are reported as `unknown`, never as 0. Efficiency counters
(manual paragraph excerpts, pairwise checks, rework queries) are optional input.

## 11. result.json (`kg_result.py`)

Assembly only: it copies nodes/edges/queries from graph.json, recomputes
graph_quality from the graph, embeds the gain block, and derives status
(`success` only when kg_check reports 0 errors; otherwise `partial` with the
limits written into `status_detail`). Check Q validates the same contract, so
result.json can never claim more evidence than the graph holds.

## 12. Reusing this skill for another corpus

1. extend `schema/kg_schema.json` (new relation type + its cue sets) — checks H/G
   pick it up automatically;
2. add corpus aliases to `schema/vocab/alias_rules.json` only when attested in
   the papers;
3. copy `templates/proposals.template.json` and `templates/queries.template.json`;
4. run `python3 bench/bench_run.py` after any change: positive cases must stay
   clean and every injected defect must be caught.

## 13. Limits

* the material is text only: figure pixels, supplementary files and underlying
  clinical/experimental data are out of scope and are recorded as such;
* candidate mining is lexical — the agent confirms/discards each candidate, so
  precision comes from reading plus the machine checks, not from a classifier;
* direction/cue verification uses the wording of the quoted sentence: a
  relation phrased unusually may be reported as `no-cue` (warning) rather than
  silently accepted;
* exports are deterministic; a rebuilt graph can differ only where proposals
  were edited;
* `bench/` and `examples/mini-corpus/` are demonstration fixtures, never a
  source of pre-written answers for the platform cases.

## 14. Version

`SKILL_VERSION` in `scripts/kg_core.py` (1.0.0) is stamped into every graph
(`/built_with`) and every report, so a recorded run can be replayed against the
matching code.
