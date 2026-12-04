#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deliver_tool.py：交付层机检——result.json 外层契约、增益对照、提交包自检。

result：外层字段 case_id/result/evidence/status/uncertainties 齐备；status 非 complete
        必须列 uncertainties；每条 evidence 的 quote 逐字回材料且落在 locator 单元。
gain  ：--compute 由两份运行指标文件计算对照块（计算命令，可重跑）；
        --validate 校验同输入/同权限/同预算标记为真（gain_control）并逐键重算
        delta=baseline-skill（delta_recompute）。没有对照不得声称增益。
pack  ：提交包只收文本类文件、SKILL.md frontmatter 齐备、无凭证字面量。
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import termlib_lib as L

OUTER_FIELDS = ["case_id", "result", "evidence", "status", "uncertainties"]
TEXT_EXT = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex",
            ".py", ".sh", ".js", ".html", ".css", ".svg"}
CRED_RES = [
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)(api[_-]?key|secret|password|passwd|token)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{12,}"),
]
GAIN_KEYS = ["check_fails", "terms_collected", "evidence_verified", "time_seconds", "steps"]
DELTA_KEY = "delta(baseline-skill, 正=增益)"


def cmd_result(a):
    fails = []
    r = L.read_json(a.file)
    for f in OUTER_FIELDS:
        if f not in r:
            fails.append(L.fail("outer_field", "result.json 缺外层字段 %s" % f))
    st = r.get("status")
    if st is not None and st not in L.RUN_STATUS:
        fails.append(L.fail("status_enum", "status 必须为 %s 之一" % "/".join(L.RUN_STATUS)))
    if st and st != "complete" and not r.get("uncertainties"):
        fails.append(L.fail("status_uncertainty_missing",
                            "status=%s 必须在 uncertainties 中说明缺口" % st))
    if a.materials and "evidence" in r:
        idx = L.index_materials(a.materials)
        for i, e in enumerate(r.get("evidence") or []):
            src = e.get("source")
            stem = os.path.splitext(os.path.basename(str(src)))[0]
            path = idx.get(stem)
            if path is None:
                fails.append(L.fail("source_not_found", "证据来源 %s 在材料目录中找不到" % src,
                                    evidence_index=i))
                continue
            rule, msg = L.locate_quote(L.read_text(path), e.get("locator"), e.get("quote"))
            if rule:
                fails.append(L.fail(rule, msg + "（result.evidence[%d]）" % i,
                                    evidence_index=i))
    return L.emit({"file": a.file}, fails)


def _load_metrics(p):
    d = L.read_json(p)
    return d.get("metrics", d), d


def cmd_gain(a):
    fails = []
    if a.compute:
        bm, braw = _load_metrics(a.baseline)
        sm, sraw = _load_metrics(a.skill)
        gain = {
            "same_input": braw.get("case_id") == sraw.get("case_id"),
            "same_permission": braw.get("permission") == sraw.get("permission"),
            "same_budget": braw.get("budget") == sraw.get("budget"),
            "baseline": bm, "skill": sm,
            DELTA_KEY: {k: bm.get(k, 0) - sm.get(k, 0) for k in GAIN_KEYS},
        }
        out = {"case_id": braw.get("case_id"),
               "note": "同输入/同模型/同工具/同预算对照；三项标记不全为真时不得声称增益",
               "gain": gain}
        L.write_json(a.out, out)
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    g = L.read_json(a.validate)
    gain = g.get("gain", g)
    for flag in ("same_input", "same_permission", "same_budget"):
        if gain.get(flag) is not True:
            fails.append(L.fail("gain_control",
                                "增益对照标记 %s 不为 true：对照实验变量未冻结，不得声称增益"
                                % flag))
    delta = gain.get(DELTA_KEY) or {}
    bm, sm = gain.get("baseline", {}), gain.get("skill", {})
    for k in GAIN_KEYS:
        if k in bm and k in sm and k in delta:
            if delta[k] != bm[k] - sm[k]:
                fails.append(L.fail("delta_recompute",
                                    "delta[%s]=%s 与 baseline-skill=%s 不符（真算不编造）"
                                    % (k, delta[k], bm[k] - sm[k])))
        else:
            fails.append(L.fail("delta_recompute", "指标键 %s 缺失，无法重算" % k))
    return L.emit({"validated": a.validate}, fails)


def cmd_pack(a):
    fails = []
    root = a.dir
    n_files = 0
    skill_md = None
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            n_files += 1
            stem, ext = os.path.splitext(name)
            path = os.path.join(base, name)
            if name != "LICENSE" and ext.lower() not in TEXT_EXT:
                fails.append(L.fail("binary_file_type",
                                    "提交包只收文本类文件，发现 %s" % name, file=path))
                continue
            try:
                text = L.read_text(path)
            except Exception:
                fails.append(L.fail("binary_file_type", "文件非 UTF-8 文本：%s" % name,
                                    file=path))
                continue
            for rx in CRED_RES:
                if rx.search(text):
                    fails.append(L.fail("credential_pattern",
                                        "文件 %s 含疑似凭证字面量（账号/密码/令牌/API Key "
                                        "一律不得写入）" % name, file=path))
            if name == "SKILL.md":
                skill_md = text
    if skill_md is None:
        fails.append(L.fail("frontmatter_missing", "包根缺 SKILL.md"))
    else:
        m = re.match(r"^---\n(.*?)\n---\n", skill_md, re.DOTALL)
        if not m or not re.search(r"^name:\s*\S+", m.group(1), re.M) \
                or not re.search(r"^description:\s*\S+", m.group(1), re.M):
            fails.append(L.fail("frontmatter_missing",
                                "SKILL.md frontmatter 必须含 name 与 description"))
    return L.emit({"dir": root, "files": n_files}, fails)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("result", help="result.json 外层契约 + 证据回原文")
    r.add_argument("--file", required=True)
    r.add_argument("--materials", help="材料目录（按 stem 索引，用于证据回原文）")
    r.set_defaults(fn=cmd_result)
    g = sub.add_parser("gain", help="增益对照计算/校验")
    g.add_argument("--compute", action="store_true")
    g.add_argument("--baseline")
    g.add_argument("--skill")
    g.add_argument("--out")
    g.add_argument("--validate")
    g.set_defaults(fn=cmd_gain)
    k = sub.add_parser("pack", help="提交包自检")
    k.add_argument("--dir", required=True)
    k.set_defaults(fn=cmd_pack)
    a = p.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
