---
name: literature-quality-assessment
description: 文献研究质量评价：质量维度拆可判断条目、证据定位到句子或表格级、偏倚风险四档、分级阈值可解释、人工复核与分歧沉淀
---

# 文献研究质量评价

把一个科研问题转成**可复跑、可复核**的检索与筛选闭环：候选集、逐条判定与依据、计数闭合、遗漏归因。适用于系统综述/范围综述/指南证据更新/技术查新的题录筛选环节。

**不适用**：在线数据库全覆盖召回、全局新颖性判定、全文精读与质量评价结论、替代同行评审。本 Skill 处理的是**给定题录的有限快照**，报告里不得声称全局召回率或在线实时覆盖。

## 调用方式

- 输入：`/input/case.json`（case_id + 研究问题 + 题录/材料）、`/input/task.md`
- 输出：`/app/output/result.json` + 工作表 CSV（标注/仲裁/审计/覆盖率）
- 辅助：`scripts/search_tool.py` 的 `dedup / audit / agreement / schema / evidence / gain / grade` 七个命令（纯标准库）
- 模板：`templates/protocol.md`（协议）、`templates/reason_codes.md`（理由码字典）、`templates/worksheets.md`（三张表列定义）

## 工作流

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
- A、B 各自独立按同一版标准逐条判 `include/exclude/maybe`，每条必须带 `reason_code`（取自理由码字典）+ `evidence_snippet`（**逐字摘录**的原文片段，禁止复述改写）+ `evidence_location`（页码/章节/表图号/句序，或 `abstract`/`title` 字段级）。
- 双方互不可见结果。先各自出全量，再算一致率：
```
python3 scripts/search_tool.py agreement pairs.json
```
输出决策一致率、Cohen's κ、include 上的理由码一致率。门槛：一致率 ≥ 0.80 且 κ ≥ 0.60；未达标要重训标准或重标，不得直接进下一环节。

### 3.5 证据逐字回原文核验
```
python3 scripts/search_tool.py evidence result.json
```
逐条校验：①`evidence_snippet` 必须是所引记录 `title/abstract/text` 的**逐字子串**（空白归一后匹配），复述、改写、编造一律报错；②`evidence_location` 必须含页/节/图表/句/字段级锚点，「摘要里」「文中」式模糊定位报错。不过不得交差。

### 4. 冲突仲裁
- 分歧分三类：`decision` / `reason_code` / `evidence`。
- 逐条写仲裁结论 + `rationale`（为什么），**不用多数票或平均掩盖实质分歧**；无法裁决的记 `maybe` 并标为待人工复核。

### 5. 计数闭合审计（含指标真算校验）
```
python3 scripts/search_tool.py audit result.json
```
必须闭合：`原始 → 去重后 → 已判定（纳入+排除+待定）`，且 `去重后 ≤ 原始`、`已判定 = 去重后`。不闭合返回非零，**不得交差**。审计日志逐行写步骤/输入数/输出数/操作人/时间/标准版本。
若 screening 内嵌 A/B 双标注，`audit` 会**重算**一致率与 κ 并与声明的 `agreement` 字段比对，不符即报错——指标必须真算，不得手填。

### 6. 覆盖率与遗漏（有参考集时）
逐条比对参考集与命中，未命中按可操作原因归类（M1 同义词未覆盖 / M2 字段过窄 / M3 时间窗截断 / M4 库未收录 / M5 标识异常），`miss_attribution` 必须指到具体查询、字段或来源。补检要记录新增查询式与新增命中，评估边际收益后明确停止条件。

### 7. 增益对照（不要只写自述）
同题录、同标准版本，分别用基础 Agent 与加载本 Skill 各跑一次，报：决策准确率、双人一致率(κ)、人工核对条数。差异要能指到具体记录。用 `gain` 命令从原始判定直接计算，写进 `result.json.gain`：
```
python3 scripts/search_tool.py gain gain_input.json
```
`gain_input.json` 含 `gold`（参考判定）、`baseline`、`skill` 三组 record_id→decision 与 `manual_checks`；两边记录集必须与 gold 完全一致（**同输入同权限**），不一致直接报错。输出准确率差、改善/退步记录清单、人工核对节省比例。

### 7.5 偏倚风险与分级（缺证据可弃权）
按文献类型选适用偏倚领域（如 RCT：随机化/分配隐藏/盲法/选择性报告；题录筛选类课题可退到研究设计/样本与抽样/测量与结局/统计分析/报告完整性五维），每维判四档之一：**明确存在 / 可能存在 / 未见迹象 / 证据不足**，非「证据不足」档必须带证据片段与位置。汇总分级用显式阈值，不给孤立等级：
```
python3 scripts/search_tool.py grade grade.json
```
阈值：任一维「明确存在」→高风险；否则任一「可能存在」→中风险（存疑）；否则任一「证据不足」→证据不足（不可评级）；全部「未见迹象」→低风险。判了档次却无证据的维度会被强制打回——**原文没报告就弃权为「证据不足」，不补齐看起来合理的判断**。

