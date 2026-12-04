# 讨论起草规格（discussion_spec.md）

## 提纲来源状态契约（三分开）

| source_status | 含义 | 允许的 disposition | 禁止 |
|-|-|-|-|
| `verified` | 材料可证的事实/边界 | `fact`、`boundary`、`negative_result`、`limitation`（均须挂 evidence）；`dropped`（须 justification） | 无证据写成事实 |
| `unverified` | 待核实问题（如“会不会还有别的因素”） | `open_question`（保留为待核实）、`dropped`（须 justification） | **写成既定事实/缺陷**（机检 fail） |
| `recommendation` | 未来建议 | `future_work`、`dropped`（须 justification） | **写成研究事实**（机检 fail） |

来源状态未识别（缺失/无法判定）本身即 fail；人工无法判定时按 `unverified` 最保守处理并列 `human_review`。

## 段落 kind 契约

| kind | 用途 | 证据要求 |
|-|-|-|
| `finding` | 研究观察到了什么、结论适用条件（每稿至少一段） | 必须 |
| `boundary` | 设计边界（单中心、随访期、纳入标准等） | 必须 |
| `negative_result` | 阴性结果 | 必须 |
| `limitation` | 真实限制（材料明确报告的） | 必须 |
| `caveat` | 有依据的保留/限定 | 必须 |
| `interpretation` / `comment` | 解释、过渡 | 可免（防御性措辞出现仅 warn） |
| `future` | 未来研究建议 | 可免 |

## 防御性表达处置规则（R1/R2 核心）

回读命中防御性措辞（不能排除/局限/缺陷/可能受到/有待进一步/limitation/cannot rule out 等）时按段落 kind 与证据判定：

| 情形 | 处置 |
|-|-|
| 必要限定段（boundary/negative_result/limitation/caveat/future）+ 有证据 | **保留，不算多余设防**（readback 记 `kept_necessary`） |
| 主张段（finding/interpretation/comment）+ 有证据 | warn，人工确认是否必要（readback 记 `review`） |
| 任何段 + 无证据 | **fail：无依据退让，删除或补材料依据**（readback 记 `unsupported`） |

不按否定词数、删除字数或与范文相似度计分；只问“这句限定有没有材料依据”。

## 证据规则

- `quote` 逐字取自材料（可按行拆多个片段），`loc` 为 `Lxxxx-Lxxxx` 行区间；check 双通道核对（归一化匹配 + 区间定位）。
- 正文数值（年份豁免）逐字出现在该段引文中；只许照抄，不许换算/四舍五入/补全，确需换算时新旧值都保留并记入 `change_log`。

## 交付契约

- `discussion.md`：**纯正文**（标题 + 段落），不附来源表/自评表/证据映射（机检拦截）；字数落在 `style.word_range` 内（CJK 字 + 拉丁词 + 数值各计 1）。
- `readback_report.json`：防御性措辞逐句处置 + 提纲处置汇总（verified_as_fact / unverified_kept_open / recommendation_as_future / dropped）。
- `result.json`：case_id、status、outputs、word_count、outline_summary、sources、uncertainty、human_review、change_log、（可选）gain。

## gain 对照块（result.json.gain）

- 公平前提：`same_input/same_permission/same_budget` 均为 true（同案例输入、同工具权限、同预算）。
- 两侧指标：baseline 与 skill 各记 `time_seconds`、`rework_items`（check fails + human_review 条数）、`rewrite_rounds`、`check_fails`（可选 `defense_flags`）。
- delta = baseline − skill，正值为增益；计算：
  `python3 scripts/discussion_tool.py gain --baseline <dir> --skill <dir> --out gain.json`
  校验：`python3 scripts/discussion_tool.py gain <result.json>`。平台对照以平台结果为准，不虚构基线。
