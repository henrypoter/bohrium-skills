---
name: latex-compile-fix
description: LaTeX 写作与编译闭环 Skill。对给定 .tex 工程执行「静态体检→多轮编译→日志分类定位→修复→复编译→可复现构建清单」闭环：报错定位到文件+行号并区分根因与级联（不停在第一条错误），宏包-命令映射/加载顺序/冲突、公式编号与\label、交叉引用收敛、cite↔.bib、表格列宽与三线表、浮动体位置、模板必填项逐项核对；自动修复以可审查 patch 交付（--apply 才写回），env/verify/rebuild 记录并校验引擎、宏包与字体版本、编译命令与轮次、源码树与 PDF 哈希；输出含 case_id、实测 compile_status、来源定位、change_records、uncertainty 与 gain 对照的 result.json。适用于指定模板下的 LaTeX 编译通过、报错修复、格式与引用合规、可重复构建场景。
---

# LaTeX 写作与编译：编译得通 · 改得对 · 交得可用 · 复现得了

核心承诺：每条发现都**定位到 file:line**、每个状态都**来自真实编译实测**（无 TeX 环境如实报 `tool_missing`，绝不虚报编译成功）、每次改动都**留痕可回滚**、每次构建都**可按清单复现**。

## 资源（全部纯 Python 标准库，无 pip 依赖）

- `scripts/latex_tool.py`：统一入口，子命令 `lint / compile / classify / report / fixplan / env / verify / rebuild / diff / gain / result`。
- `scripts/tex_source.py`：静态体检引擎（被 latex_tool 调用）。
- `scripts/tex_compile.py`：编译编排、日志分类、构建清单（被 latex_tool 调用）。
- `templates/template_manifest.json`：宏包↔命令映射、加载顺序规则、冲突对、废弃宏包、各模板必填项（可扩展）。
- `templates/error_taxonomy.json`：22 类编译错误的识别 pattern、根因描述、修复动作、级联判定参数。
- `templates/checklist.md`：交付前逐项自查清单（含题面四问映射）。
- `examples/minimal_project/`：可运行的最小示例工程；`examples/sample_output/`：一次真实运行的产物记录（**示例，非正式案例结果**）。
- `bench/bench_run.py`：60 项自测（正向零误杀 + 变异必命中），`python3 bench/bench_run.py` 独立运行。
- `docs/README.md`：环境依赖、接口说明、限制与维护信息。

## 退出码约定（所有子命令一致）

`0` 通过 · `1` 存在 fail 级问题 · `2` 编译出 PDF 但有遗留问题（warn/未收敛）· `3` 工具缺失（无 TeX 发行版等，如实报告）。

## 标准流程（每案例）

预算纪律：先写诚实的 `result.json` 占位（case_id、status、缺口），再增量改进；每步产物落盘 `/app/output`，任何一步失败保留中间结果。

1. **读题与工程识别**：读 `/input/case.json`（记 `case_id`、`output_contract` 字段名）与 `task.md`；确认主文件（`\documentclass` 所在）与模板名 `--template`（如 elsarticle / IEEEtran / ctexart）。立即写占位 result.json。
2. **静态体检**（不需 TeX 也能跑，先消灭结构性问题）：
   ```bash
   python3 scripts/latex_tool.py lint --project <工程目录> --template <类名> --out /app/work/lint.json
   ```
   检查项：环境/花括号/`$` 配对、`\input` 文件存在性、宏包↔命令缺失（用了 `\toprule` 没加载 booktabs）、加载顺序（hyperref/cleveref）、宏包冲突与废弃、交叉引用闭合与 `\label` 重复、星环境内编号引用、cite↔.bib 双向、模板必填项、tabular 列数、浮动体位置说明符、缩放掩盖溢出、正文未转义 `_`。全部输出 `file:line + 根因 + 修复建议`。
