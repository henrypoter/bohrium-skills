---
name: literature-tracking-alert
description: 最新文献发现与追踪：水位快照增量查询、稳定去重键归一化、固定时间窗与时区、提醒合并抑制、失败重试幂等、订阅版本记录可回放
---

# 最新文献发现与追踪

把科研文献追踪与筛选转成**可复跑、可复核**的两条闭环：①追踪闭环——订阅配置、固定时间窗、水位快照增量判定、提醒合并抑制、存档回放；②筛选闭环——候选集、逐条判定与依据、计数闭合、遗漏归因。适用于主题订阅/定期跟踪/证据更新监测，以及系统综述/范围综述/指南证据更新/技术查新的题录筛选环节。

**不适用**：在线数据库全覆盖召回、全局新颖性判定、全文精读与质量评价结论、替代同行评审。本 Skill 处理的是**给定题录的有限快照**，报告里不得声称全局召回率或在线实时覆盖。

## 调用方式

- 输入：`/input/case.json`（case_id + 研究问题 + 题录/材料）、`/input/task.md`
- 输出：`/app/output/result.json` + 工作表 CSV（标注/仲裁/审计/覆盖率）
- 辅助：`scripts/search_tool.py` 的七个命令——`dedup / audit / agreement / schema`（筛选闭环）+ `track / replay / gain`（追踪闭环）
- 模板：`templates/protocol.md`（协议+订阅配置）、`templates/reason_codes.md`（理由码字典）、`templates/worksheets.md`（工作表+提醒投递日志列定义）

## 追踪闭环（本题核心：订阅—窗口—增量—提醒—回放）

判断做对的三件事全部机检化：①每个窗口是否真找出**相对上次快照新增**的文献；②重复与误报是否被压住；③每次增量判定是否有**可回放**依据。

### T1. 订阅配置与水位（先写死，再开跑）
- 订阅配置写死：`subscription{id, query, sources, rule_version}`；时间窗写死：`window{start, end, timezone}`，**所有时间戳必须带时区**（`Z` 或 `±hh:mm`），缺一率为配置错误。
- 水位 = 上次快照：`previous_snapshot{id, window_end, seen_keys}`，`seen_keys` 为已见记录的去重键集合（`doi:/arxiv:/title:` 前缀）。
- **窗口连续无缝**：本窗 `start` 必须等于上次 `window_end`；断档漏检、重叠重复覆盖，脚本直接拒绝运行，禁止窗口漂移。

### T2. 增量判定（每个窗口跑一次）
```
python3 scripts/search_tool.py track run.json
```
- 去重键归一化：DOI 小写 → arXiv → 标题(NFKC/大小写/标点归一)+首作者姓+年份；**DOI 与 arXiv 并存时全部候选键都比对水位**（预印本 arXiv 键已见、正式版 DOI 键新到 → 判版本更新而非新发现）。
- 同文多源/预印本-正式版：同年且标题 Jaccard≥0.55 并为一组，一组只出一条提醒。
- 输出四类：`new_discovery`（真新增）/ `version_update`（已见工作的版本更新）/ `retraction_notice`（撤稿更正单列，不并入新发现）/ `duplicate_suppressed`（纯重抓与同文多源，压制不推送）。
- **提醒合并抑制**：同一工作（预印本→正式版→勘误）合并为一条更新提醒；已见键重抓不提醒；撤稿单列。
- 日期缺失（无 `ingested_at`）：**不猜日期**，进 `unresolved` 待补，不静默当新增。
- **幂等**：同输入重跑 digest 完全一致，重试/补跑不产生二次推送（bench 第 12 项固定验证）。

### T3. 存档与回放（任意一次增量可复算）
- 每窗存档：`{"run": <当时输入>, "stored_digest": <track 输出 digest>}`，连同订阅配置、窗口、抓取时间、计数、去重键全量留档。
- 回放复算：
```
python3 scripts/search_tool.py replay archive.json
```
复算 digest 与存档不符即返回非零——记录被改动或当时判定有误，该次增量不可信。

### T4. 增益对照（同窗口/同快照/同调度才许比较）
```
python3 scripts/search_tool.py gain gain.json
```
- 输入：`truth_new_keys`（本窗口真新增真值）+ 基础 Agent 与 Skill 两侧各自的 `{window, snapshot_id, schedule, found_new_keys, alerts_sent, manual_checks}`。
- 两侧窗口/快照/调度**任一不一致即拒绝计算**——不公平对照不如不做。
- 输出两侧 recall/precision（对真值）、提醒数、人工核对条数与四项 delta，写进 `result.json.gain`。

## 筛选工作流（题录纳排环节）

