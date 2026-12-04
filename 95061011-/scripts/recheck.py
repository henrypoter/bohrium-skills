#!/usr/bin/env python3
"""Comparison reuse & re-check tooling (stdlib only) — 突破方向五.

  python3 scripts/recheck.py snapshot  --work W [--out W/matrix_snapshot.json]
  python3 scripts/recheck.py diff      --before S1.json --after S2.json
  python3 scripts/recheck.py stability --snapshots S1.json S2.json [S3.json ...]

snapshot freezes the field x document matrix into cell fingerprints
(value + unit + caliber + locator + verbatim-quote hash) keyed by each paper's
content_sha256, so anyone can re-run extraction and compare cell by cell.
diff compares two snapshots and shows which cells actually changed: when only
a new paper is added, the previously filled cells stay bit-identical, which is
the evidence that the table can be extended without redoing the whole matrix.
stability runs the same input through the Skill twice or more and reports
per-cell agreement (字段口径是否漂移).
All three are pure arithmetic over recorded artifacts. They never invent a
value and never claim agreement the files do not show.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict

SNAP_VERSION = "1.0.0"
FIELDS = ["research_object", "data_source", "method", "condition", "metric",
          "metric_value", "main_conclusion", "limitation"]
DIMS6 = ["task", "metric", "unit", "object", "condition", "budget"]


def qn(v):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC",
                 str(v or ""))).lower()


def fp(*parts):
    h = hashlib.sha256()
    for p in parts:
        h.update(json.dumps(p, ensure_ascii=False, sort_keys=True,
                            default=str).encode("utf-8"))
        h.update(b"\x1f")
    return h.hexdigest()[:16]


def load_json(path, default=None):
    if not path or not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def read_cards(path):
    cards = []
    if not os.path.exists(path):
        return cards
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                c = json.loads(line)
                c["_line"] = i
                cards.append(c)
            except ValueError:
                cards.append({"_line": i, "_parse_error": True})
    return cards


def snapshot(work, out=None):
    index = load_json(os.path.join(work, "corpus_index.json"),
                      {"documents": []})
    cards = [c for c in read_cards(os.path.join(work, "evidence_cards.jsonl"))
             if "_parse_error" not in c]
    relations = load_json(os.path.join(work, "relations.json"), []) or []
    meta = load_json(os.path.join(work, "case_meta.json"), {}) or {}
    materials = {d.get("source_document_id"): {
        "content_sha256": d.get("content_sha256"),
        "content_bytes": d.get("content_bytes"),
        "paragraph_count": d.get("paragraph_count")}
        for d in index.get("documents", [])}
    ptexts = {p.get("paragraph_id"): p.get("text", "")
              for d in index.get("documents", [])
              for p in d.get("paragraphs", [])}
    cells = defaultdict(list)
    ungrounded = []
    for c in cards:
        pid = c.get("paragraph_id")
        quote_ok = bool(c.get("quote")) and \
            qn(c.get("quote")) in qn(ptexts.get(pid, ""))
        if not quote_ok:
            ungrounded.append({"line": c.get("_line"),
                               "source_document_id": c.get("source_document_id"),
                               "field": c.get("field"),
                               "reason": "quote not verbatim in cited paragraph"})
        cal = c.get("caliber") or {}
        cells["%s::%s" % (c.get("field"), c.get("source_document_id"))].append({
            "value": str(c.get("value", "")),
            "unit": str(c.get("unit", "")),
            "caliber": {k: qn(cal.get(k)) for k in DIMS6 if cal.get(k) is not None},
            "value_state": c.get("value_state"),
            "locator": pid, "sentence_id": c.get("sentence_id"),
            "quote_sha": fp(qn(c.get("quote"))),
            "quote_ok": quote_ok,
            "cell_sha": fp(str(c.get("value", "")), str(c.get("unit", "")),
                           {k: qn(cal.get(k)) for k in DIMS6 if
                            cal.get(k) is not None}, pid, c.get("value_state")),
        })
    for key in cells:
        cells[key].sort(key=lambda e: (e["locator"] or "", e["value"],
                                       e["unit"], e["quote_sha"]))
    rel_rows = [{"index": i, "dimension": r.get("dimension"),
                 "relation": r.get("relation"),
                 "documents": sorted(r.get("documents", []) or []),
                 "blocking_dims": sorted(r.get("blocking_dims", []) or []),
                 "attribution": r.get("attribution"),
                 "rel_sha": fp(r.get("dimension"), r.get("relation"),
                               sorted(r.get("documents", []) or []),
                               sorted(r.get("blocking_dims", []) or []),
                               r.get("attribution"), qn(r.get("explanation")))}
                for i, r in enumerate(relations) if isinstance(r, dict)]
    snap = {"snapshot_version": SNAP_VERSION,
            "case_id": meta.get("case_id", "unknown"),
            "materials": materials,
            "documents": sorted(materials),
            "fields": FIELDS,
            "cells": {k: v for k, v in sorted(cells.items())},
            "cell_count": sum(len(v) for v in cells.values()),
            "filled_cells": len(cells),
            "relations": rel_rows,
            "ungrounded_cards": ungrounded}
    snap["matrix_sha"] = fp({k: [e["cell_sha"] for e in v]
                             for k, v in snap["cells"].items()}, rel_rows)
    path = out or os.path.join(work, "matrix_snapshot.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    print(json.dumps({"snapshot": path, "case_id": snap["case_id"],
                      "documents": snap["documents"],
                      "filled_cells": snap["filled_cells"],
                      "cell_count": snap["cell_count"],
                      "ungrounded_cards": len(ungrounded),
                      "matrix_sha": snap["matrix_sha"]},
                     ensure_ascii=False, indent=1))
    # Ungrounded cards are a reproducibility hazard: the frozen snapshot must
    # not smuggle in quotes a reviewer cannot find in the cited paragraph.
    return 1 if ungrounded else 0


def diff(before_path, after_path):
    before, after = load_json(before_path), load_json(after_path)
    if before is None or after is None:
        print(json.dumps({"ok": False, "error": "snapshot file missing"},
                         ensure_ascii=False))
        return 1
    if before.get("case_id") != after.get("case_id"):
        print(json.dumps({"ok": False, "error": "case_id 不同，不可直接 diff: %s vs %s"
                          % (before.get("case_id"), after.get("case_id"))},
                         ensure_ascii=False))
        return 1
    bc = {k: [e["cell_sha"] for e in v] for k, v in before.get("cells", {}).items()}
    ac = {k: [e["cell_sha"] for e in v] for k, v in after.get("cells", {}).items()}
    added = sorted(set(ac) - set(bc))
    removed = sorted(set(bc) - set(ac))
    changed = sorted(k for k in set(bc) & set(ac) if bc[k] != ac[k])
    unchanged = sorted(k for k in set(bc) & set(ac) if bc[k] == ac[k])
    new_docs = sorted(set(after.get("documents", [])) -
                      set(before.get("documents", [])))
    dropped_docs = sorted(set(before.get("documents", [])) -
                          set(after.get("documents", [])))
    touched = sorted({c.split("::", 1)[1] for c in added + changed + removed
                      if "::" in c} | set(new_docs))
    rel_b = {r["index"]: r["rel_sha"] for r in before.get("relations", [])}
    rel_a = {r["index"]: r["rel_sha"] for r in after.get("relations", [])}
    material_drift = []
    for d in sorted(set(before.get("materials", {})) &
                    set(after.get("materials", {}))):
        b = (before["materials"][d] or {}).get("content_sha256")
        a = (after["materials"][d] or {}).get("content_sha256")
        if b != a:
            material_drift.append({"source_document_id": d,
                                   "before": b, "after": a})
    total = len(set(bc) | set(ac))
    reused = len(unchanged)
    report = {
        "diff_version": SNAP_VERSION,
        "before_matrix_sha": before.get("matrix_sha"),
        "after_matrix_sha": after.get("matrix_sha"),
        "new_documents": new_docs, "dropped_documents": dropped_docs,
        "cells_added": added, "cells_removed": removed,
        "cells_changed": changed, "cells_unchanged": reused,
        "cells_total": total,
        "reused_pct": round(100.0 * reused / total, 1) if total else 100.0,
        "documents_touched": touched,
        "relations_added": len(set(rel_a.values()) - set(rel_b.values())),
        "relations_changed": [i for i in set(rel_b) & set(rel_a)
                             if rel_b[i] != rel_a[i]],
        "material_drift": material_drift,
        "verdict": ("incremental_update_ok" if reused and not material_drift
                    and not dropped_docs else
                    "material_changed_redo_needed" if material_drift
                    else "full_rebuild"),
        "note": "cells_unchanged 即新增论文时无需重做的格子；material_drift 非空"
                "说明原论文换了版本，对应列必须重抽，不能沿用旧值。",
        "recheck_command": "python3 scripts/recheck.py diff --before %s --after %s"
                           % (before_path, after_path)}
    with open(os.path.join(os.path.dirname(os.path.abspath(after_path)) or ".",
                           "matrix_diff.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if not material_drift else 1


def stability(paths):
    snaps = []
    for p in paths:
        s = load_json(p)
        if s is None:
            print(json.dumps({"ok": False, "error": "missing snapshot: %s" % p},
                             ensure_ascii=False))
            return 1
        snaps.append(s)
    if len(snaps) < 2:
        print(json.dumps({"ok": False, "error": "stability 需要 >=2 份快照"},
                         ensure_ascii=False))
        return 1
    case_ids = {s.get("case_id") for s in snaps}
    if len(case_ids) > 1:
        print(json.dumps({"ok": False, "error": "快照来自不同 case_id: %s"
                          % sorted(case_ids)}, ensure_ascii=False))
        return 1
    keys = set()
    for s in snaps:
        keys |= set(s.get("cells", {}))
    stable, drifting, partial = [], [], []
    for k in sorted(keys):
        sigs = []
        for s in snaps:
            cells = s.get("cells", {}).get(k)
            sigs.append(tuple(sorted(e["cell_sha"] for e in cells))
                         if cells else None)
        present = [x for x in sigs if x is not None]
        if len(present) < len(sigs):
            partial.append({"cell": k, "runs_with_data": len(present),
                            "runs_total": len(sigs)})
        if len(set(present)) == 1 and present:
            stable.append(k)
        elif present:
            drifting.append({"cell": k,
                            "distinct_values": len(set(present)),
                            "material_drift": bool(
                                len({(s.get("materials", {}).get(
                                    k.split("::", 1)[1]) or {}).get(
                                    "content_sha256") for s in snaps
                                    if "::" in k}) > 1)})
    shas = [s.get("matrix_sha") for s in snaps]
    report = {
        "stability_version": SNAP_VERSION, "case_id": snaps[0].get("case_id"),
        "runs": len(snaps), "cells_compared": len(keys),
        "cells_stable": len(stable), "cells_drifting": [d["cell"] for d in drifting],
        "cells_missing_in_some_runs": partial,
        "all_matrix_sha": shas,
        "matrix_identical": len(set(shas)) == 1,
        "stability_pct": round(100.0 * len(stable) / len(keys), 1) if keys else 0.0,
        "verdict": ("deterministic" if len(set(shas)) == 1 else
                    "drift" if drifting or partial else "ordering_only_drift"),
        "note": "drift 项先查 materials.content_sha256 是否变化：换了论文版本属正常"
                "重抽；材料相同而取值/口径不同 = 字段口径不稳定，须回到字段字典收紧定义。",
        "recheck_command": "python3 scripts/recheck.py stability --snapshots %s"
                           % " ".join(paths)}
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if len(set(shas)) == 1 else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    s1 = sub.add_parser("snapshot")
    s1.add_argument("--work", required=True)
    s1.add_argument("--out", default=None)
    s2 = sub.add_parser("diff")
    s2.add_argument("--before", required=True)
    s2.add_argument("--after", required=True)
    s3 = sub.add_parser("stability")
    s3.add_argument("--snapshots", nargs="+", required=True)
    a = ap.parse_args()
    try:
        if a.command == "snapshot":
            return snapshot(a.work, a.out)
        if a.command == "diff":
            return diff(a.before, a.after)
        return stability(a.snapshots)
    except (OSError, ValueError, TypeError) as exc:
        print(json.dumps({"ok": False, "error": "recheck input error: %s" % exc},
                         ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
