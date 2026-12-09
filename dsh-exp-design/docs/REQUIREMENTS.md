# 4 道 experiment 赛题判据 → 产品能力与命令映射

产品 `exp-design` 的需求基线。左列是赛题原文判据（12 月赛 Period 5 experiment 赛道），右列是产品化后的可执行命令。赛题的题面专用性已剥离。

| 赛题 | 原题 | 题面判据 | 产品能力 | 引擎命令 |
|-|-|-|:-:|-|
| q1 | 实验方案设计 | 假设与变量：可检验假设、操作定义、自变量/因变量/混杂 | E1 | `check` |
| q1 | | 对照组：空白/阳性/阴性/剂量梯度，每个对照排除哪类混杂 | E1 | `controls` |
| q1/q2/q3 | | 参数范围：关键参数、单位、允许区间、依据、超出处置 | E1 | `params` |
| q1 | | 时间成本：步骤时长、并行关系、样本量与预算估算，可排期报价 | E1 | `schedule` |
| q1 | | 风险和异常：失败模式、判据、止损点、替代路径 | E1 | `risks` |
| q2 | 方案审查 | 检查项体系：七类可判定检查项，依据定位 | E2 | `review` |
| q2 | | 资源核验：设备型号/精度/耗材 → 已具备/可外协/需采购/不具备 | E2 | `resources` |
| q2 | | 结论可执行："有条件可行"须写清有哪些条件 | E2 | `review` |
| q2 | | 伦理与安全条目化核对 | E2 | `ethics` |
| q2/q3 | | 判定依据回链到 SOP/设备手册/伦理规范文件 | E2 | `verify` |
| q3 | 参数优化 | 可行域约束：参数上下限、步进、互斥关系，可判定可行域 | E3 | `optimize` |
| q3 | | 响应指标与代理建模：口径/单位/测量方法/不确定度披露 | E3 | `fit` |
| q3 | | 权衡：每条权衡有响应指标与成本口径支撑 | E3 | `optimize --tradeoffs` |
| q3 | | 不可行缓解：约束诊断与缓解路径 | E3 | `diagnose` |
| q3 | | 可复跑：优化结果按问题记录重放一致性核对 | E3 | `replay` |
| q4 | 结果解读 | 趋势/异常点/原因候选（证据排序+排除证据）/复核/后续建议 | E4 | `interp` |
| q4 | | 解读溯源：每条结论可回链到数据文件与字段 | E4 | `trace` |
| 横切 | | 五要点交付报告（方案完整/审查落地/参数可行/优化可复跑/解读可溯源） | 横切 | `audit` |
| 横切 | | 使用增益：同输入同权限对照 | 横切 | `gain` |

## 五要点（audit 契约，来自 4 题合并）

`result.metrics.five_points` 必须逐项声明并带 `evidence` 指针：
design_complete（check_report.json）/ review_grounded（review.json）/ params_feasible（params_report.json）/ optimize_replayable（replay.json）/ interp_traceable（trace.json）。

## 复用来源与署名

- `envelope`/`stat`：复用自 dsh-sci-figure（改 TOOL 名）。
- `designkit`：dec-experiment-q1 exp_tool.py（结构完整性/对照/参数/排期/风险）。
- `reviewkit`：dec-experiment-q2 exp_tool.py（检查项体系/资源四态/伦理/证据回链）。
- `optkit`：dec-experiment-q3 exp_tool.py（可行域优化/代理拟合/诊断/复跑）。
- `interpkit`：dec-experiment-q4 interp_tool.py（趋势/异常/原因候选/溯源）。
- `deliver`：dsh-data-analysis deliver.py 框架改写（五要点 audit/gain/spec/selftest）。

## 构建期修复的真实缺陷

1. **schedule 对整数 parallel_group 崩溃**（bench 抓出）：`gkey.startswith()` 在 int 组号上 AttributeError，而 spec 模板印的正是 `"parallel_group": 1`（int）→ 按模板原样造方案必炸 TOOL_INTERNAL_ERROR。修复：组号统一 `str()` 归一，bench 固化回归（int 组并行 max 求和手算核对）。
