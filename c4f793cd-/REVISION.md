# 修订说明（v1.0.0，2026-12-04，从零构建）

新题（challenge-c4f793cd），无历史提交。按五维评分构建计划落地：

- **实际效果（40）**：题面四条判据全部机检化。样本汇总/配对 → `POINT_COUNT/POINT_MISSING/POINT_VALUE/POINT_EXTRA/PAIRLINK_*`；均值与误差线按规则 → `CENTER/ERRORBAR/STATS_MISMATCH`（bench 内第二套独立复算交叉验证算术均值、几何均值、SD/SEM/CI95）；图与图注一致 → caption 必备句逐字核对 + `n = <n> (<组名>)` 正则 + 口径词互斥检查；完整可见 → plot-area 越界扫描 + 产物齐全性 + PNG 4500×3000/pHYs=600dpi + artifact 真实 SHA-256。全链路闭环：`make_plot.py <raw.csv> <design.json> <输出目录>` 一条命令产出题面要求的 figure.svg / figure.png(600dpi) / caption.txt / result.json（外加 stats.json 中间层）。
- **使用增益（25）**：`check_output.py gain` 命令：同 case_id + 同输入 SHA-256 集才允许比较（`GAIN_UNFAIR_COMPARISON`），机算 gain 数值字段差值并输出可并入 result.json.gain 的 `result_gain_block`（含 measured_by）；未实测字段保持 null。
- **创新增益（15）**：题目难点能力均变为可执行命令——对数口径全链路（log10 聚合→几何均值→不对称误差线回原单位）独立复算核对；配对整体剔除与连线图级核验；SVG 元素截断/遗漏几何扫描；caption-图-数据五方逐字对账；纯标准库 600dpi PNG 软件光栅化（内置字体，无第三方依赖）。
- **可靠体验（10）**：异常处置表 12 行逐条对应题面点名失败情形（技术重复当独立样本、配对处理不当、误差线含义不清、图注矛盾、元素遗漏/截断、对数非正值、坏单元格、未知设计字段、空组、文件损坏、缺列、手改产物），均有识别信号、具体动作与 error_code，且每条都有 bench 变异用例。
- **生态贡献（10）**：SKILL.md（name+description frontmatter）、templates/（design 模板 + caption 契约）、examples/minimal/（最小示例）、bench/bench_run.py、docs/README.md、SUBMISSION.md。

## Bench 证据（本地合成数据，不是平台成绩）

```text
python3 bench/bench_run.py
total 48/48（正向 20 项零误杀 + 变异 28 项必命中）
```

未提交、未 push；提交包内无二进制/图片文件（figure.png 由运行时生成）。
