---
name: data-analysis
description: 可自我核对的科研数据分析工作台。当需要剖析数据质量（缺失/异常/重复/单位）、按外置规则清洗并留痕、按分布与设计选检验并算效应量与置信区间、推荐并渲染发表级图表、串起"导入→清洗→统计→可视化→报告"五段流水线时使用。纯标准库引擎 datakit 对全流程做可复跑的机器判定（每个统计量/清洗计数/图上数字都由真实数据算出、行数守恒、过程可复跑），脚本无法处理时给出人工接管路径，绝不编造数字。
---

# data-analysis —— 可自我核对的科研数据分析工作台

## 0. 什么时候用、什么时候不用

**用**：数据质量剖析、按规则清洗、描述与推断统计（检验选择/效应量/CI）、图表选型与发表级渲染、端到端分析流水线、报告数字回填、交付前审计。

**不用**：机器学习建模（本工作台只做经典统计）、需要访问数据库实时查询（引擎离线，只核对你提供的文件）、图像/视频数据。

**核心立场**：分析结果的可信度不看代码多长、支持多少格式，而看三件事——**每个字段的处理是否有明确规则和依据、每个数字能否从真实数据回算、整个过程能否按记录复跑**。本工作台一切 `measured` 都来自对真实文件的重算，没有实测写 `unchecked`，**绝不编造统计量**。

## 1. 能力地图（D1–D4 + 交付总闸）

| 能力 | 你要回答的问题 | 用哪条命令 |
|-|-|-|
| D1 数据清洗 | 每个字段的类型/缺失率/异常是什么？清洗规则是否外置留痕？行数是否守恒？ | `datakit.py profile` / `clean` / `dedupe` / `align` / `convert` |
| D2 统计分析 | 检验方法是否与分布/样本量/设计匹配？效应量与 CI 是否绑定到结论？ | `recommend` / `infer` |
| D3 可视化 | 图型是否匹配数据结构与目的？误差线是否声明？可读性是否达标？ | `vizspec` / `render` / `readability` |
| D4 分析流水线 | 五段是否串通留痕？行数变化是否可解释？报告数字是否同源？ | `pipeline` / `impact` / `report` / `dbcheck` |
| 交付总闸 | 五要点是否齐全带证据？增益是否公平可比？ | `audit` / `gain` |

退出码：`0`=通过 / `1`=命中违例（见 `violations[]`）/ `2`=用法或环境错误。**stdout 恒为单个 JSON 信封**，绝不会是 traceback。

## 2. 工作流（AI 优先、脚本辅助）

1. **锁定材料**（你）：把数据整理成 CSV，规则/spec 外置成 JSON。引擎离线，只核对你提供的文件。
2. **先跑引擎**（可复跑）：按 §3 序列逐条跑，`datakit.py selftest` 先确认引擎健康。
3. **读报告做判断**（你）：`violations` 是证据，`unchecked` 是诚实空白，`next_actions` 是接管指引。**不要**把 `unchecked` 当通过。
4. **失败接管**（你）：命令退出 2 或大面积 `unchecked` 时，按 `next_actions` 人工完成（你直接看数据、手算核对），在交付 `limits[]` 诚实记录。部分诚实交付 > 编造通过。

## 3. 三类任务的命令序列

### 3.1 数据清洗（profile → dedupe → clean → convert/align）
```bash
python3 datakit.py selftest
python3 datakit.py profile --csv raw.csv --out profile.json
python3 datakit.py dedupe --csv raw.csv --key sample_id --retain latest:date --out dedupe.json
python3 datakit.py clean --csv raw.csv --rules rules.json --out cleaned.csv
python3 datakit.py convert --csv cleaned.csv --plan conv.json --out converted.csv
python3 datakit.py align --left a.csv --right b.csv --out mapping.json
```
核对：profile 缺失率/异常计数与数据一致；clean 的 `clean_audit.json` 每步有规则+理由+行数变化；行数守恒（输出行 = 输入 - drop）。

### 3.2 统计分析（recommend → infer）
```bash
python3 datakit.py recommend --csv cleaned.csv --spec analysis.json --out rec.json
python3 datakit.py infer --csv cleaned.csv --spec analysis.json --out infer_result.json
```
核对：recommend 的检验与数据分布/设计匹配（理由给偏度/样本量/方差比）；infer 的效应量+CI 绑定到结论句；非参数 CI 标 approx 或 bootstrap(seed)。

### 3.3 可视化（vizspec → render → readability）
```bash
python3 datakit.py vizspec --csv cleaned.csv --spec viz.json --out chart_spec.json
python3 datakit.py render --spec chart_spec.json --out chart.svg
python3 datakit.py readability --manifest manifest.json --out readability.json
```
核对：vizspec 抽取的均值/SD/SEM/CI95 与统计口径一致；render 后回读 SVG 校验数字一致；readability 的配色色盲友好+灰度可辨。

