# sci-writing：可自我核对的学术写作工作台

DSH（deepseek-harness）插件产品文档 · v1.0 · 2026-12-09

---

## 1. 问题定义

### 1.1 用户痛点

AI 辅助学术写作的最大风险不是"写得不好"，而是"改坏了不知道"：润色后数字被改、否定被吞、强度被拔高、引用被错配、功能句被当冗余删掉——这些损伤流畅的文本反而更难发现。一条典型的写作核对工作包含四类任务：

- **保真与事实核对**：改写前后数字/否定/强度/引用不漂移，事实有来源，锁定段不擅动。
- **语境判别与冗余表达**：AI 特征是否构成编辑问题，多重设防在哪，必要限定被保护。
- **LaTeX 工程**：源文件静态核对、编译错误诊断、宏包一致性。
- **术语库**：中英术语全文统一、条目带证据。

作者最终要对**每一个字负责**——而错误往往不是写得错，而是"改完后没人核对改动了什么"。

### 1.2 现有工具的风险

| 风险 | 表现 | 已有证据 |
|-|-|-|
| 改写不保真 | AI 润色改数字、吞否定、拔强度 | writing q3 判据：事实与技术含义保真 30 分、证据与论断保真 25 分 |
| 误伤功能句 | 把必要限定/阴性结果声明当冗余删 | q5/q6/q7 判据明确"准确稿可保持；必要科学限定、阴性结果、忠实翻译不自动算多余设防" |
| 越权改动 | 授权范围外的文本被擅动 | q7 判据"实质违背忠实/锁定范围，当次 R 封顶 40" |
| 判定指不到原文 | AI 说"这句冗余"但说不清在哪、为什么 | q4 判据"语境功能与依据"占 25 分 |

结论：写作工具的"能改"已经够用，**缺的是改完后的机器核对**。

### 1.3 设计命题

> 把"改写有没有改坏"从事后人工抽查变成可复跑的机器判定：数字/否定/强度/引用漂移必拦、功能句误伤必拦、锁定段擅动必拦、每条判定指到原文行号。

---

## 2. 竞品分析

### 2.1 格局

