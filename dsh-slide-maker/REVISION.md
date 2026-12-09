# REVISION —— slide-maker v1.0.0 构建与变更记录

## v1.0.0（2026-12-09）产品化构建

**目标**：从 12 月赛 slides 赛道 3 道题的参赛提交，重构为符合 DSH 规范的可分发学术演示稿核对工作台插件。

### 架构

- 单一 CLI 引擎 `skills/slide-maker/scripts/deckkit.py`（12 命令），统一 JSON 信封与退出码语义，全程无 traceback。
- 共享内核 `scripts/lib/`：`envelope`/`stat` 复用自产品族；`contentkit`（叙事/密度/引用/备注/迭代）、`layoutkit`（模板/批量/图表适配）、`deliver`（audit/gain/spec/selftest）。
- DSH bundle：`index.js` + `tool.js` 双行解耦。

### 与参赛版本的差异

1. 3 份提交分散的工具 → 去重合并为单一 CLI（12 命令）。
2. 剥离题面专用性，改成 `templates/*.json` 通用模板 + `spec` 打印；密度阈值参数化。
3. 统一 audit 为五要点演示稿闸（叙事骨架完整/密度受控/证据保留/版本可比/版面一致）。
4. 备注查重改双向判定（Jaccard + difflib ratio 取 max）；图尺寸非法改硬拦截。

### 构建期记录

- bench 46/46 一次通过，未发现引擎级真实 bug。
- 调度器小瑕疵（产品族共用）：`gain --out` 被接受但静默忽略；audit 的 `--out` 已存在时不覆盖。记入限制。
- 参考实现缺陷（子代理发现，本产品已规避）：paper2slides 备注相似度单向覆盖漏检、ref_grounded 跨类误配风险、evidence_tool 科学计数 token 静默跳过、deck_tool `_dev` 零尺寸静默当不变形、`_clone_footer` 残留旧页码、lint 溢出兜底盒偏大、`_render` 页数兜底正则不可靠。

### 验证

- `deckkit.py selftest`：4 项冒烟 + stat 内核 55 项。
- `bench/bench_run.py`：46 项（12 命令 × 正向零误杀 + 变异必命中 + 鲁棒性）。
- 样例闭环：`samples/`（光催化制氢论文转 PPT 案例）→ `artifacts/`（变异版 12 类缺陷注入全命中 + 干净版零误杀），audit 0 违例、篡改反例 2 码必中。
- DSH 插件：index.js/tool.js `node --check` 通过，cordis.patch.yml 两行注入。

### 样例关键数字（真实复跑）

干净版 8 页 9 命令全 pass；变异版命中 ROLE_MISSING / DENSITY_OVERLOAD / WORD_OVERFLOW（157>120）/ REF_NOT_IN_PAPER（Fig. 9）/ REDRAW_NO_BASIS / NOTES_DUPLICATE_SLIDE（相似度 1.0）/ CHANGELOG_MISSING / ROLLBACK_BROKEN / LAYOUT_UNKNOWN / FONT_SIZE_OUT_OF_SCALE / PLACEHOLDER_OVERFLOW（70>60）/ PAGE_NUMBER_GAP / ASPECT_DISTORTED（偏差 0.50）/ FIG_NUM_MISMATCH×2；gain delta violations_total −7。

### 限制

见 README.md 限制节：核对 deck JSON 不解析 .pptx；主观项 unchecked 级；不渲染不评价美感。
