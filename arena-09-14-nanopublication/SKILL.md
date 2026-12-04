---
name: nanopub-assertion-binder
description: 把论文结论段落拆成可独立判断真假的科研断言，逐字绑定最小证据片段并定位到页/段/句/偏移，补齐来源元数据，导出下游可直接解析的 Nanopublication 结构。适用于给定真实论文文本（可含图表标题/图注/表注）与任务说明，要求断言拆解、证据绑定、来源追溯、质量检查、结构化导出与可复核 result.json 的阅读任务；不是全文摘要、不是文献表清洗、不判断科学观点谁对谁错。产出 /app/output/assertions.json、evidence.json、review.json、changes.jsonl、nanopub.json、result.json。
---

# Nanopublication：断言拆解、证据绑定与可追溯导出

## 1. 任务边界与完成判据

输入是**实际论文材料（文本层）+ 任务说明 + case.json**。Agent 负责阅读与拆解，`scripts/nanopub_check.py` 负责把题面四条判据变成机检硬约束。只有同时满足才算完成：

1. **拆得细**：每条断言是单一、可独立判断真假的句子——机检 R-GRAN-001（单句）、R-GRAN-002（≤280 字符）、R-GRAN-003（无并列/因果复合标记）。把整段摘要塞进一个 `text` 字段必被 `OVERBROAD_ASSERTION` 拦下。
2. **对得上**：每条证据引文只做 NFKC+空白规范化后**逐字**命中原文（R-EVD-002），并给出 1-based 页/段/句/字符偏移；`direct` 证据必须同时覆盖主体与客体表面形式（R-EVD-004），片段超过最小充分上限记 `EVIDENCE_TOO_BROAD`（R-EVD-003）。改写、近义替换或凭记忆生成的引文必失败并阻塞 `audit`。
3. **追得回**：`provenance` 必填 paper/authors/year/version/identifier/identifier_source（R-SRC-001）；声明来自材料的标识符必须真在原文出现，否则 `FABRICATED_IDENTIFIER`（R-SRC-002）；`--source` 的 SHA256 记入 `result.sources`，audit 复核。
4. **读得懂**：`nanopub.json` 四层（assertion/evidence/provenance/pubinfo）齐全，下游 `json.load` 直接解析，audit 机检层级完整；同输入同规则重跑全部产物**字节一致**。

另有：关系谓词必须命中受控词表 id 或登记别名（R-REL-001，别名映射留痕 R-REL-003）；否定方向与 polarity 不一致记 `RELATION_TYPE_ERROR`（R-REL-002）；主体=客体或主体不在原文记 `SUBJECT_CONFUSION`（R-SUB-001/002）；条件限定被丢弃记 `QUALIFIER_DROPPED`（R-QUAL-001）；断言与证据极性冲突记 `CONFLICTING_EVIDENCE`（R-EVD-005）；仅完整签名（主体+谓词+客体+限定+极性+标识符）相同才合并精确重复（R-DEDUP-001），同签名异极性全部保留并记 `CONFLICTING_ASSERTIONS`（R-DEDUP-002），绝不投票/平均。全部规则与判定依据见 `templates/quality_rules.md`。

## 2. 运行纪律与输入识别

- 每案例建议 ≤10 次模型请求、≤600 秒。先读 `/input/task.md`、`/input/case.json` 与实际材料文件，不依据领域标签猜内容。
- 读完 case.json 后先把其 `output_contract` 全部字段写成诚实 `status=partial` 骨架到 `/app/output/result.json` 并记 `case_id`；脚本完成后增量覆盖。任何时刻中断都有部分产物。
- 找到实际论文文本：平台可能给 txt/md（含 `\f` 分页、`Figure N.`/`Table N.` 图注表注段落）或由你先从 PDF 提取文本层存到 `/app/work/source.txt`。**原输入字节不可改**；提取出的文本要保留页边界（换页处写 `\f`）。
- 阅读后用 `/app/work/assertions.jsonl` 写下拆解结果（每行一条断言，schema 见第 3 节）。这是 Agent 唯一需要随案例编写的文件；不得把预制答案当运行结果。
- 材料只有扫描版无文本层、原文不可得或证据只在图片里时，按第 5 节异常处置，**不 OCR 猜测、不编造引文、不捏造页码**。

## 3. 断言记录写法（每行一个 JSON 对象）

完整字段字典见 `templates/field_dictionary.md`，可直接照抄的可运行样例见 `examples/assertion_samples.jsonl`（20 条）：

