---
name: acad-review
description: 可自我核对的学术审查工作台。当需要核对稿件的引用支持（完整/部分/不支持/无法判定）、证据定位（页/段/句/图表条目）、方法学匹配（设计/变量/检验/样本量）、数值一致性（正文 vs 表格 vs 摘要）、论证逻辑（跳跃/循环/以偏概全/相关当因果）、严重度分级与学术规范时使用。纯标准库引擎 revkit 对全流程做可复跑的机器判定（每条意见落到原文具体位置、引文逐字回查、复核按记录可重跑），脚本无法处理时给出人工接管路径，绝不编造引文、定位或判定。
---

# acad-review —— 可自我核对的学术审查工作台

## 0. 什么时候用、什么时候不用

**用**：投稿前自查引用与事实、方法学审查（设计/变量/检验/效能）、论证逻辑审查（推理链/主张/严重度）、学术规范核查（署名/数据可用性/伦理/利益冲突）。

**不用**：查重（本工作台不做文本相似度查重）、语言润色、生成评审意见代替人工评审（本工具只做机检候选，人工研判定夺）。

**核心立场**：审查结论的可信度不看报出多少条问题、用了多少工具，而看三件事——**每条结论是否能指到具体原文位置、判定是否与引文语义一致、换一个人按记录复核能否得到同一批结论**。本工作台一切 `measured` 都来自对真实文件的重算，没有实测写 `unchecked`，**绝不编造**。

## 1. 能力地图（R1–R3 + 交付总闸）

| 能力 | 你要回答的问题 | 用哪条命令 |
|-|-|-|
| R1 引用与事实核验 | 每条引用主张的引文支持是哪一态？定位是否可回查？来源是否可靠（撤稿/预印本/版本）？ | `revkit.py verify` / `locate` / `provenance` / `align` |
| R2 方法学审查 | 设计与问题匹配吗？变量定义一致吗？检验与数据结构匹配吗？正文 vs 表格数字矛盾吗？效能报告齐全吗？ | `preflight` / `statcheck` / `power` |
| R3 论证逻辑审查 | 推理链有跳跃/循环/以偏概全吗？相关被当因果了吗？严重度分级与缺陷性质匹配吗？规范条目齐吗？ | `claims` / `logic` / `sevcheck` / `compliance` |
| 交付总闸 | 六类问题全覆盖了吗？五要点齐了吗？哈希真实吗？增益公平吗？ | `coverage` / `gate` / `audit` / `gain` |

退出码：`0`=通过 / `1`=命中违例（见 `violations[]`）/ `2`=用法或环境错误。**stdout 恒为单个 JSON 信封**，绝不会是 traceback。

## 2. 工作流（AI 优先、脚本辅助）

1. **锁定材料**（你）：稿件存成文本（txt/md），引用来源存成文本目录，登记册/规范要求存成 JSON（`spec --name` 打印模板）。
2. **先跑引擎**（可复跑）：按 §3 序列逐条跑，`revkit.py selftest` 先确认引擎健康。
3. **读报告做判断**（你）：`violations` 是证据，`unchecked` 是诚实空白，`next_actions` 是接管指引。逻辑类命中是**候选**，须人工研判定夺。
4. **失败接管**（你）：命令退出 2 或大面积 `unchecked` 时，按 `next_actions` 人工完成，在交付 `limits[]` 诚实记录。

## 3. 三类任务的命令序列

### 3.1 引用与事实核验（verify → locate → provenance → align）
```bash
python3 revkit.py selftest
python3 revkit.py verify --claims claims.json --manuscript ms.txt --sources src/ --out verify_report.json
python3 revkit.py locate --claims claims.json --manuscript ms.txt --sources src/ --out locate_report.json
python3 revkit.py provenance --claims claims.json --registry registry.json --out provenance_report.json
python3 revkit.py align --claims claims.json --registry registry.json --out align_report.json
```

### 3.2 方法学审查（preflight → statcheck → power）
```bash
python3 revkit.py preflight --manuscript ms.txt --manifest manifest.json --out preflight_report.json
python3 revkit.py statcheck --manuscript ms.txt --tables tables.json --out statcheck_report.json
python3 revkit.py power --manuscript ms.txt --spec power.json --out power_report.json
```

### 3.3 论证逻辑与规范（claims → logic → sevcheck → compliance）
```bash
python3 revkit.py claims --manuscript ms.txt --claims claims_list.json --out claims_report.json
python3 revkit.py logic --manuscript ms.txt --out logic_report.json
python3 revkit.py sevcheck --review review.json --out sev_report.json
python3 revkit.py compliance --manuscript ms.txt --require require.json --out compliance_report.json
```

