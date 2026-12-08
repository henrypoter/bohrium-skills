# REVISION —— lit-research v1.0.0 构建与变更记录

## v1.0.0（2026-12-08）产品化构建

**目标**：从 12 月赛 research 赛道 4 道题的参赛提交，重构为符合 DSH 规范的可分发深度研究与文献综述工作台插件。

### 架构

- 单一 CLI 引擎 `skills/lit-research/scripts/litkit.py`（14 命令），统一 JSON 信封（status/metrics/violations/unchecked/next_actions/artifacts/sha256）与退出码语义（0=通过/1=违例/2=错误），全程无 traceback。
- 共享内核 `scripts/lib/`：`envelope`/`stat` 复用自 dsh-sci-figure（仅改 TOOL 名）；`query`（六要素槽位+依赖 DAG+检索式）、`evidence`（逐字引文回查+证据矩阵+可复放）、`review`（去重+PRISMA+质量评价+kappa）、`trend`（年度分布+拐点+主题演化+代表作+空白）、`assess`（问题五槽位+比较矩阵+创新四分类+可行性状态机）、`deliver`（六要点 audit/gain/spec/selftest）。
- DSH bundle：`index.js` 按官方 bundled-skill 模式注册 Skill；`tool.js` 把引擎暴露为 `defineTool` 工具；两行独立、互相解耦。

### 与参赛版本的差异

1. 4 份提交各自独立实现的去重/PRISMA/质量评价/引文回查 → 去重合并为单一模块（`review`/`evidence`），约去重 3 倍代码。
2. 剥离题面专用性（固定案例编号/文件名），改成 `templates/*.json` 通用模板 + `spec` 打印。
3. 按 12 月赛 0 分教训改 AI 优先工作流：脚本失败给人工接管路径并诚实写 `unchecked`，绝不 traceback。
4. 统一 audit 为六要点研究闸（拆解/覆盖/回链/冲突/综合/空白，逐项须带 evidence 指针）+ gain 五元签名公平性。

### 构建期修复的真实缺陷

- **`spec` criteria 模板 dict 形态静默误判**：模板给 `{"field":"type","in":["rct"]}`，但 `norm_item` 先 `str()` 化 dict 再交 `_parse_test`（只认字符串 DSL），解析失败返回 `(None,None,None)` → 合格 RCT 被误判 `OUT_OF_SCOPE`。修复：保留 dict 形态交由 `_parse_test` 归一（含 in/not_in/eq/ne/lt/le/gt/ge/missing/present 别名到符号映射）。
- **quality 量表 score 反向缺陷**：levels 无显式 `score` 时按列表序号派分（0 起），spec 模板把 `high` 写在第一位 → high 得 0 分、全 high 研究 normalized=0 被判 low（完全反向）。修复：未显式给 score 时按质量语义序派分（`_GRADE_RANK`：low<moderate<high…），未知等级按名称排序并 `mark_unchecked`；同时 bands 支持 dict 形态 `{"high":0.8}`。
- bench 各固化回归用例：`screen/dict-form-test-not-misjudged` + `quality/scoreless-scale-semantic-order`。

### 验证

- `litkit.py selftest`：7 项冒烟 + stat 内核 55 项已知值。
- `bench/bench_run.py`：62 项（14 命令 × 正向零误杀 + 变异必命中 + 鲁棒性）。
- 样例闭环：`samples/`（16 个输入）→ `artifacts/`（00–09 + assess×4），audit 对真实产物 0 违例，篡改反例 2 码必中。
- DSH 插件：index.js/tool.js `node --check` 通过，cordis.patch.yml 两行注入。

### 样例关键数字（真实复跑）

kappa=0.25（n=8，3 分歧）；PRISMA 8→6→3/3→2/1→2；质量 2 high；拐点 2017；代表作 top10%=3；空白 1 处带 search_log 排除证据；assess feasibility=conditional。

### 限制

见 README.md 限制节：引擎离线只核对提供材料；启发式词表覆盖有限走 unchecked；novelty 为相似度辅助判定非绝对证明；纯 Python 大图较慢有防护上限。
