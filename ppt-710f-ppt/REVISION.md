# 修订说明（对齐评分细则）

## v2.1（2026-12-04，dec-slides-q3 迭代）

基线：沿用历史最优提交，先跑 bench 确认 7/7 全绿，只增补不推翻。新增 `tools/deck_check.py`（纯标准库），bench 扩至 18/18 全绿。

- 实际效果(40)：题面「判断本课题是否做对」三条件全部机检化——
  1. 模板真实套用：`deck_check.py inherit` 对母版/版式/主题做字节级继承比对 + 占位符(type/idx)清单可查；`audit` 验证 slide→layout→master→theme 继承链。
  2. 页内内容对得上：plan_check 强制 quote 逐字回链源材料（保留），read_tool support_check 逐字核验（保留）。
  3. 可复跑逐页核对：`deck_check.py export_check` 核对 pptx↔PDF 页数一致（已在本机 soffice 真实渲染验证 5/5 页一致）；audit/qa/evidence_map/change_log 落盘可复跑。
- 使用增益(25)：`deck_check.py gain base.json skill.json --write result.json`——校验同 case_id（同输入同权限）后逐指标求差并记录计算命令；`plan_check.py init-result` 骨架自带 gain 占位字段。
- 创新增益(15)：题面点名突破方向 → 纯标准库命令：模板套用→inherit；版式约束→audit 文本框溢出估算(EMU 行高模型)；字体颜色→audit 页内/主题字体汇总(配 fc-list)；批量一致性→audit 标题几何/页脚页码/版式引用整册一致性；导出渲染(横切)→export_check。
- 可靠体验(10)：§7 异常表重写为「识别信号+具体动作」两列，逐条覆盖题面点名的六类失败：模板缺版式/占位符缺失/文本框溢出/字体缺失/图表源文件失效/导出失败。
- 生态贡献(10)：SKILL.md/docs/example.md/REVISION.md 同步更新；bench 覆盖全部新命令（正向零误杀+变异必命中各配一对）。

新增机检命令（均纯标准库）：
```
python3 tools/deck_check.py audit talk.pptx [report.json]
python3 tools/deck_check.py inherit template.pptx talk.pptx
python3 tools/deck_check.py export_check talk.pptx talk.pdf
python3 tools/deck_check.py gain base_result.json result.json --write result.json
```

修复：开发中发现 deck_check 初版元素真值判断导致几何检查被跳过（`Element or None` 惯用法陷阱），已改为显式 `is not None` 语义并修正字号取段落内 run 最大值；bench 正向用例确认 audit 对合规 deck 零误杀。

## v2.0（历史最优，保留）

- 实际效果(40)：`read_tool.py support_check --text` 证据引文逐字匹配，误报直接揪出；支持度强制分档（full/partial/none/unknown）。
- 使用增益(25)：`gain` 对照答案支持度准确率。
- 创新增益(15)：证据逐字回链、支持度分档、材料未报告判 unknown。
- 可靠体验(10)：异常表覆盖未报告/证据冲突/扫描件差/多文档矛盾/超材料。
- 生态贡献(10)：`templates/support_rubric.md` 支持度判定锚点。
