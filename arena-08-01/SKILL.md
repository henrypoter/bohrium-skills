---
name: reading-pdf-evidence-parse
description: 科研文献 PDF 结构化解析 Skill（product-arena-08-3027d350 阅读01）。纯标准库提取文字层并重建双栏/多栏阅读顺序，输出章节/图表题注/表格/公式编号/参考文献结构与逐字证据（页码+区块定位+原文子串），内置题面判据机检 check_result.py、基础Agent对照增益计算 gain_report.py 与异常诊断（加密/无文字层扫描件/图片型表格/乱码字体/页码错乱）。当任务要求从科研 PDF 完成解析、问答、提取或核验且结论需回到原文证据时使用。
---

# 阅读01｜文献文档解析 — 证据闭环解析 Skill

## 用途与适用条件

把组织方给定的科研 PDF 解析为**可复核的结构化结果**：正文按版面阅读顺序输出、
章节层级/图表题注/表格/公式编号/参考文献拆成结构字段，每个关键结论携带
**逐字引文 + 物理页码 + 区块定位**，未报告/无法判断/材料冲突明确说明。
适用：本赛道固定案例（PDF 无预提取答案层）。不适用：要求理解图表科学含义
的任务（本题图表公式只按结构元素识别）。

全部能力**仅依赖 Python 3 标准库**，无任何第三方包、无网络、无预制答案。

## 输入边界识别（Step 0，必做）

1. 读 `/input/case.json` 与 `/input/task.md`，记录 `case_id`、问题清单、输出契约字段。
2. 找到案例 PDF 实际路径（不依据标签臆测内容），工作目录用 `/app/work`，
   最终产物写 `/app/output/result.json`（含 case_id 与全部契约字段）。
3. 预算意识：64 次模型请求 / 900 秒。**先存诚实部分结果，再增量改进**。

## 机检命令清单（全部纯标准库可执行）

| # | 命令 | 作用 |
|---|---|---|
| C1 | `python3 scripts/pdf_extract.py bundle <case.pdf> /app/work` | 一次产出 `fulltext.txt`（阅读顺序正文，剔除页眉页脚）、`spans.json`（坐标级证据底座）、`structure.json`（章节/图/表/公式/参考文献）、`diagnose.json`（异常信号） |
| C2 | `python3 scripts/pdf_extract.py diagnose <case.pdf>` | 异常识别：加密/无文字层/图片型表格/乱码/页码错乱；命中严重异常时退出码 2 |
| C3 | `python3 scripts/pdf_extract.py structure <case.pdf>` | 只看章节层级、公式编号、特殊字符报告 |
| C4 | `python3 scripts/pdf_extract.py extract <case.pdf> --text out.txt --spans out.json` | 只要文字与坐标 |
| C5 | `python3 scripts/check_result.py --result /app/output/result.json --source /app/work/fulltext.txt --case-id <CASE_ID>` | 题面判据 R1–R8 机检，退出码非 0 即存在违规，逐条打印 |
| C6 | `python3 scripts/gain_report.py --baseline baseline_result.json --skill /app/output/result.json --source /app/work/fulltext.txt --out /app/work/gain.json` | 同输入同权限『基础 Agent vs 本 Skill』增益对照，输出指标表与 JSON |
| C7 | `python3 bench/bench_run.py` | Skill 自检：正向 3 例零误杀 + 变异 10 例必命中 + 工具 7 项闭环 |

## 标准工作流

1. **诊断先行**：跑 C2。命中加密/无文字层等异常 → 按「异常处置表」降级，
   状态如实记 partial/unable/refused，绝不编造内容。
2. **提取**：跑 C1 得 fulltext/spans/structure。双栏页按栏重建顺序
   （`spans.json` 中 `two_column` 标识），页眉页脚已从正文剔除并单列。
3. **结构化**：以 `structure.json` 为骨架填充 result.json 的
   document(title/authors/abstract/sections/figures/tables/equations/references)。
   图片型表格、读不出的区块：**留空 + limits/unreported 声明**，不猜。
4. **作答**：逐条回答 task.md 的问题。每个 answer 必须：
   - evidence 至少一条：`quote` 为 fulltext 中的**逐字子串**（只规范化空白）、
     `page` 为物理页码、`locator` 指明区块/段落/字段；
   - 答案中每个数字都能在原文找到；派生数字写入 `derived: {"结果": "算式"}`，
     算式操作数必须全部来自原文（真算不编造）；
   - 材料未回答的问题：`unanswerable: true` + `uncertainty` 说明，不写成事实。
5. **自机检**：跑 C5，全 PASS 才允许收尾；任何 FAIL 必须修复或如实降级。
6. **增益对照**：平台给出基础 Agent 对照（白板）后，跑 C6 把输出并入
   result.json 的 `gain` 块；白板未发布时保留字段并写 `gain.note`。

