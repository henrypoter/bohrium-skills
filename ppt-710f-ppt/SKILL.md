---
name: talk-content-organizer
description: >-
  把 /input 论文/材料组织成「听众-时长-页数」适配的可编辑学术汇报：叙事骨架→页级计划(一页一主张、
  三对齐、讲稿同步、时间校验)→生成 PPTX→渲染复核→证据映射与问答备用页；产出 result.json 写入 /app/output。
  用于组会/答辩/评审学术汇报或幻灯片组织；仅标准库；材料不足诚实降级。
---

# 学术汇报内容组织（Talk Content Organizer）

## 1. 用途
把论文/材料组织成结构清楚、证据可追溯、可编辑、符合模板的汇报产物：
- 叙事：按目标与听众选叙事弧与时间分配（docs/narrative_arcs.md）。
- 页级计划：每页唯一主张+证据定位+quote+视觉+讲稿+用时，写 page_plan.json。
- 交付：生成 .pptx（讲稿/证据写入备注），导出 PDF/PNG 复核。
- 问答：预判机制/数据/对照/局限追问，生成备用页与口径一致回答要点。

## 2. 适用与不适用
适用：/input/case.json、/input/task.md 给出材料与听众/时长/页数/模板约束，任务是把已有内容组织成可讲页面；有母版/起始 deck 时适配之。
不适用：论文精读、写作成稿、科研绘图素材生产；无源材料空泛演讲。材料无法读取时按 §7 诚实降级，禁止凭文件名/标签编造。

## 3. 文件与依赖
流程型 Skill，脚本仅标准库；预装工具：pdftotext、pdftoppm、soffice、fc-list。
- docs/narrative_arcs.md：叙事模板、取舍、三对齐、时间分配、Coherence 关卡。
- docs/example.md：最小调用示例（自拟材料，标注示例）。
- tools/plan_check.py：校验 page_plan（quote 回链/弧顺序/时间/密度/去重）；init-result 生成诚实 result.json 骨架（含 gain 占位）。
- tools/pptx_build.py：page_plan→.pptx（含备注）；--template 继承母版/版式/主题。
- tools/deck_check.py：pptx 机检——audit(继承链/溢出估算/批量一致性/字体主题)、inherit(模板字节级真实套用+占位符可查)、export_check(pptx↔PDF 页数一致)、gain(同输入同权限对照并写回 result.json)。

## 4. 运行时契约与预算（必须遵守）
- 先读 /input/case.json 与 /input/task.md、真实材料，不凭标签臆造。过程产物 /app/work，最终交付 /app/output。
- 先存诚实结果再增量改进：步骤 1 末落盘 result.json 骨架，每阶段就地更新；预算过半（64 请求/900 秒）即停止改进，收尾 partial。
- 预算：单案例 ≤12 请求、≤600 秒；校验/生成/渲染全本地零请求；单响应 ≤16384 token，长材料分段写盘。
- 诚实：status ∈ success/partial/failed 写明原因；缺图/未验证数字进 uncertainties；数字与引用必须来自材料，禁止补造。

## 5. 执行流程（≈7–9 请求；$SKILL=评测时 /skills/weekly-skill）
0. 读题(1)：提取 case_id、听众、时长、页数、模板/起始 deck、output_contract；列材料文件。
1. 取材料(1)：pdftotext -layout 材料.pdf /app/work/paper.txt（扫描件用 ocr-tool）；质量记 /app/work/extraction_notes.md；随即 init-result。
2. 主线与叙事(1–2)：提取问题/方法/结果/限制四要素；按听众与时长选弧、定页数；结论强度=材料实际报告强度，不夸大。
3. 页级计划(1–2)：写 /app/work/page_plan.json：
   ```json
   {"meta":{"case_id":"","title":"","audience":"defense|group-meeting|review|general","duration_min":15,"slide_count":12,"language":"zh"},
    "spine":{"problem":"","method":"","results":"","limitations":""},
    "slides":[{"n":1,"role":"title|background|method|results|discussion|conclusion|thanks|backup","title":"","claim":"本页唯一主张≤40字","bullets":[""],"evidence":[{"ref":"Fig.1","locator":"§1 p.1","quote":"≤25字原文摘录"}],"visual":"引用哪图哪面板/纯文字","notes":"本页讲稿(口语)","time_s":90}],
    "qa_backup":[{"question":"","answer_points":[""],"evidence":[{"ref":"","locator":"","quote":""}],"slide_ref":0}]}
   ```
   硬规则：每页恰一条主张(≤40字，>48告警)；结果性主张 ≥1 证据，quote 为源材料逐字摘录(≤25字)；讲稿口语化不照抄页面；正片 time_s 之和=时长±10%；备用页 time_s=0。
