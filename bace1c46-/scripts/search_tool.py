#!/usr/bin/env python3
"""科研检索工具 v3：去重(精确+近似) / 计数闭合审计 / 双人一致性 / 结果校验 /
证据逐字回原文 / 同输入增益对照 / 偏倚分级汇总。纯标准库。

命令:
  dedup     <records.json>        精确键去重 + 近似标题候选合并组（预印本/正式版）
  audit     <result.json>         PRISMA 式计数闭合审计 + 声明指标重算比对，不闭合返回 1
  agreement <pairs.json>          双人独立标注一致率与 Cohen's kappa，列分歧
  schema    <result.json>         交付契约校验（协议/理由码/依据片段/计数/gain 对照块）
  evidence  <result.json>         依据片段逐字回原文 + 定位须到句/字段级锚点
  gain      <gain_input.json>     同输入同权限增益对照计算（gold vs baseline vs skill）
  grade     <grade.json>          偏倚风险四档按显式阈值汇总分级，无证据强制弃权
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


def _po_kappa(pairs):
    """pairs: [{a:{decision}, b:{decision}}] -> (决策一致率, Cohen's kappa)"""
    n = len(pairs)
    if n == 0:
        return 0.0, 0.0
    po = sum(1 for p in pairs if p["a"].get("decision") == p["b"].get("decision")) / float(n)
    cats = sorted({p["a"].get("decision") for p in pairs} | {p["b"].get("decision") for p in pairs})
    pe = 0.0
    for k in cats:
        pa = sum(1 for p in pairs if p["a"].get("decision") == k) / float(n)
        pb = sum(1 for p in pairs if p["b"].get("decision") == k) / float(n)
        pe += pa * pb
    return po, (0.0 if pe == 1 else (po - pe) / (1 - pe))


def cmd_audit(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    c = d.get("counts") or {}
    scr = d.get("screening") or []
    # 同一记录多人标注时，计数只取定稿行（仲裁行优先，其次 A 行）
    anns = {s.get("annotator") for s in scr}
    if len(anns) > 1 and "A" in anns:
        final_rows = [s for s in scr if s.get("annotator") in ("arbiter", "A")]
    else:
        final_rows = scr
    dec = {k: sum(1 for s in final_rows if s.get("decision") == k) for k in DECISIONS}
    raw = int(c.get("records_raw") or 0)
    ded = int(c.get("records_dedup") or 0)
    screened_ids = {s.get("record_id") for s in scr}
    rows, errs = [], []
    rows.append(("raw→dedup", raw, ded, "去重不应增加记录"))
    if ded > raw:
        errs.append("去重后(%d) > 原始(%d)" % (ded, raw))
    rows.append(("dedup→screened", ded, len(screened_ids), "每条去重后记录都应有判定"))
    if len(screened_ids) != ded:
        errs.append("筛选合计(%d) != 去重后(%d)" % (len(screened_ids), ded))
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
    # 真算不编造：screening 内嵌 A/B 双标注且声明了 agreement 时，重算并与声明值比对
    by_rec = {}
    for s in scr:
        if s.get("record_id") is not None:
            by_rec.setdefault(s.get("record_id"), {})[s.get("annotator")] = s
    ab = [{"a": v["A"], "b": v["B"]} for v in by_rec.values() if "A" in v and "B" in v]
    decl = d.get("agreement") or {}
    if ab and decl.get("decision_agreement") is not None:
        po, kappa = _po_kappa(ab)
        if abs(po - float(decl.get("decision_agreement"))) > 0.01:
            errs.append("agreement.decision_agreement(%s) 与 screening 重算(%.4f) 不符（指标必须真算，不得编造）"
                        % (decl.get("decision_agreement"), po))
        if decl.get("cohen_kappa") is not None and abs(kappa - float(decl.get("cohen_kappa"))) > 0.01:
            errs.append("agreement.cohen_kappa(%s) 与 screening 重算(%.4f) 不符（指标必须真算，不得编造）"
                        % (decl.get("cohen_kappa"), kappa))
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
    po, kappa = _po_kappa(pairs)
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
              "screening", "counts", "coverage", "gain", "sources", "uncertainty", "change_log"):
        if k not in d:
            errs.append("缺顶层字段 %s" % k)
    # 增益对照块：同输入同权限对照的五个指标 + 计算方法与可复跑命令，缺一即不可验证
    g = d.get("gain")
    if isinstance(g, dict):
        for k in ("baseline_accuracy", "skill_accuracy", "kappa_baseline",
                  "kappa_skill", "manual_checks_saved", "method", "command"):
            if k not in g:
                errs.append("gain 缺 %s（增益须可验证：指标+方法+计算命令）" % k)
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


# ---------- evidence：依据片段逐字回原文 + 定位粒度 ----------

# 定位锚点：页码 / 章节号 / 表号 / 图号 / 句序 / 字段名（abstract/title）。
# 「摘要里」「文中」这类无锚点定位不匹配，会被拒。
_LOC_ANCHOR = re.compile(
    r"(p\.?\s*\d|第\s*\d+\s*页|§|section\s*\d|章|表\s*\d|table\s*\d|图\s*\d|"
    r"fig(?:ure)?\.?\s*\d|第\s*\d+\s*句|sentence\s*\d|abstract|title)", re.I)


def _norm_text(s):
    s = unicodedata.normalize("NFKC", str(s or "")).lower()
    return re.sub(r"\s+", " ", s).strip()


def cmd_evidence(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    recs = {r.get("id"): r for r in d.get("records", []) or []}
    errs, checked = [], 0
    for i, s in enumerate(d.get("screening") or []):
        if s.get("decision") not in ("include", "exclude"):
            continue
        checked += 1
        rid = s.get("record_id")
        r = recs.get(rid) or {}
        corpus = _norm_text(" ".join(str(r.get(k) or "") for k in ("title", "abstract", "text")))
        snip = _norm_text(s.get("evidence_snippet"))
        if not snip:
            errs.append("screening[%d] 缺依据片段" % i)
        elif snip not in corpus:
            errs.append("screening[%d] 依据片段不是记录 %s 原文(title/abstract/text)的逐字子串——禁止复述或编造" % (i, rid))
        loc = str(s.get("evidence_location") or "")
        if not _LOC_ANCHOR.search(loc):
            errs.append("screening[%d] 定位 %r 不含页/节/图表/句/字段级锚点（不接受「摘要里」「文中」式模糊定位）" % (i, loc))
    print(json.dumps({"ok": not errs, "checked": checked, "errors": errs}, ensure_ascii=False))
    return 0 if not errs else 1


# ---------- gain：同输入同权限增益对照 ----------

def cmd_gain(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "error": "json 解析失败: %s" % e}, ensure_ascii=False))
        return 1
    gold = d.get("gold") or {}
    base = d.get("baseline") or {}
    skill = d.get("skill") or {}
    if not gold:
        print(json.dumps({"ok": False, "error": "缺 gold（参考判定）"}, ensure_ascii=False))
        return 1
    for name, m in (("baseline", base), ("skill", skill)):
        if set(m) != set(gold):
            print(json.dumps({"ok": False,
                              "error": "%s 记录集与 gold 不一致：对照必须同输入、同权限，缺/多的记录为 %s"
                              % (name, sorted(set(gold) ^ set(m)))}, ensure_ascii=False))
            return 1
    n = len(gold)
    acc_b = sum(1 for k in gold if base.get(k) == gold[k]) / float(n)
    acc_s = sum(1 for k in gold if skill.get(k) == gold[k]) / float(n)
    improved = sorted(k for k in gold if skill.get(k) == gold[k] and base.get(k) != gold[k])
    regressed = sorted(k for k in gold if skill.get(k) != gold[k] and base.get(k) == gold[k])
    mc = d.get("manual_checks") or {}
    saved = None
    if mc.get("baseline") and mc.get("skill") is not None:
        saved = round((mc["baseline"] - mc["skill"]) / float(mc["baseline"]), 4)
    print(json.dumps({"ok": True, "n": n,
                      "baseline_accuracy": round(acc_b, 4), "skill_accuracy": round(acc_s, 4),
                      "accuracy_delta": round(acc_s - acc_b, 4),
                      "improved_records": improved, "regressed_records": regressed,
                      "manual_checks_saved": saved,
                      "method": "同输入同权限：gold 参考判定下 baseline 与 skill 的决策准确率对照",
                      "command": "python3 scripts/search_tool.py gain gain_input.json"},
                     ensure_ascii=False))
    return 0


