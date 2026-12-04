---
name: local-edit-version-guard
description: 科研绘图局部修改与连续版本保护。用于只改图中指定对象/区域（颜色、材质、形状、素材替换）并像素级保护其余内容、连续多轮修改时确认底图版本并继承已确认修改的场景；修改计划逐字引文回 case.json，底图版本链 SHA-256 核验，每轮修改 diff 真算（保护区零漂移/编辑区真改/目标色达标），已确认修改跨轮像素级继承检查，交付 result.json/修改记录机检审计，并提供同输入同权限 gain 对照命令。纯标准库，异常即降级不伪造。
---

# 科研绘图·局部修改与连续版本保护（v1.0.0）

**判对总闸：每轮修改的指令逐字出自案例原文（不转述不编造）；每轮底图是案例指定版本的真实文件（SHA-256 核验）；编辑框外保护区像素零漂移；编辑框内确有像素变化且颜色类目标色均值达标；此前已确认轮次的修改在后续版本中像素级保留（后改的重叠区豁免）；交付产物哈希真实、修改记录逐轮成节。** 不适用：成组文字及语言版本排版（题面明确归属 G04）、凭空补全原图不存在的真实实验细节、整图重绘代替局部修改。

## 1. 输入、输出与立即降级

读取 `/input/case.json`、`/input/task.md`、原图与（可选）替换素材；沿用案例原 `output_contract` 与 `case_id`。案例逐轮给出：底图版本、目标对象或修改区域说明、具体修改说明、保护范围，均已给定，**不允许自行改判底图或扩大修改范围**。

输出到 `/app/output`：每轮真实修改后的图片（`v1.png…vN.png`）、`edit_plan.json`（修改计划）、`edit_log.md`（修改前后对照+简明修改记录）、`result.json`。开始即写带 `status:"partial"` 和 `unchecked` 的诚实结果，之后增量完善；`issues`=完成但有明示问题，`partial`=材料/轮次不完整，`failed`=无法交付主结果。

工具均为 Python 3 标准库：`scripts/edit_tool.py`（plan/chain/diff/audit/gain 五道机检闸）+ `scripts/pnglite.py`（PNG 严格解码/编码，供像素真算）。从 Skill 根目录调用；挂载后可用绝对路径 `/skills/weekly-skill/scripts/...`。

## 2. 可复跑流程

### 2.1 修改计划：逐字引文回原文（未过闸不生图）

把案例每轮信息整理成 `edit_plan.json`（模板见 `templates/edit_plan.json`）：`directive_quote/target_quote/protection_quote` 必须是 case.json 里的**逐字子串**，区域 `[x,y,w,h]` 用底图像素坐标，编辑类型限 `color/material/shape/replace`：

```bash
python3 scripts/edit_tool.py plan /input/case.json edit_plan.json \
  --image-dir <图片目录> --asset-root <素材目录>
```

失败码即处置：`QUOTE_NOT_VERBATIM`（转述/编造指令，回原文重抄）、`WRONG_BASE_VERSION`（底图与案例指定不符）、`EDIT_TYPE_OUT_OF_SCOPE`（文字排版等 G04 任务，声明不处理）、`MATERIAL_FILE_MISSING`（替换素材缺失，提问或降级，不捏造素材）、`REGION_OUT_OF_BOUNDS`（区域越界）。

### 2.2 底图版本确认与连续版本链

每轮生图前确认底图：版本名 `v<轮次>`，文件真实存在、SHA-256 与计划记录一致、且 `base_version` 与案例指定逐轮一致。**禁止凭文件名猜测或凭记忆重画底图**。多轮全部完成后跑链式核验：

```bash
python3 scripts/edit_tool.py chain /input/case.json edit_plan.json --image-dir <图片目录>
```

除版本/哈希/底图核验外，`chain` 还做已确认修改继承检查：对每轮输出 `v_i`，凡已确认轮 `j<i` 的编辑区扣除 `(j,i]` 各轮（含本轮有意再编辑的重叠区）后的剩余像素，必须与 `v_j` 逐像素一致，否则 `CONFIRMED_EDIT_LOST`（典型信号：前面确认过的颜色被回退成原图）。