### 3.4 交付前最后一道闸
```bash
python3 revkit.py coverage --result result.json
python3 revkit.py gate --result result.json
python3 revkit.py audit --result result.json
python3 revkit.py gain --baseline baseline.json --skill result.json
```

## 4. 判据 → 机检映射（简表）

| 审查要求 | 拦截码 | 命令 |
|-|-|-|
| 引用主张超出引文范围（相关当因果） | `OVERCLAIM` | verify |
| 引文逐字不符/指向不存在来源 | `GHOST_QUOTE` / `SOURCE_MISSING` | verify |
| 数值与来源不一致 | `NUMBER_MISMATCH` | verify |
| 定位越界/只给章节不可回查 | `LOCATOR_INVALID` / `LOCATOR_TOO_COARSE` | locate |
| 撤稿来源 | `SOURCE_RETRACTED` | provenance |
| 预印本与正式版引文不一致 | `VERSION_MISMATCH` | align |
| 设计与研究问题不匹配 | `DESIGN_QUESTION_MISMATCH` | preflight |
| 检验与数据结构不匹配/多重比较未校正 | `TEST_DESIGN_MISMATCH` / `MULTIPLICITY_UNADDRESSED` | preflight |
| 正文 vs 表格数字矛盾 | `STAT_INCONSISTENT` | statcheck |
| p 值与显著性表述矛盾 | `SIGNIFICANCE_MISMATCH` | statcheck |
| 摘要/方法/结果 n 不一致 | `N_INCONSISTENT` | statcheck |
| 统计量与自由度不匹配 | `DF_MISMATCH` | statcheck |
| 效能依据/参数缺失 | `POWER_BASIS_MISSING` / `POWER_PARAMS_MISSING` | power |
| 主张限定词被删 | `QUALIFIER_DROPPED` | claims |
| 强表述弱证据（结论超出数据） | `STRENGTH_MISMATCH` | claims |
| 推理跳跃/循环/以偏概全 | `LOGIC_LEAP` / `CIRCULAR_REASONING` / `OVERGENERALIZATION` | logic |
| 结果被因果化 | `CORRELATION_AS_CAUSATION` | logic |
| 严重度与缺陷性质不匹配/一律重大 | `SEVERITY_MISMATCH` / `SEVERITY_INFLATED` | sevcheck |
| 数据可用性/伦理/利益冲突缺失 | `DATA_AVAILABILITY_MISSING` / `ETHICS_APPROVAL_MISSING` / `COI_MISSING` | compliance |
| 六类问题未全覆盖 | `COVERAGE_GAP` | coverage |
| 五要点缺 evidence / 哈希造假 / 状态不诚实 | `FIVE_POINT_NO_EVIDENCE` / `ARTIFACT_HASH_MISMATCH` / `STATUS_DISHONEST` | audit |

## 5. 异常处置（脚本失败 ≠ 任务失败）

| 识别信号 | 原因 | 你的动作 | 交付状态 |
|-|-|-|-|
| 退出码 2 + `INPUT_NOT_FOUND`/`JSON_INVALID` | 材料缺失或格式错 | 补齐材料或修正后重跑 | fail |
| `UNCHECKED` 大面积出现 | 稿件无章节标题/来源不可读 | 按 `next_actions` 人工核对，在 limits 记录 | partial |
| 逻辑类命中（LOGIC_LEAP 等） | 启发式候选 | 人工研读该句判定，不当自动结论 | partial |
| `SOURCE_RETRACTED` | 引用撤稿 | 必须处理：更换来源或声明 | fail |
| `TOOL_INTERNAL_ERROR`（应罕见） | 引擎缺陷 | 人工完成该步并在 limits 记录 | partial |

原则：**部分诚实交付 > 编造通过**。

## 6. 输入边界

- 稿件：纯文本（txt/md，UTF-8，含"摘要/引言/方法/结果/讨论"标题行时跨章节核查可用）。
- 来源：纯文本目录；登记册/规范/表格/清单：JSON（`spec --name` 打印 claims/registry/manifest/review/result 模板）。
- 不处理：PDF/图片稿件（先转文本）、查重、非中英文稿件（词表覆盖有限走 unchecked）。
- 严禁：编造引文、定位、来源状态、严重度；把机检候选当最终评审结论。

## 7. 引擎自检与目录

```bash
python3 revkit.py selftest    # 4 项冒烟：stat 内核 + 三模块集成已知值
python3 revkit.py --list      # 全部 17 个命令
python3 revkit.py spec --name claims|registry|manifest|review|result
```

- `scripts/revkit.py`：CLI 入口。
- `scripts/lib/`：`envelope`/`stat`（复用）+ `factkit`/`methodkit`/`logickit`/`deliver`。
- `templates/*.json`：五套规格模板。
- `examples/`：脱敏样例与最小跑通步骤。
- `bench/bench_run.py`：正向零误杀 + 变异必命中回归。
