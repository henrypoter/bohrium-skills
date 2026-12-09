# 10 道 search+library 赛题判据 → 产品能力与命令映射

产品 `lit-search` 的需求基线。左列是赛题原文判据（12 月赛 Period 5 search 与 library 赛道），右列是产品化后的可执行命令。赛题的题面专用性已剥离。

| 赛题 | 原题 | 题面判据 | 产品能力 | 引擎命令 |
|-|-|-|:-:|-|
| search-q1 | 文献筛选与智能排序 | 相关性三态判定、逐条理由带摘要证据、冲突处理 | S1 | `screen` |
| search-q1 | | 排序稳定可解释、同分处理 | S1 | `rank` |
| search-q4 | 检索覆盖率与遗漏分析 | 参考集冻结、命中判定、漏检分类、覆盖率实算 | S1 | `coverage` |
| search-q2 | 多数据库联合检索 | 标识符归一、去重判定可解释、合并优先级 | S2 | `dedup` |
| search-q2 | | 来源回溯：来源库/请求参数/原始片段/字段来源 | S2 | `provenance` |
| search-q3 | 最新文献发现与追踪 | 水位快照、时间窗时区、重跑幂等、提醒分类 | S2 | `increment` |
| search-q5 | 文献研究质量评价 | 维度条目化、证据定位、偏倚四态、分级阈值 | S3 | `quality` |
| search-q6 | 专利与技术文献检索 | 号码规范化、同族归并、法律状态来源、风险分级 | S3 | `patent` |
| library-q1 | 科研资料库与文件管理 | 入库哈希一致、命名规范、版本链完整 | S4 | `archive` |
| library-q2 | 文献与资料自动分类 | 归属依据、标签同义归并、命名降级、幂等、删除保护 | S4 | `classify` |
| library-q3 | 科研知识库问答 | 论断-引用一一对应、坐标回查、不确定性分级 | S4 | `qa` |
| library-q4 | 阅读批注与知识沉淀 | 批注类型区分、来源定位、关联依据 | S4 | `notes` |
| 横切 | | 五要点交付报告 / 使用增益 | 横切 | `audit` / `gain` |

## 五要点（audit 契约）

`result.metrics.five_points` 必须逐项声明并带 `evidence` 指针：
screening_evidenced（screen_report.json）/ coverage_replayable（coverage_report.json）/ multisource_traceable（provenance_report.json）/ quality_graded（quality_report.json）/ library_consistent（archive_report.json）。

## 复用来源与署名

- `envelope`/`stat`：复用自产品族（改 TOOL 名）。
- `searchkit`：dec-search-q1（verdict/理由回查/排序）+ q4（覆盖率实算/漏检分类）+ q2（去重归一化）。
- `trackkit`：dec-search-q2（来源回溯）+ q3（水位/时区/幂等）+ q5（质量维度/偏倚四态/分级规则）+ q6（专利号/同族/法律状态）。
- `shelfkit`：dec-library-q1（哈希/版本链/防逃逸）+ q2（标签同义/命名降级/删除保护）+ q3（引用回查/不确定性）+ q4（批注类型/关联依据）。
- `deliver`：产品族框架改写。

## 构建期修复的真实缺陷

1. **assessment 模板枚举与引擎不一致**（bench 抓出）：模板写 `low_risk|some_concerns|high_risk`，引擎接受 `low|moderate|high_risk`，且模板漏必填 `grading_rule`——照模板填写必被误判。修复：模板对齐引擎枚举并补字段；bench 固化回归（spec_assessment_enum_matches_engine）。
2. **classify NOT_IDEMPOTENT 的 expected/actual 写反**：改为 expected=实算值、actual=声明值，与全族惯例一致。

## 参考实现中规避的缺陷（子代理发现，仅记录）

q4 covercheck 只校验声明一致性不实算（本引擎改为独立实算）；多份参考 json.load 无异常封装/文件句柄不关闭；q2/q3 dedup 近似匹配 O(n²) 且 next() 裸抛 StopIteration；q4 annotation_tool 弱依据判定可被长文本绕过；q6 专利号位数未按国别校验（文档化近似）。
