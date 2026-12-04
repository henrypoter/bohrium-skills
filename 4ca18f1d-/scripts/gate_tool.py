#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gate_tool.py：一条命令跑通术语库任务全闭环，产出 result.json + gate_report.json。

run：按 manifest（case_id/case_dir/out_dir/target_terms/budget/offline/base_terms）
  1) 输出契约：terms/pending/sources/evidence/changes/run-log/summary 七件齐全
  2) table_tool.check   结构与关联
  3) evidence_tool.verify 逐字引文回原文 + 定位 + 数值不编造
  4) source_tool.check  可用性状态真实性 + 不重复计数
  5) run-log：预算（40 步/20 分钟，超出必须有未完成说明）与离线纪律（不得声称联网）
  6) base_terms 存在时跑 maintain_tool.diff（C03 维护核对）
  子工具 fail 以 "<阶段>:<规则名>" 汇总进 gate_report.json；exit 1 = 仍有 fail。

contract：打印输出契约、外层字段与全部规则清单。
"""
import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import termlib_lib as L

HERE = os.path.dirname(os.path.abspath(__file__))
REQUIRED_FILES = ["terms.json", "pending.json", "sources.json", "evidence.json",
                  "changes.json", "run-log.json", "summary.md"]
NETWORK_RE = re.compile(r"\b(web|https?|fetch|browser|curl|wget|online|联网|检索引擎)\b",
                        re.IGNORECASE)
ALL_RULES = [
    "contract_missing_file", "budget_overrun_undeclared", "offline_violation",
    "table:field_required", "table:id_format", "table:id_not_unique", "table:status_enum",
    "table:origin_invalid", "table:merge_without_destination",
    "table:merge_without_justification", "table:collected_without_evidence",
    "table:term_evidence_unknown", "table:evidence_term_unknown",
    "table:pending_reason_invalid", "table:pending_note_missing",
    "table:pending_duplicates_collected", "table:target_shortfall_unexplained",
    "evidence:evidence_source_unknown", "evidence:evidence_term_unknown",
    "evidence:quote_not_verbatim", "evidence:locator_not_found",
    "evidence:locator_mismatch", "evidence:quote_not_about_term",
    "evidence:reading_scope_missing", "evidence:evidence_from_unusable_source",
    "evidence:fabricated_number",
    "source:status_enum", "source:source_file_missing", "source:source_hash_mismatch",
    "source:missing_status_misreport", "source:access_status_misreport",
    "source:duplicate_source_count", "source:id_not_unique",
    "maintain:base_hash_mismatch", "maintain:change_type_invalid",
    "maintain:change_without_values", "maintain:merge_without_destination",
    "maintain:merge_without_justification", "maintain:merged_into_unknown",
    "maintain:silent_deletion", "maintain:unrecorded_modification", "maintain:id_not_stable",
]


def _run_tool(tool, *args):
    r = subprocess.run([sys.executable, os.path.join(HERE, tool), *args],
                       capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
    except Exception:
        return [L.fail("tool_crash", "%s 异常退出: %s" % (tool, (r.stderr or "")[:200]))]
    return d.get("fails", [])


def cmd_run(a):
    man = L.read_json(a.manifest)
    base = os.path.dirname(os.path.abspath(a.manifest))
    case_dir = os.path.normpath(os.path.join(base, man["case_dir"]))
    out_dir = os.path.normpath(os.path.join(base, man["out_dir"]))
    fails = []

    missing = [f for f in REQUIRED_FILES if not os.path.isfile(os.path.join(out_dir, f))]
    for m in missing:
        fails.append(L.fail("contract_missing_file", "输出契约缺文件 %s" % m))

    if not missing:
        P = lambda name: os.path.join(out_dir, name)
        for f in _run_tool("table_tool.py", "check", "--terms", P("terms.json"),
                           "--pending", P("pending.json"), "--evidence", P("evidence.json"),
                           *(["--target", str(man["target_terms"])] if man.get("target_terms") else [])):
            f["rule"] = "table:" + f["rule"]
            fails.append(f)
        for f in _run_tool("evidence_tool.py", "verify", "--evidence", P("evidence.json"),
                           "--terms", P("terms.json"), "--pending", P("pending.json"),
                           "--sources", P("sources.json"), "--case-dir", case_dir):
            f["rule"] = "evidence:" + f["rule"]
            fails.append(f)
        for f in _run_tool("source_tool.py", "check", "--sources", P("sources.json"),
                           "--case-dir", case_dir):
            f["rule"] = "source:" + f["rule"]
            fails.append(f)

        log = L.read_json(P("run-log.json"))
        budget = man.get("budget") or {}
        max_steps = budget.get("max_steps")
        max_minutes = budget.get("max_minutes")
        over = ((max_steps and log.get("steps", 0) > max_steps) or
                (max_minutes and log.get("duration_seconds", 0) > max_minutes * 60))
        if over and not log.get("unfinished"):
            fails.append(L.fail("budget_overrun_undeclared",
                                "超出预算（steps=%s / %ss）但未交付未完成说明"
                                % (log.get("steps"), log.get("duration_seconds"))))
        if man.get("offline"):
            tools_used = " ".join(str(t) for t in log.get("tools", []))
            if log.get("network_used") or NETWORK_RE.search(tools_used):
                fails.append(L.fail("offline_violation",
                                    "离线案例不得声称联网检索（材料利用≠联网搜集）"))

        if man.get("base_terms"):
            bt = os.path.normpath(os.path.join(base, man["base_terms"]))
            for f in _run_tool("maintain_tool.py", "diff", "--old", bt,
                               "--new", P("terms.json"), "--changes", P("changes.json")):
                f["rule"] = "maintain:" + f["rule"]
                fails.append(f)

        # 汇总 result.json
        log2 = L.read_json(P("run-log.json"))
        unfinished = log2.get("unfinished") or []
        status = "complete" if not fails and not unfinished else "partial"
        uncertainties = (["%s: %s" % (f["rule"], f["msg"]) for f in fails] +
                         ["未完成：%s" % u for u in unfinished])
        evid = L.read_json(P("evidence.json")).get("evidence", [])
        result = {
            "case_id": man.get("case_id"),
            "result": {
                "contract_files": REQUIRED_FILES,
                "terms": len(L.read_json(P("terms.json")).get("terms", [])),
                "pending": len(L.read_json(P("pending.json")).get("pending", [])),
                "evidence": len(evid),
                "gate_fails": len(fails),
            },
            "evidence": [{"source": e.get("source_id"), "locator": e.get("locator"),
                          "quote": e.get("quote")} for e in evid],
            "status": status,
            "uncertainties": uncertainties,
        }
        L.write_json(os.path.join(out_dir, "result.json"), result)
    else:
        status = "partial"
        result = None

    report = {"case_id": man.get("case_id"), "case_dir": case_dir, "out_dir": out_dir,
              "status": status, "result_json": bool(result)}
    rep_dir = out_dir if os.path.isdir(out_dir) else base
    L.write_json(os.path.join(rep_dir, "gate_report.json"), dict(report, fails=fails))
    return L.emit(report, fails)


def cmd_contract(a):
    print(json.dumps({
        "required_output_files": REQUIRED_FILES,
        "result_outer_fields": ["case_id", "result", "evidence", "status", "uncertainties"],
        "result_status_enum": L.RUN_STATUS,
        "availability_enum": L.AVAILABILITY,
        "term_status_enum": L.TERM_STATUS,
        "origin_enum": L.ORIGIN,
        "pending_reason_enum": L.PENDING_REASON,
        "change_type_enum": L.CHANGE_TYPE,
        "rules": ALL_RULES,
        "note": "结构检查通过不等同于学术核验通过；collected 仅表示整理者收录。",
    }, ensure_ascii=False, indent=1))
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="跑通全闭环")
    r.add_argument("--manifest", required=True)
    r.set_defaults(fn=cmd_run)
    c = sub.add_parser("contract", help="打印契约与规则清单")
    c.set_defaults(fn=cmd_contract)
    a = p.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
