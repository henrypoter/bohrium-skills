---
name: spec-compliant-figure-export
description: 科研绘图·规范导出与文件检查。用于把平台提供的 matplotlib 作图脚本（make_figure()）按技术要求 JSON 导出为 TIFF/PDF/EPS 并对真实文件逐项机检：spec 校验并归一化技术要求（file_name 与 format 一致、数值合法），export_artwork.py 按平台约定方式（export_artwork.py <要求.json> <作图脚本.py> <输出目录>）导出并写 preflight.json+result.json，check 纯标准库实测文件魔数/物理尺寸/分辨率（含 dpi 标签必须有真实像素支撑）/颜色模式/压缩/字体族与嵌入/最小线宽/矢量保留/透明度/文件大小/边缘裁切/文本算子，verify 重跑实测核验报告数值真实且无未实测声称，audit 交付契约+产物哈希+与 preflight 对账，gain 同输入同权限增益对照。机检命令全部纯标准库，每项 required/measured/pass 如实记录，失败降级诚实记录不伪造。
---

# 规范导出与文件检查（v1.0.0）

**判对总闸：导出文件的每个技术指标都有"从真实文件字节实测"的 required/measured/pass，preflight.json 经得起 verify 重跑对账，result.json 申报与真实 preflight 一致，全部适用指标 pass 且 all_pass 为真才交付 ok。** 不适用：重新设计科学内容（图稿由平台作图脚本给定）；对 CMYK PDF/EPS 等 matplotlib 无法真实产出的要求，如实记 fail/issues，禁止伪造；未在某外部软件实际运行就声称"已验证兼容"（verify 机检拦截）；只改 TIFF 文件头 dpi 标签或插值放大冒充高分辨率（pixel_dimensions_match_dpi 机检拦截）。

## 1. 输入、输出与立即降级

输入（平台随案例提供）：技术要求 JSON（`file_name/format/物理尺寸/dpi/颜色模式/压缩/字体/透明度/线宽/文件大小限制`等，骨架见 `templates/requirements.json`）+ 含 `make_figure()`（返回 matplotlib Figure）的作图脚本。不得用本说明示例替代正式案例。

输出到指定输出目录：按 `file_name` 命名的导出文件（TIFF/PDF/EPS）、`preflight.json`、`result.json`。开始即写 `status:"failed"` 的诚实结果，导出+预检完成后改写；`issues`=文件已出但有指标未过，`failed`=无法产出主文件。

两套脚本：`scripts/export_artwork.py`（运行时管线，按平台约定三参调用；matplotlib/PIL 只在导出环节使用，作图脚本本身依赖 matplotlib 故平台环境必有）；`scripts/preflight_tool.py`（spec/check/verify/audit/gain/init 六道**纯标准库**机检命令，直接解析 TIFF IFD/PDF 对象流/EPS 内容，不依赖任何第三方库）。

## 2. 可复跑流程

### 2.1 先校验技术要求（spec 闸，未过不导出）

```bash
python3 scripts/preflight_tool.py spec 要求.json
```

机检：`file_name` 存在且扩展名与 `format` 一致（`SPEC_NAME_FORMAT_MISMATCH`）；format ∈ tiff/pdf/eps（`SPEC_FORMAT_UNSUPPORTED`）；尺寸/dpi/大小上限为正数、颜色模式与压缩方式合法（`SPEC_VALUE_INVALID`）。任一违例退出码 1，先修配置再导出。

### 2.2 按规范导出（export_artwork.py，平台约定调用方式）

```bash
python3 scripts/export_artwork.py 要求.json 作图脚本.py 输出目录
```

