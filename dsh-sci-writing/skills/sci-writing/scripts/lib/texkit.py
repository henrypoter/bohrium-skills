#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""texkit.py — sci-writing W3 LaTeX 工程 + W4 术语库 命令内核（纯 Python 3 标准库）。

四个子命令（签名固定 (env, ns)，就地填 env，绝不 finalize/exit）：

  texlint   LaTeX 源码静态核对：环境配对 ENV_UNBALANCED / 花括号 BRACE_UNBALANCED /
            数学定界符 MATH_DELIMITER_MISMATCH（$ 奇数、$$ 未闭合、\[ 无 \]）/
            展示公式缺 label 的 EQ_LABEL_MISSING（unchecked 提示）。
            注释行（% 起，\% 除外）、\verb 与 verbatim 类环境不参与配对。
  texdiag   编译日志首错诊断：解析 ! 错误链 + l.<n> 锚点 + 文件栈，
            输出 first_error{line,message,file}、error_class 分类、fixplan 修复计划；
            无 ! 错误仅有 undefined references/citations 警告 → pass + unchecked；
            日志不可识别 → unchecked 不崩。只解析日志，绝不调用 TeX 编译器。
  texenv    命令 vs 宏包一致性：PACKAGE_MISSING（如用 \includegraphics 未引 graphicx）/
            PACKAGE_CONFLICT / PACKAGE_ORDER（hyperref 加载顺序）/
            DEPRECATED（\bf 等旧命令、epsfig 等弃用宏包 → unchecked 提示）。
  terms     中英术语库核对：TERM_INCONSISTENT（同 zh 多 en）/
            TERM_VIOLATION（文中出现非术语库规定的英文写法）/
            TERM_NO_EVIDENCE（条目缺证据，unchecked）+ 中英混排统计入 metrics。

复用来源（已验证提交，逻辑移植并适配信封协议）：
  - 环境/括号/数学定界符配对、注释与 verbatim 屏蔽、token 扫描
      ← competition-p5/dec-writing-q2/submission/scripts/tex_source.py
  - 日志错误分类 + 修复计划（classify/fixplan 的离线部分）
      ← competition-p5/dec-writing-q2/submission/scripts/latex_tool.py
  - 文本归一化（破折号/全角空白）、别名合法写法集合
      ← competition-p5/dec-writing-q8/submission/scripts/termlib_lib.py + evidence_tool.py

