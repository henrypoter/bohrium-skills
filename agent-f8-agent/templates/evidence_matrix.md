# 证据矩阵模板（对应 evidence_matrix[]）

每条证据必须满足：`quote` 逐字落在 `source_file` 第 `locator` 行内（L<n> 或 L<a>-L<b>，1 起始）。

| id | source_file | locator | quote（逐字引文） | field（比较字段） | polarity | subquestion_id | note（纳排理由/研究设计） |
|-|-|-|-|-|-|-|-|
| E1 | paperA.txt | L2 | "原文逐字照抄，不改一字" | mortality_28d | A | SQ1 | 纳入：RCT；1600例 |

约定：
- polarity：`A`=支持结论方向甲，`B`=支持方向乙，`neutral`=未见差异。
- 同一 field 出现不同 polarity ⇒ 全部证据 id 必须进 `uncertainty.conflicts[].evidence_ids`，并写明证据强度与适用范围；禁止只取一方。
- 每条证据挂到一个子问题；每条 fact/inference 结论至少挂一条证据；undetermined 结论给 `reason`。
- 研究空白 `uncertainty.gaps[].basis` 必须引用检索步骤号（S<n>）或证据号（E<n>），禁止「有待进一步研究」式套话。
- `stats.evidence_count` 与 `stats.evidence_link_rate` 由矩阵实算，不手填。
