---
name: lit-search
description: 可自我核对的文献检索与馆藏管理工作台。当需要核对文献筛选判定（三态+纳排条款+摘要证据）、检索覆盖率与漏检分类、多库记录去重与来源回溯、增量追踪幂等、文献质量分级、专利同族与法律状态、文件入库哈希、自动分类幂等、知识库问答引用回链、批注沉淀时使用。纯标准库引擎 seekit 对全流程做可复跑的机器判定（每条判定带依据、证据逐字回查、删除动作受保护），脚本无法处理时给出人工接管路径，绝不编造文献记录、判定理由或证据。
---

# lit-search —— 可自我核对的文献检索与馆藏管理工作台

## 0. 什么时候用、什么时候不用

**用**：系统综述筛选核对、多库检索结果去重与回溯、覆盖率遗漏分析、文献质量评价核对、专利检索核对、个人文献库入库/整理/问答/批注管理核对。

**不用**：替你检索（本工具不连数据库，核对的是检索结果文件）、替你判定相关性（AI 做判定，本工具核对判定有没有依据和证据）。

**核心立场**：检索与馆藏工具的可信度不看收了多少条，而看——**每条判定有没有依据、每条记录能不能回溯来源、覆盖率能不能复跑、删除动作有没有保护**。一切 `measured` 来自对真实文件的重算，没有实测写 `unchecked`，**绝不编造**。

## 1. 能力地图（S1–S4 + 交付总闸）

| 能力 | 你要回答的问题 | 用哪条命令 |
|-|-|-|
| S1 筛选与覆盖 | 每条筛选判定带条款和证据吗？排序稳定可解释吗？覆盖率实算对得上吗？漏检分类了吗？ | `seekit.py screen` / `rank` / `coverage` |
| S2 多库与追踪 | 去重判定有依据吗？每条记录能回溯来源库吗？增量重跑幂等吗？ | `dedup` / `provenance` / `increment` |
| S3 质量与专利 | 质量维度带证据定位吗？偏倚四态合法吗？分级与汇总一致吗？专利号规范吗？同族归并了吗？ | `quality` / `patent` |
| S4 馆藏管理 | 入库哈希一致吗？版本链完整吗？删除动作受保护吗？问答引用回链吗？批注类型区分吗？ | `archive` / `classify` / `qa` / `notes` |
| 交付总闸 | 五要点齐了吗？哈希真实吗？ | `audit` / `gain` |

退出码：`0`=通过 / `1`=命中违例 / `2`=用法或环境错误。**stdout 恒为单个 JSON 信封**。

## 2. 工作流（AI 判定、引擎核对）

1. **AI 先做**（你）：检索、筛选判定、去重分组、质量评价、分类计划——落成 JSON（`spec --name` 打印模板）。
2. **引擎核对**（可复跑）：按 §3 序列跑引擎，核对依据、证据链、幂等与保护。
3. **读报告做判断**（你）：`violations` 是证据，`unchecked` 是诚实空白，`next_actions` 是接管指引。
4. **失败接管**（你）：退出 2 或大面积 `unchecked` 时人工完成，在交付 `limits[]` 诚实记录。

## 3. 四类任务的命令序列

### 3.1 筛选与覆盖
```bash
python3 seekit.py selftest
python3 seekit.py screen --candidates cand.json --criteria criteria.json --out screen_report.json
python3 seekit.py rank --ranking rank.json --out rank_report.json
python3 seekit.py coverage --reference ref.json --results results.json --out coverage_report.json
```

### 3.2 多库与追踪
```bash
python3 seekit.py dedup --records records.json --out dedup_report.json
python3 seekit.py provenance --records records.json --out provenance_report.json
python3 seekit.py increment --state state.json --fetch fetch.json --out increment_report.json
```

### 3.3 质量与专利
```bash
python3 seekit.py quality --assessment assess.json --papers papers/ --out quality_report.json
python3 seekit.py patent --records patents.json --out patent_report.json
```

### 3.4 馆藏管理
```bash
python3 seekit.py archive --manifest manifest.json --root library/ --out archive_report.json
python3 seekit.py classify --plan plan.json --root library/ --out classify_report.json
python3 seekit.py qa --answer answer.json --corpus library/ --out qa_report.json
python3 seekit.py notes --notes notes.json --corpus library/ --out notes_report.json
```

### 3.5 交付前最后一道闸
```bash
python3 seekit.py audit --result result.json
python3 seekit.py gain --baseline baseline.json --skill result.json
```

