# dsh-exp-design —— 可自我核对的实验方案设计工作台（DSH 插件）

实验方案设计插件：核对方案结构完整性（假设/变量/对照/参数/风险）、按检查项体系审查可行性、核验设备材料资源与伦理安全、在真实可行域内优化参数并拟合代理模型、核对实验结果解读的趋势/异常/原因候选，并用**纯标准库**引擎 `expkit` 对全流程做**可复跑的机器判定**——每条判断落到方案的具体章节/参数/清单行、建议参数必落真实可行域、证据必回链来源文件，没有实测的一律写 `unchecked`，**绝不编造参数、报价或证据**。

本包是 **DSH bundle**（组合包），同时提供一个可被模型发现加载的 Skill `exp-design` 和一个可直接调用的工具 `expkit`。

## 交付物（本 ZIP 包含）

| 内容 | 位置 | 说明 |
|-|-|-|
| 插件文件 | 仓库根 `package.json` / `cordis.patch.yml` / `index.js` / `tool.js` / `skills/` | 在 DSH 中安装、运行的全部文件 |
| 脱敏样例 | `samples/` | 可直接复跑的样例输入（酶催化工艺优化案例：方案/清单/优化问题/历史数据/解读输入，11 个文件 + docs/） |
| 实际产物 | `artifacts/` | 用本插件真实跑出的结果：check/controls/params/schedule/risks/review/resources/ethics/verify/fit/optimize/diagnose/replay/interp/trace/audit/gain（含哈希篡改被检出反例） |
| 使用说明 | 本文件 | DSH 版本、安装、启动、复测步骤、来源与改进 |
| 产品文档 | `docs/PRODUCT-DOC.md` / `docs/REQUIREMENTS.md` / `docs/ENGINE-CONTRACT.md` | 需求来源、竞品分析、架构、接口契约 |

## 测试时使用的环境

- **DSH（deepseek-harness）版本**：源码仓库 `deepseek-ai/deepseek-harness`，`@deepseek-ai/dsh-base` **0.2.3-alpha.3**（`cordis 插件框架；`dsh-skill` / `dsh-tool-skill` 同版本）。本插件 `engines.dsh` 声明 `>=0.2.0 <0.3.0`。
- **Node.js**：≥ 20（开发于 v26）。
- **Python**：≥ 3.8（引擎纯标准库，**零第三方依赖、零网络**；开发于 3.12）。
- **需要安装/配置什么**：无第三方 Python 依赖；引擎只要求系统有 `python3`。Node 侧 DSH 自带的 peer 依赖由宿主提供。

## 安装

本包含 `dsh.bundle` 声明，无构建步骤（纯 JS 入口 + Python 脚本），以下任一方式均可，**都不需要 pnpm 构建授权**：

```bash
# 方式一：本地目录安装（推荐）
dsh plugin --profile demo add ./dsh-exp-design

