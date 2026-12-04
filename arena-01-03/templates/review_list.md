# 人工确认清单（review_list.md 模板）

> 生成时机：任何 `uncertain` / `skipped_heading` / 锚点失败 / 术语 miss 段，或异常处置表触发时。
> 规则：清单不清空不交付 `status=success`；每行给出段号、问题、人工接管动作。result.json 的
> `uncertainty[].action` 必须与下表一一对应（validate 机检 uncertainty 无 action 会 FAIL）。

| # | para_id | 页码 | 问题类型 | 识别信号 | 需要人工确认的内容 | 建议动作 |
|-|-|-|-|-|-|-|
| 1 | P00xx | 3 | OCR 乱码 | replacement_char_count>0，段内 3 处 \ufffd | 原词可能是 "perovskite" | 对照 PDF 页面图像核实后回填译文，重跑 anchors |
| 2 | P00xx | 4 | 术语无共识 | terms.json term_consistency miss | "spin-polarized" 译名学科内不统一 | 沿用术语库既有译名或标注 two-option |
| 3 | P00xx | 5 | 公式为图片 | 正文引用 Eq. (5) 但 eq_total 无该编号 | 公式内容不可读 | gap 保留位置，题注照译，不凭记忆补公式 |
| 4 | P00xx | 6 | 引用条目残缺 | cit_total=0 而正文有 [n] | [23] 著录信息不可解析 | 编号原样保留，标「编号保留、著录未核」 |