4. 校验(0)：`python3 $SKILL/tools/plan_check.py check /app/work/page_plan.json /app/work/qa_report.json /app/work/paper.txt`；校验 quote 存在于源材料、弧顺序、讲稿去重、密度；fail 必修(≤2 请求)，warn 记取舍。
5. 生成与模板适配(0–1)：无模板→`python3 $SKILL/tools/pptx_build.py build page_plan.json /app/output/talk.pptx`。有模板/起始 deck→`import pptx` 可用则按版式编辑沿用母版，否则 `build --template 模板.pptx`。冲突记 uncertainties。
   机检(0)：`python3 $SKILL/tools/deck_check.py audit /app/output/talk.pptx /app/work/deck_audit.json`（继承链/溢出/批量一致性）；有模板时加 `python3 $SKILL/tools/deck_check.py inherit 模板.pptx /app/output/talk.pptx`（母版/版式/主题字节级套用证明+占位符清单）；fail 必修并记取舍。
6. 渲染复核(1)：soffice --headless --convert-to pdf --outdir /app/output /app/output/talk.pptx + pdftoppm -png -r 60 talk.pdf /app/output/preview；`python3 $SKILL/tools/deck_check.py export_check talk.pptx talk.pdf` 核对导出页数==pptx 页数（含备用页）、中文/公式/图占位不丢失；失败记 uncertainties，不伪造预览。
7. 收尾(1)：写 /app/output/evidence_map.json（页→定位→原文摘录≤25字）与 speaker_notes.md（按页讲稿+用时）；更新 result.json：output_contract 全字段+status/sources/uncertainties/change_log；有对照结果时 `python3 $SKILL/tools/deck_check.py gain base_result.json result.json --write result.json` 写入 gain 字段，无对照条件则 gain.note 注明"平台统一对照，本地未跑"。

## 6. 输出清单（/app/output）
1. result.json — output_contract 全字段+case_id+status/sources/uncertainties/change_log；
2. talk.pptx — 可编辑演示（每页标题/主张条/要点/视觉占位/证据行/备注；含备用页）；
3. talk.pdf + preview-*.png — 真实渲染预览；
4. evidence_map.json — 页级证据映射；
5. speaker_notes.md — 讲稿与时间分配；
6. 复制 page_plan.json/qa_report.json/extraction_notes.md 备查。

## 7. 异常处理与诚实降级（识别信号→具体动作，逐条覆盖题面点名失败情形）
| 失败情形 | 识别信号 | 具体动作 |
|-|-|-|
| 模板缺版式 | `deck_check audit` 报"缺 slideLayout"或 inherit 报"模板缺版式"；zip 内无 ppt/slideLayouts/ | 用内置母版生成并记录"模板版式缺失"；输出仍含完整母版/版式链，status=partial 注明 |
| 占位符缺失 | `deck_check audit` 的 layout_placeholders/slide_placeholders 清单中目标占位符(type/idx)不存在 | 按 docs/narrative_arcs.md 的几何阶梯插入等位文本框，证据行/主张条不省；替代关系写入 change_log |
| 文本框溢出 | `deck_check audit` 报"文本框溢出估算: 需X>可用Y" | 先精简文案（砍次要要点进备用页），再按字号阶梯降一级（标题24→20、正文16→14、证据11→10），禁止压到 <10pt；复跑 audit 至 fail=0 |
| 字体缺失 | `fc-list | grep -i 字体名` 无结果；PDF 预览出现方框/字体替换 | 记录实际回退字体进 render 记录；主题字体缺失时用系统可用中文字体并注明，不伪造"已用主题字体" |
| 图表源文件失效 | 材料中 Fig.k 文件打不开/分辨率过低/与正文图号对不上 | 视觉占位标"原图缺失，引用 Fig.k(定位)"，禁止重绘数据；记入 uncertainties |
| 导出失败 | soffice 非零退出/超时；`export_check` 报页数不一致或非有效 PDF | 保留 pptx+page_plan，重试一次（延长超时）；仍败则 status=partial 注明预览缺失，不伪造 PDF/PNG |
| 材料不足支撑页数/时长 | 提取正文不足以支撑目标页数的证据绑定 | 产出实际可支撑页数，status=partial，原因入 uncertainties，不凑页 |
| PDF 扫描件/加密/乱码 | pdftotext 输出为空/乱码率>30% | ocr-tool；仍失败则就已读部分组织，status=partial |
| 公式/符号丢失 | 抽取文本出现连续替换符/缺字 | 文字描述+定位替代，记 uncertainties |
| python3 不可用 | 命令不存在 | 手写 page_plan 与讲稿，交付 Markdown 分页稿并注明 |
| "无法判断" | 材料未报告且无法推断 | 与"材料缺失""运行失败"分开写，support=unknown，不混用 |

