#!/usr/bin/env python3
"""科研检索工具 v4：去重 / 计数闭合 / 一致性 / 契约 / 覆盖率闭环 / 参考集冻结 / 引文回原文 / 增益对照 / 闭环复核。纯标准库。

命令:
  dedup      <records.json>        精确键去重 + 近似标题候选合并组（预印本/正式版）
  audit      <result.json>         PRISMA 式计数闭合审计，不闭合返回 1
  agreement  <pairs.json>          双人独立标注一致率与 Cohen's kappa，列分歧
  schema     <result.json>         基础交付契约校验
  covercheck <result.json>         冻结参考集、逐条命中、漏检归因与补检增量硬校验
  freeze     <raw_refs.json>       由独立原始清单构建冻结参考集：规范标识、查重、纳入理由、盖版本
  verify     <result.json>         逐字引文回原文：依据片段必须是所引记录实际字段的原文子串并定位到字段
  gaincheck  <result.json>         同参考集同预算增益对照：基线/本方数字可复算，无对照必须 null
  recheck    <result.json>         闭环复核：命中/归因抽检一致率复算，残余遗漏必须有解释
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


def _coverage_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def cmd_covercheck(path):
    """Recompute coverage from frozen references; reject empty incremental searches."""
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    if not isinstance(d, dict):
        print(json.dumps({"ok": False, "errors": ["顶层必须是对象"]}, ensure_ascii=False))
        return 1

    errs, notes = [], []
    for key in ("artifact_version", "method_version", "protocol_version", "reference_set",
                "hit_matrix", "search_rounds", "miss_attributions", "coverage", "stop_rule"):
        if key not in d:
            errs.append("covercheck 缺顶层字段 %s" % key)
    if d.get("artifact_version") != "coverage-result/v3":
        errs.append("artifact_version 必须为 coverage-result/v3")
    if d.get("method_version") != "frozen-reference-incremental-coverage/v3":
        errs.append("method_version 必须为 frozen-reference-incremental-coverage/v3")
    if not d.get("protocol_version"):
        errs.append("protocol_version 不能为空")
    if not d.get("stop_rule"):
        errs.append("stop_rule 必须明确补检停止条件")

    refset = d.get("reference_set") or {}
    for key in ("version", "frozen_at", "source", "denominator_rule"):
        if not refset.get(key):
            errs.append("reference_set.%s 缺失" % key)
    if (refset.get("denominator_rule") or {}).get("unavailable_fulltext_remains_eligible") is not True:
        errs.append("分母规则必须预先声明 unavailable_fulltext_remains_eligible=true")
    refs = refset.get("records") or []
    ref_by_id = {}
    for i, ref in enumerate(refs):
        rid = ref.get("ref_id")
        if not rid or rid in ref_by_id:
            errs.append("reference_set.records[%d] ref_id 缺失或重复" % i)
            continue
        ref_by_id[rid] = ref
        if not ref.get("inclusion_reason"):
            errs.append("reference %s 缺 inclusion_reason" % rid)
        if not isinstance(ref.get("countable"), bool):
            errs.append("reference %s 必须显式 countable=true/false" % rid)
        if not ref.get("countable"):
            if not ref.get("exclusion_reason"):
                errs.append("reference %s 不计分母必须写 exclusion_reason" % rid)
            # Lack of full text is an availability issue, never a reason to shrink N.
            if (ref.get("fulltext_status") == "unavailable"
                    and ref.get("retraction_status") != "retracted"):
                errs.append("reference %s 无全文不得移出覆盖率分母" % rid)
        if ref.get("fulltext_status") not in ("available", "unavailable", "unknown"):
            errs.append("reference %s fulltext_status 必须为 available/unavailable/unknown" % rid)
        retracted = ref.get("retraction_status") == "retracted"
        if retracted:
            if ref.get("countable"):
                errs.append("reference %s 已撤稿却仍计入分母" % rid)
            if not ref.get("retraction_evidence") or not ref.get("retraction_source"):
                errs.append("reference %s 撤稿缺 retraction_evidence/source" % rid)
            if (refset.get("denominator_rule") or {}).get("exclude_retracted") is not True:
                errs.append("分母规则未预先声明 exclude_retracted，却排除了撤稿 %s" % rid)
        elif ref.get("retraction_status") not in ("not_retracted", "unknown"):
            errs.append("reference %s retraction_status 必须为 not_retracted/unknown/retracted" % rid)
        if ref.get("identifier_status") == "conflict":
            conflicts = ref.get("identifier_conflicts") or []
            if not conflicts:
                errs.append("reference %s 标识冲突缺 identifier_conflicts" % rid)
            for conflict in conflicts:
                for key in ("field", "values", "resolution_status"):
                    if not conflict.get(key):
                        errs.append("reference %s 标识冲突缺 %s" % (rid, key))
                if conflict.get("resolution_status") == "resolved" and not conflict.get("resolution"):
                    errs.append("reference %s 标识冲突已解决但无 resolution" % rid)
                elif conflict.get("resolution_status") not in ("resolved", "unresolved"):
                    errs.append("reference %s resolution_status 非法" % rid)
        elif ref.get("identifier_status") not in ("ok", "missing", "unverified"):
            errs.append("reference %s identifier_status 非法" % rid)
    if not refs:
        errs.append("参考集为空：不得用候选检索结果临时构造分母")
    if not ref_by_id:
        # Avoid follow-on KeyErrors while still reporting all top-level contract errors.
        refs = []

    eligible = {rid for rid, ref in ref_by_id.items() if ref.get("countable") is True}
    excluded = set(ref_by_id) - eligible
    unresolved_ids = set()
    for rid, ref in ref_by_id.items():
        for conflict in ref.get("identifier_conflicts") or []:
            if conflict.get("resolution_status") == "unresolved":
                unresolved_ids.add(rid)
        if ref.get("retraction_status") == "unknown":
            unresolved_ids.add(rid)
    if unresolved_ids and d.get("status") == "pass":
        errs.append("标识/撤稿状态未解决时 status 不得为 pass: %s" % sorted(unresolved_ids))

    matrix = d.get("hit_matrix") or []
    matrix_by_id = {}
    for row in matrix:
        rid = row.get("ref_id")
        if rid in matrix_by_id:
            errs.append("hit_matrix 重复 ref_id %s" % rid)
        matrix_by_id[rid] = row
    if set(matrix_by_id) != set(ref_by_id):
        errs.append("hit_matrix 必须恰好覆盖冻结参考集每条记录（含撤稿/无全文）")
    for rid, row in matrix_by_id.items():
        for key in ("baseline_hit", "final_hit"):
            if not isinstance(row.get(key), bool):
                errs.append("hit_matrix %s 的 %s 必须为布尔值" % (rid, key))
        if rid in excluded and (row.get("baseline_hit") or row.get("final_hit")):
            errs.append("不计分母参考 %s 不得计为命中" % rid)
        if row.get("baseline_hit") and not row.get("final_hit") and not row.get("status_change_reason"):
            errs.append("参考 %s 从命中变漏检，必须给 status_change_reason" % rid)
        for stage in ("baseline", "final"):
            if row.get(stage + "_hit"):
                for key in (stage + "_match_rule", stage + "_evidence", stage + "_matched_record_id"):
                    if not row.get(key):
                        errs.append("参考 %s %s 命中缺 %s" % (rid, stage, key))
                if row.get(stage + "_match_rule") not in ("identifier", "title_author_year", "manual"):
                    errs.append("参考 %s %s_match_rule 必须为 identifier/title_author_year/manual" % (rid, stage))
                if rid in unresolved_ids and row.get(stage + "_match_rule") == "identifier":
                    errs.append("参考 %s 标识未决，不得仅凭标识判 %s 命中" % (rid, stage))
        if row.get("final_hit") and not row.get("baseline_hit") and not row.get("discovered_in_round"):
            errs.append("参考 %s 为补检新增命中但缺 discovered_in_round" % rid)

    rounds = d.get("search_rounds") or []
    round_by_id = {}
    new_hit_owner = {}
    failed_sources = set()
    for i, row in enumerate(rounds):
        qid = row.get("round_id")
        if not qid or qid in round_by_id:
            errs.append("search_rounds[%d] round_id 缺失或重复" % i)
            continue
        round_by_id[qid] = row
        for key in ("query", "fields", "source", "run_date", "status", "new_hit_ids"):
            if key not in row or (key != "new_hit_ids" and not row.get(key)):
                errs.append("search_round %s 缺 %s" % (qid, key))
        if row.get("status") not in ("ok", "empty", "timeout", "error", "permission_denied"):
            errs.append("search_round %s status 非法" % qid)
        if row.get("status") in ("timeout", "error", "permission_denied"):
            failed_sources.add(row.get("source"))
            if row.get("new_hit_ids"):
                errs.append("失败/超时查询 %s 不得报告新增命中" % qid)
            if not row.get("detail") or not row.get("next_action"):
                errs.append("异常查询 %s 缺 detail/next_action" % qid)
        for rid in row.get("new_hit_ids") or []:
            if rid not in eligible:
                errs.append("search_round %s 的新增命中 %s 不在有效参考集" % (qid, rid))
                continue
            hit = matrix_by_id.get(rid) or {}
            if not hit.get("final_hit") or hit.get("baseline_hit"):
                errs.append("search_round %s 把非真实新增 %s 计为增量" % (qid, rid))
            if hit.get("discovered_in_round") != qid:
                errs.append("参考 %s discovered_in_round 与 %s 不一致" % (rid, qid))
            if rid in new_hit_owner:
                errs.append("新增命中 %s 被 %s/%s 重复计收益" % (rid, new_hit_owner[rid], qid))
            new_hit_owner[rid] = qid
        if row.get("status") == "ok" and not row.get("target_miss_codes"):
            errs.append("补检查询 %s 缺 target_miss_codes，无法证明定向补检" % qid)
    recovered = {rid for rid in eligible
                 if (matrix_by_id.get(rid) or {}).get("final_hit")
                 and not (matrix_by_id.get(rid) or {}).get("baseline_hit")}
    if recovered != set(new_hit_owner):
        errs.append("补检新增并集 %s 与 hit_matrix 恢复集合 %s 不一致" %
                    (sorted(new_hit_owner), sorted(recovered)))
    if failed_sources and d.get("status") == "pass":
        errs.append("来源超时/错误/权限不足时 status 不得为 pass")

    baseline_hits = {rid for rid in eligible if (matrix_by_id.get(rid) or {}).get("baseline_hit")}
    final_hits = {rid for rid in eligible if (matrix_by_id.get(rid) or {}).get("final_hit")}
    baseline_missed, final_missed = eligible - baseline_hits, eligible - final_hits
    denominator = len(eligible)
    baseline_rate = len(baseline_hits) / float(denominator) if denominator else None
    final_rate = len(final_hits) / float(denominator) if denominator else None
    coverage = d.get("coverage") or {}
    expected_counts = {
        "reference_total": len(ref_by_id), "eligible_total": denominator,
        "excluded_total": len(excluded), "baseline_retrieved": len(baseline_hits),
        "baseline_missed": len(baseline_missed), "retrieved": len(final_hits),
        "missed": len(final_missed), "incremental_new_hits": len(recovered)
    }
    for key, expected in expected_counts.items():
        if coverage.get(key) != expected:
            errs.append("coverage.%s 复算应为 %s，实际 %s" % (key, expected, coverage.get(key)))
    for key, expected in (("baseline_rate", baseline_rate), ("coverage_rate", final_rate)):
        actual = coverage.get(key)
        if expected is None:
            if actual is not None:
                errs.append("有效分母为 0 时 %s 必须为 null，不得报 100%%" % key)
        elif not _coverage_number(actual) or abs(float(actual) - expected) > 1e-8:
            errs.append("coverage.%s 复算应为 %s，实际 %s" % (key, expected, actual))
    if not isinstance(coverage.get("complete"), bool):
        errs.append("coverage.complete 必须为布尔值")
    elif failed_sources and coverage.get("complete"):
        errs.append("来源异常未决时 coverage.complete 不得为 true")
    elif unresolved_ids and coverage.get("complete"):
        errs.append("标识/撤稿状态未决时 coverage.complete 不得为 true")
    if set(coverage.get("unresolved_sources") or []) != failed_sources:
        errs.append("coverage.unresolved_sources 必须精确列出异常来源")

    attributions = d.get("miss_attributions") or []
    attribution_by_id = {}
    for row in attributions:
        rid = row.get("ref_id")
        if rid in attribution_by_id:
            errs.append("miss_attributions 重复 ref_id %s" % rid)
        attribution_by_id[rid] = row
    if set(attribution_by_id) != final_missed:
        errs.append("每条最终漏检必须且只能有一条 miss_attribution；期望 %s" % sorted(final_missed))
    for rid, row in attribution_by_id.items():
        code = row.get("miss_reason_code")
        if code not in ("M1", "M2", "M3", "M4", "M5"):
            errs.append("漏检 %s miss_reason_code 非法" % rid)
        attribution = row.get("attribution") or {}
        if not attribution.get("evidence"):
            errs.append("漏检 %s 缺具体判定 evidence" % rid)
        if code in ("M1", "M2", "M3") and not attribution.get("query_id"):
            errs.append("漏检 %s/%s 必须指到具体 query_id" % (rid, code))
        if code == "M2" and not attribution.get("field"):
            errs.append("漏检 %s/M2 必须指到具体 field" % rid)
        if code == "M4" and not attribution.get("source"):
            errs.append("漏检 %s/M4 必须指到具体 source" % rid)
        if code == "M5" and not attribution.get("field"):
            errs.append("漏检 %s/M5 必须指到异常标识 field" % rid)
    computed_codes = {}
    for row in attributions:
        code = row.get("miss_reason_code")
        computed_codes[code] = computed_codes.get(code, 0) + 1
    if coverage.get("missed_by_code") != computed_codes:
        errs.append("coverage.missed_by_code 与逐条归因复算不符：应为 %s" % computed_codes)

    out = {"ok": not errs, "reference_version": refset.get("version"),
           "denominator": denominator, "baseline": {"hit": len(baseline_hits), "miss": len(baseline_missed),
                                                     "coverage_rate": baseline_rate},
           "final": {"hit": len(final_hits), "miss": len(final_missed), "coverage_rate": final_rate},
           "true_incremental_hits": sorted(recovered), "unresolved_sources": sorted(failed_sources),
           "notes": notes, "errors": errs}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if not errs else 1


def _norm_doi(doi):
    d = str(doi or "").strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if d.startswith(prefix):
            d = d[len(prefix):]
    return d.strip()


def cmd_freeze(path):
    """Build a frozen reference set from an independent raw list (breakthrough direction 1).

    Input: {"version","frozen_at","source","denominator_rule"?, "records":[{ref_id,title,
    doi,pmid,arxiv,inclusion_reason,retraction_status?,duplicate_of?,unusable_note?,...}]}.
    version/frozen_at must be supplied explicitly; wall-clock stamping is forbidden so the
    freeze is reproducible. Never invents or drops records.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    if isinstance(d, list):
        d = {"records": d}
    errs, warns = [], []
    for key in ("version", "frozen_at", "source"):
        if not d.get(key):
            errs.append("冻结必须显式提供 %s（禁止用运行时刻冒充冻结点，冻结须可复跑）" % key)
    recs = d.get("records") or []
    if not recs:
        errs.append("原始清单为空：参考集必须来自综述/指南/专家清单等独立来源，不得从候选反推")
    seen_ids, seen_doi = set(), {}
    out_records = []
    for i, r in enumerate(recs):
        rid = r.get("ref_id")
        if not rid or rid in seen_ids:
            errs.append("records[%d] ref_id 缺失或重复" % i)
            continue
        seen_ids.add(rid)
        if not r.get("inclusion_reason"):
            errs.append("%s 缺 inclusion_reason：已知集成员资格须可追溯" % rid)
        doi = _norm_doi(r.get("doi"))
        if doi:
            if doi in seen_doi and not r.get("duplicate_of"):
                errs.append("%s 与 %s DOI 重复(%s)：须写 duplicate_of 裁决，不得默默合并" %
                            (rid, seen_doi[doi], doi))
            seen_doi.setdefault(doi, rid)
        identifiers = {k: v for k, v in (("doi", doi), ("pmid", str(r.get("pmid") or "").strip()),
                                         ("arxiv", str(r.get("arxiv") or "").strip())) if v}
        if not r.get("title") and not identifiers and not r.get("unusable_note"):
            errs.append("%s 无题录且无标识：不可用记录必须写 unusable_note，不得直接丢弃" % rid)
        status = r.get("retraction_status") or "unknown"
        if status == "unknown":
            warns.append("%s 撤稿状态未决：交付总状态不得为 pass" % rid)
        if status not in ("retracted", "not_retracted", "unknown"):
            errs.append("%s retraction_status 非法: %s" % (rid, status))
        countable = True
        exclusion_reason = None
        if status == "retracted":
            countable, exclusion_reason = False, r.get("exclusion_reason") or "撤稿，按分母协议处理"
            if not r.get("retraction_evidence") or not r.get("retraction_source"):
                errs.append("%s 标撤稿缺 retraction_evidence/source，无证据不得标撤稿" % rid)
        if r.get("duplicate_of"):
            countable, exclusion_reason = False, "与 %s 为同一研究的重复记录" % r.get("duplicate_of")
        rec = {"ref_id": rid, "title": r.get("title") or "", "identifiers": identifiers,
               "inclusion_reason": r.get("inclusion_reason") or "",
               "countable": countable, "retraction_status": status,
               "identifier_status": r.get("identifier_status") or ("ok" if identifiers else "missing"),
               "fulltext_status": r.get("fulltext_status") or "unknown"}
        if exclusion_reason:
            rec["exclusion_reason"] = exclusion_reason
        for key in ("retraction_evidence", "retraction_source", "identifier_conflicts",
                    "unusable_note", "duplicate_of"):
            if r.get(key):
                rec[key] = r[key]
        out_records.append(rec)
    frozen = {"version": d.get("version"), "frozen_at": d.get("frozen_at"), "source": d.get("source"),
              "denominator_rule": d.get("denominator_rule") or
              {"exclude_retracted": True, "unavailable_fulltext_remains_eligible": True},
              "records": out_records}
    print(json.dumps({"ok": not errs, "reference_set": frozen,
                      "reference_total": len(out_records),
                      "eligible_total": sum(1 for r in out_records if r["countable"]),
                      "warnings": warns, "errors": errs}, ensure_ascii=False))
    return 0 if not errs else 1


