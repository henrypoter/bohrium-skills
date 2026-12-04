#!/usr/bin/env python3
"""多步骤数据分析闭环工具 v1.0.0（纯标准库，无第三方依赖）。

子命令对应题面五个突破方向与交付机检：
  profile   数据导入画像（方向1：字段/类型/量级/重复/缺失识别）
  align     跨表字段对齐与主键核对（方向1：字段映射、键冲突、类型混淆）
  impact    清洗影响记录（方向2：每条规则的行数与分布影响，杜绝静默丢数据）
  stats     描述统计与组间检验（方向3：前提校验、效应量、多重比较校正）
  chart     图表选型与图元一致性（方向4：图型-数据形态匹配、图值回算、误差表示、截断轴）
  backfill  报告数字回填（方向5：正文数字与统计结果同源、可回算、留版本）
  dbcheck   SQLite 只读查询核对（数据库连接失败/权限/空结果显式区分）
  pipeline  导入→清洗→统计→可视化→报告五段闭环校验（哈希链、行血缘）
  schema    result.json 契约存在性快检
  audit     交付总闸：哈希真实、evidence 定位到句/字段、逐字引文回原文、
            聚合值与 stats 同源复算、状态诚实
  gain      同输入同权限的基础 Agent vs 本 Skill 增益对照
  selftest  内部数值例程已知值自检（t/F 分布尾概率）
所有命令 JSON 输出；正向通过退出码 0，违规/失败退出码 1 并带 error_code。
"""
import csv
import hashlib
import io
import json
import math
import os
import re
import sqlite3
import sys
import unicodedata

VERSION = "1.0.0"
MISSING_DEFAULT = {"", "NA", "N/A", "null", "None", "nan", "NaN"}
TOL_REL = 1e-6
TOL_ABS = 1e-9


def out(obj, rc=0):
    print(json.dumps(obj, ensure_ascii=False))
    sys.exit(rc)


def fail(code, **kw):
    d = {"ok": False, "error_code": code}
    d.update(kw)
    out(d, 1)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run_block():
    import platform
    return {"tool_version": VERSION, "python_version": platform.python_version()}


# ---------------------------------------------------------------- 基础读取

def read_csv(path, encoding=None, missing=None):
    """返回 (header, [(line_no, row_list), ...], meta)；失败直接 fail(error_code)。"""
    if not os.path.exists(path):
        fail("INPUT_NOT_FOUND", path=path, action="确认路径或重新导出，不补造数据")
    if os.path.isdir(path):
        fail("INPUT_INVALID", path=path, reason="path is a directory")
    if not os.access(path, os.R_OK):
        fail("PERMISSION_DENIED", path=path,
             action="记录最小必要权限并申请只读授权，不绕过权限")
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except PermissionError:
        fail("PERMISSION_DENIED", path=path)
    if b"\x00" in raw:
        fail("FILE_CORRUPT", path=path, reason="NUL byte present",
             action="要求重新导出，不修补不覆盖源文件")
    encs = [encoding] if encoding else ["utf-8-sig", "gb18030"]
    text, used, errors = None, None, []
    for enc in encs:
        try:
            text = raw.decode(enc, errors="strict")
            used = enc
            break
        except (UnicodeDecodeError, LookupError) as ex:
            errors.append("%s: %s" % (enc, ex))
    if text is None:
        fail("ENCODING_UNKNOWN", path=path, tried=encs, errors=errors,
             action="要求数据提供方显式声明编码，不以 Latin-1 静默吞乱码")
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error as ex:
        fail("FILE_CORRUPT", path=path, reason=str(ex))
    if not rows or not any(c.strip() for c in rows[0]):
        fail("EMPTY_TABLE", path=path, reason="no header row",
             action="保留文件与导出条件，不补造表头")
    header = rows[0]
    body = []
    for i, r in enumerate(rows[1:], start=2):
        if not r or all(not c.strip() for c in r):
            continue
        if len(r) != len(header):
            fail("FILE_CORRUPT", path=path, reason="field count mismatch",
                 line=i, expected=len(header), got=len(r))
        body.append((i, r))
    if not body:
        fail("EMPTY_TABLE", path=path, reason="0 data rows",
             action="区分真实无记录与导出错误，保留表头与查询条件")
    meta = {"encoding": used, "sha256": hashlib.sha256(raw).hexdigest(),
            "path": os.path.abspath(path)}
    return header, body, meta


def parse_number(s, missing):
    """返回 (value, state)：state ∈ ok|missing|dirty。"""
    t = s.strip()
    if t in missing:
        return None, "missing"
    try:
        return float(t), "ok"
    except ValueError:
        return None, "dirty"