```json
{"id": "A001",
 "text": "Dapagliflozin reduces HbA1c relative to placebo in the DECLARE program.",
 "subject": "Dapagliflozin", "predicate": "decreases", "object": "HbA1c",
 "polarity": "positive",
 "qualifiers": {"study": "DECLARE program", "population": "adults with T2D"},
 "evidence": [{"quote": "Dapagliflozin reduced HbA1c by 0.8 percentage points relative to placebo in the DECLARE program.",
               "type": "direct"}],
 "provenance": {"paper": "<论文题名>", "authors": ["<作者>"], "year": 2024, "version": "v1",
                "identifier": "doi:10.xxxx/yyyy", "identifier_source": "material"},
 "confidence": {"level": "high", "basis": "direct verbatim evidence"}}
```

- `predicate` 只准用 `templates/relation_vocab.json` 的 `id` 或 `aliases`（如 `reduced/lowers` → `decreases`）；自造关系类型必被拦。
- `evidence[].quote` 必须是从原文**复制**的逐字片段（规范化仅 NFKC+空白折叠）；证据在图/表里时加 `"container": {"kind": "figure|table", "label": "Figure 2"}`，机检会把检索范围限定到该图注/表注段落。间接推论写 `"type": "indirect"` 并在 note 写明推理链；`high` 置信度必须至少有一条 direct 证据（R-CONF-001）。
- 否定断言把 `polarity` 写 `negative`；`text` 含否定词而 polarity=positive 会被判方向错误。
- `qualifiers` 承载条件/人群/剂量/比较对象等限定；证据里出现条件标记（when/if/under/当/若…）而 qualifiers 为空会被判限定丢失。
- 版本未知写 `"version": "unknown"`（显式诚实值），标识符不在材料里写 `"identifier_source": "external"`。

## 4. 标准闭环命令（纯标准库，Python ≥3.8，无第三方包、无网络）

```bash
# 1) 全量机检：粒度/词表/主体/限定/来源 + 引文逐字绑定 + 去重 + 导出
python3 /skills/weekly-skill/scripts/nanopub_check.py check \
  --assertions /app/work/assertions.jsonl \
  --source /app/work/source.txt \
  --vocab /skills/weekly-skill/templates/relation_vocab.json \
  --case /input/case.json \
  --out /app/output
# 2) 闭环审计：产物一致性、引文复核、来源 SHA256、pending 与 status 一致
python3 /skills/weekly-skill/scripts/nanopub_check.py audit \
  --out /app/output --source /app/work/source.txt
# 3) 五类质量报告（从实际产物生成，不重新发明内容）
python3 /skills/weekly-skill/scripts/nanopub_check.py report --out /app/output
```

产物：`assertions.json`（规范化断言+定位）、`evidence.json`（逐条引文命中与页/段/句/偏移）、`review.json`（`id/type/rule_id/signal/action/assertion_id/status=pending`，人工接管清单）、`changes.jsonl`（别名映射与精确合并，合并带判定键）、`nanopub.json`（四层导出）、`result.json`（保留 case 原 `output_contract` 字段，含 `case_id/status/assertions/review/sources/uncertainty/summary/change_records/gain/rules_version/artifacts`）。

**review 有 pending 或存在未逐字引文时顶层只能是 `partial`；空断言集为 `failed`。** `--case` 中 Agent 尚未覆盖的 contract 字段只填 `null` 并写 `contract_note`，这是诚实占位，不代表任务完成；Agent 最后仍须按题面语义补齐。非 UTF-8 材料只有确认真实编码后才加 `--encoding gb18030`，乱码时不试遍编码猜值。

## 5. 异常识别与动作（题面逐项）

