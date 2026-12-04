# 论文逻辑与论证审查

## 用途
本题聚焦**论证链**：结论是否超出证据（相关说成因果、体外推体内）、是否存在未排除的替代解释、讨论是否回应反例、章节间是否自相矛盾。每条要同时引「结论句」与「证据句」两处原文，做对照，而不是只给一句评语。

## 调用
输入 `/input/case.json` 与 `/input/task.md`；输出 `/app/output/result.json` + 产物。

## 命令（scripts/review_tool.py，纯标准库）
| 命令 | 作用 |
|-|-|
| `claims manuscript.txt` | 方向1：逐句主张抽取，按 author_claim/cited_claim/hypothesis 分类 |
| `verify issues.json --text manuscript.txt` | 引文逐字核验，揪出误报；重复问题检测 |
| `logic_check issues.json --text manuscript.txt` | 判对三件事：引文逐字 + 定位到句 + 建议可执行 |
| `summary issues.json` | 六类检查项覆盖矩阵 + 严重度分布 |
| `sevcheck issues.json` | 方向5：分级依据可解释 + 「一律同级」分布失真检测 |
| `gain baseline.json skill.json --text m.txt` | 使用增益：同输入同权限对照，命中率/误报率/delta |
| `schema result.json` | 交付契约校验 |

## 最小调用示例（示意输出，非正式案例结果）
```bash
# 输入：bench/fixtures/sample_paper.txt（一篇 16 行样例稿）
python3 scripts/review_tool.py claims bench/fixtures/sample_paper.txt          # 1 主张抽取
python3 scripts/review_tool.py logic_check examples/example_issues.json \
    --text bench/fixtures/sample_paper.txt                                      # 2 判对三件事
python3 scripts/review_tool.py schema examples/example_result.json              # 3 交付校验
```
`examples/example_issues.json` 与 `examples/example_result.json` 为**示例**（文件内已标注），说明接口与完整流程，不冒充正式案例结果。

## 模板
`templates/checklist.md`：五方向逐条打勾清单 + 判对三件事自查。

## 自测
```bash
python3 bench/bench_run.py   # 23/23
```

## 适用边界
处理给定材料；不声称在线全覆盖；模型判定为待人工确认的建议。