def cmd_verify(path):
    """Verbatim-quote check: every screening evidence_snippet must be an exact substring of
    the cited record's actual field, and evidence_location must name that field."""
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    errs = []
    recs = {r.get("id"): r for r in d.get("records", []) if isinstance(r, dict)}
    checked = 0
    for i, s in enumerate(d.get("screening", [])):
        rid = s.get("record_id")
        snip = s.get("evidence_snippet")
        loc = str(s.get("evidence_location") or "").strip()
        if not snip:
            errs.append("screening[%d] 缺 evidence_snippet" % i)
            continue
        rec = recs.get(rid)
        if rec is None:
            errs.append("screening[%d] record_id %s 不在 records 内，引文无法回原文" % (i, rid))
            continue
        field = loc.split()[0] if loc else ""
        text = rec.get(field)
        if not field or not isinstance(text, str) or not text:
            errs.append("screening[%d] evidence_location(%s) 未定位到 %s 的实际文本字段" %
                        (i, loc or "空", rid))
            continue
        checked += 1
        if snip not in text:
            errs.append("screening[%d] 引文未逐字回原文：%s.%s 中找不到所引片段，禁止转述冒充引用" %
                        (i, rid, field))
    print(json.dumps({"ok": not errs, "verbatim_checked": checked, "errors": errs},
                     ensure_ascii=False))
    return 0 if not errs else 1


