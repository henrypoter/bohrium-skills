#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gain_report.py — 使用增益对照计算器（仅标准库）。
同一 case_id、同权限同预算下，基础 Agent 与 Skill Agent 的质量/效率指标对照，
delta 由本脚本算出，禁止手填自述。

  python3 gain_report.py --baseline base.json --skill skill.json --out gain.json

base.json / skill.json 结构（两侧字段名必须一致）：
  {"case_id": "...", "agent": "baseline|skill",
   "metrics": {"answers_with_evidence": 8, "quotes_verbatim_verified": 8,
               "closure_stages": 7, "model_requests": 9, "wall_time_s": 412}}
约定：带 _s/_requests 后缀及名字含 time/request 的指标"越小越好"，其余"越大越好"。
exit 0 = 对照合法（同输入已校验）；exit 2 = 字段缺失/两侧 case_id 或指标集不一致。
"""
import json, sys

LOWER_BETTER_HINTS = ("_s", "_requests", "_time", "time", "request", "error", "missing")


def _lower_better(name):
    n = str(name).lower()
    return any(h in n for h in LOWER_BETTER_HINTS)


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def main():
    a = sys.argv[1:]

    def opt(flag, default=None):
        return a[a.index(flag) + 1] if flag in a else default

    bp, sp = opt("--baseline"), opt("--skill")
    out = opt("--out", "gain.json")
    if not bp or not sp:
        print(__doc__)
        sys.exit(2)
    base, skill = load(bp), load(sp)
    problems = []
    if base.get("case_id") != skill.get("case_id"):
        problems.append("case_id 不一致（%r vs %r）：不是同输入对照，增益无效"
                        % (base.get("case_id"), skill.get("case_id")))
    bm, sm = base.get("metrics") or {}, skill.get("metrics") or {}
    if not bm:
        problems.append("baseline.metrics 为空")
    if not sm:
        problems.append("skill.metrics 为空")
    if set(bm) != set(sm):
        problems.append("两侧指标集不一致：baseline 独有 %s，skill 独有 %s（同权限同口径要求指标对齐）"
                        % (sorted(set(bm) - set(sm)), sorted(set(sm) - set(bm))))
    rows, q_up, q_dn, e_up = [], 0, 0, 0
    for k in sorted(set(bm) & set(sm)):
        bv, sv = bm[k], sm[k]
        row = {"metric": k, "baseline": bv, "skill": sv, "direction": "lower_better" if _lower_better(k) else "higher_better"}
        if isinstance(bv, (int, float)) and isinstance(sv, (int, float)):
            row["delta"] = sv - bv
            better = (sv < bv) if _lower_better(k) else (sv > bv)
            row["improved"] = bool(better)
            if _lower_better(k):
                e_up += bool(better)
            else:
                q_up += bool(better)
                q_dn += bool(sv < bv)
        rows.append(row)
    verdict = ("质量与效率均有提升" if q_up and e_up and not q_dn else
               "质量提升" if q_up and not q_dn else
               "效率提升" if e_up and not q_up else
               "质量回退" if q_dn else "无显著差异")
    res = {"ok": not problems, "case_id": base.get("case_id"),
           "same_input_verified": base.get("case_id") == skill.get("case_id"),
           "quality_improved_metrics": q_up, "quality_regressed_metrics": q_dn,
           "efficiency_improved_metrics": e_up, "verdict": verdict,
           "rows": rows, "problems": problems,
           "note": "delta 由本脚本从两侧实测指标计算；手填 gain 自述无效。越小越好指标按名字启发式识别。"}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if problems:
        sys.exit(2)


if __name__ == "__main__":
    main()
