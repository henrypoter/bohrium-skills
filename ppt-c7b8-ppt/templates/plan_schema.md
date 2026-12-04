# plan.json 模式（页级计划 + 证据映射 + 叙事弧）

```json
{
  "meta": {"title": "论文题目", "authors": "作者", "audience": "听众",
           "minutes": 15, "max_slides": 15, "language": "zh"},
  "storyline": {"problem": "...", "method": "...", "key_results": "...", "limits": "..."},
  "slides": [
    {"kind": "title|content", "title": "本页主张（≤32字，结论式而非栏目式）",
     "bullets": ["短语要点，每条≤60字，数值/单位/编号逐字搬运"],
     "notes": "讲稿备注：过渡句/强调点/被问到时的补充证据，不复述 bullets",
     "evidence": [{"type": "figure|table|section|page", "ref": "Fig.2",
                   "note": "图注要点/单位/实验条件",
                   "source": "Sec.4.2 原文短句：数值来源定位"}]}
  ]
}
```

## 字段规则
- `kind=title` 仅首页；其余均为 content，一页一个主张。
- 叙事弧（学术演讲结构模板）：1 标题 → 2 背景 → 3 问题/缺口 → 4–5 方法 → 6–9 结果（每主结论一页）→ 10 讨论/限制 → 11 结论。按 max_slides 等比压缩；结果页优先保留。
- `evidence` 每页至少 1 条；`ref` 必须是论文中真实存在的编号（Fig.3 / Table 1 / Sec.4.2 / p.7），禁止虚构；示意图不得标注为实验数据。
- `source`（v2 新增，建议必填）：章节号 + 原文短句，构建时与 ref/note 一并写入讲稿备注的 `[页级证据映射]` 段，并导出到 evidence_map.json，支持答辩复核溯源。
- 密度约束（脚本强制校验，超限进 warnings）：标题≤32字，每页≤6条要点，每条≤60字，单页总计≤320字。
- 备注与页面文字分离：页面写"是什么"，备注写"怎么讲"；脚本自动附加证据映射，无需在 notes 里重复出处。
- 页数超 max_slides 时，脚本自动把超出页转"[附录]"页并记 warnings。

## 提交前机检（v3，纯标准库）
- `python3 scripts/paper2slides.py lint plan.json --text 论文.txt`：storyline 四要素齐全；页序沿叙事弧不倒退；备注不复述页面（bigram 重叠率≤0.6）；每页 evidence 的 ref/source 齐全；给原文时 source 短句逐字命中、ref 编号真实存在、页面数值逐字可回溯。exit 1 按报告修正后再 build。
- `python3 scripts/paper2slides.py gain result.json [--baseline 基线.json]`：提取质量指标回写 result.json[gain]，与基线比差。

## 脚本自动附加的校验（v2）
- 母版/版式/theme 白名单 XML diff 门禁：保存后与模板源包逐字节比对，改动即 `master_guard_violation`。
- 定量溢出：按字体度量估算行高，超限先字号阶梯（正文下限12pt、标题下限18pt），仍溢出则截断并把全文移入备注；渲染后重开 deck 再做利用率≤100% 审计。
- 渲染回归：soffice→PDF→pdftoppm→PNG；校验 PDF 页数==幻灯片数、逐页 PNG 非空、源文件可重开。
