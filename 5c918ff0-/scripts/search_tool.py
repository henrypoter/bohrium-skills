#!/usr/bin/env python3
"""科研检索工具 v3：多库联合检索全流程机检。纯标准库。

命令:
  dedup     <records.json>          精确键去重 + 近似标题候选合并组（预印本/正式版）
  normalize <records.json>          跨库字段标准化（作者/年/DOI/类型），区分缺失与未知，报各库字段覆盖率
  merge     <records.json>          重复组合并：字段取值按库优先级，冲突记录不静默吞掉，逐字段留来源
  trace     <result.json>           来源回溯链校验：记录→查询→库一致，原始响应片段与字段来源齐备
  audit     <result.json>           PRISMA 式计数闭合审计，不闭合返回 1
  agreement <pairs.json>            双人独立标注一致率与 Cohen's kappa，列分歧
  gain      <baseline.json> <skill.json>  同案例同输入的增益对照（κ/判定变化/计数差），不公平对照返回 1
  degrade   <result.json>           失败降级校验：声明的库零记录必须有 unresolved 说明，不允许静默缺口
  schema    <result.json>           交付契约校验（协议/理由码/依据片段/计数）
"""
import json
import re
import sys
import unicodedata

STATUSES = {"pass", "issues", "partial", "failed"}
DECISIONS = {"include", "exclude", "maybe"}


def _norm_title(s):
    s = unicodedata.normalize("NFKC", str(s or "")).lower()
    s = re.sub(r"[^\w\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _norm_author(s):
    s = str(s or "").strip()
    if not s:
        return ""
    first = re.split(r"[;,]", s)[0].strip()
    return first.split()[-1].lower() if first else ""


def _exact_key(r):
    doi = (r.get("doi") or "").strip().lower()
    if doi:
        return ("doi", doi)
    arx = (r.get("arxiv") or "").strip().lower()
    if arx:
        return ("arxiv", arx)
    t, a, y = _norm_title(r.get("title")), _norm_author(r.get("authors")), str(r.get("year") or "").strip()
    if t and a and y:
        return ("title", "%s|%s|%s" % (t, a, y))
    return ("title", t) if t else ("none", str(r.get("id", "")))


def _tokens(s):
    return {w for w in _norm_title(s).split() if len(w) > 2}


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def cmd_dedup(path):
    try:
        recs = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "error": "json 解析失败: %s" % e}, ensure_ascii=False))
        return 1
    if isinstance(recs, dict):
        recs = recs.get("records", [])
    groups = {}
    for i, r in enumerate(recs):
        groups.setdefault(_exact_key(r), []).append(r.get("id") or r.get("title", "")[:40])
    exact_dup = [{"key": k[1], "members": ms} for k, ms in groups.items() if len(ms) > 1]

    # 近似候选：不同精确键、同年、标题 Jaccard>=0.55 -> 预印本/正式版候选，交由人工裁决，不自动合并
    near = []
    keys = list(groups)
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            ra = next(r for r in recs if (r.get("id") or r.get("title", "")[:40]) == groups[keys[i]][0])
            rb = next(r for r in recs if (r.get("id") or r.get("title", "")[:40]) == groups[keys[j]][0])
            if str(ra.get("year")) != str(rb.get("year")):
                continue
            sim = _jaccard(_tokens(ra.get("title")), _tokens(rb.get("title")))
            if sim >= 0.55:
                near.append({"a": groups[keys[i]][0], "b": groups[keys[j]][0],
                             "title_jaccard": round(sim, 3),
                             "reason": "标题近似且同年：疑预印本/正式版，需人工确认",
                             "doi_a": ra.get("doi") or "", "doi_b": rb.get("doi") or ""})
    print(json.dumps({"ok": True, "input": len(recs), "unique_exact": len(groups),
                      "exact_duplicate_groups": len(exact_dup), "exact_detail": exact_dup,
                      "near_duplicate_candidates": near}, ensure_ascii=False))
    return 0


# ---------- 字段标准化（方向2：字段标准化，区分缺失与未知） ----------

