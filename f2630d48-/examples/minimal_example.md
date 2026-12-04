# 最小示例：双语散点图改错字 + 保持英文注释

场景：240×180 科研散点图，3 处文字修正——x 轴标题 "Concentraction (mg/L)"（拼写错误）与图例 "Tempereture" 改为中英双语；右侧注释 "Presure" 案例要求保持英文，只改拼写。

## 1. 规范化 spec

`templates/correction_spec.json` 即本例完整输入（可直接使用）：3 个标签逐字记录原图文字，`target_ref` 指向 glossary 三条已确认对照；`L3` 带 `keep_language:"en"`；`protected_regions` 标出曲线区。

## 2. 生成并复核计划

```bash
python3 scripts/graphics_tool.py plan templates/correction_spec.json > /tmp/plan.json
python3 scripts/graphics_tool.py verify templates/correction_spec.json /tmp/plan.json
```

期望：`plan` 退出码 0，L1 的 `replacement_text` 为 `浓度 (mg/L)\nConcentration (mg/L)`、`source` 为 `glossary.G1.bilingual`；L3 因 `keep_language` 输出 `Pressure (kPa)` 且 `language_forced:true`。`verify` 退出码 0、`checked_labels:3`。

## 3. 排版实算

把计划文字连同标签盒写入 `layout.json`（字段同 spec 的 labels，外加 `text/font_pt`），然后：

```bash
python3 scripts/graphics_tool.py layout layout.json --fix --out layout_fixed.json
```

期望：双语标签按 `\n` 两行实算高度，8pt 两行=20px ≤ 盒高 32px，无溢出无重叠，退出码 0。

## 4. 生图 + 像素保护

按 `templates/image_prompt.md` 组装提示词调用修图模型，得到 `edited.png` 后：

```bash
python3 scripts/graphics_tool.py diff original.png edited.png --mask templates/correction_spec.json \
  --ratio 0.001 --report diff_report.json
```

期望：只有标签盒内像素变化，非标签区比例 0.0，退出码 0；若模型改坏曲线则 `NON_TARGET_MODIFIED` 并给出 32×32 网格定位。

## 5. 交付与闭环

按 `templates/result.template.json` 填实算值（layout 计数来自第 3 步、比率与哈希来自第 4 步），然后：

```bash
python3 scripts/graphics_tool.py schema /app/output/result.json
python3 scripts/graphics_tool.py audit /app/output/result.json \
  --spec templates/correction_spec.json --layout layout_fixed.json \
  --original original.png --edited /app/output/edited.png
```

两闸全过即 `status:"ok"`。本例的 34 组正/变体断言由 `bench/bench_run.py` 自动复现（`python3 bench/bench_run.py`）。