### 0. 写协议，先于看结果
1. 读 `case.json` 与 `task.md`，把问题拆成对象/机制或方法/人群/时间/比较/证据要求。
2. 按 `templates/protocol.md` 填协议：**每个库的检索式、字段、时间窗、语种、检索日期**逐条写死；纳排标准逐条落到可判定判据并给版本号 v1.0。
3. 标准**先于筛选定稿**；之后任何改动都要升版本，并在 `change_log` 记录改了什么、影响哪些已判记录、是否回溯重判。

### 1. 检索并留痕
每条查询写 `queries[]`：`id/query/database/fields/date_range/run_date`。检索日期缺一不可——没有检索日期就无法复跑。

### 2. 去重（精确 + 近似分开处理）
```
python3 scripts/search_tool.py dedup records.json
```
- 精确键：DOI → arXiv → 标题+首作者+年份。同键自动合并，保留合并依据。
- 近似候选：同年且标题 Jaccard ≥ 0.55 → **只列为候选，不自动合并**，由人工按 DOI/作者/卷期裁决（预印本 vs 正式版）。
- 禁止用"标题肉眼比对"直接给一个剩余条数：必须输出合并组与依据。

### 3. 双人独立标注
- A、B 各自独立按同一版标准逐条判 `include/exclude/maybe`，每条必须带 `reason_code`（取自理由码字典）+ `evidence_snippet`（原文片段）+ `evidence_location`（页码/章节/表号）。
- 双方互不可见结果。先各自出全量，再算一致率：
```
python3 scripts/search_tool.py agreement pairs.json
```
输出决策一致率、Cohen's κ、include 上的理由码一致率。门槛：一致率 ≥ 0.80 且 κ ≥ 0.60；未达标要重训标准或重标，不得直接进下一环节。

### 4. 冲突仲裁
- 分歧分三类：`decision` / `reason_code` / `evidence`。
- 逐条写仲裁结论 + `rationale`（为什么），**不用多数票或平均掩盖实质分歧**；无法裁决的记 `maybe` 并标为待人工复核。

### 5. 计数闭合审计
```
python3 scripts/search_tool.py audit result.json
```
必须闭合：`原始 → 去重后 → 已判定（纳入+排除+待定）`，且 `去重后 ≤ 原始`、`已判定 = 去重后`。不闭合返回非零，**不得交差**。审计日志逐行写步骤/输入数/输出数/操作人/时间/标准版本。

### 6. 覆盖率与遗漏（有参考集时）
逐条比对参考集与命中，未命中按可操作原因归类（M1 同义词未覆盖 / M2 字段过窄 / M3 时间窗截断 / M4 库未收录 / M5 标识异常），`miss_attribution` 必须指到具体查询、字段或来源。补检要记录新增查询式与新增命中，评估边际收益后明确停止条件。

### 7. 增益对照（不要只写自述）
同题录、同标准版本，分别用基础 Agent 与加载本 Skill 各跑一次，报：决策准确率、双人一致率(κ)、人工核对条数。差异要能指到具体记录。追踪类案例用 `gain` 命令计算（见 T4），`result.json.gain` 里的数必须能由该命令复算出来。

### 8. 异常处置（逐类给动作，不笼统说"注意"）
| 异常 | 识别信号 | 处置 |
|-|-|-|
| 空窗口 | 本窗抓取 0 条 | 正常情形不是错误：`track` 输出 `status_note=empty_window`、0 提醒，照常推进水位并留档；不得为"显得有产出"补造条目 |
| 库超时/限流 | 响应超时、HTTP 429 | 指数退避重试（如 1s/4s/16s，至多 3 次）；仍失败记 `unresolved`、在 coverage 标该库未覆盖；重跑依赖幂等（同输入同 digest），不产生二次推送 |
| 来源改版 | 字段映射漂移、响应结构解析失败 | 冻结该来源本次增量，保留原始响应片段，记 `unresolved` + change_log；按各库字段映射归一后人工确认再恢复，不静默丢弃 |
| 日期缺失 | 无 `ingested_at`/出版日期 | **不猜日期**：进 `unresolved` 待补，下一窗口补齐后重判；不得按抓取当天硬填 |
| 时区错位 | 时间戳无 `Z`/`±hh:mm`，或窗口边界跨时区 | `track` 直接拒绝运行（配置错误）；统一归一到 UTC 后重写窗口再跑，禁止带 naive 时间戳判定归属窗口 |
| 撤稿与更正 | 记录带 retracted/correction 标记 | 单列 `retraction_notice` 提醒，不并入新发现；正文引用过该文的要在提醒里点名 |
| DOI 缺失 | doi 字段为空 | 去重键退化为 arXiv → 标题+首作者+年份；仍缺则记 `maybe` + E6，不猜 DOI |
| 摘要为空 | abstract 为空 | 不得据标题硬判；记 `maybe` + E6 并列待取全文 |
| 编码乱码 | 解码异常/替换字符 | 先按 UTF-8/GBK 重解一次；仍乱码则标记字段不可用并记录，不臆造内容 |
| 导出格式不一致 | 各库字段名/结构不同 | 按各库字段映射归一（作者/期刊/年/标识符/类型），保留原始响应片段 |
| 标准版本冲突 | 协议版本号不一致 | 以协议版本号为准，旧版已判记录回溯重判并记 change_log |
| 两位标注者僵持 | A/B 仲裁后仍相反 | 升级仲裁人；仍僵持记 `maybe`，输出"待人工复核"清单，不强行定稿 |

