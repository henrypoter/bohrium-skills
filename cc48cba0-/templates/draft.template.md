# 科研写作核对模板（draft 子命令）

正文中凡引用比较表数值，使用标记 `[@条目ID: 引用值]`；只标注出处不引值时用 `[@条目ID]`。

示例：

> Our model reaches 78.9 % accuracy [@c1: 78.9], while the baseline reports 87.3 % [@c2: 87.3].

核对命令：

```bash
python3 scripts/cite_tool.py draft draft.md compare_table.json
```

机检规则：
- `claimed_value` 与条目 `value` 按 Decimal 数值相等判断（78.9 与 78.90 视为相等）；
- 条目带单位时，正文该行必须出现单位（防止漏写 % / mg/L）；
- 输出 `backcheck` 逐条给出 文件:行 + 小节 + 表格字段 + 逐字引文，写作时直接返回原处核对。