def col_stats(values):
    """values: list[float]。返回描述统计字典。"""
    n = len(values)
    m = sum(values) / n
    if n >= 2:
        var = sum((x - m) ** 2 for x in values) / (n - 1)
        sd = math.sqrt(var)
    else:
        sd = 0.0
    srt = sorted(values)
    med = srt[n // 2] if n % 2 else (srt[n // 2 - 1] + srt[n // 2]) / 2
    m2 = sum((x - m) ** 2 for x in values) / n
    m3 = sum((x - m) ** 3 for x in values) / n
    skew = (m3 / m2 ** 1.5) if m2 > 0 else 0.0
    return {"n": n, "mean": m, "sd": sd, "median": med,
            "min": srt[0], "max": srt[-1], "skew": skew}


def close(a, b, rel=TOL_REL, abs_=TOL_ABS):
    return abs(a - b) <= max(abs_, rel * max(abs(a), abs(b)))


def norm_key(s):
    return unicodedata.normalize("NFKC", s).strip().lower()


# ---------------------------------------------------------------- 数值例程

def _betacf(a, b, x):
    MAXIT, EPS, FPMIN = 300, 3e-14, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < EPS:
            break
    return h


def betai(a, b, x):
    """正则化不完全 Beta 函数 I_x(a,b)。"""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                  + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def t_pvalue_two_sided(t, df):
    return betai(df / 2.0, 0.5, df / (df + t * t))


def f_pvalue(f, df1, df2):
    return betai(df2 / 2.0, df1 / 2.0, df2 / (df2 + df1 * f))


def anova_f(groups):
    """groups: list[list[float]]，返回 (F, df1, df2, ssb, ssw)。"""
    k = len(groups)
    n_total = sum(len(g) for g in groups)
    grand = sum(sum(g) for g in groups) / n_total
    ssb = sum(len(g) * (sum(g) / len(g) - grand) ** 2 for g in groups)
    ssw = sum(sum((x - sum(g) / len(g)) ** 2 for x in g) for g in groups)
    df1, df2 = k - 1, n_total - k
    if ssw == 0.0:
        return None, df1, df2, ssb, ssw
    return (ssb / df1) / (ssw / df2), df1, df2, ssb, ssw


# ---------------------------------------------------------------- profile

def cmd_profile(args):
    path = args[0]
    encoding = None
    if "--encoding" in args:
        encoding = args[args.index("--encoding") + 1]
    missing = set(MISSING_DEFAULT)
    header, body, meta = read_csv(path, encoding, missing)
    seen, dup = set(), 0
    for _, r in body:
        t = tuple(r)
        if t in seen:
            dup += 1
        seen.add(t)
    columns = []
    for j, name in enumerate(header):
        vals = [r[j] for _, r in body]
        states = [parse_number(v, missing)[1] for v in vals]
        nums = [parse_number(v, missing)[0] for v, s in zip(vals, states) if s == "ok"]
        info = {"column": name, "n": len(vals),
                "missing": states.count("missing"),
                "dirty_numeric_count": states.count("dirty"),
                "numeric_count": len(nums)}
        if nums:
            st = col_stats(nums)
            info.update({"mean": st["mean"], "sd": st["sd"],
                         "min": st["min"], "max": st["max"]})
            if st["min"] > 0 and st["max"] / st["min"] > 1e3:
                info["scale_warning"] = "max/min > 1e3，疑似单位或量纲混用"
            q = sorted(nums)
            q1 = q[len(q) // 4]
            q3 = q[(3 * len(q)) // 4]
            iqr = q3 - q1
            lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            info["outliers_iqr"] = sum(1 for x in nums if x < lo or x > hi)
        columns.append(info)
    out({"ok": True, "command": "profile", "rows": len(body),
         "duplicate_rows": dup, "columns": columns,
         "input": meta, "run": run_block()})


# ---------------------------------------------------------------- align（方向1）

def cmd_align(args):
    left, right = args[0], args[1]
    lk = args[args.index("--left-key") + 1]
    rk = args[args.index("--right-key") + 1]
    lh, lb, _ = read_csv(left)
    rh, rb, _ = read_csv(right)
    if lk not in lh:
        fail("COLUMN_MISSING", table=left, column=lk, available=lh,
             action="核对数据字典字段名，不猜测替代列")
    if rk not in rh:
        fail("COLUMN_MISSING", table=right, column=rk, available=rh)
    li, ri = lh.index(lk), rh.index(rk)
    errors = []
    for tag, hdr, body, idx in (("left", lh, lb, li), ("right", rh, rb, ri)):
        seen = {}
        for line, r in body:
            k = norm_key(r[idx])
            if not k:
                errors.append({"code": "KEY_EMPTY", "table": tag, "line": line})
                continue
            if k in seen:
                errors.append({"code": "PRIMARY_KEY_CONFLICT", "table": tag,
                               "normalized_key": k,
                               "lines": [seen[k], line]})
            else:
                seen[k] = line
    lmap = {norm_key(r[li]): (line, r) for line, r in lb if norm_key(r[li])}
    rmap = {norm_key(r[ri]): (line, r) for line, r in rb if norm_key(r[ri])}
    matched = sorted(set(lmap) & set(rmap))
    normalization_map = []
    for k in matched:
        lo, ro = lmap[k][1][li], rmap[k][1][ri]
        if lo != ro:
            normalization_map.append({"normalized": k, "left_original": lo,
                                      "right_original": ro,
                                      "left_line": lmap[k][0],
                                      "right_line": rmap[k][0]})
    common = [c for c in lh if c in rh and c not in (lk, rk)]
    conflicts = []
    for k in matched:
        lline, lrow = lmap[k]
        rline, rrow = rmap[k]
        for c in common:
            lv, rv = lrow[lh.index(c)], rrow[rh.index(c)]
            if lv.strip() != rv.strip():
                conflicts.append({"code": "CROSS_TABLE_VALUE_CONFLICT",
                                  "column": c, "normalized_key": k,
                                  "left": {"line": lline, "value": lv},
                                  "right": {"line": rline, "value": rv}})
    # 字段映射：归一名匹配 + 类型混淆提示
    mapping, type_confusion = [], []
    for rc_ in rh:
        cand = [lc for lc in lh if norm_key(lc) == norm_key(rc_)]
        entry = {"right_column": rc_,
                 "left_column": cand[0] if cand else None,
                 "matched_by": "normalized_name" if cand else None,
                 "source": "align:normalized_name_match"}
        mapping.append(entry)
        if cand:
            lc = cand[0]
            lstates = {parse_number(r[lh.index(lc)], MISSING_DEFAULT)[1] for _, r in lb}
            rstates = {parse_number(r[rh.index(rc_)], MISSING_DEFAULT)[1] for _, r in rb}
            if ("dirty" in lstates) != ("dirty" in rstates) or \
               (("ok" in lstates) != ("ok" in rstates)):
                type_confusion.append({"left_column": lc, "right_column": rc_,
                                       "left_states": sorted(lstates),
                                       "right_states": sorted(rstates)})
    if errors or conflicts:
        fail("ALIGN_BLOCKED", errors=errors + conflicts,
             action="裁决前禁止连接膨胀和静默去重",
             matched_keys=len(matched))
    out({"ok": True, "command": "align",
         "rows": {"left": len(lb), "right": len(rb), "matched_keys": len(matched)},
         "field_mapping": mapping, "normalization_map": normalization_map,
         "unmatched_left_keys": sorted(set(lmap) - set(rmap)),
         "unmatched_right_keys": sorted(set(rmap) - set(lmap)),
         "type_confusion": type_confusion, "run": run_block()})


# ---------------------------------------------------------------- impact（方向2）

def cmd_impact(args):
    plan_p = args[0]
    inp = args[args.index("--input") + 1]
    outp = args[args.index("--out") + 1]
    logp = args[args.index("--log") + 1]
    with open(plan_p, encoding="utf-8") as fh:
        plan = json.load(fh)
    missing = set(plan.get("missing_tokens", MISSING_DEFAULT))
    header, body, _ = read_csv(inp, plan.get("encoding"), missing)
    steps = []
    current = list(body)
    numeric_cols = [c for c in header
                    if any(parse_number(r[header.index(c)], missing)[1] == "ok"
                           for _, r in current)]

    def dist(rows_):
        d = {}
        for c in numeric_cols:
            j = header.index(c)
            vals = [parse_number(r[j], missing)[0] for _, r in rows_
                    if parse_number(r[j], missing)[1] == "ok"]
            if vals:
                st = col_stats(vals)
                d[c] = {"mean": st["mean"], "sd": st["sd"], "n": st["n"]}
        return d

    for rule in plan.get("rules", []):
        rid = rule.get("id", "rule-%d" % (len(steps) + 1))
        action = rule.get("action")
        before = list(current)
        removed = []
        if action == "drop_exact_duplicates":
            seen = set()
            keep = []
            for line, r in current:
                t = tuple(r)
                if t in seen:
                    removed.append({"row": line, "values": dict(zip(header, r))})
                else:
                    seen.add(t)
                    keep.append((line, r))
            current = keep
        elif action == "filter_range":
            col = rule["column"]
            if col not in header:
                fail("COLUMN_MISSING", rule_id=rid, column=col, available=header)
            j = header.index(col)
            lo, hi = rule.get("min", -math.inf), rule.get("max", math.inf)
            on_missing = rule.get("on_missing", "keep")
            keep = []
            for line, r in current:
                v, st = parse_number(r[j], missing)
                if st == "dirty":
                    fail("TYPE_MISMATCH", rule_id=rid, column=col, row=line,
                         value=r[j], action="不静默置零，先修正或声明缺失令牌")
                if st == "missing":
                    if on_missing == "keep":
                        keep.append((line, r))
                    else:
                        removed.append({"row": line, "values": dict(zip(header, r))})
                    continue
                if lo <= v <= hi:
                    keep.append((line, r))
                else:
                    removed.append({"row": line, "values": dict(zip(header, r))})
            current = keep
        elif action == "flag_missing":
            cols = rule.get("columns", header)
            for col in cols:
                if col not in header:
                    fail("COLUMN_MISSING", rule_id=rid, column=col, available=header)
            counts = {c: sum(1 for _, r in current
                             if parse_number(r[header.index(c)], missing)[1] == "missing")
                      for c in cols}
            steps.append({"rule_id": rid, "action": action,
                          "rows_before": len(before), "rows_after": len(current),
                          "removed_count": 0, "removed": [],
                          "missing_by_field": counts,
                          "distribution": {"before": dist(before),
                                           "after": dist(current)}})
            continue
        else:
            fail("RULE_UNKNOWN", rule_id=rid, action=action)
        assert len(before) == len(current) + len(removed), "silent row loss"
        steps.append({"rule_id": rid, "action": action,
                      "rows_before": len(before), "rows_after": len(current),
                      "removed_count": len(removed), "removed": removed,
                      "distribution": {"before": dist(before),
                                       "after": dist(current)}})
    with open(outp, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for _, r in current:
            w.writerow(r)
    log = {"ok": True, "command": "impact",
           "ruleset_version": plan.get("ruleset_version"),
           "input": {"path": os.path.abspath(inp), "sha256": sha256_file(inp)},
           "output": {"path": os.path.abspath(outp), "sha256": sha256_file(outp)},
           "rows_in": len(body), "rows_out": len(current),
           "no_silent_loss": all(s["rows_before"] == s["rows_after"] + s["removed_count"]
                                 for s in steps),
           "steps": steps, "run": run_block()}
    with open(logp, "w", encoding="utf-8") as fh:
        json.dump(log, fh, ensure_ascii=False, indent=1)
    out(log)


# ---------------------------------------------------------------- stats（方向3）

def cmd_stats(args):
    spec_p = args[0]
    csvp = args[args.index("--csv") + 1]
    with open(spec_p, encoding="utf-8") as fh:
        spec = json.load(fh)
    missing = set(spec.get("missing_tokens", MISSING_DEFAULT))
    header, body, _ = read_csv(csvp, spec.get("encoding"), missing)
    alpha = spec.get("alpha", 0.05)
    desc_cols = spec.get("descriptive", [])
    for c in desc_cols:
        if c not in header:
            fail("COLUMN_MISSING", column=c, available=header)

    def column_values(col):
        j = header.index(col)
        vals, dirty = [], []
        for line, r in body:
            v, st = parse_number(r[j], missing)
            if st == "ok":
                vals.append(v)
            elif st == "dirty":
                dirty.append({"row": line, "value": r[j]})
        if dirty:
            fail("TYPE_MISMATCH", column=col, rows=dirty[:10],
                 action="核对类型语义，不把文本强转为数值")
        return vals

    descriptive = {c: col_stats(column_values(c)) for c in desc_cols}
    result = {"ok": True, "command": "stats", "n": len(body),
              "descriptive": descriptive, "run": run_block()}
    gcol = spec.get("group_by")
    tests = spec.get("tests", [])
    if gcol:
        if gcol not in header:
            fail("COLUMN_MISSING", column=gcol, available=header)
        gj = header.index(gcol)
        groups = {}
        for line, r in body:
            groups.setdefault(r[gj].strip(), []).append(line)
        result["groups"] = {g: len(v) for g, v in sorted(groups.items())}

    def group_values(col):
        j = header.index(col)
        gvals = {}
        for line, r in body:
            v, st = parse_number(r[j], missing)
            if st == "dirty":
                fail("TYPE_MISMATCH", column=col, rows=[{"row": line, "value": r[j]}])
            if st == "ok":
                gvals.setdefault(r[gj].strip(), []).append(v)
        return gvals

    test_outs = []
    for t in tests:
        kind, col = t["kind"], t["value"]
        if col not in header:
            fail("COLUMN_MISSING", column=col, available=header)
        gv = group_values(col)
        gnames = sorted(gv)
        entry = {"kind": kind, "value_column": col,
                 "group_sizes": {g: len(gv[g]) for g in gnames}}
        if any(len(gv[g]) < 2 for g in gnames):
            fail("INSUFFICIENT_SAMPLE", column=col,
                 group_sizes=entry["group_sizes"],
                 action="样本量不足的组如实报告，不合并不补造")
        # 前提校验：Levene 方差齐性 + 偏度提示（正态代理）
        zs = [[abs(x - sum(g) / len(g)) for x in g] for g in (gv[g] for g in gnames)]
        lf, ldf1, ldf2, _, lssw = anova_f(zs)
        levene_p = f_pvalue(lf, ldf1, ldf2) if lf is not None else None
        skew_flags = {g: abs(col_stats(gv[g])["skew"]) > 1.0 for g in gnames}
        entry["assumption_checks"] = {
            "levene_p": levene_p,
            "variance_homogeneity_ok": (levene_p is None) or levene_p > alpha,
            "normality_proxy_skew_gt1": skew_flags,
            "min_group_n": min(len(gv[g]) for g in gnames),
            "note": "偏度为正态性代理指标，正式结论需结合 Q-Q 图复核"}
        if kind == "welch_t":
            if len(gnames) != 2:
                fail("DESIGN_MISMATCH", kind=kind,
                     groups=gnames, action="两组以上用 anova")
            a, b = gv[gnames[0]], gv[gnames[1]]
            ma, mb = sum(a) / len(a), sum(b) / len(b)
            va = sum((x - ma) ** 2 for x in a) / (len(a) - 1)
            vb = sum((x - mb) ** 2 for x in b) / (len(b) - 1)
            denom = va / len(a) + vb / len(b)
            if denom == 0.0:
                fail("DIVISION_BY_ZERO", detail="两组组内方差均为 0，t 统计量不可定义",
                     action="如实报告零方差，不把 0/0 写成 p=1")
            tstat = (ma - mb) / math.sqrt(denom)
            df = denom ** 2 / ((va / len(a)) ** 2 / (len(a) - 1)
                               + (vb / len(b)) ** 2 / (len(b) - 1))
            sp2 = ((len(a) - 1) * va + (len(b) - 1) * vb) / (len(a) + len(b) - 2)
            entry.update({"statistic": tstat, "df": df,
                          "p": t_pvalue_two_sided(abs(tstat), df),
                          "effect": {"cohens_d": (ma - mb) / math.sqrt(sp2)},
                          "group_means": {gnames[0]: ma, gnames[1]: mb}})
        elif kind == "anova":
            f, df1, df2, ssb, ssw = anova_f([gv[g] for g in gnames])
            if f is None:
                fail("DIVISION_BY_ZERO", detail="组内平方和为 0，F 统计量不可定义",
                     action="如实报告零方差，不静默返回显著")
            sst = ssb + ssw
            entry.update({"statistic": f, "df1": df1, "df2": df2,
                          "p": f_pvalue(f, df1, df2),
                          "effect": {"eta_squared": ssb / sst if sst else None},
                          "group_means": {g: sum(gv[g]) / len(gv[g]) for g in gnames}})
        else:
            fail("TEST_UNKNOWN", kind=kind)
        test_outs.append(entry)
    result["tests"] = test_outs
    result["multiple_comparisons"] = {
        "n_tests": len(test_outs),
        "bonferroni_alpha": alpha / len(test_outs) if len(test_outs) > 1 else alpha,
        "note": "多检验必须按校正后 alpha 解读" if len(test_outs) > 1 else "single test"}
    out(result)


# ---------------------------------------------------------------- chart（方向4）

ALLOWED = {
    ("distribution", "continuous"): {"histogram", "density", "box", "violin"},
    ("comparison", "continuous"): {"box", "bar", "violin", "point"},
    ("relation", "continuous"): {"scatter", "line"},
    ("composition", "categorical"): {"bar", "stacked_bar"},
}


def aggregate(values, op):
    st = col_stats(values)
    if op == "mean":
        return st["mean"]
    if op == "sd":
        return st["sd"]
    if op == "sem":
        return st["sd"] / math.sqrt(st["n"])
    if op == "ci95":
        return 1.96 * st["sd"] / math.sqrt(st["n"])
    if op == "median":
        return st["median"]
    if op == "count":
        return float(st["n"])
    if op == "min":
        return st["min"]
    if op == "max":
        return st["max"]
    if op == "sum":
        return sum(values)
    fail("OP_UNKNOWN", op=op)


def cmd_chart(args):
    spec_p = args[0]
    csvp = args[args.index("--csv") + 1]
    with open(spec_p, encoding="utf-8") as fh:
        spec = json.load(fh)
    missing = set(spec.get("missing_tokens", MISSING_DEFAULT))
    header, body, _ = read_csv(csvp, spec.get("encoding"), missing)
    intent = spec.get("intent")
    chart_type = spec.get("chart_type")
    x = spec.get("x", {})
    y = spec.get("y", {})
    for role_spec in (x, y):
        col = role_spec.get("column")
        if col and col not in header:
            fail("COLUMN_MISSING", column=col, available=header)
    main_role = y.get("role") or x.get("role")
    allowed = ALLOWED.get((intent, main_role))
    if allowed is None:
        fail("INTENT_UNKNOWN", intent=intent, role=main_role,
             known=sorted("%s/%s" % k for k in ALLOWED))
    if chart_type not in allowed:
        fail("CHART_TYPE_MISMATCH", intent=intent, role=main_role,
             chart_type=chart_type, allowed=sorted(allowed),
             action="按数据形态与结论意图改选图型，不用图形掩盖差异")
    mismatches, recomputed = [], {}
    gcol = spec.get("group_by") or x.get("column")
    for agg in spec.get("aggregates", []):
        col, op = agg["column"], agg["op"]
        if col not in header:
            fail("COLUMN_MISSING", column=col, available=header)
        j = header.index(col)
        per_group = {}
        for line, r in body:
            v, st = parse_number(r[j], missing)
            if st == "dirty":
                fail("TYPE_MISMATCH", column=col, rows=[{"row": line, "value": r[j]}])
            if st == "ok":
                gkey = r[header.index(gcol)].strip() if gcol else "__all__"
                per_group.setdefault(gkey, []).append(v)
        got = {g: aggregate(v, op) for g, v in per_group.items()}
        recomputed["%s.%s" % (col, op)] = got
        for g, exp in agg.get("expected", {}).items():
            if g not in got:
                mismatches.append({"code": "CHART_GROUP_MISSING", "column": col,
                                   "op": op, "group": g})
            elif not close(got[g], float(exp)):
                mismatches.append({"code": "CHART_VALUE_MISMATCH", "column": col,
                                   "op": op, "group": g,
                                   "expected": exp, "recomputed": got[g]})
    err = spec.get("error")
    if err:
        col = err.get("column") or (y.get("column"))
        j = header.index(col)
        per_group = {}
        for line, r in body:
            v, st = parse_number(r[j], missing)
            if st == "ok":
                gkey = r[header.index(gcol)].strip() if gcol else "__all__"
                per_group.setdefault(gkey, []).append(v)
        for g, exp in err.get("expected", {}).items():
            if g not in per_group:
                mismatches.append({"code": "ERROR_BAR_MISMATCH", "group": g,
                                   "reason": "group not in data"})
                continue
            got = aggregate(per_group[g], err["kind"])
            if not close(got, float(exp)):
                mismatches.append({"code": "ERROR_BAR_MISMATCH", "group": g,
                                   "kind": err["kind"],
                                   "expected": exp, "recomputed": got})
    axis = spec.get("axis")
    if axis:
        lo, hi = axis.get("y_min", -math.inf), axis.get("y_max", math.inf)
        for key, groups_ in recomputed.items():
            for g, v in groups_.items():
                if v < lo or v > hi:
                    mismatches.append({"code": "AXIS_TRUNCATION", "series": key,
                                       "group": g, "value": v,
                                       "axis": [lo, hi],
                                       "action": "坐标轴截断会夸大或掩盖差异，调整范围或明示断轴"})
    if mismatches:
        fail("CHART_AUDIT_FAILED", mismatches=mismatches, recomputed=recomputed)
    out({"ok": True, "command": "chart", "figure_id": spec.get("figure_id"),
         "chart_type": chart_type, "intent": intent,
         "recomputed": recomputed, "run": run_block()})


# ---------------------------------------------------------------- backfill（方向5）

SLOT_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.]+)\s*\}\}")


