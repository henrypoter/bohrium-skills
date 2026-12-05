# figkit 引擎接口契约（v1.0）

产品：`sci-figure` —— 可自我核对的科研绘图工作台（DSH 插件）。
引擎：`skills/sci-figure/scripts/figkit.py`，**纯 Python 3 标准库**（argparse/json/math/os/re/sys/zlib/struct/hashlib/base64/statistics/datetime/csv/io/copy），零第三方依赖、零网络。

## 全局铁律（来自 12 月赛 4 道 0 分题的教训）

1. **绝不 traceback**：`main()` 外层 `try/except BaseException`，异常转成 JSON 错误对象。任何子命令、任何破损输入都不得抛栈。
2. **stdout 恒为单个 JSON 对象**（`--text` 时可为人类可读文本，但仍不得抛栈）。
3. **退出码**：`0`=通过 / `1`=检查命中违例 / `2`=用法或输入不可恢复（环境缺依赖也算 2）。
4. **诚实降级**：无法解析/不适用的一律写入 `unchecked[]` 并注明原因，**绝不编造数值**。缺字段 → `null` + `reason`。
5. **AI 优先**：脚本产出 `next_actions`（给 AI 的接管指令）。脚本失败不是任务终点。
6. **禁止形式检查冒充实测**：任何 `measured:true` 字段必须来自真实文件字节重算；未实测一律 `null`。

## 统一返回信封

```json
{
  "tool": "figkit", "command": "check style", "version": "1.0.0",
  "status": "pass | violation | error",
  "summary": "一句话结论",
  "metrics": { "...命令专属实测指标..." },
  "violations": [ {"code":"PALETTE_COLOR_OUTSIDE","target":"fig2.svg#rect12","expected":"...","actual":"...","locator":"line 42"} ],
  "unchecked": [ {"item":"font_embedded","reason":"not applicable to TIFF"} ],
  "next_actions": ["AI 接管的具体下一步"],
  "artifacts": ["/abs/path/out.svg"],
  "sha256": {"/abs/path/out.svg": "..."}
}
```

`status=violation` → exit 1；`status=error` → exit 2；其余 exit 0。

## 子命令清单

### A. 一致性核验族

- `check style --config style.json FIG.svg ...`
  系列图视觉规则统一：调色板封闭性（含 style 属性内、`#rgb`/8 位 hex/`rgb()` 归一化、`none`/`currentColor` 白名单）、字体族、字号集合、描边宽度；同对象跨图一致性。→ 对应 q1
- `check graph --spec graph.json`
  关系图语义+版面：gold 节点/边逐条核对（方向反、端点错、缺失、编造、kind 不符、删节点/改标签）；实算重叠、边-边交叉、边穿越无关节点、标签遮挡、越出画布、朝向/纵横比。→ 对应 q2
- `check diff --base a.png --result b.png [--region x y w h] [--expect-color #RRGGBB] [--mask mask.json]`
  局部修改保护：保护区零漂移、编辑区真改、目标色真算、尺寸一致、改动超阈值时报错并给 32×32 网格定位。→ 对应 q3、q4
- `check text --glossary g.json --plan p.json [--layout l.json]`
  双语标签：替换文字逐字回对照表（防删限定语/编造翻译）、语言版本合规、单位/科学计数法 lint；版面实算换行/溢出/重叠/字号过小/越界。→ 对应 q4

### B. 数据↔图稿对账族

- `stats --csv raw.csv --design design.json`
  生物重复统计：技术重复在分析尺度聚合、配对个体整体剔除、线性=算术均值 / log10=几何均值、SD/SEM/CI95(t 表)、有效 n。输出 `stats.json` 同源数据。→ 对应 q8
- `calibrate --meta meta.json --pixels pts.json` / `calibrate --inverse`
  像素↔数据坐标标定：线性轴、log 轴、按坐标框高度比例三分支；比例尺 length_px = round(物理长度 / 像素尺寸)。→ 对应 q7、q9
- `check data --csv data.csv --figure figure.svg --config cfg.json`
  图表-数据对账：从 CSV 独立重算指标（工步分类/Ah→mAh/保持率基准/库仑效率/通道显示范围一致性），与 SVG `data-*` 锚点及 result.json metrics 逐字段比对。→ 对应 q6、q7、q8
