# 最小调用示例（接口示意，不是正式案例结果）

输入（合成示例，取自 bench fixtures，非正式测试案例）：
- 研究问题：`bench/fixtures/question.txt`（脓毒性休克中去甲肾上腺素 vs 多巴胺）
- 文献源：`bench/fixtures/src/paperA.txt`、`paperB.txt`、`paperC.txt`

调用流程（在 Skill 根目录执行）：

```bash
# 1. 拆解并过闸
python3 scripts/research_tool.py decompose bench/fixtures/question.txt --out /tmp/tree.json
python3 scripts/research_tool.py treecheck /tmp/tree.json
# 2. 检索计划并过闸
python3 scripts/research_tool.py plan /tmp/tree.json --sources pubmed,cnki > /tmp/plan.json
python3 scripts/research_tool.py plancheck /tmp/plan.json --tree /tmp/tree.json
# 3. 按模板组装 result.json（示例骨架见 bench/fixtures/good_result.json）后过交付闸
python3 scripts/research_tool.py schema bench/fixtures/good_result.json
python3 scripts/evidence_tool.py quote  bench/fixtures/good_result.json --src-dir bench/fixtures/src
python3 scripts/evidence_tool.py matrix bench/fixtures/good_result.json --src-dir bench/fixtures/src
python3 scripts/evidence_tool.py audit  bench/fixtures/good_result.json --src-dir bench/fixtures/src
python3 scripts/evidence_tool.py replay bench/fixtures/good_result.json
```

示意输出（**示例，非正式案例结果**）：

```json
// audit 命令
{"ok": true,
 "aspects": {"问题拆解": true, "检索覆盖": true, "证据回链": true,
             "冲突证据": true, "综合结论": true, "研究空白": true},
 "evidence": 6, "conclusions": 4, "linked_conclusions": 3, "quotes_checked": 6}
```

异常分支演示（变异必命中）：把某条证据的 `quote` 改动一字，`quote` 命令即返回退出码 1 与 `EVIDENCE_QUOTE_MISMATCH`；完整 36 项回归见 `python3 bench/bench_run.py`。
