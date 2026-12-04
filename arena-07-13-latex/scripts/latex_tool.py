#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""latex_tool.py — LaTeX 写作与编译 Skill 的统一入口（仅 Python 标准库）。

子命令
  lint      源码静态体检（环境/括号/数学配对、宏包-命令映射、加载顺序、冲突、废弃宏包、
            \input 存在性、交叉引用闭合、\label 重复、cite↔.bib、模板必填项、表格列数、
            浮动体位置说明符、缩放掩盖溢出、正文下划线/#），全部定位到 file:line
  compile   固定 -interaction=nonstopmode -file-line-error 多轮编译（自动 bibtex/biber），
            收敛判定，日志 → 结构化错误（分类 + 根因 vs 级联 + 修复建议）
  classify  离线解析单个 .log（无 TeX 环境也可用），输出同一结构
  report    合并 lint + compile 为 findings.json（去重、静态/日志互证、按根因排序）
  fixplan   把可安全自动修复项生成 unified diff 补丁（默认不改动源码，--apply 才写回）
  env       生成可复现构建清单 build_env.json（引擎/发行版/类/宏包版本/字体/命令/轮次/源码树与 PDF 哈希）
  verify    校验 build_env.json 与实际 PDF/源码树是否一致（字节级复现检查）
  rebuild   按 build_env.json 记录的命令重跑构建并比对 PDF sha256
  diff      对比两个源码树，产出 change_records（改动点逐项留痕）
  gain      计算/校验「同输入同权限同预算」基础 Agent vs 本 Skill 对照块
  result    组装/校验 result.json（含 case_id、output_contract 全字段、status、sources、
            uncertainty、change_records）

