# 最小调用示例（示例输出，非正式案例结果）

> 本示例展示从原文到双语对照 + result.json 的完整链路；所有产物均由本目录脚本**真实运行**生成，仅作接口示意，不冒充正式测试案例结果。

## 1. 输入
- `examples/sample_extraction.txt`：一段 2 页合成论文文本（含标题、摘要、章节、跨页刊名页眉、图注、参考文献）。
- 正式案例时输入为 `/input/case.json`、`/input/task.md` 与实际论文文件（PDF 先用 `scripts/pdf_text.py` 抽文本层）。

## 2. 调用链（每条都是纯标准库命令）
```bash
# 0) 若为 PDF：抽文本层（文字层缺失退出码 3 = 扫描件信号，禁止编造）
python3 scripts/pdf_text.py paper.pdf work/paper.txt --report work/pdf_report.json

# 1) 文本层 -> 段落清单（段号/页码/跨页接续/重复页眉/异常信号）
python3 scripts/term_tool.py extract --source examples/sample_extraction.txt --out work/manifest.json

# 2) 候选术语表（Agent 逐条填 target 后即为锁定术语表）
python3 scripts/term_tool.py glossary --manifest work/manifest.json --out work/glossary_draft.tsv

# 3) Agent 按 manifest 逐段翻译，写 translation_map.json（格式见 examples/translation_map.json）
#    然后机检三道硬约束：
python3 scripts/term_tool.py align   --manifest work/manifest.json --translation-map work/translation_map.json --out work/align.json
python3 scripts/term_tool.py terms   --manifest work/manifest.json --translation-map work/translation_map.json --glossary work/glossary.tsv --out work/terms.json
python3 scripts/term_tool.py anchors --manifest work/manifest.json --translation-map work/translation_map.json --out work/anchors.json

# 4) 指标真算 + 同源组装 + 闭环审计
python3 scripts/term_tool.py metrics  --align work/align.json --terms work/terms.json --anchors work/anchors.json --out work/metrics.json
python3 scripts/term_tool.py assemble --manifest work/manifest.json --translation-map work/translation_map.json \
    --glossary work/glossary.tsv --align work/align.json --terms work/terms.json \
    --anchors work/anchors.json --metrics work/metrics.json --case-id <case_id> --out /app/output/result.json
python3 scripts/validate_result.py verify --result /app/output/result.json --manifest work/manifest.json \
    --align work/align.json --terms work/terms.json --anchors work/anchors.json --out work/validation.json

# 5) 双语对照交付物（与 translation_map 同源）
python3 scripts/term_tool.py render --manifest work/manifest.json --translation-map work/translation_map.json --out /app/output/bilingual.md
```

## 3. 示意输出（示例）
- `examples/glossary_draft_example.tsv`：第 2 步真实输出（候选术语，target 待填）。
- `examples/glossary.tsv`：人工填好译名后的锁定术语表（示例）。
- `examples/translation_map.json`：第 3 步逐段翻译结果（示例）。
- `examples/bilingual_example.md`：第 5 步双语对照（示例）。
- `examples/result_example.json`：第 4 步组装的 result.json（示例，`validate_result.py verify` 10/10 通过）。

本示例运行实测：align 覆盖率 100%（15/15），terms 术语一致率 100%（26/26），anchors 锚点失败 0（数字/单位 29、公式编号 1、图表编号 3、引用 3、否定限定 8 全保留）。
