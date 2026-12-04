---
name: series-figure-style-unify
description: 科研绘图·系列图的素材与风格统一。用于一组已有/待增补科研图稿的素材复用与画法、图标、配色、字体统一：plan 机检指定对象→可用素材映射与每图数量落实（含素材 SHA-256），style 机检系列图颜色全部落在已确认调色板、字体族/字号/描边一致并定位到元素，preserve 机检原有科学文本逐字保留（区分篡改/丢失）、节点数与版式方向不变，reuse 机检新增/替换图稿沿用已确认素材对应关系和样式配置，audit 对 result.json 交付契约+哈希+风格/保留实算对账，gain 同输入同权限增益对照。纯标准库，失败降级诚实记录。
---

# 系列图的素材与风格统一（v1.0.0）

**判对总闸：每个指定对象有"可用素材映射 + 每图数量落实 + 素材哈希"，每张系列图有"颜色全在调色板 + 字体/描边一致"的机检零违例，每处保留内容"逐字回原文比对 + 节点数/版式不变"，交付前 result.json 申报数字必须等于 style/preserve 实算重跑值。** 不适用：凭空创造科学内容、无输入素材清单时的风格发明、以"顶刊风格/去 AI 味"为目标的审美改写、非 SVG 中间稿的像素级比对（位图先转可编辑 SVG 再过闸）。

## 1. 输入、输出与立即降级

读取 `/input/case.json` 与 `/input/task.md`：案例给定图稿清单、各对象科学含义、可用素材、参考图或明确样式要求、`output_contract`。沿用原 `case_id` 与 `output_contract`，不得用本说明示例替代正式案例。图稿统一以**可编辑 SVG** 为中间与交付格式（PNG 预览由平台生图/渲染环节产生，本 Skill 的机检闸作用于 SVG）。

输出到 `/app/output`：统一后的系列图稿（SVG）、`style_config.json`（已确认调色板/字体/描边/图标规则）、`asset_map.json`（对象→素材对应关系，可继续复用）、`result.json`。开始即写带 `status:"partial"` 的诚实结果，之后增量完善；`issues`=完成但有明示违例未决，`partial`=素材/图稿不完整，`failed`=无法交付主结果。

工具为 Python 3 标准库单文件 `scripts/figure_tool.py`（plan/style/preserve/reuse/audit/gain/init 七道命令）。从 Skill 根目录调用；安装后可用绝对路径 `/skills/weekly-skill/scripts/figure_tool.py`。

## 2. 可复跑流程

### 2.1 素材盘点：指定对象→可用素材→每图数量（先做，未过闸不出图）

```bash
python3 scripts/figure_tool.py plan /input/case.json --assets /input/assets --figures /app/work/figures
```

`case.json` 中 `objects[]` 给出对象 `id/semantic/asset/sha256/count_per_figure`（骨架见 `templates/case_input.json`）；图稿中用 `data-object="对象id"` 标记对象实例。`plan` 机检：对象 id 不重复；映射素材必须在案例 `available_assets` 清单（`OBJECT_ASSET_NOT_AVAILABLE`）；素材文件存在且可解析、SHA-256 匹配（`ASSET_FILE_MISSING/ASSET_CORRUPT/ASSET_HASH_MISMATCH`）；每张图 `data-object` 计数等于指定数量（`OBJECT_COUNT_MISMATCH`，定位到 图稿:对象）；图稿不得出现未声明对象（`UNDECLARED_OBJECT`）。任一违例退出码 1，先修映射或记 `issues`，不得带错出图。

### 2.2 风格统一：先把参考样式落成可机检配置，再逐图过闸

把案例参考图/样式要求落成 `style_config.json`（模板 `templates/style_config.json`，或用 `python3 scripts/figure_tool.py init --out DIR` 生成骨架）：调色板 `palette.colors`、字体族/字号 `fonts`、描边宽度 `strokes`、图标规则 `icons.rule`（同一对象同一素材画法）。配色/字体取值必须逐字来自案例给定的参考样式，不自行发明"好看"的颜色。

统一画法后逐图过闸（违例定位到 图稿文件 + 元素 id/序号）：

```bash
python3 scripts/figure_tool.py style style_config.json fig1.svg fig2.svg fig3.svg
```

机检口径：所有 `fill/stroke/stop-color`（含 `style=""` 属性内）归一化后必须落在调色板（`COLOR_OFF_PALETTE`；`#rgb`/8 位 hex/`rgb()` 自动归一；`fill=none/transparent` 为镂空占位不误杀；渐变须 `allow_gradients` 显式声明否则 `GRADIENT_NOT_DECLARED`）；`font-family` 首项 ∈ 允许字体族（`FONT_FAMILY_NOT_ALLOWED`）、字号 ∈ 允许集合±容差（`FONT_SIZE_NOT_ALLOWED`）；`stroke-width` ∈ 允许集合±容差（`STROKE_WIDTH_NOT_ALLOWED`）。系列统一 = 每张图单独零违例 + 全套共用同一份 style_config。

