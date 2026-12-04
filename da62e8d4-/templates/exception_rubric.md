# 异常处置表（exception_rubric.md）——题面点名 6 类失败情形逐条覆盖

每条三要素：**识别信号**（怎么看出来的）+ **具体动作**（做什么，不写"注意"）+ **登记位置**（写进 result.json 哪个字段 / 人工接管入口）。
机检命令：`python3 scripts/exception_check.py --table /app/work/exceptions.json --out /app/work/exceptions_out.json`

| # | 题面点名情形 | 识别信号 | 具体动作 | 登记位置 |
|-|-|-|-|-|
| 1 | 仓库不可访问 | `git clone`/下载返回 404/403、超时；案例包内无源码文件 | 降级为**独立重实现**：按论文公式自写最小实现，证据等级降为 T3（无原始代码可对齐）；原始仓库链接与失败时间戳原样记录 | `missing_materials`（含"缺它导致无法核对原实现"）+ `uncertainty` |
| 2 | 依赖冲突 | `import` 抛 ModuleNotFoundError/版本断言失败；论文声明版本与 env.json 实测版本不一致 | 优先走**纯标准库路径**（reprokit 只依赖标准库）；把不一致逐行写入 mismatch_vs_paper；**禁止 pip 安装、禁止联网** | `environment.mismatch_vs_paper` + `uncertainty` |
| 3 | 算力不足 | 单次运行超时、内存不足、案例预算（900s/64 请求）即将耗尽 | 缩小网格/减少种子（≥5 退到可跑数并在报告中声明偏离与影响）；先把诚实 partial 骨架落盘再继续；剩余预算写进 change_log | `status=partial` + `status_reason`（含人工接管入口）|
| 4 | 数据需申请 | 数据页要求签署协议/机构审批；案例包内只有数据描述无数据本体 | 不猜数、不合成"看起来对"的数据：登记缺失，数值等级判 `无法验证（材料不足）`；给出替代验证路径（如仅用包内合成试验并把结论限制在该试验范围） | `missing_materials` + `comparison.numerical_grade` |
| 5 | 评价脚本缺失 | 仓库无 eval/metric 入口；论文指标无对应可运行代码 | 用 `card` 先建口径卡锁定指标定义/聚合/精度，再自建带容差对照（`compare`），在报告中声明"指标由本 Skill 按论文口径重算"而非官方脚本输出 | `metric_card` + `uncertainty` |
| 6 | 结果对不上 | `compare` 出 `不一致` 或 `rel_err > 事前容差`；`stats` 显示原文值落在 95% CI 外 | **先查口径卡**（口径不一致优先于一切归因）→ 再查环境 diff → 多种子 CI 区分统计波动 → 敏感性扫描定位 self 参数 → 落 `attribution` 8 类之一并附 evidence；不得事后放宽容差 | `attribution` + `comparison` + `verdict_summary` |

## 通用纪律
- 材料缺失 / 无法判断 / 运行失败 **三者分别说明**，不得合并成一句"未能复现"。
- 任何情形下不伪造运行结果、环境状态或论文数值（`audit` 会抓手填）。
- 超预算前必须先有 `status=partial` 的诚实交付物落盘。
- 每条异常的处置动作都必须可被他人按记录复核（含命令、文件、时间戳）。
