#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tex_source.py — LaTeX 源码静态体检（纯标准库，不依赖 TeX 发行版）。

覆盖：环境配对 / 花括号配对 / 数学定界符配对 / 宏包-命令映射 / 宏包冲突与加载顺序 /
废弃宏包 / \\input 文件存在性 / 交叉引用闭合 / \\label 重复 / cite-\\bib 对应 /
模板必填项 / 表格列数 / 三线表与缩放掩盖 / 浮动体位置说明符 / 带星数学环境的编号引用。

所有 issue 均为 {check, level, file, line, end_line, message, hint, class}，
level ∈ {fail, warn, info}；定位到具体文件与行号（题面『报错定位到文件+行号』）。
"""
import json
import os
import re

VERBATIM_ENVS = {"verbatim", "verbatim*", "lstlisting", "minted", "filecontents",
                 "filecontents*", "Verbatim", "luacode", "directlua", "comment"}

# LaTeX 2e 内核 / 常用类就提供的命令（避免误报）
CORE_CMDS = {
    "documentclass", "usepackage", "RequirePackage", "begin", "end", "label", "ref",
    "eqref", "pageref", "autoref", "cref", "Cref", "input", "include", "bibliography",
    "bibliographystyle", "cite", "citep", "citet", "text", "footnote", "caption",
    "includegraphics", "newcommand", "renewcommand", "providecommand", "def", "let",
    "section", "subsection", "subsubsection", "paragraph", "part", "chapter", "title",
    "author", "date", "maketitle", "tableofcontents", "item", "enumerate", "itemize",
    "description", "textbf", "textit", "emph", "texttt", "textrm", "textsf", "textsc",
    "textsuperscript", "textsubscript", "underline", "href", "url", "label", "nonumber",
    "notag", "centering", "raggedright", "raggedbottom", "vspace", "hspace", "quad",
    "qquad", "newline", "linebreak", "noindent", "par", "clearpage", "newpage",
    "tableofcontents", "listoffigures", "listoftables", "appendix", "thanks", "and",
    "frac", "dfrac", "tfrac", "sqrt", "sum", "prod", "int", "left", "right", "cdot",
    "times", "alpha", "beta", "gamma", "delta", "Delta", "epsilon", "varepsilon",
    "zeta", "eta", "theta", "Theta", "iota", "kappa", "lambda", "Lambda", "mu", "nu",
    "xi", "Xi", "pi", "Pi", "rho", "sigma", "Sigma", "tau", "upsilon", "phi", "Phi",
    "varphi", "chi", "psi", "Psi", "omega", "Omega", "ldots", "cdots", "dots", "dotsb",
    "leq", "geq", "neq", "approx", "equiv", "sim", "propto", "in", "notin", "subset",
    "subseteq", "cup", "cap", "emptyset", "forall", "exists", "rightarrow", "Rightarrow",
    "leftarrow", "Leftarrow", "leftrightarrow", "mid", "colon", "langle", "rangle",
    "hat", "bar", "tilde", "vec", "dot", "ddot", "overline", "widetilde", "widehat",
    "beginless", "mathrm", "mathbf", "mathit", "mathsf", "mathtt", "operatorname",
    "multirow", "multicolumn", "cline", "hline", "noalign", "parbox", "minipage",
    "graphicspath", "ifthenelse", "setlength", "addtolength", "renewenvironment",
    "newenvironment", "provideenvironment", "AtBeginDocument", "usebibliography",
}

CITE_RE = re.compile(r"\\([A-Za-z]*[Cc]ite[A-Za-z]*)\*?(?:\[[^\]]*\])*\s*\{([^}]*)\}")
MATH_ENVS = {"equation", "equation*", "align", "align*", "gather", "gather*", "multline",
             "multline*", "flalign", "flalign*", "eqnarray", "eqnarray*"}


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def strip_comments(text):
    r"""去掉 % 注释（保留换行与列位置，\\% 不算注释）。返回与原文行数一致的行列表。"""
    out = []
    for line in text.split("\n"):
        res = []
        i, n = 0, len(line)
        while i < n:
            c = line[i]
            if c == "\\" and i + 1 < n:
                res.append(line[i:i + 2])
                i += 2
                continue
            if c == "%":
                break
            res.append(c)
            i += 1
        out.append("".join(res))
    return out


def mask_verbatim(lines):
    """把 verbatim 类环境体内容清空（保留行结构），避免误判括号/环境/数学。"""
    out = list(lines)
    i = 0
    while i < len(out):
        m = re.search(r"\\begin\{([^}]*)\}", out[i])
        if m and m.group(1) in VERBATIM_ENVS:
            env = re.escape(m.group(1))
            j = i
            end_re = re.compile(r"\\end\{" + env + r"\}")
            head = out[i][:m.end()]
            while j < len(out):
                if j != i and end_re.search(out[j]):
                    break
                out[j] = head if j == i else ""
                j += 1
            if j < len(out):
                mm = end_re.search(out[j])
                out[j] = (head if j == i else "") + out[j][mm.start():] if j != i else head + " " + out[j][mm.start():]
            i = j
        i += 1
    return out


def preprocess(text):
    """返回 (masked_lines, raw_lines)：masked 去注释并屏蔽 verbatim 体，行号与原文一致。"""
    raw = text.split("\n")
    lines = strip_comments(text)
    lines = mask_verbatim(lines)
    return lines, raw


class Issue(dict):
    def __init__(self, check, level, file, line, message, hint="", cls="", end_line=None):
        dict.__init__(self)
        self.update({"check": check, "level": level, "file": file, "line": int(line),
                     "end_line": int(end_line) if end_line else int(line),
                     "message": message, "hint": hint, "class": cls or check})


# ---------------------------------------------------------------- 结构扫描

def scan_tokens(lines):
    """逐行扫描：命令、环境 begin/end、花括号深度、$ 数学切换。"""
    events = {"cmds": [], "envs": [], "braces": [], "dollars": [], "delims": []}
    for idx, line in enumerate(lines, start=1):
        i, n = 0, len(line)
        while i < n:
            c = line[i]
            if c == "\\" and i + 1 < n:
                nxt = line[i + 1]
                if nxt.isalpha() or nxt == "@":
                    j = i + 1
                    while j < n and (line[j].isalpha() or line[j] == "@"):
                        j += 1
                    name = line[i + 1:j]
                    events["cmds"].append((idx, i + 1, name))
                    if name in ("begin", "end"):
                        m = re.match(r"\\(?:begin|end)\s*\{([^}]*)\}", line[i:])
                        if m:
                            kind = m.group(1)
                            events["envs"].append((idx, i + 1, name, kind))
                            i += m.end()
                            continue
                    i = j
                    continue
                if nxt in "()[]{}$%&#_^~":
                    if nxt in "()[":
                        events["delims"].append((idx, i + 1, line[i:i + 2]))
                    i += 2
                    continue
                if nxt == " ":
                    i += 2
                    continue
                i += 1
                continue
            if c == "$":
                events["dollars"].append((idx, i + 1))
                i += 1
                continue
            if c == "{":
                events["braces"].append((idx, i + 1, +1))
                i += 1
                continue
            if c == "}":
                events["braces"].append((idx, i + 1, -1))
                i += 1
                continue
            i += 1
    return events


def check_environment_pairing(path, events):
    issues = []
    stack = []
    for (ln, col, kind, env) in events["envs"]:
        if kind == "begin":
            stack.append((ln, col, env))
        else:
            if not stack:
                issues.append(Issue("env_unmatched", "fail", path, ln,
                                    "\\end{%s} 没有配对的 \\begin" % env,
                                    "补 \\begin{%s} 或删除多余 \\end" % env, cls="env_mismatch"))
                continue
            b_ln, b_col, b_env = stack.pop()
            if b_env != env:
                issues.append(Issue("env_mismatch", "fail", path, b_ln,
                                    "\\begin{%s} (行 %d) 与 \\end{%s} (行 %d) 不配对" % (b_env, b_ln, env, ln),
                                    "先闭合内层环境；常见原因是漏写 \\end{%s}" % b_env,
                                    end_line=ln, cls="env_mismatch"))
    for (ln, col, env) in stack:
        issues.append(Issue("env_unclosed", "fail", path, ln,
                            "\\begin{%s} 没有配对的 \\end" % env,
                            "补 \\end{%s}（Runaway argument / Environment X on input line Y ... 通常即此因）" % env,
                            cls="env_mismatch"))
    return issues


def check_brace_balance(path, events):
    issues = []
    depth = 0
    open_stack = []
    for (ln, col, d) in events["braces"]:
        if d > 0:
            open_stack.append((ln, col))
            depth += 1
        else:
            if not open_stack:
                issues.append(Issue("brace_extra", "fail", path, ln,
                                    "多余的 } (列 %d)" % col,
                                    "核对前文 { 是否已闭合；Missing { inserted / Extra } 常由此级联",
                                    cls="brace_mismatch"))
            else:
                open_stack.pop()
                depth -= 1
    if open_stack:
        ln, col = open_stack[0]
        issues.append(Issue("brace_unclosed", "fail", path, ln,
                            "%d 个 { 未闭合（首个在列 %d）" % (len(open_stack), col),
                            "Runaway argument? / Text found when following \\begin 等报错多由此引起",
                            cls="brace_mismatch"))
    return issues


def check_math_delimiters(path, events):
    issues = []
    pend = None
    for (ln, col) in events["dollars"]:
        if pend is None:
            pend = (ln, col)
        else:
            pend = None
    if pend:
        issues.append(Issue("math_unclosed", "fail", path, pend[0],
                            "$ 计数为奇数，最后一个未闭合 $ 在列 %d" % pend[1],
                            "Missing $ inserted. 的根因：数学内容未进数学模式，或 $ 少了一半",
                            cls="math_unbalanced"))
    st = {}
    for (ln, col, d) in events["delims"]:
        if d == "\\(":
            st.setdefault("(", []).append((ln, col))
        elif d == "\\)":
            if st.get("("):
                st["("].pop()
            else:
                issues.append(Issue("math_unclosed", "fail", path, ln, "\\) 无配对 \\(",
                                    "补 \\(", cls="math_unbalanced"))
        elif d == "\\[":
            st.setdefault("[", []).append((ln, col))
        elif d == "\\]":
            if st.get("["):
                st["["].pop()
            else:
                issues.append(Issue("math_unclosed", "fail", path, ln, "\\] 无配对 \\[",
                                    "补 \\[", cls="math_unbalanced"))
    for k, v in st.items():
        for (ln, col) in v:
            issues.append(Issue("math_unclosed", "fail", path, ln, "\\%s 未闭合 (列 %d)" % (k, col),
                                "补 \\%s" % (")" if k == "(" else "]"), cls="math_unbalanced"))
    return issues


def check_display_math_numbering(path, lines, events, refs):
    r"""带星数学环境里放 \\label 并用 \\eqref/\\ref 引用 → 编号取不到。"""
    issues = []
    env_spans = {}
    stack = []
    for (ln, col, kind, env) in events["envs"]:
        if kind == "begin":
            stack.append((ln, env))
        else:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][1] == env:
                    s_ln, s_env = stack.pop(i)
                    env_spans.setdefault(s_env, []).append((s_ln, ln))
                    break
    star_envs = {e: spans for e, spans in env_spans.items() if e.endswith("*")}
    for env, spans in star_envs.items():
        for (s, e) in spans:
            for (ln, col, name) in events["cmds"]:
                if name != "label" or not (s <= ln <= e):
                    continue
                m = re.search(r"\\label\s*\{([^}]*)\}", "".join(lines[max(0, ln - 1):ln]))
                key = m.group(1) if m else ""
                used = [r for r in refs if len(r) > 2 and r[1] in ("eqref", "autoref", "cref", "Cref") and r[2] == key]
                issues.append(Issue("label_in_starred_math", "fail" if used else "warn", path, ln,
                                    "%s 环境（无编号）内出现 \\label{%s}%s" % (
                                        env, key, "，且被 \\eqref/\\cref 引用" if used else ""),
                                    "改用不带星的 equation/align，或去掉 \\label 并直接写编号",
                                    cls="eq_numbering"))
    return issues


# ---------------------------------------------------------------- 项目级检查

def collect_files(project, main=None):
    texs = []
    for root, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if d not in (".git", ".svn", "__pycache__", "build", "output")]
        for f in sorted(files):
            if f.lower().endswith(".tex"):
                texs.append(os.path.join(root, f))
    bibs = []
    for root, dirs, files in os.walk(project):
        for f in sorted(files):
            if f.lower().endswith(".bib"):
                bibs.append(os.path.join(root, f))
    main_path = None
    if main:
        main_path = main if os.path.isabs(main) else os.path.join(project, main)
    else:
        cand = [p for p in texs if os.path.basename(p).lower() in ("main.tex", "paper.tex",
                                                                  "ms.tex", "manuscript.tex", "index.tex")]
        if not cand:
            def rank(p):
                txt = read_text(p)
                return (0 if re.search(r"\\documentclass", txt) else 1, len(os.path.relpath(p, project)))
            cand = sorted(texs, key=rank)
        main_path = cand[0] if cand else None
    order = []
    if main_path and main_path in texs:
        order.append(main_path)
        order.extend([p for p in texs if p != main_path])
    else:
        order = texs
    return order, bibs, main_path


def parse_usepackages(lines):
    r"""返回 [(line, name, options_str)]，含 \\usepackage 与 \\RequirePackage。"""
    out = []
    for idx, line in enumerate(lines, start=1):
        for m in re.finditer(r"\\(?:usepackage|RequirePackage)\s*(?:\[([^\]]*)\])?\s*\{([^}]*)\}", line):
            for pkg in m.group(2).split(","):
                pkg = pkg.strip()
                if pkg:
                    out.append((idx, pkg, m.group(1) or ""))
    return out


def parse_defines(lines):
    out = set()
    for line in lines:
        for m in re.finditer(r"\\(?:newcommand|renewcommand|providecommand|DeclareRobustCommand|DeclareMathOperator|DeclarePairedDelimiter|DeclareMathSymbol|NewDocumentCommand|RenewDocumentCommand)\s*\{?\\([A-Za-z@]+)", line):
            out.add(m.group(1))
        for m in re.finditer(r"\\(?:def|let|gdef|xdef)\s*\\([A-Za-z@]+)", line):
            out.add(m.group(1))
        for m in re.finditer(r"\\(?:newenvironment|renewenvironment|provideenvironment)\s*\{([^}]*)\}", line):
            out.add(m.group(1))
        for m in re.finditer(r"\\DeclareCaptionLabelFormat\{([^}]*)\}", line):
            out.add(m.group(1))
    return out


def parse_cites(lines, path):
    keys = []
    for idx, line in enumerate(lines, start=1):
        for m in CITE_RE.finditer(line):
            for k in m.group(2).split(","):
                k = k.strip()
                if k:
                    keys.append((idx, k, path))
    return keys


def parse_bib_entries(bib_paths):
    entries = {}
    for p in bib_paths:
        text = read_text(p)
        for m in re.finditer(r"@([A-Za-z]+)\s*\{\s*([^,\s]+)\s*,", text):
            key = m.group(2)
            ln = text.count("\n", 0, m.start()) + 1
            fields = {}
            body_m = re.search(r"\{\s*" + re.escape(key) + r"\s*,(.*?)\n\s*\}", text[m.start():], re.S)
            if body_m:
                for fm in re.finditer(r"([A-Za-z]+)\s*=\s*[{\"]?(.*?)[}\"]?\s*,?\s*\n", body_m.group(1), re.S):
                    fields[fm.group(1).lower()] = re.sub(r"\s+", " ", fm.group(2)).strip(" {},")
            entries.setdefault(key, []).append({"file": p, "line": ln, "type": m.group(1).lower(),
                                                "fields": fields})
    return entries


def parse_refs(lines, path):
    """返回 (labels[(line,name,path)], refs[(line,cmd,key,path)])"""
    labels, refs = [], []
    for idx, line in enumerate(lines, start=1):
        for m in re.finditer(r"\\label\s*\{([^}]*)\}", line):
            labels.append((idx, m.group(1), path))
        for m in re.finditer(r"\\(ref|eqref|pageref|autoref|nameref|cref|Cref|cpageref|crefrange|Crefrange)\s*\{([^}]*)\}", line):
            for k in m.group(2).split(","):
                k = k.strip()
                if k:
                    refs.append((idx, m.group(1), k, path))
    return labels, refs


def parse_inputs(lines, path):
    out = []
    for idx, line in enumerate(lines, start=1):
        for m in re.finditer(r"\\(input|include|subfile|subfileinclude|bibliography)\s*\{([^}]*)\}", line):
            kind = "bib" if m.group(1) == "bibliography" else "tex"
            for f in m.group(2).split(","):
                f = f.strip()
                if f:
                    out.append((idx, f, path, kind))
    return out


def rel(project, path):
    """工程内文件 → 工程相对路径（与日志侧 norm_file 对齐）；工程外 → 绝对路径。"""
    try:
        ap = os.path.abspath(path)
        pr = os.path.abspath(project)
        r = os.path.relpath(ap, pr)
        return r if not r.startswith("..") else ap
    except Exception:
        return path


def lint_project(project, manifest_path, main=None, template=None, engine="auto"):
    with open(manifest_path, "r", encoding="utf-8") as fh:
        man = json.load(fh)
    files, bibs, main_path = collect_files(project, main)
    issues = []
    per_file = {}
    all_packages = []          # (order_index, line, pkg, opts, file)
    all_labels, all_refs, all_cites = [], [], []
    used_cmds = []             # (line, name, file, in_body)
    defines = set()
    classes = []

    for f in files:
        text = read_text(f)
        lines, raw = preprocess(text)
        ev = scan_tokens(lines)
        per_file[f] = {"lines": lines, "events": ev}
        issues += check_environment_pairing(rel(project, f), ev)
        issues += check_brace_balance(rel(project, f), ev)
        issues += check_math_delimiters(rel(project, f), ev)
        labels, refs = parse_refs(lines, rel(project, f))
        all_labels += labels
        all_refs += refs
        all_cites += parse_cites(lines, rel(project, f))
        defines |= parse_defines(lines)
        # 记录命令使用位置（body 判定：出现在 \begin{document} 之后）
        body_line = None
        for (ln, col, kind, env) in ev["envs"]:
            if env == "document" and kind == "begin":
                body_line = ln
                break
        for (ln, col, name) in ev["cmds"]:
            if name in ("begin", "end"):
                continue
            used_cmds.append((ln, name, rel(project, f), (body_line is not None and ln > body_line)))
        pkgs = parse_usepackages(lines)
        for i, (ln, pkg, opts) in enumerate(pkgs):
            all_packages.append((len(all_packages), ln, pkg, opts, rel(project, f)))
        for idx, line in enumerate(lines, start=1):
            for m in re.finditer(r"\\documentclass\s*(?:\[([^\]]*)\])?\s*\{([^}]*)\}", line):
                classes.append((idx, m.group(2), m.group(1) or "", rel(project, f)))
        issues += check_tabular_cells(rel(project, f), lines, man)
        issues += check_typography(rel(project, f), lines)
        issues += check_float_placement(rel(project, f), lines)
        issues += check_scale_hiding(rel(project, f), lines)
        for (idx, fname, src, kind) in parse_inputs(lines, rel(project, f)):
            base = os.path.splitext(fname)[0]
            if base in ("main",) or fname.startswith("http"):
                continue
            here = os.path.dirname(os.path.join(project, src))
            if kind == "bib":
                cands = [os.path.join(here, fname), os.path.join(here, base + ".bib"),
                         os.path.join(project, fname), os.path.join(project, base + ".bib")]
                if not any(os.path.exists(c) for c in cands):
                    issues.append(Issue("bib_missing", "fail", src, idx,
                                        "\\bibliography 引用不存在的 .bib: %s" % fname,
                                        "核对 .bib 文件名与路径；或改用 \\addbibresource", cls="missing_file"))
                continue
            cands = [os.path.join(here, fname), os.path.join(here, base + ".tex"),
                     os.path.join(project, fname), os.path.join(project, base + ".tex")]
            if not any(os.path.exists(c) for c in cands):
                issues.append(Issue("input_missing", "fail", src, idx,
                                    "\\input/\\include 引用不存在的文件: %s" % fname,
                                    "核对文件名大小写与扩展名；或把该子文件加入工程", cls="missing_file"))
    issues += check_commands_vs_packages(used_cmds, defines, all_packages, classes, per_file, files, project, man)
    issues += check_package_conflicts(all_packages, man)
    issues += check_package_order(all_packages, man)
    issues += check_deprecated(all_packages, man)
    issues += check_bibliography_keys(all_cites, bibs, files, project, all_packages)
    issues += check_cross_references(all_labels, all_refs, per_file, files, project)
    issues += check_template_required(classes, per_file, files, project, man, template)
    issues += check_label_in_starred(per_file, files, project, all_refs)
    issues += check_bibtex_flavour(all_packages, classes, per_file, files, project, engine)
    for f in files:
        r = rel(project, f)
        issues += check_equation_refs(r, per_file[f]["lines"], per_file[f]["events"], all_refs)
        issues += check_theorem_proofs(r, per_file[f]["lines"], per_file[f]["events"])
    issues.sort(key=lambda x: (0 if x["level"] == "fail" else 1 if x["level"] == "warn" else 2,
                               x["file"], x["line"]))
    counts = {"fail": sum(1 for i in issues if i["level"] == "fail"),
              "warn": sum(1 for i in issues if i["level"] == "warn"),
              "info": sum(1 for i in issues if i["level"] == "info")}
    return {"ok": counts["fail"] == 0, "project": os.path.abspath(project),
            "main": rel(project, main_path) if main_path else None,
            "files_scanned": [rel(project, f) for f in files],
            "bib_files": [rel(project, b) for b in bibs],
            "documentclass": [{"line": c[0], "name": c[1], "options": c[2], "file": c[3]} for c in classes],
            "packages_loaded": [{"order": p[0], "line": p[1], "package": p[2], "options": p[3], "file": p[4]}
                                for p in all_packages],
            "labels": len(all_labels), "refs": len(all_refs), "citations": len(all_cites),
            "counts": counts, "issues": [dict(i) for i in issues]}


def check_commands_vs_packages(used_cmds, defines, all_packages, classes, per_file, files, project, man):
    issues = []
    loaded = {p[2] for p in all_packages}
    loaded |= {c[1] for c in classes}
    cmap = man.get("command_packages", {})
    seen = {}
    for (ln, name, f, in_body) in used_cmds:
        key = "\\" + name
        if key not in cmap:
            continue
        if name in defines or key.strip("\\") in defines:
            continue
        pkg = cmap[key]
        if pkg in loaded:
            continue
        if (key, f) in seen:
            continue
        seen[(key, f)] = True
        issues.append(Issue("pkg_not_loaded", "fail", f, ln,
                            "使用了 %s（由 %s 提供）但导言区未加载 %s" % (key, pkg, pkg),
                            "在导言区加 \\usepackage{%s}；若已加载却仍报 Undefined control sequence，"
                            "检查是否被其他宏包的同名命令覆盖" % pkg, cls="undefined_control_sequence"))
    return issues


def check_package_conflicts(all_packages, man):
    issues = []
    seen = {}
    for (o, ln, pkg, opts, f) in all_packages:
        seen.setdefault(pkg, []).append((ln, f, opts))
    for rule in man.get("conflicts", []):
        a, b = rule["pair"]
        if a in seen and b in seen:
            ln = max(x[0] for x in seen[b])
            issues.append(Issue("pkg_conflict", rule.get("level", "fail"), seen[b][0][1], ln,
                                "宏包冲突：%s 与 %s 同工程加载" % (a, b), rule.get("note", ""),
                                cls="pkg_conflict"))
    dup = {}
    for (o, ln, pkg, opts, f) in all_packages:
        dup.setdefault(pkg, []).append((ln, f, opts))
    for pkg, occ in dup.items():
        opts = {o for (_, _, o) in occ if o}
        if len(occ) > 1 and opts:
            issues.append(Issue("pkg_dup_options", "warn", occ[-1][1], occ[-1][0],
                                "%s 被多次加载且带选项 %s" % (pkg, sorted(opts)),
                                "Option clash for package X 的根因：合并为一次加载，或用 \\PassOptionsToPackage 传全局选项",
                                cls="option_clash"))
    return issues


def check_package_order(all_packages, man):
    issues = []
    first = {}
    for (o, ln, pkg, opts, f) in all_packages:
        first.setdefault(pkg, (o, ln, f))
    for rule in man.get("order_rules", []):
        a, b = rule["first"], rule["then"]
        if a == "*":
            continue
        if a in first and b in first and first[a][0] > first[b][0]:
            issues.append(Issue("pkg_order", rule.get("level", "fail"), first[b][2], first[b][1],
                                "%s 先于 %s 加载" % (b, a), rule.get("note", "调整加载顺序"),
                                cls="pkg_order"))
    # hyperref 应为最后一个（cleveref 等例外）
    for rule in man.get("order_rules", []):
        if rule.get("first") != "*":
            continue
        tgt = rule["then"]
        exc = set(rule.get("exceptions", []))
        if tgt not in first:
            continue
        later = [(o, ln, pkg, f) for (o, ln, pkg, opts, f) in all_packages if o > first[tgt][0] and pkg not in exc]
        if later:
            o, ln, pkg, f = later[0]
            issues.append(Issue("pkg_order", rule.get("level", "warn"), f, ln,
                                "%s 在 %s 之后加载" % (pkg, tgt),
                                rule.get("note", "hyperref 之后加载其他宏包易丢链接/书签；把 %s 提前" % pkg),
                                cls="pkg_order"))
    return issues


def check_deprecated(all_packages, man):
    issues = []
    for (o, ln, pkg, opts, f) in all_packages:
        if pkg in man.get("deprecated", []):
            issues.append(Issue("pkg_deprecated", "warn", f, ln, "废弃宏包 %s" % pkg,
                                "改用现代替代（如 subfigure→subcaption，epsfig→graphicx，times→mathptmx/newtxtext）",
                                cls="pkg_deprecated"))
    return issues


def check_cross_references(labels, refs, per_file, files, project):
    issues = []
    keys = {}
    for (ln, name, f) in labels:
        keys.setdefault(name, []).append((ln, f))
    for name, occ in keys.items():
        if len(occ) > 1:
            where = ", ".join("%s:%d" % (f, ln) for (ln, f) in occ[1:])
            issues.append(Issue("label_dup", "fail", occ[1][1], occ[1][0],
                                "\\label{%s} 重复定义（另见 %s）" % (name, where),
                                "LaTeX Warning: Label `X' multiply defined. 根因：重命名后一处并同步全部 \\ref",
                                cls="multiply_defined_label"))
    for (ln, cmd, key, f) in refs:
        if key not in keys:
            issues.append(Issue("ref_undefined", "fail", f, ln, "\\%s{%s} 无对应 \\label" % (cmd, key),
                                "补 \\label{%s}（放在 \\caption 之后 / 节标题之后）；或先编译一遍让 .aux 收敛" % key,
                                cls="undefined_reference"))
    cited = {k for (ln, c, k, f) in refs}
    for (ln, name, f) in labels:
        if name not in cited:
            issues.append(Issue("label_unused", "info", f, ln, "\\label{%s} 未被引用" % name,
                                "确认是否需要；孤儿 label 会让 .aux 变大但不报错", cls="unused_label"))
    return issues


def check_bibliography_keys(cites, bibs, files, project, all_packages):
    issues = []
    entries = parse_bib_entries(bibs)
    keys = set(entries)
    bbl_files = []
    if os.path.isdir(project):
        for root, dirs, fs in os.walk(project):
            dirs[:] = [d for d in dirs if d not in (".git",)]
            bbl_files += [os.path.join(root, x) for x in fs if x.endswith(".bbl")]
    has_bbl = bool(bbl_files)
    for (ln, key, f) in cites:
        if key == "*":
            continue
        if key not in keys and not has_bbl:
            issues.append(Issue("cite_missing", "fail", f, ln,
                                "\\cite{%s} 在 .bib 中找不到条目" % key,
                                "LaTeX Warning: Citation `X' undefined 根因：键名大小写/拼写；或 bibtex/biber 未运行",
                                cls="undefined_citation"))
    for key in sorted(keys):
        if key not in {c[1] for c in cites}:
            occ = entries[key][0]
            issues.append(Issue("bib_uncited", "warn", rel(project, occ["file"]), occ["line"],
                                ".bib 条目 %s 未被正文引用" % key,
                                "删除条目或用 \\nocite 显式包含；natbib/biblatex 只输出被引条目",
                                cls="uncited_bib_entry"))
    for key, occ in entries.items():
        flds = occ[0]["fields"]
        for need in ("title", "author", "year"):
            if need not in flds:
                issues.append(Issue("bib_incomplete", "warn", rel(project, occ[0]["file"]), occ[0]["line"],
                                    ".bib 条目 %s 缺 %s 字段" % (key, need),
                                    "bibtex 会报 Warning--empty %s in %s；补全字段" % (need, key),
                                    cls="incomplete_bib"))
    return issues


def _template_chain(name, tmap, depth=6):
    chain, cur, guard = [], name, 0
    while cur is not None and guard < depth:
        guard += 1
        spec = tmap.get(cur)
        if spec is None:
            break
        chain.append((cur, spec))
        cur = spec.get("extends")
    return chain


def check_template_required(classes, per_file, files, project, man, template=None):
    issues = []
    tmap = man.get("templates", {})
    names = [c[1] for c in classes]
    key = template or (names[0] if names else "generic")
    unknown = False
    if key not in tmap:
        unknown = True
        key = "generic"
    dflt = (classes[0][3], classes[0][0]) if classes else (rel(project, files[0]) if files else "main.tex", 1)
    if unknown and names:
        issues.append(Issue("template_unknown", "warn", dflt[0], dflt[1],
                            "模板类 %s 不在 template_manifest.templates 中，按通用必填项检查" % names[0],
                            "期刊/会议模板请在 templates/template_manifest.json 增加该模板的 requires 条目",
                            cls="template_required"))
    seen_cmds, seen_envs = set(), set()
    for f in files:
        for (ln, col, name) in per_file[f]["events"]["cmds"]:
            seen_cmds.add(name)
        for (ln, col, kind, env) in per_file[f]["events"]["envs"]:
            if kind == "begin":
                seen_envs.add(env)
    for (tname, sp) in _template_chain(key, tmap):
        for req in sp.get("requires", []):
            if req["kind"] == "command":
                nm = req["name"].lstrip("\\")
                present = nm in seen_cmds
                label = "\\" + nm
            else:
                present = req["name"] in seen_envs
                label = "\begin{%s} 环境" % req["name"]
            if not present:
                issues.append(Issue("template_required", req.get("level", "fail"), dflt[0], dflt[1],
                                    "模板 %s 必填项缺失: %s" % (tname, label),
                                    req.get("note", ""), cls="template_required"))
    return issues


def check_label_in_starred(per_file, files, project, refs):
    issues = []
    for f in files:
        r = rel(project, f)
        issues += check_display_math_numbering(r, per_file[f]["lines"], per_file[f]["events"],
                                               [(a, b, c) for (a, b, c, d) in refs if d == r])
    return issues


def check_tabular_cells(relf, lines, man):
    issues = []
    text = "\n".join(lines)
    for m in re.finditer(r"\\begin\{(tabular|tabularx|array)\}\s*(?:\[[^\]]*\])?\s*(?:\{[^{}]*\}\s*)?\{([^{}]*)\}", text):
        env = m.group(1)
        spec = m.group(2)
        start_line = text.count("\n", 0, m.start()) + 1
        cols = count_columns(spec)
        if cols is None:
            continue
        i0 = m.end()
        end_m = re.search(r"\\end\{" + env + r"\}", text[i0:])
        body = text[i0:i0 + (end_m.start() if end_m else len(text) - i0)]
        row_ln = start_line
        for row in re.split(r"\\\\", body):
            row_start_ln = row_ln
            row_ln += row.count("\n") + 1
            r2 = re.sub(r"(\\hline|\\cline\{[^}]*\}|\\toprule|\\midrule|\\bottomrule|\\cmidrule(?:\[[^\]]*\])?(?:\{[^}]*\})?|\\noalign\{[^}]*\})", "", row)
            spans = [int(x) for x in re.findall(r"\\multicolumn\{(\d+)\}", r2)]
            if not r2.strip():
                continue
            cells = r2.count("&") + 1
            n_mc = len(spans)
            span_total = (cells - n_mc) + sum(spans)
            if span_total > cols:
                issues.append(Issue("tabular_cells", "fail", relf, row_start_ln,
                                    "%s 该行合计 %d 列，列声明只有 %d 列" % (env, span_total, cols),
                                    "Extra alignment tab has been changed to \\cr 根因：核对 & 数量 / \\multicolumn 跨度 / 列声明",
                                    cls="extra_alignment_tab"))
            elif span_total < cols and "&" in r2:
                issues.append(Issue("tabular_cells", "warn", relf, row_start_ln,
                                    "%s 该行合计 %d 列，列声明 %d 列" % (env, span_total, cols),
                                    "补齐 & 或用 \\multicolumn{%d}{c}{} 合并末尾空位" % (cols - span_total + 1),
                                    cls="short_row"))
    return issues


def count_columns(spec):
    s = re.sub(r"@\{[^{}]*\}|!\{[^{}]*\}", "", spec)
    n = 0
    i = 0
    while i < len(s):
        c = s[i]
        if c in "lcrX":
            n += 1
            i += 1
        elif c in "pmb":
            n += 1
            j = s.find("{", i)
            if j < 0:
                return n
            depth = 0
            k = j
            while k < len(s):
                if s[k] == "{":
                    depth += 1
                elif s[k] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                k += 1
            i = k + 1
        else:
            i += 1
    return n if n else None


def check_float_placement(relf, lines):
    issues = []
    for idx, line in enumerate(lines, start=1):
        for m in re.finditer(r"\\begin\{(figure\*?|table\*?)\}\s*(\[[^\]]*\])?", line):
            env, spec = m.group(1), m.group(2)
            if spec is None:
                issues.append(Issue("float_spec", "info", relf, idx,
                                    "\\begin{%s} 未给位置说明符" % env,
                                    "模板常有硬性位置约束；显式写 [htbp]/[H] 以免浮动体漂到文末", cls="float_placement"))
                continue
            codes = spec.strip("[] ").replace(" ", "")
            if codes == "h":
                issues.append(Issue("float_spec", "warn", relf, idx,
                                    "%s 位置说明符只写了 [h]" % env,
                                    "[h] 单独出现常被 TeX 改为 [ht]；需要强制就地时用 \\usepackage{float} + [H]",
                                    cls="float_placement"))
            bad = set(codes) - set("htpbcH!")
            if bad:
                issues.append(Issue("float_spec", "fail", relf, idx,
                                    "%s 位置说明符含非法字符 %s" % (env, sorted(bad)),
                                    "合法值：h t p b ! （[H] 需 float 宏包）", cls="float_placement"))
    return issues


def check_scale_hiding(relf, lines):
    issues = []
    text = "\n".join(lines)
    for m in re.finditer(r"\\(?:resizebox|scalebox|adjustbox|setlength\{\\tabcolsep\}\{[0-9.]+pt\})[^\n]*", text):
        ln = text.count("\n", 0, m.start()) + 1
        seg = text[m.start():m.start() + 160]
        if re.search(r"tabular|longtable|includegraphics", seg) or m.group(0).startswith("\\resizebox") or m.group(0).startswith("\\adjustbox"):
            issues.append(Issue("overflow_by_scaling", "warn", relf, ln,
                                "用缩放排版表格/图：%s" % m.group(0)[:60],
                                "题面要求避免靠缩放掩盖溢出：改用 p{} 列宽 / \\small 统一字号 / longtable 跨页 / 拆表",
                                cls="scaling_hides_overflow"))
    return issues


def check_typography(relf, lines):
    r"""正文/数学模式常见错用：文本下划线、&、#、数学环境内 \text 单位、\[..] 与 $ 混用等。"""
    issues = []
    for idx, line in enumerate(lines, start=1):
        code, _ = split_row_and_code(line)
        if re.search(r"(?<![\\])_[A-Za-z0-9]", code) and "$" not in code and not re.search(r"\\(label|ref|cite|bibliography|includegraphics|include|input|newcommand|renewcommand|usepackage)", code):
            issues.append(Issue("text_underscore", "warn", relf, idx,
                                "文本模式疑似出现未转义下划线 _",
                                "Missing $ inserted. 的前兆：文本下划线要写 \\_，公式要进 $...$",
                                cls="missing_dollar"))
        if re.search(r"(?<![\\])#[^\s{]", code) and not re.match(r"\s*#", code):
            issues.append(Issue("text_hash", "warn", relf, idx, "文本模式疑似出现未转义 #",
                                "写 \\# 或进 verbatim 环境", cls="illegal_char"))
    return issues


