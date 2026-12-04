# 科研绘图·局部修改与连续版本保护 v1.0.0

## 最小输入与交付

输入 `/input/case.json`、`/input/task.md`、原图 v0 与可选替换素材；输出 `/app/output` 下每轮修改后图片（v1…vN）、`edit_plan.json`、`edit_log.md`、`result.json`。保留案例原 `output_contract`；本包示例均为合成骨架，不是正式案例答案。完整规则见根目录 `SKILL.md`，构建依据见 `REVISION.md`。

## 命令（全部仅用 Python 标准库）

```bash
# 1) 修改计划：引文逐字回原文、底图对齐案例、类型/区域/素材校验
python3 scripts/edit_tool.py plan /input/case.json edit_plan.json \
  --image-dir <图片目录> --asset-root <素材目录>

# 2) 每轮生图后：编辑区真改 + 保护区零漂移（颜色类加 --expect-color）
python3 scripts/edit_tool.py diff v0.png v1.png --region 10 10 30 30 --expect-color "#C80000"
python3 scripts/edit_tool.py diff v1.png v2.png --region 60 10 30 30

# 3) 多轮完成后：版本链、SHA-256、已确认修改像素级继承（重叠区豁免）
python3 scripts/edit_tool.py chain /input/case.json edit_plan.json --image-dir <图片目录>

# 4) 交付审计：result.json 字段/产物哈希/引文/真算结果/修改记录/gain 命令
python3 scripts/edit_tool.py audit /app/output/result.json \
  --case /input/case.json --plan edit_plan.json --dir /app/output

# 5) 使用增益对照：同 case_id + 同输入 SHA-256 集才比较
python3 scripts/edit_tool.py gain baseline_result.json /app/output/result.json
```

所有命令 0=通过、1=校验失败（JSON 含 `error_code`/`errors`）、2=用法错误。失败不代表可忽略：按 `unchecked/change_log` 记录并降级（`issues/partial`），不得手改图或改记录迎检。

## 输入输出约定

- 版本命名 `v0`（原图）…`vN`（第 N 轮产物）；区域为 `[x, y, w, h]` 像素坐标。
- `edit_plan.json` 每轮必填：`round, base_version, output, edit_type(color|material|shape|replace), region, directive_quote`；可选 `target_quote, protection_quote, expect_color, replacement_asset, base_sha256, output_sha256, confirmed`。
- `edit_log.md` 每轮一节，标题含 `round-<n>`。
- 图片机检走 `scripts/pnglite.py`：8-bit 非隔行 PNG（灰度/RGB/RGBA）；其他格式先转 PNG，不静默猜。

## 模板、示例与维护

`templates/` 含 edit_plan/edit_log/result 三个骨架；`examples/minimal/` 含最小案例骨架与调用顺序。修改规则或代码后运行：

```bash
python3 bench/bench_run.py   # 23/23
```

测试图片由 bench 用标准库现场合成，覆盖每道闸的正向零误杀与变异必命中；不包含组织方正式测试答案，也不证明平台基础 Agent 对照增益。
