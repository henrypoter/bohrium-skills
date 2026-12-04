# 系列图的素材与风格统一 v1.0.0

## 最小输入与交付

输入 `/input/case.json`、`/input/task.md`、已有/待增补图稿（SVG 中间稿）、可用素材与参考样式；输出 `/app/output/result.json`、统一后系列图稿（SVG）、可复用的 `style_config.json` 与 `asset_map.json`。沿用案例原 `output_contract` 与 `case_id`；`examples/` 与 `templates/` 均为接口示意，不是正式案例答案。完整规则见根目录 `SKILL.md`。

## 命令（全部仅用 Python 3 标准库）

```bash
# 指定对象→可用素材映射、素材 SHA-256、每图 data-object 数量落实、未声明对象
python3 scripts/figure_tool.py plan case.json --assets assets/ --figures figures/

# 系列图统一性：颜色全在调色板、字体族/字号/描边一致；违例定位到 图稿+元素
python3 scripts/figure_tool.py style style_config.json fig1.svg fig2.svg

# 保留内容：原图文本逐字保留（区分篡改/丢失）、节点数不变、版式方向不变
python3 scripts/figure_tool.py preserve original.svg unified.svg

# 新增/替换图稿沿用已确认素材对应关系和样式配置
python3 scripts/figure_tool.py reuse style_config.json asset_map.json new_fig.svg

# 交付契约 + 产物哈希 + style/preserve 实算重跑与申报数字对账
python3 scripts/figure_tool.py audit result.json --case case.json

# 同输入同权限增益对照（同 case_id + 同快照才比较）
python3 scripts/figure_tool.py gain baseline_result.json result.json

# 生成 style_config.json / asset_map.json 模板骨架
python3 scripts/figure_tool.py init --out OUTDIR
```

所有命令退出码 0=通过、1=违例/失败、2=用法错误，结果 JSON 打印到 stdout。失败不代表可忽略；按 `issues/partial/unchecked/change_log` 诚实记录。

## 模板、最小示例与维护

`templates/`：`style_config.json`、`asset_map.json`、`case_input.json` 三个骨架。
`examples/minimal/`：2 张原图 + 2 个素材 + 统一后图稿 + 配置 + 期望 result.json，一条命令闭环：

```bash
sh examples/minimal/run_demo.sh    # plan→style→preserve→reuse→audit 全过闸
python3 bench/bench_run.py         # 36/36：正向零误杀 + 变异必命中
```

bench 使用临时合成 SVG/JSON，覆盖 plan/style/preserve/reuse/audit/gain/init 全部命令的正向零误杀与异常/篡改变异必命中，不包含组织方正式测试答案，也不证明平台基础 Agent 对照增益。
