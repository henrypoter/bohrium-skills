# edit_plan.json 操作词汇与规则

编辑计划是唯一事实来源：Agent 读材料后**只写 edit_plan.json**（内容），脚本负责落版（版式），实现内容-版式分离。

## meta 字段

```json
{"meta": {"case_id": "...", "source_deck": "/input/起始deck.pptx", "max_slides": 12,
          "audience": "defense|group|review", "duration_min": 15, "language": "zh",
          "sync_pagenum": true, "toc_slide": 2}}
```

`sync_pagenum`（默认 true）：结构变更后同步静态页脚页码；`toc_slide`：目录页页码，声明后 lint 会提醒结构变更须重写目录。

## 操作表（ops 按 op_id 字典序执行；`slide` = **该 op 执行前**的当前页码）

| op | 必填字段 | 语义 |
|-|-|-|
| set_title | slide, text | 替换标题占位符文本（保留首 run 的字符格式） |
| set_body | slide, ph_idx, bullets | 全量替换正文；bullets 元素为 str 或 [text, level(0-4)]；可选 `fit:"notes"` |
| set_notes | slide, text | 写/改该页讲稿；`mode:"append"` 追加而不覆盖原备注 |
| replace_text | slide, find, replace (+ph_idx/name/shape) | 定点替换；run 级替换保留层级/字重，find 不存在则 skipped 不盲改 |
| set_image | slide, image (+ph_idx/name/shape) | 换图/首次插图：保留框几何，按新图原生比例裁切，绝不拉伸 |
| set_table | slide, cells 或 find/replace (+name/shape) | 改表格：cells=[{r,c,text}] 按格定位；find/replace 全表替换；保留单元格字体 |
| add_slide | layout, after | 按母版版式名新增页并插到第 after 页之后(0=最前)；可带 title/bullets/notes，默认补页脚 |
| delete_slide | slide | 删除该页，并连带清掉 slide part（不留孤儿部件/媒体） |
| move_slide | slide, to | 移到第 to 位 |

**定位优先级**：`ph_idx`（占位符 idx）> `name`（shape 名，见 inspect）> `shape`（slide.shapes 序号，0 起）。文本 op 缺定位时默认标题占位符。

每个 op 可附 `evidence: [{"ref":"Fig.2","locator":"§3.1 p.5"}]`，供 evidence_map 汇总；结果性主张必须 ≥1 条可回链定位。

## 幂等与留痕（修改记录）

- apply **始终从原始 source_deck 出发**重放同一 plan ⇒ 结果确定、可复跑；改需求=改 plan 重放，旧 plan 即旧版本，天然可回退、可 diff。
- 保存时归一化 zip 时间戳 ⇒ 同一 plan 两次 apply **产物字节级一致**（`dst_sha1` 稳定，可作版本指纹）。
- change_log.json 逐 op 记录 status(applied/skipped/failed)+原因+before/after 文本 sha1 与前 60 字预览，并按 op 追加 `hits/replace_mode`（run/merged/text）、`cells_changed`、`moved_to_notes`、`footer_cloned`、`inserted_at`；另有 `pagenum_sync.updated`、`master_guard`、`dst_sha1`。failed 不中断后续 op。

## 母版/主题保护（防"改一页改坏全稿"）

- 脚本不触碰 slideMasters/slideLayouts/theme；不写字体名、颜色、背景——一律继承母版主题与字号层级；不新建游离文本框（换图/改表格只能作用于已有槽位）。
- 只用已有占位符槽位；槽位不足时选最接近的母版版式 add_slide，并在 uncertainties 说明。
- delete/move 只动 sldIdLst（delete 另按 rId 丢弃 part）。
- apply 保存后对 slideMasters/slideLayouts/theme 与源 deck 逐字节比对（python-pptx 1.0.2 往返字节稳定）：改动/删除=违规须降级 partial；仅新增部件记 added_parts。**此门禁不得放宽或删除**。

## 换图规则（比例与裁切）

- 不改框的 left/top/width/height（版式不动）；只换 `a:blip` 的图像 part 与 `a:srcRect` 裁切。
- 原裁切与新图比例兼容（显示比误差 ≤1%）⇒ 沿用原裁切；否则按框比例**居中裁切**（图更宽裁上下、更高裁左右），使 `显示宽高比 == 新图原生宽高比`，误差 ≤1%。
- 旧图 rel 不再被本页引用时一并丢弃（不留无用媒体）；change_log 记 `crop` 与 `dev`（比例偏差，0=不变形）。audit 会对"替换后仍变形"判 hard fail。

## 表格规则

- `cells` 按 (r,c) 定位（0 起，边界=inspect 的 rows/cols），越界记 failed 并回显 `(r,c) out of range RxC`，不猜。
- 写入时保留该单元格首 run 的字体/字号/加粗，替换掉多余 run 与多余段落；`find/replace` 同样 run 级替换以保留格式。

## 结构与页码联动

- add/delete/move 后，对"整串是页码"的 ≤40 字短文本（`第 N 页 / 共 M 页`、`第 N 页`、`Page N of M`、`共 M 页`）重算为当前页/总页；正文中相似但非整串的数字不动。
- add_slide 会从其它页复制一条同款页脚文本框（仅纯文本页码），再按上面规则重编号；`footer:false` 可关闭。
- 目录页页码为静态文本时不自动改：lint 在 `meta.toc_slide` + 结构变更时提醒，用 set_body 重写目录并在 evidence 里给页码依据。

## 溢出/密度规则

- 单页正文 ≤450 字（中文计），bullets ≤7 条，标题 ≤50 字；超限给 warn 要求压缩。
- 行数估算：中文全宽 1.0、西文 0.55 字宽 × 字号（标题 30pt/正文 18pt 缺省，层级每级缩进 7%）÷盒宽；行高 1.25；超过盒高即 warn"可能溢出"。
- `set_body fit:"notes"`：估算溢出时从末尾把要点移入该页备注（加"（页内放不下，转讲稿）"标记并留痕 `moved_to_notes`），不缩母版字号。
- `audit` 用成稿实际字号重算每页 need/box，`ratio>1` 列入 overflow；配合渲染 PNG 目检。

## 失败分档

- lint/check 的 **fail**（op_id 重复、未知 op、编辑后页数超 max_slides、set_image 缺图/缺定位、set_table 缺 cells/find）必须修 plan 后重跑。
- audit 的 **hard_fails**（页码未联动、换图后变形、渲染页数≠幻灯片数、PNG 空）必须修或如实降级为 partial。
- 其余 warn（密度、溢出风险、证据不规范、字体缺失）记录取舍理由。
