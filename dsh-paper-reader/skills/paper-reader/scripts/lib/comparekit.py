#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""comparekit.py — P2 翻译与多文档比较命令实现（纯 Python 3 标准库）。

实现 readkit.py 调度器约定的 5 个命令（签名固定为 (env, ns)，就地填充信封，
绝不 finalize / 绝不 sys.exit）：

  cmd_translate  translate  原文 vs 译文逐句对齐锚点核验
                            NUMBER_LOST / UNIT_ALTERED / REF_LOST /
                            NEGATION_LOST / QUALIFIER_LOST；对齐失败句记 unchecked
  cmd_glossary   glossary   术语表 vs 译文一致性
                            TERM_INCONSISTENT（表内一源多译）/
                            TERM_VIOLATION（非术语表规定写法）+ 覆盖率 metrics
  cmd_compare    compare    多文档共同字段抽取核验
                            FIELD_MISSING / FIELD_NO_PROVENANCE /
                            PROVENANCE_NOT_IN_SOURCE / RULE_UNDECLARED
  cmd_align      align      方法-条件对齐矩阵三态判定核验
                            PAIR_UNJUDGED / VERDICT_INCONSISTENT /
                            VERDICT_NO_BASIS / BASIS_MISSING
  cmd_conflict   conflict   跨论文结论冲突与证据回链
                            CONFLICT_NO_ATTRIBUTION / EVIDENCE_NOT_IN_SOURCE
                            + 方向×强度统计 metrics

铁律落实：
  1. 纯标准库（json/re/os/hashlib 经 envelope/difflib），零第三方零网络。
  2. 绝不裸异常：一切可预见失败 → fail_command(FigkitError)；
     每条命中给行号 / 论文 id，不黑箱。
  3. 句对齐失败记 unchecked 不拦；全部判定词表做成模块常量（可审计）。
  4. env['next_actions'] 写人工接管步骤。

复用来源（competition-p5 已验证实现 + 同族插件内核）：
  dec-reading-q3 term_tool.py       UNITS/NUM_UNIT_RE/norm_number_in/unit_present/
                                    FIGTAB_RE/CITNUM_RE/EQREF_RE/eqref_present/
                                    figtab_present/term_in_text 词边界判定
  dec-reading-q3 validate_result.py 逐字引文回原文（空白归一后包含比对）
  dec-reading-q4 validate_and_render.py  quote 逐字回查 + 数字须出自引文
  dsh-sci-writing texkit.py         cmd_terms 表内一致 + 滑窗近似写法判定
  dsh-sci-writing fidelitykit.py    数字/否定比对模式 + _write_out 落盘惯例
