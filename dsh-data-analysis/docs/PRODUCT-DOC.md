# data-analysis：可自我核对的科研数据分析工作台

DSH（deepseek-harness）插件产品文档 · v1.0 · 2026-12-09

---

## 1. 问题定义

### 1.1 用户痛点

科研数据分析是产出链条中最容易出"静默错误"的环节：清洗少删了行没人发现、检验方法与数据结构不匹配、效应量和 CI 口径说不清、图上数字和表里对不上、报告里一个数字改了十处还有一处忘改。一条典型的分析链路包含四类任务：

- **数据清洗**：剖析字段质量（缺失/异常/重复/单位），按规则处置并留痕。
- **统计分析**：按分布与设计选检验，算效应量与置信区间，把结论绑定到证据。
- **可视化**：选对图型、标清误差线、配色可读，导出发表级图。
- **分析流水线**：导入→清洗→统计→可视化→报告五段串通，行数变化可解释，报告数字同源可回算。

研究者最终要对**每个数字负责**——而错误往往不是算错，而是"没记录怎么算的，所以没法复核"。

### 1.2 现有工具的风险

| 风险 | 表现 | 已有证据 |
|-|-|-|
| 过程不可复跑 | 清洗规则记在脑子里，换台机器重算得到另一组数 | AI 分析工具的可复现性问题已被公开讨论 [CASRAI Julius AI 评析](https://casrai.org/guides/julius-ai-for-research-data-analysis)；ChatGPT/Julius 对比实测 [Fastero 2026](https://fastero.com/blog/chatgpt-vs-julius-ai-data-analysis-compared) |
| 数字不可回算 | 报告里的数字与数据对不上，改了没同步 | 流水线"数字回填"是已知高频失败点 |
| 方法误用 | 非正态数据硬上 t 检验、配对结构当独立样本 | 分布筛查 vs 正态性证明的边界是教学与审稿常提问题 |
| 图表夸大 | 饼图硬塞十类、误差线不标口径、红绿混淆 | 色觉障碍友好与灰度可辨是期刊明确要求的可读性标准 |

结论：分析工具的"能算"已经够用，**缺的是可执行的过程核对**。

### 1.3 设计命题

> 把"分析结果是否可信"从人工抽查变成可复跑的机器判定：每个统计量从真实数据算出、每个清洗动作留痕、行数守恒可解释、报告数字同源可回算、五段流水线按记录可重跑。

---

## 2. 竞品分析

### 2.1 格局

| 产品 | 定位 | 优势 | 未覆盖 |
|-|-|-|-|
| **OpenRefine** | 数据清洗 | 免费开源、批量清洗强 [OpenRefine](https://openrefine.org/) | 纯交互式，无机器可判的清洗审计报告；不串联到统计与报告 |
| **KNIME / Orange** | 可视化分析流水线 | 拖拽建模、节点留痕 [KNIME 指南](https://www.knime.com/blog/how-to-automate-data-cleaning) | 节点执行历史不可机器复核；不核对你交付的数字与数据是否一致 |
| **SPSS / Prism / JASP** | 商业统计 | 检验库全、结果表规范 | 闭源单机；无跨表对齐审计；报告数字不回填；无法被 LLM 工具链调用 |
| **Julius AI / ChatGPT（代码解释器）** | AI 自然语言分析 | 上手快、能写代码 | 可复现性有公开批评 [CASRAI](https://casrai.org/guides/julius-ai-for-research-data-analysis)；云端、需上传数据（保密风险）；数字不保证回算 |
| **pandas / scipy / R** | 编程库 | 全能力、最灵活 | 无审计框架；清洗规则、检验选择依据、报告回填全靠自觉 |

### 2.2 差异化定位

竞品分两类：一类**能算但不可审**（SPSS/pandas/AI 工具），一类**能审但只覆盖一段**（OpenRefine 只清洗、KNIME 只编排）。本产品在**可信端**做全流程：

1. **每个数字可回算**：统计量、清洗计数、报告数字都由引擎从真实文件重算，报告回填附 `<!-- source -->` 注释可抽查。
2. **过程留痕可复跑**：清洗规则外置为可读配置，五段流水线每段检查点（输入哈希/行数/动作/产物哈希），失败回退不静默。
3. **行数守恒**：输出行数 = 输入 − drop − dedupe，逐段可解释，静默丢数据直接拦截。
4. **方法匹配**：按分布筛查（非证明）+ 样本量 + 设计结构选检验，每推荐给数据依据；非参数 CI 标近似或固定种子 bootstrap。
5. **纯标准库、离线**：无 API key、无网络，保密/受限环境直接跑；数字不经过云端。
6. **与 DSH Skill 机制原生集成**：模型按需加载指令、工具卡片可发现。

---

## 3. 需求来源与覆盖

需求取自 12 月赛 analysis 赛道 4 道题的判据（q1 数据清洗、q2 统计分析、q3 数据可视化、q4 分析流水线），合并去重为 4 类能力。完整映射见 [REQUIREMENTS.md](REQUIREMENTS.md)。

| 能力 | 判据来源 | 对应命令 |
|-|-|-|
| D1 数据清洗 | q1 缺失/异常/重复/转换/报告、q4 字段对齐 | `profile` / `clean` / `dedupe` / `align` / `convert` |
| D2 统计分析 | q2 描述/推断/效应量/CI/解释、q4 假设校验 | `recommend` / `infer` |
| D3 可视化 | q3 图表选择/编码/标注/可读性/导出 | `vizspec` / `render` / `readability` |
| D4 分析流水线 | q4 五段串通/影响/回填/字段核对 | `pipeline` / `impact` / `report` / `dbcheck` |
| 横切 | 五要点 / 增益 / 模板 / 自检 | `audit` / `gain` / `spec` / `selftest` |

---

## 4. 架构

```
dsh-data-analysis/
├── package.json                  # DSH bundle manifest
├── cordis.patch.yml              # 两行插件（Skill 行 + datakit 工具行，互相解耦）
├── index.js                      # Skill 注册（bundled provider 模式）
├── tool.js                       # datakit 工具注册（defineTool）
├── skills/data-analysis/
│   ├── SKILL.md                  # 工作台主体：流程 + 判据映射 + 异常处置
│   ├── scripts/datakit.py        # 统一 CLI 引擎（18 命令，纯标准库）
│   ├── scripts/lib/*.py          # envelope/stat/vecdoc（复用）+ cleankit/statskit/vizkit/pipekit/deliver
│   ├── templates/*.json          # rules/analysis/viz/pipeline/result 五套模板
│   ├── examples/*.md             # 脱敏样例与最小跑通步骤
│   └── bench/bench_run.py        # 正向零误杀 + 变异必命中回归（55 项）
├── docs/PRODUCT-DOC.md           # 本文
├── docs/REQUIREMENTS.md          # 4 题判据 → 命令映射
├── docs/ENGINE-CONTRACT.md       # 引擎接口契约
├── samples/                      # 脱敏样例输入（一个完整分析案例）
└── artifacts/                    # 用插件真实跑出的产物
```

### 4.1 DSH 集成方式

1. **Skill 发现**（主路径）：`index.js` 按官方 `dsh-skill-badge` 模式注册 bundled Skill `data-analysis`（kebab-case、frontmatter、rank 600），`resourceBase` 指向技能目录。
2. **工具注册**（增强路径）：`tool.js` 通过 `ctx.tools.register(defineTool(...))` 把 `datakit` 暴露为模型可直接调用的工具。
3. **双行解耦**：`cordis.patch.yml` 中两行独立，宿主缺 tools 服务时 Skill 仍生效。

### 4.2 分发形态

- 本地安装：`dsh plugin --profile <name> add ./dsh-data-analysis`；`engines.dsh` 声明 `>=0.2.0 <0.3.0`。
- 纯 JS 入口 + Python 脚本，**无构建步骤**，本地目录/npm/tarball 三种方式都免 pnpm 构建授权。

---

## 5. 关键设计决策

| 决策 | 理由 |
|-|-|
| 清洗规则外置为 JSON 且每步留 reason | 把"规则在脑子里"变成可审计配置；换人能复跑 |
| 行数守恒断言（输出 = 输入 − drop − dedupe） | 静默丢数据是清洗最隐蔽的错误 |
| 报告数字回填附 `<!-- source -->` 注释 + 抽查回算 | 报告与数据脱钩是流水线高频失败点 |
| 分布是筛查而非正态性证明；非参数 CI 标 approx/bootstrap(seed) | 检验方法误用的两大来源 |
| 渲染后回读 SVG 校验数字一致 | 图上数字与数据不符是提交前最致命的错误 |
| 纯标准库、离线 | 竞品全部依赖云端或商业许可；保密/受限环境不可用 |
| 复用 dsh-sci-figure / dsh-lit-research 的 envelope/stat/vecdoc | 同一产品族共享内核，避免重复造轮子 |

---

## 6. 验收标准

1. `python3 skills/data-analysis/scripts/datakit.py selftest` 退出 0（5 项冒烟 + stat 内核 55 项）。
2. `bench/bench_run.py` 全绿：18 命令 × 正向零误杀 + 变异必命中 + 鲁棒性，零 traceback。
3. 样例闭环：`samples/`（一个完整分析案例输入）→ `artifacts/`（profile→clean→dedupe→align→convert→recommend→infer→vizspec→render→readability→pipeline→impact→report→dbcheck→audit 全部真实产物），audit 对真实产物 0 违例、篡改反例必中。
4. DSH 加载：`--dump-config` 出现本 bundle 层；模型可发现 Skill `data-analysis` 并调用工具 `datakit`。
5. 交付 ZIP 含插件文件 + 脱敏样例 + 实际产物 + README（DSH 版本、安装、启动、复测、来源与改进）。
