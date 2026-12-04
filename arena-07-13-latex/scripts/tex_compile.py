#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tex_compile.py — 编译编排与日志解析（纯标准库；引擎存在才执行真实编译）。

- run_compile: 固定 -interaction=nonstopmode -file-line-error，多轮编译（含 bibtex/biber），
  每轮解析日志；收敛判定（undefined refs/citations、Rerun 提示消失）；
- classify_log: 把 .log 解析成结构化错误：file:line、分类（依 error_taxonomy.json）、
  根因 vs 级联（root_causes 列表，不停在第一条错误）、修复建议；
- build_env / verify_env: 可复现构建清单（引擎版本、发行版、宏包版本、字体、命令、轮次、哈希）。
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import datetime

FILELINE_RE = re.compile(r"^(?P<file>(?:\.?\.?/|/)?[^\s:()]+\.(?:tex|sty|cls|clo|def|fd|bib|aux)):(?P<line>\d+):\s*(?P<msg>.*)$")
BANG_RE = re.compile(r"^! (?P<msg>.*)$")
LINENO_RE = re.compile(r"^l\.(?P<line>\d+)\s*(?P<ctx>.*)$")
OVERFULL_RE = re.compile(r"^(Overfull|Underfull) \\hbox \((?P<pt>[0-9.]+)pt too (?:wide|high)\).*(?:at lines?|detected at line) (?P<l1>\d+)(?:--(?P<l2>\d+))?")
UNDEF_REF_RE = re.compile(r"LaTeX Warning: Reference `(?P<key>[^']+)' on page (?P<page>\S+) undefined on input line (?P<line>\d+)")
UNDEF_CITE_RE = re.compile(r"LaTeX Warning: Citation `(?P<key>[^']+)'.*undefined on input line (?P<line>\d+)")
MULTI_LABEL_RE = re.compile(r"LaTeX Warning: Label `(?P<key>[^']+)' multiply defined")
RERUN_RE = re.compile(r"(Rerun to get|There were undefined references|Label\(s\) may have changed|Rerun LaTeX|Please \(re\)run Biber)")
OUTPUT_PAGES_RE = re.compile(r"Output written on (?P<pdf>\S+?) \((?P<pages>\d+) pages?, (?P<bytes>\d+) bytes?\)")
PAGES_ONLY_RE = re.compile(r"Output written on \S+? \((\d+) pages?")
PKG_VER_RE = re.compile(r"^Package: (?P<name>\S+)\s+(?P<date>\d{4}/\d{2}/\d{2})?\s*(?P<ver>v?[\d.]+)?\s*(?P<rest>.*)$")
CLASS_VER_RE = re.compile(r"^Document Class: (?P<name>\S+)\s+(?P<date>\d{4}/\d{2}/\d{2})?\s*(?P<ver>v?[\d.]+)?\s*(?P<rest>.*)$")
ENGINE_RE = re.compile(r"^This is (?P<engine>[^,]+), Version (?P<ver>\S+) \((?P<distro>[^)]+)\)")


PDF_TRAILER_PATTERNS = [
    (re.compile(rb"/ID\s*\[\s*<[0-9A-Fa-f]+>\s*<[0-9A-Fa-f]+>\s*\]"), b"/ID []"),
    (re.compile(rb"/CreationDate\s*\([^)]*\)"), b"/CreationDate ()"),
    (re.compile(rb"/ModDate\s*\([^)]*\)"), b"/ModDate ()"),
    (re.compile(rb"/Producer\s*\([^)]*\)"), b"/Producer ()"),
]


def pdf_fingerprint(path):
    """去时间戳/会话 ID 后的 PDF 内容指纹：同一份产物在不同构建会话应得到同一指纹。"""
    data = open(path, "rb").read()
    for pat, rep in PDF_TRAILER_PATTERNS:
        data = pat.sub(rep, data)
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_project(project):
    files = []
    for root, dirs, fs in os.walk(project):
        dirs[:] = [d for d in dirs if d not in (".git", ".svn", "__pycache__")]
        for f in sorted(fs):
            if os.path.splitext(f)[1].lower() in (".tex", ".bib", ".sty", ".cls", ".bst", ".bbx", ".cbx",
                                                  ".png", ".jpg", ".jpeg", ".pdf", ".eps"):
                p = os.path.join(root, f)
                files.append((os.path.relpath(p, project), sha256_file(p)))
    files.sort()
    h = hashlib.sha256()
    for rel, s in files:
        h.update((rel + "=" + s + "\n").encode("utf-8"))
    return h.hexdigest(), [{"file": r, "sha256": s} for r, s in files]


