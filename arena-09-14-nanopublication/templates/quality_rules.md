# 质量检查规则目录（可复现判定依据）

题面"质量检查"点名的五类问题 → 机检 rule_id。每条规则给：类型 / 触发信号（机检条件）/ 处置动作。
所有字符串比较先做 `norm_text`（NFKC+空白折叠）；句数按 `[.!?。！？]+` 后跟空白或结尾计。

## 一、断言过宽（拆得细）

| rule_id | 类型 | 触发信号 | 动作 |
|-|-|-|-|
| R-GRAN-001 | OVERBROAD_ASSERTION | text 句数 > max_sentences（默认 1） | 拆成每句一条、各自可判真假 |
| R-GRAN-002 | OVERBROAD_ASSERTION | norm_text(text) 长度 > max_assertion_chars（默认 280） | 压缩为单一断言，背景移 note |
| R-GRAN-003 | OVERBROAD_ASSERTION | text 含复合标记（；; " and " 以及 同时 与此同时 both respectively ，并 并且） | 按并列/因果拆开；确属单断言须 note 论证 |
| R-QUAL-001 | QUALIFIER_DROPPED | text 或证据 quote 含条件标记（when/if/under/only when/after treatment/in the presence of/当/若）且 qualifiers 为空 | 限定写入 qualifiers |

## 二、证据不足（对得上）

| rule_id | 类型 | 触发信号 | 动作 |
|-|-|-|-|
| R-EVD-001 | INSUFFICIENT_EVIDENCE | evidence 缺失/空数组/条目缺 quote | 回原文找最小充分片段；找不到标 unsupported |
| R-EVD-002 | EVIDENCE_NOT_VERBATIM | quote 规范化后不是原文逐字子串（阻塞 audit） | 复制逐字句；删除编造引文并标 unsupported |
| R-EVD-003 | EVIDENCE_TOO_BROAD | quote > max_evidence_chars（默认 400）或 > max_evidence_sentences（默认 2 句） | 截取最小充分片段 |
| R-EVD-004 | DIRECT_SUPPORT_MISSING | type=direct 但 quote 未同时含 subject/object 表面形式 | 换片段或改 indirect 并写推理链 |
| R-EVD-005 | CONFLICTING_EVIDENCE | quote 含否定标记而 polarity=positive | 核对矛盾；矛盾标 unsupported，不掩盖 |
| R-FIG-001 | FIGURE_NOT_FOUND | container.label 在原文找不到图注/表注段 | 核对标签；图中数值标 indirect |
| R-EVD-006 | FIELD_INVALID | evidence.type 非 direct/indirect | 修正类型 |

## 三、关系类型错误

| rule_id | 类型 | 触发信号 | 动作 |
|-|-|-|
| R-REL-001 | RELATION_TYPE_ERROR | predicate 不在词表 id/aliases | 改用词表 id 或登记别名 |
| R-REL-002 | RELATION_TYPE_ERROR | text 含否定标记（not/no/n't/never/failed to/without/未能/没有/并无/未见）而 polarity=positive | 回原文核对方向 |
| R-REL-003 | （留痕，非问题） | predicate 命中别名 → 规范为 id，写 changes.jsonl | — |

## 四、主体混淆

| rule_id | 类型 | 触发信号 | 动作 |
|-|-|-|
| R-SUB-001 | SUBJECT_CONFUSION | norm_key(subject) == norm_key(object) | 核对张冠李戴 |
| R-SUB-002 | SUBJECT_CONFUSION | norm_key(subject) 不在规范化原文中 | 回原文核对主体表面形式 |

## 五、来源缺失（追得回）

| rule_id | 类型 | 触发信号 | 动作 |
|-|-|-|
| R-SRC-001 | MISSING_SOURCE | provenance 六必填字段任一缺失/空 | 补录；版本未知写 unknown |
| R-SRC-002 | FABRICATED_IDENTIFIER | identifier_source=material 但 identifier 不在原文 | 复制真实标识符或改标 external |
| R-SRC-003 | FIELD_INVALID | year 非 1500–2100 整数 | 回版权页核对 |
| R-SRC-004 | FIELD_INVALID | identifier_source 非 material/external | 按真实出处填 |

## 六、置信与一致性

| rule_id | 类型 | 触发信号 | 动作 |
|-|-|-|
| R-CONF-001 | CONFIDENCE_UNJUSTIFIED | confidence=high 但无 direct 证据 | 补直接证据或降级并说明 |
| R-CONF-002 | FIELD_INVALID | confidence 缺 level/basis 或 level 非法 | 补等级与依据 |
| R-FIELD-001/002 | FIELD_INVALID | 必填字段缺失/非字符串；polarity 非法 | 补录后重跑 |
| R-DEDUP-001 | （合并留痕） | 完整签名（subject+predicate_id+object+qualifiers+polarity+identifier）相同 → 合并，decision_key 可复算 | — |
| R-DEDUP-002 | CONFLICTING_ASSERTIONS | 签名除 polarity 外相同而 polarity 不同 | 全部保留，回原文裁决，不投票不平均 |

## 去重与合并规则（创新点边界）

- 签名键：`norm_key(subject)|predicate_id|norm_key(object)|norm_key(json(qualifiers))|norm_key(identifier)|polarity`。
- 仅完整签名相同才合并；合并保留全部证据（按 quote 去重）与 merged_from。
- 跨论文（identifier 不同）即使文本相同也**不**合并；不同限定条件不合并；极性冲突不合并。
- 不做模糊相似度合并，不做多数投票裁决科学冲突。
