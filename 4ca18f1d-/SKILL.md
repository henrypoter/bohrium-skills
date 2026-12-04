---
name: term-library-builder
description: 专业领域中英术语库的建设、核验与维护。按题面执行链（读取任务→整理候选→读取证据→核对概念→输出正式表和待补证表→检查关联→保存运行与版本变化）工作，每条术语带中英文、子方向、简要含义、使用边界、别名、证据 ID 与收录状态；证据必须真实原文短引文逐字回原文并定位到段，数值必须能在引文中找到，无法确认的条目进待补证表并说明原因（missing/unread/access_failed/concept_mismatch），重复词形归并必须记去向与理据，维护保留原始版本与稳定 ID、changes.json 记前后值，不得编造凑数、不得静默删除、离线不得声称联网。纯标准库机检闭环：table/evidence/source/maintain/gate/deliver 六组命令 + result.json 统一外层字段 + 同输入同权限 gain 对照。适用于领域建表（C02）、旧表评审（C01）、维护更新（C03）；不适用于无来源材料的自由造词。
---

# 专业领域中英术语库建设：每条术语都能被回查，每个缺口都有交代

术语表的价值不在条目数量，而在每条都能回查到原文。本 Skill 把题面判据变成七步流程 + 六组机检命令：引文逐字回原文、定位到段、真算不编造、闭环跑通，全部纯标准库可执行。

## 资源

- `scripts/termlib_lib.py`：归一化、段落定位单元（P01…）、引文逐字核对原语、数值抽取、sha256 指纹。
- `scripts/source_tool.py`：`scan`（清点案例材料 + 指纹 + 实际可用性登记）；`check`（标注版 sources.json 状态真实性：missing/access_failed 不得虚报、provided 必带真实 sha256、同一 material_id 不重复计数）。
- `scripts/evidence_tool.py`：`verify`（逐条证据：引文逐字回原文 + 落在声明定位单元、引文必须与条目相关、阅读范围必填、收录条目的证据只能来自 provided 来源、定义/边界中的数值必须出现在证据引文中）。
- `scripts/table_tool.py`：`check`（字段齐全、稳定 ID 格式与唯一、status/origin 枚举、归并须带去向与理据、collected 必须有证据、术语↔证据双向引用可解析、待补证原因+说明、目标缺口必须以待补证解释）。
- `scripts/maintain_tool.py`：`diff`（C03 维护：基线指纹、变更前后值、合并去向与理据、静默删除、稳定 ID、未记录修改）。
- `scripts/gate_tool.py`：`run` 一条命令跑全闭环，产出 result.json + gate_report.json；`contract` 打印契约与全部规则清单。
- `scripts/deliver_tool.py`：`result`（外层契约 + 证据回原文）；`gain --compute/--validate`（同输入同权限同预算对照，delta 可重算）；`pack`（提交包自检）。
- `config/schema.json`（字段规范）、`config/status_codes.json`（四种可用性状态的识别信号与动作）。
- `templates/`（七件输出 + manifest 模板）、`examples/minimal/`（可运行最小闭环）、`docs/README.md`（异常处置表）。

## 预算纪律

样例预算每案例 ≤40 步、≤20 分钟。**先把七件输出写全（诚实标注缺口），再增量改进**；机检 fail 不得靠删条目或编造引文消除，修不动就降级 status 并在 uncertainties 写清缺口。超预算：交付当前结果 + run-log `unfinished` + result status=partial。平台故障：记入 run-log `platform_incidents`，该次记 invalid_run，修复后同条件重跑。

## 七步流程（对应题面执行链）

1. **读取任务**：读 input.json（领域、概念范围、数量目标、网络条件）；
   `python3 scripts/source_tool.py scan --case-dir <案例目录>` 登记材料与指纹。
