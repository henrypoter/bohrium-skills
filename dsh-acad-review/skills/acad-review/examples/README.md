# examples — samples ↔ artifacts 对照与复现

脱敏教学案例：稿件《药物P对肝功能影响的观察性队列研究》（`samples/ms.txt`）。
`artifacts/` 里每个文件都是**真实跑出来的**引擎输出，不是手写示例。
以下数字为本次实测（revkit 1.0.0，Python 3.12.4，2026-12-09）。

## 1. samples 里故意埋的变异（演示拦截能力）

| 埋点 | 位置 | 期望命中 |
|-|-|-|
| C2 主张写“导致”，来源 S2 预印本只说“相关” | ms.txt L9 / claims.json C2 | `verify` → OVERCLAIM |
| C3 引用的 S3 已撤稿 | registry.json S3.status=retracted | `provenance` → SOURCE_RETRACTED |
| S2 预印本 v1 与正式版 S2P v2 引文措辞不一致 | src/S2.txt vs src/S2P.txt | `align` → VERSION_MISMATCH（另 STALE_PREPRINT 进 unchecked） |
| 结果“相关”讨论“导致” | ms.txt L26（相关）→ L31（导致） | `logic` → CORRELATION_AS_CAUSATION |
| 25 例亚组 + 全称表述 | ms.txt L27、L32 | `logic` → OVERGENERALIZATION |
| “综上”结论跳跃 | ms.txt L34 | `logic` → LOGIC_LEAP |

其余输入（manifest/tables/power/claims_list/review/require）按规范构造，
用于演示**正向零误杀**：preflight/statcheck/power/claims/sevcheck/compliance 全部 exit 0。

## 2. samples ↔ artifacts 对照表（实测结果）

| # | artifacts 文件 | 复现命令（产品根目录，`$RK=python3 skills/acad-review/scripts/revkit.py`） | 实测 exit | 实测结果 |
|-|-|-|-|-|
| 00 | 00_selftest.json | `$RK selftest` | 0 | selftest 4/4 passed |
| 01 | 01_verify.json + 01_verify_report.json | `$RK verify --claims samples/claims.json --manuscript samples/ms.txt --sources samples/src --out artifacts/01_verify_report.json` | **1** | 3 claims：full_support=1 / partial=2；唯一违例 OVERCLAIM@C2 |
| 02 | 02_locate.json + 02_locate_report.json | `$RK locate --claims samples/claims.json --manuscript samples/ms.txt --sources samples/src --out artifacts/02_locate_report.json` | 0 | 3 条定位串全部生成且有效：C1 `MS:P1-L8 -> SRC:S1-P1-L3`，C2 `MS:P1-L9 -> SRC:S2-P1-L2`，C3 `MS:P1-L10 -> SRC:S3-P1-L2` |
| 03 | 03_provenance.json + 03_provenance_report.json | `$RK provenance --claims samples/claims.json --registry samples/registry.json --out artifacts/03_provenance_report.json` | **1** | SOURCE_RETRACTED@S3（必拦）；S2 预印本进 unchecked |
| 04 | 04_align.json + 04_align_report.json | `$RK align --claims samples/claims.json --registry samples/registry.json --out artifacts/04_align_report.json` | **1** | VERSION_MISMATCH@C2（quote 在 v1=True / v2=False）；STALE_PREPRINT 进 unchecked |
| 05 | 05_preflight.json + 05_preflight_report.json | `$RK preflight --manuscript samples/ms.txt --manifest samples/manifest.json --out artifacts/05_preflight_report.json` | 0 | 队列设计+对照/混杂声明+主要终点+3 变量+2 检验，0 违例 |
| 06 | 06_statcheck.json + 06_statcheck_report.json | `$RK statcheck --manuscript samples/ms.txt --tables samples/tables.json --out artifacts/06_statcheck_report.json` | 0 | 提取 n=2/p=1/mean=1/sd=1/t=1；表格比对 2 项一致；摘要/方法 n 均 120 |
| 07 | 07_power.json + 07_power_report.json | `$RK power --manuscript samples/ms.txt --spec samples/power.json --out artifacts/07_power_report.json` | 0 | 真算：d=0.6, α=0.05, power=0.8 → 每组 44、总 n≥88；报告 n=120；估算 100 vs 入组 120（dev=0.20，未越限） |
| 08 | 08_claims.json + 08_claims_report.json | `$RK claims --manuscript samples/ms.txt --claims samples/claims_list.json --out artifacts/08_claims_report.json` | 0 | 自动抽取 3 条主张，人工清单覆盖 3/3，限定词保留 |
| 09 | 09_logic.json + 09_logic_report.json | `$RK logic --manuscript samples/ms.txt --out artifacts/09_logic_report.json` | **1** | 3 个候选：CORRELATION_AS_CAUSATION@line 31、OVERGENERALIZATION@line 32、LOGIC_LEAP@line 34 |
| 10 | 10_sevcheck.json + 10_sevcheck_report.json | `$RK sevcheck --review samples/review.json --out artifacts/10_sevcheck_report.json` | 0 | 3 条意见分级匹配（major=2 / minor=1，无 INFLATED） |
| 11 | 11_compliance.json + 11_compliance_report.json | `$RK compliance --manuscript samples/ms.txt --require samples/require.json --out artifacts/11_compliance_report.json` | 0 | 署名/数据可用性/伦理(批准号)/利益冲突/重复发表 5 项齐全 |
| 12 | 12_coverage.json | `$RK coverage --result samples/result.json` | 0 | 六类全覆盖，coverage_rate=1.0 |
| 13 | 13_gate.json | `$RK gate --result samples/result.json` | 0 | findings 6 条全部带 locator |
| 14 | 14_audit.json | `$RK audit --result samples/result.json` | 0 | 五要点 5/5 带 evidence；11 个产物 SHA-256 全部匹配；status=blocked（有未决违例，诚实状态） |
| 14b | 14_audit_TAMPERED_detected.json | `$RK audit --result artifacts/result_TAMPERED.json` | **1** | 篡改检测：ARTIFACT_HASH_MISMATCH + STATUS_DISHONEST |
| 15 | 15_gain.json | `$RK gain --baseline samples/baseline_result.json --skill samples/result.json` | 0 | 同输入同权限五元签名对账通过；delta：coverage_rate +0.5、violations_open +6 |

`artifacts/result_TAMPERED.json` 由 `samples/result.json` 复制而来：status 改 `pass`、
artifacts.align.sha256 改 `0*64`，用于演示 audit 的哈希与诚实性拦截。

**说明**：01/03/04/09/14b 的 exit 1 是样例**故意埋的变异**被拦下的正常产物，
`violations[]` 里每条都带 code/target/locator，可回查原文。

## 3. 一键复跑

```bash
cd dsh-acad-review
RK="python3 skills/acad-review/scripts/revkit.py"
$RK selftest
$RK verify --claims samples/claims.json --manuscript samples/ms.txt --sources samples/src
$RK logic --manuscript samples/ms.txt
$RK audit --result samples/result.json
python3 skills/acad-review/bench/bench_run.py   # 回归：实测 PASS 44/44
```

## 4. bench 回归

`skills/acad-review/bench/bench_run.py`：17 个命令各 ≥1 正向零误杀 + ≥1 变异必命中，
外加随机字节/缺文件/坏 JSON 鲁棒性用例（exit 2 且 stderr 无 Traceback）。
全部夹具 tempfile 现造，不依赖本目录 samples。本次实测 **PASS 44/44**。
