# 修订说明（v3 → v4；file_tool 2.1.0）

本轮在不推翻 v3 的前提下只增补与修正：v3 全部 29 项机检原样保留，新增 28 项，bench 57/57 全绿。

## 实际效果（40）：三条判对标准进一步机检化

- **来源定位可回链**：`verify` 新增 `--source-root`，把 manifest 每行 `source_locator` 解析为源批次根内相对路径，逐行核对源文件存在性并与入库哈希比对；定位符越界、文件缺失、内容不符分别报 `source_locator_not_resolvable / missing_file / content_mismatch`，禁止虚构来源。
- **重复与版本双向核验**：新增 `duplicate_of` 机检——指向不同内容报 `duplicate_of_content_differs`、悬空引用报 `duplicate_of_not_in_manifest`、自引用报环；与 v3 的 `supersedes_identical_content` 互补，堵住“内容不同却记重复”的另一条伪造路径。
- **落库动作本身可机检**：新增 `ingest`，按计划批量复制并逐条核验复制后哈希；`extract` 展开压缩包前先 CRC 全检；两条链路均产出带时间戳的操作日志，直接并入 result.json 的 `operations`。

## 使用增益（25）：gain 从字段变成可执行对照

- 新增 `gain --baseline base.json --skill skill.json`：只接受 `case_id` 与 `run.input_inventory_sha256` 都一致的两侧结果，填充率、缺必填行数、未恢复异常数、可省人工修改条目全部由双方 manifest 实算，不接受自报数字；不同 case 或不同输入批次直接非零退出。
- `schema` 同步加闸：gain 填了数值就必须双侧齐全、带 `computed_with` 计算命令、`input_inventory_sha256` 等于 `run` 的输入指纹；`status=pass` 但 `unchecked` 非空也判失败。

## 创新增益（15）：新增六个纯标准库命令

1. `ingest`：计划驱动的批量入库——预检不安全路径与重名冲突整批中止，缺件记 `blocked` 其余照做交付 `partial`，临时文件+哈希复核+原子替换，`--resume` 断点续传，空间不足整体拒绝（可用 `FILE_TOOL_MIN_FREE_BYTES` 提高保留量）。
2. `extract`：压缩包安全展开——先 testzip，拒绝路径穿越/软链条目/异内容覆盖，非 UTF-8 中文名从 cp437 尝试还原并记录。
3. `clean`：空目录清理——默认演练只列不删，`--apply` 仅删空目录（子目录删空后父目录同轮级联），文件与软链不动。
4. `index`：由 manifest 实算可检索索引——逐字段填充率、重复组、supersedes 链推导的 current、项目/类型分桶与 `index_sha256`。
5. `search`：索引检索——query/where/sha 前缀三种方式，命中附 `path/sha256/source_locator` 出处，无命中如实 `no_match`。
6. `gain`：同输入同权限对照增益计算器（见上）。

## 可靠体验（10）

异常表新增“压缩包损坏/含穿越条目”“来源定位失效”两行，并把上传中断、重名冲突、空间不足、空目录四条从文字处置升级为具体机检命令（`ingest --resume`、`ingest` 预检中止、空间闸、`clean --apply`）。空间闸在 `ingest` 与 `archive` 双侧前置，失败不留半截批次/半截包。

## 生态贡献（10）

`SKILL.md` 新增第 1b/6/8 节（展开与入库、可检索索引、增益硬约定与计算命令），最小示例更新为九命令全链路；`docs/README.md` 同步全部命令；`templates/directory_spec.md` 归档自检补 ingest/extract/index/gain 条目；bench 夹具 `good_result.json` 与新 gain 契约保持一致。

## Bench 证据与边界

`python3 bench/bench_run.py`：**57/57 PASS**。在 v3 的 29 项基础上新增 28 项：来源回链正向与两种变异、`duplicate_of` 变异、ingest 正向（特殊字符批量入库、断点续传）与四种变异/异常（重名冲突中止、路径穿越、缺件 partial、空间不足）、extract 正向与三种变异（穿越条目、损坏包、异内容覆盖）、clean 演练与 apply、index 正向与缺失字段变异、search 命中/无前缀定位/无命中诚实降级、gain 正向与两种拒绝（不同输入、不同 case）、schema 的 gain 三类变异与 unchecked 非空变异。测试为合成数据，不是正式三案例成绩。

相对基础 Agent 的边界：本 Skill 可稳定验证字节、权限、字段、文本差异、来源回链、入库与归档结构，但不证明科学结论、不自动理解扫描 PDF/图片、不操作私人账户，也不能在缺失来源时推断真实元数据。相对榜首仍需平台固定三案例的目录归位正确率、复杂真实批次字段映射成功率、真实 PDF/大二进制版本处理和基础 Agent 同条件增益证据；本地 bench 不能替代这些平台结果。
