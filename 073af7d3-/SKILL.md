---
name: research-frontier-trend
description: 研究前沿与趋势分析：从文献年度分布提炼可核对的时间趋势，主题演化说清何时因何变化，代表作覆盖各阶段，研究空白有排除证据，每条趋势判断回链文献并逐字引用可回原文
---

# 研究前沿与趋势分析

## 用途与边界
从一批文献提炼**可核对**的前沿趋势：时间趋势、主题演化、阶段代表作、研究空白。每条趋势判断必须回链文献与年份，引文须逐字可回原文。不适用：无时间信息的纯主题综述、凭空预测未来。

## 调用
- 输入：`/input/case.json` + 带年份的文献集 + `task.md`
- 输出：`/app/output/result.json` + 趋势分析正文
- 工具：`scripts/trend_tool.py`（6 个机检命令，纯标准库）
- 模板：`templates/trend_spec.md`；最小示例：`examples/minimal_example.md`

## 机检命令（写完每一步立即跑，全绿才交）
```bash
python3 scripts/trend_tool.py schema       /app/output/result.json  # 契约字段
python3 scripts/trend_tool.py trend_check  /app/output/result.json  # 趋势时间+引用+定位;演化stage+period+trigger;空白证据
python3 scripts/trend_tool.py yearstats    /app/output/result.json  # 年度分布真算;方向冲突;孤立尖峰vs拐点
python3 scripts/trend_tool.py quote_check  /app/output/result.json  # 引文逐字回原文;定位到句/字段
python3 scripts/trend_tool.py coverage     /app/output/result.json  # 代表作覆盖各阶段+入选口径;术语换皮
python3 scripts/trend_tool.py gain_report  /app/output/result.json  # 同输入同权限增益;重算校验防编造
```

## 工作流

### 0. 离线优先（本题关键）
趋势分析**以题目提供的带年份文献集为准**，年度分布、演化、代表作、空白全部从给定文献集产出，**不依赖实时联网检索**。实时检索仅作可选增强：网络不可用/权限不足时直接走离线路径，不中断、不报错。文献集年份字段缺失时标 `unknown` 并注明该年份统计可能低估。

### 1. 先锁口径
趋势分析最怕「口径漂移」。先写清：时间窗、按什么指标（发文量/主题占比/技术成熟度）、年度分布如何算（在线发表/见刊/预印本）、文献覆盖范围。`analysis_version` 记录口径版本，口径变化写入 `change_log`。

### 2. 年度分布真算（趋势的地基）
records 里给每篇 `id/title/year/topic/text`（text 留原文关键句，供引文回链）。跑 `yearstats`：得到真实年度分布、逐年增速、拐点候选、孤立尖峰（须人工确认是离散波动还是真实拐点）、主题首现/峰值年。**趋势判断必须由分布支撑**：`year_range` 内无记录的论断直接被抓；声明 `direction` 与分布冲突按分布改写。年度样本过少（low_sample_years）合并相邻年份或标"低样本"，不强行画趋势。

### 3. 每条趋势论断挂时间 + 逐字引用 + 句级定位
每条 `trends[]` 必须有 `year_range` + `citations[]`：`record_id` + `location`（页/段/图/表/字段）+ `quote`（**逐字**摘自源 record 文本）。`trend_check` 抓：趋势无时间、悬空引用、缺定位；`quote_check` 抓：编造引文、定位不到句级。五类清零才交。

### 4. 主题演化：分阶段，说清"何时因何变化"
`evolution[]` 每阶段给 `stage` + `period` + `trigger`（标志性工作/技术突破）+ `terms`（该阶段主题词）。不做"早期→发展→成熟"的空套：各阶段 `terms` 不能全同（术语换皮≠演化，`coverage` 机检）。术语漂移/同名异义在 `uncertainty` 里说明。

