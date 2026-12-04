# 阅读01｜文献文档解析 Skill — 使用与方法说明

对应赛题：product-arena-08-3027d350（track: reading）。
Skill 名：`reading-pdf-evidence-parse`（见 `../SKILL.md` frontmatter）。

## 这是什么

一个可被 Agent 调用的轻量工作流：把科研 PDF 解析成**可复核的结构化结果**。
四个题面关注点都有可执行载体：

- **提得全**：`pdf_extract.py bundle` 提取正文/题注/参考文献，页眉页脚按
  “≥2 页重复 + 贴近页顶页脚”规则识别并从正文剔除（单列在 structure.json）。
- **排得对**：按文字 span 坐标做栏检测与栏内行排序，双栏论文左栏读完再读
  右栏，不串栏、不错行（`spans.json` 含 two_column 标识与逐行顺序号）。
- **拆得清**：章节（编号/关键词双通道，多级）、图表题注、行尾 `(n)` 公式
  编号、希腊字母/数学符号/上下标逐页统计，输出 machine-readable JSON。
- **核得回**：`check_result.py` 把“逐字引文回原文 / 定位到页与区块 /
  数字不编造 / 状态诚实 / 增益可算”变成 R1–R8 硬约束，退出码即判据。

## 依赖与安装

- 仅 Python 3 标准库（3.8+），无第三方包、无网络、无外部二进制。
- 无需安装；按相对路径直接执行。所有资源为 UTF-8 文本，≤50 文件、总量 <2MB。

## 目录与资源用途

| 路径 | 用途 |
|---|---|
| `SKILL.md` | Skill 本体：触发条件、工作流、机检清单、异常处置表 |
| `scripts/pdf_extract.py` | 提取/结构/诊断/打包四子命令（创新方向载体） |
| `scripts/check_result.py` | 题面判据 R1–R8 机检（结果可核验性） |
| `scripts/gain_report.py` | 基础 Agent vs 本 Skill 增益对照计算 |
| `templates/result.template.json` | result.json 输出契约模板 |
| `templates/exceptions.md` | 异常处置表（识别信号+动作） |
| `examples/minimal/` | 最小调用示例（示意输出已标明，不冒充正式结果） |
| `bench/bench_run.py` | 自检：正向 3 + 变异 10 + 工具 7，全绿才算可用 |

## 快速开始

```bash
python3 bench/bench_run.py                 # 自检（应先于一切使用）
python3 scripts/pdf_extract.py bundle <case.pdf> work/
python3 scripts/pdf_extract.py diagnose <case.pdf>
# 按 templates/result.template.json 填 result.json 后：
python3 scripts/check_result.py --result result.json --source work/fulltext.txt \
    --case-id <CASE_ID>
python3 scripts/gain_report.py --baseline baseline_result.json --skill result.json \
    --source work/fulltext.txt --out gain.json
```

## 适用范围与限制

- 适用：有文字层的科研 PDF（单栏/双栏）、需要证据回链的解析与问答。
- 限制：最小 PDF 实现不支持 xref 对象流、多字体独立 ToUnicode、竖排；
  不内置 OCR（扫描件给识别信号与诚实降级路径）；复杂表格做到题注与区块
  级定位，跨页续表需人工确认并声明。详见 SKILL.md「限制」。

## 失败处理与自查

- 失败情形处置：见 `templates/exceptions.md`（加密/无文字层/图片表格/
  乱码/页码错乱，识别信号 + 具体动作一一对应）。
- 自查：交付前跑 `check_result.py` 必须 8/8 PASS；`bench/bench_run.py`
  必须全绿；任何降级都要在 limits/unreported/conflicts 留痕。

## 维护

- 版本 1.0.0（2026-12）。修改提取器或判据后必须重跑 bench；
  新增判据需在 bench 中补“正例不误杀 + 变异必命中”各至少 1 例。
