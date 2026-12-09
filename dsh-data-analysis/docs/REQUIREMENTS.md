# 4 道 analysis 赛题判据 → 产品能力与命令映射

产品 `data-analysis` 的需求基线。左列是赛题原文判据（12 月赛 Period 5 analysis 赛道），右列是产品化后的可执行命令。赛题的题面专用性已剥离。

| 赛题 | 原题 | 题面判据 | 产品能力 | 引擎命令 |
|-|-|-|:-:|-|
| q1 | 数据清洗 | 缺失值/异常值按字段规则处置 + 理由（未检测/低于检出限/录入缺失/真值0） | D1 | `clean` |
| q1 | | 重复记录按真实主键识别 + 近似重复 + 保留依据 | D1 | `dedupe` |
| q1 | | 格式/单位转换可逆或留映射表，不静默丢精度 | D1 | `convert` |
| q1/q4 | | 字段级质量报告（缺失率/异常条数/重复组/转换记录）与结果表一致 | D1 | `profile` |
| q4 | | 多表/多来源导入，字段名不一致/类型混淆/跨表主键对不齐 → 可核对字段映射 | D1 | `align` |
| q2 | 统计分析 | 按分布/样本量/设计筛查选检验（不证明正态，只筛查） | D2 | `recommend` |
| q2 | | 描述+推断统计+效应量+CI，非参数区间标近似或固定种子 bootstrap | D2 | `infer` |
| q2 | | 结果解释：区分统计显著与实际意义，结论绑定效应量 | D2 | `infer --explain` |
| q3 | 数据可视化 | 图表选择按数据类型/目的 + 不推荐原因 | D3 | `vizspec` |
| q3 | | 渲染发表级 SVG（误差线定义/显著性标记/单位/图例） | D3 | `render` |
| q3 | | 可读性检查（字号/色盲友好/灰度可辨/误差线定义） | D3 | `readability` |
| q4 | 分析流水线 | 五段串通（导入→清洗→统计→可视化→报告），检查点留痕 | D4 | `pipeline` |
| q4 | | 报告数字回填，正文数字/表格/图形同源可回算 | D4 | `report` |
| q4 | | 数据库字段核对 | D4 | `dbcheck` |
| q4 | | 每步影响记录（行数/分布变化，避免静默丢数据） | D4 | `impact` |
| 横切 | | 五要点交付报告（剖析/清洗留痕/统计绑定/图表一致/流水线可复跑） | 横切 | `audit` |
| 横切 | | 使用增益：同输入同权限对照 | 横切 | `gain` |

## 五要点（audit 契约，来自 4 题合并）

`result.metrics.five_points` 必须逐项声明并带 `evidence` 指针：
profile（profile.json）/ clean_audit（clean_audit.json）/ stats_binding（infer_result.json）/ chart_consistency（chart.svg + readability.json）/ pipeline_replay（run.json）。

## 复用来源与署名

- `envelope`/`stat`：复用自 dsh-sci-figure（改 TOOL 名）；`vecdoc`：复用自 dsh-sci-figure（SVG 渲染）。
- `cleankit`：dec-analysis-q1 cleaning_tool.py + data_tool.py（剖析/清洗/去重/对齐/转换）。
- `statskit`：dec-analysis-q2 stats_tool.py（检验推荐/推断/效应量/CI/bootstrap）。
- `vizkit`：dec-analysis-q3 visual_tool.py（图表推荐/spec/渲染/可读性）+ vecdoc（SVG 回读校验）。
- `pipekit`：dec-analysis-q4 pipeline_tool.py（五段流水线/影响/回填/字段核对）。
- `deliver`：dsh-lit-research deliver.py 框架改写（五要点 audit/gain/spec/selftest）。

## 构建期修复的真实缺陷

1. **pipekit→vizkit 契约断裂**（集成测试抓出）：pipekit 把 viz.json 配置直接传给 render，但 render 需要 vizspec 的 chart_spec.json 产物 + SVG 输出路径；且两处 `env2`/`vres` 缩进错位导致 `'str' object has no attribute 'get'` 崩溃。修复：vizspec 落盘 chart_spec.json 后再交 render，缩进归位。
2. **report 占位符只回填数字不回填字符串**（集成测试抓出）：`{{stats.infer.result.conclusion}}` 是结论句（字符串），原逻辑标记 unresolved。修复：回填任意 JSON 标量，字符串直接写入，数字才走预填比对。
3. **deliver audit 六要点残留**（bench 抓出）：六要点改五要点时残留 `six.get()` 引用 + 未导入 `mark_unchecked`，audit 全崩 TOOL_INTERNAL_ERROR。修复：改 five + 补导入，bench 三项断言正确行为。
