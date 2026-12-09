# deckkit 引擎接口契约（v1.0）

产品：`slide-maker` —— 可自我核对的学术演示稿工作台（DSH 插件）。
引擎：`skills/slide-maker/scripts/deckkit.py`，**纯 Python 3 标准库**，零第三方依赖、零网络。

## 全局铁律（沿用同族契约）

1. **绝不 traceback**；stdout 恒为单个 JSON 信封；退出码 0/1/2。
2. **诚实降级**：无法核对写 `unchecked[]`；**绝不编造图表引用、叙事角色或版面度量**。
3. **证据保留**：每页对论文图/表/公式/数据的引用必须保留编号、单位、图注与来源位置，防止张冠李戴（q1/q2 判据核心）。
4. **版本可比对**：多轮修改记录改了什么、为什么、如何回退（q2 判据）。
5. **AI 生成、引擎核对**：页面内容/备注/版式由 AI 生成，引擎核对结构、密度、证据与一致性。

## 统一返回信封
`{tool:"deckkit", command, version, status, summary, metrics, violations[], unchecked[], next_actions[], artifacts[], sha256}`

## 需求 → 命令映射（3 道 slides 赛题判据）

| 赛题判据 | 产品能力 | 命令 |
|-|-|-|
| q1 论文主线提取：问题/做法/证据/结论叙事骨架，区分主结论与支撑细节 | D1 叙事与结构 | `storyline` |
| q1 页结构与信息分层：单页主张明确、要点数量与层级受控、信息密度 | D1 | `density` |
| q1/q2 图表引用与证据保留：编号/单位/图注/来源位置，防张冠李戴 | D2 证据与编辑 | `figref` |
| q1 讲解备注：与页面对应但不重复页面文字、过渡与补充证据 | D2 | `notes` |
| q2 演示稿迭代：版本可比对、改动记录、可回退 | D2 | `iterate` |
| q2/q3 模板约束：版式/占位符/字号层级/配色/页脚规则 | D3 模板与版面 | `template` |
| q3 批量一致性：页脚/页码/标题位置/字号阶梯整册统一、完整性校验 | D3 | `batch` |
| q3 图表适配：等比缩放声明、编号与正文引用统一 | D3 | `figfit` |
| 横切：交付契约+哈希+状态诚实 / 增益 / 模板 / 自检 | 横切 | `audit` / `gain` / `spec` / `selftest` |

## 子命令清单（12 个）

### D1 叙事与结构
- `storyline --deck deck.json --paper src.txt --out report.json`：叙事骨架核对——必备角色页齐全（problem/method/evidence/conclusion → ROLE_MISSING）；每页声明的叙事角色合法（ROLE_INVALID）；主结论页与支撑细节页区分（main_vs_support 标记缺失 → MAIN_UNMARKED）；页序逻辑（结论不在证据前 → ORDER_ANOMALY，unchecked 级）。
- `density --deck deck.json --out report.json`：信息密度核对——单页要点数超上限（bullets > 声明阈值，默认 7 → DENSITY_OVERLOAD）；单页字数超上限（WORD_OVERFLOW）；层级超 2 级（LEVEL_TOO_DEEP）；每页有明确主张（title/claim 非空 → CLAIM_MISSING）。

### D2 证据与编辑
- `figref --deck deck.json --paper src.txt --out report.json`：图表引用核对——每页引用的图/表/公式编号在论文中存在（REF_NOT_IN_PAPER）；引用带来源位置（页/节 → REF_NO_LOCATOR）；引用带单位/图注关键要素（UNIT_DROPPED/CAPTION_DROPPED，unchecked 级）；重绘声明（redrawn: true 须给 basis → REDRAW_NO_BASIS）。
- `notes --deck deck.json --out report.json`：讲解备注核对——每页有备注（NOTES_MISSING）；备注不与页面文字重复（相似度 > 阈值 → NOTES_DUPLICATE_SLIDE）；过渡声明（transition 字段，末页豁免 → TRANSITION_MISSING）。
- `iterate --versions versions.json --out report.json`：版本核对——每轮有 changelog（what/why → CHANGELOG_MISSING）；版本号单调（VERSION_ORDER_BROKEN）；回退路径（rollback_to 指向存在版本 → ROLLBACK_BROKEN）；版本间 diff 摘要非空（DIFF_MISSING，unchecked 级）。

### D3 模板与版面
- `template --deck deck.json --theme theme.json --out report.json`：模板约束核对——页面使用主题声明的版式（LAYOUT_UNKNOWN）；占位符内容超长（标题 > 主题声明 max_chars → PLACEHOLDER_OVERFLOW）；字号层级在主题声明阶梯内（FONT_SIZE_OUT_OF_SCALE）；配色引用主题色板（COLOR_NOT_IN_PALETTE，unchecked 级）；页脚规则（footer 存在性 → FOOTER_MISSING，unchecked 级）。
- `batch --deck deck.json --out report.json`：批量一致性核对——页码连续（PAGE_NUMBER_GAP）；标题位置一致（title_y 方差超阈值 → TITLE_POS_DRIFT，unchecked 级）；同类页字号一致（FONT_INCONSISTENT）；页脚/留白一致（FOOTER_INCONSISTENT，unchecked 级）。
- `figfit --deck deck.json --out report.json`：图表适配核对——图表缩放声明等比（aspect_lock: true 缺失且宽高比变化 > 5% → ASPECT_DISTORTED）；图表编号与正文引用统一（FIG_NUM_MISMATCH）。

### 横切
- `audit --result result.json`：五要点（叙事骨架完整/密度受控/证据保留/版本可比/版面一致 + 契约 + 哈希 + 状态诚实）。
- `gain` / `spec` / `selftest`：同族。

## 共享内核
| 模块 | 内容 | 来源 |
|-|-|-|
| `envelope`/`stat` | 信封/统计 | 复用产品族 |
| `contentkit` | storyline/density/figref/notes/iterate | dec-slides-q1 paper2slides.py + q2 deck_tool.py/evidence_tool.py |
| `layoutkit` | template/batch/figfit | dec-slides-q2 deck_tool.py + q3 判据 |
| `deliver` | audit/gain/spec/selftest | 产品族框架改写 |
