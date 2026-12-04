---
name: master-bound-slide-editor
description: >-
  在组织方给定的真实母版/版式模板与起始 deck 上完成学术 PPT 的受控编辑与成稿：检视 deck → 内容-版式分离的
  edit_plan.json（9 种声明式 op：改标题/正文/讲稿/定点替换/换图/改表格/加页/删页/移页）→ 校验(证据定位/
  页数/密度/溢出/素材) → 幂等应用(逐 op before/after 留痕、产物字节级可复现) → 成稿审计(溢出/图片比例与
  裁切/表格/页码联动/字体 fallback/soffice 渲染回归) → 证据逐字回链(引文逐字命中原文/定位含锚点/页面数字
  逐字或 derived 真算) → 页级证据映射与诚实 result.json(output_contract 全字段 + case_id + gain 对照块)。
  母版/版式/主题/字体零改动，槽位不足时按母版版式加页。增益可复核：对基础 Agent 版与 Skill 版用同一套
  measure 规则数指标再 compare，自述与实测不符即判失败，缺侧数据记 unknown 不编造。当任务要求按模板
  编辑或适配已有演示稿、或按其母版生成固定页数学术汇报时使用。仅用标准库 + python-pptx + 预装工具；
  材料不足时诚实降级，不编造数据。
---

# 母版约束学术 PPT 编辑与成稿（Master-Bound Slide Editor）

## 1. 用途

把固定论文/科研材料在**既定母版、起始 deck、固定听众/时长/页数**约束下组织成可编辑、可追溯的学术汇报：

- **受控编辑**：改动只写声明式 `edit_plan.json`（9 种 op，见 `docs/edit_ops.md`），脚本幂等重放并逐 op 留痕——治"改一页改坏母版和后面所有页、说不清哪版是交付版"。
- **内容-版式分离**：Agent 只决定内容与证据（claim/bullets/notes/evidence/图片路径/单元格），版式走母版占位符槽位；脚本不写字体名/颜色，母版/主题零改动（字节门禁）。
- **保真编辑**：定点替换在 run 级完成（保留层级与字重）；换图守原框与兼容裁切、比例不符居中裁切而**绝不拉伸**；改表格按格定位并保留单元格字体；删/移/加页后页脚页码联动、加页补页脚。
- **成稿校验**：`lint` 查页数上限/密度/溢出/素材；`audit` 审溢出、图片比例与裁切、表格、页码、字体 fallback，`--render` 走 soffice→PDF→逐页 PNG 回归（页数==幻灯片数、PNG 非空）。
- **证据映射**：每页主张回链论文 Fig/Table/§/页码；`evidence_tool verify` 强制引文逐字命中原文、locator 含锚点、页面数字逐字或 `derived` 真算；产物为 `/app/output` 下 deck.pptx + 渲染件 + evidence_map.json + change_log.json + gain 对照块 + 诚实 result.json。

**题面五个突破方向 → 本 Skill 的可执行能力**（均纯标准库+python-pptx 命令，bench 逐条回归）：

| 方向 | 能力 | 命令 |
|-|-|-|
| 1 学术页面生成 | 母版空稿上按版式重放 add_slide 成骨架，页承担叙事角色由 evidence 定位 | `deck_tool.py apply`（add_slide）|
| 2 内容编辑 | 压缩/扩写/换受众落到声明式 op，run 级替换保术语与格式 | `apply`（set_*/replace_text）+ `lint` 密度 |
| 3 图表插入 | 换图守原框与原生比例（绝不拉伸）、表格按格定位 | `apply`（set_image/set_table）+ `audit` 比例 |
| 4 演示稿迭代 | plan 即版本：幂等重放、字节级一致、逐 op diff、dst_sha1 指纹 | `apply` + `change_log.json` |
| 5 模板约束与导出渲染 | 母版字节门禁、页码联动、字体 fallback、soffice→PDF→PNG 回归 | `apply` master_guard + `audit --render` |

## 2. 适用条件与不适用

**适用**：`/input/case.json`+`task.md` 给出科研材料与听众/时长/页数/模板约束，提供起始 deck 时在其上编辑适配；只给模板时以其母版版式加页成稿（生成=在母版空稿上重放 add_slide，与编辑同一管线）。

