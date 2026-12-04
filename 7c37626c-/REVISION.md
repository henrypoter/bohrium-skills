# 修订说明（对齐评分细则）

- 实际效果(40)：新增 `read_tool.py support_check --text`——把每条证据引文在原文做逐字匹配，**不在原文的（误报）直接揪出**，对应「转述的论文结论是否准确」「证据能否复核」。支持度强制分档（full/partial/none/unknown）。
- 使用增益(25)：`gain` 对照答案支持度准确率。
- 创新增益(15)：证据逐字回链、支持度分档、材料未报告判 unknown。
- 可靠体验(10)：5 行异常表（未报告/证据冲突/扫描件差/多文档矛盾/超材料）。
- 生态贡献(10)：`templates/support_rubric.md` 支持度判定锚点。

## 2026-11-25 回退纯第三期（阶段B）
第四期 v3 追加复核机制在复用题上经出分证实为负收益（9 题出分全部≤第三期 best）。
回退为纯第三期 SKILL（已含 fit_check/verify/check_pathway/plan_check 等完整机检），仅保留 GITHUB_URL.txt 拿加分，不再叠加 v2/v3。

## 2026-11-25 重做（非最优复用题，逐个突破2）
本题非最优（65.67 vs wo83，差17.3）。自评缺口为可靠体验（图像模糊/公式截断/符号歧义/权限不足）+ 版本记录，补异常处置表与 formula_version 版本化字段。

## 2026-12-04 迭代（保留已验证机检，只增补；bench 7/7 → 24/24 全绿）
按评分维度逐项补机检，不推翻既有方案：
- 实际效果(40)：「判断做对」三条件全部机检化——新增 `read_tool.py symbol_check`（变量表 origin 三分类纪律：explicit 必有 sources、inferred 必写 basis、unknown 禁止常识补写）与 `read_tool.py deriv_check`（每步 operation/assumptions 齐全、depends_on 悬空引用必抓、evidence 空须说明）；`run_case.py` 端到端闭环纳入 bench（正向骨架可解析+无公式表示变异诚实降级 insufficient_evidence）。
- 使用增益(25)：新增 `read_tool.py gain_check`——gain 字段须含 same_input/same_budget 标识、baseline 与 skill 同名数值指标、可复跑的计算命令；空 gain/非数值指标/缺命令均判失败。
- 创新增益(15)：题面五个突破方向逐一点名到纯标准库命令（formula_parse / symbol_check / deriv_check / verify num+dim / support_check+gain_check+formula_version）。
- 可靠体验(10)：异常处置表扩为 8 行，逐条补「识别信号+具体动作」，覆盖题面点名的图像模糊/公式截断/符号严重歧义/单位缺失/代入无解/权限不足，另含无公式表示与材料冲突；「代入无解」由 verify.py num 变异用例机检（sqrt 负数记 error、match=false、退出码 0 不阻断）。
- 生态贡献(10)：新增 `templates/symbol_table_template.json`（变量表/推导步骤/gain 字段模板）。
- 工程修正：`run_case.py` 自动写入 `formula_version`（源 XML sha256 前16位+公式数）与 gain 骨架字段，兑现 SKILL.md 已声明但未实现的版本化承诺。
- bench：7 → 24 项，全绿（正向零误杀+变异必命中）。
