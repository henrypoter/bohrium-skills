# dsh-lit-research —— 可自我核对的深度研究与文献综述工作台（DSH 插件）

深度研究与文献综述插件：把研究问题拆成可独立检索的子问题并规划检索、对文献做两轮筛选与质量评价、把每条结论回链到具体文献段落、分析研究趋势与主题演化、评估选题创新性与可行性，并用**纯标准库**引擎 `litkit` 对全流程做**可复跑的机器判定**——每条引文逐字回原文、每个计数真算、每个判断留证据，没有实测的一律写 `unchecked`，**绝不编造引文或计数**。

本包是 **DSH bundle**（组合包），同时提供一个可被模型发现加载的 Skill `lit-research` 和一个可直接调用的工具 `litkit`。

## 交付物（本 ZIP 包含）

| 内容 | 位置 | 说明 |
|-|-|-|
| 插件文件 | 仓库根 `package.json` / `cordis.patch.yml` / `index.js` / `tool.js` / `skills/` | 在 DSH 中安装、运行的全部文件 |
| 脱敏样例 | `samples/` | 可直接复跑的样例输入（一个完整研究案例：NSCLC 免疫治疗 vs 化疗，16 个文件） |
| 实际产物 | `artifacts/` | 用本插件真实跑出的结果：decompose/plan/quote/matrix/screen/kappa/quality/trend/assess/audit（含哈希篡改被检出的反例） |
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
dsh plugin --profile demo add ./dsh-lit-research

# 方式二：tarball
pnpm pack          # 或直接用分发的 .tgz
dsh plugin --profile demo add ./dsh-lit-research-1.0.0.tgz
```

安装后 profile 的 `dsh.profile.bundles` 会追加 `dsh-lit-research`。

## 启动

```bash
dsh --profile demo            # 启动 Web UI（默认 http://127.0.0.1:3080）
```

验证插件已加载：

```bash
dsh --profile demo --dump-config     # 应出现 "# == dsh-lit-research" 配置层
```

打开 Web UI 后：
- 模型会收到 catalog，包含 Skill **`lit-research`**（kebab-case、rank 600 的 bundled skill）；调用 `skill({name:"lit-research"})` 可加载完整工作台指令。
- 模型可直接调用工具 **`litkit`**（参数 `args` 数组 + 可选 `cwd`），例如 `litkit(["selftest"])`。

> 说明：`index.js`（Skill 注册）与 `tool.js`（litkit 工具注册）是 `cordis.patch.yml` 中**两行独立插件行**。即使宿主没有 `tools` 服务或 `@deepseek-ai/dsh-tools` 无法解析，Skill 行仍会生效，只是 litkit 工具行不注册——保证核心能力不被阻断。

## 用样例跑完任务并核对结果

先设一个变量指向引擎（ZIP 解压后所在目录）：

```bash
cd dsh-lit-research
LK="python3 skills/lit-research/scripts/litkit.py"
```

引擎自检（7 项冒烟 + stat 内核 55 项）：

```bash
$LK selftest
# -> status: pass, summary: selftest 7/7 passed
```

深度研究全流程（样例在 `samples/`，案例：免疫检查点抑制剂 vs 化疗对 NSCLC 的 PFS，2015-2024）：

```bash
# 1) 问题拆解：六要素槽位全识别、6 子问题 DAG 无环
$LK decompose --question samples/question.txt --out artifacts/plan.json

# 2) 检索规划：布尔语法+字段前缀+停止条件+拓扑调度
$LK plan --plan artifacts/plan.json --out artifacts/search_plan.json

# 3) 引文逐字回原文：6/6 命中带行号
$LK quote --source samples/sources --claims samples/claims.json

# 4) 证据矩阵：结论↔证据↔子问题回链、冲突双向披露
$LK matrix --plan artifacts/plan.json --evidence samples/evidence.json --out artifacts/matrix.md

# 5) 两轮筛选：去重+PRISMA 闭合（样例故意埋 2 条重复演示拦截）
$LK screen --corpus samples/corpus.jsonl --criteria samples/criteria.json --out artifacts/screen_log.json