- `check fidelity --image img.(png|jpg) --meta meta.json --csv data.csv`
  数字化保真：把恢复的数据点回填到像素坐标，命中率低于阈值 → `FIDELITY_LOW`。图片不可解码时诚实返回 `unchecked`+接管指令，不崩。→ 对应 q9

### C. 生成与导出族

- `render --in figure.svg --out figure.png [--scale N] [--dpi N]`
  确定性 SVG→PNG 光栅化（内置 5×7 点阵字体，`data-*` 锚点）；PNG 编码器输出 pHYs 真实 dpi。
- `export --in figure.svg --spec export.json --outdir DIR`
  按技术要求导出 TIFF/PDF/EPS；写出不合规即阻断（字体未嵌入、栅格化、线宽不足、越界）。→ 对应 q10
- `vector --in figure.png --meta meta.json --out figure.svg`（或 `--csv data.csv`）
  从数据生成真矢量图稿：文字为 `<text>`、曲线为矢量图元、轴端点刻度、图例；禁止位图嵌入。→ 对应 q9

### D. 交付与增益族

- `preflight --file art.(tif|pdf|eps) --spec export.json`
  逐字节实测：TIFF IFD 解析（尺寸/dpi/压缩/颜色模式/边缘裁切带）、PDF（对象流+FlateDecode+CTM 状态机：字体嵌入、矢量保留、透明度、越界、EOF）、EPS（gsave/translate 状态机：线宽、ASCII hex）。`dpi` 标签必须有真实像素支撑，否则 `PIXEL_DPI_MISMATCH`。→ 对应 q10
- `audit --result result.json [--case c.json] [--bind ...]`
  交付总闸：契约字段齐全、产物真实存在且 SHA-256 匹配、声称数字与重算值对账、状态诚实（产物坏却报 pass → 拦截）、未实测声称外部验证 → `CLAIM_WITHOUT_MEASUREMENT`。
- `gain --baseline a.json --skill b.json`
  同输入同权限对照：`input_sha256`/`case_id`/`permissions`/`model`/`budget` 不一致 → `GAIN_UNFAIR_COMPARISON` 拒算；一致才输出 delta + `measured_by` 命令。
- `selftest`
  已知值守护：PNG 编解码往返、JPEG 基线解码、t 分布已知分位、几何变换往返、Cohen-Sutherland 裁剪。

## 共享内核（单一实现，禁止各命令重复造轮子）

| 模块 | 内容 | 来源（12 月赛已验证代码） |
|-|-|-|
| `img/png_codec` | PNG 编解码（filter 0–4，8/16 位，灰度/RGB/RGBA，截断/炸弹防护） | `dec-graphics-q3/scripts/pnglite.py`、`dec-graphics-q5/scripts/svgmini.py` |
| `img/jpeg_decode` | 基线 JPEG（DQT/DHT/SOF0/SOS/DRI，4:4:4/4:2:2/4:2:0/灰度），渐进式诚实拒绝 | `dec-graphics-q9/scripts/digitize.py` |
| `img/tiff` | TIFF IFD 逐字节读写 + 位图页解析 | `dec-graphics-q7/make_figure.py`、`dec-graphics-q10/scripts/preflight_tool.py` |
| `img/raster` | SVG 子集光栅化 + 5×7 字体 + 线段裁剪 | `dec-graphics-q5/scripts/svgmini.py` |
| `geo/vec` | 点/线/多边形/贝塞尔几何、重叠、交叉、包含、CTM 复合 | `dec-graphics-q2/scripts/graph_tool.py`、`dec-graphics-q10` |
| `stat/core` | 聚合/均值/SD/SEM/CI95/kappa、log10 尺度统计 | `dec-graphics-q8/scripts/stats_core.py`、`dec-plugins-q2/scripts/collab_tool.py` |
| `doc/svg` | SVG 解析与 `data-*` 锚点、文本可编辑性判定 | `dec-graphics-q1/q2/q5` |
| `deliver` | result.json 契约、SHA-256 绑定、gain 公平闸 | 各题 `audit`/`gain` 实现 |

## 复用与署名

引擎为 12 月赛自研代码的产品化重构，需在 README 与 `REVISION.md` 注明：来源=本人参赛提交（各题 attempt 见 `competition-p5/plan.json`），改进=统一 CLI、合并重复内核、AI 优先降级、去题面专用性。
