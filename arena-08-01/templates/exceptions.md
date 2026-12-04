# 异常处置表（题面点名失败情形逐条覆盖）

检测命令：`python3 scripts/pdf_extract.py diagnose <case.pdf>`
（命中 `encrypted_pdf` / `no_text_layer` 时退出码 2；其余在 JSON findings 中列出。）

| # | 题面点名情形 | 识别信号（diagnose issue） | 具体动作 |
|---|---|---|---|
| 1 | 加密 PDF | trailer 中存在 `/Encrypt` 条目 → `encrypted_pdf` | status 置 `refused`（完全无法读）或 `unable`；limits 写明“PDF 加密，需解密版或密码”；不得猜测任何正文内容；标注人工接管位置（获取解密文件后重跑 bundle） |
| 2 | 无文字层扫描件 | 页面无文字绘制算子且存在图像 XObject → `no_text_layer`（附 pages 列表） | status 置 `partial`；受影响结构键留空并在 limits/unreported 声明；逐页列出不可读页码；环境有 tesseract 时可外接 OCR 后重跑流水线，否则绝不编造文字 |
| 3 | 图片型表格 | 纯图像页或表格区块无文字行 → `image_table_possible` | tables 留空并在 unreported 声明 `needs_ocr`；题注可读则只保留 caption+page；不臆造单元格数值 |
| 4 | 乱码字体 | 提取文本中 U+FFFD/控制字符占比 >1% → `garbled_font` | 乱码区间以 `[unreadable]` 标注；受影响页列入 limits；uncertainty 说明字体/CMap 问题；不硬猜字形 |
| 5 | 页码错乱 | 页脚数字序列非单调 → `page_number_disorder`；存在 `/PageLabels` → `page_labels_present` | 所有 evidence.page 统一使用物理页序；conflicts 记录印刷页码与物理页序的映射差异 |

通用原则：
- 材料缺失、无法判断、运行失败**分别**说明（unreported / uncertainty+limits / status+limits）。
- 任何降级都要保留可人工接管位置（哪个文件、哪一页、缺什么）。
- 异常不影响已可读部分的逐字证据要求：可读部分仍按 R1–R8 机检。
