# evidence ledger -- litkg-mini

schema: schema/kg_schema.json | nodes=19 edges=14

> locator note: paragraph ids are JATS markup ids supplied by the case; the package contains no PDF page numbers


## papers

- **primary** doi=- title=- paragraphs=12 sha256=8f320d2c0768 license=-
- **secondary** doi=- title=- paragraphs=11 sha256=93ebaecc758c license=-

## nodes

### DeepCrystalNet  `ME-deepcrystalnet` (method)
- primary#abs-1-p1 (jats-paragraph, author_self) "We propose DeepCrystalNet, a graph neural network (GNN) that predicts the band gap of inorganic crystals from structure graphs"
- primary#res-p1 (jats-paragraph, author_self) "DeepCrystalNet achieves an MAE of 0.32 eV, outperforming CGCNN (MAE 0.41 eV) and the random forest baseline (MAE 0.55 eV) on the MatBench band gap task"
- secondary#s2-intro-p1 (jats-paragraph, author_self) "DeepCrystalNet, a graph neural network (GNN) for band gap prediction, was introduced by Demo and Example"
### graph neural network  `ME662bf47966` (method)
- primary#abs-1-p1 (jats-paragraph, author_self) "a graph neural network (GNN) that predicts the band gap of inorganic crystals"
- secondary#s2-intro-p2 (jats-paragraph, author_self) "GNN here means the same architecture family as in the primary study"
### CGCNN  `ME7a4bcbe64c` (method)
- primary#meth-p2 (jats-paragraph, author_self) "As baselines we use CGCNN and a random forest (RF) trained on Magpie features"
### random forest  `ME64bced77af` (method)
- primary#meth-p2 (jats-paragraph, author_self) "a random forest (RF) trained on Magpie features"
- secondary#s2-res-p3 (jats-paragraph, author_self) "our ensemble does not outperform the random forest baseline on small unit cells (fewer than 3 atoms), where RF reaches MAE 0.48 eV against our 0.52 eV"
### MatBench v0.6 dataset  `DA-matbench-v06` (dataset)
- primary#meth-p1 (jats-paragraph, author_self) "We use the MatBench v0.6 dataset, which contains 10,611 crystal structures"
- secondary#s2-intro-p1 (jats-paragraph, author_self) "We revisit its comparison with CGCNN because the original study used a single random seed"
- secondary#s2-meth-p1 (jats-paragraph, author_self) "We train an ensemble of 5 CGCNN models on MatBench v0.6 with the same 5-fold splits"
### band gap prediction  `T0d48ae5ced` (task)
- primary#intro-p1 (jats-paragraph, author_self) "reported an MAE of 0.85 eV for band gap prediction"
### MAE  `MIf81bc992c5` (metric)
- primary#abs-1-p1 (jats-paragraph, author_self) "We evaluate DeepCrystalNet on the MatBench band gap dataset and report MAE as the main metric"
### MatBench run of the primary study  `MI-primary-matbench-run` (dataset_instance)
- primary#meth-p1 (jats-paragraph, author_self) "We train DeepCrystalNet with 5-fold cross-validation"
### primary MAE 0.32 eV  `NR-primary-mae` (numeric_result)
- primary#res-p1 (jats-paragraph, author_self) "DeepCrystalNet achieves an MAE of 0.32 eV"
### Smith  `R842c594437` (researcher)
- primary#intro-p1 (jats-paragraph, author_self) "Earlier work, e.g., Smith et al. [12], trained a kernel ridge regression on composition-only features"
### Zhang  `R454d88e28a` (researcher)
- primary#intro-p2 (jats-paragraph, author_self) "has been shown by Zhang et al. [15] to improve structure-sensitive property prediction"
### PyTorch  `TO500af5b5ec` (tool)
- primary#meth-p1 (jats-paragraph, author_self) "The model is implemented in PyTorch and uses 3 message-passing layers"
### structure-aware graph representations  `Ce128c82f46` (conclusion)
- primary#disc-p1 (jats-paragraph, author_self) "Our results support the conclusion that structure-aware graph representations capture information that composition-only features miss"
### CGCNN ensemble of 5 models  `ME-cgcnn-ensemble` (model_instance)
- secondary#s2-meth-p1 (jats-paragraph, author_self) "We train an ensemble of 5 CGCNN models on MatBench v0.6 with the same 5-fold splits"
### quartz crystal subset (312 structures)  `S-quartz-subset` (dataset_instance)
- secondary#s2-meth-p2 (jats-paragraph, author_self) "The quartz crystal subset (312 structures) is evaluated separately; the primary study did not report a quartz-only result"
### RMSE  `MI2f99ae02e3` (metric)
- secondary#s2-meth-p1 (jats-paragraph, author_self) "Unlike the primary study, we additionally report RMSE"
### secondary ensemble MAE 0.29 eV  `NR-secondary-mae` (numeric_result)
- secondary#s2-res-p1 (jats-paragraph, author_self) "Our CGCNN ensemble reaches an MAE of 0.29 eV on the MatBench band gap task"
### secondary quartz-only MAE 0.19 eV  `NR-secondary-quartz` (numeric_result)
- secondary#s2-res-p2 (jats-paragraph, author_self) "On the quartz subset the ensemble achieves MAE 0.19 eV"
### geodesic neural network  `ME-geodesic-gnn` (method)
- secondary#s2-intro-p2 (jats-paragraph, author_self) "it does not refer to the geodesic neural network of outdoor navigation literature"
  - note: name collision guard: the secondary paper says explicitly this is a different object

