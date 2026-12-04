# 构建记录：Nanopublication 断言拆解与证据绑定（阅读14 / dec-reading-q8）

## 任务定位

新题，无历史提交。从零构建任务专用 Skill `nanopub-assertion-binder`：题面四条判据
（拆得细/对得上/追得回/读得懂）逐条落成纯标准库机检硬约束，五个突破方向逐一落到真实命令。

## 按评分维度的实质构建

### 实际效果（40）

- `scripts/nanopub_check.py check`：断言粒度机检（单句 R-GRAN-001、≤280 字符 R-GRAN-002、
  复合标记黑名单 R-GRAN-003），整段塞字段必被 OVERBROAD_ASSERTION 拦下。
- 证据逐字绑定：仅 NFKC+空白规范化，命中后给出 1-based 页/段/句/字符偏移；`\f` 分页、
  空行分段保留；图表证据限定到图注/表注段落（container.label）。
- 关系受控词表（23 谓词+别名，templates/relation_vocab.json）：词表外谓词 R-REL-001、
  否定方向错误 R-REL-002、别名映射留痕 R-REL-003。
- 来源元数据六字段必填（R-SRC-001）；声明来自材料的标识符必须在原文出现（R-SRC-002）；
  原文 SHA256 入 result.sources。
- `audit` 闭环：产物一致性、pending 与 status 一致、引文复核、来源哈希复核、
  nanopub 四层（assertion/evidence/provenance/pubinfo）可 json.load 直接解析。
- `--case` 保留原 output_contract 字段；未覆盖字段只诚实占位 null 并写 contract_note。

### 使用增益（25）

- `gain` 子命令 + `templates/gain_protocol.md`：同输入 SHA256/同模型/同权限/同预算四项
  硬门槛，任一不一致硬失败；主指标 correct/total_assertions，unsupported 独立计；
  平台未给基线时 result.json.gain=baseline_not_provided，不自造提升。

### 创新增益（15）

- 断言粒度判据、证据最小充分性判据（长度/句数上限 + direct 主客体共现 + direct/indirect 区分）、
  受控词表映射留痕、完整签名保守去重（decision_key 可复算）与极性冲突全保留规则，
  均有正向/变异夹具证明边界。

### 可靠体验（10）

- SKILL.md 第 5 节异常表逐项覆盖题面点名情形：扫描版无文本层（EMPTY_SOURCE）、
  原文无法访问、证据跨图表（FIGURE_NOT_FOUND/限定范围核验）、断言找不到支撑片段
  （EVIDENCE_NOT_VERBATIM，阻塞 audit）、断言与证据冲突（CONFLICTING_EVIDENCE/
  CONFLICTING_ASSERTIONS）、字段缺失（FIELD_INVALID/MISSING_SOURCE）。
- 同输入同规则重跑五类产物字节一致；2000 条断言规模稳定。

### 生态贡献（10）

- SKILL.md（name+description frontmatter）、字段字典、质量规则目录（15 类 rule_id）、
  受控词表、增益协议、result 模板、最小示例（含真实跑出的示意输出）、
  20 条断言样例（bench 固化端到端零误杀）、docs/README.md。

## 验证记录

- `python3 bench/bench_run.py` → **BENCH PASS (56/56)**。
  覆盖：check 正向零误杀（含跨页/图注定位、词表别名、contract 占位）；17 类变异必命中；
  精确去重合并与冲突全保留；编造引文阻塞 audit；待确认却成功/导出缺层/哈希错配 audit 硬失败；
  gain 公平对照与不公平硬失败；report 五类节从产物真生成；2000 条规模重跑字节一致；
  examples 20 条样例端到端零误杀 + audit 闭环。
- `check/audit/report` 在 examples 最小示例上实跑 success（output_assertions=3、
  evidence_verbatim=3、pending=0、audit ok）。

## 已知边界

- 不 OCR；扫描版无文本层只报来源缺口。跨图元（非图注文字）的数值只能标 indirect。
- 否定/条件/复合标记为固定清单的保守启发式，判定依据已在 quality_rules.md 公开，可复现。
- GITHUB_URL.txt 指向仓库中本题目录，正式 push 后需用未登录窗口复核链接有效。
