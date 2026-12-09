# dsh-slide-maker —— 可自我核对的学术演示稿工作台（DSH 插件）

学术演示稿核对插件：核对论文转 PPT 的叙事骨架（问题/方法/证据/结论角色页）、单页信息密度、图表公式引用的证据保留（防张冠李戴）、讲解备注质量、多轮迭代版本可比性、模板与版面一致性（版式/字号阶梯/页码/宽高比），用**纯标准库**引擎 `deckkit` 对全流程做**可复跑的机器判定**——每条判定落到页/版本号，引用逐条回查论文，没有实测的一律写 `unchecked`，**绝不编造图表引用、叙事角色或版面度量**。

本包是 **DSH bundle**（组合包），同时提供 Skill `slide-maker` 和工具 `deckkit`。

## 交付物（本 ZIP 包含）

| 内容 | 位置 | 说明 |
|-|-|-|
| 插件文件 | 仓库根 `package.json` / `cordis.patch.yml` / `index.js` / `tool.js` / `skills/` | 在 DSH 中安装、运行的全部文件 |
| 脱敏样例 | `samples/` | 可复跑样例输入（光催化制氢论文转 8 页答辩 PPT 案例，含干净版/变异版对照） |
| 实际产物 | `artifacts/` | 用本插件真实跑出的结果：storyline/density/figref/notes/iterate/template/batch/figfit/audit/gain（变异版 exit 1 + 干净版 exit 0 对照 + 哈希篡改被检出反例 + `_run_log.txt` 退出码留档） |
| 使用说明 | 本文件 | DSH 版本、安装、启动、复测步骤、来源与改进 |
| 产品文档 | `docs/PRODUCT-DOC.md` / `docs/REQUIREMENTS.md` / `docs/ENGINE-CONTRACT.md` | 需求来源、竞品分析、架构、接口契约 |

## 测试时使用的环境

- **DSH（deepseek-harness）版本**：源码仓库 `deepseek-ai/deepseek-harness`，`@deepseek-ai/dsh-base` **0.2.3-alpha.3**。本插件 `engines.dsh` 声明 `>=0.2.0 <0.3.0`。
- **Node.js**：≥ 20（开发于 v26）。
- **Python**：≥ 3.8（引擎纯标准库，**零第三方依赖、零网络**；开发于 3.12）。
- **需要安装/配置什么**：无第三方依赖；引擎只要求系统有 `python3`。

## 安装

```bash
# 方式一：本地目录安装（推荐，无构建步骤，免 pnpm 授权）
dsh plugin --profile demo add ./dsh-slide-maker

# 方式二：tarball
pnpm pack
dsh plugin --profile demo add ./dsh-slide-maker-1.0.0.tgz
```

## 启动

```bash
dsh --profile demo            # 启动 Web UI（默认 http://127.0.0.1:3080）
dsh --profile demo --dump-config     # 应出现 "# == dsh-slide-maker" 配置层
```

打开 Web UI 后：模型可发现 Skill **`slide-maker`**（`skill({name:"slide-maker"})` 加载指令），也可直接调用工具 **`deckkit`**（如 `deckkit(["selftest"])`）。

## 用样例跑完任务并核对结果

```bash
cd dsh-slide-maker
DK="python3 skills/slide-maker/scripts/deckkit.py"
$DK selftest       # -> selftest 4/4 passed
```

论文转 PPT 核对（样例在 `samples/`，光催化制氢论文）：

```bash
$DK storyline --deck samples/deck_ok.json --paper samples/paper.txt --out artifacts/01_storyline_ok_report.json
$DK density --deck samples/deck_ok.json --out artifacts/02_density_ok_report.json
$DK figref --deck samples/deck_ok.json --paper samples/paper.txt --out artifacts/03_figref_ok_report.json
$DK notes --deck samples/deck_ok.json --out artifacts/04_notes_ok_report.json
```

迭代与版面：

```bash
$DK iterate --versions samples/versions_ok.json --out artifacts/05_iterate_ok_report.json
$DK template --deck samples/deck_ok.json --theme samples/theme.json --out artifacts/06_template_ok_report.json
$DK batch --deck samples/deck_ok.json --out artifacts/07_batch_ok_report.json
$DK figfit --deck samples/deck_ok.json --out artifacts/08_figfit_ok_report.json
```

交付前最后一道闸：

```bash
$DK audit --result samples/result.json
```

每步实际输出已保存在 `artifacts/`。变异版输入（`deck_bad.json`、`versions.json`）演示拦截能力（exit 1），干净版证明正向零误杀（exit 0）。`artifacts/_run_log.txt` 留档全部退出码。

回归测试（46 项，12 命令 × 正向零误杀 + 变异必命中 + 鲁棒性）：

```bash
python3 skills/slide-maker/bench/bench_run.py     # -> PASS 46/46
```

完整任务序列与判据→命令映射见 `skills/slide-maker/SKILL.md`；对照与复现数字见 `skills/slide-maker/examples/README.md`。

## 复用来源与改进

- **来源**：引擎内核源自本人 2026-12 月赛 slides 赛道 3 道题的参赛提交；`envelope`/`stat` 复用自同系列产品族。
- **改进**：
  1. 3 份提交分散的转换/编辑/模板工具**去重合并**为单一 CLI `deckkit.py`（12 命令）；
  2. 剥离题面专用性，改成通用模板（`templates/`）；密度阈值参数化（`--max-bullets`/`--max-words`）；
  3. 备注查重改用 Jaccard + difflib ratio 取 max 双向判定（修复参考实现单向覆盖率的漏检）；图尺寸非法改硬拦截（修复参考实现零尺寸当不变形的静默吞错）；
  4. 新增 DSH bundle 封装（Skill + 工具双形态）。

## 限制（如实声明）

- 引擎核对的是演示稿的**结构化表示**（deck JSON），不直接解析 .pptx 二进制——先用 AI 把 PPT 落成 deck JSON（`spec --name deck` 有模板）。
- 配色/标题位置/页脚一致性为 unchecked 级（主观项），字号阶梯/页码/宽高比为硬判定。
- 不渲染 PPT、不做视觉美感评价。
- 调度器小瑕疵（产品族共用）：`gain --out` 被接受但静默忽略，gain 信封只在 stdout；audit 的 `--out` 已存在时不覆盖。