## edges

### E001: DeepCrystalNet --proposes--> graph neural network  (direct, accepted)
- condition: for band gap prediction of inorganic crystals
- primary#abs-1-p1 (jats-paragraph) "We propose DeepCrystalNet, a graph neural network (GNN) that predicts the band gap of inorganic crystals from structure graphs"
### E002: DeepCrystalNet --evaluates_on--> MatBench v0.6 dataset  (direct, accepted)
- condition: 5-fold cross-validation
- primary#abs-1-p1 (jats-paragraph) "We evaluate DeepCrystalNet on the MatBench band gap dataset and report MAE as the main metric"
### E003: DeepCrystalNet --outperforms--> CGCNN  (direct, accepted)
- condition: MAE on the MatBench band gap task, single seed
- primary#res-p1 (jats-paragraph) "outperforming CGCNN (MAE 0.41 eV)"
### E004: DeepCrystalNet --outperforms--> random forest  (direct, accepted)
- condition: MAE on the MatBench band gap task
- primary#res-p1 (jats-paragraph) "outperforming CGCNN (MAE 0.41 eV) and the random forest baseline (MAE 0.55 eV)"
### E005: band gap prediction --measured_by--> MAE  (direct, accepted)
- condition: primary study protocol
- primary#abs-1-p1 (jats-paragraph) "report MAE as the main metric"
### E006: DeepCrystalNet --reports_result--> primary MAE 0.32 eV  (direct, accepted)
- condition: MatBench 5-fold
- primary#res-p1 (jats-paragraph) "DeepCrystalNet achieves an MAE of 0.32 eV"
### E007: DeepCrystalNet --compares_with--> random forest  (direct, accepted)
- condition: same 5-fold splits
- primary#meth-p2 (jats-paragraph) "We compare DeepCrystalNet with both baselines on the same 5-fold splits"
### E008: structure-aware graph representations --supports--> band gap prediction  (reported_secondhand, accepted)
- condition: primary paper discussion; second-hand agreement with Zhang et al. [15]
- primary#disc-p1 (jats-paragraph) "Our results support the conclusion that structure-aware graph representations capture information that composition-only features miss"
### E009: Zhang --cites--> graph neural network  (reported_secondhand, accepted)
- condition: cited prior work [15]
- primary#intro-p2 (jats-paragraph) "Graph neural networks treat each atom as a node and each bond as an edge, which has been shown by Zhang et al. [15] to improve structure-sensitive property prediction"
### E101: CGCNN ensemble of 5 models --outperforms--> DeepCrystalNet  (direct, accepted)
- condition: MatBench band gap task; 5-seed ensemble vs single-seed result
- secondary#s2-res-p1 (jats-paragraph) "outperforming the single-seed DeepCrystalNet result (0.32 eV)"
### E102: CGCNN ensemble of 5 models --evaluates_on--> quartz crystal subset (312 structures)  (direct, accepted)
- condition: quartz-only evaluation
- secondary#s2-meth-p2 (jats-paragraph) "The quartz crystal subset (312 structures) is evaluated separately"
### E103: CGCNN ensemble of 5 models --reports_result--> secondary ensemble MAE 0.29 eV  (direct, accepted)
- condition: MatBench v0.6 5-fold
- secondary#s2-res-p1 (jats-paragraph) "Our CGCNN ensemble reaches an MAE of 0.29 eV on the MatBench band gap task"
### E104: CGCNN ensemble of 5 models --measured_by--> RMSE  (direct, accepted)
- condition: secondary study adds RMSE
- secondary#s2-res-p1 (jats-paragraph) "The ensemble RMSE is 0.61 eV"
### E105: CGCNN ensemble of 5 models --contradicts--> random forest  (direct, accepted)
- condition: small unit cells only (<3 atoms): RF 0.48 eV vs ensemble 0.52 eV
- secondary#s2-res-p3 (jats-paragraph) "In contrast to the primary study, our ensemble does not outperform the random forest baseline on small unit cells (fewer than 3 atoms), where RF reaches MAE 0.48 eV against our 0.52 eV"