### 2.3 保留内容：逐字回原文，节点数与版式不变

对每张"原图→统一后图"过闸：

```bash
python3 scripts/figure_tool.py preserve originals/fig1_original.svg unified/fig1.svg
```

原图每个 `<text>` 文本必须在输出中逐字出现；缺失时区分**被篡改**（`PRESERVED_TEXT_ALTERED`，给出 original/actual 两条逐字文本，如 `kcat = 0.5 s-1`→`0.6`）与**丢失**（`PRESERVED_TEXT_MISSING`，逐字给出原文）；`circle/rect/ellipse/polygon/polyline/line/path/use` 节点计数逐项相等（`NODE_COUNT_MISMATCH`）；viewBox/宽高推导的版式方向（横/竖/方）不变（`ORIENTATION_CHANGED`）。科学数值、单位、上下标一律视为保留内容，禁止"顺手优化"。

### 2.4 新增或替换图稿：沿用已确认素材对应关系和样式配置（复用闸）

新增/替换图稿不重谈规则，直接复用已确认的 `style_config.json` + `asset_map.json`：

```bash
python3 scripts/figure_tool.py reuse style_config.json asset_map.json new_fig.svg
```

机检：新图过 `style` 全部闸；图中每个 `data-object` 必须已在 `asset_map.objects` 登记（`NEW_OBJECT_UNREGISTERED`）——未登记对象先补素材确认与登记，再出图。素材被替换时更新 `asset_map` 的 `sha256` 并记 `change_log`，旧版本留痕。

### 2.5 交付机检与同输入增益对照

```bash
# 1) 交付契约：output_contract 字段、case_id、图稿/配置真实存在且 SHA-256 匹配、
#    版本字段齐全；并重跑 style/preserve 实算，与 result.json 申报数字对账
python3 scripts/figure_tool.py audit /app/output/result.json --case /input/case.json
# 2) 使用增益对照：同 case_id + 同输入快照才比较，机算双方 gain 数值差值与图稿哈希覆盖率
python3 scripts/figure_tool.py gain baseline_result.json /app/output/result.json
```

`audit` 的闭环实算是本 Skill 的核心：它用 result.json 里登记的 `style_config` 对登记的图稿**重跑** `style`，违例数与 `style_audit.violations` 申报值不等即 `REPORT_RESULT_MISMATCH`；对声明了 `original` 的图稿**重跑** `preserve`，缺失/篡改/节点/版式问题数与 `preservation.texts_missing` 不等即同码命中——申报数字必须算出来，禁止手改迎检。`gain` 拒绝跨 case、跨输入快照的比较（`GAIN_UNFAIR_COMPARISON`）；耗时/返工轮次未实测保持 `null`，禁止自报。

## 3. 异常处置表

| 题面失败情形 | 识别信号（机检码） | 具体动作 | 交付状态/定位 |
|-|-|-|-|
| 指定素材不在可用清单 | `OBJECT_ASSET_NOT_AVAILABLE` | 停用该素材，回到案例清单重选并记录；不得私自带入外部素材 | `issues`；对象 id+素材名 |
| 素材文件缺失/损坏/被换 | `ASSET_FILE_MISSING/ASSET_CORRUPT/ASSET_HASH_MISMATCH` | 要求重新提供素材；哈希不符即视为被替换，回退已确认版本 | `partial`；期望路径+双哈希 |
| 指定对象未映射素材 | `ASSET_NOT_MAPPED` | 先在 asset_map 补登记再出图 | `issues`；对象 id |
| 对象数量未落实 | `OBJECT_COUNT_MISMATCH` | 逐图核对 `data-object` 计数与 `count_per_figure`，补齐或修正 | `issues`；图稿:对象+期望/实际 |
| 图稿混入未声明对象 | `UNDECLARED_OBJECT` | 删除或先向案例确认登记，不得静默保留 | `issues`；图稿+元素定位 |
| 配色不统一 | `COLOR_OFF_PALETTE/GRADIENT_NOT_DECLARED/COLOR_INVALID` | 违例颜色替换为调色板内已确认色；渐变先声明 | `issues`；图稿+元素+违规值+调色板 |
| 字体不一致 | `FONT_FAMILY_NOT_ALLOWED/FONT_SIZE_NOT_ALLOWED` | 统一为 style_config 字体族/字号 | `issues`；图稿+元素定位 |
| 描边/画法不一致 | `STROKE_WIDTH_NOT_ALLOWED` | 统一描边宽度；同类对象用同一素材画法（icons.rule） | `issues`；图稿+元素定位 |
| 保留文本被篡改 | `PRESERVED_TEXT_ALTERED` | 恢复原逐字文本；科学数值/单位一个字符不得改 | `issues`；original 与 actual 双文本 |
| 保留内容丢失 | `PRESERVED_TEXT_MISSING` | 补回原文本；不得用"大致意思"替代 | `issues`；逐字原文+原图元素定位 |
| 节点数/版式被改 | `NODE_COUNT_MISMATCH/ORIENTATION_CHANGED` | 恢复原节点数与横竖版式；增删节点须案例明示 | `issues`；标签+原/现计数 |
| 新增图稿不守已确认规则 | `NEW_OBJECT_UNREGISTERED` + style 各码 | 先登记素材再过 style 闸，沿用同一 style_config/asset_map | `issues`；对象+图稿 |
| 图稿/SVG 损坏 | `FIGURE_CORRUPT/PRESERVE_INPUT_CORRUPT` | 重新生成或导出，不修补不掩盖 | `partial`；文件+解析错误 |
| 交付字段缺失/产物造假 | `CONTRACT_FIELD_MISSING/ARTIFACT_MISSING/ARTIFACT_HASH_MISMATCH/INPUT_HASH_MISMATCH` | 补齐契约字段；重算真实 SHA-256，不伪造 | `issues`；字段/路径+双哈希 |
| 申报数字与实算不符 | `REPORT_RESULT_MISMATCH` | 从 style/preserve 重跑值修正 result.json，保留旧值与修正原因 | `change_log` 双值 |
| 基线不公平比较 | `GAIN_UNFAIR_COMPARISON` | 仅同 case_id + 同快照才比较；否则 gain 各值保持 null | `gain.measured_by` 注明 |
| 生图模型输出不可解析/权限不足 | 生图环节返回空/非 SVG、目录不可写 | 记录模型原始响应与最小必要权限，重试降级为 SVG 手工合成保底，仍失败记 `partial/failed`，不伪造图稿 | `unchecked` 留痕 |

