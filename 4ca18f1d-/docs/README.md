# 专业领域中英术语库建设 Skill — 使用与异常处置

入口：`SKILL.md`（七步流程 + 判据映射表）。本文件：机检命令速查、判断规则细化、异常处置表（题面点名失败情形 → 识别信号 → 具体动作）。

## 命令速查（全部纯标准库，Python 3.8+，无第三方依赖）

```bash
# 1 清点案例材料（指纹 + 实际可用性登记）
python3 scripts/source_tool.py scan --case-dir cases/C02

# 2 术语表/待补证表/证据关联检查（目标 6 条）
python3 scripts/table_tool.py check --terms output/terms.json \
    --pending output/pending.json --evidence output/evidence.json --target 6

# 3 逐条证据核验（引文逐字回原文 + 定位到段 + 数值不编造）
python3 scripts/evidence_tool.py verify --evidence output/evidence.json \
    --terms output/terms.json --pending output/pending.json \
    --sources output/sources.json --case-dir cases/C02

# 4 来源状态真实性 + 不重复计数
python3 scripts/source_tool.py check --sources output/sources.json --case-dir cases/C02

# 5 维护案例（C03）：旧表 → 新表 + changes.json
python3 scripts/maintain_tool.py diff --old cases/C03/existing-library.json \
    --new output/terms.json --changes output/changes.json

# 6 全闭环（七件契约 + 上列全部检查 + 预算与离线纪律 → result.json + gate_report.json）
python3 scripts/gate_tool.py run --manifest manifest.json
python3 scripts/gate_tool.py contract            # 契约与全部规则清单

# 7 交付层
python3 scripts/deliver_tool.py result --file output/result.json --materials cases/C02
python3 scripts/deliver_tool.py gain --compute --baseline base_metrics.json \
    --skill skill_metrics.json --out gain.json
python3 scripts/deliver_tool.py gain --validate gain.json
python3 scripts/deliver_tool.py pack --dir .     # 提交包自检
```

所有工具：stdout 输出 JSON（`ok`/`fails[]`，每个 fail 带 `rule` 名），exit 0 通过 / exit 1 有 fail。

## 判断规则细化

- **引文逐字**：归一化（破折号/全角空格/连续空白）后必须是来源材料的子串，且落在声明的定位单元（P01…）内；在材料中但不在定位单元 → `locator_mismatch`；不在材料中 → `quote_not_verbatim`。
- **引文与条目相关**：引文中必须出现关联条目的中文、英文或别名之一（`quote_not_about_term`）。注意反向同样成立：**关键词出现不等于定义成立**——只有提及、没有定义语境的候选，进待补证表（reason=insufficient_evidence），不得收录。
- **数值不编造**：collected 条目 definition + usage_boundary 中的每个数值 token，必须能在该条目全部证据引文中找到（`fabricated_number`）。
- **收录与待补证互斥**：同一中英对不得既收录又在待补证表（`pending_duplicates_collected`）；collected 必须有 ≥1 条证据（`collected_without_evidence`）；低于数量目标的缺口必须由待补证条目解释（`target_shortfall_unexplained`）。
- **状态语义**：`collected` 仅表示整理者收录，评审状态用独立字段 `review_status` 记录；`origin` 区分已有（existing）/补证（supplemented）/新增（new）。
- **维护纪律**：旧条目消失必须有 merge/delete 记录（`silent_deletion`）；同一概念不得换 ID（`id_not_stable`）；内容变化必须有 changes.json 记录（`unrecorded_modification`）；归并记录去向与理据、update 记录前后值。

## 异常处置表（题面点名失败情形 → 识别信号 → 具体动作）

| 失败情形 | 识别信号 | 具体动作 |
|---|---|---|
| 内容未提供（missing） | sources.json 声明 file 但目录中不存在 | 来源记 missing；依赖条目进 pending（reason=missing）写明缺什么；不编造引文。机检：虚报 missing（文件其实存在）→ `missing_status_misreport` |
| 已有但未读取（unread） | 文件存在可读，本次运行未实际阅读 | 记 unread；不得作为 collected 条目证据来源（`evidence_from_unusable_source`）；相关条目 pending reason=unread |
| 访问失败（access_failed） | 读取抛异常 / 外部链接回查失败（离线环境一律不可访问） | 记 access_failed 并记录失败信号；不编造引文、不静默删除依赖条目；pending reason=access_failed。机检：文件其实可读 → `access_status_misreport` |
| 概念确实不对应（concept_mismatch） | 确读后同名表达与目标概念定义不符 | 仅确读后记录，note 给不对应的依据引文；pending reason=concept_mismatch。不得把「懒得核」记成 concept_mismatch |
| 证据不足/仅提及 | 只有关键词出现，无定义语境 | pending reason=insufficient_evidence；不得为凑数收录（`collected_without_evidence` / `target_shortfall_unexplained`） |
| 中英对应有争议 | 两来源表述冲突或社区用法分歧 | pending reason=disputed，note 记录双方引文；不得单方面定论 |
| 同一论文不同入口 | 多来源条目共享 material_id | 归并计数：counts 合计为 1（`duplicate_source_count`） |
| 超预算（40 步/20 分钟） | steps 或 duration 超上限 | 交付当前结果 + run-log `unfinished` 写未完成部分 + result status=partial；未写未完成说明 → `budget_overrun_undeclared` |
| 平台故障 | 平台侧异常导致运行中断 | run-log `platform_incidents` 记录，本次 result status=invalid_run；修复后同条件重跑，不算作品错误 |
| 离线案例想联网 | 想声称「已完成联网检索」 | 离线建表不得声称联网（`offline_violation`）；外部搜集能力须用提前公开的联网任务另行验证 |

## 已知边界（如实说明）

- 逐字核对在归一化后进行：改换破折号/全角空格不算改写，其它任何字符差异都会命中 `quote_not_verbatim`。
- 定位单元依赖材料中的 `P01…` 段落编号；无编号的材料用 locator `FULL`（只核全文逐字，不核段级定位）。
- 数值守恒按 token 核对，不判断单位与语义是否合理（如「77 K」写成「77 nm」不会被抓）；这类判断留给 Agent 与评审。
- 机检守诚实性与可回查性，不做学术核验：结构全绿 ≠ 概念对应正确。
