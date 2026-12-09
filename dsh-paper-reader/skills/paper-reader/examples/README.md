# examples — 脱敏样例与真实产物对照

案例：精读一篇《热处理工艺对 Al-Zn-Mg-Cu 合金强度的影响》（脱敏编造文本），
并与其余 2 篇同主题论文做多文档比较。全部输入见 `dsh-paper-reader/samples/`，
全部产物见 `dsh-paper-reader/artifacts/`（真跑 `readkit.py` 生成，信封原样落盘）。

- 每个命令跑两份：**干净版**（输入 `_ok` 后缀，正向零误杀，exit 0）与
  **变异版**（默认名输入，故意埋错演示拦截，exit 1 如实保留）。
- 变异全部标注在输入文件的 `_mutations` 字段（数组顶层不受 schema 限制的文件）
  或本 README 的对照表中。
- `papers/` 内置 1 篇缺来源标记的论文（pC.json，演示 FIELD_NO_PROVENANCE）；
  `papers_ok/` 为同 3 篇的干净版（仅 pC.json 不同，txt 完全相同）。

## samples ↔ artifacts 对照表

| # | 命令 | 变异版输入（演示拦截） | 干净版输入 | 产物目录（envelope+report） |
|-|-|-|-|-|
| 00 | selftest | — | — | `artifacts/00_selftest/` |
| 01 | parse | `extract.json`（跳级+行号越界） | `extract_ok.json` | `artifacts/01_parse/` |
| 02 | formula | `formulas.json`（缺号/变量无定义/代入不符） | `formulas_ok.json` | `artifacts/02_formula/` |
| 03 | chart | `chart.json`（数据点超界） | `chart_ok.json` | `artifacts/03_chart/` |
| 04 | translate | `zh_bad.txt`（丢数字/否定/Fig.编号/限定） | `zh_ok.txt`（源 `en.txt` 8 句） | `artifacts/04_translate/` |
| 05 | glossary | `glossary_bad.json`（aging 一源多译） | `glossary.json`（4 条） | `artifacts/05_glossary/` |
| 06 | compare | `papers/`（pC 缺来源） | `papers_ok/` + `fields.json` | `artifacts/06_compare/` |
| 07 | align | `matrix.json`（条件全同判 incomparable） | `matrix_ok.json` | `artifacts/07_align/` |
| 08 | conflict | `claims.json`（方向冲突无归因） | `claims_ok.json` | `artifacts/08_conflict/` |
| 09 | repro | `checklist.json`（材料无 source） | `checklist_ok.json` | `artifacts/09_repro/` |
| 10 | reprodiff | `repro_input.json`（within 标错+grade 不一致） | `repro_ok.json` | `artifacts/10_reprodiff/` |
| 11 | nanopub | `assertions.json`（复合/丢条件/伪造证据） | `assertions_ok.json` | `artifacts/11_nanopub/` |
| 12 | kgcheck | `graph.json`（边无证据+引文伪造） | `graph_ok.json` | `artifacts/12_kgcheck/` |
| 13 | kgquery | `query.json`（引用不存在节点 n99） | `query_ok.json` | `artifacts/13_kgquery/` |
| 14 | audit | `result_tampered.json`（哈希被篡改） | `result.json` | `artifacts/14_audit/`、`artifacts/14_audit_TAMPERED_detected/` |
| 15 | gain | `baseline_bad.json`（跨输入基线） | `baseline.json` | `artifacts/15_gain/` |
| 16 | spec | — | 6 模板落盘 | `artifacts/16_spec/` |

## 真实复现命令（在 `dsh-paper-reader/` 下执行）

```bash
R=skills/paper-reader/scripts/readkit.py
python3 $R selftest
python3 $R parse --extract samples/extract.json --source samples/src.txt
python3 $R formula --formulas samples/formulas.json --source samples/src.txt --numeric
python3 $R chart --chart samples/chart.json --source samples/src.txt
python3 $R translate --source samples/en.txt --translation samples/zh_bad.txt
python3 $R glossary --translation samples/zh_ok.txt --glossary samples/glossary_bad.json
python3 $R compare --fields samples/fields.json --papers samples/papers
python3 $R align --matrix samples/matrix.json
python3 $R conflict --claims samples/claims.json --papers samples/papers_ok
python3 $R repro --checklist samples/checklist.json --paper samples/src.txt
python3 $R reprodiff --report samples/repro_input.json
python3 $R nanopub --assertions samples/assertions.json --source samples/src.txt
python3 $R kgcheck --graph samples/graph.json --papers samples/papers_ok
python3 $R kgquery --graph samples/graph_ok.json --query samples/query.json
python3 $R audit --result samples/result.json
python3 $R audit --result samples/result_tampered.json
python3 $R gain --baseline samples/baseline.json --skill samples/result.json
python3 $R gain --baseline samples/baseline_bad.json --skill samples/result.json
python3 $R spec --name result
# 干净版把 extract.json→extract_ok.json 等按对照表替换即可，全部 exit 0。
```