**不适用**：论文精读、文字润色、科研绘图数据可视化本身、PPT 软件开发。材料不可读时按第 7 节降级，**禁止**凭文件名/标签补造内容或数字。

## 3. 文件清单与依赖

仅 Python 标准库 + python-pptx（预装）；渲染用预装 soffice/pdftoppm/pdfinfo。`$SKILL`=Skill 安装目录（评测时 `/skills/weekly-skill`）。

- `scripts/deck_tool.py`：`inspect`（页/版式/占位符/图片/表格清单）｜`apply`（幂等重放+逐 op 留痕+母版字节门禁）｜`lint`（页数/密度/溢出/素材硬校验）｜`audit`（成稿审计，`--render` 含渲染回归）。
- `scripts/result_tool.py`：`init-result`（按 case.json 的 output_contract 落诚实骨架）｜`check`（证据定位/字段/op 参数校验）。
- `scripts/evidence_tool.py`：`verify`（引文**逐字回原文**命中、locator 含 §/Fig/Table/p.N 锚点、页面数字逐字或 `derived` **真算**声明复核，禁按印象取整）。
- `scripts/gain_tool.py`：`measure`（同一套规则对任意 deck 数指标：讲稿/证据齐备、密度、溢出、图片变形、页码、母版、渲染）｜`compare`（逐指标 delta+加权分，自述与实测不符即失败，缺侧记 unknown）｜`inject`（gain 块含 `computation_commands`/`control_conditions` 写入 result.json）。
- `scripts/selftest.py`：自证夹具（自造 deck→9 op→幂等/门禁/比例/页码/异常断言；`--render` 加渲染回归），改动后必跑。
- `bench/bench_run.py`：全命令回归基准（正向零误杀+变异必命中，`--render` 含渲染与全链路），收尾须全绿。
- `docs/edit_ops.md`：op 词汇、幂等/留痕、母版保护、页码联动、密度规则；`docs/example.md`：最小调用示例（自拟材料，标注示例）。
- `templates/edit_plan.schema.json`：edit_plan 结构契约（含 evidence.quote / derived 字段）；`templates/evidence_map.template.json`：页级证据映射模板；`templates/gain_control.template.json`：增益对照条件模板。

## 4. 运行时契约与预算纪律（必须遵守）

- 先读 `/input/case.json`（case_id、task、**output_contract 字段清单**）与 `task.md`、真实材料，不凭标签臆造；过程产物 `/app/work`，交付 `/app/output`。
- **先写诚实 result.json 再增量改进**：步骤 1 后立刻 `init-result` 落骨架（status=partial），每阶段就地更新；预算过半（64 请求/900 秒）即收尾为诚实部分结果。
- **预算**：每案例 ≤12 次模型请求、全程 ≤600 秒；检视/校验/应用/审计/渲染全走本地脚本不占请求。单次响应（含推理）≤16384 token：材料分段读，edit_plan 分片写盘再合并。
- **诚实**：status ∈ success/partial/failed 并写清原因；读不到的页、缺图、位图无法取数、字体缺失进 `uncertainties`；"材料缺失/无法判断/运行失败"分开写；数字与图注逐字来自材料，禁止按印象取整。

## 5. 执行流程（括号=模型请求数，合计 ≈8–10 次）

