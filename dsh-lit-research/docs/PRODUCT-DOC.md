# lit-research：可自我核对的深度研究与文献综述工作台

DSH（deepseek-harness）插件产品文档 · v1.0 · 2026-12-08

---

## 1. 问题定义

### 1.1 用户痛点

深度研究与文献综述是科研产出前最耗时的环节，且错误代价最高。一条典型的研究链路包含五类彼此衔接的任务：

- **深度研究**：把模糊问题拆成可独立检索的子问题，规划检索，综合证据，回答"这个问题现在的证据怎么说"。
- **系统性综述**：按 PRISMA 流程检索、去重、两轮筛选、质量评价、综合——期刊要求全流程可报告、可复算。
- **趋势分析**：年度分布、拐点、主题演化、代表作覆盖、研究空白。
- **选题评估**：问题是否可检验、创新点是否已被覆盖、可行性前提是否有来源。
- **协作筛选**：两人独立筛选的一致率（Cohen's κ）与分歧裁决。

现有 AI 工具（Elicit/Consensus/SciSpace）能加速**前两层**（找文献、摘要点），但研究者最终要对**每一条结论的证据负责**——而 AI 生成的引文、计数、筛选结论恰恰是最不可信的环节。

### 1.2 AI 研究助手的特有风险

| 风险 | 表现 | 已有证据 |
|-|-|-|
| 幻觉引文 | 生成的参考文献不存在或与原文不符 | AI 幻觉引用已被讨论为潜在学术不端 [PubMed 41833014](https://pubmed.ncbi.nlm.nih.gov/41833014/)；检测工具综述 [arXiv:2607.22693](https://arxiv.org/html/2607.22693v1) |
| 计数不实 | PRISMA 各阶段数字对不上、重算即穿帮 | PRISMA 2020 要求流程图数字可核对 [PRISMA 2020](https://thepublicationplan.com/2021/01/19/updated-guidelines-for-reporting-systematic-reviews-the-prisma-2020-statement/) |
| 证据链断裂 | 结论与文献段落之间没有可回链的定位 | 综述质量评价要求逐条判定有据可查 |
| 空白误报 | 把检索遗漏当成研究空白 | 趋势分析判据明确要求"空白有排除证据" |

结论：AI 检索与摘要能力已经够用，**缺的是可执行的证据核对**。

### 1.3 设计命题

> 把"研究结论是否可信"从人工抽查变成可复跑的机器判定：每条引文逐字回原文、每个计数真算可重算、整条路径按记录可复跑。

---

## 2. 竞品分析

### 2.1 格局

| 产品 | 定位 | 优势 | 未覆盖 |
|-|-|-|-|
| **Elicit** | AI 文献筛选与结构化抽取 | 基准测试筛选召回/抽取精度领先 [SciSpace 基准](https://scispace.com/guides/scispace-vs-elicit-vs-consensus-an-ai-literature-search-benchmark-across-200-queries) | 云端闭源；不核对你自己的纳入集与计数；引文不回链 |
| **SciSpace (Deep Review)** | AI 综述与问答 | 摘要与综述生成强 | 生成内容不可复算；PRISMA 计数不闭合不可见 |
| **Consensus** | 证据回答（yes/no 类） | 覆盖 2 亿+论文的结论抽取 | 粒度到论文结论，不到段落级引文 |
| **ResearchRabbit / Litmaps / Connected Papers** | 引文网络可视化 | 发现相关文献、追踪趋势直观 [Wesleyan 工具综述](https://wesleyancollege.libguides.com/c.php?g=1415699&p=10491135) | 无筛选流程、无质量评价、无证据回链 |
| **VOSviewer / CiteSpace** | 文献计量可视化 | 主题聚类、共现分析成熟 | 需要手工导出数据；无判定与证据链 |
| **PRISMA 工具（Rayyan/Covidence）** | 协作筛选 | 双人筛选与分歧管理 | 不生成检索式、不做质量评价与综合 |

### 2.2 差异化定位

竞品都在**获取端**竞争（更快找到更多文献）。本产品在**可信端**：

1. **引文逐字回原文**：每条结论的证据 quote 必须在来源文件里逐字找到并定位到行，幽灵引文直接拦截——这是反幻觉的核心闸。
2. **计数真算可复算**：PRISMA 各阶段数字由逐条判定重算后闭合校验，输入侧手填数字与重算不符即拦截。
3. **路径可复跑**：工具调用留痕（参数/返回数/重试/依赖链）校验可重放，换人能按记录复跑。
4. **空白必须有排除证据**：研究空白必须附检索日志（检索式在某库返回 0），否则判为检索遗漏。
5. **纯标准库、离线**：无 API key、无网络依赖，在受限沙箱与保密环境可直接运行。
6. **与 DSH Skill 机制原生集成**：模型按需加载指令、工具卡片可发现。

---

## 3. 需求来源与覆盖

需求取自 12 月赛 research 赛道 4 道题的判据（q1 深度研究 Agent、q2 系统性文献综述、q3 前沿趋势、q4 选题创新），合并去重为 6 类能力。完整映射见 [REQUIREMENTS.md](REQUIREMENTS.md)。

| 能力 | 判据来源 | 对应命令 |
|-|-|-|
| R1 问题结构化与检索规划 | q1 拆解/依赖/规划、q2 检索式 | `decompose` / `plan` |
| R2 证据链 | q1 回链/冲突/强度、q2 论断回链 | `quote` / `matrix` |
| R3 综述流程 | q2 纳排/筛选记录/质量评价 | `screen` / `kappa` / `quality` |
| R4 趋势分析 | q3 分布/演化/代表作/空白 | `trend` |
| R5 可复跑 | q1 工具调用留痕 | `replay` |
| R6 选题评估 | q4 问题/比较/创新/可行性 | `assess` |
| 横切 | 六要点 / 一致率 / 增益 / 自检 | `audit` / `kappa` / `gain` / `selftest` |

---

## 4. 架构

```
dsh-lit-research/
├── package.json                  # DSH bundle manifest
├── cordis.patch.yml              # 两行插件（Skill 行 + litkit 工具行，互相解耦）
├── index.js                      # Skill 注册（bundled provider 模式）
├── tool.js                       # litkit 工具注册（defineTool）
├── skills/lit-research/
│   ├── SKILL.md                  # 工作台主体：流程 + 判据映射 + 异常处置
│   ├── scripts/litkit.py         # 统一 CLI 引擎（14 命令，纯标准库）
│   ├── scripts/lib/*.py          # envelope/stat（复用）+ query/evidence/review/trend/assess/deliver
│   ├── templates/*.json          # plan/criteria/scale/corpus_record/result 五套模板
│   ├── examples/*.md             # 脱敏样例与最小跑通步骤
│   └── bench/bench_run.py        # 正向零误杀 + 变异必命中回归
├── docs/PRODUCT-DOC.md           # 本文
├── docs/REQUIREMENTS.md          # 4 题判据 → 命令映射
├── docs/ENGINE-CONTRACT.md       # 引擎接口契约
├── samples/                      # 脱敏样例输入（一个完整研究案例）
└── artifacts/                    # 用插件真实跑出的产物
```

### 4.1 DSH 集成方式

1. **Skill 发现**（主路径）：`index.js` 按官方 `dsh-skill-badge` 模式向 `ctx.skills` 注册 bundled Skill `lit-research`（kebab-case、frontmatter、rank 600），`resourceBase` 指向技能目录。面向模型的 `skill({name})` 工具按需加载正文。
2. **工具注册**（增强路径）：`tool.js` 通过 `ctx.tools.register(defineTool(...))` 把 `litkit` 暴露为模型可直接调用的工具，参数为 CLI 参数数组 + 可选 cwd。`createRequire(import.meta.url)` 从宿主解析 `@deepseek-ai/dsh-tools`，失败仅跳过工具行。
3. **双行解耦**：`cordis.patch.yml` 中 Skill 行与工具行互相独立，宿主缺 tools 服务时 Skill 仍生效。

### 4.2 分发形态

- 本地安装：`dsh plugin --profile <name> add ./dsh-lit-research`；`engines.dsh` 声明 `>=0.2.0 <0.3.0`。
- 纯 JS 入口 + Python 脚本，**无构建步骤**，本地目录/npm/tarball 三种方式都免 pnpm 构建授权。

---

## 5. 关键设计决策

| 决策 | 理由 |
|-|-|
| 引文逐字子串匹配 + 行号定位 | 反幻觉核心闸；模糊匹配会放过"改一字"的伪引文 |
| PRISMA 计数由判定逐个重算后闭合校验 | 手填数字穿帮是综述报告最常见的硬伤 |
| 六要点 evidence 指针作为 audit 契约 | 把"报告完整性"变成可机检结构 |
| 空白必须带 search_log 排除证据 | 区分"真空白"与"检索遗漏" |
| 纯标准库、离线 | 竞品全部依赖云端 API；保密/受限环境不可用 |
| 复用 dsh-sci-figure 的 envelope/stat | 同一产品族共享内核，避免重复造轮子 |

---

## 6. 验收标准

1. `python3 skills/lit-research/scripts/litkit.py selftest` 退出 0（7 项冒烟 + stat 内核 55 项）。
2. `bench/bench_run.py` 全绿：14 命令 × 正向零误杀 + 变异必命中 + 鲁棒性，零 traceback。
3. 样例闭环：`samples/`（一个完整研究案例的输入）→ `artifacts/`（decompose/plan/quote/matrix/screen/kappa/quality/trend/assess/audit 全部真实产物），audit 对真实产物 0 违例、篡改反例必中。
4. DSH 加载：`--dump-config` 出现本 bundle 层；模型可发现 Skill `lit-research` 并调用工具 `litkit`。
5. 交付 ZIP 含插件文件 + 脱敏样例 + 实际产物 + README（DSH 版本、安装、启动、复测、来源与改进）。
