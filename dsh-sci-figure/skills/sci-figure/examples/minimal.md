# minimal — 最小 5 步跑通示例

目标：从原始数据到交付级图稿，5 条命令跑通 `figkit` 主链路。
以下每条命令都在当前环境真实执行过，引用数字为真实输出（复现环境路径不同不影响数值）。
工作目录：仓库根 `dsh-sci-figure/`（`samples/` 用相对路径引用）；临时产物放 `/tmp/fkmin/`。

```bash
FIG=skills/sci-figure/scripts/figkit.py
mkdir -p /tmp/fkmin
```

## 第 1 步：selftest —— 先确认引擎健康

```bash
python3 $FIG selftest
```

实测：退出码 0，`status=pass`，summary `selftest 75/75 passed`
（`metrics.selftest.total = {"pass": 75, "fail": 0}`）。
任何任务都先跑这条；不过则不要继续，按 `next_actions` 走人工路径。

## 第 2 步：stats —— 原始重复 → 独立重算统计

输入：`samples/raw_replicates.csv`（2 组 × 3 个体 × 2 技术重复 = 12 行）+
`samples/design.json`（linear 口径、SEM 误差线）。

```bash
python3 $FIG stats --csv samples/raw_replicates.csv \
  --design samples/design.json --out /tmp/fkmin/stats.json
```

实测：退出码 0。**n=3**（技术重复已聚合到独立个体，`n_check.raw_rows=12` →
`independent_individuals = {Control: 3, Treated: 3}`）：

| 组 | n | mean | sem |
|-|-|-|-|
| Control | 3 | 3.1000 | 0.5196 |
| Treated | 3 | 1.7333 | 0.1740 |

`warnings` 里 2 条提示即「原始 6 行 → n=3 独立个体」的聚合留痕——n 绝不是原始行数。

## 第 3 步：vector —— 从数据生成真矢量图

输入：`samples/measurements.csv`（`series,x,y` 两系列各 5 点）。meta 用模板改造：

```bash
python3 $FIG spec --name design --out /tmp/fkmin/meta.json
# 编辑 meta.json：x_axis {type:linear, name:dose, min:0, max:4}；
#                 y_axis {type:linear, name:response, min:0, max:3.5}；
#                 series = [Control #1f77b4 line, Treated #d62728 line]
python3 $FIG vector --csv samples/measurements.csv \
  --meta /tmp/fkmin/meta.json --out /tmp/fkmin/figure.svg
```

实测：退出码 0，summary `vector figure -> /tmp/fkmin/figure.svg (2 series, 17 texts)`；
`metrics.vector` 自证 `text_as_text=true`、`has_embedded_raster=false`、
`data_elements>0`（文字为可编辑 `<text>`、无位图嵌入、有 data-\* 锚点）。
产物 SVG 是纯文本，可直接手改后走 `check diff`/`check consistency` 核验。

## 第 4 步：render —— 确定性渲染 PNG

```bash
python3 $FIG render --in /tmp/fkmin/figure.svg \
  --out /tmp/fkmin/figure.png --dpi 300 --scale 2
```

实测：退出码 0，summary `rendered 1440x1080 @ 300dpi`
（720×540 用户单位 × scale 2，pHYs 写入真实 dpi：实测 `dpi_x=299.9994`）。

## 第 5 步：preflight —— 交付前逐字节实测

```bash
python3 $FIG preflight --file /tmp/fkmin/figure.png
```

实测：退出码 0，`edge_clipping` 通过——`preflight` 的 PNG 分支只对「某边出现
纯黑条带」判为裁切框（真边缘裁切信号），白底图稿的天然白边算正常背景，不误报。
纯白 40×40 PNG、白底 render 产物均退出 0；顶边 8 行纯黑条带则被命中
`EDGE_CLIPPING`（bench 中的黑白双向用例均固化）。

若业务上要求交付 TIFF，则先 `export` 出 TIFF 再 `preflight`（与 `artifacts/06`、`07` 一致）：

```bash
# export 规格：180×135 mm 正好匹配 720×540 (4:3) 画布，dpi 300
python3 $FIG export --in /tmp/fkmin/figure.svg \
  --spec /tmp/fkmin/export.json --outdir /tmp/fkmin/out
# -> 退出 0，summary: "exported tiff; preflight all pass"
python3 $FIG preflight --file /tmp/fkmin/out/figure.tif --spec /tmp/fkmin/export.json
# -> 退出 0，summary: "preflight tiff: all pass"（n_checks=12，all_pass=true）
```

`/tmp/fkmin/export.json`：

```json
{"file_name": "figure.tif", "format": "tiff", "width_mm": 180.0, "height_mm": 135.0,
 "dpi": 300, "color_mode": "RGB", "compression": "deflate", "embed_fonts": true,
 "min_line_width_pt": 0.5, "keep_vector": false, "transparency": "flatten",
 "tolerance": {"size_mm": 0.6, "dpi_ratio": 0.01, "line_width_pt": 0.05,
               "border_ratio": 0.002}}
```

> 仓库内同款全绿记录见 `artifacts/06_export.json` / `artifacts/07_preflight.json`
> （对 `samples/figure.svg` 按 `samples/export.json` 600dpi 导出，preflight 全过）。

## 读报告的通用规则

- `status=pass` + `violations=[]` 才是通过；`unchecked` 非空是**诚实空白**，不是通过。
- 任何命令退出 2：看 `metrics.error.code` 与 `next_actions` 人工接管，stdout 永远是 JSON 信封。
- 更多正向/变异用例：`python3 skills/sci-figure/bench/bench_run.py`（59 项全绿）。
