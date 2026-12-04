# SUBMISSION.md — 科研绘图｜S06 规范导出与文件检查（challenge-aa714625）

## 好任务

本 Skill 面向"规范导出与文件检查"中**按技术要求导出科研图稿并对真实文件逐项预检**的子任务：案例给定技术要求 JSON（目标 file_name、TIFF/PDF/EPS 格式、物理尺寸、分辨率、颜色模式、压缩、字体、透明度、线宽、文件大小限制）和含 `make_figure()` 的 matplotlib 作图脚本，要求导出合规图文件并产出真实的 preflight.json 与 result.json。

- 适用对象与场景：期刊/会议投稿前的图稿规范交付（如 90mm 单栏 600dpi LZW TIFF、矢量 PDF/EPS 内嵌字体）；同一作图脚本在不同技术要求下的反复导出与验收。
- 典型输入：技术要求 JSON + 平台提供的作图脚本。
- 期望产出：按 file_name 命名的导出文件、每项指标含 required/measured/pass 的 preflight.json（all_pass 汇总）、满足平台约定的 result.json。
- 明确不处理：重新设计科学内容（图稿由作图脚本给定）；matplotlib 无法真实产出的要求（如 CMYK PDF）不伪造，如实记 fail/issues；不做逐像素视觉审美比对。
- 为什么值得做：该任务的失分点（预览正常但导出后文字被裁/符号缺失/文件打不开、尺寸分辨率颜色模式不符、报告数值编造）全部**可客观机检**，但通用 Agent 只靠"保存图片"无法自证；把每条判据变成对真实文件字节的实测闸，能把"看起来合规"变成"算出来合规"。

## 好作品

入口 `SKILL.md`（含 name/description frontmatter）+ 两个脚本 + 模板 + 最小示例 + bench：

- `scripts/export_artwork.py`（运行时管线，按平台约定 `export_artwork.py <要求.json> <作图脚本.py> <输出目录>` 调用）：读规范→调 make_figure()→字体/线宽/嵌入落 rcParams→set_size_inches(mm/25.4)→按格式真实导出（TIFF 经 PIL 写真 dpi/CMYK/压缩，flatten 要求时 alpha 真实合成白底）→内存参考渲染实测文本基线→调 check 引擎写 preflight.json/result.json；任何异常按处置表诚实降级。
- `scripts/preflight_tool.py`（**纯标准库**六命令）：`spec` 校验技术要求；`check` 直接解析 TIFF IFD/PDF 对象流（含 FlateDecode 解压、Type0/CIDFont 子孙字体、CTM 图形状态机）/EPS 内容（gsave/translate/rotate 状态机、剥离行内过程定义），逐项实测 16 类指标，dpi 标签必须有真实像素支撑（正面落实题面"不得只改 dpi 标签冒充高分辨率"）；`verify` 重跑实测对账报告并拦截未实测声称；`audit` 交付契约+哈希+与真实 preflight 对账；`gain` 同输入快照才机算增量；`init` 出模板。
- 不适用项（如 TIFF 的字体/线宽）一律 `applicable=false` 进 unchecked，不编造数值。

复用到新案例：替换技术要求 JSON 与作图脚本，按 spec→export_artwork→verify→audit→（gain）顺序过闸即可。判断规则与异常处置表（19 行，逐条对应题面点名失败情形）见 SKILL.md 第 3 节。

## 好效果

只写实际做过的验证（本地合成夹具与自备示例，非平台成绩）：

1. `python3 bench/bench_run.py`：**50/50 全绿**。6 个机检命令 + 端到端管线均有正向零误杀（合规 TIFF/PDF/EPS 夹具全指标通过、真实报告过 verify、合规交付过 audit）与变异必命中（dpi 不符、只改 dpi 标签无真实像素、尺寸/压缩/颜色模式不符、文件截断、边缘黑框裁切、格式张冠李戴、PDF 字体未嵌入/族不符/线宽不足/内容越界/栅格化/透明未压平/缺 EOF/文字缺失、EPS 同类 8 项、手改 measured、all_pass 造假、未实测声称"已在 Illustrator 验证"、报告张冠李戴、产物缺失/哈希造假、摘要与 preflight 不符、跨快照 gain 比较等 35 个变异全部命中并带定位）。
2. `sh examples/minimal/run_demo.sh`：自备动力学曲线示例在 TIFF（600dpi LZW RGB）、PDF（矢量+Type42 嵌入字体）、EPS 三种规范下导出→check→verify→audit 全过闸，退出码 0。
3. 已知限制：压缩 TIFF 的边缘像素检测不适用（如实标记，由尺寸/dpi 等指标兜底）；画面完整性为结构级检查（越界坐标/边缘带/文本算子计数），非逐像素视觉比对；CMYK PDF/EPS 超出 matplotlib 能力，要求时如实 fail；bench 使用合成数据，未证明平台基础 Agent 对照增益（gain 数值须平台同预算实测，未实测保持 null）。