def _open_paren_stack(lines):
    """粗略跟踪 (file ... ) 开闭，给 '! xxx' 型错误一个当前文件线索。"""
    stack = []
    cur = []
    tok_re = re.compile(r"(\(|\))|([^\s()]+)")
    for line in lines:
        for m in tok_re.finditer(line):
            t = m.group(0)
            if t == "(":
                pass
            elif t == ")":
                if stack:
                    stack.pop()
            else:
                if ("/" in t or re.search(r"\.(tex|sty|cls|clo|def|fd|bib)$", t)) and not t.startswith("**"):
                    prev = line[:m.start()].rstrip()
                    if prev.endswith("("):
                        stack.append(t.lstrip("("))
        cur.append(stack[-1] if stack else None)
    return cur


def load_taxonomy(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _class_of(msg, taxonomy):
    for entry in taxonomy["classes"]:
        for pat in entry["patterns"]:
            if re.search(pat, msg):
                return entry
    return None


def load_manifest(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def norm_file(f, project=None):
    if not f or f == "?":
        return f or "?"
    f = f.replace("\\", "/")
    if project:
        pj = os.path.abspath(project).replace("\\", "/").rstrip("/") + "/"
        if f.startswith(pj):
            return f[len(pj):]
    while f.startswith("./"):
        f = f[2:]
    if project:
        base = os.path.basename(os.path.abspath(project))
        pref = base + "/"
        if f.startswith(pref):
            f = f[len(pref):]
    return f


def classify_log(log_text, taxonomy_path, texdir=None, manifest_path=None):
    tax = load_taxonomy(taxonomy_path)
    cmap = (load_manifest(manifest_path) if manifest_path else {}).get("command_packages", {})
    lines = log_text.split("\n")
    curfile = _open_paren_stack(lines)
    errors = []
    seq = 0
    i = 0
    while i < len(lines):
        line = lines[i]
        m = FILELINE_RE.match(line)
        if m:
            msg = m.group("msg").strip()
            entry = _class_of(msg, tax)
            grp = None
            if entry:
                for pat in entry["patterns"]:
                    mm = re.search(pat, msg)
                    if mm and mm.groups():
                        grp = mm.group(1)
                        break
            ctx = ""
            if entry and entry["class"] == "undefined_control_sequence":
                j = i + 1
                while j < len(lines) and j < i + 8:
                    lm = LINENO_RE.match(lines[j])
                    if lm:
                        ctx = lm.group("ctx").strip()
                        break
                    if lines[j].strip() == "":
                        j += 1
                        continue
                    j += 1
                cm = re.match(r"\\([A-Za-z@]+)", ctx or "")
                if cm and not grp:
                    grp = "\\" + cm.group(1)
            errors.append({
                "seq": seq, "file": m.group("file"), "line": int(m.group("line")),
                "class": entry["class"] if entry else "other_error",
                "level": entry["level"] if entry else "error",
                "message": msg,
                "root_cause": (entry["root_cause"] % tuple([grp] * entry["root_cause"].count("%s")) if grp and "%s" in entry.get("root_cause", "") else entry["root_cause"]) if entry else msg[:80],
                "fix": (entry["fix"] % tuple([grp] * entry["fix"].count("%s")) if grp and "%s" in entry.get("fix", "") else entry["fix"]) if entry else "查对应行上下文",
                "detail": grp,
                "command": (grp[1:] if isinstance(grp, str) and grp.startswith("\\") else None),
                "suggested_package": cmap.get(grp) if grp else None,
                "round_source": "file-line-error",
                "cascade": False,
            })
            seq += 1
            i += 1
            continue
        m = BANG_RE.match(line)
        if m:
            msg = m.group(1).strip()
            lineno, ctx = None, ""
            j = i + 1
            while j < len(lines) and j < i + 8:
                lm = LINENO_RE.match(lines[j])
                if lm:
                    lineno = int(lm.group("line"))
                    ctx = lm.group("ctx").strip()
                    break
                if lines[j].strip() == "":
                    break
                j += 1
            entry = _class_of(msg, tax)
            grp = None
            if entry:
                for pat in entry["patterns"]:
                    mm = re.search(pat, msg)
                    if mm and mm.groups():
                        grp = mm.group(1)
                        break
            cmd = None
            if entry and entry["class"] == "undefined_control_sequence":
                cm = re.match(r"\\([A-Za-z@]+)", ctx or "")
                if cm:
                    cmd = cm.group(1)
                    grp = "\\" + cmd
            errors.append({
                "seq": seq, "file": (curfile[i] or "?"), "line": lineno,
                "class": entry["class"] if entry else "other_error",
                "level": entry["level"] if entry else "error",
                "message": msg + ((" | " + ctx) if ctx else ""),
                "root_cause": (entry["root_cause"] % tuple([grp] * entry["root_cause"].count("%s")) if grp and "%s" in entry.get("root_cause", "") else entry["root_cause"]) if entry else msg[:80],
                "fix": (entry["fix"] % tuple([grp] * entry["fix"].count("%s")) if grp and "%s" in entry.get("fix", "") else entry["fix"]) if entry else "查对应行上下文",
                "detail": grp,
                "command": cmd,
                "suggested_package": cmap.get("\\" + cmd) if cmd else None,
                "round_source": "bang-error",
                "cascade": False,
            })
            seq += 1
            i += 1
            continue
        i += 1

    warnings = {"undefined_references": [], "undefined_citations": [], "multiply_defined_labels": [],
                "overfull_hbox": [], "underfull_hbox": [], "rerun_requested": False}
    for line in lines:
        m = UNDEF_REF_RE.search(line)
        if m:
            warnings["undefined_references"].append({"key": m.group("key"), "page": m.group("page"),
                                                     "line": int(m.group("line"))})
        m = UNDEF_CITE_RE.search(line)
        if m:
            warnings["undefined_citations"].append({"key": m.group("key"), "line": int(m.group("line"))})
        m = MULTI_LABEL_RE.search(line)
        if m:
            warnings["multiply_defined_labels"].append({"key": m.group("key")})
        m = OVERFULL_RE.search(line)
        if m:
            warnings["overfull_hbox" if m.group(1) == "Overfull" else "underfull_hbox"].append(
                {"pt": float(m.group("pt")), "line": int(m.group("l1")),
                 "end_line": int(m.group("l2") or m.group("l1"))})
        if RERUN_RE.search(line):
            warnings["rerun_requested"] = True

    # 级联判定：同文件内，落在前序「级联源」错误后 window 行内的次要错误 → 视为级联后果
    causes = set(tax.get("cascade_causes", []))
    window = int(tax.get("cascade_window_lines", 6))
    anchors = {}
    fatal_open = {}
    for e in sorted(errors, key=lambda x: x["seq"]):
        f, ln = e["file"], e["line"]
        if ln is None:
            if e["class"] in causes:
                fatal_open[f] = True
            elif fatal_open.get(f):
                e["cascade"] = True
            continue
        a = anchors.get(f)
        if a is not None and 0 <= ln - a <= window and e["class"] not in causes:
            e["cascade"] = True
            continue
        if e["class"] in causes or a is None or ln > a:
            anchors[f] = ln
    last_file = None
    for e in sorted(errors, key=lambda x: x["seq"]):
        if e["file"] in (None, "?", ""):
            e["file"] = last_file or e["file"]
        else:
            last_file = e["file"]
    for e in errors:
        e["file"] = norm_file(e["file"], texdir)
    # 缺文件/缺宏包类错误：日志无行号时，回源码定位 \usepackage{pkg} / \documentclass{cls} 行
    if texdir:
        src_cache = {}

        def locate(dep, prefer):
            if dep in src_cache:
                return src_cache[dep]
            hit = None
            for root, dirs, fs in os.walk(texdir):
                dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
                for fn in sorted(fs):
                    if not fn.endswith(".tex"):
                        continue
                    fp = os.path.join(root, fn)
                    try:
                        text = open(fp, encoding="utf-8", errors="replace").read()
                    except Exception:
                        continue
                    stem = fn[:-4]
                    pat = r"\\(?:usepackage|RequirePackage)(?:\[[^\]]*\])?\{[^}]*\b%s\b[^}]*\}" % re.escape(dep)
                    if re.search(pat, text) or (prefer == "cls" and re.search(
                            r"\\documentclass(?:\[[^\]]*\])?\s*\{[^}]*\b%s\b" % re.escape(dep), text)) \
                            or (prefer == "sty" and dep.lower() in ("latex", "article", "report", "book")):
                        ln = text.count("\n", 0, max(0, re.search(pat, text).start())) + 1 if re.search(pat, text) else 1
                        hit = (os.path.relpath(fp, texdir), ln)
                        break
                if hit:
                    break
            if not hit:  # 兜底：文件不存在错误按主文件首行报
                for cand in ("main.tex",):
                    if os.path.exists(os.path.join(texdir, cand)):
                        hit = (cand, 1)
            src_cache[dep] = hit
            return hit

        for e in errors:
            if e["line"] is None and e["class"] in ("missing_package", "missing_class", "missing_file"):
                dep = e.get("detail") or ""
                prefer = "sty" if e["class"] == "missing_package" else "cls"
                stem = re.sub(r"\.(sty|cls|tex)$", "", dep)
                got = locate(stem, prefer)
                if got:
                    e["file"], e["line"] = got[0], got[1]
                else:
                    e["file"] = e["file"] if e["file"] != "?" else "main.tex"
    # 级联补充：同文件同窗口内、同一 suggested_package 的多个未定义命令 → 只留首个为根因
    anchors = {}
    fatal_open = {}
    for e in sorted(errors, key=lambda x: x["seq"]):
        f, ln = e["file"], e["line"]
        if ln is None:
            if e["class"] in causes:
                fatal_open[f] = True
            elif fatal_open.get(f):
                e["cascade"] = True
            continue
        sig = e.get("suggested_package") or e["class"]
        prev = anchors.get((f, sig))
        if prev is not None and 0 <= ln - prev <= window * 2:
            e["cascade"] = True
            continue
        anchors[(f, sig)] = ln
    # cascade_only：停止信号/未知错误，仅在其前面没有同文件真实根因时才作为根因
    cascade_only = set(tax.get("cascade_only_classes", []))
    first_cause = {}
    for e in sorted(errors, key=lambda x: x["seq"]):
        if e["class"] not in cascade_only and not e["cascade"]:
            first_cause.setdefault(e["file"], e["seq"])
    for e in errors:
        if e["class"] in cascade_only and e["file"] in first_cause \
                and e["seq"] > first_cause[e["file"]]:
            e["cascade"] = True
    seen = set()
    root_causes = []
    for e in errors:
        if e["cascade"]:
            continue
        k = (e["class"], e["file"], e["line"])
        if k in seen:
            continue
        seen.add(k)
        rc = {"class": e["class"], "file": e["file"], "line": e["line"],
              "root_cause": e["root_cause"], "fix": e["fix"], "level": e["level"]}
        if e.get("command"):
            rc["command"] = e["command"]
        if e.get("suggested_package"):
            rc["suggested_package"] = e["suggested_package"]
            rc["fix"] = "补 \\usepackage{%s} 后重编译（日志级 Undefined control sequence 直接映射到宏包）" % e["suggested_package"]
        root_causes.append(rc)
    return {"errors": errors, "root_causes": root_causes,
            "cascade_suppressed": sum(1 for e in errors if e["cascade"]),
            "warnings": warnings,
            "fatal": any(e["level"] == "fatal" for e in errors),
            "error_count": sum(1 for e in errors if e["level"] in ("error", "fatal"))}


def find_engine(candidates):
    for c in candidates:
        p = shutil.which(c)
        if p:
            return c, p
    return None, None


def engine_version(engine_path):
    try:
        out = subprocess.run([engine_path, "--version"], capture_output=True, text=True, timeout=20)
        first = (out.stdout or out.stderr).split("\n")[0].strip()
        return first or None
    except Exception:
        return None


def detect_bib_tool(project, main_stem, tex_texts):
    joined = "\n".join(tex_texts)
    if re.search(r"\\printbibliography|\\addbibresource", joined):
        return "biber" if shutil.which("biber") else None
    if re.search(r"\\bibliography\s*\{", joined):
        if os.path.exists(os.path.join(project, main_stem + ".aux")):
            try:
                aux = open(os.path.join(project, main_stem + ".aux"), encoding="utf-8", errors="replace").read()
                if "\\bibdata" in aux or "\\bibstyle" in aux:
                    return "bibtex" if shutil.which("bibtex") else None
            except Exception:
                pass
        return "bibtex" if shutil.which("bibtex") else None
    return None


def run_compile(project, main, engine="pdflatex", rounds=5, outdir=None, workdir=None,
                bibtex=True, timeout=180, taxonomy_path=None, source_date_epoch="1700000000"):
    project = os.path.abspath(project)
    if not main:
        cands = [f for f in sorted(os.listdir(project)) if f.endswith(".tex")]
        pick = None
        for f in cands:
            try:
                if "\\documentclass" in open(os.path.join(project, f), encoding="utf-8", errors="replace").read():
                    pick = f
                    break
            except Exception:
                pass
        main = pick or (cands[0] if cands else "main.tex")
    main_path = main if os.path.isabs(main) else os.path.join(project, main)
    main_rel = os.path.relpath(main_path, project)
    main_stem = os.path.splitext(os.path.basename(main_path))[0]
    build_dir = os.path.abspath(outdir) if outdir else project
    os.makedirs(build_dir, exist_ok=True)
    report = {"status": "failed", "project": project, "main": main_rel, "engine": engine,
              "source_date_epoch": source_date_epoch,
              "build_dir": build_dir, "rounds": [], "rounds_used": 0, "converged": False,
              "pdf": None, "pdf_sha256": None, "pdf_pages": None, "errors": [],
              "root_causes": [], "cascade_suppressed": 0, "warnings": {},
              "engine_version": None, "tool_missing": None,
              "utc": datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S') + "Z"}
    name, path = find_engine([engine, "pdflatex", "xelatex", "lualatex"])
    if not path:
        report["tool_missing"] = engine
        report["status"] = "tool_missing"
        return report, 3
    report["engine"] = name
    report["engine_version"] = engine_version(path)
    tex_texts = []
    for root, dirs, fs in os.walk(project):
        dirs[:] = [d for d in dirs if d not in (".git", ".svn", "__pycache__")]
        for f in sorted(fs):
            if f.endswith(".tex"):
                try:
                    tex_texts.append(open(os.path.join(root, f), encoding="utf-8", errors="replace").read())
                except Exception:
                    pass
    log_paths = []
    bib_ran = False
    last_errors, last_roots, last_warn, last_casc = [], [], {}, 0
    converged = False
    rounds_used = 0
    for r in range(1, max(1, rounds) + 1):
        cmd = [path, "-interaction=nonstopmode", "-file-line-error", "-synctex=0",
               "-output-directory", build_dir, main_rel]
        t0 = time.time()
        env = dict(os.environ)
        if source_date_epoch:
            env["SOURCE_DATE_EPOCH"] = source_date_epoch
        try:
            proc = subprocess.run(cmd, cwd=project, env=env, capture_output=True, text=True, timeout=timeout)
            rc, out = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
        except subprocess.TimeoutExpired:
            rc, out = 124, "TIMEOUT"
        except Exception as e:
            rc, out = 125, "EXC:%s" % e
        dur = round(time.time() - t0, 3)
        log_path = os.path.join(build_dir, main_stem + ".log")
        log_text = ""
        if os.path.exists(log_path):
            try:
                log_text = open(log_path, encoding="utf-8", errors="replace").read()
            except Exception:
                log_text = ""
        if not log_text:
            log_text = out
        kept = os.path.join(build_dir, "compile_round%d.log" % r)
        try:
            with open(kept, "w", encoding="utf-8") as fh:
                fh.write(log_text)
            log_paths.append(kept)
        except Exception:
            pass
        parsed = classify_log(log_text, taxonomy_path, texdir=project,
                              manifest_path=os.path.join(os.path.dirname(os.path.abspath(taxonomy_path)),
                                                         "template_manifest.json")) if taxonomy_path else \
            {"errors": [], "root_causes": [], "warnings": {"rerun_requested": False,
             "undefined_references": [], "undefined_citations": [], "overfull_hbox": [],
             "underfull_hbox": [], "multiply_defined_labels": []}, "cascade_suppressed": 0}
        rounds_used = r
        report["rounds"].append({"round": r, "cmd": " ".join(cmd), "returncode": rc,
                                 "seconds": dur, "log": os.path.relpath(kept, project) if os.path.exists(kept) else None,
                                 "errors": parsed["error_count"] if "error_count" in parsed else len(parsed["errors"]),
                                 "rerun_requested": parsed["warnings"].get("rerun_requested", False)})
        last_errors, last_roots, last_warn, last_casc = parsed["errors"], parsed["root_causes"], parsed["warnings"], parsed["cascade_suppressed"]
        if bibtex and not bib_ran:
            tool = detect_bib_tool(project, main_stem, tex_texts)
            if tool:
                bpath = shutil.which(tool)
                if bpath:
                    bcwd = build_dir if os.path.exists(os.path.join(build_dir, main_stem + ".aux")) else project
                    benv = dict(os.environ)
                    for var in ("BIBINPUTS", "BSTINPUTS", "TEXINPUTS"):
                        benv[var] = project + os.pathsep + benv.get(var, "") + os.pathsep
                    bproc = subprocess.run([bpath, main_stem], cwd=bcwd, env=benv,
                                           capture_output=True, text=True, timeout=timeout)
                    blog = os.path.join(build_dir, main_stem + (".blg" if tool == "bibtex" else ".bcf"))
                    report["rounds"].append({"round": r, "cmd": "%s %s" % (tool, main_stem),
                                             "returncode": bproc.returncode,
                                             "seconds": None, "log": os.path.relpath(blog, project) if os.path.exists(blog) else None,
                                             "bib_tool": tool})
                    bib_ran = True
                    continue
        need_more = parsed["warnings"].get("rerun_requested") or \
            bool(parsed["warnings"].get("undefined_references")) or \
            bool(parsed["warnings"].get("undefined_citations"))
        if rc == 0 and not need_more and parsed["error_count"] == 0:
            converged = True
            break
        if rc not in (0, 1) and r >= 2:
            break
    pdf_path = os.path.join(build_dir, main_stem + ".pdf")
    if os.path.exists(pdf_path):
        report["pdf"] = pdf_path
        report["pdf_sha256"] = sha256_file(pdf_path)
        try:
            for lp in reversed(log_paths):
                if not lp.endswith(".log"):
                    continue
                flat = "".join(open(lp, encoding="utf-8", errors="replace").read().splitlines())
                m = OUTPUT_PAGES_RE.search(flat) or PAGES_ONLY_RE.search(flat)
                if m:
                    report["pdf_pages"] = int(m.group("pages") if m.re is OUTPUT_PAGES_RE else m.group(1))
                    break
        except Exception:
            pass
    report["rounds_used"] = rounds_used
    report["converged"] = converged
    report["errors"] = last_errors
    report["root_causes"] = last_roots
    report["cascade_suppressed"] = last_casc
    report["warnings"] = last_warn
    n_err = sum(1 for e in last_errors if e["level"] in ("error", "fatal"))
    unresolved = bool(last_warn.get("undefined_references")) or bool(last_warn.get("undefined_citations"))
    if report["pdf"] and n_err == 0 and not unresolved and converged:
        report["status"] = "ok"
        code = 0
    elif report["pdf"]:
        report["status"] = "issues"
        code = 2
    else:
        report["status"] = "failed"
        code = 1
    return report, code


def parse_env_from_log(log_text, project=None):
    env = {"engine_line": None, "engine": None, "engine_version": None, "tex_distribution": None,
           "document_class": None, "packages": {}, "fonts": [], "pdf_pages": None}
    lines = log_text.split("\n")
    for line in lines:
        if env["engine_line"] is None:
            m = ENGINE_RE.match(line.strip())
            if m:
                env["engine_line"] = line.strip()
                env["engine"] = m.group("engine")
                env["engine_version"] = m.group("ver")
                env["tex_distribution"] = m.group("distro")
        m = CLASS_VER_RE.match(line.strip())
        if m and env["document_class"] is None:
            env["document_class"] = {"name": m.group("name"), "date": m.group("date"),
                                     "version": m.group("ver"), "info": m.group("rest").strip()}
        m = PKG_VER_RE.match(line.strip())
        if m and m.group("name") not in env["packages"]:
            env["packages"][m.group("name")] = {"date": m.group("date"), "version": m.group("ver"),
                                                "info": m.group("rest").strip()}
        m = OUTPUT_PAGES_RE.search(line)
        if m:
            env["pdf_pages"] = int(m.group("pages"))
    if env["pdf_pages"] is None:
        flat = "".join(log_text.splitlines())
        m = PAGES_ONLY_RE.search(flat)
        if m:
            env["pdf_pages"] = int(m.group(1))
    tfms = sorted({os.path.basename(t) for t in re.findall(r"\(([^\s()]+\.tfm)", log_text)})
    env["fonts"] = tfms[:200]
    return env


def build_env_manifest(project, main, compile_report, log_path=None, pdf_path=None, out=None):
    log_text = ""
    lp = log_path
    if lp is None and compile_report.get("rounds"):
        last = compile_report["rounds"][-1].get("log")
        if last:
            lp = os.path.join(project, last)
    if lp and os.path.exists(lp):
        log_text = open(lp, encoding="utf-8", errors="replace").read()
    env = parse_env_from_log(log_text, project) if log_text else parse_env_from_log("")
    src_hash, files = sha256_project(project)
    man = {"schema": "latex-build-env/1", "utc": datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S') + "Z",
           "project": os.path.abspath(project), "main": main,
           "engine": compile_report.get("engine"), "engine_version": compile_report.get("engine_version"),
           "tex_distribution": env["tex_distribution"],
           "document_class": env["document_class"],
           "packages": env["packages"], "fonts_tfm": env["fonts"],
           "commands": [r["cmd"] for r in compile_report.get("rounds", []) if r.get("cmd")],
           "rounds_used": compile_report.get("rounds_used"),
           "converged": compile_report.get("converged"),
           "source_tree_sha256": src_hash, "source_files": files,
           "pdf": pdf_path or compile_report.get("pdf"),
           "pdf_sha256": compile_report.get("pdf_sha256"),
           "pdf_pages": compile_report.get("pdf_pages") or env["pdf_pages"]}
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(man, fh, ensure_ascii=False, indent=2)
    return man


def verify_env(env_path, project=None, pdf=None):
    problems = []
    with open(env_path, "r", encoding="utf-8") as fh:
        man = json.load(fh)
    for k in ("engine", "engine_version", "commands", "rounds_used", "source_tree_sha256", "pdf_sha256"):
        if not man.get(k):
            problems.append({"field": k, "problem": "缺失或为空"})
    if not man.get("packages"):
        problems.append({"field": "packages", "problem": "宏包版本清单为空"})
    if pdf and man.get("pdf_sha256"):
        if not os.path.exists(pdf):
            problems.append({"field": "pdf", "problem": "PDF 不存在: %s" % pdf})
        elif sha256_file(pdf) != man["pdf_sha256"]:
            problems.append({"field": "pdf", "problem": "sha256 与清单不一致（字节级复现失败；"
                                                        "pdflatex 默认写入时间戳，需固定 SOURCE_DATE_EPOCH 或以 aux 指纹为准）"})
    if project:
        cur_hash, _ = sha256_project(project)
        if cur_hash != man.get("source_tree_sha256"):
            problems.append({"field": "source_tree_sha256", "problem": "源码树哈希与清单不一致（构建后源码被改动）"})
    return {"ok": not problems, "problems": problems,
            "engine": man.get("engine"), "engine_version": man.get("engine_version"),
            "tex_distribution": man.get("tex_distribution"),
            "rounds_used": man.get("rounds_used"), "converged": man.get("converged"),
            "n_packages": len(man.get("packages") or {})}
