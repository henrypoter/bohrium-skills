# 机检命令清单（全部纯标准库可执行）

设 `<IN>` 为输入目录（figure.json + TIFF + 元数据），`<OUT>` 为输出目录。

## 生成
```bash
python3 make_figure.py <IN> <OUT>
```

## 判据机检（题面"判断本课题是否做对"逐条 ↔ 检查组）
```bash
python3 tools/validate_figure.py <IN> <OUT>            # 全部 7 组，退出码 0 即全过
python3 tools/validate_figure.py <IN> <OUT> --json     # 机器可读结果
python3 tools/validate_figure.py <IN> <OUT> --only=channels   # 单组复跑
```

| 检查组 (--only) | 对应题面判据 | 机检方式（全部真算，期望值由原始输入重算） |
|---|---|---|
| `channels` | 通道是否对应正确 | 页↔通道映射重算并比对 figure_info.json；SVG 内嵌位图逐字节等于"该 TIFF 页按记录范围归一化+伪彩"的重算结果 |
| `metadata` | 物理像素尺寸、位深等元数据读取与单位换算是否正确 | 宽高/位深比对 TIFF 标签；像素尺寸按元数据原单位重新换算 µm 比对记录值（rel tol 1e-9） |
| `range` | 同一通道显示范围跨样品是否一致 | 重算自动/显式范围；检查每样品记录值逐项相等且等于重算值 |
| `merge` | 伪彩合成是否符合规则 | Merge 面板逐字节等于各通道伪彩图加性合成重算 |
| `scalebar` | 比例尺长度是否严格按实际像素尺寸计算 | `length_px == round(长度/像素尺寸)`；SVG rect 宽度、标签文本、PNG 光栅条、figure_info 记录四方一致；实测长度偏差 ≤5%（像素取整） |
| `raster` | 导出图稿与记录是否一致（位图部分） | figure.png 画布尺寸、pHYs=11811(300 dpi)、面板区域 5×5 抽样逐像素比对、比例尺条内部实心 |
| `info`/`files` | 导出文件与 figure_info.json 记录是否一致 | 五文件齐备可解析；SVG 文字为可编辑 `<text>`；PDF 结构/页面尺寸/图像对象数；result.json 平台字段与 gain.command |

## 基准测试（正向零误杀 + 变异必命中 + 异常处置 + 增益）
```bash
python3 bench/bench_run.py
```

## 使用增益对照（基础 Agent vs 本 Skill，同输入同权限）
```bash
python3 bench/naive_agent.py <IN> <BASELINE_OUT>
python3 bench/compare_gain.py <IN> <BASELINE_OUT> <OUT> <RESULT_JSON>
# 结果写入 <RESULT_JSON> 的 gain 块：baseline/this_skill 通过数与 gain 值
```

## 最小示例
```bash
python3 examples/make_example.py    # 生成输入→跑图→机检，一条龙
```
