# 字段字典（assertions.jsonl → assertions.json / evidence.json / result.json / nanopub.json）

所有字段为 UTF-8 JSON；缺失用 `null`（或空数组/空对象），不得用 0、"无"、"N/A" 冒充。
规范化约定：`norm_text` = NFKC + 全部空白折叠为单空格；原文定位基于"页内 NFKC+空白折叠、保留 `\f` 分页与空行分段"的规范化文本，可由同一函数复现。

## 1. 输入：assertions.jsonl（每行一条断言）

| 字段 | 类型 | 必填 | 定义与边界 |
|-|-|-|-|
| id | string | 是 | 案例内唯一；重复即硬失败，先修正输入 |
| text | string | 是 | 单一、可独立判断真假的断言句；≤280 字符、单句、无复合标记（R-GRAN-001/002/003） |
| subject | string | 是 | 主体表面形式，须与原文一致；机检其在原文存在（R-SUB-002） |
| predicate | string | 是 | 受控词表 id 或别名（templates/relation_vocab.json）；词表外记 RELATION_TYPE_ERROR |
| object | string | 是 | 客体表面形式；不得与 subject 相同（R-SUB-001） |
| polarity | string | 否 | `positive`（默认）/ `negative`；text 含否定词而 positive 记 R-REL-002 |
| qualifiers | object | 否 | 条件/人群/剂量/比较对象等限定；证据含条件标记而此项为空记 R-QUAL-001 |
| evidence | array | 是 | 至少 1 条；空数组记 INSUFFICIENT_EVIDENCE |
| evidence[].quote | string | 是 | 原文逐字片段（仅 NFKC+空白规范化）；改写/记忆生成必失败 |
| evidence[].type | string | 否 | `direct`（默认，须同时含主客体表面形式）/ `indirect`（间接推论，note 写推理链） |
| evidence[].container | object | 否 | `{"kind": "figure\|table", "label": "Figure 2"}`；核验范围限定到该图注/表注段 |
| evidence[].note | string | 否 | 推理链或限定说明，不替代逐字引文 |
| provenance | object | 是 | 来源元数据，六字段必填（R-SRC-001） |
| provenance.paper | string | 是 | 论文题名 |
| provenance.authors | array[string] | 是 | 作者列表，至少 1 人 |
| provenance.year | int | 是 | 1500–2100 的整数（R-SRC-003） |
| provenance.version | string | 是 | 版本；未知显式写 `"unknown"` |
| provenance.identifier | string | 是 | DOI/PMID/arXiv/URL 等标识符 |
| provenance.identifier_source | string | 是 | `material`（须在原文出现，否则 R-SRC-002）/ `external` |
| confidence | object | 是 | `{"level": "high\|medium\|low", "basis": "<判定依据>"}` |
| confidence.level | string | 是 | high 必须至少一条 direct 证据（R-CONF-001） |
| confidence.basis | string | 是 | 非空；引用证据说明置信理由 |

## 2. 输出：assertions.json（check 产物）

在输入字段之上增加：

| 字段 | 定义 |
|-|-|
| predicate_id | 词表规范 id；别名映射留痕于 changes.jsonl（R-REL-003） |
| evidence[].verbatim | 引文是否逐字命中（true/false） |
| evidence[].location | `{page, paragraph, sentence, char_offset}`，均 1-based；偏移基于规范化文本；图表证据另带 `container` |
| merged_from | 精确合并进来的断言 id 列表（R-DEDUP-001） |

## 3. 输出：review.json（人工接管清单）

每条：`id`（Q000001…）、`type`（15 类，见 quality_rules.md）、`rule_id`、`signal`（触发的原值/规则）、`action`（具体接管动作）、`assertion_id`、`field`、`status=pending`。

## 4. 输出：changes.jsonl

| action | 必填字段 |
|-|-|
| vocab_alias_map | rule_id, assertion_id, original, normalized |
| exact_duplicate_merge | rule_id, assertion_id, merged, decision_key（完整签名，可复算） |

## 5. 输出：result.json

| 字段 | 定义 |
|-|-|
| case_id | 原样来自 /input/case.json |
| status | success / partial / failed / refused；有 pending 或未逐字引文不得 success；空断言集 failed |
| task | 固定任务描述 |
| assertions | 主结果（同 assertions.json） |
| review | 同 review.json |
| sources | 输入文件 + 原文的 path/sha256/role/normalization |
| uncertainty | review 条目的人读摘要；无则空数组 |
| summary | input/output_assertions、duplicates_merged、evidence_* 、review_*、predicates_used、source/cited_paragraphs |
| change_records | 同 changes.jsonl |
| gain | 未给基线为 baseline_not_provided；否则 gain 子命令完整对象 |
| rules_version | 实际规则版本 |
| artifacts | 各产物相对路径 |
| contract_note | output_contract 占位字段说明（诚实占位，非完成） |

## 6. 输出：nanopub.json（下游直接 json.load）

`@context`、`format=nanopub-json-v1`、`case_id`、`source`（含 SHA256 与规范化约定）、`nanopublications[]`；
每条四层：`assertion`（text/subject/predicate/object/polarity/qualifiers/confidence）、
`evidence`（quote/type/verbatim/location）、`provenance`（六字段）、
`pubinfo`（created_by/rules_version/vocab）。audit 机检四层齐全。
