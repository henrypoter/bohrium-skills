---
name: paper-to-academic-slides
description: 把论文/科研材料重写为主线成立、页级证据可追溯、模板合规、可编辑可放映的学术汇报PPT（.pptx + 讲稿备注 + 页级证据映射 + 母版门禁 + 定量溢出审计 + 渲染校验 + 逐字引文/编号/数值 lint + 同输入增益对照 gain + result.json）。当任务要求"论文转学术PPT/slides/演示文稿"时使用。
---

# 论文转学术 PPT（paper-to-academic-slides）

## 用途与适用条件
将一篇论文或研究材料从"连续叙述"重写为"页级离散表达"：一页一个主张，每个主张挂回论文的图/表/章节/数据。适用于给定论文（文本或 PDF）、可选模板 .pptx、固定听众/时长/页数上限的学术汇报任务。不负责论文精读结论生成、科研绘图美化、写作润色。

## 预算纪律（硬性）
- 每案例 ≤12 次模型请求，全程 ≤600 秒；单次响应留余量。
- **先写诚实的 result.json（status=partial），再增量改进**：build 成功即落盘 deck.pptx + evidence_map.json + result.json，之后才做渲染校验与修订。
- 长文档只抽骨架要素，不逐段复读；渲染/校验交给脚本，不消耗模型请求。

## 分阶段执行流程
1. **要素抽取**（1–2 次请求）：读 /input/case.json 与 task.md，确认 case_id、output_contract、页数/模板/听众约束。PDF 用 `pdftotext`（缺失则记录 uncertainty）。抽取：研究问题、核心方法、关键结果（数值/单位原样）、限制。不得凭标签补造数据。
2. **故事线**（并入上一步输出）：背景→问题→方法→结果→结论；区分主结论与支撑细节，主结论优先占页。
3. **分页规划**（1 次请求）：填 `templates/plan_schema.md` 定义的 plan.json（可先用 `python3 scripts/paper2slides.py scaffold plan.json` 生成骨架）。规则：一页一个主张；每页 evidence 必填（type=figure/table/section/page，ref=原文编号，source=章节+原文短句）；讲稿备注写过渡/强调点/备询补充，**不复述页面文字**；数值、单位、图表编号逐字搬运，不改写。
4. **计划机检 lint**（脚本，0 请求）：`python3 scripts/paper2slides.py lint plan.json --text 论文.txt --out /app/work/lint_report.json`。机检题面"是否做对"三条件：①主线=叙事弧（storyline 四要素齐全；页序 背景→问题→方法→结果→讨论→结论 不倒退且含方法与结果页）；②每页可回溯（每页≥1条证据、ref/source 齐全；**给原文时**：source 短句逐字命中原文、Fig./Table/Sec. 编号真实存在、页面数值与单位逐字可回溯——真算不编造）；③备注与页面文字分离（bigram 重叠率≤0.6，不复述页面）。exit 1 即有违规，按报告改 plan.json 直到 exit 0；无原文时仅做结构检。Title/Abstract/摘要 等结构性 ref 免原文命中。
5. **生成**（脚本，0 请求）：`python3 scripts/paper2slides.py build plan.json /app/output [--template 模板.pptx] [--case /input/case.json]`。产出 deck.pptx（备注含 `[页级证据映射]`）、evidence_map.json、result.json；自动执行：密度校验、定量溢出字号阶梯/截断移备注、母版/版式/theme 白名单 XML diff 门禁（改动即降级 partial）。
6. **渲染校验**（脚本，0 请求）：`python3 scripts/paper2slides.py render /app/output/deck.pptx /app/output --result /app/output/result.json`。soffice→PDF→pdftoppm→PNG 回退链；重开 pptx 验证可编辑；定量溢出利用率≤100% 审计、PDF页数==幻灯片数、逐页PNG非空，结果写入 checklist_report.json 并回写 result.json。逐页看 PNG：溢出/叠字/字体崩坏则回到第 3 步改 plan.json 重建（每轮修订计入 changes）。
7. **增益对照 gain**（脚本，0 请求）：`python3 scripts/paper2slides.py gain /app/output/result.json [--baseline 基线result.json]`。提取质量指标（证据接地率、备注覆盖、checklist 是否全过、warnings/uncertainty 计数等）回写 result.json[gain]，内含 fair_comparison 说明与 comparison_command；给基线（平台白板或无 Skill 同输入运行的 result.json）时输出逐项 delta 与 improved 清单。同一 case 输入、同一模板、同一软件版本与页数上限才构成公平对照。