### 2.3 调用生图模型做局部修改（每轮独立提示）

- 底图以**文件**形式传入模型，指令中写明版本号；目标对象与修改要求**逐字引用**案例原文，不自由发挥、不补充原图不存在的实验细节。
- 显式声明保护范围：编辑框外一切内容（非目标对象、背景、坐标轴、已确认的前轮修改）必须保持原样。
- 编辑类型写法：color→给目标色值；material→描述材质且不改动形状；shape→描述新形状且不改动颜色以外的属性；replace→同时传入替换素材文件。
- 生成失败/空图/尺寸变化：按参考预算重试；仍失败记 `partial`，不交付占位图。

### 2.4 每轮修改后立即像素机检（不过闸不进入下一轮）

```bash
# 颜色类：加 --expect-color；容差可按案例调整
python3 scripts/edit_tool.py diff v0.png v1.png --region 10 10 30 30 --expect-color "#C80000"
# 形状/材质/替换类：只查“编辑区真改 + 保护区零漂移”
python3 scripts/edit_tool.py diff v1.png v2.png --region 60 10 30 30
```

判定（全部真算，不目测）：编辑框外任何像素通道差 > `--protect-tolerance`（默认 0）即 `PROTECTED_REGION_CHANGED`；编辑框内 0 像素变化即 `EDIT_NOT_APPLIED`；尺寸不一致即 `SIZE_MISMATCH`；颜色类编辑区均值距目标色超 `--color-tolerance`（默认 32）即 `COLOR_TARGET_MISS`。任一失败：回滚到本轮底图重新生成，并在 `edit_log.md` 记录失败与重试，不得手改图或改记录迎检。

### 2.5 交付审计与同输入增益对照

```bash
# result.json 字段/状态、逐轮产物存在且 SHA-256 真实、引文回原文、
# diff 真算通过、修改记录逐轮成节、gain 有计算命令
python3 scripts/edit_tool.py audit /app/output/result.json \
  --case /input/case.json --plan edit_plan.json --dir /app/output
# 与基础 Agent 结果对照：同 case_id + 同输入 SHA-256 集才比较，否则拒绝
python3 scripts/edit_tool.py gain baseline_result.json /app/output/result.json
```

`gain` 只机算双方 `rounds` 中可核验指标（diff 通过轮数、保护区漂移像素数、继承确认轮数、unchecked 数）的差值，输出可直接并入 `result.json.gain`；端到端耗时与主观视觉评分未实测保持 `null`，禁止自报。

## 3. 异常处置表