"""
import difflib
import itertools
import json
import os
import re

try:  # 包内相对导入（readkit.py 调度路径）
    from .envelope import (FigkitError, add_violation, bind_artifact,
                           fail_command, mark_unchecked, read_json,
                           sha256_file)
except ImportError:  # 允许独立脚本方式调试
    from envelope import (FigkitError, add_violation, bind_artifact,
                          fail_command, mark_unchecked, read_json,
                          sha256_file)

__all__ = ["cmd_translate", "cmd_glossary", "cmd_compare",
           "cmd_align", "cmd_conflict"]

_CJK_RUN_RE = re.compile(r"[一-鿿]+")
_EN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-]*")

# ==================================================================== 通用工具

def _ns(ns, name, default=None):
    return getattr(ns, name, default)


def _positional(ns, idx):
    paths = list(_ns(ns, "paths") or [])
    return paths[idx] if len(paths) > idx else None


def _norm_ws(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def _read_text(path, label):
    """读 UTF-8 文本；一切失败 → FigkitError（绝不裸异常）。"""
    if not path:
        fail_command("USAGE_ERROR", "缺少参数：%s" % label)
    if not os.path.exists(path):
        fail_command("INPUT_NOT_FOUND", "%s 不存在：%s" % (label, path),
                     {"path": path})
    if os.path.isdir(path):
        fail_command("USAGE_ERROR", "%s 是目录而非文件：%s" % (label, path),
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


def _write_out(env, ns):
    """--out 指定时把信封快照落盘并绑哈希（不 finalize，由调度器收尾）。"""
    out = _ns(ns, "out")
    if not out:
        return
    outdir = os.path.dirname(os.path.abspath(out))
    if outdir and not os.path.isdir(outdir):
        try:
            os.makedirs(outdir, exist_ok=True)
        except OSError as exc:
            fail_command("OUTPUT_UNWRITABLE", "无法创建输出目录 %s：%s"
                         % (outdir, exc), {"path": outdir})
    try:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(env, ensure_ascii=False, indent=2))
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "无法写出 %s：%s" % (out, exc),
                     {"path": out})
    bind_artifact(env, out, must_exist=True)


def _paper_txt_path(papers_dir, paper_id):
    """论文原文文件约定：<papers_dir>/<paper_id>.txt。"""
    if not papers_dir or not paper_id:
        return None
    p = os.path.join(papers_dir, "%s.txt" % paper_id)
    return p if os.path.isfile(p) else None


def _quote_in_text(quote, text):
    """逐字回查：空白归一后包含比对（复用 validate_result.py 口径）。"""
    q = _norm_ws(quote)
    return bool(q) and q in _norm_ws(text)


def _line_of(text, needle):
    """needle（空白归一）在 text 中的首个 1-based 行号；找不到返回 None。"""
    n = _norm_ws(needle)
    if not n:
        return None
    for i, line in enumerate(text.split("\n"), 1):
        if n in _norm_ws(line):
            return i
    return None


# ==================================================================== translate
# ---------------------------------------------------------------- 词表（模块常量）
# 数字 + 可选单位（长单位在前，避免 m 吃掉 mg/mL/min；复用 term_tool.py UNITS）
UNITS = ("%|‰|°C|°F|K|eV|meV|keV|nm|µm|μm|um|mm|cm|dm|m|km|pm|Å|"
         "kg|mg|µg|ug|g|t|mL|µL|uL|L|mol|mmol|µmol|umol|mM|µM|uM|M|"
         "ms|µs|us|ns|ps|s|min|h|d|"
         "mV|kV|V|mA|µA|uA|A|kA|mW|kW|W|kWh|"
         "Pa|kPa|MPa|GPa|bar|mbar|atm|Torr|"
         "mJ|kJ|MJ|J|cal|kcal|Wh|Hz|kHz|MHz|GHz|"
         "ppm|ppb|wt%|at%|mol%|vol%|"
         "mAh/g|mA/g|mA/cm2|mA cm-2|cm-2|cm2|m2/g|g/L|mg/L|"
         "rpm|r/min|K/min|°C/min|C/s|mV/s|wt\\.%")
NUM_UNIT_RE = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?(?:\s*[×x]\s*10\^?-?\d+|\s*E-?\d+)?)"
                         r"(\s*(?:" + UNITS + r"))?(?![\w(])", re.I)

# 单位中文等价写法（英→中翻译时单位允许换成等价写法，不算 UNIT_ALTERED）
UNIT_ZH = {"°C": ["°C", "℃"], "°F": ["°F", "℉"], "µm": ["µm", "μm", "um", "微米"],
           "µL": ["µL", "μL", "uL", "微升"], "µg": ["µg", "μg", "ug", "微克"],
           "wt%": ["wt%", "wt.%", "质量分数"], "%": ["%", "％"],
           "kPa": ["kPa", "千帕"], "MPa": ["MPa", "兆帕"], "Pa": ["Pa", "帕"],
           "mg": ["mg", "毫克"], "kg": ["kg", "千克"], "g": ["g", "克"],
           "mL": ["mL", "毫升"], "L": ["L", "升"], "nm": ["nm", "纳米"],
           "h": ["h", "小时"], "min": ["min", "分钟"], "s": ["s", "秒"]}

# 图表/公式/文献编号锚点（复用 term_tool.py）
FIGTAB_RE = re.compile(r"\b(Fig(?:ure)?s?\.?|Table|Scheme|图|表)\s*([S]?\d+(?:\.\d+)?)", re.I)
CITNUM_RE = re.compile(r"\[\d+(?:\s*[,\-–]\s*\d+)*\]")
EQREF_RE = re.compile(r"\((\d{1,3}[a-z]?)(?=[),.\s])")   # 公式编号 (3)；排除 (2024) 年份
EQ_PAT = r"(?:式|公式|Eq\.?|Equation)\s*[（(]?\s*%s(?![\d.])"
FIG_KIND_PAT = {"fig": [r"图\s*%s", r"Figure\s*%s", r"Fig\.?\s*%s"],
                "table": [r"表\s*%s", r"Table\s*%s"],
                "scheme": [r"方案\s*%s", r"Scheme\s*%s", r"路线\s*%s"]}

# 否定线索：原文命中任一则译文必须含任一译侧否定线索（含中文源→英文译方向）
_NEG_SRC_RES = [
    re.compile(r"\bnot\b", re.I), re.compile(r"\bno\b", re.I),
    re.compile(r"\bnever\b", re.I), re.compile(r"\bwithout\b", re.I),
    re.compile(r"\bcannot\b|\bcould\s+not\b|\bunable\s+to\b", re.I),
    re.compile(r"\bfails?\s+to\b|\bfailed\s+to\b", re.I),
]
_NEG_SRC_ZH = ("未", "无", "不")
_NEG_TGT_ZH = ("不", "未", "无", "没有", "并非", "从不", "从未", "决不", "绝不",
               "不能", "无法", "未能", "无需", "未经")
_NEG_TGT_EN_RE = re.compile(
    r"\b(not|no|never|without|cannot|nor|neither)\b|n't\b", re.I)

# 限定条件线索：原文含条件从句标记则译文须保留条件表达
_QUAL_SRC_RES = [
    re.compile(r"\bonly\s+if\b", re.I), re.compile(r"\bunder\b", re.I),
    re.compile(r"\bwhen\b", re.I), re.compile(r"\bwhenever\b", re.I),
    re.compile(r"\bunless\b", re.I), re.compile(r"\bprovided\s+that\b", re.I),
    re.compile(r"\bas\s+long\s+as\b", re.I),
    re.compile(r"在[^。；，,]{0,15}条件下"), re.compile(r"仅当"), re.compile(r"只有当"),
]
_QUAL_TGT_ZH = ("当", "若", "如果", "时", "条件下", "情况下", "仅当", "只有",
                "除非", "前提", "才")
_QUAL_TGT_EN_RE = re.compile(
    r"\b(if|when|whenever|under|unless|provided|only|given)\b", re.I)


def _norm_number(num):
    """数字归一（复用 term_tool.py norm_number）。"""
    n = num.replace(",", "").strip()
    n = re.sub(r"\s*[×x]\s*10\^?", "e", n)
    try:
        return "%.10g" % float(n)
    except ValueError:
        return n


def _norm_number_in(value, tr):
    """归一数值是否出现在译文中（复用 term_tool.py norm_number_in）。"""
    v = value.replace(",", "")
    cand = {v, v.rstrip("0").rstrip(".") if "." in v else v}
    try:
        f = float(v)
        cand.add(str(int(f)) if f == int(f) else str(f))
        cand.add("%.10g" % f)
        cand.add("{:,}".format(int(f)) if f == int(f) and abs(f) >= 1000 else v)
    except ValueError:
        pass
    trn = tr.replace(",", "")
    return any(c and (c in trn or c in tr) for c in cand)


def _unit_present(unit, tr):
    if not unit:
        return True
    u = unit.strip()
    cands = [u] + UNIT_ZH.get(u, [])
    return any(c in tr for c in cands)


def _eqref_present(ref, tr):
    """"(3)" 原样保留，或写作 式(3)/公式(3)/Eq.(3)（复用 term_tool.py）。"""
    if "(%s)" % ref in tr or "（%s）" % ref in tr:
        return True
    return re.search(EQ_PAT % re.escape(ref), tr) is not None


def _figtab_present(anchor, tr):
    """"Figure 2"→ 须保留 Figure 2 / 图 2；不接受 128 里的 2（复用 term_tool.py）。"""
    parts = anchor.split()
    kind, num = parts[0].lower(), parts[-1]
    key = "table" if kind.startswith(("tab", "表")) else (
        "scheme" if kind.startswith("sch") else "fig")
    for pat in FIG_KIND_PAT[key]:
        if re.search(pat % re.escape(num), tr):
            return True
    return anchor in tr


_SENT_EN_SPLIT = re.compile(r"(?<=[a-z0-9%)\]”\"])\.\s+(?=[A-Z0-9(（\"“])")
_SENT_ZH_SPLIT = re.compile(r"(?<=[。！？!?])")


def _strip_refs(s):
    """数字抽取前剔除图表/文献/公式编号（编号里的数字归 REF_LOST 管，
    避免与 NUMBER_LOST 双重计数；fidelitykit.py _strip_cites 同思路）。"""
    t = CITNUM_RE.sub(" ", s)
    t = FIGTAB_RE.sub(" ", t)
    t = EQREF_RE.sub(" ", t)
    return t


def _line_units(text):
    """按行切分：[(lineno, line_text)]，空行跳过。"""
    return [(ln, l.strip()) for ln, l in enumerate((text or "").split("\n"), 1)
            if l.strip()]


def _sent_units(text):
    """按句切分（行内再分句）：[(lineno, sentence)]。"""
    out = []
    for ln, line in _line_units(text):
        pieces = []
        for chunk in _SENT_ZH_SPLIT.split(line):
            for piece in _SENT_EN_SPLIT.split(chunk):
                s = piece.strip()
                if s:
                    pieces.append(s)
        for s in (pieces or [line]):
            out.append((ln, s))
    return out


def _align_units(env, src_text, tgt_text):
    """逐句对齐：行数一致按行对齐，否则句数一致按句对齐，
    否则按下标尽力对齐并把多余原文句记 unchecked（对齐失败不拦）。

    返回 [(src(lineno, sent), tgt(lineno, sent)), ...]。
    """
    sl, tl = _line_units(src_text), _line_units(tgt_text)
    if sl and len(sl) == len(tl):
        return list(zip(sl, tl))
    ss, ts = _sent_units(src_text), _sent_units(tgt_text)
    if ss and len(ss) == len(ts):
        return list(zip(ss, ts))
    env.setdefault("metrics", {})["alignment_mode"] = "partial"
    n = min(len(ss), len(ts))
    pairs = list(zip(ss[:n], ts[:n]))
    for ln, s in ss[n:]:
        mark_unchecked(env, "原文句 L%d" % ln,
                       "ALIGNMENT_FAILED：原文 %d 句 vs 译文 %d 句，该句无对应译文句，"
                       "未做锚点核验：%s" % (len(ss), len(ts), s[:60]))
    for ln, s in ts[n:]:
        mark_unchecked(env, "译文句 L%d" % ln,
                       "译文多出句子，无原文对应（可能漏译他句或增译）：%s" % s[:60])
    if not pairs:
        mark_unchecked(env, "全文", "原文/译文均为空或完全无法对齐，锚点核验未执行")
    return pairs


def _has_negation_src(s):
    return any(rx.search(s) for rx in _NEG_SRC_RES) or any(m in s for m in _NEG_SRC_ZH)


def _has_negation_tgt(s):
    return any(m in s for m in _NEG_TGT_ZH) or bool(_NEG_TGT_EN_RE.search(s))


def _has_qualifier_src(s):
    return any(rx.search(s) for rx in _QUAL_SRC_RES)


def _has_qualifier_tgt(s):
    return any(m in s for m in _QUAL_TGT_ZH) or bool(_QUAL_TGT_EN_RE.search(s))


def cmd_translate(env, ns):
    """译文保真：数字/单位/图表公式文献编号/否定/限定条件 逐对齐句核验。"""
    src_path = _ns(ns, "source") or _positional(ns, 0)
    tgt_path = _ns(ns, "translation") or _positional(ns, 1)
    if not src_path or not tgt_path:
        fail_command("USAGE_ERROR",
                     "translate 需要 --source <原文> 与 --translation <译文>")
    src = _read_text(src_path, "source")
    tgt = _read_text(tgt_path, "translation")
    bind_artifact(env, src_path)
    bind_artifact(env, tgt_path)

    pairs = _align_units(env, src, tgt)
    n_num = n_unit = n_ref = n_neg = n_qual = 0
    for (s_ln, s_tx), (t_ln, t_tx) in pairs:
        loc = "L%d->L%d" % (s_ln, t_ln)
        # ① 数字保留 + 单位符号不变（编号引用中的数字剔除，见 _strip_refs）
        for m in NUM_UNIT_RE.finditer(_strip_refs(s_tx)):
            raw_num, unit = m.group(1), (m.group(2) or "").strip()
            if not _norm_number_in(_norm_number(raw_num), t_tx):
                n_num += 1
                add_violation(env, "NUMBER_LOST", target=tgt_path,
                              expected="译文对应句保留数字 %s" % m.group(0).strip(),
                              actual="译文句未见该数字：%s" % t_tx[:80],
                              locator=loc, source_sentence=s_tx[:120])
            elif unit and not _unit_present(unit, t_tx):
                n_unit += 1
                add_violation(env, "UNIT_ALTERED", target=tgt_path,
                              expected="单位 %s 保留（允许等价写法 %s）"
                                       % (unit, UNIT_ZH.get(unit, [])),
                              actual="译文句未见该单位：%s" % t_tx[:80],
                              locator=loc, source_sentence=s_tx[:120])
        # ② 图表/公式/文献编号保留
        for a, b in FIGTAB_RE.findall(s_tx):
            anchor = "%s %s" % (a, b)
            if not _figtab_present(anchor, t_tx):
                n_ref += 1
                add_violation(env, "REF_LOST", target=tgt_path,
                              expected="译文对应句保留图表编号 %s" % anchor,
                              actual="译文句未见该编号：%s" % t_tx[:80],
                              locator=loc, source_sentence=s_tx[:120])
        for c in CITNUM_RE.findall(s_tx):
            if c not in t_tx and c.replace("[", "［").replace("]", "］") not in t_tx:
                n_ref += 1
                add_violation(env, "REF_LOST", target=tgt_path,
                              expected="译文对应句逐字保留文献编号 %s" % c,
                              actual="译文句未见该编号：%s" % t_tx[:80],
                              locator=loc, source_sentence=s_tx[:120])
        for ref in EQREF_RE.findall(s_tx):
            if not _eqref_present(ref, t_tx):
                n_ref += 1
                add_violation(env, "REF_LOST", target=tgt_path,
                              expected="译文对应句保留公式编号 (%s)" % ref,
                              actual="译文句未见该编号：%s" % t_tx[:80],
                              locator=loc, source_sentence=s_tx[:120])
        # ③ 否定保留
        if _has_negation_src(s_tx) and not _has_negation_tgt(t_tx):
            n_neg += 1
            add_violation(env, "NEGATION_LOST", target=tgt_path,
                          expected="译文对应句保留否定：%s" % s_tx[:80],
                          actual="译文句未见任何否定线索：%s" % t_tx[:80],
                          locator=loc)
        # ④ 限定条件保留
        if _has_qualifier_src(s_tx) and not _has_qualifier_tgt(t_tx):
            n_qual += 1
            add_violation(env, "QUALIFIER_LOST", target=tgt_path,
                          expected="译文对应句保留限定条件：%s" % s_tx[:80],
                          actual="译文句未见任何条件线索：%s" % t_tx[:80],
                          locator=loc)

    env["metrics"].update({
        "n_src_units": len(_line_units(src)), "n_tgt_units": len(_line_units(tgt)),
        "n_aligned_pairs": len(pairs),
        "n_number_lost": n_num, "n_unit_altered": n_unit, "n_ref_lost": n_ref,
        "n_negation_lost": n_neg, "n_qualifier_lost": n_qual,
    })
    env["summary"] = ("pairs=%d, number=%d, unit=%d, ref=%d, negation=%d, qualifier=%d"
                      % (len(pairs), n_num, n_unit, n_ref, n_neg, n_qual))
    env["next_actions"] = [
        "NUMBER_LOST/UNIT_ALTERED：逐句补回丢失数字并核对单位（°C/℃ 等等价写法已豁免）",
        "REF_LOST：恢复 Fig./Table/式(n)/[n] 编号，逐一回原文确认编号未错位",
        "NEGATION_LOST/QUALIFIER_LOST：恢复否定与限定条件；这两类丢失会反转结论，必须人工逐句复核",
        "ALIGNMENT_FAILED（unchecked）：补齐译文缺失句后重跑 translate",
    ]
    _write_out(env, ns)


# ==================================================================== glossary

def _term_variants_present(variants, text):
    """术语合法写法集合中任一出现于 text（英文按词边界，允许复数 s）。"""
    for term in variants:
        if re.search(r"[A-Za-z]", term):
            if re.search(r"(?<![A-Za-z0-9])" + re.escape(term) + r"s?\b",
                         text, re.I):
                return True
        elif term and term in text:
            return True
    return False


def _cjk_near_misses(target, legal, text, max_reports=5):
    """中文目标译名的近似违规写法：同长 CJK 滑窗 + difflib 相似度阈值。
    与任一合法写法 / 已命中窗口占用区间重叠的窗口跳过（否则同一处写法
    位移一位即重复误报）；3 字词要求窗口首字与目标首字相同以压低误报
    （启发式：如「学习速度」中的「学习速」仍可能命中，需人工确认）。
    返回 [(lineno, window)]（每个 window 只报首次）。"""
    L = len(target)
    if L < 3:
        return []
    thr = 0.75 if L >= 4 else 0.66
    cjk_legal = [v for v in legal if v and not re.search(r"[A-Za-z]", v)]
    hits, seen = [], set()
    for ln, line in enumerate(text.split("\n"), 1):
        for run in _CJK_RUN_RE.findall(line):
            spans = []
            for v in cjk_legal:
                start = 0
                while True:
                    j = run.find(v, start)
                    if j < 0:
                        break
                    spans.append((j, j + len(v)))
                    start = j + 1
            for i in range(0, len(run) - L + 1):
                if any(i < e and i + L > s for s, e in spans):
                    continue
                w = run[i:i + L]
                if w in legal or w in seen:
                    continue
                if L == 3 and w[0] != target[0]:
                    continue
                ratio = difflib.SequenceMatcher(None, w, target).ratio()
                if thr <= ratio < 1.0:
                    seen.add(w)
                    hits.append((ln, w))
                    spans.append((i, i + L))  # 命中区间同样保护，避免位移重报
                    if len(hits) >= max_reports:
                        return hits
    return hits


def _en_near_misses(canon_tokens, legal_token_sets, legal_raw, text,
                    max_reports=5):
    """英文目标译名的近似违规写法（复用 texkit.py cmd_terms 滑窗判定）：
    token 滑窗长度 = 规范写法 token 数；窗口末 token 与规范末 token（中心词）
    相同且重叠 ≥ ceil(n/2)，且窗口不属于任何合法写法 → 违规。
    单词术语：大小写/变体写法不同即违规（token 级，按词边界）。"""
    n = len(canon_tokens)
    if n == 0:
        return []
    stream = [(m.group(0), text[:m.start()].count("\n") + 1)
              for m in _EN_TOKEN_RE.finditer(text)]
    hits, seen = [], set()
    if n == 1:
        canon = canon_tokens[0]
        for tok, ln in stream:
            tl = tok.lower()
            if tl == canon or tl == canon + "s":
                if tok not in legal_raw and tok not in {r + "s" for r in legal_raw}:
                    if tok not in seen:
                        seen.add(tok)
                        hits.append((ln, tok))
        return hits[:max_reports]
    need = -(-n // 2)  # ceil(n/2)
    for i in range(0, len(stream) - n + 1):
        win = tuple(t.lower() for t, _ in stream[i:i + n])
        if win in legal_token_sets:
            continue
        if win[-1] != canon_tokens[-1]:
            continue
        if len(set(win) & set(canon_tokens)) < need:
            continue
        raw = " ".join(t for t, _ in stream[i:i + n])
        if raw.lower() in seen:
            continue
        seen.add(raw.lower())
        hits.append((stream[i][1], raw))
        if len(hits) >= max_reports:
            break
    return hits


def cmd_glossary(env, ns):
    """术语一致性：表内一源多译 / 译文非规定写法 / 术语覆盖统计。"""
    tgt_path = _ns(ns, "translation") or _positional(ns, 0)
    gl_path = _ns(ns, "glossary") or _positional(ns, 1)
    if not tgt_path or not gl_path:
        fail_command("USAGE_ERROR",
                     "glossary 需要 --translation <译文> 与 --glossary <术语表 JSON>")
    text = _read_text(tgt_path, "translation")
    entries = read_json(gl_path)
    bind_artifact(env, tgt_path)
    bind_artifact(env, gl_path)
    if not isinstance(entries, list):
        fail_command("JSON_INVALID",
                     "glossary 顶层必须是数组 [{source_term, target_term, aliases?}]",
                     {"path": gl_path})
    for i, e in enumerate(entries):
        if (not isinstance(e, dict)
                or not _norm_ws(str(e.get("source_term") or ""))
                or not _norm_ws(str(e.get("target_term") or ""))):
            fail_command("JSON_INVALID",
                         "glossary[%d] 缺 source_term/target_term" % i,
                         {"index": i})
        al = e.get("aliases")
        if al is not None and not (isinstance(al, list)
                                   and all(isinstance(x, str) for x in al)):
            fail_command("JSON_INVALID",
                         "glossary[%d].aliases 必须是字符串数组" % i, {"index": i})

    # ① 表内一致：同一 source_term 多个 target_term → TERM_INCONSISTENT
    by_src = {}
    for i, e in enumerate(entries):
        key = _norm_ws(str(e["source_term"])).lower()
        by_src.setdefault(key, []).append((i, e))
    n_inconsistent = 0
    canonical = {}
    for key, occ in by_src.items():
        targets = {_norm_ws(str(e["target_term"])).lower() for _, e in occ}
        canonical[key] = occ[0][1]
        if len(targets) > 1:
            n_inconsistent += 1
            add_violation(env, "TERM_INCONSISTENT", target=gl_path,
                          expected="同一 source_term 唯一 target_term",
                          actual="%s 对应多个译名：%s"
                                 % (occ[0][1]["source_term"],
                                    sorted({str(e["target_term"]) for _, e in occ})),
                          locator="entries %s" % [i for i, _ in occ],
                          hint="合并为一条并把其余译名并入 aliases")

    # ② 全文扫描：术语在用（某 target 变体出现）且出现非规定写法 → TERM_VIOLATION
    #    aliases 并入合法集合；同一 source_term 重复条目的全部写法并入合法集合。
    n_violation = 0
    covered = 0
    per_term = {}
    for key, occ in by_src.items():
        e = canonical[key]
        src_term = str(e["source_term"])
        tgt_term = str(e["target_term"])
        legal_raw = set()
        for _, oe in occ:
            legal_raw.add(_norm_ws(str(oe["target_term"])))
            for al in oe.get("aliases") or []:
                if _norm_ws(al):
                    legal_raw.add(_norm_ws(al))
        active = _term_variants_present(legal_raw, text)
        covered += int(active)
        per_term[src_term] = {"target_term": tgt_term,
                              "aliases": sorted(legal_raw - {tgt_term}),
                              "covered": active}
        if not active:
            continue
        if re.search(r"[A-Za-z]", tgt_term):
            canon_tokens = tuple(t.lower() for t in _EN_TOKEN_RE.findall(tgt_term))
            legal_token_sets = set()
            for v in legal_raw:
                if re.search(r"[A-Za-z]", v):
                    legal_token_sets.add(
                        tuple(t.lower() for t in _EN_TOKEN_RE.findall(v)))
            for ln, w in _en_near_misses(canon_tokens, legal_token_sets,
                                         legal_raw, text):
                n_violation += 1
                add_violation(env, "TERM_VIOLATION", target=tgt_path,
                              expected=tgt_term,
                              actual="%s（术语表规定 %s → %s%s）"
                                     % (w, src_term, tgt_term,
                                        "，合法别名 %s" % sorted(legal_raw - {tgt_term})
                                        if len(legal_raw) > 1 else ""),
                              locator="L%d" % ln, term=src_term)
        else:
            for ln, w in _cjk_near_misses(tgt_term, legal_raw, text):
                n_violation += 1
                add_violation(env, "TERM_VIOLATION", target=tgt_path,
                              expected=tgt_term,
                              actual="%s（术语表规定 %s → %s%s）"
                                     % (w, src_term, tgt_term,
                                        "，合法别名 %s" % sorted(legal_raw - {tgt_term})
                                        if len(legal_raw) > 1 else ""),
                              locator="L%d" % ln, term=src_term)

    # ③ 覆盖统计：术语表术语在译文出现率
    n_terms = len(by_src)
    env["metrics"].update({
        "n_glossary_terms": n_terms, "n_terms_covered": covered,
        "coverage_rate": round(covered / float(n_terms), 6) if n_terms else 1.0,
        "n_term_inconsistent": n_inconsistent, "n_term_violation": n_violation,
        "per_term": per_term,
    })
    env["summary"] = ("terms=%d, covered=%d (%.0f%%), inconsistent=%d, violation=%d"
                      % (n_terms, covered,
                         (100.0 * covered / n_terms) if n_terms else 100.0,
                         n_inconsistent, n_violation))
    env["next_actions"] = [
        "TERM_INCONSISTENT：术语表合并为一源一译，其余写法并入 aliases 后重跑",
        "TERM_VIOLATION：全文替换为术语表规定写法（或确认该写法合法并登记进 aliases）",
        "未覆盖术语（metrics.per_term covered=false）：确认译文是否遗漏该术语对应段落",
    ]
    _write_out(env, ns)


# ==================================================================== compare
_MISSING_VALUES = (None, "", "null", "None", "N/A", "n/a", "-", "--")


def cmd_compare(env, ns):
    """多文档共同字段抽取核验：字段齐全 / 来源标记 + 逐字回查 / 取值规则声明。"""
    fields_path = _ns(ns, "fields") or _positional(ns, 0)
    papers_dir = _ns(ns, "papers") or _positional(ns, 1)
    if not fields_path or not papers_dir:
        fail_command("USAGE_ERROR",
                     "compare 需要 --fields <共同字段 JSON> 与 --papers <论文目录>")
    fields = read_json(fields_path)
    bind_artifact(env, fields_path)
    if not isinstance(fields, list) or not fields:
        fail_command("JSON_INVALID",
                     "fields 顶层必须是非空数组 [{name, rule}]", {"path": fields_path})
    fnames = []
    for i, f in enumerate(fields):
        if not isinstance(f, dict) or not _norm_ws(str(f.get("name") or "")):
            fail_command("JSON_INVALID", "fields[%d] 缺 name" % i, {"index": i})
        fnames.append(str(f["name"]))
    if not os.path.isdir(papers_dir):
        fail_command("INPUT_NOT_FOUND", "papers 目录不存在：%s" % papers_dir,
                     {"path": papers_dir})

    # ③ 取值规则声明：rule 非空 → RULE_UNDECLARED
    n_rule = 0
    for i, f in enumerate(fields):
        if not _norm_ws(str(f.get("rule") or "")):
            n_rule += 1
            add_violation(env, "RULE_UNDECLARED", target=fields_path,
                          expected="字段 %s 声明取值规则 rule（口径/单位/优先级）"
                                   % f["name"],
                          actual="rule 为空",
                          locator="fields[%d]" % i)

    paper_files = sorted(f for f in os.listdir(papers_dir) if f.endswith(".json"))
    if not paper_files:
        fail_command("INPUT_NOT_FOUND",
                     "papers 目录无任何论文 JSON：%s" % papers_dir,
                     {"path": papers_dir})
    n_missing = n_noprov = n_notfound = 0
    n_cells = n_filled = n_prov_ok = 0
    unchecked_txt = set()
    for pf in paper_files:
        ppath = os.path.join(papers_dir, pf)
        paper = read_json(ppath)
        bind_artifact(env, ppath)
        if not isinstance(paper, dict) or not _norm_ws(str(paper.get("paper_id") or "")):
            fail_command("JSON_INVALID", "%s 缺 paper_id" % ppath, {"path": ppath})
        pid = str(paper["paper_id"])
        pfields = paper.get("fields")
        if not isinstance(pfields, dict):
            fail_command("JSON_INVALID", "%s 缺 fields 对象" % ppath,
                         {"path": ppath})
        # 原文逐字回查缓存（若目录有 <paper_id>.txt）
        txt_path = _paper_txt_path(papers_dir, pid)
        ptext = None
        if txt_path:
            ptext = _read_text(txt_path, "paper text %s" % pid)
            bind_artifact(env, txt_path)
        elif pid not in unchecked_txt:
            unchecked_txt.add(pid)
            mark_unchecked(env, pid,
                           "目录无 %s.txt 原文，source.quote 无法逐字回查，"
                           "仅核验来源标记存在性" % pid)
        for name in fnames:
            n_cells += 1
            cell = pfields.get(name)
            val = cell.get("value") if isinstance(cell, dict) else None
            # ① 字段齐全
            if val in _MISSING_VALUES or (isinstance(val, str)
                                          and not _norm_ws(val)):
                n_missing += 1
                add_violation(env, "FIELD_MISSING", target=pid,
                              expected="字段 %s 有抽取值" % name,
                              actual="缺失或为空",
                              locator="%s:fields.%s" % (pf, name))
                continue
            n_filled += 1
            # ② 来源标记：source.line + quote，且 quote 逐字回查原文
            src = cell.get("source") if isinstance(cell, dict) else None
            if (not isinstance(src, dict) or src.get("line") in (None, "")
                    or not _norm_ws(str(src.get("quote") or ""))):
                n_noprov += 1
                add_violation(env, "FIELD_NO_PROVENANCE", target=pid,
                              expected="字段 %s 带 source.line + source.quote"
                                       % name,
                              actual="source 标记不完整：%r" % (src,),
                              locator="%s:fields.%s" % (pf, name))
                continue
            if ptext is None:
                continue  # 已记 unchecked，无法回查不拦
            quote = str(src.get("quote"))
            if not _quote_in_text(quote, ptext):
                n_notfound += 1
                add_violation(env, "PROVENANCE_NOT_IN_SOURCE", target=pid,
                              expected="quote 逐字出现于 %s.txt" % pid,
                              actual="quote 未回查到：%s" % quote[:80],
                              locator="%s:fields.%s" % (pf, name))
            else:
                n_prov_ok += 1
                real_ln = _line_of(ptext, quote)
                try:
                    claimed_ln = int(src.get("line"))
                except (TypeError, ValueError):
                    claimed_ln = None
                if claimed_ln is not None and real_ln is not None \
                        and claimed_ln != real_ln:
                    mark_unchecked(env, "%s:fields.%s" % (pid, name),
                                   "quote 逐字回查通过但行号不符：声明 L%d，"
                                   "实际 L%d；请人工确认定位" % (claimed_ln, real_ln))

    env["metrics"].update({
        "n_papers": len(paper_files), "n_fields": len(fnames),
        "n_cells": n_cells, "n_filled": n_filled,
        "fill_rate": round(n_filled / float(n_cells), 6) if n_cells else 1.0,
        "n_provenance_verbatim_ok": n_prov_ok,
        "n_field_missing": n_missing, "n_field_no_provenance": n_noprov,
        "n_provenance_not_in_source": n_notfound,
        "n_rule_undeclared": n_rule,
    })
    env["summary"] = ("papers=%d, fields=%d, fill=%d/%d, no_provenance=%d, "
                      "not_in_source=%d, rule_undeclared=%d"
                      % (len(paper_files), len(fnames), n_filled, n_cells,
                         n_noprov, n_notfound, n_rule))
    env["next_actions"] = [
        "FIELD_MISSING：回原文补抽该字段；原文确实未报告时填 N/A 并在 rule 中声明该口径",
        "FIELD_NO_PROVENANCE/PROVENANCE_NOT_IN_SOURCE：为每个字段补 source.line+quote，"
        "quote 必须是原文逐字子串（空白归一后比对）",
        "RULE_UNDECLARED：在 fields 定义中补取值规则（口径/单位/多值冲突时的优先级）",
    ]
    _write_out(env, ns)


# ==================================================================== align
# 可比性三态
_VERDICTS = ("comparable", "subset", "incomparable")
# 关键条件：判定 VERDICT_INCONSISTENT / VERDICT_NO_BASIS 时比对的字段
KEY_CONDITIONS = ("dataset_version", "split", "metric")
# basis 是否说明差异的别名表（英文键 / 中文说法）
_CONDITION_ALIASES = {
    "dataset_version": ("dataset_version", "dataset", "version", "数据集", "版本"),
    "sample_size": ("sample_size", "sample", "样本", "样本量"),
    "split": ("split", "train", "test", "划分", "训练集", "测试集"),
    "baseline": ("baseline", "基线"),
    "metric": ("metric", "指标", "度量", "评价"),
}


def _norm_condition(v):
    return _norm_ws(str(v)).lower() if v is not None else ""


def cmd_align(env, ns):
    """方法-条件对齐矩阵：三态判定齐全 / 判定与条件一致 / basis 非空。"""
    mx_path = _ns(ns, "matrix") or _positional(ns, 0)
    if not mx_path:
        fail_command("USAGE_ERROR", "align 需要 --matrix <对齐矩阵 JSON>")
    matrix = read_json(mx_path)
    bind_artifact(env, mx_path)
    if not isinstance(matrix, dict):
        fail_command("JSON_INVALID", "matrix 顶层必须是对象 "
                     "{papers, conditions, comparability}", {"path": mx_path})
    papers = matrix.get("papers")
    if not isinstance(papers, list) or len(papers) < 2 \
            or not all(isinstance(p, str) and p for p in papers):
        fail_command("JSON_INVALID", "matrix.papers 必须是 ≥2 个论文 id 字符串数组",
                     {"path": mx_path})
    conditions = matrix.get("conditions") or {}
    if not isinstance(conditions, dict):
        fail_command("JSON_INVALID", "matrix.conditions 必须是对象",
                     {"path": mx_path})
    comp = matrix.get("comparability") or []
    if not isinstance(comp, list):
        fail_command("JSON_INVALID", "matrix.comparability 必须是数组",
                     {"path": mx_path})

    pair_map = {}
    n_basis_missing = 0
    for i, e in enumerate(comp):
        if not isinstance(e, dict) or not isinstance(e.get("pair"), list) \
                or len(e["pair"]) != 2:
            fail_command("JSON_INVALID",
                         "comparability[%d] 缺 pair: [a, b]" % i, {"index": i})
        a, b = str(e["pair"][0]), str(e["pair"][1])
        for pid in (a, b):
            if pid not in papers:
                fail_command("JSON_INVALID",
                             "comparability[%d].pair 引用未登记的论文 %s"
                             % (i, pid), {"index": i, "paper_id": pid})
        verdict = e.get("verdict")
        if verdict not in _VERDICTS:
            fail_command("JSON_INVALID",
                         "comparability[%d].verdict 必须是 %s 之一：%r"
                         % (i, list(_VERDICTS), verdict), {"index": i})
        key = frozenset((a, b))
        if key in pair_map:
            mark_unchecked(env, "pair %s-%s" % (a, b),
                           "重复判定条目，以首条为准")
            continue
        pair_map[key] = e
        # ③ basis 非空
        if not _norm_ws(str(e.get("basis") or "")):
            n_basis_missing += 1
            add_violation(env, "BASIS_MISSING", target="%s vs %s" % (a, b),
                          expected="判定 %s 须给 basis（判定依据）" % verdict,
                          actual="basis 为空",
                          locator="comparability[%d]" % i)

    # ① 三态判定齐全：每对论文有 comparability 条目
    n_unjudged = 0
    for a, b in itertools.combinations(papers, 2):
        if frozenset((a, b)) not in pair_map:
            n_unjudged += 1
            add_violation(env, "PAIR_UNJUDGED", target="%s vs %s" % (a, b),
                          expected="每对论文都有 comparability 判定",
                          actual="缺失", locator="papers")

    # ② 判定与条件一致性
    n_inconsistent = n_nobasis = 0
    for key, e in pair_map.items():
        a, b = sorted(key)
        ca, cb = conditions.get(a), conditions.get(b)
        if not isinstance(ca, dict) or not isinstance(cb, dict):
            mark_unchecked(env, "pair %s-%s" % (a, b),
                           "conditions 缺 %s 的条件记录，判定-条件一致性无法核验"
                           % (a if not isinstance(ca, dict) else b))
            continue
        diffs = [k for k in KEY_CONDITIONS
                 if _norm_condition(ca.get(k)) != _norm_condition(cb.get(k))]
        verdict = e["verdict"]
        basis = _norm_ws(str(e.get("basis") or ""))
        if not diffs and verdict == "incomparable":
            n_inconsistent += 1
            add_violation(env, "VERDICT_INCONSISTENT",
                          target="%s vs %s" % (a, b),
                          expected="关键条件（%s）全同 → 不应判 incomparable"
                                   % "/".join(KEY_CONDITIONS),
                          actual="判 incomparable，basis=%s" % (basis or "（空）"),
                          locator="comparability")
        if diffs and verdict == "comparable" and basis:
            mentioned = any(
                alias in basis
                for k in diffs for alias in _CONDITION_ALIASES.get(k, (k,)))
            if not mentioned:
                n_nobasis += 1
                add_violation(env, "VERDICT_NO_BASIS",
                              target="%s vs %s" % (a, b),
                              expected="关键条件 %s 不同却判 comparable，"
                                       "basis 须说明差异为何不影响可比性" % diffs,
                              actual="basis 未提及差异条件：%s" % basis[:80],
                              locator="comparability")

    n_pairs = len(papers) * (len(papers) - 1) // 2
    env["metrics"].update({
        "n_papers": len(papers), "n_pairs": n_pairs,
        "n_judged": len(pair_map), "n_unjudged": n_unjudged,
        "verdicts": {v: sum(1 for e in pair_map.values()
                            if e["verdict"] == v) for v in _VERDICTS},
        "n_verdict_inconsistent": n_inconsistent,
        "n_verdict_no_basis": n_nobasis, "n_basis_missing": n_basis_missing,
    })
    env["summary"] = ("pairs=%d, judged=%d, unjudged=%d, inconsistent=%d, "
                      "no_basis=%d, basis_missing=%d"
                      % (n_pairs, len(pair_map), n_unjudged, n_inconsistent,
                         n_nobasis, n_basis_missing))
    env["next_actions"] = [
        "PAIR_UNJUDGED：补齐每对论文的三态判定（comparable/subset/incomparable）",
        "VERDICT_INCONSISTENT：关键条件全同却判 incomparable，修正判定或在 basis 中说明其他不可比因素",
        "VERDICT_NO_BASIS/BASIS_MISSING：在 basis 中写明条件差异（数据集版本/划分/指标）及其对可比性的影响",
    ]
    _write_out(env, ns)


# ==================================================================== conflict
_DIRECTIONS = ("positive", "negative", "neutral")
_STRENGTHS = ("strong", "moderate", "weak")


def cmd_conflict(env, ns):
    """跨论文结论一致性：方向冲突归因 / 证据回链 / 强度×方向统计。"""
    claims_path = _ns(ns, "claims") or _positional(ns, 0)
    if not claims_path:
        fail_command("USAGE_ERROR", "conflict 需要 --claims <结论清单 JSON>")
    papers_dir = _ns(ns, "papers")
    claims = read_json(claims_path)
    bind_artifact(env, claims_path)
    if not isinstance(claims, list) or not claims:
        fail_command("JSON_INVALID",
                     "claims 顶层必须是非空数组 "
                     "[{paper_id, topic, claim, direction, strength, evidence}]",
                     {"path": claims_path})
    for i, c in enumerate(claims):
        if not isinstance(c, dict) or not _norm_ws(str(c.get("paper_id") or "")) \
                or not _norm_ws(str(c.get("claim") or "")):
            fail_command("JSON_INVALID",
                         "claims[%d] 缺 paper_id/claim" % i, {"index": i})
        if c.get("direction") not in _DIRECTIONS:
            fail_command("JSON_INVALID",
                         "claims[%d].direction 必须是 %s 之一：%r"
                         % (i, list(_DIRECTIONS), c.get("direction")),
                         {"index": i})
        if c.get("strength") not in _STRENGTHS:
            fail_command("JSON_INVALID",
                         "claims[%d].strength 必须是 %s 之一：%r"
                         % (i, list(_STRENGTHS), c.get("strength")),
                         {"index": i})

    # ② 证据回链：evidence.quote 在对应论文文件逐字回查
    n_evid_bad = 0
    ptext_cache = {}
    for i, c in enumerate(claims):
        pid = str(c["paper_id"])
        evd = c.get("evidence")
        quote = str(evd.get("quote")) if isinstance(evd, dict) else ""
        if not _norm_ws(quote):
            mark_unchecked(env, "claims[%d] %s" % (i, pid),
                           "缺 evidence.quote，证据无法回链；请人工补证据")
            continue
        if pid not in ptext_cache:
            ptext_cache[pid] = None
            if papers_dir:
                tp = _paper_txt_path(papers_dir, pid)
                if tp:
                    ptext_cache[pid] = (_read_text(tp, "paper text %s" % pid), tp)
                    bind_artifact(env, tp)
        if ptext_cache[pid] is None:
            mark_unchecked(env, "claims[%d] %s" % (i, pid),
                           "未提供 --papers 目录或目录无 %s.txt，quote 无法回查"
                           % pid)
            continue
        ptext, _ = ptext_cache[pid]
        if not _quote_in_text(quote, ptext):
            n_evid_bad += 1
            add_violation(env, "EVIDENCE_NOT_IN_SOURCE", target=pid,
                          expected="quote 逐字出现于 %s.txt" % pid,
                          actual="quote 未回查到：%s" % quote[:80],
                          locator="claims[%d]" % i,
                          claim=str(c["claim"])[:80])

    # ① 方向一致性：同 topic 内 positive vs negative 冲突须有 attribution
    by_topic = {}
    for i, c in enumerate(claims):
        topic = _norm_ws(str(c.get("topic") or "")) or "(no topic)"
        if not c.get("topic"):
            mark_unchecked(env, "claims[%d] %s" % (i, c.get("paper_id")),
                           "缺 topic 字段，归入 (no topic) 组做冲突判定")
        by_topic.setdefault(topic, []).append((i, c))
    n_conflict = n_noattr = n_attr = 0
    for topic, group in sorted(by_topic.items()):
        pos = [(i, c) for i, c in group if c["direction"] == "positive"]
        neg = [(i, c) for i, c in group if c["direction"] == "negative"]
        for (ia, ca), (ib, cb) in itertools.product(pos, neg):
            n_conflict += 1
            attr_a = _norm_ws(str(ca.get("attribution") or ""))
            attr_b = _norm_ws(str(cb.get("attribution") or ""))
            if attr_a or attr_b:
                n_attr += 1
                continue
            n_noattr += 1
            add_violation(env, "CONFLICT_NO_ATTRIBUTION",
                          target="%s vs %s" % (ca["paper_id"], cb["paper_id"]),
                          expected="方向冲突（positive vs negative）须有 attribution "
                                   "说明条件差异",
                          actual="双方均无 attribution：%s || %s"
                                 % (str(ca["claim"])[:60], str(cb["claim"])[:60]),
                          locator="topic=%s" % topic)

    # ③ 强度与方向一致性统计
    by_direction = {d: 0 for d in _DIRECTIONS}
    by_strength = {s: 0 for s in _STRENGTHS}
    cross = {}
    for c in claims:
        by_direction[c["direction"]] += 1
        by_strength[c["strength"]] += 1
        k = "%s_%s" % (c["strength"], c["direction"])
        cross[k] = cross.get(k, 0) + 1
    env["metrics"].update({
        "n_claims": len(claims), "n_topics": len(by_topic),
        "by_direction": by_direction, "by_strength": by_strength,
        "strength_x_direction": cross,
        "n_conflict_pairs": n_conflict,
        "n_conflict_attributed": n_attr,
        "n_conflict_no_attribution": n_noattr,
        "n_evidence_not_in_source": n_evid_bad,
    })
    env["summary"] = ("claims=%d, topics=%d, conflict_pairs=%d "
                      "(attributed=%d, no_attribution=%d), evidence_bad=%d"
                      % (len(claims), len(by_topic), n_conflict, n_attr,
                         n_noattr, n_evid_bad))
    env["next_actions"] = [
        "CONFLICT_NO_ATTRIBUTION：为冲突双方补 attribution（实验条件/数据集/阈值差异），"
        "或核实其中一方的 direction 判定",
        "EVIDENCE_NOT_IN_SOURCE：重抄 evidence.quote 为论文原文逐字子串并核对 line",
        "缺 evidence.quote 的 claim（unchecked）：补证据或从清单剔除该结论",
    ]
    _write_out(env, ns)
