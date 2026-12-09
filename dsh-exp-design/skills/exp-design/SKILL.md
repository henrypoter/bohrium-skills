---
name: exp-design
description: 可自我核对的实验方案设计工作台。当需要核对实验方案结构完整性（假设/变量/对照/参数/风险）、按检查项体系审查方案可行性、核验设备材料资源与伦理安全、在真实可行域内优化参数并拟合代理模型、核对实验结果解读的趋势/异常/原因候选时使用。纯标准库引擎 expkit 对全流程做可复跑的机器判定（参数必落可行域、证据必回链来源文件、优化按记录可重放），脚本无法处理时给出人工接管路径，绝不编造参数、报价或证据。
---

# exp-design —— 可自我核对的实验方案设计工作台

## 0. 什么时候用、什么时候不用

**用**：实验方案撰写后自查完整性、方案送审前按检查项体系审查、设备材料与现有条件比对、参数在手册/文献可行域内优化、实验结果解读的趋势/异常/原因核对。

**不用**：实验执行与数据采集（本工作台只核对方案与解读文档）、需要访问设备实时状态、需要生成新的物理/化学知识。

**核心立场**：方案与解读的可信度不看写了多长、列了多少条建议，而看三件事——**每条判断是否落到方案的具体章节/参数/清单行、建议参数是否落在真实可行域内、换一个人按记录复跑能否得到可比较的结论**。本工作台一切 `measured` 都来自对真实文件的重算，没有实测写 `unchecked`，**绝不编造**。

## 1. 能力地图（E1–E4 + 交付总闸）

| 能力 | 你要回答的问题 | 用哪条命令 |
|-|-|-|
| E1 方案设计 | 假设是否可证伪？变量操作定义是否齐全？对照是否够？参数是否有依据？风险预案是否完整？ | `expkit.py check` / `controls` / `params` / `schedule` / `risks` |
| E2 方案审查 | 检查项是否可判定？"有条件可行"是否列清条件？资源是否具备？伦理条目是否覆盖？依据是否可回链？ | `review` / `resources` / `ethics` / `verify` |
| E3 参数优化 | 推荐是否落在可行域？权衡是否有口径支撑？能否按记录复跑？ | `optimize` / `fit` / `diagnose` / `replay` |
| E4 结果解读 | 趋势判断是否有依据？异常点是否定位？原因候选是否有排除证据？结论能否回链数据？ | `interp` / `trace` |
| 交付总闸 | 五要点是否齐全带证据？增益是否公平可比？ | `audit` / `gain` |

退出码：`0`=通过 / `1`=命中违例（见 `violations[]`）/ `2`=用法或环境错误。**stdout 恒为单个 JSON 信封**，绝不会是 traceback。

## 2. 工作流（AI 优先、脚本辅助）

1. **锁定材料**（你）：方案整理成 JSON（`spec --name protocol` 打印模板），设备手册/SOP/伦理规范存成文本文件。
2. **先跑引擎**（可复跑）：按 §3 序列逐条跑，`expkit.py selftest` 先确认引擎健康。
3. **读报告做判断**（你）：`violations` 是证据，`unchecked` 是诚实空白，`next_actions` 是接管指引。**不要**把 `unchecked` 当通过。
4. **失败接管**（你）：命令退出 2 或大面积 `unchecked` 时，按 `next_actions` 人工完成，在交付 `limits[]` 诚实记录。部分诚实交付 > 编造通过。

## 3. 四类任务的命令序列

### 3.1 方案设计自查（check → controls → params → schedule → risks）
```bash
python3 expkit.py selftest
python3 expkit.py check --protocol proto.json --out check_report.json
python3 expkit.py controls --protocol proto.json --out controls_report.json
python3 expkit.py params --protocol proto.json --spec feasible.json --out params_report.json
python3 expkit.py schedule --protocol proto.json --out schedule.json
python3 expkit.py risks --protocol proto.json --out risks.json
```

### 3.2 方案审查（review → resources → ethics → verify）
```bash
python3 expkit.py review --protocol proto.json --out review.json
python3 expkit.py resources --protocol proto.json --inventory inventory.json --out resources.json
python3 expkit.py ethics --protocol proto.json --out ethics.json
python3 expkit.py verify --result review.json --source-root docs/ --out verify.json
```

### 3.3 参数优化（fit → optimize → diagnose → replay）
```bash
python3 expkit.py fit --data history.json --out model.json
python3 expkit.py optimize --problem problem.json --out optimize_result.json
python3 expkit.py diagnose --problem problem.json --out diagnosis.json
python3 expkit.py replay --problem problem.json --result optimize_result.json
```
核对：推荐组合落在可行域（`RECOMMEND_OUT_OF_FEASIBLE` 必拦）；replay 的 canonical 哈希一致。

