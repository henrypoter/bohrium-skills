# 文献研究质量评价

## 用途
加载后用协议化流程完成可复核的文献检索与筛选；输出 `result.json` + 标注/仲裁/审计工作表。每条判定落到逐字引文与句/字段级定位，指标全部真算可重算。

## 调用
1. 读 `/input/case.json` 与 `/input/task.md`，按 `templates/protocol.md` 写协议（含检索日期与标准版本）。
2. 检索 → `dedup` 去重 → 双人独立标注 → `agreement` 算 κ → 仲裁 → `audit` 校验闭合与指标真算 → `evidence` 核验引文逐字回原文 → 写 `result.json` → `schema` 自检。
3. 需要增益证据时：`gain` 从 gold/baseline/skill 三组判定计算对照指标；需要偏倚分级时：`grade` 按显式阈值汇总四档判定。
4. 输出到 `/app/output/`。

## 命令（纯标准库，无外部依赖）
```bash
python3 scripts/search_tool.py dedup     records.json      # 精确重复组 + 近似候选（预印本/正式版）
python3 scripts/search_tool.py agreement pairs.json        # 决策一致率 / Cohen's κ / 分歧清单
python3 scripts/search_tool.py audit     result.json       # 计数闭合 + 理由码族别一致 + 声明一致率/κ 重算比对
python3 scripts/search_tool.py evidence  result.json       # 依据片段逐字回原文 + 定位须含页/节/图表/句/字段锚点
python3 scripts/search_tool.py gain      gain_input.json   # 同输入同权限增益对照（gold vs baseline vs skill）
python3 scripts/search_tool.py grade     grade.json        # 偏倚四档按显式阈值汇总分级，有档次无证据强制弃权
python3 scripts/search_tool.py schema    result.json       # 交付契约校验（含 gain 对照块的方法与计算命令）
```

## 最小调用示例（示意，非正式案例结果）
- `bench/fixtures/records.json` → `dedup`：5 条记录，检出 1 组 DOI 精确重复（R1/R2），并把 R1/R3 标为「标题一致 + 同年」的近似候选待裁决。
- `bench/fixtures/pairs.json` → `agreement`：6 条双人标注，一致率 0.6667、κ 0.3333、3 处分歧（1 处理由码、2 处决策）。
- `bench/fixtures/good_result.json` → `audit`：闭合通过（4→4→4）；`evidence`：4 条判定的片段均为原文逐字子串且定位含锚点。
- `bench/fixtures/gain_input.json` → `gain`：baseline 准确率 0.5、skill 1.0，改善记录 R2/R3，人工核对节省 0.625。
- `bench/fixtures/grade_input.json` → `grade`：三维判定（未见迹象/可能存在/证据不足）按阈值汇总为「中风险（存疑）」并回显命中规则。

## 自测
```bash
python3 bench/bench_run.py     # 22 项：七命令正向零误杀 + 变异必命中 + SKILL.md 异常覆盖机检
```

## 适用边界
- 只处理给定题录的**有限快照**；不声称在线全覆盖或全局召回率。
- 不替代同行评审与研究者最终判断；模型判定默认是「待复核建议」。
- 原文未报告的内容一律判「证据不足」，不补齐看起来合理的判断。
