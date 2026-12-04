# SUBMISSION.md — 科研绘图·XRD 图稿自查与修复（xrd-60bd1981）

## 好任务

本 Skill 面向“XRD 图稿的自查与修复”中的**约定双面板模板图稿包**任务：输入为含 `figure.svg`、`figure.png`、`data.json`、`tools/svg2png.py` 的图稿包，期望产出为修复后的 `figure.svg`、重新导出的 `figure.png`、逐项报告 `issues.json` 与 `result.json`。

适用对象与场景：材料表征数据本身无误、但拼图与标注环节出错的 XRD 图稿——峰位标签标错、样品名称混淆、PDF 标准卡片编号写错、图例颜色与曲线对不上、坐标刻度错误。样品数量与名称、峰位、刻度、卡片数据、单/双栏版面在题面声明范围内变化均可处理。

明确不处理：任意科研图修复、未知物相识别、晶体结构分析、新材料学结论；曲线数据与原本正确的数据位置一律不改（曲线颜色异常也只报不修、转人工）。

为什么值得做：人工逐项比对峰位、名称、卡片号、颜色费时且易漏；该类错误规则明确、可用 data.json 作唯一权威来源完全机检，修复可以收敛为“只改错、留证据、可对账”的可复用流程。

## 好作品

入口 `SKILL.md` + 平台约定入口 `fix_figure.py`（`fix_figure.py <图稿包目录> <输出目录>`）。分工：

- `scripts/xrd_pack.py`：图稿包加载、五条判定规则（峰位/样品名/卡片号/图例色/刻度，容差与 evidence 定位见 SKILL.md 第 2 节）、定点修复、元素级快照差异与“修复记录=实际改动”对账、曲线完整性闸。
- `scripts/svgmini.py`：纯标准库 SVG 光栅化 + PNG 编解码，支撑位图重导出（回退）与 svg/png 逐像素一致性机检。
- `scripts/xrd_audit.py`：机检命令 `check`（只读判定）/`consistency`/`verify`（交付总闸）/`gain`（同输入同权限增益对照，跨输入拒绝）。
- `templates/`：data.json / issues.json / result.json 模板；`examples/minimal/`：最小可跑示例；`bench/`：正向零误杀 + 变异必命中回归。

主要步骤：`check` 摸底 → `fix_figure.py` 修复（无误稿逐字节保留；有误仅改绑定元素文本/属性）→ 调包内 `tools/svg2png.py` 重导位图 → `consistency` + `verify` 双闸。复用到新案例：新图稿包只需满足 id 绑定约定即可直接跑同一命令；绑定缺失的元素记 `unchecked` 保守不修。

## 好效果

实际做过的验证（全部可复跑，命令与数字来自本次实跑）：

- `python3 bench/bench_run.py`：**35/35 全绿**。其中正向无误图稿包：check 零误报、修复零改动（figure.svg 逐字节一致）、verify/consistency 全绿（A1–A6）；六类注入变异（峰位标错、样品名互混、卡片号写错、图例色错、刻度错、三错组合）全部找全、修对，修复后图稿与正确稿元素级零差异（B1–B6，每组 4 项断言）；虚报修复记录、篡改曲线、用错图导出 PNG 均被 verify/consistency 拦截（C1–C3）；gain 同输入可算、跨输入拒绝（D1–D2）。
- 最小示例端到端：`python3 fix_figure.py examples/minimal /tmp/xrd-out` 退出 0，四产物齐全，`verify` 全绿。

仍会失败或有限制的情况：模板之外的 SVG 特性（渐变、滤镜、path 曲线命令、真实字体渲染）svgmini 不支持，会显式报错而非静默产出错图，此时位图一致性机检需依赖图稿包自带渲染器；曲线颜色与数据不符只报不修；无 id 绑定的元素无法自动归属；`gain` 的基线字段须平台同输入同权限对照实测，未实测保持 null，未编造任何基准分数。
