---
name: sci-chart-figure-parse
description: 科研图表解析：对论文原图（曲线图/光谱图/统计图/显微图/多子图）做坐标轴类型与单位识别、像素→数据坐标标定（linear/log10/category）、曲线与数据点数字化、误差线语义识别、显著性标记与比例尺换算、多子图关联，全部数值由纯标准库脚本真算（不编造），每个读数带 image_id/panel/bbox/pixel 读取路径、解释引文逐字回查图注正文；结论分层 direct/inferred/unknown，inferred 必须给可复算算式并与引用点绑定；result.json 含同输入同权限 gain 对照字段。当任务是读论文图表、出结构化数据或带依据的图解读时使用。
---

# 科研图表解析 Skill

## 1. 用途与判断「做对」的三条件
把论文中的**1 张原图片及全部原表**（修订 v2 口径）读成可复核的结构化结果，回答题面四问：
- **读得准**：轴类型（线性/对数/双轴）、刻度、单位量级读对——不把 mV 当 V、不把对数轴当线性轴（`calibrate` 强制 scale∈linear/log10/category，log 锚点必须为正）。
- **提得全**：曲线、数据点、误差线、峰位峰强、显著性标记、比例尺、子图编号按 `coverage` 11 项清单逐项给状态，不漏不虚构。
- **讲得清**：解释分 `direct`（图中/图注直接可读）/ `inferred`（由读出值推算）/ `unknown`（无法确定）三层，互不染指。
- **交得出**：带单位、精度（`output_decimals`+`precision_basis` 防虚假精度）和不确定区间的结构化数据，保留可复核读取路径。

做对的三个机检条件（bench 全绿即满足）：① 读数真算不编造（calibrate 标定/比例尺/算式全部由脚本计算）；② 证据回原文（audit 把解释引文在所给图注/正文里逐字回查）；③ 闭环跑通（inspect→calibrate→audit→gain 退出码全 0）。

适用：`/input/case.json`、`/input/task.md`、1 张原图（PNG/JPEG/GIF/BMP）及全部原表、图注/正文文本。不适用：未给像素的图——**明确列为 gap，不能构造，也不是要求补齐的隐藏任务**（修订 v2）；禁止凭领域知识补值。

## 2. 预算纪律（硬性）
- 每案例模型请求 ≤12 次，全程 ≤600 秒。**先写诚实骨架再增量改进**：第 1 次落盘即产出合法 result.json（未做项置 `cannot_determine`/pending gap），任何时刻中断都有可评分产物。
- 视觉核实（锚点、像素、图例位置）由 Agent 看图完成；**一切算术交给脚本**，模型不心算坐标换算。

## 3. 工作流（每条命令都是纯标准库，可直接执行）
### 3.1 登记材料 manifest（1 次请求内完成）
```bash
python3 scripts/chart_tool.py inspect --image /input/fig1.png --table /input/table1.csv \
    --text work/caption.txt --out work/manifest.json
```
登记 SHA256/尺寸/可读性；截断或格式不识别的图直接报错→记 gap，不猜像素尺寸。PDF 正文先 `python3 scripts/pdf_text.py paper.pdf work/paper.txt` 抽文本层（扫描件输出空=不可读信号）。

### 3.2 视觉标定 + 真算数字化
Agent 看图填写 `work/calibration.json`（规格见 `schemas/chart_result_contract.json` 的 calibration_spec）：每 panel 给唯一 `panel_id`+`bbox`；每轴给 `scale/unit/pixel_anchors(两个实测点)/output_decimals/precision_basis`；系列给 `series_id/legend_label/legend_bbox`；数据点给实测 `pixel`、`tolerance_pixels`、误差线像素端点与 `error_semantics`；比例尺给 `pixel_length/value/unit` 与特征像素长。然后：
```bash
python3 scripts/chart_tool.py calibrate --spec work/calibration.json --out work/digitized.json --manifest work/manifest.json
```
脚本完成 linear/log10/category 映射、像素容差→数值不确定区间、误差线端点换算、比例尺特征尺寸真算。单位缺失/锚点退化/log 锚点非正/复合 ID 重复一律拒绝（防编造、防张冠李戴）；误差线未标语义不默认 SD，降级 `review` 待回图注确认。

### 3.3 组装 result.json + 自检（任一 FAIL 必须修正后重跑，不得带错交付）
按 `schemas/chart_result_contract.json` 顶层契约组装：data_points/measurements **原样回填** digitized 结果（篡改即被 audit 抓）；`coverage` 11 项（axes/ticks/legend/series/data_points/error_bars/significance/scale_bars/caption/subpanels/tables）逐项给 observed/not_visible/not_reported/uncertain；interpretations 带证据，`inferred` 的 `calculation` 必须 `inputs` 与 `input_refs` 同键绑定到唯一数据点/表单元格、算式只允许四则与幂（白名单 AST 求值，禁函数调用）。
```bash
python3 scripts/chart_tool.py audit --result /app/output/result.json --extraction work/digitized.json \
    --manifest work/manifest.json --case /input/case.json
```

