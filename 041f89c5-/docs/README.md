# 科研选题与创新性评估 v2.1.0

完整输入、四项交付、异常表和 result.json 契约见 `../SKILL.md`。核心判对闸：问题可证伪；检索日志可复跑；**每条引文逐字回原文文件核验（quote_check）**；创新与最近邻逐维比较并回链；可行性前提有来源或显式假设；定量结论公式可重算（compute_check）；重复文献去重（dedup_check）；冲突与综合结论一致；gain 同输入同权限对照契约闭合（gain_check / gain_compare）；输入/来源版本哈希可复算。

## 快速验证

```bash
python3 scripts/syn_tool.py verify_all bench/fixtures/good_result.json \
  --input bench/fixtures/case.json --source-root bench/fixtures/sources
python3 scripts/syn_tool.py gain_compare \
  --baseline bench/fixtures/baseline_result.json --skill bench/fixtures/good_result.json \
  --input bench/fixtures/case.json --source-root bench/fixtures/sources
python3 bench/bench_run.py
# total 42/42
```

也可分步跑 `schema / question_check / search_check / cite_check / quote_check / novelty_check / feasibility_check / decision_check / dedup_check / compute_check / gain_check / provenance_check`（`verify_all` 即按此顺序聚合 13 闸）。

fixture 为纯合成接口示例，`baseline_result.json` 是演示 gain_compare 接口的合成弱输出，均不是正式案例输出。正式结果还需用 `/input` 实际材料重新生成所有字段、时间与哈希，并由平台白板作为 gain_compare 的 baseline。
