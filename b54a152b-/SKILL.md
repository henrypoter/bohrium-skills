---
name: grounded-discussion-drafting
description: 讨论起草工作流，预防冗余防御性表达。把研究记录与来源状态明确的讨论提纲行号化，先做提纲来源三分类（已核实事实/待核实问题/未来建议），再起草段落级绑定逐字证据的讨论正文，脚本机检：引文逐字回原文并定位到行区间、正文数值不编造、待核实提纲不得写成既定缺陷、无依据退让必拦、有证据的设计边界/阴性结果/真实限制不误杀、字数范围与正文纯净（不附来源表/自评表），输出纯正文 discussion.md + 回读报告 + 诚实 result.json。适用于依据固定材料起草论文讨论部分；不适用于无材料自由创作或替作者裁决材料外科学问题。
---

# 讨论起草：冗余防御性表达预防

目标：发现写清楚、限定有依据、正文能接着用。起草时就把**研究事实、待核实问题、未来建议**三分开：待核实的提纲疑问不得写成研究已存在的缺陷；没有资料支持的退让不得写进正文；有证据的设计边界、阴性结果、真实限制必须保留（不算多余设防）。

## 资源

- `scripts/discussion_tool.py`：纯标准库四合一工具。子命令 `extract` / `check` / `build` / `gain`。
- `templates/discussion_spec.md`：提纲来源状态契约、段落 kind 契约、防御性表达处置规则、gain 对照块规格。
- `examples/EXAMPLE.md`：最小调用示例（自拟短材料，非正式案例）。
- `bench/bench_run.py`：19 项自测（正向零误杀 + 变异必命中），`python3 bench/bench_run.py` 独立运行。
- `docs/README.md`：安装、调用、限制、失败、自查和复用说明。

## 预算纪律

每案例 ≤12 次模型请求、全程 ≤600 秒。**先写诚实的 result.json 占位（case_id、status、已识别缺口），再增量改进**；失败不得回退为编造内容；材料超长时按提纲条目需要分段读。

## 标准流程（每案例）

1. **读题（1 次请求）**：读 `/input/case.json`（记录 `case_id`、`output_contract` 全部字段名）与任务说明（文体 tone、字数范围 word_range、范围 scope）。立即写 `/app/output/result.json` 诚实占位：`case_id`、`status:"in_progress"`、`outputs:null`、`sources:[]`、`uncertainty`，output_contract 各字段置 null。
2. **材料行号化**：材料复制到 `/app/work` 后运行
   `python3 scripts/discussion_tool.py extract --src <材料目录> --dst /app/work`
   得到 `numbered/<文件>`（L0001 行号）+ `materials_index.json`。二进制/非常规文本标 SKIP，由你直接读取并手工登记。
3. **提纲来源登记（提纲来源识别）**：对提纲每条目填 `outline_register`：
   - `source_status` = `verified`（材料可证）/ `unverified`（待核实问题，如“会不会还有别的因素”）/ `recommendation`（未来建议）。题面给出来源状态标注时以标注为准，证据仍须回原文。
   - `disposition`：`verified` → `fact`/`boundary`/`negative_result`/`limitation`（须挂 evidence）；`unverified` → `open_question` 或 `dropped`（禁止写成既定事实/缺陷）；`recommendation` → `future_work` 或 `dropped`（禁止写成研究事实）。`dropped` 必须给 `justification`（防静默删除关键设计边界）。
4. **写 draft.json（核心产物，结构见下）**：按文体与范围起草讨论正文。每个事实类段落（finding/boundary/negative_result/limitation/caveat）必须挂 evidence；数值逐字照抄材料。
5. **机检（主张与证据核对 + 成稿回读）**：
   `python3 scripts/discussion_tool.py check --draft /app/work/draft.json --report /app/output/check_report.json --materials /app/work`
   fail 必须修复或显式降级（缺口写入 `uncertainty`/`human_review`）；exit code 1 = 仍有 fail。warn（主张段有证据的防御性措辞）逐条人工确认。
