#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""term_tool.py — 文献翻译 Skill 的核心机检工具（纯 Python 标准库，无第三方依赖）。

子命令（全部可用 `python3 scripts/term_tool.py <cmd> --help` 查看）：
  extract   抽取原文文本层 -> 段落清单 manifest.json（页码/段号/跨页/重复/异常信号）
  glossary  从 manifest 抽取候选领域术语 -> glossary_draft.tsv（待 Agent 填译名）
  align     manifest + translation_map.json -> 段落级双语对齐核验 align.json
  anchors   manifest + translation_map.json -> 数字/单位/公式/图表/引用/否定限定锚点核验 anchors.json
  terms     manifest + translation_map.json + glossary.tsv -> 术语一致性核验 terms.json
  render    translation_map.json + manifest -> 双语对照 Markdown（人机共读交付物，与机检数据同源）
  gain      基础 Agent vs 本 Skill 的 gain 对照（强制同输入同权限才计算）

设计原则：一切算术/比对由本脚本真算，模型不心算；任何不确定一律降级为 review/gap，不编造。
"""
import argparse
import hashlib
import json
import os
import re
import sys

VERSION = "1.0.0"

# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, sort_keys=False)
        f.write("\n")


def fail(msg, code=2):
    sys.stderr.write("ERROR: %s\n" % msg)
    sys.exit(code)


def norm_ws(s):
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------------------
# extract：文本层 -> 段落清单
# ---------------------------------------------------------------------------

PAGE_MARKER = re.compile(r"^\s*(?:<<<\s*PAGE\s+(\d+)\s*>>>|\[\s*PAGE\s+(\d+)\s*\])\s*$", re.I)
SENT_END = tuple(".!?:;。”！？：；")
CAPTION_RE = re.compile(r"^\s*(Figure|Fig\.?|Table|Scheme|Chart)\s*[S]?\d+", re.I)
HEADING_NUM_RE = re.compile(r"^\s*(\d+(\.\d+)*\.?\s+|[A-Z]\.\s+|Abstract\b|Keywords\b|References\b|ACKNOWLEDG)", re.I)
HYPHEN_EOL = re.compile(r"[-\u2010]\s*$")

# 低信息运行页眉/页脚（完全相同的短行在多页重复出现时标 dup）
def para_type(text):
    t = text.strip()
    if CAPTION_RE.match(t):
        return "caption"
    if len(t) <= 80 and not t.endswith(SENT_END) and HEADING_NUM_RE.match(t):
        return "heading"
    if len(t) <= 40 and not t.endswith(SENT_END) and re.match(r"^[A-Z0-9 ,.:;\-()]+$", t):
        return "heading"
    return "body"


def split_pages(text):
    """按 \f 或 [PAGE n] 标记分页，返回 [(page_no, page_text), ...]"""
    pages = []
    cur_no, cur = 1, []
    for line in text.split("\n"):
        if "\f" in line:
            parts = line.split("\f")
            cur.append(parts[0])
            pages.append((cur_no, "\n".join(cur)))
            cur_no += 1
            cur = [parts[1]]
            continue
        m = PAGE_MARKER.match(line)
        if m:
            pages.append((cur_no, "\n".join(cur)))
            cur_no = int(m.group(1) or m.group(2))
            cur = []
            continue
        cur.append(line)
    pages.append((cur_no, "\n".join(cur)))
    # 丢弃完全空白的页
    return [(n, t) for n, t in pages if t.strip()] or [(1, "")]


def merge_wrapped_lines(raw):
    """段内换行合并；行尾连字符（wrap-ped）去连字符合并，记录次数。"""
    lines = [l for l in raw.split("\n")]
    out, dehyph = "", 0
    for i, l in enumerate(lines):
        l = l.rstrip()
        if i == 0:
            out = l
            continue
        if HYPHEN_EOL.search(out) and l[:1].islower():
            out = out.rstrip()[:-1] + l.lstrip()  # 去连字符直接拼接
            dehyph += 1
        else:
            out = out.rstrip() + " " + l.lstrip()
    return norm_ws(out), dehyph


def cmd_extract(args):
    text = read_text(args.source)
    fsha = sha256_file(args.source)
    pages = split_pages(text)
    full_joined = "\n".join(t for _, t in pages)

    anomalies = {
        "empty_text_layer": len(full_joined.strip()) == 0,
        "low_text_yield": 0 < len(full_joined.strip()) < 200,
        "replacement_char_count": full_joined.count("\ufffd"),
        "nul_char_count": full_joined.count("\x00"),
        "cjk_char_count": len(re.findall(r"[\u4e00-\u9fff]", full_joined)),
        "latin_char_count": len(re.findall(r"[A-Za-z]", full_joined)),
    }
    cjk, latin = anomalies["cjk_char_count"], anomalies["latin_char_count"]
    anomalies["garbled_suspect"] = bool(anomalies["replacement_char_count"] > max(4, 0.01 * len(full_joined)))
    anomalies["language_mixed"] = bool(cjk > 20 and latin > 200)  # 原文语言混杂信号
    anomalies["dominant_language"] = (
        "unknown" if (cjk + latin) == 0 else ("cjk" if cjk > latin else "latin")
    )

    paragraphs = []
    counter = 0
    for page_no, ptext in pages:
        blocks = re.split(r"\n[ \t]*\n", ptext)
        for b in blocks:
            if not b.strip():
                continue
            merged, dehyph = merge_wrapped_lines(b)
            counter += 1
            paragraphs.append({
                "para_id": "P%04d" % counter,
                "page_start": page_no,
                "page_end": page_no,
                "type": para_type(merged),
                "text": merged,
                "sha256": sha256_text(merged),
                "n_chars": len(merged),
                "dehyphenated_joins": dehyph,
                "cross_page": False,
                "dup_of": None,
                "flags": [],
            })

    # 跨页接续：本页末段无句末标点 且 下页首段以小写/数字/连词开头 -> 合并为同一段
    merged_paras = []
    i = 0
    CONT_START = re.compile(r"^([a-z0-9(\[]|and\b|but\b|which\b|that\b|to\b|of\b)")
    while i < len(paragraphs):
        p = paragraphs[i]
        while (i + 1 < len(paragraphs)
               and paragraphs[i + 1]["type"] == "body"
               and p["type"] == "body"
               and CONT_START.match(paragraphs[i + 1]["text"])
               and (
                   # 跨页/跨栏断点：页号不同且上段无句末标点
                   (paragraphs[i + 1]["page_start"] > p["page_end"]
                    and not p["text"].endswith(SENT_END))
                   # 同页跨栏断点：上段以连字符结尾（行尾断词）
                   or (paragraphs[i + 1]["page_start"] == p["page_start"]
                       and p["text"].endswith(("-", "\u2010"))))):
            q = paragraphs[i + 1]
            if p["text"].endswith(("-", "\u2010")) and q["text"][:1].islower():
                p["text"] = p["text"][:-1] + q["text"]
            else:
                p["text"] = p["text"] + " " + q["text"]
            p["page_end"] = q["page_end"]
            p["cross_page"] = True
            p["flags"].append("cross_page_joined_from:%s" % q["para_id"])
            p["sha256"] = sha256_text(p["text"])
            p["n_chars"] = len(p["text"])
            i += 1
        merged_paras.append(p)
        i += 1

    # 完全重复段（归一化后相同）标 dup_of（运行页眉/重复块），不强制翻译
    seen = {}
    for p in merged_paras:
        key = norm_ws(p["text"]).lower()
        if key in seen and len(key) < 120:
            p["dup_of"] = seen[key]
            p["flags"].append("exact_duplicate")
        else:
            seen.setdefault(key, p["para_id"])

    # 归一化全文（供证据逐字回查；保留页边界记号）
    norm_pages = []
    for page_no, ptext in pages:
        norm_pages.append("<<<PAGE %d>>>\n%s" % (page_no, norm_ws(ptext)))
    normalized_full = "\n".join(norm_pages)

    manifest = {
        "tool": "term_tool.extract",
        "version": VERSION,
        "source_file": os.path.basename(args.source),
        "source_sha256": fsha,
        "n_pages": len(pages),
        "n_paragraphs": len(merged_paras),
        "n_translatable": len([p for p in merged_paras if not p["dup_of"]]),
        "anomalies": anomalies,
        "pages": [{"page": n, "n_chars": len(t)} for n, t in pages],
        "paragraphs": merged_paras,
        "normalized_full_text": normalized_full,
    }
    write_json(args.out, manifest)
    print("extract: %d paragraphs (%d translatable), %d pages, anomalies=%s -> %s"
          % (len(merged_paras), manifest["n_translatable"], len(pages),
             json.dumps({k: v for k, v in anomalies.items() if v in (True,) or k.endswith("count") and v},
                        ensure_ascii=False), args.out))
    if anomalies["empty_text_layer"]:
        print("SIGNAL: empty_text_layer —— 文字层缺失（扫描件/图片型 PDF），禁止编造内容，按异常处置表处理。")
    return 0


# ---------------------------------------------------------------------------
# glossary：候选术语抽取（纯标准库启发式，译名留空由 Agent 填）
# ---------------------------------------------------------------------------

STOPWORDS = set("""
a an the and or of to in on for with by from at as is are was were be been being
we our it its this that these those there here which who whom whose what when where
how not no nor but if then than so such more most other some any each all both few
can could may might will would shall should must do does did have has had having
between into over under again further once about above below up down out off
""".split())

TERM_SUFFIX = re.compile(r"(tion|sion|ity|sis|ing|meter|metry|graphy|scopy|lysis|"
                         r"genesis|genic|cide|ase|ide|ite|ate|one|ene|yne|ol|al)$", re.I)
ACRONYM_RE = re.compile(r"\b[A-Z][A-Z0-9\-]{1,9}\b")
HYPHEN_RE = re.compile(r"\b[A-Za-z]+(?:\-[A-Za-z]+)+\b")
WORD_RE = re.compile(r"[A-Za-z][A-Za-z\-]*")


def stem_en(w):
    w = w.lower()
    for suf in ("ies", "es", "s"):
        if w.endswith(suf) and len(w) > len(suf) + 2:
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def cmd_glossary(args):
    manifest = json.loads(read_text(args.manifest))
    # --stop-term：已知非术语（刊名页眉等），逐行一个小写比较
    stop_terms = set()
    if args.stop_term:
        stop_terms = {norm_ws(x).lower() for x in read_text(args.stop_term).split("\n")
                      if x.strip() and not x.startswith("#")}
    freq, first_para, forms = {}, {}, {}
    for p in manifest["paragraphs"]:
        if p["dup_of"]:
            continue
        text = p["text"]
        candidates = set()
        candidates.update(ACRONYM_RE.findall(text))
        candidates.update(HYPHEN_RE.findall(text))
        words = WORD_RE.findall(text)
        # 连续 2-3 个非停用词组成的技术词组（末词带技术后缀或全组低频专名）
        run = []
        for w in words + [""]:
            if w and w.lower() not in STOPWORDS and len(w) > 2:
                run.append(w)
            else:
                for n in (3, 2):
                    for j in range(0, max(0, len(run) - n + 1)):
                        grp = run[j: j + n]
                        if TERM_SUFFIX.search(grp[-1]) or any(g[:1].isupper() for g in grp):
                            candidates.add(" ".join(grp))
                run = []
        for c in candidates:
            key = norm_ws(c)
            skey = " ".join(stem_en(t) for t in key.lower().split())
            freq[skey] = freq.get(skey, 0) + 1
            first_para.setdefault(skey, p["para_id"])
            forms.setdefault(skey, set()).add(key)

    rows = [("term", "target", "freq", "first_para", "variants", "status", "notes")]
    ordered = sorted(freq, key=lambda k: (-freq[k], k))
    kept = []
    for skey in ordered:
        if freq[skey] < args.min_freq:
            continue
        variants = sorted(forms[skey])
        term = max(variants, key=len)
        if term.lower() in stop_terms:
            continue
        # 丢弃被更长候选连续包含且频次不高于它的子串（如 water splitting ⊂ Photocatalytic water splitting）
        words = skey.split()
        covered = False
        for okey in kept:
            if freq[okey] < freq[skey]:
                continue
            ow = okey.split()
            if len(ow) <= len(words):
                continue
            for j in range(0, len(ow) - len(words) + 1):
                if ow[j: j + len(words)] == words:
                    covered = True
                    break
            if covered:
                break
        if covered:
            continue
        kept.append(skey)
        rows.append((term, "", str(freq[skey]), first_para[skey],
                     "|".join(variants), "draft", ""))
        if args.top and len(kept) >= args.top:
            break
    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write("\t".join(r) + "\n")
    print("glossary: %d candidate terms (freq>=%d) -> %s ; 请逐条填 target 后交 terms 子命令锁定"
          % (len(rows) - 1, args.min_freq, args.out))
    return 0


def load_glossary(path):
    """读取 glossary.tsv：term\ttarget\t... 跳过表头与空 target。"""
    terms = []
    with open(path, "r", encoding="utf-8") as f:
        for i, line in enumerate(f):
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            cols = line.split("\t")
            if i == 0 and cols[0].lower() == "term":
                continue
            term = cols[0].strip()
            target = cols[1].strip() if len(cols) > 1 else ""
            if term:
                terms.append({"term": term, "target": target})
    return terms


# ---------------------------------------------------------------------------
# translation_map：读取与基本校验
# ---------------------------------------------------------------------------

MAP_STATUS = ("translated", "untranslated", "uncertain", "duplicate_review",
              "skipped_heading", "skipped_header_footer")
# 计为“已覆盖”的状态：其余（untranslated/uncertain）不视为漏段，但必须显式标注并给出理由
COVERED_STATUS = ("translated", "duplicate_review", "skipped_header_footer")


def load_map(path):
    m = json.loads(read_text(path))
    if not isinstance(m, list):
        fail("translation_map 必须是 JSON 数组")
    for e in m:
        for k in ("para_id", "status"):
            if k not in e:
                fail("translation_map 条目缺字段 %s: %r" % (k, e))
        if e["status"] not in MAP_STATUS:
            fail("未知 status %r（允许 %s）" % (e["status"], MAP_STATUS))
        e.setdefault("translation", "")
        e.setdefault("rationale", "")
    return m


# ---------------------------------------------------------------------------
# align：段落级对齐核验（段号一一对应 / 不漏 / 不重 / 不错位）
# ---------------------------------------------------------------------------

def cmd_align(args):
    manifest = json.loads(read_text(args.manifest))
    tmap = load_map(args.translation_map)
    src = [p["para_id"] for p in manifest["paragraphs"]]
    translatable = [p["para_id"] for p in manifest["paragraphs"] if not p["dup_of"]]
    by_id = {p["para_id"]: p for p in manifest["paragraphs"]}

    issues = []
    map_ids = [e["para_id"] for e in tmap]
    dup = sorted({x for x in map_ids if map_ids.count(x) > 1})
    if dup:
        issues.append({"check": "align_duplicate", "para_ids": dup,
                       "detail": "translation_map 中 para_id 重复"})
    extra = sorted(set(map_ids) - set(src))
    if extra:
        issues.append({"check": "align_extra", "para_ids": extra,
                       "detail": "translation_map 含原文不存在的段号"})
    order = [x for x in map_ids if x in set(src)]
    if order != sorted(order, key=lambda s: int(s[1:])):
        issues.append({"check": "align_order", "para_ids": order,
                       "detail": "translation_map 顺序与原文段号顺序不一致（错位风险）"})

    entry = {e["para_id"]: e for e in tmap}

    def covered(e):
        if e["status"] == "translated":
            return bool(e["translation"].strip())
        if e["status"] in ("duplicate_review", "skipped_header_footer"):
            return True
        if e["status"] in ("uncertain", "skipped_heading"):
            # 显式标注 + 写明依据才计入覆盖（题面：译不准要明确标注而不是含混处理）
            return bool(e["rationale"].strip())
        return False  # untranslated

    missing, untranslated, uncertain, per_page = [], [], [], {}
    for pid in translatable:
        pg = by_id[pid]["page_start"]
        per_page.setdefault(pg, {"total": 0, "covered": 0})
        per_page[pg]["total"] += 1
        e = entry.get(pid)
        if e is None:
            missing.append(pid)
            continue
        if covered(e):
            per_page[pg]["covered"] += 1
            if e["status"] in ("uncertain", "skipped_heading"):
                uncertain.append({"para_id": pid, "status": e["status"]})
            continue
        if e["status"] in ("uncertain", "skipped_heading"):
            issues.append({"check": "align_%s_no_rationale" % e["status"], "para_ids": [pid],
                           "detail": "%s 段缺依据说明（须写为什么不译/哪里不确定）" % e["status"]})
        else:
            untranslated.append({"para_id": pid, "status": e["status"]})

    if missing:
        issues.append({"check": "align_missing", "para_ids": missing,
                       "detail": "可译段在 translation_map 中缺失（漏段）"})
    if untranslated:
        issues.append({"check": "align_untranslated", "para_ids": [u["para_id"] for u in untranslated],
                       "detail": "可译段标记 untranslated（如需保留请改 uncertain 并写 rationale）"})
    captions = [p["para_id"] for p in manifest["paragraphs"] if p["type"] == "caption"]
    cap_missing = [c for c in captions if c not in entry or not covered(entry[c])]
    if cap_missing:
        issues.append({"check": "align_caption_missing", "para_ids": cap_missing,
                       "detail": "图表题注/表头未译（题面要求覆盖图表题注与表头）"})
    cross = [p["para_id"] for p in manifest["paragraphs"] if p["cross_page"]]
    cross_bad = [c for c in cross if c in entry and entry[c]["status"] == "untranslated"]
    if cross_bad:
        issues.append({"check": "align_cross_page_untranslated", "para_ids": cross_bad,
                       "detail": "跨页接续段未译（跨页断点风险）"})

    n_tr = sum(1 for pid in translatable if pid in entry and covered(entry[pid]))
    cov = n_tr / float(len(translatable)) if translatable else 1.0
    out = {
        "check": "align", "ok": not issues,
        "n_source_paragraphs": len(src),
        "n_translatable": len(translatable),
        "n_translated": n_tr,
        "coverage_rate": round(cov, 6),
        "missing": missing, "untranslated": untranslated, "uncertain_marked": uncertain,
        "duplicate_map_ids": dup, "extra_map_ids": extra,
        "per_page": {str(k): v for k, v in sorted(per_page.items())},
        "captions": captions, "captions_missing": cap_missing,
        "cross_page_paragraphs": cross,
        "issues": issues,
    }
    write_json(args.out, out)
    print("align: coverage %.1f%% (%d/%d), issues=%d -> %s"
          % (cov * 100, n_tr, len(translatable), len(issues), args.out))
    for it in issues:
        print("  FAIL %s: %s" % (it["check"], it["detail"]))
    return 0 if not issues else 1


# ---------------------------------------------------------------------------
# anchors：数字/单位/公式/图表/引用/否定限定 锚点核验
# ---------------------------------------------------------------------------

UNITS = ("%|‰|°C|°F|K|eV|meV|keV|nm|µm|μm|um|mm|cm|dm|m|km|pm|Å|"
         "kg|mg|µg|ug|g|t|mL|µL|uL|L|mol|mmol|µmol|umol|mM|µM|uM|M|"
         "ms|µs|us|ns|ps|s|min|h|d|"
         "mV|kV|V|mA|µA|uA|A|kA|mW|kW|W|kWh|"
         "Pa|kPa|MPa|GPa|bar|mbar|atm|Torr|"
         "mJ|kJ|MJ|J|cal|kcal|Wh|Hz|kHz|MHz|GHz|"
         "ppm|ppb|wt%|at%|mol%|vol%|"
         "mAh/g|mA/g|mA/cm2|mA cm-2|cm-2|cm2|m2/g|g/L|mg/L|mg/L|"
         "rpm|r/min|K/min|°C/min|C/s|mV/s|wt\\.%")
NUM_UNIT_RE = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?(?:\s*[×x]\s*10\^?-?\d+|\s*E-?\d+)?)"
                         r"(\s*(?:" + UNITS + r"))?(?![\w(])", re.I)
EQREF_RE = re.compile(r"\((\d{1,3}[a-z]?)(?=[),.\s])")   # 公式/编号引用 (3)；排除 (2024) 年份
FIGTAB_RE = re.compile(r"\b(Fig(?:ure)?s?\.?|Table|Scheme)\s*([S]?\d+(?:\.\d+)?)", re.I)
CITNUM_RE = re.compile(r"\[\d+(?:\s*[,\-–]\s*\d+)*\]")
CITNAME_RE = re.compile(r"[A-Z][A-Za-z\-]+\s*(?:et\s+al\.?\s*)?\(\d{4}[a-z]?\)"
                        r"|\([A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?,?\s+\d{4}[a-z]?\)")

# 否定/限定/让步/因果线索 -> 译文中允许的中文对应线索
NEG_CUES = [
    (re.compile(r"\bnot\b", re.I), ["不", "未", "无", "没有", "并非", "非"]),
    (re.compile(r"\bno\b", re.I), ["无", "没有", "不", "未"]),
    (re.compile(r"\bnever\b", re.I), ["从不", "从未", "决不"]),
    (re.compile(r"\bwithout\b", re.I), ["无", "没有", "不", "无需", "未经"]),
    (re.compile(r"\bcannot\b|\bcould not\b|\bunable to\b", re.I), ["不能", "无法", "未能"]),
    (re.compile(r"\bfails? to\b|\bfailed to\b", re.I), ["未能", "无法"]),
    (re.compile(r"\bonly\b", re.I), ["仅", "只", "唯一"]),
    (re.compile(r"\bunless\b", re.I), ["除非"]),
    (re.compile(r"\bexcept\b|\bexcept for\b", re.I), ["除", "除非"]),
    (re.compile(r"\balthough\b|\bthough\b|\beven though\b", re.I), ["尽管", "虽然"]),
    (re.compile(r"\bhowever\b|\bnevertheless\b|\bnonetheless\b|\byet\b", re.I), ["然而", "但是", "但"]),
    (re.compile(r"\bdespite\b|\bin spite of\b", re.I), ["尽管", "虽然"]),
    (re.compile(r"\bprovided that\b|\bproviding that\b", re.I), ["前提", "在……条件下", "只要"]),
    (re.compile(r"\bindependent of\b", re.I), ["与……无关", "独立于", "不受"]),
    (re.compile(r"\blimited to\b", re.I), ["限于", "仅限于"]),
    (re.compile(r"\brather than\b", re.I), ["而非", "而不是"]),
    (re.compile(r"\bbecause\b|\bdue to\b|\btherefore\b|\bthus\b|\bhence\b|\bconsequently\b", re.I),
     ["因为", "由于", "因此", "从而", "故", "导致"]),
]


def norm_number(num):
    n = num.replace(",", "").strip()
    n = re.sub(r"\s*[×x]\s*10\^?", "e", n)
    try:
        v = float(n)
        return ("%.10g" % v)
    except ValueError:
        return n


def extract_anchors(text):
    nums = []
    for m in NUM_UNIT_RE.finditer(text):
        raw_num, unit = m.group(1), (m.group(2) or "").strip()
        nums.append({"raw": m.group(0).strip(), "value": norm_number(raw_num), "unit": unit})
    return {
        "numbers": nums,
        "eq_refs": sorted(set(EQREF_RE.findall(text))),
        "figtab_refs": sorted(set(("%s %s" % (a, b)) for a, b in FIGTAB_RE.findall(text))),
        "citations_numeric": sorted(set(CITNUM_RE.findall(text))),
        "citations_author": sorted(set(CITNAME_RE.findall(text))),
        "neg_cues": sorted({rx.pattern.replace("\\b", "") for rx, _ in NEG_CUES if rx.search(text)}),
    }


def cmd_anchors(args):
    manifest = json.loads(read_text(args.manifest))
    tmap = {e["para_id"]: e for e in load_map(args.translation_map)}
    paras, summary = [], {"number_total": 0, "number_missing": 0, "eq_total": 0, "eq_missing": 0,
                          "figtab_total": 0, "figtab_missing": 0, "cit_total": 0, "cit_missing": 0,
                          "neg_total": 0, "neg_missing": 0}
    for p in manifest["paragraphs"]:
        if p["dup_of"]:
            continue
        a = extract_anchors(p["text"])
        e = tmap.get(p["para_id"], {})
        tr = e.get("translation", "")
        status = e.get("status", "untranslated")
        fails = []
        if status == "translated" and tr.strip():
            for n in a["numbers"]:
                summary["number_total"] += 1
                if norm_number_in(n["value"], tr) is False or (n["unit"] and not unit_present(n["unit"], tr)):
                    summary["number_missing"] += 1
                    fails.append({"check": "anchor_number", "anchor": n["raw"],
                                  "detail": "数字/单位未在译文保留: %s" % n["raw"]})
            for r in a["eq_refs"]:
                summary["eq_total"] += 1
                if not eqref_present(r, tr):
                    summary["eq_missing"] += 1
                    fails.append({"check": "anchor_eqref", "anchor": "(%s)" % r,
                                  "detail": "公式编号未保留: (%s)" % r})
            for r in a["figtab_refs"]:
                summary["figtab_total"] += 1
                if not figtab_present(r, tr):
                    summary["figtab_missing"] += 1
                    fails.append({"check": "anchor_figtab", "anchor": r,
                                  "detail": "图表编号未保留: %s" % r})
            for c in a["citations_numeric"]:
                summary["cit_total"] += 1
                if c not in tr:
                    summary["cit_missing"] += 1
                    fails.append({"check": "anchor_citation", "anchor": c,
                                  "detail": "文献编号未逐字保留: %s" % c})
            for c in a["citations_author"]:
                summary["cit_total"] += 1
                yr = re.search(r"\d{4}[a-z]?", c).group(0)
                name = re.search(r"[A-Z][A-Za-z\-]+", c).group(0)
                if yr not in tr or (name not in tr):
                    summary["cit_missing"] += 1
                    fails.append({"check": "anchor_citation", "anchor": c,
                                  "detail": "著者-年份引用未保留: %s" % c})
            for rx, zh in NEG_CUES:
                m = rx.search(p["text"])
                if m:
                    summary["neg_total"] += 1
                    if not any(z in tr for z in zh):
                        summary["neg_missing"] += 1
                        fails.append({"check": "anchor_negation", "anchor": m.group(0),
                                      "detail": "否定/限定/逻辑词译文未见对应线索: %s（允许 %s）"
                                      % (m.group(0), "/".join(zh))})
        paras.append({"para_id": p["para_id"], "status": status, "anchors": a, "fails": fails})
    total_fails = sum(len(x["fails"]) for x in paras)
    out = {"check": "anchors", "ok": total_fails == 0, "summary": summary,
           "paragraphs": paras, "n_failures": total_fails}
    write_json(args.out, out)
    print("anchors: failures=%d summary=%s -> %s" % (total_fails, json.dumps(summary), args.out))
    for x in paras:
        for fobj in x["fails"]:
            print("  FAIL %s %s: %s" % (x["para_id"], fobj["check"], fobj["detail"]))
    return 0 if total_fails == 0 else 1


EQ_PAT = (r"(?:式|公式|Eq\.?|Equation)\s*[（(]?\s*%s(?![\d.])")


def eqref_present(ref, tr):
    """"(3)" 原样保留，或写作 公式(3)/式3/公式 3 —— 不允许只在数字里蒙中。"""
    if "(%s)" % ref in tr or "（%s）" % ref in tr:
        return True
    return re.search(EQ_PAT % re.escape(ref), tr) is not None


FIG_KIND_PAT = {"fig": [r"图\s*%s", r"Figure\s*%s", r"Fig\.?\s*%s"],
                "table": [r"表\s*%s", r"Table\s*%s", r"表头\s*%s"],
                "scheme": [r"方案\s*%s", r"Scheme\s*%s", r"路线\s*%s"]}


def figtab_present(anchor, tr):
    """"Figure 2"→ 须保留 Figure 2 / 图 2；不接受 128 里的 2。"""
    kind = anchor.split()[0].lower()
    num = anchor.split()[-1]
    key = "table" if kind.startswith("tab") else ("scheme" if kind.startswith("sch") else "fig")
    for pat in FIG_KIND_PAT[key]:
        if re.search(pat % re.escape(num), tr):
            return True
    return anchor in tr


def norm_number_in(value, tr):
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


UNIT_ZH = {"°C": ["°C", "℃"], "µm": ["µm", "μm", "um", "微米"], "µL": ["µL", "μL", "uL", "微升"],
           "wt%": ["wt%", "wt.%", "质量分数"], "%": ["%", "％"]}


def unit_present(unit, tr):
    if not unit:
        return True
    u = unit.strip()
    cands = [u] + UNIT_ZH.get(u, [])
    return any(c in tr for c in cands)


# ---------------------------------------------------------------------------
# terms：术语一致性（术语表真执行：源出现 -> 译文必须用登记译名）
# ---------------------------------------------------------------------------

def term_in_text(term, text):
    if re.search(r"[A-Za-z]", term):
        return re.search(r"(?<![A-Za-z0-9])" + re.escape(term) + r"s?\b", text, re.I) is not None
    return term in text


def cmd_terms(args):
    manifest = json.loads(read_text(args.manifest))
    tmap = {e["para_id"]: e for e in load_map(args.translation_map)}
    terms = load_glossary(args.glossary)
    no_target = [t["term"] for t in terms if not t["target"]]
    hits, misses, per_term = [], [], {}
    section = "front"
    for p in manifest["paragraphs"]:
        if p["type"] == "heading":
            section = norm_ws(p["text"])[:40]
        if p["dup_of"]:
            continue
        e = tmap.get(p["para_id"], {})
        tr, status = e.get("translation", ""), e.get("status", "untranslated")
        for t in terms:
            if not t["target"]:
                continue
            per_term.setdefault(t["term"], {"target": t["target"], "hit": 0, "miss": 0, "sections": set()})
            if term_in_text(t["term"], p["text"]):
                per_term[t["term"]]["sections"].add(section)
                if status == "translated" and tr.strip():
                    if t["target"] in tr:
                        hits.append({"para_id": p["para_id"], "term": t["term"]})
                        per_term[t["term"]]["hit"] += 1
                    else:
                        misses.append({"para_id": p["para_id"], "term": t["term"],
                                       "expected_target": t["target"],
                                       "translation_excerpt": tr[:120],
                                       "check": "term_consistency"})
                        per_term[t["term"]]["miss"] += 1
    total = len(hits) + len(misses)
    rate = len(hits) / float(total) if total else 1.0
    out = {"check": "terms", "ok": not misses and not no_target,
           "n_glossary_terms": len(terms),
           "terms_without_target": no_target,
           "term_occurrences": total, "term_hits": len(hits), "term_misses": len(misses),
           "term_consistency_rate": round(rate, 6),
           "misses": misses,
           "per_term": {k: {"target": v["target"], "hit": v["hit"], "miss": v["miss"],
                            "sections": sorted(v["sections"])} for k, v in per_term.items()}}
    write_json(args.out, out)
    print("terms: consistency %.1f%% (%d/%d), untranslated glossary terms=%d -> %s"
          % (rate * 100, len(hits), total, len(no_target), args.out))
    for mobj in misses:
        print("  FAIL term_consistency %s: %r 应译 %r" % (mobj["para_id"], mobj["term"], mobj["expected_target"]))
    return 0 if out["ok"] else 1


# ---------------------------------------------------------------------------
# render：同源生成双语对照 Markdown（交付物，段号/页码可回看）
# ---------------------------------------------------------------------------

def cmd_render(args):
    manifest = json.loads(read_text(args.manifest))
    tmap = {e["para_id"]: e for e in load_map(args.translation_map)}
    lines = ["# 双语对照（由 term_tool render 生成；与 translation_map.json 同源，可复核）", ""]
    for p in manifest["paragraphs"]:
        e = tmap.get(p["para_id"], {"status": "untranslated", "translation": "", "rationale": ""})
        tag = p["type"]
        pg = "%d-%d" % (p["page_start"], p["page_end"]) if p["page_end"] != p["page_start"] else str(p["page_start"])
        lines.append("## [%s] page %s · %s · status=%s" % (p["para_id"], pg, tag, e["status"]))
        lines.append("**原文** " + p["text"])
        lines.append("")
        if e.get("translation"):
            lines.append("**译文** " + e["translation"])
            lines.append("")
        if e.get("rationale"):
            lines.append("**译法依据** " + e["rationale"])
            lines.append("")
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("render: %d paragraphs -> %s" % (len(manifest["paragraphs"]), args.out))
    return 0


# ---------------------------------------------------------------------------
# gain：同输入同权限对照（禁止自述代替实测）
# ---------------------------------------------------------------------------

def cmd_gain(args):
    base = json.loads(read_text(args.baseline))
    skill = json.loads(read_text(args.skill))
    for side, obj in (("baseline", base), ("skill", skill)):
        for k in ("input_sha256", "permissions", "model", "metrics"):
            if k not in obj:
                fail("%s 缺字段 %s" % (side, k))
    mismatch = [k for k in ("input_sha256", "permissions", "model") if base[k] != skill[k]]
    if mismatch:
        fail("gain 对照拒绝：两侧 %s 不一致（同输入同权限不满足）" % "/".join(mismatch))
    keys = sorted(set(base["metrics"]) & set(skill["metrics"]))
    deltas = {}
    for k in keys:
        b, s = base["metrics"][k], skill["metrics"][k]
        if isinstance(b, (int, float)) and isinstance(s, (int, float)):
            deltas[k] = {"baseline": b, "skill": s, "delta": round(s - b, 6)}
    out = {"gain_status": "computed", "protocol": {"same_input_sha256": base["input_sha256"],
                                                    "same_permissions": base["permissions"],
                                                    "same_model": base["model"]},
           "deltas": deltas}
    write_json(args.out, out)
    print("gain: %d metric deltas -> %s" % (len(deltas), args.out))
    for k, d in deltas.items():
        print("  %s: baseline=%s skill=%s delta=%s" % (k, d["baseline"], d["skill"], d["delta"]))
    return 0


# ---------------------------------------------------------------------------
# metrics：从三份机检报告合成 result.metrics（杜绝手抄/编造数字）
# ---------------------------------------------------------------------------

def cmd_metrics(args):
    align = json.loads(read_text(args.align))
    terms = json.loads(read_text(args.terms))
    anchors = json.loads(read_text(args.anchors))
    s = anchors.get("summary", {})
    nt, nm = s.get("neg_total", 0), s.get("neg_missing", 0)
    ct, cm = s.get("cit_total", 0), s.get("cit_missing", 0)
    et, em = s.get("eq_total", 0), s.get("eq_missing", 0)
    ft, fm = s.get("figtab_total", 0), s.get("figtab_missing", 0)
    dt, dm = s.get("number_total", 0), s.get("number_missing", 0)
    anchor_tot = nt + ct + et + ft + dt
    anchor_kept = anchor_tot - (s.get("neg_missing", 0) + cm + em + fm + dm)
    out = {
        "coverage_rate": align["coverage_rate"],
        "term_consistency_rate": terms["term_consistency_rate"],
        "anchor_failures": anchors["n_failures"],
        "anchor_retention_rate": round(anchor_kept / float(anchor_tot), 6) if anchor_tot else 1.0,
        "n_paragraphs": align["n_source_paragraphs"],
        "n_translatable": align["n_translatable"],
        "n_translated": align["n_translated"],
        "n_uncertain_marked": len(align.get("uncertain_marked", [])),
        "n_cross_page_merged": len(align.get("cross_page_paragraphs", [])),
        "checks_ok": bool(align.get("ok") and terms.get("ok") and anchors.get("ok")),
        "source_reports": {"align": args.align, "terms": args.terms, "anchors": args.anchors},
    }
    write_json(args.out, out)
    print("metrics: coverage=%s terms=%s anchor_failures=%s retention=%s -> %s"
          % (out["coverage_rate"], out["term_consistency_rate"],
             out["anchor_failures"], out["anchor_retention_rate"], args.out))
    return 0


# ---------------------------------------------------------------------------
# assemble：manifest + translation_map + 三份报告 -> result.json 骨架（同源防手抄）
# ---------------------------------------------------------------------------

def cmd_assemble(args):
    manifest = json.loads(read_text(args.manifest))
    tmap = {e["para_id"]: e for e in load_map(args.translation_map)}
    align = json.loads(read_text(args.align))
    terms = json.loads(read_text(args.terms))
    anchors = json.loads(read_text(args.anchors))
    met = json.loads(read_text(args.metrics))
    glossary = load_glossary(args.glossary)
    per_term = terms.get("per_term", {})
    bilingual, uncertain, gaps = [], [], []
    for p in manifest["paragraphs"]:
        e = tmap.get(p["para_id"], {"status": "untranslated", "translation": "", "rationale": ""})
        bilingual.append({"para_id": p["para_id"],
                          "page": (str(p["page_start"]) if p["page_start"] == p["page_end"]
                                   else "%d-%d" % (p["page_start"], p["page_end"])),
                          "type": p["type"],
                          "source_excerpt": p["text"] if e["status"] in MAP_STATUS else "",
                          "translation": e["translation"],
                          "status": e["status"],
                          "rationale": e["rationale"]})
        if e["status"] in ("uncertain", "untranslated"):
            uncertain.append({"para_id": p["para_id"],
                              "issue": e["rationale"] or "该段未能可靠译出",
                              "action": "人工确认术语/语义后回填译文并重跑 align/terms/anchors"})
    if manifest["anomalies"]["empty_text_layer"]:
        gaps.append("文字层缺失（扫描件/图片型 PDF）：未获得可读文本，禁止编造，需 OCR 或人工提供文本层")
    if not align.get("ok"):
        gaps.append("align 机检未过，见 align.json issues")
    if not anchors.get("ok"):
        gaps.append("anchors 机检未过（%d 处），见 anchors.json" % anchors.get("n_failures", -1))
    if not terms.get("ok"):
        gaps.append("terms 机检未过（%d 处漏译），见 terms.json" % terms.get("term_misses", -1))
    status = "success" if (met.get("checks_ok") and not gaps and not uncertain) else "partial"
    result = {
        "case_id": args.case_id,
        "status": status,
        "inputs": [{"file": manifest["source_file"], "sha256": manifest["source_sha256"]}],
        "bilingual": bilingual,
        "glossary": [{"term": t["term"], "target": t["target"],
                      "hits": per_term.get(t["term"], {}).get("hit", 0),
                      "misses": per_term.get(t["term"], {}).get("miss", 0)} for t in glossary],
        "metrics": met,
        "uncertainty": uncertain,
        "gaps": gaps,
        "evidence": [{"claim": "段落 %s 译文回指原文" % b["para_id"],
                      "quote": b["source_excerpt"], "para_id": b["para_id"],
                      "page": b["page"]} for b in bilingual if b["status"] == "translated"],
        "gain": {"status": "baseline_not_provided",
                 "note": "平台未提供同输入基础 Agent 白板时保持本状态；获得实测后用 term_tool gain 计算。"},
        "change_records": [{"time": args.now, "action": "assemble",
                            "detail": "由 manifest/translation_map/三份机检报告同源生成骨架，待 Agent 补不确定项说明"}],
    }
    write_json(args.out, result)
    print("assemble: status=%s bilingual=%d rows, uncertainty=%d, gaps=%d -> %s"
          % (status, len(bilingual), len(uncertain), len(gaps), args.out))
    return 0


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="文献翻译 Skill 机检工具（纯标准库）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("extract", help="文本层 -> 段落清单 manifest.json")
    p.add_argument("--source", required=True, help="原文文本（txt；PDF 先用 pdf_text.py 抽取）")
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_extract)

    p = sub.add_parser("glossary", help="候选术语抽取 -> glossary_draft.tsv")
    p.add_argument("--manifest", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--min-freq", type=int, default=2)
    p.add_argument("--top", type=int, default=0, help="最多输出前 N 条（0=不限）")
    p.add_argument("--stop-term", default=None, help="每行一个小写非术语词（刊名/页眉）")
    p.set_defaults(fn=cmd_glossary)

    p = sub.add_parser("align", help="段落级对齐核验")
    p.add_argument("--manifest", required=True)
    p.add_argument("--translation-map", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_align)

    p = sub.add_parser("anchors", help="数字/单位/公式/引用/否定限定锚点核验")
    p.add_argument("--manifest", required=True)
    p.add_argument("--translation-map", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_anchors)

    p = sub.add_parser("terms", help="术语一致性核验（术语表强制执行）")
    p.add_argument("--manifest", required=True)
    p.add_argument("--translation-map", required=True)
    p.add_argument("--glossary", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_terms)

    p = sub.add_parser("render", help="生成双语对照 Markdown（与机检数据同源）")
    p.add_argument("--manifest", required=True)
    p.add_argument("--translation-map", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_render)

    p = sub.add_parser("metrics", help="从 align/terms/anchors 合成 result.metrics（防手抄编造）")
    p.add_argument("--align", required=True)
    p.add_argument("--terms", required=True)
    p.add_argument("--anchors", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_metrics)

    p = sub.add_parser("assemble", help="合成 result.json 骨架（同源防手抄）")
    p.add_argument("--manifest", required=True)
    p.add_argument("--translation-map", required=True)
    p.add_argument("--glossary", required=True)
    p.add_argument("--align", required=True)
    p.add_argument("--terms", required=True)
    p.add_argument("--anchors", required=True)
    p.add_argument("--metrics", required=True)
    p.add_argument("--case-id", required=True)
    p.add_argument("--now", default="2026-12-04T00:00:00Z")
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_assemble)

    p = sub.add_parser("gain", help="基础 Agent vs 本 Skill 对照（同输入同权限强制）")
    p.add_argument("--baseline", required=True)
    p.add_argument("--skill", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_gain)

    args = ap.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
