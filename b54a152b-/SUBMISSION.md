# SUBMISSION.md — grounded-discussion-drafting

challenge: challenge-b54a152b（科研写作｜讨论起草中的冗余防御性表达预防）

## 好任务

本 Skill 面向“依据研究记录与讨论提纲起草论文讨论部分”这一类任务：

- **适用对象与场景**：结果已出、记录已整理，需要把材料和合作者提纲变成一版可继续打磨的讨论初稿的研究者；提纲条目的来源状态（已核实/待核实/建议）已知或可按材料判定。
- **典型输入**：研究记录（txt/md/csv 等）、来源状态明确的讨论提纲、文体与字数范围要求。
- **期望产出**：指定文体与字数范围内的完整讨论正文（纯正文，不附来源表/自评表），其中研究事实、待核实问题、未来建议三分开；设计边界、阴性结果、真实限制按证据保留。
- **明确不处理**：无材料的自由创作；材料外科学问题的裁决（冲突只留档给作者）；结果/方法等讨论以外章节的撰写。
- **为什么值得做**：冗余防御性表达是讨论初稿的高频真实病灶——待核实疑问被写成既定缺陷、无依据退让稀释有依据的发现；事后由作者逐条翻记录核对的成本远高于起草时防住。该问题有明确输入输出、可机检验收，适合做成可复用 Skill。

## 好作品

- **入口 `SKILL.md`**：frontmatter（name/description）+ 预算纪律 + 八步标准流程（读题占位 → extract → 提纲登记 → draft → check → build → gain → 收尾）+ 判据-命令映射 + 异常处置表。
- **`scripts/discussion_tool.py`**（纯标准库，四合一）：
  - `extract`：材料行号化（L0001）+ materials_index.json；
  - `check`：六类机检——逐字引文回原文、loc 行区间定位、正文数值不编造（年份豁免）、提纲来源三分类处置（unverified 写成事实/缺陷即 fail、recommendation 写成事实即 fail、dropped 须 justification）、防御性表达回读（无证据 fail/有证据必要限定放行/主张段有证据 warn）、字数范围与正文纯净；
  - `build`：discussion.md（纯正文）+ readback_report.json（防御性措辞逐句处置 + 提纲处置汇总）+ result.json（并入 output_contract 字段名，缺项写 uncertainty）；
  - `gain`：同输入同权限同预算对照块的计算与校验（time_seconds/rework_items/rewrite_rounds/check_fails/defense_flags + delta）。
- **`templates/discussion_spec.md`**：提纲来源状态契约、段落 kind 契约、防御性表达处置矩阵、gain 规格——可被他人在新案例上直接复用。
- **判断规则核心**：不按否定词数计分，只问“这句限定有没有材料依据”；待核实提纲只能 open_question 或带理由 dropped，从结构上堵死“疑问写成缺陷”。
- **复用到新案例**：替换材料与 draft.json 即可，工具不绑定学科；文体/字数经 style 字段注入。

## 好效果

实际做过的验证（均可在本包内复算）：

- `python3 bench/bench_run.py` **19/19 全绿**（退出码 0），覆盖：
  - 正向零误杀：合规稿（含带证据的 limitation“外推存在局限”、negative_result 等防御性措辞）check 退出码 0；主张段有证据的防御性措辞仅 warn 不拦；
  - 变异必命中：编造引文（未回原文）、loc 位置错配、正文数值编造、无依据退让、待核实提纲写成缺陷、建议写成事实、来源状态未识别、静默丢弃已核实边界、字数不足、正文夹带来源/自评表、缺 finding 段，全部 exit 1 且报错命中；
  - 闭环：extract→check→build 产物齐备，discussion.md 纯正文（无“来源表/evidence”字样），readback_report 将必要限定记为 kept_necessary，result.json 含 case_id；gain 计算可复算（delta 逐项核对）且不公平对照（权限不一致/指标空）必 fail。
- `examples/EXAMPLE.md` 用自拟短材料演示了全流程的输入、调用与预期行为。

限制（如实说明）：

- 防御性措辞识别基于标记词表，词表外的委婉退让靠 readback_report 人工兜底；
- 未在平台固定案例 C01–C03 上跑过正式评测（案例由平台提供），未编造任何基准分数；gain 对照块的真实基线以平台对照为准。
