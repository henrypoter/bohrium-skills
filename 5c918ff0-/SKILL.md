---
name: multi-database-search
description: 多数据库联合检索：按库语法与额度编排查询、跨库字段标准化、标识符精确+标题作者年模糊去重、合并冲突消解、逐条来源回溯、库不可用明确降级
---

# 多数据库联合检索

把一个科研问题转成**可复跑、可复核**的检索与筛选闭环：候选集、逐条判定与依据、计数闭合、遗漏归因。适用于系统综述/范围综述/指南证据更新/技术查新的题录筛选环节。

**不适用**：在线数据库全覆盖召回、全局新颖性判定、全文精读与质量评价结论、替代同行评审。本 Skill 处理的是**给定题录的有限快照**，报告里不得声称全局召回率或在线实时覆盖。

## 调用方式

- 输入：`/input/case.json`（case_id + 研究问题 + 题录/材料）、`/input/task.md`
- 输出：`/app/output/result.json` + 工作表 CSV（标注/仲裁/审计/覆盖率）
- 辅助：`scripts/search_tool.py` 九个命令：`normalize`（字段标准化）/ `dedup`（去重）/ `merge`（合并消解）/ `trace`（来源回溯校验）/ `audit`（计数闭合）/ `agreement`（双人一致性）/ `gain`（同输入增益对照）/ `degrade`（失败降级校验）/ `schema`（契约校验）
- 模板：`templates/protocol.md`（协议）、`templates/reason_codes.md`（理由码字典）、`templates/worksheets.md`（三张表列定义）

## 工作流

### 0. 写协议，先于看结果
1. 读 `case.json` 与 `task.md`，把问题拆成对象/机制或方法/人群/时间/比较/证据要求。
2. 按 `templates/protocol.md` 填协议：**每个库的检索式、字段、时间窗、语种、检索日期**逐条写死；纳排标准逐条落到可判定判据并给版本号 v1.0。
3. 标准**先于筛选定稿**；之后任何改动都要升版本，并在 `change_log` 记录改了什么、影响哪些已判记录、是否回溯重判。

### 1. 检索并留痕
每条查询写 `queries[]`：`id/query/database/fields/date_range/run_date`。检索日期缺一不可——没有检索日期就无法复跑。

### 2. 字段标准化（缺失 ≠ 未知）
```
python3 scripts/search_tool.py normalize records.json
```
- 统一作者/期刊/年份/标识符/文献类型表示：DOI 去前缀小写、年份抽取四位、类型映射到受控词表（journal/preprint/review/comment/conference）。
- 逐字段标 `field_status`：`missing`（源库本就没给）与 `unknown`（给了占位符如 N/A）**必须分开**，合并与统计时不许混同。
- 同时输出**各库 × 各字段覆盖率矩阵**（如 `PubMed.doi 2/2`），系统性缺失的字段在这里现形，写进 `coverage`。

### 3. 去重（精确 + 近似分开处理）
```
python3 scripts/search_tool.py dedup records.json
```
- 精确键：DOI → arXiv → 标题+首作者+年份。同键自动合并，保留合并依据。
- 近似候选：同年且标题 Jaccard ≥ 0.55 → **只列为候选，不自动合并**，由人工按 DOI/作者/卷期裁决（预印本 vs 正式版）。
- 禁止用"标题肉眼比对"直接给一个剩余条数：必须输出合并组与依据。

### 4. 合并（字段优先级 + 冲突不静默）
```
python3 scripts/search_tool.py merge records.json
```
- 同一精确键的多条记录合并为一条：字段取值按库优先级（crossref > publisher > pubmed > europepmc > scopus > webofscience > cnki > arxiv > biorxiv）取第一个非空值，**同输入必得同结果**（稳定可重复）。
- 同一字段两个非空值不一致 → 记入 `conflicts`（胜者/备选/规则），**不静默吞掉**；每条合并记录带 `merged_from` 与逐字段 `field_sources`。

