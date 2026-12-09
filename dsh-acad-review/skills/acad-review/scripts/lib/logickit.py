#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""logickit.py — acad-review R3 论证逻辑审查内核（纯 Python 3 标准库）。

四个子命令（签名固定 (env, ns)，由 revkit.py 调度）：

  cmd_claims     主张抽取核对（覆盖率 CLAIM_UNCOVERED）、作者/引用/假设三分
                 （CLAIM_TYPE_MISMATCH）、限定条件保留（QUALIFIER_DROPPED）、
                 证据支撑（EVIDENCE_MISSING / EVIDENCE_SOURCE_UNCLEAR /
                 STRENGTH_MISMATCH）、章节一致性（PROMISE_UNDELIVERED /
                 ABSTRACT_BODY_MISMATCH）
  cmd_logic      推理链完整性：结论跳跃 LOGIC_LEAP、循环论证
                 CIRCULAR_REASONING、以偏概全 OVERGENERALIZATION、缺对照推断
                 MISSING_CONTROL、相关当因果 CORRELATION_AS_CAUSATION
  cmd_sevcheck   严重度分级核对：SEVERITY_BASIS_MISSING / SEVERITY_MISMATCH /
                 SEVERITY_INFLATED（一律 major 的分布失真提示）
  cmd_compliance 学术规范核查：COMPLIANCE_ITEM_MISSING /
                 DATA_AVAILABILITY_MISSING / ETHICS_APPROVAL_MISSING /
                 COI_MISSING

复用来源（已验证赛题提交，逻辑改写为信封风格）：
  - 主张抽取/三分分类、严重度分布失真检测
      ← competition-p5/dec-review-q3/submission/scripts/review_tool.py
        （cmd_claims / cmd_sevcheck，63/63 bench）
  - 结论提示词+引文标记的推理链候选探测、规范声明关键词组核查
      ← competition-p5/dec-review-q1/submission/scripts/review_tool.py
        （cmd_logic 409-429 行 / cmd_compliance 432-465 行）

铁律：
  1. 纯标准库（json/re/os/hashlib/unicodedata），禁第三方、禁网络。
  2. 绝不裸异常：输入/环境问题一律 FigkitError；每条命中带行号 + 原文句段。
  3. 逻辑判定用词表/结构标记比对（结论提示词×推理标记×引文标记×词元重叠），
     不凭单一关键词；所有命中均为「候选」，须人工研判（见 boundary）。
  4. env['next_actions'] 写人工接管步骤。
