---
name: patent-search
description: 专利与技术文献检索：专利号规范化与同族归并、IPC/CPC主题检索式、法律状态回官方登记核验、数据源授权绿黄红分级、结论证据强度分级
---

# 专利与技术文献检索

把技术查新 / 可专利性检索做成**可复跑、可复核**的闭环：专利号规范化、同族归并、IPC/CPC 检索式、法律状态核验、逐条判定留痕、计数闭合、遗漏归因。

**不适用**：全球专利库实时全量检索、新颖性/创造性的法律结论、FTO（自由实施）法律意见。本 Skill 处理**给定题录/可及数据源的有限快照**，不得声称覆盖全部专利局数据。

## 调用方式

- 输入：`/input/case.json`（case_id + 技术问题 + 题录/材料）、`/input/task.md`
- 输出：`/app/output/result.json` + 专利清单/同族表/法律状态表/审计表
- 辅助：`scripts/search_tool.py`
  - 通用：`dedup / audit / agreement / schema`
  - 专利专项（纯标准库）：`pnorm`（号码规范化+公开/授权号混用检出）、`family`（简单族/扩展族双口径候选归并）、`legal`（法律状态回官方登记核验）、`license`（数据源绿/黄/红分级+降级方案校验）、`quote`（逐字引文回原文）、`gain`（同输入同权限增益对照计算）
- 模板：`templates/protocol.md`、`templates/reason_codes.md`、`templates/worksheets.md`、`templates/license_checklist.md`

## 专利特有概念（先建立，再检索）

| 概念 | 处理 |
|-|-|
| 专利号规范化 | 统一为 `国别代码+类型+序号`（如 `CN101234567A`），去空格/点号，保留 kind code（A/B/C） |
| 同族（family） | 同一发明在多局的申请归为一族，族内只评一次，记 `family_id` |
| IPC/CPC | 用国际专利分类号定位技术领域，比纯关键词更抗术语差异 |
| 法律状态 | 有效 / 失效 / 审查中 / 驳回 / 届满，须回官方登记（著录项目）核验，不凭摘要推断 |
| 数据源授权 | 官方局（绿）/ 商业库（黄，注意条款）/ 爬虫抓取（红，避免）三级 |

## 工作流

### 0. 技术拆解 → 检索要素
把技术问题拆成：**技术特征（结构/步骤/参数）、应用领域、要解决的技术问题**。据此给出候选 IPC/CPC 分类号（写到小类/大组），再补关键词与同义词。先写检索协议（库、分类号、关键词、时间窗、日期），版本 v1.0。

### 1. 专利号规范化与同族归并
对每条记录：
- `python3 scripts/search_tool.py pnorm numbers.json`：统一为 `国别+序号+kind code`（如 `US10234567B2`），**检出同国别同序号不同 kind code 的"公开号/授权号混用"**；无法规范的标 `maybe` 记原因，不臆造。
- `python3 scripts/search_tool.py family patent_records.json`：按优先权同时输出**简单族（优先权集合全同）与扩展族（共享≥1 优先权，近似 INPADOC）两种口径**，同一专利号对应多套优先权直接报"数据矛盾"。所有族只列候选不自动合并，由人工裁决。
- `python3 scripts/search_tool.py dedup records.json` 做精确去重；同族归并在去重之后单独成表。

### 2. 分类号 + 关键词组合检索
- 检索式 = `IPC/CPC ∧ (关键词 OR 同义词)`，每个库一条 `queries[]`（库/分类号/关键词/时间窗/检索日期）。
- 官方局优先（CNIPA/USPTO/EPO/WIPO），商业库标注授权级别（绿/黄/红）。

### 3. 法律状态核验（专利特有，不可省）
对纳入的每条专利，回官方登记核验法律状态：`legal_status ∈ {有效, 失效, 撤回, 驳回, 审中, 届满, 未知}` + `status_source`（哪个登记）+ `status_date`（登记日期）+ `query_date`（查询日期）。
- `python3 scripts/search_tool.py legal legal_status.json` 强制：`source_kind` 必须为 `official_registry`（**转载/聚合页面不能当登记依据**）、状态日期距查询日期 >90 天报"滞后须复查"、同一专利号两条不同非未知状态报"冲突"、标 `未知` 必须写 uncertainty_note。
- 数据源先过 `python3 scripts/search_tool.py license licenses.json`：绿/黄/红分级，**红色源必须有 degrade_plan 能力降级方案**，未授权源字段一律回官方登记复核后才可写入。
- 每条写入结论的引文过 `python3 scripts/search_tool.py quote quotes.json`：`evidence_snippet` 必须在 source_text **逐字命中**，`evidence_location` 必须定位到 claim/页/段/句/字段——凭摘要或第三方页面推断的一律标 `未知` 并记 uncertainty。

