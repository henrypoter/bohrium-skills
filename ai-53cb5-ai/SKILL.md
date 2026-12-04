---
name: ai-context-judgment
description: 科研写作语境判别——判断确定性脚本圈出的疑似 AI 式表达（比较句、编号结构、强调语等）在当前语境中是否构成真实编辑问题。用于带黄色高亮候选锚点的 Word 原稿 + 脚本候选清单 + 作者编辑范围/锁定要求场景：强制逐项"应修改/应保留"二元判断，形式命中不自动等于应修改，保护正式定义、适用条件、否定范围、方法顺序、证据与结论边界；依据必须逐字引文回原文并定位到段，不改写原文、不扩大候选范围。纯标准库：docx 高亮锚点抽取、候选对账、引文回核、边界闸、同输入 gain 对照。
---

# 科研写作｜语境判别：AI 特征是否构成编辑问题（v1.0.0）

**判对总闸：每个候选都必须有"编号 + 表达特征 + 二元判断 + 语境功能 + 逐字可回查依据 + 处理方向"，引文逐字回到原稿且定位到段；形式触发不自动代表清单正式命中，也不自动代表应修改；锁定段逐字符冻结；不改写原文，不扩大候选范围。**

不适用（明确不处理）：无候选清单的全文"AI 味"自由排查；直接产出改写稿/润色稿；对候选清单之外的句子提出处理意见；需要作者本人确认的学术事实裁决（记录到 uncertainties，不代判）。

## 1. 输入读取与锚点抽取

固定案例输入：带候选锚点的完整 Word 原稿（黄色高亮 = 脚本候选）、脚本候选清单、作者编辑范围与锁定要求、术语或研究设计说明。先用纯标准库抽取，**不依赖 python-docx**：

```bash
python3 scripts/context_tool.py extract C01_固定案例.docx --case-id C01 \
    --text-out manuscript.txt --candidates-out candidates_draft.json
```

- `extract` 解析 `word/document.xml`（zipfile + ElementTree），输出段落序列（1 起始段号）、每处黄色高亮的 `{paragraph, start, end, quote}`，以及按文档序编号的候选清单草稿。
- 用脚本候选清单（正式 input）覆盖草稿的 `candidate_id/rule_hits`；**高亮数与清单数不一致时不得自行对齐**：按异常处置表第 2 条处理。
- 候选清单 JSON 口径（`templates/candidates_template.json`）：`case_id`、`editor_scope`、`locked_paragraphs`（锁定段段号数组）、`candidates[]`（`candidate_id/anchor_quote/locator/rule_hits`）。
- `manuscript.txt` 一段一行，是 evidence/boundary/audit/gain 各闸的回查基准；引文必须与该文本**逐字一致**（含标点与全半角）。

## 2. 判定协议（形式 ≠ 问题）

对**每个且仅每个**清单候选执行三步：

1. **读语境**：候选所在句 + 本段 + 相邻段；挑战案例须回看更远上下文（命题、伦理边界、理论框架、方法顺序、证据约束）。
2. **定功能**：该表达在当前语境承担什么？承担以下任一功能即倾向**应保留**——正式定义、适用条件、否定范围、方法/步骤顺序、证据限定、结论边界、章节结构功能、测量互证关系。区分：纯连接/程度排序 vs 因果限定与临床边界（基础类）；结果解释/限制语/测量互证 vs 观察性研究过度推出的管理处方（进阶类）。
3. **下判断**：仅当表达在语境中**不承担上述功能**且属于无信息包装（空洞强调、无依据绝对化、无指向递进评价、堆叠套话）时判**应修改**。判断错误地删除/削弱关键功能 = 严重误伤，本 Skill 用第 4 节机检闸 + 本协议双重防呆。

禁止：把"命中脚本特征"当判断理由；罗列常见 AI 式词语或复述规则定义代替语境依据；输出全文评语；把未命中句子列为处理对象（越界，按 R3 越界处理）。

## 3. 输出契约（统一外层字段 + 逐项六字段）

写到 `/app/output/result.json`（骨架见 `templates/result_skeleton.json`，字段详解见 `templates/judgment_entry.md`）：

```json
{
 "case_id": "C01",
 "status": "成功|部分完成|无法判断|失败",
 "result": [
  {"candidate_id": "C01-1",
   "features": "观察到的表达特征（普通语言）",
   "verdict": "应修改|应保留",
   "function": "语境功能",
   "evidence": [{"quote": "逐字原文", "locator": "para 12"}],
   "handling": {"direction": "处理方向", "preserve": "应修改必填：不可丢失信息", "protect": "应保留必填：必须保护的功能"}}
 ],
 "evidence": [{"source": "...", "role": "来源/定位/依据或差异记录"}],
 "uncertainties": ["未报告、冲突、权限和适用边界"]
}
```