"""
import json
import os
import re
import unicodedata

from .envelope import (FigkitError, add_violation, bind_artifact,  # noqa: F401
                       fail_command, mark_unchecked, read_json)

MODULE_VERSION = "1.0.0"

__all__ = ["cmd_claims", "cmd_logic", "cmd_sevcheck", "cmd_compliance"]


# ================================================================ 基础工具

def _norm(s):
    """NFKC 归一 + 去空白/标点，供包含与重叠比对。"""
    s = unicodedata.normalize("NFKC", str(s or ""))
    return re.sub(r"[^0-9A-Za-z一-鿿]+", "", s)


def _bigrams(s):
    n = _norm(s)
    if len(n) < 2:
        return {n} if n else set()
    return {n[i:i + 2] for i in range(len(n) - 1)}


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def _similar(a, b, threshold=0.35):
    """两句是否指向同一内容：归一化包含 或 字符 2-gram Jaccard 达标。"""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return False
    if na in nb or nb in na:
        return True
    return _jaccard(_bigrams(a), _bigrams(b)) >= threshold


def _read_text(path, what):
    if not path:
        fail_command("INPUT_NOT_FOUND", "%s path is required" % what, {"what": what})
    if not os.path.exists(path):
        fail_command("INPUT_NOT_FOUND", "%s does not exist" % path, {"path": path})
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


def _pick(ns, name):
    """选项参数优先，其次位置参数 ns.paths[0]。"""
    v = getattr(ns, name, None)
    if v:
        return v
    paths = getattr(ns, "paths", None) or []
    return paths[0] if paths else None


def _write_report(env, ns, report):
    """report 落盘（--out 优先，其次 --outdir/<cmd>_report.json）并哈希绑定。"""
    out = getattr(ns, "out", None)
    if not out:
        outdir = getattr(ns, "outdir", None)
        if outdir:
            try:
                os.makedirs(outdir, exist_ok=True)
            except OSError as exc:
                fail_command("OUTPUT_UNWRITABLE",
                             "cannot create outdir %s: %s" % (outdir, exc),
                             {"outdir": outdir})
            out = os.path.join(outdir, "%s_report.json" % env["command"])
    if not out:
        return None
    try:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write %s: %s" % (out, exc),
                     {"path": out})
    bind_artifact(env, out, must_exist=True)
    env["metrics"]["report"] = out
    return out


# ================================================================ 句子模型

_HEADING_RE = re.compile(
    r"^\s*#{0,6}\s*(?:\d+[\.、]\s*)?"
    r"(摘要|abstract|引言|introduction|前言|材料与方法|方法|methods?|"
    r"结果|results?|讨论|discussion|结论|conclusions?|声明|参考文献|references?)"
    r"([\s:：].*)?$", re.I)

_SECTION_MAP = {
    "摘要": "摘要", "abstract": "摘要",
    "引言": "引言", "introduction": "引言", "前言": "引言",
    "材料与方法": "方法", "方法": "方法", "methods": "方法", "method": "方法",
    "结果": "结果", "results": "结果", "result": "结果",
    "讨论": "讨论", "discussion": "讨论",
    "结论": "结论", "conclusions": "结论", "conclusion": "结论",
    "声明": "其他", "参考文献": "参考文献", "references": "参考文献",
}


def _sentences(text):
    """逐行切句，返回 [{line, section, text}]；行号 1 起，诚实可回链。"""
    out = []
    section = "其他"
    for ln, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        m = _HEADING_RE.match(line)
        if m:
            section = _SECTION_MAP.get(m.group(1).lower(), m.group(1))
            rest = (m.group(2) or "").lstrip(" :：").strip()
            if not rest:
                continue
            line = rest
        for part in re.split(r"(?<=[。！？!?；;])\s*", line):
            part = part.strip().lstrip("#* \t")
            if len(_norm(part)) >= 6:
                out.append({"line": ln, "section": section, "text": part})
    return out


# ================================================================ 词表/结构标记
# 判定均为「词表×结构标记」联合，不凭单一关键词。

# 作者主张标记（复用 q3 _AUTHOR_RE，收紧为「主语+报告动词」结构）
_AUTHOR_RE = re.compile(
    r"(我们|本研究|本文|本实验|本工作|本课题)[^。；;]{0,25}"
    r"(表明|发现|证明|证实|提出|显示|得出|揭示)|"
    r"(结果|数据|实验)(表明|显示|证明|提示)")
# 引用标记（复用 q3 _CITED_RE + q1 CITATION_PATTERNS）
_CITED_RE = re.compile(
    r"\[\s*\d+(?:\s*[-,–]\s*\d+)*\s*\]|"
    r"[（(][^（）()]{0,40}(?:19|20)\d{2}[a-z]?[^（）()]{0,15}[）)]|"
    r"(等|et\s+al)\s*[（(\[]", re.I)
_REPORT_VERB_RE = re.compile(r"表明|报道|指出|显示|发现|证实|证明|提示|认为")
# 假设情形标记（复用 q3 _HYP_RE；「可能」仅在无作者标记时计入，见 _classify）
_HYP_RE = re.compile(r"假设|假定|倘若|如果|若\s|若这|或许|hypothes|suppose|assuming", re.I)
# 限定条件词
_QUALIFIER_RE = re.compile(
    r"在[^，。；;]{2,20}(条件|人群|范围|情境|样本|模型|体系|尺度|浓度|剂量)?(下|中|内)|"
    r"初步|提示|可能|或许|一定程度上|某种程度上|大约|有望|倾向于|限于|仅在|"
    r"preliminary|may|might|suggests?", re.I)
# 强表述词（与证据强度比对，识别「结论超出数据」）
_STRONG_RE = re.compile(
    r"证明|证实|首次|必然|显著(改善|提高|提升|降低|减少|增强|优于)|"
    r"彻底解决|完全消除|根治|definitive|conclusive|proves?", re.I)
# 结论提示词（复用 q1 CONCLUSION_CUES，排除「表明/提示」以免误杀结果描述）
_CONCL_CUE_RE = re.compile(r"因此|所以|由此可见|综上|据此|总之|因而|故而|"
                           r"thus|therefore|hence", re.I)
# 中间推理步骤标记
_REASON_RE = re.compile(r"因为|由于|基于|根据|结合|考虑到|结果|数据|实验|发现|"
                        r"表明|显示|说明|反映|支持|意味着|证据|"
                        r"because|since|given|based on", re.I)
# 全称表述 / 因果表述 / 对照比较 / 相关表述 / 小样本
_UNIVERSAL_RE = re.compile(r"所有|一切|任何|全部|总是|必然|必定|无一例外|人人|"
                           r"总是如此|always|never|\ball\b", re.I)
_CAUSAL_RE = re.compile(r"导致|引起|造成|致使|使得|促进|抑制|驱动|决定|归因于|"
                        r"caus\w+|leads? to|drives?", re.I)
_CONTROL_RE = re.compile(r"对照组|控制组|安慰剂|空白对照|阳性对照|随机分为|随机分组|"
                         r"与[^。；;]{1,20}相比|相比较|control group|placebo|"
                         r"versus|\bvs\b", re.I)
_CORREL_RE = re.compile(r"相关|关联|伴随|correlat|associat", re.I)
_SMALLN_KW_RE = re.compile(r"个案|小样本|初步研究|试点研究|pilot", re.I)
_SMALLN_NUM_RE = re.compile(r"(?:\bn|N)\s*[=＝]\s*(\d+)|(\d+)\s*例")
_NORMATIVE_RE = re.compile(r"知情同意|利益冲突|数据可用性|作者贡献|重复发表|"
                           r"conflict of interest|informed consent", re.I)


def _classify(s):
    """三分：引用标记优先，其次作者主张标记，再次假设情形。无标记 → None。"""
    if _CITED_RE.search(s):
        return "cited"
    if _AUTHOR_RE.search(s):
        return "author"
    if _HYP_RE.search(s) or "可能" in s:
        return "hypothetical"
    return None


def _is_claim_sentence(s):
    """主张句：作者主张标记命中，或「引用标记 + 报告动词」的转述主张。"""
    if _AUTHOR_RE.search(s):
        return True
    if _CITED_RE.search(s) and _REPORT_VERB_RE.search(s):
        return True
    return False


def _small_sample(text):
    """全稿是否存在小样本/个案标记；数值型 n 或 N例 以 <30 为小样本口径。"""
    if _SMALLN_KW_RE.search(text):
        return True
    for m in _SMALLN_NUM_RE.finditer(text):
        n = int(m.group(1) or m.group(2))
        if n < 30:
            return True
    return False


_MEAS_SUFFIX = ("水平", "评分", "浓度", "含量", "指标", "表达", "活性", "值")


def _correlation_vars(sent):
    """从相关表述句提取变量词元（去测量后缀），供跨章节因果比对。"""
    vars_ = []
    # 变量名允许中英混排（如 "P药""A暴露""hs-CRP"），不只纯中文
    _V = r"[A-Za-z0-9_一-鿥\-]{2,16}?"
    m = re.search(r"(%s)与(%s)"
                  r"(?:呈|存在|具有|有)?(?:显著|明显|高度|正|负)*"
                  r"(?:相关|关联|伴随)" % (_V, _V), sent)
    cand = list(m.groups()) if m else re.findall(r"[A-Za-z0-9_一-鿥\-]{3,16}", sent)
    for tok in cand:
        for suf in _MEAS_SUFFIX:
            if tok.endswith(suf) and len(tok) > len(suf) + 1:
                tok = tok[: -len(suf)]
                break
        if len(tok) >= 2 and tok not in vars_:
            vars_.append(tok)
    return vars_


# ================================================================ cmd_claims

_TYPE_ALIAS = {"author": "author", "author_claim": "author",
               "cited": "cited", "cited_claim": "cited",
               "hypothetical": "hypothetical", "hypothesis": "hypothetical",
               "hypothetical_claim": "hypothetical"}
_EVIDENCE_TYPES = ("own_experiment", "cited_literature", "none")
_STRENGTHS = ("strong", "moderate", "weak")


def _load_claims(env, ns):
    path = getattr(ns, "claims", None) or None
    if not path:
        paths = getattr(ns, "paths", None) or []
        for p in paths[1:]:
            if str(p).lower().endswith(".json"):
                path = p
                break
    if not path:
        return None
    data = read_json(path)
    if isinstance(data, dict):
        data = data.get("claims", data.get("items"))
    if not isinstance(data, list):
        fail_command("CLAIMS_SCHEMA_INVALID",
                     "%s must be a JSON array of claim objects" % path,
                     {"path": path})
    for i, c in enumerate(data):
        if not isinstance(c, dict) or not str(c.get("text") or "").strip():
            fail_command("CLAIMS_SCHEMA_INVALID",
                         "claims[%d] must be an object with non-empty 'text'" % i,
                         {"path": path, "index": i})
    return data


def _check_evidence(env, c, iid, src_line, src_text):
    """证据支撑核查（默认开；ns.evidence 为显式开关）。"""
    etype = str(c.get("evidence_type") or "").strip()
    if not etype or etype == "none":
        add_violation(env, "EVIDENCE_MISSING", target=iid,
                      expected="evidence_type in %s" % (list(_EVIDENCE_TYPES[:2]),),
                      actual=etype or "(empty)", locator="line %s" % src_line,
                      text=src_text[:80])
        return
    if etype not in _EVIDENCE_TYPES:
        add_violation(env, "EVIDENCE_SOURCE_UNCLEAR", target=iid,
                      expected="evidence_type in %s" % (list(_EVIDENCE_TYPES),),
                      actual=etype, locator="line %s" % src_line,
                      text=src_text[:80])
        return
    if etype == "cited_literature" and not _CITED_RE.search(src_text):
        add_violation(env, "EVIDENCE_SOURCE_UNCLEAR", target=iid,
                      expected="cited_literature 主张句应带引用标记（[n]/(作者, 年份)）",
                      actual="句内无引用标记", locator="line %s" % src_line,
                      text=src_text[:80])
    strength = str(c.get("evidence_strength") or "").strip()
    if strength and strength not in _STRENGTHS:
        mark_unchecked(env, "evidence_strength:%s" % iid,
                       "evidence_strength 非法值 %r，跳过强度匹配" % strength)
    elif strength == "weak" and _STRONG_RE.search(src_text):
        add_violation(env, "STRENGTH_MISMATCH", target=iid,
                      expected="weak 证据不应对应强表述（证明/证实/显著改善/必然…）",
                      actual="strong wording + weak evidence（结论超出数据）",
                      locator="line %s" % src_line, text=src_text[:80])


def _check_consistency(env, sents):
    """章节一致性（默认开；ns.consistency 为显式开关）。"""
    by_sec = {}
    for s in sents:
        by_sec.setdefault(s["section"], []).append(s)
    body = " ".join(s["text"] for sec in ("方法", "结果")
                    for s in by_sec.get(sec, []))
    body_bg = _bigrams(body)
    # ① 引言承诺 → 方法/结果交付
    for s in by_sec.get("引言", []):
        m = re.search(r"(?:本文|本研究|我们)[^。；;]{0,12}"
                      r"(?:旨在|目的是|力图|致力于|尝试)([^。；;]{4,80})", s["text"])
        if not m:
            continue
        content = re.sub(r"^(探讨|研究|考察|分析|评估|解决|阐明|揭示|验证)", "",
                         m.group(1))
        bg = {b for b in _bigrams(content)
              if b not in ("的影", "影响", "作用", "机制")}
        if not bg:
            continue
        delivered = len(bg & body_bg) / float(len(bg))
        if delivered < 0.30:
            add_violation(env, "PROMISE_UNDELIVERED", target="引言",
                          expected="引言承诺的主题词在方法/结果中有交付"
                                   "（bigram 交付率 ≥ 0.30）",
                          actual="交付率 %.2f：%s" % (delivered, content[:40]),
                          locator="line %d" % s["line"], text=s["text"][:80])
    # ② 摘要结论 → 正文一致
    disc = " ".join(s["text"] for sec in ("结果", "讨论", "结论")
                    for s in by_sec.get(sec, []))
    disc_bg = _bigrams(disc)
    for s in by_sec.get("摘要", []):
        if not (_AUTHOR_RE.search(s["text"]) or _CONCL_CUE_RE.search(s["text"])):
            continue
        bg = _bigrams(s["text"])
        overlap = len(bg & disc_bg) / float(len(bg)) if bg else 0.0
        if overlap < 0.25:
            add_violation(env, "ABSTRACT_BODY_MISMATCH", target="摘要",
                          expected="摘要结论的内容词应在结果/讨论/结论中出现"
                                   "（bigram 重合 ≥ 0.25）",
                          actual="重合率 %.2f" % overlap,
                          locator="line %d" % s["line"], text=s["text"][:80])


def cmd_claims(env, ns):
    """主张抽取核对 + 三分 + 限定词 + 证据支撑 + 章节一致性。"""
    ms_path = _pick(ns, "manuscript")
    text = _read_text(ms_path, "manuscript")
    sents = _sentences(text)
    extracted = [s for s in sents if _is_claim_sentence(s["text"])]
    env["metrics"]["sentences"] = len(sents)
    env["metrics"]["extracted_claims"] = len(extracted)
    env["metrics"]["flags"] = {
        "evidence": bool(getattr(ns, "evidence", False)),
        "consistency": bool(getattr(ns, "consistency", False)),
        "note": "证据支撑与章节一致性默认开启；flag 仅作显式记录",
    }

    claims = _load_claims(env, ns)
    if claims is None:
        mark_unchecked(env, "claim_list_comparison",
                       "未提供 --claims 人工主张清单；跳过覆盖率/三分/限定词/"
                       "证据支撑核对，仅输出自动抽取结果")
        env["metrics"]["auto_claims"] = [
            {"line": s["line"], "section": s["section"],
             "auto_type": _classify(s["text"]), "text": s["text"][:120]}
            for s in extracted]
    else:
        env["metrics"]["human_claims"] = len(claims)
        # ① 覆盖率：自动抽出的主张句须被人工清单覆盖
        covered = 0
        for s in extracted:
            if any(_similar(s["text"], c.get("text")) for c in claims):
                covered += 1
            else:
                add_violation(env, "CLAIM_UNCOVERED", target="manuscript",
                              expected="主张句应被人工清单覆盖",
                              actual="清单中无对应条目", locator="line %d" % s["line"],
                              text=s["text"][:80])
        env["metrics"]["coverage"] = (
            round(covered / float(len(extracted)), 3) if extracted else None)
        # ② 三分 + ③ 限定词 + ④ 证据支撑（逐条人工主张）
        for i, c in enumerate(claims):
            iid = str(c.get("id") or "claims[%d]" % i)
            ctext = str(c.get("text"))
            src = next((s for s in sents if _similar(s["text"], ctext)), None)
            if src is None:
                add_violation(env, "CLAIM_NOT_IN_SOURCE", target=iid,
                              expected="清单主张须能在稿件中定位",
                              actual="未找到对应句段", text=ctext[:80])
                continue
            declared = _TYPE_ALIAS.get(str(c.get("type") or "").strip())
            auto = _classify(src["text"])
            if declared is None:
                mark_unchecked(env, "claim_type:%s" % iid,
                               "type 非法值 %r，跳过三分核对" % c.get("type"))
            elif auto and declared != auto:
                add_violation(env, "CLAIM_TYPE_MISMATCH", target=iid,
                              expected="type=%s（按引用/假设/作者标记判定）" % auto,
                              actual="type=%s" % declared,
                              locator="line %d" % src["line"],
                              text=src["text"][:80])
            if _QUALIFIER_RE.search(src["text"]) \
                    and not str(c.get("qualifier") or "").strip():
                add_violation(env, "QUALIFIER_DROPPED", target=iid,
                              expected="原句含限定词（在…条件下/初步/提示/可能…），"
                                       "qualifier 应保留",
                              actual="qualifier 为空",
                              locator="line %d" % src["line"],
                              text=src["text"][:80])
            _check_evidence(env, c, iid, src["line"], src["text"])

    # ⑤ 章节一致性
    _check_consistency(env, sents)

    env["next_actions"].extend([
        "CLAIM_UNCOVERED：人工补录清单条目或确认该句非主张后豁免。",
        "CLAIM_TYPE_MISMATCH / QUALIFIER_DROPPED：回到 locator 行逐字核对原句，"
        "修正清单 type/qualifier。",
        "STRENGTH_MISMATCH：对照原始数据人工研判是否为「结论超出数据」；"
        "弱证据强表述须降表述或补证据。",
        "PROMISE_UNDELIVERED / ABSTRACT_BODY_MISMATCH：人工比对引言承诺、"
        "摘要结论与正文的实质一致性（bigram 仅为提示口径）。",
    ])
    env["metrics"]["boundary"] = (
        "主张/限定词/一致性均为词表+结构标记启发式候选，最终判定须人工完成")
    _write_report(env, ns, {
        "command": "claims", "manuscript": os.path.abspath(ms_path),
        "metrics": env["metrics"], "violations": env["violations"],
        "unchecked": env["unchecked"]})


# ================================================================ cmd_logic

def _check_logic_leap(env, sents):
    """结论跳跃：结论提示词句，其直接前提句（同章节上一句）无中间推理标记、
    且结论句自身无引文/数据支撑。"""
    for i, s in enumerate(sents):
        if not _CONCL_CUE_RE.search(s["text"]):
            continue
        if _CITED_RE.search(s["text"]) or re.search(r"\d", s["text"]):
            continue  # 有引文或数据支撑的结论不报候选
        prev = sents[i - 1] if i > 0 else None
        premise_ok = prev and prev["section"] == s["section"] \
            and _REASON_RE.search(prev["text"])
        if not premise_ok and not _REASON_RE.search(s["text"]):
            add_violation(env, "LOGIC_LEAP", target=s["section"],
                          expected="结论句前应有带推理标记（因为/基于/结果/数据/"
                                   "发现…）的中间步骤",
                          actual="前提句与结论句之间缺推理标记",
                          locator="line %d" % s["line"], text=s["text"][:80])


def _check_circular(env, sents):
    """循环论证：结论句与其前提句字符 2-gram 高度重叠（≥0.55）。"""
    for i, s in enumerate(sents):
        if not _CONCL_CUE_RE.search(s["text"]):
            continue
        prev = sents[i - 1] if i > 0 else None
        if not prev or prev["section"] != s["section"]:
            continue
        sim = _jaccard(_bigrams(s["text"]), _bigrams(prev["text"]))
        if sim >= 0.55:
            add_violation(env, "CIRCULAR_REASONING", target=s["section"],
                          expected="结论应引入前提之外的新信息（bigram 相似 < 0.55）",
                          actual="结论与前提语义重叠 %.2f" % sim,
                          locator="line %d" % s["line"], text=s["text"][:80],
                          premise=prev["text"][:80])


def _check_overgeneralization(env, sents, text):
    """以偏概全：全称表述句 + 全稿存在小样本/个案标记。规范声明句豁免。"""
    if not _small_sample(text):
        return
    for s in sents:
        if s["section"] not in ("结果", "讨论", "结论", "摘要"):
            continue
        if _NORMATIVE_RE.search(s["text"]):
            continue  # 「所有受试者签署知情同意/所有作者声明无利益冲突」非研究结论
        if _UNIVERSAL_RE.search(s["text"]):
            add_violation(env, "OVERGENERALIZATION", target=s["section"],
                          expected="小样本/个案研究不应使用全称表述"
                                   "（所有/总是/必然/任何…）",
                          actual="全称表述 + 小样本（n<30/个案/试点）",
                          locator="line %d" % s["line"], text=s["text"][:80])


def _check_missing_control(env, sents, text):
    """缺对照推断：结果/讨论存在因果表述，但全稿无对照/比较标记。"""
    if _CONTROL_RE.search(text):
        return
    for s in sents:
        if s["section"] in ("结果", "讨论", "结论") and _CAUSAL_RE.search(s["text"]):
            add_violation(env, "MISSING_CONTROL", target=s["section"],
                          expected="因果表述应有对照组/比较设计支撑",
                          actual="全稿未见对照/比较标记（对照组/安慰剂/相比…）",
                          locator="line %d" % s["line"], text=s["text"][:80])
            return


def _check_corr_as_causation(env, sents):
    """相关当因果：结果中「X 与 Y 相关」的同一变量，在讨论/结论被表述为因果。"""
    corr = []
    for s in sents:
        if s["section"] == "结果" and _CORREL_RE.search(s["text"]):
            vs = _correlation_vars(s["text"])
            if vs:
                corr.append((s, vs))
    if not corr:
        return
    for s in sents:
        if s["section"] not in ("讨论", "结论") or not _CAUSAL_RE.search(s["text"]):
            continue
        for cs, vs in corr:
            shared = [v for v in vs if v in s["text"]]
            if shared:
                add_violation(env, "CORRELATION_AS_CAUSATION", target=s["section"],
                              expected="相关关系（line %d）不得直接表述为因果"
                                       % cs["line"],
                              actual="变量 %s 在讨论中被因果化" % "/".join(shared),
                              locator="line %d" % s["line"], text=s["text"][:80],
                              correlation="line %d: %s" % (cs["line"],
                                                           cs["text"][:80]))
                break


def cmd_logic(env, ns):
    """推理链完整性五查。所有命中均为候选，须人工研判（boundary）。"""
    ms_path = _pick(ns, "manuscript")
    text = _read_text(ms_path, "manuscript")
    sents = _sentences(text)
    env["metrics"]["sentences"] = len(sents)
    _check_logic_leap(env, sents)
    _check_circular(env, sents)
    _check_overgeneralization(env, sents, text)
    _check_missing_control(env, sents, text)
    _check_corr_as_causation(env, sents)
    env["next_actions"].extend([
        "逐条人工研判候选：词表/结构标记只负责召回，是否为真实逻辑缺陷"
        "（尤其作者对自有数据的原创结论）由审查人定夺。",
        "CORRELATION_AS_CAUSATION：回到 correlation.locator 行核对变量口径，"
        "确认无中介/混杂说明。",
        "OVERGENERALIZATION：核对样本量与抽样框，决定降表述（部分/在本样本中）"
        "或补多中心证据。",
        "LOGIC_LEAP：在前提与结论之间补中间推理句，或删除过强结论。",
    ])
    env["metrics"]["boundary"] = (
        "启发式候选探测：结论提示词×推理标记×引文标记×词元重叠联合判定，"
        "误报豁免与定级须人工完成")
    _write_report(env, ns, {
        "command": "logic", "manuscript": os.path.abspath(ms_path),
        "metrics": env["metrics"], "violations": env["violations"]})


# ================================================================ cmd_sevcheck

_SEVERITIES = ("major", "minor")


def cmd_sevcheck(env, ns):
    """严重度分级核对：依据非空、分级与缺陷性质匹配、分布不一律 major。"""
    path = _pick(ns, "review")
    data = read_json(path)
    if isinstance(data, dict):
        data = data.get("issues", data.get("review"))
    if not isinstance(data, list):
        fail_command("REVIEW_SCHEMA_INVALID",
                     "%s must be a JSON array of review items" % path,
                     {"path": path})
    env["metrics"]["total"] = len(data)
    dist = {"major": 0, "minor": 0}
    for i, it in enumerate(data):
        if not isinstance(it, dict):
            fail_command("REVIEW_SCHEMA_INVALID",
                         "review[%d] must be an object" % i,
                         {"path": path, "index": i})
        iid = str(it.get("id") or "review[%d]" % i)
        sev = str(it.get("severity") or "").strip()
        if sev not in _SEVERITIES:
            add_violation(env, "SEVERITY_INVALID", target=iid,
                          expected="severity in ['major','minor']",
                          actual=sev or "(empty)")
            continue
        dist[sev] += 1
        # ① 分级依据非空
        basis = str(it.get("severity_basis") or "").strip()
        if len(basis) < 4:
            add_violation(env, "SEVERITY_BASIS_MISSING", target=iid,
                          expected="severity_basis 说明分级理由（≥4 字符）",
                          actual=basis or "(empty)",
                          issue=str(it.get("issue") or "")[:60])
        # ② 分级与性质匹配
        amc = bool(it.get("affects_main_conclusion"))
        ar = bool(it.get("affects_reproducibility"))
        fixable = bool(it.get("fixable"))
        if (amc or ar) and sev == "minor":
            add_violation(env, "SEVERITY_MISMATCH", target=iid,
                          expected="major（影响主结论/可复现性）",
                          actual="minor", issue=str(it.get("issue") or "")[:60])
        elif fixable and not amc and not ar and sev == "major":
            add_violation(env, "SEVERITY_MISMATCH", target=iid,
                          expected="minor（可修正且不影响主结论/可复现性）",
                          actual="major", issue=str(it.get("issue") or "")[:60])
    # ③ 分布失真：≥3 条且全部 major（复用 q3 flat_severity 思想）
    env["metrics"]["severity_distribution"] = dist
    if len(data) >= 3 and dist["major"] == len(data):
        add_violation(env, "SEVERITY_INFLATED", target="review",
                      expected="分级应有区分度（major/minor 混合）",
                      actual="全部 %d 条均为 major" % len(data),
                      note="分级无区分度，评审无法判断先改哪一处")
    env["next_actions"].extend([
        "SEVERITY_MISMATCH：由领域专家按「影响主结论/可复现性→major，"
        "可修正且不影响→minor」口径复核分级。",
        "SEVERITY_INFLATED：重新排序全部意见，至少区分出可延后处理的 minor 档。",
        "SEVERITY_BASIS_MISSING：逐条补写分级依据（影响面+可修正性）。",
    ])
    _write_report(env, ns, {
        "command": "sevcheck", "review": os.path.abspath(path),
        "metrics": env["metrics"], "violations": env["violations"]})


# ================================================================ cmd_compliance

_ITEM_CODES = {
    "data_availability": "DATA_AVAILABILITY_MISSING",
    "ethics": "ETHICS_APPROVAL_MISSING",
    "conflict_of_interest": "COI_MISSING",
}
_ETHICS_NO_RE = re.compile(r"(批准号|审批号|批件|编号|批号|伦理号)"
                           r"[^，。；;]{0,15}[0-9A-Za-z]|"
                           r"No\.?\s*[:#]?\s*[0-9A-Za-z]", re.I)


def _statement_content(text, m):
    """声明句中关键词之后的实质内容（判空壳声明）。"""
    line = text[m.start():].splitlines()[0] if text[m.start():] else ""
    tail = line[m.end() - m.start():]
    return tail.lstrip(" ：:，,").strip()


def cmd_compliance(env, ns):
    """学术规范核查：require.required 逐条按 pattern 在稿件中匹配。"""
    ms_path = _pick(ns, "manuscript")
    text = _read_text(ms_path, "manuscript")
    req_path = getattr(ns, "require", None)
    if not req_path:
        paths = getattr(ns, "paths", None) or []
        req_path = next((p for p in paths[1:]
                         if str(p).lower().endswith(".json")), None)
    if not req_path:
        fail_command("INPUT_NOT_FOUND",
                     "compliance requires --require JSON", {})
    req = read_json(req_path)
    required = req.get("required", req) if isinstance(req, dict) else req
    if not isinstance(required, list) or not required:
        fail_command("REQUIRE_SCHEMA_INVALID",
                     "%s must contain non-empty 'required' array" % req_path,
                     {"path": req_path})
    env["metrics"]["required_items"] = len(required)
    for i, item in enumerate(required):
        if not isinstance(item, dict) or not item.get("item") \
                or not item.get("pattern"):
            fail_command("REQUIRE_SCHEMA_INVALID",
                         "required[%d] must have 'item' and 'pattern'" % i,
                         {"path": req_path, "index": i})
        name = str(item["item"])
        code = _ITEM_CODES.get(name, "COMPLIANCE_ITEM_MISSING")
        try:
            rx = re.compile(str(item["pattern"]), re.I)
        except re.error as exc:
            fail_command("REQUIRE_SCHEMA_INVALID",
                         "required[%d] pattern 非法正则: %s" % (i, exc),
                         {"path": req_path, "pattern": item["pattern"]})
        m = rx.search(text)
        if not m:
            add_violation(env, code, target=name,
                          expected="稿件含匹配 /%s/ 的声明" % item["pattern"],
                          actual="未找到")
            continue
        content = _statement_content(text, m)
        # ② 数据可用性声明非空
        if name == "data_availability" and len(_norm(content)) < 6:
            add_violation(env, "DATA_AVAILABILITY_MISSING", target=name,
                          expected="数据可用性声明含获取方式/仓库等实质内容",
                          actual="空壳声明：%s" % content[:30] or "(empty)")
        # ③ 伦理审批编号
        if name == "ethics" and not _ETHICS_NO_RE.search(text):
            add_violation(env, "ETHICS_APPROVAL_MISSING", target=name,
                          expected="伦理声明含审批编号（批准号/编号/No.）",
                          actual="有伦理表述但无审批编号")
        # ④ 利益冲突声明非空
        if name == "conflict_of_interest" and len(_norm(content)) < 6:
            add_violation(env, "COI_MISSING", target=name,
                          expected="利益冲突声明含「有/无」实质内容",
                          actual="空壳声明：%s" % content[:30] or "(empty)")
    env["next_actions"].extend([
        "逐条人工确认声明的真实性与期刊具体要求（存在 ≠ 合规）。",
        "缺失项：补写声明或确认该材料形态不适用并记录豁免理由。",
    ])
    env["metrics"]["boundary"] = "只核声明是否存在且非空壳；内容真实性须人工核实"
    _write_report(env, ns, {
        "command": "compliance", "manuscript": os.path.abspath(ms_path),
        "require": os.path.abspath(req_path),
        "metrics": env["metrics"], "violations": env["violations"]})
