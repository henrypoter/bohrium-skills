#!/usr/bin/env python3
"""cite_tool.py — 证据可追溯科研引用工作台机检工具（纯 Python 标准库，DSH 插件配套）。

选题落点（题面示例困难）：写综述时已能用 Agent 比较几篇论文，但每次引用数值都要
重新翻原文。本工具让研究者从原文（论文/史料/访谈稿）中选取数值，把『数值 + 单位 +
逐字引文 + 句/字段级定位 + 来源哈希』一同存入比较表，写作时直接返回原处核对。

判对硬约束（每条对应一个子命令，均可独立机检）：
  locate   逐字引文 -> 行号 + 小节 + 表格字段（定位到句或字段）
  extract  按 claims 规格抽取 -> 比较表；引文不在原文/数值不在引文/单位不在上下文均阻断
  verify   比较表逐条回原文核对：逐字引文在记录行、数值在引文内、单位在上下文、来源 SHA-256 未变
  calc     仅对同单位条目做真实 Decimal 计算（真算不编造；混单位/非数值必失败）
  draft    科研写作闭环：草稿中的 [@id: 值] 与比较表对账，并返回原处定位供核对
  schema   result.json 可核验契约检查（含比较表哈希与条目出处字段）
  gain     同 case_id + 同语料快照才允许比较基础 Agent vs 本 Skill 的增益
  run      闭环跑通：extract -> verify -> calc -> result.json（自含 schema 自检）

所有子命令 stdout 输出 JSON；通过=退出码 0，任何机检失败=退出码 1。
"""
import argparse
import hashlib
import json
import os
import platform
import re
import sys
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

TOOL_VERSION = "1.0.0"
SKILL_NAME = "evidence-citation-workbench"
ENTRY_REQUIRED = ["id", "paper", "metric", "value", "unit", "quote"]
HEAD_RE = re.compile(r"^(#{1,6}\s+.+|\d+(?:\.\d+)*[、.\s]\s*\S.*|(?:Table|Figure|表|图)\s*\d+.*)$")
MARKER_RE = re.compile(r"\[@([A-Za-z0-9_-]+)(?::\s*([^\]]+))?\]")
CALC_OPS = ("count", "sum", "mean", "min", "max", "range")


class ToolError(Exception):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def out(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False))


def sha256_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def sha256_file(path):
    with open(path, "rb") as fh:
        return sha256_bytes(fh.read())


def read_text(path):
    if not os.path.exists(path):
        raise ToolError("FILE_NOT_FOUND", "文件不存在: %s" % path)
    with open(path, "rb") as fh:
        raw = fh.read()
    if b"\x00" in raw:
        raise ToolError("FILE_CORRUPT", "含 NUL 字节，疑似损坏: %s" % path)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ToolError("ENCODING_UNKNOWN", "非 UTF-8 且无法严格解码: %s (%s)" % (path, exc))


def load_json(path, code="INPUT_INVALID"):
    try:
        return json.loads(read_text(path))
    except ToolError:
        raise
    except json.JSONDecodeError as exc:
        raise ToolError(code, "JSON 解析失败: %s (%s)" % (path, exc))


def occurrence_lines(text, quote):
    """逐字引文在全文中的全部出现行号（1 起始）。"""
    lines = []
    start = 0
    while True:
        idx = text.find(quote, start)
        if idx < 0:
            return lines
        lines.append(text.count("\n", 0, idx) + 1)
        start = idx + 1


def block_text(lines, line_no):
    """引文所在上下文块：以空行为界的连续段落/表格块（单位常只在表头）。"""
    idx = line_no - 1
    if idx < 0 or idx >= len(lines):
        return ""
    lo = idx
    while lo - 1 >= 0 and lines[lo - 1].strip():
        lo -= 1
    hi = idx
    while hi + 1 < len(lines) and lines[hi + 1].strip():
        hi += 1
    return "\n".join(lines[lo:hi + 1])


def heading_above(lines, line_no):
    for i in range(min(line_no - 1, len(lines) - 1), -1, -1):
        s = lines[i].strip()
        if HEAD_RE.match(s):
            return s
    return ""


def pipe_cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def table_field(lines, line_no, value):
    """若引文行是管道表格行，返回含该数值的列头（字段）。"""
    idx = line_no - 1
    if idx < 0 or idx >= len(lines) or "|" not in lines[idx] or not value:
        return None
    start = idx
    while start - 1 >= 0 and "|" in lines[start - 1]:
        start -= 1
    header = pipe_cells(lines[start])
    for ci, cell in enumerate(pipe_cells(lines[idx])):
        if value in cell and ci < len(header):
            return header[ci]
    return None


