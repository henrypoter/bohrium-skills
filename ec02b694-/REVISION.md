# 修订说明（v3 → v4）

本轮在历史最优（v3，33/33 bench 全绿）之上只增补修正：保留全部已验证机检，围绕评分维度逐项补短板，工具/schema 版本升到 `parameter-exp-tool-4.0.0 / parameter-result-4.0.0 / bounded-grid-optimization-1.1.0`，fixtures 由工具真实重算生成，bench 由 **33 项扩到 71 项**，最终 **71/71 PASS**（每项正向零误杀 + 变异必命中）。无第三方包、无正式案例预写答案、无杜撰基线或榜单成绩。

## 1. 实际效果（40）

- **三条件终检机检化**：新增 `gate RESULT --problem P [--spec S] [--source-root D] [--case C]`，把题面“判断本课题是否做对”的三件事逐条件机检并输出失败明细：①建议参数落在真实可行域（params 交集反推 + 推荐=真实搜索首项）；②每条权衡有响应指标与成本口径支撑（测量方法/单位/方向/可接受波动/不确定度 + cost_budget 一致性 + response_sacrifice + search.tradeoff）；③整条链路可复跑核对（replay 整对象重算 + audit + verify 逐字引文 + contract）。
- **契约机检**：新增 `contract RESULT --case CASE`，按案例 `output_contract` 逐字段检查存在且非空、`case_id` 绑定（缺字段/空字段/case_id 不符各有变异必命中）。
- **完整性收紧**：audit 新增假设（research_goal.hypothesis）非空、对照组非空、步骤非空、风险非空、`search.tradeoff` 与 `cost_budget.response_sacrifice` 强制写明（成本受限牺牲多少响应的口径）。

## 2. 使用增益（25）

`gain` 同 case/input/permissions 对照机制保留不变；增益的可验证性由 `contract`/`gate` 补强——对照产物回读仍须通过同一套契约与三条件终检，不能只交一张对照表。

## 3. 创新增益（15）：突破方向点名能力 → 纯标准库命令

- **方向 3 搜索策略**：新增 `staged_coarse_to_fine`。粗网格=每参数端点+中点，每轮围绕当前最优可行点评估未评估邻域，`patience` 轮无改进/预算用尽/覆盖全域即停；逐轮落盘 `rounds[]` 供 replay 逐字节复算。诚实性硬绑定：状态只许 `*_within_budget`，停止原因只许 `budget_exhausted / no_improvement_for_R_rounds / staged_covered_full_domain`，冒充全网收敛、伪停止原因、轮次计数造假均必命中。示例 fixture 中 staged 用 10/18 次评估找到与穷举相同的推荐点。
- **方向 2 响应代理建模**：新增 `fit DATA --out / --validate`。Fraction 精确最小二乘还原 `intercept+Σcoef*x`，输出残差标准差（df=n−p）、R²、最大绝对残差与输入哈希；点数不足、NaN 观测、共线/重复设计矩阵一律拒绝而非编造系数；`--validate` 重算比对，系数篡改必命中。拟合不确定度如实标为残差口径而非预测区间。
- **方向 5 风险与异常**：新增 `diagnose PROBLEM --out`。无可行解时逐点统计拒绝码直方图，对每个旋钮实算单旋钮最小放宽量与对应参数点，多点同时违规如实计数；只给人工确认方向，不自动放宽任何安全/预算阈值；冲突输入分类为 `conflicting_constraints`，已有可行解如实报 `already_feasible`。

## 4. 可靠体验（10）

异常寄存器六情形机检保留；新增机检：`expert_confirmation` 结构化（safety/ethics/equipment_availability/method_review 四类各至少一条，status∈confirmed/pending/not_applicable，未确认不得写成已确认）；`unchecked` 逐条 kind∈missing_material/undecidable/run_failure/not_applicable（材料缺失、无法判断、运行失败分别说明）；staged 状态与策略绑定（穷举不得用 within_budget，staged 不得用全网 complete）。

## 5. 生态贡献（10）

更新 `SKILL.md`、`docs/README.md`、`templates/plan_spec.md`（D 节双策略、D2 拟合/诊断、F 节结构化确认项、G 节契约与 gate 收尾）；新增合成 fixtures：`staged_problem.json`、`staged_result.json`、`staged_optimization.json`（工具真实运行产物）、`fit_data.json`、`case.json`（output_contract 契约示例），全部标 `example_only`。资源约束复核：16 个 UTF-8 文本文件、共约 143KB、无符号链接，远低于 50 文件/2MB 上限。

## 距榜首仍待验证

没有组织方三例、白板、基础 Agent 原生轨迹或榜首产物，无法证明正式环境质量/效率领先。本轮把“判断做对三条件”“分阶段搜索”“历史拟合不确定度”“无可行解诊断”全部落成可复跑机检后，剩余差距主要在：异构非线性/连续/高维搜索（仍声明不适用并转专用流程）、真实历史数据的不确定度校准（残差口径之上还需预测区间与外推控制）、复杂设备在线错误恢复，以及多案例长文档证据语义正确率；这些只能由后续真实输入与专家评审验证。