6. **渲染交付**：
   `python3 scripts/discussion_tool.py build --draft /app/work/draft.json --outdir /app/output --case /input/case.json`
   产出 `discussion.md`（**纯正文，不附来源表或自评表**——来源核对与运行记录由执行器留档）+ `readback_report.json`（防御性措辞处置留档 + 提纲处置汇总）+ `result.json`（自动并入 output_contract 字段名，缺项写入 uncertainty）。**output_contract 实质内容由你按题面填入**，不得留空冒充完成。
7. **gain 对照块**：基础 Agent 与本 Skill 在**同一 case、同一预算、同一工具权限**下各跑一次（目录各含 result.json/check_report.json），然后
   `python3 scripts/discussion_tool.py gain --baseline <基础运行目录> --skill <本运行目录> --out /app/work/gain.json`
   把对照块并入 result.json 的 `gain` 字段；`python3 scripts/discussion_tool.py gain /app/output/result.json` 校验。**平台做对照时以平台为准，不虚构基线数字。**
8. **收尾**：`status` 更新为 `complete`/`partial`（写明限制），全部文件放入 `/app/output`。

## draft.json 结构

```json
{
 "meta": {"case_id": "…", "status": "partial|complete"},
 "title": "讨论", "style": {"tone": "学术中文", "word_range": [600, 900], "scope": "仅讨论部分"},
 "outline_register": [
  {"item_id": "o1", "text": "提纲原文逐字", "source_status": "verified",
   "disposition": "boundary",
   "evidence": {"material": "record.txt", "loc": "L0005-L0005", "quote": "材料原文逐字片段"}},
  {"item_id": "o2", "text": "会不会还有别的因素", "source_status": "unverified",
   "disposition": "open_question", "justification": "材料未报告，保留为待核实问题"}],
 "paragraphs": [
  {"id": "p1", "kind": "finding", "text": "讨论正文句……下降 5.2 分（p = 0.01）。",
   "outline_refs": ["o1"],
   "evidence": [{"material": "record.txt", "loc": "L0003-L0003", "quote": "逐字片段"}]},
  {"id": "p3", "kind": "limitation", "text": "单中心设计，结论外推存在局限。",
   "evidence": [{"material": "record.txt", "loc": "L0005-L0005", "quote": "…"}]}],
 "sources": [], "uncertainty": [], "human_review": [], "change_log": []
}
```

规则：
- 段落 `kind`：`finding`（发现，必须有）/ `interpretation` / `boundary`（设计边界）/ `negative_result`（阴性结果）/ `limitation`（真实限制）/ `caveat`（有依据保留）/ `future`（未来建议）/ `comment`（过渡评述）。`finding/boundary/negative_result/limitation/caveat` 必须挂 evidence；`interpretation/comment/future` 可免。
- `evidence.quote` 必须是材料**逐字**片段（可按行拆多段），`loc` 是其行号区间。check 双通道核对：归一化匹配（空白折叠/µ-μ 统一）+ 片段必须落在所标区间（他处找到 = 位置错配 fail；找不到 = 疑似编造 fail）。
- 正文每个数值（年份豁免）必须在该段证据引文中逐字出现（真算不编造）。
- **防御性表达回读**：正文出现「不能排除/局限/缺陷/可能受到/有待进一步/limitation/cannot rule out…」等措辞时——所在段属 boundary/negative_result/limitation/caveat/future 且有证据 = 必要限定，放行；主张段有证据 = warn 待确认；**无证据 = fail（冗余设防，须删除或补材料依据）**。不按否定词数计分，只按“是否有据”判。
- 正文不得夹带来源表/自评表/证据映射内容（题面硬性要求，机检拦截）。

## 「判断本课题是否做对」判据 → 机检命令（实际效果 40）