### 5. 双人独立标注
- A、B 各自独立按同一版标准逐条判 `include/exclude/maybe`，每条必须带 `reason_code`（取自理由码字典）+ `evidence_snippet`（原文片段）+ `evidence_location`（页码/章节/表号）。
- 双方互不可见结果。先各自出全量，再算一致率：
```
python3 scripts/search_tool.py agreement pairs.json
```
输出决策一致率、Cohen's κ、include 上的理由码一致率。门槛：一致率 ≥ 0.80 且 κ ≥ 0.60；未达标要重训标准或重标，不得直接进下一环节。

### 6. 冲突仲裁
- 分歧分三类：`decision` / `reason_code` / `evidence`。
- 逐条写仲裁结论 + `rationale`（为什么），**不用多数票或平均掩盖实质分歧**；无法裁决的记 `maybe` 并标为待人工复核。

### 7. 计数闭合审计
```
python3 scripts/search_tool.py audit result.json
```
必须闭合：`原始 → 去重后 → 已判定（纳入+排除+待定）`，且 `去重后 ≤ 原始`、`已判定 = 去重后`。不闭合返回非零，**不得交差**。审计日志逐行写步骤/输入数/输出数/操作人/时间/标准版本。

### 8. 覆盖率与遗漏（有参考集时）
逐条比对参考集与命中，未命中按可操作原因归类（M1 同义词未覆盖 / M2 字段过窄 / M3 时间窗截断 / M4 库未收录 / M5 标识异常），`miss_attribution` 必须指到具体查询、字段或来源。补检要记录新增查询式与新增命中，评估边际收益后明确停止条件。库级/字段级缺口同时用 `normalize` 的覆盖率矩阵与 `degrade` 校验兜底（见 §10、§11）。

### 9. 增益对照（不要只写自述）
同题录、同标准版本，分别用基础 Agent 与加载本 Skill 各跑一次，然后用命令算，不手写：
```
python3 scripts/search_tool.py gain baseline_result.json result.json
```
校验同 case_id、同 records_raw（不公平对照直接返回非零），输出 κ/一致率/去重后条数的差值，并列出 `decision_changes`——**增益必须能指到具体记录**。结果抄入 `result.json.gain`。

### 10. 异常处置（逐类给动作，不笼统说"注意"）
| 异常 | 识别信号 | 处置 |
|-|-|-|
| 库不可用/超时/限流 | 请求失败、HTTP 429/5xx | 记 `unresolved`（库+reason+时间），coverage 标该库未覆盖，**不静默当"无结果"** |
| 额度耗尽 | 401/403、quota exceeded 提示 | 停止对该库重试，记 `unresolved{reason:quota_exhausted}`，报告已覆盖与未覆盖的库清单 |
| 字段缺失 | 关键字段为空 | `normalize` 标 `missing`，退化为可用字段匹配；仍缺则记 `maybe` + E6，不猜值 |
| 字段为占位符 | N/A、unknown、- 等 | `normalize` 标 `unknown` 而非 missing，统计覆盖率时不计入有效值 |
| 标识符冲突 | 同 DOI 不同标题、或同标题不同 DOI | 不自动合并；列 `near_candidates` 交人工仲裁，冲突双方原始值都保留 |
| 文献被撤回 | 撤稿标记、Retraction 字样 | 判 `exclude` + E8 并保留撤稿标记与来源，不当作普通重复或无效记录删除 |
| DOI 缺失 | doi 字段为空 | 退化为标题+首作者+年份；仍缺则记 `maybe` + E6，不猜 DOI |
| 摘要为空 | abstract 缺失 | 不得据标题硬判；记 `maybe` + E6 并列待取全文 |
| 编码乱码 | 解码异常、替换符 | 先按 UTF-8/GBK 重解一次；仍乱码则标记字段不可用并记录，不臆造内容 |
| 导出格式不一致 | 各库字段名/结构不同 | 按各库字段映射归一（作者/期刊/年/标识符/类型），保留原始响应片段 |
| 标准版本冲突 | 协议版本号不一致 | 以协议版本号为准，旧版已判记录回溯重判并记 change_log |
| 两位标注者僵持 | 仲裁仍无法裁决 | 升级仲裁人；仍僵持记 `maybe`，输出"待人工复核"清单，不强行定稿 |

