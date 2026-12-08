# lit-research 示例：脱敏样例 ↔ 真实产物对照

一个完整（全部内容虚构脱敏）的研究案例：**免疫检查点抑制剂（ICI）相比化疗对
非小细胞肺癌（NSCLC）无进展生存期（PFS）的影响，2015-2024**。所有文献、数字、
DOI 均为演示编造，不对应任何真实研究。

以下所有数字均为引擎真实运行的输出（2026-12-08 复跑核对），不是手写编造。
复跑方式见每个小节的命令；信封（`00_*.json` … `09_*.json`）是各命令 stdout 的
完整 JSON 信封，退出码 0=pass / 1=violation / 2=error。

## 1. samples/ 输入 ↔ artifacts/ 产物对照表

| samples/ 输入 | 喂给命令 | artifacts/ 产物 | 真实结果 |
|---|---|---|---|
| `question.txt` | `decompose` | `plan.json` + `01_decompose.json` | 6/6 槽位覆盖，6 条子问题，DAG 无环 |
| `plan.json` | `plan` | `search_plan.json` + `02_plan.json` | 6 步拓扑调度，0 违例，无重复检索式 |
| `sources/src1-3.txt` + `claims.json` | `quote` | `03_quote.json` | 6/6 引文逐字命中（L 行号回链） |
| `plan.json` + `evidence.json` | `matrix` | `matrix.md` / `matrix.json` + `04_matrix.json` | 7 条证据全部逐字核验，6/6 子问题覆盖，1 组冲突（SQ5）双向披露，0 违例 |
| `corpus.jsonl` + `criteria.json` + `fulltext/ft_s1.txt ft_s2.txt` | `screen` | `screen_log.json` + `05_screen.json` | PRISMA 闭合（见 §4）；2 条预设重复被拦 `DUPLICATE_RECORD`（信封 status=violation 是**故意埋的演示**） |
| `screener_A.jsonl` + `screener_B.jsonl` | `kappa` | `kappa.json` + `06_kappa.json` | κ=0.25（见 §5），3 条分歧 |
| `included.jsonl` + `scale.json` + `fulltext/` | `quality` | `quality.json` + `07_quality.json` | 2 篇均 high，6/6 质量引文逐字命中 |
| `trend_corpus.jsonl`（30 条 + term_aliases + search_log） | `trend --themes --canon --gaps` | `trend.json` + `08_trend.json` | 拐点 2017（加速），代表作 top10%=3 篇，1 个空白且带排除证据 |
| `assess_question/compare/novelty/feasibility.json` | `assess --what …` | `assess_question.json` 等 4 个 | 四子命令全 pass（见 §7） |
| 前 8 步产物汇总 → `result.json`（按 `spec --name result` 模板） | `audit` | `09_audit.json` | 六要点齐带 evidence + 8 个产物哈希匹配 → pass |
| `result_TAMPERED.json`（matrix 哈希篡改成 64 个 0） | `audit` | `09_audit_TAMPERED_detected.json` | 命中 `ARTIFACT_HASH_MISMATCH` + `STATUS_DISHONEST` |
| — | `selftest` | `00_selftest.json` | 7/7 冒烟通过 |

## 2. 复现命令（在产品根目录执行）

```bash
LK=skills/lit-research/scripts/litkit.py
python3 $LK selftest                                   > artifacts/00_selftest.json
python3 $LK decompose --question samples/question.txt --out artifacts/plan.json          > artifacts/01_decompose.json
python3 $LK plan --plan artifacts/plan.json --out artifacts/search_plan.json             > artifacts/02_plan.json
python3 $LK quote --source samples/sources --claims samples/claims.json                  > artifacts/03_quote.json
python3 $LK matrix --plan artifacts/plan.json --evidence samples/evidence.json --out artifacts/matrix.md > artifacts/04_matrix.json
python3 $LK screen --corpus samples/corpus.jsonl --criteria samples/criteria.json --out artifacts/screen_log.json > artifacts/05_screen.json
python3 $LK kappa --a samples/screener_A.jsonl --b samples/screener_B.jsonl --out artifacts/kappa.json   > artifacts/06_kappa.json
python3 $LK quality --included samples/included.jsonl --scale samples/scale.json --out artifacts/quality.json > artifacts/07_quality.json
python3 $LK trend --corpus samples/trend_corpus.jsonl --themes --canon --gaps --out artifacts/trend.json > artifacts/08_trend.json
python3 $LK audit --result artifacts/result.json       > artifacts/09_audit.json
python3 $LK audit --result artifacts/result_TAMPERED.json > artifacts/09_audit_TAMPERED_detected.json
```

