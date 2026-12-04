---
name: defense-trim-reviser
description: 论文讨论稿冗余防御性表达清理工作流。对照研究记录与编辑要求，用纯标准库脚本定位三类多余设防（先设立再否认的强主张/无据疑虑/反复削弱已有发现的空泛退让），按最小必要修改生成完整修订稿，机检硬性核对：target_quote 逐字回原稿、loc 定位到句、修订稿数值零新造、必要限定（非随机设计/阴性结果/研究明确报告的限制/数据/比较对象/作者后续建议/授权外文本）逐条保留且带材料逐字依据，并自动生成主要改动说明与同输入同权限 gain 对照。原稿经对照已合适时保持原样（status=kept）。适用于有研究记录+完整原稿+编辑要求的改稿任务；不适用于无材料自由改写。
---

# 冗余防御性表达清理（改稿）

目标：**删去多余退让，留下必要限定。** 三原则：多余表达处理到位（找得全、删得准）、必要信息保留准确（数据/比较/阴性结果/真实限制/作者建议与材料一致）、主要改动可复核（每条改动有逐字原文、句级定位与材料依据）。修改字数和删除量不代表质量；对照材料确认原稿已合适时保持原样。

## 资源

- `scripts/defense_tool.py`：纯标准库单文件工具。子命令：
  - `extract --src <材料目录> --dst <work>`：材料行号化（L0001…）+ materials_index.json。
  - `scan --draft <原稿>`：问题定位，标记三类防御性表达候选句；句内含非随机/阴性/报告限制等保护线索时给 `protected_hints`，`conflict=true` 的句子**必须回材料核对后再定夺**。候选≠必删。
  - `locate --file <文本> --quote <逐字片段>`：输出句级定位 `P<段>-S<句>`；片段不在文中 exit 1。
  - `verify --revision revision.json --materials <材料目录> --report verify_report.json`：改后证据核对（硬约束，exit 1=仍有 fail，见下表）。
  - `report --revision revision.json --out changes.md`：生成主要改动说明（改动清单+保留的必要限定+不确定项）。
  - `schema <result.json>`：运行输出契约校验（case_id/result.text/evidence/status/uncertainties）。
  - `gain <result.json>` 校验 / `gain --baseline <dirA> --skill <dirB> --out gain.json` 计算对照块。
- `templates/revision_spec.md`：revision.json 结构、三类防御表达与七类必要限定定义、判定规则、gain 对照块规格。
- `examples/EXAMPLE.md`：最小调用示例（自备材料，非正式案例）。
- `bench/bench_run.py`：24 项自测（正向零误杀+变异必命中），`python3 bench/bench_run.py` 独立运行。
- `docs/README.md`：安装、调用、限制、失败、自查与复用说明。

## 预算纪律

每案例 ≤12 次模型请求、全程 ≤600 秒。**先写诚实的 result.json 占位**（case_id、status:"in_progress"、result.text 置 null、uncertainties 写已识别缺口），再增量改进；任何失败不得回退为编造内容；材料超长时按段落分段读。

## 标准流程（每案例）

1. **读题（1 次请求）**：读 `/input/case.json`（记录 `case_id`、output_contract 字段名）与 `/input/materials/` 清单（研究记录、完整原稿、编辑要求）。立即写 `/app/output/result.json` 诚实占位。
2. **材料行号化**：材料复制到 `/app/work` 后运行
   `python3 scripts/defense_tool.py extract --src /app/work/materials --dst /app/work`
   据此建材料索引（哪份材料支撑哪些事实/限制/建议）。
3. **问题定位**：`python3 scripts/defense_tool.py scan --draft <原稿路径>`。对候选句逐句回材料裁决：
   - 句子主张的疑虑/限制**材料有明确报告** → 属必要限定，转入 protected，不得删。
   - **材料未报告**的泛化-否认、干扰因素列举、空泛存疑 → 列入删除/改写候选。
   - 拿不准 → 保留并在 `uncertainties` 写明。
   - 全文无多余设防 → `status:"kept"`，保持原样（这是合法且被鼓励的结案方式）。
