#!/usr/bin/env python3
"""科研数据分析工具：数据画像(缺失/重复/异常值/单位不一致) + 聚合结果独立复算 + 交付校验。纯标准库。

  profile <data.csv>                    行列/类型/缺失/重复行/异常值/量级不一致
  recheck <result.json> --csv data.csv  用原始数据重算 result.json 里的聚合值，不一致即报错
  schema  <result.json>                 交付契约校验
  verify  <result.json>                 逐字引文回原文：quotes[]/evidence 的 file+quote 须逐字命中源文件
  gain    <result.json> --baseline B    同输入(哈希)同机检标准下对两侧原始输出算命中分
"""
import csv, json, math, os, sys

def _read(path):
    for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
        try:
            with open(path, encoding=enc, newline="") as fh:
                rows = list(csv.DictReader(fh))
            return rows, enc, None
        except UnicodeDecodeError:
            continue
        except Exception as e:
            return [], None, str(e)
    return [], None, "无法解码"

def _num(s):
    try:
        v = float(str(s).strip().replace(",", ""))
        return v if math.isfinite(v) else None
    except Exception:
        return None

def cmd_profile(path):
    rows, enc, err = _read(path)
    if err:
        print(json.dumps({"ok": False, "error": err}, ensure_ascii=False)); return 1
    if not rows:
        print(json.dumps({"ok": False, "error": "空表"}, ensure_ascii=False)); return 1
    cols = list(rows[0].keys())
    prof = []
    for c in cols:
        vals = [r.get(c, "") for r in rows]
        nonempty = [v for v in vals if str(v).strip() != ""]
        nums = [_num(v) for v in nonempty]
        numeric = [n for n in nums if n is not None]
        is_num = len(nonempty) > 0 and len(numeric) == len(nonempty)
        item = {"column": c, "missing": len(vals) - len(nonempty),
                "missing_pct": round(100.0 * (len(vals) - len(nonempty)) / len(vals), 2),
                "n_unique": len(set(nonempty)), "numeric": is_num}
        if is_num and numeric:
            item["min"] = min(numeric); item["max"] = max(numeric)
            s = sorted(numeric)
            def q(p):
                k = (len(s) - 1) * p; f = int(k); c2 = min(f + 1, len(s) - 1)
                return s[f] + (s[c2] - s[f]) * (k - f)
            q1, q3 = q(0.25), q(0.75); iqr = q3 - q1
            lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            out = [x for x in numeric if x < lo or x > hi]
            item["outliers_iqr"] = len(out)
            if out:
                item["outlier_examples"] = out[:5]
            if item["min"] != 0 and abs(item["max"] / item["min"]) >= 1000:
                item["scale_warning"] = "同列量级跨 >=3 个数量级，疑单位不一致"
        elif nonempty and len(numeric) != len(nonempty):
            item["dirty_numeric_count"] = len(nonempty) - len(numeric)
        prof.append(item)
    dup = len(rows) - len({tuple(sorted((k, str(v)) for k, v in r.items())) for r in rows})
    print(json.dumps({"ok": True, "encoding": enc, "rows": len(rows), "cols": len(cols),
                      "duplicate_rows": dup, "columns": prof}, ensure_ascii=False))
    return 0

def cmd_recheck(path, csv_path):
    d = json.load(open(path, encoding="utf-8"))
    rows, enc, err = _read(csv_path)
    if err:
        print(json.dumps({"ok": False, "error": err}, ensure_ascii=False)); return 1
    bad, checked = [], 0
    for ag in d.get("aggregates", []):
        col, op, claimed = ag.get("column"), (ag.get("op") or "").lower(), ag.get("value")
        vals = [_num(r.get(col)) for r in rows]
        nums = [v for v in vals if v is not None]
        gb = ag.get("group_by")
        if gb:
            groups = {}
            for r in rows:
                v = _num(r.get(col))
                if v is None:
                    continue
                groups.setdefault(r.get(gb), []).append(v)
            for g, vs in groups.items():
                v = {"sum": sum(vs), "count": len(vs), "mean": sum(vs) / len(vs),
                     "min": min(vs), "max": max(vs)}.get(op)
                want = (claimed or {}).get(g) if isinstance(claimed, dict) else None
                checked += 1
                if v is not None and want is not None and abs(v - float(want)) > max(1e-3, abs(v) * 1e-3):
                    bad.append({"column": col, "op": op, "group": g, "recomputed": round(v, 6), "reported": want})
            continue
        calc = {"sum": sum(nums), "count": len(nums), "mean": (sum(nums) / len(nums)) if nums else None,
                "min": min(nums) if nums else None, "max": max(nums) if nums else None}.get(op)
        checked += 1
        try:
            rep = float(claimed)
        except Exception:
            bad.append({"column": col, "op": op, "error": "reported value 非数值", "reported": claimed}); continue
        if calc is None:
            bad.append({"column": col, "op": op, "error": "不支持的 op", "op_given": op}); continue
        if abs(calc - rep) > max(1e-3, abs(calc) * 1e-3):
            bad.append({"column": col, "op": op, "recomputed": round(calc, 6), "reported": rep,
                        "rel_diff": round(abs(calc - rep) / (abs(calc) or 1), 6)})
    print(json.dumps({"ok": not bad, "checked": checked, "mismatches": bad}, ensure_ascii=False))
    return 0 if not bad else 1