## 真实数字（本次实跑，先跑后写）

| 运行 | exit | 实测结果 |
|-|-|-|
| selftest | 0 | 4/4 通过，stat 内核冒烟 55 项 |
| parse_bad | 1 | `LEVEL_BROKEN`（s3 level 1→3 跳级）+ `SOURCE_LINE_MISMATCH`（source_line=99，全文 31 行） |
| parse_ok | 0 | 6 节 14 段回链全部通过，violations 空 |
| formula_bad | 1 | `EQ_NUMBER_GAP`（缺 (3)）+ `VAR_UNDEFINED`（sigma_0）+ `NUMERIC_MISMATCH`（a*x+b=65≠70，rel_err=0.0714） |
| formula_ok | 0 | 3 公式 10 变量 1 项代入验算（15*4+5=65）全过 |
| chart_bad | 1 | `POINT_OUT_OF_RANGE`（x=540 超出声明域 [480,520]） |
| chart_ok | 0 | 3 数据点 + 峰值声明 1280 MPa 回查通过 |
| translate_bad | 1 | 4 违例各 1：`NUMBER_LOST`（1280）/ `NEGATION_LOST`（did not）/ `REF_LOST`（Fig. 1）/ `QUALIFIER_LOST`（only when） |
| translate_ok | 0 | 8/8 句对齐，0 违例 |
| glossary_bad | 1 | `TERM_INCONSISTENT`（aging→时效处理/时效） |
| glossary_ok | 0 | 4 条术语覆盖率 100% |
| compare_bad | 1 | `FIELD_NO_PROVENANCE`（pC.tensile_strength 缺 source） |
| compare_ok | 0 | 3 论文 × 4 字段 = 12 格，来源逐字回查 12/12 通过 |
| align_bad | 1 | `VERDICT_INCONSISTENT`（pA/pB 条件全同却判 incomparable） |
| align_ok | 0 | 3 对判定齐全且一致 |
| conflict_bad | 1 | `CONFLICT_NO_ATTRIBUTION`（pA positive vs pB negative 双方无归因） |
| conflict_ok | 0 | 同组冲突对带 attribution 后通过 |
| repro_bad | 1 | `ITEM_NO_SOURCE`（箱式电阻炉无 source） |
| repro_ok | 0 | 3 材料 2 环境 4 参数（3 项 paper_explicit 回查命中）全过 |
| reprodiff_bad | 1 | `WITHIN_MISMATCH`（\|12.0-10.4\|=1.6>1.0 却标 true）+ `GRADE_INCONSISTENT`（2/3 应为 partial 却标 reproducible） |
| reprodiff_ok | 0 | 3 比较 2 within，grade=partial 与证据一致 |
| nanopub_bad | 1 | `COMPOUND_ASSERTION` + `CONDITION_DROPPED` + `EVIDENCE_NOT_IN_SOURCE` |
| nanopub_ok | 0 | 3 断言证据 ±3 行窗口逐字回查全过 |
| kgcheck_bad | 1 | `EVIDENCE_LOCATOR_INVALID`（9999 MPa 伪造引文）+ `EDGE_NO_EVIDENCE`（e4 空证据） |
| kgcheck_ok | 0 | 5 节点 4 边证据全部回查通过 |
| kgquery_bad | 1 | `RESULT_NOT_IN_GRAPH`（n99 不在图谱） |
| kgquery_ok | 0 | 结果 2 节点 1 边均在图谱内 |
| audit_ok | 0 | 五要点 5/5 带 evidence，5 个产物哈希全部一致 |
| audit_tampered | 1 | `ARTIFACT_HASH_MISMATCH` + `STATUS_DISHONEST`（篡改 sha256 必被捉） |
| gain_ok | 0 | 同输入公平对账：delta `clean_runs_pass` +11、`mutant_runs_intercepted` +13 |
| gain_bad | 1 | `GAIN_UNFAIR_COMPARISON`（输入哈希不一致拒算） |
| spec ×6 | 0 | extract/formulas/fields/assertions/graph/result 模板均为合法 JSON |

回归 bench：`python3 skills/paper-reader/bench/bench_run.py` 实测 **46/46 全过**
（17 命令各 ≥1 正向零误杀 + ≥1 变异必命中 + 6 项鲁棒性：随机字节/缺文件/坏 JSON
全部 exit 2 且无 traceback）。