def corpus_snapshot(file_hashes):
    """语料快照：仅由被引用来源文件的 相对路径+SHA-256 决定。"""
    payload = json.dumps(sorted(file_hashes.items()), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- extract
def build_table(spec, corpus_dir):
    errors = []
    entries = []
    file_hashes = {}
    for claim in spec.get("claims", []):
        cid = claim.get("id", "?")
        missing = [k for k in ENTRY_REQUIRED if k not in claim]
        if missing:
            errors.append({"code": "CLAIM_FIELD_MISSING", "id": cid, "fields": missing})
            continue
        rel = claim["paper"]
        path = os.path.join(corpus_dir, rel)
        if not os.path.exists(path):
            errors.append({"code": "ENTRY_SOURCE_MISSING", "id": cid, "file": rel})
            continue
        text = read_text(path)
        occ = occurrence_lines(text, claim["quote"])
        if not occ:
            errors.append({"code": "QUOTE_NOT_FOUND", "id": cid,
                           "detail": "逐字引文在原文中出现 0 次；先用 locate 重新定位，不得改写原文凑数"})
            continue
        if claim["value"] not in claim["quote"]:
            errors.append({"code": "VALUE_NOT_IN_QUOTE", "id": cid, "value": claim["value"],
                           "detail": "所引数值不在逐字引文内，疑似编造或转录错误"})
            continue
        lines = text.split("\n")
        if claim["unit"] and claim["unit"] not in block_text(lines, occ[0]):
            errors.append({"code": "UNIT_NOT_IN_CONTEXT", "id": cid, "unit": claim["unit"],
                           "detail": "单位不在引文所在段落/表格块（含表头）内，需人工确认单位出处"})
            continue
        file_hashes[rel] = sha256_file(path)
        entries.append({
            "id": cid, "paper": rel, "metric": claim["metric"],
            "value": claim["value"], "unit": claim["unit"], "quote": claim["quote"],
            "locator": {"file": rel, "line": occ[0],
                        "section": heading_above(lines, occ[0]),
                        "field": table_field(lines, occ[0], claim["value"])},
            "occurrences": len(occ),
            "source_sha256": file_hashes[rel],
        })
    table = {
        "table_version": "cmp-1",
        "case_id": spec.get("case_id", "case-undefined"),
        "corpus_dir": os.path.abspath(corpus_dir),
        "corpus_snapshot": corpus_snapshot(file_hashes),
        "entries": entries,
    }
    return table, errors


def cmd_extract(args):
    spec = load_json(args.claims)
    table, errors = build_table(spec, args.corpus)
    if errors:
        out({"ok": False, "errors": errors, "entries_kept": 0,
             "action": "全部条目不落盘；逐条修正后重跑"})
        return 1
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(table, fh, ensure_ascii=False, indent=2)
    out({"ok": True, "table": os.path.abspath(args.out), "entries": len(table["entries"]),
         "corpus_snapshot": table["corpus_snapshot"]})
    return 0


# ---------------------------------------------------------------- verify
def verify_table(table, corpus_dir=None):
    corpus_dir = corpus_dir or table.get("corpus_dir") or "."
    if not os.path.isabs(corpus_dir):
        corpus_dir = os.path.abspath(corpus_dir)
    errors = []
    verified = 0
    file_hashes = {}
    for entry in table.get("entries", []):
        eid = entry.get("id", "?")
        loc = entry.get("locator", {})
        rel = loc.get("file", entry.get("paper", ""))
        path = os.path.join(corpus_dir, rel)
        if not os.path.exists(path):
            errors.append({"code": "ENTRY_SOURCE_MISSING", "id": eid, "file": rel,
                           "action": "恢复来源文件或重新 extract；不得静默跳过该条证据"})
            continue
        text = read_text(path)
        actual_hash = sha256_file(path)
        file_hashes[rel] = actual_hash
        if actual_hash != entry.get("source_sha256"):
            errors.append({"code": "SOURCE_CHANGED", "id": eid, "file": rel,
                           "recorded": entry.get("source_sha256"), "actual": actual_hash,
                           "action": "原文在抽取后被修改；重新 extract 并复核所有引用"})
        occ = occurrence_lines(text, entry.get("quote", ""))
        if not occ:
            errors.append({"code": "QUOTE_NOT_FOUND", "id": eid,
                           "action": "逐字引文已不在原文中；回到原文重新选取，不得凭记忆改写"})
        elif loc.get("line") not in occ:
            errors.append({"code": "QUOTE_NOT_AT_LOCATOR", "id": eid,
                           "recorded_line": loc.get("line"), "actual_lines": occ,
                           "action": "定位行号漂移；以 locate 重定位并更新比较表"})
        if entry.get("value", "") not in entry.get("quote", ""):
            errors.append({"code": "VALUE_NOT_IN_QUOTE", "id": eid, "value": entry.get("value"),
                           "action": "数值不在逐字引文内，按编造处理；回原文抄录"})
        unit = entry.get("unit", "")
        if unit and occ:
            lines = text.split("\n")
            ln = loc.get("line") if loc.get("line") in occ else occ[0]
            if unit not in block_text(lines, ln):
                errors.append({"code": "UNIT_NOT_IN_CONTEXT", "id": eid, "unit": unit,
                               "action": "单位不在引文上下文（含表头）内；人工确认单位出处"})
        if not any(e["id"] == eid for e in errors):
            verified += 1
    snapshot = corpus_snapshot(file_hashes)
    if table.get("entries") and snapshot != table.get("corpus_snapshot") and \
            not any(e["code"] in ("SOURCE_CHANGED", "ENTRY_SOURCE_MISSING") for e in errors):
        errors.append({"code": "SOURCE_SET_CHANGED", "recorded": table.get("corpus_snapshot"),
                       "actual": snapshot})
    failed = len(table.get("entries", [])) - verified
    return {"ok": not errors, "verified": verified, "failed": failed,
            "all_passed": not errors, "corpus_snapshot": snapshot, "errors": errors}


def cmd_verify(args):
    table = load_json(args.table)
    result = verify_table(table, args.corpus)
    result["command"] = "python3 scripts/cite_tool.py verify %s" % args.table
    out(result)
    return 0 if result["ok"] else 1


# ---------------------------------------------------------------- locate
def cmd_locate(args):
    text = read_text(args.file)
    lines = text.split("\n")
    occ = occurrence_lines(text, args.quote)
    if not occ:
        out({"ok": False, "found": False, "file": args.file, "error_code": "QUOTE_NOT_FOUND",
             "action": "该引文不在此文件；换文件或检查是否凭记忆转写"})
        return 1
    occurrences = [{"line": ln, "section": heading_above(lines, ln),
                    "field": table_field(lines, ln, args.value)} for ln in occ]
    out({"ok": True, "found": True, "file": os.path.abspath(args.file),
         "quote": args.quote, "occurrences": occurrences})
    return 0


# ---------------------------------------------------------------- calc
def calc_entries(table, metric, op):
    picked = [e for e in table.get("entries", []) if e.get("metric") == metric]
    if not picked:
        raise ToolError("METRIC_NOT_FOUND", "比较表中无 metric=%s 的条目" % metric)
    units = sorted({e.get("unit", "") for e in picked})
    if len(units) > 1:
        raise ToolError("UNIT_MIXED", "参与计算的条目单位不一致: %s (entries=%s)；"
                        "先做显式单位换算，不在计算中猜测比例" % (units, [e["id"] for e in picked]))
    values = []
    for e in picked:
        try:
            values.append(Decimal(e["value"]))
        except (InvalidOperation, ValueError):
            raise ToolError("VALUE_NOT_NUMERIC", "条目 %s 的值 %r 不是数值，拒绝静默置零" % (e["id"], e["value"]))
    if op == "count":
        result = Decimal(len(values))
    elif op == "sum":
        result = sum(values, Decimal(0))
    elif op == "mean":
        result = sum(values, Decimal(0)) / Decimal(len(values))
    elif op == "min":
        result = min(values)
    elif op == "max":
        result = max(values)
    else:
        result = max(values) - min(values)
    return {"metric": metric, "op": op, "value": str(result), "unit": units[0],
            "n": len(values), "entries": [e["id"] for e in picked],
            "formula": "%s(%s)" % (op, ",".join(e["value"] for e in picked))}


def cmd_calc(args):
    if args.op not in CALC_OPS:
        out({"ok": False, "error_code": "OP_UNKNOWN", "allowed": list(CALC_OPS)})
        return 1
    table = load_json(args.table)
    try:
        result = calc_entries(table, args.metric, args.op)
    except ToolError as exc:
        out({"ok": False, "error_code": exc.code, "detail": exc.detail})
        return 1
    result["ok"] = True
    result["command"] = "python3 scripts/cite_tool.py calc %s --metric %s --op %s" % (
        args.table, args.metric, args.op)
    out(result)
    return 0


# ---------------------------------------------------------------- draft
def cmd_draft(args):
    table = load_json(args.table)
    by_id = {e["id"]: e for e in table.get("entries", [])}
    text = read_text(args.draft)
    checks = []
    errors = []
    for ln, line in enumerate(text.split("\n"), 1):
        for m in MARKER_RE.finditer(line):
            cid, claimed = m.group(1), m.group(2)
            entry = by_id.get(cid)
            if entry is None:
                errors.append({"code": "DRAFT_ENTRY_UNKNOWN", "id": cid, "line": ln,
                               "action": "草稿引用了比较表中不存在的条目；先 extract 再引用"})
                continue
            status = "match"
            if claimed is not None:
                claimed = claimed.strip()
                try:
                    same = Decimal(claimed) == Decimal(entry["value"])
                except InvalidOperation:
                    same = False
                if not same:
                    status = "mismatch"
                    errors.append({"code": "DRAFT_VALUE_MISMATCH", "id": cid, "line": ln,
                                   "claimed": claimed, "expected": entry["value"],
                                   "action": "正文数值与比较表不符；以比较表为准并回原文核对"})
            if entry.get("unit") and entry["unit"] not in line:
                status = "mismatch"
                errors.append({"code": "DRAFT_UNIT_MISSING", "id": cid, "line": ln,
                               "unit": entry["unit"],
                               "action": "正文漏写单位；补上单位或确认条目单位为空"})
            checks.append({"id": cid, "line": ln, "claimed_value": claimed,
                           "expected_value": entry["value"], "unit": entry.get("unit", ""),
                           "status": status, "locator": entry["locator"], "quote": entry["quote"]})
    out({"ok": not errors, "draft": os.path.abspath(args.draft),
         "checks": checks, "errors": errors, "all_matched": not errors,
         "backcheck": [{"id": c["id"], "locator": c["locator"], "quote": c["quote"]} for c in checks],
         "note": "backcheck 给出每条引用的原处定位与逐字引文，写作时直接返回核对"})
    return 0 if not errors else 1


# ---------------------------------------------------------------- schema
RESULT_REQUIRED = {
    "case_id": None, "status": None,
    "plugin": ["name", "version"],
    "comparison_table": ["path", "sha256", "entry_count"],
    "lineage": ["corpus_snapshot", "inputs"],
    "verification": ["command", "verified", "failed", "all_passed"],
    "closed_loop": ["command", "exit_code", "steps"],
    "gain": ["measured_by", "metrics"],
    "unchecked": None, "sources": None, "change_log": None,
}
TABLE_ENTRY_REQUIRED = ["id", "paper", "metric", "value", "unit", "quote", "locator", "source_sha256"]


def check_schema(result, base_dir="."):
    errors = []
    for key, subs in RESULT_REQUIRED.items():
        if key not in result:
            errors.append({"code": "RESULT_FIELD_MISSING", "field": key})
        elif subs:
            for s in subs:
                if s not in (result.get(key) or {}):
                    errors.append({"code": "RESULT_FIELD_MISSING", "field": "%s.%s" % (key, s)})
    cl = result.get("closed_loop", {})
    if cl and cl.get("exit_code") != 0:
        errors.append({"code": "CLOSED_LOOP_NOT_PASSED", "exit_code": cl.get("exit_code")})
    ct = result.get("comparison_table", {})
    tpath = ct.get("path")
    if tpath:
        if not os.path.isabs(tpath):
            tpath = os.path.join(base_dir, tpath)
        if not os.path.exists(tpath):
            errors.append({"code": "COMPARISON_TABLE_MISSING", "path": tpath})
        else:
            if sha256_file(tpath) != ct.get("sha256"):
                errors.append({"code": "TABLE_HASH_MISMATCH", "path": tpath,
                               "action": "比较表在 result 生成后被改动；重跑 run 重建闭环"})
            table = load_json(tpath)
            if table.get("corpus_snapshot") != result.get("lineage", {}).get("corpus_snapshot"):
                errors.append({"code": "SNAPSHOT_MISMATCH",
                               "detail": "result.lineage 与比较表的语料快照不一致"})
            for e in table.get("entries", []):
                for k in TABLE_ENTRY_REQUIRED:
                    if k not in e:
                        errors.append({"code": "TABLE_ENTRY_FIELD_MISSING",
                                       "entry": e.get("id", "?"), "field": k})
                loc = e.get("locator") or {}
                for k in ("file", "line"):
                    if k not in loc:
                        errors.append({"code": "TABLE_ENTRY_FIELD_MISSING",
                                       "entry": e.get("id", "?"), "field": "locator.%s" % k})
    return errors


def cmd_schema(args):
    result = load_json(args.result)
    errors = check_schema(result, os.path.dirname(os.path.abspath(args.result)))
    out({"ok": not errors, "errors": errors})
    return 0 if not errors else 1


# ---------------------------------------------------------------- gain
def cmd_gain(args):
    base = load_json(args.baseline)
    skill = load_json(args.skill)
    same_case = base.get("case_id") == skill.get("case_id")
    same_snap = base.get("lineage", {}).get("corpus_snapshot") == \
        skill.get("lineage", {}).get("corpus_snapshot")
    if not (same_case and same_snap):
        out({"ok": False, "error": "GAIN_UNFAIR_COMPARISON",
             "same_case_id": same_case, "same_corpus_snapshot": same_snap,
             "action": "仅在基础 Agent 与本 Skill 同 case_id 且同语料快照（同输入同权限）时比较；"
                       "否则各自重跑后再对照"})
        return 1
    bm = base.get("gain", {}).get("metrics", {})
    sm = skill.get("gain", {}).get("metrics", {})
    metrics = {}
    for key in sorted(set(bm) & set(sm)):
        b, s = bm[key], sm[key]
        if isinstance(b, (int, float)) and isinstance(s, (int, float)):
            metrics[key] = {"baseline": b, "skill": s, "delta": round(s - b, 6)}
    net = None
    if all(isinstance(m.get(k), (int, float)) for m, k in
           ((bm, "manual_minutes"), (sm, "manual_minutes"), (sm, "setup_minutes"))):
        net = round(bm["manual_minutes"] - sm["manual_minutes"] - sm["setup_minutes"], 6)
    out({"ok": True, "fair": {"same_case_id": True, "same_corpus_snapshot": True},
         "metrics": metrics, "net_minutes_saved_after_setup": net,
         "net_note": "计入准备/配置成本后的净节省分钟数；任一侧未实测为 null，不编造",
         "result_gain_block": {
             "baseline_case": base.get("case_id"), "skill_case": skill.get("case_id"),
             "metrics": metrics, "net_minutes_saved_after_setup": net,
             "measured_by": "python3 scripts/cite_tool.py gain %s %s" % (args.baseline, args.skill)}})
    return 0


# ---------------------------------------------------------------- run (闭环)
def cmd_run(args):
    os.makedirs(args.out, exist_ok=True)
    spec = load_json(args.claims)
    case_id = args.case_id or spec.get("case_id", "case-undefined")
    spec["case_id"] = case_id
    table_path = os.path.abspath(os.path.join(args.out, "compare_table.json"))
    result_path = os.path.abspath(os.path.join(args.out, "result.json"))
    started = datetime.now(timezone.utc).isoformat()
    steps = ["extract", "verify", "calc", "schema"]

    table, ext_errors = build_table(spec, args.corpus)
    if ext_errors:
        result = {"case_id": case_id, "status": "failed",
                  "plugin": {"name": SKILL_NAME, "version": TOOL_VERSION},
                  "errors": ext_errors,
                  "closed_loop": {"command": " ".join(sys.argv), "exit_code": 1, "steps": ["extract"]},
                  "unchecked": [e.get("id") for e in ext_errors], "change_log": []}
        with open(result_path, "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
        out({"ok": False, "status": "failed", "errors": ext_errors, "result": result_path})
        return 1

    with open(table_path, "w", encoding="utf-8") as fh:
        json.dump(table, fh, ensure_ascii=False, indent=2)
    ver = verify_table(table, table["corpus_dir"])
    calcs, calc_errors = [], []
    for spec_c in args.calc or []:
        metric, _, op = spec_c.partition(":")
        try:
            calcs.append(calc_entries(table, metric, op or "mean"))
        except ToolError as exc:
            calc_errors.append({"code": exc.code, "detail": exc.detail})

    status = "ok" if ver["all_passed"] and not calc_errors else "issues"
    exit_code = 0 if status == "ok" else 1
    total = len(table["entries"])
    fabricated = sum(1 for e in ver["errors"] if e["code"] == "VALUE_NOT_IN_QUOTE")
    result = {
        "case_id": case_id, "status": status,
        "plugin": {"name": SKILL_NAME, "version": TOOL_VERSION,
                   "python_version": platform.python_version(), "started_at": started},
        "comparison_table": {"path": table_path, "sha256": sha256_file(table_path),
                             "entry_count": total,
                             "entries": [e["id"] for e in table["entries"]]},
        "lineage": {"corpus_snapshot": table["corpus_snapshot"],
                    "inputs": [{"path": os.path.join(table["corpus_dir"], rel),
                                "sha256": e["source_sha256"]}
                               for rel, e in ((e["paper"], e) for e in table["entries"])]},
        "verification": {"command": "python3 scripts/cite_tool.py verify %s" % table_path,
                         "verified": ver["verified"], "failed": ver["failed"],
                         "all_passed": ver["all_passed"], "errors": ver["errors"]},
        "calculations": calcs, "calculation_errors": calc_errors,
        "gain": {"metrics": {
                     "verified_citation_rate": round(ver["verified"] / total, 6) if total else 0.0,
                     "fabricated_citations": fabricated,
                     "entries_total": total,
                     "manual_minutes": None, "setup_minutes": None},
                 "measured_by": "python3 scripts/cite_tool.py gain baseline_result.json result.json",
                 "fair_comparison": "同 case_id 且同 lineage.corpus_snapshot 才允许对照",
                 "note": "manual_minutes/setup_minutes 未实测保持 null，禁止自报"},
        "closed_loop": {"command": "python3 scripts/cite_tool.py run %s --corpus %s --out %s"
                        % (args.claims, args.corpus, args.out),
                        "exit_code": exit_code, "steps": steps},
        "unchecked": [], "sources": [os.path.join(table["corpus_dir"], rel)
                                     for rel in sorted({e["paper"] for e in table["entries"]})],
        "change_log": [],
    }
    schema_errors = check_schema(result, args.out)
    result["schema_self_check"] = {"ok": not schema_errors, "errors": schema_errors}
    if schema_errors:
        result["status"] = "issues"
        exit_code = 1
        result["closed_loop"]["exit_code"] = 1
    with open(result_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    out({"ok": exit_code == 0, "status": result["status"], "result": result_path,
         "compare_table": table_path, "verified": ver["verified"], "failed": ver["failed"],
         "calc_errors": calc_errors, "schema_errors": schema_errors})
    return exit_code


def main():
    parser = argparse.ArgumentParser(description="证据可追溯科研引用工作台机检工具（纯标准库）")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("locate", help="逐字引文 -> 行/小节/表格字段")
    p.add_argument("file"); p.add_argument("--quote", required=True); p.add_argument("--value", default="")
    p.set_defaults(fn=cmd_locate)

    p = sub.add_parser("extract", help="按 claims 规格抽取数值+单位+出处 -> 比较表")
    p.add_argument("claims"); p.add_argument("--corpus", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_extract)

    p = sub.add_parser("verify", help="比较表逐条回原文核对")
    p.add_argument("table"); p.add_argument("--corpus", default=None)
    p.set_defaults(fn=cmd_verify)

    p = sub.add_parser("calc", help="同单位条目真实 Decimal 计算")
    p.add_argument("table"); p.add_argument("--metric", required=True)
    p.add_argument("--op", default="mean", choices=list(CALC_OPS))
    p.set_defaults(fn=cmd_calc)

    p = sub.add_parser("draft", help="草稿 [@id: 值] 与比较表对账并返回原处定位")
    p.add_argument("draft"); p.add_argument("table")
    p.set_defaults(fn=cmd_draft)

    p = sub.add_parser("schema", help="result.json 可核验契约检查")
    p.add_argument("result")
    p.set_defaults(fn=cmd_schema)

    p = sub.add_parser("gain", help="同输入同权限的 基础Agent vs 本Skill 增益对照")
    p.add_argument("baseline"); p.add_argument("skill")
    p.set_defaults(fn=cmd_gain)

    p = sub.add_parser("run", help="闭环：extract -> verify -> calc -> result.json")
    p.add_argument("claims"); p.add_argument("--corpus", required=True)
    p.add_argument("--out", required=True); p.add_argument("--case-id", default=None)
    p.add_argument("--calc", action="append", metavar="METRIC:OP")
    p.set_defaults(fn=cmd_run)

    args = parser.parse_args()
    try:
        return args.fn(args)
    except ToolError as exc:
        out({"ok": False, "error_code": exc.code, "detail": exc.detail})
        return 1


if __name__ == "__main__":
    sys.exit(main())
