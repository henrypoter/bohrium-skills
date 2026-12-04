---
name: graph-arrow-fix-layout-relayout
description: 关系图（流程图/框架图/机制示意图）的箭头校正与版面重排 Skill。指导 AI 调用生图模型修正画反/连错的箭头并保持节点、标签、关系完整，完成横版↔竖版等版面重排。全部核对交给纯标准库脚本真算：语义闸逐条核对 gold 关系的端点/方向/类型并抓编造与删节点，版面闸实算节点重叠、边交叉、边穿节点、标签遮挡、越界与画布朝向，产物闸直接从实际 SVG 图稿解析端点坐标、箭头标记与标签文本复核（不靠声明），修改说明引文逐字回原文、result.json 版面数字必须等于产物实算值，含同输入同权限 gain 对照命令。当任务要求改关系图箭头、修连线、横竖版重排、去遮挡并交付可直接使用的图稿时使用。
---

# 关系图的箭头校正与版面重排（G02 · v1.0.0）

**判对总闸：每条 gold 关系在版面里有且只有一条端点/方向/类型全对的边；每个给定节点及标签逐字在场；版面几何（重叠/交叉/遮挡/越界/朝向）由脚本从实际产物实算为零缺陷；每条修改有逐字引文回输入原文；result.json 数字=产物实算值；图稿文件真实存在且可直接使用。** 不适用：发现新科学关系、判断机制真伪、把位图无损还原为可编辑矢量对象（本题为图片输入场景，不强加原生矢量要求）。

## 1. 输入、输出与降级

读取 `/input/case.json`（原图路径、节点与关系清单 `gold_relations`、`given_nodes`、目标版面 `target_layout`、已知缺陷 `known_defects`、允许/禁止修改范围）、`/input/task.md` 与实际原图。字段别名容错见 `docs/README.md`；**示例文件只是接口示意，正式案例以 case.json 的 output_contract 为准，不得用本包示例替代**。

输出到 `/app/output`：
- `figure.svg`（或案例要求的位图）：实际修改后的关系图图稿；
- `modification_notes.md`：逐条修改说明（模板 `templates/modification_notes.md`）；
- `result.json`：满足案例 output_contract，必含 `case_id/status/output_files/relations_checked/corrections/layout_report/gain/uncertainty/change_log`；
- `layout_report.json`、`work/manifest.json` 等机检副产物。

开始即在 `/app/work` 落盘带 `status:"partial"` 与 `unchecked` 清单的诚实骨架，之后增量完善——任何时刻中断都有可评分产物。材料缺失/图片不可读→`partial` 并列 gap；无法交付图稿→`failed`，不假装 success。

## 2. 工具

`scripts/graph_tool.py`（Python 3 标准库，无第三方依赖）。从 Skill 根目录调用；挂载后可用 `/skills/weekly-skill/scripts/graph_tool.py`。所有子命令退出码 0=通过、1=发现问题并打印 JSON 明细。**任何一条 FAIL 都必须修正后重跑，不得带错交付。**

## 3. 工作流（6 步闭环，每步都是可执行命令）

### 3.1 登记材料（≤1 次模型请求）
```bash
python3 scripts/graph_tool.py inspect --image /input/original.png \
    --case /input/case.json --text /input/description.txt --out work/manifest.json
```
真读文件头测尺寸/朝向，截断或不可识别立即报错→记 gap，不猜像素。原图朝向≠目标朝向时给出「须重排、不得拉伸」动作提示。

### 3.2 建立版面规格 spec.json
Agent 看图确认原图错误连线（与 `known_defects` 对照），再把**目标版面**写成 `work/spec.json`（模板 `templates/graph_spec.template.json`）：canvas 给目标宽高/边距/朝向；每个 `given_nodes` 节点给 id、**逐字 label**、坐标；每条 gold 关系给 id、source、target、kind（`arrow`/`inhibit`/`undirected`）、gold_id，必要时给 waypoints 绕行路径与 label_text。坐标、折线、标签盒由脚本按字号真算，不要手画像素框。横版→竖版原则：主轴改为纵向、层间距≥节点高的 1.5 倍、旁支（抑制/反馈）走侧向通道并加 waypoints 绕行。

### 3.3 语义闸 + 版面闸（先过闸再出图）
```bash
python3 scripts/graph_tool.py check  work/spec.json --case /input/case.json
python3 scripts/graph_tool.py layout work/spec.json --case /input/case.json --out work/layout_report.json
```
`check` 抓：箭头画反、端点连错对象、gold 关系缺失、编造额外关系、kind 不符、删节点/改标签（除非 allowed_changes 明确允许）。`layout` 实算抓：节点重叠或净距<8px、边-边交叉、边穿越无关节点、标签遮挡节点/其他标签/被边穿过、任何元素越出边距、画布朝向/纵横比与 target_layout 不符。

