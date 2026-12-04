# fidelity-rewrite 使用说明

科研稿件编号段的保真改写 Skill（赛题 ai-e194e609，writing 赛道）。
纯标准库，无第三方依赖，Python ≥ 3.8。

## 文件清单

| 路径 | 用途 |
|-|-|
| `SKILL.md` | Skill 入口（frontmatter name+description），工作流与判断规则 |
| `SUBMISSION.md` | 提交说明（好任务 / 好作品 / 好效果） |
| `scripts/docx_extract.py` | docx 编号高亮目标抽取（纯标准库 OOXML 解析） |
| `scripts/fidelity_check.py` | 保真机检（check / schema 子命令） |
| `scripts/gain.py` | gain 对照块计算（compare）与校验（verify） |
| `scripts/make_demo_docx.py` | 运行时生成合成演示 docx（包内不存 docx） |
| `config/case_config.json` | 逐案例配置：体裁、语言、keep 例外、锁定段、作者要求 |
| `templates/rewrite_output_spec.md` | result.json 输出契约与逐段规则 |
| `templates/fidelity_checklist.md` | 逐段保真核对表模板 |
| `examples/EXAMPLE.md` | 最小调用示例 |
| `bench/bench_run.py` | 25 项自测，独立运行 |
| `docs/README.md` | 本说明 |

## 安装与加载

评测器将本包装载到 `/skills/weekly-skill`，入口为包根 `SKILL.md`。
本地复现：克隆后直接进入包目录，脚本均以相对路径互调，无需安装。

## 使用步骤

1. 放置案例 docx（不得放入提交包；运行期输入），按题面 SHA-256 核验。
2. `python3 scripts/docx_extract.py <case.docx> --out work/<case>_extracted.json`
3. 按 `SKILL.md` 标准流程逐段改写，按 `templates/rewrite_output_spec.md`
   写 `/app/output/result.json`。
4. `python3 scripts/fidelity_check.py check --extract work/<case>_extracted.json --output /app/output/result.json --report /app/output/fidelity_report.json --config config/case_config.json`
5. fail 逐条修复或显式降级（写入 uncertainties/risk_flags）。
6. 有真实对照运行时：`scripts/gain.py compare` + `verify` 并入 gain 字段。

## 限制

- 只处理 docx 主文档 `word/document.xml` 中的段落与黄色高亮
  （w:highlight val="yellow"）；文本框、批注内的高亮不在抽取范围。
- 编号识别以 `E` + 两位数字为准（兼容 【E01】/[E01]/E01： 等写法）；
  编号格式不同需先人工确认，不得自行圈段。
- 机检只报告可定位事实（数字、引文标记、状态词、全称词、比较词、锁定段、
  段落序号）；语义保真（证据关系、论断力度的语境判断）由评审按冻结锚点
  判定，本工具不替代。
- 英文状态/强论断词表覆盖常见写法，未收录表述不构成保真结论。

## 失败处理

见 `SKILL.md` 异常处置表。原则：先写诚实占位 result.json；fail 不修复
不冒充成功；组织方/平台侧缺失如实记录并请求复核，不视为选手缺失输出。

## 自查与复用

- `python3 bench/bench_run.py` → 25/25 通过（正向零误杀 + 变异必命中）。
- 复用到新案例：更新 `config/case_config.json` 的 case_id、keep_allowed、
  locked_spans、author_requirements，其余流程不变。

## 提交包合规

仅文本类文件（.md/.txt/.json/.py 等），无 docx/pdf/png，无符号链接，
≤50 文件、单文件 ≤500KB、总计 ≤2MB；无账号、密码、令牌或 API Key。
bench 最后一项自动核验文件类型与规模。
