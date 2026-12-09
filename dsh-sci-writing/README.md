# dsh-sci-writing —— 可自我核对的学术写作工作台（DSH 插件）

学术写作核对插件：核对改写保真（数字/否定/强度/引用不漂移）、AI 特征语境判别（功能句不误伤）、冗余防御性表达检测（必要限定受保护）、LaTeX 源与编译诊断、中英术语一致性，并用**纯标准库**引擎 `writekit` 对全流程做**可复跑的机器判定**——每条判定落到原文行号、引文逐字回查、保护项不擅动，没有实测的一律写 `unchecked`，**绝不编造事实、引文或改写依据**。

本包是 **DSH bundle**（组合包），同时提供一个可被模型发现加载的 Skill `sci-writing` 和一个可直接调用的工具 `writekit`。

## 交付物（本 ZIP 包含）

| 内容 | 位置 | 说明 |
|-|-|-|
| 插件文件 | 仓库根 `package.json` / `cordis.patch.yml` / `index.js` / `tool.js` / `skills/` | 在 DSH 中安装、运行的全部文件 |
| 脱敏样例 | `samples/` | 可直接复跑的样例输入（催化剂论文改写案例：原文/改写/事实底稿/术语表/TeX 源/编译日志等 19 个文件） |
| 实际产物 | `artifacts/` | 用本插件真实跑出的结果：fidelity/claims/citeaudit/quote/scope/structure/context/defense/boundary/texlint/texdiag/texenv/terms/audit/gain（含干净改写零误杀对照与哈希篡改被检出反例） |
| 使用说明 | 本文件 | DSH 版本、安装、启动、复测步骤、来源与改进 |
| 产品文档 | `docs/PRODUCT-DOC.md` / `docs/REQUIREMENTS.md` / `docs/ENGINE-CONTRACT.md` | 需求来源、竞品分析、架构、接口契约 |

## 测试时使用的环境

- **DSH（deepseek-harness）版本**：源码仓库 `deepseek-ai/deepseek-harness`，`@deepseek-ai/dsh-base` **0.2.3-alpha.3**（`cordis` 插件框架；`dsh-skill` / `dsh-tool-skill` 同版本）。本插件 `engines.dsh` 声明 `>=0.2.0 <0.3.0`。
- **Node.js**：≥ 20（开发于 v26）。
- **Python**：≥ 3.8（引擎纯标准库，**零第三方依赖、零网络**；开发于 3.12）。
- **需要安装/配置什么**：无第三方 Python 依赖；引擎只要求系统有 `python3`。texdiag 只解析你提供的编译日志，不调用 LaTeX 编译器。

## 安装

```bash
# 方式一：本地目录安装（推荐，无构建步骤，免 pnpm 授权）
dsh plugin --profile demo add ./dsh-sci-writing

# 方式二：tarball
pnpm pack
dsh plugin --profile demo add ./dsh-sci-writing-1.0.0.tgz
```

## 启动

```bash
dsh --profile demo            # 启动 Web UI（默认 http://127.0.0.1:3080）
dsh --profile demo --dump-config     # 应出现 "# == dsh-sci-writing" 配置层
```

打开 Web UI 后：
- 模型会收到 catalog，包含 Skill **`sci-writing`**；调用 `skill({name:"sci-writing"})` 可加载完整工作台指令。
- 模型可直接调用工具 **`writekit`**（参数 `args` 数组 + 可选 `cwd`），例如 `writekit(["selftest"])`。

## 用样例跑完任务并核对结果

```bash
cd dsh-sci-writing
WK="python3 skills/sci-writing/scripts/writekit.py"
$WK selftest       # -> selftest 4/4 passed
```

改写保真核对（样例在 `samples/`，催化剂论文片段）：

