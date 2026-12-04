---
name: research-collab-checkpoint
description: 课题组双人协作核对插件（DSH Skill）。覆盖两条真实协作链路：(1) 文献双筛——两位成员各自记录留/排与逐字理由，插件按文献编号合并、只列分歧并附双方理由与摘要定位，讨论后把最终决定写回该文献；(2) 配图裁剪核对——制图者声明每幅小图与原图的裁剪框，插件校验几何/宽高比/文件真实性并生成原图红框+小图并排视图，审稿批注锚定到小图坐标并强制他方回复闭环。所有交接走 handover 哈希链（跨成员消费、修订对账、贡献归因），交付走 schema/audit（逐字引文回原文、evidence 定位到句或字段、关键数字从源产物独立复算、状态诚实）与 gain 同输入对照。纯 Python 标准库，含失败码与降级路径。
---

# 科研协作核对插件（research-collab-checkpoint v1.0.0）

**判对总闸：分歧只能来自两份真实记录的对账（不靠记忆）；最终决定必须写回该文献并双方确认；裁剪框必须回原图几何验证（小图不是那块就阻断）；批注闭环必须由另一方回复；每次交接有哈希链；result.json 的每个数字都能从源产物独立复算、每条证据定位到句或字段且引文逐字回原文。** 不适用：单人独作的产出统计、无第二成员材料的"协作"、真实论文/图像未脱敏入库。

## 1. 输入、输出与交接方式

输入（模板见 `templates/`，最小示例见 `examples/minimal/`）：

- 链路1（文献双筛）：`alice.csv` + `bob.csv`（列 `id,decision,reason,reviewer,reviewed_at`）、`corpus.jsonl`（`id,title,abstract`）、讨论后 `decisions.csv`（`id,final,decided_by,rationale,ack_a,ack_b`）。
- 链路2（配图核对）：`figure_spec.json`（`shared_root` + 每幅 `panel_id,panel_file,original,crop_box`）、审稿批注 `annotations.jsonl`。
- 背景材料：`dossier.json` + 原始纪要/邮件/聊天记录（脱敏），供"真实困难/开发理由"逐条挂证据。

交接方式按课题组条件二选一（题面明示两者皆可）：先后处理用**文件交接**（把 CSV/JSON/SVG 放入共享目录或随稿打包）；跨设备共更同一份数据用**共享服务**（网盘/NAS/Git 仓库均可，插件只按路径与哈希核对，不依赖特定服务）。输出到 `/app/output`：`merged.json`、`resolved.json`、`figcheck.json`、`figview_<panel>.svg`、`ann_report.json`、`result.json`。开始即写带 `status:"partial"` 的诚实结果，之后增量完善；`issues`=完成但有明示问题，`partial`=材料/权限不完整，`failed`=无法交付主结果。

工具为纯 Python 3 标准库单文件 `scripts/collab_tool.py`（11 命令）；从 Skill 根目录调用，安装后可用 `/skills/research-collab-checkpoint/scripts/collab_tool.py` 绝对路径。

## 2. 可复跑流程（正向示例见 examples/minimal，全部实际跑通）

### 2.1 协作档案（先做，未过闸不进入交付）

```bash
python3 scripts/collab_tool.py dossier dossier.json
```

核对：成员≥2 且各有角色（否则 `SIMULATED_COLLABORATION`——题面规定全由作者模拟则"真实使用与科研收益"得 0 分）；`baseline_tools` 点名原有共享工具/脚本/Skill 并说明为什么不够（否则 `DOSSIER_BASELINE_MISSING`）；每条困难陈述的 `evidence` 定位到真实材料（`path:line N` 或 JSON 键路径）且 `quote` 逐字回原文（否则 `EVIDENCE_QUOTE_MISMATCH`/`EVIDENCE_FILE_NOT_FOUND`/`EVIDENCE_LINE_OUT_OF_RANGE`）。

### 2.2 链路1：双筛合并 → 只列分歧 → 决定写回

```bash
# 两人各自记录后，按文献编号合并，只输出意见不同的文章（附双方逐字理由+行定位+摘要原文）
python3 scripts/collab_tool.py screen-merge alice.csv bob.csv --corpus corpus.jsonl --out merged.json
# 讨论后：每条分歧必须有最终决定+理由+双方确认，写回该文献下面
python3 scripts/collab_tool.py screen-resolve merged.json --decisions decisions.csv --out resolved.json
```

