# 构建说明（v1.0.0，2026-12-04，新题从零构建）

challenge-8dcf809c（科研协作插件，plugins 赛道）无历史提交；按任务包五维评分构建计划从零建成，未套用其他赛道任何提交。本题选定题面明示的两条真实协作链路：**两人筛同一批文献的分歧对表与最终决定写回**、**配图裁剪位置核对与图上批注闭环**，外加贯穿两者的**材料交接哈希链**。

## 按评分维度的判据覆盖

- **实际效果（40）**——题面"判断本课题是否做对"的每条判据 → 机检硬约束：
  - 只列意见不同的文章：`screen-merge` 按编号合并，discussion_list 恰为分歧集；分歧率/Cohen's kappa 真算（bench 独立公式对账）。
  - 对照摘要和各自的理由：合并产物逐条保留双方**逐字**理由并定位到 `文件:line N`，附摘要原文片段+SHA-256；分歧条目缺摘要即 `CORPUS_MISSING_ID` 阻断（不凭记忆裁决）。
  - 最终决定记在这篇文献下面：`screen-resolve` 把 final+rationale+decided_by+双方 ack 写回该文献条目，遗留未决即 `DISCUSSION_OPEN`。
  - 点开"图2B"并排看： `figcheck` 裁剪框几何/宽高比回原图验证，`figview` 生成原图红框+小图并排 SVG。
  - 批注让人知道检查哪里： `ann-check` 锚点必须落在小图坐标内，闭环须他方回复（`ANN_SELF_RESOLVED`）。
  - 真算不编造： `audit` 把 result.json 关键数字从 merged/resolved/figcheck/ann_report 独立复算（`RESULT_STATS_MISMATCH`），evidence 定位到句或字段且引文逐字回原文。
  - 闭环跑通： `handover` 阶段顺序+产物哈希链+跨成员消费缺一不可。
- **使用增益（25）**： result.json 含 `gain` 块与 `measured_by` 计算命令；`gain` 命令先校验同 case_id+同快照+同输入哈希（否则 `GAIN_UNFAIR_COMPARISON`），机算追问/返工/遗漏/交换文件/截图次数差；未实测字段保持 null 禁止自报。
- **创新增益（15）**：题面点名能力 → 纯标准库命令：双人筛选合并 `screen-merge`、分歧讨论写回 `screen-resolve`、配图-原图关联与裁剪位置 `figcheck`、并排对照 `figview`、图上批注与接收处理 `ann-check`、文件交接/共享服务两种协作方式 `handover`（哈希链，与具体服务解耦）。
- **可靠体验（10）**： 异常处置表 12 行逐条覆盖题面点名情形（编号对不上/查不到摘要/没定论/共享目录不可用/格式不认识/截错位置/修订后旧稿仍被引用/协作全模拟/乱码损坏/无公平对照），每条含识别信号（error_code）+具体动作+交付状态；bench 对每个 error_code 有变异必命中，权限变异用降权子进程真实触发 EACCES。
- **生态贡献（10）**： SKILL.md（frontmatter name+description）、templates 7 件、examples/minimal 合成脱敏示例（整链实际跑通）、bench、docs/README.md。

## Bench 证据（本地合成数据，非平台成绩）

```text
python3 bench/bench_run.py
total 76/76（selftest 1 + 正向 16 零误杀 + 变异 59 必命中）
```

未生成/提交正式案例答案；真实协作批次与基础 Agent 对照由实际使用产生。评审佐证路径：实际合作者的筛选记录/批注/修订记录即 handover 各阶段产物（贡献可归因），脱敏样例见 examples/minimal 供复测。