### 8. 异常处置（逐类给动作，不笼统说"注意"）
| 异常 | 识别信号 | 处置 |
|-|-|-|
| DOI 缺失 | `doi` 字段为空或格式非法 | 退化为标题+首作者+年份；仍缺则记 `maybe` + E6，不猜 DOI |
| 摘要为空 | `abstract` 缺失或为空串 | 不得据标题硬判；记 `maybe` + E6 并列待取全文 |
| 全文不可得（仅有摘要） | 只有题录/摘要，无正文或全文链接 403/付费墙 | 依摘要可判则判并在 evidence 注明「仅摘要证据」；不可判记 `maybe` + E6，列入待取全文清单，不默认纳入 |
| 图表不可解析 | 图/表为图片、扫描件或解析失败 | 涉及该图/表的维度判「证据不足」，记录图表编号与解析失败原因；不猜图中数值，不用摘要结论顶替图表数据 |
| 语言特殊（非中英或小语种） | `language` 不在可处理范围 | 只用可核验字段（标题/摘要/数字/图表）判定；不足以判定记 `maybe` + E6，并在 uncertainty 说明语种限制 |
| 预印本状态特殊 | `version=preprint` 或来源为预印本库 | 标注预印本状态，与正式版并查：并存时保留正式版、预印本记 E7（见理由码边界约定）；不把预印本结论当最终版结论 |
| 关键证据缺失 | 判定所需字段/段落原文未报告 | 该维度判「证据不足」，`grade` 不强行评级；在 uncertainty 写明缺什么、卡在哪一步，**不补齐看起来合理的判断** |
| 编码乱码 | 出现 ``/乱码字符 | 先按 UTF-8/GBK 重解一次；仍乱码则标记字段不可用并记录，不臆造内容 |
| 导出格式不一致 | 各库字段名/结构不同 | 按各库字段映射归一（作者/期刊/年/标识符/类型），保留原始响应片段 |
| 标准版本冲突 | 已判记录与现行协议版本不符 | 以协议版本号为准，旧版已判记录回溯重判并记 change_log |
| 两位标注者僵持 | 仲裁后仍无法达成一致 | 升级仲裁人；仍僵持记 `maybe`，输出"待人工复核"清单，不强行定稿 |
| 库超时/限流 | 请求超时、429/5xx | 记 `unresolved`，在 coverage 里标该库未覆盖，不静默当"无结果" |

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
  "records": [{"id": "R1", "title": "", "authors": "", "year": 0, "doi": "", "arxiv": "", "source": "", "language": "", "version": "", "abstract": "", "text": ""}],
  "dedup": {"exact_groups": [], "near_candidates": [], "merged": 0},
  "reason_code_dict": {"I1": "…", "E1": "…"},
  "screening": [{"record_id": "R1", "annotator": "A|B|arbiter", "decision": "include|exclude|maybe", "reason_code": "I1", "evidence_snippet": "", "evidence_location": "", "rule": ""}],
  "agreement": {"decision_agreement": 0.0, "cohen_kappa": 0.0, "n": 0},
  "arbitration": [{"record_id": "", "disagreement_type": "", "decision": "", "rationale": ""}],
  "counts": {"records_raw": 0, "records_dedup": 0, "included": 0, "excluded": 0, "maybe": 0},
  "audit_log": [{"step": "", "input_n": 0, "output_n": 0, "operator": "", "timestamp": "", "rule_version": ""}],
  "coverage": {"reference_total": 0, "retrieved": 0, "missed": 0, "missed_by_code": {}},
  "gain": {"baseline_accuracy": null, "skill_accuracy": null, "kappa_baseline": null, "kappa_skill": null, "manual_checks_saved": null,
           "method": "同输入同权限对照方法说明", "command": "python3 scripts/search_tool.py gain gain_input.json"},
  "quality": {"dimensions": [{"name": "", "level": "明确存在|可能存在|未见迹象|证据不足", "evidence_snippet": "", "evidence_location": ""}], "overall": "", "rule_applied": ""},
  "unchecked": [], "sources": [], "uncertainty": [], "change_log": []
}
```

## 底线
- 标准先于筛选、版本可回溯；每条判定有理由码 + **逐字**片段 + 可定位位置（`evidence` 机检）；计数闭合且声明指标可重算（`audit` 机检）；分歧有仲裁理由；未命中能指名到查询/字段/来源；增益有同输入同权限对照与计算命令（`gain` 机检）；分级走显式阈值、缺证据弃权（`grade` 机检）。不补造文献，不虚报覆盖率。

## 本课题聚焦
本题聚焦**研究设计与报告质量、证据定位、偏倚风险和评价辅助**。要求：①质量维度拆成可判断条目（研究设计/样本与抽样/测量与结局/统计分析/报告完整性），每条写明「需要什么证据」与「什么情况判不可评价」；②证据定位到句子级或表格级，标页码/章节/图表号，**不得只给章节级或复述摘要**——`evidence` 命令机检逐字子串与锚点；③偏倚风险按文献类型选适用领域，区分明确存在/可能存在/未见迹象/证据不足四档，并写本文献中的具体表现——`grade` 命令机检四档合法性；④分级给判定阈值与汇总规则，不能只给孤立等级——`grade` 按显式阈值汇总并回显命中规则；⑤原文未报告的内容判「证据不足」，**不得补齐一个看起来合理的判断**——`grade` 对「有档次无证据」的维度强制打回；⑥复核入口、分歧记录与裁决方式要能沉淀为量表改进——`agreement`/`audit` 的一致率重算保证复核结论可比。
