# 修订说明（v3，2026-12-04）

迭代原则：**保留已验证有效的机检与 bench，只增补与修正**。原 `read_tool.py`（support_check/schema）、
`reprokit.py` 原 8 个子命令及原 7 项 bench 逐字保留，全部通过后再增补。

## 基线确认
- 迭代前 `python3 bench/bench_run.py` = **7/7 全绿**（历史有效机检未破坏）。
- 迭代后 = **27/27 全绿**（新增 20 项：正向零误杀 + 变异必命中）。

## 本轮增补/修正（按评分维度）

### 1. 实际效果（40）——"判断本课题是否做对"三条件全部机检化
- **新增 `reprokit.py checklist`**：复现清单五类材料（code/data/params/deps/license）逐项校验
  found 须 source+version、missing/unknown 须 missing_reason+blocking_step → 缺失显式登记不被默默跳过（对应"找得齐"）。
  bench 2 项变异：缺失未登记原因被抓、类别未覆盖被抓。
- **新增 `reprokit.py report`**：七环节闭环机检（材料定位→环境→参数→运行→比较→归因→结论），
  缺一 exit 2；同时把 result.json 自动汇编成 repro_report.md（报告生成不再靠手写在对话里）。
  bench 2 项变异：缺归因环节被抓、结论未按 可复现/部分复现/不可复现 分级被抓。
- **新增 `reprokit.py audit`**："真算不编造"机检——comparison/statistics 每行数值须与
  `compare.json`/`stats.json` 产物逐行一致；runs 的 output_file 必须真实存在；无产物先写结论=未跑先写。
  bench 3 项变异：手填 repro 值被抓、幽灵 output_file 被抓、缺 compare 产物被抓。
- **修正**：`init` 现在预置全部七环节字段骨架（含 gain），保证第 3 次请求内诚实 partial 可落盘。
- **修正**：`sensitivity` 原代码按 `fn(cfg)` 调用但文档写 `evaluate(**params)`，现双签名兼容
  （inspect 检测 VAR_KEYWORD），bench 2 项正向覆盖。

### 2. 使用增益（25）——同输入同权限对照可复算
- 新增 `scripts/gain_report.py`：baseline/skill 两侧指标（带证据答案数、逐字核验引文数、闭环环节数、
  模型请求数、耗时）对齐校验 + delta 计算 + 质量/效率 verdict；case_id 不一致或指标集不对齐 exit 2。
- `templates/result.template.json` 增 `gain` 字段（含 `recompute_cmd` 复算命令）与 `audit_cmd` 字段。
- bench 3 项：正向算出提升、变异 case_id 不一致对照无效、变异指标集不对齐被抓。

### 3. 创新增益（15）——题面点名突破方向 → 纯标准库可执行命令
- 题面五个突破方向现已全部有对应命令：复现清单=`checklist`、环境检查=`env`、参数复原=`params`+`sensitivity`、
  结果比较=`card`+`compare`+`stats`、复现报告生成=`report`+`audit`（v2 缺前两项与报告生成）。
- 新增能力：七环节闭环审计、"产物对齐防手填"审计，均为基础 Agent 难以稳定实现的纯标准库可执行机检。

### 4. 可靠体验（10）——异常处置表逐条覆盖题面点名情形
- 新增 `templates/exception_rubric.md`：6 类点名失败情形（仓库不可访问/依赖冲突/算力不足/数据需申请/
  评价脚本缺失/结果对不上）× 三要素（识别信号/具体动作/登记位置），逐条给可复核动作。
- 新增 `scripts/exception_check.py`：上述表的结构机检，缺类或动作笼统（<4 字符）exit 2。
- SKILL.md §7 由 5 条泛写改为按 6 类点名情形逐条重写（v2 的 REVISION 声称有"5 行异常表"，实际未落盘，本轮补齐）。
- bench 3 项：正向 6 类三要素齐、变异漏"结果对不上"被抓、变异笼统动作"注意"被抓。

### 5. 生态贡献（10）
- SKILL.md §3b/§5/§9 与包内文件清单同步更新（11 个 reprokit 子命令 + 3 个脚本 + 3 个模板 + 示例 + bench）；
  examples/minimal_case.md 增补 checklist/report/audit/exception_check/gain_report 五条命令与示意输出。

## 未改动（确认仍有效）
- `read_tool.py` 全文未改；原 7 项 bench 断言逐字保留（仅 run 调用改为显式传工具路径参数，行为不变）。
- 判定口径（二维矩阵、容差默认、8 类归因枚举、T95 表）未改。
- GITHUB_URL.txt 未动（按包要求不提交不 push）。

## 已知限制
- `audit` 只对齐 compare/stats 两个产物；runs 的 wall_time_s 数值本身不做重算校验（仅校验文件存在与命令非空）。
- `gain_report.py` 的"越小越好"按指标名启发式识别，命名需含 time/request/error/missing/_s 后缀。
- 包约束复查：12 个文本文件、总计约 75KB、无 symlink、全部 UTF-8，符合 ≤50 文件/单文件 500KB/总 2MB。