管线动作：读规范 → `importlib` 载作图脚本调 `make_figure()` → 把字体族/字号/最小线宽/字体嵌入（pdf.fonttype=42、ps.fonttype=42）落入 rcParams → `fig.set_size_inches(mm/25.4)` → 按格式真实导出：TIFF 经 PIL 写入真实 dpi 标签、颜色模式（CMYK 真实转换）、压缩，透明度要求 flatten 时把 alpha 真实合成到白底；PDF/EPS 走 matplotlib 矢量后端（EPS 无透明度模型，透明图元被压平并在 result.issues 如实记录）→ 对**内存参考渲染**实测文本块基线 → 调 check 引擎对真实文件写 preflight.json → 写 result.json。任何异常按第 3 节处置表降级，绝不跳过实测直接写 pass。

### 2.3 逐项实测文件（check 闸，纯标准库，可单独复跑）

```bash
python3 scripts/preflight_tool.py check 要求.json 输出目录/figure1.tiff --out 输出目录/preflight.json
```

每项判据对应题面一条评分点，measured 全部来自真实文件字节（括号内为题面判据引文对应的机检口径）：

| 指标 | 题面判据 | 机检口径（实测来源） |
|-|-|-|
| file_readable | "文件能否正常读取或渲染" | TIFF 字节序/magic/IFD/条带边界、PDF 头/startxref/%%EOF、EPS 头/BoundingBox/showpage；损坏抛码不静默 |
| format | "按 file_name 字段指定名称与格式导出" | 魔数嗅探（II*/MM*、%PDF-、%!PS-Adobe），不认扩展名 |
| width_mm/height_mm | "物理尺寸……是否符合配置要求" | TIFF 像素÷分辨率标签；PDF MediaBox、EPS HiResBoundingBox 点→毫米；容差默认 ±0.6mm |
| dpi | "分辨率……是否符合要求" | TIFF XResolution/YResolution 有理数标签实测 |
| pixel_dimensions_match_dpi | "不得把单纯修改文件头 dpi 标签……谎称为恢复原生高分辨率" | 像素尺寸必须等于物理尺寸×dpi（±2%），只改标签无真实像素在此命中 |
| color_mode | "颜色模式……是否符合要求" | TIFF PhotometricInterpretation；PDF/EPS 内容流 DeviceRGB/DeviceCMYK/setrgbcolor/setcmykcolor |
| compression | "压缩方式……是否符合要求" | TIFF 标签 259 实测（none/lzw/zip/packbits/jpeg） |
| font_family | "字体……不符合要求" | PDF BaseFont（剥子集前缀）、EPS FontName 资源，归一化包含比对 |
| fonts_embedded | "字体信息……按要求正确保留" | 逐字体跟进 FontDescriptor（含 Type0/CIDFont 子孙）查 FontFile，Type3 字形程序天然内嵌 |
| min_line_width_pt | "线宽……是否符合要求" | PDF 内容流 w 算子、EPS setlinewidth（应用图形状态后取最小；0 w 填充占位不计） |
| vector_preserved | "需要保留矢量图元……的格式中" | PDF 页面 /Subtype/Image XObject、EPS image 算子计数，keep_vector 要求下必须为 0 |
| transparency | "特定透明度处理……按要求" | PDF /SMask 与 /ExtGState ca<1；EPS 必为压平；TIFF ExtraSamples alpha |
| file_size_bytes | "文件大小……限制" | 实测字节数 ≤ 上限 |
| content_within_page / edge_clipping | "文字缺失、边缘裁切或排版错乱" | PDF/EPS：图形状态机（CTM/gsave/translate/rotate）下全部路径点+文本原点须在页面框内；未压缩 TIFF：边缘带非背景像素占比实测 |
| text_render_ops | "特殊符号缺失/文字缺失" | 期望数来自导出时内存参考渲染实测；PDF 数 BT…ET 文本块、EPS 数 glyphshow/show，实测低于期望即文字缺失 |

不适用项（如 TIFF 的字体/矢量/线宽）`applicable=false` 并写明理由，**不计入 all_pass，也不编造数值**。

### 2.4 报告真实性与交付对账（verify/audit，交付前必过）

```bash
python3 scripts/preflight_tool.py verify 输出目录/preflight.json 输出目录/figure1.tiff --spec 要求.json
python3 scripts/preflight_tool.py audit 输出目录/result.json
```

