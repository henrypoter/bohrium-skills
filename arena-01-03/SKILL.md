---
name: sci-lit-translate-verifiable
description: 文献翻译（英→中）可核验工作流：把论文文本层切成带页码/段号的段落清单（跨页跨栏断段自动接续、重复页眉自动识别），从原文抽候选术语建术语表并全篇锁定唯一译名，逐段翻译后由纯标准库脚本机检四件事——段落不漏不重不错位（align）、同一术语在标题/摘要/正文/图注/结论译法统一（terms）、数字单位公式编号图表编号文献引用否定与限定条件全部保留（anchors）、逐字引文回原文且指标不可手抄（validate）。输出段落级双语对照 markdown + result.json（含同输入同权限 gain 对照字段）；术语表只写提示不执行、译名漂移、漏段、把不确定写成事实都会被判 FAIL。当任务要求翻译文献、出双语对照、保术语一致或核验译文质量时使用。
---

# 文献翻译可核验 Skill（阅读03｜文献翻译）

## 1. 用途与「做对」的机检定义
把一篇真实文献（或其明确段落区间）译成**段落级双语对照**，并让每条结论能回原文。题面四问全部转成脚本硬约束，`python3 bench/bench_run.py` 全绿即满足：

| 题面判据 | 机检命令 | 判定（FAIL 条件） |
|-|-|-|-|
| 术语稳：全篇同一译名，术语表被真正执行而非写在提示里 | `term_tool terms` | 原段出现登记术语而译文无登记译名 → `term_consistency`；术语表条目未填译名 → `terms_without_target` |
| 段落全：不漏、不重、不错位，段号一一对应 | `term_tool align` | map 缺段 → `align_missing`；段号重复 → `align_duplicate`；顺序乱 → `align_order`；段号不存在 → `align_extra`；图注未译 → `align_caption_missing` |
| 关系准：数字/单位/公式/图表/引用/否定与限定一致 | `term_tool anchors` | 逐项 `anchor_number` / `anchor_eqref` / `anchor_figtab` / `anchor_citation` / `anchor_negation` |
| 可核验：每段指回原文并说明译法依据；译不准要标注 | `validate_result verify` | 引文非原文逐字子串 → `evidence_verbatim_source`/`evidence_verbatim_quote`；缺页码段号 → `evidence_locate_para_page`；`uncertain` 无依据 → `align_uncertain_no_rationale` |
| 真算不编造 | `term_tool metrics` + `validate_result verify` | result.metrics 与机检复算不一致 → `metrics_recomputed_not_fabricated`；行数≠段数 → `bilingual_alignment_rows` |
| 状态诚实 | `validate_result verify` | 机检未过仍写 `success` → `status_honest` FAIL |
| 闭环跑通 | 七步命令链退出码全 0 | 任一步非 0 |

**适用**：`/input/case.json`、`/input/task.md` 与论文材料（文本层可读的 PDF/TXT/Markdown；PDF 先 `scripts/pdf_text.py`）。
**不适用**：无文字层的扫描件、公式/表格为纯图片、参考文献区不可解析——见 §5 异常处置表，**禁止凭领域知识补造原文内容**。

## 2. 输出契约（写入 /app/output）
- `result.json`：`case_id / status / inputs / bilingual[]（para_id,page,type,source_excerpt,translation,status,rationale）/ glossary / metrics / uncertainty / gaps / evidence / gain / change_records`，字段定义见 `schemas/result_contract.json`。
- `bilingual.md`：段落级双语对照，**由 `term_tool render` 从 translation_map 生成**（人工排版不算交付）。
- 中间件留 `/app/work`：`manifest.json / align.json / terms.json / anchors.json / metrics.json / validation.json / glossary.tsv / translation_map.json`。
- 段号约定：`P0001…` 按原文出现顺序，`page` 为首页码或 `3-4` 区间；跨页接续段带 `cross_page_joined_from:<原段号>` 标记，可回溯被合并的段。
- 未译标注规则：`translated / untranslated / uncertain / duplicate_review / skipped_heading / skipped_header_footer` 六态；`uncertain`、`skipped_heading` **必须写 rationale**，否则 align 直接 FAIL。

