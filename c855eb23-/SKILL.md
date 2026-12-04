---
name: battery-cycle-plot
description: 电池充放电与循环性能作图。按题面约定 plot_cycles.py <数据.csv> <要求.json> <输出目录> 生成 figure.svg 与平台约定 result.json；表头别名识别充放电工步与有效循环、按配置活性物质量(g/mg)与容量单位(mAh/Ah/mAh/g)换算比容量、循环编号/保持率基准/容量类型/库仑效率定义严格服从 JSON 配置、缺失循环只标记不补造；图内 data-* 锚点使曲线与标注可被 skill_check.py 从原始 CSV 独立重算逐字段机检。纯标准库。
---

# 电池充放电与循环性能作图（v1.0.0）

**判对总闸：`python3 scripts/skill_check.py verify <数据.csv> <要求.json> <输出目录>` 必须为 `ok:true`。** 它把题面四条评分判据变成硬约束——从原始 CSV 独立重算每个循环的充/放电容量、比容量、保持率、库仑效率，与 result.json 的 metrics 逐字段 `==` 比对，并核对 figure.svg 的数据点锚点、轴单位标签与保持率标注。任何口径偷换、单位算错、缺失补造都会以退出码 1 命中。

不适用：测试仪私有二进制原始格式（仅收 CSV）；电化学机理分析、dQ/dV 等微分曲线；凭空补造缺失测量（题面明确禁止）。

## 1. 输入、输出与调用

输入：CSV 测试记录 + JSON 作图配置（题面『输入材料』）。配置字段见 `templates/config.template.json`：`active_material_mass{value,unit:g|mg}`、`target_cycles`、`retention{base:"first"|base_cycle:n}`、`capacity_type: discharge|charge`、`coulombic_efficiency: discharge_over_charge→Qd/Qc | charge_over_discharge→Qc/Qd`、`cycle_numbering: as_recorded|reindex_from_first`、`capacity_recording: cumulative|per_step`、`csv_capacity_unit`、`figure.width_px`。

```bash
# 运行时脚本（题面约定调用方式；从 Skill 根目录调用）
python3 scripts/plot_cycles.py <数据.csv> <要求.json> <输出目录>
# 产出：<输出目录>/figure.svg（必要） + <输出目录>/result.json（平台统一约定）
```

脚本与规则文件全部随包提交，AI 运行时直接调用，不需要现场重写绘图代码；任何失败打印 JSON 错误到 stderr 并退出 1，不产半成品图。

## 2. 题面判据 → 机检硬约束（逐条对应）

| 题面判据（原文） | 硬约束与机检命令 |
| --- | --- |
| 『是否从测试记录中正确识别出充电、放电工步及有效循环阶段』 | `scripts/battery_lib.py` 表头归一（大小写/全半角/空白）+别名表映射角色；双列模式以充/放电容量列方向为准，单列模式按工步分类（chg/充电→charge，dchg/放电→discharge，rest/搁置→跳过）；`verify` 重算 `charge/discharge_capacity_mah` 逐循环比对（`steps_identified`） |
| 『是否根据配置给定的活性物质量及单位，正确完成比容量等相关单位的换算』 | mass_g = value(g) 或 value/1000(mg)；Ah→mAh×1000；比容量 = mAh/mass_g；文件若已是 mAh/g 则直接使用不反推。`verify` 逐循环比对 `*_specific_mah_g`（`units_correct`），M2 变异证明 mg/g 混淆必被抓 |
| 『循环编号、容量保持率计算基准、所采用的容量类型以及库仑效率定义是否严格服从 JSON 配置』 | 编号 as_recorded/reindex_from_first；保持率基准 first 或 base_cycle（记录口径）；容量类型 discharge/charge；CE = Qd/Qc 或 Qc/Qd。`config_echo` 回显口径，`verify` 比对 `cycle/retention_pct/coulombic_efficiency_pct`（`metrics_per_config`）；基准无效时 retention 全置 null 并记 issue，**不换口径** |
| 『面对数据缺失时的处理是否合理，生成的曲线与图中标注是否准确对应』 | 缺失循环只列入 `missing_cycles`（含编号缺口与单侧空值），不补造、不填 0、折线在缺口处断开；图中每个点带 `data-cycle/data-specific` 锚点，保持率标注文本由 `expected_svg_facts()` 唯一生成，`verify` 逐字核对（`missing_handling`），M5/M6 变异证明补造与改标注必被抓 |

