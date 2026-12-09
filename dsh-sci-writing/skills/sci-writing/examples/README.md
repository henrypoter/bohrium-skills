# examples — 脱敏案例与全链路真实产物

案例：一段关于 **Pt/CeO₂ 催化剂对加氢反应产率影响** 的论文片段的改写保真核对。
全部素材为脱敏构造（无真实文献/数据），所有报告均为对 `writekit.py` 的真实运行结果。

- 输入：`../../../samples/`（以下简称 `samples/`）
- 真实产物：`../../../artifacts/`（以下简称 `artifacts/`，19 个命令信封 + 12 份数据报告）
- 回归台：`../bench/bench_run.py`（独立夹具，不依赖 samples）

## 1. samples ↔ artifacts 对照表

复现方式：`cd samples/`，`W=../skills/sci-writing/scripts/writekit.py`，`A=../artifacts`，逐条执行下表命令。
退出码约定：0=通过 / 1=命中违例 / 2=用法或环境错误。**标 ⚠ 的行为故意埋入的变异，exit 1 是预期拦截，不是测试失败。**

| # | 命令（在 samples/ 下执行） | 主要输入 | 产物 | 实测退出码与结果 |
|---|---|---|---|---|
| 00 | `python3 $W selftest` | — | `00_selftest_envelope.json` | exit 0，selftest **4/4** |
| 01 ⚠ | `python3 $W fidelity --source src.txt --rewrite rw.txt --evidence --out $A/fidelity_report.json` | src.txt, rw.txt | `01_fidelity_envelope.json` + fidelity_report.json | exit 1，**NUMBER_DRIFT×2、NEGATION_FLIP×1、STRENGTH_DRIFT×1**（pairs=7） |
| 02 | 同上但 `--rewrite rw_clean.txt --out $A/fidelity_clean_report.json` | src.txt, rw_clean.txt | `02_fidelity_clean_envelope.json` + fidelity_clean_report.json | exit 0，violations=0，unchecked=0（**零误杀**） |
| 03 | `python3 $W claims --manuscript ms.txt --facts facts.json --out $A/claims_report.json` | ms.txt, facts.json | `03_claims_envelope.json` + claims_report.json | exit 0，facts=3，drift/ungrounded/untraceable 全 0 |
| 04 | `python3 $W citeaudit --manuscript ms.txt --bibliography refs.json --out $A/cite_report.json` | ms.txt, refs.json | `04_citeaudit_envelope.json` + cite_report.json | exit 0，orphan=0，**unused=1（key=3，BIB_UNUSED 记 unchecked，不拦截）** |
| 05 ⚠ | `python3 $W quote --rewrite rw.txt --materials mats/ --out $A/quote_report.json` | rw.txt, mats/ | `05_quote_envelope.json` + quote_report.json | exit 1，quotes=2，verbatim=1，**altered=1（QUOTE_ALTERED@L5）** |
| 06 | `python3 $W scope --original src.txt --edited rw.txt --rules rules.json --out $A/scope_report.json` | src.txt, rw.txt, rules.json | `06_scope_envelope.json` + scope_report.json | exit 0，锁定段/保护模式/授权范围全过（改动均在授权行 1–5） |
| 07 | `python3 $W structure --manuscript ms.txt --out $A/structure_report.json` | ms.txt | `07_structure_envelope.json` + structure_report.json | exit 0，headings=5，missing=0，顺序正常 |
| 08 ⚠ | `python3 $W context --manuscript ms.txt --candidates cand.json --out $A/context_report.json` | ms.txt, cand.json | `08_context_envelope.json` | exit 1，**FUNCTIONAL_MISJUDGED×1（C3@L13，阴性结果句被误判 redundant）** |
| 09 ⚠ | `python3 $W defense --manuscript ms.txt --protect protect.json --out $A/defense_report.json` | ms.txt, protect.json | `09_defense_envelope.json` | exit 1，**MULTI_HEDGE×1+VAGUE_HEDGE×1@L16（真冗余句）**；unchecked=3 为豁免记录（25℃ 功能句/阴性结果句/保护模式句，均未误伤） |
| 10 ⚠ | `python3 $W boundary --manuscript ms.txt --edits edits.json --out $A/boundary_report.json` | ms.txt, edits.json | `10_boundary_envelope.json` | exit 1，**BOUNDARY_HIT×1（E2@L9 删除功能句）**；E1 合理改写不拦 |
| 11 ⚠ | `python3 $W texlint --source main.tex --project . --out $A/texlint_report.json` | main.tex | `11_texlint_envelope.json` + texlint_report.json | exit 1，**ENV_UNBALANCED×2 + MATH_DELIMITER_MISMATCH×1** |
| 12 | `python3 $W texlint --source clean.tex --out $A/texlint_clean_report.json` | clean.tex | `12_texlint_clean_envelope.json` + texlint_clean_report.json | exit 0，violations=0 |
| 13 ⚠ | `python3 $W texdiag --log compile.log --source main.tex --out $A/texdiag_report.json` | compile.log, main.tex | `13_texdiag_envelope.json` + texdiag_report.json | exit 1，**首错=Undefined control sequence @ l.42（./main.tex，源码行=\includegraphics），errors_total=4，级联 3 条被抑制** |
| 14 ⚠ | `python3 $W texenv --source main.tex --out $A/texenv_report.json` | main.tex | `14_texenv_envelope.json` + texenv_report.json | exit 1，**PACKAGE_MISSING×1（\includegraphics 未引 graphicx @42）** |
| 15 ⚠ | `python3 $W terms --manuscript ms.txt --termlib terms.json --out $A/terms_report.json` | ms.txt, terms.json | `15_terms_envelope.json` + terms_report.json | exit 1，**TERM_INCONSISTENT×1（"强化学习" 对应 reinforcement learning / enhanced learning 两种 en，entries [0,1]）** |
| 16 | `python3 $W audit --result result.json` | result.json + artifacts 哈希 | `16_audit_envelope.json` | exit 0，五要点带 evidence，artifacts_checked=5，哈希全对 |
| 16T ⚠ | `python3 $W audit --result result_tampered.json` | 篡改 1 个 sha256 的反例 | `16_audit_TAMPERED_detected_envelope.json` | exit 1，**ARTIFACT_HASH_MISMATCH + STATUS_DISHONEST（report pass 但产物哈希对不上）** |
| 17 | `python3 $W gain --baseline baseline.json --skill result.json` | baseline.json, result.json | `17_gain_envelope.json` | exit 0，同输入同权限签名一致，**delta：score +0.32、n_checks_passed +6** |

