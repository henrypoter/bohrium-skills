# 最小示例（minimal example）

提交包只收文本文件，因此示例输入不预置二进制 TIFF，而是由脚本现场生成：

```bash
python3 examples/make_example.py
```

执行内容（三步，全自动）：

工作目录默认为系统临时目录下的 `b4718418_example/minimal_case/`（可用环境变量 `EXAMPLE_WORK` 覆盖）——生成的 TIFF/PNG/PDF 为二进制，按规则不落在提交包内。

1. 在 `<工作目录>/input/` 生成：
   - `figure.json` — 1 个样品（Demo）、2 个通道（DAPI/EGFP）、开启 Merge、显式 2 µm 比例尺；
   - `demo.tif` — 双页 16 位灰度 TIFF（64×48，合成荧光斑图），首页 ImageDescription 内嵌 OME-XML（PhysicalSizeX/Y = 0.13 µm，通道名 DAPI/EGFP）。
2. 调用 `python3 make_figure.py <工作目录>/input <工作目录>/output` 生成 figure.svg / figure.pdf / figure.png / figure_info.json / result.json。
3. 调用 `python3 tools/validate_figure.py` 做全量机检，全部通过即退出码 0。

预期输出末尾为 `== N/N checks passed ==`。
