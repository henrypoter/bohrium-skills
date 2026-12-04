# 图表通道最小调用示例（示例 / synthetic，非正式案例结果）

以下全部为**自拟合成**材料，仅说明接口与全流程，不冒充真实论文图表或正式案例。
bench（`python3 bench/bench_run.py`）会自动生成同样规格的合成 PNG/spec 并跑通全链路。

## 1. 合成输入
- `fig1.png`：64×48 合成 PNG（bench 内用 zlib/struct 现场生成）。
- `table1.csv`：`group,pH,removal` 三列合成表。
- `caption.txt`：`Figure 1. Growth of strain A over 20 s. Error bars show SD (n=3).`

## 2. 调用步骤与命令

```bash
# ① 登记材料（SHA256/尺寸/可读性；截断图在此步即报错）
python3 scripts/chart_tool.py inspect --image fig1.png --table table1.csv \
    --text caption.txt --out work/manifest.json

# ② Agent 看图填写标定规格后真算数字化（x 线性 10px→0s,50px→20s；y 对数 40px→1e6,10px→1e2）
python3 scripts/chart_tool.py calibrate --spec work/calibration.json \
    --out work/digitized.json --manifest work/manifest.json

# ③ 组装 result.json 后自检（契约+数值篡改+引文回查+算式复算，任一 FAIL 不得交付）
python3 scripts/chart_tool.py audit --result /app/output/result.json \
    --extraction work/digitized.json --manifest work/manifest.json --case /input/case.json

# ④ 有同输入基础 Agent 实测后计算公平对照增益（run 四要素不一致即拒绝）
python3 scripts/chart_tool.py gain --baseline work/metrics_base.json \
    --skill work/metrics_skill.json --out work/gain.json
```

## 3. 合成 calibration.json 片段（示例）

```json
{"image_id": "IMAGE1", "panels": [{
  "panel_id": "a", "bbox": [0, 0, 64, 48],
  "axes": {
    "x": {"scale": "linear", "unit": "s", "pixel_anchors": [[10, 0.0], [50, 20.0]],
          "output_decimals": 2, "precision_basis": "两主刻度间距 40px=20s"},
    "y": {"scale": "log10", "unit": "CFU/mL", "pixel_anchors": [[40, 1000000.0], [10, 100.0]],
          "output_decimals": 0, "precision_basis": "每 7.5px 一个数量级"}},
  "series": [{"series_id": "S1", "legend_label": "strain A", "legend_bbox": [1, 1, 5, 3],
              "points": [{"point_id": "P1", "pixel": [30, 25], "tolerance_pixels": [1, 1],
                          "y_error_pixels": [20, 30], "error_semantics": "SD"},
                         {"point_id": "P2", "pixel": [50, 10]}]}],
  "scale_bars": [{"scale_bar_id": "SB1", "pixel_length": 16, "value": 50, "unit": "um",
                  "features": [{"feature_id": "cell1", "pixel_length": 8}]}]}]}
```

## 4. 示意输出 work/digitized.json 片段（示例 / example output）

```json
{"status": "success",
 "points": [{"panel_id": "a", "series_id": "S1", "point_id": "P1",
             "x": 10.0, "y": 10000.0, "x_unit": "s", "y_unit": "CFU/mL",
             "x_scale": "linear", "y_scale": "log10",
             "basis": "pixel_digitized", "status": "digitized",
             "evidence": {"image_id": "IMAGE1", "panel_id": "a", "pixel": [30, 25]}}],
 "measurements": [{"measurement_id": "cell1", "value": 25.0, "unit": "um",
                   "basis": "scale_bar_inferred",
                   "formula": "feature_pixels*(bar_value/bar_pixels)",
                   "inputs": {"feature_pixels": 8, "bar_value": 50, "bar_pixels": 16}}]}
```

读数真算可复核：x = 0+(30-10)×(20-0)/(50-10) = 10.0 s；y = 10^(6+(25-40)×(2-6)/(10-40)) = 1e4；特征尺寸 = 8×(50/16) = 25.0 µm。`audit` 通过标志：`{"ok": true, ...}`。
