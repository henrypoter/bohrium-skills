# SUBMISSION.md — 科研绘图｜S05 曲线图片的数据恢复与可编辑重绘（challenge-c429b75d）

## 好任务

本 Skill 面向"曲线图片的数据恢复与可编辑重绘"中**有配套坐标说明的可机检子任务**：历史研究资料只剩一张 PNG/JPG 曲线图片和 meta.json（坐标刻度、轴类型、轴名称、系列名称/颜色/图表类型），需要恢复可辨认的数据表并重绘成可编辑矢量图。

- 适用对象与场景：论文/报告中丢失源数据的二维折线图、竖棒图数字化与再编辑（改坐标轴、配色、字体）。
- 典型输入：PNG 或 JPG 曲线图片 + meta.json；横轴线性，纵轴线性/对数/按坐标框高度比例；系列数量、颜色、走势随案例变化。
- 期望产出：`data.csv`（表头固定 `series,x,y`）、`figure.svg`（文字可编辑、数据对象为真实矢量）、`result.json`。
- 明确不处理（题面能力边界）：任意自然照片、概念插画、复杂工程图纸的矢量化重建；无坐标说明时的"猜轴"（不 OCR 刻度文字，轴信息逐字取自 meta）；渐进式/算术编码 JPEG（诚实报 `JPEG_UNSUPPORTED`）；把估读结果冒充原始测量记录。
- 为什么值得做：该任务的失分点（系列没分清、对数轴/比例轴标定错、把位图嵌进 SVG 冒充矢量、文字转曲不可编辑、恢复数据与原图对不上）全部**可客观机检**，但通用 Agent 只靠"提示要小心"无法自证。把每条判据变成可执行闸——尤其是 `check-fidelity` 把恢复数据逐点回填像素做真算复核——能把"看起来像"变成"算出来对"。

## 好作品

入口 `SKILL.md`（含 name/description frontmatter）+ 单文件纯标准库工具 `scripts/digitize.py`（v1.0.0，八道命令）+ 模板 + 最小示例 + bench：

- `run`（平台约定 `digitize.py <图片> <meta.json> <输出目录>`）：纯标准库 PNG 解码（zlib+5 种滤波，1–16 bit）与**自带基线 JPEG 解码器**（DQT/DHT/SOF0/SOS/DRI，4:4:4/4:2:2/4:2:0/灰度，含重启间隔）→ 坐标框检测（meta `plot_area_px` 优先，否则深色框线自动检测）→ 线性/对数/高度比例三分支标定 → 按 meta 颜色最近邻分离系列 → 折线逐列取中位数、竖棒连续列分组 → 三件产物，并自动内跑三道机检写入 result.json；任何失败仍落盘 `status:"failed"/"partial"` 的诚实结果。
- `check-meta`：坐标说明完整性与合法性机检。
- `check-csv`：表头逐字 `series,x,y`、每个 meta 系列有数据行（未分清即 `SERIES_MISSING_IN_CSV`）、轴范围、对数正值、x 升序。
- `check-svg`：禁 `<image>`/base64 位图（`EMBEDDED_RASTER`）、轴名逐字 `<text>`（`AXIS_LABEL_MISSING`）、轴端点值出现在刻度（`AXIS_RANGE_MISMATCH`）、系列图元真实矢量且颜色与 meta 一致（±8）、图例含系列名文本。
- `check-fidelity`（创新点）：把 data.csv 逐点按标定逆映射回像素，核验落点邻域确为该系列颜色——标定与数据"真算不编造"，整体平移/缩放造假必被抓。
- `audit`：契约字段 + 输入/产物 SHA-256 + **重跑**三道机检与申报值对账（`REPORT_RESULT_MISMATCH` 禁止手改数字迎检）。
- `gain`：同 challenge + 同 input.snapshot 才比较（否则 `GAIN_UNFAIR_COMPARISON`），机算 `fidelity_ratio/series_recovered/points_total/editable_svg` delta 并给出 `measured_by` 计算命令。
- `mksample`：纯标准库合成 linear/log/ratio/bar 四型自测样例（PNG+meta+真值），解决提交包不能携带图片的限制。

判断规则与异常处置表（15 行，逐条对应题面点名失败情形：对数轴、高度比例轴、竖棒、系列分离、位图冒充矢量、文字转曲、图像损坏、渐进式 JPEG 等）见 SKILL.md 第 3 节。

## 好效果

只写实际做过的验证（本地合成材料，非平台成绩）：

1. **四型样例端到端全绿**：`mksample` 合成 linear（双系列折线）、log（对数纵轴）、ratio（高度比例纵轴）、bar（5 根竖棒）四个案例，`run` 全部 `status=ok`，`check-fidelity` 命中率均 ≥0.98（多数 1.0）。
2. **恢复精度真值比对（真算）**：linear 两系列 max|err| 0.20/100 量程（约 0.2%）；log 在对数空间 max err 0.004（0.13%）；ratio max err 0.0013（0.13%）；bar 棒高 max err 0.11/100。均远优于 2% 量程阈值。
3. **解码器正确性**：自带 PNG 解码与参考实现逐字节一致（640×480，0 字节差异）；自带基线 JPEG 解码对 4:4:4/灰度 RMSE≤0.05（maxdiff≤2），对 4:2:0 RMSE 1.8（差异集中在色度上采样边缘），4:2:0 JPEG 全管线保真率 1.0。渐进式 JPEG 正确报 `JPEG_UNSUPPORTED`。
4. **bench**：`python3 bench/bench_run.py` 32/32 全绿——正向 13 项零误杀（四案例+JPEG+audit+gain），变异 19 项必命中（表头/系列缺失/幽灵系列/超范围/对数非正/乱序/数据平移/位图嵌入/文字缺失/颜色偏离/图元缺失/图例缺失/SVG 损坏/meta 缺字段/PNG 截断/渐进式 JPEG/哈希造假/申报不实/跨输入比较）。
5. **仍会失败或有限制的情况**：系列颜色极相近时重叠像素可能互相污染（会记 uncertainty 警告）；曲线与框线/其他系列完全重叠区段按断点处理；不 OCR 图片文字，meta 与图片不一致时结果跟随 meta；超大 JPEG 纯标准库解码较慢；渐进式/算术编码 JPEG 不支持（诚实报错而非猜解）。