def resolve_path(obj, dotted):
    cur = obj
    for part in dotted.split("."):
        if isinstance(cur, list):
            cur = cur[int(part)]
        elif isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            raise KeyError(dotted)
    return cur


def cmd_backfill(args):
    tpl_p = args[0]
    stats_p = args[args.index("--stats") + 1]
    outp = args[args.index("--out") + 1]
    audit_p = args[args.index("--audit") + 1]
    for p in (tpl_p, stats_p):
        if not os.path.exists(p):
            fail("INPUT_NOT_FOUND", path=p)
    with open(tpl_p, encoding="utf-8") as fh:
        tpl = fh.read()
    with open(stats_p, encoding="utf-8") as fh:
        stats = json.load(fh)
    filled, unresolved = [], []

    def repl(m):
        path = m.group(1)
        try:
            v = resolve_path(stats, path)
        except (KeyError, IndexError, ValueError):
            unresolved.append({"slot": path, "code": "REPORT_SLOT_UNRESOLVED"})
            return m.group(0)
        if isinstance(v, float):
            txt = ("%.10g" % v)
        else:
            txt = str(v)
        filled.append({"slot": path, "source": "%s:%s" % (os.path.basename(stats_p), path),
                       "value": v})
        return txt

    report = SLOT_RE.sub(repl, tpl)
    if unresolved:
        fail("REPORT_SLOT_UNRESOLVED", unresolved=unresolved,
             action="回填失败不写报告，先补统计结果或修正槽位",
             action_detail="不手填数字迎检")
    audit = {"ok": True, "command": "backfill",
             "report_template": {"path": os.path.abspath(tpl_p),
                                 "sha256": sha256_file(tpl_p)},
             "stats_source": {"path": os.path.abspath(stats_p),
                              "sha256": sha256_file(stats_p)},
             "filled_slots": filled,
             "n_filled": len(filled),
             "caliber": {"rounding": "slot原值 %.10g，不做二次修约",
                         "version_note": "报告数字与 stats 同源同哈希，可回算"},
             "run": run_block()}
    with open(outp, "w", encoding="utf-8") as fh:
        fh.write(report)
    audit["report"] = {"path": os.path.abspath(outp), "sha256": sha256_file(outp)}
    with open(audit_p, "w", encoding="utf-8") as fh:
        json.dump(audit, fh, ensure_ascii=False, indent=1)
    out(audit)