```bash
# 1) 保真比对（rw.txt 埋了数字漂移/否定丢失/强度升级，必拦）
$WK fidelity --source samples/src.txt --rewrite samples/rw.txt --evidence --out artifacts/fidelity_report.json
# 2) 干净改写对照（rw_clean.txt 只改善表达，零误杀）
$WK fidelity --source samples/src.txt --rewrite samples/rw_clean.txt --out artifacts/fidelity_clean_report.json
# 3) 引文逐字回查
$WK quote --rewrite samples/rw.txt --materials samples/mats --out artifacts/quote_report.json
# 4) 锁定范围核对
$WK scope --original samples/src.txt --edited samples/rw_clean.txt --rules samples/rules.json --out artifacts/scope_report.json
```

事实与结构核对：

```bash
$WK claims --manuscript samples/ms.txt --facts samples/facts.json --out artifacts/claims_report.json
$WK citeaudit --manuscript samples/ms.txt --bibliography samples/refs.json --out artifacts/cite_report.json
$WK structure --manuscript samples/ms.txt --out artifacts/structure_report.json
```

语境判别与冗余清理：

```bash
$WK context --manuscript samples/ms.txt --candidates samples/cand.json --out artifacts/08_context_report.json
$WK defense --manuscript samples/ms.txt --protect samples/protect.json --out artifacts/09_defense_report.json
$WK boundary --manuscript samples/ms.txt --edits samples/edits.json --out artifacts/10_boundary_report.json
```

LaTeX 与术语：

```bash
$WK texlint --source samples/main.tex --out artifacts/texlint_report.json
$WK texdiag --log samples/compile.log --source samples/main.tex --out artifacts/texdiag_report.json
$WK texenv --source samples/main.tex --out artifacts/texenv_report.json
$WK terms --manuscript samples/ms.txt --termlib samples/terms.json --out artifacts/terms_report.json
```

交付前最后一道闸：

```bash
$WK audit --result samples/result.json
```

以上每步的实际输出都已保存在 `artifacts/`（`00_selftest.json` … `17_gain.json`）。样例故意埋的变异（数字漂移/否定丢失/强度升级/误判功能句/环境不配对等）产生的违例信封是演示拦截能力的正常产物；`artifacts/16_audit_TAMPERED_detected.json` 是哈希篡改反例。

回归测试（55 项，17 命令 × 正向零误杀 + 变异必命中 + 鲁棒性 + --out 落盘回归）：

```bash
python3 skills/sci-writing/bench/bench_run.py     # -> PASS 55/55
```

完整任务序列与判据→命令映射见 `skills/sci-writing/SKILL.md`；samples↔artifacts 对照与复现数字见 `skills/sci-writing/examples/README.md`。

## 复用来源与改进

- **来源**：引擎内核源自本人 2026-12 月赛 writing 赛道 8 道题的参赛提交（attempt 记录见 `bohrium/competition-p5/plan.json`）；`envelope`/`stat` 复用自同系列产品族。
- **改进**：
  1. 8 份提交分散的保真/语境/LaTeX/术语工具**去重合并**为单一 CLI `writekit.py`（17 命令）；
  2. 剥离题面专用性，改成通用模板（`templates/`）；
  3. 按「AI 改写、引擎核对」分工写工作流——改写是 AI 主场，核对必须可复跑；
  4. 修复 bench 发现的 1 个真实缺陷（stylekit 三命令忽略 `--out` 不落盘报告），并固化回归用例；参考实现的 6 处缺陷（死代码/参数解析裸异常/locator 契约不一致等）在本实现中均已规避；
  5. 新增 DSH bundle 封装（Skill + 工具双形态）。

## 限制（如实声明）

- 引擎离线，只核对你提供的文件。texdiag 只解析编译日志，不调用 LaTeX 编译器。
- 语境/冗余类命中是**启发式候选**，须人工研判定夺（每条报告含 metrics.boundary 声明）。
- 保真比对的术语漂移项为字符重叠启发式，记 unchecked 不拦。
- 非中英文稿件的词表覆盖有限，走 unchecked。
