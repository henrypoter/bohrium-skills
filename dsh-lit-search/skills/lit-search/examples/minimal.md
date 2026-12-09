# minimal — 最小 5 步跑通

在产品根目录 `dsh-lit-search/` 下，用现成样例 5 步验证全链路（`E=skills/lit-search/scripts/seekit.py`，`S=samples`）：

```bash
# 1. 引擎自检：4/4 冒烟必须全过，否则先修环境
python3 $E selftest

# 2. 筛选核对（干净输入 → exit 0）
python3 $E screen --candidates $S/candidates_ok.json --criteria $S/criteria.json

# 3. 覆盖率复算（变异输入 → exit 1，演示 MISS_UNCLASSIFIED 拦截）
python3 $E coverage --reference $S/reference.json --results $S/results.json

# 4. 交付总闸：五要点 + 产物哈希（→ exit 0）
python3 $E audit --result $S/result.json

# 5. 增益对照：同输入同权限 delta（→ exit 0）
python3 $E gain --baseline $S/baseline.json --skill $S/result.json
```

判读：每步 stdout 是一个 JSON 信封；`status` 为 `pass`/`violation`/`error` 对应退出码 0/1/2。违例逐条看 `violations[].code` 与 `target`，修复后重跑；退出 2 是输入/环境问题，按 `metrics.error.code` 补齐材料。

想从空白开始：`python3 $E spec --name candidates`（或 reference/records/assessment/manifest/result）打印输入模板，填好后按 SKILL.md 第 3 节的命令序列跑。
