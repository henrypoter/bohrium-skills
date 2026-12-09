# dsh-acad-review —— 可自我核对的学术审查工作台（DSH 插件）

学术审查插件：核对稿件的引用支持（完整/部分/不支持/无法判定）、证据定位（页/段/句/图表条目）、方法学匹配（设计/变量/检验/样本量）、数值一致性（正文 vs 表格 vs 摘要）、论证逻辑（跳跃/循环/以偏概全/相关当因果）、严重度分级与学术规范，并用**纯标准库**引擎 `revkit` 对全流程做**可复跑的机器判定**——每条意见落到原文具体位置、判定与引文语义一致、复核按记录可重跑得到同一批结论，没有实测的一律写 `unchecked`，**绝不编造引文、定位或判定**。

本包是 **DSH bundle**（组合包），同时提供一个可被模型发现加载的 Skill `acad-review` 和一个可直接调用的工具 `revkit`。

## 交付物（本 ZIP 包含）

| 内容 | 位置 | 说明 |
|-|-|-|
| 插件文件 | 仓库根 `package.json` / `cordis.patch.yml` / `index.js` / `tool.js` / `skills/` | 在 DSH 中安装、运行的全部文件 |
| 脱敏样例 | `samples/` | 可直接复跑的样例输入（药物 P 队列研究稿件案例：12 个文件） |
| 实际产物 | `artifacts/` | 用本插件真实跑出的结果：verify/locate/provenance/align/preflight/statcheck/power/claims/logic/sevcheck/compliance/coverage/gate/audit/gain（含哈希篡改被检出反例） |
| 使用说明 | 本文件 | DSH 版本、安装、启动、复测步骤、来源与改进 |
| 产品文档 | `docs/PRODUCT-DOC.md` / `docs/REQUIREMENTS.md` / `docs/ENGINE-CONTRACT.md` | 需求来源、竞品分析、架构、接口契约 |

## 测试时使用的环境

- **DSH（deepseek-harness）版本**：源码仓库 `deepseek-ai/deepseek-harness`，`@deepseek-ai/dsh-base` **0.2.3-alpha.3**（`cordis` 插件框架；`dsh-skill` / `dsh-tool-skill` 同版本）。本插件 `engines.dsh` 声明 `>=0.2.0 <0.3.0`。
- **Node.js**：≥ 20（开发于 v26）。
- **Python**：≥ 3.8（引擎纯标准库，**零第三方依赖、零网络**；开发于 3.12）。
- **需要安装/配置什么**：无第三方 Python 依赖；引擎只要求系统有 `python3`。Node 侧 DSH 自带的 peer 依赖由宿主提供。

## 安装

本包含 `dsh.bundle` 声明，无构建步骤（纯 JS 入口 + Python 脚本），以下任一方式均可，**都不需要 pnpm 构建授权**：

```bash
# 方式一：本地目录安装（推荐）
dsh plugin --profile demo add ./dsh-acad-review

# 方式二：tarball
pnpm pack          # 或直接用分发的 .tgz
dsh plugin --profile demo add ./dsh-acad-review-1.0.0.tgz
```

## 启动

```bash
dsh --profile demo            # 启动 Web UI（默认 http://127.0.0.1:3080）
```

验证插件已加载：

```bash
dsh --profile demo --dump-config     # 应出现 "# == dsh-acad-review" 配置层
```

打开 Web UI 后：
- 模型会收到 catalog，包含 Skill **`acad-review`**（kebab-case、rank 600 的 bundled skill）；调用 `skill({name:"acad-review"})` 可加载完整工作台指令。
- 模型可直接调用工具 **`revkit`**（参数 `args` 数组 + 可选 `cwd`），例如 `revkit(["selftest"])`。

## 用样例跑完任务并核对结果

先设一个变量指向引擎（ZIP 解压后所在目录）：

```bash
cd dsh-acad-review
RK="python3 skills/acad-review/scripts/revkit.py"
```

引擎自检（4 项冒烟 + stat 内核 55 项）：

```bash
$RK selftest
# -> status: pass, summary: selftest 4/4 passed
```

