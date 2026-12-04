# 科研协作核对插件（research-collab-checkpoint v1.0.0）

为课题组两条真实协作链路提供 DSH 插件式核对：(1) 两人筛同一批文献——按编号合并、只列分歧、对照摘要与双方理由、最终决定写回该文献；(2) 审稿核对图版——小图关联共享目录原图并声明裁剪框，并排对照视图+图上批注他方闭环。全部能力纯 Python 标准库可执行机检。

## 文件清单

| 路径 | 用途 |
|-|-|
| `SKILL.md` | Skill 本体：用途、调用方式、两链路流程、异常处置表、result.json 契约 |
| `scripts/collab_tool.py` | 纯标准库工具（11 命令，见下）；Python ≥3.8，无第三方依赖 |
| `templates/` | 筛选记录/文献库/讨论决定/配图规格/批注/交接清单/协作档案骨架 |
| `examples/minimal/` | 合成脱敏最小示例（3 篇文献 + 1 幅图，全部产物实际跑出，非正式案例答案） |
| `bench/bench_run.py` | 正向零误杀 + 变异必命中回归（当前 76/76） |

## 机检命令清单

| 命令 | 题面对应 | 通过/阻断 |
|-|-|-|
| `dossier D.json` | 真实困难+开发理由（科研问题与插件价值 30） | 成员≥2、原有工具点名、引文逐字回原始材料；否则 `SIMULATED_COLLABORATION/DOSSIER_BASELINE_MISSING/EVIDENCE_QUOTE_MISMATCH/EVIDENCE_FILE_NOT_FOUND/EVIDENCE_LINE_OUT_OF_RANGE` |
| `screen-merge A.csv B.csv --corpus C.jsonl [--out merged.json]` | 链路1 合并只列分歧（新增能力15） | `DUPLICATE_ID/DECISION_INVALID/REASON_EMPTY/SIDE_MISMATCH/CORPUS_MISSING_ID/FILE_CORRUPT/ENCODING_UNKNOWN/PERMISSION_DENIED/INPUT_NOT_FOUND/COLUMN_MISSING` |
| `screen-resolve merged.json --decisions D.csv [--out R.json]` | 链路1 最终决定写回该文献（结果可靠15） | `DISCUSSION_OPEN/RESOLVE_UNKNOWN_ID/DECISION_INVALID/DECIDER_UNKNOWN/RATIONALE_EMPTY/ACK_MISSING` |
| `figcheck spec.json [--aspect-tol T] [--out F.json]` | 链路2 裁剪核对（结果可靠15） | `CROP_OUT_OF_BOUNDS/CROP_INVALID/CROP_ASPECT_MISMATCH/ORIGINAL_MISSING/PANEL_FILE_MISSING/DUPLICATE_PANEL/SHARED_ROOT_MISSING/IMAGE_FORMAT_UNKNOWN/IMAGE_CORRUPT` |
| `figview spec.json --panel P --out V.svg [--annotations A.jsonl]` | 链路2 原图红框+小图并排（"点开图2B"） | `PANEL_UNKNOWN`；继承 figcheck 全部阻断 |
| `ann-check F.json --annotations A.jsonl [--require-closed] [--out AN.json]` | 链路2 批注闭环（新增能力15） | `ANN_PANEL_UNKNOWN/ANN_COORD_INVALID/ANN_OUT_OF_BOUNDS/ANN_EMPTY/ANN_STATUS_INVALID/ANN_REPLY_MISSING/ANN_RESOLVER_MISSING/ANN_SELF_RESOLVED/ANN_UNRESOLVED` |
| `handover manifest.json` | 交接闭环+贡献归因（结果可靠15+真实使用20） | `SIMULATED_COLLABORATION/INPUT_NOT_FOUND/STAGE_ORDER_INVALID/STALE_HANDOFF/CHAIN_BROKEN/STAGE_NO_ARTIFACT/ARTIFACT_MISSING/HASH_MISMATCH/HANDOFF_MISSING/CONTRIBUTION_MISSING/MEMBER_UNKNOWN` |
| `schema/audit R.json [--screen M] [--resolved R2] [--fig F] [--ann AN]` | 交付总闸（结果可核验） | 契约、哈希真实、evidence 定位到句或字段、逐字引文回原文、数字独立复算（`RESULT_STATS_MISMATCH`）、成员≥2、状态诚实 |
| `gain B.json S.json` | 使用增益对照（真实改善20） | 同 case_id+同快照+同输入哈希才计算，否则 `GAIN_UNFAIR_COMPARISON`；未实测字段 null |
| `selftest` | 数值/图像例程已知值自检 | kappa/PNG 头/宽高比容差已知值 |

## 使用与验收

```bash
python3 bench/bench_run.py   # 期望 total 76/76
```

按 `SKILL.md` §2 顺序跑通 `examples/minimal/`（在该目录内逐条执行示例命令即可）。`examples/minimal/README` 见下表说明（每个产物由对应命令实际生成）。DSH 安装/调用：把本目录作为 Skill 放入 DSH 技能目录（实测 DSH 版本与依赖以 README 字段为准；本包无第三方依赖，Python ≥3.8 即可）。边界：图像核对支持 PNG/JPEG/GIF/BMP；OME-TIFF 等请先用原工具无损导出 PNG。双筛当前为二值决定。正式协作批次与基础 Agent 对照成绩由实际使用产生，本仓库不含预制答案。
维护：新增判据须同步补 bench 正向+变异各至少一项。