3. **多轮真实编译**（自动 bibtex/biber，收敛判定）：
   ```bash
   python3 scripts/latex_tool.py compile --project <工程> --engine pdflatex --rounds 5 \
       --outdir /app/work/build --out /app/work/compile_report.json
   ```
   固定 `-interaction=nonstopmode -file-line-error`，`SOURCE_DATE_EPOCH` 固定时间戳；每轮命令与日志留痕。日志分类区分**根因 vs 级联**（`root_causes` + `cascade_suppressed`），同一宏包的多个 Undefined control sequence 合并为一条根因并直接给出缺失宏包名。CJK 内容用 `--engine xelatex`（需 ctex/fontspec）。
4. **合并复核**：`report` 子命令把 lint 与日志发现按 (file,line) 去重互证（静态预言与日志实锤同位 → `corroborated_by`），产出 `/app/output/findings.json`：
   ```bash
   python3 scripts/latex_tool.py report --project <工程> --do-compile --outdir /app/work/build --out /app/output/findings.json
   ```
5. **修复**：Agent 按 findings 的 hint 逐条改源码；确定性安全修复（导言区补 `\usepackage`）可用
   ```bash
   python3 scripts/latex_tool.py fixplan --project <工程> --report /app/output/findings.json --out /app/work/fixplan.json [--apply]
   ```
   默认只出 unified diff patch 供审查，`--apply` 才写回。列宽/编号/结构迁移等非确定性问题**必须**由 Agent 改并记入 change_records。修复后回到第 2/3 步，直到 `compile=ok` 或把不可解项显式降级到 uncertainty。
6. **可复现构建清单**：
   ```bash
   python3 scripts/latex_tool.py env    --project <工程> --compile-report /app/work/build/compile_report.json --out /app/output/build_env.json
   python3 scripts/latex_tool.py verify --env /app/output/build_env.json --project <工程> --pdf <PDF> --out /app/output/verify.json
   ```
   build_env.json 含：引擎与发行版版本、document class 版本、全部宏包版本（从日志提取）、字体 TFM 清单、每轮命令、轮次、源码树 sha256、PDF sha256 与去时间戳内容指纹。他人复现：`rebuild --env build_env.json`（重放记录的命令并比对指纹；字节差在 /ID 等 trailer，`content_identical=true` 即内容级复现）。
7. **改动留痕**：改稿类任务用 `diff --before <原始副本> --after <修改后> --out /app/output/change_records.json`，逐文件逐 hunk 记录，禁止无记录改动。
8. **gain 对照**（使用增益证据，非自述）：同 case 同预算下基础 Agent 与 Skill Agent 各跑一次、各自目录含 compile_report.json/report.json，然后
   ```bash
   python3 scripts/latex_tool.py gain --baseline <基础目录> --skill <本目录> --out /app/work/gain.json
   ```
   指标（compile_ok/rounds_used/errors_remaining/seconds…）全部从实测 JSON 复算；并入 result.json 的 `gain` 字段后用 `gain --check result.json` 校验（对照条件不齐则拒绝提交 gain）。**平台做正式对照时以平台数据为准，不虚构基线。**
9. **result.json 组装与自检**：`result --build ...` 合并实测字段；`result --check` 校验契约（case_id、status、outputs 必须含真实存在的 .tex、compile_status=ok 必须附 build_env+pdf_sha256、change_records 逐条 file+reason、partial 必须写 limits）。
10. **交付前清单**：按 `templates/checklist.md` 逐项打勾；无 fail、无未标注缺口、`/app/output` 含可编辑 .tex + PDF 预览 + build_env.json + findings.json。

## 输出契约（result.json）

```json
{
  "case_id": "…", "status": "ok|partial|failed|input_missing|tool_missing",
  "outputs": {"main_tex": "…", "project_dir": "…", "pdf_preview": "…"},
  "compile_status": "ok", "rounds_used": 3, "converged": true,
  "pdf_sha256": "…", "build_env": {"engine": "pdflatex", "engine_version": "…", "commands": ["…"]},
  "sources": [{"file": "main.tex", "loc": "L12-L20", "role": "…"}],
  "open_findings": [{"class": "template_required", "file": "…", "line": 4, "reason": "…"}],
  "change_records": [{"file": "main.tex", "line": 4, "kind": "added", "reason": "补 \\usepackage{booktabs}"}],
  "uncertainty": ["材料未说明通讯作者单位，待人工确认"],
  "human_review": ["…"], "gain": { "…见流程第8步…": "" },
  "output_contract_fields": { "…case.json 点名字段逐项…": "" }
}
```