引用与事实核验（样例在 `samples/`，药物 P 队列研究稿件）：

```bash
# 1) 引用支持判定（四态 + OVERCLAIM 拦截）
$RK verify --claims samples/claims.json --manuscript samples/ms.txt --sources samples/src --out artifacts/01_verify_report.json
# 2) 证据定位（可回查定位串）
$RK locate --claims samples/claims.json --manuscript samples/ms.txt --sources samples/src --out artifacts/02_locate_report.json
# 3) 来源可靠性（撤稿必拦/预印本标记）
$RK provenance --claims samples/claims.json --registry samples/registry.json --out artifacts/03_provenance_report.json
# 4) 预印本 vs 正式版差异
$RK align --claims samples/claims.json --registry samples/registry.json --out artifacts/04_align_report.json
```

方法学审查：

```bash
$RK preflight --manuscript samples/ms.txt --manifest samples/manifest.json --out artifacts/05_preflight_report.json
$RK statcheck --manuscript samples/ms.txt --tables samples/tables.json --out artifacts/06_statcheck_report.json
$RK power --manuscript samples/ms.txt --spec samples/power.json --out artifacts/07_power_report.json
```

论证逻辑与规范：

```bash
$RK claims --manuscript samples/ms.txt --claims samples/claims_list.json --out artifacts/08_claims_report.json
$RK logic --manuscript samples/ms.txt --out artifacts/09_logic_report.json
$RK sevcheck --review samples/review.json --out artifacts/10_sev_report.json
$RK compliance --manuscript samples/ms.txt --require samples/require.json --out artifacts/11_compliance_report.json
```

交付前最后一道闸：

```bash
$RK coverage --result samples/result.json
$RK gate --result samples/result.json
$RK audit --result samples/result.json
```

以上每一步的实际输出都已保存在 `artifacts/`（`00_selftest.json` … `15_gain.json`），可与本地重跑结果比对。样例故意埋的变异（C2 OVERCLAIM、S3 撤稿、相关当因果）产生的违例信封是演示拦截能力的正常产物，如实保留；`artifacts/14_audit_TAMPERED_detected.json` 是哈希篡改反例。

回归测试（46 项，17 命令 × 正向零误杀 + 变异必命中 + 鲁棒性）：

```bash
python3 skills/acad-review/bench/bench_run.py     # -> PASS 46/46
```

完整任务序列与判据→命令映射见 `skills/acad-review/SKILL.md`；samples↔artifacts 对照与复现数字见 `skills/acad-review/examples/README.md`。

## 复用来源与改进

- **来源**：引擎内核源自本人 2026-12 月赛 review 赛道 3 道题的参赛提交（attempt 记录见 `bohrium/competition-p5/plan.json`）；`envelope`/`stat` 复用自同系列 dsh-sci-figure / dsh-lit-research 产品。
- **改进**：
  1. 3 份提交各自独立实现的引用核验/方法学审查/逻辑审查，**去重合并**为单一 CLI `revkit.py`（17 命令）；
  2. 剥离题面专用性，改成通用模板（`templates/`）；
  3. 按「AI 优先、脚本辅助」写工作流——脚本失败给人工接管路径并诚实写 `unchecked`，绝不 traceback；
  4. 修复 bench 发现的 3 个真实缺陷（拉丁字母变量名相关当因果漏报、preflight 忽略 manifest 研究问题类型字段、gain 的 measured_by 笔误），并固化回归用例；
  5. 新增 DSH bundle 封装（Skill + 工具双形态）。

## 限制（如实声明）

- 引擎离线，只核对你提供的文件：稿件/来源/登记册。不连 Crossref/PubMed、不自动抓取引用元数据。
- 逻辑命中（LOGIC_LEAP/CORRELATION_AS_CAUSATION 等）是**启发式候选**，须人工研判定夺，不当自动评审结论。
- 章节识别依赖"摘要/引言/方法/结果/讨论"标题行；无标题稿件跨章节核查降级为 unchecked。
- 预印本 vs 正式版比对依赖 registry 提供两版文本路径；不提供时降级为 unchecked。
