---
name: figure-text-bilingual-layout
description: 科研绘图文字修正与中英双语排版。用于科研图片标签的拼写/科学符号/单位修正、短标签换长标签、中文/英文/中英双语版本排版；替换文字必须逐字来自给定对照表并定位回条目（不自行翻译、不删科学限定语、keep_language 强制保持），换行/字号/位置用 em 实算拦截溢出、重叠、遮挡与字号失衡，纯标准库 PNG 解码对非标签区做像素保护对比，result.json 每个声明数字可被 audit 闭环重算，并提供同输入同权限 gain 对照命令。纯标准库，支持失败降级。
---

# 科研绘图·文字修正与中英双语排版（v1.0.0）

**判对总闸：每处替换文字逐字等于对照表条目且 `source` 能定位回 `glossary.<条目>.<语言>`；每个标签有盒子坐标 + 换行/字号实算（无溢出、无重叠、不遮挡关键图形、同角色字号不失衡）；除标签盒外的像素改动比例不超阈值；result.json 声明的每个数字（layout 计数、像素比率、artifact 哈希）必须能被机检命令重算复现。**
不适用：自行决定科学术语翻译、为缩短文字删科学限定语、把要求保持英文的图稿改成中文、重绘或重排整图、无原图的从零绘图。

## 1. 输入、输出与立即降级

读取 `/input/case.json`、`/input/task.md`、原图、目标标签及位置说明、**已确认的替换文字/中英对照表**和字体要求；沿用案例原 `output_contract` 与 `case_id`。先把案例规范化为 `correction_spec.json`（模板见 `templates/correction_spec.json`）：`case_id / language_version(zh|en|bilingual) / canvas / labels[id,locator,box,original_text(逐字),target_ref,keep_language?] / glossary[id,en,zh] / protected_regions / constraints`。

输出到 `/app/output`：修正后的图片（仅案例要求的语言版本）、标签核对结果（模板 `templates/label_check_report.md`）、`result.json`。开始即写带 `status:"partial"` 与 `unchecked` 的诚实结果，之后增量完善。

工具仅 Python 3 标准库：`scripts/graphics_tool.py`（plan/verify/layout/diff/schema/audit/gain 七道机检闸）。从 Skill 根目录调用；挂载后可用 `/skills/weekly-skill/scripts/graphics_tool.py`。

## 2. 可复跑流程

### 2.1 生成并复核逐字替换计划（先过闸再生图）

```bash
python3 scripts/graphics_tool.py plan correction_spec.json > correction_plan.json
python3 scripts/graphics_tool.py verify correction_spec.json correction_plan.json
```

`plan` 按 `language_version` 从对照表导出唯一合法文字：`en`→`entry.en`，`zh`→`entry.zh`，`bilingual`→`zh+"\n"+en`（中文在上，见模板）；标签级 `keep_language:"en"` 优先于案例语言，强制保持英文。对照表缺条目（`GLOSSARY_REF_MISSING`）或缺所需语言（`GLOSSARY_LANGUAGE_MISSING`）**阻断并生成提问**，Skill 不自行翻译。ASCII 占位单位（`um`、`degC`、`x10^3` 等）给 `symbol_warnings` 提示用规范符号（μm、°C、×10³），不阻断。

`verify` 复核任何（含手工/模型改过的）计划：替换文字与对照表逐字不等→`REPLACEMENT_NOT_VERBATIM`（兼防删限定语与编造翻译）；应英文却含中文→`LANGUAGE_VIOLATION`；`source` 缺失或定位不到真实条目→`SOURCE_NOT_TRACEABLE`；原文引用与案例给定原图文字逐字不符→`ORIGINAL_QUOTE_MISMATCH`；漏标签→`LABEL_MISSING`。

### 2.2 换行、字号与位置实算（排版清楚易读）

```bash
python3 scripts/graphics_tool.py layout layout.json                     # 只检
python3 scripts/graphics_tool.py layout layout.json --fix --out layout_fixed.json  # 试修
```

