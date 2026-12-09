# REVISION —— acad-review v1.0.0 构建与变更记录

## v1.0.0（2026-12-09）产品化构建

**目标**：从 12 月赛 review 赛道 3 道题的参赛提交，重构为符合 DSH 规范的可分发学术审查工作台插件。

### 架构

- 单一 CLI 引擎 `skills/acad-review/scripts/revkit.py`（17 命令），统一 JSON 信封与退出码语义（0=通过/1=违例/2=错误），全程无 traceback。
- 共享内核 `scripts/lib/`：`envelope`/`stat` 复用自 dsh-sci-figure；`factkit`（引用支持四态/证据定位/来源可靠性/版本比对）、`methodkit`（设计/变量/统计预检、数值一致性、效能审查）、`logickit`（主张抽取/推理链/严重度/学术规范）、`deliver`（coverage/gate/audit/gain/spec/selftest）。
- DSH bundle：`index.js` 按官方 bundled-skill 模式注册 Skill；`tool.js` 暴露 `defineTool` 工具；两行独立解耦。

### 与参赛版本的差异

1. 3 份提交各自独立实现的引用核验/方法学审查/逻辑审查 → 去重合并为单一 CLI（17 命令）。
2. 剥离题面专用性，改成 `templates/*.json` 通用模板 + `spec` 打印。
3. 按 12 月赛 0 分教训改 AI 优先工作流：脚本失败给人工接管路径并诚实写 `unchecked`，绝不 traceback。
4. 统一 audit 为五要点审查闸（引用核验/定位可回查/方法学匹配/逻辑一致/规范齐全）；新增 coverage/gate 两个横切命令。

### 构建期修复的真实缺陷（bench 抓出）

1. **拉丁字母变量名相关当因果漏报**：`_correlation_vars` 正则 `[一-鿥]{2,12}` 只匹配纯中文，"A暴露与B结局呈相关"抽不出变量 → CORRELATION_AS_CAUSATION 漏报。修复：允许中英混排变量名；bench 固化回归（拉丁字母变量必命中）。
2. **preflight 忽略 manifest.research_question_type**：研究问题类型只从正文正则推断，manifest 字段形同虚设。修复：并集语义（正文检出 causal 或 manifest 声明 causal 均视为 causal）；bench 固化回归（manifest 声明 causal 且正文无因果词必命中）。
3. **deliver gain 的 measured_by 笔误**：从 lit-research 复用时残留 "litkit gain"，改 "revkit gain"，受影响产物已重跑刷新。

### 验证

- `revkit.py selftest`：4 项冒烟 + stat 内核 55 项已知值。
- `bench/bench_run.py`：46 项（17 命令 × 正向零误杀 + 变异必命中 + 鲁棒性）。
- 样例闭环：`samples/`（12 输入 + src/）→ `artifacts/`（00–15 + 篡改反例），audit 对真实产物 0 违例、篡改反例 2 码必中；故意埋的变异（OVERCLAIM/SOURCE_RETRACTED/CORRELATION_AS_CAUSATION 等）均如实保留为 exit 1 演示拦截。
- DSH 插件：index.js/tool.js `node --check` 通过，cordis.patch.yml 两行注入。

### 样例关键数字（真实复跑）

verify 3 主张 full=1/partial=2 + OVERCLAIM@C2 必拦；locate 3 条定位串全有效；provenance 撤稿必拦；align 版本差异必拦；preflight/statcheck/claims/sevcheck/compliance 正向 0 违例；power 实算 n≥88 vs 报告 120；logic 3 处埋点（相关当因果/以偏概全/跳跃）各命中；coverage 1.0；gate 6/6 findings 带 locator；audit 五要点 5/5、11 产物哈希全匹配、篡改必拦。

### 限制

见 README.md 限制节：引擎离线只核对你提供的文件；逻辑命中是启发式候选须人工研判；章节识别依赖标题行；预印本比对依赖两版文本路径。
