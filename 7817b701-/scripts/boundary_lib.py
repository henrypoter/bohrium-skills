#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""boundary_lib：边界识别与任务切换 Skill 的共享库（仅标准库）。

提供：文本归一化、句子切分（中英文）、数值/否定/退让标记抽取、
docx(zip) 文本抽取、JSON 版本对象遍历、sha256 指纹、词袋重叠度、模糊匹配。
被 frame_tool / audit_tool / deliver_tool 与 bench 共用。
"""
import hashlib
import io
import json
import os
import re
import sys
import zipfile

LIB_VERSION = "1.0.0"

# ---------- 基础 I/O ----------

def read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(obj, path):
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return path


def read_text(path):
    """读取 UTF-8 文本；若是 .docx（zip+word/document.xml）则按段落抽取纯文本。"""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    if path.lower().endswith(".docx"):
        return "\n".join(docx_paragraphs(path))
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def docx_paragraphs(path):
    """纯标准库解析 docx：zip 容器 + word/document.xml 的 <w:p>/<w:t> 抽取。"""
    paras = []
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n == "word/document.xml"]
        if not names:
            raise ValueError("docx 缺少 word/document.xml: %s" % path)
        xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        texts = re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, flags=re.S)
        line = "".join(texts)
        line = (line.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
                    .replace("&quot;", '"').replace("&apos;", "'"))
        if line.strip():
            paras.append(line.strip())
    return paras


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------- 文本归一化与句子切分 ----------

def norm_keep(s):
    """归一化但保留字符：NBSP→空格、所有空白（含换行）折叠为单个空格。"""
    s = s.replace(" ", " ").replace("　", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def norm_key(s):
    """逐字核对用键：去掉全部空白后比较（字符逐字、空白不敏感）。"""
    return re.sub(r"\s+", "", s)


_SENT_END_ZH = "。！？；"
_LATIN_SENT = re.compile(r"(?<=[.!?])\s+(?=[\"'（(\[A-Z0-9a-z])")


def sentences(text):
    """把文本切成句子列表 [(index, 句子)]，index 从 1 开始。

    规则：先按空行分段；段内按中文句末符（。！？；）及换行切分；
    拉丁句末符(. ! ?)后须接空白且下一段以大写/引号/括号/数字开头才切分，
    避免 'e.g.'、'42.3'、'p = 0.003' 误切。
    """
    out = []
    idx = 0
    paras = re.split(r"\n\s*\n", text)
    for para in paras:
        para = para.strip()
        if not para:
            continue
        # 段落内单行换行也是句子边界（材料常见一行一句）
        for line in para.split("\n"):
            line = line.strip()
            if not line:
                continue
            # 中文句末符
            pieces = re.split(r"(?<=[%s])" % _SENT_END_ZH, line)
            for piece in pieces:
                piece = piece.strip()
                if not piece:
                    continue
                # 拉丁句末符（保守切分）
                for sub in _LATIN_SENT.split(piece):
                    sub = sub.strip()
                    if sub:
                        idx += 1
                        out.append((idx, sub))
    return out


def paragraphs(text):
    """按空行分段，返回 [(index, 段落)]。"""
    out = []
    for i, p in enumerate(re.split(r"\n\s*\n", text), 1):
        p = p.strip()
        if p:
            out.append((i, p))
    return out


# ---------- 标记抽取 ----------

def load_config(name, base=None):
    """从包内 config/ 读配置；base 指向包根（含 config/ 的目录）。"""
    if base is None:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return read_json(os.path.join(base, "config", name))


def find_markers(text, markers):
    """返回 text 中命中的标记列表（保留出现顺序，去重前的全部命中）。"""
    hits = []
    for m in markers:
        if m in text:
            hits.append(m)
    return hits


def number_tokens(text):
    """抽取数值 token（含小数/百分号），用于跨语言守恒核对。"""
    return re.findall(r"\d+(?:[.,]\d+)*(?:\.\d+)?\s*(?:%|‰|℃|°C|µM|uM|mM|nM|h|min|fold|x)?",
                      text)


def strict_numbers(text):
    """纯数值串（去单位），用于『数值必须逐字守恒』。

    跳过紧跟在拉丁字母后的数字（段落/对象 ID 如 P01、E2、v2 不是数值断言）。"""
    out = []
    for m in re.finditer(r"\d+(?:\.\d+)?", text):
        prev = text[m.start() - 1] if m.start() else ""
        if re.match(r"[A-Za-z]", prev):
            continue
        out.append(m.group(0))
    return out


def content_tokens(text):
    """词袋：CJK 连续段按 2-gram、拉丁按单词，用于证据支撑度打分。"""
    text = text.lower()
    toks = set()
    for latin in re.findall(r"[a-z][a-z0-9-]{2,}", text):
        toks.add(latin)
    for cjk in re.findall(r"[一-鿿]+", text):
        if len(cjk) == 1:
            toks.add(cjk)
        else:
            for i in range(len(cjk) - 1):
                toks.add(cjk[i:i + 2])
    return toks


def overlap_ratio(a, b):
    """a 的内容词在 b 中的覆盖率（0..1）。"""
    ta, tb = content_tokens(a), content_tokens(b)
    if not ta:
        return 0.0
    return len(ta & tb) / float(len(ta))


def best_fuzzy(needle, haystack_sents):
    """在句子列表中找与 needle 最相似的一句，返回 (ratio, index, text)。"""
    import difflib
    best = (0.0, -1, "")
    nk = norm_key(needle)
    for idx, s in haystack_sents:
        r = difflib.SequenceMatcher(None, nk, norm_key(s)).ratio()
        if r > best[0]:
            best = (r, idx, s)
    return best


# ---------- 证据/版本对象遍历 ----------

def evidence_items(obj):
    """把 evidence.json 归一为 [{'id','statement','quote'}...]；容忍常见键名。"""
    items = []

    def add(d):
        eid = d.get("id") or d.get("eid") or d.get("evidence_id") or d.get("name") \
            or d.get("key") or d.get("code")
        stmt = d.get("statement") or d.get("claim") or d.get("finding") \
            or d.get("text") or d.get("summary") or ""
        quote = d.get("quote") or d.get("excerpt") or d.get("source_text") or stmt
        if eid is not None or stmt:
            items.append({"id": str(eid) if eid is not None else "",
                          "statement": str(stmt), "quote": str(quote)})

    if isinstance(obj, dict):
        for key in ("items", "evidence", "entries", "records", "claims", "list"):
            if isinstance(obj.get(key), list):
                for d in obj[key]:
                    if isinstance(d, dict):
                        add(d)
                if items:
                    return items
        if any(k in obj for k in ("id", "statement", "claim", "text")):
            add(obj)
            return items
    if isinstance(obj, list):
        for d in obj:
            if isinstance(d, dict):
                add(d)
    return items


def version_candidates(obj, path=""):
    """在 JSON 里找『对象/版本』候选：带 id+text 的条目，如 P02 段落。

    返回 [{'ref','id','text','path'}]，path 为 JSON 内部定位路径。"""
    out = []

    def textish(d):
        for k in ("text", "content", "body", "paragraph", "value"):
            if isinstance(d.get(k), str) and len(d[k]) > 0:
                return d[k]
        return None

    def walk(node, trail):
        if isinstance(node, dict):
            idv = node.get("id") or node.get("name") or node.get("pid")
            t = textish(node)
            if idv is not None and t:
                out.append({"ref": str(idv), "id": str(idv), "text": t,
                            "path": trail or "$"})
            for k, v in node.items():
                walk(v, "%s.%s" % (trail, k) if trail else "$.%s" % k)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, "%s[%d]" % (trail, i) if trail else "$[%d]" % i)

    walk(obj, path)
    return out


# ---------- 输出 ----------

def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=1) + "\n")


def die(msg, code=2):
    sys.stderr.write("ERROR: %s\n" % msg)
    sys.exit(code)
