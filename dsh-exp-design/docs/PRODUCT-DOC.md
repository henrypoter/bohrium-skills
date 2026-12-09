# exp-design：可自我核对的实验方案设计工作台

DSH（deepseek-harness）插件产品文档 · v1.0 · 2026-12-09

---

## 1. 问题定义

### 1.1 用户痛点

实验方案设计是科研执行前风险最集中的环节：方案漏了混杂变量、对照不够、参数超出手册范围、设备精度不够、伦理条目缺失——这些问题往往不是"写错"，而是"没想到"。一条典型的方案工作包含四类任务：

- **方案设计**：把研究目标拆成可检验假设、定义变量、设计对照、标参数范围、排期报价、预设风险。
- **方案审查**：按检查项体系判定可行性，核验设备材料与伦理安全，依据回链到 SOP/手册/规范。
- **参数优化**：在真实可行域内选参数，拟合代理模型，权衡响应与成本，可复跑。
- **结果解读**：趋势判断、异常定位、原因候选（带排除证据）、复核步骤、后续建议。

研究者最终要对**每一条建议负责**——而错误往往不是建议错，而是"建议的参数根本做不到、依据根本查不到"。

### 1.2 现有工具的风险

| 风险 | 表现 | 已有证据 |
|-|-|-|
| 建议出可行域 | AI 给的参数超设备手册上限、互斥条件同启 | 实验方案审查判据明确要求"建议参数落在真实可行域内" |
| 依据不可回链 | 判定依据写"根据经验"，查不到 SOP/手册条目 | 审查判据要求"判定依据来自 SOP、设备手册还是伦理规范条目" |
| 过程不可复跑 | 优化链路黑箱，换人重算得到不同推荐 | 优化判据要求"整条建议链路能否被他人按记录复跑并核对" |
| 结论不可执行 | "有条件可行"不说清有哪些条件 | 审查判据明确要求"结论是否可执行" |

结论：方案工具的"能写"已经够用，**缺的是可执行的方案核对**。

### 1.3 设计命题

> 把"方案是否可行"从人工评审变成可复跑的机器判定：每条判断落到方案的具体章节/参数/清单行、建议参数必落真实可行域、证据必回链来源文件、优化按记录可重放。

---

## 2. 竞品分析

### 2.1 格局

