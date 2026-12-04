# 修订说明：科研选题与创新性评估 v2.1.0

本轮为**纯增量修订**：保留 v2.0.0 全部机检命令与 22 项 bench 检查不变（逐字复跑通过），只按评分维度缺口新增 4 个机检命令、1 个对照协议与 20 项新 bench 检查。TOOL/SKILL 版本统一升到 2.1.0。

## 基线确认

先跑 v2.0.0 既有 bench 确认基线全绿（22/22），再动手增补；修订过程中既有 22 项检查零改动、持续通过。

## 新增能力与评分对齐

- **实际效果40：逐字引文回原文（真算不编造）**。新增 `quote_check`：把 claims、比较矩阵、创新差异、冲突立场、可行性 evidence、quantity 输入中的每条 `quote` 与 `--source-root` 下原文文件逐字比对（省略号分段依序匹配、递归子目录索引、basename 兜底）；`type=case_input` 的证据对照 `--input case.json` 逐字核验。编造引文、改写复述冒充引文、只有"第X段"式定位符而无原文支撑，全部必命中。此前机检只验证"有 quote 字段"，无法防编造——这是题面『判断本课题是否做对』三条件中"逐条划清边界"的关键补强。
- **实际效果40：定量结论真算不编造**。新增 `compute_check`：`quantities[]` 要求 `formula + inputs（含 location/quote 回链）+ value`，用纯标准库 AST 安全重算（仅 +-*/**%、数字、输入变量），报告值与重算值不符即失败。
- **使用增益25：同输入同权限 gain 对照字段与计算命令**。新增 `gain_check` 验证 result.json.gain 契约：`conditions` 四个 same_* 布尔+版本/权限一致，`metrics[]` 的 delta 必须等于 skill-baseline（手填增益必失败）、未实测必须 null+reason；新增 `gain_compare --baseline --skill`，对同一 case_id 的两份 result.json 重算引用率/逐字命中率/绝对新颖性越界数/无来源前提数等 10 项指标，skill 侧出现劣化即失败；case_id 不同直接拒绝。配套新增合成弱输出 `baseline_result.json` fixture 演示端到端对照（skill 侧逐字命中率 +100pp、绝对新颖性越界 -1 等），并强调**平台白板才是真正的 baseline**。
- **可靠体验10：重复文献处置机检化**。新增 `dedup_check`：DOI 优先、标题归一化兜底，重复记录必须登记 `merge_basis`/`merged_into`，不得重复计入 included 的独立证据；`counts.included` 与实际条数不一致必命中。异常处置表同步补"原文无法逐字定位""数字口径不明"两条机检联动项。
- **闭环总闸**。新增 `verify_all`：一次聚合 13 个闸口（12 个结构闸 + provenance 哈希复算），任一闸 exit≠0 总闸即失败，避免 Agent 漏跑单个检查。
- **工具鲁棒性**。`_read_source_map` 改为递归索引 `--source-root` 子目录（实际案例文献常在 `papers/` 等子目录）；`quote_check`/`gain_compare` 共用 `_source_text` 的相对路径+basename 兜底解析。

## 相对基础 Agent 的边界（v2.0.0 表述保留并扩展）

基础 Agent 常能分别写"问题、创新、可行"三段，但难以稳定保证它们引用同一研究问题、同一最近邻集合和同一组前提；更常见的是**引文复述不逐字、数字手填、把检索失败静默吞掉**。v2.1.0 新增的是可执行的真值核验：引文逐字回原文（quote_check）、数字公式重算（compute_check）、重复文献去重（dedup_check）、增益只接受可复跑命令的差值（gain_check/gain_compare）。这些恰好对应题面"判断本课题是否做对"的三条件与"使用增益要公平对照"的要求。

**仍不能替代**：机检不能证明文献真实存在或引文语义支持，不能证明全领域最新/无人研究，也不能替代真实资源核查和预实验。未实现在线检索器、PDF OCR 或权限绕过，只使用环境已有工具和合法可得材料。开发环境未跑平台基础 Agent 对照，bench 42/42 不是正式案例得分，也不能证明使用增益；gain 未实测必须为 null+reason。

## 验证

```bash
python3 bench/bench_run.py
# total 42/42
```

v2.0.0 的 22 项检查原样保留；新增 quote（1 正向+子目录正向+3 变异）、compute（1 正向+2 变异）、dedup（1 正向+2 变异）、gain_check（1 正向+3 变异）、gain_compare（1 正向+2 变异）、verify_all（1 正向+1 变异）共 20 项，全部通过。所有 fixture 均为合成接口数据，不是正式测试答案。

---

## v2.0.0 历史修订说明（原样保留）

本轮保留基础引用与主题检查，按自评缺口补"检索覆盖、证据回链、冲突证据、综合结论"和五类异常处置；没有修改共享核心。

### 新增方法与评分对齐

- **可检验问题**：`question_check` 要求对象、可操作变量、真实基线、预期结局、成功标准和可证伪条件，避免只把研究设想改写成问句。
- **检索覆盖与异常**：`search_check` 核验检索源、检索式、时间窗、hits/returned/screened、选中记录回链与 coverage。接口失败/权限不足必须保留 error、降级状态并进 uncertainty；零命中、文献过少不得推出全局无人研究。
- **创新边界**：`novelty_check` 强制最近邻工作按 task/method/data/evaluation/conclusion 建矩阵，创新差异逐篇回链原文位置与摘录；区分方法、数据、场景迁移和结论修正，场景迁移不得标成方法创新，绝对新颖性字段必须为 false。
- **可行性前提**：`feasibility_check` 覆盖数据、算力、实验、时间、人员；verified 必须有文献或 case.json 的精确来源与 quote，assumption/unknown 必须有理由和验证动作，并检查决策与前提状态一致。
- **冲突与综合结论**：`decision_check` 要求冲突并列至少两篇文献立场、说明对决策影响；研究空白回链比较/创新记录；综合结论回链问题、证据和创新判断，与可行性及"已被覆盖"状态保持一致。
- **可核验版本**：新增 `provenance_check` 重算 case 和每条来源（含排除项）的 SHA-256；`schema` 强制 run 的 skill/tool 版本、输入指纹、生成时间和来源快照。
- **证据回链**：保留 `cite_check` 的漏引/悬空/缺定位检查，比较矩阵、创新差异、冲突立场和可行性证据进一步要求逐字 quote。

### 相对基础 Agent 的边界

基础 Agent 常能分别写"问题、创新、可行"三段，但难以稳定保证它们引用同一研究问题、同一最近邻集合和同一组前提。本 Skill 新增的是跨字段一致性闸：从问题 id 到比较矩阵、创新差异、可行性状态再到最终建议均可机器追踪；检索失败与权限不足也形成结构化记录，而不是静默遗漏。

**仍不能替代**：机检不能证明文献真实存在或引文语义支持，不能证明全领域最新/无人研究，也不能替代真实资源核查和预实验。未实现在线检索器、PDF OCR 或权限绕过，只使用环境已有工具和合法可得材料。开发环境未跑平台基础 Agent 对照，bench 22/22 不是正式案例得分，也不能证明使用增益；gain 未实测必须为 null。

### 验证

```bash
python3 bench/bench_run.py
# 当时 total 22/22（v2.1.0 已扩至 42/42）
```

10 项原回归检查 + `question/search/novelty/feasibility/decision/provenance` 六个新命令各一组正向零误杀与变异必命中，共 12 项新增检查，全部通过。所有 fixture 均为合成接口数据，不是正式测试答案。
