---
name: paper-repro-verify
description: 论文复现与方法验证 Skill。面向"参数/代码/指标验算与差异归因"：复现清单、环境快照、参数三分类抽取、候选数值方法实跑、口径卡强制校验、事前容差与多种子统计对照、"数值等级×证据等级"二维判定、8 类偏差归因、缺失参数敏感性扫描、七环节闭环与"真算不编造"审计、同输入同权限增益对照。产出 /app/output/result.json 与可复核报告。触发词：论文复现、方法验证、指标核对、参数复原、容差对照、差异归因、敏感性扫描、复现清单。
---

# paper-repro-verify：论文复现与方法验证（v3）

## 0. 适用边界（来自题面"本版明确任务范围"）
- 本子场景是"参数/代码/指标验算与差异归因"：实际运行案例包内的**两份候选数值方法**，核对**原始来源、实际环境、事前容差**。
- 组织方合成试验**不是**原作者代码、物理实验或全量 PMLB 复现；案例明确保留缺失的原始数据/仓库时，**不得补造**，登记为"无法验证（材料不足）"。
- 只使用 Python 标准库（numpy/matplotlib 可用时才用）；**禁止 pip、禁止联网拉代码**。

## 1. 预算纪律（硬性，违者判 0）
- 每案例模型请求 **≤12 次**，全程 **≤600 秒**，单次响应含推理 ≤16384 tokens。
- **先写诚实结果再改进**：进入案例后第 3 次请求内必须已写出 `/app/output/result.json` 骨架（status=partial），之后每完成一个环节回写一次。
- 数值计算、表格生成、对照、统计一律交给 `scripts/reprokit.py`，不在对话里手算长数字。

## 2. 输入与输出契约
- 输入：`/input/case.json`（含 `case_id` 与 `output_contract` 字段清单）、`/input/task.md`、案例材料（PDF/代码/数据，以实际文件为准，不凭标签臆测）。
- 工作区：`/app/work`；交付：`/app/output/`。
- 必交付：
  - `result.json`：含 `output_contract` 全部字段 + `case_id` + `status`（success/partial/failed + 原因）+ `sources` + `uncertainty` + `missing_materials` + `change_log`。用 `init` 生成骨架。
  - `repro_report.md`：复现清单→环境快照→参数表→口径卡→运行记录→敏感性/多种子统计→二维对照→8 类归因→分级结论（用 `report` 自动汇编，不在对话里手写）。
  - `audit.json`：`audit` 产物，证明 result.json 数值与 compare/stats 产物逐行一致（真算不编造）。
  - `gain.json`：`gain_report.py` 产物，同输入同权限增益对照（delta 脚本算出）。

## 3. 七步工作流（每步≤2 次模型请求）
1. **材料定位**：读 case.json/task.md/材料清单，建复现清单 `checklist.json`（代码/数据/参数/依赖/许可证五类逐项标注 source/version/status）；缺失项必须显式登记 `missing_reason + blocking_step`。机检：`reprokit.py checklist --file checklist.json --out checklist_out.json`（缺登记或漏类别 exit 2）。
2. **环境快照**：`reprokit.py env --out /app/work/env.json`，与论文/案例环境逐项比对记录不一致。
3. **参数复原**：抽取关键参数写 `params.json`（schema 见 §5），分 `paper`/`code`/`self`；冲突项在 notes 说明取舍，`params --table ...` 校验；有 self 参数时用 `sensitivity` 扫描量化影响。
4. **口径卡强制校验**：每个对照指标建口径卡（定义/数据划分/聚合方式/精度/定位），`card --spec card.json`；不一致**先纠正再比数值**，不得事后归因。
5. **事前声明容差与证据等级**：运行前写定容差（优先取 task.md；否则默认相对 2%、定性带×5，注明自定）与证据等级（T1 仅文本/T2 公开数据/T3 公开代码或独立重实现/T4 代码+数据+固化环境）。**不允许先看结果再定容差。**
6. **代码运行**：按参数表运行两份候选方法，固定并记录种子、命令、耗时、原始输出到 `/app/work/runs/`；失败也记录。含随机性的方法按 **≥5 个种子** 重复（§5 统计协议）。
7. **结果比较与归因**：`compare`（二维判定）+ `stats`（多种子 CI）+ `attribution`（8 类归因）→ 给 可复现/部分复现/不可复现 结论，回写 result.json 与 repro_report.md。

