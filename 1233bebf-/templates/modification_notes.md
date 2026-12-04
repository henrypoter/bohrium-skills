# 修改说明（modification notes）模板

> 每条修正一段。`evidence_quote` 必须**逐字**摘自输入关系清单/说明原文（audit 会逐字回查），不得改写、不得编造。

## 案例
- case_id: `<与 case.json 一致>`
- 原图: `<input_figure 路径>`，目标版面: `<portrait/landscape WxH>`

## 修正 1
- edge_id: `R4`
- 类型: 箭头方向画反
- 原状: N2 → N5（实线箭头）
- 现状: N5 → N2（T 形抑制符，抑制语义）
- evidence_quote: "R4 箭头被画反"
- 复核: `check` 通过；`verify` 端点/标记核对通过

## 修正 2
- edge_id: `R2`
- 类型: 连线连错对象
- 原状: N2 → N4
- 现状: N2 → N3
- evidence_quote: "R2 的连线终点错误地连到了细胞凋亡节点"
- 复核: `check` 通过

## 版面重排
- 原横版 1200x800 → 竖版 900x1200；主轴改纵向，层间距 ≥ 节点高 1.5 倍；旁支 R4 走左侧通道（waypoints）。
- 完整性声明：节点 5/5、标签逐字保留、关系 4/4，未删除任何节点/标签/关系。
- 版面机检（照抄 verify metrics）：node_overlaps=0, edge_crossings=0, label_occlusions=0, out_of_bounds=0, orientation=portrait。

## 残留不确定
- `<位图产物无法从像素复核的项，若无写「无」>`