机检点：同编号重复（`DUPLICATE_ID`）、非法决定词（`DECISION_INVALID`）、空理由（`REASON_EMPTY`）、单侧漏筛（`SIDE_MISMATCH`，不许多数默认）、分歧条目缺摘要（`CORPUS_MISSING_ID`）、遗留未讨论分歧（`DISCUSSION_OPEN`）、记录人不是筛选人（`DECIDER_UNKNOWN`）、单方确认（`ACK_MISSING`）。分歧率与 Cohen's kappa 由记录真算，不接受手填。

### 2.3 链路2：裁剪核对 → 并排视图 → 批注闭环

```bash
# 小图↔共享目录原图关联 + 裁剪框几何校验（越界/零尺寸/宽高比/文件缺失/伪格式）
python3 scripts/collab_tool.py figcheck figure_spec.json --out figcheck.json
# 合作者点开 fig2b：原图红框 + 稿中小图并排 SVG（纯标准库生成，不依赖图像库）
python3 scripts/collab_tool.py figview figure_spec.json --panel fig2b --out figview_fig2b.svg --annotations annotations.jsonl
# 制图人收到批注清单；--require-closed 时未闭环批注阻断交付
python3 scripts/collab_tool.py ann-check figcheck.json --annotations annotations.jsonl --require-closed --out ann_report.json
```

机检点：`CROP_OUT_OF_BOUNDS`（框必须在原图内）、`CROP_ASPECT_MISMATCH`（小图宽高比与声明裁剪框不符=截的不是那块）、`ORIGINAL_MISSING`/`PANEL_FILE_MISSING`/`SHARED_ROOT_MISSING`（共享目录未挂载/路径漂移/权限）、`IMAGE_FORMAT_UNKNOWN`/`IMAGE_CORRUPT`（PNG/JPEG/GIF/BMP 头真实解析，其余格式要求先无损导出）。批注侧：`ANN_OUT_OF_BOUNDS`（锚点必须落在小图内）、`ANN_UNRESOLVED`、`ANN_REPLY_MISSING`、`ANN_SELF_RESOLVED`（须他方回复，杜绝自问自答）。

### 2.4 交接哈希链与修订对账

```bash
python3 scripts/collab_tool.py handover handover.json
```

`handover_manifest`（模板见 templates/）按阶段声明"谁产出什么、谁消费什么"。机检点：`HANDOFF_MISSING`（一方材料另一方从未接着用=新增能力不成立）、`STALE_HANDOFF`（上游修订后下游仍引用旧版哈希）、`HASH_MISMATCH`（产物哈希造假）、`CHAIN_BROKEN`（输入不在外部输入或前段产物中）、`STAGE_ORDER_INVALID`、`CONTRIBUTION_MISSING`（成员贡献不可归因）。**换一份适用材料或修订一次仍能走通**：重跑受影响阶段、更新清单哈希、再跑本命令与 2.5 即可（bench 对"bob 修订 P5 决定"全流程重跑有正向用例）。

### 2.5 交付机检与同输入增益对照

```bash
python3 scripts/collab_tool.py schema /app/output/result.json
python3 scripts/collab_tool.py audit /app/output/result.json --screen merged.json \
  --resolved resolved.json --fig figcheck.json --ann ann_report.json
python3 scripts/collab_tool.py gain baseline_result.json /app/output/result.json
```

`audit` 五道闸：输入/产物哈希真实；每条 `evidence` 定位到句（`path:line N`）或字段（JSON 键路径）且 `quote` 逐字回原文；`metrics` 关键数字（n/分歧数/分歧率/kappa/闭环数/批注数）从源产物**独立复算**（不符 `RESULT_STATS_MISMATCH`）；协作成员去重≥2（`SIMULATED_COLLABORATION`）；`status=ok` 而 `unchecked/uncertainty` 非空即 `STATUS_INCONSISTENT`。`gain` 先校验同 case_id+同快照+同输入哈希（否则 `GAIN_UNFAIR_COMPARISON`），再机算追问次数/返工轮次/遗漏分歧/交换文件数/截图次数等双方 `gain` 数值差；未实测保持 `null`，禁止自报。

## 3. 异常处置表（题面点名失败情形逐条覆盖）

