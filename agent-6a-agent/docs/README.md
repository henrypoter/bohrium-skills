# 多步骤数据分析闭环 Skill（multistep-analysis-pipeline v1.0.0）

把"原始表 → 可交回报告"的多步骤编排做成可机检闭环：导入、清洗、统计、可视化、报告五段在同一环境串通，任何一步口径走偏即被对应机检闸阻断。

## 文件清单

| 路径 | 用途 |
|-|-|
| `SKILL.md` | Skill 本体：用途、调用方式、五段流程、异常处置表、result.json 契约 |
| `scripts/pipeline_tool.py` | 纯标准库工具（12 命令，见下）；Python ≥3.8，无第三方依赖 |
| `templates/` | rules/stats_spec/figure_spec/report_template/pipeline_manifest 骨架 |
| `examples/minimal/` | 合成最小示例（输入+实际跑出的示意输出，非正式案例答案） |
| `bench/bench_run.py` | 正向零误杀 + 变异必命中回归（当前 50/50） |

## 机检命令清单

| 命令 | 题面对应 | 通过/阻断 |
|-|-|-|
| `profile CSV` | 数据导入画像（方向1） | 空表/损坏/编码/权限即 `EMPTY_TABLE/FILE_CORRUPT/ENCODING_UNKNOWN/PERMISSION_DENIED` |
| `align L R --left-key K1 --right-key K2` | 字段对齐（方向1） | `COLUMN_MISSING/ALIGN_BLOCKED`（键冲突带行号原值） |
| `impact rules.json --input C --out O --log L` | 清洗影响留痕（方向2） | 逐规则行数/原值/分布留痕，断言无静默丢行 |
| `stats spec.json --csv C` | 统计与前提校验（方向3） | Welch t/ANOVA+Levene+偏度+Bonferroni；`DIVISION_BY_ZERO/INSUFFICIENT_SAMPLE/DESIGN_MISMATCH/TYPE_MISMATCH` |
| `chart spec.json --csv C` | 图表选型回算（方向4） | `CHART_TYPE_MISMATCH/CHART_VALUE_MISMATCH/ERROR_BAR_MISMATCH/AXIS_TRUNCATION` |
| `backfill tpl.md --stats S --out R --audit A` | 报告数字回填（方向5） | `REPORT_SLOT_UNRESOLVED` 不产报告；三方哈希留痕 |
| `dbcheck DB --query SQL` | 数据库只读核对 | `DB_CONNECT_FAILED/PERMISSION_DENIED/QUERY_NOT_READONLY/DB_SCHEMA_ERROR/QUERY_EMPTY` |
| `pipeline manifest.json` | 五段闭环 | `STAGE_ORDER_INVALID/HASH_MISMATCH/CHAIN_BROKEN/ROW_LINEAGE_MISMATCH` |
| `schema/audit R.json [--stats S]` | 交付总闸 | 契约、哈希真实、evidence 定位到句/字段、引文逐字回原文、聚合同源复算、状态诚实 |
| `gain B.json S.json` | 使用增益对照 | 同 case_id+同快照/同输入哈希才算增量，否则 `GAIN_UNFAIR_COMPARISON` |
| `selftest` | 数值例程自检 | t/F 尾概率已知值 |

## 使用与验收

```bash
python3 bench/bench_run.py   # 期望 total 50/50
```

按 `SKILL.md` 第 2 节顺序执行五段命令；输出契约见 SKILL.md 第 4 节。
边界：统计限 Welch t/单因素 ANOVA；图表校验限声明式 spec；数据库限 SQLite 只读；
平台三案例（Concrete/Iris/Wine 快照与 SQLite）的正式对照成绩由平台生成，本仓库不含预制答案与白板。
维护：新增规则/图型须同步补 bench 正向+变异各至少一项。
