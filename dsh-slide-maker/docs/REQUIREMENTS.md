# 3 道 slides 赛题判据 → 产品能力与命令映射

产品 `slide-maker` 的需求基线。左列是赛题原文判据（12 月赛 Period 5 slides 赛道），右列是产品化后的可执行命令。赛题的题面专用性已剥离。

| 赛题 | 原题 | 题面判据 | 产品能力 | 引擎命令 |
|-|-|-|:-:|-|
| q1 | 论文转学术 PPT | 论文主线提取：问题/做法/证据/结论叙事骨架，区分主结论与支撑细节 | D1 | `storyline` |
| q1 | | 页结构与信息分层：单页主张、要点数量与层级、信息密度控制 | D1 | `density` |
| q1 | | 图表引用与证据保留：编号/单位/图注/来源位置，防张冠李戴 | D2 | `figref` |
| q1 | | 讲解备注：与页面对应但不重复页面文字、过渡说明 | D2 | `notes` |
| q2 | 学术 PPT 生成与编辑 | 演示稿迭代：版本可比对、改动记录、可回退 | D2 | `iterate` |
| q2 | | 模板约束：版式/占位符/字号层级/配色/页脚 | D3 | `template` |
| q3 | 模板与格式适配 | 批量一致性：页码/标题位置/字号阶梯整册统一 | D3 | `batch` |
| q3 | | 图表适配：等比缩放、编号与正文引用统一 | D3 | `figfit` |
| 横切 | | 五要点交付报告 / 使用增益 | 横切 | `audit` / `gain` |

## 五要点（audit 契约）

`result.metrics.five_points` 必须逐项声明并带 `evidence` 指针：
storyline_complete（storyline_report.json）/ density_controlled（density_report.json）/ evidence_retained（figref_report.json）/ version_comparable（iterate_report.json）/ layout_consistent（batch_report.json）。

## 复用来源与署名

- `envelope`/`stat`：复用自产品族（改 TOOL 名）。
- `contentkit`：dec-slides-q1 paper2slides.py（squash/bigrams/ref_grounded/密度阈值思路）+ q2 deck_tool.py/evidence_tool.py（locator 留痕结构）。
- `layoutkit`：dec-slides-q2 deck_tool.py（页脚页码模式、宽高比偏差公式）+ q3 判据（无脚本，按判据实现）。
- `deliver`：产品族框架改写。

## 构建期观察（bench/子代理记录）

1. 未发现引擎级真实 bug（bench 46/46 一次通过）。
2. 调度器小瑕疵（产品族共用，记入限制）：`gain --out` 被接受但静默忽略，gain 信封只在 stdout。
3. 参考实现中发现但未引入本产品的缺陷（仅记录）：paper2slides 备注相似度方向偏宽（单向覆盖率）、ref_grounded 跨类误配风险、evidence_tool 科学计数 token 静默跳过、deck_tool `_dev` 静默吞错（零尺寸当不变形）、`_clone_footer` 残留旧页码、lint 溢出兜底盒偏大、`_render` 页数兜底正则在对象流 PDF 不可靠。