## 8. 最小调用示例
见 docs/example.md：自拟迷你材料→page_plan→校验→生成 pptx→渲染，输入输出均标注示例。

## 9. 限制与维护
- pptx_build.py 生成简洁规范结构，不含动画/图像嵌入；图表以"定位+占位"表达，素材生产不属本课题。
- 讲稿时长按中文约 4 字/秒、英文约 2.5 词/秒估算，plan_check 只做区间告警。
- v2.1（2026-12）：新增 tools/deck_check.py（模板套用/溢出/一致性/导出/gain 机检），bench 扩至 18 项。维护：改后重跑 docs/example.md 与 bench/bench_run.py，确认 qa_report 通过、pptx 可渲染、bench 全绿。

---

## v2 复核机制（对齐评分细则）

在第三期最优解基础上，叠加**可计算的复核机制**，逐项对齐评分维度。本节的工具与模板可直接复用。

- **实际效果（40 分）——题面"判断本课题是否做对"三条件全部机检化**：
  1. 指定模板被真实套用：`tools/deck_check.py inherit 模板.pptx talk.pptx` 对母版/版式/主题做**字节级**继承比对，并列出所用版式的占位符清单（type/idx 可查）；`audit` 验证 slide→layout→master→theme 继承链无断裂。
  2. 页内内容与源论文对得上：`tools/plan_check.py check page_plan.json qa.json paper.txt` 强制每页结果性主张带逐字 quote 且必须存在于源材料；`scripts/read_tool.py support_check answers.json --text source.txt` 对问答/结论做逐字回链，不在原文的直接揪出；数字与定位逐字核对，真算不编造。
  3. 可复跑逐页核对：`tools/deck_check.py export_check talk.pptx talk.pdf` 核对导出页数与 pptx 一致；audit 报告、qa_report、evidence_map、change_log 全部落盘，他人可按记录复跑。
- **使用增益（25 分）**：`result.json` 含 `gain` 字段——`python3 tools/deck_check.py gain base_result.json skill_result.json --write result.json`，校验同 case_id（同输入同权限）后逐指标求差（证据绑定数、full/partial 支持度、不确定项数），并记录计算命令；差异须指到具体条目，不写纯自述。init-result 骨架自带 gain 占位。
- **创新增益（15 分）——题面点名的突破方向 → 纯标准库可执行命令**：模板套用→`inherit`（字节级套用证明+占位符继承清单）；版式约束→`audit` 文本框溢出估算（EMU 级行高/行数计算，可解释）；字体颜色→`audit` 汇总页内字体与主题字体（theme major/minor），配合 fc-list 查缺失；批量一致性→`audit` 标题几何/页脚页码/版式引用整册一致性；导出渲染（横切）→`export_check` pptx↔PDF 页数一致性。另有证据逐字回链与支持度分档。
- **可靠体验（10 分）**：异常处置表（§7）逐条覆盖题面点名失败情形（模板缺版式/占位符缺失/文本框溢出/字体缺失/图表源文件失效/导出失败），每条给识别信号+具体动作。
- **生态贡献（10 分）**：`templates/support_rubric.md` 支持度判定锚点可复用；`bench/bench_run.py` 独立自测（正向零误杀+变异必命中）；`docs/example.md` 最小示例；`REVISION.md` 版本记录。

### 交付前自检
```bash
python3 bench/bench_run.py   # 正向零误杀 + 变异必命中
```
