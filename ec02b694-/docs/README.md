# 实验参数优化建议：运行手册

## 环境与数据

Python 3.8+ 标准库，无安装/网络依赖。读取实际案例和响应模型；`bench/fixtures` 全是标有 `example_only` 的合成示例，不得在正式运行当答案。输出 `/app/output/result.json`；中间 problem、optimization、fit、diagnosis 放 `/app/work`。

## 最小调用

```bash
S=scripts/exp_tool.py
python3 "$S" optimize bench/fixtures/problem.json --out /tmp/optimization.json
python3 "$S" replay bench/fixtures/problem.json bench/fixtures/good_result.json
python3 "$S" params bench/fixtures/good_result.json --spec bench/fixtures/problem.json
python3 "$S" audit bench/fixtures/good_result.json
python3 "$S" verify bench/fixtures/good_result.json --source-root bench/fixtures
python3 "$S" contract bench/fixtures/good_result.json --case bench/fixtures/case.json
python3 "$S" gate bench/fixtures/good_result.json --problem bench/fixtures/problem.json --source-root bench/fixtures --case bench/fixtures/case.json
# 预算内分阶段搜索
python3 "$S" optimize bench/fixtures/staged_problem.json --out /tmp/staged_opt.json
python3 "$S" replay bench/fixtures/staged_problem.json bench/fixtures/staged_result.json
# 历史数据拟合与无可行解诊断
python3 "$S" fit bench/fixtures/fit_data.json --out /tmp/fit_model.json
python3 "$S" fit bench/fixtures/fit_data.json --validate /tmp/fit_model.json
python3 "$S" diagnose bench/fixtures/problem.json --out /tmp/diagnosis.json
```

正式路径把 `S` 换为 `/skills/weekly-skill/scripts/exp_tool.py`，把 problem 放 `/app/work/problem.json`。优化对象须完整嵌入最终 `optimization` 字段，不能只贴推荐点。

## 命令

| 命令 | 机检内容 | 退出码 |
|-|-|-|
| `optimize PROBLEM --out OUT` | 有限域穷举或 staged 预算内搜索、硬约束、响应、三成本、Pareto、确定排序、轮次 | 0 有推荐；1 执行完整后无可行解；2 输入错误 |
| `replay PROBLEM RESULT` | 重算并比较完整 optimization 对象 | 0 一致；1 篡改；2 输入错误 |
| `params RESULT --spec PROBLEM/LIMITS` | 多源上下限交集、步进、单位、derived_min/max | 0 / 1 |
| `audit RESULT` (`check/schema` 同义) | 版本、假设/对照/步骤非空、响应不确定度、搜索停止与策略状态绑定、staged 轮次、成本与牺牲口径、结构化确认项/unchecked、六异常、gain | 0 / 1 |
| `verify RESULT --source-root DIR` | 文件 SHA-256、JSON Pointer、逐字文本引文 | 0 / 1 |
| `gain BASE SKILL --out OUT` | 同 case/input/permissions 质量与真实 telemetry 效率 | 0；不公平输入为 2 |
| `fit DATA --out FITMODEL` | Fraction 精确最小二乘、残差标准差、R²、输入哈希 | 0；点数不足/NaN/奇异矩阵为 2 |
| `fit DATA --validate FITMODEL` | 重算并与存储模型比对 | 0 / 1 |
| `diagnose PROBLEM --out REPORT` | 拒绝码直方图、单旋钮最小放宽量实算、冲突分类 | 0 可行或给出放宽报告；2 冲突/非法输入 |
| `contract RESULT --case CASE` | output_contract 字段存在非空、case_id 绑定 | 0 / 1 |
| `gate RESULT --problem P [--spec S] [--source-root D] [--case C]` | 题面三条件：可行域 / 权衡口径 / 链路复跑 | 0 全真；1 任一失败 |

## 算术约定

模型为 `intercept+Σcoefficient*parameter`。硬过滤先于效用评分；响应方向为 maximize/minimize，在可行集内 min-max 归一化，常数项 desirability=1。score 为正权重归一化和。Pareto 同时比较响应方向和时间/费用/样本最小化；同分时参数 canonical JSON 决定顺序，保证重跑一致。

`staged_coarse_to_fine`：粗网格=每参数端点+中点；每轮围绕当前最优可行点评估未评估邻域；预算用尽、`patience` 轮无改进或覆盖全域即停。状态只许 `*_within_budget`，停止原因只许 `budget_exhausted / no_improvement_for_R_rounds / staged_covered_full_domain`，不得声称全网收敛。

预算成本模型必须来自实际合同/估算式，不得从当前最优值倒推预算。预算、响应阈值或权重改变必须提升 `problem_version` 并重跑。

## 基线对照

```bash
python3 scripts/exp_tool.py gain /app/work/baseline_result.json /app/output/result.json --out /app/output/result_with_gain.json
```

无基线保持 `gain.status=not_run`。运行时间、候选筛选返工和改参返工仅有双方同口径 telemetry 才填，重复实验分别记录。

## Bench

```bash
python3 bench/bench_run.py
```

当前 71/71。正向含完整枚举、可行推荐、完美重放、量程交集、真实引文、公平对照、staged 预算内推荐与重放、拟合还原系数与 validate 一致、诊断放宽实算、契约全字段、gate 三条件全真；变异含无可行解、超网格、NaN、min>max、预算裁剪、重放篡改、响应缺不确定度、错误停止、成本不一致、越界、错误步进、证据/权限不一致、确认项缺类/状态编造、假设或对照留空、权衡与牺牲口径留空、staged 伪收敛/伪停止/轮次造假、拟合点数不足/NaN/共线/系数篡改、诊断冲突误分类、契约缺字段/空字段/case_id 不符、gate 三条件各自破坏。

## 限制与维护

适用有限网格或预算内分阶段搜索、显式线性模型/约束、线性最小二乘拟合。连续、非线性、高维、随机或贝叶斯优化须声明不适用并转专用工具；不自动推断单位、因果效应、实时价格或安全阈值；`diagnose` 只列人工确认方向，不自动放宽。任何 schema/算法口径变化需同步工具版本、SKILL、最小示例和 bench。