| 产品 | 定位 | 优势 | 未覆盖 |
|-|-|-|-|
| **Benchling / LabArchives** | 电子实验记录（ELN） | 结构化记录、协作 [Benchling 评测](https://bestlabtech.com/reviews/benchling-review/) | 记录而非核对：不判方案可行性、不查参数可行域、不回链证据 |
| **protocols.io** | 方案共享平台 | 方案库、版本管理 | 只存方案文本，不做机器判定 |
| **JMP / Minitab / Design-Expert** | 实验设计（DOE）软件 | 统计设计、响应面优化 [Minitab vs JMP](https://info.minitab.com/en/minitab-vs-jmp) | 商业闭源；不审查方案完整性/资源/伦理；优化不验证可行域互斥 |
| **Ax / BoTorch / pyDOE2** | 贝叶斯优化/DOE 库 | 算法先进 | 需要编程；无审计框架；可行域/互斥约束靠自觉 |
| **Excel / 纸笔** | 通用 | 零成本 | 无检查项体系、无回链、无复跑 |

### 2.2 差异化定位

竞品分两类：一类**记录方案但不核对**（ELN/protocols.io），一类**能优化但不审方案**（DOE/BO 软件）。本产品在**可信端**做全流程：

1. **判断落到具体行**：每条审查意见定位到方案的章节/参数/清单行（locator），不泛泛而谈。
2. **建议必落可行域**：优化推荐必须满足参数上下限、步进、互斥关系，出界直接拦截。
3. **证据必回链**：判定依据（SOP/设备手册/伦理规范）必须真实文件可定位，幽灵依据直接拦。
4. **过程可复跑**：优化按问题记录 canonical 哈希重放，换人按记录复跑得到可比较结论。
5. **纯标准库、离线**：无 API key、无网络，保密实验室环境直接跑。

---

## 3. 需求来源与覆盖

需求取自 12 月赛 experiment 赛道 4 道题的判据（q1 方案设计、q2 方案审查、q3 参数优化、q4 结果解读），合并去重为 4 类能力。完整映射见 [REQUIREMENTS.md](REQUIREMENTS.md)。

| 能力 | 判据来源 | 对应命令 |
|-|-|-|
| E1 方案设计 | q1 假设/变量/对照/设备材料/时间成本/参数范围/风险 | `check` / `controls` / `params` / `schedule` / `risks` |
| E2 方案审查 | q2 检查项体系/资源核验/结论可执行/伦理安全/证据回链 | `review` / `resources` / `ethics` / `verify` |
| E3 参数优化 | q3 可行域约束/响应指标/代理建模/权衡/可复跑 | `optimize` / `fit` / `diagnose` / `replay` |
| E4 结果解读 | q4 趋势/异常点/原因候选/复核/后续建议/溯源 | `interp` / `trace` |
| 横切 | 五要点 / 增益 / 模板 / 自检 | `audit` / `gain` / `spec` / `selftest` |

---

## 4. 架构

```
dsh-exp-design/
├── package.json                  # DSH bundle manifest
├── cordis.patch.yml              # 两行插件（Skill 行 + expkit 工具行，互相解耦）
├── index.js                      # Skill 注册（bundled provider 模式）
├── tool.js                       # expkit 工具注册（defineTool）
├── skills/exp-design/
│   ├── SKILL.md                  # 工作台主体：流程 + 判据映射 + 异常处置
│   ├── scripts/expkit.py         # 统一 CLI 引擎（19 命令，纯标准库）
│   ├── scripts/lib/*.py          # envelope/stat（复用）+ designkit/reviewkit/optkit/interpkit/deliver
│   ├── templates/*.json          # protocol/inventory/problem/interp/result 五套模板
│   ├── examples/*.md             # 脱敏样例与最小跑通步骤
│   └── bench/bench_run.py        # 正向零误杀 + 变异必命中回归（40 项）
├── docs/PRODUCT-DOC.md           # 本文
├── docs/REQUIREMENTS.md          # 4 题判据 → 命令映射
├── docs/ENGINE-CONTRACT.md       # 引擎接口契约
├── samples/                      # 脱敏样例输入（酶催化工艺优化案例）
└── artifacts/                    # 用插件真实跑出的产物
```

### 4.1 DSH 集成方式

1. **Skill 发现**（主路径）：`index.js` 按官方 `dsh-skill-badge` 模式注册 bundled Skill `exp-design`（kebab-case、frontmatter、rank 600）。
2. **工具注册**（增强路径）：`tool.js` 通过 `ctx.tools.register(defineTool(...))` 把 `expkit` 暴露为模型可直接调用的工具。
3. **双行解耦**：`cordis.patch.yml` 中两行独立，宿主缺 tools 服务时 Skill 仍生效。

### 4.2 分发形态

- 本地安装：`dsh plugin --profile <name> add ./dsh-exp-design`；`engines.dsh` 声明 `>=0.2.0 <0.3.0`。
- 纯 JS 入口 + Python 脚本，**无构建步骤**，本地目录/npm/tarball 三种方式都免 pnpm 构建授权。

---

## 5. 关键设计决策

| 决策 | 理由 |
|-|-|
| 每条判断带 locator 定位到方案具体字段 | "审查落到具体章节/参数/清单行"是判据硬要求 |
| 优化推荐必须回验可行域成员 + 互斥 | "建议参数落在真实可行域内"是判据硬要求 |
| 证据回链必须真实文件可定位（行号/页码/条目编号） | 幽灵依据是方案审查最常见的硬伤 |
| 优化复跑用 canonical JSON（sort_keys）哈希 | 换人按记录复跑必须得到可比较结论 |
| 原因候选必须带排除证据 + 按强度排序 + 标相关非因果 | "空白有排除证据"思想在解读场景的对应 |
| 纯标准库、离线 | 竞品全部依赖云端或商业许可；保密实验室不可用 |
| 复用 dsh-sci-figure / dsh-lit-research 的 envelope/stat | 同一产品族共享内核 |

---

## 6. 验收标准

1. `python3 skills/exp-design/scripts/expkit.py selftest` 退出 0（5 项冒烟 + stat 内核 55 项）。
2. `bench/bench_run.py` 全绿：19 命令 × 正向零误杀 + 变异必命中 + 鲁棒性，零 traceback。
3. 样例闭环：`samples/`（酶催化工艺优化案例）→ `artifacts/`（check→controls→params→schedule→risks→review→resources→ethics→verify→fit→optimize→diagnose→replay→interp→trace→audit 全部真实产物），audit 对真实产物 0 违例、篡改反例必中。
4. DSH 加载：`--dump-config` 出现本 bundle 层；模型可发现 Skill `exp-design` 并调用工具 `expkit`。
5. 交付 ZIP 含插件文件 + 脱敏样例 + 实际产物 + README（DSH 版本、安装、启动、复测、来源与改进）。
