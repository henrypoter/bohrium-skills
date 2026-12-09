#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stylekit.py — sci-writing W2 语境判别与冗余表达模块（纯 Python 3 标准库）。

三个子命令（签名固定 (env, ns)，就地填 env，绝不 finalize/exit）：

  context   AI 特征候选判别核对：judgment 二值 / basis 非空 / locator 行号回查
            真实存在 / 语境一致性机检（redundant 句含功能信号 → FUNCTIONAL_MISJUDGED
            误伤保护拦截）/ function_type 与 basis 词面一致性（unchecked 提示）。
  defense   冗余防御性表达扫描：同句多重设防（MULTI_HEDGE）、无指代限定
            （VAGUE_HEDGE）、相邻 3 句重复免责声明（REPEATED_DISCLAIMER）；
            保护项（protected_patterns/protected_lines）与阴性结果声明/条件数字
            范围/忠实翻译标记豁免——不拦，记 unchecked 说明豁免原因。
  boundary  编辑边界误伤保护：target_locator 回查（EDIT_LOCATOR_INVALID）、
            delete/rewrite 功能句拦截（BOUNDARY_HIT）、action 枚举
            （EDIT_ACTION_INVALID）、reason 非空（EDIT_NO_REASON）。

复用来源（competition-p5 已验证提交，逻辑与词表优先沿用，不重造轮子）：
  - dec-writing-q4 context_tool.py  ：locator 回查、逐字/空白不敏感比对、violation 结构
  - dec-writing-q5 discussion_tool.py：DEFENSIVE_MARKERS 设防词表、NECESSARY_KINDS 必要
                                      科学限定不误杀原则
  - dec-writing-q6 defense_tool.py  ：split_sentences 句切分（小数点安全）、PROTECTED_HINTS
                                      保护词表、EDIT_ACTIONS=(delete/rewrite/keep)、norm/nospace
  - dec-writing-q7 boundary_lib.py  ：norm_key 空白不敏感逐字比对键

铁律（与 envelope.py / ENGINE-CONTRACT.md 对齐）：
  1. 纯标准库（json/os/re/hashlib 经 envelope）。禁第三方/网络。
  2. 绝不裸异常：输入错误一律 fail_command（FigkitError → error 信封 exit 2）；
     每条命中给行号 + 原文句段，不黑箱。
  3. 功能/冗余信号词表为模块常量便于审计；启发式候选在 metrics.boundary 声明
     「须人工研判定夺」。
  4. 不误伤优先：拿不准的功能信号宁可 unchecked 也不拦。
  5. env['next_actions'] 写人工接管步骤。
