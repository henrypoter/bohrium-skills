# 标签核对结果（模板）

案例：`<case_id>` ｜ 语言版本：`zh|en|bilingual` ｜ 核对时间：`<ISO8601>`

| 标签 id | 位置 locator | 原图文字（逐字） | 替换文字（逐字） | 来源 source | 语言 | 核对 |
|-|-|-|-|-|-|-|
| L1 | axis.x.title | Concentraction (mg/L) | 浓度 (mg/L)⏎Concentration (mg/L) | glossary.G1.bilingual | 双语 | ✅ 逐字一致 |
| L3 | annotation.right | Presure | Pressure (kPa) | glossary.G3.en | 英文(keep) | ✅ 逐字一致 |

## 排版核对（来自 `graphics_tool.py layout` 实算）

- 标签重叠：0 处；遮挡关键图形：0 处；文字溢出：0 处；最小小号：8pt（≥ min_font_pt 6）
- 修复记录（如有）：`<id: shrink_font 8→6.5 / move_box ...>`

## 非目标图形保护（来自 `graphics_tool.py diff` 实算）

- 非标签区改动像素比例：`<ratio>`（阈值 `<threshold>`）；原图/成品 SHA-256：`<...>` / `<...>`

## 未核对项 unchecked

- `<如实列出：如 PNG 格式不支持、字体渲染未复核等>`