### 3.4 交付图稿（二选一，优先确定性渲染）
```bash
# 路线 A（推荐，案例接受 SVG 时）：脚本真算渲染，可复跑、零幻觉
python3 scripts/graph_tool.py render work/spec.json --out /app/output/figure.svg \
    --case /input/case.json --report work/render_report.json
# 路线 B（案例必须位图时）：先由脚本生成穷尽约束的生图提示，再调生图模型
python3 scripts/graph_tool.py prompt work/spec.json --out work/prompt.txt
```
路线 B 中把 `work/prompt.txt` 全文（含每个节点标签、每条关系方向/类型、竖版/边距/不遮挡硬约束）作为生图请求；生图模型只负责成像，**关系与版面决策一律以 spec 为准，不由模型即兴**。

### 3.5 产物闸：从实际图稿实算复核
```bash
python3 scripts/graph_tool.py verify --artifact /app/output/figure.svg \
    --spec work/spec.json --case /input/case.json --tol 2.0
```
SVG 产物：解析每个节点矩形的实际坐标与文本、每条折线的实际点位/端点锚定/marker 标记，重跑全部版面几何与 gold 语义核对——规格对但产物错照样被抓。位图产物：从文件头实算朝向与纵横比并核对目标版面，剩余语义细节由 Agent 逐项看图核对并如实写入 `result.uncertainty`。

### 3.6 组装 result.json 并终检
写 `modification_notes.md`（每条修正：edge_id、原状→现状、逐字引用输入原文的证据 `evidence_quote`）；`layout_report` 各计数**照抄 verify 输出的 metrics**，不得手填。
```bash
python3 scripts/graph_tool.py audit --result /app/output/result.json \
    --case /input/case.json --spec work/spec.json --text /input/description.txt
```
`audit` 核对：契约字段齐全、case_id 一致、图稿文件存在且通过产物机检、引文逐字回原文、corrections 覆盖全部 known_defects、版面数字=产物实算、声明 success 但机检失败=状态不诚实。
有同输入同权限白板基线时补对照并回填 `result.gain`（禁止自述代替实测）：
```bash
python3 scripts/graph_tool.py gain --baseline work/metrics_base.json \
    --skill work/metrics_skill.json --out work/gain.json
```
强制 `run.input_sha256/permissions/model/budget_seconds` 及 gold 分母一致才计算 delta，否则拒绝（防不公平对照）。无基线时 `gain.status="baseline_not_provided"` 并保留协议。

## 4. 异常处置表（题面点名情形：识别信号→具体动作）

| 异常 | 识别信号 | 具体动作 |
|---|---|---|
| 箭头画反 | `check` 报「方向画反」；看图端点与 gold 相反 | 交换 source/target，kind 保留抑制语义（T 形符在靶端）；重跑 3.3→3.6 |
| 连线连错对象 | `check` 报「连错对象」/「疑似连错」 | 按 gold 端点重连；原连线删除记录进 change_log，不保留双份 |
| 擅自删节点/标签腾空间 | `check` 报「禁止删节点」「标签被改写」 | 恢复全部节点与逐字标签，改走位姿/绕行/缩字号方案；空间不足即扩大画布而非删内容 |
| 横竖版重排后元素挤叠 | `layout` 报重叠/交叉/遮挡/越界 | 按 3.2 原则重排坐标与 waypoints；每改一次重跑 layout；连续 3 轮不过则增大画布 |
| 生图模型不遵守约束 | verify 位图朝向不符或 Agent 看图发现关系错 | 用 prompt 子命令重出更紧提示（强调逐字标签与方向）；最多重试 2 次，仍失败→交付 SVG 确定性渲染路线并记 uncertainty |
| 原图不可读/缺失 | `inspect` 报错 | 记 gap 与原因；case 文字清单仍完整时按清单重建图稿，status=issues 说明原图不可核 |
| case 缺字段 | `check`/`audit` 报缺字段 | 按 docs/README.md 别名映射；映射不到→status=partial 并在 unchecked 列明，不编造默认关系 |
| 预算告急 | 剩余请求 <8 次 | 停止打磨，落盘当前诚实骨架 result.json + 已过的机检报告；宁可 partial 不可虚报 |

## 5. 边界（明确不做）
不发现/推断输入未给出的科学关系（`check` 会把 gold 之外的边判为编造）；不判断机制真伪；不靠删节点、删标签、删关系解决版面问题；不把位图产物谎称矢量可编辑；render 前版面机检必须通过（调试可 `--force`，但交付时 layout_report 必须干净）。

## 6. 复用与自检
新案例：换 case.json → 改 spec 的节点/关系/坐标 → 顺序跑 3.1→3.6 六条命令即可。改工具必须回归：
```bash
python3 bench/bench_run.py   # 期望 total 40/40、退出码 0
```
