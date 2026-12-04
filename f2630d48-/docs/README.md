# 科研绘图·文字修正与中英双语排版 v1.0.0

## 最小输入与交付

输入 `/input/case.json`、`/input/task.md`、原图 PNG、已确认的替换文字/中英对照表、字体要求；先规范化为 `correction_spec.json`（模板 `templates/correction_spec.json`）。输出 `/app/output/`：修正后的图片（仅案例要求的语言版本）、标签核对结果（模板 `templates/label_check_report.md`）、`result.json`（骨架 `templates/result.template.json`）。完整规则见根目录 `SKILL.md`，版本记录见 `REVISION.md`。

## 命令（全部仅用 Python 3 标准库）

```bash
# 1) 由 spec 生成逐字替换计划（对照表缺条目/缺语言即阻断并提问，不自行翻译）
python3 scripts/graphics_tool.py plan correction_spec.json > correction_plan.json
# 2) 复核计划：替换文字逐字回对照表、来源可定位、原文引用逐字、无漏标签
python3 scripts/graphics_tool.py verify correction_spec.json correction_plan.json
# 3) 排版实算：溢出/重叠/遮挡/字号过小/字号失衡/越出画布；--fix 缩字号重排+平移试修
python3 scripts/graphics_tool.py layout layout.json --fix --out layout_fixed.json
# 4) 像素保护：纯标准库解码 PNG，非标签区改动比例超阈值即失败并给网格定位
python3 scripts/graphics_tool.py diff original.png edited.png --mask correction_spec.json \
  --margin 1 --pixel-tolerance 8 --ratio 0.001 --report diff_report.json
# 5) result.json 契约检查
python3 scripts/graphics_tool.py schema /app/output/result.json
# 6) 闭环审计：final_text 重导对照表逐字比对、artifact SHA-256、layout/preservation 声明数字重算
python3 scripts/graphics_tool.py audit /app/output/result.json --spec correction_spec.json \
  --layout layout_fixed.json --original original.png --edited /app/output/edited.png
# 7) 使用增益对照：同 case_id + 同输入 SHA-256 才比较，否则拒绝
python3 scripts/graphics_tool.py gain baseline_result.json /app/output/result.json
```

退出码：0=通过，1=机检失败/阻断（stdout JSON 带 `error_code` 或 `errors[].code` 与定位），2=用法或输入文件不可读。失败不代表可忽略：按 `unchecked/change_log` 记录并降级 `status`。

## 回归

```bash
python3 bench/bench_run.py   # 34 项：正向零误杀 + 变异必命中，全绿退出码 0
```

bench 全部夹具运行时合成于临时目录（含纯标准库编码的 PNG），不依赖任何外部文件或第三方库。

## 适用限制

- 替换文字与中英对照以案例给定为准；Skill 不自行翻译、不删科学限定语、不改变案例要求的语言版本（`keep_language` 强制保持）。
- PNG 解码支持 8-bit 非隔行 灰度/RGB/灰度+α/RGBA；16-bit、隔行、调色板格式报 `PNG_UNSUPPORTED`，不静默跳过。
- 换行/溢出用 em 字宽启发式实算（CJK≈1.0em、拉丁按词），是排版风险拦截而非像素级渲染断言；最终以 `diff` 与人工复核为准。
- `diff` 阈值/容差（`--ratio/--pixel-tolerance/--margin`）随案例图像特性调整并写入 result.json `preservation`。
