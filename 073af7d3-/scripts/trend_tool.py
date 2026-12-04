#!/usr/bin/env python3
"""研究前沿与趋势分析工具：趋势论断的时间证据回路 + 年度分布真算 + 逐字引文回链
+ 代表作阶段覆盖 + 空白证据 + 增益对照。纯标准库，无外部依赖。

  trend_check <result.json>  每条趋势论断有年份/区间+引用+定位；演化有 stage+period+trigger；空白有排除证据
  schema <result.json>       交付契约顶层字段校验
  yearstats <result.json>    从 records 真算年度分布/增速/拐点候选/孤立尖峰，校验趋势论断有数据支撑、方向不冲突
  quote_check <result.json>  逐字引文回链：quote 必须是源文本子串；location 必须定位到页/段/图/表/字段
  coverage <result.json>     代表作覆盖各演化阶段、有入选口径、record_id 不悬空、阶段主题词有新增（防术语换皮）
  gain_report <result.json>  同输入同权限增益对照：声明字段齐全，skill_traceability 与本地重算一致（防编造）

exit 0 = 通过；1 = 有违例；stdout 为 JSON 报告。
"""
import json, re, sys
from collections import Counter


def _load(p):
    return json.load(open(p, encoding="utf-8"))


def _norm(s):
    return re.sub(r"\s+", "", str(s)).casefold()


def _range(s):
    """从 '2018-2024' / '2020' / 'circa 2019至2021' 提取年份区间。"""
    if not s:
        return None
    ns = re.findall(r"\d{4}", str(s))
    if not ns:
        return None
    return (int(ns[0]), int(ns[-1]))


# location 必须定位到页/段/图/表/字段：含数字或定位关键词
LOC_PAT = re.compile(r"(\d|[Pp]age|图|表|§|节|段|页|行|列|abstract|Abstract|title|Title|结论|方法|讨论|field|supp)")


def cmd_trend_check(path):
    d = _load(path)
    recs = {r.get("id") for r in d.get("records", [])}
    errs, no_time, dangling, no_loc = [], [], [], []
    trends = d.get("trends", [])
    if not trends:
        errs.append("trends 为空(趋势分析须有趋势论断)")
    for i, t in enumerate(trends):
        if not t.get("year_range") and not t.get("period"):
            no_time.append(t.get("id") or "trend[%d]" % i)
        cits = t.get("citations", [])
        if not cits:
            errs.append("trend[%d] 无引用(趋势判断须挂文献)" % i)
        for j, c in enumerate(cits):
            if not c.get("location"):
                no_loc.append({"trend": t.get("id"), "citation": j})
            rid = c.get("record_id")
            if recs and rid and rid not in recs:
                dangling.append({"trend": t.get("id"), "record_id": rid})
    # 主题演化：阶段+时期+触发（何时、因何变化）
    evo = d.get("evolution", [])
    for i, e in enumerate(evo):
        if not e.get("stage") or not e.get("period"):
            errs.append("evolution[%d] 缺 stage/period(演化要有阶段与时期)" % i)
        if not e.get("trigger"):
            errs.append("evolution[%d] 缺 trigger(演化须说清因何变化)" % i)
    # 空白证据
    for i, g in enumerate(d.get("gaps", [])):
        if not g.get("evidence"):
            errs.append("gaps[%d] 缺 evidence(空白须有排除证据而非检索遗漏)" % i)
    out = {"ok": not errs and not no_time and not dangling and not no_loc,
           "n_trends": len(trends), "trends_without_time": no_time,
           "dangling_citations": dangling, "citations_without_location": no_loc,
           "n_evolution_stages": len(evo), "n_gaps": len(d.get("gaps", [])),
           "errors": errs}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


def cmd_schema(path):
    d = _load(path)
    errs = []
    for k in ("case_id", "status", "analysis_version", "trends", "evolution", "gaps",
              "representative_works", "gain", "unchecked", "sources", "uncertainty", "change_log"):
        if k not in d:
            errs.append("缺顶层字段 %s" % k)
    if d.get("status") not in {"pass", "issues", "partial", "failed"}:
        errs.append("status 非法")
    for i, w in enumerate(d.get("representative_works", [])):
        if not w.get("period") or not w.get("record_id"):
            errs.append("representative_works[%d] 缺 period/record_id" % i)
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, "trends": len(d.get("trends", [])),
                      "works": len(d.get("representative_works", []))}, ensure_ascii=False))
    return 0