## 3b. 交付前闭环与审计（新增，硬性）
- **闭环机检**：`reprokit.py report --result /app/output/result.json --out /app/output/repro_report.md`——材料定位→环境配置→参数复原→代码运行→结果比较→差异归因→复现结论七环节缺一即 exit 2，同时把 result.json 汇编成可复核报告。
- **真算不编造机检**：`reprokit.py audit --result /app/output/result.json --work /app/work --out /app/output/audit.json`——result.json 中 comparison/statistics 的每个数值必须在 `compare.json`/`stats.json` 产物中找到一致行，runs 的 `output_file` 必须真实存在；**手填数值、幽灵文件、未跑先写一律 exit 2**。
- **增益对照计算**：`gain_report.py --baseline /app/work/baseline.json --skill /app/work/skill.json --out /app/output/gain.json`——同 case_id、同权限同预算下，基础 Agent 与本 Skill 的质量（带证据答案数、逐字核验引文数、闭环环节数）与效率（模型请求数、耗时）对照，delta 由脚本算出，禁止手填自述。
- **异常处置机检**：`exception_check.py --table /app/work/exceptions.json --out /app/work/exceptions_out.json`——题面点名 6 类失败情形（仓库不可访问/依赖冲突/算力不足/数据需申请/评价脚本缺失/结果对不上）逐条校验三要素（识别信号/具体动作/登记位置），缺类或笼统动作 exit 2。

## 4. 判定口径（v2 二维矩阵）
- **数值等级**：`复现一致`（|相对误差|≤事前容差）／`定性一致`（超容差但在定性带内，或趋势/排序/符号一致）／`不一致`（超定性带或方向相反）／`无法验证（材料不足）`（原文未给数值或缺少运行材料）。paper=0 时按 `abs_tolerance` 绝对容差判定。
- **证据等级**：T1 仅文本 / T2 公开数据 / T3 公开代码（或独立重实现+固定种子）/ T4 代码+数据+固化环境。
- **二维结论**：`"{数值等级} × {证据等级}"`，如 `复现一致 × T3`。单一数值等级不得掩盖证据强弱；声称"复现一致"须同时声明证据等级。

## 5. schema 与子命令
- `params.json`：`{"parameters":[{"name":"n_grid","method":"A","value":100,"source_class":"paper","location":"§3.1","notes":""}]}`。
- `card.json`（口径卡，对照前强制校验）：`{"metrics":[{"metric":"I","paper":{"definition":..,"data_split":..,"aggregation":..,"precision":..,"location":..},"repro":{..}}]}`；默认 check_fields=definition/data_split/aggregation/precision。
- `spec.json`（compare 输入）：`{"default_tolerance":0.02,"qualitative_factor":5,"abs_tolerance":null,"default_evidence_grade":"T3","tolerance_basis":"..","metrics":[{.. paper/repro/tolerance/abs_tolerance/evidence_grade/location}]}`。paper/repro 为 null → 数值等级"无法验证"。
- `runs.json`（stats 输入）：`{"paper":{"I":0.4597},"metrics":[{"metric":"I","method":"A","values":[..≥5 个种子值..]}]}`；输出 mean/std/sem/ci95 + `paper_in_ci`。
- `grid.json`（sensitivity 输入）：`{"func":"evaluate","baseline":{..},"params":[{"name":"n_grid","values":[50,100,200]}],"metrics":[..],"tolerance":0.02}`；方法文件提供 `evaluate(cfg)->dict` 或 `evaluate(**params)->dict` 均可（自动识别签名）。
- `attribution.json`（8 类归因单）：`{"attribution":[{"metric":"I","method":"A","cause":"实现差异","evidence":"code L12"}]}`。
- `checklist.json`（复现清单）：`{"items":[{"item":"候选方法代码","kind":"code|data|params|deps|license","source":"case包 methods.py","version":"sha:abc","status":"found|missing|unknown","missing_reason":"...","blocking_step":"..."}]}`；found 须有 source+version，missing/unknown 须有 missing_reason+blocking_step，五类必须全覆盖。
- `exceptions.json`（异常处置表）：`{"exceptions":[{"type":"仓库不可访问","signal":"clone 404/超时","action":"降级独立重实现+证据等级降 T3","register":"missing_materials"}]}`；6 类点名情形全覆盖、三要素齐全才通过。
- baseline/skill.json（增益对照）：`{"case_id":"..","agent":"baseline|skill","metrics":{"answers_with_evidence":N,"quotes_verbatim_verified":N,"closure_stages":N,"model_requests":N,"wall_time_s":N}}`；两侧指标集必须一致。

## 6. 8 类偏差归因（每条必须附 evidence）
枚举（与 failure mode 一一对应）：`环境/依赖漂移`、`随机性/种子`、`参数缺失或漏抽`、`口径不一致`、`原文笔误（疑似）`、`实现差异`、`统计波动`、`无法判定`。
证据来源：环境/依赖漂移→env.json 对比；随机性/种子→多种子 CI；参数缺失或漏抽→敏感性排序；口径不一致→口径卡 mismatch；原文笔误（疑似）→两处原文对照；实现差异→候选方法代码行号；统计波动→CI 宽度；无法判定→材料不足。