### 3.4 gain 对照（同输入同权限，禁止自述代替实测）
平台未给基础 Agent 白板时，`gain.status=baseline_not_provided` 并保留 protocol，不填提升分；拿到同输入实测后：
```bash
python3 scripts/chart_tool.py gain --baseline work/metrics_base.json --skill work/metrics_skill.json --out work/gain.json
```
脚本强制 `run.input_sha256/permissions/model/budget_seconds` 一致才计算（不一致即拒绝），delta 为读数/轴/元素/解释准确率差与 manual_rechecks、runtime 差。

### 3.5 文本问答/字段抽取（图注、表格、正文类问题）
沿用已验证的文本通道：`python3 scripts/read_tool.py support_check answers.json --text work/paper.txt`（引文逐字回原文+支持度 full/partial/none/unknown 分档）；字段表式抽取用 `python3 scripts/validate_result.py result.json work/paper.txt`（quote 回查/数值-引文双核对/信号词校验）。规则见 `templates/support_rubric.md` 与 `schemas/result_contract.json`。

## 4. 异常处理表（识别信号 → 具体动作）
| 异常（题面点名） | 识别信号 | 具体动作 |
|---|---|---|
| 无坐标刻度 | 轴上无可读刻度值 | 该轴 `status≠readable`，相关点列 gap(type=NO_TICKS, 含 action/location)；不猜刻度 |
| 图被裁剪/损坏 | `inspect` 报截断/尺寸不可读 | 记 uncertainty+gap，能读的部分标 partial，不补造被裁区域 |
| 图例缺失 | 系列无 legend_label/legend_bbox | calibrate 拒绝该系列；列 gap(type=LEGEND_MISSING) 由人工标注，不猜系列名 |
| 单位不明 | 轴/比例尺无单位 | 禁止自动标定；unit=null+note，列 gap；不沿用常见单位猜 |
| 图像过曝/低对比 | 视觉无法分辨刻度或曲线像素 | tolerance_pixels 如实放大，uncertainty 声明；读不出列 unknown |
| 曲线重叠/交叉 | 像素无法归属唯一系列 | 重叠段点标 `uncertain`+note 说明区间，不把重叠点硬归某系列 |
| 误差线语义不明 | 图注未写 SD/SE/95CI/range | 保留像素区间，status=review 回图注确认；不默认 SD |
| 多子图错配风险 | 复合 ID (panel,series,point) 重复 | calibrate 拒绝；逐 panel bbox 独立标定，不跨子图共用锚点 |
| 扫描件 PDF 无文本层 | pdf_text.py 输出空/乱码 | 文本字段 extraction_failed，uncertainty 注明需 OCR；图走视觉通道 |
| 多处数值冲突 | 图读数与表值不一致 | 记 source_conflict 列双方值与位置，不擅自平均 |
| 超时/预算将尽 | 请求数或秒数接近上限 | 立即落盘当前 result.json，status=partial 写明接管位置 |

## 5. 输出契约（/app/output/result.json）
顶层字段：`case_id`、`status`（success/partial/cannot_determine/failed/refused，有 pending gap/review 不得 success，无 pending 不得 partial——audit 双向校验）、`figures`（恰好一个 role=primary 且 id/path/sha256 与 manifest 一致）、`tables`（覆盖全部原表，cells 带 cell_id/row/column/raw_value）、`axes`、`series`、`data_points`、`measurements`、`elements`、`coverage`、`interpretations`、`sources`（含全部材料 SHA256）、`uncertainty`、`gaps`（每条带 type/signal/action/location）、`change_records`、`gain`，外加 `/input/case.json` 原 output_contract 要求字段。完整定义：`schemas/chart_result_contract.json`。

## 6. 最小调用示例
`examples/chart_minimal_example.md`（合成曲线图全流程，标注示例）；`examples/minimal_example.md`（文本通道合成示例）。

## 7. 复跑与迁移
manifest + calibration spec + audit 即完整复跑规范：同一 spec 重跑必得同一 digitized 结果（纯函数真算）；迁移到新图表只需换 spec 与材料，脚本不动。

## 8. 文件清单
- `SKILL.md` 本说明（入口）
- `scripts/chart_tool.py` 图表标定/审计/增益：inspect/calibrate/audit/gain 四命令（纯标准库）
- `scripts/pdf_text.py` PDF 文本层抽取（带页标记；不支持 CID/OCR，乱码降级标注）
- `scripts/read_tool.py` 问答支持度分档 + 引文逐字回原文
- `scripts/validate_result.py` 文本字段抽取契约校验 + 原文双重核对
- `schemas/chart_result_contract.json` 图表 result.json 契约与 calibration spec 规格
- `schemas/result_contract.json` 文本字段抽取契约
- `templates/support_rubric.md` 支持度判定锚点
- `examples/chart_minimal_example.md` / `examples/minimal_example.md` 合成最小示例（标注示例，非正式结果）
- `bench/bench_run.py` 自测（正向零误杀 + 变异必命中）

## 9. 交付前自检
```bash
python3 bench/bench_run.py   # 22 项：文本通道 7 项 + 图表通道 15 项，须全绿
```