退出码：0 = 通过；1 = 存在 fail 级问题；2 = 仅 warn/需人工确认；3 = 工具缺失/输入不可用。
"""
import argparse
import difflib
import re
import json
import os
import subprocess
import sys
import time
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)
TEMPLATES = os.path.join(ROOT, "templates")
LINT_PATH = os.path.join(TEMPLATES, "template_manifest.json")
TAX_PATH = os.path.join(TEMPLATES, "error_taxonomy.json")

import tex_source  # noqa: E402
import tex_compile  # noqa: E402


def wjson(path, obj):
    if path:
        d = os.path.dirname(os.path.abspath(path))
        if d:
            os.makedirs(d, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=2)
    return obj


def load(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S') + "Z"


# --------------------------------------------------------------------- lint
def cmd_lint(a):
    rep = tex_source.lint_project(a.project, LINT_PATH, main=a.main, template=a.template)
    rep["tool"] = "latex_tool.lint"
    rep["utc"] = now()
    wjson(a.out, rep)
    print("lint: fail=%d warn=%d info=%d files=%d main=%s -> %s" % (
        rep["counts"]["fail"], rep["counts"]["warn"], rep["counts"]["info"],
        len(rep["files_scanned"]), rep.get("main"), a.out or "stdout"))
    if a.out is None:
        print(json.dumps(rep, ensure_ascii=False, indent=2)[:4000])
    return 0 if rep["ok"] else 1


# ------------------------------------------------------------------ compile
def cmd_compile(a):
    tax = a.taxonomy or TAX_PATH
    rep, code = tex_compile.run_compile(a.project, a.main, engine=a.engine, rounds=a.rounds,
                                         outdir=a.outdir, bibtex=not a.no_bib,
                                         timeout=a.timeout, taxonomy_path=tax)
    rep["tool"] = "latex_tool.compile"
    rep["utc"] = now()
    wjson(a.out, rep)
    print("compile: status=%s rounds=%d pdf=%s errors=%d root_causes=%d cascade_suppressed=%d -> %s"
          % (rep["status"], rep["rounds_used"], bool(rep.get("pdf")), len(rep["errors"]),
             len(rep["root_causes"]), rep.get("cascade_suppressed", 0), a.out or "stdout"))
    for rc in rep["root_causes"][: a.show]:
        print("  [root] %s %s:%s -> %s | 建议: %s" % (rc["class"], rc["file"], rc["line"],
                                                      rc["root_cause"][:70], rc["fix"][:70]))
    if rep["status"] != "ok":
        for k, v in (("undefined_refs", len(rep.get("warnings", {}).get("undefined_references", []))),
                     ("undefined_cites", len(rep.get("warnings", {}).get("undefined_citations", []))),
                     ("overfull_hbox", len(rep.get("warnings", {}).get("overfull_hbox", [])))):
            if v:
                print("  [warn] %s = %d" % (k, v))
    return code


def cmd_classify(a):
    text = open(a.log, encoding="utf-8", errors="replace").read()
    out = tex_compile.classify_log(text, a.taxonomy or TAX_PATH,
                                   manifest_path=LINT_PATH)
    out["log"] = a.log
    out["ok"] = not out["root_causes"]
    wjson(a.out, out)
    print("classify: errors=%d root_causes=%d cascade_suppressed=%d" % (len(out["errors"]),
          len(out["root_causes"]), out.get("cascade_suppressed", 0)))
    for rc in out["root_causes"][: a.show]:
        print("  [root] %s %s:%s -> %s" % (rc["class"], rc["file"], rc["line"], rc["root_cause"][:80]))
    return 0 if out["ok"] else 1


# ------------------------------------------------------------------- report
def cmd_report(a):
    t0 = time.time()
    lint = tex_source.lint_project(a.project, LINT_PATH, main=a.main, template=a.template)
    crep = None
    if a.compile_report and os.path.exists(a.compile_report):
        crep = load(a.compile_report)
    elif a.do_compile:
        crep, _ = tex_compile.run_compile(a.project, a.main or lint["main"], engine=a.engine,
                                         rounds=a.rounds, outdir=a.outdir, taxonomy_path=TAX_PATH)
        wjson(os.path.join(a.outdir or a.project, "compile_report.json"), crep)
    findings = []
    for i in lint["issues"]:
        findings.append({"source": "static", "check": i["check"], "class": i["class"],
                         "level": i["level"], "file": i["file"], "line": i["line"],
                         "message": i["message"], "hint": i["hint"], "auto_fixable": i["check"] in AUTO_FIXABLE})
    if crep:
        for e in crep.get("errors", []):
            if e["level"] not in ("error", "fatal"):
                continue
            findings.append({"source": "log", "check": "compile_error", "class": e["class"],
                             "level": "fail", "file": e["file"], "line": e["line"],
                             "message": e["message"], "hint": e["fix"],
                             "cascade": e.get("cascade", False), "auto_fixable": False})
        for w in crep.get("warnings", {}).get("overfull_hbox", []):
            findings.append({"source": "log", "check": "overfull_hbox", "class": "overfull_hbox",
                             "level": "warn", "file": crep.get("main"), "line": w["line"],
                             "message": "Overfull \\hbox %.1fpt too wide (行 %d-%d)" % (w["pt"], w["line"], w["end_line"]),
                             "hint": "宽表改 p{} 列宽/longtable 跨页；长公式 align 拆行；禁止 \\resizebox 掩盖",
                             "auto_fixable": False})
    seen, dedup = set(), []
    for f in findings:
        if f.get("cascade"):
            continue
        k = (f["class"], f["file"], f["line"])
        if k in seen:
            prev = dedup[[i for i, x in enumerate(dedup) if (x["class"], x["file"], x["line"]) == k][0]]
            prev["corroborated_by"] = sorted({prev.get("corroborated_by", prev["source"]), f["source"]})
            continue
        seen.add(k)
        dedup.append(f)
    # 静态↔日志同文件同行互证（不同 check 名，同一位置）
    bypos = {}
    for f in dedup:
        bypos.setdefault((f["file"], f["line"]), []).append(f)
    for (fn, ln), group in bypos.items():
        if len(group) > 1 and len({g["source"] for g in group}) > 1:
            for g in group:
                g["corroborated_by"] = sorted({g.get("corroborated_by", g["source"]),
                                               *[x["source"] for x in group if x is not g]})
    order = {"fail": 0, "error": 0, "fatal": 0, "warn": 1, "info": 2}
    dedup.sort(key=lambda x: (order.get(x["level"], 3), x["file"], x["line"] or 0))
    out = {"tool": "latex_tool.report", "utc": now(), "project": os.path.abspath(a.project),
           "main": (crep or {}).get("main") or lint.get("main"),
           "compile_status": (crep or {}).get("status"), "rounds_used": (crep or {}).get("rounds_used"),
           "converged": (crep or {}).get("converged"), "pdf": (crep or {}).get("pdf"),
           "pdf_sha256": (crep or {}).get("pdf_sha256"), "pdf_pages": (crep or {}).get("pdf_pages"),
           "lint": {"fail": lint["counts"]["fail"], "warn": lint["counts"]["warn"],
                    "info": lint["counts"]["info"], "documentclass": lint["documentclass"],
                    "packages": len(lint["packages_loaded"]), "labels": lint["labels"],
                    "refs": lint["refs"], "citations": lint["citations"]},
           "counts": {"fail": sum(1 for f in dedup if f["level"] in ("fail", "error", "fatal")),
                      "warn": sum(1 for f in dedup if f["level"] == "warn"),
                      "info": sum(1 for f in dedup if f["level"] == "info")},
           "root_cause_order": [f for f in dedup if f["level"] in ("fail", "error", "fatal")],
           "findings": dedup, "elapsed_seconds": round(time.time() - t0, 3)}
    out["ok"] = (out["counts"]["fail"] == 0 and (crep or {}).get("status", "ok") in (None, "ok"))
    wjson(a.out, out)
    print("report: fail=%d warn=%d info=%d compile=%s -> %s" % (
        out["counts"]["fail"], out["counts"]["warn"], out["counts"]["info"],
        out.get("compile_status"), a.out or "stdout"))
    return 0 if out["ok"] else 1


AUTO_FIXABLE = {"pkg_not_loaded", "pkg_order", "label_dup_rename", "text_underscore"}


# ------------------------------------------------------------------ fixplan
def cmd_fixplan(a):
    rep = load(a.report) if a.report else tex_source.lint_project(a.project, LINT_PATH, main=a.main,
                                                                 template=a.template)
    issues = [i for i in rep.get("issues", rep.get("findings", []))
              if i.get("check", i.get("class")) in AUTO_FIXABLE]
    main_rel = rep.get("main") or "main.tex"
    main_path = os.path.join(a.project, main_rel)
    orig = open(main_path, encoding="utf-8").read().split("\n")
    new = list(orig)
    applied, skipped = [], []
    ins_at = 0
    for idx, line in enumerate(new):
        if re.search(r"\\begin\{document\}", line):
            ins_at = idx
            break
    else:
        ins_at = len(new)
    pkgs = re.findall(r"\\usepackage(?:\[[^\]]*\])?\{([^}]*)\}", "\n".join(new[:ins_at]))
    loaded = {p.strip() for chunk in pkgs for p in chunk.split(",")}
    for i in sorted(issues, key=lambda x: x["line"]):
        chk = i.get("check")
        if chk == "pkg_not_loaded":
            pkg = i["message"].split("但导言区未加载")[-1].strip()
            if not pkg or pkg in loaded:
                skipped.append(i); continue
            new.insert(ins_at, "\\usepackage{%s}" % pkg)
            loaded.add(pkg)
            ins_at += 1
            applied.append({"class": "pkg_not_loaded", "file": main_rel, "line": i["line"],
                            "action": "在导言区插入 \\usepackage{%s}" % pkg, "issue": i["message"]})
        else:
            skipped.append(i)
    diff = list(difflib.unified_diff(orig, new, fromfile="a/" + main_rel, tofile="b/" + main_rel,
                                     lineterm="", n=3))
    out = {"tool": "latex_tool.fixplan", "utc": now(), "project": os.path.abspath(a.project),
           "patch_file": None, "applied": applied, "skipped_needing_human": [
               {"class": s.get("check"), "file": s["file"], "line": s["line"], "message": s["message"]}
               for s in skipped],
           "unified_diff": "\n".join(diff),
           "note": "仅插入导言区缺失宏包属确定性安全修复；其余（列宽、编号、结构迁移）由 Agent 按 hint 改并记入 change_records"}
    if diff:
        pp = (os.path.splitext(a.out)[0] if a.out else os.path.join(a.project, "fixplan")) + ".patch"
        with open(pp, "w", encoding="utf-8") as fh:
            fh.write("\n".join(diff) + "\n")
        out["patch_file"] = pp
    if a.out:
        wjson(a.out, out)
    if a.apply and diff:
        with open(main_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(new))
        out["written"] = main_path
    print("fixplan: applied=%d needing_human=%d diff_lines=%d" % (len(applied), len(skipped), len(diff)))
    for x in applied:
        print("  [fix] %s:%s %s" % (x["file"], x["line"], x["action"]))
    return 0


# ---------------------------------------------------------------------- env
def cmd_env(a):
    crep = load(a.compile_report) if a.compile_report else None
    if crep is None:
        crep, _ = tex_compile.run_compile(a.project, a.main, engine=a.engine, rounds=a.rounds,
                                          outdir=a.outdir, taxonomy_path=TAX_PATH)
    man = tex_compile.build_env_manifest(a.project, a.main, crep, log_path=a.log, out=a.out)
    pdf = man.get("pdf")
    if pdf and os.path.exists(pdf):
        man["pdf_fingerprint"] = tex_compile.pdf_fingerprint(pdf)
        wjson(a.out, man)
    print("env: engine=%s pkgs=%d rounds=%d pdf_sha256=%s -> %s" % (man["engine"], len(man["packages"]),
          man["rounds_used"], (man["pdf_sha256"] or "")[:12], a.out or "stdout"))
    return 0


def cmd_verify(a):
    out = tex_compile.verify_env(a.env, project=a.project, pdf=a.pdf)
    out["tool"] = "latex_tool.verify"
    out["utc"] = now()
    wjson(a.out, out)
    print("verify: ok=%s problems=%d %s" % (out["ok"], len(out["problems"]),
          "; ".join(p["problem"] for p in out["problems"][:3])))
    return 0 if out["ok"] else 1


def cmd_rebuild(a):
    man = load(a.env)
    proj = a.project or man.get("project")
    bdir = a.outdir or os.path.join(proj, ".rebuild")
    os.makedirs(bdir, exist_ok=True)
    cmds = man.get("commands") or []
    if not cmds:
        print("rebuild: 清单无命令记录，无法复现", file=sys.stderr)
        return 3
    res = {"tool": "latex_tool.rebuild", "utc": now(), "project": proj, "cmds": [],
           "source_date_epoch": None,
           "identical": None, "pdf_sha256_new": None, "pdf_sha256_recorded": man.get("pdf_sha256")}
    env = dict(os.environ)
    epoch = a.source_date_epoch or "1700000000"
    env["SOURCE_DATE_EPOCH"] = epoch
    for var in ("BIBINPUTS", "BSTINPUTS", "TEXINPUTS"):
        env[var] = proj + os.pathsep + env.get(var, "") + os.pathsep
    res_epoch = epoch
    ran = []
    stem0 = os.path.splitext(os.path.basename(man.get("main") or "main.tex"))[0]
    for c in cmds:
        argv = c.split()
        cwd = proj
        for i, tok in enumerate(argv):
            if tok == "-output-directory" and i + 1 < len(argv):
                argv[i + 1] = bdir
            if os.path.basename(tok) in ("bibtex", "biber"):
                cwd = bdir  # .aux 在构建目录里生成
                argv[i + 1] = stem0
        r = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=a.timeout)
        ran.append(c)
        res["source_date_epoch"] = res_epoch
        res["cmds"].append({"cmd": " ".join(argv), "returncode": r.returncode})
    stem = os.path.splitext(os.path.basename(man.get("main") or "main.tex"))[0]
    pdf = os.path.join(bdir, stem + ".pdf")
    if os.path.exists(pdf):
        res["pdf_sha256_new"] = tex_compile.sha256_file(pdf)
        res["pdf_fingerprint_new"] = tex_compile.pdf_fingerprint(pdf)
    res["identical"] = (res["pdf_sha256_new"] is not None and
                        res["pdf_sha256_new"] == man.get("pdf_sha256"))
    rec_fp = man.get("pdf_fingerprint")
    res["content_identical"] = (rec_fp is not None
                                and res.get("pdf_fingerprint_new") == rec_fp)
    res["ok"] = all(c["returncode"] == 0 for c in res["cmds"])
    if not res["identical"]:
        res["note"] = ("字节级不一致时看 content_identical：SOURCE_DATE_EPOCH 已固定时间戳，"
                       "但 /ID 与压缩流对象编号仍可能漂移；content_identical=True 即内容级复现。"
                       "跨机复现以 build_env.json 的 engine_version/宏包版本/命令/轮次为准。")
    wjson(a.out, res)
    print("rebuild: cmds=%d identical=%s -> %s" % (len(res["cmds"]), res["identical"], a.out or "stdout"))
    return 0 if res["ok"] else 1


# --------------------------------------------------------------------- diff
def cmd_diff(a):
    def tree(root):
        d = {}
        for r, dirs, fs in os.walk(root):
            dirs[:] = [x for x in dirs if x not in (".git", "__pycache__")]
            for f in fs:
                if os.path.splitext(f)[1].lower() in (".tex", ".bib", ".sty", ".cls", ".bst"):
                    p = os.path.join(r, f)
                    d[os.path.relpath(p, root)] = open(p, encoding="utf-8", errors="replace").read().split("\n")
        return d
    A, B = tree(a.before), tree(a.after)
    recs = []
    for k in sorted(set(A) | set(B)):
        if k not in A:
            recs.append({"file": k, "kind": "added", "lines": "+%d" % len(B[k])})
            continue
        if k not in B:
            recs.append({"file": k, "kind": "removed", "lines": "-%d" % len(A[k])})
            continue
        sm = difflib.SequenceMatcher(None, A[k], B[k])
        hunks = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            hunks.append({"op": tag, "before": "%d-%d" % (i1 + 1, i2), "after": "%d-%d" % (j1 + 1, j2),
                          "before_text": "\n".join(A[k][i1:i2])[:400],
                          "after_text": "\n".join(B[k][j1:j2])[:400]})
        if hunks:
            recs.append({"file": k, "kind": "modified", "hunks": hunks,
                         "similarity": round(sm.ratio(), 4)})
    out = {"tool": "latex_tool.diff", "utc": now(), "before": os.path.abspath(a.before),
           "after": os.path.abspath(a.after), "change_records": recs,
           "n_files_changed": len(recs)}
    parts = []
    for k in sorted(set(A) | set(B)):
        if A.get(k) != B.get(k):
            parts.extend(difflib.unified_diff(A.get(k) or [], B.get(k) or [],
                                              fromfile="a/" + k, tofile="b/" + k, lineterm="", n=1))
    out["diff_text"] = "\n".join(parts)
    wjson(a.out, out)
    print("diff: files_changed=%d -> %s" % (out["n_files_changed"], a.out or "stdout"))
    return 0


# --------------------------------------------------------------------- gain
GAIN_KEYS = ("compile_ok", "rounds_used", "errors_remaining", "root_causes_open",
             "lint_fail", "overfull_hbox", "undefined_refs", "undefined_cites",
             "template_required_missing", "human_confirm_items", "seconds")


def _side_metrics(d):
    res_p = os.path.join(d, "result.json")
    rep_p = os.path.join(d, "report.json")
    cr_p = os.path.join(d, "compile_report.json")
    m = {k: None for k in GAIN_KEYS}
    if os.path.exists(rep_p):
        r = load(rep_p)
        m["lint_fail"] = r.get("counts", {}).get("fail")
        m["overfull_hbox"] = sum(1 for f in r.get("findings", []) if f.get("class") == "overfull_hbox")
        m["template_required_missing"] = sum(1 for f in r.get("findings", []) if f.get("class") == "template_required")
        m["errors_remaining"] = sum(1 for f in r.get("findings", [])
                                    if f.get("source") == "log" and f.get("level") in ("fail", "error"))
        m["compile_ok"] = r.get("compile_status") == "ok"
        m["rounds_used"] = r.get("rounds_used")
        m["seconds"] = r.get("elapsed_seconds")
    if os.path.exists(cr_p):
        c = load(cr_p)
        m["compile_ok"] = c.get("status") == "ok"
        m["rounds_used"] = c.get("rounds_used")
        m["errors_remaining"] = sum(1 for e in c.get("errors", []) if e.get("level") in ("error", "fatal")
                                    and not e.get("cascade"))
        m["root_causes_open"] = len(c.get("root_causes", []))
        m["undefined_refs"] = len(c.get("warnings", {}).get("undefined_references", []))
        m["undefined_cites"] = len(c.get("warnings", {}).get("undefined_citations", []))
    if os.path.exists(res_p):
        r = load(res_p)
        m["human_confirm_items"] = len(r.get("human_review", []) or [])
        if m["compile_ok"] is None and "compile_status" in r:
            m["compile_ok"] = r.get("compile_status") == "ok"
        if m["seconds"] is None:
            m["seconds"] = r.get("runtime_seconds")
    return m


def cmd_gain(a):
    if a.baseline and a.skill:
        B, S = _side_metrics(a.baseline), _side_metrics(a.skill)
        delta = {}
        for k in GAIN_KEYS:
            if isinstance(B.get(k), (int, float)) and isinstance(S.get(k), (int, float)):
                delta["delta_%s" % k] = round(B[k] - S[k], 3)
        block = {"same_input": True, "same_permission": True, "same_budget": True,
                 "baseline_agent": "不加载 Skill 的基础 Agent（同一 case 输入、同一工具权限、同一请求/时间预算）",
                 "skill_agent": "加载本 Skill",
                 "baseline": B, "skill": S,
                 "delta(baseline-skill, 正=增益)": delta,
                 "compute_command": "python3 scripts/latex_tool.py gain --baseline <dir> --skill <dir> --out gain.json",
                 "note": "全部指标由 compile/report JSON 实测得到，非自述；平台跑正式对照时以平台数据为准"}
        wjson(a.out, block)
        print("gain: computed -> %s" % (a.out or "stdout"))
        return 0
    d = load(a.check) if a.check else None
    if d is None:
        print("gain: 需要 --baseline/--skill 或 --check", file=sys.stderr)
        return 3
    errs, warns = [], []
    g = d.get("gain") or {}
    for k in ("same_input", "same_permission", "same_budget"):
        if g.get(k) is not True:
            errs.append("%s 必须为 true（对照不公平则不提交 gain）" % k)
    for side in ("baseline", "skill"):
        if not isinstance(g.get(side), dict) or not g[side]:
            errs.append("gain.%s 缺失或为空" % side)
            continue
        have = [k for k in ("compile_ok", "rounds_used", "errors_remaining") if k in g[side]]
        if len(have) < 2:
            warns.append("gain.%s 至少含 compile_ok/rounds_used/errors_remaining 两项" % side)
    if not g.get("delta(baseline-skill, 正=增益)") and not g.get("delta"):
        errs.append("gain 缺 delta 字段（须可复算）")
    out = {"tool": "latex_tool.gain", "ok": not errs, "errors": errs, "warnings": warns}
    wjson(a.out, out)
    print("gain-check: ok=%s errors=%d" % (out["ok"], len(errs)))
    return 0 if out["ok"] else 1


# ------------------------------------------------------------------- result
REQUIRED_TOP = ("case_id", "status", "outputs", "sources", "uncertainty", "change_records")


def cmd_result(a):
    if a.build:
        src = load(a.check_result) if a.check_result else {}
        rep = load(a.report) if a.report else None
        crep = load(a.compile_report) if a.compile_report else None
        res = build_result(src, rep, crep, a.case_id, a.project)
        wjson(a.out, res)
        print("result: written -> %s (status=%s)" % (a.out, res["status"]))
        return 0
    d = load(a.check)
    errs, warns = [], []
    for k in REQUIRED_TOP:
        if k not in d:
            errs.append("缺字段 %s" % k)
    if d.get("status") not in ("ok", "complete", "partial", "issues", "failed",
                               "input_missing", "unavailable", "tool_missing", "in_progress"):
        errs.append("status 非法: %s" % d.get("status"))
    if d.get("status") in ("ok", "complete") and not (d.get("outputs") or {}):
        errs.append("status=%s 但 outputs 为空" % d["status"])
    if d.get("status") == "partial":
        lim = d.get("limits") or d.get("uncertainty") or []
        if not lim:
            errs.append("partial 必须写明 limits/uncertainty")
    oc = d.get("output_contract_fields") or {}
    if isinstance(oc, dict):
        for k, v in oc.items():
            if v is None:
                warns.append("output_contract 字段 %s 为 null（须填写或在 uncertainty 说明）" % k)
    outp = d.get("outputs") or {}
    if isinstance(outp, dict):
        tex_art = [v for v in outp.values() if isinstance(v, str) and v.endswith(".tex")]
        if not tex_art:
            errs.append("outputs 未交付可编辑 .tex 成果（题面『交得可用』）")
        root = a.project_root or os.path.dirname(os.path.abspath(a.check or "."))
        for v in tex_art:
            if v.startswith("/") or v.startswith("${"):
                continue
            if not os.path.exists(os.path.join(root, v)):
                errs.append("outputs.%s 指向不存在的文件: %s" % (
                    next((k for k, x in outp.items() if x == v), "?"), v))
    if d.get("compile_status") == "ok":
        if not d.get("build_env") or not d.get("pdf_sha256"):
            errs.append("compile_status=ok 必须附 build_env 与 pdf_sha256（可核验性）")
    if not d.get("sources"):
        warns.append("sources 为空：无法逐条回溯")
    for c in d.get("change_records", []) or []:
        if not c.get("file") or not c.get("reason"):
            errs.append("change_records 条目缺 file/reason: %s" % str(c)[:60])
    for u in d.get("uncertainty", []) or []:
        if isinstance(u, str) and len(u.strip()) < 4:
            errs.append("uncertainty 条目过短，未说明缺口")
    if "gain" in d:
        g = d["gain"]
        if isinstance(g, dict) and g.get("same_input") is not None:
            ok = all(g.get(k) is True for k in ("same_input", "same_permission", "same_budget"))
            if not ok:
                errs.append("gain 对照条件不齐")
    out = {"tool": "latex_tool.result", "ok": not errs, "errors": errs, "warnings": warns,
           "case_id": d.get("case_id"), "status": d.get("status")}
    wjson(a.out, out)
    print("result-check: ok=%s errors=%d warnings=%d" % (len(errs) == 0, len(errs), len(warns)))
    for e in errs[:8]:
        print("  [err] " + e)
    return 0 if out["ok"] else 1


def build_result(src, rep, crep, case_id, project):
    res = dict(src or {})
    res["case_id"] = case_id or res.get("case_id") or "UNKNOWN"
    res.setdefault("status", "partial")
    res.setdefault("outputs", {})
    res.setdefault("sources", [])
    res.setdefault("uncertainty", [])
    res.setdefault("change_records", [])
    if rep:
        res["lint_fail"] = rep["counts"]["fail"]
        res["lint_warn"] = rep["counts"]["warn"]
        res["compile_status"] = rep.get("compile_status")
        res["rounds_used"] = rep.get("rounds_used")
        res["pdf"] = rep.get("pdf")
        res["pdf_sha256"] = rep.get("pdf_sha256")
        res["pdf_pages"] = rep.get("pdf_pages")
        res["open_root_causes"] = rep.get("root_cause_order", [])[:20]
        if rep["counts"]["fail"] == 0 and rep.get("compile_status") == "ok":
            res["status"] = "ok"
        elif rep.get("compile_status") in ("failed", "tool_missing"):
            res["status"] = "partial" if res.get("outputs") else "failed"
    if crep:
        res["build_env"] = {"engine": crep.get("engine"), "engine_version": crep.get("engine_version"),
                            "rounds_used": crep.get("rounds_used"), "converged": crep.get("converged"),
                            "commands": [r.get("cmd") for r in crep.get("rounds", []) if r.get("cmd")]}
        res.setdefault("pdf_sha256", crep.get("pdf_sha256"))
        for w in crep.get("root_causes", [])[:10]:
            res["uncertainty"].append("编译未解根因: %s %s:%s — %s" % (w["class"], w["file"], w["line"], w["root_cause"]))
    res["utc"] = now()
    return res


def main():
    ap = argparse.ArgumentParser(prog="latex_tool.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, proj=True):
        if proj:
            p.add_argument("--project", required=True)
        p.add_argument("--main", default=None)
        p.add_argument("--template", default=None)
        p.add_argument("--out", default=None)

    p = sub.add_parser("lint"); common(p); p.set_defaults(fn=cmd_lint)
    p = sub.add_parser("compile"); common(p)
    p.add_argument("--engine", default="pdflatex"); p.add_argument("--rounds", type=int, default=5)
    p.add_argument("--outdir", default=None); p.add_argument("--no-bib", action="store_true")
    p.add_argument("--timeout", type=int, default=180); p.add_argument("--taxonomy", default=None)
    p.add_argument("--show", type=int, default=8); p.set_defaults(fn=cmd_compile)
    p = sub.add_parser("classify")
    p.add_argument("--log", required=True); p.add_argument("--out", default=None)
    p.add_argument("--taxonomy", default=None); p.add_argument("--show", type=int, default=8)
    p.set_defaults(fn=cmd_classify)
    p = sub.add_parser("report"); common(p)
    p.add_argument("--compile-report", default=None); p.add_argument("--do-compile", action="store_true")
    p.add_argument("--engine", default="pdflatex"); p.add_argument("--rounds", type=int, default=5)
    p.add_argument("--outdir", default=None); p.set_defaults(fn=cmd_report)
    p = sub.add_parser("fixplan"); common(p)
    p.add_argument("--report", default=None); p.add_argument("--apply", action="store_true")
    p.set_defaults(fn=cmd_fixplan)
    p = sub.add_parser("env"); common(p)
    p.add_argument("--engine", default="pdflatex"); p.add_argument("--rounds", type=int, default=5)
    p.add_argument("--outdir", default=None); p.add_argument("--compile-report", default=None)
    p.add_argument("--log", default=None); p.set_defaults(fn=cmd_env)
    p = sub.add_parser("verify")
    p.add_argument("--env", required=True); p.add_argument("--project", default=None)
    p.add_argument("--pdf", default=None); p.add_argument("--out", default=None)
    p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("rebuild")
    p.add_argument("--env", required=True); p.add_argument("--project", default=None)
    p.add_argument("--outdir", default=None); p.add_argument("--out", default=None)
    p.add_argument("--timeout", type=int, default=180)
    p.add_argument("--source-date-epoch", default="1700000000",
                   help="固定 SOURCE_DATE_EPOCH 追求字节级复现（pdflatex>=1.40.18 / TeX Live 2017+ 支持）")
    p.set_defaults(fn=cmd_rebuild)
    p = sub.add_parser("diff")
    p.add_argument("--before", required=True); p.add_argument("--after", required=True)
    p.add_argument("--out", default=None); p.set_defaults(fn=cmd_diff)
    p = sub.add_parser("gain")
    p.add_argument("--baseline", default=None); p.add_argument("--skill", default=None)
    p.add_argument("--check", default=None); p.add_argument("--out", default=None)
    p.set_defaults(fn=cmd_gain)
    p = sub.add_parser("result")
    p.add_argument("--check", default=None); p.add_argument("--out", default=None)
    p.add_argument("--project-root", default=None)
    p.add_argument("--build", action="store_true"); p.add_argument("--case-id", default=None)
    p.add_argument("--project", default=None); p.add_argument("--report", default=None)
    p.add_argument("--compile-report", default=None); p.add_argument("--check-result", default=None)
    p.set_defaults(fn=cmd_result)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
