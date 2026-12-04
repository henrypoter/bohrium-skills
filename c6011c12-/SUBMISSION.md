# SUBMISSION.md — 科研绘图｜G01 系列图的素材与风格统一（challenge-c6011c12）

## 好任务

本 Skill 面向"系列图的素材与风格统一"中**有明确输入约束的可机检子任务**：案例给定一组已有或待增补的科研图稿、各对象的科学含义、可用素材清单和参考样式要求，要求产出风格统一（画法、图标、配色、字体一致）的系列图稿，且原有科学内容完整保留、素材对应关系与样式配置可继续复用。

- 适用对象与场景：同一论文/汇报中多张机制图、示意图的统一返工；新增或替换其中一张图时沿用已确认规则。
- 典型输入：`/input/case.json`（对象→素材映射、每图对象数量、可用素材清单、output_contract）+ 图稿 SVG + 素材 SVG + 参考样式（调色板/字体）。
- 期望产出：统一后系列 SVG 图稿、`style_config.json`、`asset_map.json`、满足 output_contract 的 `result.json`。
- 明确不处理：凭空创造科学内容；无素材清单时的风格发明；以"顶刊风格/去 AI 味"为目标的审美改写；位图像素级比对（位图先转可编辑 SVG）。
- 为什么值得做：该任务的失分点（素材用错、颜色字体漂移、保留文本被改、配置不可复用）全部是**可客观机检**的，但通用 Agent 只靠"提示要统一"无法自证；把每条判据变成可执行闸，能把"看起来统一"变成"算出来统一"。

## 好作品

入口 `SKILL.md`（含 name/description frontmatter）+ 单文件纯标准库工具 `scripts/figure_tool.py`（v1.0.0，七个子命令）+ 模板 + 最小示例 + bench：

- `plan`：指定对象→可用素材映射审计——素材必须在案例清单、文件存在且 SHA-256 匹配、每图 `data-object` 计数等于案例指定数量、图稿不得混入未声明对象。
- `style`：把参考样式落成 `style_config.json` 后，逐图机检所有 fill/stroke（含 style 属性内，#rgb/8 位 hex/rgb() 自动归一）落在调色板、字体族/字号/描边一致；违例定位到图稿文件+元素 id/序号。
- `preserve`：原图每个 `<text>` 在输出中逐字保留，区分被篡改（给 original/actual 双文本）与丢失；节点数逐项相等；viewBox 推导的版式方向不变。
- `reuse`（创新点）：新增/替换图稿不重谈规则——过 style 全部闸 + `data-object` 必须已在 asset_map 登记，否则 `NEW_OBJECT_UNREGISTERED`。
- `audit`：交付契约字段、产物真实存在且哈希匹配；并用 result.json 登记的配置**重跑** style/preserve，申报数字与实算不等即 `REPORT_RESULT_MISMATCH`，禁止手改数字迎检。
- `gain`：同 case_id + 同输入快照才比较，机算双方 gain 数值差值；不满足即 `GAIN_UNFAIR_COMPARISON` 拒绝。
- `init`：生成配置模板骨架。

复用到新案例：替换 `case.json`/素材/图稿，先生成或确认 `style_config.json` 与 `asset_map.json`，按 plan→style→preserve→(reuse)→audit→gain 顺序过闸即可。判断规则与异常处置表（16 行，逐条对应题面点名失败情形）见 SKILL.md 第 3 节。

## 好效果

只写实际做过的验证（本地合成 SVG/JSON，非平台成绩）：

1. `python3 bench/bench_run.py`：**36/36 全绿**。7 个命令各有正向零误杀（如统一图稿过 style、`fill=none` 不误杀、合规 result.json 过 audit）与变异必命中（素材不在清单/缺失/哈希造假、对象数量不符、未声明对象、调色板外颜色、字体/字号/描边漂移、保留数值 `0.5→0.6` 被改、标签丢失、节点数 2→3、版式横转竖、未登记新对象、契约字段缺失、产物哈希造假、申报数与实算不符、跨快照 gain 比较等 25 个变异全部命中并带定位）。
2. `sh examples/minimal/run_demo.sh`：最小示例五道闸（plan/style/preserve×2/reuse/audit）全过，退出码 0。
3. 已知限制：机检只覆盖文本 SVG 层；位图/PDF 最终渲染效果（视觉相似度审美分）不在静态闸内；渐变/命名颜色默认从严，需案例显式声明放开；bench 使用合成数据，未证明平台基础 Agent 对照增益（`gain` 数值须平台同预算实测，未实测保持 null）。