# ---------------------------------------------------------------- dbcheck

def cmd_dbcheck(args):
    db = args[0]
    query = args[args.index("--query") + 1]
    if not os.path.exists(db):
        fail("DB_CONNECT_FAILED", path=db, reason="database file not found",
             action="记录连接串与错误，请求材料或降级为文件导出，不伪造查询结果")
    if not os.access(db, os.R_OK):
        fail("PERMISSION_DENIED", path=db,
             action="记录最小必要权限（只读），申请授权后重试，不绕过权限")
    q = query.strip().rstrip(";")
    if not q[:6].upper() == "SELECT":
        fail("QUERY_NOT_READONLY", query=query,
             action="仅允许只读查询，写操作一律拒绝")
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    except sqlite3.OperationalError as ex:
        fail("DB_CONNECT_FAILED", path=db, reason=str(ex))
    try:
        cur = conn.execute(q)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = [list(r) for r in cur.fetchall()]
    except sqlite3.OperationalError as ex:
        conn.close()
        fail("DB_SCHEMA_ERROR", query=query, reason=str(ex),
             action="核对表名/列名与数据字典，不猜测字段")
    except sqlite3.DatabaseError as ex:
        conn.close()
        fail("DB_CONNECT_FAILED", path=db, reason=str(ex))
    conn.close()
    status = "ok" if rows else "QUERY_EMPTY"
    out({"ok": True, "command": "dbcheck", "status": status,
         "empty_result_note": ("0 行：区分真实无记录与条件错误，保留查询原文"
                               if not rows else None),
         "query": query, "columns": cols, "row_count": len(rows),
         "rows": rows[:1000],
         "db": {"path": os.path.abspath(db), "sha256": sha256_file(db)},
         "run": run_block()})