## 4. result.json 可核验契约（示意字段，数值须替换为实际运行值）

在原案例 `output_contract` 字段之外保留/补齐以下字段；未知不填 0，增益无公平对照则对应值为 `null`。

```json
{
  "case_id": "实际case_id", "status": "ok",
  "figures": [{"path": "/app/output/fig1.svg", "original": "/input/originals/fig1.svg",
               "sha256": "实际64位SHA256"}],
  "style_config": {"path": "/app/output/style_config.json", "sha256": "实际SHA256", "style_version": "style-v1"},
  "asset_map": {"path": "/app/output/asset_map.json", "sha256": "实际SHA256", "map_version": "map-v1"},
  "style_audit": {"figures_checked": 2, "violations": 0, "palette_violations": 0,
                  "font_violations": 0, "stroke_violations": 0},
  "preservation": {"figures_checked": 2, "texts_checked": 4, "texts_missing": 0,
                   "node_count_mismatches": 0, "orientation_ok": true},
  "run": {"skill_version": "1.0.0", "tool_version": "1.0.0", "style_version": "style-v1",
          "python_version": "实际platform.python_version()", "started_at": "实际UTC时间", "random_seed": 0},
  "lineage": {"snapshot": "实际快照ID",
              "inputs": [{"path": "/input/case.json", "sha256": "实际SHA256"}]},
  "gain": {"style_violations": 0, "preserved_ratio": 1.0,
           "measured_by": "python3 scripts/figure_tool.py gain baseline_result.json result.json"},
  "unchecked": [], "sources": ["/input/case.json"], "uncertainty": [], "change_log": []
}
```

`style_audit.violations` 与 `preservation.texts_missing` 必须等于 `audit` 重跑实算值；所有路径指向真实文件且哈希匹配；版本与时间来自运行，不写虚构分数或工具状态。

## 5. 最小调用与自测

最小示例 `examples/minimal/`（2 张原图 + 2 个素材 + 统一后图稿 + 配置 + 期望 result.json，**均非正式案例答案**）一条命令跑通全闭环：

```bash
sh examples/minimal/run_demo.sh   # plan→style→preserve→reuse→audit 全过闸
```

维护或验收运行：

```bash
python3 bench/bench_run.py   # 当前 36/36；每命令正向零误杀 + blocker/篡改变异必命中
```

适用边界：机检闸作用于文本 SVG（提交包只收文本类文件，SVG 合法）；位图/PDF 产物由平台生图环节产生、不在静态闸内，但交付清单与哈希仍由 `audit` 核对。渐变、命名颜色、em/% 字号默认从严（未声明即违例），案例明确要求时在 `style_config.json` 显式放开。基础 Agent 可凭提示"尽量统一风格"出图，本 Skill 的增量边界是**对象/素材/数量落实、调色板与字体逐元素机检、保留文本逐字回原文、新增图稿复用闸、申报数字实算对账与同输入 gain 对照均为可执行检查**；并非声称已获平台对照增益。
