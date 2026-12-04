# 修订说明（对齐评分细则）

## v3（本轮：增补修正，保留已验证机检；bench 9/9 → 24/24 全绿）

- 实际效果(40)：「判断本课题是否做对」三条件全部机检化并纳入 bench——
  逐字引文回原文（变异：编造引文必 fail）、定位到句或字段（变异：loc 位置错配必 fail）、
  真算不编造（变异：正文数值不在证据引文中必 fail）；extract→check→build 闭环跑通进 bench
  （正向：合规稿零误杀 + 产物齐备含 case_id）。原 write_tool 9 项用例全部保留未动。
- 使用增益(25)：新增 `write_tool.py gain` 双模式——
  计算模式 `gain --baseline <运行目录> --skill <运行目录> --out gain.json` 从两次真实运行的
  result.json/check_report.json 复算对照块（time_seconds/rework_items/rewrite_rounds/check_fails + delta），
  校验模式 `gain <result.json>` 强制 same_input/same_permission 与双侧指标齐备，对照不公平即 fail。
- 创新增益(15)：题面五个「可选择的突破方向」逐一落到纯标准库命令（SKILL.md v3 映射表）；
  新增 `write_tool.py cite_audit`——作者/年份/期刊/DOI 齐备与格式（fail）、
  装饰性引用/过度引用/年份错配（warn），对齐「引得对」的识别要求。
- 可靠体验(10)：异常处置表改为「失败情形｜识别信号｜具体动作」三列，逐条覆盖题面点名的
  材料缺图注、图表与正文冲突、文献取不到全文、材料超长、引用格式不认识，外加编译/工具缺失。
- 生态贡献(10)：SKILL.md / templates/manuscript_spec.md（新增引用审计与 gain 对照块规格）/
  examples/EXAMPLE.md / bench/bench_run.py（24 项）/ REVISION.md 齐全，均可独立复用。

## v2（历史保留）

- 实际效果(40)：新增 `write_tool.py claim_check`——论断-引用回路机检，重点抓**数值论断（样本量/百分比/剂量/P 值）无引用**与悬空引用，对应「每条事实性论断能否指回具体材料位置和文献条目」。`structure` 查必需章节无缺无空，对应「是否覆盖关键章节」。
- 使用增益(25)：`gain` 对照成稿时间与返工条目。
- 创新增益(15)：论断与引用绑定、章节缺项检测、材料-图表-正文三向一致。
- 可靠体验(10)：5 行异常表（缺图注/图表冲突/文献取不到/材料超长/引用格式）。
- 生态贡献(10)：`templates/manuscript_spec.md` 章节契约与引用绑定规则。
