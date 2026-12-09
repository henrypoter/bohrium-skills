#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fidelitykit.py — W1 保真与事实核对命令实现（纯 Python 3 标准库）。

实现 writekit.py 调度器约定的 6 个命令（签名固定为 (env, ns)，就地填充信封，
绝不 finalize / 绝不 sys.exit）：

  cmd_claims     claims     稿件数字/事实声明 vs 事实底稿 JSON
                            NUMBER_DRIFT / FACT_UNGROUNDED(unchecked) / CLAIM_UNTRACEABLE
  cmd_citeaudit  citeaudit  正文引用标记 vs 文献表一一对应
                            CITE_ORPHAN / BIB_UNUSED(unchecked) / BIB_DUPLICATE
  cmd_fidelity   fidelity   改写保真：NUMBER_DRIFT（单位换算豁免）/ NEGATION_FLIP /
                            STRENGTH_DRIFT（降强度不拦）/ TERM_DRIFT(unchecked) /
                            ENTITY_LOST；--evidence 追加 CITE_REASSIGN
  cmd_quote      quote      改写文引号句逐字回查材料目录
                            GHOST_QUOTE / QUOTE_ALTERED / MATERIAL_MISSING
  cmd_scope      scope      锁定段/保护模式/授权行范围
                            LOCKED_SEGMENT_CHANGED / BOUNDARY_DELETED / SCOPE_VIOLATION
  cmd_structure  structure  必备章节（中英词表）SECTION_MISSING /
                            ORDER_ANOMALY(unchecked) + 标题统计与行号回链

铁律落实：
  1. 纯标准库（json/re/os/hashlib/math 等价物/difflib/collections），零第三方零网络。
  2. 绝不裸异常：一切可预见失败 → fail_command(FigkitError)；每条命中给行号 + 原文片段。
  3. 强度/否定用词表比对（模块常量，便于审计）；数字真提取真比对（容差 1e-9，
     单位不同先换算到同族基本单位再比）。
  4. 改写改善表达不拦：只拦事实/数字/否定/强度/引用的语义变化。
  5. env['next_actions'] 写人工接管步骤。

复用来源（competition-p5 已验证实现）：
  dec-writing-q1 write_tool.py      NUM 正则 / 结构必需章节 / 引用-文献对应思路
  dec-writing-q3 fidelity_check.py  引文正则 CITE_RES / 强弱论断词表 / 数字多重集比对 /
                                    norm 空白归一 / 锁定段逐字保留
  dec-writing-q6 defense_tool.py    check_material_quote 材料逐字回查（空白归一后包含）
  dec-writing-q7 audit_tool.py      cmd_quote 逐字+模糊双档 / cmd_scope 授权句位核对