def cmd_gaincheck(path):
    """Same-input same-budget gain comparison: recompute all claimed gains; no comparison
    means every metric must be null with a reason. Skill-side numbers must equal the
    machine-verified coverage block, so gains cannot be inflated."""
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    errs = []
    gain = d.get("gain")
    if not isinstance(gain, dict):
        errs.append("缺 gain 对照块：同输入同权限增益必须显式声明")
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False))
        return 1
    avail = gain.get("comparison_available")
    if not isinstance(avail, bool):
        errs.append("gain.comparison_available 必须为布尔值")
        avail = None
    if avail is False:
        flat_nums = [k for k, v in gain.items()
                     if _coverage_number(v) and k not in ("comparison_available",)]
        nested_nums = [side for side in ("baseline", "skill")
                       if any(_coverage_number(v) for v in (gain.get(side) or {}).values())]
        if flat_nums or nested_nums:
            errs.append("无实际对照时增益指标必须为 null，实际有数值: %s" % (flat_nums + nested_nums))
        if not gain.get("reason"):
            errs.append("comparison_available=false 必须写 reason，不得编造增益")
    if avail is True:
        if gain.get("same_reference_set") is not True:
            errs.append("对照必须声明 same_reference_set=true")
        if gain.get("same_budget") is not True:
            errs.append("对照必须声明 same_budget=true（同查询预算）")
        ref_version = (d.get("reference_set") or {}).get("version")
        if ref_version and gain.get("reference_version") != ref_version:
            errs.append("gain.reference_version 必须与冻结参考集版本一致: %s" % ref_version)
        if not gain.get("baseline_source"):
            errs.append("缺 baseline_source：对照来源必须可追溯")
        if not gain.get("compute_command"):
            errs.append("缺 compute_command：增益必须可由命令复算")
        cov = d.get("coverage") or {}
        n = cov.get("eligible_total")
        base, skill = gain.get("baseline") or {}, gain.get("skill") or {}
        for side, s in (("baseline", base), ("skill", skill)):
            for key in ("retrieved", "missed", "coverage_rate"):
                if not _coverage_number(s.get(key)):
                    errs.append("gain.%s.%s 必须为数值" % (side, key))
            if (_coverage_number(s.get("retrieved")) and _coverage_number(s.get("missed"))
                    and isinstance(n, int) and not isinstance(n, bool)):
                if s["retrieved"] + s["missed"] != n:
                    errs.append("gain.%s retrieved+missed 必须等于同一有效分母 %d" % (side, n))
                if n and _coverage_number(s.get("coverage_rate")) \
                        and abs(float(s["coverage_rate"]) - s["retrieved"] / float(n)) > 1e-8:
                    errs.append("gain.%s.coverage_rate 复算不符" % side)
        if _coverage_number(skill.get("retrieved")) and skill.get("retrieved") != cov.get("retrieved"):
            errs.append("gain.skill.retrieved 必须与 coverage 复算块一致，禁止两套数字")
        if (_coverage_number(skill.get("coverage_rate")) and _coverage_number(cov.get("coverage_rate"))
                and abs(float(skill["coverage_rate"]) - float(cov["coverage_rate"])) > 1e-8):
            errs.append("gain.skill.coverage_rate 必须与 coverage 复算块一致")
        if all(_coverage_number(x) for x in (base.get("coverage_rate"), skill.get("coverage_rate"))):
            expected = skill["coverage_rate"] - base["coverage_rate"]
            actual = gain.get("coverage_gain")
            if not _coverage_number(actual) or abs(float(actual) - expected) > 1e-8:
                errs.append("gain.coverage_gain 复算应为 %s，实际 %s" % (expected, actual))
        if all(_coverage_number(x) for x in (base.get("missed"), skill.get("missed"))):
            expected = base["missed"] - skill["missed"]
            actual = gain.get("missed_reduction")
            if not _coverage_number(actual) or actual != expected:
                errs.append("gain.missed_reduction 复算应为 %s，实际 %s" % (expected, actual))
    print(json.dumps({"ok": not errs, "comparison_available": avail, "errors": errs},
                     ensure_ascii=False))
    return 0 if not errs else 1


