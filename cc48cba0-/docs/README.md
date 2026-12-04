# 证据可追溯科研引用工作台 — 使用说明（README）

DSH 插件：`evidence-citation-workbench`（challenge-cc48cba0 / plugins 赛道）。
选题：写综述时每次引用数值都要重新翻原文 —— 本插件把『从原文选数值，连同单位和出处存入比较表，写作时直接返回原处核对』做成可机检闭环。

## 1. 测试环境与依赖

- DSH：按官方中文开发指南《第一个插件》安装的 Skill 形态插件（指南：https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/user/develop/basic/index.zh.md ）。
- 运行时：Python 3.8+，**仅标准库**（argparse/json/hashlib/decimal/re/os/sys/platform/datetime），无需安装任何第三方包，无需网络与额外权限。
- 语料：UTF-8 文本/Markdown 原文（可含管道表格），插件对语料只读。

## 2. 安装与启动

1. 将本提交目录作为 Skill 放入 DSH 技能目录（保留 `SKILL.md` 在根）。
2. 在 DSH 中启用技能 `evidence-citation-workbench`；Agent 将按 `SKILL.md` 调用 `scripts/cite_tool.py` 的八个子命令。
3. 也可脱离 Agent 手工复跑（评委核对用）：所有命令从 Skill 根目录执行，stdout 输出 JSON，退出码 0=通过。

## 3. 用样例跑完任务并核对结果（最小示例）

```bash
cd examples/minimal

# ① 闭环跑通：抽取 -> 回原文核对 -> 真算 -> result.json（自含 schema 自检）
python3 ../../scripts/cite_tool.py run claims.json --corpus corpus \
  --out /tmp/wb-out --case-id demo-review --calc accuracy:mean
# 期望：退出码 0，status=ok，verified=3 failed=0，mean(78.9,87.3)=83.1

# ② 逐条核对处理了什么、产出了什么
python3 ../../scripts/cite_tool.py verify /tmp/wb-out/compare_table.json
python3 ../../scripts/cite_tool.py schema /tmp/wb-out/result.json

# ③ 写作核对：草稿引用与比较表对账，并返回原处定位
python3 ../../scripts/cite_tool.py draft draft.md /tmp/wb-out/compare_table.json

# ④ 使用增益对照（同 case_id + 同语料快照）
python3 ../../scripts/cite_tool.py gain baseline_result.json /tmp/wb-out/result.json
# 期望：verified_citation_rate delta=+0.6，fabricated_citations delta=-2
```

预期产物已随包附在 `examples/minimal/expected/`（`compare_table.json`、`result.json`），与 ① 的输出逐字段可比（时间戳除外）。样例语料为三份全合成脱敏材料：论文A结果表、论文B评价表、访谈稿节选（对应 整理史料或访谈 方向）。

## 4. 机检命令总表（判对硬约束）

| 题面判据 | 命令 | 通过条件 |
| --- | --- | --- |
| 逐字引文回原文 | `verify compare_table.json` | 引文在记录行、数值在引文内、单位在上下文、来源SHA-256未变 |
| 定位到句或字段 | `locate <file> --quote ... --value ...` | 给出行号+小节+表格字段 |
| 真算不编造 | `calc compare_table.json --metric m --op mean` | Decimal真算；混单位/非数值退出码1 |
| 闭环跑通 | `run claims.json --corpus c --out o` | 退出码0且schema_self_check.ok |
| 交付契约 | `schema result.json` | 必填块+表哈希+快照+条目出处齐全 |
| 使用增益 | `gain baseline_result.json result.json` | 同快照才比较，输出delta与净收益 |

异常情形与处置见 `SKILL.md` 第 3 节异常处置表（含识别信号+具体动作）。

## 5. 自测 bench

```bash
python3 bench/bench_run.py    # 正向零误杀 + 变异必命中，当前 30/30
```

## 6. 实际使用与收益证据（如何在自己的课题中复现）

1. 用自己的语料替换 `examples/minimal/corpus/`，按 `templates/claims.template.json` 写 claims（先 `locate` 再填）。
2. `run` 闭环产出的 `result.json.gain` 记录 verified_citation_rate / fabricated_citations；耗时类指标（manual_minutes/setup_minutes）须来自同输入同权限的真实对照（基础 Agent vs 本 Skill 各跑一次），未实测保持 `null`，`gain` 子命令自动计算计入准备成本后的净收益。
3. 写作阶段用 `templates/draft.template.md` 的 `[@id: 值]` 标记，交付前 `draft` 对账零差错。

## 7. 复用声明

本插件为原创实现：仅引用 DSH 官方开发指南的 Skill 规范（上文链接），未复用第三方代码或已有作品；全部逻辑在 `scripts/cite_tool.py` 单文件内，可逐行审计。
