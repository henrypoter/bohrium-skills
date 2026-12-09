# examples — 脱敏样例与全链路产物对照

脱敏案例：某课题组「可降解镁合金心血管支架」系统综述筛选 + 个人文献库整理。全部为编造数据，UTF-8。

- 输入样例：`samples/`（产品根目录下，下同）
- 真实产物：`artifacts/`（全部由 `seekit.py` 真跑生成，信封 + `--out` 报告双份留存）
- 黑盒回归：`skills/lit-search/bench/bench_run.py`（实测 **PASS 43/43**，含 16 命令正向零误杀 + 变异必命中 + 随机字节/缺文件/坏 JSON 鲁棒性）

所有标「变异」的输入都是**故意埋的错误**，用于演示拦截；同名 `_ok` 文件是干净版，证明零误杀。

## 样例 ↔ 产物对照表

| # | 命令 | 输入（samples/） | 变异版产物（artifacts/） | 干净版产物 | 变异版实测 | 干净版实测 |
|---|---|---|---|---|---|---|
| 00 | selftest | — | `00_selftest_envelope.json` | — | exit 0，`selftest 4/4 passed`（stat 内核 55 项） | — |
| 01 | screen | `candidates.json` / `candidates_ok.json` + `criteria.json`（3 纳入 2 排除） | `01_screen_*` | `01_screen_ok_*` | exit 1，3 违例：c2 `VERDICT_MISSING`、c3 `REASON_NO_EVIDENCE`、c4;c5 `DUPLICATE_UNFLAGGED`（5 候选，3 理由回查） | exit 0，0 违例 |
| 02 | rank | `rank.json` / `rank_ok.json`（5 条，含 frozen_sha256） | `02_rank_*` | `02_rank_ok_*` | exit 1，2×`RANK_INCONSISTENT`（r4 score 0.72 却排 rank 5、r5 0.61 排 rank 4） | exit 0 |
| 03 | coverage | `reference.json`（10 条 + 实算 frozen_sha256）+ `results.json`（7 命中） | `03_coverage_*` | — | exit 1，`MISS_UNCLASSIFIED` @ r9；实算 7/10 命中，coverage_rate=0.7 与声明一致 | — |
| 04 | dedup | `records.json` / `records_ok.json`（6 条多库） | `04_dedup_*` | `04_dedup_ok_*` | exit 1：`ID_NOT_NORMALIZED` @ rec1（DOI 含大写）、`EXACT_DUP_UNGROUPED` @ rec3;rec4（同 DOI 未归组） | exit 0（1 组 exact_doi 归组） |
| 05 | provenance | 同 records 两份 | `05_provenance_*` | `05_provenance_ok_*` | exit 1：`SOURCE_MISSING` @ rec5、`FIELD_PROVENANCE_MISSING` @ rec6 | exit 0 |
| 06 | increment | `state.json` + `fetch.json` / `fetch_ok.json` | `06_increment_*` | `06_increment_ok_*` | exit 1，`NOT_IDEMPOTENT` @ W041（水位已见却标 new） | exit 0（W041 改标 duplicate） |
| 07 | quality | `assess.json` / `assess_ok.json` + `papers/`（p1–p3） | `07_quality_*` | `07_quality_ok_*` | exit 1：`JUDGMENT_NO_EVIDENCE` @ sample（无证据）、`GRADE_INCONSISTENT`（声明 low，按 worst_dimension 实算 moderate） | exit 0 |
| 08 | patent | `patents.json` / `patents_ok.json`（4 条） | `08_patent_*` | `08_patent_ok_*` | exit 1：`NUMBER_INVALID` @ pat2（MG 国别码非法）、`FAMILY_UNMERGED` @ pat3,pat4（同优先权不同 family_id）、`STATUS_NO_PROVENANCE` @ pat3（缺 source） | exit 0 |
| 09 | archive | `manifest.json` / `manifest_ok.json` + `library/`（5 个文件 + zhang2023→2024 版本链 + 草稿 draft.txt） | `09_archive_*` | `09_archive_ok_*` | exit 1：`HASH_MISMATCH` @ zhang2024、`FILE_MISSING` @ zhou2025alloy、`NAMING_VIOLATION` @ draft.txt | exit 0（5 文件全过，1 个版本组） |
| 10 | classify | `plan.json` / `plan_ok.json`（4 动作） | `10_classify_*` | `10_classify_ok_*` | exit 1：`CLASSIFY_NO_BASIS` @ move li2024、`DELETE_UNPROTECTED` @ delete draft.txt | exit 0（delete 带 protect，plan_sha256 幂等校验通过） |
| 11 | qa | `answer.json` / `answer_ok.json` + `--corpus library/` | `11_qa_*` | `11_qa_ok_*` | exit 1：`CITATION_NOT_FOUND` @ claim2（编造引文）、`CONFIDENCE_MISSING` @ claim3 | exit 0（3 论断 3 引用全回查命中） |
| 12 | notes | `notes.json` / `notes_ok.json`（4 条） | `12_notes_*` | `12_notes_ok_*` | exit 1：`TYPE_INVALID` @ n3（doodle 非法类型）、`LINK_NO_BASIS` @ n4（关联无依据） | exit 0 |
| 13 | audit | `result.json`（五要点 + 5 产物 sha256，相对路径 `../artifacts/`） | `13_audit_TAMPERED_detected_envelope.json` | `13_audit_envelope.json` | exit 1，`ARTIFACT_HASH_MISMATCH` + `STATUS_DISHONEST`（篡改 01_screen_ok_report.json 后重跑被拦，事后已恢复原文件） | exit 0（5 产物哈希全对、五要点齐全） |
| 14 | gain | `baseline.json` vs `result.json`（同 case/输入/run 五元签名） | — | `14_gain_envelope.json` | — | exit 0，delta：coverage_rate **+0.10**、candidates_screened **+1** |

