# dsh-data-analysis —— 可自我核对的科研数据分析工作台（DSH 插件）

科研数据分析插件：剖析数据质量并按外置规则清洗、按分布与设计选检验并算效应量与置信区间、推荐并渲染发表级图表、串起"导入→清洗→统计→可视化→报告"五段流水线，并用**纯标准库**引擎 `datakit` 对全流程做**可复跑的机器判定**——每个统计量/清洗计数/图上数字都由真实数据算出、行数守恒、过程可复跑，没有实测的一律写 `unchecked`，**绝不编造数字**。

本包是 **DSH bundle**（组合包），同时提供一个可被模型发现加载的 Skill `data-analysis` 和一个可直接调用的工具 `datakit`。

## 交付物（本 ZIP 包含）

| 内容 | 位置 | 说明 |
|-|-|-|
| 插件文件 | 仓库根 `package.json` / `cordis.patch.yml` / `index.js` / `tool.js` / `skills/` | 在 DSH 中安装、运行的全部文件 |
| 脱敏样例 | `samples/` | 可直接复跑的样例输入（一个完整分析案例：两剂量组血药浓度对比，12 个文件） |
| 实际产物 | `artifacts/` | 用本插件真实跑出的结果：profile/clean/dedupe/align/convert/recommend/infer/vizspec/render/readability/pipeline/impact/report/dbcheck/audit/gain（含哈希篡改被检出、流水线失败回退、报告数字错三反例） |
| 使用说明 | 本文件 | DSH 版本、安装、启动、复测步骤、来源与改进 |
| 产品文档 | `docs/PRODUCT-DOC.md` / `docs/REQUIREMENTS.md` / `docs/ENGINE-CONTRACT.md` | 需求来源、竞品分析、架构、接口契约 |

## 测试时使用的环境

- **DSH（deepseek-harness）版本**：源码仓库 `deepseek-ai/deepseek-harness`，`@deepseek-ai/dsh-base` **0.2.3-alpha.3**（`cordis` 插件框架；`dsh-skill` / `dsh-tool-skill` 同版本）。本插件 `engines.dsh` 声明 `>=0.2.0 <0.3.0`。
- **Node.js**：≥ 20（开发于 v26）。
- **Python**：≥ 3.8（引擎纯标准库，**零第三方依赖、零网络**；开发于 3.12）。
- **需要安装/配置什么**：无第三方 Python 依赖；引擎只要求系统有 `python3`。Node 侧 DSH 自带的 `@deepseek-ai/dsh-base`、`@deepseek-ai/dsh-tools`、`@deepseek-ai/dsh-skill` 由宿主提供（peer 依赖），不需单独安装。

## 安装

本包含 `dsh.bundle` 声明，无构建步骤（纯 JS 入口 + Python 脚本），以下任一方式均可，**都不需要 pnpm 构建授权**：

```bash
# 方式一：本地目录安装（推荐）
dsh plugin --profile demo add ./dsh-data-analysis

# 方式二：tarball
pnpm pack          # 或直接用分发的 .tgz
dsh plugin --profile demo add ./dsh-data-analysis-1.0.0.tgz
```

安装后 profile 的 `dsh.profile.bundles` 会追加 `dsh-data-analysis`。

## 启动

```bash
dsh --profile demo            # 启动 Web UI（默认 http://127.0.0.1:3080）
```

验证插件已加载：

```bash
dsh --profile demo --dump-config     # 应出现 "# == dsh-data-analysis" 配置层
```

打开 Web UI 后：
- 模型会收到 catalog，包含 Skill **`data-analysis`**（kebab-case、rank 600 的 bundled skill）；调用 `skill({name:"data-analysis"})` 可加载完整工作台指令。
- 模型可直接调用工具 **`datakit`**（参数 `args` 数组 + 可选 `cwd`），例如 `datakit(["selftest"])`。

> 说明：`index.js`（Skill 注册）与 `tool.js`（datakit 工具注册）是 `cordis.patch.yml` 中**两行独立插件行**。即使宿主没有 `tools` 服务或 `@deepseek-ai/dsh-tools` 无法解析，Skill 行仍会生效。

## 用样例跑完任务并核对结果

先设一个变量指向引擎（ZIP 解压后所在目录）：

```bash
cd dsh-data-analysis
DK="python3 skills/data-analysis/scripts/datakit.py"
```

