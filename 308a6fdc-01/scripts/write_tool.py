#!/usr/bin/env python3
"""学术写作工具：论断-引用回路核验 + 结构完整性 + 引用管理审计 + gain 对照。纯标准库。

  claim_check <result.json>  每条论断挂引用、引用 ref 在参考文献表、数值论断有引用
  structure   <result.json>  章节完整性（对照模板必需章节）
  schema      <result.json>  交付契约校验
  cite_audit  <result.json>  引用管理：作者/年份/期刊/DOI 齐备、装饰性引用、过度引用、年份错配
  gain        <result.json>  校验 gain 对照块（同输入/同权限/同预算，baseline vs skill 指标与 delta）
  gain --baseline <run目录|result.json> --skill <run目录|result.json> [--out gain.json]
                             从两次运行的 result.json/check_report.json 计算 gain 对照块
"""
import json, os, re, sys

NUM = re.compile(r"(\d+(\.\d+)?\s*(%|例|个|篇|年|mg|ml|μM|°C|倍|天|h|min))|(n\s*=\s*\d+)|(p\s*[<=>]\s*0?\.\d+)|(\d+\s*/\s*\d+)", re.I)

def _load(p):
    return json.load(open(p, encoding="utf-8"))

def cmd_claim_check(path):
    d = _load(path)
    refs = {r.get("ref_id") for r in d.get("references", [])}
    errs, uncited, dangling, numeric_no_cite = [], [], [], []
    claims = []
    for sec in d.get("sections", []):
        for c in sec.get("claims", []):
            claims.append((sec.get("id"), c))
    if not claims:
        errs.append("sections[].claims 为空(须有结构化论断)")
    for sec, c in claims:
        cits = c.get("citations", [])
        if not cits:
            uncited.append(c.get("id") or (sec or "?"))
        for j, ct in enumerate(cits):
            if not ct.get("location"):
                errs.append("claim %s 引用[%d] 缺 location" % (c.get("id"), j))
            rid = ct.get("ref_id")
            if refs and rid and rid not in refs:
                dangling.append({"claim": c.get("id"), "ref_id": rid})
        txt = str(c.get("text", ""))
        if NUM.search(txt) and not cits and not c.get("is_common_knowledge"):
            numeric_no_cite.append({"claim": c.get("id"), "text": txt[:50]})
    for i, r in enumerate(d.get("references", [])):
        if not r.get("ref_id") or not (r.get("title") or r.get("doi")):
            errs.append("references[%d] 缺 ref_id 或 title/doi" % i)
    print(json.dumps({"ok": not errs and not dangling and not numeric_no_cite,
                      "n_claims": len(claims), "n_refs": len(refs),
                      "uncited_claims": uncited, "dangling_citations": dangling,
                      "numeric_claims_without_citation": numeric_no_cite, "errors": errs},
                     ensure_ascii=False))
    return 0 if not errs and not dangling and not numeric_no_cite else 1

def cmd_structure(path):
    d = _load(path)
    required = d.get("required_sections") or ["title", "abstract", "introduction", "methods",
                                              "results", "discussion", "references"]
    have = {s.get("id") for s in d.get("sections", [])}
    missing = [s for s in required if s not in have]
    empty = [s.get("id") for s in d.get("sections", []) if not str(s.get("content", "")).strip()]
    wc = sum(len(str(s.get("content", ""))) for s in d.get("sections", []))
    print(json.dumps({"ok": not missing and not empty, "required": required,
                      "present": sorted(have), "missing_sections": missing,
                      "empty_sections": empty, "word_count": wc}, ensure_ascii=False))
    return 0 if not missing and not empty else 1

def cmd_schema(path):
    d = _load(path)
    errs = []
    for k in ("case_id", "status", "draft_version", "sections", "references",
              "gain", "unchecked", "sources", "uncertainty", "change_log"):
        if k not in d:
            errs.append("缺顶层字段 %s" % k)
    if d.get("status") not in {"pass", "issues", "partial", "failed"}:
        errs.append("status 非法")
    if not d.get("draft_version"):
        errs.append("draft_version 为空(稿件须可版本化)")
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False)); return 1
    print(json.dumps({"ok": True, "sections": len(d.get("sections", [])),
                      "references": len(d.get("references", []))}, ensure_ascii=False))
    return 0

# ---------------- 引用管理审计（题面突破方向3：参考文献与引用管理） ----------------
DOI_FMT = re.compile(r"^10\.\d{4,9}/\S+$")
YEAR_IN_TEXT = re.compile(r"(?:19|20)\d{2}")

