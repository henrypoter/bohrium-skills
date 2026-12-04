#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""exception_check.py — 异常处置表机检（仅标准库）。
题面『可靠体验-异常处理』点名 6 类失败情形：仓库不可访问、依赖冲突、算力不足、
数据需申请、评价脚本缺失、结果对不上。本脚本逐条校验处置表是否覆盖，
且每条必须有『识别信号』+『具体动作』+『登记位置』，防止笼统写"注意"。

  python3 exception_check.py --table exceptions.json --out exceptions_out.json

exceptions.json:
  {"exceptions":[{"type":"仓库不可访问","signal":"git clone 返回 404/超时","action":"...","register":"missing_materials"}]}
exit 0 = 6 类全覆盖且每条三要素齐；exit 2 = 有缺项。
"""
import json, sys

REQUIRED = ("仓库不可访问", "依赖冲突", "算力不足", "数据需申请", "评价脚本缺失", "结果对不上")
REQUIRED_KEYS = ("signal", "action", "register")


def main():
    a = sys.argv[1:]
    tp = a[a.index("--table") + 1] if "--table" in a else "exceptions.json"
    out = a[a.index("--out") + 1] if "--out" in a else "exceptions_out.json"
    with open(tp, encoding="utf-8") as f:
        d = json.load(f)
    rows = d.get("exceptions", [])
    problems, seen = [], []
    for i, r in enumerate(rows):
        t = str(r.get("type", "")).strip()
        if not t:
            problems.append("条目%d 缺 type" % i)
            continue
        seen.append(t)
        hit = [q for q in REQUIRED if q in t or t in q]
        if not hit:
            problems.append("条目%d type=%r 不在题面点名 6 类内（可另加，但 6 类本体必须各有条目）" % (i, t))
        for k in REQUIRED_KEYS:
            if len(str(r.get(k, "")).strip()) < 4:
                problems.append("条目%d(%s) 缺 %s（识别信号/具体动作/登记位置三要素必须齐）" % (i, t, k))
    covered = {q: any(q in t or t in q for t in seen) for q in REQUIRED}
    for q in REQUIRED:
        if not covered[q]:
            problems.append("题面点名失败情形 %r 未覆盖" % q)
    res = {"ok": not problems, "total": len(rows), "coverage": covered, "problems": problems,
           "note": "6 类点名情形 × 三要素（signal/action/register）逐条校验；register 指向 result.json 的登记字段"}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False))
    if problems:
        sys.exit(2)


if __name__ == "__main__":
    main()
