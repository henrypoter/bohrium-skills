# 证据可追溯比较表（人工阅读版模板；机检版为 compare_table.json）

| 条目ID | 来源 | 指标 | 数值 | 单位 | 逐字引文 | 定位（文件:行） | 小节/字段 | 来源SHA256 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| c1 | paper_a.txt | accuracy | 78.9 | % | "\| Ours-1B \| 1000 \| 78.9 \|" | paper_a.txt:8 | Results / Accuracy (%) | <64位哈希> |

填写规则：
1. 每行必须能由 `python3 scripts/cite_tool.py verify compare_table.json` 全部通过后才誊入本表。
2. 逐字引文照抄原文，含标点与表格竖线；禁止改写、翻译、四舍五入。
3. 单位若只在表头（如 `Accuracy (%)`），定位字段填表头名；extract 会机检单位在上下文块内。
4. 换一份材料时先跑 `locate` 重新定位，再更新本表，禁止沿用旧行号。
