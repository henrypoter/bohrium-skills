# expkit 引擎接口契约（v1.0）

产品：`exp-design` —— 可自我核对的实验方案设计工作台（DSH 插件）。
引擎：`skills/exp-design/scripts/expkit.py`，**纯 Python 3 标准库**，零第三方依赖、零网络。

## 全局铁律（沿用 figkit/litkit/datakit 同源契约）

1. **绝不 traceback**：`main()` 外层 `try/except BaseException`，异常转 JSON 错误。
2. **stdout 恒为单个 JSON 信封**；退出码 `0`=通过 / `1`=违例命中 / `2`=用法或环境错误。
3. **诚实降级**：无法核对写 `unchecked[]` 带原因；缺字段 `null`+`reason`；**绝不编造参数、报价或引文**。
4. **每条判断可回链**：审查意见落到方案的具体章节/参数/清单行；优化建议落在真实可行域内；证据必须回链到来源文件。
5. **过程可复跑**：优化链路、审查判定按记录可重放，换人按记录复跑能得到可比较结论。
6. **AI 优先**：命令失败给 `next_actions` 人工接管路径。

## 统一返回信封
`{tool:"expkit", command, version, status, summary, metrics, violations[], unchecked[], next_actions[], artifacts[], sha256, counts}`

## 需求 → 命令映射（4 道 experiment 赛题判据）

| 赛题判据 | 产品能力 | 命令 |
|-|-|-|
| q1 假设与变量：可检验假设、操作定义、自变量/因变量/混杂 | E1 方案设计 | `check` |
| q1 对照组：空白/阳性/阴性/剂量梯度，每个对照排除哪类混杂 | E1 | `controls` |
| q1/q2/q3 参数范围：关键参数、单位、允许区间、依据（手册/预实验/文献）、超出处置 | E1 | `params` |
| q1 时间成本：步骤时长、并行关系、样本量与预算估算，可排期报价 | E1 | `schedule` |
| q1 风险和异常：失败模式、判据、止损点、替代路径 | E1 | `risks` |
| q2 检查项体系：设备/材料/时间/样本/伦理安全/参数/风险拆成可判定检查项，依据定位 | E2 方案审查 | `review` |
| q2 资源核验：设备型号/精度/耗材与现有清单比对 → 已具备/可外协/需采购/不具备 | E2 | `resources` |
| q2 伦理与安全：条目化核对 | E2 | `ethics` |
| q2/q3 证据回链：判定依据回链到 SOP/设备手册/伦理规范文件 | E2 | `verify` |
| q3 可行域约束：参数上下限、步进、互斥关系，可判定可行域 | E3 参数优化 | `optimize` |
| q3 响应指标与代理建模：口径/单位/测量方法/不确定度披露 | E3 | `fit` |
| q3 权衡：每条权衡有响应指标与成本口径支撑 | E3 | `optimize --tradeoffs` |
| q3 不可行缓解：约束诊断与缓解路径 | E3 | `diagnose` |
| q3 可复跑：优化结果按问题记录重放一致性核对 | E3 | `replay` |
| q4 结果趋势/异常点/原因候选（证据排序+排除证据）/复核步骤/后续建议 | E4 结果解读 | `interp` |
| q4 解读溯源：每条解读结论可回链到数据文件与字段 | E4 | `trace` |
| 横切：交付契约+哈希+状态诚实 / 增益公平 / 模板 / 自检 | 横切 | `audit` / `gain` / `spec` / `selftest` |

## 子命令清单（18 个）

### E1 方案设计
- `check --protocol proto.json --out report.json`：结构完整性核对（可检验假设、变量操作定义+单位+取值范围、自变量/因变量/混杂标注、设备材料绑定、参数范围+依据、风险预案齐全）。→ q1 check+schema
- `controls --protocol proto.json --out report.json`：对照组设计核对（≥2 类对照、每个对照声明排除的混杂、对照与研究目标匹配）。→ q1 controls
- `params --protocol proto.json --spec spec.json --out report.json`：参数范围与可行域核对（参数在手册/文献给定区间内、单位一致、超出处置明确、依据可回链）。→ q1/q2/q3 params 合并
- `schedule --protocol proto.json --out schedule.json`：排期与成本（步骤时长、并行关系、关键路径、样本量、预算估算）。→ q1 schedule
- `risks --protocol proto.json --out risks.json`：风险与异常预案生成核对（失败模式、判据、止损点、替代路径齐全）。→ q1 riskgen

### E2 方案审查
- `review --protocol proto.json --out review.json`：检查项体系审查（设备/材料/时间/样本/伦理安全/参数/风险七类可判定检查项，每项判定+依据定位+结论可执行："有条件可行"须列条件）。→ q2 audit/check
- `resources --protocol proto.json --inventory inventory.json --out report.json`：资源核验（已具备/可外协/需采购/不具备四态，比对型号/精度/耗材规格）。→ q2 resources
- `ethics --protocol proto.json [--rules ethics.json] --out report.json`：伦理安全条目核对。→ q2 ethics
- `verify --result result.json --source-root dir/ --out report.json`：判定依据文件回链核验（每条引用的 SOP/手册/规范文件真实存在且可定位）。→ q2/q3 verify

### E3 参数优化
- `optimize --problem problem.json --out result.json`：可行域约束 + 参数优化（上下限/步进/互斥关系，推荐参数落在可行域，权衡带响应指标与成本口径）。→ q3 optimize
- `fit --data history.json --out model.json [--validate stored.json]`：代理建模（历史数据拟合 + R² + 不确定度披露 + 可重算校验）。→ q3 fit
- `diagnose --problem problem.json --out report.json`：不可行域诊断与缓解路径。→ q3 diagnose
- `replay --problem problem.json --result result.json`：优化可复跑（按问题记录重算，canonical 哈希一致）。→ q3 replay

### E4 结果解读
- `interp --result result.json --data data.csv --out interp.json`：结果解读核对（趋势判断有区间/对照/拟合方式依据；异常点定位到样本/批次/通道/时间点维度并给阈值；原因候选按证据强度排序且标排除证据；复核步骤可执行；后续建议依据原因候选与证据缺口）。→ q4 interp_check+exceptions_check
- `trace --interp interp.json --source-root dir/ --out report.json`：解读溯源核对（每条结论可回链到数据文件与字段）。→ q4 trace_check

### 横切
- `audit --result result.json`：交付总闸（五要点：方案完整/审查落地/参数可行/优化可复跑/解读可溯源 + 契约 + 哈希 + 状态诚实）。
- `gain --baseline B --skill S`：同输入同权限五元签名。
- `spec --name kind`：打印 protocol/inventory/problem/result 模板。
- `selftest`：已知值守护。

## 共享内核
| 模块 | 内容 | 来源 |
|-|-|-|
| `envelope` | JSON 信封/退出码/哈希绑定 | 复用 dsh-sci-figure（改 TOOL 名） |
| `stat` | 统计/单位换算 | 复用 dsh-sci-figure |
| `designkit` | check/controls/params/schedule/risks | dec-experiment-q1 exp_tool.py |
| `reviewkit` | review/resources/ethics/verify | dec-experiment-q2 exp_tool.py |
| `optkit` | optimize/fit/diagnose/replay | dec-experiment-q3 exp_tool.py |
| `interpkit` | interp/trace | dec-experiment-q4 interp_tool.py |
| `deliver` | audit/gain/spec/selftest | dsh-data-analysis deliver.py 框架改写 |