## 输出契约（result.json，模板见 templates/result.template.json）

顶层字段：`case_id, status(success|partial|unable|refused), limits[],
document{page_count,title,authors,abstract,sections,figures,tables,equations,
references}, answers[], unreported[], conflicts[], gain{}, provenance{}`。
- 证据：任何 `evidence` 条目 = `{page, locator, quote}`，quote 逐字回原文。
- 状态：非 success 必须给出 limits（原因 + 可人工接管位置）。
- 运行状态/证据与边界/主结果三类输出要求分别由 status+limits、
  evidence+unreported+conflicts、document+answers 承载。

## 题面判据 → 机检硬约束（check_result.py）

| 题面判据 | 规则 |
|---|---|
| 输入标识、闭环跑通 | R1 case_id 非空且与案例一致 |
| 无法判断不写成事实 | R2 非 success 必须有 limits |
| 提得全（不漏结构、如实标注） | R3 八结构键齐全，留空必须在 limits/unreported 声明 |
| 逐字一致、核得回 | R4 每条 quote 是原文子串且页码在物理页范围内 |
| 定位到页/段/区块 | R5 每条 evidence 有非空 locator |
| 真算不编造 | R6 答案数字必须在原文或有全原文操作数的 derived 算式 |
| 结果可核验 + 增益可验证 | R7 顶层字段/provenance/gain 四件套（baseline,skill,gain,compute_command） |
| 作答有依据 | R8 每个 answer 有 evidence 或 unanswerable+uncertainty |

## 创新方向 → 可执行能力（创新增益）

| 题面点名突破方向 | 本 Skill 能力 | 命令 |
|---|---|---|
| 多栏阅读顺序与文字提取 | 坐标分栏 + 栏内按行排序，跨栏不串行；页眉页脚重复行自动剔除 | C1/C4 |
| 复杂表格解析 | 题注定位 + 表格区块声明；图片型表格识别为 needs_ocr 并诚实降级 | C1/C2 |
| 章节与版式结构识别 | 编号/关键词双通道识别多级章节，含 References 起止 | C3 |
| 公式与特殊字符 | 行尾 `(n)` 公式编号提取；希腊字母/数学符号/上下标逐页统计 | C3 |
| 扫描版 PDF 与 OCR | 无文字层逐页检测 + 明确降级路径（不编造），可外接 OCR 后再入流水线 | C2 |

## 异常处置表（识别信号 + 具体动作，与 templates/exceptions.md 一致）

| 题面点名情形 | 识别信号（diagnose issue） | 具体动作 |
|---|---|---|
| 加密 PDF | trailer 含 `/Encrypt`（`encrypted_pdf`） | status=refused/unable 写明原因；不猜内容；请求解密版，标注人工接管点 |
| 无文字层扫描件 | 页面 0 文字 span 且存在图像对象（`no_text_layer`） | status=partial；结构键留空并声明；逐页列不可读页；无 OCR 不编造 |
| 图片型表格 | 纯图像页/表格区无文字行（`image_table_possible`） | tables 留空 + `needs_ocr` 声明；不臆造单元格数值 |
| 乱码字体 | 提取文本 U+FFFD/控制字符 >1%（`garbled_font`） | 乱码区间标 `[unreadable]`，列入 uncertainty/limits 并注明页码 |
| 页码错乱 | 页脚数字非单调或存在 `/PageLabels`（`page_number_disorder`/`page_labels_present`） | 证据统一用物理页序并记录印刷页码；冲突写入 conflicts |

## 增益可验证性（使用增益）

result.json 的 `gain` 块固定含 `baseline / skill / gain / compute_command`
四字段；指标定义（structure_coverage、evidence_verbatim、locator_rate、
number_fidelity、honesty、composite、效率 efficiency_gain）见
`scripts/gain_report.py` 头注释。对照双方使用同一 case.json、同模型同权限，
baseline 来自平台固定白板，不由参赛者生成。

## 限制

- 提取器为最小 PDF 实现：不支持对象流(xref stream)压缩对象、多字体分别
  ToUnicode、竖排文本；遇此类 PDF 时 diagnose 会以乱码/缺层信号提示并诚实降级。
- 复杂表格仅做题注与区块级定位，跨页续表合并需人工确认（声明于 limits）。
- 不内置 OCR：扫描件的识别信号与降级路径可执行，识别本身需外接工具后重跑流水线。

## 自查清单（交付前）

1. C5 机检 8/8 PASS；2. 每个关键结论可凭 quote 在 fulltext 中搜到；
3. 空结构键均有声明；4. 数字全部可回原文或 derived；5. gain 块四字段齐全；
6. 无预制答案、无臆造数据。
