---
name: deep-research
description: 深度研究 Agent：围绕固定科研问题做文献综述/系统筛选/趋势分析/选题评估。六要素问题拆解成可独立检索、带依赖标注的子问题树；检索计划含拓扑顺序、来源范围与停止条件；每条结论回链到逐字落在真实文献行内的证据；冲突证据如实并列，研究空白必须挂到检索缺口；全部统计由矩阵实算，工具调用留参数/返回/重试记录可按记录复跑；提供同输入同权限 gain 对照命令。纯标准库，机检闸正向零误杀、变异必命中。
---

# 深度研究 Agent（v1.0.0）：综合证据，也说明边界

**判对总闸：① 研究问题拆成可独立检索、依赖成 DAG、槽位全覆盖的子问题树；② 每条结论的引文逐字落在 locator 指定的真实文献行内；③ 冲突证据双向披露、研究空白挂到检索步骤、统计数字等于矩阵实算；④ 工具调用留参数/返回数/重试，整条路径可复跑。** 不适用：单篇文献逐句精读、文献元数据方法学审查、全文翻译、写作润色（属相邻课题，本 Skill 只消费其输入）。

## 1. 输入、输出与立即降级

读取 `/input/case.json` 与 `/input/task.md`，沿用原 `output_contract` 与 `case_id`；材料（文献全文/摘要/PDF）按实际文件读取，**不依据标签猜内容，不补造文献或数据**。工作区 `/app/work`，产出 `/app/output/result.json`（含 `case_id/status/research_product/evidence_matrix/uncertainty/sources/decomposition_tree/search_plan/tool_call_log/run/stats/metrics/gain/unchecked/change_log`）。开始即写 `status:"partial"` 的诚实结果并增量完善；`issues`=完成但有明示问题，`partial`=材料/权限不完整，`failed`=无法交付主结果。材料缺失、无法判断、运行失败分别说明，互不混用。

工具均为 Python 3 标准库（≥3.8），从 Skill 根目录调用；安装后可用 `/skills/weekly-skill/scripts/...` 绝对路径。

## 2. 可复跑流程（机检命令清单）

### 2.1 研究问题拆解（方向一）

```bash
python3 scripts/research_tool.py decompose question.txt --out tree.json
python3 scripts/research_tool.py treecheck tree.json          # 硬闸：不通过不得进入检索
```

`decompose` 抽取六要素槽位（研究对象/机制/方法/时间范围/比较关系/证据要求），把子句拆成子问题并标注依赖；Agent 可在此基础上修正，但交付前必须过 `treecheck`：`SUBQUESTION_NOT_SEARCHABLE`（表层改写、缺对象/检索词/证据要求）、`DEPENDENCY_CYCLE`、`DUPLICATE_SCOPE`（两子问题检索词全同=重复查同一批文献）、`SLOT_UNCOVERED`（原问题槽位无人承接）。

### 2.2 检索规划（方向二）

```bash
python3 scripts/research_tool.py plan tree.json --sources pubmed,arxiv,cnki > plan.json
python3 scripts/research_tool.py plancheck plan.json --tree tree.json
```

计划为每个子问题给出检索式、来源范围、停止条件（证据饱和即停），并按依赖排出拓扑序、标注可并行步骤。`plancheck` 拦截：`SUBQUESTION_NOT_PLANNED`、`PLAN_ORDER_VIOLATION`（前置检索必须先行）、`PLAN_FIELD_MISSING`（缺停止条件）、`PLAN_DUPLICATE_QUERY`（同检索式+同来源=无边际收益的追加检索）。

### 2.3 多步工具调用留痕（方向三）

`tool_call_log` 每步必须含 `step_id/tool/params/status/returned_count`，失败或限流步骤必须含 `retries`；`uses` 引用前序步骤产物，使中间产物可被下一步直接使用：

```bash
python3 scripts/evidence_tool.py replay result.json           # 链断即 REPLAY_CHAIN_BROKEN
```

### 2.4 证据综合与逐字回链（方向四）

证据矩阵每条记录：`id/source_file/locator/quote/field/polarity(A|B|neutral)/subquestion_id`。`locator` 为 `L<n>` 或 `L<a>-L<b>`（1 起始行号）。结论分 `fact`（材料事实）/`inference`（合理推断）/`undetermined`（无法确定，必须给 `reason`）。机检：