TYPE_MAP = {
    "journal": "journal", "journal-article": "journal", "article": "journal",
    "preprint": "preprint", "review": "review", "systematic-review": "review",
    "comment": "comment", "editorial": "comment", "letter": "comment",
    "conference": "conference", "proceedings": "conference", "proceedings-article": "conference",
}
PLACEHOLDERS = {"unknown", "n/a", "na", "none", "null", "-", "--", "?", "不详", "未知"}
NORM_FIELDS = ("title", "authors", "year", "doi", "type")


def _is_placeholder(v):
    return str(v or "").strip().lower() in PLACEHOLDERS


def _norm_doi(v):
    v = str(v or "").strip().lower()
    for p in ("https://doi.org/", "http://doi.org/", "doi.org/", "doi:"):
        if v.startswith(p):
            v = v[len(p):]
    return v


def _norm_year(v):
    m = re.search(r"(19|20)\d{2}", str(v or ""))
    return m.group(0) if m else ""


def _load_records(path):
    recs = json.load(open(path, encoding="utf-8"))
    if isinstance(recs, dict):
        recs = recs.get("records", [])
    return recs


def cmd_normalize(path):
    try:
        recs = _load_records(path)
    except Exception as e:
        print(json.dumps({"ok": False, "error": "json 解析失败: %s" % e}, ensure_ascii=False))
        return 1
    out, cov = [], {}
    for r in recs:
        nr = dict(r)
        raw_type = r.get("type") or r.get("version")
        vals = {"title": r.get("title"), "authors": r.get("authors"),
                "year": r.get("year"), "doi": r.get("doi"), "type": raw_type}
        status = {}
        for f in NORM_FIELDS:
            v = vals.get(f)
            if v is None or str(v).strip() == "":
                status[f] = "missing"      # 缺失：源库本就没给
            elif _is_placeholder(v):
                status[f] = "unknown"      # 未知：给了占位符，不等于缺失
            else:
                status[f] = "ok"
        if status["doi"] == "ok":
            nr["doi"] = _norm_doi(nr.get("doi"))
        if status["year"] == "ok":
            nr["year"] = _norm_year(nr.get("year"))
        if status["type"] == "ok":
            nr["type"] = TYPE_MAP.get(str(raw_type).strip().lower(), "unknown")
            if nr["type"] == "unknown":
                status["type"] = "unknown"
        nr["field_status"] = status
        out.append(nr)
        db = str(r.get("source") or "(unknown)")
        c = cov.setdefault(db, {f: [0, 0] for f in NORM_FIELDS})
        for f in NORM_FIELDS:
            c[f][1] += 1
            if status[f] == "ok":
                c[f][0] += 1
    cov_out = {db: {f: "%d/%d" % (v[0], v[1]) for f, v in fields.items()}
               for db, fields in cov.items()}
    print(json.dumps({"ok": True, "input": len(recs), "normalized": out,
                      "field_coverage": cov_out,
                      "note": "missing=源库未提供；unknown=占位符或无法映射，二者不得混同"},
                     ensure_ascii=False))
    return 0


# ---------- 合并（方向4：字段取值优先级 + 冲突消解，稳定可重复） ----------

SOURCE_PRIORITY = ["crossref", "publisher", "pubmed", "europepmc", "scopus",
                   "webofscience", "cnki", "arxiv", "biorxiv"]
SKIP_MERGE_FIELDS = {"id", "source", "merged_from", "sources", "field_sources",
                     "conflicts", "field_status"}


def _prio(pair):
    idx, r = pair
    s = str(r.get("source") or "").lower()
    return (SOURCE_PRIORITY.index(s) if s in SOURCE_PRIORITY else len(SOURCE_PRIORITY), idx)