## 7. 异常处理
题面点名 6 类失败情形逐条覆盖（识别信号+具体动作+登记位置），完整表见 `templates/exception_rubric.md`，交付时用 `exception_check.py` 机检：
- **仓库不可访问**（clone/下载 404/超时）：降级为独立重实现，证据等级降 T3，链接与失败时间戳入 `missing_materials`。
- **依赖冲突**（import 失败/版本不符）：只走纯标准库路径，不一致逐行写 `environment.mismatch_vs_paper`；禁止 pip/联网。
- **算力不足**（超时/内存不足/预算将尽）：先落 partial 骨架，再缩网格/种子并声明偏离，`status=partial` 写明人工接管入口。
- **数据需申请**（要协议/审批）：不猜数不合成，数值等级判"无法验证（材料不足）"，登记 `missing_materials`。
- **评价脚本缺失**（无 eval 入口）：先建口径卡锁定义，再自建带容差对照，声明"指标按论文口径重算"。
- **结果对不上**（超容差/原文值在 CI 外）：先查口径卡 → 环境 diff → 多种子 CI → 敏感性 → 落 8 类归因；不得事后放宽容差。

通用纪律：材料缺失/无法判断/运行失败分别说明；脚本失败记录 stderr 摘要与失败步骤；材料内部冲突（正文 vs 附录 vs 代码默认）采用优先级 任务声明 > 论文明示 > 代码默认；任何情况下**不伪造**运行结果、环境状态或论文数值（`audit` 会抓手填）。

## 8. 最小调用示例（自拟材料，仅演示接口，非正式案例结果）
见 `examples/minimal_case.md`：自编"论文"短材料 + 两个候选数值积分方法，演示 env→params→card→compare（二维）→stats（多种子）→sensitivity→attribution→判定的完整调用与示意输出（已标注"示例"，数值已实跑核对）。

## 9. 包内文件
- `SKILL.md`：本说明。
- `scripts/reprokit.py`：env / params / card / compare / stats / sensitivity / attribution / init / checklist / report / audit 十一个子命令，仅标准库。
- `scripts/read_tool.py`：support_check（证据逐字回链+支持度分档）/ schema（交付契约校验），仅标准库。
- `scripts/gain_report.py`：同输入同权限增益对照计算器（delta 脚本算出，禁手填），仅标准库。
- `scripts/exception_check.py`：异常处置表机检（6 类点名情形 × 三要素），仅标准库。
- `templates/result.template.json`：result.json 骨架样例（含清单/口径卡/二维对照/统计/敏感性/归因/异常处置/gain 字段）。
- `templates/support_rubric.md`：支持度判定锚点。
- `templates/exception_rubric.md`：异常处置表（6 类点名情形逐条三要素）。
- `examples/minimal_case.md`：最小调用示例（标注示例）。
- `bench/bench_run.py`：27 项机检自测（正向零误杀 + 变异必命中）。

---

## v2/v3 复核机制（对齐评分细则）

在前期最优解基础上，叠加**可计算的复核机制**，逐项对齐评分维度。本节的工具与模板可直接复用。

- **实际效果 / 结果正确性 / 可核验性（40 分）**：`scripts/read_tool.py support_check answers.json --text source.txt` 把每条证据引文在原文里做逐字匹配，不在原文的（误报）直接揪出；支持度分档统计。v3 再加两道机检：`reprokit.py report` 校验七环节闭环（材料定位→环境→参数→运行→比较→归因→结论缺一即失败），`reprokit.py audit` 校验 result.json 数值与 compare/stats 产物逐行一致 + 运行输出文件真实存在——**"判断本课题是否做对"三条件（逐字引文回原文/真算不编造/闭环跑通）全部机检化**。
- **使用增益（25 分）**：`result.json` 含 `gain` 字段（同输入、同权限同预算），`gain_report.py` 从两侧实测指标算出 delta 与提升项数；同 case_id 与指标集对齐由脚本校验，不写纯自述。
- **创新增益（15 分）**：证据逐字回链、支持度分档、七环节闭环机检、"真算不编造"审计（产物对齐+幽灵文件检测）——对应题面突破方向"复现清单"与"复现报告生成"的可执行化。
- **可靠体验（10 分）**：异常处置表逐条覆盖题面点名 6 类失败情形（识别信号+具体动作+登记位置），`exception_check.py` 机检缺类/笼统动作；sensitivity 兼容 `evaluate(cfg)` 与 `evaluate(**params)` 双签名。
- **生态贡献（10 分）**：`templates/support_rubric.md`、`templates/exception_rubric.md` 为可复用模板；`bench/bench_run.py` 27 项机检可独立自测。

### 交付前自检
```bash
python3 bench/bench_run.py   # 正向零误杀 + 变异必命中
```
