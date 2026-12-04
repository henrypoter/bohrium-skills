#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""evidence_tool.py：逐条证据核验（题面硬判据：逐字引文回原文、定位到段、真算不编造）。

verify：对 evidence.json 每条证据核对——
  - 来源与术语关联存在（evidence_source_unknown / evidence_term_unknown）
  - 引文逐字回到来源材料并落在声明的定位单元（quote_not_verbatim / locator_not_found /
    locator_mismatch）
  - 引文确实在讲该术语（zh/en/别名任一出现），关键词都不出现的段落不能当证据
    （quote_not_about_term；题面：关键词出现本身不等于定义成立，反之引文必须与条目相关）
  - 实际阅读范围必填（reading_scope_missing）
  - 被收录（collected）条目的证据只能来自 provided 来源；unread/access_failed/missing
    来源只能用于解释待补证原因（evidence_from_unusable_source）
  - 定义与使用边界中的每个数值都必须能在该条目的证据引文中找到（fabricated_number）
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import termlib_lib as L


def cmd_verify(a):
    fails = []
    ev = L.read_json(a.evidence).get("evidence", [])
    terms = {t.get("id"): t for t in L.read_json(a.terms).get("terms", [])}
    pending = {}
    if a.pending and os.path.isfile(a.pending):
        pending = {p.get("id"): p for p in L.read_json(a.pending).get("pending", [])}
    sources = {s.get("id"): s for s in L.read_json(a.sources).get("sources", [])}
    text_cache = {}

    def material_text(s):
        f = s.get("file")
        if not f:
            return None
        ap = os.path.join(a.case_dir, f)
        if ap not in text_cache:
            text_cache[ap] = L.read_text(ap) if os.path.isfile(ap) else None
        return text_cache[ap]

    for e in ev:
        eid = e.get("id") or "?"
        sid = e.get("source_id")
        s = sources.get(sid)
        if s is None:
            fails.append(L.fail("evidence_source_unknown", "证据引用的来源不存在", evidence=eid,
                                source=sid))
            continue
        tids = e.get("term_ids") or []
        linked = []
        for tid in tids:
            if tid in terms:
                linked.append(terms[tid])
            elif tid in pending:
                linked.append(pending[tid])
            else:
                fails.append(L.fail("evidence_term_unknown", "证据关联的条目不存在",
                                    evidence=eid, term=tid))
        if not L.norm(e.get("reading_scope")):
            fails.append(L.fail("reading_scope_missing", "未记录实际阅读范围", evidence=eid))
        # 可用性：collected 条目的证据只能来自 provided 来源
        collected_linked = [t for t in linked
                            if t.get("id") in terms and t.get("status", "collected") == "collected"]
        if collected_linked and s.get("status") != "provided":
            fails.append(L.fail("evidence_from_unusable_source",
                                "收录条目 %s 的证据来自 %s 状态来源（未读/缺失/访问失败的"
                                "来源只能用于解释待补证原因）"
                                % ("/".join(t["id"] for t in collected_linked), s.get("status")),
                                evidence=eid, source=sid))
            continue
        text = material_text(s)
        if text is None:
            if collected_linked:
                fails.append(L.fail("evidence_source_unknown",
                                    "来源材料文件不可读", evidence=eid, source=sid))
            continue
        rule, msg = L.locate_quote(text, e.get("locator"), e.get("quote"))
        if rule:
            fails.append(L.fail(rule, msg, evidence=eid, source=sid,
                                locator=e.get("locator")))
            continue
        # 引文必须与至少一个关联条目相关（zh/en/别名任一出现）
        q = L.key_norm(e.get("quote"))
        about = False
        for t in linked:
            forms = [t.get("zh"), t.get("en")] + list(t.get("aliases") or [])
            if any(f and L.key_norm(f) in q for f in forms):
                about = True
                break
        if linked and not about:
            fails.append(L.fail("quote_not_about_term",
                                "引文中未出现关联条目的中/英文表达或别名，不能作为该条目证据",
                                evidence=eid))
    # 数值真算不编造：collected 条目定义+边界中的数值必须出现在其证据引文里
    for tid, t in terms.items():
        if t.get("status", "collected") != "collected":
            continue
        declared = L.numbers((t.get("definition") or "") + " " + (t.get("usage_boundary") or ""))
        if not declared:
            continue
        quotes = " ".join(L.norm(e.get("quote")) for e in ev
                          if tid in (e.get("term_ids") or []))
        available = L.numbers(quotes)
        missing = sorted(declared - available)
        if missing:
            fails.append(L.fail("fabricated_number",
                                "条目 %s 定义/边界中的数值 %s 未出现在其任何证据引文中"
                                % (tid, "/".join(missing)), term=tid))
    return L.emit({"evidence_checked": len(ev)}, fails)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify", help="逐条核验证据")
    v.add_argument("--evidence", required=True)
    v.add_argument("--terms", required=True)
    v.add_argument("--pending")
    v.add_argument("--sources", required=True)
    v.add_argument("--case-dir", required=True, help="案例材料目录（来源 file 相对它解析）")
    v.set_defaults(fn=cmd_verify)
    a = p.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
