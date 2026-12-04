# 修订说明（v3，对齐评分细则）

保留 v2 已验证机检（母版/版式/theme XML diff 门禁、定量溢出字号阶梯/截断移备注、渲染回归、selftest 6 夹具），本轮只增补：

- 实际效果(40)：新增 `lint` 子命令，把题面"判断本课题是否做对"三条件全部机检化——
  ①主线=叙事弧：`storyline_complete`（四要素齐全）+ `arc_order`（页序沿 背景→问题→方法→结果→讨论→结论 不倒退、含方法与结果页）；
  ②每页可回溯：`evidence_complete`（ref/source 齐全）+ `quote_verbatim`（source 短句**逐字命中**原文）+ `ref_grounded`（Fig./Table/Sec. 编号在原文真实存在，禁止虚构）；
  ③真算不编造：`numeric_faithful`（页面数值与单位逐字可回溯到原文）；
  另加 `notes_separation`（备注 bigram 重叠率≤0.6，不复述页面文字，对应"讲解逻辑与备注"）。
- 使用增益(25)：新增 `gain` 子命令——提取证据接地率/备注覆盖/checklist 全过/warnings 等质量指标，回写 result.json[gain]（含 fair_comparison 与 comparison_command）；给同输入同权限基线（平台白板或无 Skill 运行结果）时输出逐项 delta 与 improved 清单，增益可验证。
- 创新增益(15)：题面点名能力落地为纯标准库可执行命令——图表定位与页级引用（quote_verbatim/ref_grounded）、讲解备注与页面内容分离生成（notes_separation）、主线抽取叙事弧（arc_order）；不依赖模型请求，可独立复跑。
- 可靠体验(10)：异常处理改为"识别信号→具体动作"表，逐条覆盖题面点名的 图表无法提取/公式为图片/PDF加密/模板占位符不足/字体缺失/页数超限，并补 论文超长 与 lint 违规处置。
- 生态贡献(10)：新增 `bench/bench_run.py`（selftest 回归 + lint/gain 正向零误杀与 7 个变异必命中 + lint→build→render→gain 闭环，当前 15/15）与本文件；`templates/plan_schema.md`、`examples/mini_example.md` 同步补充 lint/gain 用法。

验证：`python3 scripts/paper2slides.py selftest` PASS 6/6 exit 0；`python3 bench/bench_run.py` 15/15 exit 0。
