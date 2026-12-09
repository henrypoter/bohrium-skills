# minimal — 最小 5 步跑通

在 `dsh-paper-reader/` 目录下执行（引擎纯标准库，无需安装任何依赖）：

```bash
R=skills/paper-reader/scripts/readkit.py

# 1. 自检：4 项冒烟必须全过
python3 $R selftest                                   # 期望 exit 0，"selftest 4/4 passed"

# 2. 解析核对：解析结果 vs 原文（干净样例）
python3 $R parse --extract samples/extract_ok.json --source samples/src.txt
                                                      # 期望 exit 0，violations 空

# 3. 公式核对：编号连续 + 变量有定义 + --numeric 代入验算
python3 $R formula --formulas samples/formulas_ok.json --source samples/src.txt --numeric
                                                      # 期望 exit 0，a*x+b=15*4+5=65 验算通过

# 4. 翻译保真：数字/单位/编号/否定/限定逐句核对
python3 $R translate --source samples/en.txt --translation samples/zh_ok.txt
                                                      # 期望 exit 0，8/8 句对齐

# 5. 交付总闸：五要点 + 产物哈希
python3 $R audit --result samples/result.json         # 期望 exit 0，5 个产物哈希一致
```

5 步全部 exit 0 即跑通。想看拦截效果，把第 2–4 步的输入换成不带 `_ok`
的变异版（`extract.json` / `formulas.json` / `zh_bad.txt`），应得 exit 1 且
`violations` 中命中对照表（见 README.md）列出的拦截码。
