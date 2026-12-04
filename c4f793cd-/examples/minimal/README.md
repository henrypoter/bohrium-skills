# 最小示例（合成数据，非正式案例）

`raw.csv`：2 组（Control/DrugA）× 4 只小鼠 × 3 次技术重复；`design.json`：线性口径、非配对、SD 误差线。

```bash
python3 ../../scripts/make_plot.py raw.csv design.json out
python3 ../../scripts/check_output.py verify raw.csv design.json out
```

预期：`make_plot` 退出码 0，每组 n = 4（不是 12，技术重复已按个体取均值）；`verify` 退出码 0，`caption.txt` 中写作 `n = 4 (Control), n = 4 (DrugA)`、误差线 `±1 SD`、口径 `arithmetic mean`。生成的 `out/figure.png`（600 dpi 位图）按平台规则不随提交包携带，运行后自行查看。