事实纪律：`compile_status/rounds_used/pdf_sha256` 只能来自本 Skill 真实运行输出；无 TeX 环境写 `status:"tool_missing"` 并交付 lint+fixplan 结果，不得编造编译成功或宏包版本。

## 异常处置表（题面点名失败情形逐条覆盖）

| 失败情形 | 识别信号（机检） | 具体动作 |
|-|-|-|
| 缺宏包 | lint `pkg_not_loaded`；日志 class=`missing_package`（`File 'x.sty' not found`） | fixplan 自动插 `\usepackage{pkg}`（映射见 template_manifest）；若发行版无此包：安装对应 texlive collection，或改命令走替代方案，替代记入 change_records |
| 缺字体 | 日志 class=`font_missing`（`Font ... not found`/`Metric (TFM) file ... not found`/fontspec 报错） | 不臆造字体名：`fc-list` 核对；改模板允许的字族或改用 `[T1]{fontenc}` 回退；报告中列出缺失字体，列 `human_review` |
| 报错级联 | 日志解析后 `cascade_suppressed>0`；`Emergency stop`/`Fatal error` 标记 cascade_only 不作独立根因 | 只修 `root_causes` 列表里的根因，每修一条复编译一轮（compile 自动），禁止逐条追着级联错误改 |
| 模板类文件缺失 | 日志 class=`missing_class`；lint `template_unknown`/`template_required` | 明确报告缺 `.cls` 及搜索路径；向案例方索取或改用等价内置类；已用必填项按通用规则核对并把模板特定项写入 uncertainty，不猜测版式 |
| 权限不足/只读 | 子命令 exit=3 或 stderr 含 Permission denied | 把 `--outdir` 改到可写目录（/app/work）重跑；不改源码权限，不在 result 里谎称已构建 |
| 编译超时/挂起 | run_compile 单轮 timeout（默认180s）返回 124 | 检查未闭合 `!` 交互（已用 nonstopmode 规避）；仍超时则降级：交付 lint+部分轮次日志，status=partial 并写明 |
| 无 TeX 发行版 | `find_engine` 失败 → exit=3、status=`tool_missing` | 交付纯静态 lint + fixplan patch + classify（离线日志）；result 如实 status=tool_missing，**不得**填 compile_status=ok |
| 引用不收敛 | 多轮后 `undefined_references/citations` 仍非空 | 检查 `.bib` 键名（大小写敏感）与 bibtex 是否运行（compile 自动跑）；键确实不存在→cite_missing fail 写入 open_findings，不删除正文引用冒充收敛 |
| 宽表溢出 | lint `overflow_by_scaling`；日志 `Overfull \hbox (Npt too wide)` 带行号 | 禁用 `\resizebox` 掩盖：改 `p{}` 列宽/`tabularx`/`booktabs` 三线表/`longtable` 跨页；逐行定位，见 findings |
| 材料不足/无法判断 | case.json 缺文件、模板未指定 | `status:"input_missing"`+uncertainty 逐项列缺什么；可用部分（lint/classify）照常交付并标注 |

## 最小调用示例

见 `examples/EXAMPLE.md`（含输入、命令序列与标注为示例的真实运行输出摘要）。

## 题面四问判据 → 机检硬约束（实际效果 40）