def cmd_yearstats(path):
    """从 records 真算年度分布；趋势论断必须有数据支撑、声明方向与数据不冲突。"""
    d = _load(path)
    recs = d.get("records", [])
    counts, topics = Counter(), {}
    unknown = 0
    for r in recs:
        y = r.get("year")
        ok = isinstance(y, int) or (isinstance(y, str) and re.fullmatch(r"\d{4}", y.strip() or ""))
        if ok:
            y = int(y)
            if 1800 <= y <= 2100:
                counts[y] += 1
                topics.setdefault(r.get("topic") or "_unlabeled", Counter())[y] += 1
            else:
                unknown += 1
        else:
            unknown += 1
    errs = []
    if recs and not counts:
        errs.append("records 无任何可用年份，无法计算年度分布(按异常表处置:标unknown并声明低估)")
    ys = sorted(counts)
    zero_years = [y for y in range(ys[0], ys[-1] + 1) if counts[y] == 0] if ys else []
    low_years = [y for y in ys if counts[y] <= 1]
    yoy = {}
    for a, b in zip(ys, ys[1:]):
        yoy[str(b)] = None if counts[a] == 0 else round((counts[b] - counts[a]) / counts[a], 2)
    turns, spikes = [], []
    for i in range(1, len(ys) - 1):
        d1 = counts[ys[i]] - counts[ys[i - 1]]
        d2 = counts[ys[i + 1]] - counts[ys[i]]
        if d1 * d2 < 0 and abs(d1) >= 2 and abs(d2) >= 2:
            turns.append({"year": ys[i], "delta_before": d1, "delta_after": d2})
        if counts[ys[i]] >= counts[ys[i - 1]] + 2 and counts[ys[i]] >= counts[ys[i + 1]] + 2:
            spikes.append(ys[i])  # 孤立尖峰：先排除离散波动再当真实拐点
    topic_stats = {}
    for t, c in topics.items():
        ty = sorted(c)
        topic_stats[t] = {"first_year": ty[0],
                          "peak_year": max(c, key=lambda y: (c[y], -y)),
                          "n": sum(c.values())}
    unsupported, dir_conflict, unparsed = [], [], []
    for i, t in enumerate(d.get("trends", [])):
        tid = t.get("id") or "trend[%d]" % i
        rng = _range(t.get("year_range") or t.get("period"))
        if rng is None:
            if t.get("year_range") or t.get("period"):
                unparsed.append(tid)
            continue
        in_range = [y for y in ys if rng[0] <= y <= rng[1]]
        if not in_range:
            unsupported.append(tid)  # 区间无一条记录：分布不支撑该趋势
            continue
        direc = str(t.get("direction") or "").lower()
        if direc in ("rise", "上升", "growth", "increase") and counts[in_range[-1]] < counts[in_range[0]]:
            dir_conflict.append({"trend": tid, "claimed": direc,
                                 "first_year": in_range[0], "last_year": in_range[-1]})
        if direc in ("fall", "下降", "decline", "decrease") and counts[in_range[-1]] > counts[in_range[0]]:
            dir_conflict.append({"trend": tid, "claimed": direc,
                                 "first_year": in_range[0], "last_year": in_range[-1]})
    errs += ["trend %s 年份区间无数据支撑(须由可核对年度分布支撑)" % x for x in unsupported]
    errs += ["trend %s 声明方向与年度分布冲突(以分布为准改写)" % c["trend"] for c in dir_conflict]
    out = {"ok": not errs, "computed_from_records": True,
           "year_counts": {str(y): counts[y] for y in ys},
           "unknown_year_records": unknown,
           "zero_count_years": zero_years, "low_sample_years": low_years,
           "yoy_growth": yoy, "turn_candidates": turns,
           "isolated_spikes_verify_not_fluctuation": spikes,
           "topic_stats": topic_stats,
           "trends_without_data_support": unsupported,
           "trend_direction_conflicts": dir_conflict,
           "unparsable_year_ranges": unparsed, "errors": errs}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


def cmd_quote_check(path):
    """逐字引文回链：quote 必须逐字出现在源 record 文本中；location 定位到句或字段。
    源 record 无文本时记 skipped_no_source_text（诚实降级），不计错误。"""
    d = _load(path)
    recs = {r.get("id"): r for r in d.get("records", [])}
    bad_loc, notfound, noquote = [], [], []
    checked = skipped = 0
    for ti, t in enumerate(d.get("trends", [])):
        tid = t.get("id") or "trend[%d]" % ti
        for c in t.get("citations", []):
            rid = c.get("record_id")
            loc = c.get("location") or ""
            if not loc or not LOC_PAT.search(loc):
                bad_loc.append({"trend": tid, "record_id": rid, "location": loc})
            r = recs.get(rid)
            txt = (r or {}).get("text") or (r or {}).get("abstract")
            if not r or not txt:
                skipped += 1
                continue
            checked += 1
            q = c.get("quote")
            if not q:
                noquote.append({"trend": tid, "record_id": rid,
                                "note": "源文本在场,引文须逐字quote"})
            elif _norm(q) not in _norm(txt):
                notfound.append({"trend": tid, "record_id": rid, "quote": str(q)[:40]})
    ok = not bad_loc and not notfound and not noquote
    out = {"ok": ok, "citations_checked": checked,
           "skipped_no_source_text": skipped,
           "location_not_sentence_or_field": bad_loc,
           "quotes_not_in_source": notfound, "quotes_missing": noquote}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if ok else 1