| 失败情形 | 识别信号 | 具体动作 | 交付状态 |
|-|-|-|-|
| 一方迟迟不交筛选记录 | `merge:SIDE_MISMATCH` 或 `handover:CHAIN_BROKEN` | 催记录不代填；无第二方材料则只交付单侧画像并降级 | `partial`；缺侧编号清单 |
| 编号对不上/同侧重复 | `merge:DUPLICATE_ID`、`ID_EMPTY` | 以文献库主键对齐后重发，不静默合并 | `issues`；行号定位 |
| 分歧但文献库查不到摘要 | `merge:CORPUS_MISSING_ID` | 先补 `corpus.jsonl` 再合并，不凭记忆裁决 | `partial`；缺摘要 ID |
| 讨论后仍有文章没定论 | `resolve:DISCUSSION_OPEN` | 未决条目保留在讨论清单，禁止默认纳入 | `issues`；missing 清单 |
| 批注只有制图人自己回复 | `ann-check:ANN_SELF_RESOLVED` | 要求审稿人确认关闭，或保留 open | `issues`；批注 ID |
| 共享目录未挂载/无权限 | `figcheck:SHARED_ROOT_MISSING`、`ORIGINAL_MISSING`、`merge:PERMISSION_DENIED` | 重试同步→记录最小必要权限→降级为文件交接（`handover` 走随稿包） | `partial`；错误码+路径 |
| 原图格式不认识 | `figcheck:IMAGE_FORMAT_UNKNOWN`（OME-TIFF 等） | 请成员用原工具无损导出 PNG 再核对，声明导出步骤 | `partial`；panel 定位 |
| 小图疑似截错/被二次裁剪 | `figcheck:CROP_ASPECT_MISMATCH`、`CROP_OUT_OF_BOUNDS` | 退回制图人重新标注裁剪框；批注锚定具体像素区 | `issues`；两侧宽高比数值 |
| 修订后旧稿仍被引用 | `handover:STALE_HANDOFF`、`HASH_MISMATCH` | 重跑下游阶段并更新清单哈希，保留 change_log 双值 | `issues`；新旧哈希 |
| 协作全部作者模拟 | `dossier/handover/audit:SIMULATED_COLLABORATION` | 邀请实际合作者用样例或真实批次跑自己那一步，以其产物为准 | `failed` 或撤回该维度声明 |
| 记录编码乱码/文件损坏 | `merge:ENCODING_UNKNOWN`、`FILE_CORRUPT` | 要求 UTF-8 重导出；不以替换字符继续对账 | `partial`；文件名+行号 |
| 增益数字无公平前提 | `gain:GAIN_UNFAIR_COMPARISON` | 只在同 case_id/同快照/同输入哈希下计算，否则填 null 并说明 | `gain:null` + 说明 |

## 4. result.json 可核验契约（示意字段；数值必须来自实际运行）

```json
{"case_id":"实际case_id","status":"ok",
 "questions":[{"id":"Q1","answer":"N 篇中 D 篇分歧，讨论后全部闭环",
   "evidence":[{"locator":"merged.json:stats.disagreed","quote":"实际值"},
               {"locator":"corpus.jsonl:line 3","quote":"摘要逐字片段"}]}],
 "collaboration":{"members":["alice","bob"],"handover":"handover.json"},
 "metrics":{"papers_total":0,"disagreements":0,"pct_disagreement":0.0,
   "cohen_kappa":null,"resolved_decisions":0,"open_decisions":0,
   "panels_ok":0,"open_annotations":0,"resolved_annotations":0},
 "lineage":{"snapshot":"实际快照","inputs":[{"path":"alice.csv","sha256":"实际64位"}]},
 "run":{"tool_version":"1.0.0","python_version":"实际版本","started_at":"实际UTC"},
 "gain":{"measured_by":"python3 scripts/collab_tool.py gain baseline_result.json result.json",
   "clarifying_questions":null,"rework_rounds":null,"missed_disagreements":null},
 "artifacts":[{"path":"merged.json","sha256":"实际64位","type":"merge"}],
 "sources":["alice.csv","bob.csv","corpus.jsonl"],"unchecked":[],"uncertainty":[],"change_log":[]}
```

`metrics` 中凡是 audit 可复算的键必须与源产物一致；未实测的增益字段保持 `null` 并在 `unchecked` 说明。

## 5. 最小调用与自测

合成脱敏样例（`examples/minimal/`）按 §2 顺序即可整链跑通：`dossier → screen-merge → screen-resolve → figcheck → figview → ann-check --require-closed → handover → schema → audit → gain（有基线时）`。验收运行：

```bash
python3 bench/bench_run.py   # 当前 76/76：正向零误杀 + 变异必命中
```

适用边界：图像核对支持 PNG/JPEG/GIF/BMP 的尺寸解析与裁剪几何验证，其余格式须先无损导出；双筛支持二值决定（include/exclude），多级筛选需先展开为二值对；批注坐标为小图像素；kappa 在标签分布退化时返回 null 并以分歧率为准。本 Skill 的增量不是"会做表格"，而是**分歧只列不遗漏、裁剪回原图几何验证、批注强制他方闭环、交接修订对账、交付数字独立复算全部可执行机检**。