注意：`screen` 这条退出码为 1，因为 `corpus.jsonl` 里**故意**埋了 1 条 DOI 重复
（r07↔r01）和 1 条标题重复（r08↔r02），引擎按要求拦截并去重（保留首条），
`screen_log.json` 仍正常产出。`result.json` 是按 `spec --name result` 模板填写、
产物 SHA-256 用 `sha256sum` 实测回写的。

## 3. decompose / plan 实测

- 覆盖：object / mechanism / method / timeframe / comparison / evidence 六槽位全 true。
- 子问题 SQ1-SQ6（object/mechanism/method/timeframe/comparison/evidence 各一），
  依赖：SQ2,SQ3,SQ5←SQ1；SQ6←SQ3,SQ5；拓扑序 6 步全部可调度。

## 4. screen 实测（PRISMA）

```
records_identified              6   （8 条题录去重后；r07 DOI 重复、r08 标题重复被删）
records_screened_title_abstract 6
title_abstract_included/excluded 3/3
fulltext_assessed               3
fulltext_included/excluded      2/1
studies_included                2
```

- 双人分歧 2 条：r05（round1，法语题录 A 排除/B 纳入）、r06（round2，全文不可得
  A 排除/B 纳入），均按共识规则暂定排除并记入 `disagreements` 待第三人裁决。
- 闭合恒等式：3+3=6、2+1=3，实算成立。

## 5. kappa 实测

```
n=8  agreement=0.625000  kappa=0.250000
分歧 3 条：r05（A exclude/B include）、r06（A exclude/B include）、r08（A include/B exclude）
```

κ=0.25 < 0.6，信封 `next_actions` 要求先校准判定人对 criteria 的理解再复筛——
这是演示数据故意埋的低一致性，不是引擎异常。

## 6. quality 实测

| 研究 | D1 随机化(w=2) | D2 分配隐藏(w=2) | D3 盲法(w=1) | 加权总分 | 归一 | 等级 |
|---|---|---|---|---|---|---|
| s1 | high | high | high | 5.0 / 5.0 | 1.0 | high |
| s2 | high | high | low | 4.0 / 5.0 | 0.8 | high |

6/6 条 `evidence_quote` 逐字命中 `fulltext/` 全文。

## 7. trend 实测（30 条，2010-2024，三主题）

- 年度分布峰值：2018、2019 各 5 条；**拐点：2017（acceleration，连续两年环比
  ≥50%，前后两年均值 2.0→5.0 位移方向一致）**。
- 代表作 top10%（30 条取 3 篇，中位年 2018.0）：t14(2018, 1500 引, early)、
  t22(2019, 1200 引, late)、t21(2019, 1050 引, late)——早晚两阶段均有覆盖。
- 空白 1 处：主题「ICI combination therapy」2022 年 0 计数；已带排除证据
  （search_log：PubMed 检索该主题 2022 年 returned=0），状态 `evidenced`，
  无 `GAP_WITHOUT_EVIDENCE`。
- 术语漂移：「PD-L1 biomarker」归一了 3 个表层词（PD-L1 expression 2014-2015 /
  PD-L1 biomarker 2016-2019 / PDL1 testing 2020-2022）。

## 8. assess 实测（四子命令）

| 子命令 | 结果 |
|---|---|
| question | 五槽位齐、含否定证伪句 → testable=true，falsifiable |
| compare | 2 条 prior 引文逐字核验 2/2；≥3 维相同判相近工作 0 条 |
| novelty | N1= novel（score 1.0）；N2= COVERED_BY_PRIOR（已显式标记 covered，不违例） |
| feasibility | conditional（1 verified 逐字核实 / 1 assumption / 1 risk 已缓解） |

## 9. audit 实测（交付总闸）

- `result.json`：六要点（decomposition/coverage/evidence_backlink/conflict/
  synthesis/gap）逐项带 evidence 指针，conflict.both_sides_listed=true；
  8 个产物 SHA-256 全部实测匹配；status=pass → **audit pass**（`09_audit.json`）。
- `result_TAMPERED.json`：仅把 matrix.json 的 sha256 篡改成 64 个 `0`，status 仍写
  pass → **audit violation**，命中 `ARTIFACT_HASH_MISMATCH` + `STATUS_DISHONEST`
  （`09_audit_TAMPERED_detected.json`），演示「产物哈希造假 + 状态不诚实」必被拦。

## 10. bench

`python3 bench/bench_run.py`：14 命令正向零误杀 + 变异必命中 + 鲁棒性回归，
实测 **PASS 58/58**（黑盒 subprocess 调用，夹具全部临时目录合成）。
