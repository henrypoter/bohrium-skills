#!/usr/bin/env python3
"""深度研究 Agent 证据工具：逐字引文回原文 / 证据矩阵审计 / 六要点闭环 / 复跑链校验。纯标准库。

  quote <matrix.json> --src-dir DIR    每条证据的 quote 必须逐字落在 locator 指定的真实文件行内
  matrix <result.json> --src-dir DIR   结论-证据-子问题回链、冲突披露、空白有据、统计真算复算
  audit <result.json> --src-dir DIR    契约+引文+矩阵+工具记录+六类要点全覆盖的总闸
  replay <tool_call_log.json>          工具调用链可复跑：步骤唯一、引用前序产物、状态与重试留痕

locator 格式：L<n> 或 L<a>-L<b>（1 起始行号）。退出码 0 通过，1 失败且 errors[] 带机检错误码。
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from research_tool import schema_errors, plancheck_errors  # noqa: E402

VERSION = "1.0.0"


def emit(obj, rc=0):
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    return rc


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def matrix_entries(obj):
    if isinstance(obj, list):
        return obj
    return obj.get("evidence_matrix") or []


def quote_errors(entries, src_dir):
    errors, checked = [], 0
    root = os.path.realpath(src_dir)
    for e in entries:
        eid = e.get("id", "?")
        path = os.path.realpath(os.path.join(root, e.get("source_file", "")))
        if not path.startswith(root + os.sep) or not os.path.isfile(path):
            errors.append({"code": "EVIDENCE_FILE_NOT_FOUND", "evidence": eid,
                           "source_file": e.get("source_file")})
            continue
        m = re.fullmatch(r"L(\d+)(?:-L(\d+))?", str(e.get("locator", "")))
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        if not m:
            errors.append({"code": "EVIDENCE_LOCATOR_INVALID", "evidence": eid,
                           "locator": e.get("locator"), "reason": "格式须为 L<n> 或 L<a>-L<b>"})
            continue
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if a < 1 or b > len(lines) or a > b:
            errors.append({"code": "EVIDENCE_LOCATOR_INVALID", "evidence": eid,
                           "locator": e.get("locator"),
                           "reason": "行号超出范围（文件共 %d 行）" % len(lines)})
            continue
        region = "\n".join(lines[a - 1:b])
        if (e.get("quote") or "") not in region:
            errors.append({"code": "EVIDENCE_QUOTE_MISMATCH", "evidence": eid,
                           "reason": "引文未逐字落在定位行内，禁止改写或编造"})
            continue
        checked += 1
    return errors, checked


def cmd_quote(matrix_path, src_dir):
    entries = matrix_entries(load_json(matrix_path))
    errors, checked = quote_errors(entries, src_dir)
    if errors:
        return emit({"ok": False, "errors": errors, "checked": checked}, 1)
    return emit({"ok": True, "checked": checked}, 0)


def matrix_check(r, src_dir):
    """返回 (errors, info)。证据回链 / 冲突披露 / 空白有据 / 统计复算。"""
    errors = []
    entries = matrix_entries(r)
    by_id = {e.get("id"): e for e in entries}
    tree_ids = {s.get("id") for s in (r.get("decomposition_tree") or {}).get("subquestions") or []}
    plan_ids = {s.get("step_id") for s in (r.get("search_plan") or {}).get("steps") or []}
    conclusions = (r.get("research_product") or {}).get("conclusions") or []
    linked = 0
    for c in conclusions:
        if c.get("subquestion_id") and c.get("subquestion_id") not in tree_ids:
            errors.append({"code": "SUBQUESTION_ID_UNKNOWN", "conclusion": c.get("id"),
                           "subquestion_id": c.get("subquestion_id")})
        for eid in c.get("evidence_ids") or []:
            if eid not in by_id:
                errors.append({"code": "EVIDENCE_ID_UNKNOWN", "conclusion": c.get("id"), "evidence": eid})
        if c.get("kind") != "undetermined":
            if c.get("evidence_ids"):
                linked += 1
            else:
                errors.append({"code": "CONCLUSION_NO_EVIDENCE", "conclusion": c.get("id"),
                               "reason": "结论句找不到对应的文献段落"})
    for e in entries:
        if e.get("subquestion_id") and e.get("subquestion_id") not in tree_ids:
            errors.append({"code": "SUBQUESTION_ID_UNKNOWN", "evidence": e.get("id"),
                           "subquestion_id": e.get("subquestion_id")})
    # 冲突：同一比较字段出现方向性分歧，必须双方一起进 uncertainty.conflicts
    by_field = {}
    for e in entries:
        if e.get("field"):
            by_field.setdefault(e["field"], []).append(e)
    disclosed = set()
    for cf in (r.get("uncertainty") or {}).get("conflicts") or []:
        disclosed.update(cf.get("evidence_ids") or [])
    for field, group in by_field.items():
        pols = {g.get("polarity") for g in group}
        if len(pols) > 1 and pols != {"neutral"}:
            missing = [g["id"] for g in group if g.get("id") not in disclosed]
            if missing:
                errors.append({"code": "CONFLICT_NOT_DISCLOSED", "field": field, "evidence": missing,
                               "reason": "相互冲突的研究结论必须如实并列呈现，不得只取一方"})
    # 研究空白：每条 gap 必须挂到检索计划步骤或证据，不许写套话
    for g in (r.get("uncertainty") or {}).get("gaps") or []:
        basis = str(g.get("basis") or "")
        refs = set(re.findall(r"S\d+", basis)) | set(re.findall(r"E\d+", basis))
        if not basis.strip() or not (refs & (plan_ids | set(by_id))):
            errors.append({"code": "GAP_WITHOUT_BASIS", "gap": g.get("id"),
                           "reason": "研究空白须注明基于哪步检索缺口或哪条证据，不得凭空判断"})
    # 统计真算：evidence_count / evidence_link_rate 必须等于矩阵实算值
    stats = r.get("stats") or {}
    if stats:
        if "evidence_count" in stats and stats["evidence_count"] != len(entries):
            errors.append({"code": "STATS_MISMATCH", "field": "evidence_count",
                           "claimed": stats["evidence_count"], "actual": len(entries)})
        denom = sum(1 for c in conclusions if c.get("kind") != "undetermined")
        actual_rate = round(linked / denom, 4) if denom else 0.0
        if "evidence_link_rate" in stats and abs(stats["evidence_link_rate"] - actual_rate) > 1e-9:
            errors.append({"code": "STATS_MISMATCH", "field": "evidence_link_rate",
                           "claimed": stats["evidence_link_rate"], "actual": actual_rate})
    qerr, checked = quote_errors(entries, src_dir)
    errors += qerr
    info = {"evidence": len(entries), "conclusions": len(conclusions),
            "linked_conclusions": linked, "quotes_checked": checked}
    return errors, info


def cmd_matrix(result_path, src_dir):
    r = load_json(result_path)
    errors, info = matrix_check(r, src_dir)
    if errors:
        return emit({"ok": False, "errors": errors, **info}, 1)
    return emit({"ok": True, **info}, 0)


def tool_log_errors(r):
    errors = []
    log = r.get("tool_call_log") or []
    plan_ids = {s.get("step_id") for s in (r.get("search_plan") or {}).get("steps") or []}
    seen = set()
    for t in log:
        tid = t.get("step_id", "?")
        seen.add(tid)
        if tid not in plan_ids:
            errors.append({"code": "TOOL_LOG_STEP_UNKNOWN", "step": tid})
        if not isinstance(t.get("params"), dict) or not t.get("tool") or not t.get("status"):
            errors.append({"code": "TOOL_LOG_INCOMPLETE", "step": tid,
                           "reason": "每步必须留 tool/params/status，事后才说清结论从哪一步来"})
        if t.get("status") in {"error", "rate_limited"} and "retries" not in t:
            errors.append({"code": "TOOL_LOG_INCOMPLETE", "step": tid,
                           "reason": "失败/限流步骤必须留重试记录 retries"})
    for pid in plan_ids:
        if pid not in seen:
            errors.append({"code": "TOOL_CALL_UNRECORDED", "step": pid,
                           "reason": "计划步骤无调用记录"})
    return errors


def cmd_audit(result_path, src_dir):
    r = load_json(result_path)
    errors = schema_errors(r)
    if not errors:
        m_err, info = matrix_check(r, src_dir)
        errors += m_err
        errors += tool_log_errors(r)
        tree = r.get("decomposition_tree") or {}
        errors += [{"code": e["code"], **{k: v for k, v in e.items() if k != "code"}}
                   for e in plancheck_errors(r.get("search_plan") or {}, tree)]
        aspects = {
            "问题拆解": bool(tree.get("subquestions")),
            "检索覆盖": not any(e["code"] in {"SUBQUESTION_NOT_PLANNED", "DUPLICATED_STEP"}
                              for e in plancheck_errors(r.get("search_plan") or {}, tree)),
            "证据回链": not any(e["code"] in {"CONCLUSION_NO_EVIDENCE", "EVIDENCE_ID_UNKNOWN",
                                            "EVIDENCE_QUOTE_MISMATCH"} for e in m_err),
            "冲突证据": not any(e["code"] == "CONFLICT_NOT_DISCLOSED" for e in m_err),
            "综合结论": any(c.get("kind") in {"fact", "inference"}
                          for c in (r.get("research_product") or {}).get("conclusions") or []),
            "研究空白": bool((r.get("uncertainty") or {}).get("gaps")),
        }
        missing = [k for k, v in aspects.items() if not v]
        if missing:
            errors.append({"code": "ASPECT_MISSING", "aspects": missing})
    else:
        aspects, info = {}, {}
    if errors:
        return emit({"ok": False, "errors": errors, "aspects": aspects, **info}, 1)
    return emit({"ok": True, "aspects": aspects, **info}, 0)


def cmd_replay(log_path):
    log = load_json(log_path)
    if isinstance(log, dict):
        log = log.get("tool_call_log") or []
    errors, seen = [], set()
    for i, t in enumerate(log):
        tid = t.get("step_id", "?")
        if tid in seen:
            errors.append({"code": "REPLAY_DUPLICATE_STEP", "step": tid})
        for u in t.get("uses") or []:
            if u not in seen:
                errors.append({"code": "REPLAY_CHAIN_BROKEN", "step": tid, "uses": u,
                               "reason": "引用了尚不存在的前序步骤产物，无法按记录复跑"})
        if not t.get("status"):
            errors.append({"code": "TOOL_LOG_INCOMPLETE", "step": tid})
        seen.add(tid)
    if errors:
        return emit({"ok": False, "errors": errors}, 1)
    return emit({"ok": True, "steps": len(log)}, 0)


def main(argv):
    if len(argv) < 2:
        return emit({"ok": False, "error": __doc__}, 2)
    cmd, args = argv[1], argv[2:]
    if cmd == "quote":
        return cmd_quote(args[0], args[args.index("--src-dir") + 1])
    if cmd == "matrix":
        return cmd_matrix(args[0], args[args.index("--src-dir") + 1])
    if cmd == "audit":
        return cmd_audit(args[0], args[args.index("--src-dir") + 1])
    if cmd == "replay":
        return cmd_replay(args[0])
    return emit({"ok": False, "error": "unknown command: " + cmd}, 2)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
