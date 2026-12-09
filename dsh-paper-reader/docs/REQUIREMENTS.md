# 9 道 reading 赛题判据 → 产品能力与命令映射

产品 `paper-reader` 的需求基线。左列是赛题原文判据（12 月赛 Period 5 reading 赛道），右列是产品化后的可执行命令。赛题的题面专用性已剥离。

| 赛题 | 原题 | 题面判据 | 产品能力 | 引擎命令 |
|-|-|-|:-:|-|
| q1 | 文献文档解析 | 章节与版式结构识别、多级层级保留、段落回链 | P1 | `parse` |
| q1 | | 串栏错行检测、页眉页脚残留 | P1 | `parse` |
| q5 | 公式解析 | 公式编号、变量首次定义位置、区分定义来源三类 | P1 | `formula` |
| q5 | | 数值核验：代入检查、数量级错误、中间值 | P1 | `formula --numeric` |
| q2 | 科研图表解析 | 数据点坐标、统计声明一致、子图编号关联 | P1 | `chart` |
| q3 | 文献翻译 | 译文核验：数字/单位/公式/图表编号/否定/限定保留 | P2 | `translate` |
| q3 | | 术语一致性：全篇锁定同一译名 | P2 | `glossary` |
| q4 | 多文档比较 | 共同字段抽取：统一字段、取值规则、来源标记 | P2 | `compare` |
| q4 | | 方法条件对齐：可比性三态判定 | P2 | `align` |
| q4 | | 结论一致性与冲突归因 | P2 | `conflict` |
| q6 | 论文复现 | 复现清单：材料/环境/参数三类取值依据、缺失状态 | P3 | `repro` |
| q6 | | 结果比较：口径/容差/分级结论 | P3 | `reprodiff` |
| q8 | Nanopublication | 断言拆解：单一可验证、条件保留、证据绑定、来源元数据 | P3 | `nanopub` |
| q9 | 知识图谱构建 | 实体对齐、关系有证据、来源绑定、增量更新 | P3 | `kgcheck` |
| q9 | | 图谱查询：结果带证据、无法确定的关系标记 | P3 | `kgquery` |
| q7 | 文献数据清洗 | （与 dsh-data-analysis 能力重叠，不重复覆盖） | — | — |
| 横切 | | 五要点交付报告 / 使用增益 | 横切 | `audit` / `gain` |

## 五要点（audit 契约）

`result.metrics.five_points` 必须逐项声明并带 `evidence` 指针：
parse_faithful（parse_report.json）/ translation_faithful（translate_report.json）/ comparison_aligned（compare_report.json）/ reproduction_graded（reprodiff_report.json）/ knowledge_grounded（nanopub_report.json）。

## 复用来源与署名

- `envelope`/`stat`：复用自产品族（改 TOOL 名）。
- `parsekit`：dec-reading-q1 check_result.py（结构核对）+ q5 verify.py（代入管线）+ q2 chart_tool.py（范围判定）。
- `comparekit`：dec-reading-q3 term_tool.py（译文核验词表）+ validate_result.py（逐字回查）+ q4 validate_and_render.py；滑窗判定模式复用 dsh-sci-writing texkit。
- `evidkit`：dec-reading-q6 reprokit.py + q8 nanopub_check.py + q9 kg_check.py/kg_core.py。
- `deliver`：产品族框架改写。

## 构建期观察（bench/子代理记录）

1. 未发现引擎级真实 bug（bench 46/46 一次通过）。
2. 调度器小瑕疵（产品族共用，记入限制）：`--out` 文件已存在时 audit 不覆盖旧信封；gain 不支持 `--out` 持久化（产物靠 stdout 重定向）。
3. 参考实现中发现但未引入本产品的缺陷（仅记录）：check_result.py 数字子串匹配可假阳性；verify.py log/ln 底数不一致；formula_parse.py msub 基底非 mi 时静默丢符号；nanopub_check.py casefold 长度变化致偏移错位 + O(n²) 循环；reprokit.py 三值链冲突漏报。
