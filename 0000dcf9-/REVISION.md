# 构建说明（v1.0.0，2026-12-04，新题从零构建）

challenge-0000dcf9（科研绘图·局部修改与连续版本保护）无历史提交，本版为首个版本；未复用任何其他题目的脚本或流程，按本题题面从零设计。

## 按评分维度的构建依据

- **实际效果（40）：题面四条判据全部机检硬约束化。**
  - “指定的部分是否改好” → `diff`：编辑框内必须确有像素变化（`EDIT_NOT_APPLIED`），颜色类目标色均值达标（`COLOR_TARGET_MISS`），且 `plan` 强制修改指令逐字引文回 case.json（`QUOTE_NOT_VERBATIM`），落实“逐字引文回原文/真算不编造”。
  - “不该改的地方是否保持原样” → `diff`：编辑框外保护区像素零漂移（`PROTECTED_REGION_CHANGED`，给漂移坐标样例），尺寸漂移即失败（`SIZE_MISMATCH`）。
  - “是否保留前几轮已确认的修改” → `chain`：底图逐轮对齐案例指定版本（`WRONG_BASE_VERSION`）、版本文件 SHA-256 核验（`HASH_MISMATCH`）、已确认修改跨轮像素级继承检查（`CONFIRMED_EDIT_LOST`，后改重叠区豁免）。
  - “修改效果和交付文件是否符合要求” → `audit`：result.json 字段/状态、产物哈希真实、修改记录逐轮成节、diff 真算结果随交付。
  - “闭环跑通” → `python3 bench/bench_run.py` 23/23。
- **使用增益（25）：** result.json 含 `gain` 块（`measured_by` 计算命令必填）；`edit_tool.py gain` 校验同 case_id + 同输入 SHA-256 集（不满足即 `GAIN_UNFAIR_COMPARISON`），机算 diff 通过轮数、保护区漂移像素数、继承确认轮数、unchecked 数的双方差值；未实测字段保持 `null`。
- **创新增益（15）：** 本题题面无“可选择的突破方向”章节，故将题面点名的三项能力——“确认底图版本”“识别修改对象和保护范围”“衔接连续多轮修改”——各自落成可执行命令：`chain`（底图版本+哈希）、`plan`+`diff`（对象/区域/保护范围的引文与像素双重确认）、`chain` 继承检查（多轮衔接）。
- **可靠体验（10）：** SKILL.md 异常处置表 12 行，逐条覆盖题面点名的“其他区域跟着变”“选错底图”“已确认修改弄丢”及实操失败情形（生图失败/尺寸变化、素材缺失、指令转述、越界类型、版本缺失、字段不全、对照不公平），每行含识别信号（机检错误码）+ 具体动作 + 交付状态。
- **生态贡献（10）：** SKILL.md（frontmatter name+description）、SUBMISSION.md（好任务/好作品/好效果）、templates×3、examples/minimal×4、bench、docs/README.md、GITHUB_URL.txt。

## Bench 证据（本地合成数据，不是平台成绩）

```text
python3 bench/bench_run.py
23/23 PASS（正向 6 项零误杀 + 变异 17 项必命中）
```

图片全部由 `scripts/pnglite.py` 现场合成到临时目录，提交包不含二进制夹具，也不含组织方正式测试案例答案；未做平台基础 Agent 对照，不宣称平台增益。