def cmd_coverage(path):
    """代表作覆盖各阶段、有入选口径；阶段主题词必须有新增（防术语换皮）。"""
    d = _load(path)
    recs = {r.get("id") for r in d.get("records", [])}
    evo = d.get("evolution", [])
    works = d.get("representative_works", [])
    uncovered, no_rat, no_crit, dangling = [], [], [], []
    wranges = [_range(w.get("period")) for w in works]
    for i, e in enumerate(evo):
        sr = _range(e.get("period"))
        sid = e.get("stage") or "stage[%d]" % i
        covered = any(wr and sr and not (wr[1] < sr[0] or wr[0] > sr[1]) for wr in wranges)
        if works and sr and not covered and not e.get("rep_note"):
            uncovered.append(sid)
    for i, w in enumerate(works):
        if not w.get("why"):
            no_rat.append(i)
        if not w.get("criteria"):
            no_crit.append(i)
        if recs and w.get("record_id") and w["record_id"] not in recs:
            dangling.append(w["record_id"])
    stage_terms = [tuple(sorted(set(e.get("terms", [])))) for e in evo if e.get("terms")]
    identical_terms = len(stage_terms) >= 2 and len(set(stage_terms)) == 1
    errs = (["阶段 %s 无代表作覆盖(或加 rep_note 说明)" % s for s in uncovered]
            + ["representative_works[%d] 缺 why(入选口径)" % i for i in no_rat]
            + ["representative_works[%d] 缺 criteria(须说明不只看总被引)" % i for i in no_crit]
            + ["代表作 record_id 悬空: %s" % x for x in dangling]
            + (["所有演化阶段主题词完全相同(疑似术语换皮而非演化)"] if identical_terms else []))
    out = {"ok": not errs, "n_stages": len(evo), "n_works": len(works),
           "uncovered_stages": uncovered, "works_without_rationale": no_rat,
           "works_without_criteria": no_crit, "dangling_work_records": dangling,
           "stages_identical_terms": identical_terms, "errors": errs}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


def _claims(d):
    """返回 (claim_id, supported)：支持 = 有可定位引用或排除证据。"""
    out = []
    for i, t in enumerate(d.get("trends", [])):
        out.append(("trend:%s" % (t.get("id") or i),
                    any(c.get("record_id") and c.get("location") for c in t.get("citations", []))))
    for i, e in enumerate(d.get("evolution", [])):
        out.append(("stage:%s" % (e.get("stage") or i),
                    bool(e.get("period") and e.get("trigger")
                         and any(c.get("record_id") and c.get("location") for c in e.get("citations", [])))))
    for i, w in enumerate(d.get("representative_works", [])):
        out.append(("work:%s" % (w.get("record_id") or i), bool(w.get("record_id") and w.get("why"))))
    for i, g in enumerate(d.get("gaps", [])):
        out.append(("gap:%d" % i, bool(g.get("evidence"))))
    return out


def cmd_gain(path):
    """同输入同权限增益对照；声明的 skill_traceability 必须与本地重算一致（真算不编造）。"""
    d = _load(path)
    g = d.get("gain") or {}
    errs = []
    for k in ("baseline_traceability", "skill_traceability", "protocol",
              "inputs_identical", "permissions_identical", "command"):
        if k not in g:
            errs.append("gain 缺字段 %s" % k)
    claims = _claims(d)
    total = len(claims)
    computed = round(sum(1 for _, s in claims if s) / total, 4) if total else 0.0
    base, skill = g.get("baseline_traceability"), g.get("skill_traceability")
    for name, v in (("baseline_traceability", base), ("skill_traceability", skill)):
        if v is not None and not (isinstance(v, (int, float)) and 0 <= v <= 1):
            errs.append("gain.%s 须为 0~1 数值" % name)
    if isinstance(skill, (int, float)) and total and abs(skill - computed) > 0.05:
        errs.append("gain.skill_traceability=%s 与重算 %s 不符(增益须真算,不得编造)" % (skill, computed))
    if g.get("inputs_identical") is False or g.get("permissions_identical") is False:
        errs.append("gain 对照须同输入同权限(inputs_identical/permissions_identical=true)")
    delta = round(skill - base, 4) if isinstance(skill, (int, float)) and isinstance(base, (int, float)) else None
    out = {"ok": not errs, "n_claims": total,
           "computed_skill_traceability": computed,
           "declared_skill_traceability": skill,
           "baseline_traceability": base, "delta_gain": delta,
           "per_claim": [{"claim": c, "supported": s} for c, s in claims],
           "protocol": g.get("protocol"), "command": g.get("command"), "errors": errs}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


CMDS = {"trend_check": cmd_trend_check, "schema": cmd_schema, "yearstats": cmd_yearstats,
        "quote_check": cmd_quote_check, "coverage": cmd_coverage, "gain_report": cmd_gain}

if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] not in CMDS or len(a) < 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(CMDS[a[0]](a[1]))
