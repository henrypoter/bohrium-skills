# 修订说明（v5，对齐“对得齐 / 填得准 / 说得清 / 查得回”）

在 v4（attempt=107126，本地 bench 17 项）基础上**只增补不推翻**：四态证据卡、caliber 六维、异常硬闸、版本化产物全部保留；本轮把题面四个“做对”判据逐条机检化，并补齐使用增益、创新增益、可靠体验、生态贡献的短板。

## 本轮新增

### 实际效果（40 分）：三个判据全部机检化
- **逐字引文回原文**：原有硬检保留（quote 必须在所标段落逐字命中，跨文档借定位 exit 1）。
- **定位到句**：`index_corpus.py` 升 2.1.0，每段新增 `DOCID::pNNN::sNN` 句级 ID；validate 硬检 `sentence_id` 必须落在所标段落（越段/跨文档即硬错误），并在只命中唯一句时给出补充提示。result.json 新增 `traceability`（段落/句定位计数），评分方直接读到定位深度。
- **真算不编造**：validate 新增硬检——`metric_value` 的数值必须逐字出现在它自己的 quote 里（`value '55.0' not present in its own quote` → exit 1）；换算/组合值必须 `derived:true` + ≥10 字含算式的 `derivation`，缺算式也硬错误。
- **闭环跑通**：`scripts/demo_run.py` 在包内合成材料上连跑 index→audit→validate→render→verify→snapshot→result 七步，任一失败即非零退出；bench 还验证假引文会在 validate/verify/snapshot 三处同时亮红。

### 使用增益（25 分）：gain 对照字段 + 计算命令
- 新命令 `scripts/gain_report.py gain --baseline B.json --skill S.json`：先做**公平性硬闸**（两侧 case_id 相同、sources 的论文集合与 content_sha256 逐篇一致，否则 `state=invalid_comparison` 且 exit 1），再从两份 result.json 中取可观测量（定位条目、句级定位、可回链比例、硬错误、告警、缺口披露、关系判定、未解决冲突、排除声明、contract 完整度）逐项算 better/worse/unknown；预算项缺失记 unknown，不虚构效率。
- 报告含 `evidence_pointers`（差异逐条指到具体指标）与 `compute_command`（原样复算）；放进 work 目录后 result 自动嵌入 `result.json.gain`；未跑对照输出 `state=not_measured` 与调用提示，绝不写自述式增益。

### 创新增益（15 分）：题面点名能力的可执行实现
- **比较结果的复核与复用**（题面方向五）：新命令 `scripts/recheck.py`——`snapshot` 冻结矩阵指纹（value+unit+caliber+locator+quote 哈希，随材料 content_sha256），`diff` 证明新增论文时旧格逐格复用（`cells_unchanged`，verdict=`incremental_update_ok`），材料换版则 `material_drift` 非空且 exit 1 拒绝沿用旧值；`stability` 同输入重复跑逐格比对口径漂移。
- **独立复核/抽样核对**：`validate_and_render.py verify --sample N --seed S` 独立复跑证据卡（逐字/归属/数值落地/句级越段/原始文本比对），输出 `verification_log.json` 与可复跑 `recheck_command`，同种子抽样可复现。

### 可靠体验（10 分）：异常表逐条给识别信号 + 具体动作
- SKILL.md 异常表扩到 12 行、每行含**识别信号**与**具体动作**：PDF 解析失败（index warnings）、图表无法读取（image-only page）、主题不相关、多版本、**材料换版导致旧值失效**（material_drift）、矛盾无法归因、**语料不足 2 篇/工单文档缺号**（expected_document_ids 缺失告警）、数值只在图表不在句子、机检告警、gain 对照不公平、预算逼近上限。

### 生态贡献（10 分）：文档与打包合规机检
- 新 bench `bench/bench_docs.py`：机检 SKILL.md frontmatter、name/description、50 文件 / 500KB 单文件 / 2MB 总量 / 无符号链接 / 全 UTF-8、本体/字典/模板/示例/bench/仓库链接齐备、SKILL.md 引用路径全部有效、9 条文档化命令均可执行且纯标准库、每个新增机检项有 bench 覆盖；变异项（去 frontmatter、死引用）必命中。

## 相对基础 Agent 的边界与价值

基础 Agent 可以做多篇摘要，但通常不能稳定执行“这篇是否越界”“这个不可读图有没有被取值”“无法归因是否被写成已解决”“这段引文是否真在所标论文”“**这个数值是否真出现在引文里**”“**新增论文时哪些格子可以原样复用**”“**两份结果的增益是否同输入同预算**”的确定性复核。本 Skill 把这些变成可执行硬约束和可交接清单。它**不**宣称自动理解论文主题、恢复不可读图、证明某归因在科学上正确，或替代平台的基础 Agent/Skill Agent 公平对照；gain 命令在输入不公平或证据缺失时明确输出 `invalid_comparison` / `unknown`，所有未报告、不可读和未解决项仍明确降级。

## 验证记录

`python3 bench/bench_run.py`：**67/67**（原 7 项 + 异常硬闸 10 项 + v5 新增 28 项 + 文档合规 22 项）全绿；`python3 scripts/demo_run.py` 七步链 exit 0。所有新增命令均有正向零误杀和变异必命中测试。该数字是本地确定性自检，不是官方评分、模型质量增益或榜首成绩。
