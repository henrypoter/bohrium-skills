# 深度研究 Agent Skill — 使用与方法说明

## 这是什么

把「围绕固定科研问题组织文献证据」做成可机检、可复跑的轻量工作流：六要素问题拆解 → 带依赖与停止条件的检索计划 → 留痕的多步工具调用 → 逐字回链的证据综合。对应赛题 agent-f8fb8bda（research 赛道）四个突破方向全覆盖。

## 依赖与安装

- Python ≥3.8，**仅标准库**，无第三方依赖、无网络要求、无 symlinks。
- 文件清单（≤50 个文本文件）：`SKILL.md`、`scripts/research_tool.py`、`scripts/evidence_tool.py`、`templates/`（3）、`examples/minimal/`、`bench/`（bench_run.py + fixtures）、`docs/README.md`。
- 平台安装路径 `/skills/weekly-skill`；本地从 Skill 根目录以相对路径调用即可。

## 机检命令总表（全部纯标准库可执行）

| 命令 | 作用 | 关键错误码 |
|-|-|-|
| `research_tool.py decompose <q.txt> [--out tree.json]` | 六要素槽位抽取+子问题树 | QUESTION_EMPTY |
| `research_tool.py treecheck tree.json` | 拆解树硬校验 | SUBQUESTION_NOT_SEARCHABLE / DEPENDENCY_CYCLE / DUPLICATE_SCOPE / SLOT_UNCOVERED |
| `research_tool.py plan tree.json [--sources ...]` | 生成检索计划 | （先过 treecheck） |
| `research_tool.py plancheck plan.json --tree tree.json` | 计划硬校验 | SUBQUESTION_NOT_PLANNED / PLAN_ORDER_VIOLATION / PLAN_FIELD_MISSING / PLAN_DUPLICATE_QUERY |
| `research_tool.py schema result.json` | 交付契约 | SCHEMA_FIELD_MISSING / CONCLUSION_NO_EVIDENCE / UNDETERMINED_NO_REASON |
| `research_tool.py gain base.json skill.json` | 同输入同权限增益对照 | GAIN_UNFAIR_COMPARISON |
| `evidence_tool.py quote result.json --src-dir DIR` | 引文逐字回原文 | EVIDENCE_QUOTE_MISMATCH / EVIDENCE_FILE_NOT_FOUND / EVIDENCE_LOCATOR_INVALID |
| `evidence_tool.py matrix result.json --src-dir DIR` | 回链/冲突/空白/统计复算 | EVIDENCE_ID_UNKNOWN / CONFLICT_NOT_DISCLOSED / GAP_WITHOUT_BASIS / STATS_MISMATCH |
| `evidence_tool.py audit result.json --src-dir DIR` | 六要点总闸 | ASPECT_MISSING / TOOL_LOG_INCOMPLETE / TOOL_CALL_UNRECORDED |
| `evidence_tool.py replay result.json` | 调用链可复跑 | REPLAY_CHAIN_BROKEN |

所有命令：stdout 输出 JSON；退出码 0 通过 / 1 失败（`errors[]` 带错误码）/ 2 用法错误。

## 适用场景与限制

适用：文献综述、系统筛选、趋势分析、选题评估类的多源证据综合。不适用：单篇精读、元数据方法学审查、全文翻译、写作润色。机检保证结构与回链正确，不代替科学判断；结论不得越过证据范围。

## 失败处理与自查

异常处置表见 `SKILL.md` 第 4 节（检索为空/工具报错限流/PDF 解析失败/证据冲突/权限不足，逐条信号+动作）。自查方法：交付前依次跑 `schema → quote → matrix → audit → replay`，全绿方可 `status:"complete"`；回归基线 `python3 bench/bench_run.py`（36/36）。

## 复用与维护

- 模板：`templates/decomposition_tree.json`、`search_plan.md`、`evidence_matrix.md`、`result_skeleton.json`。
- 最小示例：`examples/minimal/README.md`（示意输出已标明为示例，不冒充正式案例结果）。
- bench fixtures 为合成数据（虚构文献段落），仅用于机检回归。
- 版本：1.0.0（2026-12-04）。维护：改动 scripts 后必须重跑 bench 保持全绿。