## 3. 预算纪律（硬约束：64 请求 / 900 s）
- 每案例模型请求 ≤14 次。**第 1 次落盘就产出合法 result.json 骨架**（未做项记 gap/uncertain），之后增量改善，任何时刻中断都有可评分产物。
- 一切比对与算术交给脚本，模型不数段号、不心算一致率、不手抄指标（`metrics` 子命令强制同源）。
- 逐段翻译按 manifest 顺序分批（每批 10–20 段）写入同一个 `translation_map.json`，术语表每批都重新读入，避免后半篇译名漂移。

## 4. 工作流（每条命令纯标准库、可直接执行）
脚本目录记为 `SKILL_DIR`（评测时形如 `/skills/weekly-skill/scripts`）。所有命令纯标准库、只读输入、写到指定 `--out`：

```bash
cd /app/work
# 0) PDF → 文本层（空文字层退出码 3 = 扫描件信号；乱码退出码 4）
python3 $SKILL_DIR/scripts/pdf_text.py /input/paper.pdf paper.txt --report pdf_report.json

# 1) 文本层 → 段落清单：段号/页码/类型/body-heading-caption/跨页接续/重复页眉/异常信号
python3 $SKILL_DIR/scripts/term_tool.py extract --source paper.txt --out manifest.json

# 2) 候选术语表（词组/连字符词/首字母缩略；子串去重，--stop-term 可排除刊名页眉）
python3 $SKILL_DIR/scripts/term_tool.py glossary --manifest manifest.json --out glossary_draft.tsv --min-freq 2
#    Agent 复核草稿：填 target（唯一译名）、删假术语、补漏术语（如 band gap），另存 glossary.tsv

# 3) Agent 逐段翻译 → translation_map.json（格式与依据见 examples/translation_map.json）

# 4) 三道机检（任一 FAIL：改译文或补 uncertain，重跑至 exit=0）
python3 $SKILL_DIR/scripts/term_tool.py align   --manifest manifest.json --translation-map translation_map.json --out align.json
python3 $SKILL_DIR/scripts/term_tool.py terms   --manifest manifest.json --translation-map translation_map.json --glossary glossary.tsv --out terms.json
python3 $SKILL_DIR/scripts/term_tool.py anchors --manifest manifest.json --translation-map translation_map.json --out anchors.json

# 5) 指标真算 → 同源组装 result.json → 闭环审计（10 项检查必须全过）
python3 $SKILL_DIR/scripts/term_tool.py metrics --align align.json --terms terms.json --anchors anchors.json --out metrics.json
python3 $SKILL_DIR/scripts/term_tool.py assemble --manifest manifest.json --translation-map translation_map.json \
    --glossary glossary.tsv --align align.json --terms terms.json --anchors anchors.json \
    --metrics metrics.json --case-id <case_id> --out /app/output/result.json
python3 $SKILL_DIR/scripts/validate_result.py verify --result /app/output/result.json --manifest manifest.json \
    --align align.json --terms terms.json --anchors anchors.json --out validation.json

# 6) 双语对照交付物（与机检数据同源）
python3 $SKILL_DIR/scripts/term_tool.py render --manifest manifest.json --translation-map translation_map.json --out /app/output/bilingual.md

# 7) 术语表沉淀复用（跨案例维护，避免每篇重查术语）
python3 $SKILL_DIR/scripts/glossary_bank.py merge --bank $SKILL_DIR/templates/glossary_bank.tsv --new glossary.tsv \
    --case <case_id> --out work/glossary_bank.next.tsv && python3 $SKILL_DIR/scripts/glossary_bank.py check \
    --bank work/glossary_bank.next.tsv --out work/glossary_bank.check.json
```