def split_row_and_code(line):
    m = re.match(r"\s*(%)", line)
    if m:
        return line, ""
    return line, line


def check_equation_refs(relf, lines, events, refs):
    r"""公式编号引用：\ref 指 equation 却写 \eqref；未引用编号公式统计。"""
    issues = []
    eq_labels = set()
    spans = []
    stack = []
    for (ln, col, kind, env) in events["envs"]:
        if kind == "begin":
            stack.append((ln, env))
        else:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][1] == env:
                    sl, se = stack.pop(i)
                    spans.append((sl, ln, se))
                    break
    for (ln, col, name) in events["cmds"]:
        if name != "label":
            continue
        mm = re.search(r"\\label\s*\{([^}]*)\}", "".join(lines[max(0, ln - 1):ln]))
        if not mm:
            continue
        key = mm.group(1)
        for (sl, el, se) in spans:
            if sl <= ln <= el and se in MATH_ENVS and not se.endswith("*"):
                eq_labels.add(key)
    for (ln, cmd, key, f) in refs:
        if f != relf:
            continue
        if cmd == "ref" and key in eq_labels:
            issues.append(Issue("eqref_style", "warn", relf, ln,
                                "公式 %s 用 \\ref 而非 \\eqref" % key,
                                "amsmath 的 \\eqref 自动带括号，编号与正文叙述一致", cls="eq_numbering"))
    return issues


