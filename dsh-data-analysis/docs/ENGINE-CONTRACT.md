# datakit 引擎接口契约（v1.0）

产品：`data-analysis` —— 可自我核对的科研数据分析工作台（DSH 插件）。
引擎：`skills/data-analysis/scripts/datakit.py`，**纯 Python 3 标准库**，零第三方依赖、零网络。

## 全局铁律（沿用 figkit/litkit 同源契约）

1. **绝不 traceback**：`main()` 外层 `try/except BaseException`，异常转 JSON 错误。
2. **stdout 恒为单个 JSON 信封**；退出码 `0`=通过 / `1`=违例命中 / `2`=用法或环境错误。
3. **诚实降级**：无法核对写 `unchecked[]` 带原因；缺字段 `null`+`reason`；**绝不编造数字**。
4. **每个数字可回算**：所有统计量、清洗计数、报告数字都须由引擎从真实数据算出并留痕（方法/参数/版本）。
5. **过程可复跑**：清洗规则外置为可读配置，记录输入哈希、依赖、随机种子、运行日志。
6. **AI 优先**：命令失败给 `next_actions` 人工接管路径。

## 统一返回信封
`{tool:"datakit", command, version, status, summary, metrics, violations[], unchecked[], next_actions[], artifacts[], sha256, counts}`

## 需求 → 命令映射（4 道 analysis 赛题判据）

| 赛题判据 | 产品能力 | 命令 |
|-|-|-|
| q1 缺失值/异常值按字段规则处置 + 理由（未检测/低于检出限/录入缺失/真值0） | D1 数据清洗 | `clean` |
| q1 重复记录按真实主键识别 + 近似重复（大小写/空格/单位写法）+ 保留依据 | D1 | `dedupe` |
| q1 格式/单位转换可逆或留映射表，不静默丢精度 | D1 | `convert` |
| q1/q4 字段级质量报告（缺失率/异常条数/重复组/转换记录）与结果表一致 | D1 | `profile` |
| q4 多表/多来源导入，字段名不一致/类型混淆/跨表主键对不齐 → 可核对字段映射 | D1 | `align` |
| q2 按分布/样本量/设计筛查选检验（不证明正态，只筛查） | D2 统计分析 | `recommend` |
| q2 描述+推断统计+效应量+CI，非参数区间标近似或固定种子 bootstrap | D2 | `infer` |
| q2 结果解释：区分统计显著与实际意义，结论绑定效应量 | D2 | `infer --explain` |
| q3 图表选择按数据类型/目的 + 不推荐原因 | D3 可视化 | `vizspec` |
| q3 渲染 SVG 图（误差线定义/显著性标记/单位/图例） | D3 | `render` |
| q3 可读性检查（字号/色盲友好/灰度可辨/误差线定义） | D3 | `readability` |
| q4 五段流水线串通（导入→清洗→统计→可视化→报告），检查点留痕 | D4 流水线 | `pipeline` |
| q4 报告数字回填，正文数字/表格/图形同源可回算 | D4 | `report` |
| q4 数据库字段核对（SQL 产物字段 vs 题面要求字段） | D4 | `dbcheck` |
| q4 每步影响记录（行数/分布变化，避免静默丢数据） | D4 | `impact` |
| 横切：交付契约+哈希+状态诚实 / 增益公平 / 模板 / 自检 | 横切 | `audit` / `gain` / `spec` / `selftest` |

## 子命令清单（18 个）

### D1 数据清洗
- `profile --csv data.csv [--dictionary dict.json] --out profile.json`：字段级剖析（类型/缺失率/分布/量纲/单位推断/重复组计数）。→ q4 profile + q1
- `clean --csv data.csv --rules rules.json --out cleaned.csv --audit clean_audit.json`：按外置规则执行清洗（缺失填补/标记、异常保留/剔除/盖帽、类型转换），每步记录行数变化与动作理由。→ q1 plan+convert 合并
- `dedupe --csv data.csv --key id [--retain latest] --out report.json`：主键重复+近似重复识别（大小写/空格/单位写法归一），明确保留哪一条及依据。→ q1 dupes
- `align --left a.csv --right b.csv [--spec align.json] --out mapping.json`：跨表字段名映射、类型对齐、主键覆盖率核对。→ q1 keys + q4 align
- `convert --csv data.csv --plan conv.json --out converted.csv --audit conv_audit.json`：编码/日期/单位/有效位转换，输出映射表保证可逆或不丢精度。→ q1 convert

### D2 统计分析
- `recommend --csv data.csv --spec analysis.json`：按分布筛查（偏度/峰度/IQR）、样本量、设计结构（独立/配对、两组/多组）推荐检验并给选择依据。→ q2 recommend
- `infer --csv data.csv --spec analysis.json [--out result.json]`：执行检验（Welch t / Mann–Whitney U / ANOVA / Kruskal–Wallis / paired t / Wilcoxon）、效应量、CI、多重比较校正、结论绑定。→ q2 infer + q4 stats

### D3 可视化
- `vizspec --csv data.csv --spec viz.json [--out chart_spec.json]`：按数据类型/分析目的推荐图型（含不推荐原因），抽取绘图所需数据。→ q3 recommend+extract
- `render --spec chart_spec.json --out chart.svg`：渲染发表级 SVG（误差线定义/显著性标记/单位/图例/单栏可读字号）。→ q3 render
- `readability --manifest manifest.json`：可读性检查（字号、色盲友好、灰度可辨、误差线定义、类别过多告警）。→ q3 readability

### D4 流水线
- `pipeline --config pipeline.json --out run.json`：五段串联执行（import→clean→stats→visualize→report），每段检查点留痕（输入哈希/行数/动作/产物哈希），失败回退。→ q4 pipeline
- `impact --run run.json`：逐步影响报告（行数/分布变化，暴露静默丢数据）。→ q4 impact
- `report --run run.json --template report.md --out final.md`：数字回填，正文数字同源可回算。→ q4 backfill
- `dbcheck --sql out.sql --fields required.json`：数据库产物字段核对。→ q4 dbcheck

### 横切
- `audit --result result.json`：交付总闸（五要点：剖析/清洗留痕/统计绑定/图表一致/流水线可复跑 + 契约 + 哈希 + 状态诚实）。
- `gain --baseline B --skill S`：同输入同权限五元签名。
- `spec --name kind`：打印 rules/analysis/viz/pipeline/result 模板。
- `selftest`：已知值守护。

## 共享内核
| 模块 | 内容 | 来源 |
|-|-|-|
| `envelope` | JSON 信封/退出码/哈希绑定 | 复用 dsh-sci-figure（改 TOOL 名） |
| `stat` | t/F 分位/聚合/单位换算 | 复用 dsh-sci-figure |
| `cleankit` | 剖析/清洗执行/去重/对齐/转换 | dec-analysis-q1 cleaning_tool.py + q4 |
| `statskit` | 检验推荐/推断/效应量/CI/bootstrap | dec-analysis-q2 stats_tool.py |
| `vizkit` | 图表推荐/spec/渲染/可读性 | dec-analysis-q3 visual_tool.py |
| `pipekit` | 流水线编排/影响/回填/字段核对 | dec-analysis-q4 pipeline_tool.py |
| `deliver` | audit/gain/spec/selftest | dsh-lit-research deliver.py 框架改写 |