# ---------------------------------------------------------------- pipeline 闭环

STAGES = ["import", "clean", "stats", "visualize", "report"]


def cmd_pipeline(args):
    man_p = args[0]
    with open(man_p, encoding="utf-8") as fh:
        man = json.load(fh)
    stages = man.get("stages", [])
    names = [s.get("name") for s in stages]
    if names != STAGES:
        fail("STAGE_ORDER_INVALID", expected=STAGES, got=names,
             action="导入→清洗→统计→可视化→报告五段必须按序串通")
    external = {os.path.abspath(p) for p in man.get("external_inputs", [])}
    produced = set()
    errors = []
    for s in stages:
        for art in s.get("artifacts", []):
            ap = os.path.abspath(art["path"])
            if not os.path.exists(ap):
                errors.append({"code": "STAGE_ARTIFACT_MISSING", "stage": s["name"],
                               "path": art["path"]})
                continue
            real = sha256_file(ap)
            if real != art.get("sha256"):
                errors.append({"code": "HASH_MISMATCH", "stage": s["name"],
                               "path": art["path"], "declared": art.get("sha256"),
                               "actual": real})
            produced.add(ap)
        for inp in s.get("inputs", []):
            ip = os.path.abspath(inp)
            if ip not in external and ip not in produced:
                errors.append({"code": "CHAIN_BROKEN", "stage": s["name"],
                               "input": inp,
                               "action": "该输入既非外部输入也非前段产物，链路断裂"})
    lr = man.get("lineage_rows")
    if lr:
        seq = [lr.get(k) for k in ("import", "clean", "stats") if lr.get(k) is not None]
        if any(b > a for a, b in zip(seq, seq[1:])):
            errors.append({"code": "ROW_LINEAGE_MISMATCH", "lineage_rows": lr,
                           "action": "后段分析行数不得大于前段交付行数"})
    if errors:
        fail("PIPELINE_NOT_CLOSED", errors=errors)
    out({"ok": True, "command": "pipeline", "case_id": man.get("case_id"),
         "stages": names, "closed": True,
         "artifacts_verified": len(produced), "run": run_block()})


