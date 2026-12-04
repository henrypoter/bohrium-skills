# 修订说明（v1 → v2 → v3）

> 注：v1/v2 节中的 `checkmap`/落库命令为历史沿革，其职责已并入现行 `inventory`（路径与元数据核对）与 v3 新增的 `organize`（归位与命名机检）；以下 v3 节与当前提交一一对应。

## v2 → v3（本轮迭代，bench 51/51 → 70/70）

### 实际效果（40）：题面「判断是否做对」三条件全部机检化
1. 归属/标签可用原文与元数据核对：新增 `tags` 命令——标签只来自元数据关键词（须正文逐字出现，否则单列 `metadata_only_tags`）、章节标题块、同义组 ≥2 词同现合并；`tags --check` 逐标签重算块/逐字引文/同义命中，编造标签、篡改引文、编造元数据标签三种变异必命中。
2. 命名/去重/移动可回滚：新增 `organize` 命令——干跑/执行分离；每次移动后复核 SHA-256 并写 `organize-journal-v1` 日志；`--rollback` 全量预检（哈希不符/路径失效/原位被占即整体不动）后逆序撤销；篡改日志哈希变异必命中。
3. 重跑一致：apply 自动同步元数据清单路径，重跑干跑 `ops` 为空（幂等机检）；回滚后再干跑与首轮计划 (from,to) 集合完全一致（确定性机检）。

### 使用增益（25）
沿用 `compare`：同 `case_id/input_fingerprint/permissions_fingerprint` 下计算有效证据率、金标准精确率/召回率与耗时差；`gain.comparison_status` 无真实基础 Agent 输出时保持 `platform_pending`，schema 机检伪造 measured 必命中。本轮未改动。

### 创新增益（15）：题面点名能力 → 纯标准库命令
- 标签生成：`tags`（粒度上限 `--max-tags`、同义合并、无证据不贴标）。
- 自动命名：`organize` 的 `name_template`（特殊字符清洗、空白转连字符、超长截断、缺字段降级保留原词干、多语言标题原样保留）。
- 去重与版本区分：`inventory` 哈希副本归并 + `organize` 归档不删除记 `duplicate_of`；版本仍只按元数据声明成组。
- 批量整理：`organize` 目录模板归位 + 冲突零覆盖 + 日志回滚 + 幂等续跑。

### 可靠体验（10）
异常处置表补「中文乱码/编码不明」行（识别信号：解码回退 gb18030/big5/latin-1、U+FFFD；动作：保留原字节哈希、只对解码后文本逐字引用、不乱码命名、标 uncertainty）。至此题面点名的损坏文件、加密 PDF、扫描件无文本层、中文乱码、同名不同版本、权限不足六类失败情形全部有识别信号+具体动作。

### 生态贡献（10）
- 补齐 SKILL.md 引用但缺失的模板：`result_template.json`、`aliases.example.json`、`filters.example.json`，新增 `organize_rules.example.json`。
- `directory_spec.md` §5 归档自检改为现行命令（inventory/organize/tags --check/rollback），去除已下线 `checkmap` 引用。
- `docs/README.md` 重写为现行八命令清单 + 最小调用示例。
- bench 新增 19 项机检（tags 9 项、organize 10 项），全部正向零误杀 + 变异必命中。

---

## 实际效果（40）：按内容哈希落库并可复跑
v1 只校验字段。v2 新增 `inventory`：逐文件 sha256、重复组、版本链（去版本词后同 base）、空文件、软链异常；`checkmap` 核验路径规范与必填元数据。回应「去重是否按内容、版本关系判断是否正确、有没有静默跳过难处理文件」。

## 使用增益（25）
`gain` 字段记录落库正确率、字段填充率、人工修改条目数。

## 创新增益（15）
内容哈希去重、目录模板驱动归位、版本链识别（`report_v1/v2/final` 归为一个 base）、归档 manifest 与操作日志。

## 可靠体验（10）
6 行异常表：上传中断、权限不足、重名冲突、文件损坏、元数据缺失、存储不足。

## 生态贡献（10）
新增 `templates/directory_spec.md`：目录层级、命名规则、必填元数据、去重与版本判据四张表。
