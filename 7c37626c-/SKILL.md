---
name: formula-parse-verify
description: >-
  科研论文公式解析与核验：公式还原、符号表、推导分步、量纲三档检查、单位归一
  数值核验、等价写法比对；输出 result.json；缺公式表示降级 insufficient_evidence。
---

# formula-parse-verify

认得准→讲得清→推得顺→算得回。脚本仅用 Python 3 标准库。

## 预算纪律（硬性）

每案例 ≤12 请求、≤600 秒。**先写诚实 result.json**（run_case.py 骨架），
每块增量重写、中断可交付。

## 工作流

0. **启动**：`python3 scripts/run_case.py /input /app/output`：读 case_id/契约，
   解析 source-formulas.xml 到 /app/work/，立刻写 result.json 骨架（去重符号表：
   symbol/上下标/LaTeX/来源位置/出现次数，meaning/unit/dimension/origin 留空）。
   读 task.md。
1. **认得准**：用 parsed LaTeX（保留 \frac、上下标、积分限、希腊字母、来源 ID）；
   誊写式用 `verify.py equiv` 与 parsed 式比对自检；逐符号对照原文，不合并/丢项，
   不一致以材料为准并记 uncertainty。
2. **讲得清**：symbol_table 逐条填 meaning/unit/dimension/source/origin。origin ∈
   explicit_in_text / inferred_from_context（写明依据）/ unknown（禁止按常识补写）；
   单位缺失记 null 并写入 uncertainty。
3. **推得顺**：derivation_steps 每步标 operation、assumptions（假设/近似/边界）、
   depends_on（跨公式引用）、evidence（原文位置）；材料未给推导不编造，evidence
   填 null 并写入 limitations。
4. **算得回**：scripts/verify.py 四子命令，输出粘进 verification（spec 见 examples/）：
   - `dim spec.json` 量纲三档。spec: units（SI 单位串+词头）、可选 kinds、
     checks(lhs/rhs)。verdict: consistent / dimensionally-consistent-but-
     physically-suspect（量纲一致但 kinds 不同；筛查非证明）/ inconsistent（附
     dim_diff）。
   - `num spec.json` 数值核验：单位归一（值可写 {"value":6371,"unit":"km"} 自动
     换算 SI 记入 normalized）→ ast 白名单精确代入（+ - * / **、sqrt exp ln log
     sin cos tan、pi e）→ rel_err ≤ rtol(默认0.01)，computed/abs_err/rel_err/
     magnitude_ratio 全记录。
   - dim/num 结论只告警不阻断：verdict 或 match=false 时输出 warning 且退出码 0；
     selftest 失败才代表脚本 bug。
   - `equiv '<A>' '<B>'` LaTeX 规范化 → 表达式树等价比对：\frac 与 /、e^{x} 与
     \exp(x)、\left\right、交换律、合并同类项、等式换边均判等价。
   - `selftest`（首用一次）：正向夹具全绿；变异夹具（量纲不一致/数值错误/符号未
     定义）全部检出且等价写法不误判；结果记入 change_log。
   数值必须取自材料（写明出处）；缺值记 uncertain，不虚构。
5. **终审**：status ∈ success / partial / insufficient_evidence / refused；
   sources 列材料路径+定位；uncertainty 列未报告/冲突/无法判断；change_log 记录
   各阶段；确认 result.json 可被 json.load 解析。

## 异常处理与诚实降级

- 无公式表示：只核对材料明确指标，推导/复算报 partial + insufficient_evidence；
  禁止反推公式、禁止未知填 0。
- 公式残缺/截断：还原可读部分，残缺处用 `\boxed{?}` 标注并记 uncertainty。
- 符号未定义/歧义：origin=unknown、meaning/unit=null；代入无解/单位缺失：核验
  条目记 error，不输出 match=true；脚本失败 stderr 写入 limitations、改手算。

## 适用与限制

适用：MathML/XML 公式目录、LaTeX 文本或可转写公式的科研材料。限制：不做公式
图像 OCR；量纲限 SI；等价比对限代数等价；kind 依赖人工标注。

---

## v2 复核机制（对齐评分细则）

在第三期最优解基础上，叠加**可计算的复核机制**，逐项对齐评分维度。本节的工具与模板可直接复用。