# ---------------------------------------------------------------- schema / audit / gain

CONTRACT_TOP = ["case_id", "status", "questions", "lineage", "run", "gain",
                "sources", "uncertainty", "unchecked", "change_log"]
STATUS_SET = {"ok", "issues", "partial", "failed"}


def schema_errors(res):
    errs = []
    for k in CONTRACT_TOP:
        if k not in res:
            errs.append("missing top field: %s" % k)
    if res.get("status") not in STATUS_SET:
        errs.append("status must be one of %s" % sorted(STATUS_SET))
    for i, q in enumerate(res.get("questions", []) or []):
        for k in ("id", "answer", "evidence"):
            if k not in q:
                errs.append("questions[%d] missing %s" % (i, k))
        if not q.get("evidence"):
            errs.append("questions[%d].evidence empty：结论必须给出来源定位" % i)
    lin = res.get("lineage", {}) or {}
    if "snapshot" not in lin:
        errs.append("lineage missing snapshot")
    for inp in lin.get("inputs", []) or []:
        if not re.fullmatch(r"[0-9a-f]{64}", str(inp.get("sha256", ""))):
            errs.append("lineage input %s sha256 invalid" % inp.get("path"))
    if not str(res.get("gain", {}).get("measured_by", "")):
        errs.append("gain.measured_by missing：增益必须给出可执行计算命令")
    return errs


