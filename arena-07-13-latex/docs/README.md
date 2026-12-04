# latex-compile-fix — 文档与运维说明

## 这个 Skill 解决什么

玻尔科学空间上「LaTeX 写作与编译」类任务的高频失败模式：
1. **停在第一条错误**：基础 Agent 逐条追 `! Undefined control sequence.`，修一条冒十条——因为不区分根因与级联；
2. **虚报完成**：没有真实跑编译器就把 `compile_status` 写成 ok；或 PDF 没产出也交付；
3. **改坏别处**：补宏包破坏加载顺序、`\label` 挪位丢编号、动列宽引出新 overfull——因为改动没有机检回路；
4. **不可复现**：交付物只有 PDF 或一段不可编译片段，别人拿不到同版本宏包/字体与同轮次命令。

本 Skill 的对策是一个可运行的**编译-修复-验证闭环**，全部纯 Python 标准库：

```
lint(静态体检) ─┐
                ├─→ report(按 file:line 去重互证) ─→ fixplan(patch) ─┐
compile(多轮真实编译+日志分类: 根因/级联/收敛) ─┘                    │
        ↑____________________________________________________________|— 复编译直至 ok
env/verify/rebuild(构建清单+哈希校验+重放)   diff(改动留痕)   gain(实测对照)   result(契约)
```

## 环境依赖

- Python ≥ 3.8，**仅标准库**（json/re/difflib/hashlib/subprocess/argparse…），无需 pip。
- 真实编译需 TeX 发行版（pdflatex/xelatex/lualatex 任一 + bibtex/biber 视工程）；**不存在时优雅降级**：compile 返回 exit=3、status=`tool_missing`，lint/classify/fixplan/diff/gain/result 照常可用（classify 可离线解析任何已有 .log）。
- 开发/自测环境：TeX Live 2023/Debian（pdfTeX 1.40.25）、Python 3.12。
- 无网络、无 symlinks、无二进制资源；`bench` 运行约 3–4 分钟（含约 15 次真实 pdflatex 编译）。

## 文件清单与来源

| 路径 | 作用 | 来源 |
|-|-|-|
| `SKILL.md` | Agent 工作流与异常处置表 | 自写 |
| `scripts/latex_tool.py` | CLI 入口（11 个子命令） | 自写 |
| `scripts/tex_source.py` | 静态体检引擎 | 自写（规则参考 LaTeX2e/CTAN 宏包文档常识） |
| `scripts/tex_compile.py` | 编译编排/日志分类/构建清单 | 自写（pattern 对齐 TeX Live 日志格式） |
| `templates/template_manifest.json` | 宏包映射/顺序/冲突/模板必填项词表 | 自维护，可扩展 |
| `templates/error_taxonomy.json` | 22 类错误分类与修复动作词表 | 自维护，可扩展 |
| `templates/checklist.md` | 交付前自查清单 | 自写 |
| `examples/` | 最小示例工程 + 真实运行输出（标注为示例） | 自写 |
| `bench/bench_run.py` | 60 项自测 | 自写 |

## 机检命令速查

```bash
python3 scripts/latex_tool.py lint    --project P --template article --out lint.json
python3 scripts/latex_tool.py compile --project P --engine pdflatex --rounds 5 --outdir B --out cr.json
python3 scripts/latex_tool.py classify --log some.log --out cls.json          # 离线日志
python3 scripts/latex_tool.py report  --project P --do-compile --outdir B --out findings.json
python3 scripts/latex_tool.py fixplan --project P --report findings.json --out fix.json [--apply]
python3 scripts/latex_tool.py env     --project P --compile-report B/cr.json --out build_env.json
python3 scripts/latex_tool.py verify  --env build_env.json --project P --pdf B/main.pdf
python3 scripts/latex_tool.py rebuild --env build_env.json --project P --outdir RB --out rb.json
python3 scripts/latex_tool.py diff    --before P0 --after P1 --out change_records.json
python3 scripts/latex_tool.py gain    --baseline A --skill B --out gain.json   # 或 gain --check result.json
python3 scripts/latex_tool.py result  --build --case-id C --report findings.json --compile-report B/cr.json --out result.json   # 或 result --check result.json
python3 bench/bench_run.py            # 60/60 全绿收尾
```

## 关键方法说明

- **根因 vs 级联**：错误类分为「级联源」（missing_package / runaway_argument / missing_dollar / option_clash / unicode_char / …）与「从属错误」（undefined_control_sequence 多数、misplaced_*、extra_alignment_tab）。同文件内从属错误若落在级联源窗口（默认 6 行）内，或同一 suggested_package 在 12 行内重复，判为级联并抑制；`Emergency stop`/未知错误标记 cascade_only，只在无先行根因时才上浮。→ 修复只按 `root_causes` 走。
- **日志行号定位**：优先 `-file-line-error` 的 `main.tex:NN:` 前缀；`! ...` + `l.NN` 兜底；缺 .sty/.cls 无行号时回源码正则定位 `\usepackage{...}` 行（locate()），保证任何一条错误都有 file:line。
- **收敛判定**：`converged = 无 undefined refs/cites 且无 Rerun 提示`；bibtex/biber 由 `.aux` 中 `\bibdata`/`\printbibliography` 自动选择，BIBINPUTS 注入工程目录避免「找不到 .bib」。
- **可复现**：SOURCE_DATE_EPOCH=1700000000 固定 PDF 时间戳；但 PDF /ID 与压缩流仍有会话差异 → 双指纹（`pdf_sha256` 字节级 + `pdf_fingerprint` 去 /ID、/CreationDate、/ModDate、/Producer 后的内容级），rebuild 以内容级判 `content_identical`。跨机复现的真正依据是 build_env 的 engine_version + 宏包版本表 + 命令与轮次。
- **静态↔日志互证**：report 把两通道发现按 (class,file,line) 去重；同 file:line 不同通道打 `corroborated_by`，为『修复正确率』提供独立证据链。

## 已知限制（诚实声明）

1. 词表驱动：`command_packages`/`env_packages` 未覆盖的冷门宏包命令不会报 pkg_not_loaded（由 compile 日志兜底捕获并**自动回填建议**——见 classify 的 suggested_package）。
2. 不解析条件编译（`\ifnum`/`\iffalse` 分支按表面文本处理）。
3. tabular 列数检查只覆盖 `tabular/tabularx/array` 直接形态；`@@{}`/`!` 装饰已剔除，但宏生成表格不可见。
4. `label_unused` 是 info 级：故意不拦，孤儿 label 无害。
5. 表格 `\\` 在可选参数中的罕见形态可能误分行；出现误报时在 taxonomy 加 pattern 即可（bench 可回归）。
6. rebuild 假设引擎与 TeX 树未变（同机复现）；跨机复现请照 build_env 装对应发行版。

## 维护

- 新模板必填项 → `templates/template_manifest.json.templates` 加条目；新错误形态 → `templates/error_taxonomy.json.classes` 加 pattern。
- 改词表/分类器后必须跑 `python3 bench/bench_run.py` 全绿（60 项含 14 个 lint 变异、4 个离线日志变异、编译闭环、契约校验）。
- 版本：1.0.0（2026-12-04）。