def cmd_merge(path):
    try:
        recs = _load_records(path)
    except Exception as e:
        print(json.dumps({"ok": False, "error": "json 解析失败: %s" % e}, ensure_ascii=False))
        return 1
    groups, order = {}, []
    for i, r in enumerate(recs):
        k = _exact_key(r)
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append((i, r))
    out, n_conf, n_merged = [], 0, 0
    for k in order:
        members = sorted(groups[k], key=_prio)  # 确定性：库优先级 + 原始顺序
        fields = []
        for _, r in members:
            for f in r:
                if f not in fields:
                    fields.append(f)
        base, field_sources, conflicts = {}, {}, []
        for f in fields:
            if f in SKIP_MERGE_FIELDS:
                continue
            vals = [(str(r.get("source") or "?"), r[f]) for _, r in members
                    if r.get(f) not in (None, "")]
            if not vals:
                continue
            base[f] = vals[0][1]
            field_sources[f] = vals[0][0]
            distinct = {json.dumps(v, ensure_ascii=False, sort_keys=True) for _, v in vals}
            if len(distinct) > 1:
                conflicts.append({"field": f, "winner": vals[0][1], "winner_source": vals[0][0],
                                  "alternatives": {s: v for s, v in vals[1:]},
                                  "rule": "按库优先级取第一个非空值；冲突不静默吞掉，已记录待人工复核"})
        base["id"] = members[0][1].get("id")
        base["source"] = members[0][1].get("source")
        if len(members) > 1:
            n_merged += 1
            base["merged_from"] = [r.get("id") for _, r in members]
            base["sources"] = sorted({str(r.get("source") or "?") for _, r in members})
        base["field_sources"] = field_sources
        if conflicts:
            base["conflicts"] = conflicts
            n_conf += len(conflicts)
        out.append(base)
    print(json.dumps({"ok": True, "input": len(recs), "output": len(out),
                      "merged_groups": n_merged, "conflicts_total": n_conf,
                      "records": out}, ensure_ascii=False))
    return 0


# ---------- 来源回溯（方向5：库—查询—原始响应—字段来源 逐条可核对） ----------

TRACE_KEY_FIELDS = ("title", "authors", "year")


