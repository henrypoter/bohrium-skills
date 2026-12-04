---
name: xrd-figure-fix
description: XRD 双面板图稿自查与修复。对照图稿包 data.json 机检 figure.svg 的峰位标签、样品名称、PDF 标准卡片编号、图例颜色与坐标刻度，只修复判定错误的元素并逐字节/逐元素保留正确内容（实验曲线严禁修改），重新导出 figure.png 并逐像素机检矢量图与位图一致，issues.json 修复记录与实际改动逐条对账；提供同输入同权限 gain 对照命令。纯标准库，正向零误杀、变异必命中。
---

# XRD 图稿自查与修复（v1.0.0）

**判对总闸：每一项修改必须有 data.json 字段级证据（evidence 定位到 samples[i]/axes 路径）、必须落在绑定元素上（id 匹配）、必须与 issues.json 记录逐条对账；实验曲线元素（curve-*）零改动；figure.svg 与重新导出的 figure.png 逐像素一致；无误图稿逐字节保留。** 不适用：任意科研图修复、未知物相识别、晶体结构分析、新材料学结论。

## 1. 输入、输出与适用边界

输入：约定双面板模板的 XRD 图稿包目录，含 `figure.svg`、`figure.png`、`data.json`、`tools/svg2png.py`。样品数量与名称、衍射峰位、坐标刻度、标准卡片数据、单/双栏版面可在声明范围内变化。

输出（写入 `<输出目录>`）：修复后 `figure.svg`、重新导出 `figure.png`、逐项报告 `issues.json`、平台约定 `result.json`。

**严禁**：修改实验曲线数据与原本正确的数据位置；猜测无 id 绑定的元素；编造未实测的增益数字。绑定元素缺失或规则外差异一律记入 `unchecked` 转人工，不静默处理。

## 2. 约定模板与元素绑定规则

`data.json`（schema=`xrd-figure-pack/v1`，完整注释示例见 `templates/data.template.json`）：
`axes.{x,y}.{label,min,max,ticks[]}`；`samples[].{id,name,color,pdf_card,peaks[].{two_theta,intensity,label},pattern[[2θ,强度]...]}`。

`figure.svg` 元素按 id 绑定（AI 处理新图稿包时先核对绑定，缺 id 记入 unchecked）：

| 元素 id | 权威来源（修复依据） | 判定规则 |
|-|-|-|
| `peak-label-<样品id>-<i>` | `samples[i].peaks[j].label`（缺省 `%.2f % two_theta`） | 数值容差 0.005，否则逐字符 |
| `legend-label-<样品id>` | `samples[i].name` | 逐字符（去首尾空白），样品名互混必被捕获 |
| `pdf-card-<样品id>` | `samples[i].pdf_card` | 逐字符 |
| `legend-swatch-<样品id>` | `samples[i].color` | #rgb/#rrggbb 规范化后比较，修复保留 data.json 原始写法 |
| `x-tick-<i>` / `y-tick-<i>` | `axes.{x,y}.ticks[i]` | 数值容差 1e-9 |
| `curve-<样品id>` | —（曲线是原始数据，非修复对象） | 任何改动即违规 |

## 3. 机检命令清单（全部纯标准库）

```bash
# 0) 平台约定入口：自查+修复+导出+报告（退出 0=完成，2=输入不可恢复）
python3 fix_figure.py <图稿包目录> <输出目录>
# 1) 只读判定：有问题退出 1（可用于修复前摸底，不改动任何文件）
python3 scripts/xrd_audit.py check <图稿包目录>
# 2) 矢量图与位图逐像素一致性
python3 scripts/xrd_audit.py consistency <输出目录>/figure.svg <输出目录>/figure.png
# 3) 交付总闸：产物齐全+曲线零改动+差异与issues.json对账+svg/png一致+result摘要与哈希属实
python3 scripts/xrd_audit.py verify <图稿包目录> <输出目录>
# 4) 使用增益对照：同输入（输入文件SHA-256一致）才计算，跨输入拒绝（退出2）
python3 scripts/xrd_audit.py gain baseline_result.json <输出目录>/result.json
# 5) 图稿包转换工具缺失/失败时的标准库回退渲染内核
python3 scripts/svgmini.py render <figure.svg> <figure.png> [--scale N]
```

## 4. 可复跑流程

