# grounded-discussion-drafting 使用说明

讨论起草工作流：从研究记录 + 来源状态明确的讨论提纲出发，起草主张有据、边界清楚的讨论正文，预防冗余防御性表达（待核实疑问写成缺陷、无依据退让），同时保留必要科学限定（设计边界、阴性结果、真实限制）。

## 安装

无安装步骤、无第三方依赖：Python 3.6+ 标准库即可运行。整个包为纯文本文件（md/py/json），不含符号链接，可直接复制使用。

## 调用

```bash
# 1. 材料行号化
python3 scripts/discussion_tool.py extract --src <材料目录> --dst <工作目录>
# 2. 撰写 draft.json（结构见 SKILL.md / templates/discussion_spec.md），机检
python3 scripts/discussion_tool.py check --draft <工作目录>/draft.json \
    --report check_report.json --materials <工作目录>
# 3. 渲染交付
python3 scripts/discussion_tool.py build --draft <工作目录>/draft.json \
    --outdir <输出目录> [--case /input/case.json]
# 4. gain 对照（同输入同权限两次真实运行）
python3 scripts/discussion_tool.py gain --baseline <基础运行目录> --skill <本运行目录> --out gain.json
python3 scripts/discussion_tool.py gain <输出目录>/result.json   # 校验
```

退出码：check / gain 校验有 fail 时为 1，否则 0。bench 自测：`python3 bench/bench_run.py`（19 项，全绿退出码 0）。

## 输入

- 研究记录、讨论提纲等 UTF-8 文本（.txt/.md/.csv/.json/.yaml/.toml/.tex 自动行号化；其他类型标 SKIP 由调用者直接读取）。
- 文体与范围要求：tone / word_range / scope，写入 draft.json 的 `style`。

## 输出

- `discussion.md`：纯正文（不附来源表/自评表）。
- `readback_report.json`：防御性措辞逐句处置 + 提纲三分类汇总。
- `check_report.json`：fails/warns/defensive_fails/word_count 明细。
- `result.json`：case_id、status、outputs、sources、uncertainty、human_review、change_log、（可选）gain 与 output_contract 字段。

## 限制

- 只做“依据核对”不做科学裁决：提纲与材料冲突时以材料原文为准并把冲突写入 uncertainty/human_review。
- 防御性措辞识别基于标记词表（templates/discussion_spec.md），词表外的委婉退让需人工回读 readback_report 兜底。
- 字数统计口径：CJK 字 + 拉丁词 + 数值各计 1；与期刊 Word 计数可能略有差异。

## 失败处理

逐条见 SKILL.md「异常处理」表：材料缺失、提纲来源状态不明、提纲与材料冲突、材料超长、字数/文体约束无法满足、交付契约字段缺失。任何失败交 `status="partial"` 并写明限制，不编造。

## 自查

1. check 无 fail；2. readback_report 无 `unsupported` 条目；3. result.json 字段齐备；4. discussion.md 纯正文且字数在范围内；5. bench 全绿。

## 复用

换新案例：替换材料目录与 draft.json 内容即可，工具与规则不绑定具体学科；文体/字数由 style 字段注入；提纲来源状态标注格式不同时，先把提纲条目按 verified/unverified/recommendation 三态登记（题面给标注时以标注为准）。