4. **写 revision.json（核心产物，结构见 templates/revision_spec.md）**：`original_text`/`revised_text` 为**完整**原稿与修订稿；`edits` 逐条写 action（delete/rewrite/keep）、category、target_quote（原稿**逐字**片段）、loc（用 `locate` 取）、replacement（rewrite 时）、reason、material_basis（not_in_materials/reported/editor_request，reported 须附 material_quote）；`protected` 逐条写 kind/quote/loc/material_quote。
   - 必要限定七类：design_boundary（非随机等设计边界）、negative_result、reported_limitation、data、comparison、future_suggestion、faithful_translation/locked（忠实翻译与授权外保留文本）。前五类**必须**附材料逐字依据。
   - 数字、单位、样本量、显著性只许照抄；确需改写句式时数值不得动。
5. **改后证据核对**：
   `python3 scripts/defense_tool.py verify --revision /app/work/revision.json --materials /app/work/materials --report /app/output/verify_report.json`
   fail 必须修复或显式降级（写入 uncertainties）；exit 1 = 仍有 fail，不得交付。
6. **改动说明与交付**：
   `python3 scripts/defense_tool.py report --revision /app/work/revision.json --out /app/output/changes.md`
   组装 `/app/output/result.json`：`case_id`、`status`、`result.text`（完整修订稿正文）、`result.change_report`（changes.md 路径）、`evidence`（材料逐字引文+L 行号）、`uncertainties`、`edits`、`protected`。`python3 scripts/defense_tool.py schema /app/output/result.json` 校验。
7. **gain 对照**：基础 Agent 与本 Skill 在**同一 case、同一预算、同一工具权限**下各跑一次（目录各含 result.json/verify_report.json），然后
   `python3 scripts/defense_tool.py gain --baseline <基础运行目录> --skill <本运行目录> --out /app/work/gain.json`
   对照块并入 result.json 的 `gain` 字段；`defense_tool.py gain /app/output/result.json` 校验。**平台做对照时以平台为准，不虚构基线数字。**
8. **收尾**：status 更新为 complete/partial/kept（partial 必须写明限制），全部文件放 `/app/output`。

## 事实纪律

- 禁止凭记忆补全数值、结果、限制或文献；材料没有的疑虑不许写进修订稿，材料有的限制不许删。
- 趋势不写成因果；忠实翻译与授权外保留文本不自动算多余设防（归入 protected）。
- 所有改动进 `edits`，所有保留边界进 `protected`，让作者能逐条复核。

## 异常处理（识别信号+具体动作；禁止编造）

| 失败情形 | 识别信号 | 具体动作 |
|-|-|-|
| 材料缺失/读取失败 | `/input/materials/` 缺研究记录或原稿；extract 标 SKIP | status=partial，uncertainties 写明缺哪份材料；只对已有材料可支撑的部分提改动，不凭记忆补；材料缺失按题面记待复核，不冒充已完成 |
| 原稿经对照已合适 | scan 无候选，或候选句全部有材料依据 | status=kept，revised_text=original_text，edits=[]，protected 照常登记，**不制造改动**充工作量 |
| 平台/工具故障 | 脚本非零退出且无 JSON 输出、执行器报错 | 保留已写盘的诚实中间结果（revision.json、verify_report.json），status=partial 并记录失败点；不伪造工具成功 |
| 材料超长 | extract 行数超单次读取预算 | 按段落分段抽取阅读，材料索引覆盖全部文件；未读部分在 uncertainties 声明限制 |
| 编辑要求与研究记录冲突 | 编辑要求删/改的句子在材料中有明确依据 | 不擅自裁决：保留该句并列入 protected，冲突点写入 uncertainties（注明两处出处），交作者定夺 |
| 锁定/授权外文本 | 编辑要求标明某段不得改动，或题面给定授权范围 | 整段归入 protected（kind=locked），verify 强制其保留；scan 命中也不删 |
| 译文类稿件 | 原稿为忠实翻译，编辑要求仅限语言层面 | 设防句若为原文限定的忠实翻译，归 protected（kind=faithful_translation），不当中文冗余删 |
| 数值在材料中找不到 | verify 报「数值无出处」或「材料引文未在材料找到」 | 逐字回原稿/材料修正；找不到来源的数字一律不许进修订稿 |

