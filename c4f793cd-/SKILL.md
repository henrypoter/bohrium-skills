---
name: bio-replicate-stats-plot
description: 生物实验样本计数与误差线统计作图。按 design.json 点名的实验设计，用纯标准库脚本把技术重复先聚合到独立个体层级再计 n、配对设计缺任一条件个体整体剔除、线性口径算术均值/对数口径 log10 尺度聚合统计后换回原单位（几何均值、不对称误差线），产出 figure.svg、600dpi figure.png、英文 caption.txt、stats.json 与 result.json；配套 verify 机检闸逐条核对题面判据（点数=n、中心值/误差线复算一致、图注必备句逐字一致、元素无遗漏无截断），并提供同输入同权限 gain 对照命令。
---

# 生物实验样本计数与误差线（v1.0.0）

**判对总闸：图中每个组的散点数 == 技术重复聚合后的独立个体数 n；中心线 == 按口径复算的均值（线性=算术，对数=几何）；误差线 == design.json 点名类型在同一尺度复算；caption.txt 的 n、统计口径、误差线含义与图和数据逐字一致；全部点、连线、误差线完整可见且不越出绘图区。** 不适用：自选统计方法、显著性检验（p 值）、非 CSV/JSON 输入、把视觉重叠当实验重复。

## 1. 输入、输出与调用

输入为平台提供的 `raw.csv`（长表：组别、独立个体标识、技术重复标识、测量值各一列）与 `design.json`（组别及顺序、列名映射、是否配对、误差线类型、线性/对数口径）。运行时按题面约定调用，全部仅用 Python 3 标准库：

```bash
python3 scripts/make_plot.py <raw.csv> <design.json> <输出目录>
```

产物（退出码 0 时五件齐全）：`figure.svg` 矢量主稿、`figure.png` 600 dpi 位图（4500×3000，pHYs=23622 px/m）、`caption.txt` 英文图注、`stats.json` 机器可读统计中间层、`result.json` 平台约定结果（含 gain 字段与真实 SHA-256）。阻断时退出码 1 且只输出 JSON `error_code`，**不产出半成品图稿**。

`design.json` 契约（未知取值一律阻断，不猜默认值之外的口径）：

| 字段 | 取值 | 含义 |
|-|-|-|
| `columns.group/individual/value` | raw.csv 表头名 | 组别 / 独立个体 / 测量值列（缺列 → `COLUMN_MISSING`） |
| `columns.replicate` | 表头名，可省略 | 技术重复列；省略则每行视为一次重复 |
| `groups` | 非空字符串数组 | 组别及 x 轴顺序；raw 出现未声明组 → `DESIGN_INVALID` |
| `paired` | bool | 配对设计；为 true 需 ≥2 组 |
| `scale` | `linear` / `log10` | 处理口径 |
| `error_bar` | `SD` / `SEM` / `CI95` | 误差线类型 |
| `replicate_aggregation` | `mean` | 技术重复聚合方式 |

## 2. 统计口径（逐字对应题面，由 stats_core.py 单点实现）

1. **技术重复先聚合**：同一（组别, 个体）的全部技术重复在*分析尺度*上取均值，之后每组的有效样本数 n = 独立个体数，绝不按技术重复数计 n。
2. **配对整体剔除**：`paired=true` 时，缺少任一条件有效数据的个体从所有组整体剔除，剔除名单写入 `stats.json.excluded.pair_incomplete` 与 caption。
3. **线性口径**：算术均值；误差线 SD / SEM=SD/√n / CI95=t(0.975,n−1)·SEM（df≤30 查表，更大 df 按 1/df 插值到 1.96）。
4. **对数口径**：先对原始测量取 log10，在该尺度完成技术重复聚合与全部统计计算，再换回原单位显示——中心值=几何均值，误差线上下限=10^(m∓e)，**原单位下不对称**；非正值无法取对数，记录剔除（`excluded.nonpositive_log`），绝不静默置零或丢弃。
5. **坏数值单元格**（非数字/NaN/Inf）记录剔除（`excluded.invalid_cells`），不置零、不插补。
6. **“重复”≠视觉重叠**：散点水平抖动是确定性的（sha256(个体号)），仅防视觉重叠，不改变任何统计；配对连线端点与同个体散点共用同一抖动坐标，线段精确落点。
7. n=1 的组无法估计离散度：不画误差线，`stats.json.uncertainty` 与 caption 显式注明。

