# acad-review：可自我核对的学术审查工作台

DSH（deepseek-harness）插件产品文档 · v1.0 · 2026-12-09

---

## 1. 问题定义

### 1.1 用户痛点

学术审查（投稿前自查/同行评审辅助）是科研质量把关的最后一环：引用主张与原文不符、结论超出数据、设计与研究问题不匹配、正文与表格数字矛盾、相关被写成因果——这些问题往往不是"写错"，而是"没核对"。一条典型的审查工作包含三类任务：

- **引用与事实核验**：引用支持四态判定、证据定位、来源可靠性（撤稿/预印本/版本）。
- **方法学审查**：研究设计与问题匹配、变量定义一致、检验与数据结构匹配、数值一致性、样本量效能。
- **论证逻辑审查**：主张抽取、证据支撑、推理链完整性、严重度分级、学术规范。

审查者最终要对**每一条意见负责**——而错误往往不是意见错，而是"意见指不到原文、判定和引文对不上、换人复核得不到同一批结论"。

### 1.2 现有工具的风险

| 风险 | 表现 | 已有证据 |
|-|-|-|
| 意见指不到原文 | AI 评审意见泛泛而谈，无法定位到具体行 | 审查判据明确要求"每条结论是否能指到具体原文位置" |
| 判定与引文语义不符 | 引用主张被原文"部分支持"却当"完整支持" | 引用支持四态判定是判据核心 |
| 严重度一律"重大缺陷" | 分级不与缺陷性质匹配 | q3 判据明确"严重度是否与缺陷性质匹配，而不是一律写成重大缺陷" |
| 复核不可重跑 | AI 评审黑箱，换人复核得到不同结论 | 判据要求"复核人能否按记录独立重跑，得到同一份审查单" |
| 生成式 AI 评审本身有合规争议 | COPE 指南限制用生成式 AI 产出评审报告 | [COPE/相关讨论](https://arxiv.org/html/2608.14625) |

结论：审查工具的"能写意见"已经够用，**缺的是可执行的审查核对**。

### 1.3 设计命题

> 把"审查意见是否成立"从人工抽查变成可复跑的机器判定：每条意见落到原文具体位置、判定与引文语义一致、复核按记录可重跑得到同一批结论。

---

## 2. 竞品分析

### 2.1 格局

| 产品 | 定位 | 优势 | 未覆盖 |
|-|-|-|-|
| **scite.ai** | 引文语境分析 | Smart Citations 标注支持/反对/提及 [scite](https://scite.ai/) | 云端闭源；不核对你自己稿件的引用主张；不给定位串 |
| **SciScore / StatReviewer** | 方法学/统计自动检查 | 覆盖常见统计报告问题 | 商业闭源；不做引用语义判定；不核对来源可靠性 |
| **Penelope.ai** | 期刊合规检查 | 格式/结构/声明齐全性 [Penelope 评析](https://manusights.com/blog/is-penelope-ai-worth-it) | 只查合规不查逻辑；不核数 |
| **Turnitin / iThenticate** | 查重 | 文本相似度 | 不做引用支持、方法学、逻辑审查 |
| **生成式 AI 评审（GPT/Claude）** | 通用评审 | 能写意见 | 意见指不到原文、判定不可复跑、有合规争议 |

### 2.2 差异化定位

竞品分两类：一类**能查局部但不串联**（scite 只引文语境、SciScore 只统计、Penelope 只合规），一类**能写意见但不可核**（生成式 AI）。本产品在**可信端**做全流程：

1. **每条意见落到原文具体位置**：行号/页码/图表条目的定位串可回查，只给章节名直接拦。
2. **判定与引文语义一致**：引用主张四态判定 + 因果词表比对，识别"结论超出引文范围"（OVERCLAIM）。
3. **来源可靠性必查**：撤稿直接拦、预印本标记、预印本 vs 正式版引文一致性比对。
4. **复核可重跑**：复核人按记录独立重跑得到同一批结论（canonical 哈希一致性）。
5. **纯标准库、离线**：无 API key、无网络，稿件不出本机（保密优势）。

---

## 3. 需求来源与覆盖

需求取自 12 月赛 review 赛道 3 道题的判据（q1 引用与事实核验、q2 方法学审查、q3 论证逻辑审查），合并去重为 3 类能力 + 横切。完整映射见 [REQUIREMENTS.md](REQUIREMENTS.md)。

| 能力 | 判据来源 | 对应命令 |
|-|-|-|
| R1 引用与事实核验 | q1 引用支持/证据定位/来源可靠性/版本/数值一致性 | `verify` / `locate` / `provenance` / `align` |
| R2 方法学审查 | q2 设计/变量/统计方法/样本量效能/结果报告 | `preflight` / `statcheck` / `power` |
| R3 论证逻辑审查 | q3 主张抽取/证据支撑/推理链/章节一致/严重度 | `claims` / `logic` / `sevcheck` / `compliance` |
| 横切 | 覆盖/闸门/五要点/增益 | `coverage` / `gate` / `audit` / `gain` |

---

## 4. 架构

```
dsh-acad-review/
├── package.json                  # DSH bundle manifest
├── cordis.patch.yml              # 两行插件（Skill 行 + revkit 工具行，互相解耦）
├── index.js                      # Skill 注册（bundled provider 模式）
├── tool.js                       # revkit 工具注册（defineTool）
├── skills/acad-review/
│   ├── SKILL.md                  # 工作台主体：流程 + 判据映射 + 异常处置
│   ├── scripts/revkit.py         # 统一 CLI 引擎（17 命令，纯标准库）
│   ├── scripts/lib/*.py          # envelope/stat（复用）+ factkit/methodkit/logickit/deliver
│   ├── templates/*.json          # claims/registry/manifest/review/result 五套模板
│   ├── examples/*.md             # 脱敏样例与最小跑通步骤
│   └── bench/bench_run.py        # 正向零误杀 + 变异必命中回归（46 项）
├── docs/PRODUCT-DOC.md           # 本文
├── docs/REQUIREMENTS.md          # 3 题判据 → 命令映射
├── docs/ENGINE-CONTRACT.md       # 引擎接口契约
├── samples/                      # 脱敏样例输入（药物 P 队列研究稿件案例）
└── artifacts/                    # 用插件真实跑出的产物
```

### 4.1 DSH 集成方式

1. **Skill 发现**（主路径）：`index.js` 按官方 `dsh-skill-badge` 模式注册 bundled Skill `acad-review`。
2. **工具注册**（增强路径）：`tool.js` 通过 `ctx.tools.register(defineTool(...))` 把 `revkit` 暴露为模型可直接调用的工具。
3. **双行解耦**：`cordis.patch.yml` 中两行独立，宿主缺 tools 服务时 Skill 仍生效。

### 4.2 分发形态

- 本地安装：`dsh plugin --profile <name> add ./dsh-acad-review`；`engines.dsh` 声明 `>=0.2.0 <0.3.0`。
- 纯 JS 入口 + Python 脚本，**无构建步骤**，本地目录/npm/tarball 三种方式都免 pnpm 构建授权。

---

## 5. 关键设计决策

| 决策 | 理由 |
|-|-|
| 每条意见带 locator 定位到行号/页码/图表条目 | "每条结论指到具体原文位置"是判据硬要求 |
| 引用支持四态判定 + 因果词表比对（OVERCLAIM） | "结论超出引文范围"是引用审查最常见的硬伤 |
| 撤稿必拦 + 预印本标记 + 版本一致性比对 | 来源可靠性是事实核验的核心 |
| 逻辑命中标"候选"并须人工研判 | 推理链判定是启发式，不当自动结论（诚实边界） |
| 复核用 canonical JSON 哈希一致性 | 换人复核必须得到同一批结论 |
| 纯标准库、离线 | 稿件不出本机；竞品全部依赖云端 |
| 复用 dsh-sci-figure 的 envelope/stat | 同一产品族共享内核 |

---

## 6. 验收标准

1. `python3 skills/acad-review/scripts/revkit.py selftest` 退出 0（4 项冒烟 + stat 内核 55 项）。
2. `bench/bench_run.py` 全绿：17 命令 × 正向零误杀 + 变异必命中 + 鲁棒性，零 traceback。
3. 样例闭环：`samples/`（药物 P 队列研究稿件案例）→ `artifacts/`（verify→locate→provenance→align→preflight→statcheck→power→claims→logic→sevcheck→compliance→coverage→gate→audit→gain 全部真实产物），故意埋的变异（OVERCLAIM/撤稿/相关当因果）必拦、篡改反例必中。
4. DSH 加载：`--dump-config` 出现本 bundle 层；模型可发现 Skill `acad-review` 并调用工具 `revkit`。
5. 交付 ZIP 含插件文件 + 脱敏样例 + 实际产物 + README（DSH 版本、安装、启动、复测、来源与改进）。
