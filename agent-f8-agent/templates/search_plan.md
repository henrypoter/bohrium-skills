# 检索计划模板（对应 search_plan.steps[]）

每一步必须可机检：检索式非空、来源范围非空、停止条件非空、依赖步骤排在本步之前、不得与其他步骤「同检索式+同来源」。

| step_id | subquestion_id | query（检索式） | source_range | stop_condition | depends_on | parallelizable_with |
|-|-|-|-|-|-|-|
| S1 | SQ1 | 关键词 空格连接 | pubmed,cnki | 证据饱和即停：≥3 条独立来源且结论一致，或连续 2 轮追加无新增来源 | （前置：无） | S3 |
| S2 | SQ1 的下游 | … | pubmed | 同上 | S1 | — |

规则：
1. 前置检索（被依赖的步骤）必须先执行；互相无依赖的步骤标 `parallelizable_with` 可并行。
2. 停止条件写进每一步并执行；不为低边际收益追加检索。
3. 检索为空：放宽一次检索词并记录新参数；仍空则子问题标 `unresolved`，空白条目 `basis` 挂本步骤号。
4. 工具报错/限流：退避重试 ≤3 次并写入 `tool_call_log.retries`。
