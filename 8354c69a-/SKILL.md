---
name: result-interpretation
description: 实验结果解释与异常分析：五段结论(趋势/异常点/原因/复核/后续实验)、异常点绑定批次通道维度、原因按可检验性排序、每条结论回指数据文件与字段、可复算
---

# 实验结果解释与异常分析

把一份实验数据解释成**五段可检查的结论**：结果趋势、异常点、可能原因、复核步骤、后续实验建议。每条结论都要回指到具体数据文件、字段、阈值与版本，让人能照着复算。

**不适用**：实验方案设计、统计分析软件替代、新发现的事实认定。本 Skill 产出的是「可复核的解释性结论」，判定依据透明，不替代研究者的最终科学判断。

## 判对（本题评分核心，不看写了多少结论）

1. 五段结论是否齐备且可检查（趋势/异常/原因/复核/后续）。
2. 趋势方向、拐点、幅度是否与原始读数一致；异常点是否落在真正异常的对象上；原因是否有数据支持。
3. 是否覆盖全部指标、对照、重复与边界，并交代未解释部分。
4. 每条结论能否回指具体数据文件、字段、阈值与版本，他人能否复算。

## 调用
- 输入：`/input/case.json`、`/input/task.md`、数据文件（表格读数/曲线轨迹/图谱与论文/多 sheet 工作簿）
- 输出：`/app/output/result.json`
- 工具：`scripts/interp_tool.py`（纯标准库，命令见下）

| 命令 | 机检内容 |
|-|-|
| `interp_check` | 五段完整性、异常绑定维度、原因按可检验性降序、复核可执行 |
| `schema` | 交付契约：数据文件/字段/阈值/版本可复算 |
| `trace_check` | 每条结论逐字引文回原文(quote) + 定位到句或字段(locator) + 数值真算不编造 |
| `gain_check` | 同输入同权限 baseline/skill 对照指标 + method(对照方法与计算命令)，自动算 delta |
| `exceptions_check` | exception_log 逐条覆盖题面点名六类失败情形：识别信号 signal + 具体动作 action |
| `selfcheck` | 闭环跑通：以上五项机检依次执行并汇总 |

## 工作流（五个方向逐一过）

### 0. 锁定数据版本
记录 `analysis_version` + `data_sources`（每个数据文件 + 字段 + 阈值 + 版本），否则结论无法复算。

**每条结论（趋势/异常/原因）必须带三件套**，`trace_check` 机检：
- `locator`：定位到句或字段，格式 `文件名#字段` 或 `文件名:句子`；文件名必须已在 `data_sources` 登记。
- `quote`：逐字引文回原文（原始读数/表格单元/论文原句），禁止改写复述。
- 数值真算：`deviation` 等偏离量必须含具体数值，由 quote 中的原始读数算出，不写"明显偏高"。

### 1. 结果趋势（方向1）
从读数给走势、拐点、平台期、偏离幅度，每条写明所依据的**区间、对照、拟合方式**。方向/拐点/幅度必须与原始读数一致，不凭空画趋势。

### 2. 异常点（方向2）
在样本、批次、通道、孔位、时间点等维度上定位异常，每条给：`dimension`（绑定到哪个维度）、`severity`、`threshold`（判定阈值）、`deviation`（与对照或重复的偏离关系）。**异常必须落在真正异常的对象上**，不是"某批数据偏高"这种悬空判断。

### 3. 可能原因（方向3）
按**证据强度/可检验性降序**给原因候选，每条带：
- `evidence_support` 支撑证据
- `evidence_exclude` 排除证据（能排除什么）
- `correlation_risk` 把相关误当因果的风险
原因排序必须可解释，不是"都可能是原因"。

### 4. 复核步骤（方向4）
把结论拆成第二个人能执行的核查动作：回查具体数据文件与字段、核对批次与设备日志、加做对照或平行重复。每条有 `action` + `target`。

### 5. 后续实验建议（方向5）
依据原因候选与证据缺口给下一轮实验改动：补对照、加密采样点、调整参数范围、扩大重复数。每条有 `rationale`。

