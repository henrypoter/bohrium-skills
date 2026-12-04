#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deliver_tool：交付组装、gain 对照、result.json 契约与提交包自检（仅标准库）。

子命令：
  pack     提交包自检：UTF-8 文本白名单、文件数/大小上限、frontmatter、无凭证泄漏。
  gain     同输入同权限『基础 Agent vs 本 Skill』对照：从两次运行目录计算 delta，
           或校验 result.json 里的 gain 块（缺 same_input/same_permission 即 fail）。
  result   校验 per-turn result.json 外层契约（case_id/result/evidence/status/uncertainties），
           evidence 必须带 locator+quote 且 quote 逐字回得到登记材料。

退出码：0=通过；1=有 fail；2=用法/文件错误。
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boundary_lib as B

TEXT_EXT = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tex", ".py",
            ".sh", ".js", ".html", ".css", ".svg", ".cfg", ".ini", ""}
BINARY_EXT = {".pdf", ".docx", ".pptx", ".png", ".jpg", ".jpeg", ".gif", ".zip", ".tar",
              ".gz", ".doc", ".xls", ".xlsx", ".ppt", ".ico", ".webp", ".mp4", ".bin", ".whl"}
MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
CRED_RE = re.compile(r"((api[_-]?key|secret[_-]?token|access[_-]?token|token|password)"
                     r"\s*[=:]\s*['\"][A-Za-z0-9_\-./]{8,}|(api[_-]?key|secret[_-]?token|"
                     r"access[_-]?token|password)\s*[=:]\s*[A-Za-z0-9_\-./]{12,}|"
                     r"BEGIN (RSA|EC|OPENSSH) PRIVATE KEY|sk-[A-Za-z0-9]{20,}|"
                     r"ghp_[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{10,})", re.I)
REQUIRED_OUTER = ["case_id", "result", "evidence", "status", "uncertainties"]
STATUS_ENUM = ["complete", "partial", "blocked", "clarify"]


def cmd_pack(a):
    root = os.path.abspath(a.dir)
    files, fails, warns, total = [], [], [], 0
    for dirpath, dirnames, names in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ("__pycache__", ".git")]
        for n in sorted(names):
            p = os.path.join(dirpath, n)
            rel = os.path.relpath(p, root)
            if os.path.islink(p):
                fails.append({"rule": "symlink", "file": rel})
                continue
            size = os.path.getsize(p)
            ext = os.path.splitext(n)[1].lower()
            files.append(rel)
            total += size
            if ext in BINARY_EXT:
                fails.append({"rule": "binary_file_type", "file": rel,
                              "detail": "%s 不合法，整包按不合法处理" % ext})
                continue
            if ext not in TEXT_EXT:
                warns.append({"rule": "uncommon_ext", "file": rel, "detail": "确认是否文本类"})
            if size > MAX_FILE_BYTES:
                fails.append({"rule": "file_too_large", "file": rel, "detail": "%d B" % size})
            try:
                with open(p, "rb") as f:
                    raw = f.read()
                raw.decode("utf-8")
            except UnicodeDecodeError:
                fails.append({"rule": "not_utf8", "file": rel})
                continue
            if CRED_RE.search(raw.decode("utf-8", "replace")):
                fails.append({"rule": "credential_pattern", "file": rel,
                              "detail": "疑似凭证字面量，必须移除"})
    if len(files) > MAX_FILES:
        fails.append({"rule": "too_many_files", "detail": "%d > %d" % (len(files), MAX_FILES)})
    if total > MAX_TOTAL_BYTES:
        fails.append({"rule": "too_many_bytes", "detail": "%d > %d" % (total, MAX_TOTAL_BYTES)})
    skill = os.path.join(root, "SKILL.md")
    if not os.path.exists(skill):
        fails.append({"rule": "missing_SKILL.md", "detail": "入口必须在包根目录"})
    else:
        txt = open(skill, "r", encoding="utf-8").read()
        m = re.match(r"^---\n(.*?)\n---\n", txt, re.S)
        if not m:
            fails.append({"rule": "no_frontmatter", "detail": "SKILL.md 缺 YAML frontmatter"})
        else:
            fm = m.group(1)
            for key in ("name", "description"):
                if not re.search(r"^%s\s*:" % key, fm, re.M):
                    fails.append({"rule": "frontmatter_key", "detail": "frontmatter 缺 %s" % key})
    if not os.path.exists(os.path.join(root, "SUBMISSION.md")):
        warns.append({"rule": "missing_SUBMISSION.md",
                      "detail": "M01 组成部分：包根目录应有 SUBMISSION.md（三块标题）"})
    else:
        s = open(os.path.join(root, "SUBMISSION.md"), "r", encoding="utf-8").read()
        for h in ("好任务", "好作品", "好效果"):
            if h not in s:
                fails.append({"rule": "submission_section", "detail": "SUBMISSION.md 缺『%s』块" % h})
    if not os.path.exists(os.path.join(root, "GITHUB_URL.txt")):
        warns.append({"rule": "missing_GITHUB_URL", "detail": "根目录应有 GITHUB_URL.txt（公开链接）"})
    res = {"ok": not fails, "file_count": len(files), "total_bytes": total,
           "fails": fails, "warns": warns}
    if a.out:
        B.write_json(res, a.out)
    B.emit(res)
    return 0 if not fails else 1


