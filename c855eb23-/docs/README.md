# 电池充放电与循环性能作图 Skill — 使用文档

纯 Python 3 标准库，无第三方依赖。完整规则见根目录 `SKILL.md`；本文件说明调用、输入输出与适用限制。

## 快速开始

```bash
# 1) 最小示例跑通（从 Skill 根目录）
python3 scripts/plot_cycles.py examples/minimal/data.csv examples/minimal/config.json out/
# 2) 判对总闸：独立重算逐字段机检（必须 ok:true）
python3 scripts/skill_check.py verify examples/minimal/data.csv examples/minimal/config.json out/
python3 scripts/skill_check.py schema out/result.json
# 3) 全量回归：正向零误杀 + 变异必命中
python3 bench/bench_run.py
```

## 机检命令清单（退出码 0=通过 / 1=命中）

| 命令 | 作用 |
| --- | --- |
| `python3 scripts/plot_cycles.py <数据.csv> <要求.json> <输出目录>` | 题面约定运行时脚本，产 figure.svg + result.json |
| `python3 scripts/skill_check.py intake <数据.csv> <要求.json>` | 表头角色映射与容量模式正向闸 |
| `python3 scripts/skill_check.py verify <数据.csv> <要求.json> <输出目录>` | 判对总闸：metrics 逐字段比对 + figure.svg 锚点/标注比对 |
| `python3 scripts/skill_check.py schema <result.json>` | 平台统一约定结构闸 |
| `python3 scripts/skill_check.py gain <数据.csv> <要求.json> <baseline_result.json> <skill_result.json>` | 同输入同权限四判据 gain 对照 |
| `python3 bench/bench_run.py` | 回归：正向零误杀 + 变异必命中（当前 22/22） |

## 输入

**CSV**：UTF-8/GB18030 文本。两类列结构（表头括号内标注单位 mAh/Ah/mAh/g）：

1. 双列：循环号列 + 充电容量列 + 放电容量列（工步列可选，用于一致性校验）。兼容工步级多行与循环汇总单行。
2. 单列：循环号列 + 容量列 + 工步类型列（值含 chg/充电、dchg/放电、rest/搁置 等）。

列名别名（归一后匹配，详见 `battery_lib.ROLE_CORE`）：循环号列 `Cycle Index/Cycle Number/循环号/周期…`；充电 `Chg. Cap./Charge Capacity/充电容量…`；放电 `DChg. Cap./Discharge Capacity/放电容量…`；工步 `Step Type/Mode/Record Type/工步类型…`；容量 `Capacity/Cap./容量…`。缺失令牌：`"" NA N/A - -- null none nan`。

**JSON 配置**（模板 `templates/config.template.json`）：

| 字段 | 取值 | 默认 |
| --- | --- | --- |
| `active_material_mass` | `{"value":正数,"unit":"g"\|"mg"}` | 必填 |
| `target_cycles` | 整数数组（记录口径循环号），用于标注与 results | `[]` |
| `retention` | `{"base":"first"}` 或 `{"base_cycle":n}` | `{"base":"first"}` |
| `capacity_type` | `discharge` / `charge`（保持率与主曲线口径） | `discharge` |
| `coulombic_efficiency` | `discharge_over_charge`(Qd/Qc) / `charge_over_discharge`(Qc/Qd) | Qd/Qc |
| `cycle_numbering` | `as_recorded` / `reindex_from_first` | `as_recorded` |
| `capacity_recording` | `cumulative`(同循环取 max) / `per_step`(求和) | `cumulative` |
| `csv_capacity_unit` | `null` / `mAh` / `Ah` / `mAh/g`（覆盖表头单位） | `null` |
| `figure.width_px` | 200–4000 整数 | 800 |

## 输出

- `figure.svg`：比容量-循环（左轴，mAh/g）+ 库仑效率（右轴，%）；标题含活性物质量与容量类型；缺失循环无点、折线断开；每个数据点带 `data-cycle/data-specific`（及 `data-ce`）锚点，保持率标注带 `data-kind="retention"` 锚点——机检据此核对『曲线、单位和标注是否与数据一致』。
- `result.json`：平台统一约定字段（case_id/status/data/steps/results/quality/artifacts/checks/unchecked/sources/uncertainty/change_log）+ `metrics` 全量机检块（列映射、逐循环容量/比容量/保持率/CE、缺失清单、config_echo 口径回显）+ `gain` 对照定义与计算命令。

## 适用限制（能力边界，题面原文）

- 缺失数据只标记不补造；配置口径不改换（基准无效时保持率置 null 并记 issue）。
- 不支持测试仪私有原始格式；列结构限上述两类；新列名需扩充别名表后重跑 bench。
- 文件若已是 mAh/g 比容量，绝对容量字段为 null（不反推编造）。

## 文件地图

```
SKILL.md                     入口（frontmatter name+description）
SUBMISSION.md                提交说明（好任务/好作品/好效果）
scripts/plot_cycles.py       运行时脚本（题面约定调用）
scripts/battery_lib.py       核心库：映射/工步/换算/指标/SVG
scripts/skill_check.py       机检：intake/verify/schema/gain
templates/config.template.json   配置模板
templates/result.template.json   结果模板
examples/minimal/            最小示例（data.csv + config.json）
bench/bench_run.py           回归 bench
docs/README.md               本文件
```