### 6. 增益对照（同输入同权限）
同一份案例输入、相同权限，基础 Agent vs 本 Skill 各跑一次，结果写入 `gain`：
- `method`：对照方法与计算命令（如何跑、如何 diff）。
- `baseline` / `skill`：同一套数值指标，至少含 `trend_agreement`（趋势判读一致率）、`anomaly_hit`（异常定位命中率）、`rework_items`（人工返工条目数）。
- `gain_check` 自动计算 delta；不虚构对照分数。

### 7. 异常处置（逐条覆盖题面点名失败情形，写入 `exception_log`）
| type | 识别信号 signal | 具体动作 action |
|-|-|-|
| `missing_data` 数据缺失 | 关键字段/批次读数为空或行数对不上 | 标 `unexplained`/`unknown`，不臆造读数 |
| `unit_inconsistent` 单位不一致 | 同指标跨表/跨批单位不同（如 mg/L 与 μg/mL 混用、量纲差 10^n） | 统一换算并记录换算式；无法确认单位时标 `uncertainty` |
| `insufficient_replicates` 重复数不足 | 复孔/重复 n<3 或组内 CV 过大 | 标低置信，注明"重复不足以支撑"，不强行下结论 |
| `missing_control` 对照缺失 | 无空白/载体/历史对照可比对 | 结论降级并注明"无对照，偏离判断不可靠" |
| `saturated` 读数超量程或饱和 | 读数顶到量程上限/平台截断/标记 OVER | 该点标 `saturated`，不当作真实异常 |
| `conflicting_conclusions` 结论互相冲突 | 两条结论指向相反方向或矛盾归因 | 并列呈现，标 `uncertainty`，不无依据取舍 |
| （其他）数据需申请 | 材料未随案例提供 | 标 `blocked` + 申请途径 |

`status` 为 `issues/partial/failed` 时，`exception_log`/`unexplained`/`uncertainty` 至少一处留痕（`exceptions_check` 机检）。

### 8. 诚实输出与闭环
```bash
python3 scripts/interp_tool.py schema           /app/output/result.json
python3 scripts/interp_tool.py interp_check     /app/output/result.json
python3 scripts/interp_tool.py trace_check      /app/output/result.json
python3 scripts/interp_tool.py gain_check       /app/output/result.json
python3 scripts/interp_tool.py exceptions_check /app/output/result.json
python3 scripts/interp_tool.py selfcheck        /app/output/result.json   # 闭环：一次跑全
python3 bench/bench_run.py                                             # 提交前自测，须全绿
```

## result.json 契约
```json
{
  "case_id": "", "status": "pass|issues|partial|failed",
  "analysis_version": "v2 / 2026-12-04",
  "data_sources": [{"file": "", "field": "", "threshold": "", "version": ""}],
  "trends": [{"direction": "", "interval": "", "control": "", "fitting": "", "knee": "", "deviation": "+15%",
              "locator": "file#field", "quote": "逐字引文回原文"}],
  "anomalies": [{"dimension": "batch", "severity": "", "threshold": "", "deviation": "偏离对照 2.8σ",
                 "evidence": "", "locator": "file#field", "quote": "逐字引文回原文"}],
  "causes": [{"candidate": "", "evidence_support": "", "evidence_exclude": "", "correlation_risk": "",
              "testability": 3, "locator": "file#field", "quote": "逐字引文回原文"}],
  "recheck_steps": [{"action": "", "target": ""}],
  "next_experiments": [{"change": "", "rationale": ""}],
  "unexplained": [],
  "gain": {"method": "同输入同权限对照方法与计算命令",
           "baseline": {"trend_agreement": 0, "anomaly_hit": 0, "rework_items": 0},
           "skill":    {"trend_agreement": 0, "anomaly_hit": 0, "rework_items": 0}},
  "exception_log": [{"type": "missing_data|unit_inconsistent|insufficient_replicates|missing_control|saturated|conflicting_conclusions",
                     "signal": "识别信号", "action": "具体动作"}],
  "unchecked": [], "uncertainty": [], "change_log": []
}
```
可复用模板：`docs/result_template.json`；最小调用示例：`docs/minimal_example.md`。

## 底线
趋势回读数、异常落对象、原因有证据且按可检验性排序、复核可执行、每条结论可复算。不把未解释的说成已解释。
