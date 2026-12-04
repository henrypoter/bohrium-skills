# 文献与资料自动分类（含库内检索）

## 用途
在已授权科研资料库上完成两件事，且都交付可机检证据：
1. **整理**：盘点 → 标签生成 → 模板化命名与目录归位 → 内容哈希去重归档 → 批量移动；缺元数据不编造、同名不同内容不覆盖、全部移动可整体回滚、重跑幂等。
2. **检索**：跨文件按项目/年份/批次/版本/权限硬过滤查找，定位到页/段落/幻灯片/表格行，逐字引文回链。

低置信度一律标 `uncertainty/unresolved` 交人工，而不是硬塞结论。

## 调用
输入 `/input/case.json` 与 `/input/task.md`；输出 `/app/output/result.json` + 产物。完整流程见 `SKILL.md`。

## 命令（仅 Python 标准库）
```bash
SKILL_DIR=/skills/weekly-skill
python3 $SKILL_DIR/scripts/file_tool.py inventory 资料库/ --output inventory.json   # 盘点/哈希/副本/异常
python3 $SKILL_DIR/scripts/file_tool.py index 资料库/ --metadata meta.json --output index.json
python3 $SKILL_DIR/scripts/file_tool.py tags index.json --max-tags 8 --output tags.json
python3 $SKILL_DIR/scripts/file_tool.py tags index.json --check tags.json          # 标签逐字回链机检
python3 $SKILL_DIR/scripts/file_tool.py organize 资料库/ --rules rules.json --metadata meta.json            # 干跑计划
python3 $SKILL_DIR/scripts/file_tool.py organize 资料库/ --rules rules.json --metadata meta.json --apply --journal journal.json
python3 $SKILL_DIR/scripts/file_tool.py organize --rollback journal.json           # 整体回滚
python3 $SKILL_DIR/scripts/file_tool.py search index.json --query '...' --filters f.json --output s.json
python3 $SKILL_DIR/scripts/file_tool.py verify result.json --index index.json --root 资料库/
python3 $SKILL_DIR/scripts/file_tool.py schema result.json --index index.json
python3 $SKILL_DIR/scripts/file_tool.py compare --baseline base.json --skill result.json --index index.json
```

## 最小调用示例（合成输入，非正式案例结果）
```bash
echo 'hello protocol' > /tmp/lib.txt && mkdir -p /tmp/lib && mv /tmp/lib.txt /tmp/lib/
python3 $SKILL_DIR/scripts/file_tool.py inventory /tmp/lib
# 输出（示例）：files[0].path="lib.txt"，含 size/sha256/status，duplicate_groups=[]，ok=true
```

## 模板
`templates/directory_spec.md`（目录/命名/元数据/去重判据）、`result_template.json`、`aliases.example.json`、`filters.example.json`、`organize_rules.example.json`。

## 自测
```bash
python3 bench/bench_run.py   # 70/70，覆盖八个命令的正向零误杀与变异必命中
```

## 适用边界
处理给定材料；不声称在线全覆盖；扫描件/加密/损坏/无权限文件如实登记不伪造内容；模型判定为待人工确认的建议。
