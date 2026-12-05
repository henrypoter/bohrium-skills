# sci-figure：可自我核对的科研绘图工作台

DSH（deepseek-harness）插件产品文档 · v1.0 · 2026-12-05

---

## 1. 问题定义

### 1.1 用户痛点

科研绘图是论文产出链路上返工率最高的环节之一。一次投稿前的图稿工作通常包含四类彼此独立、又反复交替的任务：

- **从数据到图**：把 CSV/实验记录转成符合口径的图表（技术重复要先聚合到独立个体、对数口径要用几何均值、保持率要按指定基准循环计算）。
- **从图到数据**：只有论文截图时的取数与可编辑重绘（线性/对数/按比例轴标定、系列分离）。
- **改图**：多轮局部修订（改标签、换配色、修箭头方向），同时保证不该动的部分一像素没变。
- **交图**：按期刊规格导出并预检（TIFF 600 dpi 是否有真实像素、字体是否嵌入、线宽是否达标、边缘是否裁切）。

现有工具把这四类当不同产品，用户在多个软件间搬运，**并且没有任何一个工具回答「这张图到底对不对」**。

### 1.2 AI 生成图稿的特有风险

LLM 已经能直接写 matplotlib/SVG 代码出图，但由此引入三类新错误，且比人工更易被忽略：

