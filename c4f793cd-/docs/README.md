# 生物实验样本计数与误差线 v1.0.0

## 最小输入与交付

输入：`raw.csv`（长表：组别、独立个体、技术重复、测量值）+ `design.json`（列名映射、组别顺序、是否配对、误差线类型 SD/SEM/CI95、线性或对数口径）。完整规则见根目录 `SKILL.md`，字段模板见 `templates/`，可跑示例见 `examples/minimal/`。

交付（输出目录五件）：`figure.svg`（矢量主稿）、`figure.png`（600 dpi，4500×3000，pHYs=23622 px/m）、`caption.txt`（英文图注）、`stats.json`（统计中间层）、`result.json`（平台约定 + gain 字段 + 真实 SHA-256）。

## 命令（全部仅用 Python 标准库）

```bash
# 1) 按题面约定生成五件产物；退出码 0 成功 / 1 阻断(JSON error_code) / 2 用法错误
python3 scripts/make_plot.py <raw.csv> <design.json> <输出目录>

# 2) 判据机检：从输入独立复算，核对 n=散点数、中心值/误差线、
#    caption 必备句逐字一致、元素无遗漏无截断、PNG 尺寸与 dpi、哈希真实
python3 scripts/check_output.py verify <raw.csv> <design.json> <输出目录>

# 3) 使用增益对照：同 case_id + 同输入 SHA-256 集才比较，否则 GAIN_UNFAIR_COMPARISON
python3 scripts/check_output.py gain baseline_result.json result.json
```

## 统计规则速查（题面口径）

- 技术重复先在*分析尺度*聚合（mean），n = 独立个体数。
- 配对设计：缺任一条件数据的个体整体剔除并留痕。
- 线性：算术均值，误差线 SD / SEM=SD/√n / CI95=t(0.975,n−1)·SEM。
- 对数：先 log10，全部聚合与统计在 log 尺度完成，再换回原单位——中心值=几何均值，误差线原单位下不对称；非正值记录剔除，不置零。
- 散点抖动是确定性的防视觉重叠手段，与“技术重复”无关；配对连线与散点共用抖动坐标，端点精确落点。

## 模板、示例与维护

- `templates/design.template.json`：design.json 全字段模板；`templates/caption_contract.md`：caption 必备句契约（verify 逐字核对）。
- `examples/minimal/`：合成最小输入 + 运行说明（不是组织方正式案例）。
- 修改脚本或规则后必须运行：

```bash
python3 bench/bench_run.py   # 48/48
```

bench 使用临时合成输入，覆盖 3 个正向案例（线性非配对 SD、log10 配对 SEM 含剔除、三组配对 CI95）与 28 项变异必命中，不包含正式测试答案，也不证明平台基础 Agent 对照增益。
