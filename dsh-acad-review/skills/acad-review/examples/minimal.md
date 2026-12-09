# minimal — 最小 5 步跑通

在产品根目录（`dsh-acad-review/`）下执行，`$RK=python3 skills/acad-review/scripts/revkit.py`。
每步 stdout 恒为单个 JSON 信封：exit 0=pass / 1=违例命中 / 2=用法或环境错误。

```bash
# 1) 引擎自检：4 项冒烟须全过
$RK selftest
#    → exit 0，"selftest 4/4 passed"

# 2) 引用核验：本样例故意埋了 C2「导致 vs 相关」，演示拦截
$RK verify --claims samples/claims.json --manuscript samples/ms.txt --sources samples/src
#    → exit 1（预期内）：violations[0].code = OVERCLAIM，target = C2

# 3) 方法学预检：设计/变量/检验 三段审查
$RK preflight --manuscript samples/ms.txt --manifest samples/manifest.json
#    → exit 0：0 违例

# 4) 数值一致性：正文 vs 表格 vs 摘要
$RK statcheck --manuscript samples/ms.txt --tables samples/tables.json
#    → exit 0：mean=12.5 / SD=2.1 与表1一致，n=120 各节一致

# 5) 论证逻辑：启发式候选，须人工研判定夺
$RK logic --manuscript samples/ms.txt
#    → exit 1（预期内）：CORRELATION_AS_CAUSATION@line 31、
#      OVERGENERALIZATION@line 32、LOGIC_LEAP@line 34
```

判读要点：
- exit 1 不等于“工具坏了”——`violations[]` 是带 locator 的证据清单；
- 逻辑类命中是**候选**，按 `next_actions` 回到行号人工研判；
- exit 2 时按信封 `metrics.error.code` 修输入（缺文件/坏 JSON/编码），再重跑。
