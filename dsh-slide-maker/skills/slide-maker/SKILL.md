---
name: slide-maker
description: 可自我核对的学术演示稿工作台。当需要核对论文转 PPT 的叙事骨架（问题/方法/证据/结论角色页）、单页信息密度、图表公式引用的证据保留（防张冠李戴）、讲解备注质量、多轮迭代版本可比性、模板与版面一致性（版式/字号阶梯/页码/宽高比）时使用。纯标准库引擎 deckkit 对全流程做可复跑的机器判定（每条判定落到页/版本号，引用逐条回查论文），脚本无法处理时给出人工接管路径，绝不编造图表引用、叙事角色或版面度量。
---

# slide-maker —— 可自我核对的学术演示稿工作台

## 0. 什么时候用、什么时候不用

**用**：论文转学术 PPT 后的质量核对、组会/答辩演示稿的结构与版面检查、多轮修改的版本管理核对。

**不用**：替你排版（本工具核对 deck JSON 的结构与约束，不渲染 PPT 文件）、视觉设计（配色美感由人判断，本工具只核对"是否超出色板声明"）。

**核心立场**：演示稿工具的可信度不看页面多漂亮，而看——**叙事骨架完整吗、单页塞得下吗、图表引用张冠李戴了吗、改坏了能回退吗、整册版面一致吗**。一切 `measured` 来自对真实文件的重算，没有实测写 `unchecked`，**绝不编造**。

## 1. 能力地图（D1–D3 + 交付总闸）

| 能力 | 你要回答的问题 | 用哪条命令 |
|-|-|-|
| D1 叙事与结构 | 问题/方法/证据/结论页齐吗？单页密度超了吗？ | `deckkit.py storyline` / `density` |
| D2 证据与编辑 | 图表引用在论文里真实存在吗？备注是复述页面吗？改动能回退吗？ | `figref` / `notes` / `iterate` |
| D3 模板与版面 | 版式/字号/标题长度合模板吗？页码连续吗？图变形了吗？ | `template` / `batch` / `figfit` |
| 交付总闸 | 五要点齐了吗？哈希真实吗？ | `audit` / `gain` |

退出码：`0`=通过 / `1`=命中违例 / `2`=用法或环境错误。**stdout 恒为单个 JSON 信封**。

## 2. 工作流（AI 生成、引擎核对）

1. **AI 先做**（你）：从论文生成演示稿 deck JSON（`spec --name deck` 打印模板），多轮修改记录 versions JSON。
2. **引擎核对**（可复跑）：按 §3 序列跑引擎。
3. **读报告做判断**（你）：`violations` 是证据，`unchecked` 是诚实空白（配色/位置等主观项），`next_actions` 是接管指引。
4. **失败接管**（你）：退出 2 或大面积 `unchecked` 时人工完成，在交付 `limits[]` 诚实记录。

## 3. 三类任务的命令序列

### 3.1 论文转 PPT 核对
```bash
python3 deckkit.py selftest
python3 deckkit.py storyline --deck deck.json --paper paper.txt --out storyline_report.json
python3 deckkit.py density --deck deck.json --out density_report.json
python3 deckkit.py figref --deck deck.json --paper paper.txt --out figref_report.json
python3 deckkit.py notes --deck deck.json --out notes_report.json
```

### 3.2 迭代管理
```bash
python3 deckkit.py iterate --versions versions.json --out iterate_report.json
```

### 3.3 模板与版面核对
```bash
python3 deckkit.py template --deck deck.json --theme theme.json --out template_report.json
python3 deckkit.py batch --deck deck.json --out batch_report.json
python3 deckkit.py figfit --deck deck.json --out figfit_report.json
```

### 3.4 交付前最后一道闸
```bash
python3 deckkit.py audit --result result.json
python3 deckkit.py gain --baseline baseline.json --skill result.json
```

## 4. 判据 → 机检映射（简表）

| 演示稿要求 | 拦截码 | 命令 |
|-|-|-|
| 问题/方法/证据/结论角色页缺失 | `ROLE_MISSING` | storyline |
| 结论页无主张标记 | `MAIN_UNMARKED` | storyline |
| 单页要点/字数超限、层级过深 | `DENSITY_OVERLOAD` / `WORD_OVERFLOW` / `LEVEL_TOO_DEEP` | density |
| 图表引用编号在论文中不存在 | `REF_NOT_IN_PAPER` | figref |
| 重绘无依据/同图跨页图注不一致 | `REDRAW_NO_BASIS` / `CAPTION_INCONSISTENT` | figref |
| 备注缺失/备注复述页面文字 | `NOTES_MISSING` / `NOTES_DUPLICATE_SLIDE` | notes |
| 改动无记录/版本乱序/回退断链 | `CHANGELOG_MISSING` / `VERSION_ORDER_BROKEN` / `ROLLBACK_BROKEN` | iterate |
| 未知版式/标题超长/字号越阶梯 | `LAYOUT_UNKNOWN` / `PLACEHOLDER_OVERFLOW` / `FONT_SIZE_OUT_OF_SCALE` | template |
| 页码缺号重号/同类页字号不一 | `PAGE_NUMBER_GAP` / `PAGE_NUMBER_DUP` / `FONT_INCONSISTENT` | batch |
| 图宽高比变形/引用未声明图号 | `ASPECT_DISTORTED` / `FIG_NUM_MISMATCH` | figfit |
| 五要点缺 evidence / 哈希造假 | `FIVE_POINT_NO_EVIDENCE` / `ARTIFACT_HASH_MISMATCH` | audit |

## 5. 异常处置（脚本失败 ≠ 任务失败）

| 识别信号 | 原因 | 你的动作 | 交付状态 |
|-|-|-|
| 退出码 2 + `INPUT_NOT_FOUND`/`JSON_INVALID` | 材料缺失或格式错 | 补齐后重跑 | fail |
| `unchecked` 项（配色/标题位置/页脚/单位） | 主观或缺数据 | 人工目检，在 limits 记录 | partial |
| `REF_NOT_IN_PAPER` | 引用编号不存在 | 回论文核对真实编号，或删除引用 | fail |
| `DIMENSION_INVALID` | 图尺寸数据非法 | 修正 deck JSON 后重跑 | fail |

原则：**部分诚实交付 > 编造通过**。

## 6. 输入边界

- deck/theme/versions 为 JSON（`spec --name deck|theme|versions|result` 打印模板）；paper 为纯文本。
- 引擎核对的是演示稿的**结构化表示**（deck JSON），不直接解析 .pptx 二进制——先用 AI 把 PPT 落成 deck JSON。
- 密度阈值：`--max-bullets`（默认 7）/`--max-words`（默认 120）可调。
- 配色/标题位置/页脚一致性为 unchecked 级（主观项），字号阶梯/页码/宽高比为硬判定。
- 严禁：编造图表引用编号、叙事角色、版本记录。

## 7. 引擎自检与目录

```bash
python3 deckkit.py selftest    # 4 项冒烟：stat 内核 + 两模块集成已知值
python3 deckkit.py --list      # 全部 12 个命令
python3 deckkit.py spec --name deck|theme|versions|result
```

- `scripts/deckkit.py`：CLI 入口。
- `scripts/lib/`：`envelope`/`stat`（复用）+ `contentkit`/`layoutkit`/`deliver`。
- `templates/*.json`：四套规格模板。
- `examples/`：脱敏样例与最小跑通步骤。
- `bench/bench_run.py`：正向零误杀 + 变异必命中回归。
