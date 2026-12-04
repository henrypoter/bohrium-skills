# 073af7d3-research-frontier-trend

研究前沿与趋势分析 Skill：专用工具 + 六项机检闭环（纯标准库）。

## 结构
- `SKILL.md` — 工作流与调用说明
- `scripts/trend_tool.py` — schema / trend_check / yearstats / quote_check / coverage / gain_report
- `templates/trend_spec.md` — 口径与表格模板
- `examples/` — 最小示例（输入 + 示意输出，标明为示例；输入已通过全部机检）
- `bench/bench_run.py` — 28 项自测：正向零误杀 + 变异必命中 + 闭环

## 运行
```bash
python3 bench/bench_run.py                                        # 全绿 = 工具自洽
python3 scripts/trend_tool.py yearstats /app/output/result.json   # 单个机检
```
依赖：Python3 标准库，无网络、无第三方包。

## 机检 ↔ 题面对照
| 题面判据 | 机检 |
|-|-|
| 趋势由可核对年度分布支撑 | yearstats（真算+方向冲突+无支撑抓取） |
| 演化说清何时因何变化 | trend_check（stage+period+trigger）+ coverage（terms 换皮） |
| 代表作覆盖各阶段、口径可说明 | coverage（why+criteria+未覆盖抓取） |
| 空白有排除证据非检索遗漏 | trend_check（gaps.evidence） |
| 逐字引文回原文、定位到句/字段 | quote_check |
| 同输入同权限增益、真算不编造 | gain_report（重算对账） |
| 闭环跑通 | bench 闭环用例（六项全绿 / 坏结果定位失败环节） |