1. `check` 摸底：得到逐项问题（element/type/found/expected/evidence）。**evidence 必须定位到 data.json 具体字段路径**，禁止只写“与数据不符”。
2. `fix_figure.py` 执行修复：无误图稿**逐字节复制**；有误仅重写绑定元素的文本/指定属性，随后元素级快照核验曲线零改动，违例即 failed 且不交付。
3. 重新导出位图：优先调用图稿包自带 `tools/svg2png.py`；缺失或失败时回退 `scripts/svgmini.py` 并在 change_log 记录导出方式。
4. `consistency` + `verify` 双闸全绿后才算交付；任一失败先修产物或记 `issues/partial`，不得手改报告迎检。
5. 有平台基础 Agent 的同输入结果时跑 `gain` 计算增量并并入 `result.json.gain`；无对照保持 null。

## 5. result.json 可核验契约（数值必须来自实际运行，占位见 templates/result.template.json）

```json
{
 "case_id":"图稿包目录名", "status":"ok|issues|partial|failed",
 "summary":{"issues_found":0,"issues_fixed":0,"curves_preserved":true,"svg_png_consistent":true},
 "inputs":[{"path":".../figure.svg","sha256":"64位"},{"path":".../data.json","sha256":"64位"}],
 "artifacts":[{"path":".../figure.svg","sha256":"64位","type":"figure_svg"}],
 "issues_file":"issues.json",
 "run":{"skill":"xrd-figure-fix","skill_version":"1.0.0","python_version":"实际版本","started_at":"UTC"},
 "gain":{"baseline_issues_found":null,"skill_issues_found":0,"baseline_issues_fixed":null,
         "skill_issues_fixed":0,"baseline_false_positives":null,
         "note":"基线须同输入同权限实测，未实测保持null",
         "measured_by":"python3 scripts/xrd_audit.py gain baseline_result.json result.json"},
 "unchecked":[], "uncertainty":[], "change_log":[]
}
```

`verify` 会机检：summary 数字 = issues.json 实算；artifacts/inputs 哈希 = 文件实算；每一处 svg 差异都有对应 fixed 记录且新值=expected；每条 fixed 记录都有实际差异。

## 6. 异常处置表

| 题面点名失败情形 | 识别信号 | 具体动作 |
|-|-|-|
| 峰位标签标错 | `peak_label_mismatch`：标签数值与 data.json 峰位差>0.005 | 改文本为 data.json 值，evidence 到 peaks[j] |
| 样品名称混淆 | `sample_name_mismatch`：图例名与权威名逐字符不符（含两样互混） | 各元素分别改回自身权威名，不“对调”猜测 |
| PDF 标准卡片编号写错 | `pdf_card_mismatch`：逐字符不符 | 改文本为 data.json 卡片号 |
| 图例颜色与曲线对不上 | `legend_color_mismatch`：色样规范化色≠数据色 | 改色样 stroke 为数据色（保留原始写法） |
| 坐标刻度错误 | `tick_mismatch`：刻度数值差>1e-9 | 改文本为 ticks[i] |
| 曲线颜色与数据不符 | curve  stroke≠数据色 | **曲线禁改**，记 unchecked 转人工 |
| 绑定元素缺失/未知模板元素 | by_id 查无此 id | 记 unchecked 保守不修，不猜测归属 |
| 缺 figure.svg/data.json、JSON/SVG 解析失败 | PackError | status=failed，退出 2，不伪造产物 |
| tools/svg2png.py 缺失或调用失败 | 子进程非零/无文件 | 回退 svgmini 导出并在 change_log 记录 |
| 修复后 svg/png 不一致 | consistency mismatch_pixels>0 | status=issues 并记 unchecked，不谎称一致 |
| issues.json 与实际改动不符 | verify 对账失败 | 交付总闸拦截，须重跑修复而非改报告 |

## 7. 最小调用与自测

最小示例：`examples/minimal/`（figure.svg + data.json + tools/svg2png.py；figure.png 由工具运行时生成，提交包不放二进制）。一键：

```bash
python3 fix_figure.py examples/minimal /tmp/xrd-out && \
python3 scripts/xrd_audit.py verify examples/minimal /tmp/xrd-out
```

维护/验收：

```bash
python3 bench/bench_run.py   # 当前 35/35：正向零误杀(A1-A6)、六类变异必命中且修后=正确稿(B1-B6)、
                             # 虚报记录/篡改曲线/错图导出必被拦截(C1-C3)、gain 同输入可算跨输入拒绝(D1-D2)
```

适用边界：仅限约定双面板模板与上述五类标注/对应错误；`svgmini` 渲染内核覆盖模板子集（rect/line/polyline/polygon/circle/path(M,L,H,V,Z)/text 5x7 点阵，translate/scale），遇到模板外 SVG 特性会显式报错而非静默产出错图；基础 Agent 可手工比对修复，本 Skill 的增量是**字段级证据、元素级对账、曲线完整性闸、逐像素一致性机检与同输入 gain 对照全部可执行**，并非声称已获平台对照增益。
