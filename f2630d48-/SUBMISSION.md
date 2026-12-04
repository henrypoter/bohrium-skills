# SUBMISSION

## 好任务

本 Skill 面向“科研绘图·文字修正与中英双语排版”中的**给定正确文字/中英对照表下的标签修正与排版**任务：科研图片上的标签存在拼写错误、科学符号遗漏、单位写法不规范，或需要短标签换长标签、出中文/英文/中英双语版本。适用对象是带坐标轴标题、图例、刻度与注释文字的科研图稿；典型输入是原图 PNG、逐字的原标签文字与位置、已确认的替换文字或中英对照表、字体要求和目标语言版本；期望产出是只改了目标文字的图稿、逐字可追溯的标签核对结果和可机检的 result.json。明确不处理：自行决定术语翻译、为缩短文字删科学限定语、把要求保持英文的图稿改成中文、重绘整图或改配色与指示关系、无原图的从零绘图。这个任务值得做：文字标签错误直接损害科研图稿可信度，而双语化与长标签排版又是高频返工点；把“逐字核对、排版实算、非目标区保护”做成硬机检，能把 AI 修图从“看起来对”变成“可证明对”。

## 好作品

入口 `SKILL.md` 定义判对总闸与五段流程；`scripts/graphics_tool.py`（纯标准库，零依赖）提供七道机检闸，各模板与示例分工如下：

- `plan`/`verify`：按语言版本从中英对照表导出唯一合法替换文字，复核时逐字回对照表（`REPLACEMENT_NOT_VERBATIM`）、校验来源可定位（`SOURCE_NOT_TRACEABLE`）、原文引用逐字（`ORIGINAL_QUOTE_MISMATCH`）、`keep_language` 强制保持英文（`LANGUAGE_VIOLATION`）；对照表缺条目/缺语言阻断并生成提问，绝不自行翻译。
- `layout [--fix]`：em 字宽模型实算换行与所需高度，拦截文字溢出、标签重叠、遮挡关键图形、字号过小、同角色字号失衡、越出画布；`--fix` 只缩字号重排与平移标签盒，修不了如实阻断，不删文字内容。
- `diff`：纯标准库解码 PNG（8-bit 非隔行灰度/RGB/GA/RGBA，五种滤波器齐全），屏蔽标签盒后逐像素对比，尺寸改动报 `SIZE_MISMATCH`、非标签区改动超阈值报 `NON_TARGET_MODIFIED` 并给 32×32 网格定位——这是“不该改的保持原样”的硬执行。
- `schema`/`audit`：result.json 契约检查 + 闭环重算：final_text 由 spec 与对照表重新导出逐字比对、artifact 文件存在且 SHA-256 相符、layout 计数与像素比率用实算重放对账（`LAYOUT_CLAIM_MISMATCH`/`PRESERVATION_CLAIM_MISMATCH`）。
- `gain`：同 case_id + 同输入 SHA-256 才允许比较并计算机算指标差值，否则 `GAIN_UNFAIR_COMPARISON`。
- 模板：`templates/correction_spec.json`（案例规范化）、`templates/image_prompt.md`（修图提示词，约束只改标签）、`templates/label_check_report.md`（核对结果）、`templates/result.template.json`（交付骨架）；`examples/minimal_example.md` 给出端到端最小案例。

复用到新案例：把新案例规范化为 spec → 依次跑 plan→verify→layout→(生图)→diff→schema→audit，全绿即交付，任一失败按 `SKILL.md` 异常处置表降级并记录 `unchecked/change_log`。

## 好效果

实际做过的验证（全部可复跑）：`python3 bench/bench_run.py` 共 **34/34 通过**（正向零误杀 + 变异必命中，退出码 0）。夹具全部运行时合成于临时目录：案例 spec、计划、layout 与 result.json 各变体，以及用纯标准库编码的 240×180 PNG（原图/仅改标签区成品/改坏曲线成品/尺寸不符成品）。覆盖：双语逐字展开与来源定位、keep_language 保持英文、对照表缺条目/缺语言阻断并提问、单位符号 lint、删限定语/语言违规/无来源/原文造假/漏标签必被抓、排版五类问题与 `--fix` 修复、像素保护正/反/尺寸三态、result 契约与闭环审计六类造假必被抓、gain 公平对照与拒绝不公平比较。已知限制：未在真实生图模型上端到端跑过隐藏案例（平台测试时才发生）；em 字宽是启发式模型，极窄盒或特殊字体可能误报/漏报排版风险，最终以 `diff` 与人工复核为准；PNG 解码不支持 16-bit/隔行/调色板格式（如实报 `PNG_UNSUPPORTED` 并记入 `unchecked`）；`gain` 的耗时与返工轮次未做平台同预算实测，保持 `null` 不自报。
