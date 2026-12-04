# 最小示例（接口示意，不是正式案例答案）

`minimal/` 是一个 8 段合成原稿 + 5 个脚本候选 + 一份通过全部机检的 `result.json`，
用来演示输入/输出契约；字段口径见根目录 `SKILL.md` 与 `templates/`。
**它不是 P01/C01—C03 正式案例的答案，不得把示例判定照搬到正式案例。**

闭环演练（全部纯标准库）：

```bash
# 1) 合成一个带黄色高亮的演示 docx（二进制，只写临时目录，不进提交包）
python3 examples/make_demo_docx.py examples/minimal/manuscript.txt \
    examples/minimal/candidates.json /tmp/demo.docx

# 2) 抽取段落与黄色高亮锚点，重建候选清单草稿
python3 scripts/context_tool.py extract /tmp/demo.docx --case-id DEMO \
    --text-out /tmp/demo.txt --candidates-out /tmp/demo_candidates.json

# 3) 对示例判定跑四合一总闸（应为 pass: true，退出码 0）
python3 scripts/context_tool.py audit examples/minimal/result.json \
    --candidates examples/minimal/candidates.json \
    --text examples/minimal/manuscript.txt
```