0. **读题（1）**：case_id、听众/时长/页数上限、起始 deck 与模板路径、output_contract 字段；列出材料文件。
1. **取材料与检视（1）**：`pdftotext -layout 论文.pdf /app/work/paper.txt`（扫描件 OCR，质量记 extraction_notes.md）；`deck_tool.py inspect deck.pptx /app/work/deck_map.json` 确认版式名、占位符 idx、**图片槽 px/crop/aspect_dev 与表格 rows/cols**；随即 `result_tool.py init-result /input/case.json /app/output/result.json`。
2. **主线提取（1）**：问题/方法/结果/限制四要素；数字、单位、图注逐字摘录并记定位（§x.y p.N / Fig.k / Table k）。
3. **编辑计划（1–2）**：写 `/app/work/edit_plan.json`。每页唯一主张（讲稿写结论而非照抄页面）；改内容 `set_*`，换图 `set_image`（只给图片路径，框/裁切由脚本守比例），表格数字 `set_table` 按行列列出，重排 `move_slide`，多余页 `delete_slide`，缺口按母版版式 `add_slide`；结果性主张 ≥1 条 `evidence` 定位（含 **逐字 quote**）；页面上由原文数字**推算**出的值（如差值/倍率/占比）必须附 `derived:[{"value","expr"}]`，expr 只允许数字与 +-*/()，字面量本身须来自原文。**op 按 op_id 字典序执行，`slide` 是"该 op 执行前"的页码**：结构变更前后的 op 要推演页码，不确定就拆两轮 plan。
4. **校验（0）**：`result_tool.py check` + `deck_tool.py lint` + `evidence_tool.py verify edit_plan.json --text /app/work/paper.txt`（引文逐字回原文/定位锚点/数字真算三关）；fail 必修（≤2 请求内改 plan 重跑），warn 记取舍理由。
5. **幂等应用（0）**：`deck_tool.py apply edit_plan.json 起始deck /app/output/deck.pptx /app/output/change_log.json`；核对 `ops_applied==ops_total`、failed/skipped 必须解释；`master_guard_ok=false` 立即降级 partial；`dst_sha1` 记版本。
6. **成稿审计（0–1）**：`deck_tool.py audit edit_plan.json /app/output/deck.pptx /app/output/audit_report.json --render`。`hard_fails` 必须为空（页码未联动 / 换图后变形 / 渲染页数≠幻灯片数 / PNG 空 → 改 plan 重放）；`overflow` 非空则压缩文案或 `set_body fit=notes` 把末条要点移入讲稿；`fonts_missing`、`pages_without_pagenum` 写 uncertainties。
7. **增益对照（0）**：平台对照运行产生基础 Agent 版 deck 时，`gain_tool.py measure` 双侧同规则各测一次（`--evidence/--text/--pdf/--png-glob/--template` 能给的都给），`compare` 出逐指标 delta，`inject` 把 gain 块（含计算命令与对照条件）写入 result.json；拿不到对照侧就如实写 `unknown`，**禁止**只交自述。
8. **收尾（1）**：写 `evidence_map.json`（页→op→证据定位→**逐字摘录** ≤25 字）与 `speaker_notes.md`；对 evidence_map 再跑一次 `verify --text` 确认回链；更新 result.json：output_contract 全字段填实际文件名 + status/sources/uncertainties/change_log/gain，引用 check/lint/verify/audit 与渲染结果。

## 6. 输出清单（/app/output）

1. `result.json`（含 `gain` 块：同输入同权限 measure/compare 结果与计算命令，无对照侧时记 unknown）；2. `deck.pptx`（母版/主题继承，备注含讲稿）；3. `deck.pdf` + `preview-*.png`；4. `evidence_map.json`（逐字引文回链）；5. `change_log.json`（逐 op sha1+预览、hits/replace_mode、moved_to_notes、pagenum_sync、master_guard、dst_sha1）；6. 复制 `edit_plan.json`/`check_report.json`/`lint_report.json`/`verify_report.json`/`audit_report.json`/`gain.json` 备查。

## 7. 异常处理与诚实降级