2. **整理候选**：按概念主题列候选中英对；关键词出现不等于定义成立，只把有定义语境的候选推向收录。
3. **读取证据**：每条候选配证据（来源 ID + 逐字短引文 + 定位单元 + 实际阅读范围）；来源卡与 sources.json 是同一份材料，按 material_id 归并计数。
4. **核对概念**：中英表达是否指同一概念；确读后仍不对应的记 concept_mismatch 进待补证；未提供记 missing、已有未读记 unread、访问失败记 access_failed——状态必须属实，`source_tool.py check` 会核。
5. **输出正式表和待补证表**：照 `config/schema.json` 写字段；
   `python3 scripts/table_tool.py check --terms terms.json --pending pending.json --evidence evidence.json --target <N>`
   无法确认的进 pending 并说明原因；**不得为凑数量收录无据条目**，缺口以待补证条目解释。
6. **检查关联**：
   `python3 scripts/evidence_tool.py verify --evidence evidence.json --terms terms.json --pending pending.json --sources sources.json --case-dir <案例目录>`
   `python3 scripts/source_tool.py check --sources sources.json --case-dir <案例目录>`
7. **保存运行与版本变化**：写 run-log.json（步数/耗时/工具/network_used/unfinished）；维护案例另跑
   `python3 scripts/maintain_tool.py diff --old <旧表> --new terms.json --changes changes.json`
   闭环：`python3 scripts/gate_tool.py run --manifest manifest.json`（exit 1 = 仍有 fail，修复或显式降级）。

## 机检判据（题面判据 → 硬约束）

| 题面判据 | 机检规则（命中即 fail） |
|---|---|
| 真实原文短引文 | evidence:quote_not_verbatim（引文逐字回来源材料） |
| 具体位置 | evidence:locator_not_found / locator_mismatch（定位到段） |
| 真算不编造 | evidence:fabricated_number（定义/边界数值须在引文中）；deliver:delta_recompute |
| 实际阅读范围 | evidence:reading_scope_missing |
| 关键词出现≠定义成立 | evidence:quote_not_about_term；待补证 insufficient_evidence 路径 |
| 无法确认进待补证并说明原因 | table:pending_reason_invalid / pending_note_missing |
| 不得编造凑数 | table:collected_without_evidence / target_shortfall_unexplained |
| 归并重复表达须有理据 | table/maintain:merge_without_destination / merge_without_justification |
| missing/unread/access_failed/concept_mismatch | source:status_enum / missing_status_misreport / access_status_misreport |
| 来源卡不重复计数 | source:duplicate_source_count（material_id 归并） |
| 版本与指纹 | source:source_hash_mismatch；maintain:base_hash_mismatch |
| 保留原始版本和稳定 ID | maintain:id_not_stable / silent_deletion / unrecorded_modification |
| 记录修改前后值 | maintain:change_without_values |
| 不因访问受限编造或静默删除 | evidence:evidence_from_unusable_source；maintain:silent_deletion |
| 离线不得声称联网 | gate:offline_violation |
| 超预算交付未完成说明 | gate:budget_overrun_undeclared |
| collected≠评审通过 | table:status_enum（评审状态单独记录） |
| 已有/补证/新增区分 | table:origin_invalid |
| 同输入同权限对照才可声称增益 | deliver:gain_control / delta_recompute |

结构检查通过**不等同于**学术核验通过；机检守的是诚实性与可回查性，概念裁决仍由 Agent/评审依材料进行。

## 复用到新案例

1. `python3 scripts/gate_tool.py contract` 读契约与规则清单；2) 照 `templates/case_manifest.json` 写 manifest（case_dir/out_dir/target_terms/budget/offline，维护案例填 base_terms）；3) 七步流程跑完 → `gate_tool.py run`；4) 换领域只换材料与概念主题，流程与机检不变。参照 `examples/minimal/` 的最小闭环。

## 增益对照（声称增益前必做）

基础 Agent 组与 Skill 组读取同样的公开题面与材料，唯一变量是 Skill 及其资源。两组各自跑 `gate_tool.py run`，从 gate_report/run-log 提取指标写两份 metrics 文件，然后：
`python3 scripts/deliver_tool.py gain --compute --baseline <基础组metrics.json> --skill <Skill组metrics.json> --out gain.json`
`python3 scripts/deliver_tool.py gain --validate gain.json`
三项对照标记（same_input/same_permission/same_budget）不全为真时不得声称增益；没有对照仍可评价成果与能力。