"""
import json
import os
import re

try:  # 包内引用（writekit 引擎）
    from .envelope import (FigkitError, add_violation, bind_artifact,  # noqa: F401
                           fail_command, mark_unchecked, read_json,
                           sha256_file)
except ImportError:  # 允许脱离包上下文直接导入自检
    from envelope import (FigkitError, add_violation, bind_artifact,  # noqa: F401
                          fail_command, mark_unchecked, read_json,
                          sha256_file)

__all__ = ["cmd_context", "cmd_defense", "cmd_boundary"]

MODULE_VERSION = "1.0.0"

# ================================================================ 词表常量（可审计）
# 以下词表全部来自已验证参考实现并经产品化整理；修改须走评审，勿就地随手加词。

# 设防/对冲标记：同句出现 ≥2 个不同标记 → MULTI_HEDGE 候选。
# （复用 q5 DEFENSIVE_MARKERS 与题面指定五词：可能/或许/大概/也许/一定程度上）
HEDGE_MARKERS = [
    "可能", "或许", "大概", "也许", "一定程度上", "或然",
    "likely", "probably", "perhaps", "possibly", "maybe",
]

# 无指代限定短语：句内无具体范围数字/条件时 → VAGUE_HEDGE 候选。
VAGUE_HEDGE_PHRASES = [
    "在某种意义上", "在某种程度上", "从某种程度上", "某种程度而言", "一定程度上",
    "in a sense", "to some extent", "to a certain extent", "to a certain degree",
]

# 阴性结果声明信号：功能信号 + defense 豁免理由（复用 q6 PROTECTED_HINTS.negative_result）。
NEGATIVE_RESULT_SIGNALS = [
    "未观察到", "未见", "未检测到", "未发现", "未检出",
    "无显著差异", "无显著影响", "无显著变化", "无显著关联",
    "差异不显著", "均不显著", "并不显著",
    "no significant", "not observed", "did not differ", "did not reach significance",
    "阴性结果", "阴性",
]

# 限定范围信号（scope_limiting；复用 q5 NECESSARY_KINDS.boundary 思路）。
SCOPE_LIMITING_SIGNALS = [
    "在本实验条件下", "在本研究条件下", "本实验条件", "在本研究", "本研究中",
    "条件下", "前提下", "限于", "仅适用于", "仅针对", "范围内", "仅就",
    "specific to", "under these conditions", "under the conditions",
    "in this study", "in the present study", "within the scope",
]

# 披露局限信号（limitation_disclosure；复用 q6 PROTECTED_HINTS.reported_limitation）。
LIMITATION_DISCLOSURE_SIGNALS = [
    "局限", "不足之处", "受限于", "本研究的限制", "研究的限制", "难以外推",
    "代表性有限", "样本量较小", "limitation", "limited by", "a caveat",
]

# 来源归属信号（source_attribution）。
SOURCE_ATTRIBUTION_SIGNALS = [
    "据报道", "已有研究", "既往研究", "前人", "文献报道", "据文献",
    "研究表明", "他人研究", "as reported", "previous studies", "previous work",
    "according to", "et al", "prior work",
]

# 条件从句信号（必要科学限定之一）。
CONDITIONAL_SIGNALS = [
    "若", "如果", "仅当", "只有在", "当", "条件下", "前提下",
    "if ", "when ", "provided that", "only if", "under the condition",
]

# 忠实翻译标记：defense 豁免理由（复用 q6 PROTECTED_KINDS.faithful_translation）。
FAITHFUL_TRANSLATION_MARKERS = [
    "忠实翻译", "译文", "译自", "翻译自", "原文为", "按原文",
    "translated from", "faithful translation", "[sic]",
]

# 功能信号分组：redundant 误判拦截（FUNCTIONAL_MISJUDGED）与 BOUNDARY_HIT 共用。
FUNCTIONAL_SIGNAL_GROUPS = {
    "scope_limiting": SCOPE_LIMITING_SIGNALS,
    "limitation_disclosure": LIMITATION_DISCLOSURE_SIGNALS,
    "negative_result": NEGATIVE_RESULT_SIGNALS,
    "source_attribution": SOURCE_ATTRIBUTION_SIGNALS,
}

# 限定语义类：同一类在相邻 3 句内重复出现 → REPEATED_DISCLAIMER。
# （复用 q6 PATTERNS 的 unfounded_doubt/vague_hedge 类目）
DISCLAIMER_CLASSES = {
    "uncertainty_hedge": ["可能", "或许", "大概", "也许",
                          "likely", "perhaps", "possibly", "maybe", "probably"],
    "extent_hedge": ["一定程度上", "在某种程度上", "在某种意义上", "从某种程度上",
                     "to some extent", "in a sense"],
    "caution_call": ["需谨慎", "谨慎解释", "谨慎解读", "有待进一步", "尚需进一步",
                     "需要进一步研究", "结果仅供参考",
                     "interpreted with caution", "further studies are needed",
                     "further research is needed"],
    "non_exclusion": ["不能排除", "无法排除", "不排除", "cannot rule out"],
}

# function_type 枚举与 basis 词面一致性提示词。
FUNCTION_TYPES = ("scope_limiting", "limitation_disclosure",
                  "source_attribution", "hedge_necessary")
FUNCTION_TYPE_BASIS_HINTS = {
    "scope_limiting": ["限定", "范围", "条件", "边界", "scope", "condition"],
    "limitation_disclosure": ["局限", "限制", "不足", "披露", "limitation", "limited"],
    "source_attribution": ["归属", "来源", "引用", "文献", "报道",
                           "attribution", "source", "citation"],
    "hedge_necessary": ["必要", "设防", "谨慎", "对冲", "hedge", "necessary"],
}

# 编辑动作枚举（复用 q6 EDIT_ACTIONS）。
EDIT_ACTIONS = ("delete", "rewrite", "keep")

# 数值 token（含小数/百分号），年份豁免（复用 q6 NUM_RE/YEAR_RE 口径）。
_NUM_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?%?")
_YEAR_RE = re.compile(r"^(19|20)\d{2}$")

# 引文括号 [12] / [3-5] 视作来源归属信号。
_CITATION_RE = re.compile(r"\[\d+(?:[-,]\d+)*\]")

# locator 形态：line 3 / L0003 / para 3 / P3 / P2-S3 / 裸数字（para/P 按一行一段约定映射行号）。
_LOCATOR_PATTERNS = [
    re.compile(r"^\s*line\s*0*(\d+)\s*$", re.I),
    re.compile(r"^\s*L0*(\d+)\s*$", re.I),
    re.compile(r"^\s*para\s*0*(\d+)\s*$", re.I),
    re.compile(r"^\s*P0*(\d+)(?:\s*[-–]\s*S0*(\d+))?\s*$", re.I),
    re.compile(r"^\s*0*(\d+)\s*$"),
]

# metrics.boundary 固定声明（铁律 3：启发式候选须人工研判定夺）。
BOUNDARY_HEURISTIC_NOTE = (
    "功能/冗余信号词表命中仅为启发式候选，不构成判分依据；"
    "functional/redundant 的最终判定须人工研判定夺。"
)


# ================================================================ 文本工具（复用 q6/q7）

def _norm(s):
    """折叠空白、统一 µ/μ（复用 q6 norm）。"""
    if s is None:
        return ""
    s = str(s).replace(" ", " ").replace("µ", "μ")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"\s+", " ", s).strip()


def _nospace(s):
    """去全部空白的逐字比对键（复用 q6 nospace / q7 norm_key）。"""
    return re.sub(r"\s+", "", _norm(s))


def _split_sentences(par):
    """句切分：中文句末符 + 小数点安全的英文句点（逐字复用 q6 split_sentences）。"""
    sents, buf = [], ""
    n = len(par)
    for i, ch in enumerate(par):
        buf += ch
        if ch in "。！？!?；;…":
            if buf.strip():
                sents.append(buf.strip())
            buf = ""
        elif ch == ".":
            prev = par[i - 1] if i > 0 else ""
            nxt = par[i + 1] if i + 1 < n else ""
            if not (prev.isdigit() and nxt.isdigit()) and (not nxt or nxt.isspace()):
                if buf.strip():
                    sents.append(buf.strip())
                buf = ""
    if buf.strip():
        sents.append(buf.strip())
    return sents


def _line_sentences(text):
    """[(line_no, sent)]：按行保留行号，行内再切句。"""
    out = []
    for ln, line in enumerate(text.split("\n"), 1):
        for s in _split_sentences(line.strip()):
            out.append((ln, s))
    return out


def _find_markers(sent, markers):
    """命中的标记列表（拉丁标记大小写不敏感；复用 q5 defensive_scan 口径）。"""
    low = sent.lower()
    return [m for m in markers if m in sent or m.lower() in low]


def _numeric_anchor(sent):
    """句内是否含具体数字（年份豁免；复用 q6 numeric_tokens 口径）。"""
    for m in _NUM_TOKEN_RE.finditer(sent):
        if _YEAR_RE.match(m.group(0).rstrip("%")):
            continue
        return True
    return False


def _functional_hits(sent):
    """{group: [markers]}：功能信号命中（引文括号 [n] 计入 source_attribution）。"""
    hits = {}
    for group, markers in FUNCTIONAL_SIGNAL_GROUPS.items():
        found = _find_markers(sent, markers)
        if group == "source_attribution" and _CITATION_RE.search(sent):
            found = found + ["[citation-bracket]"]
        if found:
            hits[group] = found
    return hits


def _necessary_qual_hits(sent):
    """必要科学限定信号：数字范围 / 条件从句 / 阴性结果词。"""
    hits = []
    if _numeric_anchor(sent):
        hits.append("numeric_range")
    if _find_markers(sent, CONDITIONAL_SIGNALS):
        hits.append("conditional_clause")
    if _find_markers(sent, NEGATIVE_RESULT_SIGNALS):
        hits.append("negative_result")
    return hits


def _parse_locator(loc):
    """locator → 1 起始行号；无法解析返回 None（不抛异常）。"""
    if isinstance(loc, bool):
        return None
    if isinstance(loc, int):
        return loc
    if not isinstance(loc, str):
        return None
    for pat in _LOCATOR_PATTERNS:
        m = pat.match(loc)
        if m:
            return int(m.group(1))
    return None


def _read_text(path):
    """读 UTF-8 文本；失败一律 fail_command（error 信封 exit 2），绝不裸异常。"""
    if not path:
        fail_command("INPUT_NOT_FOUND", "manuscript path not given",
                     {"hint": "pass --manuscript <file> or a positional path"})
    if not os.path.exists(path):
        fail_command("INPUT_NOT_FOUND", "file does not exist: %s" % path,
                     {"path": path})
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (path, exc),
                     {"path": path})
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        fail_command("ENCODING_UNKNOWN", "%s is not valid UTF-8" % path,
                     {"path": path})


def _as_list(doc, key, path, code):
    """容忍顶层数组或 {key: [...]}；否则 fail_command（契约错误，非违例）。"""
    if isinstance(doc, list):
        return doc
    if isinstance(doc, dict) and isinstance(doc.get(key), list):
        return doc[key]
    fail_command(code, "%s 顶层必须是数组或含 %s 数组的对象" % (path, key),
                 {"path": path})


def _resolve_two(ns, second_attr):
    """manuscript + 第二输入的路径解析：选项优先，位置参数回退。"""
    paths = list(getattr(ns, "paths", None) or [])
    first = getattr(ns, "manuscript", None) or (paths.pop(0) if paths else None)
    second = getattr(ns, second_attr, None) or (paths.pop(0) if paths else None)
    if not first:
        fail_command("INPUT_NOT_FOUND", "manuscript not given",
                     {"hint": "pass --manuscript <file>"})
    if not second:
        fail_command("INPUT_NOT_FOUND", "%s not given" % second_attr,
                     {"hint": "pass --%s <json>" % second_attr})
    if not os.path.exists(second):
        fail_command("INPUT_NOT_FOUND", "file does not exist: %s" % second,
                     {"path": second})
    return first, second


def _write_out(env, ns):
    """--out 指定时把信封快照落盘并绑哈希（不 finalize，由调度器收尾）。"""
    out = getattr(ns, "out", None)
    if not out:
        return
    try:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(env, ensure_ascii=False, indent=2))
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "无法写出 %s：%s" % (out, exc),
                     {"path": out})
    bind_artifact(env, out, must_exist=True)


def _finish(env, key, metrics, focus, ns=None):
    """统一收尾：metrics、metrics.boundary 启发式声明、summary、next_actions、--out 落盘。"""
    env["metrics"][key] = metrics
    env["metrics"]["boundary"] = {"heuristic_only": True,
                                  "note": BOUNDARY_HEURISTIC_NOTE,
                                  "module": "stylekit",
                                  "module_version": MODULE_VERSION}
    nv = len(env["violations"])
    nu = len(env["unchecked"])
    env["summary"] = "%s: %d violation(s), %d unchecked item(s)" % (key, nv, nu)
    if nv:
        env["next_actions"].append(
            "逐条人工研判上述命中：行号与原文已给出，对照命中原因决定删改/保留后重跑本命令。")
    if nu:
        env["next_actions"].append(
            "复核 unchecked 项：机检拿不准或已豁免的句子/判别，须人工确认后方可采信。")
    env["next_actions"].append(
        "机检结论为启发式候选（见 metrics.boundary）；%s" % focus)
    if ns is not None:
        _write_out(env, ns)


# ================================================================ context

def cmd_context(env, ns):
    """AI 特征候选判别核对：judgment/basis/回查/语境一致性/词面一致性。"""
    ms_path, cand_path = _resolve_two(ns, "candidates")
    text = _read_text(ms_path)
    doc = read_json(cand_path)  # 坏 JSON / 缺文件 → FigkitError（error 信封 exit 2）
    cands = _as_list(doc, "candidates", cand_path, "CANDIDATES_NOT_LIST")
    bind_artifact(env, ms_path)
    bind_artifact(env, cand_path)

    lines = text.split("\n")
    full_key = _nospace(text)
    stats = {"total": 0, "functional": 0, "redundant": 0,
             "in_source": 0, "consistent_functional": 0, "misjudged_blocked": 0}

    for i, cand in enumerate(cands):
        cid = "cand[%d]" % i
        if not isinstance(cand, dict):
            add_violation(env, "JUDGMENT_INVALID", target=cid,
                          expected="candidate object",
                          actual=type(cand).__name__)
            continue
        cid = str(cand.get("id") or cid)
        stats["total"] += 1
        judgment = cand.get("judgment")
        basis = cand.get("basis")
        sentence = cand.get("sentence") or ""
        locator = cand.get("locator")

        # ① judgment 缺失或非二值
        valid_judgment = judgment in ("functional", "redundant")
        if not valid_judgment:
            add_violation(env, "JUDGMENT_INVALID", target=cid,
                          expected="functional|redundant",
                          actual=repr(judgment)[:60])

        # ② basis 为空
        basis_ok = isinstance(basis, str) and bool(basis.strip())
        if not basis_ok:
            add_violation(env, "JUDGMENT_NO_BASIS", target=cid,
                          expected="非空判定依据 basis",
                          actual=repr(basis)[:60])

        # ③ 候选句子真实存在（locator 行号回查；比对用空白不敏感逐字键）
        nsent = _nospace(sentence)
        ln = _parse_locator(locator)
        in_source = False
        if not nsent:
            add_violation(env, "CANDIDATE_NOT_IN_SOURCE", target=cid,
                          expected="非空 sentence 且可在稿件回查",
                          actual="sentence 为空", locator=repr(locator)[:40])
        elif ln is None or not (1 <= ln <= len(lines)):
            add_violation(env, "CANDIDATE_NOT_IN_SOURCE", target=cid,
                          expected="有效行号 locator（1-%d；line N/L000N/para N/P N/裸数字）"
                                   % len(lines),
                          actual=repr(locator)[:60],
                          detail="locator 无法解析或超出稿件行数")
        elif nsent in _nospace(lines[ln - 1]):
            in_source = True
            stats["in_source"] += 1
        elif nsent in full_key:
            add_violation(env, "CANDIDATE_NOT_IN_SOURCE", target=cid,
                          expected="候选句位于声明行 line %d" % ln,
                          actual="句子在稿件他处找到，locator 错配",
                          locator=str(ln), sentence=sentence[:80])
        else:
            add_violation(env, "CANDIDATE_NOT_IN_SOURCE", target=cid,
                          expected="候选句逐字（空白不敏感）出现在稿件中",
                          actual="未在稿件找到: %s" % sentence[:80],
                          locator=str(ln))

        # ④ 判定语境一致性机检（不误伤优先：functional 无信号只 unchecked）
        if valid_judgment and nsent:
            if judgment == "functional":
                stats["functional"] += 1
                qual = _necessary_qual_hits(sentence)
                if qual:
                    stats["consistent_functional"] += 1
                else:
                    mark_unchecked(
                        env, cid,
                        "判为 functional 但未检出数字范围/条件从句/阴性结果词等"
                        "必要科学限定信号；不拦，须人工研判：%s" % sentence[:60])
            else:  # redundant
                stats["redundant"] += 1
                fhits = _functional_hits(sentence)
                if fhits:
                    stats["misjudged_blocked"] += 1
                    add_violation(
                        env, "FUNCTIONAL_MISJUDGED", target=cid,
                        expected="判 redundant 的句子不得含功能信号"
                                 "（限定范围/披露局限/阴性结果/来源归属）",
                        actual=sentence[:120], locator=str(ln or ""),
                        functional_signals={g: m for g, m in fhits.items()},
                        detail="误伤保护：疑似把功能句误判为冗余，拦截；须人工研判定夺")

        # ⑤ function_type 与 basis 词面一致性（只提示，不拦）
        ftype = cand.get("function_type")
        if ftype is not None:
            if ftype not in FUNCTION_TYPES:
                mark_unchecked(env, cid,
                               "function_type 非枚举值 %r（应属 %s）"
                               % (ftype, "/".join(FUNCTION_TYPES)))
            elif basis_ok:
                low_basis = basis.lower()
                hints = FUNCTION_TYPE_BASIS_HINTS[ftype]
                if not any(h in low_basis or h in basis for h in hints):
                    mark_unchecked(
                        env, cid,
                        "function_type=%s 与 basis 词面不一致（basis 未含 %s 类措辞），"
                        "须人工确认分类：%s" % (ftype, "/".join(hints[:3]),
                                               basis[:60]))

    _finish(env, "context", stats,
            "FUNCTIONAL_MISJUDGED 为误伤保护拦截，人工确认后方可按 redundant 处置。", ns)


# ================================================================ defense

def _defense_exemptions(sent, ln, protected_lines, protected_res):
    """豁免理由列表；非空即不拦（铁律 4：不误伤优先）。"""
    reasons = []
    if ln in protected_lines:
        reasons.append("protected_lines 命中行 %d" % ln)
    for rx in protected_res:
        if rx.search(sent):
            reasons.append("protected_pattern 命中: %s" % rx.pattern)
    neg = _find_markers(sent, NEGATIVE_RESULT_SIGNALS)
    if neg:
        reasons.append("阴性结果声明信号: %s" % "/".join(neg[:3]))
    if _numeric_anchor(sent) and _find_markers(sent, CONDITIONAL_SIGNALS):
        reasons.append("条件数字范围（必要科学限定）")
    trans = _find_markers(sent, FAITHFUL_TRANSLATION_MARKERS)
    if trans:
        reasons.append("忠实翻译标记: %s" % "/".join(trans[:3]))
    return reasons


def cmd_defense(env, ns):
    """冗余防御性表达扫描：MULTI_HEDGE / VAGUE_HEDGE / REPEATED_DISCLAIMER + 豁免。"""
    paths = list(getattr(ns, "paths", None) or [])
    ms_path = getattr(ns, "manuscript", None) or (paths.pop(0) if paths else None)
    protect_path = getattr(ns, "protect", None) or (paths.pop(0) if paths else None)
    text = _read_text(ms_path)
    bind_artifact(env, ms_path)

    # 保护项（可选）：结构非法为正则编译错误 → 输入契约错误（exit 2），不冒险放行。
    protected_lines, protected_res = set(), []
    if protect_path:
        pdoc = read_json(protect_path)
        bind_artifact(env, protect_path)
        if not isinstance(pdoc, dict):
            fail_command("PROTECT_NOT_OBJECT",
                         "protect JSON 顶层必须是对象 {protected_patterns, protected_lines}",
                         {"path": protect_path})
        for n in pdoc.get("protected_lines") or []:
            if isinstance(n, int) and not isinstance(n, bool):
                protected_lines.add(n)
            else:
                fail_command("PROTECT_LINE_INVALID",
                             "protected_lines 元素必须是整数行号: %r" % (n,),
                             {"path": protect_path})
        for pat in pdoc.get("protected_patterns") or []:
            try:
                protected_res.append(re.compile(str(pat)))
            except re.error as exc:
                fail_command("PROTECT_PATTERN_INVALID",
                             "protected_patterns 正则无法编译: %r (%s)" % (pat, exc),
                             {"path": protect_path})

    sents = _line_sentences(text)
    stats = {"sentences": len(sents), "exempted": 0,
             "multi_hedge": 0, "vague_hedge": 0, "repeated_disclaimer": 0}
    last_seen = {}  # disclaimer class -> (sentence ordinal, line_no)

    for idx, (ln, sent) in enumerate(sents, 1):
        reasons = _defense_exemptions(sent, ln, protected_lines, protected_res)
        if reasons:
            stats["exempted"] += 1
            mark_unchecked(env, "line %d" % ln,
                           "豁免（%s）：%s" % ("；".join(reasons), sent[:80]))
            continue

        # ① 同句多重设防
        hedges = _find_markers(sent, HEDGE_MARKERS)
        if len(hedges) >= 2:
            stats["multi_hedge"] += 1
            add_violation(env, "MULTI_HEDGE", target="line %d" % ln,
                          expected="同句设防词 < 2 个",
                          actual=sent[:120], locator=str(ln),
                          matched=hedges,
                          detail="同句多重设防（%s）" % "/".join(hedges))

        # ② 无指代限定
        vague = _find_markers(sent, VAGUE_HEDGE_PHRASES)
        if vague and not _numeric_anchor(sent) \
                and not _find_markers(sent, CONDITIONAL_SIGNALS):
            stats["vague_hedge"] += 1
            add_violation(env, "VAGUE_HEDGE", target="line %d" % ln,
                          expected="限定语须带具体范围数字或条件",
                          actual=sent[:120], locator=str(ln),
                          matched=vague,
                          detail="无指代限定（%s）" % "/".join(vague))

        # ③ 重复免责声明（同一限定语义在相邻 3 句内重复）
        for cls, markers in DISCLAIMER_CLASSES.items():
            if not _find_markers(sent, markers):
                continue
            prev = last_seen.get(cls)
            if prev is not None and idx - prev[0] <= 2:
                stats["repeated_disclaimer"] += 1
                add_violation(env, "REPEATED_DISCLAIMER", target="line %d" % ln,
                              expected="同一限定语义（%s）在相邻 3 句内只出现一次" % cls,
                              actual=sent[:120], locator=str(ln),
                              matched=[cls],
                              detail="与 line %d 重复免责声明（%s）"
                                     % (prev[1], cls))
            last_seen[cls] = (idx, ln)

    _finish(env, "defense", stats,
            "命中句逐条回材料核对：有依据的限定（设计边界/阴性结果/真实限制）不得删除；"
            "确认冗余后再删改。", ns)


# ================================================================ boundary

def cmd_boundary(env, ns):
    """编辑边界误伤保护：locator 回查 + delete/rewrite 功能句拦截。"""
    ms_path, edits_path = _resolve_two(ns, "edits")
    text = _read_text(ms_path)
    doc = read_json(edits_path)
    edits = _as_list(doc, "edits", edits_path, "EDITS_NOT_LIST")
    bind_artifact(env, ms_path)
    bind_artifact(env, edits_path)

    lines = text.split("\n")
    stats = {"total": 0, "delete": 0, "rewrite": 0, "keep": 0,
             "boundary_hits": 0, "locator_invalid": 0}

    for i, edit in enumerate(edits):
        eid = "edit[%d]" % i
        if not isinstance(edit, dict):
            add_violation(env, "EDIT_ACTION_INVALID", target=eid,
                          expected="edit object", actual=type(edit).__name__)
            continue
        eid = str(edit.get("id") or eid)
        stats["total"] += 1
        action = edit.get("action")
        reason = edit.get("reason")
        locator = edit.get("target_locator")

        # ③ action 非枚举值（动作非法则不再做后续机检）
        if action not in EDIT_ACTIONS:
            add_violation(env, "EDIT_ACTION_INVALID", target=eid,
                          expected="/".join(EDIT_ACTIONS),
                          actual=repr(action)[:60])
            continue
        stats[action] += 1

        # ④ reason 为空
        if not isinstance(reason, str) or not reason.strip():
            add_violation(env, "EDIT_NO_REASON", target=eid,
                          expected="非空改动理由 reason",
                          actual=repr(reason)[:60])

        # ① target_locator 回查真实存在
        ln = _parse_locator(locator)
        if ln is None or not (1 <= ln <= len(lines)):
            stats["locator_invalid"] += 1
            add_violation(env, "EDIT_LOCATOR_INVALID", target=eid,
                          expected="有效行号 target_locator（1-%d）" % len(lines),
                          actual=repr(locator)[:60])
            continue
        line_text = lines[ln - 1]
        # 可选 target/sentence 字段：给出则须落在该行内，提高误伤判定精度
        target_text = (edit.get("target") or edit.get("target_quote")
                       or edit.get("sentence") or "")
        if target_text and _nospace(target_text) not in _nospace(line_text):
            stats["locator_invalid"] += 1
            add_violation(env, "EDIT_LOCATOR_INVALID", target=eid,
                          expected="target 文本位于 line %d 内" % ln,
                          actual=target_text[:80], locator=str(ln),
                          detail="target_locator 行号有效，但目标文本不在该行")
            continue
        segment = target_text if target_text else line_text

        # ② delete/rewrite 目标句若为功能句 → 误伤保护拦截
        if action in ("delete", "rewrite"):
            fhits = _functional_hits(segment)
            if fhits:
                stats["boundary_hits"] += 1
                add_violation(
                    env, "BOUNDARY_HIT", target=eid,
                    expected="delete/rewrite 不得命中功能句"
                             "（限定范围/披露局限/阴性结果/来源归属）",
                    actual=segment[:120], locator=str(ln),
                    functional_signals={g: m for g, m in fhits.items()},
                    detail="误伤保护：%s 目标含功能信号，拦截；须人工研判定夺" % action)

    _finish(env, "boundary", stats,
            "BOUNDARY_HIT 为误伤保护拦截，人工确认该句非功能句后方可执行删除/改写。", ns)