| 题面失败情形 | 识别信号 | 具体动作 | 交付状态 |
|-|-|-|-|
| 只想改一个对象，其他区域跟着变了 | `diff:PROTECTED_REGION_CHANGED`（框外像素漂移及坐标样例） | 回滚本轮产物，收紧提示词中保护声明后重新生成；预算内重试，仍失败保留最近通过版本 | `issues`；漂移坐标写入 `change_log` |
| 连续修改几轮后选错底图 | `plan/chain:WRONG_BASE_VERSION`；`chain:HASH_MISMATCH` | 以 case.json 指定 `base_version` 的真实文件为准重选底图并重做本轮，禁止凭文件名猜 | `issues`；记录错选与纠正 |
| 前面已确认的修改被弄丢 | `chain:CONFIRMED_EDIT_LOST`（给出丢失轮次与像素样例） | 回滚到最近一个通过继承检查的版本，重做后续轮次 | `issues`；`change_log` 记丢失轮次 |
| 修改没有真正落实 | `diff:EDIT_NOT_APPLIED`（框内 0 像素变化） | 重新生成，提示词逐字重抄修改指令；不交付“看似改过”的图 | 不进入下一轮 |
| 颜色目标不达标 | `diff:COLOR_TARGET_MISS`（均值与目标色通道差） | 按差值方向修正提示词色值重生成 | 重试后仍失败记 `issues` |
| 生图模型失败/空图/尺寸变化 | 文件缺失、`pnglite.PNGError`、`diff:SIZE_MISMATCH` | 预算内重试；确认输出尺寸=底图尺寸；仍失败 | `partial`，`unchecked` 记录该轮 |
| 替换素材缺失或无法读取 | `plan:MATERIAL_FILE_MISSING` | 声明缺失并提问/降级，绝不凭空捏造替换素材 | `partial`；`unchecked` |
| 修改指令与原文不一致 | `plan/audit:QUOTE_NOT_VERBATIM` | 回 case.json 重抄逐字引文，禁止转述 | 修正前不生图/不交付 |
| 文字排版/语言版本类要求 | `plan:EDIT_TYPE_OUT_OF_SCOPE` | 声明该部分属 G04 不处理，其余轮次照常 | `issues`；`unchecked` 注明 |
| 版本文件缺失/图损坏 | `chain:VERSION_FILE_MISSING`、`IMAGE_UNREADABLE` | 重新生成或恢复该版本；不修补不伪造 | `partial` |
| 交付字段/记录不全 | `audit:FIELD_MISSING/LOG_SECTION_MISSING/ARTIFACT_*` | 补齐字段、逐轮记录与真实哈希后再交付 | 阻断交付 |
| 增益对照输入不一致 | `gain:GAIN_UNFAIR_COMPARISON` | 只在同 case_id + 同输入哈希下比较；无对照时 gain 指标留 `null` | 不虚构增益 |

## 4. result.json 可核验契约（示意字段，数值须替换为实际运行值）

在案例原 `output_contract` 字段之外保留/补齐以下字段；未知填 `null` 并说明，不填 0 不编造：

```json
{
 "case_id":"实际case_id", "status":"ok",
 "rounds":[{"round":1,"base_version":"v0","output":"v1.png","sha256":"实际64位SHA256",
   "directive_quote":"逐字出自case.json的修改指令",
   "checks":{"diff":{"ok":true,"changed_outside_region":0,"changed_in_region":900},"inherited":true},
   "before_after":"edit_log.md#round-1"}],
 "edit_log":"edit_log.md",
 "artifacts":[{"path":"v1.png","sha256":"实际64位SHA256","type":"edited_image"},
   {"path":"edit_log.md","sha256":"实际64位SHA256","type":"edit_log"}],
 "lineage":{"inputs":[{"path":"v0.png","sha256":"实际64位SHA256"}]},
 "run":{"skill_version":"1.0.0","python_version":"实际platform.python_version()","started_at":"实际UTC时间"},
 "gain":{"rounds_diff_passed":null,"protected_violation_pixels":null,
   "measured_by":"python3 scripts/edit_tool.py gain baseline_result.json result.json"},
 "unchecked":[],"sources":["/input/case.json"],"change_log":[]
}
```

`edit_log.md` 每轮一节，标题含 `round-<n>`，内容包括：底图版本与产物、逐字修改指令、修改前后对照说明、diff/chain 真算结果摘要、失败与重试记录。

## 5. 最小调用与自测

最小示例见 `examples/minimal/`（case + plan + log 骨架；图片由 bench 现场合成，提交包不放二进制）。维护或验收运行：

```bash
python3 bench/bench_run.py   # 当前 23/23；每道闸均含正向零误杀与变异必命中
```

适用边界：`pnglite` 严格支持 8-bit 非隔行 PNG（灰度/RGB/RGBA）；其他格式先用生图环境导出为 PNG 再机检，不静默猜格式。像素机检能证明“改了指定区、没动保护区、继承了旧改”，不能证明材质/形状的视觉美观度——该项如实留给评审，不虚构分数。基础 Agent 可通用修图，本 Skill 的增量边界是**逐字引文、版本链哈希、保护区零漂移、目标色真算、跨轮像素继承与交付审计均为可执行检查**；并非声称已获平台对照增益。