## 5. 异常处置表（逐条覆盖题面点名失败情形：识别信号 → 具体动作）
| 失败情形 | 识别信号（脚本给出，不靠感觉） | 具体动作（人工接管点） |
|-|-|-|-|
| 文字层缺失（图片型 PDF） | `pdf_text.py` 退出码 3、`report.empty_text_layer=true`；或 `manifest.anomalies.empty_text_layer=true`、`n_paragraphs=0` | 停止翻译，**不得编造**；`status=cannot_determine`，gaps 写「无文字层，需 OCR 或人工提供文本层」，列出页范围；若案例另有文本输入则改用该输入重跑 |
| 扫描件模糊 / 识别不确定 | `manifest.anomalies.garbled_suspect`（pdf_text 退出码 4）或 `replacement_char_count>0`、`low_text_yield=true` | 只译可逐字回查的段；坏段标 `uncertain` + rationale 指明「第 X 页字符替换符 N 处，疑 OCR 错字」，进 `review_list.md` 待人工核 |
| 公式/表格为图片 | `anchors` 报告 `eq_total=0` 但正文含「如图/式所示」线索，或 `manifest` 中该区间无 body 段；`type=caption` 有而表体无 | 公式/表体记 `gap`（图片内容不可读），保留其在段号与页码位置；题注仍照译；禁止凭记忆补公式 |
| 参考文献无法解析 | `anchors.summary.cit_total=0` 而正文出现 `[n]`/`et al.`；或引文条目区段 `status=uncertain` | 编号一律逐字保留原样（不译不重排）；解析失败的条目列 `review_list.md`，标「编号保留、著录未核」 |
| 原文残缺（断页/缺段） | `manifest.pages` 有页字符数骤降为 0，或段首句缺主语/段末无句末标点且非跨页接续 | 残缺段标 `untranslated`→改 `uncertain` 并写明缺失位置；`status=partial`，gaps 记页码区间 |
| 语言混杂 | `manifest.anomalies.language_mixed=true`（CJK 与拉丁字符同时大量出现）、`dominant_language` 给出主导语言 | 以主导语言为源语言重跑；混入的他语段（多为页眉/ affiliations）标 `skipped_header_footer` + 说明，不译不删 |
| 术语表未执行 / 译名漂移 | `terms.json` 出现 `term_consistency` miss 或 `terms_without_target` | 按 miss 清单逐段回填统一译名后重跑 terms，直至 100% 或该段标 uncertain |
| 跨页/跨栏错位 | `align` 报 `align_order`/`align_cross_page_untranslated`；`manifest.paragraphs[].cross_page=true` | 按 `cross_page_joined_from` 回查两段原位置再合并翻译；禁止自行调整段号顺序 |

## 6. gain 对照（使用增益，禁止自述代替实测）
- `result.gain.status` 初始 `baseline_not_provided`（平台未给同输入白板时**不填提升分**）。
- 拿到同案例基础 Agent 产物后，用 `templates/metrics_pair.json` 分别填两侧 `metrics`，强制同 `input_sha256/permissions/model`：
```bash
python3 $SKILL_DIR/scripts/term_tool.py gain --baseline work/metrics_base.json --skill work/metrics_skill.json --out work/gain.json
```
- 不一致即拒绝计算（防不同条件对比）；产出 `coverage_rate / term_consistency_rate / anchor_failures / manual_rechecks / runtime_seconds` 的 delta，回填 result 时把 `gain.status=computed` 并把 `--gain work/gain.json` 加进 validate 命令。
- 口径统一：两侧指标都必须是**同一套脚本**（align/terms/anchors）跑出来的，不用人工评分冒充。

## 7. 自检与收尾（不得带错交付）
1. `validation.json` 10/10 通过；2. `/app/output/bilingual.md` 行数 = `metrics.n_paragraphs`；3. 每个 `uncertainty` 有 `action`（人工接管位置明确）；4. 重复运行两次 `result.json` 指标一致（稳定性）；5. `python3 bench/bench_run.py` 全绿后才算完成。
详细方法、可复用性与限制见 `docs/README.md`。