> 注：08/09/10 无独立 `*_report.json` 数据文件——context/defense/boundary 三个命令**忽略 `--out`，不落盘**（见 §4 已知问题），其完整结果以 stdout 捕获的信封为准，result.json 的 evidence 也指向信封文件。

## 2. 故意埋入的变异清单（教学反例）

| 输入文件 | 埋点 | 被谁拦截 |
|---|---|---|
| rw.txt L2 | 数字漂移 12.5%→15.2% | fidelity：NUMBER_DRIFT×2（新增 15.2 + 丢失 12.5） |
| rw.txt L3 | 否定丢失"未观察到"→"观察到了" | fidelity：NEGATION_FLIP |
| rw.txt L4 | 强度升级"提示"→"证明" | fidelity：STRENGTH_DRIFT |
| rw.txt L5 | 引文改 1 字（活化→催化）且未用方括号声明 | quote：QUOTE_ALTERED |
| cand.json C3 | 把阴性结果句误判为 redundant | context：FUNCTIONAL_MISJUDGED |
| edits.json E2 | 建议删除 25℃ 条件限定功能句 | boundary：BOUNDARY_HIT |
| ms.txt L16 | 真冗余句"可能在某种意义上或许有一定影响" | defense：MULTI_HEDGE+VAGUE_HEDGE |
| refs.json key=3 | 文献从未被正文引用 | citeaudit：BIB_UNUSED（unchecked，不拦） |
| main.tex L21 | `\begin{itemize}` 无 `\end` | texlint：ENV_UNBALANCED×2（根源 1 处，连带 document 未闭合报告 1 处） |
| main.tex L50 | `$` 奇数个（行内数学未闭合） | texlint：MATH_DELIMITER_MISMATCH（定位到最后一个 `$` @57） |
| main.tex L42 | `\includegraphics` 未 `\usepackage{graphicx}` | texenv：PACKAGE_MISSING |
| compile.log | 首个真实错误 Undefined control sequence @l.42 + 3 条级联 | texdiag：COMPILE_ERROR，级联 3 条标记 cascade |
| terms.json entries 0/1 | 同 zh"强化学习"两个 en | terms：TERM_INCONSISTENT |
| result_tampered.json | artifacts.fidelity.sha256 改为全 0，status 仍报 pass | audit：ARTIFACT_HASH_MISMATCH+STATUS_DISHONEST |

