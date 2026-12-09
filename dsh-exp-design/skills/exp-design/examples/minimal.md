# minimal — 最小 5 步跑通

在 `dsh-exp-design/skills/exp-design/` 目录下，用自带脱敏样例 5 步验证引擎主链路：

```bash
# 1. 引擎自检（5 项冒烟，应 pass）
python3 scripts/expkit.py selftest

# 2. 方案结构完整性（假设可证伪/变量三类标注/步骤资源绑定，应 pass）
python3 scripts/expkit.py check --protocol samples/proto.json --out /tmp/check_report.json

# 3. 对照组设计（≥2 类对照、声明排除混杂、覆盖目标变量，应 pass）
python3 scripts/expkit.py controls --protocol samples/proto.json --out /tmp/controls_report.json

# 4. 参数可行域核对（值在手册限值内、单位一致、互斥不同启，应 pass）
python3 scripts/expkit.py params --protocol samples/proto.json --spec samples/feasible.json --out /tmp/params_report.json

# 5. 可行域参数优化（推荐必落网格内，应 pass）
python3 scripts/expkit.py optimize --problem samples/problem.json --out /tmp/optimize_result.json
```

每步 stdout 都是一个 JSON 信封，退出码 0=pass / 1=violation / 2=error。
第 5 步实测输出：推荐 `{"temperature": 250.0, "time": 120.0}`，预测产率 88.0%，可行点 20/20。

想继续：审查链路见 `README.md` 第 2 节全量命令（review → resources → ethics → verify），
解读链路（interp → trace）与交付总闸（audit → gain）同样在 README.md。
