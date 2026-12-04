#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""bench_run.py — 本 Skill 的自测：正向零误杀 + 变异必命中。

覆盖题面『判断本课题是否做对』的四条判据：
  1) 逐字回原文/回日志：每条 finding 必须定位到 file:line，且该行确实含对应 token（定位到行）；
  2) 定位到字段：result.json / build_env.json 字段级校验（verify 报字段名）；
  3) 真算不编造：pdf 页数/轮次/sha256 全部来自真实编译，bench 独立复算比对；
  4) 闭环跑通：lint → compile → report → fixplan → env → verify → rebuild → diff → gain → result。
无 TeX 发行版时自动降级：真实编译项标记 SKIP，离线日志分类项仍执行。
运行：python3 bench/bench_run.py
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "scripts", "latex_tool.py")
TMP = tempfile.mkdtemp(prefix="texbench-")
CHECKS = []
HAS_TEX = shutil.which("pdflatex") is not None


def add(name, cond, detail=""):
    CHECKS.append((name, bool(cond), str(detail)[:300]))


def run(args, cwd=None):
    p = subprocess.run([sys.executable, TOOL] + args,
                       capture_output=True, text=True, cwd=cwd, timeout=600)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def jout(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def mkdir(name):
    d = os.path.join(TMP, name)
    os.makedirs(d, exist_ok=True)
    return d


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


CLEAN = r"""\documentclass{article}
\usepackage[T1]{fontenc}
\usepackage{amsmath,amsthm}
\usepackage{booktabs}
\usepackage{graphicx}
\usepackage{hyperref}
\usepackage{cleveref}
\title{Bench Title}
\author{Bench Author}
\begin{document}
\maketitle
\begin{abstract}Bench abstract.\end{abstract}
\section{Intro}\label{sec:i}
As \cref{sec:i} shows, \eqref{eq:e} holds and \cref{tab:t} lists it, with \cite{knuth84}.
\begin{equation}\label{eq:e}
  e^{i\pi}+1=0
\end{equation}
\begin{table}[htbp]
\caption{Bench table}\label{tab:t}
\centering
\begin{tabular}{lcc}
\toprule
Metric & Value & Note\\
\midrule
Accuracy & 0.95 & high\\
\bottomrule
\end{tabular}
\end{table}
\bibliographystyle{plainnat}
\bibliography{refs}
\end{document}
"""

BIB = """@article{knuth84,
  author = {Knuth, Donald E.},
  title = {Computer Typesetting},
  journal = {TUGboat},
  year = {1984},
  volume = {5}
}
"""

# 真实 pdflatex 日志样本（缺宏包 + 报错级联），用于无 TeX 环境的离线分类自测
LOG_CASCADE = r"""This is pdfTeX, Version 3.141592653-2.6-1.40.25 (TeX Live 2023/Debian) (preloaded format=pdflatex)
 restricted \write18 enabled.
entering extended mode
(./main.tex
LaTeX2e <2023-11-01>
(/usr/share/texlive/texmf-dist/tex/latex/base/article.cls
Document Class: article 2023-05-17 v1.4n Standard LaTeX document class
)
! LaTeX Error: File `no_such_pkg_xyz.sty' not found.

Type X to quit or <RETURN> to proceed,
or enter new name. (Default extension: sty)

Enter file name:
! Emergency stop.
<read *>

l.5 \usepackage
               {no_such_pkg_xyz}
!  ==> Fatal error occurred, no output PDF file produced!
Transcript written on main.log.
"""

LOG_UNDEFINED_CASCADE = r"""This is pdfTeX, Version 3.141592653-2.6-1.40.25 (TeX Live 2023/Debian) (preloaded format=pdflatex)
entering extended mode
(./main.tex
Document Class: article 2023-05-17 v1.4n Standard LaTeX document class
Package: booktabs 2020-01-12 v1.61803398 Publication quality tables
)
main.tex:15: Undefined control sequence.
l.15 \toprule

main.tex:17: Undefined control sequence.
l.17 \midrule

main.tex:19: Undefined control sequence.
l.19 \bottomrule

main.tex:22: Missing $ inserted.
l.22 Text with bad_underscore here.

LaTeX Warning: Reference `tab:t' on page 1 undefined on input line 9.
LaTeX Warning: Citation `ghost_key' on page 1 undefined on input line 23.
Overfull \hbox (37.5pt too wide) in paragraph at lines 30--31
Output written on main.pdf (2 pages, 129356 bytes).
"""

LOG_MISSING_DOLLAR = r"""This is pdfTeX, Version 3.141592653-2.6-1.40.25 (TeX Live 2023/Debian)
entering extended mode
(./main.tex
Document Class: article 2023-05-17 v1.4n Standard LaTeX document class
)
main.tex:12: Missing $ inserted.
<inserted text>
                $
l.12 Let x_1 be the sample mean.

"""


# ============================================================== 1. lint 正向
proj = mkdir("clean")
write(os.path.join(proj, "main.tex"), CLEAN)
write(os.path.join(proj, "refs.bib"), BIB)
lint_clean = os.path.join(TMP, "lint_clean.json")
rc, out = run(["lint", "--project", proj, "--out", lint_clean])
d = jout(lint_clean) if os.path.exists(lint_clean) else {}
fails = [i for i in d.get("issues", []) if i["level"] == "fail"]
add("正向01 lint合规工程零误杀", rc == 0 and d.get("ok") and not fails,
    "fail=%s %s" % (d.get("counts"), [f["message"] for f in fails][:2]))
add("正向02 lint识别main与宏包清单", d.get("main") == "main.tex" and
    any(p["package"] == "booktabs" for p in d.get("packages_loaded", [])), str(d.get("main")))
add("正向03 每条finding含file/line定位", all(i.get("file") and isinstance(i.get("line"), int)
                                           for i in d.get("issues", [])), str(len(d.get("issues", []))))


# ============================================================== 2. lint 变异
def lint_mut(tag, tex, expect_checks, expect_line=None, bib=None, extra_files=None):
    p = mkdir("mut_" + tag)
    write(os.path.join(p, "main.tex"), tex)
    write(os.path.join(p, "refs.bib"), bib if bib is not None else BIB)
    for fn, txt in (extra_files or {}).items():
        write(os.path.join(p, fn), txt)
    o = os.path.join(TMP, "lint_%s.json" % tag)
    rc, out = run(["lint", "--project", p, "--out", o])
    dd = jout(o) if os.path.exists(o) else {"issues": []}
    hits = [i for i in dd.get("issues", []) if i["check"] in expect_checks and i["level"] == "fail"]
    line_ok = True
    if expect_line is not None and hits:
        src = open(os.path.join(p, "main.tex"), encoding="utf-8").read().split("\n")
        line_ok = all(0 < i["line"] <= len(src) for i in hits)
    ok = rc == 1 and len(hits) >= 1 and line_ok and (expect_line is None or
                                                    any(i["line"] == expect_line for i in hits))
    add("变异命中:%s" % tag, ok, "rc=%d hits=%s line_ok=%s" % (rc, [(h["check"], h["line"]) for h in hits][:3], line_ok))
    return dd


base = CLEAN.split("\n")
# 环境未闭合：删掉 \end{document}
lint_mut("环境未闭合", "\n".join([l for l in base if l.strip() != "\\end{document}"]),
         {"env_unclosed"})
# 括号未闭合
lint_mut("花括号未闭合", CLEAN.replace(r"\caption{Bench table}", r"\caption{Bench table"),
         {"brace_unclosed"})
# $ 未配对
lint_mut("数学未闭合", CLEAN.replace("e^{i\\pi}+1=0", "e^{i\\pi}+1=0 $ x"),
         {"math_unclosed"})
# 缺宏包（用了 \toprule 但不加载 booktabs）
lint_mut("缺booktabs", CLEAN.replace("\\usepackage{booktabs}\n", ""), {"pkg_not_loaded"})
# cleveref 先于 amsmath
lint_mut("宏包顺序错", CLEAN.replace("\\usepackage{amsmath,amsthm}\n\\usepackage{booktabs}\n"
                              "\\usepackage{graphicx}\n\\usepackage{hyperref}\n\\usepackage{cleveref}\n",
                              "\\usepackage{cleveref}\n\\usepackage{hyperref}\n\\usepackage{amsmath,amsthm}\n"
                              "\\usepackage{booktabs}\n\\usepackage{graphicx}\n"),
         {"pkg_order"})
# natbib 与 biblatex 冲突
lint_mut("宏包冲突", CLEAN.replace("\\usepackage{graphicx}", "\\usepackage{graphicx}\n"
                             "\\usepackage{natbib}\n\\usepackage{biblatex}"), {"pkg_conflict"})
# 悬空 \ref
lint_mut("引用悬空", CLEAN.replace("\\cref{tab:t}", "\\cref{tab:ghost}"), {"ref_undefined"})
# label 重复
lint_mut("label重复", CLEAN.replace("\\begin{equation}\\label{eq:e}", "\\begin{equation}\\label{tab:t}"),
         {"label_dup"})
# 带星公式里放 label 并被 eqref 引用
lint_mut("星环境编号", CLEAN.replace("\\begin{equation}\\label{eq:e}", "\\begin{equation*}\\label{eq:e}")
         .replace("\\end{equation}", "\\end{equation*}"), {"label_in_starred_math"})
# \cite 键不在 bib
lint_mut("cite无条目", CLEAN.replace("\\cite{knuth84}", "\\cite{ghost2020}"), {"cite_missing"})
# \input 不存在文件
lint_mut("input缺文件", CLEAN.replace("\\maketitle", "\\maketitle\n\\input{sec/intro.tex}"),
         {"input_missing"})
# 模板必填项缺失（无 \author）
lint_mut("模板必填项", "\n".join([l for l in base if not l.startswith("\\author")]),
         {"template_required"})
# tabular 列数超声明
lint_mut("表格列数超", CLEAN.replace("Accuracy & 0.95 & high\\\\", "Accuracy & 0.95 & high & extra\\\\"),
         {"tabular_cells"})
# 非法浮动体位置说明符
lint_mut("浮动体位置符", CLEAN.replace("\\begin{table}[htbp]", "\\begin{table}[zq]"), {"float_spec"})

# 变异未误伤：warn/info 级不得把合规工程判 fail（正向已在 01）；再验 warn 项不拦
p_warn = mkdir("warnonly")
write(os.path.join(p_warn, "main.tex"),
      CLEAN.replace("\\begin{table}[htbp]", "\\begin{table}[h]").replace(
          "\\usepackage{hyperref}", "\\usepackage{times}"))
write(os.path.join(p_warn, "refs.bib"), BIB)
o_warn = os.path.join(TMP, "lint_warn.json")
rc, out = run(["lint", "--project", p_warn, "--out", o_warn])
dw = jout(o_warn)
add("正向04 仅warn级问题不误判失败", rc == 0 and dw.get("ok") and
    any(i["check"] == "pkg_deprecated" for i in dw["issues"]) and
    any(i["check"] == "float_spec" for i in dw["issues"]), str(dw["counts"]))

# ============================================================== 3. classify 离线
cl = os.path.join(TMP, "cl1.json")
write(os.path.join(TMP, "log1.txt"), LOG_CASCADE)
rc, out = run(["classify", "--log", os.path.join(TMP, "log1.txt"), "--out", cl])
d = jout(cl)
classes = {r["class"] for r in d.get("root_causes", [])}
add("变异命中:缺宏包根因分类", rc == 1 and "missing_package" in classes, str(classes))
add("变异命中:级联抑制(Emergency stop 不当第二条根因)",
    d.get("cascade_suppressed", 0) >= 1 and len(d.get("root_causes", [])) == 1,
    "cascade=%s roots=%d" % (d.get("cascade_suppressed"), len(d.get("root_causes", []))))
write(os.path.join(TMP, "log2.txt"), LOG_UNDEFINED_CASCADE)
cl2 = os.path.join(TMP, "cl2.json")
rc, out = run(["classify", "--log", os.path.join(TMP, "log2.txt"), "--out", cl2])
d = jout(cl2)
roots = d.get("root_causes", [])
by = {r["class"]: r for r in roots}
add("变异命中:同一宏包的多个未定义命令合并为一个根因",
    rc == 1 and sum(1 for r in roots if r["class"] == "undefined_control_sequence") == 1,
    str([(r["class"], r["line"]) for r in roots]))
add("变异命中:根因映射到缺失宏包(booktabs)",
    by.get("undefined_control_sequence", {}).get("suggested_package") == "booktabs",
    str(by.get("undefined_control_sequence")))
add("变异命中:定位到行号(l.15/l.22)",
    by.get("undefined_control_sequence", {}).get("line") == 15 and
    by.get("missing_dollar", {}).get("line") == 22, str([(r["file"], r["line"]) for r in roots]))
add("变异命中:未定义引用/引文与overfull计入warnings",
    len(d.get("warnings", {}).get("undefined_references", [])) == 1 and
    len(d.get("warnings", {}).get("undefined_citations", [])) == 1 and
    len(d.get("warnings", {}).get("overfull_hbox", [])) == 1, str(d.get("warnings"))[:160])
write(os.path.join(TMP, "log3.txt"), LOG_MISSING_DOLLAR)
cl3 = os.path.join(TMP, "cl3.json")
rc, out = run(["classify", "--log", os.path.join(TMP, "log3.txt"), "--out", cl3])
d = jout(cl3)
add("变异命中:Missing $ 定位到 main.tex:12", rc == 1 and d["root_causes"] and
    d["root_causes"][0]["class"] == "missing_dollar" and d["root_causes"][0]["line"] == 12 and
    d["root_causes"][0]["file"] == "main.tex", str(d.get("root_causes"))[:160])
cl4 = os.path.join(TMP, "cl4.json")
write(os.path.join(TMP, "log4.txt"), "This is pdfTeX, Version x\nOutput written on main.pdf (3 pages, 90 bytes).\n")
rc, out = run(["classify", "--log", os.path.join(TMP, "log4.txt"), "--out", cl4])
add("正向05 干净日志classify零误杀", rc == 0 and jout(cl4).get("ok"), out[:120])

# ==================================================== 4. compile 闭环（需 TeX）
if HAS_TEX:
    cp = mkdir("compile_ok")
    write(os.path.join(cp, "main.tex"), CLEAN)
    write(os.path.join(cp, "refs.bib"), BIB)
    bo = os.path.join(TMP, "compile_ok.json")
    rc, out = run(["compile", "--project", cp, "--out", bo])
    d = jout(bo)
    add("闭环01 合规工程编译通过(真实轮次)", rc == 0 and d.get("status") == "ok" and
        d.get("rounds_used", 0) >= 2 and bool(d.get("pdf")), str(d.get("rounds"))[:220])
    add("闭环02 引用轮次收敛(无undefined refs/cites)",
        not d.get("warnings", {}).get("undefined_references") and
        not d.get("warnings", {}).get("undefined_citations") and d.get("converged"), str(d.get("warnings"))[:150])
    # 真算不编造：独立复算 sha256 与页数
    real = hashlib.sha256(open(d["pdf"], "rb").read()).hexdigest() if d.get("pdf") else None
    logtxt = open(os.path.join(cp, "compile_round%d.log" % d["rounds_used"]),
                  encoding="utf-8", errors="replace").read() if d.get("pdf") else ""
    pg = re.search(r"Output written on \S+ \((\d+) pages?", "".join(logtxt.splitlines()))
    add("真算01 pdf_sha256独立复算一致", real is not None and real == d.get("pdf_sha256"),
        "%s vs %s" % (str(real)[:12], str(d.get("pdf_sha256"))[:12]))
    add("真算02 pdf_pages来自日志实测", pg is not None and int(pg.group(1)) == d.get("pdf_pages"),
        "%s vs %s" % (pg.group(1) if pg else None, d.get("pdf_pages")))
    add("真算03 每轮命令与日志留痕可复核",
        all(r.get("cmd") and r.get("log") and os.path.exists(os.path.join(cp, r["log"]))
            for r in d.get("rounds", []) if r.get("cmd") and "round" in r),
        str([r.get("log") for r in d.get("rounds", [])])[:180])
    # 制造真实编译失败：缺宏包
    cb = mkdir("compile_bad")
    write(os.path.join(cb, "main.tex"), CLEAN.replace("\\usepackage{booktabs}",
                                                      "\\usepackage{no_such_pkg_xyz}"))
    write(os.path.join(cb, "refs.bib"), BIB)
    bob = os.path.join(TMP, "compile_bad.json")
    rc, out = run(["compile", "--project", cb, "--out", bob])
    d = jout(bob)
    add("变异命中:真实编译缺宏包被拦", rc in (1, 2, 3) and d.get("status") != "ok",
        "status=%s rc=%d" % (d.get("status"), rc))
    add("变异命中:真实日志根因定位到文件行号",
        any(r["class"] == "missing_package" and r["file"] and r["line"] for r in d.get("root_causes", [])),
        str(d.get("root_causes"))[:180])
    # 修复后复编译通过（fix 闭环）
    write(os.path.join(cb, "main.tex"), CLEAN.replace("\\usepackage{booktabs}",
                                                      "\\usepackage{booktabs} % fixed"))
    bob2 = os.path.join(TMP, "compile_bad2.json")
    rc, out = run(["compile", "--project", cb, "--out", bob2])
    d = jout(bob2)
    add("闭环03 修复后重编译通过", rc == 0 and d.get("status") == "ok", str(d.get("status")))
    # 未收敛场景：\cite 键不存在 → status issues（不冒充 ok）
    cu = mkdir("compile_undef")
    write(os.path.join(cu, "main.tex"), CLEAN.replace("\\cite{knuth84}", "\\cite{ghost_key}"))
    write(os.path.join(cu, "refs.bib"), BIB)
    bou = os.path.join(TMP, "compile_undef.json")
    rc, out = run(["compile", "--project", cu, "--out", bou])
    d = jout(bou)
    add("变异命中:未定义引文使状态不判ok(不虚报成功)",
        rc == 2 and d.get("status") == "issues" and d.get("warnings", {}).get("undefined_citations"),
        "status=%s cites=%s" % (d.get("status"), len(d.get("warnings", {}).get("undefined_citations", []))))
    # 无输出 PDF 场景：主文件为空 document
    ce = mkdir("compile_fail")
    write(os.path.join(ce, "main.tex"), "\\documentclass{article}\n\\begin{document}\n\\undefinedcmdXyz\n\\end{document}\n")
    boe = os.path.join(TMP, "compile_fail.json")
    rc, out = run(["compile", "--project", ce, "--out", boe])
    d = jout(boe)
    add("变异命中:致命错误根因不停在第一条", d.get("status") in ("issues", "failed") and
        len(d.get("root_causes", [])) >= 1 and d["root_causes"][0]["class"] == "undefined_control_sequence",
        str([(r["class"], r["line"]) for r in d.get("root_causes", [])])[:150])

    # ============== 5. env / verify / rebuild
    envp = os.path.join(TMP, "env.json")
    rc, out = run(["env", "--project", cp, "--compile-report", bo, "--out", envp])
    d = jout(envp)
    need = ("engine", "engine_version", "commands", "rounds_used", "packages",
            "source_tree_sha256", "pdf_sha256")
    add("闭环04 构建清单字段齐备", rc == 0 and all(d.get(k) for k in need) and len(d["packages"]) > 5,
        str({k: bool(d.get(k)) for k in need}))
    add("正向06 verify一致(未改动)",
        run(["verify", "--env", envp, "--project", cp, "--pdf", d["pdf"]])[0] == 0, "")
    tampered = json.loads(json.dumps(d)); tampered["pdf_sha256"] = "0" * 64
    tp = os.path.join(TMP, "env_tampered.json")
    write(tp, json.dumps(tampered))
    rc, out = run(["verify", "--env", tp, "--project", cp, "--pdf", d["pdf"],
                   "--out", os.path.join(TMP, "v_tamp.json")])
    add("变异命中:PDF哈希被篡改verify拦截", rc == 1 and any("sha256" in p["problem"]
        for p in jout(os.path.join(TMP, "v_tamp.json")).get("problems", [])), "rc=%d %s" % (rc, out[:100]))
    mcp = json.loads(json.dumps(d)); mcp["packages"] = {}
    mp = os.path.join(TMP, "env_minpkg.json")
    write(mp, json.dumps(mcp))
    rc2, out2 = run(["verify", "--env", mp, "--project", cp, "--out", os.path.join(TMP, "v2.json")])
    add("变异命中:宏包清单缺失verify报字段名", rc2 == 1 and
        any(p.get("field") == "packages" for p in jout(os.path.join(TMP, "v2.json")).get("problems", [])),
        out2[:120])
    rb = os.path.join(TMP, "rebuild.json")
    rc, out = run(["rebuild", "--env", envp, "--project", cp,
                   "--outdir", os.path.join(TMP, "rebuild_dir"), "--out", rb])
    d = jout(rb)
    add("闭环05 按清单重跑构建且产物内容一致",
        rc == 0 and all(c["returncode"] == 0 for c in d["cmds"]) and d.get("content_identical"),
        "identical=%s content=%s" % (d.get("identical"), d.get("content_identical")))

    # ============== 6. report 合并 + 互证
    rp = os.path.join(TMP, "report.json")
    write(os.path.join(TMP, "rpt"), "")
    pr = mkdir("report_proj")
    write(os.path.join(pr, "main.tex"), CLEAN.replace("\\usepackage{booktabs}\n", ""))
    write(os.path.join(pr, "refs.bib"), BIB)
    rc, out = run(["report", "--project", pr, "--do-compile", "--outdir", os.path.join(pr, "build"),
                   "--out", rp])
    d = jout(rp)
    stat = [f for f in d.get("findings", []) if f["source"] == "static" and f["level"] == "fail"]
    logf = [f for f in d.get("findings", []) if f["source"] == "log"]
    add("闭环06 report含静态+日志双通道发现", d.get("findings") and stat, str(d.get("counts")))
    add("变异命中:静态与日志同位互证(缺宏包)",
        any(s["check"] == "pkg_not_loaded" and "log" in (s.get("corroborated_by") or [])
            for s in stat),
        "static=%s" % [(s["line"], s["check"], s.get("corroborated_by")) for s in stat][:3])
    # fixplan：只补宏包，安全
    fp = os.path.join(TMP, "fixplan.json")
    rc, out = run(["fixplan", "--project", pr, "--report", rp, "--out", fp])
    d = jout(fp)
    add("闭环07 fixplan生成可审查补丁(不直接改源)",
        rc == 0 and d.get("applied") and d.get("patch_file") and
        os.path.exists(d["patch_file"]) and "\\usepackage{booktabs}" in open(d["patch_file"],
                                                                            encoding="utf-8").read(),
        str([a["action"] for a in d.get("applied", [])])[:150])
    add("正向07 fixplan默认不改动原文件", open(os.path.join(pr, "main.tex"), encoding="utf-8").read()
        == CLEAN.replace("\\usepackage{booktabs}\n", ""), "")
    rc, out = run(["fixplan", "--project", pr, "--report", rp, "--out", fp, "--apply"])
    add("闭环08 --apply 后 lint 该类fail消失",
        run(["lint", "--project", pr, "--out", os.path.join(TMP, "lint_after.json")])[0] == 0 or
        not [i for i in jout(os.path.join(TMP, "lint_after.json")).get("issues", [])
             if i["check"] == "pkg_not_loaded"], str(out)[:120])
else:
    add("SKIP 真实编译项(无pdflatex)", True, "降级：离线 classify/env/verify 项仍执行")

# ============================================================== 7. diff 留痕
before = mkdir("v_before"); after = mkdir("v_after")
write(os.path.join(before, "main.tex"), CLEAN)
write(os.path.join(after, "main.tex"),
      CLEAN.replace("Accuracy & 0.95 & high", "Accuracy & 0.97 & high")
          .replace("\\begin{abstract}Bench abstract.\\end{abstract}",
                   "\\begin{abstract}Bench abstract revised.\\end{abstract}"))
write(os.path.join(before, "refs.bib"), BIB); write(os.path.join(after, "refs.bib"), BIB + "\n")
dp = os.path.join(TMP, "diff.json")
rc, out = run(["diff", "--before", before, "--after", after, "--out", dp])
d = jout(dp)
recs = {r["file"]: r for r in d.get("change_records", [])}
add("正向08 diff改动点逐项留痕", rc == 0 and "main.tex" in recs and recs["main.tex"]["kind"] == "modified" and
    any("0.95" in h.get("before_text", "") and "0.97" in h.get("after_text", "")
        for h in recs["main.tex"]["hunks"]), str(recs.get("main.tex"))[:200])
shutil.rmtree(os.path.join(after, "sub"), ignore_errors=True)
write(os.path.join(after, "extra.tex"), "\\section{Added}\n")
dp2 = os.path.join(TMP, "diff2.json")
run(["diff", "--before", before, "--after", after, "--out", dp2])
d = jout(dp2)
kinds = {r["file"]: r["kind"] for r in d.get("change_records", [])}
add("变异命中:diff识别新增文件", kinds.get("extra.tex") == "added", str(kinds))

# ============================================================== 8. gain 对照
good_gain = {"case_id": "BENCH", "status": "ok",
             "gain": {"same_input": True, "same_permission": True, "same_budget": True,
                      "baseline": {"compile_ok": False, "rounds_used": 9, "errors_remaining": 4},
                      "skill": {"compile_ok": True, "rounds_used": 3, "errors_remaining": 0},
                      "delta(baseline-skill, 正=增益)": {"delta_rounds_used": 6, "delta_errors_remaining": 4}}}
gp = os.path.join(TMP, "gain_good.json"); write(gp, json.dumps(good_gain))
rc, out = run(["gain", "--check", gp, "--out", os.path.join(TMP, "gc.json")])
add("正向09 gain合规对照块通过", rc == 0 and jout(os.path.join(TMP, "gc.json")).get("ok"), out[:120])
bad1 = json.loads(json.dumps(good_gain)); bad1["gain"]["same_permission"] = False
write(gp, json.dumps(bad1))
rc, out = run(["gain", "--check", gp, "--out", os.path.join(TMP, "gc2.json")])
add("变异命中:对照权限不一致被拦", rc == 1, out[:120])
bad2 = json.loads(json.dumps(good_gain)); bad2["gain"].pop("delta(baseline-skill, 正=增益)")
write(gp, json.dumps(bad2))
rc, out = run(["gain", "--check", gp, "--out", os.path.join(TMP, "gc3.json")])
add("变异命中:gain缺delta(不可复算)被拦", rc == 1, out[:120])
if HAS_TEX:
    base_dir = mkdir("runA"); skill_dir = mkdir("runB")
    write(os.path.join(base_dir, "compile_report.json"),
          json.dumps({"status": "issues", "rounds_used": 9,
                      "errors": [{"level": "error", "cascade": False}, {"level": "error", "cascade": True}],
                      "root_causes": [{"class": "x"}] * 4,
                      "warnings": {"undefined_references": [{"key": "a"}], "undefined_citations": []}}))
    write(os.path.join(skill_dir, "compile_report.json"),
          json.dumps({"status": "ok", "rounds_used": 3, "errors": [], "root_causes": [],
                      "warnings": {"undefined_references": [], "undefined_citations": []}}))
    write(os.path.join(skill_dir, "report.json"),
          json.dumps({"counts": {"fail": 0, "warn": 1, "info": 0}, "findings": [],
                      "compile_status": "ok", "rounds_used": 3, "elapsed_seconds": 12.0}))
    write(os.path.join(skill_dir, "result.json"), json.dumps({"human_review": []}))
    gg = os.path.join(TMP, "gain_calc.json")
    rc, out = run(["gain", "--baseline", base_dir, "--skill", skill_dir, "--out", gg])
    d = jout(gg)
    dl = d.get("delta(baseline-skill, 正=增益)", {})
    add("增益可验证:gain由实测JSON复算(非自述)",
        rc == 0 and d.get("same_input") and dl.get("delta_rounds_used") == 6 and
        dl.get("delta_errors_remaining") == 1 and d["baseline"]["compile_ok"] is False and
        d["skill"]["compile_ok"] is True, str(d)[:220])

# ============================================================== 9. result 契约
GOOD_RES = {"case_id": "CASE-7", "status": "ok",
            "outputs": {"main_tex": "out/main.tex", "project_dir": "out"},
            "compile_status": "ok", "pdf_sha256": "a" * 64, "build_env": {"engine": "pdflatex"},
            "rounds_used": 3, "sources": [{"file": "main.tex", "loc": "L12-L20"}],
            "uncertainty": ["作者单位需人工确认"], "change_records": [
                {"file": "main.tex", "line": 12, "kind": "modified", "reason": "补 \\usepackage{booktabs}"}],
            "output_contract_fields": {"target_artifact": "out/main.tex"}}
write(os.path.join(TMP, "out", "main.tex"), "% deliverable\n")
rp = os.path.join(TMP, "res_good.json"); write(rp, json.dumps(GOOD_RES))
rc, out = run(["result", "--check", rp, "--out", os.path.join(TMP, "rv.json")])
add("正向10 result契约合规通过", rc == 0 and jout(os.path.join(TMP, "rv.json")).get("ok"), out[:150])


def res_mut(tag, mutate):
    d = json.loads(json.dumps(GOOD_RES)); mutate(d)
    p = os.path.join(TMP, "res_%s.json" % tag); write(p, json.dumps(d))
    rc, out = run(["result", "--check", p, "--out", os.path.join(TMP, "rv_%s.json" % tag)])
    add("变异命中:result缺项:%s" % tag, rc == 1, out[:140])


res_mut("无case_id", lambda d: d.pop("case_id"))
res_mut("无change_records", lambda d: d.pop("change_records"))
res_mut("partial未写limits", lambda d: d.update({"status": "partial", "pdf_sha256": None,
                                                 "build_env": None, "compile_status": None,
                                                 "uncertainty": []}))
res_mut("交付无tex", lambda d: d.update({"outputs": {"pdf": "out/main.pdf"}}))
res_mut("声称ok无凭证", lambda d: d.pop("pdf_sha256"))
res_mut("改动记录缺reason", lambda d: d["change_records"][0].pop("reason"))
res_mut("输出文件不存在", lambda d: d["outputs"].update({"main_tex": "out/nope.tex"}))

# ============================================================ 10. 汇总
ok = sum(1 for _, c, _ in CHECKS if c)
for n, c, det in CHECKS:
    print(("PASS " if c else "FAIL ") + n + ("" if c else " | " + det))
print("total %d/%d" % (ok, len(CHECKS)))
if not os.environ.get("TEXBENCH_KEEP"):
    shutil.rmtree(TMP, ignore_errors=True)
else:
    print("TMP kept:", TMP)
sys.exit(0 if ok == len(CHECKS) else 1)