```bash
python3 scripts/evidence_tool.py quote  result.json --src-dir /app/work/sources
python3 scripts/evidence_tool.py matrix result.json --src-dir /app/work/sources
```

- `quote`：引文必须**逐字**落在定位行内，改写一字即 `EVIDENCE_QUOTE_MISMATCH`；幽灵文献 `EVIDENCE_FILE_NOT_FOUND`；行号越界 `EVIDENCE_LOCATOR_INVALID`。
- `matrix`：结论挂不存在的证据 `EVIDENCE_ID_UNKNOWN`；同一比较字段出现方向性分歧而未进 `uncertainty.conflicts` → `CONFLICT_NOT_DISCLOSED`（禁止只取一方或一句“尚存争议”了事）；研究空白未挂检索步骤/证据 → `GAP_WITHOUT_BASIS`（禁止套话）；`stats.evidence_count/evidence_link_rate` 不等于矩阵实算 → `STATS_MISMATCH`（真算不编造）。

### 2.5 交付契约与六要点总闸

```bash
python3 scripts/research_tool.py schema result.json
python3 scripts/evidence_tool.py audit result.json --src-dir /app/work/sources
```

`audit` = 契约 + 引文 + 矩阵 + 工具记录 + 题集六类要点（问题拆解/检索覆盖/证据回链/冲突证据/综合结论/研究空白）逐点核对，缺任一点 `ASPECT_MISSING`。六命令全绿才允许 `status:"complete"`。

### 2.6 使用增益对照（同输入同权限才比较）

```bash
python3 scripts/research_tool.py gain baseline_result.json result.json
```

`case_id` 与 `lineage.snapshot` 不一致直接 `GAIN_UNFAIR_COMPARISON` 拒绝比较；一致则对 `metrics`（evidence_link_rate/conflict_disclosed/subquestion_searchable_rate/tool_calls 等）逐项算 delta，输出可并入 `result.json.gain` 的对照块（含 `measured_by` 计算命令）。

## 3. result.json 输出契约（与题面三张表对应）

| 题面要求 | 字段 | 机检 |
|-|-|-|
| 研究产物 | `research_product.conclusions[]`（fact/inference/undetermined，挂子问题） | schema + matrix |
| 证据矩阵 | `evidence_matrix[]`（来源、定位、逐字引文、比较字段、极性、纳排记录进 note/sources） | quote + matrix |
| 不确定性 | `uncertainty.conflicts/gaps/undetermined/bias` | matrix（冲突披露、空白有据） |
| 运行状态 | `status/run/unchecked/change_log` | schema |
| 可复跑 | `decomposition_tree/search_plan/tool_call_log/stats` | treecheck/plancheck/replay/audit |

## 4. 异常处置表（识别信号 → 具体动作）

| 题面点名情形 | 识别信号 | 具体动作 |
|-|-|-|
| 检索为空 | 步骤 `returned_count:0`，status `empty` | 放宽一次检索词并记录新参数；仍空则该子问题标 `unresolved`，对应空白条目 `basis` 挂该步骤号，不得编造证据 |
| 工具报错或限流 | status `error`/`rate_limited` | 指数退避重试≤3 次，每次写入 `retries`；仍失败降级 `partial` 并在 `unchecked` 列明 |
| PDF 解析失败 | 解析器异常/空文本层 | 记 `PDF_PARSE_FAILED`，退回摘要/元数据并在证据 `note` 标 `abstract-only`，该证据不入强结论 |
| 证据互相冲突 | 同 field 出现不同 polarity | 双方同时进 `uncertainty.conflicts` 并说明证据强度与适用范围；禁止只取一方 |
| 权限不足 | 访问被拒/401/403 | 记 `PERMISSION_DENIED` 与受限来源清单，`status:"partial"`，不伪造来源内容 |

## 5. 边界与限制

- 六要素抽取与依赖规则是确定性起点，Agent 应结合语义修正，但**修正后必须重新过机检闸**；机检只认结构与回链，不代替科学判断。
- `quote` 机检面向可定位到行的文本源；PDF 先解析为带行号的文本层再入矩阵。
- 本 Skill 不保证全局完备性/新颖性，不声称完成实验；结论不越过证据范围。
- bench（`python3 bench/bench_run.py`）使用合成数据，36/36 全绿为回归基线。