| 情形 | 识别信号 | 具体动作 |
|-|-|-|
| 扫描版无文本层 | `EMPTY_SOURCE` / 提取文本为空 | 不 OCR、不猜引文；`status=partial/failed`，写来源缺口与人工接管点（需提供文本层或人工转写并记录哈希） |
| 原文无法访问 | `材料缺失/权限不足`（exit 1） | 保留已落盘骨架；写明缺哪个文件、哪一步可人工接管；不得凭记忆补内容 |
| 证据跨图表 | `container.label` 命中图注/表注段落则限定范围内逐字核验；标签不存在记 `FIGURE_NOT_FOUND` | 图注/表注可逐字引用的照常绑定；数值只在图元里无法逐字时标 `indirect`+note，不伪造引文 |
| 断言找不到支撑片段 | `EVIDENCE_NOT_VERBATIM` / `INSUFFICIENT_EVIDENCE` | 回原文复制逐字句；真找不到就删除该引文并把断言标 unsupported（入 review），不改写/不近义替换 |
| 断言与证据冲突 | `CONFLICTING_EVIDENCE`（引文含否定标记而断言 positive）/ `CONFLICTING_ASSERTIONS`（同签名异极性） | 全部保留并 pending；回原文裁决方向，不投票、不平均、不自动删除 |
| 字段缺失 | `FIELD_INVALID` / `MISSING_SOURCE` | 保持 null 并入 review；区分"未报告"与"0/否"，不静默填值 |
| 断言过宽 | `OVERBROAD_ASSERTION`（R-GRAN-001/002/003） | 拆开或压缩后重跑；不得为消 review 放宽上限 |
| 关系类型错误 | `RELATION_TYPE_ERROR`（词表外谓词/方向反） | 改用词表 id 或登记别名；方向回原文核对 polarity |
| 主体混淆 | `SUBJECT_CONFUSION`（主体=客体/主体不在原文） | 回原文核对主体表面形式，疑似张冠李戴即 pending |
| 来源标识符编造 | `FABRICATED_IDENTIFIER` | 回原文复制真实标识符，或改标 external 并说明出处 |
| 编码错乱 | `ENCODING_ERROR`（exit 1） | 停止该文件；明确真实编码后 `--encoding` 重跑，不保存乱码猜测 |
| 断言 id 重复 / 词表别名冲突 | exit 1 硬错误 | 属配置级问题，修正输入/词表后重跑 |
| 超时/预算不足 | 尚未 audit 或仍有 pending | 交付已落盘骨架与部分产物，标 `partial`，不声称闭环通过 |

## 6. 基础 Agent vs 本 Skill 的公平增益

`result.json.gain` 在平台未给基线实测时为 `baseline_not_provided`，**不得自造提升分**。平台提供同输入、同模型、同权限、同预算的双方结果时，按 `templates/gain_protocol.md` 先盲评再运行：

```bash
python3 /skills/weekly-skill/scripts/nanopub_check.py gain \
  --baseline /app/work/baseline_metrics.json \
  --skill /app/work/skill_metrics.json \
  --out /app/work/gain.json
# 再用 check --gain /app/work/gain.json 重跑，或把该对象原样并入 result.json 后 audit
```

主指标是预先定义的 `correct_assertions/total_assertions`（断言忠实+字段完整才算对）；`unsupported_assertions` 独立计不抵消；效率用 `manual_fixes` 与 `runtime_seconds`。输入哈希、权限、模型或预算任一不一致，`gain` 硬失败，不计算不公平提升。

## 7. 题面突破方向 → 纯标准库可执行命令

| 题面点名方向 | 对应命令/资源 | 机检点 |
|-|-|-|
| 断言拆解 | `check` 的 R-GRAN-001/002/003 + R-QUAL-001 | 单句/长度/复合标记硬上限；条件限定丢失必现 review |
| 证据绑定 | `check` 的 R-EVD-001..005 + R-FIG-001 | 引文逐字回原文并定位页/段/句/偏移；direct/indirect 区分机检；图表证据限定到图注段 |
| 来源元数据 | `check` 的 R-SRC-001..004 | 六字段必填；材料标识符必须在原文出现；来源 SHA256 入链 |
| 质量检查 | `templates/quality_rules.md` + `report` | 题面点名五类问题各有 rule_id、信号与可复现判定依据；报告从产物真生成 |
| 结果复核与复用 | `audit` + `nanopub.json` + `examples/` 20 条样例 | 闭环退出码 0 才交付；导出四层齐全可 json.load；重跑字节一致 |

## 8. 最小示例、自查与维护

- `examples/minimal_example.md` + `assertions_minimal.jsonl` + `sample_source.txt` + `output/` 是合成接口示例（示意输出，非正式案例结果）；`examples/assertion_samples.jsonl` 是 20 条可直接复用的断言样例。
- 交付前在提交根目录跑 `python3 bench/bench_run.py`；当前 bench 覆盖 check/audit/gain/report 的正向零误杀与变异必命中，须 **56/56 PASS**。
- 新增词表条目/规则时同步改词表版本号、质量规则文档与变异 bench；不得为消 review 放宽粒度上限、词表约束或来源必填项。
- 限制：不 OCR；不判断科学冲突谁对谁错；不做跨论文实体消歧；不凭领域知识补未报告字段。PDF 文本层严重错乱时先人工修复并保留原文件哈希。