## 提交前自测（脚本，0 请求）
`python3 scripts/paper2slides.py selftest /app/work/selftest`：内置正向+变异双夹具（正向完整/溢出收缩+截断/无模板/证据缺ref/长标题/母版篡改门禁），应 PASS 6/6 且 exit 0；再跑 `python3 bench/bench_run.py`（selftest 回归 + lint/gain 正向零误杀与变异必命中 + lint→build→render→gain 闭环），应 15/15 且 exit 0。失败则先修再交。

## 输入 / 输出契约
- 输入：/input/case.json、task.md、论文文件（.pdf/.txt/.md）、可选模板 .pptx。
- 输出（全部放 /app/output）：deck.pptx（可编辑源文件）、evidence_map.json（页级证据映射，含 source_type/source_ref/source）、checklist_report.json（门禁+溢出+渲染回归判定）、slide-*.png + deck.pdf（渲染件）、result.json。
- result.json 字段：case_id、status(ok/partial/failed)、deliverables{editable_deck, evidence_map, render_record}、master_guard、checklist、gain{metrics, comparison_command, fair_comparison, baseline?, delta?, improved?}、sources、uncertainty、warnings、changes；**若 case.json 含 output_contract，其全部字段原样并入**（脚本自动回填真实产物路径）。材料缺失、无法判断、运行失败分别说明，不伪造。

## 异常处理（识别信号 → 具体动作，诚实降级）
| 失败情形 | 识别信号 | 具体动作 |
|-|-|-|
| 图表无法提取 | pdftotext 后无图注命中/图片无法解析 | 页面保留引用位置并注明"原图见论文 Fig.X"，记 uncertainty，不以示意图冒充实验数据 |
| 公式为图片 | 文本层公式缺失、仅有图片占位 | 页面写公式编号+文字释义并标"原式见论文 Eq.X"，记 uncertainty，不臆造公式内容 |
| PDF 加密/解析失败 | pdftotext 报错或输出为空 | status=partial 并说明缺口，用可读部分（摘要/网页材料）建骨架 |
| 模板占位符不足 | build 日志出现 placeholder_missing | 回退最近版式/文本框，不覆盖模板母版/配色/页脚；母版/版式/theme 被改动由 master_guard 门禁拦截并降级 partial |
| 字体缺失/渲染工具缺失 | render 的 tool_chain 缺 soffice/pdftoppm 或 PNG 字体崩坏 | 记录 tool_chain 与 uncertainty，保持 status 诚实；字体崩坏回第 3 步改字号/缩短文本重建 |
| 页数超限 | plan 页数 > meta.max_slides | 超出页自动合并为"[附录]"页并记 warnings，主线页优先保留 |
| 论文超长 | 单次响应预算不足 | 只读摘要/引言/结论+图表标题形成骨架，细节标 uncertainty |
| lint 违规 | lint exit 1 | 按 lint_report.json 逐项改 plan.json（补 storyline/修引文/换真实编号/改数值/重写备注），exit 0 后再 build |

## 限制与维护
- 依赖：Python 标准库 + python-pptx（预装）；渲染回退 soffice/pdftoppm，缺失时降级不失败。
- 文本高度为字体度量估算（CJK≈1em、拉丁≈0.55em），继承模板字号的文本框不参与定量审计，交 PNG 目检兜底。
- 不生成论文中不存在的结论；示意输出仅供接口说明。
- 维护：密度阈值在脚本顶部 LIMITS；字号下限 FLOOR/TFLOOR；门禁保护范围 PROT（slideMasters/slideLayouts/theme）；lint 关键词表 ARC_STAGES、结构性 ref 白名单 REF_WHITELIST、备注重叠阈值 0.6、数值正则 NUM_RE 均在脚本 v3 段顶部可调。