def _metrics(d):
    return {"turns": d.get("turns_delivered"),
            "check_fails": d.get("check_fails"),
            "out_of_scope_edits": d.get("out_of_scope_edits"),
            "carryover_errors": d.get("carryover_errors"),
            "unnecessary_clarifications": d.get("unnecessary_clarifications"),
            "missed_clarifications": d.get("missed_clarifications"),
            "time_seconds": d.get("time_seconds")}


def cmd_gain(a):
    if a.validate:
        doc = B.read_json(a.validate)
        g = doc.get("gain") or {}
        fails = []
        for k in ("same_input", "same_permission", "same_budget"):
            if g.get(k) is not True:
                fails.append({"rule": "gain_control", "detail": "%s 必须为 true（当前 %r）"
                              % (k, g.get(k))})
        for side in ("baseline", "skill"):
            m = g.get(side) or {}
            missing = [k for k in ("check_fails", "out_of_scope_edits", "time_seconds")
                       if m.get(k) is None]
            if missing:
                fails.append({"rule": "gain_metrics", "side": side,
                              "detail": "缺指标 %s" % missing})
        d = g.get("delta(baseline-skill, 正=增益)") or g.get("delta") or {}
        if not d:
            fails.append({"rule": "gain_delta", "detail": "缺 delta 计算结果"})
        else:
            for k, v in d.items():
                b = (g.get("baseline") or {}).get(k)
                s = (g.get("skill") or {}).get(k)
                if b is not None and s is not None and v != b - s:
                    fails.append({"rule": "delta_recompute", "metric": k,
                                  "detail": "delta=%r ≠ baseline-skill=%r" % (v, b - s)})
        res = {"ok": not fails, "fails": fails}
        B.emit(res)
        return 0 if not fails else 1
    base_dir, skill_dir = os.path.abspath(a.baseline), os.path.abspath(a.skill)
    bm = sm = None
    try:
        bm = _metrics(B.read_json(os.path.join(base_dir, "metrics.json")))
        sm = _metrics(B.read_json(os.path.join(skill_dir, "metrics.json")))
    except Exception as e:
        B.die("读取两次运行的 metrics.json 失败: %s（两目录均需由同输入同权限运行产生）" % e)
    case_a = B.read_json(os.path.join(base_dir, "result.json")).get("case_id")
    case_b = B.read_json(os.path.join(skill_dir, "result.json")).get("case_id")
    delta = {k: (bm[k] - sm[k]) for k in bm if bm[k] is not None and sm[k] is not None}
    same = case_a == case_b and case_a is not None
    g = {"same_input": bool(same), "same_permission": a.same_permission,
         "same_budget": a.same_budget,
         "note": "同一案例、同一可见配置与工具权限下各跑一次；平台做对照时以平台记录为准",
         "baseline": bm, "skill": sm, "delta(baseline-skill, 正=增益)": delta,
         "compute": "python3 scripts/deliver_tool.py gain --baseline <A目录> --skill <B目录> "
                    "--out gain.json"}
    if a.out:
        B.write_json(g, a.out)
    B.emit({"ok": same, "gain": g})
    return 0 if same else 1