def cmd_schema(args):
    with open(args[0], encoding="utf-8") as fh:
        res = json.load(fh)
    errs = schema_errors(res)
    if errs:
        fail("SCHEMA_INVALID", errors=errs)
    out({"ok": True, "command": "schema", "case_id": res.get("case_id")})


def check_evidence_item(item, base, errors):
    if isinstance(item, dict):
        locator, quote = item.get("locator", ""), item.get("quote")
    else:
        locator, quote = str(item), None
    m = re.match(r"^(.+?):(.+)$", locator)
    if not m:
        errors.append({"code": "EVIDENCE_LOCATOR_INVALID", "locator": locator})
        return
    path, ref = m.group(1), m.group(2)
    full = path if os.path.isabs(path) else os.path.join(base, path)
    if not os.path.exists(full):
        errors.append({"code": "EVIDENCE_FILE_NOT_FOUND", "locator": locator})
        return
    with open(full, encoding="utf-8", errors="strict") as fh:
        text = fh.read()
    lm = re.fullmatch(r"line\s+(\d+)", ref.strip())
    if lm:
        n = int(lm.group(1))
        lines = text.splitlines()
        if n < 1 or n > len(lines):
            errors.append({"code": "EVIDENCE_LINE_OUT_OF_RANGE", "locator": locator,
                           "n_lines": len(lines)})
            return
        if quote is not None and quote not in lines[n - 1]:
            errors.append({"code": "EVIDENCE_QUOTE_MISMATCH", "locator": locator,
                           "quote": quote, "actual_line": lines[n - 1]})
        return
    if path.endswith(".csv"):
        header = text.splitlines()[0].split(",")
        if ref.strip() not in header:
            errors.append({"code": "EVIDENCE_LOCATOR_INVALID", "locator": locator,
                           "header": header})
            return
        if quote is not None and quote not in text:
            errors.append({"code": "EVIDENCE_QUOTE_MISMATCH", "locator": locator})
        return
    if path.endswith(".json"):
        try:
            resolve_path(json.loads(text), ref.strip())
        except Exception:
            errors.append({"code": "EVIDENCE_LOCATOR_INVALID", "locator": locator,
                           "reason": "JSON 键路径无法解析"})
            return
        if quote is not None and quote not in text:
            errors.append({"code": "EVIDENCE_QUOTE_MISMATCH", "locator": locator})
        return
    if quote is not None and quote not in text:
        errors.append({"code": "EVIDENCE_QUOTE_MISMATCH", "locator": locator})