| 异常（题面点名情形） | 识别信号 | 处置（具体动作） |
|-|-|-|
| 材料不足以支撑规定页数/时长 | verify/check 无证据可挂的页 ≥1 | 出实际可支撑页数，status=partial 并写明，不凑页 |
| 论文缺图（引用 Fig.k 但材料无图） | lint `image 不存在`、audit picture_aspect 缺项 | 占位标注"原图缺失，引用 Fig.k 定位"，禁止重绘或编造数据 |
| 图片为位图无法取数 | inspect image.px 有值但无矢量/数据表可抄 | 只引用原图与图注定位；不从位图像素反推数值，无法核对的数字不写 |
| PDF 扫描件/加密/乱码 | pdftotext 空/乱码，extraction_notes 记录 | 用 OCR；仍失败则仅就已读部分成稿，status=partial |
| 模板槽位不足/版式名对不上 | inspect layouts 无匹配版式、apply `layout not found` | 用清单中最接近版式 add_slide 并记 uncertainties |
| `set_image` 缺图或槽位非图片 | lint 先拦缺图；op failed 回因 shape is not a picture | 按 ph_idx/name/shape 重定位或降级为占位说明，不新建游离框 |
| `set_table` 行列越界 | op failed 回显 `(r,c) out of range RxC` | 按 inspect 的 rows/cols 改坐标，禁猜 |
| 字体缺失 | audit `fonts_missing`（fc-list 近似匹配） | 记缺失字体名与 fallback 情况，不伪造替换结果；密度按替代字体留余量 |
| 文字溢出/导出渲染版式塌 | audit `overflow` ratio>1、render ok=false 或 png_empty | 先压缩文案，再 `fit=notes` 移要点入讲稿（留痕 moved_to_notes），不缩母版字号 |
| 页数超限 | lint `编辑后页数超过上限` | 删并低价值页或合并要点后重放，超限不放行 |
| soffice 导出失败/超时 | audit render `pdf not produced`/error | 保留 pptx 与中间件，status=partial 注明预览缺失，不伪造页数 |
| 页码/页脚未联动 | audit hard fail `页脚页码未联动` | 结构变更后脚本自动同步整串页码；仍报错说明页脚是图片/非整串文本，改写或记 uncertainties |
| 数字疑似按印象取整 | verify `number_not_in_source`/`derived_mismatch` | 回原文逐字核对；派生值补 `derived` 真算声明；核不了就删该数字并写 uncertainties |
| op 部分 failed | change_log status=failed/skipped | 能修则改 plan 重放，不能修写 uncertainties（failed 不中断后续 op） |
| master_guard 违规 | change_log `master_guard_ok=false` | 母版被改动：降级 partial，违规部件名入 uncertainties，禁标 success |
| python-pptx 不可用 | import 失败 | 仅交付 edit_plan.json + Markdown 分页稿并注明，不伪造 pptx |
| 无基础 Agent 对照产物 | gain compare 缺侧指标 | gain 字段写 unknown 与原因，不编造增益 |

## 8. 最小调用示例

见 `docs/example.md`：自拟 4 页迷你 deck（含图/表/页脚）→ inspect → edit_plan（9 op）→ check/lint/verify → apply → audit --render → measure/compare/inject（gain），输入输出均标注**示例**。自测：`python3 $SKILL/scripts/selftest.py --render` 与 `python3 $SKILL/bench/bench_run.py --render`（均应全 PASS、退出码 0）。

## 9. 限制、自测与维护

- 只做文本/图片/表格层编辑与槽位填充：不做动画、不重绘图表、不新建游离文本框（换图与改表格必须是 deck 中已有槽位）。
- 换图只保证"显示比例==新图原生比例"：原裁切与新图比例兼容则沿用，否则居中裁切并记 `crop`；不改框的 left/top/width/height。
- 溢出为启发式估算（中文全宽/西文 0.55、行高 1.25，字号取实际 run 字号），最终以渲染预览为准。
- 页码联动只改"整串是页码"的短文本（`第 N 页 / 共 M 页`、`第 N 页`、`Page N of M`、`共 M 页`），不碰正文数字。
- `verify` 的数字检查扫描 op 的 title/bullets/notes/cells/replace 与页级 claim；`Fig.2`/`Table 1`/`p.5` 等引用编号自动豁免；科学计数法（1e17/1×10^17）按整体 token 处理。无 `--text` 时只做结构校验。
- `gain` 的质量分是文件层机械代理指标（密度/溢出/比例/页码/证据齐备/母版/渲染加权），只支撑同条件可比对照，**不认证演示科学质量**；对照侧数据缺失一律 `unknown`。
- v1.4（2026-12）：新增 `evidence_tool.py verify`（引文逐字回原文/定位锚点/数字真算 derived 三关）、`gain_tool.py measure/compare/inject`（同输入同权限增益对照，自述与实测不符判失败）、`bench/bench_run.py`（正向零误杀+变异必命中回归基准）；SKILL.md 流程补 verify/gain 两步。**母版字节门禁保留不放宽**。
- v1.3（2026-11）：新增 set_image/set_table、run 级 replace_text、删页连带清 part、页码联动与加页页脚、audit(--render)、确定性保存（字节级幂等）、selftest；**母版字节门禁保留不放宽**。