正向零误杀 + 变异必命中回归：`python3 bench/bench_run.py`（当前 22/22）。

## 3. 处理流程（六步，与 result.json.steps 一一对应）

1. **S1 表头归一与角色映射**：先跑 `python3 scripts/skill_check.py intake <csv> <json>`；映射失败即停，不猜列。
2. **S2 工步识别与循环聚合**：按模式聚合；`capacity_recording` 决定同循环多行取 max（cumulative）或 sum（per_step）；工步方向与容量列冲突时以列为准并记 issue。
3. **S3 单位换算**：见判据表第 2 行；换算因子写入 `steps.S3.rule`。
4. **S4 指标按配置计算**：全部口径来自 JSON，`config_echo` 回显，禁止默认值顶替显式配置。
5. **S5 缺失处理**：`missing_cycles`、`null_ce_cycles` 显式列出，进 `quality/unchecked/uncertainty`。
6. **S6 渲染与标注**：纯标准库 SVG；标题含质量与容量类型，轴标签含单位，图例区分双轴，保持率标注可机检。

跑完后必须自验（两条都绿才算交付）：

```bash
python3 scripts/skill_check.py verify <数据.csv> <要求.json> <输出目录>
python3 scripts/skill_check.py schema <输出目录>/result.json
```

## 4. 使用增益（同输入同权限 gain 对照）

`result.json.gain` 含对照定义与计算命令。评分命令：

```bash
python3 scripts/skill_check.py gain <数据.csv> <要求.json> baseline_result.json <输出目录>/result.json
```

四判据各自打分取均值：`steps_identified / units_correct / metrics_per_config / missing_handling`。bench P5 用模拟『基础 Agent』结果（质量单位错、CE 定义反、基准错、补造缺失循环）实测：skill=1.0，baseline=0.25，gain=+0.75。

## 5. 异常处置表（题面点名失败情形：识别信号 → 具体动作）

| 失败情形（题面原文） | 识别信号 | 具体动作 |
| --- | --- | --- |
| 『认错充放电阶段』 | `intake` 映射失败；或工步方向与容量列冲突 | 映射失败退出 1 不猜列；冲突行计数记 issue，以容量列方向为准 |
| 『把比容量算错』（单位） | 表头括号单位 Ah/mAh/g；配置质量单位 mg | 统一换算链 Ah→mAh→/mass_g；`verify` 逐字段回核 |
| 『容量保持率算错』 | 配置 `retention.base_cycle` 指向无效循环 | retention 全置 null + issue，绝不改用首循环顶替 |
| 『库仑效率定义算错』 | 配置 `coulombic_efficiency` 为 Qc/Qd | 严格按配置取比值方向；缺一侧置 null 列入 `null_ce_cycles`，不填 100 |
| 『列名、单位和容量计数方式往往不一样』 | 别名表未覆盖的新表头 | 退出 1 并在错误中说明支持的两类列结构，要求人工确认后扩充别名 |
| 『缺失记录』 | 循环号缺口 / 空单元格 / `NA - null` 等缺失令牌 | 列入 `missing_cycles`，图不画点、线断开，`status=issues` |
| 『图里的数据和标注对不上』 | `verify` 的 figure 锚点比对 | 任一 data 点/标注文本与重算值不符即退出 1，禁止交付 |

## 6. 能力边界（题面原文约束）

- 『遇到数据缺失时不得凭空补造测量结果』——缺失只标记，`verify` 检查缺失循环无数据点。
- 『不得擅自改换配置指定的指标计算口径』——口径全部来自 JSON 并回显；复核配置不符必失败（bench M9）。
- 『不要求也不保证支持市面上所有电池测试仪的全部私有原始格式』——仅支持文本 CSV（UTF-8/GB18030），列结构限『充/放电双列』或『容量+工步』两类，表头单位只认括号标注。