## alignment decisions

- **INC-AL-ME-deepcrystalnet** action=merge basis=same_canonical_form reason=identical canonical label and entity type in both papers; evidence of both papers bound to one node -> ME-deepcrystalnet
    - DeepCrystalNet (primary, method)
    - DeepCrystalNet (secondary, method)
- **INC-AL-ME662bf47966** action=merge basis=same_canonical_form reason=identical canonical label and entity type in both papers; evidence of both papers bound to one node -> ME662bf47966
    - graph neural network (primary, method)
    - graph neural network (secondary, method)
- **INC-AL-ME64bced77af** action=merge basis=same_canonical_form reason=identical canonical label and entity type in both papers; evidence of both papers bound to one node -> ME64bced77af
    - random forest (primary, method)
    - random forest (secondary, method)
- **A102** action=merge basis=same_canonical_form reason=same dataset name and version string in both papers; version and split protocol match -> DA-matbench-v06
    - MatBench v0.6 dataset (primary, dataset)
    - MatBench v0.6 dataset (secondary, dataset)
- **A103** action=keep_separate basis=- reason=different_condition_or_protocol -> -
    - MatBench run of the primary study (primary, dataset_instance)
    - quartz crystal subset (312 structures) (secondary, dataset_instance)
- **A104** action=keep_separate basis=- reason=same_name_different_object -> -
    - GNN (secondary, method)
    - geodesic neural network (secondary, method)

## uncertainty

### not_reported
- training time per fold (primary)
- quartz-only DeepCrystalNet result
### source_conflicts
- RF vs ensemble on small unit cells: primary claims DeepCrystalNet (GNN) outperforms RF overall; secondary shows ensemble does NOT outperform RF on small unit cells (<3 atoms). Not the same comparison - kept as an unresolved conflict, not merged into one conclusion.
### cannot_determine
- which model wins on the quartz subset overall

## queries

- **Q01** Which methods were evaluated on the MatBench band gap task, and what MAE did each report? -> hit (2 results) 
- **Q02** Is the GNN of the secondary paper the same architecture family as the primary's? -> hit (1 results) 
- **Q03** What is the evidence path from DeepCrystalNet to the random forest baseline? -> hit (2 results) 
- **Q04** Does the CGCNN ensemble outperform DeepCrystalNet on the quartz subset? -> undetermined (0 results) 
- **Q05** Which metrics appear in the corpus? -> hit (2 results) 

## changes

- **CH01** incremental_update added=ME-cgcnn-ensemble,S-quartz-subset,MI2f99ae02e3,NR-secondary-mae,NR-secondary-quartz,ME-geodesic-gnn preserved=13 conflicts=0
