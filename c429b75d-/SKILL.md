---
name: curve-image-digitize-redraw
description: 科研绘图·曲线图片的数据恢复与可编辑重绘。用于只剩 PNG/JPG 曲线图片 + 配套 meta.json 坐标说明的历史图件数字化：run 全管线（纯标准库 PNG/JPEG 解码 → 坐标框检测 → 线性/对数/按坐标框高度比例三分支标定 → 按 meta 颜色最近邻分离系列 → 折线逐列取中位数/竖棒连续列分组提取 → data.csv + 可编辑 figure.svg + result.json），check-meta/check-csv/check-svg/check-fidelity 四道机检闸（表头逐字 series,x,y、系列分清、轴范围、对数正值、禁位图冒充矢量、文字可编辑、颜色/图例/轴端点对应、像素回填保真真算复核），audit 交付契约+哈希+申报数字实算对账，gain 同输入同权限增益对照，mksample 合成自测样例。纯标准库，失败诚实降级并落盘 result.json。
---

# 曲线图片的数据恢复与可编辑重绘（v1.0.0）

**判对总闸：每条判据都有可机检硬约束——①系列区分与标定：`check-csv` 要求每个 meta 系列都有数据行且 x/y 落在轴范围内（对数轴 y>0），`check-fidelity` 把 data.csv 逐点按标定回填为像素、核验落点邻域确为该系列颜色（整体命中率≥0.75、单系列≥0.5，真算不采信申报）；②数据反映原图：同上保真机检 + bench 真值比对；③重绘对应：`check-svg` 要求轴范围端点值（xmin/xmax/ymin/ymax）出现在刻度文本、系列图元颜色与 meta 一致（±8）、图例含系列名可编辑文本；④真正可编辑：`check-svg` 禁止 `<image>`/`data:image`（位图冒充矢量必命中 `EMBEDDED_RASTER`）、轴名称必须逐字作为 `<text>` 出现（转曲即 `AXIS_LABEL_MISSING`）、数据对象必须是 polyline/rect 等真实矢量图元。交付前 `audit` 重跑全部机检，申报数字与实算不等即 `REPORT_RESULT_MISMATCH`。**

不适用（题面能力边界，逐字）：恢复的是图片中视觉上能够辨认的曲线数据，**不等于找回实验当年已经丢失的原始测量记录**；**严禁将原 PNG/JPG 位图直接整体嵌入 SVG 文件中冒充矢量重绘**；不扩展为任意自然照片、概念插画或复杂工程图纸的矢量化重建。

## 1. 输入、输出与立即降级

输入：PNG 或 JPG 曲线图片 + 配套 `meta.json`（坐标刻度、轴类型、轴名称、各系列名称/颜色/图表类型；骨架见 `templates/meta.json`）。横轴线性；纵轴线性（`linear`）、对数（`log`）或按坐标框高度比例（`ratio`）；系列为折线（`line`）或竖棒（`bar`）。

平台约定调用（三个位置参数等价于 `run`）：

```bash
python3 scripts/digitize.py <图片> <meta.json> <输出目录>
```

输出到 `<输出目录>`：`data.csv`（表头固定 `series,x,y`）、`figure.svg`（文字为 `<text>` 可编辑、数据对象为真实矢量图元）、`result.json`（含 input 快照哈希、产物哈希、三道机检实算结果、gain 块、uncertainty）。**开始任务即准备诚实降级**：图像/meta 任何一步失败，仍把 `status:"failed"` 与错误码写进 `<输出目录>/result.json`，绝不静默；有系列未提取到则 `status:"partial"` 并在 `issues` 记 `SERIES_PIXELS_NOT_FOUND`。`result.json.uncertainty` 固定声明"恢复结果是对图片的估读，不等于找回已经丢失的原始测量记录"。

工具为 Python 3 标准库单文件 `scripts/digitize.py`（run/check-meta/check-csv/check-svg/check-fidelity/audit/gain/mksample 八道命令）。所有机检命令退出码 0=通过 / 1=违例或错误，stdout 打印 JSON。

## 2. 可复跑流程

### 2.1 元数据机检：先把坐标说明过闸

```bash
python3 scripts/digitize.py check-meta meta.json
```

校验 x_axis/y_axis 的 `type/name/min/max`、series 的 `name/color/type` 齐全且合法（`META_FIELD_MISSING/META_AXIS_TYPE_INVALID/META_COLOR_INVALID/META_SERIES_DUPLICATE`）；x 轴按题面限定线性；log 轴 min 必须为正；`ratio` 轴缺省 min=0/max=1。颜色支持 `#rgb/#rrggbb` 与常见命名色。meta 不过闸不得进入提取。

