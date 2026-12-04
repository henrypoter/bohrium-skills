# SUBMISSION｜科研写作｜专业领域中英术语库建设（challenge-4ca18f1d）

## 好任务

面向「专业领域中英术语库建设」中的**可回查术语积累与维护**任务：科研写作者需要一个领域/子方向内可靠的中英术语表，但逐条查文献、核对中英对应、记录出处的工作量大，且事后无法回查的术语表等于没有。本 Skill 覆盖题面三个公开环节的业务结构：C01 旧表评审（已有资源是否可回查、概念是否需修订）、C02 从原始文献语境建表、C03 在旧表上做有记录的补证/修订/扩充。

适用对象与场景：需要按申报领域积累、核验、维护中英术语库的 Agent。典型输入：领域/子方向、概念范围、数量目标、离线来源材料（sources.json + 来源卡）、维护任务另加旧表与变更请求。期望产出：题面示范结构七件——terms.json（稳定 ID、中英文、子方向、简要定义、使用边界、别名、证据 ID、收录状态）、pending.json（待补证表+原因）、sources.json（标注版来源清单）、evidence.json（真实原文短引文+定位+实际阅读范围）、changes.json、run-log.json、summary.md，外加统一外层字段的 result.json。

明确不处理：无来源材料的自由造词；联网检索（离线案例不声称已完成联网搜集）；学术核验本身——机检守诚实性与可回查性，概念是否真正对应仍由 Agent/评审依材料裁决。为什么值得做：术语表最常见的失败不是「没有条目」，而是引文凭记忆编造、出处对不上、重复词形没人收、旧条目被悄悄改掉——本题 R02/R04 与 C03 判据正对着这几类失败。

## 好作品

入口 `SKILL.md`：七步流程（读取任务→整理候选→读取证据→核对概念→输出正式表和待补证表→检查关联→保存运行与版本变化，对应题面执行链）+ 判据映射表（每条题面判据 → 一个机检规则名）。判断规则细化与异常处置表在 `docs/README.md`；字段规范与四种可用性状态码在 `config/`；七件输出与 manifest 模板在 `templates/`。

脚本分工（全部纯标准库，无第三方依赖）：

- `scripts/termlib_lib.py`：归一化（破折号/全角空格/连续空白）、段落定位单元切分（P01…）、引文逐字核对原语、数值抽取、sha256 指纹、材料索引。
- `scripts/source_tool.py`：`scan` 清点案例材料并登记实际可用性与指纹；`check` 核对状态真实性——missing/access_failed 不得虚报、provided 必带真实 sha256、同一 material_id（来源卡与结构化条目、同一论文不同入口）counts 合计为 1 不重复计数。
- `scripts/table_tool.py`：`check` 字段齐全、稳定 ID 格式与唯一、status（collected|merged，评审状态单独记录）与 origin（existing|supplemented|new）枚举、归并须带去向+理据、collected 必须有证据、术语↔证据双向引用可解析、待补证原因+说明、收录与待补证互斥、数量目标缺口必须由待补证解释（不得编造凑数）。
- `scripts/evidence_tool.py`：`verify` 每条证据的引文逐字回来源材料并落在声明定位单元、引文必须出现关联条目的中/英文或别名、实际阅读范围必填、收录条目的证据只能来自 provided 来源、定义与使用边界中的每个数值必须能在该条目证据引文中找到（真算不编造）。
- `scripts/maintain_tool.py`：`diff` 旧表→新表核对：基线 sha256、变更前后值、归并去向与理据、静默删除、稳定 ID 不得更换、内容变化必须有 changes.json 记录。
- `scripts/gate_tool.py`：`run` 一条命令跑通七件契约 + 上列全部检查 + 预算（40 步/20 分钟超出须有未完成说明）与离线纪律（不得声称联网），产出 result.json + gate_report.json，exit 1 = 仍有 fail；`contract` 打印契约与全部规则清单。
- `scripts/deliver_tool.py`：`result`（外层契约 + 证据逐字回原文）、`gain --compute/--validate`（同输入/同权限/同预算对照块计算与重算校验，三项标记不全为真不得声称增益）、`pack`（提交包只收文本类、frontmatter 齐备、无凭证字面量）。

复用到新案例：照 `templates/case_manifest.json` 写 manifest（case_dir/out_dir/target_terms/budget/offline，维护案例填 base_terms），七步跑完接 `gate_tool.py run`；换领域只换材料与概念主题，流程与机检不变。

## 好效果

只列实际做过的验证（本机 Python 3.12.4、纯标准库）：

- `python3 bench/bench_run.py`：**55/55 全绿**——13 项正向零误杀（来源清点、状态核对、表结构与关联、证据逐字核验、维护 diff、examples/minimal 全闭环、result 契约、partial 合规、gain 计算/校验、pack 自检、contract 清单）+ 42 项变异必命中，逐条对应题面点名错误：编造引文、定位错配/不存在、定义数值编造、收录无证据凑数、待补证原因非法/缺说明、收录与待补证重复、用未提供来源当证据、虚报 missing/access_failed、来源与基线指纹造假、同一材料重复计数、引文与条目无关、缺必填字段/阅读范围、ID 重复/格式错/被换、评审结论冒充收录状态、origin 非法、归并无去向/无理据、目标缺口不解释、引用不存在的证据/条目、静默删除、未记录修改、变更缺前后值、离线声称联网、超预算不交代、契约缺件、result 缺字段、partial 无缺口说明、交付证据不回原文、gain 权限不一致/delta 造假、包内二进制、凭证字面量、frontmatter 缺失。
- `examples/minimal/`：可运行最小闭环——「多孔材料的气体吸附与孔结构表征」自编夹具（2 个 provided 来源 + 1 个 missing 来源），建表目标 2 条、收录 2 条、待补证 1 条（回滞环：仅提及无定义语境，演示「关键词出现不等于定义成立」与 missing 状态）；`gate_tool.py run` 输出 status=complete、0 fail，result.json 通过 `deliver_tool.py result` 外层契约与证据回原文核验。
- 变异验证方法：夹具从合规产物出发，逐条注入一类错误，断言对应规则命中且 exit=1；正向夹具全部 exit=0。

仍会失败/有限制（如实说明）：数值守恒按 token 核对，不判断单位语义（「77 K」误写「77 nm」不会被抓）；定位单元依赖材料中的 P01… 段落编号，无编号材料只能核全文逐字；中英概念是否真正对应不做机检裁决（机检全绿 ≠ 学术核验通过，与题面一致）；正式案例环境包（environment/cases/C01–C03）未随任务包发放，未在真实案例输入上跑过，效果主张以本包 bench 与最小示例为准；gain 对照的命令与校验已就绪，但正式对照需平台统一模型与预算后实跑，本包不预填对照分数。
