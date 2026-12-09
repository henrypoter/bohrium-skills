# REVISION —— exp-design v1.0.0 构建与变更记录

## v1.0.0（2026-12-09）产品化构建

**目标**：从 12 月赛 experiment 赛道 4 道题的参赛提交，重构为符合 DSH 规范的可分发实验方案设计工作台插件。

### 架构

- 单一 CLI 引擎 `skills/exp-design/scripts/expkit.py`（19 命令），统一 JSON 信封与退出码语义（0=通过/1=违例/2=错误），全程无 traceback。
- 共享内核 `scripts/lib/`：`envelope`/`stat` 复用自 dsh-sci-figure；`designkit`（结构完整性/对照/参数/排期/风险）、`reviewkit`（检查项体系/资源四态/伦理/证据回链）、`optkit`（可行域优化/代理拟合/诊断/复跑）、`interpkit`（趋势/异常/原因候选/溯源）、`deliver`（五要点 audit/gain/spec/selftest）。
- DSH bundle：`index.js` 按官方 bundled-skill 模式注册 Skill；`tool.js` 暴露 `defineTool` 工具；两行独立解耦。

### 与参赛版本的差异

1. 4 份提交各自独立实现的方案检查/审查/优化/解读 → 去重合并为单一 CLI（19 命令）。
2. 剥离题面专用性，改成 `templates/*.json` 通用模板 + `spec` 打印。
3. 按 12 月赛 0 分教训改 AI 优先工作流：脚本失败给人工接管路径并诚实写 `unchecked`，绝不 traceback。
4. 统一 audit 为五要点实验闸（方案完整/审查落地/参数可行/优化可复跑/解读可溯源）。

### 构建期修复的真实缺陷

- **schedule 对整数 parallel_group 崩溃**（bench 抓出）：`gkey.startswith()` 在 int 组号上 AttributeError；spec 模板印的正是 `"parallel_group": 1`（int）→ 按模板原样造方案必炸 TOOL_INTERNAL_ERROR。修复：组号统一 `str()` 归一；bench 固化回归（int 组并行 max 求和手算核对 150min）。

### 验证

- `expkit.py selftest`：5 项冒烟 + stat 内核 55 项已知值。
- `bench/bench_run.py`：40 项（19 命令 × 正向零误杀 + 变异必命中 + 鲁棒性）。
- 样例闭环：`samples/`（11 输入 + docs/）→ `artifacts/`（00–17 + 篡改反例），audit 对真实产物 0 违例，篡改反例 2 码必中。
- DSH 插件：index.js/tool.js `node --check` 通过，cordis.patch.yml 两行注入。

### 样例关键数字（真实复跑）

推荐 {temperature:250, time:120} 预测产率 88.0%（9 点精确线性 R²=1.0）；关键路径 175.0min 成本 530；资源四态 1/1/1/1；伦理 4/4；verify 3/3；trace 6/6；audit 正向 pass、篡改必拦。

### 限制

见 README.md 限制节：引擎离线只核对你提供的文件；只覆盖线性+交互项代理模型；证据 locator 需文本；网格点 20 万上限。