## 4. 判据 → 机检映射（简表）

| 检索/馆藏要求 | 拦截码 | 命令 |
|-|-|-|
| 筛选判定缺三态/条款不存在/理由无证据 | `VERDICT_MISSING` / `CRITERION_UNKNOWN` / `REASON_NO_EVIDENCE` | screen |
| 排除无理由/重复未标记 | `EXCLUDE_NO_REASON` / `DUPLICATE_UNFLAGGED` | screen |
| 排序与分数不一致/缺同分策略 | `RANK_INCONSISTENT` / `TIE_POLICY_MISSING` | rank |
| 参考集未冻结/漏检未分类/覆盖率不符 | `REFSET_NOT_FROZEN` / `MISS_UNCLASSIFIED` / `COVERAGE_MISMATCH` | coverage |
| 标识符未归一/精确重复未归组 | `ID_NOT_NORMALIZED` / `EXACT_DUP_UNGROUPED` | dedup |
| 记录缺来源库/请求参数/字段来源 | `SOURCE_MISSING` / `QUERY_PARAMS_MISSING` / `FIELD_PROVENANCE_MISSING` | provenance |
| 重跑不幂等/提醒类型未标 | `NOT_IDEMPOTENT` / `ALERT_KIND_UNSET` | increment |
| 质量判定无证据/偏倚状态非法/分级不一致 | `JUDGMENT_NO_EVIDENCE` / `BIAS_STATE_INVALID` / `GRADE_INCONSISTENT` | quality |
| 专利号格式错/同族未归并/状态无来源 | `NUMBER_INVALID` / `FAMILY_UNMERGED` / `STATUS_NO_PROVENANCE` | patent |
| 入库哈希不符/版本链断裂 | `HASH_MISMATCH` / `VERSION_CHAIN_BROKEN` | archive |
| 删除动作无保护/分类无依据 | `DELETE_UNPROTECTED` / `CLASSIFY_NO_BASIS` | classify |
| 问答引用回查失败/不确定性未分级 | `CITATION_NOT_FOUND` / `UNCERTAINTY_UNGRADED` | qa |
| 批注类型非法/路径逃逸/关联无依据 | `TYPE_INVALID` / `PATH_ESCAPE` / `LINK_NO_BASIS` | notes |
| 五要点缺 evidence / 哈希造假 | `FIVE_POINT_NO_EVIDENCE` / `ARTIFACT_HASH_MISMATCH` | audit |

## 5. 异常处置（脚本失败 ≠ 任务失败）

| 识别信号 | 原因 | 你的动作 | 交付状态 |
|-|-|-|
| 退出码 2 + `INPUT_NOT_FOUND`/`JSON_INVALID` | 材料缺失或格式错 | 补齐后重跑 | fail |
| `unchecked` 大面积出现 | 语料缺原文/模糊匹配候选 | 按 `next_actions` 人工核对，在 limits 记录 | partial |
| `PATH_ESCAPE` / `DELETE_UNPROTECTED` | 安全拦截 | 修正路径/补充保护说明，不可绕过 | fail |
| `COVERAGE_MISMATCH` | 覆盖率声明与实算不符 | 按实算修正声明，查明差异原因 | fail |

原则：**部分诚实交付 > 编造通过**。

## 6. 输入边界

- 全部为 JSON + 文本文件（`spec --name` 打印模板）；引擎不连任何数据库/网络。
- 模糊匹配的阈值从输入声明读取（reference.fuzzy_threshold / merge_policy），未声明用模块常量并记 unchecked。
- 路径安全：root/corpus 内文件访问做 realpath 校验，逃逸必拦。
- 严禁：编造文献记录、判定理由、引用片段；绕过删除保护。

## 7. 引擎自检与目录

```bash
python3 seekit.py selftest    # 4 项冒烟：stat 内核 + 三模块集成已知值
python3 seekit.py --list      # 全部 16 个命令
python3 seekit.py spec --name candidates|reference|records|assessment|manifest|result
```

- `scripts/seekit.py`：CLI 入口。
- `scripts/lib/`：`envelope`/`stat`（复用）+ `searchkit`/`trackkit`/`shelfkit`/`deliver`。
- `templates/*.json`：六套规格模板。
- `examples/`：脱敏样例与最小跑通步骤。
- `bench/bench_run.py`：正向零误杀 + 变异必命中回归。
