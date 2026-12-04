# 趋势分析规格（trend_spec.md）

## 口径（先锁定）
| 项 | 约定 |
|-|-|
| 时间窗 | 例：2018–2024 |
| 指标 | 发文量 / 主题占比 / 技术成熟度 |
| 年度分布 | 按 publication year 计数，注明口径（在线发表/见刊/预印本） |
| 版本 | analysis_version，口径变化写 change_log |

## 记录字段
records[]：id / title / year / topic / text（原文关键句，供引文逐字回链）

## 趋势论断表
| trend_id | 论断 | 年份区间 | direction | record_id | 位置(句/字段) | quote(逐字) | 拐点/因由 |
|-|-|-|-|-|-|-|-|
| T1 | 机制X上升 | 2018-2024 | rise | R12 | 图2 | "出现拐点" | 2021 标志性工作 |

## 主题演化
每阶段给 stage + period + trigger + terms（该阶段主题词）；各阶段 terms 不可全同（换皮≠演化）。
覆盖不到的阶段用 rep_note 说明。

## 代表作
每篇 period + record_id + why + criteria（入选口径：各阶段方法首创+该阶段峰值+跨阶段引用，不只看总被引）。

## 空白判定
每条 gap 给 evidence：检索式 + 库 + 命中数 0 + 日期，区分「排除证据空白」与「检索遗漏」；
无法排除的范围写 unchecked。

## 增益对照
gain：baseline_traceability / skill_traceability / protocol / command / inputs_identical / permissions_identical。
声明值必须能被 `gain_report` 重算复现。
