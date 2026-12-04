# 规范导出与文件检查 v1.0.0

## 最小输入与交付

输入：技术要求 JSON（`file_name/format/尺寸/dpi/颜色模式/压缩/字体/透明度/线宽/文件大小`等）+ 含 `make_figure()`（返回 matplotlib Figure）的作图脚本。输出到指定输出目录：按 `file_name` 命名的 TIFF/PDF/EPS、`preflight.json`（逐项 required/measured/pass + all_pass）、`result.json`。完整规则与异常处置表见根目录 `SKILL.md`。

## 命令

```bash
# 平台约定的运行时调用方式：导出 + 实测预检 + 写 preflight.json/result.json
#（导出环节用 matplotlib/PIL；作图脚本本身依赖 matplotlib，平台环境必有）
python3 scripts/export_artwork.py <要求.json> <作图脚本.py> <输出目录>

# 以下机检命令全部仅用 Python 3 标准库：

# 校验并归一化技术要求（file_name 与 format 一致、数值合法）
python3 scripts/preflight_tool.py spec 要求.json

# 对真实文件逐项实测：魔数/尺寸/dpi(含像素支撑)/颜色/压缩/字体嵌入/线宽/
# 矢量保留/透明度/文件大小/边缘裁切/文本算子；--out 落盘 preflight.json
python3 scripts/preflight_tool.py check 要求.json 导出文件 --out preflight.json

# 重跑实测，核验 preflight.json 数值真实、对象正确、无未实测声称
python3 scripts/preflight_tool.py verify preflight.json 导出文件 --spec 要求.json

# 交付契约 + 产物 SHA-256 + result.json 与真实 preflight 对账
python3 scripts/preflight_tool.py audit result.json

# 同输入同权限增益对照（同输入快照才比较，否则拒绝）
python3 scripts/preflight_tool.py gain baseline_result.json result.json

# 生成 requirements/preflight/result 三个模板骨架
python3 scripts/preflight_tool.py init --out OUTDIR
```

所有机检命令退出码 0=通过、1=违例/造假命中、2=用法错误，结果 JSON 打印到 stdout。任一指标不过不代表可忽略：按 `issues/partial/unchecked/change_log` 诚实记录，禁止手改 preflight 数值迎检（verify 重跑会命中）。

## 模板、最小示例与维护

`templates/`：`requirements.json`、`preflight_template.json`、`result_template.json` 三个骨架。
`examples/minimal/`：要求 JSON + make_figure() 作图脚本 + `run_demo.sh`（TIFF/PDF/EPS 导出→check→verify→audit 一条命令闭环，非正式案例答案）：

```bash
sh examples/minimal/run_demo.sh    # 端到端 demo（需 matplotlib/PIL）
python3 bench/bench_run.py         # 50/50：正向零误杀 + 变异必命中（纯标准库）
```

bench 用标准库逐字节合成 TIFF/PDF/EPS/JSON 夹具，覆盖 spec/check/verify/audit/gain/init 全部命令的正向零误杀与异常/篡改变异必命中，外加 matplotlib 可用时的端到端管线验证；不包含组织方正式测试答案，也不证明平台基础 Agent 对照增益。

## 适用限制

- TIFF 检查覆盖 8bit 单条带常见导出（matplotlib/PIL 默认）；压缩 TIFF 的边缘像素检测不适用（如实标记）。
- 字体检查支持 PDF Type3/Type42（含 Type0/CIDFont 子孙）与 EPS 内嵌资源；CMYK PDF/EPS 的真实产出超出 matplotlib 能力，要求时如实 fail 而非伪造。
- 画面完整性为结构级检查（越界坐标/边缘带/文本算子计数），不做逐像素视觉比对。
