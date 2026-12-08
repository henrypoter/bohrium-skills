#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trend.py — R4 趋势分析内核（lit-research / litkit `trend` 子命令）。

来源：competition-p5/dec-research-q3/submission/scripts/trend_tool.py（已验证提交），
本模块将其「年度分布真算 / 拐点区分离散波动 / 主题演化 / 代表作阶段覆盖 / 空白排除证据」
逻辑产品化为信封内核 cmd_trend(env, ns)。

功能（默认只出年度趋势；--themes/--canon/--gaps 追加对应板块）：
  ① 年度分布：按 year 计数，venue_type 分口径（online/published/preprint/unknown
     分别统计 + combined 合并），并注明口径对结论的影响（在线通常早于见刊约 1 年，
     近年见刊计数因滞后系统性偏低）。
  ② 增长速率：逐年环比 (n_y - n_{y-1}) / n_{y-1}，前年为 0 时置 null 并说明；
     combined 与三个分口径并列。
  ③ 拐点检测：连续两年环比 >= +50%（acceleration），或一阶差分由正转负/由负转正
     且两侧 |delta| >= 2（sign flip）；候选必须通过「非单年离散波动」校验——
     (a) 候选年及相邻年计数不得为 0（缺数据伪波动）；
     (b) 前后各两年均值的水平位移方向必须与拐点方向一致。
     每个拐点/被否候选都给出 evidence（前后年份逐年计数）。
  ④ 主题演化（--themes）：每主题按年份的出现/峰值/衰退计数；term_aliases 归一并
     报告术语漂移（同主题不同年代用词）；合并（两主题同峰邻年且共现高）/分裂
     （一主题峰值前后新主题兴起且与其共现，>=2 个新主题为 split，1 个降级为
     split_candidate 并标 unchecked）；阶段划分（起步/增长/成熟/衰退/复兴）每段
     给依据年份与规则。
  ⑤ 代表作（--canon）：citations top10%（手算：按被引降序取前 max(1,round(0.1n))，
     并列按 id 定序）；按阶段（早期 year<=中位年 / 晚期 year>中位年）核对覆盖，
     某阶段有记录却无代表作 -> CANON_COVERAGE_GAP 违例。
  ⑥ 空白（--gaps）：整体 0 计数年份、主题活跃区间内连续 0 计数区段、计数显著
     低于预期（< 1/3 * 期望且期望 >= 2）-> GAP_CLAIM；每个空白必须带排除证据
     （corpus search_log 中「检索式 X 在 Y 库该区间返回 0 条」），无证据 ->
     GAP_WITHOUT_EVIDENCE 违例（检索遗漏而非真空白）。

corpus JSONL 行格式：{id,title,year,venue_type,themes[],citations,authors}；
另允许元数据行（无 id/title/year/themes 且含 term_aliases 和/或 search_log）：
  {"term_aliases": {"canonical": ["alias1", ...]} 或 {"alias": "canonical"},
   "search_log": [{"query","database","theme","year_range":[a,b],"returned":0}]}
也兼容整个文件是一个 JSON 数组，或 {"records": [...], "term_aliases": ..., "search_log": ...}。

