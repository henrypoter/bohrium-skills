# 修订说明（对齐五维评分构建计划）

## v1（从零构建，bench 24/24 全绿）

- 实际效果(40)：题面「判断本课题是否做对」判据全部机检化并纳入 bench——
  逐字引文回原文（变异：编造 target_quote/材料引文必 fail）、定位到句或字段
  （变异：loc 位置错配、材料 L 行号错配必 fail）、真算不编造（变异：修订稿新造数值必 fail，
  年份豁免）、闭环跑通（extract→scan→revision→verify→report→schema 正向用例）；
  另加两条题面特有硬约束：必要限定被删必 fail（R2）、声称删除却仍在稿/kept 擅改文本必 fail（R4 可复核性）。
- 使用增益(25)：`defense_tool.py gain` 双模式——计算模式从两次真实运行的
  result.json/verify_report.json 复算对照块（time_seconds/rework_items/rewrite_rounds/
  verify_fails/edits_declared + delta），校验模式强制 same_input/same_permission/same_budget
  与双侧指标齐备，对照不公平即 fail；result.json 含 gain 字段与计算命令。
- 创新增益(15)：题面点名的三个切入环节逐一落到纯标准库命令——
  问题定位（scan：三类防御表达候选+protected_hints+conflict 标记）、
  最小必要修改（locate + keep/kept 机制 + verify 强制「声明=实际」）、
  改后证据核对（verify 五通道 + 修订稿残留防御表达扫描提示）。
- 可靠体验(10)：异常处置表「失败情形｜识别信号｜具体动作」三列，逐条覆盖题面点名的
  材料缺失、平台故障、原稿可保持（kept）、忠实翻译、授权外保留文本，
  外加材料超长、编辑要求与研究记录冲突、数值无出处。
- 生态贡献(10)：SKILL.md（frontmatter name+description）、templates/revision_spec.md、
  examples/EXAMPLE.md、bench/bench_run.py（24 项：正向 10 零误杀 + 变异 14 必命中）、
  docs/README.md、SUBMISSION.md（好任务/好作品/好效果）齐全，均可独立复用。
