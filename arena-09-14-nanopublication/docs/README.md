# nanopub-assertion-binder：使用与方法说明

围绕题面"Nanopublication"的阅读任务：把论文结论段落拆成可独立判断真假的科研断言，
为每条断言逐字绑定最小证据片段与原文位置，补齐来源元数据，导出下游可直接解析的结构，
并对题面点名的五类质量问题给出可复现的机检判定。

## 适用范围与限制

- 适用：给定真实论文文本层（txt/md，或先从 PDF 提取并保留 `\f` 页边界）的断言拆解、
  证据绑定、来源追溯、质量检查与结构化导出。
- 不适用/限制：不 OCR（扫描版无文本层按来源缺口处理）；不判断科学冲突谁对谁错；
  不做跨论文实体消歧；不凭领域知识补未报告字段；不做全文摘要。
- 运行环境：Python ≥3.8，仅标准库，无网络；同输入同规则重跑产物字节一致。

## 文件清单

| 路径 | 用途 |
|-|-|
| SKILL.md | Skill 本体：任务边界、完成判据、调用方式、异常处置、增益协议、自查 |
| scripts/nanopub_check.py | 唯一脚本：`check / audit / gain / report` 四命令 |
| templates/relation_vocab.json | 关系谓词受控词表（23 条，含别名与方向） |
| templates/field_dictionary.md | 输入/输出全部字段定义与边界 |
| templates/quality_rules.md | 15 类复核类型的 rule_id、触发信号与处置动作 |
| templates/gain_protocol.md | 同输入同权限增益评分协议 |
| templates/result_template.json | result.json 结构模板 |
| examples/ | 最小示例 + 20 条断言样例 + 真实跑出的示意输出 |
| bench/bench_run.py | 正向零误杀 + 变异必命中 bench（56 项） |
| REVISION.md | 构建记录与验证结果 |

## 完整调用步骤

1. 读 `/input/task.md`、`/input/case.json` 与实际论文材料；先把 `output_contract`
   字段写成 `status=partial` 的 result.json 骨架到 `/app/output/`。
2. 论文为 PDF 时先提取文本层到 `/app/work/source.txt`，换页处保留 `\f`；
   无文本层按异常处置，不 OCR 猜测。
3. 阅读并在 `/app/work/assertions.jsonl` 逐行写断言（schema 见 field_dictionary.md）。
4. 依次运行 `check → audit → report`（命令见 SKILL.md 第 4 节）。
5. review 有 pending 就回原文修正断言/引文/来源后重跑，直到 audit 退出码 0；
   存在无法裁决项时保持 `status=partial` 并在 uncertainty 写明。
6. 平台提供基线实测时按 gain_protocol.md 运行 `gain` 并并入 result.json。

## 关键方法（创新点）

- **断言粒度判据**：单句 + 长度上限 + 复合连接词黑名单三条可复现规则（R-GRAN-001/002/003），
  条件限定丢失单独机检（R-QUAL-001）。
- **证据最小充分性判据**：引文逐字匹配 + 长度/句数上限 + direct 证据主客体表面形式共现
  （R-EVD-002/003/004），区分直接证据与间接推论。
- **关系类型受控词表映射**：23 条谓词 + 别名登记，别名映射自动留痕（R-REL-003），
  词表外谓词与否定方向错误硬拦截（R-REL-001/002）。
- **去重与合并规则**：仅完整签名（主体+谓词+客体+限定+极性+标识符）相同才合并并带可复算
  判定键；同签名异极性全部保留为冲突，不投票不平均（R-DEDUP-001/002）。
- **来源链**：材料标识符必须在原文出现（R-SRC-002），原文 SHA256 入 result.sources，
  audit 复核断链。

## 失败处理与自查

- 异常识别信号与动作表见 SKILL.md 第 5 节（逐项覆盖题面点名失败情形）。
- 交付前运行 `python3 bench/bench_run.py`，须 56/56 PASS；bench 同时正向验证
  examples 的 20 条样例端到端零误杀。
- 维护：新增词表条目/规则参数时同步词表版本号、quality_rules.md 与变异 bench；
  不得为消 review 放宽粒度上限、词表约束或来源必填项。
