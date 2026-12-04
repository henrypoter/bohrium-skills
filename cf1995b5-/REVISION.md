# 修订说明（v3 → v4，生成与优化）

本轮为增补式迭代：保留 v3 全部机检与 bench（48 项），新增 4 个命令与 17 项 bench，未推翻既有设计。

## 实际效果（40）
- 新增 `quotes`：**逐字引文回原文**机检——每条 `judgments[].quote` 必须逐字出现于 `source_locator` 指向的来源文本（`--source-root` 下可定位、UTF-8 可读），引文被篡改、缺引文、来源缺失分别报错，闭环跑通"真引用不编造"。
- 新增 `schedule`：步骤 `duration` 带单位可机检（min/h/d 或 {value,unit}），按 `depends_on` 求关键路径（小时），检出循环依赖、悬空依赖、无单位时长，并核对关键路径不超 `time_breakdown.total`——时间成本从"分项求和"升级为"依赖图排期核算"。
- 新增 `riskgen`：按材料支持度判定相关失败模式（阳性对照→无信号、样本量>1→重复性差、声明样本量→样本不足、培养/细胞/无菌→污染），检查既有 risks 全覆盖，未覆盖则生成五件套草稿骨架（draft/requires_confirmation）。
- 既有 `check/params/controls/optimize/schema` 与算术核验不变，真算不编造、来源定位保持硬闸。

## 使用增益（25）
- 新增 `gain baseline.json candidate.json`：强制同输入同权限前提（`case_id/input_id` 一致且双方均有 `run_record.commands`，否则拒绝比较），通过后计算逐项完整性增量与参数/判断/对照需求的来源定位率；效率指标未实测保持 `null`。
- result.json 契约补 `gain` 字段（含计算命令），满足"同输入同权限 gain 对照字段与计算命令"要求；仍不声称已测得平台增益。

## 创新增益（15）
- 题面六个突破方向现均有纯标准库可执行命令对应：假设与变量/风险五件套→`check`，对照反推→`controls`，设备材料与参数裁剪→`params`/`optimize`，**时间成本→`schedule`（关键路径）**，**风险和异常→`riskgen`（按材料支持度生成预案草稿）**，另加 `quotes`（引文回检）与 `gain`（公平对照）。

## 可靠体验（10）
- 异常处置硬表重构为"识别信号（机检类型）/具体动作/禁止事项"四列，逐条覆盖题面点名失败情形：无设备参数、无预算、时间窗与样本量冲突、试剂缺货、设备排期满、参数空交集、生成内容不确定、工具运行失败；每条的识别信号均对应某个命令的机检输出。

## 生态贡献（10）
- 同步 `SKILL.md`（新命令、契约 gain/quote 字段、异常表）、`docs/README.md`（命令清单）、`templates/plan_spec.md`（交付闸新增 4 项勾选）、`bench/fixtures/good_result.json` 与新增 `bench/fixtures/sources/protocol.txt` 引文回检素材。纯标准库，文件数 10/50，无第三方依赖。

## 相对基础 Agent 的边界与证据
本地回归 `python3 bench/bench_run.py` 为 **65/65**（v3 为 48/48），每个新命令均有正向零误杀与变异必命中用例。距榜首仍缺：官方固定三案例上的真实科学内容质量分、跨体系三次重复稳定性、同输入基础 Agent 公平对照的实测质量/效率轨迹（`gain` 目前只提供计算机制，数值须平台对照产生），以及 GitHub 附加分链接的有效维护。
