---
name: fluorescence-figure-scalebar
description: Compose multi-sample, multi-channel fluorescence microscopy panels with unified display ranges, rule-based pseudocolor + additive Merge, and physically accurate scale bars. Reads figure.json + multi-page grayscale TIFFs with OME-XML or sidecar-JSON metadata (physical pixel size, bit depth, channels), and emits figure.svg (bitmap panels, editable text), figure.pdf, 300-dpi figure.png, figure_info.json and result.json. Pure Python standard library, offline. Use for challenge-b4718418-style "荧光显微组图与比例尺" tasks; never crops, never stretches, never repaints microscopy data.
---

# 荧光显微组图与比例尺 Skill（challenge-b4718418）

## 适用任务
把多个样品的多个荧光通道（含 Merge 合成图）排成对比组图，并保证：通道对应正确、同一通道跨样品显示范围一致、比例尺严格按实际物理像素尺寸计算、导出文件与 figure_info.json 记录一致。

**不处理**：细胞计数、图像分割、病理诊断等分析任务；任何形式的裁剪视野、非等比拉伸、用生图模型重绘或篡改显微结构（均为本题明令禁止）。

## 输入（平台按案例提供，存放在 <输入目录>）
- `figure.json`：组图配置（样品列表、通道与配色、Merge 开关、比例尺、可选显式显示范围）。模板见 `templates/figure.json`。
- 每样品一个多页灰度 TIFF（8/16 位整型或 32 位浮点；支持无压缩/PackBits/LZW/Deflate）。
- 元数据三选一（优先级从高到低）：同名 sidecar JSON（`<图像名>.json`）> TIFF ImageDescription 内 OME-XML > TIFF X/YResolution+ResolutionUnit 标签。必须能给出物理像素尺寸与单位；位深以 TIFF 标签为准。

## 输出（写入 <输出目录>）
`figure.svg`（面板为原始分辨率位图、文字为可编辑 `<text>`）、`figure.pdf`、`figure.png`（300 dpi，含 pHYs）、`figure_info.json`（像素尺寸/位深/显示范围/比例尺实测记录）、`result.json`（平台约定 + gain 对照块）。

## 运行方式（平台测试时照此执行）
```bash
python3 make_figure.py <输入目录> <输出目录>
```
脚本随 Skill 一起提交，无需运行时生成；全部能力仅用 Python 标准库。

## 必须遵守的规则（评分判据 ↔ 实现）
1. **通道对应**：页→通道映射优先级 = figure.json 中样品级 `page_order` > 元数据通道名（OME-XML `<Channel Name>` / sidecar `channels`，大小写不敏感按名匹配）> figure.json 通道顺序。映射结果逐样品逐通道记入 figure_info.json 的 `panels[].page`。
2. **元数据与单位换算**：物理像素尺寸统一换算为 µm 记录（支持 nm/µm/μm/mm/cm/inch）；位深读取自 TIFF BitsPerSample 标签，与 figure_info.json 记录一致。
3. **显示范围统一**：同一通道在所有样品间使用**同一个**显示范围——figure.json `display_range` 显式给定者优先；否则自动取该通道全部样品像素（定距抽样 ≤20 万点）的 0.5%–99.5% 分位区间。记录值与实际渲染值逐通道一致。
4. **伪彩与 Merge**：单通道面板 = 灰度归一化后按固定规则伪彩（DAPI→蓝，GFP/FITC→绿，mCherry/TRITC/Cy3→红，Cy5→品红，其余按循环色；可用十六进制覆盖）；Merge = 各通道伪彩图逐像素**加性合成**（饱和截断 255）。
5. **比例尺**：每个样品按其**自身**物理像素尺寸计算：`length_px = round(长度_um / pixel_size_um)`；自动模式取不超过视野 1/5 的最大 1/2/5×10ⁿ 长度；画在该样品 Merge（无 Merge 时末通道）面板右下角；标签为可编辑文本；`actual_length = length_px × pixel_size_um` 一并记录。
6. **完整视野与纵横比**：SVG 内嵌位图保持原始像素分辨率，不裁剪、不缩放；版面缩放各向同性。
7. **一致性**：figure_info.json 中每个数值都必须能由原始输入重算复现；平台/评委可用 `tools/validate_figure.py` 独立复核。

## 自检命令（交付前必跑）
```bash
python3 make_figure.py <输入目录> <输出目录>          # 生成
python3 tools/validate_figure.py <输入目录> <输出目录> # 7 组硬判据全过
python3 bench/bench_run.py                            # 正向+变异+异常+增益
```

## 异常处置
逐条信号→动作见 `docs/failure_modes.md`。退出码：0 成功；2 配置/输入错误；3 不支持的 TIFF；4 元数据缺失或单位未知；5 通道无法对应；6 比例尺放不下；7 输出不可写。任何失败情形都不允许"猜一个值继续出图"。

## 复用到新案例
新案例只需替换 <输入目录> 内容（figure.json + TIFF + 元数据）。样品数、通道顺序与组合、图像尺寸、像素尺寸与单位、位深、元数据存放方式均可变化，脚本零修改。
