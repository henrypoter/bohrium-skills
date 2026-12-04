# 最小调用示例（示例性质，非正式案例结果）

本示例说明接口与完整流程。输入 PDF 由 bench 现场生成
（`python3 bench/bench_run.py` 会在 `bench/tmp/paper.pdf` 生成同一篇两页
双栏合成论文，含标题/作者/摘要/章节/公式/图表题注/参考文献/页眉），
Skill 不携带任何预写正式答案。

## 输入

- `bench/tmp/paper.pdf`：程序生成的最小科研 PDF（第 1 页单栏、第 2 页双栏、两页页眉相同）。
- 问题示例：*"What gap and critical field slope are reported?"*

## 调用方式

```bash
# 1. 提取 + 结构 + 诊断（一次产出）
python3 scripts/pdf_extract.py bundle bench/tmp/paper.pdf /app/work
# 2. 机检（R1–R8，退出码 0 = 全过）
python3 scripts/check_result.py --result /app/output/result.json \
    --source /app/work/fulltext.txt --case-id <CASE_ID>
# 3. 增益对照（白板发布后）
python3 scripts/gain_report.py --baseline baseline_result.json \
    --skill /app/output/result.json --source /app/work/fulltext.txt --out /app/work/gain.json
```

## 示意输出

见 `sample_result.example.json`（**示例输出，已用 `example_only: true` 标明，
不冒充正式案例结果**）。要点：

- `document.sections` 按章节层级列出（1 Introduction / 2 Methods / References）；
- 第 2 页双栏内容按左栏→右栏顺序进入 fulltext（不串栏）；
- 两页相同页眉 `Journal of Tests 12 (2024)` 被识别为 header_footer 并从正文剔除；
- 答案中 `3.2`、`2`、`0.1` 均可逐字回原文；`gain` 块含 baseline/skill/gain/compute_command。
