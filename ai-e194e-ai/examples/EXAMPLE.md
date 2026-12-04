# 最小调用示例（合成 DEMO 案例，非正式固定案例）

提交包只收文本类文件，docx 不能随包提交，故演示案例在运行时现写现用。
在 submission/ 目录下执行：

```bash
# 1. 生成合成案例 docx（3 个编号目标 E01-E03 + 未编号段）
python3 scripts/make_demo_docx.py --out /tmp/work/demo.docx

# 2. 抽取编号高亮目标（纯标准库解析 OOXML）
python3 scripts/docx_extract.py /tmp/work/demo.docx --out /tmp/work/demo_extracted.json
# → {"ok": true, "target_ids": ["E01","E02","E03"], "docx_sha256": "…"}

# 3. 逐段改写后按 templates/rewrite_output_spec.md 填 result.json（示例要点）
#    E01 action=keep + keep_reason（保留例外：已直接交代路线与未开展状态）
#    E02 压缩套话，保留 65%/78%、（张明等，2021）、[3]、"预期…尚待实验验证"
#    E03 删"需要指出的是"，保留 30 天/2%/低于/"尚未冻结"/锁定段"阶段顺序不可调整"

# 4. 机检（fail 必须修复或显式降级）
python3 scripts/fidelity_check.py check \
  --extract /tmp/work/demo_extracted.json \
  --output /tmp/work/result.json \
  --report /tmp/work/fidelity_report.json \
  --config config/case_config.json
# → {"ok": true, "fail": 0, "warn": 0}

# 5. gain 对照（两侧为同输入同权限的真实运行记录目录）
python3 scripts/gain.py compare --baseline /tmp/base_run --skill /tmp/skill_run \
  --out /tmp/work/gain.json
python3 scripts/gain.py verify /tmp/work/result.json
```

## 正反向行为速查（均由 bench/bench_run.py 固化）

- E02 改写成 "…提升至 78%…另见 [3]；…预期可进一步提高稳定性，该推断
  尚待实验验证。" → 0 fail（数字、引文、状态标记全部回原文）。
- E02 删掉独有数字 65% 但在 open_items 登记 "65%（提升前基线）在压缩中
  删除，待复核确认" → 0 fail，warn `dropped_number_listed`。
- 引入 "准确率可达 90%" → fail `number_added`（编造数字）。
- "（张明等，2021）" 丢失 → fail `citation_missing`；多写 "(Li, 2022)"
  → fail `citation_added`。
- E03 改成 "验收条件已冻结…已验证可行" → fail `status_marker_dropped` +
  `claim_strength_introduced`（把计划写成已完成研究，题面重大错误）。
- 加 "普遍适用于所有机型" → fail `universal_claim_introduced`；
  加 "显著优于人工巡检" → fail `claim_strength_introduced` +
  `comparative_introduced`。
- 引文写成 "从 65% 提升到 78%"（一字之差）→ fail `quote_not_in_source`；
  引文取自未编号段 → fail `scope_violation`。
- E03 漏交 → fail `missing_target`；多交 E09 → fail `unknown_target`。
- 锁定段 "阶段顺序不可调整" 被改 → fail `locked_span_modified`。

完整 25 项：`python3 bench/bench_run.py`。