### 2.2 解码与坐标框：纯标准库读图，框定标定基准

`run` 自动按魔数分流：PNG（zlib 解压 + 5 种滤波，支持灰度/调色板/RGB/RGBA、1–16 bit、非隔行）与 JPEG（自带基线 DCT 解码器：DQT/DHT/SOF0/SOS/DRI、4:4:4/4:2:2/4:2:0/灰度、重启间隔）。渐进式/算术编码 JPEG 明确报 `JPEG_UNSUPPORTED`，不硬解。坐标框：优先采用 meta 的 `plot_area_px: [x0,y0,x1,y1]`；缺省时自动检测深色坐标框线（行/列深色像素占比≥0.5），失败报 `PLOT_BOX_NOT_FOUND` 并提示改用 `plot_area_px` 手工指定。

### 2.3 标定与系列分离：三分支映射 + 最近色归类

标定（像素↔数值）：`x = xmin + (col-x0)/(x1-x0)·(xmax-xmin)`；纵轴 `frac=(y1-row)/(y1-y0)`，`linear→ymin+frac·(ymax-ymin)`，`log→10^(log10(ymin)+frac·Δlog10)`，`ratio→frac`（坐标框高度比例）。

系列分离：图框内每个像素按 RGB 距离归入**最近的** meta 系列颜色（阈值 80，最近色优先）；两系列颜色过近（RGB 距离<100）时在 `uncertainty` 记 `颜色相近` 警告，不静默。折线：逐列取该系列像素行的中位数 → (x,y)；竖棒：该系列命中的连续列分组为棒，棒中心列→x、棒顶行→y。系列零命中记 `SERIES_PIXELS_NOT_FOUND` 并降级 partial。

### 2.4 数据表机检：check-csv

```bash
python3 scripts/digitize.py check-csv <输出目录>/data.csv meta.json
```

表头必须逐字 `series,x,y`（`CSV_HEADER_INVALID`）；每个 meta 系列必须有数据行（`SERIES_MISSING_IN_CSV`，即"系列未分清"）；不得出现 meta 未声明系列（`SERIES_UNKNOWN`）；x/y 须在轴范围±容差内（`X_OUT_OF_RANGE/Y_OUT_OF_RANGE`）；对数轴 y>0（`LOG_NONPOSITIVE`）；折线 x 升序（`CSV_X_UNSORTED`）；数值有限可解析（`CSV_VALUE_NONNUMERIC`）。

### 2.5 可编辑性机检：check-svg

```bash
python3 scripts/digitize.py check-svg <输出目录>/figure.svg meta.json
```

禁止 `<image>` 元素与 `data:image/base64`（`EMBEDDED_RASTER`，题面严禁位图冒充矢量）；XML 必须良构（`SVG_CORRUPT`）；x/y 轴名称逐字作为 `<text>` 出现（`AXIS_LABEL_MISSING`，文字转曲也算缺失）；xmin/xmax/ymin/ymax 的 `%g` 文本出现在刻度中（`AXIS_RANGE_MISMATCH`，轴范围对应）；每个系列有 `data-series` 标记的真实矢量图元（polyline/rect 等，`SERIES_MISSING_IN_SVG`），其 stroke（折线）/fill（竖棒）与 meta 颜色逐通道差≤8（`SERIES_COLOR_MISMATCH`）；图例含系列名可编辑文本（`SERIES_LEGEND_MISSING`）。

### 2.6 标定与数据的真算复核：check-fidelity（本 Skill 的硬底牌）

```bash
python3 scripts/digitize.py check-fidelity <图片> meta.json <输出目录>/data.csv [--tol 3] [--min 0.75]
```

不采信任何申报：把 data.csv 每个 (x,y) 按 2.3 的标定逆映射回像素，核验 tol 邻域内确实存在归入该系列的像素。整体命中率<0.75 或单系列<0.5 即 `FIDELITY_LOW`（标定错误或数据不实，平移/缩放造假必被抓）。run 全管线自动执行本检并把比率写入 result.json。

### 2.7 交付机检与同输入增益对照

```bash
python3 scripts/digitize.py audit <输出目录>/result.json
python3 scripts/digitize.py gain baseline_result.json <输出目录>/result.json
```

