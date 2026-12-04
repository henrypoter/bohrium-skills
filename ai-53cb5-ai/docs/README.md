# 科研写作｜语境判别：AI 特征是否构成编辑问题（v1.0.0）

判断确定性脚本圈出的疑似 AI 式表达是否构成真实编辑问题：逐项"应修改/应保留"二元判断 + 语境功能 + 逐字可回查依据 + 处理方向；不改写原文、不扩大候选范围。完整判定协议与异常处置表见根目录 `SKILL.md`。

## 最小输入与交付

输入：带黄色高亮候选锚点的 Word 原稿（.docx）、脚本候选清单、作者编辑范围与锁定要求、术语/研究设计说明。输出：`/app/output/result.json`，统一外层字段 `case_id/result/evidence/status/uncertainties`，逐项六字段 `candidate_id/features/verdict/function/evidence/handling`。

## 命令（全部仅用 Python 3 标准库；0=通过 1=失败 2=用法错误）

```bash
# docx → 段落文本 + 黄色高亮候选锚点（zipfile+ElementTree，不用 python-docx）
python3 scripts/context_tool.py extract CASE.docx --case-id C01 \
    --text-out manuscript.txt --candidates-out candidates_draft.json
# 结构闸：统一外层五字段、逐项六字段、二元判断、依据结构
python3 scripts/context_tool.py schema result.json
# 对账闸：候选缺项/重复/越界/case_id 不符
python3 scripts/context_tool.py coverage result.json --candidates candidates.json
# 回查闸：引文逐字回原文 + locator 段级定位
python3 scripts/context_tool.py evidence result.json --text manuscript.txt
# 边界闸：禁改写字段、preserve/protect 必填、锁定段禁改
python3 scripts/context_tool.py boundary result.json --candidates candidates.json
# 交付总闸：四合一 + 统计摘要
python3 scripts/context_tool.py audit result.json --candidates candidates.json --text manuscript.txt
# 增益对照：同 case_id + 同候选集才比较；耗时/请求未实测保持 null
python3 scripts/context_tool.py gain baseline_result.json result.json --candidates candidates.json --text manuscript.txt
```

错误码速查：`INPUT_*`（材料缺失/不可读）、`SCHEMA_*`（字段/枚举/结构）、`COVERAGE_*`（缺项/重复/越界）、`EVIDENCE_*`（引文/定位）、`BOUNDARY_*`（改写/保护/锁定段）、`GAIN_*`（不公平对照拒绝）。

## 模板、示例与 bench

- `templates/`：`result_skeleton.json`（输出骨架）、`candidates_template.json`（清单口径）、`judgment_entry.md`（六字段与 R1—R4 对应关系）。
- `examples/minimal/`：8 段合成原稿 + 5 候选 + 全绿 `result.json`（**接口示意，不是正式案例答案**）；`examples/make_demo_docx.py` 可合成演示 docx 做闭环演练。
- 修改任何规则或代码后必须回归：

```bash
python3 bench/bench_run.py   # 32/32
```

## 限制

机检只保证结构、覆盖、逐字回查、边界四类硬约束；二元判断的语义正确性依赖按 `SKILL.md` 第 2 节协议执行的模型判断。正式案例（C01—C03/P01）的 Word 材料 SHA-256 以题面第五节为准；材料缺失或锚点与清单不符时按异常处置表降级并记录，不编造。