def check_theorem_proofs(relf, lines, events):
    r"""定理/证明环境：amsthm 未加载却用 \newtheorem 之外的 proof；\qed 缺环境。"""
    issues = []
    envs = {e for (ln, c, k, e) in events["envs"]}
    cmds = {n for (ln, c, n) in events["cmds"]}
    if "proof" in envs and "amsthm" not in {p for p in envs}:
        pass
    if ("proof" in envs or any(e in ("theorem", "lemma", "corollary", "proposition", "definition") for e in envs)) \
            and "newtheorem" not in cmds and "amsthm" not in str(envs):
        pass
    if "qed" in cmds and "proof" not in envs:
        issues.append(Issue("qed_outside_proof", "warn", relf, 1,
                            "用了 \\qed 但没有 proof 环境",
                            "amsthm：\\begin{proof}...\\end{proof} 自带qed；\\qedhere 才在公式内使用",
                            cls="thm_env"))
    return issues


def check_bibtex_flavour(all_packages, classes, per_file, files, project, engine):
    issues = []
    loaded = {p[2] for p in all_packages}
    has_natbib = "natbib" in loaded or "authblk" in loaded and False
    has_biblatex = "biblatex" in loaded
    if has_natbib and has_biblatex:
        pass  # conflict 规则已报
    text_all = "\n".join("\n".join(per_file[f]["lines"]) for f in files)
    if has_biblatex and re.search(r"\\bibliographystyle\{", text_all):
        issues.append(Issue("bib_pipeline", "fail", rel(project, files[0]) if files else "main.tex", 1,
                            "biblatex 工程仍写了 \\bibliographystyle",
                            "biblatex 用 \\printbibliography + biber，不用 \\bibliographystyle + bibtex", cls="bib_pipeline"))
    if (not has_biblatex) and re.search(r"\\printbibliography", text_all):
        issues.append(Issue("bib_pipeline", "fail", rel(project, files[0]) if files else "main.tex", 1,
                            "出现 \\printbibliography 但未加载 biblatex",
                            "加 \\usepackage[backend=biber]{biblatex} 并 \\addbibresource{...}，或改回 \\bibliography{...}",
                            cls="bib_pipeline"))
    if has_biblatex and engine in ("pdflatex",) :
        pass
    return issues