### 3.4 结果解读（interp → trace）
```bash
python3 expkit.py interp --result interp_input.json --data data.csv --out interp.json
python3 expkit.py trace --interp interp.json --source-root data/ --out trace.json
```

### 3.5 交付前最后一道闸
```bash
python3 expkit.py audit --result result.json
python3 expkit.py gain --baseline baseline.json --skill result.json
```

## 4. 判据 → 机检映射（简表）

| 实验要求 | 拦截码 | 命令 |
|-|-|-|
| 假设缺可证伪条件 | `HYPOTHESIS_NOT_FALSIFIABLE` | check |
| 混杂变量未列出 | `CONFOUNDER_MISSING` | check |
| 对照组不足/未声明排除混杂 | `CONTROL_INSUFFICIENT` / `CONTROL_PURPOSE_MISSING` | controls |
| 参数超出手册/文献可行域 | `PARAM_OUT_OF_RANGE` | params |
| 互斥参数同时启用 | `MUTEX_VIOLATION` | params |
| "有条件可行"未列条件 | `CONDITIONAL_WITHOUT_CONDITIONS` | review |
| 总结论与分项判定不一致 | `VERDICT_INCONSISTENT` | review |
| 设备精度不满足方案要求 | `PRECISION_INSUFFICIENT` | resources |
| 伦理必需条目缺失 | `ETHICS_ITEM_MISSING` | ethics |
| 判定依据指向不存在文件/定位失败 | `EVIDENCE_FILE_MISSING` / `LOCATOR_NOT_FOUND` | verify |
| 推荐参数出可行域 | `RECOMMEND_OUT_OF_FEASIBLE` | optimize |
| 拟合点数不足/不确定度缺失 | `FIT_UNDERDETERMINED` / `UNCERTAINTY_MISSING` | fit |
| 不可行却无缓解路径 | `DIAGNOSIS_NO_RELIEF` | diagnose |
| 优化复跑结果不一致 | `REPLAY_MISMATCH` | replay |
| 原因候选缺排除证据/乱序 | `CANDIDATE_NO_EXCLUSION` / `CANDIDATE_ORDER_WRONG` | interp |
| 解读与真实数据趋势矛盾 | `TREND_DATA_MISMATCH` | interp |
| 解读结论回链断裂 | `TRACE_CHAIN_BROKEN` | trace |
| 五要点缺 evidence / 哈希造假 / 状态不诚实 | `FIVE_POINT_NO_EVIDENCE` / `ARTIFACT_HASH_MISMATCH` / `STATUS_DISHONEST` | audit |
| 增益跨输入/异权限 | `GAIN_UNFAIR_COMPARISON` | gain |

## 5. 异常处置（脚本失败 ≠ 任务失败）

| 识别信号 | 原因 | 你的动作 | 交付状态 |
|-|-|-|-|
| 退出码 2 + `INPUT_NOT_FOUND`/`JSON_INVALID` | 材料缺失或格式错 | 补齐材料或修正 JSON 后重跑 | fail |
| `UNCHECKED` 大面积出现 | 引擎对某字段形态不认识 | 按 `next_actions` 人工核对，在 limits 记录 | partial |
| `PARAM_OUT_OF_RANGE` 批量出现 | 方案参数普遍超手册范围 | 回查手册或修改方案，不删参数迎合 | fail |
| `RECOMMEND_OUT_OF_FEASIBLE` | 优化建议出可行域 | 检查互斥约束与网格步进 | fail |
| `TOOL_INTERNAL_ERROR`（应罕见） | 引擎缺陷 | 人工完成该步并在 limits 记录 | partial |

原则：**部分诚实交付 > 编造通过**。

## 6. 输入边界

- 方案/问题/清单：JSON（`spec --name` 打印 protocol/inventory/problem/interp/result 模板）。
- 证据文件：纯文本（SOP/手册/规范，locator 支持 `L行号`/`P页码`/条目编号）。
- 数据：CSV（interp 的趋势/异常真算复核用）。
- 不处理：设备实时状态查询（引擎离线）、实验执行、非文本来源（先转文本）。
- 严禁：编造参数、报价、审批编号、证据文件；把筛查输出当安全证明。

## 7. 引擎自检与目录

```bash
python3 expkit.py selftest    # 5 项冒烟：stat 内核 + 四模块集成已知值
python3 expkit.py --list      # 全部 19 个命令
python3 expkit.py spec --name protocol|inventory|problem|interp|result
```

- `scripts/expkit.py`：CLI 入口。
- `scripts/lib/`：`envelope`/`stat`（复用）+ `designkit`/`reviewkit`/`optkit`/`interpkit`/`deliver`。
- `templates/*.json`：五套规格模板。
- `examples/`：脱敏样例与最小跑通步骤。
- `bench/bench_run.py`：正向零误杀 + 变异必命中回归。
