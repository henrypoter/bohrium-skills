# 生图/修图模型提示词模板

把 `correction_plan.json`（已过 `verify`）逐条填入下述模板后调用图像编辑模型。
花括号字段原样替换，替换文字**逐字**来自对照表，不得改写、增删或翻译。

---

你是一名科研图稿修图师。请编辑附图，只做以下文字标签替换，其余一切保持原样。

【硬性要求】
1. 只修改下面列出的标签文字；图的曲线、坐标轴、刻度、颜色、箭头与其指示关系、图例符号和背景必须逐像素保持原样。
2. 替换文字逐字使用给定内容，不得改写、翻译、增删任何字符（含单位、上下标、希腊字母）。
3. 输出语言版本：`<zh|en|bilingual>`；双语标签中文在上、英文在下分两行。
4. 字体：`<font_requirements.family>`；字号不小于 `<min_pt>`pt；同角色标签字号一致。
5. 标签必须完整放入原标签区域附近，不得重叠，不得遮挡曲线与坐标轴。

【替换清单】
- 标签 `<id>`（位置 `<locator>`，原文字“`<original_text>`”）替换为：“`<replacement_text>`”
- …（逐条列出，keep_language=en 的标签注明“保持英文”）

【交付】
输出与原图同尺寸（`<width>×<height>`）的 PNG，只包含上述修改。

---

生成后必须跑 `graphics_tool.py diff original.png edited.png --mask correction_spec.json`；
出现 `NON_TARGET_MODIFIED` 或 `SIZE_MISMATCH` 时把对应网格定位反馈进提示词重试。
