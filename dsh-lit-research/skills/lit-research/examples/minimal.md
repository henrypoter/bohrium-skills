# 最小跑通（5 步）

在产品根目录（`dsh-lit-research/`）原样执行以下 5 条命令即可复跑最小链路
（selftest → decompose → plan → quote → matrix），全程离线、纯标准库。

```bash
LK=skills/lit-research/scripts/litkit.py

# 1. 引擎自检：7 项冒烟
python3 $LK selftest

# 2. 问题结构化：六要素槽位 + 子问题 DAG
python3 $LK decompose --question samples/question.txt --out /tmp/plan.json

# 3. 检索规划：布尔检索式 + 拓扑调度 + 停止条件
python3 $LK plan --plan /tmp/plan.json --out /tmp/search_plan.json

# 4. 逐字引文回查：每条 quote 回链到来源文件行号
python3 $LK quote --source samples/sources --claims samples/claims.json

# 5. 证据矩阵：结论↔证据↔子问题回链 + 冲突双向披露
python3 $LK matrix --plan /tmp/plan.json --evidence samples/evidence.json --out /tmp/matrix.md
```

## 预期输出（实跑核对）

| 步 | 退出码 | summary |
|---|---|---|
| 1 selftest | 0 | `selftest 7/7 passed` |
| 2 decompose | 0 | `6/6 slots covered, 6 subquestions, DAG acyclic` |
| 3 plan | 0 | `6 steps scheduled in topological order, 0 violation(s)` |
| 4 quote | 0 | `6/6 quotes verified verbatim` |
| 5 matrix | 0 | `matrix: 7 evidence, 6/6 subquestions covered, 1 conflict(s), 0 gap(s), 0 violation(s)` |

产物：`/tmp/plan.json`（6 子问题 DAG）、`/tmp/search_plan.json`（6 步检索计划）、
`/tmp/matrix.md` + `/tmp/matrix.json`（7 条证据、SQ5 一组支持/反对冲突双向列出）。

每条命令 stdout 恒为单个 JSON 信封；退出码 0=pass / 1=violation / 2=error。