`layout.json` 含 `canvas / labels[box,text,font_pt,role] / protected_regions / constraints[min_font_pt,max_font_ratio]`（模板随 spec 模板注释）。纯标准库 em 字宽模型（CJK/全角 1.0em，拉丁按词不断词，空格可断）实算换行行数与所需高度，硬拦截：`TEXT_OVERFLOW`（放不进标签盒）、`LABEL_OVERLAP`（标签两两相交，给面积）、`PROTECTED_OCCLUSION`（与关键图形区相交，给面积）、`FONT_TOO_SMALL`、`FONT_IMBALANCE`（同角色字号比 > `max_font_ratio`）、`OUT_OF_CANVAS`。`--fix` 只做不改内容的修复：压缩字号（≥min_font_pt）重排换行、网格候选平移标签盒；修不了（`TEXT_OVERFLOW_UNFIXABLE`/`POSITION_UNFIXABLE`）阻断并说明，**绝不为放下文字删限定语**。em 是风险拦截模型，最终渲染后仍需按 §2.3 像素闸复核。

### 2.3 调用生图模型 + 非目标图形像素保护

按 `templates/image_prompt.md` 组装修图提示词：逐字给出每个标签的替换文字、语言版本、字体要求与标签盒位置，明示“除列出标签外不得改动任何图形、颜色与指示关系”。生成后跑像素保护闸：

```bash
python3 scripts/graphics_tool.py diff original.png edited.png --mask correction_spec.json \
  --margin 1 --pixel-tolerance 8 --ratio 0.001 --report diff_report.json
```

`diff` 纯标准库解码 PNG（8-bit 非隔行 灰度/RGB/GA/RGBA，含全部 5 种滤波器；不支持的格式如实报 `PNG_UNSUPPORTED`），屏蔽标签盒（外扩 margin）后逐像素对比：尺寸变了→`SIZE_MISMATCH`；非标签区改动比例超阈值→`NON_TARGET_MODIFIED` 并给出改动最多的 32×32 网格定位。生图结果不达标就按提示词重试或降级 `issues`，不得交付改坏图形的图稿。

### 2.4 交付机检与同输入增益对照

```bash
# 1) result.json 契约（case_id/status/语言版本/labels[final_text,source,verified]/
#    artifacts[sha256]/layout_report/preservation/lineage.input_sha256/gain 对照块）
python3 scripts/graphics_tool.py schema /app/output/result.json
# 2) 闭环重算：final_text 由 spec+对照表重新导出逐字比对；artifact 文件存在且 SHA-256 相符；
#    layout_report/preservation 声明数字用实算重放对账
python3 scripts/graphics_tool.py audit /app/output/result.json --spec correction_spec.json \
  --layout layout_fixed.json --original original.png --edited /app/output/edited.png
# 3) 使用增益对照：同 case_id + 同输入 SHA-256 才比较，输出可并入 result.json.gain 的指标块
python3 scripts/graphics_tool.py gain baseline_result.json /app/output/result.json
```

任一闸失败先修结果或如实记 `issues/partial`，不得手改声明数字迎检。`gain` 只机算双方 `metrics` 数值字段差值；耗时与返工轮次须来自平台同预算对照，未实测保持 `null`。

## 3. 异常处置表

