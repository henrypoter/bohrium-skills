# 修订说明（v1.0.0 从零构建，对齐五维评分细则）

## 实际效果（40）：题面四问 → 全部机检化硬约束
- **术语稳**：`term_tool terms` 逐段核对「原文出现登记术语 ⇒ 译文含唯一译名」，术语表未填译名/只写提示不执行/同篇漂移全部 FAIL；`glossary_bank` 跨案例沉淀，异译名冲突不静默覆盖。
- **段落全**：`term_tool extract` 把文本层切成带页码/段号/类型的段落清单（跨页跨栏断段自动接续、重复页眉标 dup_of），`align` 判漏段/重段/段序错乱/多余段号/图注未译/跨页段未译。
- **关系准**：`anchors` 白名单核验数字+单位（~60 单位）、公式编号、图表编号、文献编号（[n] 与著者-年份两种）、否定/限定/逻辑词（not/without/unless/only/although/provided that/because…，中文允许线索集防同义误杀）。
- **可核验**：`validate_result verify` 10 项——source_excerpt/quote 逐字回原文、页码段号定位、result.metrics 与机检复算一致（禁手抄）、uncertain 必须有依据、success 状态诚实性。

## 使用增益（25）
- `term_tool gain` 强制 input_sha256/permissions/model 一致才计算 delta（覆盖/术语一致/锚点失败/人工复查数/耗时五维）；白板未给时 `gain.status=baseline_not_provided`，不填自述提升分。
- bench mut12/pos3 证明拒绝跨条件对比、正常路径真算 delta。

## 创新增益（15）
- 题面点名能力 → 纯标准库命令：术语表强制约束与全篇回填（terms）、跨页段落接续与上下文携带（extract 的 cross_page 合并）、段落级对齐输出（align/render）、公式与引用标记保护（anchors 白名单，不接受裸数字蒙中）、译文自检清单（validate 10 项 + review_list 模板）。

## 可靠体验（10）
- 异常处置表 9 行，逐条覆盖题面点名的文字层缺失/扫描件模糊/公式与表格为图片/参考文献无法解析/原文残缺/语言混杂，每条给脚本识别信号+具体动作；`pdf_text.py` 退出码 3=无文字层、4=乱码。
- 七步命令链逐条可执行，bench 32/32 全绿（6 正向零误杀 + 26 变异必命中），重复运行幂等。

## 生态贡献（10）
- SKILL.md（frontmatter name+description）、docs/README.md（方法/约定/限制/迁移）、schemas/result_contract.json、templates/（glossary/translation_map/review_list/metrics_pair/glossary_bank）、examples/（最小示例全链真实运行产物）、bench/bench_run.py。
- 所有产物纯标准库、≤50 文件、UTF-8 文本、无符号链接；不依赖作者个人文件。

## 说明
- GITHUB_URL.txt 为占位，正式 push 后须更新为实际公开链接（本题要求评审免登录可见）。
- 未提交、未 push；只在本作战目录写文件。