| 产品 | 定位 | 优势 | 未覆盖 |
|-|-|-|
| **Writefull** | 学术语言润色 | 学术语料训练、期刊句式 [Writefull vs Grammarly](https://blog.writefull.com/writefull-versus-grammarly-whats-the-difference/) | 只改语言，不核对改写后事实是否保真 |
| **Grammarly** | 通用语法检查 | 覆盖面广、易用 | 非学术专用；不核数字/引用/否定漂移 |
| **ChkTeX / lacheck** | LaTeX 静态检查 | 老牌 lint [ChkTeX 手册](https://www.nongnu.org/chktex/ChkTeX.pdf) | 只查源文件模式，不做编译日志诊断、不修宏包一致性 |
| **Overleaf** | 协作编译平台 | 实时编译 | 报错只给日志，不定位首个真实错误、不给修复计划 |
| **GPT/Claude 直接改写** | 通用 AI | 改写质量高 | 改动无审计轨迹；越权改动无拦截；判定不可复跑 |

### 2.2 差异化定位

竞品分两类：一类**能改但不核对**（Writefull/GPT），一类**能查局部但不串联**（ChkTeX 只 lint、Overleaf 只编译）。本产品在**核对端**做全流程：

1. **保真比对真算**：数字多重集（单位换算豁免）、否定词表、强度词表、引用多重集逐句对齐——不是"看起来像"，是真比对。
2. **误伤保护内置**：必要科学限定、阴性结果声明、忠实翻译、授权保留文本四类保护项命中即豁免，宁可 unchecked 不拦。
3. **锁定范围核对**：locked_segments 逐字回查 + difflib 授权范围比对，越权改动直接拦。
4. **首个真实错误定位**：编译日志解析跳过级联错误，定位到首错并生成修复计划。
5. **纯标准库、离线**：稿件不出本机，无 API key。

---

## 3. 需求来源与覆盖

需求取自 12 月赛 writing 赛道 8 道题的判据（q1 学术写作、q2 LaTeX、q3 保真改写、q4 语境判别、q5/q6 冗余表达、q7 边界识别、q8 术语库），合并去重为 4 类能力。完整映射见 [REQUIREMENTS.md](REQUIREMENTS.md)。

| 能力 | 判据来源 | 对应命令 |
|-|-|-|
| W1 保真与事实 | q1 事实/引用来源、q3 保真、q5/q6/q7 引文回查、q7 锁定范围 | `claims` / `citeaudit` / `fidelity` / `quote` / `scope` / `structure` |
| W2 语境判别与冗余 | q4 语境判别、q5/q6 冗余表达、q4/q7 编辑边界 | `context` / `defense` / `boundary` |
| W3 LaTeX 工程 | q2 源核对/编译诊断/宏包一致性 | `texlint` / `texdiag` / `texenv` |
| W4 术语库 | q8 中英术语一致性 | `terms` |
| 横切 | 五要点 / 增益 / 模板 / 自检 | `audit` / `gain` / `spec` / `selftest` |

---

## 4. 架构

```
dsh-sci-writing/
├── package.json                  # DSH bundle manifest
├── cordis.patch.yml              # 两行插件（Skill 行 + writekit 工具行，互相解耦）
├── index.js                      # Skill 注册（bundled provider 模式）
├── tool.js                       # writekit 工具注册（defineTool）
├── skills/sci-writing/
│   ├── SKILL.md                  # 工作台主体：流程 + 判据映射 + 异常处置
│   ├── scripts/writekit.py       # 统一 CLI 引擎（17 命令，纯标准库）
│   ├── scripts/lib/*.py          # envelope/stat（复用）+ fidelitykit/stylekit/texkit/deliver
│   ├── templates/*.json          # facts/candidates/edits/termlib/result 五套模板
│   ├── examples/*.md             # 脱敏样例与最小跑通步骤
│   └── bench/bench_run.py        # 正向零误杀 + 变异必命中回归（55 项）
├── docs/PRODUCT-DOC.md           # 本文
├── docs/REQUIREMENTS.md          # 8 题判据 → 命令映射
├── docs/ENGINE-CONTRACT.md       # 引擎接口契约
├── samples/                      # 脱敏样例输入（催化剂论文改写案例）
└── artifacts/                    # 用插件真实跑出的产物
```

### 4.1 DSH 集成方式

1. **Skill 发现**（主路径）：`index.js` 按官方 `dsh-skill-badge` 模式注册 bundled Skill `sci-writing`。
2. **工具注册**（增强路径）：`tool.js` 通过 `ctx.tools.register(defineTool(...))` 把 `writekit` 暴露为模型可直接调用的工具。
3. **双行解耦**：`cordis.patch.yml` 中两行独立，宿主缺 tools 服务时 Skill 仍生效。

### 4.2 分发形态

- 本地安装：`dsh plugin --profile <name> add ./dsh-sci-writing`；`engines.dsh` 声明 `>=0.2.0 <0.3.0`。
- 纯 JS 入口 + Python 脚本，**无构建步骤**，本地目录/npm/tarball 三种方式都免 pnpm 构建授权。

---

## 5. 关键设计决策

| 决策 | 理由 |
|-|-|
| AI 改写、引擎核对的分工 | 改写是 AI 主场；核对必须可复跑——"AI 优先、脚本辅助" |
| 保真只拦语义变化，不拦表达改善 | 润色的合法目标是改善表达；拦的是数字/否定/强度/引用 |
| 四类保护项命中即豁免 | 判据明确"必要限定/阴性结果/忠实翻译/授权保留不自动算多余" |
| 单位换算豁免（1000mL→1L） | 合法改写形式，误拦会破坏可用性 |
| texdiag 只解析日志不调编译器 | 纯标准库铁律；编译由用户在 Overleaf/本地完成 |
| 启发式命中全部声明"须人工研判" | 语境/冗余判定是候选，不当自动结论（metrics.boundary） |
| 复用同族 envelope/stat | 第六个产品，同一内核族 |

---

## 6. 验收标准

1. `python3 skills/sci-writing/scripts/writekit.py selftest` 退出 0（4 项冒烟 + stat 内核 55 项）。
2. `bench/bench_run.py` 全绿：17 命令 × 正向零误杀 + 变异必命中 + 鲁棒性，零 traceback。
3. 样例闭环：`samples/`（催化剂论文改写案例）→ `artifacts/`（fidelity→quote→scope→claims→citeaudit→structure→context→defense→boundary→texlint→texdiag→texenv→terms→audit→gain 全部真实产物），故意埋的变异必拦、干净改写零误杀、篡改反例必中。
4. DSH 加载：`--dump-config` 出现本 bundle 层；模型可发现 Skill `sci-writing` 并调用工具 `writekit`。
5. 交付 ZIP 含插件文件 + 脱敏样例 + 实际产物 + README（DSH 版本、安装、启动、复测、来源与改进）。