### 4. 逐条判定 + 仲裁 + 审计（复用可复核机制）
- 双人独立按协议判 `include/exclude/maybe`，带 `reason_code + evidence_snippet + evidence_location`。
- `agreement` 算一致率与 κ（门槛 0.80/0.60）；冲突逐条仲裁，不用多数票。
- `audit` 计数闭合：`原始 → 去重 → 归族 → 已判定`，不闭合不交差。

### 5. 覆盖率与遗漏
有参考集时逐条比对，未命中按原因归类（同义词/分类号漏选/时间窗/库未收录/号异常），`miss_attribution` 指到具体查询或分类号；补检记新增检索式与边际收益，明确停止条件。

### 6. 结论证据强度分级
每条结论标证据强度：`官方登记`（强）/ `权威数据库`（中）/ `第三方页面`（弱）/ `推断`（须标 uncertainty）。新颖性只说"在本快照内未见相同技术特征"，不说"全球首创"。

### 7. 增益对照
同题录、同权限数据源、同度量口径，基础 Agent vs 本 Skill 各跑一次，写入 `result.json.gain`（`same_input/same_permission/same_metric_version` 三个公平性标志 + baseline/skill 两组指标），再用 `python3 scripts/search_tool.py gain gain.json` 真算差值：质量指标（`legal_coverage` 法律状态核验覆盖率、`normalization_rate` 号码规范化率、`family_accuracy` 同族归并准确率）逐项求差取均值；效率指标（`manual_checks` 人工核对条数、`elapsed_min` 耗时）算节省比例。**公平性标志不成立时 gain 命令直接失败，不允许报数**。

## result.json 契约

```json
{"case_id":"","status":"pass|issues|partial|failed","protocol_version":"v1.0",
 "records":[{"id":"P1","patent_no":"CN101234567A","family_id":"F1","ipc":"G06F17/30"}],
 "queries":[{"id":"Q1","database":"CNIPA","ipc":"G06F17/30","keywords":"","date_range":"","run_date":""}],
 "included":[{"id":"P1","reason_code":"","evidence_snippet":"","evidence_location":"",
              "legal_status":"有效","status_source":"CNIPA著录 2026-11","confidence":"官方登记"}],
 "counts":{"records_raw":0,"dedup":0,"families":0,"screened":0},
 "gain":{"same_input":true,"same_permission":true,"same_metric_version":true,
         "baseline":{"legal_coverage":null,"normalization_rate":null,"family_accuracy":null,
                     "manual_checks":null,"elapsed_min":null},
         "skill":{"legal_coverage":null,"normalization_rate":null,"family_accuracy":null,
                  "manual_checks":null,"elapsed_min":null}},
 "license_grades":[{"name":"","grade":"green|yellow|red","degrade_plan":""}],
 "unchecked":[],"sources":[],"uncertainty":[],"change_log":[]}
```

## 异常处置

| 异常（识别信号） | 具体动作 |
|-|-|
| 专利号无法规范化（`pnorm` 报 invalid：国别未知/序号位数不足） | 标 `maybe`，记原始串与原因，不臆造号码 |
| 公开号/授权号混用（`pnorm` 报同国别同序号多 kind code） | 按公布阶段拆成不同文献号记录，禁止视为同一号 |
| 同族关系不确定（无优先权字段或 `family` 报数据矛盾） | 只列候选族交人工裁决，不自动归并 |
| 法律状态查不到（官方登记无记录/接口超时） | 标 `未知` + status_source 记查询渠道 + uncertainty_note，不凭摘要猜 |
| 法律状态冲突（`legal` 报同号两条不同状态） | 以最新官方登记为准，两条来源都写入并记 change_log |
| 法律状态滞后（`legal` 报状态日期距查询 >90 天） | 标注"可能滞后"，结论前复查一次最新登记 |
| 限流（HTTP 429 / 命中数截断 / 响应变慢） | 降频重试一次；仍限流则记录已检索范围与未覆盖部分，按部分结果交付 |
| 鉴权失败（401/403 或登录页重定向） | 该源降红：不尝试抓取、不绕过；切换可及库并声明覆盖范围，不声称全局 |
| 检索无命中（0 条结果） | 先复核检索式与分类号各一次；确无命中则如实报"空结果"+ 检索式留档，不补造文献 |
| 字段缺失（申请日/优先权/IPC 等字段为空） | 该字段标"缺失"并列入 unchecked；由缺失字段导出的结论全部降证据强度 |
| 授权不足（`license` 定级为红/黄且无展示权限） | 按 degrade_plan 降级：仅作线索来源，任何字段结论回官方登记复核后才写入 |
| 官方库访问受限 | 降级到可及库并声明覆盖范围，不声称全局 |
| 分类号拿不准 | 给多个候选 IPC/CPC 并说明取舍依据 |

## 底线
专利号必规范化、同族必归并（候选制）、法律状态必回官方核验、计数必闭合、结论分证据强度。不声称全局覆盖，不做法律定性结论。
