# dsh-lit-search —— 可自我核对的文献检索与馆藏管理工作台（DSH 插件）

文献检索核对插件：核对筛选判定依据（三态+纳排条款+摘要证据回查）、覆盖率与漏检分类、多库去重与来源回溯、增量追踪幂等、文献质量分级、专利同族与法律状态，以及馆藏管理（入库哈希、自动分类幂等、问答引用回链、批注沉淀），用**纯标准库**引擎 `seekit` 对全流程做**可复跑的机器判定**——每条判定带依据、证据逐字回查、删除动作受保护，没有实测的一律写 `unchecked`，**绝不编造文献记录、判定理由或证据**。

本包是 **DSH bundle**（组合包），同时提供 Skill `lit-search` 和工具 `seekit`。

## 交付物（本 ZIP 包含）

| 内容 | 位置 | 说明 |
|-|-|-|
| 插件文件 | 仓库根 `package.json` / `cordis.patch.yml` / `index.js` / `tool.js` / `skills/` | 在 DSH 中安装、运行的全部文件 |
| 脱敏样例 | `samples/` | 可复跑样例输入（可降解镁合金心血管支架系统综述 + 个人文献库案例，含干净版/变异版对照） |
| 实际产物 | `artifacts/` | 用本插件真实跑出的结果：screen/rank/coverage/dedup/provenance/increment/quality/patent/archive/classify/qa/notes/audit/gain（13 变异版 exit 1 + 12 干净版 exit 0 + 哈希篡改被检出反例） |
| 使用说明 | 本文件 | DSH 版本、安装、启动、复测步骤、来源与改进 |
| 产品文档 | `docs/PRODUCT-DOC.md` / `docs/REQUIREMENTS.md` / `docs/ENGINE-CONTRACT.md` | 需求来源、竞品分析、架构、接口契约 |

## 测试时使用的环境

- **DSH（deepseek-harness）版本**：源码仓库 `deepseek-ai/deepseek-harness`，`@deepseek-ai/dsh-base` **0.2.3-alpha.3**。本插件 `engines.dsh` 声明 `>=0.2.0 <0.3.0`。
- **Node.js**：≥ 20（开发于 v26）。
- **Python**：≥ 3.8（引擎纯标准库，**零第三方依赖、零网络**；开发于 3.12）。
- **需要安装/配置什么**：无第三方依赖；引擎只要求系统有 `python3`。不连任何数据库。

## 安装

```bash
# 方式一：本地目录安装（推荐，无构建步骤，免 pnpm 授权）
dsh plugin --profile demo add ./dsh-lit-search

# 方式二：tarball
pnpm pack
dsh plugin --profile demo add ./dsh-lit-search-1.0.0.tgz
```

## 启动

```bash
dsh --profile demo            # 启动 Web UI（默认 http://127.0.0.1:3080）
dsh --profile demo --dump-config     # 应出现 "# == dsh-lit-search" 配置层
```

打开 Web UI 后：模型可发现 Skill **`lit-search`**（`skill({name:"lit-search"})` 加载指令），也可直接调用工具 **`seekit`**（如 `seekit(["selftest"])`）。

## 用样例跑完任务并核对结果

```bash
cd dsh-lit-search
SK="python3 skills/lit-search/scripts/seekit.py"
$SK selftest       # -> selftest 4/4 passed
```

筛选与覆盖（样例在 `samples/`）：

```bash
$SK screen --candidates samples/candidates_ok.json --criteria samples/criteria.json --out artifacts/01_screen_ok_report.json
$SK rank --ranking samples/rank_ok.json --out artifacts/02_rank_ok_report.json
$SK coverage --reference samples/reference.json --results samples/results.json --out artifacts/03_coverage_report.json
```

多库与追踪：

```bash
$SK dedup --records samples/records_ok.json --out artifacts/04_dedup_ok_report.json
$SK provenance --records samples/records_ok.json --out artifacts/05_provenance_ok_report.json
$SK increment --state samples/state.json --fetch samples/fetch_ok.json --out artifacts/06_increment_ok_report.json
```

质量与专利：

```bash
$SK quality --assessment samples/assess_ok.json --papers samples/papers --out artifacts/07_quality_ok_report.json
$SK patent --records samples/patents_ok.json --out artifacts/08_patent_ok_report.json
```

馆藏管理：

```bash
$SK archive --manifest samples/manifest_ok.json --root samples/library --out artifacts/09_archive_ok_report.json
$SK classify --plan samples/plan_ok.json --root samples/library --out artifacts/10_classify_ok_report.json
$SK qa --answer samples/answer_ok.json --corpus samples/library --out artifacts/11_qa_ok_report.json
$SK notes --notes samples/notes_ok.json --corpus samples/library --out artifacts/12_notes_ok_report.json
```

交付前最后一道闸：

```bash
$SK audit --result samples/result.json
```

每步实际输出已保存在 `artifacts/`。变异版输入（`candidates.json`/`rank.json`/`records.json` 等无 `_ok` 后缀者）演示拦截能力（exit 1），干净版证明正向零误杀（exit 0）。

回归测试（44 项，16 命令 × 正向零误杀 + 变异必命中 + 鲁棒性 + 模板枚举回归）：

```bash
python3 skills/lit-search/bench/bench_run.py     # -> PASS 44/44
```

完整任务序列与判据→命令映射见 `skills/lit-search/SKILL.md`；对照与复现数字见 `skills/lit-search/examples/README.md`。

## 复用来源与改进

- **来源**：引擎内核源自本人 2026-12 月赛 search 赛道 6 题 + library 赛道 4 题的参赛提交；`envelope`/`stat` 复用自同系列产品族。
- **改进**：
  1. 10 份提交分散的检索/追踪/质量/专利/馆藏工具**去重合并**为单一 CLI `seekit.py`（16 命令）；
  2. 覆盖率从 results **独立实算**而非信任声明（修复参考实现 q4 无法证伪的设计缺陷）；
  3. 剥离题面专用性，改成通用模板（`templates/`）；
  4. 修复 bench 发现的 2 个真实缺陷（assessment 模板枚举与引擎不一致且漏字段、classify 的 expected/actual 写反），并固化模板枚举回归用例；
  5. 新增 DSH bundle 封装（Skill + 工具双形态）。

## 限制（如实声明）

- 引擎离线，只核对你提供的 JSON/文本文件：不连数据库、不替你检索、不替你判定相关性。
- 模糊匹配阈值从输入声明读取，未声明用模块常量（0.90）并记 unchecked。
- 路径安全：root/corpus 内文件访问做 realpath 校验，逃逸必拦（PATH_ESCAPE）。
- 调度器小瑕疵（产品族共用）：`--out` 已存在时 audit 不覆盖旧信封；gain 产物靠 stdout 重定向。
