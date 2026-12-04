# XRD 图稿自查与修复 Skill — 使用说明

纯 Python 3 标准库，无第三方依赖。

## 调用

```bash
python3 fix_figure.py <图稿包目录> <输出目录>
```

- 输入目录须含：`figure.svg`、`figure.png`、`data.json`、`tools/svg2png.py`（约定双面板模板）。
- 输出目录生成：`figure.svg`（修复后）、`figure.png`（重新导出）、`issues.json`（逐项问题报告）、`result.json`（平台约定）。
- 退出码：0=完成（可能含已修复问题）；2=输入不可恢复（此时输出目录仍写入 `status=failed` 的 result.json，不伪造其他产物）。

## 机检命令

| 命令 | 作用 | 退出码 |
|-|-|-|
| `python3 scripts/xrd_audit.py check <图稿包目录>` | 只读判定，不改文件 | 0 无问题 / 1 有问题 / 2 输入错误 |
| `python3 scripts/xrd_audit.py consistency <figure.svg> <figure.png>` | 矢量图与位图逐像素一致 | 0 一致 / 1 不一致 |
| `python3 scripts/xrd_audit.py verify <图稿包目录> <输出目录>` | 交付总闸：产物齐全、曲线零改动、改动与 issues.json 对账、svg/png 一致、result 摘要与哈希属实 | 0 通过 / 1 失败 |
| `python3 scripts/xrd_audit.py gain <baseline_result.json> <skill_result.json>` | 同输入（SHA-256 一致）增益对照 | 0 可算 / 2 拒绝跨输入比较 |
| `python3 scripts/svgmini.py render <in.svg> <out.png> [--scale N]` | 标准库回退渲染 | 0 成功 / 2 失败 |

## data.json 约定（schema `xrd-figure-pack/v1`）

```json
{
  "schema": "xrd-figure-pack/v1",
  "figure": {"width": 960, "height": 420, "layout": "double-panel"},
  "axes": {"x": {"label": "2theta (deg)", "min": 10, "max": 80, "ticks": [10, 20, 30, 40, 50, 60, 70, 80]},
           "y": {"label": "Intensity (a.u.)", "min": 0, "max": 100, "ticks": [0, 20, 40, 60, 80, 100]}},
  "samples": [{"id": "S1", "name": "NCM-111", "color": "#D7263D",
               "pdf_card": "PDF#04-009-8712",
               "peaks": [{"two_theta": 18.72, "intensity": 100, "label": "18.72"}],
               "pattern": [[10.0, 2.0], [10.5, 2.1]]}]
}
```

`figure.svg` 元素绑定：`curve-<样品id>`、`peak-label-<样品id>-<i>`、`legend-label-<样品id>`、`legend-swatch-<样品id>`、`pdf-card-<样品id>`、`x-tick-<i>`、`y-tick-<i>`。判定容差与 evidence 规则见 SKILL.md 第 2 节；完整模板见 `templates/`。

## 限制

- 仅限约定双面板 XRD 模板与五类标注/对应错误；不做物相识别与结构分析。
- 实验曲线与原本正确的数据位置严禁修改；曲线颜色异常只报不修（记 unchecked）。
- 绑定元素缺失时不猜测归属，记 unchecked 转人工。
- `svgmini` 渲染内核覆盖模板子集（rect/line/polyline/polygon/circle/path(M,L,H,V,Z)/内置 5x7 点阵 text/translate/scale）；模板外特性显式报错。位图一致性机检在与 svgmini 兼容的渲染链路下为逐像素精确；使用图稿包自带渲染器时以 `consistency` 输出为准。
- 提交包仅文本文件；`figure.png` 由 `tools/svg2png.py` 运行时生成。

## 自测

```bash
python3 fix_figure.py examples/minimal /tmp/xrd-out
python3 scripts/xrd_audit.py verify examples/minimal /tmp/xrd-out
python3 bench/bench_run.py        # 35/35
```