# 6) 双判定一致率：kappa=0.25（3 条分歧，引擎提示 κ<0.6 须裁决）
$LK kappa --a samples/screener_A.jsonl --b samples/screener_B.jsonl

# 7) 质量评价：逐维判定+引文逐字核验+加权总分
$LK quality --included samples/included.jsonl --scale samples/scale.json --out artifacts/quality.json

# 8) 趋势分析：拐点 2017、主题演化、代表作、空白带排除证据
$LK trend --corpus samples/trend_corpus.jsonl --themes --canon --gaps --out artifacts/trend.json

# 9) 选题评估四子命令
$LK assess question --input samples/assess_question.json --out artifacts/assess_question.json
$LK assess compare --input samples/assess_compare.json --out artifacts/assess_compare.json
$LK assess novelty --input samples/assess_novelty.json --out artifacts/assess_novelty.json
$LK assess feasibility --input samples/assess_feasibility.json --out artifacts/assess_feasibility.json

# 10) 交付总闸：六要点+产物哈希+状态诚实
$LK audit --result artifacts/result.json
```

以上每一步的实际输出都已保存在 `artifacts/`（`00_selftest.json` … `09_audit.json`），可与本地重跑结果比对。`artifacts/09_audit_TAMPERED_detected.json` 是反例：把 result.json 里 matrix 的 sha256 改成 64 个 0 后，audit 命中 `ARTIFACT_HASH_MISMATCH` + `STATUS_DISHONEST`。

样例的关键真实数字：kappa=0.25（n=8，3 条分歧）；PRISMA 8→去重 6→TA 3/3→FT 2/1→纳入 2；质量评价 2 篇均 high；趋势拐点 2017（acceleration）；代表作 top10%=3 篇早晚期均覆盖。

回归测试（62 项，14 命令 × 正向零误杀 + 变异必命中 + 鲁棒性）：

```bash
python3 skills/lit-research/bench/bench_run.py     # -> PASS 62/62
```

完整任务序列与判据→命令映射见 `skills/lit-research/SKILL.md`；samples↔artifacts 对照与复现数字见 `skills/lit-research/examples/README.md`；最小 5 步示例见 `skills/lit-research/examples/minimal.md`。

## 复用来源与改进

- **来源**：引擎内核源自本人 2026-12 月赛 research 赛道 4 道题的参赛提交（attempt 记录见 `bohrium/competition-p5/plan.json`）+ 插件赛道 dec-plugins-q2 的 Cohen's kappa 实现；`envelope`/`stat` 复用自同系列 dsh-sci-figure 产品。
- **改进**：
  1. 4 份提交各自独立实现的去重/PRISMA/质量评价/引文回查，**去重合并**为单一 `review`/`evidence` 模块；`assess` 的五槽位/比较矩阵/创新四分类/可行性状态机统一为单命令四子模式；
  2. 统一为单个 CLI `litkit.py`（14 个命令），统一 JSON 信封与退出码语义；
  3. 剥离题面专用性（固定案例编号/文件名），改成通用模板（`templates/`）；
  4. 按「AI 优先、脚本辅助」写工作流——脚本失败给出人工接管路径并诚实写 `unchecked`，绝不 traceback（对应 12 月赛 4 道 0 分题的根因修复）；
  5. 修复 bench 发现的 2 个真实缺陷（`spec` 模板的 dict 形态 criteria test 被 str() 化后静默误判；quality 量表 levels 无显式 score 时按列表序号派分，把 high 写在第一位会得 0 分完全反向），并在 bench 各固化回归用例；
  6. 新增 DSH bundle 封装（Skill + 工具双形态）。

## 限制（如实声明）

- 引擎离线，只核对你提供的材料：不抓取付费库全文、不解析 PDF/图片（你先转文本）、不访问外部数据库。
- `decompose`/`plan` 的槽位与同义词表启发式覆盖常用生物医学词条，未命中领域术语不展开（locator 中可见），未识别走 `unchecked`。
- `novelty` 覆盖判定基于所供 prior 文本的相似度阈值，不构成绝对新颖性证明——输出中明示须人工阅读原文。
- 大语料为纯 Python 处理，速度一般；JSONL 50 万行、文本 16MiB 防护上限。
