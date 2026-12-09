# paper-reader：可自我核对的文献精读工作台

DSH（deepseek-harness）插件产品文档 · v1.0 · 2026-12-09

---

## 1. 问题定义

### 1.1 用户痛点

AI 辅助文献阅读的风险不在"读不懂"，而在"抽错了不知道"：解析串栏拼错句子、译文丢数字丢否定、比较表口径不一、图谱边没有证据——这些错误会随着下游引用、综述、复现一路放大。一条典型的精读工作包含三类任务：

- **解析与结构**：章节层级、公式编号与变量、图表数据提取的保真核对。
- **翻译与多文档**：译文保真（数字/单位/否定/限定）、术语一致、比较表字段来源、可比性与冲突归因。
- **复现与知识单元**：复现清单与结果分级、断言拆解与证据绑定、图谱边证据与查询核对。

读者最终要对**每条从文献里拿出来的结论负责**——而错误往往不是读错，而是"抽取结果没人回原文核对"。

### 1.2 现有工具的风险

| 风险 | 表现 | 已有证据 |
|-|-|-|
| 解析结果不回原文 | 解析器输出无回链，串栏错行无人发现 | q1 判据"顺序对了，后续翻译、问答和知识提取才不会读到拼接错的句子" |
| 译文静默失真 | 数字/否定/限定在翻译中丢失 | q3 判据"检查数字、单位、公式、图表编号、文献引用、否定关系和限定条件是否被准确保留" |
| 比较表口径混乱 | 不同条件的论文被并列比较 | q4 判据"判定哪些论文在同一条件下可比" |
| 图谱边无证据 | LLM 建图关系凭印象，无回查 | q9 判据"只建立有证据支持的关系" |

结论：精读工具的"能抽"已经够用，**缺的是抽取结果的机器核对**。

### 1.3 设计命题

> 把"从文献里抽出来的东西对不对"从人工抽查变成可复跑的机器判定：每条抽取/断言/关系必须回链原文、译文保真逐项比对、比较按同一口径、复现按容差分级。

---

## 2. 竞品分析

### 2.1 格局

| 产品 | 定位 | 优势 | 未覆盖 |
|-|-|-|
| **GROBID** | PDF 结构化解析 | 开源、学术元数据强 [GROBID vs Mathpix](https://faun.dev/toolbox/grobid-vs-mathpix/) | 解析即终点，不核对解析结果对不对 |
| **Mathpix** | 公式/文档识别 | 公式识别强 | 商业闭源；不做变量定义与数值核验 |
| **DeepL / Google 翻译** | 机器翻译 | 流畅 | 不核对数字/否定/限定是否保留 |
| **SciGraph-LLM / EvidenceNet 类** | LLM 文献建图 | 自动化程度高 [SciGraph-LLM](https://dl.acm.org/doi/10.1145/3779211.3793169) | 图谱质量靠模型自觉，无独立可复跑的边证据核对 |
| **Elicit / Consensus** | 多文档综合 | 跨论文结论汇总 | 不做可比性判定与冲突归因的机器核对 |

### 2.2 差异化定位

竞品分两类：一类**能抽但不核对**（GROBID/Mathpix/DeepL），一类**能综合但凭模型自觉**（LLM 建图/综述工具）。本产品在**核对端**做全流程：

1. **抽取必回链**：段落/字段/断言/图谱边逐条回查原文行号与逐字片段，伪造证据直接拦。
2. **译文保真逐项比对**：数字/单位/图表编号/否定/限定五类保真独立判定，不是"读起来通顺"。
3. **比较先判可比性**：三态判定（可比/可比子集/不可比）与条件矩阵一致性核对，冲突必须归因。
4. **公式代入真算**：numeric_check 表达式在受限命名空间真求值，数量级错误单独标。
5. **纯标准库、离线**：文献不出本机。

---

## 3. 需求来源与覆盖

需求取自 12 月赛 reading 赛道 9 道题的判据（q7 文献数据清洗与 dsh-data-analysis 能力重叠，不重复覆盖）。完整映射见 [REQUIREMENTS.md](REQUIREMENTS.md)。

| 能力 | 判据来源 | 对应命令 |
|-|-|-|
| P1 解析与结构 | q1 章节/串栏、q5 公式/数值、q2 图表 | `parse` / `formula` / `chart` |
| P2 翻译与多文档 | q3 译文核验/术语、q4 字段/对齐/冲突 | `translate` / `glossary` / `compare` / `align` / `conflict` |
| P3 复现与知识单元 | q6 复现、q8 断言、q9 图谱 | `repro` / `reprodiff` / `nanopub` / `kgcheck` / `kgquery` |
| 横切 | 五要点 / 增益 / 模板 / 自检 | `audit` / `gain` / `spec` / `selftest` |

---

## 4. 架构

```
dsh-paper-reader/
├── package.json / cordis.patch.yml / index.js / tool.js   # DSH bundle
├── skills/paper-reader/
│   ├── SKILL.md                  # 工作台主体
│   ├── scripts/readkit.py        # 统一 CLI 引擎（17 命令，纯标准库）
│   ├── scripts/lib/*.py          # envelope/stat（复用）+ parsekit/comparekit/evidkit/deliver
│   ├── templates/*.json          # extract/formulas/fields/assertions/graph/result 六套模板
│   ├── examples/*.md             # 脱敏样例与最小跑通步骤
│   └── bench/bench_run.py        # 正向零误杀 + 变异必命中回归（46 项）
├── docs/PRODUCT-DOC.md / REQUIREMENTS.md / ENGINE-CONTRACT.md
├── samples/                      # 脱敏样例输入（合金热处理论文精读案例，41 文件）
└── artifacts/                    # 用插件真实跑出的产物（干净版+变异版对照）
```

DSH 集成与分发形态同产品族（bundled Skill + defineTool 双行解耦；纯 JS 入口 + Python 脚本，无构建步骤，`engines.dsh >=0.2.0 <0.3.0`）。

---

## 5. 关键设计决策

| 决策 | 理由 |
|-|-|
| AI 抽取、引擎核对的分工 | 解析/翻译/建图是 AI 主场；核对必须可复跑 |
| 变异版与干净版双份产物 | 既演示拦截能力（exit 1），又证明正向零误杀（exit 0） |
| 公式数值核验用受限 eval 表达式契约 | 纯标准库下安全求值；latex 解析不在范围内 |
| 启发式命中（串栏/复合断言/相似节点）声明候选 | 不凭启发式自动下结论（metrics.boundary） |
| q7 数据清洗不重复覆盖 | 同族 dsh-data-analysis 已覆盖；避免产品间功能重叠 |
| 复用同族 envelope/stat | 第七个产品，同一内核族 |

---

## 6. 验收标准

1. `readkit.py selftest` 退出 0（4 项冒烟 + stat 内核 55 项）。
2. `bench/bench_run.py` 全绿：17 命令 × 正向零误杀 + 变异必命中 + 鲁棒性，零 traceback。
3. 样例闭环：`samples/`（41 输入）→ `artifacts/`（14 干净版 exit 0 + 13 变异版 exit 1 对照），audit 0 违例、篡改反例必中。
4. DSH 加载：`--dump-config` 出现本 bundle 层；模型可发现 Skill `paper-reader` 并调用工具 `readkit`。
5. 交付 ZIP 含插件文件 + 脱敏样例 + 实际产物 + README。