`verify`：报告登记的文件 SHA-256 必须就是被检文件（`PREFLIGHT_FILE_MISMATCH`）；对真实文件**重跑全部实测**，任何 measured/pass 与申报不符即 `PREFLIGHT_MEASURED_MISMATCH`，all_pass 汇总数不符即 `PREFLIGHT_ALLPASS_MISMATCH`；扫描未实测的外部验证声称（`CLAIM_WITHOUT_MEASUREMENT`，对应题面"绝不能在报告中声称已验证该软件兼容"）。`audit`：契约字段/版本字段齐全、产物真实存在且哈希匹配、result.json 的 preflight_summary 与真实 preflight.json 逐项一致（`RESULT_PREFLIGHT_MISMATCH`）。申报数字必须算出来，禁止手改迎检。

### 2.5 同输入增益对照（gain）

```bash
python3 scripts/preflight_tool.py gain baseline_result.json 输出目录/result.json
```

仅当双方 lineage.inputs 的文件名+SHA-256 集合完全一致（同案例同输入快照）才比较，机算 all_pass 翻转与 failed_count 差值；不满足即 `GAIN_UNFAIR_COMPARISON` 拒绝。无同权限基线时 result.json 的 gain 数值保持 null，禁止自报。

## 3. 异常处置表

| 题面失败情形 | 识别信号（机检码） | 具体动作 | 交付状态/定位 |
|-|-|-|-|
| 导出后文件打不开 | `FILE_UNREADABLE/TIFF_IFD_BROKEN` | 重新导出；检查截断/空文件；不修补不掩盖 | `failed`；文件+解析错误详情 |
| 边缘文字被裁/内容出界 | `content_within_page/edge_clipping` fail | 加大画布边距或 tight_layout 后重导；定位越界坐标 | `issues`；越界点坐标示例 |
| 特殊符号缺失/文字缺失 | `text_render_ops` fail | 换用覆盖该符号的字体并重导；核对实测文本算子数 | `issues`；期望/实测计数 |
| 物理尺寸不符 | `width_mm/height_mm` fail | 重设 set_size_inches(mm/25.4)；核对容差 | `issues`；要求/实测毫米值 |
| 分辨率不符 | `dpi` fail | 按 dpi 重导 TIFF；核对 XResolution 标签 | `issues`；要求/实测 dpi |
| 只改 dpi 标签冒充高分辨率 | `pixel_dimensions_match_dpi` fail | 按真实像素重导，禁止改标签/插值充数 | `issues`；实测像素 vs 期望像素 |
| 颜色模式不符 | `color_mode` fail | TIFF 经 PIL 真实转 CMYK/GRAY；矢量格式核对颜色空间算子 | `issues`；要求/实测模式 |
| 压缩方式不符 | `compression` fail | 按 compression 映射真实压缩重存 TIFF | `issues`；要求/实测压缩 |
| 字体不符/未嵌入 | `font_family/fonts_embedded` fail | rcParams 落字体族+Type42 嵌入重导；字体不可用时如实记 fail 不谎称 | `issues`；实测字体清单 |
| 线宽不符 | `min_line_width_pt` fail | rcParams lines/axes.linewidth 提至下限重导 | `issues`；要求/实测最小线宽 |
| 矢量被栅格化 | `vector_preserved` fail | 去掉栅格化后端正 Vector 重导；图稿含真实位图时改配置声明 | `issues`；位图对象计数 |
| 透明度处理不符 | `transparency` fail / `TRANSPARENCY_UNSUPPORTED_FORMAT` | flatten：合成白底或去掉 SMask；EPS 要求 preserve 时如实记不可满足 | `issues`；SMask/ca 实测 |
| 文件大小超限 | `file_size_bytes` fail | 换压缩方式或降 dpi（须仍满足分辨率指标）重导 | `issues`；实测字节数/上限 |
| 配置非法/文件名与格式矛盾 | `SPEC_*` | 修配置再导出，不带错出图 | `failed`；字段定位 |
| 作图脚本失败/无 make_figure | `FIGURE_SCRIPT_FAILED/FIGURE_SCRIPT_INVALID` | 记录异常栈，请求修复输入 | `failed`；异常类型+栈尾 |
| 预检报告造假 | `PREFLIGHT_MEASURED_MISMATCH/PREFLIGHT_ALLPASS_MISMATCH/PREFLIGHT_FILE_MISMATCH` | 从真实文件重跑值重写报告，保留旧值与原因 | `change_log` 双值 |
| 未实测声称外部验证 | `CLAIM_WITHOUT_MEASUREMENT` | 删除声称或如实移入 unchecked | `issues`；字段路径 |
| 交付产物缺失/哈希造假 | `ARTIFACT_MISSING/ARTIFACT_HASH_MISMATCH/INPUT_HASH_MISMATCH/RESULT_PREFLIGHT_MISMATCH` | 补齐契约字段，重算真实 SHA-256，与真实 preflight 对账 | `issues`；路径+双哈希 |
| 基线不公平比较 | `GAIN_UNFAIR_COMPARISON` | 仅同输入快照才比较；否则 gain 各值保持 null | `gain.measured_by` 注明 |
| PIL/matplotlib 不可用 | 导出环节 ImportError | TIFF 退化为 matplotlib 直接导出并在 run.export.degraded 如实记录 CMYK/压缩未强制执行；预检命令不依赖第三方库不受影响 | `partial`+`unchecked` 留痕 |