### 11. 来源回溯 + 降级校验 + 诚实输出
每条记录必须能沿「库—查询—原始响应—映射—去重—合并」回溯：写 `source_query_id`、`raw_snippet`（原始响应片段）、`field_sources`（逐字段来源）。写 `/app/output/result.json` 后三连自检：
```
python3 scripts/search_tool.py trace   /app/output/result.json   # 回溯链断一条就非零
python3 scripts/search_tool.py degrade /app/output/result.json   # 声明的库零记录必须有 unresolved 说明
python3 scripts/search_tool.py schema  /app/output/result.json   # 交付契约
```
`status` ∈ pass/issues/partial/failed。空结果、冲突、权限或接口异常**如实写**，不补造文献；部分完成要写清完成到哪一步、缺什么。

## result.json 契约

```json
{
  "case_id": "...",
  "status": "pass|issues|partial|failed",
  "protocol_version": "v1.0",
  "research_question": {"topic": "", "object": "", "method": "", "time_range": "", "evidence_requirement": "", "scope": ""},
  "queries": [{"id": "Q1", "query": "", "database": "", "fields": "", "date_range": "", "run_date": ""}],
  "records": [{"id": "R1", "title": "", "authors": "", "year": 0, "doi": "", "arxiv": "", "source": "", "language": "", "version": "", "source_query_id": "Q1", "raw_snippet": "原始响应片段", "field_sources": {"title": "PubMed.TI", "authors": "PubMed.AU", "year": "PubMed.DP"}, "field_status": {"doi": "missing|unknown|ok"}, "merged_from": [], "conflicts": []}],
  "dedup": {"exact_groups": [], "near_candidates": [], "merged": 0},
  "reason_code_dict": {"I1": "…", "E1": "…"},
  "screening": [{"record_id": "R1", "annotator": "A|B|arbiter", "decision": "include|exclude|maybe", "reason_code": "I1", "evidence_snippet": "", "evidence_location": "", "rule": ""}],
  "agreement": {"decision_agreement": 0.0, "cohen_kappa": 0.0, "n": 0},
  "arbitration": [{"record_id": "", "disagreement_type": "", "decision": "", "rationale": ""}],
  "counts": {"records_raw": 0, "records_dedup": 0, "included": 0, "excluded": 0, "maybe": 0},
  "audit_log": [{"step": "", "input_n": 0, "output_n": 0, "operator": "", "timestamp": "", "rule_version": ""}],
  "coverage": {"reference_total": 0, "retrieved": 0, "missed": 0, "missed_by_code": {}},
  "gain": {"baseline_accuracy": null, "skill_accuracy": null, "kappa_baseline": null, "kappa_skill": null, "manual_checks_saved": null},
  "unresolved": [{"database": "", "reason": "unavailable|quota_exhausted|rate_limited|timeout|field_changed|auth_denied|retracted", "detail": "", "timestamp": ""}],
  "unchecked": [], "sources": [], "uncertainty": [], "change_log": []
}
```

## 底线
- 标准先于筛选、版本可回溯；每条判定有理由码 + 真实片段 + 可定位位置；计数闭合；分歧有仲裁理由；未命中能指名到查询/字段/来源。不补造文献，不虚报覆盖率。

## 本课题聚焦
本题聚焦**多源查询编排、字段归一、论文去重、结果合并和覆盖比较**。要求：①按各库检索语法、字段能力与调用额度分别改写查询，处理分页/限流/超时，**不得把同一查询机械复制到所有库**；②建立跨库字段映射，统一作者/期刊/年份/标识符/文献类型的表示，并区分「缺失」与「未知」；③去重结合标识符精确匹配与标题+作者+年模糊比对，给可解释的重复判定与人工仲裁入口；④合并给出字段取值优先级与冲突消解规则，保证结果稳定可重复；⑤每条记录保留来源库、请求参数、原始响应片段与字段来源；⑥某库不可用/限流/字段变更时明确告知缺口，不静默返回不完整结果。
