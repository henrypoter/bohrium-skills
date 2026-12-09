# REVISION —— data-analysis v1.0.0 构建与变更记录

## v1.0.0（2026-12-09）产品化构建

**目标**：从 12 月赛 analysis 赛道 4 道题的参赛提交，重构为符合 DSH 规范的可分发科研数据分析工作台插件。

### 架构

- 单一 CLI 引擎 `skills/data-analysis/scripts/datakit.py`（18 命令），统一 JSON 信封（status/metrics/violations/unchecked/next_actions/artifacts/sha256）与退出码语义（0=通过/1=违例/2=错误），全程无 traceback。
- 共享内核 `scripts/lib/`：`envelope`/`stat`/`vecdoc` 复用自 dsh-sci-figure（改 TOOL 名）；`cleankit`（剖析/清洗/去重/对齐/转换）、`statskit`（检验推荐/推断/效应量/CI/bootstrap）、`vizkit`（图表选型/SVG 渲染/可读性）、`pipekit`（五段流水线/影响/回填/字段核对）、`deliver`（五要点 audit/gain/spec/selftest）。
- DSH bundle：`index.js` 按官方 bundled-skill 模式注册 Skill；`tool.js` 把引擎暴露为 `defineTool` 工具；两行独立、互相解耦。

### 与参赛版本的差异

1. 4 份提交各自独立实现的剖析/清洗/统计/可视化/流水线 → 去重合并为单一 CLI（约去重 2 倍代码）。
2. 剥离题面专用性，改成 `templates/*.json` 通用模板 + `spec` 打印。
3. 按 12 月赛 0 分教训改 AI 优先工作流：脚本失败给人工接管路径并诚实写 `unchecked`，绝不 traceback。
4. 统一 audit 为五要点分析闸（剖析/清洗留痕/统计绑定/图表一致/流水线可复跑）。

### 构建期修复的真实缺陷

- **pipekit→vizkit 契约断裂**（集成测试抓出）：pipekit 把 viz.json 配置直接传给 render，但 render 需要 vizspec 的 chart_spec.json 产物 + SVG 输出路径；且 `vres` 赋值缩进错位导致 `'str' object has no attribute 'get'` 崩溃。修复：vizspec 落盘 chart_spec.json 后再交 render，缩进归位。
- **report 占位符只回填数字**（集成测试抓出）：`{{stats.infer.result.conclusion}}` 是结论句（字符串），原逻辑标记 unresolved。修复：回填任意 JSON 标量（字符串直接写入，数字走预填比对）；`_spot_check` 同步支持字符串。
- **deliver audit 六要点残留**（bench 抓出）：六要点改五要点时残留 `six.get()` 引用 + 未导入 `mark_unchecked`，audit 全崩 TOOL_INTERNAL_ERROR。修复：改 `five.get()` + 补导入；bench 三项改为断言正确行为（pass/unchecked/篡改必拦）。

### 验证

- `datakit.py selftest`：5 项冒烟 + stat 内核 55 项已知值。
- `bench/bench_run.py`：55 项（18 命令 × 正向零误杀 + 变异必命中 + 鲁棒性）。
- 样例闭环：`samples/`（12 个输入）→ `artifacts/`（00–11 + 三反例），audit 对真实产物 0 违例，篡改/流水线失败/报告数字错三反例必中。
- DSH 插件：index.js/tool.js `node --check` 通过，cordis.patch.yml 两行注入。

### 样例关键数字（真实复跑）

行数瀑布 27→24；Welch t t(20.184)=−7.7385，p=1.824e-07，g=−3.050（95%CI [−4.237,−1.863]）；render 回读 pass；readability 最小字号 7.2pt@85mm；pipeline 5 检查点全 ok；report 占位符全回填附 source 注释。

### 限制

见 README.md 限制节：引擎离线只核对你提供的文件；只覆盖经典统计（ML 不在范围）；render 只渲染 5 种图型；纯 Python 大图较慢有防护上限。
