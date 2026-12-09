# examples — slide-maker 脱敏样例 ↔ 真实产物对照

案例：一篇"Pt/Cd₀.₈Zn₀.₂S 光催化水分解制氢"论文（脱敏编造文本）转 8 页答辩 PPT，
经 deckkit 引擎 12 命令全链路核对。**所有数字均来自真实运行**（2026-12-09，
Python 3.12.4，deckkit 1.0.0），先跑后写，可原样复现。

工作目录约定：以下命令均在产品根目录 `dsh-slide-maker/` 下执行，
`DK=skills/slide-maker/scripts/deckkit.py`。

## 1. samples/ 输入清单（全部 UTF-8）

| 文件 | 内容 | 用途 |
|-|-|-|
| `samples/paper.txt` | 脱敏论文文本（摘要/引言/方法/结果/讨论/参考文献），含 `Fig. 1`、`Fig. 2`、`Table 1`、`式(1)` | storyline/figref 的 `--paper` 回查底本 |
| `samples/deck_ok.json` | 干净版 8 页 deck：problem/background/method/evidence×2/conclusion/support/other 角色齐；每页 ≤7 bullets（实测分布 2–5）；词数 ≤120；`Fig. 1`/`Fig. 2`/`Table 1`/`式(1)` 引用均带 locator+unit；备注不复述页面；页码 1–8 连续；fonts.title 32–36、body 18（在阶梯内）；Fig. 1/Fig. 2 均 `aspect_lock=true` 等比缩放 | 全部核对命令的正向输入 |
| `samples/deck_bad.json` | 变异版 8 页：注入 12 类缺陷（见 §2 右列） | 全部核对命令的必命中输入 |
| `samples/theme.json` | 3 版式（title/content/section）、字号阶梯 title 28–44 / body 14–24、4 色色板、标题上限 60、页脚必需 | `template --theme` |
| `samples/versions.json` | 变异版 3 版本：v2 缺 changelog、v3 rollback_to=9 不存在 | `iterate` 必命中输入 |
| `samples/versions_ok.json` | 干净版 3 版本：changelog/单调/回退/diff 齐全 | `iterate` 正向输入 |
| `samples/result.json` | 交付闸输入：五要点各带 evidence 指针，artifacts 用相对路径 `../artifacts/` 并登记真实 sha256 | `audit --result`、`gain --skill` |
| `samples/baseline.json` | 与 result.json 同 case_id/同输入哈希/同 run 签名、violations_total=7 的基线 | `gain --baseline` |

## 2. samples ↔ artifacts 对照表（真实运行结果）

变异版退出码 1、干净版退出码 0，均如实保留在 `artifacts/_run_log.txt`；
每次运行存信封（`*_envelope.json`，stdout 原文）与报告（`*_report.json`，`--out` 落盘）。

| # | 命令 | 变异输入 → 命中（exit 1） | 干净输入 → 结果（exit 0） | 产物文件前缀 |
|-|-|-|-|-|
| 00 | selftest | — | pass，`selftest 4/4 passed`（stat 内核 55 项已知值 + 3 项集成冒烟） | `artifacts/00_selftest_*` |
| 01 | storyline | `deck_bad.json` → **ROLE_MISSING**（缺 conclusion 角色） | `deck_ok.json` → pass，0 违例 | `artifacts/01_storyline_{bad,ok}_*` |
| 02 | density | `deck_bad.json` → **DENSITY_OVERLOAD**（b1 页 9 bullets/65 词）+ **WORD_OVERFLOW**（b3 页 6 bullets/157 词，阈值 120） | `deck_ok.json` → pass，0 违例 | `artifacts/02_density_{bad,ok}_*` |
| 03 | figref | `deck_bad.json` → **REF_NOT_IN_PAPER**（引用论文不存在的 Fig. 9）+ **REDRAW_NO_BASIS**（Fig. 1 redrawn 无 basis） | `deck_ok.json` → pass，0 违例（4 条引用逐字回查到论文） | `artifacts/03_figref_{bad,ok}_*` |
| 04 | notes | `deck_bad.json` → **NOTES_DUPLICATE_SLIDE**（b6 备注逐字复制页面） | `deck_ok.json` → pass，0 违例 | `artifacts/04_notes_{bad,ok}_*` |
| 05 | iterate | `versions.json` → **CHANGELOG_MISSING**（v2）+ **ROLLBACK_BROKEN**（v3 → 9） | `versions_ok.json` → pass，0 违例 | `artifacts/05_iterate_{bad,ok}_*` |
| 06 | template | `deck_bad.json` + `theme.json` → **LAYOUT_UNKNOWN**（b2 版式 matrix）+ **FONT_SIZE_OUT_OF_SCALE**（b5 body=99pt）+ **PLACEHOLDER_OVERFLOW**（b7 标题 70 字 > 60） | `deck_ok.json` → pass，0 违例 | `artifacts/06_template_{bad,ok}_*` |
| 07 | batch | `deck_bad.json` → **PAGE_NUMBER_GAP**（页码 1–6,8,9，缺 7） | `deck_ok.json` → pass，页码 1–8 连续 | `artifacts/07_batch_{bad,ok}_*` |
| 08 | figfit | `deck_bad.json` → **ASPECT_DISTORTED**（Fig. 1 偏差 0.50 > 0.05，未锁比例）+ **FIG_NUM_MISMATCH** ×2（正文引用未声明的 Fig. 9 / Fig. 5） | `deck_ok.json` → pass，0 违例 | `artifacts/08_figfit_{bad,ok}_*` |
| 09 | audit | 篡改夹具（报告追加 1 字节、result 仍登记原哈希且 status=pass）→ **ARTIFACT_HASH_MISMATCH** + **STATUS_DISHONEST** | `result.json` → pass（5 产物哈希全对、五要点 evidence 齐） | `artifacts/09_audit_*`、`artifacts/09_audit_TAMPERED_detected/` |
| 10 | gain | — | `baseline.json` vs `result.json` 同输入公平对账 → pass，delta：violations_total **−7**、slides_checked 0 | `artifacts/10_gain_*` |