def cmd_schema(path):
    d = json.load(open(path, encoding="utf-8"))
    if not isinstance(d, dict):
        print(json.dumps({"ok": False, "errors": ["顶层必须是对象"]}, ensure_ascii=False)); return 1
    errs = []
    for k in ("case_id", "status", "questions", "aggregates", "data_dictionary", "lineage",
              "gain", "unchecked", "sources", "uncertainty", "change_log"):
        if k not in d:
            errs.append("缺顶层字段 %s" % k)
    if d.get("status") not in {"pass", "issues", "partial", "failed"}:
        errs.append("status 非法")
    for i, q in enumerate(d.get("questions", [])):
        if not q.get("id") or not q.get("answer"):
            errs.append("questions[%d] 缺 id/answer" % i)
        if not q.get("evidence"):
            errs.append("questions[%d] 缺 evidence(结论须可回指)" % i)
    for i, ag in enumerate(d.get("aggregates", [])):
        for k in ("column", "op", "value"):
            if k not in ag:
                errs.append("aggregates[%d] 缺 %s" % (i, k))
    if not d.get("lineage"):
        errs.append("lineage 为空(须记录数据快照版本/表/筛选条件)")
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False)); return 1
    print(json.dumps({"ok": True, "questions": len(d.get("questions", [])),
                      "aggregates": len(d.get("aggregates", []))}, ensure_ascii=False))
    return 0

def _resolve(base, p):
    return p if os.path.isabs(p) else os.path.join(base, p)

def cmd_verify(path):
    """逐字引文回原文：result.json 的 quotes[] 及 questions[].evidence 中
    {"file","quote"} 对象，quote 必须非空且逐字出现在源文件中。"""
    d = json.load(open(path, encoding="utf-8"))
    base = os.path.dirname(os.path.abspath(path))
    errs, checked = [], 0
    items = [("quotes[%d]" % i, q) for i, q in enumerate(d.get("quotes") or [])]
    for qi, q in enumerate(d.get("questions", [])):
        for e in q.get("evidence", []):
            if isinstance(e, dict):
                items.append(("questions[%d].evidence" % qi, e))
    for tag, item in items:
        file_, quote = (item or {}).get("file"), (item or {}).get("quote")
        if not file_ or not isinstance(quote, str) or not quote.strip():
            errs.append({"code": "QUOTE_EMPTY", "at": tag, "item": item}); continue
        target = _resolve(base, file_)
        if not os.path.isfile(target):
            errs.append({"code": "SOURCE_FILE_MISSING", "at": tag, "file": file_}); continue
        with open(target, encoding="utf-8", errors="replace") as fh:
            content = fh.read()
        checked += 1
        if quote not in content:
            errs.append({"code": "QUOTE_NOT_FOUND", "at": tag, "file": file_, "quote": quote[:80]})
    print(json.dumps({"ok": not errs, "checked": checked, "errors": errs}, ensure_ascii=False))
    return 0 if not errs else 1

GAIN_COMMAND = "python3 scripts/data_tool.py gain <result.json> --baseline <baseline_result.json>"
_PARAMETRIC = {"welch_t", "paired_t", "one_sample_t", "one_way_anova", "kruskal_wallis"}

def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)

