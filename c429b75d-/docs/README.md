# README — 曲线图片的数据恢复与可编辑重绘（digitize.py）

任务：从只剩 PNG/JPG 的曲线图片 + 配套 `meta.json` 坐标说明中，恢复可辨认的数据（`data.csv`）并重绘为可编辑矢量图（`figure.svg`），另产出符合平台约定的 `result.json`。全部能力 **Python 3 标准库** 单文件实现（`scripts/digitize.py`），无第三方依赖。

## 调用方式

平台约定（三个位置参数等价于 `run` 子命令）：

```bash
python3 scripts/digitize.py <图片> <meta.json> <输出目录>
```

子命令一览（退出码 0=通过 / 1=违例或错误 / 2=用法错误；stdout 均为 JSON）：

| 命令 | 作用 |
|---|---|
| `run <图片> <meta.json> <输出目录>` | 全管线：解码→坐标框→标定→系列分离→提取→三件产物 |
| `check-meta <meta.json>` | 元数据完整性机检 |
| `check-csv <data.csv> <meta.json>` | 数据表机检（表头/系列分离/轴范围/对数正值/排序） |
| `check-svg <figure.svg> <meta.json>` | 可编辑性机检（禁位图/真实矢量/文字可编辑/颜色/图例/轴端点） |
| `check-fidelity <图片> <meta.json> <data.csv> [--tol 3] [--min 0.75]` | 像素回填保真机检（标定+数据的真算复核） |
| `audit <result.json>` | 交付契约 + SHA-256 + 申报数字实算对账 |
| `gain <baseline_result.json> <skill_result.json>` | 同输入同权限增益对照（机算 delta） |
| `mksample <输出目录> --case linear\|log\|ratio\|bar` | 合成自测样例（sample.png + meta.json + ground_truth.json） |

## 输入：meta.json 字段约定

```json
{
  "x_axis": {"type": "linear", "min": 0, "max": 10, "name": "time (s)"},
  "y_axis": {"type": "linear|log|ratio", "min": 0, "max": 100, "name": "signal (a.u.)"},
  "series": [{"name": "sample A", "color": "#d62728", "type": "line|bar"}],
  "plot_area_px": [60, 40, 600, 420]
}
```

- `x_axis` 按题面限定线性；`y_axis` 支持线性 / 对数 / 按坐标框高度比例（`ratio`，缺省 0–1）。
- `series[].color` 支持 `#rgb`、`#rrggbb` 与常见命名色；`type` 为 `line`（折线）或 `bar`（竖棒）。
- `plot_area_px` 可选：给出 `[x0,y0,x1,y1]` 像素坐标框时跳过自动检测（自动检测失败时的手工兜底）。

## 输出

- `data.csv`：表头固定 `series,x,y`；折线逐列一点（列中位数），竖棒每棒一点（中心 x、棒顶 y）。
- `figure.svg`：坐标框、刻度与轴名（`<text>` 可编辑）、数据图元（折线 `<polyline stroke=...>`、竖棒 `<rect fill=...>`，带 `data-series` 标记）、图例（色块+系列名文本）。绝不嵌入 `<image>`/base64 位图。
- `result.json`：`challenge/status/input(含 snapshot 哈希)/outputs(含产物 SHA-256)/calibration(坐标框与映射式)/series_report/checks(三道机检实算结果)/gain(fidelity_ratio、series_recovered、points_total、editable_svg、measured_by)/uncertainty/issues/run`。

## 错误码速查

`META_FIELD_MISSING / META_AXIS_TYPE_INVALID / META_COLOR_INVALID / META_SERIES_DUPLICATE / META_CORRUPT` ｜ `IMAGE_MISSING / IMAGE_CORRUPT / IMAGE_FORMAT_UNSUPPORTED / PNG_CORRUPT / PNG_UNSUPPORTED / JPEG_CORRUPT / JPEG_UNSUPPORTED / PLOT_BOX_NOT_FOUND` ｜ `CSV_HEADER_INVALID / CSV_ROW_INVALID / CSV_VALUE_NONNUMERIC / SERIES_UNKNOWN / SERIES_MISSING_IN_CSV / SERIES_TOO_SPARSE / X_OUT_OF_RANGE / Y_OUT_OF_RANGE / LOG_NONPOSITIVE / CSV_X_UNSORTED` ｜ `EMBEDDED_RASTER / SVG_CORRUPT / AXIS_LABEL_MISSING / AXIS_RANGE_MISMATCH / SERIES_MISSING_IN_SVG / SERIES_COLOR_MISMATCH / SERIES_LEGEND_MISSING` ｜ `FIDELITY_LOW` ｜ `CONTRACT_FIELD_MISSING / INPUT_HASH_MISMATCH / ARTIFACT_HASH_MISMATCH / REPORT_RESULT_MISMATCH / VERSION_FIELD_MISSING / GAIN_UNFAIR_COMPARISON`。

## 适用限制（诚实声明）

1. PNG：非隔行；灰度/调色板/RGB/RGBA；1/2/4/8/16 bit。JPEG：基线顺序 DCT（4:4:4/4:2:2/4:2:0/灰度，含重启间隔）；**渐进式与算术编码报 `JPEG_UNSUPPORTED`**。
2. 不 OCR 图片中的文字：轴名称、刻度值、系列名逐字取自 meta.json；图片文字模糊不影响本流程，但 meta 必须与图片一致。
3. 恢复是对图片的**估读**：精度约 ±2 px 对应数值；曲线与坐标框线或其他系列完全重叠的区段无法归属，按断点处理并记 `uncertainty`。
4. 系列颜色相近（RGB 距离<100）时重叠像素按最近色归类，可能互相污染，会记 `uncertainty` 警告。
5. 大图 JPEG 纯标准库解码较慢（约 1 万像素/毫秒量级），属预期行为。