### 5. 代表作覆盖各阶段，口径可说明
`representative_works[]` 每篇给 `period` + `record_id` + `why` + `criteria`（入选口径：如"各阶段方法首创+该阶段时间分布峰值+跨阶段被后续方法引用"，**不只看总被引**，避免漏掉长尾中的方法首创）。覆盖不到的阶段在 `evolution[].rep_note` 里说明原因。

### 6. 研究空白：有排除证据，不是检索遗漏
`gaps[]` 每条给 `evidence`——写清检索式 + 库 + 命中数 0 + 检索日期，证明「确实没有」；同时给 `unchecked` 列出未能排除的范围。空白无排除证据降级为"疑似空白"并注明需补检。

### 7. 增益对照（同输入同权限，真算）
同 case、同文献集、同权限，基础 Agent vs 本 Skill 各跑一次，填 `gain`：`baseline_traceability` / `skill_traceability` / `protocol` / `command` / `inputs_identical` / `permissions_identical`。`gain_report` 会本地重算 skill 端回链率，声明值与重算不符直接失败——增益必须真算，不得编造。除回链率外可同时报：拐点归因准确率、人工核对条数（放 `gain` 扩展字段）。

### 8. 异常处置（识别信号 → 具体动作）
| 异常 | 识别信号 | 动作 |
|-|-|-|
| 检索为空 | records 空 | status=failed，写明检索式与空命中，不编造文献 |
| 年份缺失/非法 | year 空或越界 | `yearstats` 计入 unknown_year_records，标"该年统计低估"，只做主题归纳 |
| 年度样本过少 | low_sample_years | 合并相邻年份或标"低样本"，不强行画趋势 |
| 孤立尖峰 | isolated_spikes 非空 | 先判离散波动，确认有标志事件才称拐点 |
| 口径难对齐 | 在线/见刊/预印本年差 | 并列多口径分别报告，不无依据取舍 |
| 趋势与分布矛盾 | trend_direction_conflicts | 以分布为准改写论断 |
| 主题严重歧义/同名异义 | 同 term 跨年语义不同 | 拆 topic 加限定词，漂移写入 uncertainty |
| 文献量爆炸 | records 超人工核对上限 | 时间窗切片+每窗代表作，全量只做统计，注明覆盖边界 |
| 证据互相冲突 | 同年同题结论相反 | 并列冲突双方，写入 uncertainty，不强行下结论 |
| 空白无排除证据 | gaps 缺 evidence | 降级"疑似空白"，注明需补检 |
| 网络不可用/检索失败/权限不足 | 请求失败/403/超时 | 走离线路径用给定文献集完成，不中断不报错，sources 注明降级 |

### 9. 诚实输出
status 只能 pass/issues/partial/failed；partial 必须在 `unchecked` 写清限制；材料缺失、无法判断、运行失败分别说明。

## result.json 契约
```json
{"case_id":"","status":"pass|issues|partial|failed","analysis_version":"v1",
 "records":[{"id":"R1","title":"","year":2020,"topic":"","text":"原文关键句"}],
 "trends":[{"id":"T1","text":"","year_range":"","direction":"rise|fall|flat",
            "citations":[{"record_id":"R1","location":"图2","quote":"逐字原文"}]}],
 "evolution":[{"stage":"","period":"","trigger":"","terms":["..."],"citations":[{"record_id":"","location":""}]}],
 "representative_works":[{"period":"","record_id":"","why":"","criteria":""}],
 "gaps":[{"text":"","evidence":"检索式+库+0命中+日期"}],
 "gain":{"baseline_traceability":0.0,"skill_traceability":0.0,"protocol":"","command":"",
         "inputs_identical":true,"permissions_identical":true},
 "unchecked":[],"sources":[],"uncertainty":[],"change_log":[]}
```

## 底线
趋势由年度分布支撑、每条判断回链文献与年份且引文逐字可回原文、演化有阶段与触发、空白有排除证据、增益同输入同权限真算。不画无依据的曲线，不把检索遗漏说成研究空白，不把术语换皮当成新兴主题。
