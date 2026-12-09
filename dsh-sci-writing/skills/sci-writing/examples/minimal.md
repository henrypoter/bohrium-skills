# minimal — 最小 5 步跑通

在 `samples/` 目录下执行（`cd ../../../samples` 相对本文件），命令均可复跑；
退出码 0=通过 / 1=命中违例 / 2=用法或环境错误，stdout 恒为单个 JSON 信封。

```bash
cd samples/
W=../skills/sci-writing/scripts/writekit.py
```

## ① selftest：引擎自检（已知值守护）

```bash
python3 $W selftest
```
预期：exit 0，`summary="selftest 4/4 passed"`，violations 为空。

## ② fidelity：改写保真（先跑干净改写）

```bash
python3 $W fidelity --source src.txt --rewrite rw_clean.txt --evidence
```
预期：exit 0，pairs=7，number/negation/strength/entity/cite 全 0 —— 只改善表达不动事实，零误杀。

再看反例（rw.txt 埋了数字漂移/否定丢失/强度升级）：

```bash
python3 $W fidelity --source src.txt --rewrite rw.txt --evidence   # 预期 exit 1
```
预期：exit 1，NUMBER_DRIFT×2 + NEGATION_FLIP×1 + STRENGTH_DRIFT×1。

## ③ claims：数字声明 vs 事实底稿

```bash
python3 $W claims --manuscript ms.txt --facts facts.json
```
预期：exit 0，facts=3，drift=0，ungrounded=0，untraceable=0。
底稿可用 `python3 $W spec --name facts` 打印模板后改造。

## ④ context：AI 特征语境判别

```bash
python3 $W context --manuscript ms.txt --candidates cand.json   # 预期 exit 1（教学反例）
```
预期：exit 1，FUNCTIONAL_MISJUDGED×1 —— cand.json 的 C3 故意把阴性结果句误判为 redundant，引擎拦截；
C1（25℃ 功能句判 functional）与 C2（真冗余句判 redundant）均正确通过。

## ⑤ texlint：LaTeX 静态配对

```bash
python3 $W texlint --source clean.tex    # 预期 exit 0
python3 $W texlint --source main.tex     # 预期 exit 1（教学反例）
```
预期：clean.tex 全过；main.tex 报 ENV_UNBALANCED×2 + MATH_DELIMITER_MISMATCH×1（故意埋点）。

---

后续可按 SKILL.md §3 序列补跑 quote/scope/citeaudit/structure/defense/boundary/texdiag/texenv/terms/audit/gain；
`examples/README.md` 有全部 19 条命令与实测结果对照。
