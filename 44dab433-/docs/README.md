# defense-trim-reviser 使用说明

去除论文讨论稿中的冗余防御性表达：删去多余退让（先立后驳的强主张、材料未报告的疑虑、空泛退让），保住必要限定（非随机设计、阴性结果、研究明确报告的限制、数据、比较对象、作者建议、授权外文本），交付完整修订稿 + 主要改动说明 + 材料依据。

## 安装

零依赖：仅需 Python 3（标准库）。整个包为文本文件，复制到任意目录即可用；无符号链接、无凭据、无网络需求。

## 调用（每案例）

```bash
# 1. 材料行号化
python3 scripts/defense_tool.py extract --src <材料目录> --dst <工作目录>
# 2. 问题定位（候选≠必删，须回材料裁决）
python3 scripts/defense_tool.py scan --draft <原稿文件>
# 3. 取句级定位（写 revision.json 的 loc 时用）
python3 scripts/defense_tool.py locate --file <原稿文件> --quote "<逐字片段>"
# 4. 改后证据核对（硬约束，exit 1=仍有 fail）
python3 scripts/defense_tool.py verify --revision revision.json --materials <材料目录> --report verify_report.json
# 5. 主要改动说明
python3 scripts/defense_tool.py report --revision revision.json --out changes.md
# 6. 运行输出契约校验
python3 scripts/defense_tool.py schema result.json
# 7. gain 对照块（计算 / 校验）
python3 scripts/defense_tool.py gain --baseline <基础运行目录> --skill <本运行目录> --out gain.json
python3 scripts/defense_tool.py gain result.json
```

revision.json 结构与判定规则见 `templates/revision_spec.md`；端到端示例见 `examples/EXAMPLE.md`；入口流程见 `SKILL.md`。

## 限制

- `scan` 是启发式定位器：只圈候选句，删除与否必须回材料裁决；模式库未覆盖的设防句式需人工识别后以 `category:"other"` 登记。
- 逐字核对基于归一化包含匹配（折叠空白、统一 µ/μ）；数值核对豁免四位年份。
- 不处理无材料自由改写；不生成新科学内容。

## 失败

- 材料缺失/读取失败、工具故障、要求与记录冲突等情形的识别信号与动作见 SKILL.md 异常处理表。
- 任何阶段失败：status=partial，交付已有最好完整稿 + uncertainties 写明缺口；不伪造核对通过。

## 自查

```bash
python3 bench/bench_run.py   # 24 项自测：正向零误杀 + 变异必命中，全绿 exit 0
```

## 复用到新案例

换材料目录与原稿即可，无需改代码：流程与 revision.json 结构不变；新增句式可在改动登记时用 `category:"other"`，或向 `scripts/defense_tool.py` 的 PATTERNS/PROTECTED_HINTS 追加模式（纯标准库正则）。
