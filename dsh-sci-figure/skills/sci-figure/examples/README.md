# examples — 脱敏样例与复现说明

本目录配合仓库根下的 `samples/`（输入）与 `artifacts/`（产物）使用。
所有样例均为合成脱敏数据（虚构的 Control/Treated 剂量-响应实验），不含任何真实受试者数据。
下面每条命令都在当前环境真实跑过；括号内是实测退出码与摘要。文中所有命令以仓库根目录
`dsh-sci-figure/` 为工作目录。

```bash
FIG=skills/sci-figure/scripts/figkit.py
```

退出码约定：`0`=通过 / `1`=命中违例（见 `violations[]`）/ `2`=用法或环境错误。
stdout 恒为一个 JSON 信封（`status / violations / unchecked / metrics / next_actions / artifacts / sha256`）。

## 1. samples/ 每个输入是什么

| 文件 | 内容 | 喂给哪条命令 |
|-|-|-|
| `samples/figure.svg` | 手工写的合规矢量图：480×320，两条折线（Control `#1f77b4` / Treated `#d62728`），文字为真 `<text>`，带 `data-role`/`data-series` 锚点 | `check style`、`check vector`、`render`、`check consistency`、`export` |
| `samples/style.json` | 视觉规则：调色板 4 色 + 背景/文字色、字体族 `sans-serif`（字号 15/12）、描边 1.5/1.0/2.0 pt | `check style --config` |
| `samples/raw_replicates.csv` | 原始重复数据：2 组 × 3 个独立个体（S1–S3）× 2 次技术重复 = 12 行 | `stats --csv` |
| `samples/design.json` | 统计设计：列映射（group/subject/value）、`scale=linear`（算术均值口径）、`error_bar=sem` | `stats --design` |
| `samples/measurements.csv` | `series,x,y` 长表：两条 5 点折线，供从数据重绘矢量图 | `vector --csv`（需另配 meta，见 `examples/minimal.md`） |
| `samples/export.json` | 交付规格：TIFF 90×60 mm @600dpi、RGB、deflate、最小线宽 0.5 pt | `export --spec`、`preflight --spec` |

## 2. artifacts/ 产物如何复现（逐条真实命令）

> 说明：信封里记录的绝对路径是产出当时的环境路径，复现时以你本地路径为准；
> 命令是确定性的，同输入必得同图稿（TIFF/PNG 字节级一致），仅信封中的路径字符串不同。

```bash
# 00 引擎自检（75 项已知值守护；不过则不要继续任何任务）
python3 $FIG selftest > artifacts/00_selftest.json
# -> 退出 0，summary: "selftest 75/75 passed"

# 01 C1 视觉规则统一：figure.svg 是否守 style.json 的调色板/字体/字号/描边
python3 $FIG check style --config samples/style.json samples/figure.svg \
  > artifacts/01_check_style.json
# -> 退出 0，summary: "style: 1 个文件视觉规则统一"

# 02 C5 真矢量可编辑：文字是 <text>、无位图嵌入、有 data-* 锚点
python3 $FIG check vector samples/figure.svg > artifacts/02_check_vector.json
# -> 退出 0，metrics.editable: 3 texts, 5 primitives, 7 anchors, min_font 12.0

# 03 C4 统计重算：技术重复先聚合到独立个体，n=3（绝不是原始行数 12）
python3 $FIG stats --csv samples/raw_replicates.csv --design samples/design.json \
  --out artifacts/stats.json > artifacts/03_stats.json
# -> 退出 0；Control n=3 mean=3.1000 sem=0.5196；Treated n=3 mean=1.7333 sem=0.1740
#    n_check: raw_rows=12 -> independent_individuals 3/3；2 条警告即"已聚合"提示

# 04 确定性渲染 SVG -> PNG（写 pHYs 真实 dpi）
python3 $FIG render --in samples/figure.svg --out artifacts/figure.png \
  --dpi 300 --scale 2 > artifacts/04_render.json
# -> 退出 0，summary: "rendered 960x640 @ 300dpi"

# 05 SVG 与重导出 PNG 逐像素一致（修复后防"改了矢量忘导出"）
python3 $FIG check consistency samples/figure.svg artifacts/figure.png \
  > artifacts/05_check_consistency.json
# -> 退出 0，metrics.consistency.diff_ratio = 0.0

# 06 按期刊规格导出 TIFF；不合规即阻断，产物写出后立即自预检
python3 $FIG export --in samples/figure.svg --spec samples/export.json \
  --outdir artifacts > artifacts/06_export.json
# -> 退出 0，summary: "exported tiff; preflight all pass"
#    产物: artifacts/figure.tif + artifacts/figure.tiff.preflight.json

# 07 交付预检：对真实 TIFF 字节逐项实测（尺寸/dpi/压缩/边缘裁切…共 12 项）
python3 $FIG preflight --file artifacts/figure.tif --spec samples/export.json \
  > artifacts/07_preflight.json
# -> 退出 0，summary: "preflight tiff: all pass"（n_checks=12, failed_metrics=[]）

# 08 增益对照：同 case_id、同输入 sha256、同权限/model/budget 才允许算 delta
python3 $FIG gain --baseline /tmp/gb.json --skill /tmp/gs.json > artifacts/08_gain.json
# -> 退出 0，summary: "fair gain: 0 shared metric(s), preflight failed delta=-1"
#    （baseline 侧 preflight failed=1，skill 侧 failed=0，delta = 0-1 = -1）
```

`gb.json`/`gs.json` 是 result 骨架（`spec --name result` 可得模板），两侧只有
`preflight_summary` 不同（baseline `failed_metrics:["dpi"]`，skill `[]`），
`run`/`lineage`（case_id `demo-s01`、输入 sha256、permissions `fs`、
model `deepseek-chat`、budget `tok-1k`）必须完全一致，否则被
`GAIN_UNFAIR_COMPARISON` 拒算。

```bash
# 09 交付总闸：result.json 的声明 vs 产物真实 sha256 与 preflight 复算
python3 $FIG audit --result artifacts/result.json > artifacts/09_audit.json
# -> 退出 0，summary: "audit result.json: 2 artifact(s), 0 violation(s)"
```

`artifacts/result.json` 登记了 `figure.tif` 与 `figure.tiff.preflight.json`
两个产物及其 sha256、`preflight_summary`（all_pass=true）与 `run`/`lineage`。
`artifacts/09_audit_TAMPERED_detected.json` 是篡改演示：把 result.json 复制到
临时目录、改坏 `artifacts.file.sha256` 并把 `preflight_summary` 写成与真实
preflight 不符的值后重跑 audit：

```bash
python3 $FIG audit --result /tmp/result.tampered.json
# -> 退出 1，violations: ARTIFACT_HASH_MISMATCH + RESULT_PREFLIGHT_MISMATCH
#    + STATUS_DISHONEST（产物对不上却报 pass，状态不诚实必拦）
```

## 3. 最小跑通示例

见 [`minimal.md`](./minimal.md)：selftest → stats → vector → render → preflight 五步。

## 4. 回归 bench

```bash
python3 skills/sci-figure/bench/bench_run.py
```

59 项（19 命令全覆盖：每命令 ≥1 正向零误杀 + ≥1 变异必命中，夹具全部现场合成于临时目录）。
