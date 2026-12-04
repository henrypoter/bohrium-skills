# 同输入同权限增益评分协议（Nanopublication 断言抽取）

本协议只定义如何计算，不提供正式白板或预制结果。平台未提供双方实测输出时，
`gain.status=baseline_not_provided`，提升未知；严禁自造提升分。

## 公平性硬门槛

基础 Agent 不加载本 Skill；Skill Agent 加载同一提交版本。两侧必须具有相同：
- 输入文件及 SHA256、任务说明和原始论文材料；
- 模型与解码设置、工具/网络/文件权限；
- 请求数与 900 秒等预算、重复次数；
- 盲评规则与金标准版本。不得让 Skill 侧先看基础侧答案。

`gain` 子命令对 `run.input_sha256 / permissions / model / budget_seconds` 四项逐一比对，
任一不一致即硬失败，不计算不公平提升。

## 评分口径

1. 运行前固定 gold 断言集。`total_assertions` 为应评断言数；`correct_assertions` 要求
   断言忠实原文、粒度合规（单句可判真假）、主体/谓词/客体/极性正确、证据逐字且定位正确、
   来源元数据真实齐全——五项全对才算 1 条。
2. `unsupported_assertions`（无逐字证据支撑或引文编造的断言数）独立计，不因其他断言正确而抵消。
3. `manual_fixes` 是为达到交付要求人工修改的断言/证据/来源字段条数，按同一清单计。
4. `runtime_seconds` 含阅读、拆解、绑定、复核与导出，不含平台另行暂停的服务故障。
5. 主指标 `assertion_accuracy = correct_assertions/total_assertions`；报告绝对差值，
   不把比例差写成"提升率"。

## 两侧指标 JSON

```json
{
  "run": {"input_sha256": "<64 hex>", "permissions": "<同一权限描述>",
          "model": "<同一模型/配置>", "budget_seconds": 900},
  "correct_assertions": 0,
  "total_assertions": 1,
  "unsupported_assertions": 0,
  "manual_fixes": 0,
  "runtime_seconds": 1
}
```

数值范围机检：`total>=1`、`0<=correct<=total`、`0<=unsupported<=total`、`manual_fixes>=0`、
`runtime>0`；越界即"非法"硬失败。`gain` 输出 `delta.assertion_accuracy` 真值差与
unsupported/manual_fixes/runtime 差。基线为平台结果，不是参赛者答案。
