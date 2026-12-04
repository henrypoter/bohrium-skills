#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""table_tool.py：术语表 + 待补证表结构与关联检查（题面：字段齐全、归并有据、
无法确认的条目进待补证表并说明原因、不得编造凑数、collected 仅表示整理者收录）。

check：
  - 字段齐全（field_required）与稳定 ID 格式（id_format）与唯一（id_not_unique）
  - status 枚举 collected|merged（status_enum；评审结论如 approved 不属于收录状态）
  - origin 枚举 existing|supplemented|new（origin_invalid；区分已有/补证/新增）
  - merged 必须带 merged_into 与归并理据（merge_without_destination /
    merge_without_justification）
  - collected 必须有证据（collected_without_evidence；无据凑数禁止）
  - 术语↔证据引用双向可解析（term_evidence_unknown / evidence_term_unknown）
  - 待补证表：原因枚举（pending_reason_invalid）+ 具体说明（pending_note_missing），
    且不得与已收录条目重复（pending_duplicates_collected）
  - 数量目标缺口必须由待补证表解释，不得用无据条目填数（target_shortfall_unexplained）
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import termlib_lib as L

TERM_FIELDS = ["id", "zh", "en", "subdomain", "definition", "usage_boundary",
               "aliases", "evidence_ids", "status", "origin"]
EVIDENCE_FIELDS = ["id", "term_ids", "source_id", "quote", "locator", "reading_scope"]
PENDING_FIELDS = ["id", "reason", "note"]


def _fields(obj, required, kind, oid, fails):
    for f in required:
        if f not in obj or obj[f] is None or (isinstance(obj[f], str) and not L.norm(obj[f])):
            fails.append(L.fail("field_required", "%s 缺少必填字段 %s" % (kind, f), id=oid))


def cmd_check(a):
    fails = []
    terms = L.read_json(a.terms).get("terms", [])
    pending = L.read_json(a.pending).get("pending", []) if a.pending else []
    evid = L.read_json(a.evidence).get("evidence", []) if a.evidence else []

    term_ids, pending_ids, evid_ids = set(), set(), set()
    collected_forms = set()
    n_collected = 0

    for t in terms:
        tid = t.get("id") or "?"
        _fields(t, TERM_FIELDS, "术语条目", tid, fails)
        if not L.ID_RE["term"].match(str(t.get("id") or "")):
            fails.append(L.fail("id_format", "术语 ID 须为 T + ≥3 位数字（稳定 ID 约定）", id=tid))
        if tid in term_ids:
            fails.append(L.fail("id_not_unique", "术语 ID 重复", id=tid))
        term_ids.add(tid)
        st = t.get("status")
        if st not in L.TERM_STATUS:
            fails.append(L.fail("status_enum",
                                "status 必须为 collected|merged（collected 仅表示整理者收录，"
                                "评审状态须单独记录）", id=tid))
        if t.get("origin") not in L.ORIGIN:
            fails.append(L.fail("origin_invalid",
                                "origin 必须为 existing|supplemented|new（区分已有/补证/新增）",
                                id=tid))
        if st == "merged":
            if not t.get("merged_into"):
                fails.append(L.fail("merge_without_destination", "归并条目未记录合并去向", id=tid))
            if not L.norm(t.get("merge_justification")):
                fails.append(L.fail("merge_without_justification", "归并条目未给出理据", id=tid))
        if st == "collected":
            n_collected += 1
            if not t.get("evidence_ids"):
                fails.append(L.fail("collected_without_evidence",
                                    "收录条目无证据（不得为凑数量收录无据条目）", id=tid))
            collected_forms.add(L.key_norm(t.get("zh")) + "|" + L.key_norm(t.get("en")))
            for al in t.get("aliases") or []:
                collected_forms.add(L.key_norm(al) + "|" + L.key_norm(t.get("en")))

    for p in pending:
        pid = p.get("id") or "?"
        _fields(p, PENDING_FIELDS, "待补证条目", pid, fails)
        if not L.ID_RE["pending"].match(str(p.get("id") or "")):
            fails.append(L.fail("id_format", "待补证 ID 须为 P + ≥3 位数字", id=pid))
        if pid in pending_ids:
            fails.append(L.fail("id_not_unique", "待补证 ID 重复", id=pid))
        pending_ids.add(pid)
        if p.get("reason") not in L.PENDING_REASON:
            fails.append(L.fail("pending_reason_invalid",
                                "待补证原因必须为 %s 之一" % "/".join(L.PENDING_REASON), id=pid))
        if p.get("zh") and p.get("en"):
            if L.key_norm(p["zh"]) + "|" + L.key_norm(p["en"]) in collected_forms:
                fails.append(L.fail("pending_duplicates_collected",
                                    "同一中英对既收录又在待补证表", id=pid))

    for e in evid:
        eid = e.get("id") or "?"
        _fields(e, EVIDENCE_FIELDS, "证据条目", eid, fails)
        if not L.ID_RE["evidence"].match(str(e.get("id") or "")):
            fails.append(L.fail("id_format", "证据 ID 须为 E + ≥3 位数字", id=eid))
        if eid in evid_ids:
            fails.append(L.fail("id_not_unique", "证据 ID 重复", id=eid))
        evid_ids.add(eid)

    for t in terms:
        for eid in t.get("evidence_ids") or []:
            if eid not in evid_ids:
                fails.append(L.fail("term_evidence_unknown", "术语引用的证据不存在",
                                    term=t.get("id"), evidence=eid))
    for e in evid:
        for tid in e.get("term_ids") or []:
            if tid not in term_ids and tid not in pending_ids:
                fails.append(L.fail("evidence_term_unknown", "证据关联的条目不存在",
                                    evidence=e.get("id"), term=tid))

    if a.target is not None and n_collected < a.target and not pending:
        fails.append(L.fail("target_shortfall_unexplained",
                            "收录 %d 条低于目标 %d 条，但待补证表为空：缺口必须以待补证条目"
                            "说明原因，不得编造凑数" % (n_collected, a.target)))

    return L.emit({"terms": len(terms), "collected": n_collected,
                   "pending": len(pending), "evidence": len(evid)}, fails)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="术语表/待补证表/证据关联检查")
    c.add_argument("--terms", required=True)
    c.add_argument("--pending")
    c.add_argument("--evidence")
    c.add_argument("--target", type=int, default=None, help="建表数量目标（可选）")
    c.set_defaults(fn=cmd_check)
    a = p.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