"""
import difflib
import json
import os
import re
from collections import Counter

try:  # 包内相对导入（writekit.py 调度路径）
    from .envelope import (FigkitError, add_violation, bind_artifact,
                           fail_command, mark_unchecked, read_json,
                           sha256_file)
except ImportError:  # 允许独立脚本方式调试
    from envelope import (FigkitError, add_violation, bind_artifact,
                          fail_command, mark_unchecked, read_json,
                          sha256_file)

__all__ = ["cmd_claims", "cmd_citeaudit", "cmd_fidelity",
           "cmd_quote", "cmd_scope", "cmd_structure"]

NUM_TOL = 1e-9          # 数值比对相对容差（铁律给定）
_PAIR_MIN = 0.30        # fidelity 句对视为同一句的最低相似度
_TERM_OVERLAP = 0.45    # 句对字符多重集重叠低于此 → TERM_DRIFT(unchecked)
_QUOTE_MAXLEN = 300     # 引号句长度上限
_MAT_MAXCHARS = 400000  # 单份材料回查字符上限（防失控输入）

# ------------------------------------------------------------------ 词表（模块常量，便于审计）

# 否定/阴性结果标记：原文有而改写全部丢失 → NEGATION_FLIP
NEGATION_MARKERS = [
    "未观察到", "未发现", "未见", "未检出", "未检测到", "未能", "并无", "并未",
    "无显著", "没有显著", "不显著", "无明显", "没有明显", "无统计学",
    "没有", "无", "未", "不再", "并非", "不能",
    "no significant", "not significant", "no statistically", "did not",
    "does not", "do not", "no difference", "no effect", "no evidence",
    "failed to", "never", "neither", "none of", "without",
]

# 弱化/试探性论断词（ hedge ）
HEDGE_MARKERS = [
    "提示", "可能", "或许", "初步", "一定程度上", "倾向于", "疑似", "有望",
    "似乎", "大体", "推测",
    "suggest", "suggests", "suggested", "may", "might", "could",
    "preliminary", "indicate", "indicates", "indicated", "likely",
    "possibly", "potentially", "appears to", "tends to",
]

# 强化/确定论断词：改写新增而原文无 → STRENGTH_DRIFT；反向降级不拦（unchecked）
STRONG_MARKERS = [
    "证明", "证实了", "证实", "验证了", "确定", "明确表明", "表明", "揭示",
    "确认", "结论是", "定论", "无疑",
    "prove", "proves", "proved", "demonstrate", "demonstrates", "demonstrated",
    "confirm", "confirms", "confirmed", "conclusively", "establish",
    "establishes", "established", "show that", "shows that", "showed that",
    "definitively", "undoubtedly",
]

# 数字 + 可选单位（长单位在前，避免 m 吃掉 mg/mL/min）
_UNIT_ALT = (r"°C|°F|μM|µM|uM|mM|mmol|μmol|µmol|umol|mol|mg|mL|ml|μL|µL|uL|"
             r"kPa|MPa|GPa|kg|km|cm|mm|nm|Pa|min|%|‰|倍|天|年|例|个|篇|次|"
             r"小时|分钟|秒|h|s|g|L|m")
_NUM_UNIT_RE = re.compile(
    r"(?<![\w.])(\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
    r"(?:\s*(" + _UNIT_ALT + r"))?(?![\w])")

# 单位 → (量纲族, 到族基本单位的倍率)；同族换算等价（1000 m == 1 km）
_UNIT_SCALE = {
    "m": ("len", 1.0), "km": ("len", 1e3), "cm": ("len", 1e-2),
    "mm": ("len", 1e-3), "nm": ("len", 1e-9),
    "g": ("mass", 1.0), "kg": ("mass", 1e3), "mg": ("mass", 1e-3),
    "L": ("vol", 1.0), "mL": ("vol", 1e-3), "ml": ("vol", 1e-3),
    "μL": ("vol", 1e-6), "µL": ("vol", 1e-6), "uL": ("vol", 1e-6),
    "s": ("time", 1.0), "秒": ("time", 1.0), "min": ("time", 60.0),
    "分钟": ("time", 60.0), "h": ("time", 3600.0), "小时": ("time", 3600.0),
    "天": ("time", 86400.0), "年": ("time", 31536000.0),
    "Pa": ("pres", 1.0), "kPa": ("pres", 1e3), "MPa": ("pres", 1e6),
    "GPa": ("pres", 1e9),
    "mol": ("amt", 1.0), "mmol": ("amt", 1e-3), "μmol": ("amt", 1e-6),
    "µmol": ("amt", 1e-6), "umol": ("amt", 1e-6),
    "μM": ("conc", 1.0), "µM": ("conc", 1.0), "uM": ("conc", 1.0),
    "mM": ("conc", 1e3),
    "%": ("pct", 1.0), "‰": ("pct", 0.1),
    "°C": ("tempC", 1.0),
    "倍": ("fold", 1.0),
    "例": ("count", 1.0), "个": ("count", 1.0), "篇": ("count", 1.0),
    "次": ("count", 1.0),
}

# 引文标记（复用 dec-writing-q3 CITE_RES 思路，拆出捕获组）
_CITE_NUM_RE = re.compile(r"\[(\d+(?:\s*[-–,，]\s*\d+)*)\]")
_CITE_AY_RES = [
    re.compile(r"\(([A-Z][A-Za-z'\-]+)(?:\s+et\s+al\.?|(?:\s*(?:&|and)\s+"
               r"[A-Z][A-Za-z'\-]+))?\s*,\s*(\d{4})[a-z]?\)"),   # (Smith, 2020)
    re.compile(r"（([一-鿿]{1,4})(?:等)?\s*[,，]\s*(\d{4})[a-z]?）"),  # （张明等，2021）
]

# 命名实体：大写缩写（ATP/CRISPR）、基因/蛋白（p53/Bcl-2/IL2）、混排标识
_ENTITY_RES = [
    re.compile(r"\b[A-Z]{2,}[A-Za-z0-9-]*\b"),
    re.compile(r"\b[A-Za-z]{1,4}\d+[A-Za-z0-9+-]*\b"),
    re.compile(r"\b[A-Z][a-z][A-Z][A-Za-z0-9-]*\b"),
]
_EN_TERM_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9-]{4,}\b")

# 引号句（中文弯引号/英文直引号/角引号）
_QUOTE_RE = re.compile(
    r"“([^”\n]{2,300})”|\"([^\"\n]{4,300})\"|「([^」\n]{2,300})」")

# 章节标题中英词表（结构核对）
_SECTION_LEXICON = {
    "abstract":     ("摘要", "abstract", "summary"),
    "introduction": ("引言", "前言", "导言", "研究背景", "introduction", "background"),
    "methods":      ("材料与方法", "实验方法", "研究方法", "方法", "materials and methods",
                     "methods", "methodology", "experimental section", "experimental"),
    "results":      ("结果与分析", "研究结果", "结果", "results", "findings"),
    "discussion":   ("讨论", "discussion"),
    "conclusion":   ("结论", "结语", "总结", "conclusion", "conclusions"),
    "references":   ("参考文献", "references", "bibliography"),
}
_REQUIRED_SECTIONS = ("abstract", "introduction", "methods", "results", "discussion")
_SECTION_ORDER = ("abstract", "introduction", "methods", "results",
                  "discussion", "conclusion", "references")

_EQ_PREDICATES = {"equals", "equal", "=", "==", "is", "be", "为", "等于", "", None}


# ==================================================================== 工具
def _ns(ns, name, default=None):
    return getattr(ns, name, default)


def _norm_ws(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def _norm_dense(s):
    return re.sub(r"\s+", "", s or "")


def _read_text(path, label):
    """读 UTF-8 文本；一切失败 → FigkitError（绝不裸异常）。"""
    if not path:
        fail_command("USAGE_ERROR", "缺少参数：%s" % label)
    if not os.path.exists(path):
        fail_command("INPUT_NOT_FOUND", "%s 不存在：%s" % (label, path),
                     {"path": path})
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "无法读取 %s：%s" % (path, exc),
                     {"path": path})
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        fail_command("ENCODING_UNKNOWN", "%s 不是有效 UTF-8：%s" % (label, path),
                     {"path": path})


def _strip_cites(text):
    """抽取数字前剔除引文标记（避免 [3] / (Smith, 2020) 的年份被当成数字）。"""
    t = _CITE_NUM_RE.sub(" ", text or "")
    for rx in _CITE_AY_RES:
        t = rx.sub(" ", t)
    return t


_SENT_CHUNK_RE = re.compile(r"[^。！？!?\n]*[。！？!?]+|[^。！？!?\n]+")
_EN_SENT_RE = re.compile(r"(?<=[a-z0-9%)\]”\"])\.\s+(?=[A-Z0-9(（\"“])")


def _sentences(text):
    """切句并带回行号：[(lineno, sentence), ...]。"""
    out = []
    for lineno, line in enumerate((text or "").split("\n"), 1):
        line = line.strip()
        if not line:
            continue
        for chunk in _SENT_CHUNK_RE.findall(line):
            for piece in _EN_SENT_RE.split(chunk):
                s = piece.strip()
                if s:
                    out.append((lineno, s))
    return out


def _canon_key(value, unit):
    """数字+单位 → 可比键：(量纲族, 换算后值)；无单位 → ('raw', v)。"""
    if unit and unit in _UNIT_SCALE:
        fam, fac = _UNIT_SCALE[unit]
        return (fam, value * fac)
    if unit:
        return ("unit:" + unit, value)
    return ("raw", value)


def _num_eq(a, b):
    return abs(a - b) <= NUM_TOL * max(1.0, abs(a), abs(b))


def _num_tokens(text):
    """抽取数字 token：[(canon_key, raw)], raw 如 '12.5%'；引文标记已剔除。"""
    out = []
    for m in _NUM_UNIT_RE.finditer(_strip_cites(text)):
        try:
            v = float(m.group(1))
        except ValueError:
            continue
        unit = m.group(2) or ""
        out.append((_canon_key(v, unit), m.group(1) + unit))
    return out


def _marker_hits(text, markers):
    low = (text or "").lower()
    return [m for m in markers if m.lower() in low]


def _char_overlap(a, b):
    """字符多重集 Jaccard-ish 重叠率（TERM_DRIFT 启发式）。"""
    ca, cb = Counter(_norm_dense(a)), Counter(_norm_dense(b))
    if not ca or not cb:
        return 1.0
    inter = sum((ca & cb).values())
    return inter / float(max(sum(ca.values()), sum(cb.values())))


def _write_out(env, ns):
    """--out 指定时把信封快照落盘并绑哈希（不 finalize，由调度器收尾）。"""
    out = _ns(ns, "out")
    if not out:
        return
    try:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(env, ensure_ascii=False, indent=2))
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "无法写出 %s：%s" % (out, exc),
                     {"path": out})
    bind_artifact(env, out, must_exist=True)


def _cite_keys(text):
    """文本中全部引文标记的规范化形式（多重集比对用）。"""
    out = []
    for m in _CITE_NUM_RE.finditer(text or ""):
        out.append("[" + re.sub(r"\s+", "", m.group(1)) + "]")
    for rx in _CITE_AY_RES:
        for m in rx.finditer(text or ""):
            out.append("(%s,%s)" % (m.group(1), m.group(2)))
    return out


def _entities(text):
    """源文命名实体 → {entity: first_line}。"""
    found = {}
    for lineno, line in enumerate((text or "").split("\n"), 1):
        for rx in _ENTITY_RES:
            for m in rx.finditer(line):
                tok = m.group(0)
                if tok not in found:
                    found[tok] = lineno
    return found


def _expand_num_cite(body):
    """'1-3,5' → [1,2,3,5]。"""
    out = []
    for part in re.split(r"[,，]", body):
        part = part.strip()
        if not part:
            continue
        rng = re.split(r"[-–]", part)
        if len(rng) == 2 and rng[0].strip().isdigit() and rng[1].strip().isdigit():
            lo, hi = int(rng[0]), int(rng[1])
            if 0 < lo <= hi <= 9999 and hi - lo <= 500:
                out.extend(range(lo, hi + 1))
        elif part.isdigit():
            out.append(int(part))
    return out


# ==================================================================== claims
def cmd_claims(env, ns):
    """稿件数字/事实声明 vs 事实底稿：NUMBER_DRIFT / FACT_UNGROUNDED / CLAIM_UNTRACEABLE。"""
    ms_path = _ns(ns, "manuscript") or (list(_ns(ns, "paths") or []) + [None])[0]
    facts_path = _ns(ns, "facts")
    if not ms_path:
        fail_command("USAGE_ERROR", "claims 需要 --manuscript <稿件文本>")
    if not facts_path:
        fail_command("USAGE_ERROR", "claims 需要 --facts <事实底稿 JSON>")
    text = _read_text(ms_path, "manuscript")
    facts = read_json(facts_path)
    if not isinstance(facts, list):
        fail_command("JSON_INVALID", "facts 顶层必须是数组 [{id,subject,predicate,value,unit?}]",
                     {"path": facts_path})
    bind_artifact(env, ms_path)
    bind_artifact(env, facts_path)

    norm_facts = []
    for i, f in enumerate(facts):
        if not isinstance(f, dict) or not f.get("subject") or "value" not in f:
            fail_command("JSON_INVALID", "facts[%d] 缺 subject/value" % i,
                         {"index": i})
        try:
            v = float(f.get("value"))
        except (TypeError, ValueError):
            fail_command("JSON_INVALID", "facts[%d].value 不是数值：%r"
                         % (i, f.get("value")), {"index": i})
        norm_facts.append({
            "id": str(f.get("id") or "F%d" % (i + 1)),
            "subject": str(f.get("subject")),
            "predicate": f.get("predicate", "equals"),
            "value": v, "unit": str(f.get("unit") or ""),
            "canon": _canon_key(v, str(f.get("unit") or "")),
        })

    sents = _sentences(text)
    dense_sents = [(ln, s, _norm_dense(s).lower()) for ln, s in sents]

    n_drift = n_ungrounded = 0
    for f in norm_facts:
        if f["predicate"] not in _EQ_PREDICATES:
            mark_unchecked(env, f["id"],
                           "predicate=%r 非等值断言，机检仅支持 equals，请人工核对"
                           % f["predicate"])
            continue
        subj = _norm_dense(f["subject"]).lower()
        hit_sents = [(ln, s) for ln, s, d in dense_sents if subj and subj in d]
        if not hit_sents:
            n_ungrounded += 1
            mark_unchecked(env, f["id"],
                           "FACT_UNGROUNDED：底稿事实（%s）在稿件中完全找不到对应表述；"
                           "稿件允许省略事实，不拦截，请人工确认是否有意省略" % f["subject"])
            continue
        matched, drifted = [], []
        for ln, s in hit_sents:
            toks = _num_tokens(s)
            if any(k[0] == f["canon"][0] and _num_eq(k[1], f["canon"][1])
                   for k, _ in toks):
                matched.append(ln)
            elif toks:
                drifted.append((ln, s, [raw for _, raw in toks]))
        if not matched:
            n_drift += 1
            ln, s, raws = drifted[0] if drifted else hit_sents[0][:2] + [[]]
            add_violation(
                env, "NUMBER_DRIFT", target=f["id"],
                expected="%s %s = %s%s" % (f["subject"], f["predicate"],
                                           f["value"], f["unit"]),
                actual="稿件句 %s 中的数字：%s" % (s[:60], raws or "（无数字）"),
                locator="L%d" % ln, sentence=s[:80])
        elif drifted:
            mark_unchecked(env, f["id"],
                           "部分出现（L%s）数值与底稿 %s%s 不一致，但 L%s 已核对一致；"
                           "请人工确认是否他处另有所指"
                           % (drifted[0][0], f["value"], f["unit"], matched[0]))

    # 稿件数字论断必须可回溯到底稿
    n_untrace = 0
    for ln, s in sents:
        toks = _num_tokens(s)
        if not toks:
            continue
        traceable = False
        for f in norm_facts:
            if _norm_dense(f["subject"]).lower() in _norm_dense(s).lower():
                traceable = True
                break
            if any(k[0] == f["canon"][0] and _num_eq(k[1], f["canon"][1])
                   for k, _ in toks):
                traceable = True
                break
        if not traceable:
            n_untrace += 1
            add_violation(env, "CLAIM_UNTRACEABLE",
                          target="稿件数字论断",
                          expected="数字论断须在事实底稿中有对应来源",
                          actual="%s（数字：%s）"
                                 % (s[:60], [r for _, r in toks]),
                          locator="L%d" % ln, sentence=s[:80])

    env["metrics"] = {
        "n_facts": len(norm_facts), "n_sentences": len(sents),
        "n_number_drift": n_drift, "n_fact_ungrounded": n_ungrounded,
        "n_claim_untraceable": n_untrace,
    }
    env["summary"] = ("facts=%d, drift=%d, ungrounded=%d, untraceable=%d"
                      % (len(norm_facts), n_drift, n_ungrounded, n_untrace))
    env["next_actions"] = [
        "NUMBER_DRIFT：对照事实底稿逐条修正稿件数值（或底稿过时则更新底稿并留修改记录）",
        "CLAIM_UNTRACEABLE：为稿件数字论断补来源，或在 facts 底稿中登记对应事实",
        "FACT_UNGROUNDED（unchecked）：确认稿件有意省略该事实；若为遗漏则补写",
    ]
    _write_out(env, ns)


# ==================================================================== citeaudit
def _bib_author_text(entry):
    a = entry.get("authors")
    if isinstance(a, list):
        return "; ".join(str(x) for x in a)
    return str(a or "")


def cmd_citeaudit(env, ns):
    """正文引用标记 vs 文献表：CITE_ORPHAN / BIB_UNUSED / 序号连续性 / BIB_DUPLICATE。"""
    ms_path = _ns(ns, "manuscript") or (list(_ns(ns, "paths") or []) + [None])[0]
    bib_path = _ns(ns, "bibliography")
    if not ms_path:
        fail_command("USAGE_ERROR", "citeaudit 需要 --manuscript <稿件文本>")
    if not bib_path:
        fail_command("USAGE_ERROR", "citeaudit 需要 --bibliography <文献表 JSON>")
    text = _read_text(ms_path, "manuscript")
    bib = read_json(bib_path)
    if not isinstance(bib, list):
        fail_command("JSON_INVALID", "bibliography 顶层必须是数组 [{key,title,authors,year}]",
                     {"path": bib_path})
    bind_artifact(env, ms_path)
    bind_artifact(env, bib_path)
    for i, e in enumerate(bib):
        if not isinstance(e, dict) or not e.get("key"):
            fail_command("JSON_INVALID", "bibliography[%d] 缺 key" % i, {"index": i})

    keys = [str(e.get("key")) for e in bib]
    key_set = set(keys)
    numeric_keys = all(k.isdigit() for k in keys) if keys else False

    def resolve_num(n):
        if str(n) in key_set:
            return keys.index(str(n))
        if numeric_keys:
            return None
        if 1 <= n <= len(bib):  # 无数字 key 时按 1-based 位置对应
            return n - 1
        return None

    def resolve_ay(surname, year):
        for i, e in enumerate(bib):
            if str(e.get("year", "")) != str(year):
                continue
            if surname.lower() in _bib_author_text(e).lower():
                return i
        return None

    cited = {}        # entry_index -> [lines]
    n_orphan = 0
    cited_nums = []
    marker_count = Counter()
    for lineno, line in enumerate(text.split("\n"), 1):
        for m in _CITE_NUM_RE.finditer(line):
            for n in _expand_num_cite(m.group(1)):
                cited_nums.append(n)
                marker_count["[%d]" % n] += 1
                idx = resolve_num(n)
                if idx is None:
                    n_orphan += 1
                    add_violation(env, "CITE_ORPHAN", target="[%d]" % n,
                                  expected="文献表存在对应条目",
                                  actual="文献表 %d 条（key: %s）中无对应"
                                         % (len(bib), keys[:10]),
                                  locator="L%d" % lineno,
                                  sentence=_norm_ws(line)[:80])
                else:
                    cited.setdefault(idx, []).append(lineno)
        for rx in _CITE_AY_RES:
            for m in rx.finditer(line):
                surname, year = m.group(1), m.group(2)
                marker_count["(%s,%s)" % (surname, year)] += 1
                idx = resolve_ay(surname, year)
                if idx is None:
                    n_orphan += 1
                    add_violation(env, "CITE_ORPHAN",
                                  target="(%s, %s)" % (surname, year),
                                  expected="文献表存在同作者同年份条目",
                                  actual="未匹配到任何条目",
                                  locator="L%d" % lineno,
                                  sentence=_norm_ws(line)[:80])
                else:
                    cited.setdefault(idx, []).append(lineno)

    n_unused = 0
    for i, e in enumerate(bib):
        if i not in cited:
            n_unused += 1
            mark_unchecked(env, str(e.get("key")),
                           "BIB_UNUSED：文献条目（%s, %s）从未被正文引用；"
                           "不拦截，请人工确认是否保留"
                           % (e.get("key"), str(e.get("title"))[:40]))
        for fld in ("title", "authors", "year"):
            if not e.get(fld):
                mark_unchecked(env, str(e.get("key")),
                               "文献条目缺字段 %s，元数据不全" % fld)

    # 序号连续性（仅数字引用风格；缺口不拦，记 unchecked）
    uniq_nums = sorted(set(cited_nums))
    gaps = []
    if uniq_nums:
        expect = set(range(min(uniq_nums), max(uniq_nums) + 1))
        gaps = sorted(expect - set(uniq_nums))
        if gaps:
            mark_unchecked(env, "citation-numbering",
                           "引用序号不连续，缺号：%s（不拦截，请人工确认编号体系）" % gaps)

    # 重复文献：规范化 title 相同或非空 DOI 相同
    n_dup = 0
    seen_title, seen_doi = {}, {}
    for e in bib:
        t = re.sub(r"\W+", "", str(e.get("title") or "").lower())
        d = str(e.get("doi") or "").strip().lower()
        if t:
            if t in seen_title:
                n_dup += 1
                add_violation(env, "BIB_DUPLICATE", target=str(e.get("key")),
                              expected="文献表 title 唯一",
                              actual="与条目 %s 同题：%s"
                                     % (seen_title[t], str(e.get("title"))[:60]))
            else:
                seen_title[t] = str(e.get("key"))
        if d:
            if d in seen_doi:
                n_dup += 1
                add_violation(env, "BIB_DUPLICATE", target=str(e.get("key")),
                              expected="文献表 DOI 唯一",
                              actual="与条目 %s 同 DOI：%s" % (seen_doi[d], d))
            else:
                seen_doi[d] = str(e.get("key"))

    env["metrics"] = {
        "n_bib": len(bib), "n_markers": sum(marker_count.values()),
        "n_orphan": n_orphan, "n_bib_unused": n_unused, "n_bib_duplicate": n_dup,
        "numbering_gaps": gaps,
        "recited": {k: v for k, v in sorted(marker_count.items()) if v > 1},
    }
    env["summary"] = ("bib=%d, markers=%d, orphan=%d, unused=%d, duplicate=%d"
                      % (len(bib), sum(marker_count.values()), n_orphan,
                         n_unused, n_dup))
    env["next_actions"] = [
        "CITE_ORPHAN：为正文引用补文献条目，或删除/改正悬空引用标记",
        "BIB_DUPLICATE：合并同题/同 DOI 条目并统一正文引用序号",
        "BIB_UNUSED 与序号缺口（unchecked）：人工确认保留或清理",
    ]
    _write_out(env, ns)


# ==================================================================== fidelity
def _align_pairs(src_sents, rw_sents):
    """difflib 句级对齐：返回 [(src_idx, rw_idx)]；replace 段按位置配对。"""
    a = [_norm_dense(s) for _, s in src_sents]
    b = [_norm_dense(s) for _, s in rw_sents]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    pairs = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                pairs.append((i1 + k, j1 + k))
        elif tag == "replace":
            for k in range(min(i2 - i1, j2 - j1)):
                pairs.append((i1 + k, j1 + k))
    return pairs


def cmd_fidelity(env, ns):
    """改写保真：数字/否定/强度/术语/实体 + --evidence 时引用归属核对。"""
    src_path = _ns(ns, "source")
    rw_path = _ns(ns, "rewrite")
    if not src_path or not rw_path:
        fail_command("USAGE_ERROR", "fidelity 需要 --source <原文> 与 --rewrite <改写文>")
    src = _read_text(src_path, "source")
    rw = _read_text(rw_path, "rewrite")
    bind_artifact(env, src_path)
    bind_artifact(env, rw_path)
    evidence = bool(_ns(ns, "evidence", False))

    src_sents, rw_sents = _sentences(src), _sentences(rw)

    # ① 数字集合漂移（全局多重集；单位换算等价豁免：1000m == 1km）
    def num_map(sents):
        m = {}
        for ln, s in sents:
            for key, raw in _num_tokens(s):
                m.setdefault(key, []).append((ln, raw))
        return m
    sn, rn = num_map(src_sents), num_map(rw_sents)
    n_num = 0
    # canon key 已含量纲族+换算后值，key 相同即等值；超出原文出现次数即新增/改变
    for key, occ in rn.items():
        avail = len(sn.get(key, []))
        for j, (ln, raw) in enumerate(occ):
            if j < avail:
                continue
            n_num += 1
            add_violation(env, "NUMBER_DRIFT", target="改写文数字",
                          expected="数字须与原文一致（单位换算等价豁免）",
                          actual="改写新增/改变了原文不存在的数字：%s" % raw,
                          locator="L%d" % ln)
    for key, occ in sn.items():
        if key not in rn or len(rn.get(key, [])) < len(occ):
            lost = occ[len(rn.get(key, [])):]
            for ln, raw in lost:
                n_num += 1
                add_violation(env, "NUMBER_DRIFT", target="原文数字",
                              expected="改写后保留数字 %s" % raw,
                              actual="改写后该数字丢失",
                              locator="L%d" % ln)

    # ②-④ + evidence 引用归属：逐对齐句对
    pairs = _align_pairs(src_sents, rw_sents)
    n_neg = n_str = n_cite = 0
    for si, ri in pairs:
        s_ln, s_tx = src_sents[si]
        r_ln, r_tx = rw_sents[ri]
        ratio = difflib.SequenceMatcher(
            None, _norm_dense(s_tx), _norm_dense(r_tx)).ratio()
        # evidence：引用归属（difflib 已对齐即视为同一句，不受相似度下限限制）
        if evidence:
            sc, rc = Counter(_cite_keys(s_tx)), Counter(_cite_keys(r_tx))
            if sc != rc:
                n_cite += 1
                add_violation(env, "CITE_REASSIGN", target="引用归属",
                              expected="原句引用：%s" % sorted(sc.elements()),
                              actual="改写句引用：%s" % sorted(rc.elements()),
                              locator="L%d->L%d" % (s_ln, r_ln),
                              sentence="%s || %s" % (s_tx[:50], r_tx[:50]))
        if ratio < _PAIR_MIN:
            continue
        # 否定翻转
        s_neg = _marker_hits(s_tx, NEGATION_MARKERS)
        r_neg = _marker_hits(r_tx, NEGATION_MARKERS)
        if s_neg and not r_neg:
            n_neg += 1
            add_violation(env, "NEGATION_FLIP", target="否定表述",
                          expected="保留原文否定：%s" % s_tx[:60],
                          actual="改写丢失否定词 %s：%s" % (s_neg[:3], r_tx[:60]),
                          locator="L%d->L%d" % (s_ln, r_ln))
        # 论断强度
        s_strong = _marker_hits(s_tx, STRONG_MARKERS)
        r_strong = _marker_hits(r_tx, STRONG_MARKERS)
        new_strong = [m for m in r_strong if m.lower() not in s_tx.lower()]
        lost_strong = [m for m in s_strong if m.lower() not in r_tx.lower()]
        s_hedge = _marker_hits(s_tx, HEDGE_MARKERS)
        r_hedge = _marker_hits(r_tx, HEDGE_MARKERS)
        if new_strong and not s_strong:
            n_str += 1
            add_violation(env, "STRENGTH_DRIFT", target="论断强度",
                          expected="原文强度（hedge=%s）：%s"
                                   % (s_hedge[:3], s_tx[:60]),
                          actual="改写升级为强论断 %s：%s" % (new_strong, r_tx[:60]),
                          locator="L%d->L%d" % (s_ln, r_ln))
        else:
            if lost_strong or [m for m in r_hedge
                               if m.lower() not in s_tx.lower()]:
                mark_unchecked(env, "强度下调 L%d->L%d" % (s_ln, r_ln),
                               "改写降低了论断强度（%s→%s）；降强度不拦截，"
                               "请人工确认是否过度弱化"
                               % (lost_strong, [m for m in r_hedge
                                                if m.lower() not in s_tx.lower()]))
            elif new_strong:
                mark_unchecked(env, "强度叠加 L%d->L%d" % (s_ln, r_ln),
                               "原文已含强论断词，改写又新增 %s；请人工确认" % new_strong)
        # 术语漂移（启发式，unchecked 为主）
        if _char_overlap(s_tx, r_tx) < _TERM_OVERLAP:
            s_terms = {t.lower() for t in _EN_TERM_RE.findall(s_tx)}
            r_terms = {t.lower() for t in _EN_TERM_RE.findall(r_tx)}
            mark_unchecked(env, "术语重合 L%d->L%d" % (s_ln, r_ln),
                           "TERM_DRIFT? 句对字符重叠 %.2f < %.2f；消失术语：%s，"
                           "新增术语：%s（启发式提示，需人工判定）"
                           % (_char_overlap(s_tx, r_tx), _TERM_OVERLAP,
                              sorted(s_terms - r_terms)[:8],
                              sorted(r_terms - s_terms)[:8]))

    # ⑤ 命名实体丢失（全局）
    n_ent = 0
    rw_dense = _norm_dense(rw)
    for tok, ln in _entities(src).items():
        if _norm_dense(tok) not in rw_dense:
            n_ent += 1
            add_violation(env, "ENTITY_LOST", target=tok,
                          expected="改写后保留命名实体 %s" % tok,
                          actual="改写文中消失",
                          locator="L%d" % ln)

    env["metrics"] = {
        "n_src_sentences": len(src_sents), "n_rw_sentences": len(rw_sents),
        "n_aligned_pairs": len(pairs),
        "n_number_drift": n_num, "n_negation_flip": n_neg,
        "n_strength_drift": n_str, "n_entity_lost": n_ent,
        "n_cite_reassign": n_cite, "evidence_mode": evidence,
    }
    env["summary"] = ("pairs=%d, number=%d, negation=%d, strength=%d, entity=%d, cite=%d"
                      % (len(pairs), n_num, n_neg, n_str, n_ent, n_cite))
    env["next_actions"] = [
        "NUMBER_DRIFT：逐项核对改写数字与原文；确为单位换算（1000m→1km）的等价改写已自动豁免",
        "NEGATION_FLIP/STRENGTH_DRIFT：恢复原文否定与论断强度，或取得作者书面确认的修改记录",
        "TERM_DRIFT/强度下调（unchecked）：人工通读低重叠句对，确认术语替换是否同义",
    ]
    _write_out(env, ns)


# ==================================================================== quote
def _best_window_ratio(q, text_dense):
    """q 在 text_dense 滑窗内的最佳相似度（real_quick/quick 预筛）。"""
    L = len(q)
    if not q or not text_dense:
        return 0.0
    if len(text_dense) <= L:
        return difflib.SequenceMatcher(None, q, text_dense).ratio()
    best = 0.0
    for i in range(0, len(text_dense) - L + 1):
        sm = difflib.SequenceMatcher(None, q, text_dense[i:i + L])
        if sm.real_quick_ratio() <= best or sm.quick_ratio() <= best:
            continue
        r = sm.ratio()
        if r > best:
            best = r
            if best >= 0.999:
                break
    return best


def cmd_quote(env, ns):
    """改写文引号句逐字回查材料目录：GHOST_QUOTE / QUOTE_ALTERED / MATERIAL_MISSING。"""
    rw_path = _ns(ns, "rewrite")
    mats_dir = _ns(ns, "materials")
    if not rw_path:
        fail_command("USAGE_ERROR", "quote 需要 --rewrite <改写文>")
    if not mats_dir:
        fail_command("USAGE_ERROR", "quote 需要 --materials <材料目录>")
    rw = _read_text(rw_path, "rewrite")
    bind_artifact(env, rw_path)

    quotes = []
    for m in _QUOTE_RE.finditer(rw):
        q = next(g for g in m.groups() if g is not None)
        quotes.append((rw.count("\n", 0, m.start()) + 1, q))

    mats = {}
    if not os.path.isdir(mats_dir):
        add_violation(env, "MATERIAL_MISSING", target=mats_dir,
                      expected="材料目录存在且含可读材料文件",
                      actual="目录不存在")
        for ln, q in quotes:
            mark_unchecked(env, "L%d 引文" % ln,
                           "材料缺失，无法回查：%s" % q[:40])
    else:
        for fn in sorted(os.listdir(mats_dir)):
            fp = os.path.join(mats_dir, fn)
            if not os.path.isfile(fp):
                continue
            try:
                with open(fp, "rb") as fh:
                    mats[fn] = fh.read(_MAT_MAXCHARS).decode("utf-8-sig")
            except (OSError, UnicodeDecodeError) as exc:
                mark_unchecked(env, fn, "材料文件不可读/非 UTF-8：%s" % exc)
        if not mats:
            add_violation(env, "MATERIAL_MISSING", target=mats_dir,
                          expected="材料目录含至少一份可读 UTF-8 材料",
                          actual="目录为空或全部不可读")
        else:
            for fn in mats:
                bind_artifact(env, os.path.join(mats_dir, fn))
    mats_dense = {fn: _norm_dense(t) for fn, t in mats.items()}

    n_ghost = n_altered = n_ok = 0
    if mats:
        for ln, q in quotes:
            qd = _norm_dense(q)
            if any(qd in md for md in mats_dense.values()):
                n_ok += 1
                continue
            declared = ("[" in q and "]" in q) or ("【" in q and "】" in q)
            best_r, best_fn, best_snip = 0.0, "", ""
            for fn, md in mats_dense.items():
                r = _best_window_ratio(qd, md)
                if r > best_r:
                    best_r, best_fn = r, fn
            if declared:
                mark_unchecked(env, "L%d 引文" % ln,
                               "引文含方括号声明改动，跳过逐字回查；"
                               "与材料最近似（%s, %.3f）" % (best_fn, best_r))
                continue
            thr = 1.0 - 2.0 / max(len(qd), 1)   # 1-2 字差异 → altered
            if len(qd) >= 4 and 0.999 > best_r >= thr:
                n_altered += 1
                add_violation(env, "QUOTE_ALTERED", target="L%d 引文" % ln,
                              expected="与材料逐字一致，或用方括号声明改动",
                              actual="与材料 %s 有 1-2 字差异（相似度 %.3f），"
                                     "未声明改动：%s" % (best_fn, best_r, q[:60]),
                              locator="L%d" % ln)
            else:
                n_ghost += 1
                add_violation(env, "GHOST_QUOTE", target="L%d 引文" % ln,
                              expected="引文逐字见于材料（空白归一）",
                              actual="材料中不存在（最近似 %s, 相似度 %.3f）：%s"
                                     % (best_fn or "-", best_r, q[:60]),
                              locator="L%d" % ln)

    env["metrics"] = {"n_quotes": len(quotes), "n_materials": len(mats),
                      "n_verbatim": n_ok, "n_altered": n_altered,
                      "n_ghost": n_ghost}
    env["summary"] = ("quotes=%d, verbatim=%d, altered=%d, ghost=%d"
                      % (len(quotes), n_ok, n_altered, n_ghost))
    env["next_actions"] = [
        "GHOST_QUOTE：删除或改写无法回查的引文；绝不保留疑似编造引文",
        "QUOTE_ALTERED：恢复逐字原文，或用方括号 […] 显式声明改动",
        "MATERIAL_MISSING：补齐材料目录后重跑本命令",
    ]
    _write_out(env, ns)


# ==================================================================== scope
def cmd_scope(env, ns):
    """忠实/锁定范围：LOCKED_SEGMENT_CHANGED / BOUNDARY_DELETED / SCOPE_VIOLATION。"""
    orig_path = _ns(ns, "original")
    edit_path = _ns(ns, "edited")
    rules_path = _ns(ns, "rules")
    if not orig_path or not edit_path or not rules_path:
        fail_command("USAGE_ERROR",
                     "scope 需要 --original <原文> --edited <改后> --rules <规则 JSON>")
    original = _read_text(orig_path, "original")
    edited = _read_text(edit_path, "edited")
    rules = read_json(rules_path)
    if not isinstance(rules, dict):
        fail_command("JSON_INVALID", "rules 顶层必须是对象 "
                     "{locked_segments, protected_patterns, authorized_ranges}",
                     {"path": rules_path})
    bind_artifact(env, orig_path)
    bind_artifact(env, edit_path)
    bind_artifact(env, rules_path)

    locked = rules.get("locked_segments") or []
    patterns = rules.get("protected_patterns") or []
    ranges = rules.get("authorized_ranges") or []
    for i, r in enumerate(ranges):
        if not isinstance(r, dict) or not isinstance(r.get("start"), int) \
                or not isinstance(r.get("end"), int) or r["start"] > r["end"]:
            fail_command("CONFIG_INVALID",
                         "authorized_ranges[%d] 须为 {start:int<=end:int, desc}" % i,
                         {"index": i})

    edit_dense = _norm_dense(edited)
    orig_lines = original.split("\n")
    edit_lines = edited.split("\n")

    # ① 锁定段逐字（空白归一后字符串比对，等价哈希语义）
    n_lock = 0
    for seg in locked:
        if _norm_dense(seg) not in edit_dense:
            seg_ln = next((i for i, l in enumerate(orig_lines, 1)
                           if _norm_dense(seg)[:20] in _norm_dense(l)), 0)
            n_lock += 1
            add_violation(env, "LOCKED_SEGMENT_CHANGED",
                          target=str(seg)[:60],
                          expected="锁定段在 edited 中逐字保留（空白归一）",
                          actual="未逐字找到该段",
                          locator="L%d" % seg_ln if seg_ln else "")

    # ② 保护模式命中的句子不得被删/改写
    n_bnd = 0
    for pat in patterns:
        try:
            rx = re.compile(pat)
        except re.error as exc:
            fail_command("CONFIG_INVALID", "protected_patterns 非法正则 %r：%s"
                         % (pat, exc))
        for lineno, line in enumerate(orig_lines, 1):
            if not rx.search(line):
                continue
            if _norm_dense(line) and _norm_dense(line) not in edit_dense:
                n_bnd += 1
                add_violation(env, "BOUNDARY_DELETED",
                              target="protected: %s" % pat,
                              expected="保护模式命中的句子保持原样",
                              actual="该句在 edited 中被删除或改写：%s"
                                     % _norm_ws(line)[:60],
                              locator="L%d" % lineno)

    # ③ difflib 行对齐：改动落在 authorized_ranges 之外 → SCOPE_VIOLATION
    n_scope = 0
    if ranges:
        def in_range(ln):
            return any(r["start"] <= ln <= r["end"] for r in ranges)
        sm = difflib.SequenceMatcher(
            a=[l.strip() for l in orig_lines],
            b=[l.strip() for l in edit_lines], autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            if tag in ("replace", "delete"):
                changed = list(range(i1 + 1, i2 + 1))
            else:  # insert：归因于其后原文行
                changed = [min(i1 + 1, len(orig_lines))]
            for ln in changed:
                if not in_range(ln):
                    n_scope += 1
                    add_violation(env, "SCOPE_VIOLATION",
                                  target="original L%d" % ln,
                                  expected="改动限于授权范围 %s"
                                           % ["%d-%d(%s)" % (r["start"], r["end"],
                                                             r.get("desc", ""))
                                              for r in ranges],
                                  actual="授权范围外被%s：%s"
                                         % ({"replace": "改写", "delete": "删除",
                                             "insert": "插入"}[tag],
                                          (orig_lines[ln - 1] if ln - 1 < len(orig_lines)
                                           else "")[:60]),
                                  locator="L%d" % ln)
    else:
        mark_unchecked(env, "authorized_ranges",
                       "规则未给授权行范围，跳过范围外改动检查（锁定段/保护模式仍核对）")

    env["metrics"] = {"n_locked": len(locked), "n_patterns": len(patterns),
                      "n_ranges": len(ranges),
                      "n_locked_changed": n_lock, "n_boundary_deleted": n_bnd,
                      "n_scope_violation": n_scope}
    env["summary"] = ("locked=%d changed=%d, boundary_deleted=%d, scope_violation=%d"
                      % (len(locked), n_lock, n_bnd, n_scope))
    env["next_actions"] = [
        "LOCKED_SEGMENT_CHANGED：回滚锁定段至逐字原文；确需改动先解除规则锁定并留记录",
        "BOUNDARY_DELETED：恢复保护模式命中的句子，或在 rules 中显式解除保护",
        "SCOPE_VIOLATION：把授权范围外的改动回滚，或扩充 authorized_ranges 并注明理由",
    ]
    _write_out(env, ns)


# ==================================================================== structure
def _classify_heading(line):
    """识别章节标题行 → 规范章节 key；非标题行 → None。"""
    s = line.strip()
    if not s or len(s) > 60:
        return None
    s = re.sub(r"^[#>*\s]+", "", s)
    s = re.sub(r"^(?:第?[一二三四五六七八九十百\d]+[章节部分]?[、.．:：]?\s+"
               r"|[（(]?[一二三四五六七八九十\d]+[)）、.．]\s*)", "", s)
    s = s.strip().strip("*").strip()
    if not s:
        return None
    low = s.lower()
    for key, words in _SECTION_LEXICON.items():
        for w in words:
            if w.isascii():
                if re.match(re.escape(w) + r"\b", low):
                    return key
            elif low.startswith(w):
                return key
    return None


def cmd_structure(env, ns):
    """必备章节缺失 / 顺序异常 / 标题统计与行号回链。"""
    ms_path = _ns(ns, "manuscript") or (list(_ns(ns, "paths") or []) + [None])[0]
    if not ms_path:
        fail_command("USAGE_ERROR", "structure 需要 --manuscript <稿件文本>")
    text = _read_text(ms_path, "manuscript")
    bind_artifact(env, ms_path)

    found = []  # (key, lineno, raw_title)
    for lineno, line in enumerate(text.split("\n"), 1):
        key = _classify_heading(line)
        if key:
            found.append((key, lineno, _norm_ws(line)))

    present = [k for k, _, _ in found]
    for req in _REQUIRED_SECTIONS:
        if req not in present:
            add_violation(env, "SECTION_MISSING", target=req,
                          expected="必备章节：%s（中英词表：%s）"
                                   % ("/".join(_REQUIRED_SECTIONS),
                                      "/".join(_SECTION_LEXICON[req])),
                          actual="未找到对应章节标题")

    seq = [(k, ln) for k, ln, _ in found if k in _SECTION_ORDER]
    idx_seq = [_SECTION_ORDER.index(k) for k, _ in seq]
    if idx_seq != sorted(idx_seq):
        detail = ["%s(L%d)" % (k, ln) for k, ln in seq]
        mark_unchecked(env, "section-order",
                       "ORDER_ANOMALY：章节顺序异常（如结果在方法之前）：%s；"
                       "不拦截，请人工确认是否目标期刊体例" % " → ".join(detail))

    env["metrics"] = {
        "n_headings": len(found),
        "sections": [{"section": k, "line": ln, "title": t}
                     for k, ln, t in found],
        "missing": [r for r in _REQUIRED_SECTIONS if r not in present],
    }
    env["summary"] = ("headings=%d, missing=%d"
                      % (len(found),
                         len([r for r in _REQUIRED_SECTIONS if r not in present])))
    env["next_actions"] = [
        "SECTION_MISSING：补齐必备章节（摘要/引言/方法/结果/讨论），或确认目标体例豁免",
        "ORDER_ANOMALY（unchecked）：核对章节顺序是否符合目标期刊要求",
    ]
    _write_out(env, ns)
