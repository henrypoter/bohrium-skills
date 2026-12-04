#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""validate_result.py — result.json 闭环审计（纯标准库）。

机检四道硬约束（对应题面『判断本课题是否做对』）：
  1. 逐字引文回原文：bilingual[].source_excerpt 与 evidence[].quote 必须是原文
     manifest 中对应段/全文的逐字子串（空白归一后比较），否则 evidence_verbatim FAIL。
  2. 定位到段/页：每条结果必须带 para_id + page，且 para_id 存在于 manifest。
  3. 真算不编造：result.metrics 中的 coverage_rate / term_consistency_rate /
     anchor_failures 必须与 align/terms/anchors 机检输出完全一致（复算比对）。
  4. 闭环跑通 + 状态诚实：status=success 要求 align/terms/anchors 全部 ok 且 gaps 为空；
     status=partial 要求 gaps/uncertainty 非空且逐条有 action。

用法：
  python3 scripts/validate_result.py verify \
      --result /app/output/result.json --manifest work/manifest.json \
      --align work/align.json --terms work/terms.json --anchors work/anchors.json \
      [--gain work/gain.json] --out work/validation.json
退出码：0 全部通过；1 存在 FAIL 检查项。
"""
import argparse
import json
import os
import re
import sys


def read_json(p):
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


CONTRACT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "schemas", "result_contract.json")


def load_contract():
    try:
        return read_json(CONTRACT_PATH)
    except Exception:
        return {"required_top": ["case_id", "status", "bilingual", "metrics", "uncertainty",
                                 "evidence", "gain", "change_records"],
                "status_enum": ["success", "partial", "cannot_determine", "refused"]}


def cmd_verify(args):
    result = read_json(args.result)
    manifest = read_json(args.manifest)
    align = read_json(args.align)
    terms = read_json(args.terms)
    anchors = read_json(args.anchors)
    gain = read_json(args.gain) if args.gain else None
    contract = load_contract()

    checks = []

    def add(cid, ok, detail):
        checks.append({"check": cid, "ok": bool(ok), "detail": detail})

    # ---- 1. 结构契约 ----
    missing_top = [k for k in contract["required_top"] if k not in result]
    add("contract_required_fields", not missing_top,
        "缺顶层字段: %s" % missing_top if missing_top else "required_top 齐全")
    st = result.get("status")
    add("contract_status_enum", st in contract["status_enum"],
        "status=%r 合法" % st if st in contract["status_enum"] else "status=%r 非法" % st)

    para_by_id = {p["para_id"]: p for p in manifest["paragraphs"]}
    full_norm = norm(manifest.get("normalized_full_text", ""))

    # ---- 2. 逐字引文回原文 + 定位到段/页 ----
    bad_loc, bad_verbatim = [], []
    for e in result.get("bilingual", []):
        pid = e.get("para_id")
        if pid not in para_by_id:
            bad_loc.append(pid)
            continue
        p = para_by_id[pid]
        if "page" not in e:
            bad_loc.append(pid + "(no page)")
        elif str(e["page"]).split("-")[0] != str(p["page_start"]):
            bad_loc.append("%s(page %s!=%s)" % (pid, e.get("page"), p["page_start"]))
        exc = e.get("source_excerpt", "")
        if e.get("status") == "translated":
            if not exc or norm(exc) not in norm(p["text"]):
                bad_verbatim.append(pid)
    add("evidence_locate_para_page", not bad_loc,
        "全部条目定位到存在的段与页" if not bad_loc else "定位失败: %s" % bad_loc)
    add("evidence_verbatim_source", not bad_verbatim,
        "全部 translated 条目 source_excerpt 逐字回查到原段"
        if not bad_verbatim else "source_excerpt 非原文逐字子串: %s" % bad_verbatim)

    bad_quote = []
    for i, ev in enumerate(result.get("evidence", [])):
        q = norm(ev.get("quote", ""))
        pid = ev.get("para_id")
        if pid and pid not in para_by_id:
            bad_quote.append("%d(para_id %s 不存在)" % (i, pid))
            continue
        # 逐字回查：全文归一文本 或 指定段原文（跨页接续段的拼接文本在 manifest 中）
        in_full = bool(q) and q in full_norm
        in_para = bool(q) and pid in para_by_id and q in norm(para_by_id[pid]["text"])
        if not (in_full or in_para):
            bad_quote.append(i)
    add("evidence_verbatim_quote", not bad_quote,
        "全部 evidence.quote 逐字回查到原文" if not bad_quote else "quote 未回查: %s" % bad_quote)

    # ---- 3. 真算不编造：指标复算 ----
    m = result.get("metrics", {})
    expect = {"coverage_rate": align.get("coverage_rate"),
              "term_consistency_rate": terms.get("term_consistency_rate"),
              "anchor_failures": anchors.get("n_failures")}
    mism = []
    for k, v in expect.items():
        got = m.get(k)
        if got is None or (isinstance(v, float) and abs(float(got) - v) > 1e-9) \
           or (isinstance(v, int) and got != v):
            mism.append("%s: result=%r 机检=%r" % (k, got, v))
    add("metrics_recomputed_not_fabricated", not mism,
        "指标与机检复算一致" if not mism else "指标编造/不一致: %s" % mism)

    n_bil = len(result.get("bilingual", []))
    add("bilingual_alignment_rows", n_bil == manifest.get("n_paragraphs"),
        "bilingual 行数 %d == 原文段数 %d" % (n_bil, manifest.get("n_paragraphs"))
        if n_bil == manifest.get("n_paragraphs")
        else "bilingual 行数 %d != 原文段数 %d（漏/多段）" % (n_bil, manifest.get("n_paragraphs")))

    # ---- 4. 状态诚实 + 闭环 ----
    gaps = result.get("gaps", [])
    unc = result.get("uncertainty", [])
    all_ok = align.get("ok") and terms.get("ok") and anchors.get("ok")
    if st == "success":
        add("status_honest", all_ok and not gaps,
            "success：机检全过且无 gap" if (all_ok and not gaps)
            else "声称 success 但机检未全过或 gaps 非空（gaps=%d align_ok=%s terms_ok=%s anchors_ok=%s）"
                 % (len(gaps), align.get("ok"), terms.get("ok"), anchors.get("ok")))
    elif st == "partial":
        add("status_honest", bool(gaps or unc),
            "partial：已列明 gaps/uncertainty" if (gaps or unc)
            else "声称 partial 但未列任何 gap/uncertainty")
    elif st == "cannot_determine":
        add("status_honest", bool(gaps or unc or result.get("refusal_reason")),
            "cannot_determine：已说明原因" if (gaps or unc or result.get("refusal_reason"))
            else "cannot_determine 但未说明原因")
    else:
        add("status_honest", st == "refused" and bool(result.get("refusal_reason")),
            "refused：已给出拒答原因" if result.get("refusal_reason") else "refused 缺拒答原因")

    for i, u in enumerate(unc):
        if not u.get("action"):
            checks.append({"check": "uncertainty_has_action", "ok": False,
                           "detail": "uncertainty[%d] 缺 action（人工接管点）" % i})
            break
    else:
        checks.append({"check": "uncertainty_has_action", "ok": True,
                       "detail": "全部 uncertainty 带 action"})

    # ---- 5. gain 对照诚实性 ----
    g = result.get("gain", {})
    gstat = g.get("status")
    if gstat == "baseline_not_provided":
        add("gain_honest", True, "gain.status=baseline_not_provided（不填提升分）")
    elif gstat == "computed":
        ok = gain is not None and gain.get("gain_status") == "computed"
        add("gain_honest", ok, "gain 由 term_tool gain 真算" if ok
            else "声称 computed 但未提供同输入同权限 gain.json")
    else:
        add("gain_honest", False, "gain.status=%r 非法" % gstat)

    ok_all = all(c["ok"] for c in checks)
    out = {"ok": ok_all, "n_checks": len(checks), "n_fail": sum(1 for c in checks if not c["ok"]),
           "checks": checks}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("validate: %d/%d checks passed -> %s" % (sum(1 for c in checks if c["ok"]),
                                                   len(checks), args.out))
    for c in checks:
        if not c["ok"]:
            print("  FAIL %s: %s" % (c["check"], c["detail"]))
    return 0 if ok_all else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("verify")
    p.add_argument("--result", required=True)
    p.add_argument("--manifest", required=True)
    p.add_argument("--align", required=True)
    p.add_argument("--terms", required=True)
    p.add_argument("--anchors", required=True)
    p.add_argument("--gain", default=None)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_verify)
    args = ap.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