铁律：纯标准库；绝不裸异常；每个结论带可核对 evidence；计数真算。
"""
import json
import math
import os
import re
import statistics

from .envelope import (FigkitError, add_violation, bind_artifact,  # noqa: F401
                       fail_command, mark_unchecked, read_json)

MODULE_VERSION = "1.0.0"

YEAR_MIN, YEAR_MAX = 1800, 2100
VENUE_TYPES = ("online", "published", "preprint")
GROWTH_INFLECTION_THRESHOLD = 0.5   # 连续两年环比 >= +50% 视为加速拐点候选
SIGN_FLIP_MIN_DELTA = 2             # 由正转负/由负转正要求两侧 |delta| >= 2（仿 trend_tool）
LOW_COUNT_FACTOR = 1.0 / 3.0        # 计数 < 1/3 * 期望 且 期望 >= 2 -> 显著低于预期
LOW_COUNT_MIN_EXPECTED = 2.0
CANON_TOP_RATIO = 0.10              # 代表作口径：citations top 10%
MERGE_PEAK_GAP = 1                  # 合并：峰值年相差 <= 1
MERGE_MIN_COOCCUR = 2               # 合并：共现记录 >= 2 且 >= 50% 较小主题
MERGE_MIN_COOCCUR_RATIO = 0.5
SPLIT_CHILD_WINDOW = (-1, 2)        # 分裂：新主题首现年 ∈ [父峰年-1, 父峰年+2]

_YEAR_RE = re.compile(r"^\s*(\d{4})\s*$")


# ================================================================ 输入解析

def _read_corpus(path):
    """读 corpus（JSONL 或 JSON 数组）。返回 (records, meta)。

    meta = {"term_aliases": {...}, "search_log": [...]}。所有错误 -> FigkitError。
    """
    if not path:
        fail_command("INPUT_NOT_FOUND",
                     "trend 需要 --corpus <corpus.jsonl>（或位置参数给出）",
                     {"hint": "每行一条文献: {id,title,year,venue_type,themes,citations,authors}"})
    if not os.path.exists(path):
        fail_command("INPUT_NOT_FOUND", "%s does not exist" % path, {"path": path})
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (path, exc), {"path": path})
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        fail_command("ENCODING_UNKNOWN", "%s is not valid UTF-8" % path, {"path": path})

    meta = {"term_aliases": {}, "search_log": []}
    items = None
    stripped = text.strip()
    if stripped:
        try:
            whole = json.loads(stripped)
        except ValueError:
            whole = None
        if isinstance(whole, list):
            items = whole
        elif isinstance(whole, dict) and isinstance(whole.get("records"), list):
            items = whole["records"]
            _merge_meta(meta, whole)
    if items is None:
        # JSONL：逐行解析；坏行 -> JSON_INVALID（带行号，绝不 traceback）
        items = []
        for ln, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except ValueError as exc:
                fail_command("JSON_INVALID",
                             "%s line %d is not valid JSON: %s" % (path, ln, exc),
                             {"path": path, "line": ln})
            if _is_meta_line(obj):
                _merge_meta(meta, obj)
            else:
                items.append(obj)
    records, skipped = [], 0
    for i, obj in enumerate(items):
        if isinstance(obj, dict):
            records.append(obj)
        else:
            skipped += 1
    if not records:
        fail_command("EMPTY_CORPUS",
                     "%s 没有任何文献记录（%d 个非对象行被跳过）" % (path, skipped),
                     {"path": path, "skipped_non_object_lines": skipped})
    if skipped:
        meta["skipped_non_object_lines"] = skipped
    return records, meta


def _is_meta_line(obj):
    return (isinstance(obj, dict)
            and not any(k in obj for k in ("id", "title", "year", "themes", "citations"))
            and ("term_aliases" in obj or "search_log" in obj))


def _merge_meta(meta, obj):
    ta = obj.get("term_aliases")
    if isinstance(ta, dict):
        meta["term_aliases"].update(ta)
    sl = obj.get("search_log")
    if isinstance(sl, list):
        meta["search_log"].extend(e for e in sl if isinstance(e, dict))


def _parse_year(v):
    """返回 int 年或 None（缺/坏年份不编造，调用方记 unknown）。"""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        y = v
    elif isinstance(v, str):
        m = _YEAR_RE.match(v)
        if not m:
            return None
        y = int(m.group(1))
    else:
        return None
    return y if YEAR_MIN <= y <= YEAR_MAX else None


def _parse_citations(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)) and v >= 0 and math.isfinite(v):
        return float(v)
    return None


def _norm_venue(v):
    s = str(v or "").strip().casefold()
    return s if s in VENUE_TYPES else "unknown"


def _build_alias_map(term_aliases):
    """接受 {canonical: [aliases]} 或 {alias: canonical} 两种方向，返回
    casefold(surface) -> canonical。canonical 本身也映射到自身。"""
    amap = {}
    for k, v in (term_aliases or {}).items():
        if isinstance(v, list):
            canon = str(k).strip()
            surfaces = [canon] + [str(a).strip() for a in v]
        else:
            canon = str(v).strip()
            surfaces = [str(k).strip(), canon]
        for s in surfaces:
            if s:
                amap[s.casefold()] = canon
    return amap


def _norm_records(env, records, alias_map):
    """规范化记录。坏年份/坏被引不补造：记 unknown / None 并 mark_unchecked。"""
    out, unknown_year, bad_citations = [], 0, 0
    for i, r in enumerate(records):
        rid = str(r.get("id") or r.get("doi") or "rec[%d]" % i)
        year = _parse_year(r.get("year"))
        if year is None:
            unknown_year += 1
        cits = _parse_citations(r.get("citations"))
        if r.get("citations") is not None and cits is None:
            bad_citations += 1
        raw_themes = []
        th = r.get("themes")
        if isinstance(th, list):
            raw_themes = [str(t).strip() for t in th if str(t).strip()]
        elif isinstance(th, str) and th.strip():
            raw_themes = [th.strip()]
        themes = []
        for t in raw_themes:
            canon = alias_map.get(t.casefold(), t)
            if canon not in themes:
                themes.append(canon)
        out.append({"id": rid, "year": year, "venue_type": _norm_venue(r.get("venue_type")),
                    "themes": themes, "raw_themes": raw_themes, "citations": cits,
                    "title": str(r.get("title") or "")})
    if unknown_year:
        mark_unchecked(env, "records_without_valid_year",
                       "%d 条记录 year 缺失/非法/超出 %d-%d，未计入年度分布（不补造）"
                       % (unknown_year, YEAR_MIN, YEAR_MAX))
    if bad_citations:
        mark_unchecked(env, "records_without_valid_citations",
                       "%d 条记录 citations 非数值/为负，未计入代表作分位数" % bad_citations)
    return out


# ================================================================ ①② 年度分布与增速

def _yearly_distribution(recs):
    """返回 (span, combined{year:n}, by_venue{venue:{year:n}})。span 覆盖 min..max 全部年份（含 0）。"""
    years = [r["year"] for r in recs if r["year"] is not None]
    span = list(range(min(years), max(years) + 1))
    combined = {y: 0 for y in span}
    by_venue = {v: {y: 0 for y in span} for v in VENUE_TYPES + ("unknown",)}
    for r in recs:
        if r["year"] is None:
            continue
        combined[r["year"]] += 1
        by_venue[r["venue_type"]][r["year"]] += 1
    return span, combined, by_venue


def _yoy(span, counts):
    """环比增速；前年为 0 -> None（无法定义，不编造）。返回 {str(year): rate|None}。"""
    out = {}
    for a, b in zip(span, span[1:]):
        out[str(b)] = None if counts[a] == 0 else round((counts[b] - counts[a]) / counts[a], 4)
    return out


def _caliber_note(span, by_venue):
    """口径对结论影响：online 通常早于 published；近年 published 因见刊滞后偏低。"""
    note = ("口径说明：online（在线首发）通常早于 published（正式见刊）约 1 年，"
            "preprint 更早但未经同行评审；近 1-2 年 published 计数因见刊滞后系统性偏低，"
            "结论以 combined 口径为主并对照分口径。")
    tail = span[-2:] if len(span) >= 2 else span
    tail_pub = sum(by_venue["published"][y] for y in tail)
    tail_all = sum(sum(by_venue[v][y] for v in VENUE_TYPES + ("unknown",)) for y in tail)
    if tail_all:
        share = round(tail_pub / tail_all, 4)
        note += " 最近 %s 年 published 占比 %.1f%%（%d/%d）。" % (
            "/".join(str(y) for y in tail), share * 100, tail_pub, tail_all)
    return note


# ================================================================ ③ 拐点检测

def _inflections(span, counts):
    """返回 (confirmed, rejected)。confirmed/rejected 均带可核对 evidence。"""
    confirmed, rejected = [], []
    for i in range(1, len(span) - 1):
        y = span[i]
        c_prev, c, c_next = counts[span[i - 1]], counts[y], counts[span[i + 1]]
        g_here = None if c_prev == 0 else (c - c_prev) / c_prev
        g_next = None if c == 0 else (c_next - c) / c
        d1, d2 = c - c_prev, c_next - c
        kind = None
        if (g_here is not None and g_next is not None
                and g_here >= GROWTH_INFLECTION_THRESHOLD
                and g_next >= GROWTH_INFLECTION_THRESHOLD):
            kind = "acceleration"
        elif d1 * d2 < 0 and abs(d1) >= SIGN_FLIP_MIN_DELTA and abs(d2) >= SIGN_FLIP_MIN_DELTA:
            kind = "positive_to_negative" if d1 > 0 else "negative_to_positive"
        if kind is None:
            continue
        win = span[max(0, i - 2):i + 3]
        evidence = {"window_years": win, "window_counts": {str(w): counts[w] for w in win},
                    "yoy_at_year": None if g_here is None else round(g_here, 4),
                    "yoy_next_year": None if g_next is None else round(g_next, 4),
                    "delta_before": d1, "delta_after": d2}
        cand = {"year": y, "type": kind, "evidence": evidence}
        # 校验 a：候选年或相邻年计数为 0 -> 缺数据伪波动（如某年数据被删/未检索到）
        if 0 in (c_prev, c, c_next):
            cand["rejected_reason"] = ("zero_count_adjacent: 候选年或相邻年计数为 0，"
                                       "环比/差分围绕 0 剧烈摆动属离散波动而非趋势拐点")
            rejected.append(cand)
            continue
        # 校验 b：前后各两年均值水平位移方向必须与拐点方向一致（排除单年离散波动）
        before = [counts[w] for w in span[max(0, i - 2):i]]
        after = [counts[w] for w in span[i + 1:i + 3]]
        mb = sum(before) / len(before)
        ma = sum(after) / len(after)
        evidence["before_years"] = span[max(0, i - 2):i]
        evidence["after_years"] = span[i + 1:i + 3]
        evidence["before_mean"] = round(mb, 4)
        evidence["after_mean"] = round(ma, 4)
        if kind in ("acceleration", "negative_to_positive"):
            ok = ma > mb
        else:
            ok = ma < mb
        if ok:
            cand["rule"] = ("连续两年环比>=%.0f%%" % (GROWTH_INFLECTION_THRESHOLD * 100)
                            if kind == "acceleration" else
                            "一阶差分变号且两侧|delta|>=%d" % SIGN_FLIP_MIN_DELTA)
            confirmed.append(cand)
        else:
            cand["rejected_reason"] = ("level_shift_inconsistent: 前后两年均值 %.2f -> %.2f "
                                       "与拐点方向不一致，判定为单年离散波动" % (mb, ma))
            rejected.append(cand)
    return confirmed, rejected


# ================================================================ ④ 主题演化

def _theme_counts(recs):
    """canonical theme -> {year: n}；同时返回 theme -> {raw_surface: [years]}（术语漂移证据）。"""
    counts, surfaces = {}, {}
    for r in recs:
        if r["year"] is None:
            continue
        raw_by_canon = {}
        for t, raw in zip(r["themes"], r["raw_themes"]):
            raw_by_canon.setdefault(t, raw)
        for t in r["themes"]:
            counts.setdefault(t, {})
            counts[t][r["year"]] = counts[t].get(r["year"], 0) + 1
            surf = raw_by_canon.get(t, t)
            surfaces.setdefault(t, {}).setdefault(surf, [])
            if r["year"] not in surfaces[t][surf]:
                surfaces[t][surf].append(r["year"])
    for t in surfaces:
        for s in surfaces[t]:
            surfaces[t][s] = sorted(surfaces[t][s])
    return counts, surfaces


def _theme_stages(cy):
    """阶段划分：起步/增长/成熟/衰退/复兴，每段给依据年份与规则（可复算）。"""
    active = sorted(y for y, c in cy.items() if c > 0)
    if not active:
        return []
    peak = max(cy[y] for y in active)
    peak_year = min(y for y in active if cy[y] == peak)
    half = peak / 2.0
    first, last = active[0], active[-1]
    assigned, rules = {}, {}
    # 起步：自首个活跃年起连续 count <= peak/2（不越过峰年）
    y = first
    while y < peak_year and cy.get(y, 0) <= half:
        assigned[y] = "起步"
        rules["起步"] = "count <= peak*0.5（起步期低产，peak=%d）" % peak
        y += 1
    # 成熟：含峰年的连续 count > peak/2 块（不侵占已指派的起步年）
    ms = peak_year
    while ms - 1 >= first and cy.get(ms - 1, 0) > half and (ms - 1) not in assigned:
        ms -= 1
    me = peak_year
    while me + 1 <= last and cy.get(me + 1, 0) > half:
        me += 1
    for yy in range(ms, me + 1):
        assigned[yy] = "成熟"
    rules["成熟"] = "count > peak*0.5 的含峰连续块（peak=%d @ %d）" % (peak, peak_year)
    # 增长：起步之后、成熟之前有产出的未指派年
    for yy in range(first, ms):
        if yy not in assigned and cy.get(yy, 0) > 0:
            assigned[yy] = "增长"
            rules["增长"] = "起步之后、成熟之前的有产出年份（count 介于二者之间）"
    # 衰退：成熟块之后连续 >=2 个 0<count<=peak/2 的年份（0 计数年属空白分析，不算衰退）
    dec = []
    y = me + 1
    while y <= last and cy.get(y, 0) <= half:
        if cy.get(y, 0) > 0:
            dec.append(y)
        y += 1
    if len(dec) >= 2:
        for yy in dec:
            assigned[yy] = "衰退"
        rules["衰退"] = "成熟后连续 >=2 年 0 < count <= peak*0.5"
    # 复兴：成熟/衰退之后再次出现 count > peak/2 的活跃年
    for yy in range(me + 1, last + 1):
        if yy not in assigned and cy.get(yy, 0) > half:
            assigned[yy] = "复兴"
            rules["复兴"] = "成熟/衰退之后再出现 count > peak*0.5"
    # 压缩为连续段
    stages = []
    for yy in sorted(assigned):
        label = assigned[yy]
        if stages and stages[-1]["stage"] == label and stages[-1]["year_end"] == yy - 1:
            stages[-1]["year_end"] = yy
            stages[-1]["basis"]["counts"][str(yy)] = cy[yy]
        else:
            stages.append({"stage": label, "year_start": yy, "year_end": yy,
                           "basis": {"counts": {str(yy): cy[yy]}, "rule": rules[label]}})
    return stages


def _theme_evolution(env, recs, alias_map):
    tcounts, surfaces = _theme_counts(recs)
    stats = {}
    for t, cy in tcounts.items():
        ys = sorted(y for y, c in cy.items() if c > 0)
        peak = max(cy[y] for y in ys)
        peak_year = min(y for y in ys if cy[y] == peak)
        post = [cy[y] for y in ys if y > peak_year]
        stats[t] = {
            "first_year": ys[0], "last_year": ys[-1],
            "peak_year": peak_year, "peak_count": peak, "n_records": sum(cy.values()),
            "yearly_counts": {str(y): cy.get(y, 0) for y in range(ys[0], ys[-1] + 1)},
            "post_peak_mean": round(sum(post) / len(post), 4) if post else None,
            "declining_after_peak": bool(post) and (sum(post) / len(post)) < peak,
            "stages": _theme_stages(cy),
            "term_surfaces": {s: {"years": yrs, "year_range": [yrs[0], yrs[-1]]}
                              for s, yrs in sorted(surfaces.get(t, {}).items())},
        }
    # 术语漂移：同一 canonical 主题有 >=2 个表层用词且年代不同
    drift = []
    for t, surfs in stats.items():
        if len(surfs["term_surfaces"]) >= 2:
            ranges = {s: v["year_range"] for s, v in surfs["term_surfaces"].items()}
            if len({tuple(v) for v in ranges.values()}) >= 2:
                drift.append({"theme": t, "surfaces": ranges,
                              "evidence": "term_aliases 归一后各表层词出现的年份区间不同",
                              "aliases_source": "corpus term_aliases"})
    # 合并：两主题同峰邻年且共现高
    merges = []
    names = sorted(stats)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            if abs(stats[a]["peak_year"] - stats[b]["peak_year"]) > MERGE_PEAK_GAP:
                continue
            co = [r["id"] for r in recs
                  if a in r["themes"] and b in r["themes"] and r["year"] is not None]
            smaller = min(stats[a]["n_records"], stats[b]["n_records"])
            if len(co) >= MERGE_MIN_COOCCUR and len(co) >= MERGE_MIN_COOCCUR_RATIO * smaller:
                merges.append({"themes": [a, b],
                               "peak_years": {a: stats[a]["peak_year"], b: stats[b]["peak_year"]},
                               "co_count": len(co), "co_records": co,
                               "rule": "峰值年相差<=%d 且共现>=%d 且共现>=%.0f%%*较小主题"
                                       % (MERGE_PEAK_GAP, MERGE_MIN_COOCCUR,
                                          MERGE_MIN_COOCCUR_RATIO * 100)})
    # 分裂/兴起：父主题峰值前后新主题出现且与父共现，父峰后均值下降
    splits = []
    for parent in names:
        ps = stats[parent]
        children = []
        for child in names:
            if child == parent:
                continue
            cs = stats[child]
            lo = ps["peak_year"] + SPLIT_CHILD_WINDOW[0]
            hi = ps["peak_year"] + SPLIT_CHILD_WINDOW[1]
            if not (lo <= cs["first_year"] <= hi and cs["first_year"] > ps["first_year"]):
                continue
            co = [r["id"] for r in recs
                  if parent in r["themes"] and child in r["themes"]
                  and r["year"] is not None and r["year"] <= ps["peak_year"] + 1]
            if co and ps["declining_after_peak"]:
                children.append({"theme": child, "first_year": cs["first_year"],
                                 "co_records_with_parent": co,
                                 "parent_post_peak_mean": ps["post_peak_mean"],
                                 "parent_peak_count": ps["peak_count"]})
        if children:
            etype = "split" if len(children) >= 2 else "split_candidate"
            evt = {"type": etype, "parent": parent, "parent_peak_year": ps["peak_year"],
                   "children": children,
                   "rule": "新主题首现年∈[父峰年%+d,父峰年%+d]且与父共现且父峰后均值<峰计数"
                           % SPLIT_CHILD_WINDOW}
            if etype == "split_candidate":
                evt["note"] = "仅 1 个新主题兴起；分裂通常产生>=2 个新主题，降级为候选"
                mark_unchecked(env, "split_candidate:%s" % parent,
                               "仅检出 1 个峰后新主题（%s），需人工确认是分裂还是单个子主题兴起"
                               % children[0]["theme"])
            splits.append(evt)
    return {"themes": stats, "term_drift": drift, "merge_candidates": merges,
            "split_events": splits,
            "term_aliases_applied": bool(alias_map)}


# ================================================================ ⑤ 代表作覆盖

def _canon(env, recs):
    cited = [r for r in recs if r["citations"] is not None]
    years = sorted(r["year"] for r in recs if r["year"] is not None)
    median_year = statistics.median(years)
    if not cited:
        mark_unchecked(env, "canon", "全部记录缺 citations，无法计算 top10% 代表作")
        return {"median_year": median_year, "works": [], "note": "no citations available"}
    n = len(cited)
    k = max(1, int(round(CANON_TOP_RATIO * n)))
    ranked = sorted(cited, key=lambda r: (-r["citations"], r["id"]))
    works = ranked[:k]
    threshold = works[-1]["citations"]
    for w in works:
        w["stage"] = "early" if w["year"] <= median_year else "late"
    stages = {"early": [w for w in works if w["stage"] == "early"],
              "late": [w for w in works if w["stage"] == "late"]}
    for stage_name, cond in (("early", lambda y: y <= median_year),
                             ("late", lambda y: y > median_year)):
        n_stage = sum(1 for r in recs if r["year"] is not None and cond(r["year"]))
        if n_stage and not stages[stage_name]:
            add_violation(env, "CANON_COVERAGE_GAP", target=stage_name,
                          expected="该阶段（%s，n=%d）至少有 1 篇 top10%% 代表作"
                                   % (("year<=%.1f" % median_year) if stage_name == "early"
                                      else ("year>%.1f" % median_year), n_stage),
                          actual="0 篇",
                          locator="canon.works",
                          detail="top10% 全部落在另一阶段，需人工补选代表作并说明口径")
    return {"criteria": "citations top%d%%（n=%d 取前 %d 篇，降序，并列按 id 定序）"
                        % (int(CANON_TOP_RATIO * 100), n, k),
            "threshold_citations": threshold, "median_year": median_year,
            "stage_rule": "early: year<=中位年；late: year>中位年",
            "n_stage_records": {
                "early": sum(1 for r in recs if r["year"] is not None and r["year"] <= median_year),
                "late": sum(1 for r in recs if r["year"] is not None and r["year"] > median_year)},
            "works": [{"id": w["id"], "year": w["year"], "citations": w["citations"],
                       "stage": w["stage"], "title": w["title"]} for w in works]}


# ================================================================ ⑥ 空白分析

def _gap_evidence(gap, search_log):
    """在 search_log 中找排除证据：主题匹配（或条目不限主题）且 year_range 覆盖空白区间
    且 returned==0。返回匹配的日志条目或 None。"""
    for e in search_log:
        yr = e.get("year_range")
        if not (isinstance(yr, list) and len(yr) == 2):
            continue
        et = e.get("theme")
        if et and str(et).casefold() != str(gap.get("theme") or "").casefold():
            continue
        if gap.get("theme") is None and et:
            continue  # 整体空白不接受限定主题的检索日志
        if int(yr[0]) <= gap["year_start"] and int(yr[1]) >= gap["year_end"] \
                and e.get("returned") == 0:
            return e
    return None


def _gaps(env, recs, span, combined, search_log):
    gaps = []
    # 整体 0 计数年
    zero_years = [y for y in span if combined[y] == 0]
    if zero_years:
        gaps.append({"claim": "GAP_CLAIM", "kind": "overall_zero_years", "theme": None,
                     "year_start": min(zero_years), "year_end": max(zero_years),
                     "zero_years": zero_years,
                     "detail": "combined 口径下该年份区间计数为 0"})
    # 每主题活跃区间内的连续 0 计数区段 + 显著低于预期年
    tcounts, _ = _theme_counts(recs)
    for t in sorted(tcounts):
        cy = tcounts[t]
        ys = sorted(y for y, c in cy.items() if c > 0)
        if len(ys) < 2:
            continue
        full = list(range(ys[0], ys[-1] + 1))
        run = []
        for y in full + [None]:
            if y is not None and cy.get(y, 0) == 0:
                run.append(y)
            else:
                if run:
                    gaps.append({"claim": "GAP_CLAIM", "kind": "theme_zero_hole", "theme": t,
                                 "year_start": run[0], "year_end": run[-1],
                                 "detail": "主题 %s 活跃区间（%d-%d）内连续 0 计数"
                                           % (t, ys[0], ys[-1])})
                    run = []
        expected = sum(cy.values()) / len(full)
        if expected >= LOW_COUNT_MIN_EXPECTED:
            for y in full[1:-1]:  # 首末年低产属起步/衰退常态，不报空白
                c = cy.get(y, 0)
                if 0 < c < LOW_COUNT_FACTOR * expected:
                    gaps.append({"claim": "GAP_CLAIM", "kind": "theme_low_count", "theme": t,
                                 "year_start": y, "year_end": y, "count": c,
                                 "expected": round(expected, 4),
                                 "detail": "计数 %d < 1/3 * 期望 %.2f" % (c, expected)})
    # 排除证据核对：无证据的空白 -> GAP_WITHOUT_EVIDENCE（检索遗漏而非真空白）
    for g in gaps:
        ev = _gap_evidence(g, search_log)
        if ev:
            g["exclusion_evidence"] = {
                "query": ev.get("query"), "database": ev.get("database"),
                "year_range": ev.get("year_range"), "returned": ev.get("returned"),
                "source": "corpus search_log"}
            g["status"] = "evidenced"
        else:
            g["status"] = "unevidenced"
            add_violation(env, "GAP_WITHOUT_EVIDENCE",
                          target="%s %d-%d" % (g.get("theme") or "overall",
                                               g["year_start"], g["year_end"]),
                          expected="空白须有排除证据（search_log：检索式 X 在 Y 库该区间返回 0 条）",
                          actual="无匹配 search_log 条目",
                          locator="gaps",
                          detail="可能是检索遗漏而非真空白；补检索并把检索式/库/返回数写入 corpus search_log 后重跑")
    return gaps


# ================================================================ 主命令

def cmd_trend(env, ns):
    """litkit trend：年度分布/增速/拐点（默认）+ --themes/--canon/--gaps。"""
    corpus_path = getattr(ns, "corpus", None) or (getattr(ns, "paths", None) or [None])[0]
    out_path = getattr(ns, "out", None) or "trend.json"
    records_raw, meta = _read_corpus(corpus_path)
    alias_map = _build_alias_map(meta.get("term_aliases"))
    recs = _norm_records(env, records_raw, alias_map)
    valid = [r for r in recs if r["year"] is not None]
    if not valid:
        fail_command("EMPTY_CORPUS",
                     "corpus 中没有任何带合法年份的记录，无法计算年度分布",
                     {"path": corpus_path, "n_records": len(recs)})

    # ① 年度分布（三口径 + 合并）+ 口径说明
    span, combined, by_venue = _yearly_distribution(recs)
    caliber_note = _caliber_note(span, by_venue)
    # ② 增长速率（标注口径）
    growth = {"combined": _yoy(span, combined),
              "by_venue_type": {v: _yoy(span, by_venue[v]) for v in VENUE_TYPES},
              "note": "环比=(n_y-n_{y-1})/n_{y-1}；前一年为 0 时置 null。"
                      "口径影响：online 口径的增速拐点通常早于 published 约 1 年。"}
    # ③ 拐点（combined 口径，区分离散波动）
    confirmed, rejected = _inflections(span, combined)

    result = {
        "corpus": os.path.abspath(corpus_path),
        "n_records": len(recs), "n_records_valid_year": len(valid),
        "year_range": [span[0], span[-1]],
        "yearly_distribution": {
            "combined": {str(y): combined[y] for y in span},
            "by_venue_type": {v: {str(y): by_venue[v][y] for y in span}
                              for v in VENUE_TYPES + ("unknown",)},
            "caliber_note": caliber_note},
        "growth": growth,
        "inflection_points": confirmed,
        "rejected_candidates": rejected,
        "inflection_rule": ("候选：连续两年环比>=%.0f%% 或差分变号(|delta|>=%d)；"
                            "确认须通过 (a) 相邻年无 0 计数 (b) 前后两年均值位移方向一致"
                            % (GROWTH_INFLECTION_THRESHOLD * 100, SIGN_FLIP_MIN_DELTA)),
    }

    # ④ 主题演化
    if getattr(ns, "themes", False):
        result["theme_evolution"] = _theme_evolution(env, recs, alias_map)
        if not meta.get("term_aliases"):
            mark_unchecked(env, "term_drift",
                           "corpus 未提供 term_aliases 元数据行，术语漂移无法识别"
                           "（同主题不同年代用词会被当作不同主题）")
    # ⑤ 代表作
    if getattr(ns, "canon", False):
        result["canon"] = _canon(env, recs)
    # ⑥ 空白
    if getattr(ns, "gaps", False):
        result["gaps"] = _gaps(env, recs, span, combined, meta.get("search_log") or [])
        if not meta.get("search_log"):
            mark_unchecked(env, "search_log",
                           "corpus 未提供 search_log 元数据行，任何 GAP_CLAIM 都无法附排除证据")

    # 输出 trend.json 并绑定哈希
    try:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(result, ensure_ascii=False, indent=2))
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write %s: %s" % (out_path, exc),
                     {"path": out_path})
    bind_artifact(env, out_path)

    env["metrics"] = {
        "n_records": len(recs), "year_range": [span[0], span[-1]],
        "n_inflection_points": len(confirmed),
        "inflection_years": [c["year"] for c in confirmed],
        "n_rejected_candidates": len(rejected),
        "n_themes": len(result.get("theme_evolution", {}).get("themes", {})) or None,
        "n_canon_works": len(result.get("canon", {}).get("works", [])) or None,
        "n_gaps": len(result.get("gaps", [])) if "gaps" in result else None,
    }
    env["summary"] = (
        "%d records (%d-%d); %d inflection point(s)%s; see %s"
        % (len(recs), span[0], span[-1], len(confirmed),
           (" " + ",".join(str(c["year"]) for c in confirmed)) if confirmed else "",
           out_path))
    env["next_actions"] = [
        "人工抽查 trend.json 中 inflection_points[].evidence 的逐年计数，与原始检索结果逐年核对。",
        "三口径结论分歧时（online/published/preprint），按 caliber_note 以 combined 为准并在报告中注明口径。",
        "split_candidate / 阶段划分 / 术语漂移属候选结论，需人工阅读原文确认后写入综述。",
        "若命中 GAP_WITHOUT_EVIDENCE：对该主题/年份区间补做检索，把检索式、数据库、返回数写入 corpus search_log 元数据行后重跑 --gaps。",
        "若命中 CANON_COVERAGE_GAP：人工在该阶段补选代表作（注明入选口径，不只看总被引）后重跑 --canon。",
    ]
    return env
