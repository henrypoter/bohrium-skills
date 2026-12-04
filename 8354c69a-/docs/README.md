# 实验结果解释与异常分析
五段结论 + 异常维度绑定 + 原因可检验性排序 + 逐字引文可核验 + 同输入同权限增益对照 + 异常处置六类覆盖。

- 模板：`docs/result_template.json`
- 最小调用示例：`docs/minimal_example.md`

```bash
python3 bench/bench_run.py  # 23/23
python3 scripts/interp_tool.py selfcheck <result.json>  # 闭环机检
```