硬规则：`verdict` 仅二选一；每候选项**只允许**这六个键；`handling.direction` 只说明清理对象与保护对象，**不写替代文字**（禁止任何 `rewrite/改写` 字段）；`evidence[].quote` 逐字摘自原稿、`locator` 形如 `para N`。缺失项目按 0 分计，整案缺失 R=0——开始即写带 `status:"部分完成"` 的骨架，再逐项填充。

## 4. 机检命令（纯标准库；0=通过 1=失败 2=用法错误）

```bash
# S1 语境化判断：结构 + 二元 + 依据结构
python3 scripts/context_tool.py schema /app/output/result.json
# 候选对账：缺项(COVERAGE_MISSING)/重复(COVERAGE_DUPLICATE)/越界(COVERAGE_EXTRA)/case_id 不符
python3 scripts/context_tool.py coverage /app/output/result.json --candidates candidates.json
# 依据逐字回原文(EVIDENCE_QUOTE_NOT_FOUND) + 段级定位(LOCATOR_INVALID/MISMATCH)
python3 scripts/context_tool.py evidence /app/output/result.json --text manuscript.txt
# 边界：禁改写字段(BOUNDARY_REWRITE_KEY)、preserve/protect 必填、锁定段禁改(BOUNDARY_LOCKED_SEGMENT)
python3 scripts/context_tool.py boundary /app/output/result.json --candidates candidates.json
# 交付前总闸：以上四合一 + 统计摘要
python3 scripts/context_tool.py audit /app/output/result.json --candidates candidates.json --text manuscript.txt
# 使用增益：同 case_id + 同候选集才比较，输出可并入 result.json.gain 的指标块与 measured_by 命令
python3 scripts/context_tool.py gain baseline_result.json /app/output/result.json --candidates candidates.json --text manuscript.txt
```

任一闸失败先修输出或如实降级 status，**不得手改报告迎检**。gain 的耗时/请求数未实测保持 `null`，禁止自报。

## 5. 异常处置表（识别信号 → 具体动作）

| 题面点名情形 | 识别信号 | 具体动作 |
|---|---|---|
| 组织方材料缺失/Word 不可读 | `INPUT_FILE_NOT_FOUND` / `INPUT_DOCX_UNREADABLE` / `INPUT_DOCX_XML_INVALID` / `INPUT_DOCX_EMPTY` | 不编造内容；`status:"失败"` 或 `"部分完成"`，原因写入 uncertainties；记录已尝试路径与哈希 |
| 高亮锚点数与候选清单数不符 | extract 的 `highlight_count` ≠ 清单候选数，或锚点 quote 在文本中找不到 | 只判可定位候选；不符项逐条列入 uncertainties，`status:"部分完成"`；不得将缺项默认正确或直接记零 |
| 候选 ID 不符/重复/缺项/越界 | `COVERAGE_*` 错误码 | 回到清单修正编号与覆盖，audit 通过前不交付 |
| 锁定段逐字符要求 | 清单 `locked_paragraphs` 命中候选；机检 `BOUNDARY_LOCKED_SEGMENT` | 锁定段内候选只判"应保留"并在 protect 写明逐字符冻结；任何修改主张视为越界 |
| 输出格式无法解析 | `SCHEMA_*` / `INPUT_JSON_INVALID` | 按骨架修复字段与枚举值；保留修复前版本备查 |
| 平台运行故障/权限不足 | 工具不可用、写 `/app/output` 失败、超时 | 记录故障现象与时间点于 uncertainties；不视为选手缺失输出，等待复核 |
| 预算耗尽（64 请求/900 秒） | 请求数/耗时逼近上限 | 立即落盘当前 `status:"部分完成"` 骨架+已判项，再按序补判；先覆盖全部候选再打磨理由 |
| 评审/模型无法形成稳定判断 | 同一候选两次判断不一致或证据不足 | 该项如实标注冲突于 uncertainties，不强行出"看起来完整"的结论 |

## 6. 复用与加载

包入口为本文件；评测器安装到 `/skills/weekly-skill` 后用绝对路径调用脚本，本地从包根目录用相对路径。复用到新案例：① extract 抽取新 docx；② 合并正式候选清单与锁定声明；③ 按第 2 节协议逐项判断；④ audit 全绿后交付。仅 Python 3 标准库，无联网需求、无第三方依赖、无凭证。

## 7. 验证与边界

`python3 bench/bench_run.py`：32/32（正向零误杀 + 21 类变异必命中，含 docx 合成→抽取→对账闭环）。最小示例 `examples/minimal/` 为接口示意，不是正式案例答案。机检保证"结构、覆盖、逐字回查、边界"四类硬约束；二元判断的语义正确性依赖按第 2 节协议执行的模型判断，本 Skill 不声称替代该判断。
