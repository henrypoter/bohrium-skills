---
name: sci-figure
description: 可自我核对的科研绘图工作台。当需要把实验数据转成符合期刊规格的图表、从论文截图恢复数据并重绘、多轮修改已有图稿、或核对一张图「到底对不对」时使用。纯标准库引擎 figkit 对图稿做可复跑的机器判定（视觉规则统一、语义正确、修改边界、数据↔图稿一致、交付规格），并产出机器可核验的审计报告；脚本无法处理时给出人工接管路径，绝不编造测量值。
---

# sci-figure —— 可自我核对的科研绘图工作台

## 0. 什么时候用、什么时候不用

**用**：任何要交付的科研图稿——从数据出图、截图取数重绘、改标签/配色/箭头、按期刊规格导出，以及「这张图对吗」的核对。

**不用**：需要美观自由插画（BioRender 类示意图）、需要非确定性艺术效果、或输入不在下述能力边界内的图。

**核心立场**：图稿的正确性不是目检出来的，是机器**实测**出来的。本工作台一切 `measured` 数值都来自对真实文件字节/像素/数据的重算，没有实测的一律写 `unchecked` 并说明原因，**绝不编造**。你只负责读报告、做判断、在脚本失败时接管。

## 1. 能力地图（C1–C5 + 交付总闸）

| 能力 | 你要回答的问题 | 用哪条命令 |
|-|-|-|
| C1 视觉规则统一 | 系列图配色/字体/描边是否一致、指定素材是否用对 | `figkit.py check style` |
| C2 语义正确性 | 箭头方向/端点、文字是否逐字准确、语言版本、版面是否可读 | `check graph` / `check text` |
| C3 修改边界 | 保护区是否一像素没动、目标区是否真改、多轮修改是否继承 | `check diff` / `check chain` |
| C4 数据↔图稿一致 | 统计口径是否按规则、单位换算、坐标标定、比例尺、保真回填 | `stats` / `calibrate` / `check data` / `check fidelity` |
| C5 交付规格 | 是否真矢量可编辑、导出是否满足 dpi/尺寸/字体/线宽、报告是否真实 | `check vector` / `check consistency` / `render` / `vector` / `export` / `preflight` |
| 交付总闸 | 最终报告与实际产物是否一致、增益是否公平可比 | `audit` / `gain` |

每条命令的退出码：`0`=通过 / `1`=命中违例（见 `violations[]`）/ `2`=用法或环境错误（见 `metrics.error`）。**stdout 恒为一个 JSON 信封**，绝不会是 traceback。

## 2. 工作流（AI 优先、脚本辅助）

脚本是你的**加速器与测谎仪**，不是必经瓶颈。按四步走：

1. **明确判据**（你，不动手）：从用户要求中抽出本图要满足的硬条件（哪条调色板、语言版本、保持率基准、目标 dpi……），落到对应 `spec/*.json` 模板。`python3 figkit.py spec --name <kind>` 可打印模板。
2. **先跑脚本**（可复跑）：用对应命令实测。`figkit.py selftest` 先确认引擎本身健康。
3. **读报告做判断**（你）：`violations` 是证据，`unchecked` 是诚实空白，`next_actions` 是接管指引。**不要**把 `unchecked` 当成通过。
4. **失败接管**（你）：任何命令退出 2 或进入 `unchecked`，按 `next_actions` 改用人工路径（你直接读 SVG 文本、读数据、手工核对），并在交付的 `limits[]` 里诚实记录——部分交付远好于编造通过。

> 零分教训：把像素级工作全压在自制解码器上的 Skill 在真实隐藏案例上必然崩溃；AI 主导、脚本核验的同赛道提交拿到 100/93/89/77 分。本工作台按此设计。

## 3. 五类任务的命令序列

### 3.1 从数据出图（电池循环 / 生物重复 / 通用折线）
```bash
python3 figkit.py selftest                                  # 引擎健康
python3 figkit.py stats --csv raw.csv --design design.json --out stats.json
python3 figkit.py vector --csv data.csv --meta meta.json --out figure.svg
python3 figkit.py check data --csv data.csv --figure figure.svg --design design.json
python3 figkit.py render --in figure.svg --out figure.png --dpi 600 --scale 2
python3 figkit.py export --in figure.svg --spec export.json --outdir out/
python3 figkit.py preflight --file out/figure.tiff --spec export.json
```
核对 `stats` 的 `n` 是独立个体数（不是原始行数）；log 口径下均值应为几何均值、误差线不对称。

### 3.2 截图取数 + 可编辑重绘
```bash
python3 figkit.py calibrate --meta meta.json                 # 标定（linear/log/比例）
# 脚本可解码时自动取数；不可解码时按 next_actions 人工估读并写 data.csv
python3 figkit.py check fidelity --image shot.png --meta meta.json --csv data.csv
python3 figkit.py vector --csv data.csv --meta meta.json --out figure.svg
python3 figkit.py check vector figure.svg                   # 必须真矢量可编辑
```
`FIDELITY_LOW` 表示恢复数据偏离原图，需重标定或人工复核。