def cmd_trace(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    errs = []
    qids = {q.get("id"): q for q in d.get("queries", [])}
    for i, r in enumerate(d.get("records", [])):
        rid = r.get("id") or i
        qid = r.get("source_query_id")
        if not qid or qid not in qids:
            errs.append("records[%s] source_query_id 缺失或指向不存在的查询" % rid)
        else:
            qdb = str(qids[qid].get("database") or "").lower()
            if qdb and str(r.get("source") or "").lower() != qdb:
                errs.append("records[%s] source(%s) 与查询 %s 的库(%s) 不一致"
                            % (rid, r.get("source"), qid, qids[qid].get("database")))
        if not str(r.get("raw_snippet") or "").strip():
            errs.append("records[%s] 缺原始响应片段 raw_snippet" % rid)
        fs = r.get("field_sources") or {}
        for f in TRACE_KEY_FIELDS:
            if f not in fs:
                errs.append("records[%s] field_sources 缺字段 %s 的来源" % (rid, f))
        if r.get("doi") and "doi" not in fs:
            errs.append("records[%s] field_sources 缺 doi 来源" % rid)
    print(json.dumps({"ok": not errs, "checked": len(d.get("records", [])),
                      "errors": errs}, ensure_ascii=False))
    return 0 if not errs else 1


# ---------- 增益对照（使用增益：同案例同输入的公平对照） ----------

def cmd_gain(paths):
    if len(paths) != 2:
        print(json.dumps({"ok": False, "errors": ["用法: gain <baseline.json> <skill.json>"]},
                         ensure_ascii=False))
        return 2
    try:
        b = json.load(open(paths[0], encoding="utf-8"))
        s = json.load(open(paths[1], encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    errs = []
    if b.get("case_id") != s.get("case_id"):
        errs.append("case_id 不一致：%s vs %s（非同案例，对照无效）"
                    % (b.get("case_id"), s.get("case_id")))
    br = (b.get("counts") or {}).get("records_raw")
    sr = (s.get("counts") or {}).get("records_raw")
    if br != sr:
        errs.append("records_raw 不一致：%s vs %s（非同输入，对照无效）" % (br, sr))
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False))
        return 1

    def dec_map(d):
        m = {}
        for x in d.get("screening", []):
            m[x.get("record_id")] = x.get("decision")
        return m

    def met(d):
        ag, c = d.get("agreement") or {}, d.get("counts") or {}
        return {"kappa": ag.get("cohen_kappa"),
                "decision_agreement": ag.get("decision_agreement"),
                "records_dedup": c.get("records_dedup"), "maybe": c.get("maybe")}

    bm, sm = dec_map(b), dec_map(s)
    changes = sorted(rid for rid in bm if rid in sm and bm[rid] != sm[rid])
    mb, ms = met(b), met(s)
    delta = {k: round(ms[k] - mb[k], 4) for k in mb
             if isinstance(mb[k], (int, float)) and isinstance(ms[k], (int, float))}
    print(json.dumps({"ok": True, "same_case": True, "same_input": True,
                      "baseline": mb, "skill": ms, "delta": delta,
                      "decision_changes": changes,
                      "note": "decision_changes 中每条记录即增益可指认的具体证据"},
                     ensure_ascii=False))
    return 0


# ---------- 失败降级（方向6：声明的库零记录必须说明，不允许静默缺口） ----------

def cmd_degrade(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    errs = []
    declared = [str(x) for x in (d.get("databases") or d.get("sources") or [])]
    for q in d.get("queries", []):
        if q.get("database") and str(q["database"]) not in declared:
            declared.append(str(q["database"]))
    rec_db = {}
    for r in d.get("records", []):
        k = str(r.get("source") or "").lower()
        rec_db[k] = rec_db.get(k, 0) + 1
    unres = d.get("unresolved") or []
    unres_dbs = set()
    for i, u in enumerate(unres):
        if isinstance(u, dict) and u.get("database") and str(u.get("reason") or "").strip():
            unres_dbs.add(str(u["database"]).lower())
        else:
            errs.append("unresolved[%d] 缺 database 或 reason" % i)
    for db in declared:
        if rec_db.get(db.lower(), 0) == 0 and db.lower() not in unres_dbs:
            errs.append("库 %s 零记录且无 unresolved 说明（静默缺口，不允许）" % db)
    print(json.dumps({"ok": not errs, "declared_dbs": declared,
                      "records_per_db": rec_db, "unresolved": unres,
                      "errors": errs}, ensure_ascii=False))
    return 0 if not errs else 1


def cmd_audit(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    c = d.get("counts") or {}
    scr = d.get("screening") or []
    dec = {k: sum(1 for s in scr if s.get("decision") == k) for k in DECISIONS}
    raw = int(c.get("records_raw") or 0)
    ded = int(c.get("records_dedup") or 0)
    rows, errs = [], []
    rows.append(("raw→dedup", raw, ded, "去重不应增加记录"))
    if ded > raw:
        errs.append("去重后(%d) > 原始(%d)" % (ded, raw))
    rows.append(("dedup→screened", ded, sum(dec.values()), "每条去重后记录都应有判定"))
    if sum(dec.values()) != ded:
        errs.append("筛选合计(%d) != 去重后(%d)" % (sum(dec.values()), ded))
    if (c.get("included") is not None and int(c.get("included")) != dec["include"]):
        errs.append("counts.included(%s) != 实际 include(%d)" % (c.get("included"), dec["include"]))
    # 每条 include/exclude 必须有理由码与依据片段
    for i, s in enumerate(scr):
        if s.get("decision") in ("include", "exclude") and not (s.get("reason_code") and s.get("evidence_snippet")):
            errs.append("screening[%d] 缺理由码或依据片段" % i)
    # 理由码必须在使用字典内，且族别与判定方向一致（I=纳入码，E=排除码）
    rcd = d.get("reason_code_dict") or {}
    for i, s in enumerate(scr):
        rc = s.get("reason_code") or ""
        if rcd and rc and rc not in rcd:
            errs.append("screening[%d] 理由码 %s 不在字典内" % (i, rc))
        dv = s.get("decision")
        if rc[:1].upper() == "I" and dv == "exclude":
            errs.append("screening[%d] 用纳入码 %s 却判 exclude（码族与判定方向矛盾）" % (i, rc))
        if rc[:1].upper() == "E" and dv == "include":
            errs.append("screening[%d] 用排除码 %s 却判 include（码族与判定方向矛盾）" % (i, rc))
    table = [{"step": r[0], "input": r[1], "output": r[2], "note": r[3]} for r in rows]
    print(json.dumps({"ok": not errs, "closure_table": table, "decisions": dec, "errors": errs},
                     ensure_ascii=False))
    return 0 if not errs else 1


def cmd_agreement(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "error": "json 解析失败: %s" % e}, ensure_ascii=False))
        return 1
    pairs = d.get("pairs", d if isinstance(d, list) else [])
    pairs = [p for p in pairs if p.get("a") and p.get("b")]
    n = len(pairs)
    if n == 0:
        print(json.dumps({"ok": False, "error": "无有效 pairs"}, ensure_ascii=False))
        return 1
    agree = sum(1 for p in pairs if p["a"].get("decision") == p["b"].get("decision"))
    po = agree / float(n)
    cats = sorted({p["a"].get("decision") for p in pairs} | {p["b"].get("decision") for p in pairs})
    pe = 0.0
    for k in cats:
        pa = sum(1 for p in pairs if p["a"].get("decision") == k) / float(n)
        pb = sum(1 for p in pairs if p["b"].get("decision") == k) / float(n)
        pe += pa * pb
    kappa = 0.0 if pe == 1 else (po - pe) / (1 - pe)
    # 同为 include 时理由码一致性
    both_inc = [p for p in pairs if p["a"].get("decision") == p["b"].get("decision") == "include"]
    rc_ag = sum(1 for p in both_inc if p["a"].get("reason_code") == p["b"].get("reason_code"))
    disagree = [{"record_id": p.get("record_id"), "a": p["a"], "b": p["b"],
                 "type": "decision" if p["a"].get("decision") != p["b"].get("decision") else "reason_code"}
                for p in pairs
                if p["a"].get("decision") != p["b"].get("decision")
                or (p["a"].get("decision") == p["b"].get("decision") == "include"
                    and p["a"].get("reason_code") != p["b"].get("reason_code"))]
    print(json.dumps({"ok": True, "n": n, "decision_agreement": round(po, 4),
                      "cohen_kappa": round(kappa, 4),
                      "reason_code_agreement_on_includes": round(rc_ag / len(both_inc), 4) if both_inc else None,
                      "disagreements": disagree}, ensure_ascii=False))
    return 0


def cmd_schema(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    if not isinstance(d, dict):
        print(json.dumps({"ok": False, "errors": ["顶层必须是对象"]}, ensure_ascii=False))
        return 1
    errs = []
    for k in ("case_id", "status", "research_question", "queries", "records",
              "screening", "counts", "coverage", "sources", "uncertainty", "change_log"):
        if k not in d:
            errs.append("缺顶层字段 %s" % k)
    if d.get("status") not in STATUSES:
        errs.append("status 非法: %s" % d.get("status"))
    for i, q in enumerate(d.get("queries", [])):
        for k in ("id", "query", "database", "run_date"):
            if k not in q:
                errs.append("queries[%d] 缺 %s" % (i, k))
    for i, r in enumerate(d.get("records", [])):
        for k in ("id", "title", "source"):
            if k not in r:
                errs.append("records[%d] 缺 %s" % (i, k))
    for i, s in enumerate(d.get("screening", [])):
        if s.get("decision") not in DECISIONS:
            errs.append("screening[%d] decision 非法" % i)
        if not s.get("reason_code") or not s.get("evidence_snippet"):
            errs.append("screening[%d] 缺理由码/依据片段" % i)
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, "queries": len(d.get("queries", [])),
                      "records": len(d.get("records", [])),
                      "screening": len(d.get("screening", []))}, ensure_ascii=False))
    return 0


CMDS = {"dedup": cmd_dedup, "normalize": cmd_normalize, "merge": cmd_merge,
        "trace": cmd_trace, "audit": cmd_audit, "agreement": cmd_agreement,
        "degrade": cmd_degrade, "schema": cmd_schema}

if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "gain":
        sys.exit(cmd_gain(sys.argv[2:4]))
    if len(sys.argv) >= 3 and sys.argv[1] in CMDS:
        sys.exit(CMDS[sys.argv[1]](sys.argv[2]))
    print(__doc__)
    sys.exit(2)
