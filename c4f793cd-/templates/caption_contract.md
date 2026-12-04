# design.json 字段与 caption 必备句契约（v1.0.0）

均为**可编辑模板/合成示例**，不是组织方正式案例答案。实际 `groups/paired/scale/error_bar` 只能来自平台提供的 design.json。

## 1. design.json 字段

| 字段 | 必填 | 取值 | 越界时 |
|-|-|-|-|
| columns.group / individual / value | 是 | raw.csv 表头名 | 缺列 → `COLUMN_MISSING` |
| columns.replicate | 否 | 表头名；省略则每行一次重复 | 同上 |
| groups | 是 | 非空字符串数组（x 轴顺序） | raw 出现未声明组 → `DESIGN_INVALID` |
| paired | 否（默认 false） | true/false | true 且 <2 组 → `DESIGN_INVALID` |
| scale | 否（默认 linear） | `linear` / `log10` | 其他 → `DESIGN_INVALID` |
| error_bar | 否（默认 SD） | `SD` / `SEM` / `CI95` | 其他 → `DESIGN_INVALID` |
| replicate_aggregation | 否（默认 mean） | `mean` | 其他 → `DESIGN_INVALID` |
| title / value_label | 否 | 英文标题 / y 轴标签 | — |

## 2. raw.csv 约定

长表，每行一次技术重复测量；表头含 design 点名列；UTF-8；字段数必须与表头一致（否则 `FILE_CORRUPT`）。缺失/坏数值留空会被记录剔除，不要填 0。

## 3. caption.txt 必备句（verify 逐字核对，润色时不得改动）

由 `stats_core.caption_lines` 生成，顺序固定：

1. `<title>. <value_label> by <group列名>.`
2. `Points show individual biological samples (technical replicates averaged per individual); n = <n> (<组名>), ...`
3. 线性：`Center lines show the arithmetic mean and error bars show ±1 SD|±1 SEM|95% confidence intervals (linear scale).`
   对数：`Center lines show the geometric mean (log10 analysis scale, back-transformed to original units) and error bars show ... computed on the log10 scale.`
4. 配对：`Paired design: gray lines connect measurements from the same individual across conditions; individuals missing any condition were excluded entirely (<k> excluded).`
5. `Excluded: <a> invalid cells, <b> non-positive values under log10 scale, <c> individuals with incomplete pairing.`
6. 若有 n=1 组：`Note: ... error bar not estimable ...`
