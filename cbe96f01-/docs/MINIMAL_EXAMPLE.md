# 最小调用示例（合成演示，非正式案例结果）

> 本示例仅为说明接口与完整使用流程；输入为合成文本，输出为**示意输出**，不是组织方固定案例的运行结果，不得当作预填答案。

## 输入

- 稿件 `bench/fixtures/sample_paper.txt`（合成论文文本，`\f` 分页）。
- 来源快照 `bench/fixtures/source_R1.txt` 与清单 `bench/fixtures/source-files.json`。
- 论断账本（自己按实际阅读填写，这里用合成值演示）：

```json
{"claims":[{"id":"C1","source_id":"R1",
  "claim_quote":"稿件中的连续逐字论断","source_quote":"来源中的连续逐字证据",
  "support":"none","support_rationale":"来源样本量/强度不支持稿件转述"}]}
```

## 调用

```bash
# 1. 双侧定位：稿件与来源各落到页/段，输出 quote 与全文哈希锚点
python3 scripts/review_tool.py locate claims.json --manuscript bench/fixtures/sample_paper.txt --sources bench/fixtures/source-files.json
# 2. 语义支持标签保守预警（方向/范围/因果/样本量错标）
python3 scripts/review_tool.py align claims.json
# 3. 版本/撤稿/权限核验（registry 为带来的离线快照）
python3 scripts/review_tool.py provenance source-metadata.json --registry bench/fixtures/registry.json
# 4. 数值交叉一致性 + 规范声明 + 论证链候选
python3 scripts/review_tool.py stats checks.json --manuscript bench/fixtures/sample_paper.txt
python3 scripts/review_tool.py compliance bench/fixtures/sample_paper.txt --require require.json
python3 scripts/review_tool.py logic bench/fixtures/sample_paper.txt
# 5. 覆盖闸与交付总闸
python3 scripts/review_tool.py coverage result.json
python3 scripts/review_tool.py gate result.json
# 6. 有平台白板后：同输入增益真算并复核
python3 scripts/review_tool.py gain --baseline baseline.json --skill result.json --verify result.json
```

## 示意输出（示例，非正式结果）

```json
{"ok": true, "complete": true, "tool_version": "3.1.0",
 "claims": [{"id": "C1", "source_id": "R1",
   "claim_anchor": {"page": 1, "paragraph": 5, "occurrence": 1, "quote_sha256": "…64位哈希…", "source_sha256": "…稿件全文哈希…"},
   "source_anchor": {"page": 1, "paragraph": 1, "occurrence": 1, "quote_sha256": "…64位哈希…", "source_sha256": "…来源全文哈希…"}}],
 "errors": [], "status": "verified"}
```

退出码：0=通过，1=核验失败（输出具体错误/候选），2=调用或读取错误（输出 JSON error，不抛栈）。

## 完整 result.json 示例

`bench/fixtures/good_result.json` 是一份通过 `gate` 的完整合成结果骨架，可复制后把占位值替换为实际运行产物。全部命令的正向与变异行为见 `python3 bench/bench_run.py`。