## 3. 交付前机检（题面判据 → 硬约束）

```bash
# 从 raw.csv + design.json 独立复算，对五件产物四方对账；0=通过，1=判据失败
python3 scripts/check_output.py verify <raw.csv> <design.json> <输出目录>
# 同输入同权限增益对照：同 case_id + 同输入 SHA-256 集才比较，否则拒绝
python3 scripts/check_output.py gain baseline_result.json result.json
```

| 题面判据 | 机检项（error_code） |
|-|-|
| 样本汇总和配对关系是否正确 | 每组散点数 == 复算 n（`POINT_COUNT_MISMATCH`）、逐个体存在且值一致（`POINT_MISSING`/`POINT_VALUE_MISMATCH`/`POINT_EXTRA`）、配对连线恰好覆盖保留个体（`PAIRLINK_MISSING`/`PAIRLINK_EXTRA`） |
| 均值和误差线是否按规则计算 | 中心线 data-value == 复算（`CENTER_MISMATCH`）、误差线端点 == 复算（`ERRORBAR_MISSING`/`ERRORBAR_MISMATCH`）、stats.json/result.json 数字 == 复算（`STATS_MISMATCH`） |
| 数据点、均值、误差线和图注是否一致 | caption 必备句逐字包含（`CAPTION_SENTENCE_MISMATCH`）、每组 `n = <n> (<组名>)` 正则核对（`CAPTION_N_MISMATCH`）、中心值口径词（`CAPTION_CENTER_MISMATCH`）、误差线含义词（`CAPTION_ERROR_TYPE_MISMATCH`）、技术重复聚合与配对说明（`CAPTION_AGGREGATION_MISSING`/`CAPTION_PAIRING_MISSING`） |
| 有效数据和图中元素是否完整可见 | 全部点/线端点落在 plot-area 内（`ELEMENT_CLIPPED`）、五件产物齐全（`ARTIFACT_MISSING`）、PNG 尺寸 4500×3000 且 pHYs=600dpi（`PNG_SIZE_MISMATCH`/`PNG_DPI_MISMATCH`）、artifact SHA-256 真实（`ARTIFACT_HASH_MISMATCH`） |

任一闸失败必须先修产物或修正脚本，**不得手改数字迎检**；caption 若经人工润色，必备句（见 `stats_core.caption_lines`）必须原样保留。`gain` 只机算双方 `gain` 数值字段差值与公平性前提；端到端耗时/返工轮次未实测保持 `null`，禁止自报。

## 4. 异常处置表

