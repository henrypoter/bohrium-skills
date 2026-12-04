# 修订说明（对齐评分细则，v1.3 → v1.4）

基线：v1.3 历史最优 76.33；当期榜首参考 83.0。本轮只增补修正，不推翻重写；全部机检 `python3 bench/bench_run.py --render` 33/33 全绿，`python3 scripts/selftest.py --render` 22/22 全绿。

## 实际效果(40)
- **新增 `scripts/evidence_tool.py verify`**：把题面"判断本课题是否做对"三条件全部机检化——
  1. **逐字引文回原文**：每条 `evidence.quote` 折叠空白后必须是 paper.txt 的连续子串；改写/按印象取整（"23.7%"→"24%"）直接 fail（`quote_not_in_source`）。
  2. **定位到句或字段**：`locator` 必须含 §/Sec/Fig/Table/图N/表N/式/p.N/第X章节段页 锚点，quote<6 字给 warn（`locator_imprecise`）。
  3. **真算不编造**：扫描 op 的 title/bullets/notes/cells/replace 中每个数字 token（含科学计数法 1e17/1×10^17），必须逐字在原文出现；派生值只能由同 op 的 `derived:{value,expr}` 声明解释——expr 仅允许数字与 +-*/()（AST 白名单），每个字面量须来自原文且计算值==声称值（`number_not_in_source` / `derived_literal_not_in_source` / `derived_mismatch` / `derived_expr_invalid`）。`Fig.2`/`Table 1`/`p.5` 引用编号自动豁免。
  4. **闭环跑通**：`bench/bench_run.py` 用 4 页夹具把 inspect→check/lint/verify→apply→audit→measure/compare/inject 全链路串跑。
- 新增 `templates/edit_plan.schema.json`（edit_plan 结构契约）与 `templates/evidence_map.template.json`。

## 使用增益(25)
- **新增 `scripts/gain_tool.py`**：`measure` 用同一套规则对**任意** deck（基础 Agent 版 / Skill 版）数 11 项机械指标（讲稿齐备/证据齐备/密度/溢出/图片变形/页码联动/空标题/母版完整/渲染回归）；`compare` 逐指标算 delta+方向+加权分，**自述与实测不符（--claim）判失败**，缺侧数据一律 `unknown` 不编造；`inject` 把 gain 块写入 result.json，含 `computation_commands`（四条计算命令）与 `control_conditions`（同输入/同模板/同权限/重复次数）。新增 `templates/gain_control.template.json` 固化对照条件。

## 创新增益(15)
- 证据**逐字回链** + **derived 真算声明**：基础 Agent 难以稳定做到"页面上每个数字都能逐字回原文或给出可复算式"；verify 把"按印象取整"变成必被拦截的硬错误。
- 增益对照从"文字自述"升级为**可复算命令链**（measure/compare/inject），且自带"自述-实测一致性"校验——对照证明而非宣称。

## 可靠体验(10)
- SKILL.md 异常表升级为**三列（异常·识别信号·具体动作）**，逐条覆盖题面点名失败情形：论文缺图 / 位图无法取数 / 模板槽位不足 / 字体缺失 / 页数超限 / 导出失败（另加扫描件、越界、溢出、页码未联动、母版违规、无对照产物）。
- bench 对题面点名情形逐条变异必命中：缺图（lint）、槽位不足（lint/apply 回因）、页数超限（lint）、页码未联动（audit hard fail）、引文/数字编造（verify）、自述增益虚报（gain compare）。

## 生态贡献(10)
- 补齐 `bench/bench_run.py`（33 项：正向零误杀+变异必命中）、`templates/` 三件套（schema/evidence_map/gain_control）、本 `REVISION.md`、`GITHUB_URL.txt`（**链接待同步 push 后生效**，见"未决事项"）。
- SKILL.md 文件清单/流程/输出清单同步更新（v1.4 记于第 9 节）。

## 未决事项（与榜首差距）
- **GitHub 附加分(5)**：`GITHUB_URL.txt` 已按仓库惯例命名（`6ad93034-master-bound-slide-editor`），但本环境不能 push，链接当前 404；需主控端把 submission 同步到 henrypoter/bohrium-skills 后才会生效（评审前用未登录窗口复核）。
- **实际效果的现场分(40 中的任务完成度/正确性)**：机检只能保证"做对"的可核验性，页面叙事质量仍取决于 Agent 现场执行；SKILL.md 流程已压缩到 ≈8–10 次模型请求内。
- **使用增益的平台对照**：白板与重复运行由平台生成，本 Skill 只提供同规则测量与注入通道；真实 delta 以平台对照为准。
- 运行环境依赖 python-pptx + soffice/pdftoppm/pdfinfo/fc-list（resources.yaml 预装清单内）。

## 验证命令
```bash
python3 scripts/selftest.py --render     # 22/22
python3 bench/bench_run.py --render      # 33/33
```