def cmd_audit(args):
    res_p = args[0]
    stats_p = args[args.index("--stats") + 1] if "--stats" in args else None
    with open(res_p, encoding="utf-8") as fh:
        res = json.load(fh)
    base = os.path.dirname(os.path.abspath(res_p))
    errors = []
    for e in schema_errors(res):
        errors.append({"code": "SCHEMA_INVALID", "detail": e})
    # 状态诚实：ok 不允许遗留 unchecked
    if res.get("status") == "ok" and res.get("unchecked"):
        errors.append({"code": "STATUS_INCONSISTENT",
                       "detail": "status=ok 但 unchecked 非空"})
    # 输入与产物哈希真实
    for inp in res.get("lineage", {}).get("inputs", []) or []:
        p = inp.get("path", "")
        full = p if os.path.isabs(p) else os.path.join(base, p)
        if not os.path.exists(full):
            errors.append({"code": "INPUT_NOT_FOUND", "path": p})
        elif sha256_file(full) != inp.get("sha256"):
            errors.append({"code": "INPUT_HASH_MISMATCH", "path": p})
    for art in res.get("artifacts", []) or []:
        p = art.get("path", "")
        full = p if os.path.isabs(p) else os.path.join(base, p)
        if not os.path.exists(full):
            errors.append({"code": "STAGE_ARTIFACT_MISSING", "path": p})
        elif sha256_file(full) != art.get("sha256"):
            errors.append({"code": "ARTIFACT_HASH_MISMATCH", "path": p})
    # evidence：定位到真实文件的句（line N）或字段（JSON 键路径/CSV 列名），quote 逐字核对
    for q in res.get("questions", []) or []:
        for item in q.get("evidence", []) or []:
            check_evidence_item(item, base, errors)
    # 聚合值与 stats 同源复算
    if stats_p:
        with open(stats_p, encoding="utf-8") as fh:
            stats = json.load(fh)
        for agg in res.get("aggregates", []) or []:
            col, op, val = agg.get("column"), agg.get("op"), agg.get("value")
            ref = stats.get("descriptive", {}).get(col, {}).get(op)
            if ref is None:
                errors.append({"code": "STATS_FIELD_UNVERIFIABLE",
                               "column": col, "op": op})
            elif not close(float(val), float(ref)):
                errors.append({"code": "RESULT_STATS_MISMATCH", "column": col,
                               "op": op, "reported": val, "recomputed": ref})
        qs = res.get("quality_summary", {}) or {}
        if "n_analyzed" in qs and qs["n_analyzed"] != stats.get("n"):
            errors.append({"code": "ROW_LINEAGE_MISMATCH",
                           "reported": qs["n_analyzed"], "actual": stats.get("n")})
    if errors:
        fail("AUDIT_FAILED", errors=errors)
    out({"ok": True, "command": "audit", "case_id": res.get("case_id"),
         "evidence_items_checked": sum(len(q.get("evidence", []))
                                       for q in res.get("questions", [])),
         "run": run_block()})


def cmd_gain(args):
    base_p, skill_p = args[0], args[1]
    with open(base_p, encoding="utf-8") as fh:
        b = json.load(fh)
    with open(skill_p, encoding="utf-8") as fh:
        s = json.load(fh)
    if b.get("case_id") != s.get("case_id"):
        fail("GAIN_UNFAIR_COMPARISON", reason="case_id 不一致",
             baseline=b.get("case_id"), skill=s.get("case_id"))
    b_in = {i.get("sha256") for i in b.get("lineage", {}).get("inputs", [])}
    s_in = {i.get("sha256") for i in s.get("lineage", {}).get("inputs", [])}
    same_snap = b.get("lineage", {}).get("snapshot") == s.get("lineage", {}).get("snapshot")
    if not (same_snap or (b_in and b_in == s_in)):
        fail("GAIN_UNFAIR_COMPARISON",
             reason="快照与输入哈希均不一致，拒绝比较",
             action="仅在相同输入、相同工具权限下计算增益")

    def cov(r):
        qs = r.get("questions", []) or []
        if not qs:
            return None
        return sum(1 for q in qs if q.get("evidence")) / len(qs)

    metrics = {
        "evidence_coverage": {"baseline": cov(b), "skill": cov(s),
                              "delta": (cov(s) - cov(b)) if cov(b) is not None and cov(s) is not None else None},
        "answered_questions": {"baseline": len(b.get("questions", []) or []),
                               "skill": len(s.get("questions", []) or [])},
        "unchecked_count": {"baseline": len(b.get("unchecked", []) or []),
                            "skill": len(s.get("unchecked", []) or []),
                            "delta": len(s.get("unchecked", []) or []) - len(b.get("unchecked", []) or [])},
    }
    for k in set(b.get("gain", {})) & set(s.get("gain", {})):
        vb, vs = b["gain"][k], s["gain"][k]
        if isinstance(vb, (int, float)) and isinstance(vs, (int, float)):
            metrics["gain.%s" % k] = {"baseline": vb, "skill": vs, "delta": vs - vb}
    block = {"measured_by": "python3 scripts/pipeline_tool.py gain %s %s"
             % (os.path.basename(base_p), os.path.basename(skill_p)),
             "fair": {"same_snapshot": same_snap, "same_input_hashes": b_in == s_in},
             "metrics": metrics,
             "note": "耗时/返工轮次必须来自平台同预算对照，未实测保持 null，禁止自报"}
    out({"ok": True, "command": "gain", "fair": block["fair"],
         "metrics": metrics, "result_gain_block": block, "run": run_block()})


def cmd_selftest():
    checks = {
        "t_df1_at_1": t_pvalue_two_sided(1.0, 1),      # Cauchy: 0.5
        "f_df11_at_1": f_pvalue(1.0, 1, 1),            # F(1,1) 中位数=1: 0.5
        "betai_half": betai(1.0, 1.0, 0.5),            # 0.5
    }
    ok = (abs(checks["t_df1_at_1"] - 0.5) < 1e-9
          and abs(checks["f_df11_at_1"] - 0.5) < 1e-9
          and abs(checks["betai_half"] - 0.5) < 1e-12)
    out({"ok": ok, "command": "selftest", "values": checks,
         "run": run_block()}, 0 if ok else 1)


COMMANDS = {"profile": cmd_profile, "align": cmd_align, "impact": cmd_impact,
            "stats": cmd_stats, "chart": cmd_chart, "backfill": cmd_backfill,
            "dbcheck": cmd_dbcheck, "pipeline": cmd_pipeline,
            "schema": cmd_schema, "audit": cmd_audit, "gain": cmd_gain}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS and sys.argv[1] != "selftest":
        print("usage: pipeline_tool.py {%s|selftest} ..." % "|".join(COMMANDS),
              file=sys.stderr)
        sys.exit(2)
    if sys.argv[1] == "selftest":
        cmd_selftest()
    COMMANDS[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
