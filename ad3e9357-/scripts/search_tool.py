#!/usr/bin/env python3
"""科研检索工具 v3：去重(精确+近似) / 计数闭合审计 / 双人一致性 / 结果校验 / 专利专项。纯标准库。

通用命令:
  dedup     <records.json>        精确键去重 + 近似标题候选合并组（预印本/正式版）
  audit     <result.json>         PRISMA 式计数闭合审计，不闭合返回 1
  agreement <pairs.json>          双人独立标注一致率与 Cohen's kappa，列分歧
  schema    <result.json>         交付契约校验（协议/理由码/依据片段/计数）
专利专项命令（题面"可选择的突破方向"点名能力，纯标准库）:
  pnorm     <numbers.json>        专利号规范化：国别+序号+kind code，检出公开号/授权号混用
  family    <patent_records.json> 同族归并：简单族(优先权全同)与扩展族(共享≥1优先权)双口径，只列候选
  legal     <legal_status.json>   法律状态核验：来源必须为官方登记、日期滞后>90天报警、同号状态冲突报警
  license   <licenses.json>       数据源授权绿/黄/红分级：红色源必须有降级方案
  quote     <quotes.json>         逐字引文核验：evidence_snippet 必须在 source_text 原文中逐字命中且定位到句/字段
  gain      <gain.json>           增益对照计算：同输入同权限下基线 vs Skill 的质量/效率差值（真算不编造）
"""
import datetime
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


# ---------- 专利专项命令 ----------

COUNTRIES = {"CN", "US", "EP", "WO", "JP", "KR", "DE", "GB", "FR", "CA", "AU", "RU",
             "IN", "BR", "TW", "IT", "ES", "NL", "SE", "CH", "AT", "BE", "DK", "FI",
             "NO", "PL", "IL", "SG", "EA", "AP"}
LEGAL_SET = {"有效", "失效", "撤回", "驳回", "审中", "届满", "未知"}
LICENSE_GRADES = {"green", "yellow", "red"}


def _parse_patent_no(raw):
    """规范为 国别代码+序号+kind code（如 US10234567B2）；非法返回 None。"""
    s = re.sub(r"[\s,./\-]", "", str(raw or "").upper())
    m = re.match(r"^([A-Z]{2})(\d{4,})([A-Z]\d?)?$", s)
    if not m or m.group(1) not in COUNTRIES:
        return None
    cc, num, kind = m.group(1), m.group(2), m.group(3) or ""
    return {"normalized": cc + num + kind, "country": cc, "serial": num, "kind_code": kind}


def cmd_pnorm(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "error": "json 解析失败: %s" % e}, ensure_ascii=False))
        return 1
    nums = d.get("numbers", d if isinstance(d, list) else [])
    if not nums:
        print(json.dumps({"ok": False, "error": "无待规范化号码"}, ensure_ascii=False))
        return 1
    results, errs = [], []
    for raw in nums:
        p = _parse_patent_no(raw)
        if p:
            results.append({"raw": raw, "status": "ok", **p})
        else:
            results.append({"raw": raw, "status": "invalid",
                            "reason": "国别代码未知或序号位数不足：标 maybe，不臆造"})
            errs.append("无法规范化: %r" % raw)
    # 公开号/授权号混用：同国别同序号出现多个 kind code
    by_serial = {}
    for r in results:
        if r["status"] == "ok":
            by_serial.setdefault((r["country"], r["serial"]), set()).add(r["kind_code"])
    conflicts = [{"serial": "%s%s" % k, "kind_codes": sorted(v)}
                 for k, v in sorted(by_serial.items()) if len(v) > 1]
    for c in conflicts:
        errs.append("公开号/授权号混用 %s（kind code %s）：须按公布阶段区分，不得视为同一文献号"
                    % (c["serial"], "/".join(c["kind_codes"])))
    print(json.dumps({"ok": not errs, "results": results,
                      "kind_code_conflicts": conflicts, "errors": errs}, ensure_ascii=False))
    return 0 if not errs else 1


