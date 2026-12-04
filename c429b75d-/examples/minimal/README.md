# 最小示例

一条命令跑通"合成样例 → 全管线 → 四道机检 → audit"闭环：

```bash
sh examples/minimal/run_demo.sh [工作目录]   # 默认 /tmp/digitize-demo
```

流程：`mksample --case linear` 现场生成 640×480 双系列折线图 `sample.png` + `meta.json` + 真值 `ground_truth.json`（提交包只收文本文件，图片不随包携带）→ `run` 产出 `data.csv`（两系列各 500+ 点）/ `figure.svg` / `result.json` → `check-csv`、`check-svg`、`check-fidelity`、`audit` 全部通过即打印 `demo OK`。

更多轴型：`python3 scripts/digitize.py mksample <目录> --case log|ratio|bar` 分别生成对数纵轴、按坐标框高度比例纵轴、竖棒图样例。
