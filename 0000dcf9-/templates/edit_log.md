# 修改记录（模板：每轮一节，标题必须含 round-<n>）

案例：<case_id> ｜ 原图：v0（SHA-256 <实算值>）

## round-1

- 底图：v0（SHA-256 <实算值>）→ 产物：v1.png（SHA-256 <实算值>）
- 修改指令（逐字引自 case.json）："<directive_quote>"
- 编辑类型 / 区域：<color|material|shape|replace> / [x, y, w, h]
- 保护范围（逐字）："<protection_quote>"
- 修改前后对照：底图该对象为 <原状态描述>，修改后为 <新状态描述>；编辑框外内容未改动。
- 机检结果：`diff` ok=<true|false>，框内变化像素 <n>/<面积>，框外漂移像素 <n>，目标色均值 <#RRGGBB>（颜色类）
- 失败与重试：<无 | 第 k 次失败错误码与处置>
- 继承声明：本轮基于 <base_version>，保留此前全部已确认修改（`chain` 核验通过）

## round-2

（同上结构；连续轮次依此续写，每轮底图必须是案例指定版本的真实文件）