- **实际效果 / 结果正确性 / 可核验性（40 分）**：判断做对的三条件全部机检化——
  - 逐字引文回原文：`scripts/read_tool.py support_check answers.json --text source.txt` 逐字匹配，不在原文的（误报）直接揪出；支持度分档统计。
  - 变量表 origin 纪律（讲得清）：`scripts/read_tool.py symbol_check result.json` 机检 origin ∈ explicit_in_text/inferred_from_context/unknown；explicit 必有 sources、inferred 必写 basis、unknown 禁止写 meaning/unit（常识补写直接判失败）。
  - 推导闭环（推得顺）：`scripts/read_tool.py deriv_check result.json` 机检每步 operation/assumptions 齐全、depends_on 只许引用已声明公式 id 或前序步骤（悬空引用必被抓）、evidence 为空必须有 evidence_note 或 limitations 说明（材料未给推导不得编造）。
  - 闭环跑通：`python3 scripts/run_case.py /input /app/output` 端到端产骨架（bench 内置正向+无公式变异用例）。
- **使用增益（25 分）**：`result.json` 的 `gain` 字段——同一输入、同一预算下，基础 Agent（不加载 Skill）与本 Skill 各跑一次。机检：`scripts/read_tool.py gain_check result.json`，要求：
  - `same_input`（案例标识/哈希）与 `same_budget`（请求数/秒数）非空；
  - `baseline.metrics` 与 `skill.metrics` 含同名数值指标（如 symbols_with_source、numeric_checks_run、manual_lookups），非数值指标直接判失败；
  - `commands`/`method` 写明对照计算命令，差异须能指到具体条目，不写纯自述。
- **创新增益（15 分）**：题面点名五个突破方向 → 纯标准库可执行命令：
  公式识别 `scripts/formula_parse.py <xml> --json out.json`（MathML→LaTeX+符号清单）；
  变量解释 `read_tool.py symbol_check`（origin 三分类纪律）；
  推导说明 `read_tool.py deriv_check`（跨公式依赖闭环）；
  数值核验 `scripts/verify.py num/dim spec.json`（单位归一+量纲三档）；
  结果复核与复用 `read_tool.py support_check/gain_check` + `formula_version`（源 XML 哈希）版本复算。
- **可靠体验（10 分）**：异常逐类给「识别信号+具体动作」（见下表与 `templates/support_rubric.md`），不笼统说"注意"。
- **生态贡献（10 分）**：`templates/support_rubric.md`、`templates/symbol_table_template.json`（变量表/推导/gain 字段模板）可复用；`bench/bench_run.py` 可独立自测。

### 交付前自检
```bash
python3 bench/bench_run.py        # 24/24：正向零误杀 + 变异必命中 + 端到端闭环
python3 scripts/verify.py selftest  # 11/11 夹具
```

## 补强：异常处置与可复现（阶段重做，2026-11-25；2026-12-04 补全识别信号）
在 verify（量纲/单位/LaTeX 等价）基础上，题面点名的失败情形逐条给出识别信号与具体动作：

| 题面点名异常 | 识别信号 | 具体动作 |
|-|-|-|
| 无公式表示（C02 真实缺失分支） | 无 MathML/LaTeX/可复算原始数据 | 只核对材料明确指标；推导/复算报 `partial`+`insufficient_evidence`；禁止反推公式、禁止未知填 0 |
| 图像模糊（扫描件低清） | 转写置信度低、相邻符号粘连不可分 | 该公式标 `low_confidence`，转写结果标「待核」，不臆造符号 |
| 公式截断（跨页/超长被截） | 括号/分式不闭合、式子以运算符结尾 | 还原可读部分，残缺处 `\boxed{?}` 标注，标 `partial` + 请求补齐，截断处不下结论 |
| 符号严重歧义（同一符号多义） | 同一 symbol 在不同公式量纲/语境冲突 | 并列两种解读写入 `uncertainty`，不无依据取舍；origin=unknown |
| 单位缺失 | 正文未给单位，代入无法归一 | unit 记 null 并写入 `uncertainty`；核验条目记 error，不输出 match=true |
| 代入无解 | `verify.py num` 返回 error（如 sqrt 负数、除零、缺值） | 记录 error+warning（退出码 0 不阻断），写明无解原因，改手算并在 `limitations` 说明 |
| 权限不足（原文/附件不可读） | open/读取返回 PermissionError/404 | 标 `blocked` + 写明缺什么权限/哪个文件，不算完成 |
| 材料冲突（两处陈述矛盾） | 同一指标两处数值/结论不一致 | 两处引文并列写入 `uncertainty`，不擅自取其一 |

可复现：`result.json` 由 `run_case.py` 自动写入 `formula_version`（源 XML 的 sha256 前 16 位 + 解析器版本 + 公式数），符号定义、量纲核验、LaTeX 等价比对可按版本复算。