def cmd_result(a):
    doc = B.read_json(a.file)
    fails = []
    for k in REQUIRED_OUTER:
        if k not in doc:
            fails.append({"rule": "outer_field", "detail": "缺外层字段 %s" % k})
    if doc.get("status") not in STATUS_ENUM:
        fails.append({"rule": "status_enum", "detail": "status=%r 不在 %s"
                      % (doc.get("status"), STATUS_ENUM)})
    if doc.get("status") in ("partial", "blocked") and not doc.get("uncertainties"):
        fails.append({"rule": "honest_gaps", "detail": "partial/blocked 必须列 uncertainties 缺口"})
    if doc.get("status") == "clarify" and not doc.get("uncertainties"):
        fails.append({"rule": "clarify_gaps", "detail": "澄清轮必须写明缺什么、问什么"})
    reg = doc.get("materials") or {}
    for i, ev in enumerate(doc.get("evidence") or []):
        loc, q = ev.get("locator"), ev.get("quote")
        if ev.get("source") and "#" in ev["source"]:
            base, frag = ev["source"].split("#", 1)
            ev = dict(ev, source=base, _frag=frag)
        if not loc or not q:
            fails.append({"rule": "evidence_shape", "index": i,
                          "detail": "evidence 项必须含 locator 与 quote"})
            continue
        if ev.get("source") is None:
            fails.append({"rule": "evidence_source", "index": i, "detail": "缺 source 文件名"})
        elif ev["source"] in reg and os.path.exists(reg[ev["source"]]):
            try:
                text = B.read_text(reg[ev["source"]])
            except Exception as e:
                fails.append({"rule": "evidence_unreadable", "index": i,
                              "detail": str(e)[:80]})
                continue
            if ev.get("_frag") and str(reg.get(ev["source"], "")).lower().endswith(".json"):
                try:
                    cands = B.version_candidates(B.read_json(reg[ev["source"]]))
                    hit = [c for c in cands if c["id"] == ev["_frag"]]
                    if not hit:
                        fails.append({"rule": "object_not_found", "index": i,
                                      "detail": "版本对象 %s 不在 %s" % (ev["_frag"], ev["source"])})
                        continue
                    text = hit[0]["text"]
                except Exception as e:
                    fails.append({"rule": "evidence_unreadable", "index": i,
                                  "detail": str(e)[:80]})
                    continue
            elif ev.get("_frag"):
                lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
                hit = [ln for ln in lines if ln.startswith(ev["_frag"])]
                if not hit:
                    fails.append({"rule": "object_not_found", "index": i,
                                  "detail": "行首对象标记 %s 不在 %s" % (ev["_frag"], ev["source"])})
                    continue
                text = hit[0][len(ev["_frag"]):]
            if ev.get("_frag"):
                # 引文可能带对象前缀（如 "P02 …"），剥离后再核对
                q = re.sub(r"^\s*%s[\s：:，,]*" % re.escape(ev["_frag"]), "", q)
            if B.norm_key(q) not in B.norm_key(text):
                fails.append({"rule": "quote_not_verbatim", "index": i, "locator": loc,
                              "detail": "quote 未逐字回得到 %s" % ev["source"]})
            elif not loc_ok(loc, text, q):
                fails.append({"rule": "locator_mismatch", "index": i, "locator": loc,
                              "detail": "quote 存在但不在定位符 %s 所指句子/字段" % loc})
        else:
            p = reg.get(ev["source"], "")
            fails.append({"rule": "material_missing", "index": i,
                          "detail": "材料未登记或路径不存在: %s" % (p or ev["source"])})
    res = {"ok": not fails, "fails": fails, "evidence_items": len(doc.get("evidence") or [])}
    if a.out:
        B.write_json(res, a.out)
    B.emit(res)
    return 0 if not fails else 1


def loc_ok(loc, text, quote=None):
    """定位符核对：S<n> 必须存在，且（给出 quote 时）逐字 quote 落在该句内。"""
    m = re.match(r"^S(\d+)$", str(loc))
    if m:
        sents = dict(B.sentences(text))
        n = int(m.group(1))
        if n not in sents:
            return False
        if quote is not None:
            return B.norm_key(quote) in B.norm_key(sents[n])
        return True
    m = re.match(r"^P(\d+)$", str(loc))
    if m:
        paras = dict(B.paragraphs(text))
        n = int(m.group(1))
        if n not in paras:
            return False
        if quote is not None:
            return B.norm_key(quote) in B.norm_key(paras[n])
        return True
    if quote is not None:
        return B.norm_key(quote) in B.norm_key(text)
    return True  # 字段定位符（如 $.items[3].statement）由 JSON 路径另行核对


def main(argv=None):
    ap = argparse.ArgumentParser(prog="deliver_tool.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack"); p.add_argument("--dir", required=True); p.add_argument("--out")
    p.set_defaults(fn=cmd_pack)
    g = sub.add_parser("gain")
    g.add_argument("--baseline"); g.add_argument("--skill")
    g.add_argument("--same-permission", action="store_true")
    g.add_argument("--same-budget", action="store_true")
    g.add_argument("--out"); g.add_argument("--validate")
    g.set_defaults(fn=cmd_gain)
    r = sub.add_parser("result"); r.add_argument("--file", required=True); r.add_argument("--out")
    r.set_defaults(fn=cmd_result)
    a = ap.parse_args(argv)
    if a.cmd == "gain" and not a.validate and not (a.baseline and a.skill):
        a.validate = None
        B.die("gain 需要 --baseline/--skill 两个目录，或 --validate <result.json>")
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