### 3.3 改已有图（标签/配色/箭头）
```bash
python3 figkit.py check text --glossary g.json --plan p.json --lang zh   # 改前定口径
# 你用 SVG 文本改图（SVG 是纯文本），脚本做边界核验
python3 figkit.py check diff --base before.png --result after.png --mask mask.json
python3 figkit.py check graph --spec graph.json figure.svg   # 关系图再加这条
python3 figkit.py check chain --result v3.png --base v2.png  # 多轮修改继承
```
`PROTECTED_REGION_DRIFT` = 改坏了不该动的；`EDIT_REGION_UNCHANGED` = 没改成。

### 3.4 按期刊规格导出
```bash
python3 figkit.py export --in figure.svg --spec export.json --outdir out/
python3 figkit.py preflight --file out/figure.tiff --spec export.json
python3 figkit.py preflight --file out/figure.pdf  --spec export.json
```
关键闸：`PIXEL_DPI_MISMATCH`（只改 dpi 标签没真实像素）、字体未嵌入、线宽不足、边缘裁切、矢量被栅格化。

### 3.5 交付前最后一道闸
```bash
python3 figkit.py audit --result result.json --case case.json
python3 figkit.py gain --baseline b.json --skill s.json      # 增益必须同输入同权限
```
`audit` 核对报告数字与产物哈希、状态诚实性（产物坏却报 pass 会被拦）；`gain` 在输入/权限不一致时拒算。

## 4. 判据 → 机检映射（简表）

| 图稿要求 | 拦截码 | 命令 |
|-|-|-|
| 颜色超调色板 | `PALETTE_COLOR_OUTSIDE` | check style |
| 箭头方向反/端点错/关系缺失/编造 | `EDGE_DIRECTION_REVERSED` 等 | check graph |
| 文字被删限定语/编造翻译/语言错 | `QUALIFIER_DROPPED` 等 | check text |
| 保护区被改 / 目标区没改 | `PROTECTED_REGION_DRIFT` / `EDIT_REGION_UNCHANGED` | check diff |
| n 虚报 / 几何冒充算术 | `N_MISMATCH` / `SCALE_SUBSTITUTION` | check data / stats |
| 恢复数据偏离原图 | `FIDELITY_LOW` | check fidelity |
| 位图冒充矢量 / 文字不可编辑 | `EMBEDDED_RASTER` / `TEXT_OUTLINED` | check vector |
| 只改 dpi 标签无真实像素 | `PIXEL_DPI_MISMATCH` | preflight |
| 报告数字与产物不符 / 未实测声称 | `STATUS_DISHONEST` / `CLAIM_WITHOUT_MEASUREMENT` | audit |
| 增益跨快照/异权限 | `GAIN_UNFAIR_COMPARISON` | gain |

## 5. 异常处置（脚本失败 ≠ 任务失败）

| 识别信号 | 原因 | 你的动作 | 交付状态 |
|-|-|-|-|
| 退出码 2 + `SVG_FEATURE_UNSUPPORTED` | 图稿用了子集外特性（贝塞尔/渐变/clip-path） | 按 `next_actions`：改用系统渲染器或人工核对，记 `limits` | partial |
| 退出码 2 + `IMAGE_FORMAT_UNSUPPORTED` / `JPEG_UNSUPPORTED` | 渐进式 JPEG / 隔行 PNG / 特殊位深 | 人工看图估读，照跑 `check fidelity`（它只依赖数据不依赖解码） | partial |
| `IMAGE_TOO_LARGE` | 声明尺寸超防护上限 | 先降采样再核，记 `limits` | partial |
| `PIXEL_SIZE_INVALID` / 单位不兼容 | 元数据单位异常 | 回原始来源确认单位，不猜 | partial |
| `SOURCE_CHANGED` / `CHAIN_HASH_MISMATCH` | 底图被换 / 哈希对不上 | 回到声明底图重新执行 | fail |
| 任何 `TOOL_INTERNAL_ERROR` | 引擎缺陷（应罕见） | 人工完成该步并在 limits 记录，把输入样例发回以便修复 | partial |

原则：**部分诚实交付 > 编造通过**。`limits[]` 里写清「哪一步脚本做不了、你用什么替代」。

## 6. 输入边界

- 图稿：SVG（子集）、PNG、基线 JPEG、TIFF、BMP、PDF、EPS。渐进式 JPEG / 隔行 PNG / 16-bit PNG 高字节降级等明确报 `unchecked`，由你接管。
- 数据：CSV（含 `series,x,y` 或设计 JSON 指定的列）、JSON 规格。
- 不处理：任意科研图修复（超出声明模板）、物相鉴定、自动生成新材料学结论、位图内容语义识别（OCR 由你完成）。
- 严禁：擅自修改实验曲线数据、把位图描边冒充矢量、把未实测的结果写成 `measured:true`。

## 7. 引擎自检

```bash
python3 figkit.py selftest        # 75 项已知值守护：PNG/TIFF 往返、t 分布分位、比例尺、单位换算
python3 figkit.py --list          # 全部命令
```
任何任务先跑 `selftest`；不过则不要继续，记录 `limits` 并走人工路径。

## 8. 目录约定

- `scripts/figkit.py`：CLI 入口（本文件所述命令）。
- `scripts/lib/`：共享内核（`img`/`vecdoc`/`stat`/`envelope` + 命令模块）。
- `templates/*.json`：`style / graph / design / export / result` 五套规格模板。
- `examples/`：可分享脱敏样例与最小跑通步骤。
- `bench/bench_run.py`：正向零误杀 + 变异必命中 + 鲁棒性回归。
