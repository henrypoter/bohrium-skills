# minimal — 最小 5 步跑通（论文转 PPT 核对）

在产品根目录 `dsh-slide-maker/` 下执行，复用仓库内脱敏样例，5 步覆盖
"自检 → 结构 → 证据 → 版面 → 交付闸"。每步 stdout 恒为单个 JSON 信封，
退出码 0=通过 / 1=违例 / 2=用法错误。

```bash
DK=skills/slide-maker/scripts/deckkit.py

# 1. 引擎自检（4 项冒烟，须全过）
python3 $DK selftest                                   # → exit 0, "selftest 4/4 passed"

# 2. 叙事骨架 + 密度（角色齐不齐、单页塞没塞爆）
python3 $DK storyline --deck samples/deck_ok.json --paper samples/paper.txt \
    --out /tmp/storyline_report.json                 # → exit 0
python3 $DK density --deck samples/deck_ok.json \
    --out /tmp/density_report.json                   # → exit 0

# 3. 证据保留（图表引用逐字回查论文，防张冠李戴）
python3 $DK figref --deck samples/deck_ok.json --paper samples/paper.txt \
    --out /tmp/figref_report.json                    # → exit 0（refs_checked=4）

# 4. 模板与版面一致性（版式/字号阶梯/页码/宽高比）
python3 $DK template --deck samples/deck_ok.json --theme samples/theme.json \
    --out /tmp/template_report.json                  # → exit 0
python3 $DK batch --deck samples/deck_ok.json \
    --out /tmp/batch_report.json                     # → exit 0（页码 1-8 连续）
python3 $DK figfit --deck samples/deck_ok.json \
    --out /tmp/figfit_report.json                    # → exit 0（Fig. 1/2 等比锁定）

# 5. 交付闸 + 增益（五要点 evidence、产物哈希、同输入对账）
python3 $DK audit --result samples/result.json       # → exit 0（5 产物哈希全对）
python3 $DK gain --baseline samples/baseline.json --skill samples/result.json
#   → exit 0，delta: violations_total = -7
```

反向体验（必命中）：把第 2–4 步的 `deck_ok.json` 换成 `samples/deck_bad.json`，
每条命令应 exit 1 且信封 `violations[].code` 含
ROLE_MISSING / DENSITY_OVERLOAD / REF_NOT_IN_PAPER / NOTES_DUPLICATE_SLIDE /
LAYOUT_UNKNOWN / PAGE_NUMBER_GAP / ASPECT_DISTORTED 等对应拦截码
（完整对照见 `examples/README.md` §2）。

读信封三件套：`violations` 是证据（逐条带 slide id），`unchecked` 是诚实空白
（配色/页脚等启发式项，人工目检销项），`next_actions` 是接管指引。
退出码 2 时按信封 `metrics.error` 补齐输入重跑，不要编造通过。
