# 关系图箭头校正与版面重排 Skill — 使用文档

入口：`SKILL.md`（含 name/description YAML frontmatter）。全部脚本为 Python 3 标准库，无第三方依赖；每个子命令退出码 0=通过、1=发现问题并打印 JSON。

## 文件结构

```
SKILL.md                          入口：判对总闸、6 步工作流、异常处置表、边界
scripts/graph_tool.py             唯一机检工具（8 个子命令，见下）
templates/graph_spec.template.json 版面规格模板（节点/边/画布/注释字段）
templates/modification_notes.md    修改说明模板（逐条引证原文）
examples/minimal_case.json         最小案例输入（接口示意，非正式案例）
examples/minimal_spec.json         与案例对应的合规版面规格
examples/minimal_description.txt   案例关系清单原文（供引文回查）
bench/bench_run.py                 自测：正向零误杀 + 变异必命中（40/40）
docs/README.md                     本文件
```

## 机检命令清单

```bash
# 1. 登记材料：真读文件头测尺寸/朝向，截断即报错；横竖版差异给重排提示
python3 scripts/graph_tool.py inspect --image in.png --case case.json --text desc.txt --out work/manifest.json

# 2. 语义闸：gold 关系端点/方向/kind 逐条核对；抓画反、连错、缺失、编造、删节点、改标签
python3 scripts/graph_tool.py check work/spec.json --case case.json

# 3. 版面闸：实算重叠/净距/交叉/边穿节点/标签遮挡/越界/朝向与纵横比
python3 scripts/graph_tool.py layout work/spec.json --case case.json --out work/layout_report.json

# 4a. 确定性渲染 SVG 产物（版面闸不过拒绝渲染；--force 仅调试用）
python3 scripts/graph_tool.py render work/spec.json --out /app/output/figure.svg --report work/render_report.json
# 4b. 或生成生图模型提示（枚举全部节点/关系/朝向/硬约束）
python3 scripts/graph_tool.py prompt work/spec.json --out work/prompt.txt

# 5. 产物闸：解析实际图稿复核端点坐标(±tol)、箭头/抑制标记、标签逐字、版面几何、gold 语义
python3 scripts/graph_tool.py verify --artifact /app/output/figure.svg --spec work/spec.json --case case.json --tol 2.0
#    位图产物：实算朝向/纵横比并对照 target_layout
python3 scripts/graph_tool.py verify --artifact /app/output/figure.png --spec work/spec.json --case case.json

# 6. 结果闸：契约字段、case_id、产物存在且过机检、引文逐字回原文、known_defects 全覆盖、
#    版面数字=产物实算值、status 诚实性
python3 scripts/graph_tool.py audit --result /app/output/result.json --case case.json --spec work/spec.json --text desc.txt

# 7. 增益对照：同输入同权限（input_sha256/permissions/model/budget 与 gold 分母一致才计算）
python3 scripts/graph_tool.py gain --baseline work/metrics_base.json --skill work/metrics_skill.json --out work/gain.json
```

## 输入接口（case.json，别名容错）

- `case_id`：案例标识，spec 与 result 必须一致。
- `input_figure`（别名 `figure`/`source_image`）：原图路径。
- `text_source`（别名 `caption_file`）：关系清单原文路径，供引文逐字回查。
- `target_layout`（别名 `layout`/`canvas_requirement`）：`orientation`(portrait/landscape/竖版/横版)、`width`、`height`、`margin`、`aspect_tolerance`。
- `given_nodes`（别名 `nodes`/`node_list`）：`[{id, label}]`，标签须逐字保留。
- `gold_relations`（别名 `relations`/`correct_relations`）：`[{id, source, target, kind, meaning, quote}]`，kind∈`arrow|inhibit|undirected`（含 promote/activation/t_bar/line 等别名归一）。
- `known_defects`（别名 `defects`/`expected_fixes`）：`[{edge_id, type, detail}]`，result.corrections 必须全覆盖。
- `allowed_changes` / `forbidden_changes`：默认允许 reposition_nodes/reroute_edges/resize_canvas，禁止 delete_nodes/delete_relations/alter_labels。

## spec.json 关键字段

`canvas{width,height,margin,orientation}`；`nodes[{id,label,x,y,width?,height?,font_size?}]`（不给宽高时按字号与文本宽度真算，全角=1em/半角≈0.55em）；`edges[{id,source,target,kind,meaning?,gold_id?,waypoints?,label_text?,label_offset?}]`（折线端点自动修剪到节点边界）；`annotations[{id,text,x,y,font_size?}]`；`style{font_size,background}`。

## result.json 必填字段

`case_id`、`status`(success/issues/partial/failed)、`output_files.figure`、`relations_checked`、`corrections[{edge_id,action,before,after,evidence_quote}]`、`layout_report`（数值=verify 实算）、`gain`、`uncertainty`、`change_log`。位图产物的语义不确定项写入 `uncertainty`，不得假装已核。

## 限制

- SVG 产物要求 `class="node"/"edge"` 分组与 `data-*` 属性（render 自动生成）；手绘 SVG 需按同约定才能过 verify。
- 位图产物无法从像素复核关系语义，verify 只核朝向/纵横比，语义由 Agent 看图核对并记 uncertainty。
- 自环边不支持（关系图场景由 gold 清单决定，自环视为规格错误）。
- 生图模型输出不受本工具直接控制，须走 prompt 枚举约束 + verify/audit 复核。