def _gain_criteria(d):
    """同一份机检标准同时打到两侧输出上；只统计字段证据命中数，不自评文字质量。"""
    stats = d.get("statistics") or []
    quality = d.get("quality") or {}
    run = d.get("run") or {}
    dd = d.get("data_dictionary") or {}
    tests = [(s.get("test") or {}) for s in stats]
    effects = [(s.get("effect") or {}) for s in stats]
    conclusions = [(s.get("conclusion") or {}) for s in stats]
    return {
        "statistics_present": bool(stats),
        "effect_with_ci": bool(stats) and all(
            _finite(e.get("value")) and isinstance(e.get("ci"), list) and len(e["ci"]) == 2
            and all(_finite(x) for x in e["ci"])
            and min(e["ci"]) - 1e-12 <= e["value"] <= max(e["ci"]) + 1e-12 for e in effects),
        "df_recorded_for_parametric": bool(stats) and all(
            t.get("df") is not None for t in tests if t.get("name") in _PARAMETRIC),
        "conclusion_bound_to_effect": bool(stats) and all(
            c.get("effect_value") == e.get("value") and c.get("effect_ci") == e.get("ci")
            for c, e in zip(conclusions, effects)),
        "questions_have_evidence": bool(d.get("questions")) and all(
            q.get("evidence") for q in d.get("questions", [])),
        "missing_reported": bool(quality.get("missing_by_group") is not None
                                 or quality.get("missing_by_field") is not None),
        "duplicates_reported": "duplicate_rows" in quality or "duplicates" in quality,
        "outliers_reported": "iqr_outliers_by_group" in quality or "outliers" in quality,
        "unit_declared": any(isinstance(v, dict) and v.get("unit") for v in dd.values())
                         or any((s.get("estimate") or {}).get("unit") for s in stats),
        "run_versions_recorded": all(run.get(k) not in (None, "")
                                     for k in ("tool_version", "python_version", "started_at", "random_seed")),
        "input_hashes_recorded": bool((d.get("lineage") or {}).get("inputs")) and all(
            i.get("sha256") for i in (d.get("lineage") or {}).get("inputs", [])),
    }

def cmd_gain(path, baseline_path):
    """同输入（输入哈希一致）同机检标准下，对加载/不加载两侧原始输出算命中分。"""
    d = json.load(open(path, encoding="utf-8"))
    b = json.load(open(baseline_path, encoding="utf-8"))
    def hashes(x):
        return {i.get("sha256") for i in (x.get("lineage") or {}).get("inputs", []) if i.get("sha256")}
    hs, hb = hashes(d), hashes(b)
    if not hs or not hb:
        print(json.dumps({"ok": False, "error_code": "GAIN_INPUT_UNVERIFIABLE",
                          "error": "至少一侧缺 lineage.inputs[].sha256，无法证明同输入，不比较"},
                         ensure_ascii=False)); return 1
    if hs != hb:
        print(json.dumps({"ok": False, "error_code": "GAIN_INPUT_MISMATCH",
                          "error": "两侧输入哈希集合不同，不是同一份数据，拒绝比较",
                          "skill_inputs": sorted(hs), "baseline_inputs": sorted(hb)},
                         ensure_ascii=False)); return 1
    cs, cb = _gain_criteria(d), _gain_criteria(b)
    ss, sb = sum(cs.values()), sum(cb.values())
    out = {"ok": True, "same_input_verified": True, "same_permission_assumption":
           "双方在同一运行环境、同一工具权限下执行；权限由平台运行记录佐证",
           "criteria": sorted(cs), "criterion_count": len(cs),
           "skill_score": ss, "baseline_score": sb, "delta": ss - sb,
           "skill_detail": cs, "baseline_detail": cb,
           "command": GAIN_COMMAND,
           "note": "分数只是机检字段标准的命中数；无真实同条件基础 Agent 输出时 gain 应保持 null，不得编造"}
    print(json.dumps(out, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__); sys.exit(2)
    if a[0] == "profile":
        sys.exit(cmd_profile(a[1]))
    if a[0] == "recheck":
        cp = a[a.index("--csv") + 1] if "--csv" in a else None
        if not cp:
            print(json.dumps({"ok": False, "error": "recheck 需要 --csv"}, ensure_ascii=False)); sys.exit(2)
        sys.exit(cmd_recheck(a[1], cp))
    if a[0] == "schema":
        sys.exit(cmd_schema(a[1]))
    if a[0] == "verify":
        sys.exit(cmd_verify(a[1]))
    if a[0] == "gain":
        bp = a[a.index("--baseline") + 1] if "--baseline" in a else None
        if not bp:
            print(json.dumps({"ok": False, "error": "gain 需要 --baseline"}, ensure_ascii=False)); sys.exit(2)
        sys.exit(cmd_gain(a[1], bp))
    print(__doc__); sys.exit(2)
