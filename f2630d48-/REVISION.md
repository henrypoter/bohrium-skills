# REVISION

## v1.0.0（2026-12-04）

- 从零构建任务专用 Skill（challenge-f2630d48 / G04 文字修正与中英双语排版）。
- `scripts/graphics_tool.py`：plan / verify / layout(--fix) / diff / schema / audit / gain 七道机检闸，纯 Python 3 标准库。
  - 替换文字逐字回中英对照表，`keep_language` 强制保持英文，对照表缺条目/缺语言阻断并提问，不自行翻译。
  - em 字宽实算换行/溢出，标签重叠、遮挡关键图形、字号失衡、越出画布硬拦截；`--fix` 缩字号重排+网格平移试修。
  - 纯标准库 PNG 解码（8-bit 非隔行，5 种滤波器）做非标签区像素保护对比，超阈值给 32×32 网格定位。
  - audit 闭环重算 final_text/artifact 哈希/layout 计数/像素比率；gain 仅同输入同权限才比较。
- `bench/bench_run.py`：34 项（正向零误杀+变异必命中），夹具全部临时合成（含纯标准库 PNG 编码），当前 34/34 全绿。
- 模板 4 件 + 最小示例 + docs/README + SUBMISSION。
