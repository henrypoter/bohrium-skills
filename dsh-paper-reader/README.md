# dsh-paper-reader —— 可自我核对的文献精读工作台（DSH 插件）

文献精读核对插件：核对解析结构保真（章节/公式/图表）、译文保真（数字/单位/否定/限定保留）、多文档比较（字段来源/可比性/冲突归因）、论文复现分级（清单/容差/分级一致）、知识单元构建（断言/图谱证据回链），并用**纯标准库**引擎 `readkit` 对全流程做**可复跑的机器判定**——每条判定回链原文行号、证据逐字回查，没有实测的一律写 `unchecked`，**绝不编造解析结果、证据或来源**。

本包是 **DSH bundle**（组合包），同时提供一个可被模型发现加载的 Skill `paper-reader` 和一个可直接调用的工具 `readkit`。

## 交付物（本 ZIP 包含）

| 内容 | 位置 | 说明 |
|-|-|-|
| 插件文件 | 仓库根 `package.json` / `cordis.patch.yml` / `index.js` / `tool.js` / `skills/` | 在 DSH 中安装、运行的全部文件 |
| 脱敏样例 | `samples/` | 可直接复跑的样例输入（合金热处理论文精读案例：41 个文件，含干净版与变异版对照输入） |
| 实际产物 | `artifacts/` | 用本插件真实跑出的结果：parse/formula/chart/translate/glossary/compare/align/conflict/repro/reprodiff/nanopub/kgcheck/kgquery/audit/gain（14 干净版 exit 0 + 13 变异版 exit 1 对照 + 哈希篡改被检出反例；`RUNS.md` 记录全部真实命令与退出码） |
| 使用说明 | 本文件 | DSH 版本、安装、启动、复测步骤、来源与改进 |
| 产品文档 | `docs/PRODUCT-DOC.md` / `docs/REQUIREMENTS.md` / `docs/ENGINE-CONTRACT.md` | 需求来源、竞品分析、架构、接口契约 |

## 测试时使用的环境

- **DSH（deepseek-harness）版本**：源码仓库 `deepseek-ai/deepseek-harness`，`@deepseek-ai/dsh-base` **0.2.3-alpha.3**。本插件 `engines.dsh` 声明 `>=0.2.0 <0.3.0`。
- **Node.js**：≥ 20（开发于 v26）。
- **Python**：≥ 3.8（引擎纯标准库，**零第三方依赖、零网络**；开发于 3.12）。
- **需要安装/配置什么**：无第三方 Python 依赖；引擎只要求系统有 `python3`。

## 安装

```bash
# 方式一：本地目录安装（推荐，无构建步骤，免 pnpm 授权）
dsh plugin --profile demo add ./dsh-paper-reader

# 方式二：tarball
pnpm pack
dsh plugin --profile demo add ./dsh-paper-reader-1.0.0.tgz
```

## 启动

```bash
dsh --profile demo            # 启动 Web UI（默认 http://127.0.0.1:3080）
dsh --profile demo --dump-config     # 应出现 "# == dsh-paper-reader" 配置层
```

打开 Web UI 后：
- 模型会收到 catalog，包含 Skill **`paper-reader`**；调用 `skill({name:"paper-reader"})` 可加载完整工作台指令。
- 模型可直接调用工具 **`readkit`**（参数 `args` 数组 + 可选 `cwd`），例如 `readkit(["selftest"])`。

## 用样例跑完任务并核对结果

```bash
cd dsh-paper-reader
RK="python3 skills/paper-reader/scripts/readkit.py"
$RK selftest       # -> selftest 4/4 passed
```

解析与公式核对（样例在 `samples/`，合金热处理论文）：

```bash
$RK parse --extract samples/extract_ok.json --source samples/src.txt --out artifacts/01_parse_ok_report.json
$RK formula --formulas samples/formulas_ok.json --source samples/src.txt --numeric --out artifacts/02_formula_ok_report.json
$RK chart --chart samples/chart_ok.json --source samples/src.txt --out artifacts/03_chart_ok_report.json
```

翻译与多文档比较：

```bash
$RK translate --source samples/en.txt --translation samples/zh_ok.txt --out artifacts/04_translate_ok_report.json
$RK glossary --translation samples/zh_ok.txt --glossary samples/glossary.json --out artifacts/05_glossary_report.json
$RK compare --fields samples/fields.json --papers samples/papers_ok --out artifacts/06_compare_report.json
$RK align --matrix samples/matrix_ok.json --out artifacts/07_align_report.json
$RK conflict --claims samples/claims_ok.json --papers samples/papers_ok --out artifacts/08_conflict_report.json
```

复现与知识单元：

```bash
$RK repro --checklist samples/checklist_ok.json --paper samples/src.txt --out artifacts/09_repro_report.json
$RK reprodiff --report samples/repro_ok.json --out artifacts/10_reprodiff_report.json
$RK nanopub --assertions samples/assertions_ok.json --source samples/src.txt --out artifacts/11_nanopub_report.json
$RK kgcheck --graph samples/graph_ok.json --papers samples/papers_ok --out artifacts/12_kgcheck_report.json
$RK kgquery --graph samples/graph_ok.json --query samples/query_ok.json --out artifacts/13_kgquery_report.json
```

交付前最后一道闸：

```bash
$RK audit --result samples/result.json
```

每步的实际输出都已保存在 `artifacts/`。变异版输入（`*_bad`/无 `_ok` 后缀）演示拦截能力（exit 1），干净版证明正向零误杀（exit 0）；`artifacts/RUNS.md` 记录全部真实命令与退出码。

回归测试（46 项，17 命令 × 正向零误杀 + 变异必命中 + 鲁棒性）：

```bash
python3 skills/paper-reader/bench/bench_run.py     # -> PASS 46/46
```

完整任务序列与判据→命令映射见 `skills/paper-reader/SKILL.md`；对照与复现数字见 `skills/paper-reader/examples/README.md`。

## 复用来源与改进

- **来源**：引擎内核源自本人 2026-12 月赛 reading 赛道 9 道题中 8 道的参赛提交（q7 与 dsh-data-analysis 重叠未重复收录）；`envelope`/`stat` 复用自同系列产品族。
- **改进**：
  1. 8 份提交分散的解析/翻译/比较/复现/图谱工具**去重合并**为单一 CLI `readkit.py`（17 命令）；
  2. 剥离题面专用性，改成通用模板（`templates/`）；
  3. 确立「AI 抽取、引擎核对」分工：解析/翻译/建图由 AI 完成，核对可复跑；
  4. 公式数值核验采用受限命名空间表达式契约（安全求值）；参考实现的 6 处缺陷（子串假阳性/log 底数不一致/偏移错位等）在本实现中均已规避；
  5. 新增 DSH bundle 封装（Skill + 工具双形态）。

## 限制（如实声明）

- 引擎离线，只核对你提供的文件：不解析 PDF/图片二进制（先落成文本/JSON），不做 OCR。
- 公式数值核验需 formulas.json 提供 `numeric_check.expression`（受限命名空间求值）；不解析 LaTeX 公式本体。
- 启发式命中（串栏/复合断言/相似节点）是候选判定，须人工研判定夺。
- 调度器小瑕疵：`--out` 已存在时 audit 不覆盖旧信封；gain 产物靠 stdout 重定向。
