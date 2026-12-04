# 最小调用示例（示意，非正式案例结果）

> 本示例仅说明接口与完整使用流程，输入为虚构最小数据，输出标明为示例，不冒充正式案例结果。

## 1. 输入

`exp1.csv`（虚构示意数据，单位：OD600）：

```csv
batch,channel,conc_uM,rep1,rep2,rep3
1,A,0,0.08,0.08,0.09
1,A,12,0.21,0.20,0.22
1,A,25,0.45,0.44,0.46
1,A,48,0.83,0.82,0.84
1,A,96,0.91,0.90,0.92
3,B,25,0.61,0.60,0.62
```

`case.json`：`{"case_id": "demo1"}`；`task.md`：解释这批读数。

## 2. 调用

1. 按 SKILL.md 五段工作流解释数据，写 `/app/output/result.json`（可用 `docs/result_template.json` 起步）。
2. 机检闭环：

```bash
python3 scripts/interp_tool.py selfcheck /app/output/result.json
python3 bench/bench_run.py   # 提交前自测
```

## 3. 示意输出（示例）

```json
{
  "case_id": "demo1",
  "status": "issues",
  "analysis_version": "v2 / 2026-12-04",
  "data_sources": [{"file": "exp1.csv", "field": "rep1..rep3", "threshold": "3σ", "version": "demo-v1"}],
  "trends": [{"direction": "随浓度上升后进入平台", "interval": "0-96μM", "control": "0μM", "fitting": "logistic",
              "knee": "48μM", "deviation": "48->96μM 仅 +9.6%",
              "locator": "exp1.csv#rep1", "quote": "0.08,0.21,0.45,0.83,0.91"}],
  "anomalies": [{"dimension": "batch=3 通道B", "severity": "major", "threshold": "3σ",
                 "deviation": "同浓度 25μM 下偏离 batch1 通道A +33%", "evidence": "exp1.csv rep1",
                 "locator": "exp1.csv#rep1", "quote": "3,B,25,0.61 对 1,A,25,0.45"}],
  "causes": [{"candidate": "通道B 加样或光路偏差", "evidence_support": "仅 batch3 通道B 偏离，同批内三复孔一致 CV=1.6%",
              "evidence_exclude": "非全局漂移（batch1 通道A 正常）", "correlation_risk": "低", "testability": 3,
              "locator": "exp1.csv#rep1", "quote": "0.61,0.60,0.62"}],
  "recheck_steps": [{"action": "回查 batch3 通道B 原始列与设备日志", "target": "exp1.csv/batch=3,channel=B"}],
  "next_experiments": [{"change": "batch3 通道B 在 25μM 补 3 复孔并加载体对照", "rationale": "区分通道系统误差与真实批次差异"}],
  "unexplained": [],
  "gain": {"method": "基础Agent与本Skill同输入同权限各跑一次，diff 五段命中条目数（示例值）",
           "baseline": {"trend_agreement": 0.5, "anomaly_hit": 0.0, "rework_items": 4},
           "skill": {"trend_agreement": 1.0, "anomaly_hit": 1.0, "rework_items": 0}},
  "exception_log": [{"type": "insufficient_replicates", "signal": "batch3 通道B 仅一个浓度点",
                     "action": "标低置信，补浓度梯度后重判"}],
  "unchecked": [], "uncertainty": [], "change_log": []
}
```

`selfcheck` 预期输出：`{"ok": true, "stages": {"schema": ..., "interp_check": ..., "trace_check": ..., "gain_check": ..., "exceptions_check": ...}}`。