# 方式二：tarball
pnpm pack          # 或直接用分发的 .tgz
dsh plugin --profile demo add ./dsh-exp-design-1.0.0.tgz
```

## 启动

```bash
dsh --profile demo            # 启动 Web UI（默认 http://127.0.0.1:3080）
```

验证插件已加载：

```bash
dsh --profile demo --dump-config     # 应出现 "# == dsh-exp-design" 配置层
```

打开 Web UI 后：
- 模型会收到 catalog，包含 Skill **`exp-design`**（kebab-case、rank 600 的 bundled skill）；调用 `skill({name:"exp-design"})` 可加载完整工作台指令。
- 模型可直接调用工具 **`expkit`**（参数 `args` 数组 + 可选 `cwd`），例如 `expkit(["selftest"])`。

## 用样例跑完任务并核对结果

先设一个变量指向引擎（ZIP 解压后所在目录）：

```bash
cd dsh-exp-design
EK="python3 skills/exp-design/scripts/expkit.py"
```

引擎自检（5 项冒烟 + stat 内核 55 项）：

```bash
$EK selftest
# -> status: pass, summary: selftest 5/5 passed
```

方案设计自查 + 审查（样例在 `samples/`，酶催化工艺优化）：

```bash
# 1) 结构完整性核对
$EK check --protocol samples/proto.json --out artifacts/01_check_report.json
# 2) 对照组设计核对
$EK controls --protocol samples/proto.json --out artifacts/02_controls_report.json
# 3) 参数范围与可行域核对
$EK params --protocol samples/proto.json --spec samples/feasible.json --out artifacts/03_params_report.json
# 4) 排期与成本（关键路径 175min，成本 530）
$EK schedule --protocol samples/proto.json --out artifacts/04_schedule.json
# 5) 风险预案核对
$EK risks --protocol samples/proto.json --out artifacts/05_risks.json
# 6) 检查项体系审查
$EK review --protocol samples/proto.json --out artifacts/06_review.json
# 7) 资源核验（四态 1/1/1/1）
$EK resources --protocol samples/proto.json --inventory samples/inventory.json --out artifacts/07_resources.json
# 8) 伦理安全核对
$EK ethics --protocol samples/proto.json --rules samples/ethics_rules.json --out artifacts/08_ethics.json
# 9) 证据回链核验
$EK verify --result samples/evidence.json --source-root samples/docs --out artifacts/09_verify.json
```

参数优化与结果解读：

```bash
# 10) 代理模型拟合（R²=1.0）
$EK fit --data samples/history.json --out artifacts/10_model.json
# 11) 可行域参数优化（推荐温度 250/时间 120，预测产率 88%）
$EK optimize --problem samples/problem.json --tradeoffs --out artifacts/11_optimize_result.json
# 12) 不可行域诊断
$EK diagnose --problem samples/problem.json --out artifacts/12_diagnosis.json
# 13) 优化可复跑核对
$EK replay --problem samples/problem.json --result artifacts/11_optimize_result.json
# 14) 结果解读核对
$EK interp --result samples/interp_input.json --data samples/data.csv --out artifacts/14_interp.json
# 15) 解读溯源核对
$EK trace --interp samples/interp_input.json --source-root samples --out artifacts/15_trace.json
# 16) 交付总闸
$EK audit --result samples/result.json
```

以上每一步的实际输出都已保存在 `artifacts/`（`00_selftest.json` … `17_gain.json`），可与本地重跑结果比对。`artifacts/16_audit_TAMPERED_detected.json` 是反例：把 result.json 某产物哈希改成 64 个 0 后，audit 命中 `ARTIFACT_HASH_MISMATCH` + `STATUS_DISHONEST`。

回归测试（40 项，19 命令 × 正向零误杀 + 变异必命中 + 鲁棒性）：

```bash
python3 skills/exp-design/bench/bench_run.py     # -> PASS 40/40
```

完整任务序列与判据→命令映射见 `skills/exp-design/SKILL.md`；samples↔artifacts 对照与复现数字见 `skills/exp-design/examples/README.md`。

## 复用来源与改进

- **来源**：引擎内核源自本人 2026-12 月赛 experiment 赛道 4 道题的参赛提交（attempt 记录见 `bohrium/competition-p5/plan.json`）；`envelope`/`stat` 复用自同系列 dsh-sci-figure / dsh-lit-research 产品。
- **改进**：
  1. 4 份提交各自独立实现的方案检查/审查/优化/解读，**去重合并**为单一 CLI `expkit.py`（19 命令）；
  2. 剥离题面专用性，改成通用模板（`templates/`）；
  3. 按「AI 优先、脚本辅助」写工作流——脚本失败给人工接管路径并诚实写 `unchecked`，绝不 traceback；
  4. 修复 bench 发现的 1 个真实缺陷（schedule 对整数 parallel_group 崩溃，按模板原样造方案必炸），并固化回归用例；
  5. 新增 DSH bundle 封装（Skill + 工具双形态）。

## 限制（如实声明）

- 引擎离线，只核对你提供的文件：方案/清单/优化问题/数据。不连设备实时状态、不抓远程数据源。
- `optimize`/`fit` 只覆盖线性+交互项的代理模型（纯 Python 最小二乘）；高阶/非参数模型不在范围。
- 证据 locator 支持行号/页码/条目编号；PDF/图片证据需先转文本。
- 网格点 20 万上限（拒静默截断）；大 JSON 16MiB 防护上限。