def cmd_recheck(path):
    """Closed-loop spot review (breakthrough direction 5): recompute adjudication
    consistency over sampled hit/miss decisions; residual misses need an explanation."""
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    errs = []
    rev = d.get("review")
    if not isinstance(rev, dict):
        errs.append("缺 review 闭环复核块：命中判定与漏检归因须人工/第二判定抽检")
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False))
        return 1
    for key in ("reviewer", "review_date"):
        if not rev.get(key):
            errs.append("review.%s 缺失" % key)
    sample = rev.get("sample") or []
    if not sample:
        errs.append("复核抽检样本为空：闭环复核不可省略")
    ref_ids = {r.get("ref_id") for r in (d.get("reference_set") or {}).get("records", [])}
    agreed = 0
    has_hit = has_miss = False
    for i, it in enumerate(sample):
        rid = it.get("ref_id")
        if rid not in ref_ids:
            errs.append("复核样本[%d] ref_id %s 不在冻结参考集" % (i, rid))
        if not it.get("original") or not it.get("reviewer"):
            errs.append("复核样本[%d] 缺 original/reviewer 双方判定" % i)
        if it.get("item") not in ("hit", "miss", "attribution"):
            errs.append("复核样本[%d] item 必须为 hit/miss/attribution" % i)
        elif it.get("item") == "hit":
            has_hit = True
        else:
            has_miss = True
        ag = it.get("agreement")
        if not isinstance(ag, bool):
            errs.append("复核样本[%d] agreement 必须为布尔值" % i)
        elif ag:
            agreed += 1
        elif not it.get("resolution"):
            errs.append("复核样本[%d] 判定分歧必须写 resolution，不得掩盖分歧" % i)
    cov = d.get("coverage") or {}
    if cov.get("retrieved") and not has_hit:
        errs.append("存在命中时抽检必须覆盖命中判定")
    if cov.get("missed") and not has_miss:
        errs.append("存在残余漏检时抽检必须覆盖漏检/归因判定")
    if cov.get("missed") and not rev.get("residual_miss_explanation"):
        errs.append("残余漏检必须写 residual_miss_explanation（规模与原因）")
    if sample:
        expected = agreed / float(len(sample))
        actual = rev.get("consistency_rate")
        if not _coverage_number(actual) or abs(float(actual) - expected) > 1e-8:
            errs.append("review.consistency_rate 复算应为 %s，实际 %s" % (expected, actual))
    print(json.dumps({"ok": not errs, "sample_size": len(sample),
                      "consistency_rate": rev.get("consistency_rate"), "errors": errs},
                     ensure_ascii=False))
    return 0 if not errs else 1


CMDS = {"dedup": cmd_dedup, "audit": cmd_audit, "agreement": cmd_agreement,
        "schema": cmd_schema, "covercheck": cmd_covercheck, "freeze": cmd_freeze,
        "verify": cmd_verify, "gaincheck": cmd_gaincheck, "recheck": cmd_recheck}

if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] in CMDS:
        sys.exit(CMDS[sys.argv[1]](sys.argv[2]))
    print(__doc__)
    sys.exit(2)
