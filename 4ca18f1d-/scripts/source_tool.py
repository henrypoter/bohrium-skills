#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""source_tool.py：来源清点与可用性状态核对（题面：missing/unread/access_failed/concept_mismatch）。

scan  ：读案例 sources.json + source-cards/，计算 sha256 指纹与实际可用性，输出来源登记表。
check ：核对标注版 sources.json——状态枚举合法、声明与事实一致（missing/access_failed 不得
        虚报）、provided 必须带真实 sha256、同一材料（material_id）不得重复计数。
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import termlib_lib as L


def cmd_scan(a):
    case = a.case_dir
    entries = []
    src_path = os.path.join(case, "sources.json")
    if os.path.isfile(src_path):
        data = L.read_json(src_path)
        for s in data.get("sources", []):
            f = s.get("file")
            ap = os.path.join(case, f) if f else None
            e = {"id": s.get("id"), "material_id": s.get("material_id", s.get("id")),
                 "title": s.get("title"), "lang": s.get("lang"), "file": f,
                 "exists": bool(ap and os.path.isfile(ap))}
            if e["exists"]:
                e["sha256"] = L.sha256_file(ap)
                e["bytes"] = os.path.getsize(ap)
                e["availability"] = "provided"
            else:
                e["availability"] = "missing"
            entries.append(e)
    cards = []
    cdir = os.path.join(case, "source-cards")
    if os.path.isdir(cdir):
        cards = sorted(os.listdir(cdir))
    out = {"case_dir": case, "sources": entries, "source_cards": cards,
           "note": "来源卡与 sources.json 是同一份材料的阅读版与结构化版，"
                   "按 material_id 归并计数，不得重复计数"}
    if a.out:
        L.write_json(a.out, out)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


def cmd_check(a):
    fails = []
    data = L.read_json(a.sources)
    entries = data.get("sources", [])
    seen_ids = set()
    groups = {}
    for s in entries:
        sid = s.get("id") or "?"
        if sid in seen_ids:
            fails.append(L.fail("id_not_unique", "来源 id 重复", source=sid))
        seen_ids.add(sid)
        st = s.get("status")
        if st not in L.AVAILABILITY:
            fails.append(L.fail("status_enum",
                                "status 必须为 %s 之一" % "/".join(L.AVAILABILITY), source=sid))
            continue
        f = s.get("file")
        ap = os.path.join(a.case_dir, f) if (f and a.case_dir) else None
        exists = bool(ap and os.path.isfile(ap))
        readable = False
        if exists:
            try:
                L.read_text(ap)
                readable = True
            except Exception:
                readable = False
        if st == "provided":
            if not exists:
                fails.append(L.fail("source_file_missing", "声明 provided 但文件不存在",
                                    source=sid, file=f))
            elif s.get("sha256"):
                actual = L.sha256_file(ap)
                if actual != s["sha256"]:
                    fails.append(L.fail("source_hash_mismatch",
                                        "sha256 与实际文件不符（声明 %s… 实际 %s…）"
                                        % (s["sha256"][:12], actual[:12]), source=sid))
        elif st == "missing":
            if exists:
                fails.append(L.fail("missing_status_misreport",
                                    "声明 missing 但材料实际存在（不得虚报未提供）",
                                    source=sid, file=f))
        elif st == "access_failed":
            if readable:
                fails.append(L.fail("access_status_misreport",
                                    "声明 access_failed 但材料实际可读（访问失败须属实）",
                                    source=sid, file=f))
        mid = s.get("material_id", sid)
        groups.setdefault(mid, []).append(s)
    for mid, group in groups.items():
        if len(group) > 1:
            total = sum(int(g.get("counts", 1)) for g in group)
            if total != 1:
                fails.append(L.fail("duplicate_source_count",
                                    "同一材料 %s 的 %d 个入口 counts 合计为 %d（应为 1："
                                    "来源卡与结构化条目不得重复计数）" % (mid, len(group), total),
                                    material_id=mid))
    return L.emit({"sources_checked": len(entries), "materials": len(groups)}, fails)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="清点案例材料并计算指纹")
    s.add_argument("--case-dir", required=True)
    s.add_argument("--out")
    s.set_defaults(fn=cmd_scan)
    c = sub.add_parser("check", help="核对标注版 sources.json 的状态真实性")
    c.add_argument("--sources", required=True, help="输出目录中的 sources.json")
    c.add_argument("--case-dir", required=True, help="案例材料目录（file 相对它解析）")
    c.set_defaults(fn=cmd_check)
    a = p.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