def cmd_family(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "error": "json 解析失败: %s" % e}, ensure_ascii=False))
        return 1
    recs = d.get("records", d if isinstance(d, list) else [])
    items = []
    for i, r in enumerate(recs):
        pn = r.get("patent_no") or r.get("id") or "record[%d]" % i
        prs = r.get("priorities") or ([r["priority_no"]] if r.get("priority_no") else [])
        prs = sorted({re.sub(r"\s+", "", str(p).upper()) for p in prs if str(p).strip()})
        items.append({"patent_no": pn, "priorities": prs})
    errs = []
    # 同一专利号对应多套优先权 -> 数据矛盾，交人工
    by_pn = {}
    for it in items:
        by_pn.setdefault(it["patent_no"], set()).add(tuple(it["priorities"]))
    for pn, sets in by_pn.items():
        if len(sets) > 1:
            errs.append("同一专利号 %s 对应多套优先权：数据矛盾，需人工核对登记原文" % pn)
    # 简单族：优先权集合完全相同
    simple = {}
    for it in items:
        if it["priorities"]:
            simple.setdefault(tuple(it["priorities"]), set()).add(it["patent_no"])
    simple_fams = [{"family_id": "SF%d" % (k + 1), "priorities": list(key),
                    "members": sorted(v), "candidate_only": True}
                   for k, (key, v) in enumerate(sorted(simple.items()))]
    # 扩展族：共享至少一件优先权（并查集，近似 INPADOC 口径）
    parent = list(range(len(items)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    seen = {}
    for i, it in enumerate(items):
        for p in it["priorities"]:
            if p in seen:
                parent[find(i)] = find(seen[p])
            else:
                seen[p] = i
    ext = {}
    for i, it in enumerate(items):
        if it["priorities"]:
            ext.setdefault(find(i), set()).add(it["patent_no"])
    ext_fams = [{"family_id": "XF%d" % (k + 1), "members": sorted(v), "candidate_only": True,
                 "basis": "共享至少一件优先权（近似INPADOC扩展族口径）"}
                for k, v in enumerate(sorted(ext.values(), key=lambda v: sorted(v)[0]))]
    unassigned = [it["patent_no"] for it in items if not it["priorities"]]
    print(json.dumps({"ok": not errs,
                      "semantics": {"simple": "优先权集合完全相同（DWPI简单族口径）",
                                    "extended": "共享至少一件优先权（近似INPADOC口径）",
                                    "note": "两种口径只列候选，归并结论交人工裁决"},
                      "simple_families": simple_fams, "extended_families": ext_fams,
                      "unassigned_no_priority": unassigned, "errors": errs},
                     ensure_ascii=False))
    return 0 if not errs else 1


def cmd_legal(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "error": "json 解析失败: %s" % e}, ensure_ascii=False))
        return 1
    errs = []
    qdate = None
    try:
        qdate = datetime.date.fromisoformat(str(d.get("query_date") or ""))
    except ValueError:
        errs.append("query_date 缺失或非法: %r" % d.get("query_date"))
    seen = {}
    for i, s in enumerate(d.get("statuses") or []):
        pn = s.get("patent_no") or "statuses[%d]" % i
        st = s.get("legal_status")
        if st not in LEGAL_SET:
            errs.append("%s 法律状态 %r 不在 {有效/失效/撤回/驳回/审中/届满/未知}" % (pn, st))
        if s.get("source_kind") != "official_registry":
            errs.append("%s 状态来源 %r 非官方登记：转载/聚合页面不能作为登记依据" % (pn, s.get("source_kind")))
        if not s.get("status_source"):
            errs.append("%s 缺 status_source（哪个登记）" % pn)
        sd = s.get("status_date")
        if not sd:
            errs.append("%s 缺 status_date" % pn)
        elif qdate:
            try:
                lag = (qdate - datetime.date.fromisoformat(str(sd))).days
                if lag > 90:
                    errs.append("%s 状态日期 %s 距查询日期 %d 天(>90)：状态可能滞后，须复查" % (pn, sd, lag))
                if lag < 0:
                    errs.append("%s status_date %s 晚于 query_date：日期填反" % (pn, sd))
            except ValueError:
                errs.append("%s status_date 非法: %r" % (pn, sd))
        if st == "未知" and not s.get("uncertainty_note"):
            errs.append("%s 状态标未知但未写 uncertainty_note（查询渠道与原因）" % pn)
        if st:
            seen.setdefault(pn, set()).add(st)
    for pn, ss in seen.items():
        real = {x for x in ss if x != "未知"}
        if len(real) > 1:
            errs.append("%s 法律状态冲突：%s，须以最新官方登记为准并记录两条来源" % (pn, "/".join(sorted(real))))
    print(json.dumps({"ok": not errs, "checked": len(d.get("statuses") or []), "errors": errs},
                     ensure_ascii=False))
    return 0 if not errs else 1