| 题面失败情形 | 识别信号 | 具体动作 | 交付状态/定位 |
|-|-|-|-|
| 拼写错误 | 案例给定正确文本；计划 `original_text` 逐字引用 | 只按对照表替换；`verify` 抓 `ORIGINAL_QUOTE_MISMATCH` | `ok`；标签 id+locator |
| 科学符号遗漏/单位写法不规范 | `plan` 的 `symbol_warnings`（um/degC/10^n 等 ASCII 占位） | 以对照表规范写法（μm、°C、上标）为准逐字替换 | warnings 写入核对结果 |
| 短标签换长标签拥挤 | `layout:TEXT_OVERFLOW`（给所需高度与不可断词） | `--fix` 缩字号重排；仍不行则扩大标签盒由人工确认，不删限定语 | `issues`；标签 id、前后字号 |
| 文字遮挡关键图形 | `layout:PROTECTED_OCCLUSION`（给重叠面积） | 平移标签盒至不遮挡位置；找不到则 `POSITION_UNFIXABLE` 阻断 | `issues`；区域 id、面积 |
| 字号失衡 | `layout:FONT_IMBALANCE`（同角色字号比超限） | 统一到同角色字号带内再重检 | `issues`；role、各字号 |
| 语言版本不符（中/英/双语） | `audit:LANGUAGE_VERSION_MISMATCH`、`verify:LANGUAGE_VIOLATION` | 只生成案例要求的语言版本；keep_language 标签强制保持 | 阻断；标签 id、期望/实际语言 |
| 擅自删科学限定语 | `verify/audit:*_NOT_VERBATIM` | 替换文字逐字回对照表，任何改写拒绝 | 阻断；expected vs got |
| 对照表缺条目/缺语言 | `plan:GLOSSARY_REF_MISSING / GLOSSARY_LANGUAGE_MISSING` | 阻断并生成提问，Skill 不自行翻译 | `partial`；`unchecked` |
| 生图模型改坏非目标图形 | `diff:NON_TARGET_MODIFIED`（比率+网格定位）、`SIZE_MISMATCH` | 按 image_prompt 模板加强约束重试；仍失败降级 | `issues`；比率、网格单元 |
| PNG 格式不支持（16-bit/隔行/调色板） | `diff:PNG_UNSUPPORTED` | 如实记录，请求转为 8-bit 非隔行 PNG 后复检，不假装已核对 | `partial`；`unchecked` |
| 字体缺失/字宽不确定 | em 模型仅为启发式 | layout 只作风险拦截；最终以 `diff` 与人工复核为准并记入 `uncertainty` | `issues`；说明 |

## 4. result.json 可核验契约（字段为示意，数值须为实际运行值）

```json
{
  "case_id": "<案例原 id>",
  "status": "ok | issues | partial | failed",
  "language_version": "zh | en | bilingual",
  "labels": [{"id": "L1", "original_text": "<逐字引用>", "final_text": "<逐字来自对照表>",
              "source": "glossary.G1.bilingual", "verified": true}],
  "artifacts": [{"path": "edited.png", "sha256": "<64hex>", "type": "edited_image"}],
  "layout_report": {"overlap_count": 0, "occlusion_count": 0, "overflow_count": 0, "min_font_pt": 8},
  "preservation": {"changed_pixel_ratio": 0.0, "threshold": 0.001,
                   "original_sha256": "<64hex>", "edited_sha256": "<64hex>"},
  "metrics": {"text_accuracy": 1.0, "language_compliance": 1.0, "layout_issues": 0,
              "non_target_changed_ratio": 0.0},
  "lineage": {"input_sha256": "<64hex>"},
  "gain": {"baseline": null, "skill": {"text_accuracy": 1.0}, "delta": null,
           "measured_by": null, "note": "无同预算对照时各值置 null；机检命令：python3 scripts/graphics_tool.py gain baseline_result.json result.json"},
  "unchecked": [], "change_log": [], "sources": ["case.json"]
}
```

完整骨架见 `templates/result.template.json`；字段存在性/类型由 `schema` 机检，数值真实性由 `audit` 重算。

## 5. 能力边界

- 限定中英双语及输入给定的准确文本；不自行翻译术语，不删科学限定语，不因提示词语言改变案例要求的语言版本。
- 只做文字标签修正与排版，不重绘图形、不改配色与指示关系；`diff` 像素闸是该边界的硬执行。
- PNG 解码支持 8-bit 非隔行灰度/RGB/GA/RGBA；其他格式如实报 `PNG_UNSUPPORTED` 而不是静默跳过。
- em 字宽为启发式实算，用于排版风险拦截；不做像素级字体渲染断言。