## 复现命令

在产品根目录 `dsh-lit-search/` 下执行（`E=skills/lit-search/scripts/seekit.py`）：

```bash
E=skills/lit-search/scripts/seekit.py; S=samples; A=artifacts
python3 $E selftest > $A/00_selftest_envelope.json
python3 $E screen --candidates $S/candidates.json --criteria $S/criteria.json --out $A/01_screen_report.json > $A/01_screen_envelope.json
python3 $E screen --candidates $S/candidates_ok.json --criteria $S/criteria.json --out $A/01_screen_ok_report.json > $A/01_screen_ok_envelope.json
python3 $E rank --ranking $S/rank.json --out $A/02_rank_report.json > $A/02_rank_envelope.json
python3 $E rank --ranking $S/rank_ok.json --out $A/02_rank_ok_report.json > $A/02_rank_ok_envelope.json
python3 $E coverage --reference $S/reference.json --results $S/results.json --out $A/03_coverage_report.json > $A/03_coverage_envelope.json
python3 $E dedup --records $S/records.json --out $A/04_dedup_report.json > $A/04_dedup_envelope.json
python3 $E dedup --records $S/records_ok.json --out $A/04_dedup_ok_report.json > $A/04_dedup_ok_envelope.json
python3 $E provenance --records $S/records.json --out $A/05_provenance_report.json > $A/05_provenance_envelope.json
python3 $E provenance --records $S/records_ok.json --out $A/05_provenance_ok_report.json > $A/05_provenance_ok_envelope.json
python3 $E increment --state $S/state.json --fetch $S/fetch.json --out $A/06_increment_report.json > $A/06_increment_envelope.json
python3 $E increment --state $S/state.json --fetch $S/fetch_ok.json --out $A/06_increment_ok_report.json > $A/06_increment_ok_envelope.json
python3 $E quality --assessment $S/assess.json --papers $S/papers --out $A/07_quality_report.json > $A/07_quality_envelope.json
python3 $E quality --assessment $S/assess_ok.json --papers $S/papers --out $A/07_quality_ok_report.json > $A/07_quality_ok_envelope.json
python3 $E patent --records $S/patents.json --out $A/08_patent_report.json > $A/08_patent_envelope.json
python3 $E patent --records $S/patents_ok.json --out $A/08_patent_ok_report.json > $A/08_patent_ok_envelope.json
python3 $E archive --manifest $S/manifest.json --root $S/library --out $A/09_archive_report.json > $A/09_archive_envelope.json
python3 $E archive --manifest $S/manifest_ok.json --root $S/library --out $A/09_archive_ok_report.json > $A/09_archive_ok_envelope.json
python3 $E classify --plan $S/plan.json --root $S/library --out $A/10_classify_report.json > $A/10_classify_envelope.json
python3 $E classify --plan $S/plan_ok.json --root $S/library --out $A/10_classify_ok_report.json > $A/10_classify_ok_envelope.json
python3 $E qa --answer $S/answer.json --corpus $S/library --out $A/11_qa_report.json > $A/11_qa_envelope.json
python3 $E qa --answer $S/answer_ok.json --corpus $S/library --out $A/11_qa_ok_report.json > $A/11_qa_ok_envelope.json
python3 $E notes --notes $S/notes.json --corpus $S/library --out $A/12_notes_report.json > $A/12_notes_envelope.json
python3 $E notes --notes $S/notes_ok.json --corpus $S/library --out $A/12_notes_ok_report.json > $A/12_notes_ok_envelope.json
python3 $E audit --result $S/result.json > $A/13_audit_envelope.json
python3 $E gain --baseline $S/baseline.json --skill $S/result.json > $A/14_gain_envelope.json
```

篡改检测复现：改动 `artifacts/01_screen_ok_report.json` 任意字节后再跑第 13 步 audit → exit 1，命中 `ARTIFACT_HASH_MISMATCH` + `STATUS_DISHONEST`。

## 关键真实数字

- selftest：4/4 冒烟通过（stat 内核 55 项已知值全过）。
- 覆盖率实算：参考集 10 条、命中 7、漏检 3（r4=synonym_gap、r7=source_absent、r9=**故意不分类**被拦），rate=0.7 与声明一致。
- 增益对照（同输入同权限）：coverage_rate +0.10（0.6→0.7）、candidates_screened +1（4→5）。
- 变异版共 13 个 exit 1 信封（01–12 变异版 + 13 篡改版），干净版 12 个 exit 0 信封，零误杀。
- bench：`python3 skills/lit-search/bench/bench_run.py` → **PASS 43/43**，exit 0。

## 已知边界（非 bug）

- `coverage` 未声明 `coverage_rate` 时只记 unchecked；本样例显式声明 0.7 以演示复算一致。
- `classify` 未声明 `plan_sha256` 时幂等性记 unchecked（plan.json 变异版因此带 1 条 unchecked，不影响违例判定）。
- `assessment` 模板示例里的判定词 `low_risk|some_concerns` 与引擎枚举 `low|moderate|high_risk` 不一致，以引擎枚举为准（本样例用引擎枚举）。
