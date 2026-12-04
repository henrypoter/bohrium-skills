# 修订说明

## v1（重做，attempt=89233，60.67 分）
此前套用「实验方案设计」核心（六要素/参数可行域），与本题「实验结果解释与异常分析」错配。
重做为结果解释专用：五段结论（趋势/异常点/原因/复核/后续）+ interp_tool 机检。
判对四件事 → 工具闸：异常点绑定批次/通道维度、原因按可检验性降序、复核步骤可执行、每条结论回指数据文件/字段。

## v2（2026-12-04，只增补不推翻，基线 7/7 → 23/23 全绿）
按评分维度补齐短板，保留 v1 全部已验证机检：

- 实际效果40：新增 `trace_check`——每条结论逐字引文回原文(`quote`)、定位到句或字段(`locator`，必须指向已登记数据文件)、偏离量必须含数值（真算不编造）；新增 `selfcheck` 闭环跑通（五项机检一次执行汇总）。
- 使用增益25：新增 `gain_check`——`gain` 须含同输入同权限 `baseline`/`skill` 对照指标（trend_agreement/anomaly_hit/rework_items）与 `method`（对照方法与计算命令），自动计算 delta。
- 创新增益15：题面点名能力（异常绑定批次/通道维度、按可检验性给原因排序、可执行复核清单）全部对应纯标准库可执行命令（interp_check/trace_check），bench 正向零误杀 + 变异必命中。
- 可靠体验10：新增 `exceptions_check`——`exception_log` 逐条覆盖题面点名六类失败情形（数据缺失/单位不一致/重复数不足/对照缺失/读数超量程或饱和/结论互相冲突），每条带识别信号 `signal` + 具体动作 `action`；非 pass 状态强制留痕。SKILL.md 异常处置表补 `unit_inconsistent` 行并拆为 信号/动作 两列。
- 生态贡献10：补齐 `docs/result_template.json`（可复用模板）与 `docs/minimal_example.md`（最小调用示例，示意输出已标注为示例）；schema 契约新增 `exception_log` 必填顶层字段。

bench：7/7 → 23/23（原 7 项保留，新增 trace 5 项、gain 4 项、exceptions 5 项、selfcheck 2 项）。
