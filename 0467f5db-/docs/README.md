# 检索覆盖率与遗漏分析

## 用途
加载后用协议化流程完成可复核的文献检索与筛选；输出 `result.json` + 标注/仲裁/审计工作表。

## 调用
1. 读 `/input/case.json` 与 `/input/task.md`，按 `templates/protocol.md` 写协议（含检索日期与标准版本）。
2. `freeze` 由独立原始清单构建冻结参考集与分母规则（撤稿/标识/无全文/缺失元数据治理）→ 建 baseline/final hit matrix → 逐条漏检归因 → 定向补检 → `schema` → 需要时 `audit`/`verify` → `covercheck` 复算所有分子分母与真实新增 → `gaincheck` 复算同预算增益 → `recheck` 闭环复核。
3. 输出到 `/app/output/`。

## 命令
```bash
python3 scripts/search_tool.py dedup      records.json     # 精确重复组 + 近似候选（预印本/正式版）
python3 scripts/search_tool.py agreement  pairs.json       # 决策一致率 / Cohen's κ / 分歧清单
python3 scripts/search_tool.py audit      result.json      # 计数闭合 + 理由码族别一致性
python3 scripts/search_tool.py schema     result.json      # 基础交付契约校验
python3 scripts/search_tool.py covercheck result.json      # 冻结分母/命中矩阵/漏检归因/真实补检增量
python3 scripts/search_tool.py freeze     raw_refs.json    # 由独立清单构建冻结参考集（规范标识/查重/盖版本）
python3 scripts/search_tool.py verify     result.json      # 逐字引文回原文 + 定位到实际字段
python3 scripts/search_tool.py gaincheck  result.json      # 同参考集同预算增益对照复算，无对照必须 null
python3 scripts/search_tool.py recheck    result.json      # 闭环复核：抽检一致率复算 + 残余遗漏解释
```

## 最小调用示例（示意，非正式案例结果）
`bench/fixtures/records.json` → `dedup`：5 条记录，检出 1 组 DOI 精确重复（R1/R2），并把 R1/R3 标为「标题一致 + 同年」的近似候选待裁决。
`bench/fixtures/pairs.json` → `agreement`：6 条双人标注，一致率 0.6667、κ 0.3333、3 处分歧（1 处理由码、2 处决策）。
`bench/fixtures/raw_refs.json` → `freeze`：4 条原始清单，DOI 前缀规范化，1 条撤稿出分母，1 条无题录写 unusable_note 占位，输出冻结骨架（有效分母 3）。
`bench/fixtures/good_result.json` → `audit`：闭合通过（4→4→4）；→ `verify`：4 条引文全部逐字回原文；→ `covercheck`：冻结参考 5 条，其中撤稿 1 条不计分母，有效分母 4，基线 2/4，补检真实新增 REF3 后 3/4，残余 REF4 归因 M2；无全文 REF4 不移分母；→ `gaincheck`：同参考集同预算基线 1/4 → 本方 3/4，增益 +0.5、残漏减 2，全部复算通过；→ `recheck`：3 条抽检（2 hit + 1 miss）一致率 1.0，残余漏检有解释。

## 自测
```bash
python3 bench/bench_run.py     # 46 项：九命令正向零误杀 + 覆盖/异常/增量/引文/增益/复核变异必命中
```

## 适用边界
- 只处理给定题录的**有限快照**；不声称在线全覆盖或全局召回率。
- 不替代同行评审与研究者最终判断；模型判定默认是「待复核建议」。