def cmd_license(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "error": "json 解析失败: %s" % e}, ensure_ascii=False))
        return 1
    srcs = d.get("sources") or []
    if not srcs:
        print(json.dumps({"ok": False, "errors": ["sources 为空"]}, ensure_ascii=False))
        return 1
    errs, grade_count = [], {"green": 0, "yellow": 0, "red": 0}
    degrade = []
    for i, s in enumerate(srcs):
        name = s.get("name") or "sources[%d]" % i
        g = s.get("grade")
        if g not in LICENSE_GRADES:
            errs.append("%s 授权分级 %r 非法：必须 green/yellow/red" % (name, g))
            continue
        grade_count[g] += 1
        if not s.get("access"):
            errs.append("%s 缺 access（访问方式/是否需登录）" % name)
        if not s.get("fields_scope"):
            errs.append("%s 缺 fields_scope（可展示字段范围）" % name)
        if g == "red":
            if not s.get("degrade_plan"):
                errs.append("%s 为红色源（未授权/须登录抓取）但缺 degrade_plan（能力降级方案）" % name)
            else:
                degrade.append({"source": name, "degrade_plan": s["degrade_plan"]})
    print(json.dumps({"ok": not errs, "grade_count": grade_count,
                      "degradation": degrade, "errors": errs}, ensure_ascii=False))
    return 0 if not errs else 1


LOC_RE = re.compile(r"(p\d+|页|段|s\d+|句|claim|权利要求|abstract|摘要|title|字段|field|图|fig|table|表)", re.I)


def cmd_quote(path):
    """逐字引文回原文：snippet 必须是 source_text 的子串，location 必须定位到句/字段。"""
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "error": "json 解析失败: %s" % e}, ensure_ascii=False))
        return 1
    claims = d.get("claims") or []
    if not claims:
        print(json.dumps({"ok": False, "errors": ["claims 为空"]}, ensure_ascii=False))
        return 1
    errs = []
    for i, c in enumerate(claims):
        cid = c.get("id") or "claims[%d]" % i
        snip = c.get("evidence_snippet") or ""
        src = c.get("source_text") or ""
        loc = c.get("evidence_location") or ""
        if not snip.strip():
            errs.append("%s evidence_snippet 为空" % cid)
        elif snip not in src:
            errs.append("%s 引文未在原文逐字命中（疑编造或改写）" % cid)
        if not LOC_RE.search(loc):
            errs.append("%s evidence_location %r 未定位到句/字段（需页/段/句/claim/字段之一）" % (cid, loc))
    print(json.dumps({"ok": not errs, "checked": len(claims), "errors": errs}, ensure_ascii=False))
    return 0 if not errs else 1


GAIN_QUALITY = ["legal_coverage", "normalization_rate", "family_accuracy"]
GAIN_EFFICIENCY = ["manual_checks", "elapsed_min"]


def cmd_gain(path):
    """增益对照：同输入、同权限、同度量口径下 baseline vs skill 的差值，全部由输入数据计算。"""
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "error": "json 解析失败: %s" % e}, ensure_ascii=False))
        return 1
    errs = []
    for flag in ("same_input", "same_permission", "same_metric_version"):
        if d.get(flag) is not True:
            errs.append("公平对照条件 %s 未成立（须为 true），增益不可比" % flag)
    b, s = d.get("baseline") or {}, d.get("skill") or {}
    quality_delta, efficiency_saved = {}, {}
    for m in GAIN_QUALITY:
        try:
            bv, sv = float(b[m]), float(s[m])
            if not (0 <= bv <= 1 and 0 <= sv <= 1):
                raise ValueError
            quality_delta[m] = round(sv - bv, 4)
        except (KeyError, TypeError, ValueError):
            errs.append("质量指标 %s 缺失或越界（须 0..1）" % m)
    for m in GAIN_EFFICIENCY:
        try:
            bv, sv = float(b[m]), float(s[m])
            if bv <= 0 or sv < 0:
                raise ValueError
            efficiency_saved[m] = round((bv - sv) / bv, 4)
        except (KeyError, TypeError, ValueError):
            errs.append("效率指标 %s 缺失或非法（baseline 须 >0）" % m)
    out = {"ok": not errs, "quality_delta": quality_delta,
           "quality_gain_mean": round(sum(quality_delta.values()) / len(quality_delta), 4) if quality_delta else None,
           "efficiency_saved": efficiency_saved, "errors": errs}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if not errs else 1


CMDS = {"dedup": cmd_dedup, "audit": cmd_audit, "agreement": cmd_agreement, "schema": cmd_schema,
        "pnorm": cmd_pnorm, "family": cmd_family, "legal": cmd_legal,
        "license": cmd_license, "quote": cmd_quote, "gain": cmd_gain}

if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] in CMDS:
        sys.exit(CMDS[sys.argv[1]](sys.argv[2]))
    print(__doc__)
    sys.exit(2)