| 题面判据 | 机检命令 | 判据 |
|-|-|-|
| 逐字引文回原文 | `discussion_tool.py check --materials` | quote 每个片段经归一化后必须在材料原文出现，否则 fail「引文片段未在材料找到」 |
| 定位到句或字段 | 同上（loc 双通道） | quote 必须落在所标 `Lxxxx-Lxxxx` 区间；他处找到 = fail「位置错配」 |
| 真算不编造 | 同上（numeric 通道） | 正文每个数值必须在该段证据引文中逐字出现（年份豁免），否则 fail |
| 闭环跑通 | `extract → check → build` | bench 验证 discussion.md（纯正文）+ readback_report.json + result.json（含 case_id）齐备 |
| 待核实不成缺陷（R1） | 同上（outline 通道） | `unverified` 条目 disposition 写成 fact/boundary/limitation 即 fail |
| 限定有依据（R2） | 同上（defensive 通道） | 无证据防御性措辞 fail；有证据的必要限定零误杀（bench 正向用例锁定） |

## 题面切入点（可选择的突破方向）→ 纯标准库命令（创新增益 15）

| 题面点名环节 | 命令 | 产出 |
|-|-|-|
| 提纲来源识别 | `extract` + check 的 outline 通道 | outline_register 三分类；来源状态未识别/越界处置/静默丢弃均 fail |
| 主张与证据核对 | `check`（quote/loc/numeric 通道） | 段落级主张绑定逐字证据与行区间；编造数值必拦 |
| 成稿回读 | `check`（defensive 通道）+ `build` | readback_report.json 逐句列出防御性措辞及处置（保留/待确认/须删） |

## gain 对照块规格（使用增益 25）

result.json 的 `gain` 字段必须为**可复算**结构：`same_input/same_permission/same_budget:true`，`baseline` 与 `skill` 各含 `time_seconds/rework_items/rewrite_rounds/check_fails`，含 `delta(baseline-skill, 正=增益)`。计算命令见流程第 7 步；校验命令 `discussion_tool.py gain <result.json>`。缺任一项 gain 校验 fail——对照不公平的 gain 不提交。

## 异常处理（禁止编造；识别信号 + 具体动作）

| 失败情形 | 识别信号（机检/人工） | 具体动作 |
|-|-|-|
| 材料缺失/记录缺口 | extract 的 materials_index.json 无预期文件；check 报「材料文件缺失」 | `status="partial"`，缺口写入 `uncertainty`，相关提纲条目只能 open_question/dropped，禁止凭记忆补写 |
| 提纲来源状态缺失/不明 | 提纲条目无 `[已核实/待核实/建议]` 标注或标注冲突；check 报「来源状态未识别」 | 按最保守处理：`unverified` → open_question，并列入 `human_review`，不猜成事实 |
| 提纲与材料冲突 | verified 条目 evidence quote 归一化后找不到/位置错配（check fail） | 不擅自裁决：以材料原文为准写正文，冲突点连同行号写入 `uncertainty` + `human_review` |
| 材料超长 | extract 行数超单次读取预算（如单文件 > 2000 行） | 按提纲条目需要分段抽取阅读；materials_index.json 覆盖全部文件；未读部分在 `uncertainty` 声明限制 |
| 字数/文体约束无法满足 | check 报「字数超出指定范围」或材料不足以支撑指定范围 | 字数不足：禁止注水（无依据扩写会被 defensive/numeric 通道拦），写明限制交 partial；超出：删减 comment/interpretation 段，不动有证据段落 |
| 交付契约字段缺失 | build 合并 output_contract 后仍有 null | 缺项写入 `uncertainty`，交 partial；不留空冒充完成 |

## 失败与部分结果

任何阶段失败：`status="partial"`，`outputs` 指向已生成的最好正文，`uncertainty` 写明缺什么、为什么；绝不删除诚实中间结果，绝不把待核实疑问改写为既定缺陷来“凑完整”。

## 自查（提交前）

1. `check` 无 fail（或已转化为显式标注的缺口）；2. `readback_report.json` 中无 `unsupported(无依据退让,须删)` 条目；3. `result.json` 含 output_contract 全部字段 + case_id + status/sources/uncertainty；4. `discussion.md` 为纯正文（无来源表/自评表），字数在范围内；5. `python3 bench/bench_run.py` 全绿。

## 最小调用示例

见 `examples/EXAMPLE.md`（自拟短材料演示 extract→提纲登记→check→build 全流程；非正式案例结果）。
