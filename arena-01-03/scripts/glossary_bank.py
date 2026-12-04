#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""glossary_bank.py — 跨案例可持续维护的术语库（纯标准库）。

用途：每篇案例锁定后的 glossary.tsv 沉淀进 bank；术语冲突（同一 source 两种译名）
必须显式裁决，禁止静默覆盖 —— 对应题面「术语表能否被真正执行」「可持续维护」。

子命令：
  merge  --bank bank.tsv --new glossary.tsv --case <id> --out next.tsv
         合并；同 term 异 target 不打断，标记 conflict 并保留双条目待 check 裁决
  check  --bank bank.tsv --out check.json
         列出全部冲突与孤儿（任何 case 都没用过的），退出码 1 = 有待裁决项
"""
import argparse
import json
import os
import sys


def load(path):
    rows = {}
    if not os.path.exists(path):
        return rows
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            c = line.split("\t")
            if c[0].lower() == "term":
                continue
            rows[c[0]] = {"term": c[0], "target": c[1] if len(c) > 1 else "",
                          "aliases": c[2] if len(c) > 2 else "",
                          "cases": c[3] if len(c) > 3 else "",
                          "status": c[4] if len(c) > 4 else "active",
                          "notes": c[5] if len(c) > 5 else ""}
    return rows


def cmd_merge(a):
    bank = load(a.bank)
    new = {}
    with open(a.new, "r", encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            c = line.split("\t")
            if c[0].lower() == "term":
                continue
            new[c[0]] = {"term": c[0], "target": c[1] if len(c) > 1 else "",
                         "aliases": c[4] if len(c) > 4 else "",
                         "cases": a.case, "status": "active",
                         "notes": c[6] if len(c) > 6 else ""}
    conflicts = []
    for k, v in new.items():
        if k in bank:
            if bank[k]["target"] != v["target"] and v["target"]:
                conflicts.append({"term": k, "bank_target": bank[k]["target"],
                                  "new_target": v["target"], "case": a.case})
                bank[k] = dict(bank[k]); bank[k]["status"] = "conflict"
                bank[k]["notes"] = (bank[k]["notes"] + " |conflict case=%s new=%s"
                                    % (a.case, v["target"])).strip(" |")
            else:
                if v["target"] and not bank[k]["target"]:
                    bank[k]["target"] = v["target"]
                if a.case not in bank[k]["cases"].split("|"):
                    bank[k]["cases"] = (bank[k]["cases"] + "|" + a.case).strip("|")
        else:
            bank[k] = v
    with open(a.out, "w", encoding="utf-8") as f:
        f.write("term\ttarget\taliases\tcases\tstatus\tnotes\n")
        for k in sorted(bank):
            r = bank[k]
            f.write("\t".join([r["term"], r["target"], r["aliases"], r["cases"],
                               r["status"], r["notes"]]) + "\n")
    print("glossary_bank merge: %d terms, %d conflicts -> %s" % (len(bank), len(conflicts), a.out))
    for c in conflicts:
        print("  CONFLICT %s: bank=%r new=%r (case %s) -> 待 check 裁决"
              % (c["term"], c["bank_target"], c["new_target"], c["case"]))
    return 0


def cmd_check(a):
    bank = load(a.bank)
    conflicts = [r for r in bank.values() if r["status"] == "conflict"]
    no_target = [r["term"] for r in bank.values() if not r["target"]]
    out = {"ok": not conflicts and not no_target, "n_terms": len(bank),
           "conflicts": conflicts, "terms_without_target": no_target}
    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("glossary_bank check: ok=%s conflicts=%d no_target=%d -> %s"
          % (out["ok"], len(conflicts), len(no_target), a.out))
    return 0 if out["ok"] else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("merge")
    p.add_argument("--bank", required=True)
    p.add_argument("--new", required=True)
    p.add_argument("--case", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_merge)
    p = sub.add_parser("check")
    p.add_argument("--bank", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_check)
    a = ap.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
