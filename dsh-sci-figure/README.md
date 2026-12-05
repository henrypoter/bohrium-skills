# dsh-sci-figure —— 可自我核对的科研绘图工作台（DSH 插件）

科研绘图插件：从数据出符合期刊规格的图表、从截图恢复数据并重绘、多轮修改图稿，并用**纯标准库**引擎 `figkit` 对图稿做**可复跑的机器判定**——视觉规则统一、语义正确、修改边界、数据↔图稿一致、交付规格，每项 `measured` 都来自对真实文件字节/像素/数据的重算，没有实测的一律写 `unchecked` 并说明原因，**绝不编造**。

本包是 **DSH bundle**（组合包），同时提供一个可被模型发现加载的 Skill `sci-figure` 和一个可直接调用的工具 `figkit`。

## 交付物（本 ZIP 包含）

| 内容 | 位置 | 说明 |
|-|-|-|
| 插件文件 | 仓库根 `package.json` / `cordis.patch.yml` / `index.js` / `tool.js` / `skills/` | 在 DSH 中安装、运行的全部文件 |
| 脱敏样例 | `samples/` | 可直接复跑的样例输入（CSV/SVG/JSON 规格） |
| 实际产物 | `artifacts/` | 用本插件真实跑出的结果：自检、各机检报告、渲染 PNG、导出 TIFF、preflight、gain、audit（含篡改被检出的反例） |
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
dsh plugin --profile demo add ./dsh-sci-figure

# 方式二：tarball
pnpm pack          # 或直接用分发的 .tgz
dsh plugin --profile demo add ./dsh-sci-figure-1.0.0.tgz
```

安装后 profile 的 `dsh.profile.bundles` 会追加 `dsh-sci-figure`。

## 启动

```bash
dsh --profile demo            # 启动 Web UI（默认 http://127.0.0.1:3080）
```

验证插件已加载：

```bash
dsh --profile demo --dump-config     # 应出现 "# == dsh-sci-figure" 配置层
```

打开 Web UI 后：
- 模型会收到 catalog，包含 Skill **`sci-figure`**（kebab-case、rank 600 的 bundled skill）；调用 `skill({name:"sci-figure"})` 可加载完整工作台指令。
- 模型可直接调用工具 **`figkit`**（参数 `args` 数组 + 可选 `cwd`），例如 `figkit(["selftest"])`。

> 说明：`index.js`（Skill 注册）与 `tool.js`（figkit 工具注册）是 `cordis.patch.yml` 中**两行独立插件行**。即使宿主没有 `tools` 服务或 `@deepseek-ai/dsh-tools` 无法解析，Skill 行仍会生效，只是 figkit 工具行不注册——保证核心能力不被阻断。

## 用样例跑完任务并核对结果

先设一个变量指向引擎（ZIP 解压后所在目录）：

```bash
cd dsh-sci-figure
FK="python3 skills/sci-figure/scripts/figkit.py"
```

引擎自检（77 项已知值守护）：

```bash
$FK selftest
# -> status: pass, summary: selftest 77/77 passed
```

从数据出图并核对（样例在 `samples/`）：

```bash
# 1) 统计：3 个独立个体 × 2 技术重复 → n 必须是 3（不是 6）
$FK stats --csv samples/raw_replicates.csv --design samples/design.json --out artifacts/stats.json

# 2) 视觉规则统一：样例 SVG 配色/字体在 style.json 调色板与字体规则内
$FK check style --config samples/style.json samples/figure.svg

# 3) 确定性渲染：SVG → PNG（pHYs 写真实 dpi）
$FK render --in samples/figure.svg --out artifacts/figure.png --scale 2 --dpi 300

# 4) 按期刊规格导出 TIFF（180×135mm@300 或 90×60mm@600，需匹配画布宽高比）
$FK export --in samples/figure.svg --spec samples/export.json --outdir artifacts/

# 5) 逐字节实测预检
$FK preflight --file artifacts/figure.tif --spec samples/export.json

# 6) 交付总闸：报告与产物哈希/数字对账、状态诚实性
$FK audit --result artifacts/result.json
```

以上每一步的实际输出都已保存在 `artifacts/`（`00_selftest.json` … `09_audit.json`），可与本地重跑结果逐字节比对。`artifacts/09_audit_TAMPERED_detected.json` 是反例：把 result.json 的产物哈希改成 `0*64` 后，audit 命中 `ARTIFACT_HASH_MISMATCH`/`RESULT_PREFLIGHT_MISMATCH`/`STATUS_DISHONEST`。

回归测试（61 项，正向零误杀 + 变异必命中 + 鲁棒性）：

```bash
python3 skills/sci-figure/bench/bench_run.py     # -> PASS 61/61
```

完整任务序列与判据→命令映射见 `skills/sci-figure/SKILL.md`；最小 5 步示例见 `skills/sci-figure/examples/minimal.md`。

## 复用来源与改进

- **来源**：引擎内核源自本人 2026-12 月赛科研绘图赛道 10 道题的参赛提交（attempt 记录见 `bohrium/competition-p5/plan.json`）。10 份提交中各自独立实现的 PNG/JPEG/TIFF 编解码、SVG 光栅化、版面几何、生物统计、TIFF/PDF/EPS 逐字节解析，已全部**去重合并**为 `skills/sci-figure/scripts/lib/` 下单一实现（`img`/`vecdoc`/`stat`/`envelope` + 命令模块）。
- **改进**：
  1. 统一为单个 CLI `figkit.py`（19 个命令），统一 JSON 信封与退出码语义；
  2. 剥离题面专用性（固定文件名/案例编号），改成通用模板（`templates/`）；
  3. 按「AI 优先、脚本辅助」重写工作流——脚本失败给出人工接管路径并诚实写 `unchecked`，绝不 traceback（对应 12 月赛 4 道 0 分题的根因修复）；
  4. 修复 bench 发现的 PNG 边缘裁切误报（白底图稿白边不应判裁切，黑裁切框仍必检出），并在 bench 与 selftest 各固化回归用例；
  5. 新增 DSH bundle 封装（Skill + 工具双形态）。

## 限制（如实声明）

- 纯标准库解码器仅覆盖子集：渐进式 JPEG、隔行 PNG、16-bit PNG 高字节降级、TIFF tiled/CMYK/LZW、PDF/EPS 复杂特性等会诚实报 `unchecked`，按 SKILL.md 的人工接管路径处理，不崩。
- `render` 用内置 5×7 点阵字体（仅 ASCII）；`export` 的 PDF/EPS 用自写 Type3 字体，商业字体请求会被阻断并指引人工导出链。
- 大位图为纯 Python 处理，速度较慢；超大声明尺寸有防护上限（`IMAGE_TOO_LARGE`）。
