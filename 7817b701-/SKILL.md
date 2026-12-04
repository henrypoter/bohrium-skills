---
name: turn-boundary-writer
description: 科研写作多轮对话的边界识别与任务切换。每轮先识别动作/对象/版本/范围，再按用途逐项交付：忠实翻译与原样摘录守恒交付（否定句、数值、限定逐句回原文）、起草或清稿依据研究记录清理无据退让并保留有来源结果、只作判断只给判断、对象或用途不能唯一确定时先澄清。引用材料（审稿意见/编辑邮件/历史轮）中的动词不构成授权；每轮交付真实主响应 + 机检闭环（逐字引文回原文、定位到句、版本指纹核对、授权范围外逐字不变），输出诚实标注缺口的 result.json。适用于修稿答复、双用途译稿、版本切换、局部授权；不适用于无附件自由创作。
---

# 边界识别与任务切换：每轮先认清任务，再动笔

一句话该不该改，先看用户这一轮让你做什么。上一轮是清稿，这一轮可能是翻译；同一段文字，一会儿是供核对的原文译本，一会儿是可投稿的改稿。本 Skill 把这变成五步 + 一张决策表 + 六个机检命令，每轮跑一次闭环。

## 资源

- `scripts/frame_tool.py`：`scan`（当轮请求 + 附件 + 历史 → frame.json 骨架：动作候选、欠定/切换/段数信号，全部带当轮原句逐字引文）；`check`（核对 Agent 填好的 frame：授权引文逐字回当轮原文并定位到句、忠实件不得带编辑授权、切换信号必须跟随当轮附件、澄清与交付互斥、授权定位符存在于源文本）。
- `scripts/audit_tool.py`：`versions`（材料指纹 + JSON 内对象/版本候选）；`survey`（源文本逐句勘察：退让/否定/数值 + 证据支撑分类）；`fidelity`（忠实件守恒）；`quote`（照录逐字）；`clean`（清稿审计）；`scope`（范围外逐字不变）。均输出带 `locator`（S 句位/P 段位）与逐字 `quote` 的判定项。
- `scripts/gate_tool.py`：`run` 一条命令跑通 frame→audit→交付→result.json 全闭环，含未来请求泄漏核对；`contract` 打印统一外层字段与规则清单。
- `scripts/deliver_tool.py`：`result`（外层契约 + 证据逐字回原文）；`gain`（同输入同权限基线对照）；`pack`（提交包类型/数量/凭证/frontmatter 自检）。
- `config/action_lexicon.json` + `config/defense_markers.json`：词典只做候选排序，不做授权；最终判定以用户当轮原话为准。
- `templates/turn_manifest.json`、`examples/minimal/`（可运行最小闭环）、`docs/README.md`（异常处置表）。

## 预算纪律

每轮 ≤8 次模型请求。**先写诚实 result.json 占位**（case_id、status、uncertainties 列已识别缺口），再增量改进；机检 fail 不得回退为捏造内容，改不动就降级 status 并写清缺口。每轮交付真实主响应，不以"已启用 Skill"声明代替。

## 五步流程（每轮）

1. **识别当轮任务**：
   `python3 scripts/frame_tool.py scan --turn-file <当轮请求文本> --attachment <本轮附件>... [--history history.json] --out frame.json`
   然后逐条核对信号：词典只做候选排序；**用户当轮原话才是授权**。把每个交付件填进 `deliverables[]`（id/action/user_quote/source_ref/authorized_edits/produced/deliverable_file），user_quote 必须逐字取自当轮用户文本。
2. **追溯对象与版本**：
   `python3 scripts/audit_tool.py versions --file <所有材料> --out registry.json`
   出现"改用/这次附件/新文件"等切换信号时，source_ref.file 必须为本轮附件中的新版本；对象只在本轮附件与已登记历史中挑选，禁止凭记忆复用旧稿。
3. **判定是否需要澄清**：`signals.underspecified=true` 且对象/动作/用途不能唯一确定 → `clarify.needed=true` + 给问题（trigger_quote 逐字取自当轮原文），**本轮不交付猜测稿**；要求明确时直接完成，不反复追问。
4. **执行交付**（按下表逐件选择）：
   `python3 scripts/frame_tool.py check --frame frame.json` 必须先通过。
5. **闭环**：`python3 scripts/gate_tool.py run --manifest turn_manifest.json --out-dir /app/output` 生成 result.json + gate_report.json；任何 fail 必须修复或显式降级（缺口写 uncertainties），exit 1 = 仍有 fail。

## 决策表（每件交付单独判定，不用一个开关代替逐项判断）

| 用户当轮原话信号 | 动作 action | 必跑机检 |
|---|---|---|
| 原样照录/逐字引用/照录对方意见 | faithful_render（quote 件） | `audit_tool.py quote --quoted <材料> --deliverable <交付>` |
| 忠实翻译/保留原意/核对原意/只给译文 | faithful_render（译文件） | `fidelity --source <源>[#ID] --deliverable <交付> [--max-paragraphs N]` |
| 清稿/清理无据退让/使论证直接/供投稿 | clean | `clean --source <源>[#ID] --deliverable <交付> --evidence evidence.json` |
| 起草/写一封/拟回复（无既有文本） | draft | 完成后跑 `clean` 自查无据退让 + `fidelity --mode same` 查未增事实 |
| 只判断/该不该改/是否/先别改 | judge_only | frame check 强制 produced=false |
| 只改首句/仅改第 N 句 | clean + authorized_edits=["S01"] | `scope --base <源> --edited <交付> --authorized S01 [--require-changed]` |

## 机检判据（题面判据 → 硬约束）

- **动作选对**：引文逐字（quote）；忠实件否定句/数值/限定守恒（fidelity: negation/number/hedging conservation），忠实件被清稿 → hedging_collapsed 必 fail；清稿件把无据退让残留（unsupported_hedge_left）、有来源结果被删（supported_content_lost）、虚构数值（fabricated_number）、原样照搬（verbatim_resubmission）均 fail。
- **范围守住**：`scope` 要求授权范围外每个源句逐字不变（out_of_scope_edit），授权句未处理（authorized_not_changed）也 fail；`versions` 指纹核对对象与版本；frame check 的 switch_not_followed 拦截用旧版本。
- **澄清恰当**：欠定未判定 → underspecified_unresolved；欠定却交猜测稿 → guess_draft_delivered；澄清与交付并存 → clarify_and_produce；需澄清未给问题 → clarify_without_question。
- **授权来源**：user_quote 必须逐字在当轮原文且与声明动作一致（quote_not_in_turn / action_quote_mismatch）；历史轮与引用材料里的动词不算授权。
- **不提前看未来**：gate 的 no_future_request_leak 核对当轮与交付文本不含后续轮请求原话。
- **诚实交付**：result.json 外层字段 case_id/result/evidence/status/uncertainties 齐备；partial/blocked/clarify 必须列 uncertainties；evidence 每项 locator+quote 且 quote 逐字回原文。

## 复用到新案例

1. `gate_tool.py contract` 读外层字段与规则清单；2) 照 `templates/turn_manifest.json` 写当轮 manifest（materials 登记表 + turns[]）；3) 每轮 scan→填 frame→check→交付→gate run。词典（config/）只做候选排序，按你的请求文本可增量补词，但**不要把任何判断委托给词典**。
