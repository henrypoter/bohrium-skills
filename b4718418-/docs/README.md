# 荧光显微组图与比例尺 Skill 包（challenge-b4718418）

纯 Python 标准库实现：读取 `figure.json` 与多页灰度 TIFF（OME-XML / 同名 JSON 元数据），输出多样品×多通道荧光组图（figure.svg / figure.pdf / 300-dpi figure.png）与实测信息记录（figure_info.json / result.json）。**无第三方依赖、无网络、无生图模型。**

## 包结构

```
SKILL.md                  # Skill 入口（YAML frontmatter: name + description）
SUBMISSION.md             # 提交说明（好任务 / 好作品 / 好效果）
make_figure.py            # 运行时脚本：make_figure.py <输入目录> <输出目录>
tools/validate_figure.py  # 独立机检器：7 组硬判据，期望值由原始输入重算
templates/                # figure.json / figure_info.json / result.json 模板
examples/make_example.py  # 最小示例：一键生成输入→跑图→机检
bench/bench_run.py        # 基准：正向 4 例 + 变异 9 例 + 异常 3 例 + 增益对照
bench/casegen.py          # 合成案例生成（TIFF 写入器 + 合成荧光图）
bench/naive_agent.py      # 增益对照用"基础 Agent"基线
bench/compare_gain.py     # gain 计算并写 result.json
docs/README.md            # 本文件
docs/failure_modes.md     # 异常处置表（识别信号→具体动作→退出码）
docs/check_commands.md    # 机检命令清单（判据↔命令对照）
```

## 三分钟上手

```bash
python3 examples/make_example.py     # 最小示例（生成 TIFF→出图→机检全过）
python3 bench/bench_run.py           # 完整 bench，应输出 BENCH OK
```

## 输入约定（<输入目录>）

- `figure.json`：样品列表、通道与配色、Merge 开关、比例尺（`{"length":20,"unit":"um"}` 或 `{"auto":true}`）、可选 `display_range`、可选样品级 `page_order`。见 `templates/figure.json`。
- 多页灰度 TIFF：8/16 位整型或 32 位浮点；压缩支持无压缩 / PackBits / LZW / Deflate。
- 元数据（三选一，优先级递减）：同名 sidecar JSON > OME-XML（TIFF ImageDescription）> TIFF 分辨率标签。须含物理像素尺寸与单位（nm/µm/μm/mm/cm/inch 自动换算 µm）。

## 输出约定（<输出目录>）

| 文件 | 说明 |
|---|---|
| figure.svg | 面板为原始分辨率位图（base64 PNG），文字全部可编辑 `<text>`，比例尺为矢量 rect+text |
| figure.pdf | 单页 PDF，位图图像 + Helvetica 文本 |
| figure.png | 300 dpi 光栅整图（pHYs=11811 px/m） |
| figure_info.json | 每样品：宽高/位深/物理像素尺寸(µm)/元数据来源/面板页码与显示范围/比例尺实测记录 |
| result.json | 平台约定字段 + gain 对照块（由 `bench/compare_gain.py` 填充数值） |

## 适用限制

- 不支持 BigTIFF、tiled TIFF、多 sample 彩色页、12 位打包格式（明确报错，退出码 3）。
- 位图字体仅覆盖大写字母/数字/少量符号；奇异字符在 figure.png 标签中留空（SVG 不受影响）。
- 超大图为纯 Python 处理，速度慢；自动显示范围用定距抽样（≤20 万像素）。
- 永不裁剪视野、永不非等比拉伸、永不重绘显微结构——这不是限制，是判据。