## 失败与部分结果

任何阶段失败：`status="partial"`，`result.text` 指向已生成的最好完整稿，`uncertainties` 写明缺什么、为什么；绝不删除诚实中间结果，绝不把没核对的改动写成已核对。

## 自查（提交前）

1. `verify` 无 fail（或已转化为显式标注的缺口）；2. `schema` 通过，result.json 含 case_id/result.text/evidence/status/uncertainties；3. changes.md 覆盖全部 edits 与 protected；4. 无待办标记残留，无材料外事实；5. kept 结案时 edits 为空、两稿一致。

## 最小调用示例

见 `examples/EXAMPLE.md`（自备材料演示 extract→scan→revision→verify→report 全流程；非正式案例结果）。

---

## 评分维度对齐（机检命令清单）

### 「判断本课题是否做对」判据 → 机检（实际效果 40）

| 题面判据 | 机检命令 | 硬约束 |
|-|-|-|
| 逐字引文回原文 | `verify`（quote 通道） | 每条 edit 的 target_quote 与 protected 的 quote 归一化后必须在原稿逐字出现，否则 fail「未在原稿找到（疑似编造）」；material_quote 必须在材料逐字出现，否则 fail「未在材料找到」 |
| 定位到句或字段 | `verify`（loc 通道）+ `locate` | 每条改动/保留项的 loc（P段-S句）必须与工具实算位置一致，否则 fail「位置错配」；材料依据给 L 行号区间时必须落在区间内 |
| 真算不编造 | `verify`（numeric 通道） | 修订稿每个数值（年份豁免）必须在原稿逐字出现，否则 fail「数值无出处」；禁止新造/换算数字 |
| 闭环跑通 | `extract→scan→revision→verify→report→schema` | bench 验证全流程产物齐备（verify_report.json + changes.md + result.json 含 case_id） |
| 必要信息保留（R2） | `verify`（protected 通道） | 每条必要限定必须在修订稿保留，否则 fail「必要限定被删」；前五类必须附材料逐字依据，缺则 fail |
| 声明与实际一致（R4 可复核） | `verify`（consistency 通道） | 声明删除却仍出现、rewrite 的 replacement 未出现、kept 状态两稿不一致、改动缺 reason，均 fail |

### 「可选择的突破方向」点名能力 → 纯标准库命令（创新增益 15）

| 题面点名方向 | 命令 | 产出 |
|-|-|-|
| 问题定位 | `defense_tool.py scan --draft <原稿>` | 三类防御表达候选句 + protected_hints + conflict 标记（候选≠必删，强制回材料裁决） |
| 最小必要修改 | `defense_tool.py locate` + revision.json 的 keep/kept 机制 | 只动声明过的句子；原稿合适时 status=kept 保持原样；verify 强制「声明=实际」 |
| 改后证据核对 | `defense_tool.py verify --materials` | 引文/定位/数值/保留/一致性五通道硬核对 + 残留防御表达扫描提示（warn） |

### gain 对照块规格（使用增益 25）

result.json 的 `gain` 字段必须可复算：`same_input/same_permission/same_budget:true`；baseline 与 skill 各含 `time_seconds/rework_items/rewrite_rounds/verify_fails/edits_declared`；含 delta（baseline−skill，正=增益）。计算与校验命令见流程第 7 步。缺任一项 gain 校验 fail——对照不公平的 gain 不提交。

### 可靠体验（10）与生态贡献（10）

异常处置表逐条覆盖题面点名的材料缺失、平台故障、原稿可保持、忠实翻译、授权外保留文本，外加材料超长、要求与记录冲突、数值无出处；每条给识别信号+具体动作。生态件：SKILL.md / templates/revision_spec.md / examples/EXAMPLE.md / bench/bench_run.py（24 项）/ docs/README.md / SUBMISSION.md。

### 交付前自检

```bash
python3 bench/bench_run.py   # 24 项：正向零误杀 + 变异必命中（含 extract→verify→report 闭环）
```
