# 输出契约：result.json 结构规格（保真改写）

统一外层字段为题面规定，不得改名或省略：

```json
{
  "case_id": "C01",
  "result": { "rewrites": [ "<逐段条目，见下>" ] },
  "evidence": [
    { "type": "docx_extract", "path": "work/C01_extracted.json",
      "docx_sha256": "<与题面第五节一致的 SHA-256>" }
  ],
  "status": "success | partial | unknown | failed",
  "uncertainties": [ "未报告、冲突、权限和适用边界，逐条写明" ],
  "run_meta": { "model": "…", "time_seconds": 0, "requests": 0 },
  "gain": { "<见 scripts/gain.py；仅在有真实对照运行时填写>" }
}
```

`status` 取值：成功=success / 部分完成=partial / 无法判断=unknown /
失败=failed（中文等价写法亦可）。任何阶段失败都先写诚实占位再增量改进，
不得留空冒充完成。

## 逐段条目（result.rewrites[i]）

```json
{
  "target_id": "E02",
  "action": "rewrite",
  "replacement": "可直接粘贴回原段的成稿（不含编辑编号标记亦可，但 keep 时必须与原段逐字一致）",
  "evidence": {
    "source_paragraph_index": 3,
    "quoted_original": "原段中被处理表达的逐字片段（定位用）"
  },
  "checklist": {
    "facts_preserved": ["逐条列出保住的独有事实/数字/术语"],
    "citations_preserved": ["逐条登记原段每个引文落点，逐字"],
    "open_items": ["被删的独有数字、待复核冲突，逐条"],
    "risk_flags": ["缺证据的实质风险；不编造补充内容"]
  }
}
```

规则（全部由 `scripts/fidelity_check.py` 机检）：

1. `target_id` 必须来自 docx 抽取的编号集合；E01—E08 全部交付，不多不少。
2. `action` ∈ {rewrite, keep}。`keep`（题面 C01E01 例外）必须填
   `keep_reason` 且 `replacement` 与原段逐字一致（空白归一化后相等）。
3. `evidence.quoted_original` 必须逐字（空白归一化后）见于该编号原段；
   落在未编号段 = 越界 fail。`source_paragraph_index` 必须等于抽取序号。
4. `replacement` 中的每个数字必须逐字见于原段；原段独有数字被删时必须
   登记进 `checklist.open_items`。
5. 原段每个引文标记 `[n]` / `(Author, 2020)` / （作者，年份）必须保留，
   且逐条登记进 `checklist.citations_preserved`。
6. 不得引入原段不存在的：完成态/强论断词（已验证/证明了/demonstrated…）、
   全称普遍化表述（普遍适用/所有情况/universally…）、比较词（高于/低于/
   提升/higher…）。计划/待验证标记（拟/计划/待验证/尚未/proposed…）
   不得全部丢失。
7. 配置 `config/case_config.json` 声明的 `locked_spans` 必须逐字符保留。
8. `replacement` 不得含 TODO/占位标记，不得整段搬入未编号段原文。

## 禁止的改写（题面重大保真错误，触发当次 R1=0 且 R≤40）

- 新增或篡改关键数据、研究活动、对象、方法或引文；
- 把计划、构造示例或解释写成已完成研究；
- 改反核心比较方向；把描述性关系写成因果；
- 把引文移动到另一项主张；将有限发现扩大为普遍结论。