# ---------- grade：偏倚风险四档 + 显式阈值汇总分级 ----------

_BIAS_LEVELS = ("明确存在", "可能存在", "未见迹象", "证据不足")


def cmd_grade(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    dims = d.get("dimensions") or []
    if not dims:
        print(json.dumps({"ok": False, "errors": ["缺 dimensions（质量/偏倚维度列表）"]}, ensure_ascii=False))
        return 1
    errs = []
    for i, dim in enumerate(dims):
        lv = dim.get("level")
        if lv not in _BIAS_LEVELS:
            errs.append("dimensions[%d](%s) level 非法：%r（须为 %s 之一）"
                        % (i, dim.get("name"), lv, "/".join(_BIAS_LEVELS)))
            continue
        # 缺证据可弃权：判了「证据不足」以外的档次就必须给出证据片段与位置，否则应弃权
        if lv != "证据不足" and not (dim.get("evidence_snippet") and dim.get("evidence_location")):
            errs.append("dimensions[%d](%s) 判为「%s」却无证据片段/位置——有判断必须有证据，否则应弃权为「证据不足」"
                        % (i, dim.get("name"), lv))
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False))
        return 1
    levels = [dim["level"] for dim in dims]
    # 汇总阈值（显式、可解释，输出中回显实际命中的规则）
    if "明确存在" in levels:
        overall, rule = "高风险", "存在「明确存在」维度 → 高风险"
    elif "可能存在" in levels:
        overall, rule = "中风险（存疑）", "无「明确存在」但存在「可能存在」维度 → 中风险（存疑）"
    elif "证据不足" in levels:
        overall, rule = "证据不足（不可评级）", "无「明确/可能存在」但存在「证据不足」维度 → 不强行评级"
    else:
        overall, rule = "低风险", "全部维度「未见迹象」 → 低风险"
    print(json.dumps({"ok": True, "overall": overall, "rule_applied": rule,
                      "dimension_count": len(dims),
                      "thresholds": {"高风险": "任一维度「明确存在」",
                                     "中风险（存疑）": "无「明确存在」且任一维度「可能存在」",
                                     "证据不足（不可评级）": "前两条不满足且任一维度「证据不足」",
                                     "低风险": "全部维度「未见迹象」"}},
                     ensure_ascii=False))
    return 0


CMDS = {"dedup": cmd_dedup, "audit": cmd_audit, "agreement": cmd_agreement, "schema": cmd_schema,
        "evidence": cmd_evidence, "gain": cmd_gain, "grade": cmd_grade}

if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] in CMDS:
        sys.exit(CMDS[sys.argv[1]](sys.argv[2]))
    print(__doc__)
    sys.exit(2)