复现（变异/干净成对，以 storyline 为例，其余命令换名即可）：

```bash
DK=skills/slide-maker/scripts/deckkit.py
python3 $DK selftest
python3 $DK storyline --deck samples/deck_bad.json --paper samples/paper.txt \
    --out artifacts/01_storyline_bad_report.json   # exit 1
python3 $DK storyline --deck samples/deck_ok.json  --paper samples/paper.txt \
    --out artifacts/01_storyline_ok_report.json    # exit 0
python3 $DK iterate --versions samples/versions.json    --out artifacts/05_iterate_bad_report.json
python3 $DK iterate --versions samples/versions_ok.json --out artifacts/05_iterate_ok_report.json
python3 $DK template --deck samples/deck_ok.json --theme samples/theme.json \
    --out artifacts/06_template_ok_report.json
python3 $DK audit  --result samples/result.json --out artifacts/09_audit_report.json
python3 $DK audit  --result artifacts/09_audit_TAMPERED_detected/tampered_result.json   # exit 1
python3 $DK gain   --baseline samples/baseline.json --skill samples/result.json
```

篡改探测夹具的造法（`artifacts/09_audit_TAMPERED_detected/`）：

```bash
cp artifacts/01_storyline_ok_report.json artifacts/09_audit_TAMPERED_detected/storyline_report.json
printf ' ' >> artifacts/09_audit_TAMPERED_detected/storyline_report.json   # 改 1 字节
# tampered_result.json 中 artifacts.storyline.sha256 仍登记篡改前哈希，status=pass
python3 $DK audit --result artifacts/09_audit_TAMPERED_detected/tampered_result.json
# → exit 1，ARTIFACT_HASH_MISMATCH + STATUS_DISHONEST
```

注意：`samples/result.json` 的 artifacts 哈希与 `artifacts/0*_ok_report.json`
一一对应，**重跑 `--out` 重新生成报告后需同步重算 sha256 写回 result.json**
（报告内含输入文件哈希与报告自身绑定，字节会变）。

## 3. bench 回归（黑盒）

```bash
python3 skills/slide-maker/bench/bench_run.py
```

实测 **PASS 46/46**，exit 0。46 项 = 12 命令 × (1 正向零误杀 + 1 变异必命中)
+ 10 命令 × (缺文件 + 坏 JSON → exit 2 无 traceback) + spec 4 模板正向
+ spec 未知模板名 + selftest 冒烟断言（4/4 且冒烟数 >0）。
夹具全部在 tempfile 内现造，不依赖 samples/；引擎只经 subprocess 调用。

12 命令覆盖：storyline / density / figref / notes / iterate / template /
batch / figfit / audit / gain / spec / selftest —— 每个均有正向、变异、
（有输入项的）鲁棒性三类断言，断言内容为退出码 + status +
必中码 ⊆ violations（正向要求 violations 为空）+ stderr 无 Traceback。
