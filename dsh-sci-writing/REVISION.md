# REVISION —— sci-writing v1.0.0 构建与变更记录

## v1.0.0（2026-12-09）产品化构建

**目标**：从 12 月赛 writing 赛道 8 道题的参赛提交，重构为符合 DSH 规范的可分发学术写作核对工作台插件。

### 架构

- 单一 CLI 引擎 `skills/sci-writing/scripts/writekit.py`（17 命令），统一 JSON 信封与退出码语义（0=通过/1=违例/2=错误），全程无 traceback。
- 共享内核 `scripts/lib/`：`envelope`/`stat` 复用自产品族；`fidelitykit`（保真/事实/引文/范围/结构）、`stylekit`（语境判别/冗余/编辑边界）、`texkit`（LaTeX 源/编译诊断/宏包/术语）、`deliver`（audit/gain/spec/selftest）。
- DSH bundle：`index.js` 按官方 bundled-skill 模式注册 Skill；`tool.js` 暴露 `defineTool` 工具；两行独立解耦。

### 与参赛版本的差异

1. 8 份提交分散的工具 → 去重合并为单一 CLI（17 命令）。
2. 剥离题面专用性，改成 `templates/*.json` 通用模板 + `spec` 打印。
3. 确立「AI 改写、引擎核对」分工：改写/判别由 AI 生成，保真与边界核对由引擎可复跑执行。
4. 统一 audit 为五要点写作闸（事实保真/语境判别/冗余不误伤/LaTeX 可编译/术语一致）。

### 构建期修复的真实缺陷（bench 抓出）

- **stylekit 三命令忽略 --out**：context/defense/boundary 不落盘报告文件，与 SKILL.md §3.3 示例不符。修复：`_finish` 统一收尾时落盘信封快照并绑哈希；bench 固化回归（三命令 --out 必产报告文件，55 项含此 3 项）。

### 参考实现中规避的缺陷（子代理发现，未引入本产品）

q6 defense_tool.py 手写参数解析末尾缺值抛裸 IndexError；q5 check_quote locator 只接受行区间；tex_source.py check_theorem_proofs 两个死代码块、mask_verbatim 三元优先级错误、$$ 不区分；latex_tool.py cmd_fixplan 与文案硬耦合；q4 check_evidence locator 非法时静默跳过；q8 evidence_tool.py 子串匹配无词边界。

### 验证

- `writekit.py selftest`：4 项冒烟 + stat 内核 55 项已知值。
- `bench/bench_run.py`：55 项（17 命令 × 正向零误杀 + 变异必命中 + 鲁棒性 + --out 落盘回归）。
- 样例闭环：`samples/`（19 输入）→ `artifacts/`（00–17 全链路真实产物），audit 0 违例、篡改反例 2 码必中；干净改写零误杀对照在案。
- DSH 插件：index.js/tool.js `node --check` 通过，cordis.patch.yml 两行注入。

### 样例关键数字（真实复跑）

fidelity(rw) 4 违例（NUMBER_DRIFT×2/NEGATION_FLIP/STRENGTH_DRIFT）vs fidelity(rw_clean) 零误杀；quote QUOTE_ALTERED@L5；context FUNCTIONAL_MISJUDGED@L13；defense MULTI_HEDGE+VAGUE_HEDGE@L16 且 3 项豁免未误伤；boundary BOUNDARY_HIT@L9；texdiag 首错 l.42 级联抑制 3；audit 5 产物哈希全匹配、篡改必拦；gain score +0.32。

### 限制

见 README.md 限制节：引擎离线只核对你提供的文件；语境/冗余命中为启发式候选；术语漂移为 unchecked 级；texdiag 不调编译器。
