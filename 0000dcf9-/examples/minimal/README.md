# 最小示例：两轮连续局部修改

骨架文件：`case.json`（案例）、`edit_plan.json`（修改计划）、`edit_log.md`（修改记录）。
**提交包不收二进制，示例图片不随包提供**；`bench/bench_run.py` 会用纯标准库现场
合成完全同构的 v0→v1→v2 图片并跑通全部机检，可作为本示例的可执行版本。

调用顺序（在 Skill 根目录）：

```bash
# 1. 计划过闸：引文逐字、底图对齐、类型/区域合法
python3 scripts/edit_tool.py plan examples/minimal/case.json examples/minimal/edit_plan.json

# 2. round-1：以 v0.png 为底图调生图模型改色，然后
python3 scripts/edit_tool.py diff v0.png v1.png --region 10 10 30 30 --expect-color "#C80000"

# 3. round-2：以 v1.png（案例指定底图）为底图改形状，然后
python3 scripts/edit_tool.py diff v1.png v2.png --region 60 10 30 30

# 4. 全链核验：版本、哈希、已确认修改继承
python3 scripts/edit_tool.py chain examples/minimal/case.json examples/minimal/edit_plan.json --image-dir <图片目录>

# 5. 交付审计（result.json 按 templates/result.json 填写实际值后）
python3 scripts/edit_tool.py audit result.json --case examples/minimal/case.json \
  --plan examples/minimal/edit_plan.json --dir <输出目录>
```

任何一闸失败：按 `SKILL.md` 第 3 节异常处置表处理，不进入下一步、不交付。
