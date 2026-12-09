# slide-maker：可自我核对的学术演示稿工作台

DSH（deepseek-harness）插件产品文档 · v1.0 · 2026-12-09

---

## 1. 问题定义

### 1.1 用户痛点

AI 把论文转成 PPT 很快，但交付前的核对全是人工：叙事骨架缺不缺结论页、单页是不是塞了九条要点、Fig. 3 到底是论文里哪张图、备注是不是照抄页面文字、改了三版还能不能回退、整册字号页脚齐不齐。一条典型的演示稿工作包含三类任务：

- **叙事与结构**：主线骨架、单页信息分层与密度。
- **证据与编辑**：图表公式引用的证据保留、讲解备注、多轮版本管理。
- **模板与版面**：模板约束、批量一致性、图表适配。

报告人最终要对**每一页的内容负责**——而错误往往不是做得难看，而是"引用了不存在的图号、结论页没有主张、改坏了退不回去"。

### 1.2 现有工具的风险

| 风险 | 表现 | 已有证据 |
|-|-|-|
| 引用张冠李戴 | AI 生成的页引用了论文里不存在的图表编号 | q1 判据"为每页定位论文中的图、表、公式或数据来源……防止张冠李戴" |
| 单页信息过载 | AI 把整段塞进一页 | q1 判据"控制单页信息密度" |
| 备注等于复读 | 讲解备注照抄页面文字 | q1 判据"生成与页面对应但不重复页面文字的讲解备注" |
| 改坏不可回退 | 多轮修改无记录 | q2 判据"记录每轮改了什么、为什么改、改坏后如何回退" |
| 版面整册不一 | 页码跳号、字号漂移、图被拉变形 | q3 判据"批量一致性""等比缩放" |

结论：演示稿工具的"能生成"已经够用，**缺的是生成后的机器核对**。

### 1.3 设计命题

> 把"这份演示稿能不能讲"从人工翻页检查变成可复跑的机器判定：叙事角色齐全、密度受控、每条图表引用回查论文存在、版本改动有记录可回退、版面约束整册一致。

---

## 2. 竞品分析

### 2.1 格局

| 产品 | 定位 | 优势 | 未覆盖 |
|-|-|-|
| **SlidesPilot / 同类 AI 转 PPT** | 论文转演示稿 | 一键生成、快速 [SlidesPilot](https://www.slidespilot.com/features/research-papers-to-ppt) | 云端闭源；不核对引用是否真实存在；不核密度与版面约束 |
| **Gamma / Beautiful.ai / Tome** | AI 演示设计 | 视觉质量好 [AI 演示工具横评](https://www.digitalocean.com/resources/articles/ai-presentation-maker) | 面向商业演示；无学术证据保留概念；无版本回退核对 |
| **PowerPoint / Keynote 原生** | 手工编辑 | 功能全 | 核对全靠人；无机器判定 |

### 2.2 差异化定位

竞品全部**能生成但不核对**。本产品在**核对端**：

1. **引用必回查**：每条 Fig./Table/公式编号在论文文本中逐字回查，不存在的编号直接拦。
2. **密度硬上限**：单页要点数/字数/层级超阈值即违例，阈值可调并声明。
3. **备注查重**：备注与页面文字相似度超阈值即拦——复述页面不是备注。
4. **版本可回退**：每轮 changelog + 回退链完整性机检。
5. **纯标准库、离线**：论文与演示稿不出本机。

---

## 3. 需求来源与覆盖

需求取自 12 月赛 slides 赛道 3 道题的判据（q1 论文转 PPT、q2 生成与编辑、q3 模板与格式适配），合并为 3 类能力。完整映射见 [REQUIREMENTS.md](REQUIREMENTS.md)。

| 能力 | 判据来源 | 对应命令 |
|-|-|-|
| D1 叙事与结构 | q1 主线提取/页结构与信息分层 | `storyline` / `density` |
| D2 证据与编辑 | q1 图表引用/讲解备注、q2 演示稿迭代 | `figref` / `notes` / `iterate` |
| D3 模板与版面 | q2/q3 模板约束/批量一致性/图表适配 | `template` / `batch` / `figfit` |
| 横切 | 五要点 / 增益 / 模板 / 自检 | `audit` / `gain` / `spec` / `selftest` |

---

## 4. 架构

```
dsh-slide-maker/
├── package.json / cordis.patch.yml / index.js / tool.js   # DSH bundle
├── skills/slide-maker/
│   ├── SKILL.md                  # 工作台主体
│   ├── scripts/deckkit.py        # 统一 CLI 引擎（12 命令，纯标准库）
│   ├── scripts/lib/*.py          # envelope/stat（复用）+ contentkit/layoutkit/deliver
│   ├── templates/*.json          # deck/theme/versions/result 四套模板
│   ├── examples/*.md             # 脱敏样例与最小跑通步骤
│   └── bench/bench_run.py        # 正向零误杀 + 变异必命中回归（46 项）
├── docs/PRODUCT-DOC.md / REQUIREMENTS.md / ENGINE-CONTRACT.md
├── samples/                      # 脱敏样例输入（光催化制氢论文转 8 页答辩 PPT 案例）
└── artifacts/                    # 用插件真实跑出的产物
```

DSH 集成与分发形态同产品族（bundled Skill + defineTool 双行解耦；无构建步骤）。

---

## 5. 关键设计决策

| 决策 | 理由 |
|-|-|
| AI 生成、引擎核对 | 写页面/备注/版式是 AI 主场；核对结构、证据与一致性必须可复跑 |
| 核对 deck JSON 而非 .pptx | 纯标准库铁律；PPT 落成结构化 JSON 后核对，渲染交给 PowerPoint |
| 主观项降级为 unchecked | 配色/标题位置/页脚一致性是辅助信号，不硬拦 |
| 密度阈值参数化 | --max-bullets/--max-words 可调，答辩与海报场景阈值不同 |
| 复用同族 envelope/stat | 第九个产品，同一内核族 |

---

## 6. 验收标准

1. `deckkit.py selftest` 退出 0（4 项冒烟 + stat 内核 55 项）。
2. `bench/bench_run.py` 全绿：12 命令 × 正向零误杀 + 变异必命中 + 鲁棒性，零 traceback。
3. 样例闭环：`samples/`（光催化制氢论文转 PPT 案例）→ `artifacts/`（变异版 exit 1 + 干净版 exit 0 对照），audit 0 违例、篡改反例必中。
4. DSH 加载：`--dump-config` 出现本 bundle 层；模型可发现 Skill `slide-maker` 并调用工具 `deckkit`。
5. 交付 ZIP 含插件文件 + 脱敏样例 + 实际产物 + README。