非变异的正向样：rw_clean.txt（只改善表达不动事实）、clean.tex、ms.txt 的事实与引用部分、rules.json 覆盖下的 rw.txt 改动、result.json/baseline.json 的同输入增益。

## 3. 一键复现

```bash
cd samples/
W=../skills/sci-writing/scripts/writekit.py
A=../artifacts
python3 $W selftest
python3 $W fidelity --source src.txt --rewrite rw.txt --evidence --out $A/fidelity_report.json
python3 $W fidelity --source src.txt --rewrite rw_clean.txt --evidence --out $A/fidelity_clean_report.json
python3 $W claims --manuscript ms.txt --facts facts.json --out $A/claims_report.json
python3 $W citeaudit --manuscript ms.txt --bibliography refs.json --out $A/cite_report.json
python3 $W quote --rewrite rw.txt --materials mats/ --out $A/quote_report.json
python3 $W scope --original src.txt --edited rw.txt --rules rules.json --out $A/scope_report.json
python3 $W structure --manuscript ms.txt --out $A/structure_report.json
python3 $W context --manuscript ms.txt --candidates cand.json
python3 $W defense --manuscript ms.txt --protect protect.json
python3 $W boundary --manuscript ms.txt --edits edits.json
python3 $W texlint --source main.tex --project . --out $A/texlint_report.json
python3 $W texlint --source clean.tex --out $A/texlint_clean_report.json
python3 $W texdiag --log compile.log --source main.tex --out $A/texdiag_report.json
python3 $W texenv --source main.tex --out $A/texenv_report.json
python3 $W terms --manuscript ms.txt --termlib terms.json --out $A/terms_report.json
python3 $W audit --result result.json
python3 $W audit --result result_tampered.json
python3 $W gain --baseline baseline.json --skill result.json
```

注意：重跑 fidelitykit/texkit 的 `--out` 会重写报告文件，其 SHA-256 若变化需同步更新 `samples/result.json`
（当前报告内容为确定性输出，同一引擎版本下逐字节一致；本目录哈希由 audit 16 实测通过）。

## 4. 已知问题（引擎实测发现，未改引擎）

1. **stylekit 三命令 `context` / `defense` / `boundary` 忽略 `--out`**：不落盘报告文件，与 SKILL.md §3.3 示例命令不符；
   stdout 信封正常，本目录以捕获信封作为产物（08/09/10），result.json evidence 同样指向信封。
2. `structure` 标题启发式：以"结果/方法"等词开头、长度 ≤60 字的**正文句**会被误判为章节标题并触发
   ORDER_ANOMALY（unchecked，不拦截）。样例已将 L15 改为"上述结果提示…"规避；建议人工复核 unchecked。
3. `texlint` 对 1 处缺失 `\end` 报 2 条 ENV_UNBALANCED（失配 + 外层 document 未闭合），属级联报告而非两次独立错误。

## 5. 回归台实测

`python3 ../bench/bench_run.py`（任意工作目录可跑）：**PASS 52/52，exit 0**。
覆盖 17 命令的正向零误杀 + 变异必命中 + 鲁棒性（随机字节/缺文件/坏 JSON → exit 2，无 traceback）。