### 3.4 端到端流水线（pipeline → impact → report）
```bash
python3 datakit.py pipeline --config pipeline.json --out run.json
python3 datakit.py impact --run run.json --out impact.json
python3 datakit.py report --run run.json --template report.md --out final.md
```
核对：run.json 五段检查点齐、行数瀑布可解释；report 每个回填数字附来源注释且可回算。

### 3.5 交付前最后一道闸
```bash
python3 datakit.py audit --result result.json
python3 datakit.py gain --baseline baseline.json --skill result.json
```

## 4. 判据 → 机检映射（简表）

| 分析要求 | 拦截码 | 命令 |
|-|-|-|
| 缺失 drop 比例过高未声明 | `MISSING_DROP_HIGH` | clean |
| 类型转换静默丢精度 | `TYPE_CONVERSION_LOSS` / `PRECISION_LOSS` | clean / convert |
| 清洗规则无理由/无依据 | `RULE_UNJUSTIFIED` | clean |
| 重复组保留规则不适用 | `DUPLICATE_GROUP_UNRESOLVED` | dedupe |
| 跨表主键命中率过低 | `KEY_COVERAGE_LOW` | align |
| 检验与设计/分布不匹配 | `DESIGN_MISMATCH` / `TEST_DESIGN_MISMATCH` | recommend / infer |
| CI 方法未声明 | `CI_METHOD_UNSTATED` | infer |
| 图型与数据结构不匹配 | `CHART_DATA_MISMATCH` | vizspec |
| 误差线未声明口径 | `ERROR_BAR_UNDEFINED` | vizspec / readability |
| 图上数字与数据不一致 | `RENDER_DATA_INCONSISTENT` | render |
| 配色红绿混淆/灰度不可辨 | `COLOR_NOT_CVD_SAFE` / `GRAYSCALE_AMBIGUOUS` | readability |
| 流水线行数静默丢失 | `SILENT_DATA_LOSS` | pipeline / impact |
| 报告数字与源不一致 | `NUMBER_MISMATCH` | report |
| 数据库缺列/类型不符 | `COLUMN_MISSING` / `TYPE_MISMATCH` | dbcheck |
| 五要点缺 evidence / 产物哈希造假 / 状态不诚实 | `FIVE_POINT_NO_EVIDENCE` / `ARTIFACT_HASH_MISMATCH` / `STATUS_DISHONEST` | audit |
| 增益跨输入/异权限 | `GAIN_UNFAIR_COMPARISON` | gain |

## 5. 异常处置（脚本失败 ≠ 任务失败）

| 识别信号 | 原因 | 你的动作 | 交付状态 |
|-|-|-|-|
| 退出码 2 + `INPUT_NOT_FOUND`/`JSON_INVALID`/`CSV_INVALID` | 材料缺失或格式错 | 补齐材料或修正后重跑 | fail |
| `RULE_UNJUSTIFIED` | 清洗规则缺理由 | 补写 reason 字段，或人工处置该字段并写 limits | partial |
| `UNCHECKED` 大面积出现 | 引擎对某格式/分布不认识 | 按 `next_actions` 人工核对，在 limits 记录 | partial |
| `DESIGN_MISMATCH` | spec 设计与数据冲突 | 修正 spec 或承认设计不匹配 | fail |
| `SILENT_DATA_LOSS` | 流水线某段静默丢行 | 回查该段规则，补留痕或承认丢弃 | fail |
| `TOOL_INTERNAL_ERROR`（应罕见） | 引擎缺陷 | 人工完成该步并在 limits 记录，把输入样例发回以便修复 | partial |

原则：**部分诚实交付 > 编造通过**。`limits[]` 写清「哪一步脚本做不了、你用什么替代」。

## 6. 输入边界

- 数据：CSV（UTF-8，首行表头），100 万行上限。
- 规则/spec：JSON（`spec --name` 可打印 rules/analysis/viz/pipeline/result 模板）。
- 图表：render 输出 SVG；readability 检查 manifest JSON 指向的 SVG。
- 不处理：非 CSV 数据源（先转 CSV）、数据库实时连接（引擎离线）、ML 建模、非经典统计方法。
- 严禁：编造统计量、把检验筛查输出当因果证明、把未声明口径的误差线画上图。

## 7. 引擎自检与目录

```bash
python3 datakit.py selftest    # 5 项冒烟：stat 内核 + 四模块集成已知值
python3 datakit.py --list      # 全部命令
python3 datakit.py spec --name rules|analysis|viz|pipeline|result
```

- `scripts/datakit.py`：CLI 入口。
- `scripts/lib/`：`envelope`/`stat`/`vecdoc`（复用）+ `cleankit`/`statskit`/`vizkit`/`pipekit`/`deliver`。
- `templates/*.json`：五套规格模板（`spec --name` 打印，或 `--out` 写出）。
- `examples/`：可分享脱敏样例与最小跑通步骤。
- `bench/bench_run.py`：正向零误杀 + 变异必命中回归。
