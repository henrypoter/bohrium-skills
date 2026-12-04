#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""maintain_tool.py：旧表维护核对（C03 判据：保留原始版本与稳定 ID、记录合并去向与
修改前后值、不因访问受限静默删除条目、每次修改都有 changes.json 记录）。

diff：对比旧表与新表 + changes.json——
  - 基线指纹核对（base_hash_mismatch）
  - 变更类型枚举与前后值（change_type_invalid / change_without_values）
  - 归并必须记录去向与理据且去向存在（merge_without_destination /
    merge_without_justification / merged_into_unknown）
  - 旧条目在新表消失但无 merge/delete 记录（silent_deletion）
  - 同一概念换了 ID（id_not_stable）
  - 旧条目内容变了但无变更记录（unrecorded_modification）
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import termlib_lib as L


def cmd_diff(a):
    fails = []
    old = {t.get("id"): t for t in L.read_json(a.old).get("terms", [])}
    new = {t.get("id"): t for t in L.read_json(a.new).get("terms", [])}
    ch = L.read_json(a.changes)
    changes = ch.get("changes", [])

    base = ch.get("base_version") or {}
    if base.get("sha256"):
        actual = L.sha256_file(a.old)
        if actual != base["sha256"]:
            fails.append(L.fail("base_hash_mismatch",
                                "changes.json 记录的基线 sha256 与旧表实际指纹不符"
                                "（原始版本未忠实保留）"))

    recorded = {}
    for c in changes:
        tid = c.get("term_id") or "?"
        ctype = c.get("type")
        recorded.setdefault(tid, []).append(c)
        if ctype not in L.CHANGE_TYPE:
            fails.append(L.fail("change_type_invalid",
                                "变更类型必须为 %s 之一" % "/".join(L.CHANGE_TYPE), term=tid))
            continue
        if ctype in ("update", "supplement"):
            if c.get("before") is None or c.get("after") is None:
                fails.append(L.fail("change_without_values",
                                    "变更记录缺少修改前/后值", term=tid))
        if ctype == "merge":
            dest = c.get("merged_into")
            if not dest:
                fails.append(L.fail("merge_without_destination", "归并未记录合并去向", term=tid))
            elif dest not in new:
                fails.append(L.fail("merged_into_unknown", "合并去向在新表中不存在",
                                    term=tid, merged_into=dest))
            if not L.norm(c.get("justification")):
                fails.append(L.fail("merge_without_justification", "归并未给出理据", term=tid))
        if ctype == "delete" and not L.norm(c.get("justification")):
            fails.append(L.fail("merge_without_justification",
                                "删除必须给出理据（不得静默删除）", term=tid))

    for oid, ot in old.items():
        if oid not in new:
            recs = recorded.get(oid, [])
            if not any(r.get("type") in ("merge", "delete") for r in recs):
                fails.append(L.fail("silent_deletion",
                                    "旧条目 %s 在新表中消失且无归并/删除记录" % oid, term=oid))
        else:
            if new[oid] != ot and oid not in recorded:
                fails.append(L.fail("unrecorded_modification",
                                    "条目 %s 内容变化但 changes.json 无记录" % oid, term=oid))

    old_by_form = {}
    for oid, ot in old.items():
        old_by_form[(L.key_norm(ot.get("zh")), L.key_norm(ot.get("en")))] = oid
    for nid, nt in new.items():
        key = (L.key_norm(nt.get("zh")), L.key_norm(nt.get("en")))
        if key in old_by_form and old_by_form[key] != nid:
            fails.append(L.fail("id_not_stable",
                                "同一概念（%s/%s）旧 ID %s 被换成 %s（稳定 ID 不得更换）"
                                % (nt.get("zh"), nt.get("en"), old_by_form[key], nid), term=nid))

    return L.emit({"old": len(old), "new": len(new), "changes": len(changes)}, fails)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("diff", help="旧表→新表维护核对")
    d.add_argument("--old", required=True, help="旧版术语表（原始版本）")
    d.add_argument("--new", required=True, help="新版术语表")
    d.add_argument("--changes", required=True, help="changes.json")
    d.set_defaults(fn=cmd_diff)
    a = p.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