## 4. result.json 可核验契约（示意字段，数值须替换为实际运行值）

```json
{
  "status": "ok",
  "skill": "spec-compliant-figure-export", "skill_version": "1.0.0",
  "artifacts": {
    "file": {"path": "输出目录/figure1.tiff", "sha256": "实际64位SHA256"},
    "preflight": {"path": "输出目录/preflight.json", "sha256": "实际SHA256"}},
  "preflight_summary": {"all_pass": true, "failed_metrics": [],
                        "checks_total": 0, "fatal_errors": []},
  "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
          "python_version": "实际platform.python_version()",
          "started_at": "实际UTC时间", "export": {"via": "实际导出路径"}},
  "lineage": {"inputs": [
    {"path": "作图脚本路径", "sha256": "实际SHA256", "role": "figure_script"},
    {"path": "要求.json路径", "sha256": "实际SHA256", "role": "requirements"}]},
  "gain": {"measured_by": "python3 scripts/preflight_tool.py gain baseline_result.json result.json",
           "note": "无同输入基线时增益数值保持 null，禁止自报"},
  "issues": [], "unchecked": [], "change_log": []
}
```

`preflight_summary` 必须与真实 preflight.json 一致（audit 重核）；所有路径指向真实文件且哈希匹配；不适用指标进 `unchecked` 并注明理由，不写虚构分数或工具状态。

## 5. 最小调用与自测

最小示例 `examples/minimal/`（要求 JSON + make_figure() 作图脚本 + run_demo.sh，**均非正式案例答案**）一条命令跑通全闭环（需环境含 matplotlib/PIL，平台环境必有）：

```bash
sh examples/minimal/run_demo.sh   # TIFF/PDF/EPS 导出→check→verify→audit 全过闸
```

维护或验收运行（纯标准库，无第三方依赖）：

```bash
python3 bench/bench_run.py   # 当前 50/50；每命令正向零误杀 + 变异必命中
```

适用边界：机检覆盖文件级技术指标与结构性画面完整（越界坐标/边缘带/文本算子计数），不做逐像素视觉比对；压缩 TIFF 的边缘像素与 CMYK PDF/EPS 的真实产出超出纯标准库/matplotlib 可达范围时，对应项 `applicable=false` 或如实 fail，进 `unchecked` 留痕；基础 Agent 可凭提示"保存成图"交付，本 Skill 的增量边界是**每条题面判据都有可执行的实测闸、报告经 verify 重跑对账、交付经 audit 哈希对账、增益经 gain 同输入机算**；并非声称已获平台对照增益。
