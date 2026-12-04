# 最小示例

8 个循环的英文双列工步级记录（`data.csv`）+ 默认口径配置（`config.json`，15 mg 活性物质）。

```bash
# 从 Skill 根目录执行
python3 scripts/plot_cycles.py examples/minimal/data.csv examples/minimal/config.json out/
python3 scripts/skill_check.py verify examples/minimal/data.csv examples/minimal/config.json out/
python3 scripts/skill_check.py schema out/result.json
```

预期：`plot_cycles` 输出 `{"ok": true, ..., "status": "done", "valid_cycles": 8}`；
`verify` 与 `schema` 均 `ok:true`；`out/figure.svg` 中可见
`Retention @cycle 8: 96.49% (base cycle 1)` 标注与 8 个 `pt-cap` 数据点。