铁律：仅标准库（json/re/os）；绝不裸异常（输入问题一律 FigkitError → 错误信封 exit 2）；
每条命中给 文件+行号；映射表/冲突表/弃用表/日志分类表全部模块常量，便于审计。
"""
import json
import os
import re

try:  # 包内引用（writekit 引擎）
    from .envelope import (FigkitError, add_violation, mark_unchecked,
                           fail_command, read_json, bind_artifact, sha256_file)
except ImportError:  # 允许脱离包上下文直接调试
    from envelope import (FigkitError, add_violation, mark_unchecked,
                          fail_command, read_json, bind_artifact, sha256_file)

__all__ = ["cmd_texlint", "cmd_texdiag", "cmd_texenv", "cmd_terms",
           "COMMAND_PACKAGE_MAP", "ENV_PACKAGE_MAP", "PACKAGE_CONFLICTS",
           "PACKAGE_ORDER_PAIRS", "PACKAGE_LAST_RULES", "DEPRECATED_PACKAGES",
           "DEPRECATED_COMMANDS", "LOG_CLASS_RULES"]

MODULE_VERSION = "1.0.0"

# ================================================================ 模块常量（可审计）

# 内容不参与配对的 verbatim 类环境（← tex_source.py）
VERBATIM_ENVS = {"verbatim", "verbatim*", "lstlisting", "minted", "filecontents",
                 "filecontents*", "Verbatim", "luacode", "directlua", "comment"}

# 带编号（不带星）的展示数学环境：EQ_LABEL_MISSING 只核对这些
NUMBERED_MATH_ENVS = {"equation", "align", "gather", "multline", "flalign", "eqnarray"}

# 常用命令 -> 提供它的宏包。值为列表时任一加载即视为满足（← tex_source.py 的
# command_packages 思路，内置为常量便于审计）。
COMMAND_PACKAGE_MAP = {
    "\\includegraphics": "graphicx",
    "\\graphicspath": "graphicx",
    "\\rotatebox": "graphicx",
    "\\resizebox": "graphicx",
    "\\toprule": "booktabs",
    "\\midrule": "booktabs",
    "\\bottomrule": "booktabs",
    "\\cmidrule": "booktabs",
    "\\href": "hyperref",
    "\\url": ["hyperref", "url"],
    "\\hypersetup": "hyperref",
    "\\textcolor": ["xcolor", "color"],
    "\\colorbox": ["xcolor", "color"],
    "\\definecolor": ["xcolor", "color"],
    "\\citep": "natbib",
    "\\citet": "natbib",
    "\\citeyear": "natbib",
    "\\eqref": "amsmath",
    "\\dfrac": "amsmath",
    "\\tfrac": "amsmath",
    "\\operatorname": "amsmath",
    "\\DeclareMathOperator": "amsmath",
    "\\text": "amsmath",
    "\\mathbb": ["amssymb", "amsfonts"],
    "\\mathfrak": ["amssymb", "amsfonts"],
    "\\boldsymbol": ["bm", "amsbsy"],
    "\\multirow": "multirow",
    "\\captionsetup": "caption",
    "\\subcaption": "subcaption",
    "\\subfloat": "subfig",
    "\\sisetup": "siunitx",
    "\\si": "siunitx",
    "\\SI": "siunitx",
    "\\num": "siunitx",
    "\\lstset": "listings",
    "\\lstinline": "listings",
    "\\includepdf": "pdfpages",
    "\\printbibliography": "biblatex",
    "\\addbibresource": "biblatex",
    "\\cref": "cleveref",
    "\\Cref": "cleveref",
    "\\todonotes": "todonotes",
    "\\todo": "todonotes",
}

# 环境 -> 宏包（\begin{X} 用了但没引包）
ENV_PACKAGE_MAP = {
    "align": "amsmath", "align*": "amsmath",
    "gather": "amsmath", "gather*": "amsmath",
    "multline": "amsmath", "multline*": "amsmath",
    "flalign": "amsmath", "flalign*": "amsmath",
    "equation*": "amsmath", "split": "amsmath", "cases": "amsmath",
    "proof": "amsthm",
    "tabularx": "tabularx",
    "longtable": "longtable",
    "tikzpicture": "tikz",
    "lstlisting": "listings",
    "minted": "minted",
    "subcaption": "subcaption",
    "algorithm": ["algorithm", "algorithm2e"],
    "algorithmic": ["algorithmic", "algorithmicx"],
}

# 已知宏包冲突对：(a, b, 说明)
PACKAGE_CONFLICTS = [
    ("natbib", "biblatex", "两套引文系统互斥：全文统一用 natbib(\\citep/\\citet) 或 biblatex(\\printbibliography)"),
    ("subfigure", "subcaption", "subfigure 已废弃且与 subcaption 抢 \\subfloat 命名：统一到 subcaption"),
    ("color", "xcolor", "xcolor 是 color 的超集，同载易 Option clash：只保留 xcolor"),
    ("enumerate", "enumitem", "enumerate 宏包与 enumitem 重定义同一套列表接口：只保留 enumitem"),
    ("algorithmic", "algorithmicx", "两套算法伪码接口冲突：统一到 algorithmicx(algpseudocode)"),
    ("babel", "polyglossia", "babel(pdfLaTeX) 与 polyglossia(XeLaTeX/LuaLaTeX) 互斥"),
    ("inputenc", "fontspec", "fontspec(XeLaTeX/LuaLaTeX) 下不得再用 inputenc"),
    ("amssymb", "fourier", "fourier 自带全套数学符号，与 amssymb 同载字形冲突"),
]

# 显式加载顺序对：first 必须先于 then 加载。
PACKAGE_ORDER_PAIRS = [
    ("hyperref", "cleveref", "cleveref 必须在 hyperref 之后加载，否则 \\cref 链接丢失"),
    ("hyperref", "glossaries", "glossaries 必须在 hyperref 之后加载，否则术语超链接失效"),
    ("amsmath", "mathtools", "mathtools 依赖并扩展 amsmath，须在其后加载"),
]

# 「必须最后加载」规则：then 之后只允许 exceptions 再出现（经典：hyperref 压轴）。
PACKAGE_LAST_RULES = [
    {"then": "hyperref",
     "exceptions": ["cleveref", "glossaries", "bookmark", "hypcap"],
     "note": "hyperref 之后加载其他宏包易丢超链接/书签：把 %s 移到 hyperref 之前"},
]

# 弃用宏包 -> 现代替代（unchecked 提示，不拦截）
DEPRECATED_PACKAGES = {
    "epsfig": "graphicx（\\includegraphics）",
    "psfig": "graphicx（\\includegraphics）",
    "subfigure": "subcaption（\\subcaptionbox/subfigure 环境）",
    "times": "newtxtext+newtxmath 或 mathptmx",
    "mathptm": "mathptmx 或 newtxtext+newtxmath",
    "doublespace": "setspace",
    "fancyheadings": "fancyhdr",
    "a4wide": "geometry",
}

# 弃用/旧式命令 -> 现代写法（unchecked 提示，不拦截）
DEPRECATED_COMMANDS = {
    "bf": "\\textbf{}（正文）/ \\mathbf{}（数学）",
    "it": "\\textit{} / \\mathit{}",
    "rm": "\\textrm{} / \\mathrm{}",
    "sf": "\\textsf{} / \\mathsf{}",
    "tt": "\\texttt{} / \\mathtt{}",
    "sc": "\\textsc{}",
    "sl": "\\textsl{}",
    "cal": "\\mathcal{}（且需数学模式）",
    "over": "\\frac{...}{...}（\\over 是 plain TeX 原语，与 amsmath 冲突）",
    "atop": "\\binom{...}{...} 或 \\genfrac",
    "choose": "\\binom{...}{...}",
    "centerline": "\\centering 或 center 环境",
}

# 日志错误分类规则：(正则, error_class, 修复建议)，按序首个命中生效。
LOG_CLASS_RULES = [
    (r"Undefined control sequence", "undefined_control_sequence",
     "命令未定义：核对拼写；若为宏包命令，在导言区补 \\usepackage{提供包}；"
     "若为自定义命令，补 \\newcommand 定义"),
    (r"LaTeX Error: Environment (\S+) undefined", "environment_undefined",
     "环境未定义：补引入提供该环境的宏包（如 amsmath），或 \\newenvironment 定义"),
    (r"Missing \$ inserted|Display math should end with|\$\\?\$", "missing_math_delimiter",
     "数学定界符不配对：核对 $...$ / \\[...\\] 是否成对；文本下划线要写 \\_"),
    (r"Package (\S+) Error", "package_error",
     "宏包内部报错：核对宏包选项与用法；常见为选项冲突或与加载顺序相关"),
    (r"Undefined references|Reference .* undefined|Rerun to get", "undefined_reference",
     "引用未定义：补 \\label 或再跑一轮编译让 .aux 收敛"),
    (r"Citation .* undefined", "undefined_citation",
     "文献引用未定义：核对 bib 键名，运行 bibtex/biber 后重编译"),
    (r"Runaway argument", "runaway_argument",
     "参数失控：多为 { 未闭合或环境缺 \\end；先跑 texlint 核对配对"),
    (r"File `[^']+' not found|cannot (?:open|find)|No file \S+", "file_not_found",
     "文件缺失：核对 \\input/\\includegraphics 的路径、大小写与扩展名"),
    (r"Extra \}|Missing \{|Extra alignment tab", "brace_mismatch",
     "花括号/对齐符不配对：先跑 texlint 的 BRACE_UNBALANCED 定位"),
    (r"Double subscript|Double superscript", "double_script",
     "重复上下标：用 {} 分组，如 x^{a}_{b}"),
    (r"Overfull", "overfull",
     "Overfull 盒溢出：宽表改 p{} 列宽/longtable 跨页，长公式 align 拆行；禁止缩放掩盖"),
]
LOG_CLASS_DEFAULT = ("latex_error",
                     "按错误消息人工定位根因；修复首个错误后重编译，级联错误通常随之消失")

# ================================================================ 基础工具

_CJK_RE = re.compile(r"[一-鿿]")
_LATIN_TOKEN_RE = re.compile(r"[a-z]+")


def _read_text(path, what="file"):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s (%s): %s" % (path, what, exc),
                     {"path": path, "what": what})


def _require_path(value, what, must_exist=True):
    """参数必填 + 存在性核对；失败一律 FigkitError（错误信封 exit 2）。"""
    if not value:
        fail_command("USAGE_ERROR", "missing required argument --%s" % what,
                     {"what": what})
    if must_exist and not os.path.exists(value):
        fail_command("INPUT_NOT_FOUND", "%s does not exist: %s" % (what, value),
                     {"path": value, "what": what})
    return value


def _first_positional(ns):
    paths = getattr(ns, "paths", None) or []
    return paths[0] if paths else None


def _norm(s):
    """归一化：破折号统一、全角/不换行空格转普通空格、压缩连续空白（← termlib_lib.norm）。"""
    if s is None:
        return ""
    t = str(s)
    for k in ("–", "—", "−", "‐", "‑"):
        t = t.replace(k, "-")
    t = t.replace("　", " ").replace(" ", " ")
    return re.sub(r"\s+", " ", t).strip()


def _tokens(s):
    """英文 token 流（小写、连字符拆分），供术语比对。"""
    return _LATIN_TOKEN_RE.findall(_norm(s).lower().replace("-", " "))


# ---------------------------------------------------------------- 源码预处理

def _strip_comments(text):
    r"""去 % 注释（保留换行与列位置，\% 不算注释）。← tex_source.strip_comments"""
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


def _mask_inline_verb(line):
    r"""同行 \verb<d>...<d> 内容替换为空格（花括号/定界符不参与配对）。"""
    res = list(line)
    i, n = 0, len(line)
    while i < n:
        if line.startswith("\\verb", i):
            j = i + 5
            if j < n and line[j] == "*":
                j += 1
            if j < n and not line[j].isalnum():
                delim = line[j]
                k = line.find(delim, j + 1)
                if k == -1:
                    k = n - 1
                for p in range(i, k + 1):
                    res[p] = " "
                i = k + 1
                continue
        i += 1
    return "".join(res)


def _mask_verbatim_envs(lines):
    r"""清空 verbatim 类环境体（保留行结构与 \begin/\end 行）。← tex_source.mask_verbatim"""
    out = list(lines)
    i = 0
    while i < len(out):
        m = re.search(r"\\begin\{([^}]*)\}", out[i])
        if m and m.group(1) in VERBATIM_ENVS:
            env = re.escape(m.group(1))
            end_re = re.compile(r"\\end\{" + env + r"\}")
            j = i
            head = out[i][:m.end()]
            while j < len(out):
                if j != i and end_re.search(out[j]):
                    break
                out[j] = head if j == i else ""
                j += 1
            if j < len(out):
                mm = end_re.search(out[j])
                out[j] = head + " " + out[j][mm.start():] if j == i else out[j][mm.start():]
            i = j
        i += 1
    return out


def _preprocess(text):
    """返回去注释、屏蔽 \verb 与 verbatim 环境体后的行列表（行号与原文一致）。"""
    lines = [_mask_inline_verb(l) for l in _strip_comments(text)]
    return _mask_verbatim_envs(lines)


def _scan_tokens(lines):
    """逐行扫描：命令、环境 begin/end、花括号深度、$ / $$ 数学切换、\\[ \\( 定界符。
    ← tex_source.scan_tokens，扩展区分 $$ 与单 $。"""
    events = {"cmds": [], "envs": [], "braces": [], "math": [], "delims": []}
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
                            events["envs"].append((idx, i + 1, name, m.group(1)))
                            i += m.end()
                            continue
                    i = j
                    continue
                if nxt in "()[]":
                    events["delims"].append((idx, i + 1, "\\" + nxt))
                # \{ \} \$ \% \& \_ 等转义字符不参与配对
                i += 2
                continue
            if c == "$":
                if i + 1 < n and line[i + 1] == "$":
                    events["math"].append((idx, i + 1, "$$"))
                    i += 2
                else:
                    events["math"].append((idx, i + 1, "$"))
                    i += 1
                continue
            if c == "{":
                events["braces"].append((idx, i + 1, +1))
            elif c == "}":
                events["braces"].append((idx, i + 1, -1))
            i += 1
    return events


def _collect_tex_files(source, project=None):
    """从 main.tex 出发递归收 \\input/\\include/\\subfile（相对包含文件目录与 project 解析）。
    返回 (有序去重文件列表, 未解析引用[(行, 名, 所在文件)])。"""
    order, seen, unresolved = [], set(), []

    def resolve(fname, base_dir):
        roots = [base_dir]
        if project:
            roots.append(project)
        for root in roots:
            if not root:
                continue
            for cand in (os.path.join(root, fname),
                         os.path.join(root, fname + ".tex")):
                if os.path.exists(cand):
                    return os.path.abspath(cand)
        return None

    stack = [os.path.abspath(source)]
    while stack:
        f = stack.pop()
        if f in seen:
            continue
        seen.add(f)
        order.append(f)
        text = _read_text(f, "tex source")
        for idx, line in enumerate(_preprocess(text), start=1):
            for m in re.finditer(r"\\(input|include|subfile|subfileinclude)\s*\{([^}]*)\}", line):
                fname = m.group(2).strip()
                if not fname or fname.startswith("http"):
                    continue
                hit = resolve(fname, os.path.dirname(f))
                if hit:
                    stack.append(hit)
                else:
                    unresolved.append((idx, fname, f))
    return order, unresolved


def _parse_usepackages(lines):
    r"""[(line, pkg, opts)]，含 \usepackage 与 \RequirePackage。← tex_source.parse_usepackages"""
    out = []
    for idx, line in enumerate(lines, start=1):
        for m in re.finditer(r"\\(?:usepackage|RequirePackage)\s*(?:\[([^\]]*)\])?\s*\{([^}]*)\}", line):
            for pkg in m.group(2).split(","):
                pkg = pkg.strip()
                if pkg:
                    out.append((idx, pkg, m.group(1) or ""))
    return out


def _parse_defines(lines):
    """源内 \\newcommand/\\def 等定义的命令名集合（自定义命令不报 PACKAGE_MISSING）。"""
    out = set()
    pat = r"\\(?:newcommand|renewcommand|providecommand|DeclareRobustCommand|DeclareMathOperator|NewDocumentCommand|RenewDocumentCommand)\s*\{?\\([A-Za-z@]+)"
    for line in lines:
        for m in re.finditer(pat, line):
            out.add(m.group(1))
        for m in re.finditer(r"\\(?:def|let|gdef|xdef)\s*\\([A-Za-z@]+)", line):
            out.add(m.group(1))
    return out


def _env_spans(events):
    """按栈配对环境，返回 [(env, begin_line, end_line)]（按名配对，容忍不配对）。"""
    spans, stack = [], []
    for (ln, col, kind, env) in events["envs"]:
        if kind == "begin":
            stack.append((ln, env))
        else:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][1] == env:
                    s_ln, s_env = stack.pop(i)
                    spans.append((s_env, s_ln, ln))
                    break
    return spans


def _has_ref_pattern(per_file_lines):
    """工程内是否出现 \\ref/\\eqref 等引用模式。"""
    for lines in per_file_lines.values():
        for line in lines:
            if re.search(r"\\(ref|eqref|autoref|pageref|cref|Cref)\s*\{", line):
                return True
    return False


def _pkg_satisfied(req, loaded):
    if isinstance(req, str):
        req = [req]
    return any(p in loaded for p in req)


def _pkg_label(req):
    return req if isinstance(req, str) else "/".join(req)


def _persist_detail(env, ns, extra):
    """--out 落盘详细报告（命令自己拥有该文件），并 bind 进 artifacts。"""
    out = getattr(ns, "out", None)
    if not out:
        return
    detail = {"command": env["command"], "status": env["status"],
              "metrics": env["metrics"], "violations": env["violations"],
              "unchecked": env["unchecked"]}
    detail.update(extra or {})
    try:
        d = os.path.dirname(os.path.abspath(out))
        if d:
            os.makedirs(d, exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(detail, fh, ensure_ascii=False, indent=2)
        bind_artifact(env, out, must_exist=True)
    except OSError as exc:
        mark_unchecked(env, "out_file", "详细报告写入失败 %s: %s" % (out, exc))


# ================================================================ texlint

def _lint_environment(env, path, events):
    """环境配对：\\begin{X} 无 \\end{X} 或顺序错 → ENV_UNBALANCED。← tex_source 同名逻辑"""
    stack = []
    for (ln, col, kind, name) in events["envs"]:
        if kind == "begin":
            stack.append((ln, name))
            continue
        if not stack:
            add_violation(env, "ENV_UNBALANCED", target=path, locator=str(ln),
                          expected="\\begin{%s}" % name,
                          actual="\\end{%s} 没有配对的 \\begin" % name,
                          hint="补 \\begin{%s} 或删除多余 \\end" % name)
            continue
        b_ln, b_env = stack.pop()
        if b_env != name:
            add_violation(env, "ENV_UNBALANCED", target=path, locator=str(b_ln),
                          expected="\\end{%s}" % b_env,
                          actual="\\begin{%s}(行 %d) 被 \\end{%s}(行 %d) 闭合"
                                 % (b_env, b_ln, name, ln),
                          hint="先闭合内层环境；常见原因是漏写 \\end{%s}" % b_env)
    for (ln, name) in stack:
        add_violation(env, "ENV_UNBALANCED", target=path, locator=str(ln),
                      expected="\\end{%s}" % name,
                      actual="\\begin{%s} 没有配对的 \\end" % name,
                      hint="补 \\end{%s}（Runaway argument / Environment X on input line Y 多由此引起）" % name)


def _lint_braces(env, path, events):
    """花括号平衡 → BRACE_UNBALANCED（注释、\\verb、verbatim 环境已屏蔽）。"""
    open_stack = []
    for (ln, col, d) in events["braces"]:
        if d > 0:
            open_stack.append((ln, col))
        else:
            if not open_stack:
                add_violation(env, "BRACE_UNBALANCED", target=path, locator=str(ln),
                              expected="配对的 { }",
                              actual="多余的 } (列 %d)" % col,
                              hint="核对前文 { 是否已闭合；Missing { inserted / Extra } 常由此级联")
            else:
                open_stack.pop()
    if open_stack:
        ln, col = open_stack[0]
        add_violation(env, "BRACE_UNBALANCED", target=path, locator=str(ln),
                      expected="配对的 { }",
                      actual="%d 个 { 未闭合（首个在列 %d）" % (len(open_stack), col),
                      hint="Runaway argument? 的根因多为 { 未闭合；逐行核对命令参数")


def _lint_math(env, path, events):
    """数学定界符 → MATH_DELIMITER_MISMATCH：$ 奇数 / $$ 未闭合 / \\[ 无 \\] / \\( 无 \\)。"""
    singles = [(ln, col) for (ln, col, k) in events["math"] if k == "$"]
    doubles = [(ln, col) for (ln, col, k) in events["math"] if k == "$$"]
    if len(singles) % 2:
        ln, col = singles[-1]
        add_violation(env, "MATH_DELIMITER_MISMATCH", target=path, locator=str(ln),
                      expected="偶数个 $（行内数学成对）",
                      actual="$ 计数为奇数，最后未闭合 $ 在列 %d" % col,
                      hint="Missing $ inserted. 的根因：数学内容未进数学模式，或 $ 少了一半")
    if len(doubles) % 2:
        ln, col = doubles[-1]
        add_violation(env, "MATH_DELIMITER_MISMATCH", target=path, locator=str(ln),
                      expected="偶数个 $$（展示数学成对）",
                      actual="$$ 计数为奇数，最后未闭合 $$ 在列 %d" % col,
                      hint="补成对 $$，或改用 \\[...\\] / equation 环境")
    stacks = {}
    for (ln, col, d) in events["delims"]:
        if d == "\\(":
            stacks.setdefault("(", []).append((ln, col))
        elif d == "\\)":
            if stacks.get("("):
                stacks["("].pop()
            else:
                add_violation(env, "MATH_DELIMITER_MISMATCH", target=path, locator=str(ln),
                              expected="\\( 先于 \\)", actual="\\) 无配对 \\(", hint="补 \\(")
        elif d == "\\[":
            stacks.setdefault("[", []).append((ln, col))
        elif d == "\\]":
            if stacks.get("["):
                stacks["["].pop()
            else:
                add_violation(env, "MATH_DELIMITER_MISMATCH", target=path, locator=str(ln),
                              expected="\\[ 先于 \\]", actual="\\] 无配对 \\[", hint="补 \\[")
    for k, v in stacks.items():
        for (ln, col) in v:
            add_violation(env, "MATH_DELIMITER_MISMATCH", target=path, locator=str(ln),
                          expected="\\%s 配对的 \\%s" % (k, ")" if k == "(" else "]"),
                          actual="\\%s 未闭合 (列 %d)" % (k, col),
                          hint="补 \\%s" % (")" if k == "(" else "]"))


def _lint_equation_labels(env, path, events, doc_has_refs):
    """带编号展示公式环境无 \\label 且文中存在引用模式 → EQ_LABEL_MISSING（unchecked）。"""
    if not doc_has_refs:
        return 0
    label_lines = [ln for (ln, col, name) in events["cmds"] if name == "label"]
    n_flag = 0
    for (name, s_ln, e_ln) in _env_spans(events):
        if name not in NUMBERED_MATH_ENVS:
            continue
        if any(s_ln <= ln <= e_ln for ln in label_lines):
            continue
        n_flag += 1
        mark_unchecked(env, "EQ_LABEL_MISSING",
                       "%s:%d %s 环境（行 %d-%d）无 \\label，而文中存在 \\ref/\\eqref 引用模式；"
                       "人工确认该公式是否应可引用" % (path, s_ln, name, s_ln, e_ln))
    return n_flag


def cmd_texlint(env, ns):
    """LaTeX 源码静态核对：环境/花括号/数学定界符配对 + 展示公式 label 提示。"""
    source = _require_path(getattr(ns, "source", None) or _first_positional(ns),
                           "source (main.tex)")
    project = getattr(ns, "project", None)
    if project and not os.path.isdir(project):
        fail_command("INPUT_NOT_FOUND", "project dir does not exist: %s" % project,
                     {"path": project})
    bind_artifact(env, source, must_exist=True)

    files, unresolved = _collect_tex_files(source, project)
    for (ln, fname, holder) in unresolved:
        mark_unchecked(env, "INPUT_MISSING",
                       "%s:%d \\input/\\include 引用的 %s 未找到（相对 %s 与 project 均不存在），"
                       "该文件未参与核对" % (holder, ln, fname, os.path.dirname(holder)))

    per_file = {}
    n_eq_flag = 0
    for f in files:
        lines = _preprocess(_read_text(f, "tex source"))
        ev = _scan_tokens(lines)
        per_file[f] = lines
        _lint_environment(env, f, ev)
        _lint_braces(env, f, ev)
        _lint_math(env, f, ev)
    doc_has_refs = _has_ref_pattern(per_file)
    for f in files:
        ev = _scan_tokens(per_file[f])
        n_eq_flag += _lint_equation_labels(env, f, ev, doc_has_refs)

    env["metrics"].update({
        "files_scanned": files,
        "n_files": len(files),
        "unresolved_inputs": len(unresolved),
        "env_unbalanced": sum(1 for v in env["violations"] if v["code"] == "ENV_UNBALANCED"),
        "brace_unbalanced": sum(1 for v in env["violations"] if v["code"] == "BRACE_UNBALANCED"),
        "math_delimiter_mismatch": sum(1 for v in env["violations"]
                                       if v["code"] == "MATH_DELIMITER_MISMATCH"),
        "eq_label_unchecked": n_eq_flag,
        "doc_has_ref_pattern": doc_has_refs,
    })
    if env["violations"]:
        env["next_actions"] += [
            "按 violations 中 file+locator(行号) 逐条修复配对问题，修复后重跑 texlint",
            "配对类错误是编译级联报错的头号根因：先修首个 ENV/BRACE 问题再重编译比对",
        ]
    else:
        env["next_actions"].append(
            "静态配对全过；仍建议用真实 TeX 引擎编译一次，并用 texdiag 解析日志确认无运行时错误")
    if n_eq_flag:
        env["next_actions"].append(
            "人工确认 unchecked 中 EQ_LABEL_MISSING 列出的公式是否需要编号与 \\label")
    _persist_detail(env, ns, {"files": files})


# ================================================================ texdiag

def _log_file_events(text):
    """扫描日志括号文件栈：返回 [(char_offset, 'push'/'pop', path)]。"""
    events = []
    stack = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "(":
            m = re.match(r"\(([^\s()]+)", text[i:])
            if m:
                tok = m.group(1)
                if "/" in tok or re.search(r"\.(tex|sty|cls|clo|bib|aux|def|cfg|fd)$", tok):
                    stack.append(tok)
                    events.append((i, "push", tok))
                    i += 1 + len(tok)
                    continue
            i += 1
        elif c == ")":
            if stack:
                events.append((i, "pop", stack.pop()))
            i += 1
        else:
            i += 1
    return events


def _log_file_at(events, pos):
    """重放文件栈事件到 pos，返回当前最内层文件（日志换行截断路径时尽力而为）。"""
    stack = []
    for (off, op, tok) in events:
        if off >= pos:
            break
        if op == "push":
            stack.append(tok)
        elif stack:
            stack.pop()
    return stack[-1] if stack else None


def _classify_log_error(message):
    for pat, cls, sug in LOG_CLASS_RULES:
        if re.search(pat, message):
            return cls, sug
    return LOG_CLASS_DEFAULT


def _parse_log_errors(text):
    """解析 ! 错误链：每条 {index, message, line, file, cascade}。
    首个 ! 错误即首个真实错误，其后标记为级联（修复根因后级联通常消失）。"""
    lines = text.split("\n")
    offsets = []
    off = 0
    for l in lines:
        offsets.append(off)
        off += len(l) + 1
    fevents = _log_file_events(text)
    errors = []
    for idx, line in enumerate(lines):
        message = None
        lineno, file_at = None, None
        m = re.match(r"^!\s+(.*)$", line)
        if m:
            message = m.group(1).strip()
            # 前向最多 12 行找 l.<n> 锚点
            for j in range(idx + 1, min(idx + 13, len(lines))):
                lm = re.match(r"^l\.(\d+)\s*(.*)$", lines[j])
                if lm:
                    lineno = int(lm.group(1))
                    break
            file_at = _log_file_at(fevents, offsets[idx])
        else:
            # -file-line-error 格式：./main.tex:42: message
            fm = re.match(r"^(\.?[\w./\\-]+\.(?:tex|sty|cls)):(\d+):\s*(.*)$", line)
            if fm and re.search(r"error|Error|Undefined|Missing", fm.group(3)):
                message = fm.group(3).strip()
                lineno = int(fm.group(2))
                file_at = fm.group(1)
        if message is None:
            continue
        cls, sug = _classify_log_error(message)
        errors.append({"index": len(errors), "message": message, "line": lineno,
                       "log_line": idx + 1, "file": file_at,
                       "error_class": cls, "suggestion": sug,
                       "cascade": bool(errors)})
    return errors


def _parse_log_warnings(text):
    warns = {"undefined_references": [], "undefined_citations": [],
             "overfull_hbox": [], "rerun": False}
    for m in re.finditer(r"LaTeX Warning: Reference `([^']+)' (?:on page \d+ )?undefined"
                         r"(?: on input line (\d+))?", text):
        warns["undefined_references"].append(
            {"key": m.group(1), "line": int(m.group(2)) if m.group(2) else None})
    for m in re.finditer(r"LaTeX Warning: Citation `([^']+)'.*undefined", text):
        warns["undefined_citations"].append({"key": m.group(1)})
    for m in re.finditer(r"Overfull \\hbox \(([\d.]+)pt too wide\)", text):
        warns["overfull_hbox"].append({"pt": float(m.group(1))})
    warns["rerun"] = bool(re.search(r"Rerun to get|There were undefined references", text))
    return warns


def cmd_texdiag(env, ns):
    """编译日志首错诊断：first_error 定位 + 分类 + 修复计划（不调用编译器）。"""
    log = _require_path(getattr(ns, "log", None) or _first_positional(ns),
                        "log (compile log)")
    source = getattr(ns, "source", None)
    bind_artifact(env, log, must_exist=True)
    if source:
        _require_path(source, "source")
        bind_artifact(env, source, must_exist=True)

    text = _read_text(log, "compile log")
    errors = _parse_log_errors(text)
    warnings = _parse_log_warnings(text)

    if not errors and not any([warnings["undefined_references"], warnings["undefined_citations"],
                               warnings["overfull_hbox"], warnings["rerun"]]):
        if not re.search(r"This is (pdf|e-?)?TeX|LaTeX2e|!|Warning", text):
            mark_unchecked(env, "log_parse",
                           "日志不含可识别的 TeX 错误/警告/引擎标记，可能不是编译日志；未做解析")
            env["metrics"].update({"errors_total": 0, "first_error": None, "fixplan": []})
            env["next_actions"].append("人工确认 --log 指向的是 TeX 引擎 stdout/log 文件")
            _persist_detail(env, ns, {})
            return

    first_error = None
    if errors:
        fe = errors[0]
        first_error = {"line": fe["line"], "message": fe["message"],
                       "file": fe["file"], "error_class": fe["error_class"]}
        if source and fe["line"]:
            src_lines = _read_text(source, "tex source").split("\n")
            if 1 <= fe["line"] <= len(src_lines):
                first_error["source_line"] = src_lines[fe["line"] - 1].strip()[:200]
        add_violation(env, "COMPILE_ERROR",
                      target=fe["file"] or log,
                      locator=str(fe["line"]) if fe["line"] else str(fe["log_line"]),
                      expected="compile without error",
                      actual=fe["message"][:160],
                      error_class=fe["error_class"],
                      hint=fe["suggestion"])

    fixplan = [{"error": e["message"][:160], "line": e["line"], "file": e["file"],
                "error_class": e["error_class"], "suggestion": e["suggestion"],
                "cascade": e["cascade"]} for e in errors]

    env["metrics"].update({
        "errors_total": len(errors),
        "cascade_suppressed": sum(1 for e in errors if e["cascade"]),
        "first_error": first_error,
        "error_classes": {cls: sum(1 for e in errors if e["error_class"] == cls)
                          for cls in sorted({e["error_class"] for e in errors})},
        "fixplan": fixplan,
        "warnings": {k: (len(v) if isinstance(v, list) else v)
                     for k, v in warnings.items()},
    })

    if not errors:
        for w in warnings["undefined_references"]:
            mark_unchecked(env, "UNDEFINED_REFERENCE",
                           "引用 `%s' 未定义（日志行锚 %s）：补 \\label 或重跑编译"
                           % (w["key"], w["line"]))
        for w in warnings["undefined_citations"]:
            mark_unchecked(env, "UNDEFINED_CITATION",
                           "文献 `%s' 未定义：核对 bib 键并运行 bibtex/biber" % w["key"])
        if warnings["overfull_hbox"]:
            mark_unchecked(env, "OVERFULL_HBOX",
                           "%d 处 Overfull \\hbox（最大 %.1fpt）：人工核对版式"
                           % (len(warnings["overfull_hbox"]),
                              max(w["pt"] for w in warnings["overfull_hbox"])))
        env["next_actions"].append(
            "无致命错误；按 unchecked 提示处理警告后重编译一轮让交叉引用收敛")
    else:
        env["next_actions"] += [
            "先修 first_error（%s，%s:%s），级联错误（%d 条）通常随根因消失；修后重编译再跑 texdiag"
            % (first_error["error_class"], first_error["file"] or log,
               first_error["line"], len(errors) - 1),
            "按 metrics.fixplan 顺序逐条处理；undefined control sequence 先核宏包引入或拼写",
        ]
    _persist_detail(env, ns, {"errors": errors})


# ================================================================ texenv

def _env_command_vs_package(env, path, events, lines, loaded, defines):
    """命令/环境 vs 宏包映射 → PACKAGE_MISSING。"""
    seen = set()
    for (ln, col, name) in events["cmds"]:
        key = "\\" + name
        if key not in COMMAND_PACKAGE_MAP or name in defines:
            continue
        req = COMMAND_PACKAGE_MAP[key]
        if _pkg_satisfied(req, loaded) or (key, path) in seen:
            continue
        seen.add((key, path))
        add_violation(env, "PACKAGE_MISSING", target=path, locator=str(ln),
                      expected="\\usepackage{%s}" % _pkg_label(req),
                      actual="使用了 %s（由 %s 提供）但未加载" % (key, _pkg_label(req)),
                      hint="在导言区加 \\usepackage{%s}；若已加载仍报 Undefined control sequence，"
                           "检查是否被其他宏包同名命令覆盖" % _pkg_label(req))
    for (ln, col, kind, name) in events["envs"]:
        if kind != "begin" or name not in ENV_PACKAGE_MAP:
            continue
        req = ENV_PACKAGE_MAP[name]
        if _pkg_satisfied(req, loaded) or (name, path) in seen:
            continue
        seen.add((name, path))
        add_violation(env, "PACKAGE_MISSING", target=path, locator=str(ln),
                      expected="\\usepackage{%s}" % _pkg_label(req),
                      actual="使用了环境 %s（由 %s 提供）但未加载" % (name, _pkg_label(req)),
                      hint="在导言区加 \\usepackage{%s}" % _pkg_label(req))


def _env_conflicts_and_order(env, all_packages):
    """宏包冲突 → PACKAGE_CONFLICT；加载顺序 → PACKAGE_ORDER。"""
    first = {}   # pkg -> (order, line, file)
    for (o, ln, pkg, opts, f) in all_packages:
        first.setdefault(pkg, (o, ln, f))
    for (a, b, note) in PACKAGE_CONFLICTS:
        if a in first and b in first:
            o, ln, f = first[b]
            add_violation(env, "PACKAGE_CONFLICT", target=f, locator=str(ln),
                          expected="只保留 %s 或 %s 之一" % (a, b),
                          actual="宏包冲突：%s 与 %s 同工程加载" % (a, b),
                          hint=note)
    for (a, b, note) in PACKAGE_ORDER_PAIRS:
        if a in first and b in first and first[a][0] > first[b][0]:
            o, ln, f = first[b]
            add_violation(env, "PACKAGE_ORDER", target=f, locator=str(ln),
                          expected="%s 先于 %s 加载" % (a, b),
                          actual="%s 先于 %s 加载" % (b, a),
                          hint=note)
    for rule in PACKAGE_LAST_RULES:
        tgt = rule["then"]
        if tgt not in first:
            continue
        exc = set(rule.get("exceptions", []))
        for (o, ln, pkg, opts, f) in all_packages:
            if o > first[tgt][0] and pkg not in exc:
                add_violation(env, "PACKAGE_ORDER", target=f, locator=str(ln),
                              expected="%s 在 %s 之前加载" % (pkg, tgt),
                              actual="%s 在 %s 之后加载" % (pkg, tgt),
                              hint=rule["note"] % pkg)
                break


def _env_deprecated(env, all_packages, per_file):
    """弃用宏包/旧式命令 → DEPRECATED（unchecked 提示，不拦）。"""
    for (o, ln, pkg, opts, f) in all_packages:
        if pkg in DEPRECATED_PACKAGES:
            mark_unchecked(env, "DEPRECATED",
                           "%s:%d 弃用宏包 %s：改用 %s" % (f, ln, pkg, DEPRECATED_PACKAGES[pkg]))
    for f, (lines, events) in per_file.items():
        for (ln, col, name) in events["cmds"]:
            if name in DEPRECATED_COMMANDS:
                mark_unchecked(env, "DEPRECATED",
                               "%s:%d 旧式命令 \\%s：改用 %s"
                               % (f, ln, name, DEPRECATED_COMMANDS[name]))


def cmd_texenv(env, ns):
    """命令 vs 宏包一致性 / 宏包冲突与加载顺序 / 弃用项提示。"""
    source = _require_path(getattr(ns, "source", None) or _first_positional(ns),
                           "source (main.tex)")
    project = getattr(ns, "project", None)
    if project and not os.path.isdir(project):
        fail_command("INPUT_NOT_FOUND", "project dir does not exist: %s" % project,
                     {"path": project})
    bind_artifact(env, source, must_exist=True)

    files, _unresolved = _collect_tex_files(source, project)
    all_packages = []
    per_file = {}
    defines = set()
    for f in files:
        lines = _preprocess(_read_text(f, "tex source"))
        ev = _scan_tokens(lines)
        per_file[f] = (lines, ev)
        defines |= _parse_defines(lines)
        for (ln, pkg, opts) in _parse_usepackages(lines):
            all_packages.append((len(all_packages), ln, pkg, opts, f))
    loaded = {p[2] for p in all_packages}

    for f, (lines, ev) in per_file.items():
        _env_command_vs_package(env, f, ev, lines, loaded, defines)
    _env_conflicts_and_order(env, all_packages)
    _env_deprecated(env, all_packages, per_file)

    n_dep = sum(1 for u in env["unchecked"] if u["item"] == "DEPRECATED")
    env["metrics"].update({
        "files_scanned": files,
        "packages_loaded": [{"line": ln, "package": pkg, "options": opts, "file": f}
                            for (o, ln, pkg, opts, f) in all_packages],
        "package_missing": sum(1 for v in env["violations"] if v["code"] == "PACKAGE_MISSING"),
        "package_conflict": sum(1 for v in env["violations"] if v["code"] == "PACKAGE_CONFLICT"),
        "package_order": sum(1 for v in env["violations"] if v["code"] == "PACKAGE_ORDER"),
        "deprecated_hints": n_dep,
    })
    if env["violations"]:
        env["next_actions"].append(
            "按 violations 补 \\usepackage / 消除冲突 / 调整加载顺序后重跑 texenv + 编译验证")
    else:
        env["next_actions"].append(
            "命令-宏包一致性通过；编译时若仍报 Undefined control sequence，用 texdiag 解析日志")
    if n_dep:
        env["next_actions"].append(
            "unchecked 中 DEPRECATED 共 %d 处：按提示迁移到现代写法（不影响本次通过）" % n_dep)
    _persist_detail(env, ns, {})


# ================================================================ terms

def _termlib_load(path):
    """加载并校验术语库 JSON：[{zh, en, aliases?, evidence?}]。"""
    data = read_json(path, required=True)
    if not isinstance(data, list):
        fail_command("TERMLIB_SCHEMA",
                     "termlib must be a JSON array of {zh, en, aliases?, evidence?}: %s" % path,
                     {"path": path})
    for i, e in enumerate(data):
        if not isinstance(e, dict) or not _norm(e.get("zh")) or not _norm(e.get("en")):
            fail_command("TERMLIB_SCHEMA",
                         "termlib entry #%d must have non-empty 'zh' and 'en': %r" % (i, e),
                         {"path": path, "index": i})
        if "aliases" in e and not isinstance(e["aliases"], list):
            fail_command("TERMLIB_SCHEMA",
                         "termlib entry #%d 'aliases' must be an array" % i,
                         {"path": path, "index": i})
    return data


def _term_scan_line_tokens(text):
    """英文 token 流带行号：[(token, line_no)]。"""
    stream = []
    for ln, line in enumerate(text.split("\n"), start=1):
        low = _norm(line).lower().replace("-", " ")
        for m in _LATIN_TOKEN_RE.finditer(low):
            stream.append((m.group(), ln))
    return stream


def cmd_terms(env, ns):
    """中英术语库一致性：库内一致 / 全文写法核对 / 证据完备 / 混排统计。"""
    manuscript = _require_path(getattr(ns, "manuscript", None) or _first_positional(ns),
                               "manuscript")
    termlib_path = _require_path(getattr(ns, "termlib", None), "termlib")
    entries = _termlib_load(termlib_path)
    bind_artifact(env, manuscript, must_exist=True)
    bind_artifact(env, termlib_path, must_exist=True)

    text = _read_text(manuscript, "manuscript")
    norm_text = _norm(text).lower()
    stream = _term_scan_line_tokens(text)

    # ① 库内一致：同一 zh 对应多个不同 en → TERM_INCONSISTENT
    by_zh = {}
    for i, e in enumerate(entries):
        by_zh.setdefault(_norm(e["zh"]).lower(), []).append((i, e))
    canonical = {}
    n_inconsistent = 0
    for zh_key, occ in by_zh.items():
        ens = {}
        for (i, e) in occ:
            ens.setdefault(_norm(e["en"]).lower(), []).append(i)
        canonical[zh_key] = occ[0][1]
        if len(ens) > 1:
            n_inconsistent += 1
            add_violation(env, "TERM_INCONSISTENT", target=termlib_path,
                          locator="entries %s" % [i for i, _ in occ],
                          expected="同一 zh 唯一 en 写法",
                          actual="%s 对应多个英文写法: %s"
                                 % (occ[0][1]["zh"], sorted({e["en"] for i, e in occ})),
                          hint="合并为一条并把其余写法并入 aliases")

    # ③ 证据完备：缺 evidence → TERM_NO_EVIDENCE（unchecked）
    n_no_evid = 0
    for i, e in enumerate(entries):
        evd = e.get("evidence")
        ok = isinstance(evd, dict) and _norm(evd.get("source")) and _norm(evd.get("locator"))
        if not ok:
            n_no_evid += 1
            mark_unchecked(env, "TERM_NO_EVIDENCE",
                           "termlib entry #%d（%s → %s）缺 evidence{source, locator}，"
                           "该术语来源不可回溯" % (i, e.get("zh"), e.get("en")))

    # ② 全文扫描：术语在用（zh 出现或合法英文出现）时，出现非规定的近似英文写法 → TERM_VIOLATION
    # 判定（合法写法集合 = en + aliases 的 token 元组）：滑窗长度 = 规范 en 的 token 数，
    # 窗口末 token 与规范 en 末 token（中心词）相同、且 token 重叠 ≥ ceil(n/2)、
    # 且窗口不属于【任何】术语的合法写法（跨术语豁免，如 "deep learning" 不误伤
    # "reinforcement learning"）→ 非规定写法；一个违规窗口只归到重叠度最高的一条术语。
    term_specs = []
    global_allowed = set()
    for zh_key, e in canonical.items():
        canon_tokens = tuple(_tokens(e["en"]))
        if not canon_tokens:
            continue
        allowed = {canon_tokens}
        for al in e.get("aliases") or []:
            at = tuple(_tokens(al))
            if at:
                allowed.add(at)
        global_allowed |= allowed
        term_specs.append({"zh_key": zh_key, "entry": e, "canon": canon_tokens,
                           "allowed": allowed})
    # 合法写法命中计数 + 活跃判定
    n_active = n_zh_hits = n_en_hits = 0
    for spec in term_specs:
        n = len(spec["canon"])
        if n == 1:
            hits = sum(1 for (tok, _ln) in stream if (tok,) in spec["allowed"])
        else:
            hits = sum(1 for i in range(0, len(stream) - n + 1)
                       if tuple(t for (t, _) in stream[i:i + n]) in spec["allowed"])
        spec["legal_hits"] = hits
        spec["zh_present"] = spec["zh_key"] in norm_text
        spec["active"] = spec["zh_present"] or hits > 0
        if spec["active"]:
            n_active += 1
            n_zh_hits += int(spec["zh_present"])
            n_en_hits += hits
    # 违规窗口探测（n>=2 才能做近似判定；单词术语的非规定写法不可判，跳过）
    variants = {}  # (term_zh_key, window) -> first_line
    for n in sorted({len(s["canon"]) for s in term_specs}):
        if n < 2:
            continue
        cands = [s for s in term_specs if s["active"] and len(s["canon"]) == n]
        if not cands:
            continue
        for i in range(0, len(stream) - n + 1):
            win = tuple(t for (t, _) in stream[i:i + n])
            if win in global_allowed:
                continue
            best, best_ov = None, 0
            for s in cands:
                canon = s["canon"]
                need = -(-len(canon) // 2)  # ceil(n/2)
                if win[-1] != canon[-1]:
                    continue
                ov = len(set(win) & set(canon))
                if ov >= need and ov > best_ov:
                    best, best_ov = s, ov
            if best is not None and (best["zh_key"], win) not in variants:
                variants[(best["zh_key"], win)] = stream[i][1]
    for (zh_key, win), ln in sorted(variants.items(), key=lambda kv: kv[1]):
        e = canonical[zh_key]
        add_violation(env, "TERM_VIOLATION", target=manuscript, locator=str(ln),
                      expected=e["en"],
                      actual="%s（术语表规定 %s → %s%s）"
                             % (" ".join(win), e["zh"], e["en"],
                                "，合法别名 %s" % (e.get("aliases") or []) if e.get("aliases") else ""),
                      term=e["zh"],
                      hint="全文统一为术语表写法 %s" % e["en"])

    # ④ 中英混排一致性统计
    cjk = len(_CJK_RE.findall(text))
    latin = len(stream)
    env["metrics"].update({
        "terms_total": len(entries),
        "terms_unique_zh": len(by_zh),
        "terms_active_in_manuscript": n_active,
        "term_inconsistent": n_inconsistent,
        "term_no_evidence": n_no_evid,
        "term_violations": sum(1 for v in env["violations"] if v["code"] == "TERM_VIOLATION"),
        "zh_term_present": n_zh_hits,
        "en_legal_occurrences": n_en_hits,
        "cjk_chars": cjk,
        "latin_words": latin,
        "mixed_zh_en": bool(cjk and latin),
        "latin_per_cjk": round(latin / cjk, 4) if cjk else None,
    })
    if env["violations"]:
        env["next_actions"] += [
            "TERM_VIOLATION 按 locator 行号把非规定英文写法改为术语表 en/aliases，改后重跑 terms",
            "TERM_INCONSISTENT 先在术语库内归并同 zh 条目（保留一种 en，其余进 aliases）",
        ]
    else:
        env["next_actions"].append("术语核对通过；新增术语时同步补 evidence{source, locator}")
    if n_no_evid:
        env["next_actions"].append(
            "%d 条术语缺 evidence：人工回溯来源补 {source, locator}" % n_no_evid)
    _persist_detail(env, ns, {"terms_checked": len(entries)})