| 风险 | 表现 | 已有证据 |
|-|-|-|
| 数值幻觉 | 图中标注/曲线数值与原始数据不符，肉眼难查 | LLM 生成内容中存在大规模虚构引用与事实性错误 | [arXiv:2605.07723](https://arxiv.org/abs/2605.07723) |
| 不可编辑交付 | 输出位图冒充矢量，或文字被栅格化成路径 | 期刊普遍要求矢量或 ≥300–600 dpi 真实像素 | [Elsevier artwork checklist](https://www.elsevier.com/about/policies-and-standards/author/artwork-and-media-instructions/artwork-formats-checklist) |
| 修改越界 | 「只改标签」的请求连带改坏图形结构、丢限定语 | 局部重绘类模型在保持非目标区方面的已知缺陷 | — |

结论：AI 出图能力已经够用，**缺的是可执行的核对**。

### 1.3 设计命题

> 把「图稿是否符合要求」从人工目检变成可复跑的机器判定，并让 AI 在脚本失败时仍能接管交付。

---

## 2. 竞品分析

### 2.1 格局

| 产品 | 定位 | 优势 | 未覆盖 |
|-|-|-|-|
| **Origin / GraphPad Prism** | 桌面数据分析绘图 | 图表规范成熟、生物统计口径内建（Prism 面向科学家而非统计人员，输入数据自动出图并随数据更新）[知乎综述](https://zhuanlan.zhihu.com/p/2063899294839615500) | 闭源、无脚本化核验、无法校验既有图稿；AI 仅辅助 |
| **BioRender** | 云端科研插图 + AI 绘图 | 图库丰富、云端免安装，AI Graphing 声称 1 分钟从原始数据到分析 [BioRender](https://www.biorender.com/zh/product/graphing) | 面向示意图美学，不提供口径可审计性，也无导出合规实测 |
| **WebPlotDigitizer / PlotDigitizer** | 曲线取数 | 学术验证显示快于人工且评分者间信度更高 [PMC8894524](https://pmc.ncbi.nlm.nih.gov/articles/PMC8894524/) | 已知缺陷是无法区分两条相近曲线、需手工标点、不产出可编辑矢量重绘 |
| **matplotlib / ggplot / R** | 编程绘图 | 可复现、可编程 | 无期刊规格校验、无「改了这一处、其余不变」的保证 |
| **FigureGPT / 各类 AI 生图** | 生成示意图 | 快 | 数值不可信、位图不可编辑、无核验闭环 |

### 2.2 差异化定位

竞品都在**生成端**竞争（更快、更美）。本产品的重心在**核验端**：

1. **实测优先**：规格合规来自逐字节解析真实文件（TIFF IFD、PDF 对象流+CTM、EPS 状态机），不来自「我设了 dpi=600」的声明。
2. **数据↔图稿双向对账**：既能从数据重算图，也能把图回填成像素验证；两侧数字必须同源。
3. **修改边界可证明**：保护区逐像素零漂移，目标区必须真改，改动与修复记录逐条对账。
4. **AI 优先、脚本辅助**：脚本是加速器不是必经瓶颈；解码失败时 AI 走人工估读路径照样交付。
5. **纯标准库、零安装**：无 numpy/matplotlib/PIL 依赖，在受限沙箱与离线环境可直接运行——这是竞品全部不具备的部署性质。
6. **与 DSH Skill 机制原生集成**：模型按需加载指令、工具卡片可发现，无需 IDE 或云服务。

---

## 3. 需求来源与覆盖

产品需求直接取自 12 月赛科研绘图赛道 10 道题的评分判据（每题四到五条「判断本课题是否做对」），合并去重后得到 5 类能力需求。完整映射见 [REQUIREMENTS.md](REQUIREMENTS.md)。

| 能力 | 判据来源 | 对应引擎命令 |
|-|-|-|
| C1 视觉规则统一 | q1 系列图配色/字体/画法一致 | `check style` |
| C2 语义正确性 | q2 箭头方向/端点/关系、q4 文字逐字准确 | `check graph` / `check text` |
| C3 修改边界 | q3 保护区不变+继承前轮、q4/q5 非目标图形保持 | `check diff` |
| C4 数据↔图稿一致 | q6 指标按配置、q7 通道/比例尺、q8 n与误差线、q9 保真 | `stats` / `check data` / `check fidelity` / `calibrate` |
| C5 交付规格 | q5 svg↔png 一致、q10 尺寸/dpi/字体/线宽/报告真实性 | `render` / `export` / `preflight` / `vector` |
| 横切：可核验性 | q5/q10 修复记录与报告须与实际相符 | `audit` |
| 横切：增益度量 | 评分维度「使用增益」 | `gain` |

---

## 4. 架构

```
dsh-sci-figure/
├── package.json                  # DSH bundle manifest（dsh.bundle.patch）
├── cordis.patch.yml              # 贡献 skills 根目录 + 注册工作台入口
├── index.js                      # 插件入口：ctx.skills.register（内嵌 Skill）
├── skills/sci-figure/
│   ├── SKILL.md                  # 工作台主体：流程 + 判据映射 + 异常处置
│   ├── scripts/figkit.py         # 统一 CLI 引擎（纯标准库）
│   ├── scripts/lib/*.py          # 共享内核：img / geo / stat / doc / deliver
│   ├── templates/*.json          # 规格模板：style/graph/design/export/result
│   ├── examples/*.md + fixtures  # 可分享脱敏样例
│   └── bench/bench_run.py        # 正向零误杀 + 变异必命中 + 鲁棒性
├── docs/PRODUCT-DOC.md           # 本文
├── docs/REQUIREMENTS.md          # 10 题判据 → 命令映射
├── docs/ENGINE-CONTRACT.md       # 引擎接口契约
├── samples/                      # 脱敏样例输入
└── artifacts/                    # 用插件真实跑出的产物
└── README.md                     # DSH 版本 / 安装 / 启动 / 复测步骤
```

引擎命令集与实现约束详见 [ENGINE-CONTRACT.md](ENGINE-CONTRACT.md)。

### 4.1 DSH 集成方式

两条路径并存，保证「一个 Skill」与「一个工作台」两种形态都成立：

1. **Skill 发现**（主路径）：本 bundle 把 `skills/` 贡献到 DSH 的 skill 查找根。按官方本地发现优先级，项目级 `.dsh/skills`（rank 100）优先于用户级 `<dshHome>/skills`（rank 400），故开发期可用软链直接放入，交付时由 bundle 的 `cordis.patch.yml` 注入。skill 名为 kebab-case，`SKILL.md` 带 `name`/`description` frontmatter；面向模型的 `skill({name})` 工具按需加载正文。
2. **工具注册**（增强路径）：`index.js` 在 `apply()` 中通过 `ctx.tools.register(defineTool(...))` 把 `figkit` 暴露为模型可直接调用的工具，参数用 `defineTool` 的 `parameters` DSL 声明，`output.render` 返回文本内容块。声明 `inject = ['tools']` 让框架确保注册表就绪。

插件卸载时由框架自动清理注册，无需手写 disposer；长生命周期资源用 `ctx.effect()`。

### 4.2 分发形态

- 本地安装：`dsh plugin --profile <name> add ./dsh-sci-figure`（含 `dsh.bundle` 声明即激活配置层）。
- 版本约束：`engines.dsh` 写 SemVer 范围，与 `@deepseek-ai/dsh*` peer 范围一致（本仓库对齐 0.2.3-alpha）。
- 若走 git 安装需 pnpm 授权 `prepare`；本包**不含构建步骤**（纯 JS 入口 + Python 脚本），因此 npm/tarball/本地目录三种方式都免授权。

---

## 5. 关键设计决策

| 决策 | 理由 |
|-|-|
| 纯标准库自研 PNG/JPEG/TIFF/PDF/EPS 编解码 | 竞品依赖 PIL/matplotlib，受限沙箱装不了；也保证核验「读的是真实字节」 |
| AI 优先、脚本辅助的双轨工作流 | 12 月赛实测：把像素工作全压在自制解码器上的 4 道题 grader 回放全 0 分；改为 AI 主导 + 脚本核验的同赛道题拿到 100/93/89/77 |
| 所有命令必须落盘可解析 JSON | 保证 AI 总能读到失败原因并接管，而非面对 traceback 放弃 |
| 不支持的格式/特性诚实报 `unchecked` | 替代静默跳过，避免「报告看起来全过」的假信号 |
| `measured` 字段仅由真实文件重算产生 | 对应「预检报告是否真实准确」判据，也是幻觉防护的核心闸 |
| 合并 10 道题的重复内核到单一 `lib/` | 参赛版本每题各自实现 PNG 解码/几何/统计，产品化必须去重 |

---

## 6. 验收标准

1. `python3 skills/sci-figure/scripts/figkit.py selftest` 退出 0。
2. `bench/bench_run.py` 全绿：正向零误杀 + 每类违例变异必命中 + 鲁棒性（破损/超大/不支持格式）零 traceback。
3. 样例闭环：`samples/` 输入 → `artifacts/` 产物，每条 C1–C5 能力至少一个真实产物可核对。
4. DSH 加载：`dsh --profile <p> --dump-config` 出现本 bundle 层；启动后模型可发现并加载 `sci-figure` skill。
5. 交付包为 ZIP，含插件文件 + 脱敏样例 + 实际产物 + README（DSH 版本、安装、启动、复测、来源与改进说明）。
