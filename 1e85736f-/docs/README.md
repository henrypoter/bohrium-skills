# 最新文献发现与追踪

## 用途
加载后跑通两条可复核闭环：①**追踪闭环**——订阅配置、固定时间窗、水位快照增量判定、提醒合并抑制、存档回放；②**筛选闭环**——协议化检索与纳排筛选。输出 `result.json` + 标注/仲裁/审计/提醒投递工作表。

## 调用
1. 读 `/input/case.json` 与 `/input/task.md`，按 `templates/protocol.md` 写协议（含检索日期、标准版本；追踪类案例另填 §9 订阅配置与水位）。
2. 追踪：配订阅与水位 → `track` 增量判定 → 存档 `{run, stored_digest}` →（需要时）`replay` 回放核对 → `gain` 公平对照。
3. 筛选：检索 → `dedup` 去重 → 双人独立标注 → `agreement` 算 κ → 仲裁 → `audit` 校验闭合 → 写 `result.json` → `schema` 自检。
4. 输出到 `/app/output/`，存档文件一并留在输出目录。

## 命令
```bash
python3 scripts/search_tool.py dedup     records.json     # 精确重复组 + 近似候选（预印本/正式版）
python3 scripts/search_tool.py agreement pairs.json       # 决策一致率 / Cohen's κ / 分歧清单
python3 scripts/search_tool.py audit     result.json      # 计数闭合 + 理由码族别一致性
python3 scripts/search_tool.py schema    result.json      # 交付契约校验
python3 scripts/search_tool.py track     run.json         # 水位快照增量判定 + 提醒合并 + 新快照 + 回放 digest
python3 scripts/search_tool.py replay    archive.json     # 存档复算 digest，不符返回 1
python3 scripts/search_tool.py gain      gain.json        # 同窗口/同快照/同调度公平对照指标
```

## 最小调用示例（示意，非正式案例结果）
- `bench/fixtures/records.json` → `dedup`：5 条记录，检出 1 组 DOI 精确重复（R1/R2），并把 R1/R3 标为「标题一致 + 同年」的近似候选待裁决。
- `bench/fixtures/pairs.json` → `agreement`：6 条双人标注，一致率 0.6667、κ 0.3333、3 处分歧（1 处理由码、2 处决策）。
- `bench/fixtures/good_result.json` → `audit`：闭合通过（4→4→4）。
- `bench/fixtures/track_run.json` → `track`：6 条抓取 → 新发现 1（N1，N2 同文多源被合并压制）、版本更新 1（V1，arXiv 键已在水位）、撤稿 1（R1 单列）、纯重抓压制 1（D1）、日期缺失待补 1（U1）；提醒 3 条，输出新快照与回放 digest，重跑 digest 不变（幂等）。
- `bench/fixtures/track_archive.json` → `replay`：复算 digest 与存档一致，该次增量可回放。
- `bench/fixtures/gain_input.json` → `gain`：同窗口/同快照/同调度下，Skill 对真值 recall 1.0 vs 基础 0.3333，提醒 5→3、人工核对 5→3。

## 自测
```bash
python3 bench/bench_run.py     # 18 项：七命令正向零误杀 + 变异必命中 + 幂等/回放校验
```

## 适用边界
- 只处理给定题录的**有限快照**；不声称在线全覆盖或全局召回率；提醒内容不是科学结论。
- 不替代同行评审与研究者最终判断；模型判定默认是「待复核建议」。