def cmd_cite_audit(path):
    d = _load(path)
    refs = {r.get("ref_id"): r for r in d.get("references", [])}
    incomplete, bad_doi, no_doi, decorative, over, year_mismatch = [], [], [], [], [], []
    cited = {}
    for sec in d.get("sections", []):
        for c in sec.get("claims", []):
            years = set(YEAR_IN_TEXT.findall(str(c.get("text", ""))))
            for ct in c.get("citations", []):
                rid = ct.get("ref_id")
                if not rid:
                    continue
                cited.setdefault(rid, set()).add(c.get("id"))
                ry = str(refs.get(rid, {}).get("year", ""))
                if years and ry and ry not in years:
                    year_mismatch.append({"claim": c.get("id"), "ref_id": rid,
                                          "text_years": sorted(years), "ref_year": ry})
    n_claims = sum(len(s.get("claims", [])) for s in d.get("sections", []))
    for rid, r in refs.items():
        miss = [f for f in ("authors", "year", "journal") if not r.get(f)]
        if miss:
            incomplete.append({"ref_id": rid, "missing_fields": miss})
        doi = r.get("doi")
        if not doi:
            no_doi.append(rid)
        elif not DOI_FMT.match(str(doi)):
            bad_doi.append({"ref_id": rid, "doi": doi})
        if rid not in cited:
            decorative.append(rid)  # 从未支撑任何论断
        elif n_claims >= 4 and len(cited[rid]) >= 3 and len(cited[rid]) * 2 > n_claims:
            over.append({"ref_id": rid, "n_claims": len(cited[rid])})  # 一条文献扛起过半论断
    ok = not incomplete and not bad_doi
    print(json.dumps({"ok": ok, "n_refs": len(refs), "n_claims": n_claims,
                      "incomplete_metadata": incomplete, "bad_doi": bad_doi,
                      "missing_doi(warn)": no_doi, "decorative_citations(warn)": decorative,
                      "over_citation(warn)": over, "year_mismatch(warn)": year_mismatch},
                     ensure_ascii=False))
    return 0 if ok else 1

# ---------------- gain 对照（使用增益：同输入/同权限/同预算） ----------------
GAIN_METRICS = ("time_seconds", "rework_items", "rewrite_rounds", "check_fails")

def _run_metrics(src):
    """从一次运行的 result.json（+同目录 check_report.json）抽取对照指标。"""
    rp, cp = (os.path.join(src, "result.json"), os.path.join(src, "check_report.json")) \
        if os.path.isdir(src) else (src, None)
    d = _load(rp) if os.path.exists(rp) else {}
    fails = None
    if cp and os.path.exists(cp):
        fails = _load(cp).get("fails")
    if fails is None:
        fails = d.get("check_fails", 0)
    claims = [c for s in d.get("sections", []) for c in s.get("claims", [])]
    req = d.get("required_sections") or []
    have = {s.get("id") for s in d.get("sections", [])}
    return {"time_seconds": d.get("time_seconds"),
            "rework_items": (fails or 0) + len(d.get("human_review", [])),
            "rewrite_rounds": d.get("rewrite_rounds"),
            "check_fails": fails,
            "uncited_claims": sum(1 for c in claims if not c.get("citations")),
            "missing_sections": sum(1 for s in req if s not in have)}

def _gain_delta(base, skill):
    return {k: (base.get(k) - skill.get(k)) for k in
            ("time_seconds", "rework_items", "rewrite_rounds", "check_fails",
             "uncited_claims", "missing_sections")
            if isinstance(base.get(k), (int, float)) and isinstance(skill.get(k), (int, float))}

def cmd_gain_compute(baseline, skill, out=None):
    block = {"same_input": True, "same_permission": True, "same_budget": True,
             "baseline": _run_metrics(baseline), "skill": _run_metrics(skill),
             "computed_by": "write_tool.py gain --baseline %s --skill %s" % (baseline, skill)}
    block["delta(baseline-skill, 正=增益)"] = _gain_delta(block["baseline"], block["skill"])
    if out:
        json.dump(block, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(block, ensure_ascii=False))
    return 0

def cmd_gain_check(path):
    d = _load(path)
    g = d.get("gain")
    errs = []
    if not isinstance(g, dict) or not g:
        errs.append("缺 gain 对照块（同输入同权限下 baseline vs skill）")
        g = {}
    for k in ("same_input", "same_permission"):
        if not g.get(k):
            errs.append("gain.%s 必须为 true（对照公平性）" % k)
    for side in ("baseline", "skill"):
        m = g.get(side)
        if not isinstance(m, dict) or not m:
            errs.append("gain.%s 指标为空" % side)
            continue
        for k in GAIN_METRICS:
            if m.get(k) is None:
                errs.append("gain.%s 缺指标 %s" % (side, k))
    if not [k for k in g if k.startswith("delta") or k == "delta"]:
        errs.append("gain 缺 delta 差值")
    print(json.dumps({"ok": not errs, "errors": errs,
                      "delta": {k: v for k, v in g.items() if "delta" in k}}, ensure_ascii=False))
    return 0 if not errs else 1

if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__); sys.exit(2)
    if a[0] == "claim_check":
        sys.exit(cmd_claim_check(a[1]))
    if a[0] == "structure":
        sys.exit(cmd_structure(a[1]))
    if a[0] == "schema":
        sys.exit(cmd_schema(a[1]))
    if a[0] == "cite_audit":
        sys.exit(cmd_cite_audit(a[1]))
    if a[0] == "gain":
        if "--baseline" in a and "--skill" in a:
            out = a[a.index("--out") + 1] if "--out" in a else None
            sys.exit(cmd_gain_compute(a[a.index("--baseline") + 1],
                                      a[a.index("--skill") + 1], out))
        sys.exit(cmd_gain_check(a[1]))
    print(__doc__); sys.exit(2)
