# 修订说明（对齐评分细则）

## 本轮（v3，图表题面对齐迭代）
基线确认：原 bench 7/7 全绿（read_tool 文本通道，未动）。本轮只增补修正：

- **修正 SKILL.md 与题面错位**：原说明是「论文结论字段抽取」（q1 文本任务），与阅读02图表解析题面不符；重写为图表解析工作流，frontmatter 改为 `sci-chart-figure-parse`，以既有 `chart_tool.py`（inspect/calibrate/audit/gain）为核心，文本通道工具保留为图注/表格问答辅助。题面四问（读得准/提得全/讲得清/交得出）与「做对」三条件逐条映射到可执行命令。
- **实际效果(40)**：chart_tool 此前零机检，本轮补齐 15 项 bench——calibrate 真算核对（线性/对数标定、比例尺 8×50/16=25.0µm 逐值断言）、audit 闭环（契约+数值篡改抓捕+引文逐字回查图注+inferred 算式白名单复算与引用绑定）、inspect 截断图识别。三条件（真算不编造/引文回原文/闭环跑通）全部机检化。
- **使用增益(25)**：`gain` 子命令强制 run.input_sha256/permissions/model/budget 四要素一致才计算 delta（bench 变异：不同输入哈希被拒）；无白板时 `baseline_not_provided`，不填自述提升分。
- **创新增益(15)**：题面点名能力 → 纯标准库命令：坐标轴类型判别与像素→数据标定（calibrate）、误差线语义识别（未标语义自动 review 不默认 SD）、多子图关联（复合 ID 唯一性强制）、比例尺换算、引文回链（audit）。
- **可靠体验(10)**：异常处置表扩至 11 行，逐条覆盖题面点名的无坐标刻度/图被裁剪/图例缺失/单位不明/图像过曝/曲线重叠，每条给识别信号+具体动作（全部对应脚本拒绝或 review 路径）。
- **生态贡献(10)**：新增 `schemas/chart_result_contract.json`（result.json 契约+calibration spec 规格+算式白名单约定）、`examples/chart_minimal_example.md`（合成全流程示例，标注示例）；bench 7→22 项全绿。
- 未动：read_tool.py / validate_result.py / pdf_text.py / 原 schemas 与模板 / 原 7 项 bench（保留已验证有效机检）。

## 历史（v2，文本通道复核机制，保留）
- 实际效果(40)：`read_tool.py support_check --text` 引文逐字回原文，支持度强制分档 full/partial/none/unknown。
- 使用增益(25)：`gain` 对照答案支持度准确率。
- 创新增益(15)：证据逐字回链、支持度分档、材料未报告判 unknown。
- 可靠体验(10)：异常表（未报告/证据冲突/扫描件差/多文档矛盾/超材料）。
- 生态贡献(10)：`templates/support_rubric.md` 支持度判定锚点。