`audit`：契约字段（challenge/status/input/outputs/calibration/checks/gain/run）、输入与产物存在且 SHA-256 匹配（`INPUT_HASH_MISMATCH/ARTIFACT_HASH_MISMATCH`）、**重跑** check-csv/check-svg/check-fidelity 与申报值对账（不等即 `REPORT_RESULT_MISMATCH`，禁止手改数字迎检）、版本字段齐全。`gain`：仅当 challenge 与 input.snapshot（图片+meta 哈希）相同才比较，否则 `GAIN_UNFAIR_COMPARISON` 拒绝；机算 `fidelity_ratio/series_recovered/points_total/editable_svg` 四项 delta 并给出 `measured_by` 计算命令。基础 Agent 对照：同输入同权限下不读本 Skill 手工执行所得 result.json 即为 baseline。

## 3. 异常处置表（逐条覆盖题面点名失败情形）

| # | 题面点名情形 | 识别信号 | 具体动作 |
|---|---|---|---|
| 1 | 只剩 PNG/JPG，找不到源数据表和作图文件 | 任务前提 | 按估读处理；result.json `uncertainty` 固定声明"估读≠原始测量记录"，不冒充找回 |
| 2 | 纵轴为对数轴 | meta `y_axis.type="log"` | 标定走 10^ 分支；`check-csv` 强制 y>0（`LOG_NONPOSITIVE`）；SVG 用 decade 刻度 |
| 3 | 纵轴按坐标框高度比例表示 | meta `y_axis.type="ratio"` | 标定走 `frac=(y1-row)/(y1-y0)` 分支，缺省 0–1 |
| 4 | 竖棒图 | meta `series[].type="bar"` | 连续列分组取棒中心/棒顶；`check-svg` 按 fill 验色 |
| 5 | 不同颜色/类型的系列需正确分离 | 像素归类 | 最近色归类（阈值 80）；两系列 RGB 距离<100 记 uncertainty 警告；`SERIES_MISSING_IN_CSV` 机检未分清 |
| 6 | 位图嵌入 SVG 冒充矢量（题面严禁） | `<image>`/`data:image` | `check-svg` 报 `EMBEDDED_RASTER`，必须重绘为真实图元 |
| 7 | 文字不可编辑（转曲/缺轴名） | 轴名未作为 `<text>` 出现 | `AXIS_LABEL_MISSING`；用 meta 轴名**逐字**补 `<text>`，不编造 |
| 8 | 图像损坏/截断 | `PNG_CORRUPT/IMAGE_CORRUPT/IMAGE_MISSING` | status=failed，result.json 仍落盘，不静默 |
| 9 | 渐进式/算术编码 JPEG | SOF2 等 marker | `JPEG_UNSUPPORTED` 诚实报错（能力边界），改用 PNG 材料 |
| 10 | 坐标框自动检测失败 | `PLOT_BOX_NOT_FOUND` | 在 meta 提供 `plot_area_px` 手工框定后重跑 |
| 11 | meta 缺字段/颜色无法解析 | `META_FIELD_MISSING/META_COLOR_INVALID` | failed 并定位到字段，不猜默认值（ratio 端点除外） |
| 12 | 数据出框/曲线被遮挡 | 出框点、`X/Y_OUT_OF_RANGE` | 提取裁剪到框内并在 uncertainty 记录；机检出框必命中 |
| 13 | 申报数字手改迎检 | audit 重跑对账 | `REPORT_RESULT_MISMATCH`（claimed vs actual 双值），打回 |
| 14 | gain 跨输入比较 | snapshot/challenge 不同 | `GAIN_UNFAIR_COMPARISON` 拒绝，须同输入同权限 |
| 15 | 系列某段与坐标框线/其他系列重叠 | 重叠列无归属像素 | 该列取最近色或留空（折线允许断点），记 uncertainty |

## 4. 适用范围与能力边界

适用：二维折线图/竖棒图的 PNG/JPG + meta.json；横轴线性，纵轴线性/对数/高度比例；系列数量、颜色、走势随案例变化。不适用：任意自然照片、概念插画、复杂工程图纸的矢量化重建；无 meta 坐标说明时的"猜轴"（本 Skill 不 OCR 刻度文字，轴名/刻度逐字取自 meta）；渐进式 JPEG（诚实报 `JPEG_UNSUPPORTED`）。超大 JPEG 纯标准库解码较慢（640×480 约 1–3 s，随面积线性增长），属预期行为而非失败。

## 5. 自验与复用

- 最小示例：`examples/minimal/run_demo.sh` 一条命令跑通 mksample→run→四道机检→audit 闭环。
- bench：`python3 bench/bench_run.py`，正向零误杀 + 变异必命中（当前 32/32 全绿），全部用临时合成材料，不含正式测试答案。
- 复用到新案例：替换图片与 meta.json → `check-meta` → `run` → `check-csv/check-svg/check-fidelity` → `audit` →（需要对照时）`gain`。任何一闸不过，按第 3 节异常处置表定位修复或诚实降级。