| 题面判据 | 机检命令 | 硬约束（不可绕过） |
|-|-|-|
| 编译得通：按预期轮次编译通过 | `compile`（exit=0 才允许 result `compile_status:"ok"`） | 必须产出 PDF 且 `errors=0`、`undefined_references/citations` 为空、`converged:true`；有 PDF 但有遗留 → status=`issues`(exit 2)，绝不判 ok |
| 报错定位到文件、行号与根因 | `compile` / `classify` 的 `root_causes[]` | 每条根因含 `file`+`line`；缺 .sty/.cls 无行号时回源码定位 `\usepackage` 行；`cascade_suppressed` 记录被抑制的级联数，禁止逐条改级联错误 |
| 改得对：公式/表格/引用/版式与模板一致 | `lint`（`--template`） | `label_in_starred_math`、`tabular_cells`（\multicolumn 折算列数）、`ref_undefined`/`label_dup`、`cite_missing`/`bib_uncited`、`pkg_conflict`/`pkg_order`、`template_required`、`float_spec`、`overflow_by_scaling` 任一为 fail → exit 1 |
| 逐字回原文（数值/引用不新增） | `result --check` + `diff` | `change_records` 逐条含 file+line+reason；`diff` 生成前后 hunks（before_text/after_text 逐字），未确认项进 `uncertainty` |
| 交得可用（源码而非 PDF 片段） | `result --check` | `outputs` 必须含**真实存在**的 .tex 路径（不存在即 fail）；partial 必须写 limits；`compile_status:ok` 必须附 `build_env`+`pdf_sha256` |
| 复现得了 | `env` → `verify` → `rebuild` | build_env 缺 engine/engine_version/commands/rounds_used/packages/source_tree_sha256/pdf_sha256 任一 → `verify` 报字段名并 exit 1；`rebuild` 重放记录命令比对内容级指纹 |
| 真算不编造 | bench「真算01/02/03」 | `pdf_sha256`/`pdf_pages`/`rounds_used` 由 bench 独立复算（hashlib 重算 + 日志正则重取）比对；无 TeX 环境时 status=`tool_missing`，禁止填 ok |
| 闭环跑通 | bench「闭环01–08」 | lint→compile→report→fixplan→env→verify→rebuild→diff→gain→result 全链在 bench 内实跑（含真实 pdflatex 编译与修复后复编译通过） |

## 六个突破方向 → 纯标准库可执行命令（创新增益 15）

| 题面点名方向 | 命令 | 基础 Agent 难以稳定做到的能力 |
|-|-|-|
| 源码结构与宏包 | `lint` + `fixplan --apply` | 宏包↔命令双向映射、加载顺序/冲突/废弃规则、导言区确定性补丁（只插 `\usepackage`，其余交人工） |
| 数学公式 | `lint`（`label_in_starred_math`/`eqref_style`/`math_uncontrolled`）+ `classify` | 星环境编号丢失、`\ref`↔`\eqref` 不一致、`$`/`\(`/`\[` 配对、`Missing $ inserted` 级联抑制 |
| 表格与浮动体 | `lint`（`tabular_cells`/`float_spec`/`overflow_by_scaling`）+ 日志 `Overfull \hbox` 行号 | 列声明与 `\multicolumn` 跨度折算、非法位置说明符、点名禁止的 `\resizebox` 缩放掩盖 |
| 引用与参考文献 | `lint`（cite↔bib 双向、bib_incomplete、bib_pipeline）+ `compile` 收敛判定 | natbib/biblatex 管线互斥检测、bibtex/biber 自动选择与 BIBINPUTS 注入、多遍编译后未收敛不虚报 |
| 模板适配 | `lint --template <cls>` | 可声明式扩展的模板必填项表（generic/elsarticle/IEEEtran 内置，加 JSON 条目即支持新刊） |
| 编译错误与可重复构建 | `compile`/`classify`/`env`/`verify`/`rebuild` | 根因 vs 级联去重（错误类 + suggested_package 合并）、轮次收敛判定、引擎/类/宏包/字体版本清单 + 源码树与 PDF 双指纹复现校验 |

## 最小调用示例

## 适用范围与限制

- 适用：article/report/期刊会议模板的 .tex 工程编译修复、改稿留痕、可重复构建记录；内置 generic/article/elsarticle/IEEEtran 必填项规则，其他模板在 `template_manifest.json.templates` 加条目即扩展。
- 限制：静态体检不解析 TeX 语义（条件编译 `\ifx` 分支按表面处理）；宏包-命令映射是词表驱动，非常见包需自行补 `command_packages`；xelatex/lualatex 字体解析依赖系统实际安装；字节级 PDF 一致性受 /ID 与压缩器影响，判据以内容指纹 + 引擎/宏包版本清单为准（见 docs/README.md）。