引擎自检（5 项冒烟 + stat 内核 55 项）：

```bash
$DK selftest
# -> status: pass, summary: selftest 5/5 passed
```

端到端流水线（样例在 `samples/`，案例：两剂量组血药浓度 ng/mL 对比，n=12/12）：

```bash
# 1) 数据剖析：字段类型/缺失率/异常
$DK profile --csv samples/raw.csv --out artifacts/01_profile/profile.json

# 2) 按外置规则清洗（留痕，行数守恒）
$DK clean --csv samples/raw.csv --rules samples/rules.json --out artifacts/03_clean/cleaned.csv

# 3) 统计分析：选检验 + 算效应量/CI
$DK recommend --csv artifacts/03_clean/cleaned.csv --spec samples/analysis.json --out artifacts/06_recommend/rec.json
$DK infer --csv artifacts/03_clean/cleaned.csv --spec samples/analysis.json --out artifacts/07_infer/infer_result.json

# 4) 可视化：选图型 + 渲染 + 可读性
$DK vizspec --csv artifacts/03_clean/cleaned.csv --spec samples/viz.json --out artifacts/08_viz/chart_spec.json
$DK render --spec artifacts/08_viz/chart_spec.json --out artifacts/08_viz/chart.svg
$DK readability --manifest samples/manifest.json --out artifacts/08_viz/readability.json

# 5) 端到端流水线（五段串通留痕）
$DK pipeline --config samples/pipeline.json --out artifacts/09_pipeline/run.json
$DK impact --run artifacts/09_pipeline/run.json --out artifacts/09_pipeline/impact.json
$DK report --run artifacts/09_pipeline/run.json --template samples/report.md --out artifacts/09_pipeline/final.md

# 6) 交付总闸：五要点+产物哈希+状态诚实
$DK audit --result artifacts/09_audit/result.json
```

以上每一步的实际输出都已保存在 `artifacts/`（`00_selftest` … `11_gain`），可与本地重跑结果比对。

样例的关键真实数字：行数瀑布 27→24（3 步留痕）；Welch t **t(20.184)=−7.7385，p=1.824e-07，g=−3.050（95%CI [−4.237,−1.863]）**；render 回读 pass；readability 最小字号 7.2pt@85mm 达标。

回归测试（55 项，18 命令 × 正向零误杀 + 变异必命中 + 鲁棒性）：

```bash
python3 skills/data-analysis/bench/bench_run.py     # -> PASS 55/55
```

完整任务序列与判据→命令映射见 `skills/data-analysis/SKILL.md`；samples↔artifacts 对照与复现数字见 `skills/data-analysis/examples/README.md`。

## 复用来源与改进

- **来源**：引擎内核源自本人 2026-12 月赛 analysis 赛道 4 道题的参赛提交（attempt 记录见 `bohrium/competition-p5/plan.json`）；`envelope`/`stat`/`vecdoc` 复用自同系列 dsh-sci-figure / dsh-lit-research 产品。
- **改进**：
  1. 4 份提交各自独立实现的剖析/清洗/统计/可视化/流水线，**去重合并**为单一 CLI `datakit.py`（18 命令）；
  2. 剥离题面专用性，改成通用模板（`templates/`）；
  3. 按「AI 优先、脚本辅助」写工作流——脚本失败给人工接管路径并诚实写 `unchecked`，绝不 traceback；
  4. 修复 bench 与集成测试发现的 3 个真实缺陷（pipekit→vizkit 契约断裂、report 占位符不支持字符串、deliver audit 六要点残留），并固化回归用例；
  5. 新增 DSH bundle 封装（Skill + 工具双形态）。

## 限制（如实声明）

- 引擎离线，只核对你提供的文件：CSV 数据、JSON 规则/spec。不连数据库、不抓远程数据源。
- `recommend`/`infer` 只覆盖经典统计（Welch t / Mann–Whitney U / ANOVA / Kruskal–Wallis / paired t / Wilcoxon）；ML 建模不在范围。
- `render` 只渲染 bar/box/scatter/line/hist；stacked_bar 选型可用 vizspec 记录但拒渲染（标 `CHART_TYPE_UNSUPPORTED` 而非静默降级）。
- 大 CSV 为纯 Python 处理，速度一般；100 万行防护上限。