### 9. 诚实输出
写 `/app/output/result.json`，再自检：
```
python3 scripts/search_tool.py schema /app/output/result.json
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
  "records": [{"id": "R1", "title": "", "authors": "", "year": 0, "doi": "", "arxiv": "", "source": "", "language": "", "version": ""}],
  "dedup": {"exact_groups": [], "near_candidates": [], "merged": 0},
  "reason_code_dict": {"I1": "…", "E1": "…"},
  "screening": [{"record_id": "R1", "annotator": "A|B|arbiter", "decision": "include|exclude|maybe", "reason_code": "I1", "evidence_snippet": "", "evidence_location": "", "rule": ""}],
  "agreement": {"decision_agreement": 0.0, "cohen_kappa": 0.0, "n": 0},
  "arbitration": [{"record_id": "", "disagreement_type": "", "decision": "", "rationale": ""}],
  "counts": {"records_raw": 0, "records_dedup": 0, "included": 0, "excluded": 0, "maybe": 0},
  "audit_log": [{"step": "", "input_n": 0, "output_n": 0, "operator": "", "timestamp": "", "rule_version": ""}],
  "coverage": {"reference_total": 0, "retrieved": 0, "missed": 0, "missed_by_code": {}},
  "tracking": {
    "subscription": {"id": "", "query": "", "sources": [], "rule_version": "v1.0"},
    "window": {"start": "", "end": "", "timezone": "UTC"},
    "previous_snapshot_id": "",
    "counts": {"fetched": 0, "new_discovery": 0, "version_update": 0, "retraction_notice": 0, "duplicate_suppressed": 0, "unresolved": 0, "alerts": 0},
    "alerts": [{"alert_id": "A1", "type": "new_discovery|version_update|retraction_notice", "dedup_keys": [], "record_ids": [], "title": "", "reason": ""}],
    "new_snapshot": {"window_end": "", "seen_keys": []},
    "replay": {"digest": "sha256:...", "archive": "存档文件路径"}
  },
  "gain": {"baseline_accuracy": null, "skill_accuracy": null, "kappa_baseline": null, "kappa_skill": null, "manual_checks_saved": null,
           "tracking": "gain 命令的完整输出（fairness/baseline/skill/delta）"},
  "unchecked": [], "sources": [], "uncertainty": [], "change_log": []
}
```

追踪类案例 `tracking` 必填且必须能由 `track` 输出原样填入；`replay.digest` 对应的存档文件一并留在 `/app/output/`。

## 底线
- 标准先于筛选、版本可回溯；每条判定有理由码 + 真实片段 + 可定位位置；计数闭合；分歧有仲裁理由；未命中能指名到查询/字段/来源。
- 每次增量判定能拿出水位、窗口与 digest 三件套回放；重复与误报被压住（同文多源/纯重抓不推送）；撤稿单列。不补造文献，不虚报覆盖率。

## 本课题聚焦
本题聚焦**主题订阅、定期检索、增量识别、去重、更新判定与提醒**。六个突破方向与可执行机检一一对应：
①增量查询 → `track` 的水位 `seen_keys` 比对，只面向新增区间；②去重 → `dedup`/`track` 的去重键归一化（标题大小写与标点、DOI 与 arXiv 并存、同文多源），归一化前后键都留在 classification 里；③时间窗 → `track` 强制窗口连续无缝 + 显式时区，漂移/断档直接拒绝；④提醒 → `track` 的合并抑制（预印本→正式版→勘误一条更新），区分新发现/版本更新/撤稿更正；⑤失败重试 → 幂等保证（bench 固定验证同输入同 digest），重跑不产生二次推送；⑥版本记录 → 每窗存档 `{run, stored_digest}`，`replay` 复算核对，任意一次增量可复算。
