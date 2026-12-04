# 最小调用示例（示意输出，非正式案例结果）

演示在「一个去掉 `\usepackage{booktabs}` 的示例工程」上跑完整闭环。
输入：`examples/minimal_project/`（main.tex + refs.bib）。
以下输出为实际运行记录（`examples/sample_output/`），标注为示例，不冒充正式案例。

## 1. 静态体检

```bash
python3 scripts/latex_tool.py lint --project examples/minimal_project --out /tmp/lint.json
```

合规工程输出（示例）：
```
lint: fail=0 warn=0 info=0 files=1 main=main.tex -> /tmp/lint.json
```
若把 `\usepackage{booktabs}` 注释掉（变异示例）：
```
lint: fail=3 warn=0 info=0 files=1 main=main.tex
```
findings 含 `{"check":"pkg_not_loaded","file":"main.tex","line":21,"message":"使用了 \\toprule（由 booktabs 提供）但导言区未加载 booktabs"}`。

## 2. 真实编译 + 日志分类

```bash
python3 scripts/latex_tool.py compile --project examples/minimal_project --rounds 5 --out /tmp/compile_report.json
```

合规工程输出（示例）：
```
compile: status=ok rounds=3 pdf=True errors=0 root_causes=0 cascade_suppressed=0
```
（含 bibtex 自动轮次；引用两轮收敛。）

## 3. 合并报告（静态 ↔ 日志互证）

```bash
python3 scripts/latex_tool.py report --project examples/minimal_project --do-compile \
    --outdir /tmp/build --out findings.json
```

`examples/sample_output/findings.json` 为一次真实运行产物（示例）：
```json
{
  "compile_status": "ok",
  "rounds_used": 3,
  "counts": {"fail": 0, "warn": 0, "info": 0},
  "findings": []
}
```
缺宏包变异的 report 中，静态 `pkg_not_loaded` 与日志 `undefined_control_sequence` 在 (main.tex:21) 同位，自动打 `corroborated_by:["static","log"]` 互证标记。

## 4. 修复（默认只出可审查补丁）

```bash
python3 scripts/latex_tool.py fixplan --project <工程> --report findings.json --out fixplan.json --apply
```
输出 `fixplan.patch`（unified diff），`--apply` 后 lint 该类 fail 消失、复编译 status=ok。

## 5. 可复现构建清单与验证

```bash
python3 scripts/latex_tool.py env    --project examples/minimal_project \
    --compile-report /tmp/build/compile_report.json --out build_env.json
python3 scripts/latex_tool.py verify --env build_env.json --project examples/minimal_project --pdf /tmp/build/main.pdf
python3 scripts/latex_tool.py rebuild --env build_env.json --project examples/minimal_project --outdir /tmp/rebuild
```
`examples/sample_output/build_env.json` 为真实记录（示例）：含 pdflatex 引擎版本、TeX Live 发行版、article 类版本、36 个宏包版本、字体 TFM、3 轮完整命令、源码树与 PDF 哈希。`rebuild_check.json` 记录 `content_identical:true`（字节级差异仅在 PDF trailer /ID）。

## 6. result.json（含 output_contract 与留痕）

```bash
python3 scripts/latex_tool.py result --build --case-id EX-MINIMAL-1 \
    --report findings.json --compile-report /tmp/build/compile_report.json --out result.json
python3 scripts/latex_tool.py result --check result.json --project-root .
```

`examples/sample_output/result.json` 为真实记录（示例），关键字段：
```json
{
  "case_id": "EX-MINIMAL-1", "status": "ok", "compile_status": "ok",
  "rounds_used": 3, "pdf_sha256": "9c626200…",
  "build_env": {"engine": "pdflatex", "engine_version": "pdfTeX 3.141592653-2.6-1.40.25 (TeX Live 2023/Debian)"},
  "outputs": {"main_tex": "examples/minimal_project/main.tex"},
  "sources": [{"file": "examples/minimal_project/main.tex", "loc": "L1-L37"}],
  "change_records": [{"file": "main.tex", "line": 4, "kind": "added", "reason": "补 \\usepackage{booktabs}"}],
  "uncertainty": ["示例工程无实际科研内容"]
}
```

## 7. gain 对照（示意）

```bash
python3 scripts/latex_tool.py gain --baseline <基础Agent目录> --skill <本Skill目录> --out gain.json
```
`gain.json` 由两侧实测 compile_report/report 复算 delta（`delta_rounds_used` 等），不填自述数字；`gain --check result.json` 校验对照公平性（same_input/same_permission/same_budget 缺一即拒绝）。

## 自测

```bash
python3 bench/bench_run.py   # 60 项：正向零误杀 + 变异必命中 + 闭环跑通
```