| 题面点名失败情形 | 识别信号 | 具体动作 |
|-|-|-|
| 技术重复当成独立样本（n 虚高） | 图中某组点数 > 聚合后个体数 | `POINT_COUNT_MISMATCH` 阻断；回到先聚合再计 n 的流程 |
| 配对关系处理不当 | 保留个体缺任一条件 / 连线含被剔除个体 | 个体整体剔除并留痕；`PAIRLINK_MISSING`/`PAIRLINK_EXTRA` 阻断 |
| 没有说清误差线含义 | caption 缺 `±1 SD`/`±1 SEM`/`95% confidence intervals` 或与 design 不符 | `CAPTION_ERROR_TYPE_MISMATCH` 阻断，重写必备句 |
| 散点、样本数、均值和图注互相矛盾 | 图/SVG 属性/caption/stats.json/result.json 任一数字不一致 | verify 全部对账，按上表 code 定位到组与字段 |
| 数据点、连线、误差线遗漏或错误截断 | 元素缺失或端点越出 plot-area | `*_MISSING`/`ELEMENT_CLIPPED` 阻断；y 轴范围已含误差端点+8% padding |
| 对数口径下非正值 | value ≤ 0 且 scale=log10 | 记录剔除该单元格（行号、个体、原值），个体其余重复仍有效；全组无非正值 → `EMPTY_GROUP` 阻断 |
| 缺失/坏数值单元格 | 非数字、NaN、Inf | `excluded.invalid_cells` 留痕剔除，不置零不插补 |
| 未知误差线类型/口径/聚合方式、未声明组别、配对不足两组 | design 字段越界 | `DESIGN_INVALID` 阻断且不产图 |
| 空组（聚合/剔除后无个体） | 某组无有效个体 | `EMPTY_GROUP` 阻断，要求核对设计或数据 |
| 文件损坏（截断/字段数不齐/NUL/非 UTF-8） | 行字段数≠表头、含 NUL、解码失败 | `FILE_CORRUPT`/`ENCODING_UNKNOWN` 阻断，要求重新导出 |
| design 点名列在 raw 表头中不存在 | 列名映射对不上 | `COLUMN_MISSING` 阻断，列出缺失列名 |
| 报告与结果对不上（result/产物被手改） | SHA-256 或数字与复算不符 | `ARTIFACT_HASH_MISMATCH`/`STATS_MISMATCH` 阻断，从输入重跑 |

## 5. result.json 可核验契约（数值必须来自实跑）

```json
{
  "case_id": "输出目录名", "status": "complete", "task": "bio-replicate-stats-plot",
  "stats_summary": {"scale": "log10", "error_bar": "SEM", "paired": true, "n_total": 8,
    "groups": [{"name": "Untreated", "n": 4, "center": 0.0, "lower": 0.0, "upper": 0.0}]},
  "exclusions": {"invalid_cells": 0, "nonpositive_log": 1, "pair_incomplete": 1},
  "lineage": {"snapshot": null, "inputs": [{"path": "raw.csv 绝对路径", "sha256": "64位实算"}]},
  "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
          "python_version": "实跑 platform.python_version()", "started_at": "实跑UTC", "random_seed": 0},
  "gain": {"baseline_accuracy": null, "skill_accuracy": null, "rework_rounds_saved": null,
           "measured_by": "python3 scripts/check_output.py gain baseline_result.json result.json"},
  "artifacts": [{"path": "产物绝对路径", "sha256": "64位实算", "type": "figure_svg"}],
  "unchecked": [], "sources": [], "uncertainty": [], "change_log": []
}
```

## 6. 最小示例与自测

`examples/minimal/` 给出合成输入（2 组 × 4 个体 × 3 技术重复，线性非配对 SD）与逐条命令；`templates/` 给出 design.json 模板与 caption 必备句契约。维护或验收：

```bash
python3 bench/bench_run.py   # 当前 48/48；正向零误杀 + 变异必命中
```

bench 用临时合成数据覆盖：线性非配对 SD、log10 配对 SEM（含非正值与缺条件个体）、三组配对 CI95，以及 28 项变异（n 篡改、技术重复当独立样本多画、删连线、截断越界、caption 口径偷换、哈希造假、非法设计阻断等）。不含组织方正式测试答案。

**适用边界**：统计规则完全来自 design.json，不自选方法、不加 p 值或新结论；输入限 UTF-8 CSV + JSON；`figure.png` 是同一图元的 600 dpi 位图副本（内置 5×7 点阵字体仅支持 ASCII，纵轴标签竖排渲染），`figure.svg` 为矢量主稿；相对基础 Agent 的增量是"n-图-均值-误差线-图注"五方一致性全部可执行机检，而非自然语言承诺。
