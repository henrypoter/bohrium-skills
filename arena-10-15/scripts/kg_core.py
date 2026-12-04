#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kg_core.py -- evidence-first literature knowledge graph core library.

Pure Python standard library (no third-party dependency, no network).

Responsibilities
----------------
* Load a case input directory (JATS XML / markdown / txt / html paragraphs,
  plus optional corpus-manifest.json / material.json / case.json).
* Build a provenance index so that every node / edge / field value can be
  checked back to a *verbatim* quote inside a real source paragraph.
* Entity / relation / alias normalisation primitives, including a
  cue-anchored direction verifier used by kg_check.py.

Nothing here fabricates data: a paragraph that does not exist in the material
yields no evidence slot, and a quote that is not verbatim is reported instead
of silently accepted.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from xml.etree import ElementTree as ET

SKILL_VERSION = "1.0.0"

# --------------------------------------------------------------------------
# text normalisation helpers
# --------------------------------------------------------------------------

_WS = re.compile(r"\s+")
_PUNCT_OUT = set(" \t\r\n“”\"‘’'`´·•,.:;!?()[]{}<>/\\|*_=+-–—‐-―、。，：；！？（）《》〈〉“”‘’")


def norm_ws(text: str) -> str:
    """Collapse all whitespace runs into single spaces and trim."""
    return _WS.sub(" ", (text or "")).strip()


def normalize_text(text: str) -> str:
    """Normalisation used for evidence matching.

    Deterministic: unicode NFKC, then drop whitespace runs and
    punctuation/separators, keep letters/digits/marks only (any script).
    """
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", str(text))
    out = []
    for ch in t:
        if ch in _PUNCT_OUT:
            continue
        cat = unicodedata.category(ch)
        if cat.startswith("P") or cat.startswith("S") or cat.startswith("Z") or cat.startswith("C"):
            continue
        out.append(ch)
    return "".join(out).lower()


def display_normalize(text: str) -> str:
    """Light normalisation used for surface matching in paragraphs."""
    t = unicodedata.normalize("NFKC", str(text or ""))
    t = norm_ws(t)
    t = t.replace("’", "'")
    return t


def fuzzy_ratio(a: str, b: str) -> float:
    """Sequence similarity in [0,1] using difflib (standard library)."""
    from difflib import SequenceMatcher
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def char_bigrams(text: str) -> set:
    s = normalize_text(text)
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else ({s} if s else set())


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def short_hash(text, n: int = 10) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()[:n]


def read_json(path: str):
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def write_json(path: str, obj, indent: int = 2) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=indent)
        fh.write("\n")


# --------------------------------------------------------------------------
# source loading
# --------------------------------------------------------------------------

BLOCK_TAGS = {
    "p", "abstract", "title", "sec-meta", "caption", "label",
    "disp-formula", "disp-quote", "table-wrap", "fig", "list", "def",
    "mixed-citation", "element-citation", "kwd",
}
# containers that never produce their own paragraph (their children do)
SKIP_TAGS = {"ref-list", "notes", "contrib-group", "author-notes", "journal-meta",
             "sub", "sup", "inline-formula", "italic", "bold", "monospace", "ext-link",
             "email", "uri", "inline-supplementary-material"}


def _iter_block_elements(root):
    """Yield (path, id_attr, tag, text) for citable blocks of a JATS tree."""
    def walk(el, path):
        tag = el.tag if isinstance(el.tag, str) else "node"
        here = path + "/" + tag
        if tag in SKIP_TAGS:
            return
        if tag in BLOCK_TAGS:
            has_block_child = any(isinstance(c.tag, str) and c.tag in BLOCK_TAGS
                                  and c.tag not in SKIP_TAGS for c in list(el))
            if not has_block_child:
                text = norm_ws("".join(el.itertext()))
                if text:
                    yield (here, el.get("id"), tag, text)
                return
            for i, child in enumerate(list(el)):
                yield from walk(child, here + "[%d]" % i)
            return
        for i, child in enumerate(list(el)):
            yield from walk(child, here + "[%d]" % i)

    yield from walk(root, "")


def _blocks_from_markdown(text: str):
    out = []
    n = 0
    for raw in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        body = raw.strip()
        if not body:
            continue
        n += 1
        pid = ""
        m = re.search(r"\{#([\w:.\-]+)\}", body) or re.search(r"\[([A-Za-z][\w:.\-]{0,40})\]\s*$", body)
        if m:
            pid = m.group(1)
        if not pid:
            pid = "md-p%03d" % n
        out.append((pid, "p", norm_ws(body)))
    return out


_ENTITIES = {"mdash": "—", "ndash": "–", "hellip": "…", "nbsp": " ",
             "amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'",
             "times": "×", "pm": "±", "deg": "°", "mu": "μ", "alpha": "α",
             "beta": "β", "gamma": "γ", "Delta": "Δ", "lsquo": "'", "rsquo": "'",
             "ldquo": "“", "rdquo": "”", "copy": "©", "ge": "≥", "le": "≤"}


def _fix_entities(text: str) -> str:
    """Resolve numeric and named entities that bare ET cannot handle."""
    text = re.sub(r"&#(\d+);", lambda m: chr(int(m.group(1))), text)
    text = re.sub(r"&#x([0-9A-Fa-f]+);", lambda m: chr(int(m.group(1), 16)), text)
    text = re.sub(r"&([A-Za-z][A-Za-z0-9]{1,8});",
                  lambda m: _ENTITIES.get(m.group(1), m.group(0)), text)
    return text


def _blocks_from_html(text: str):
    try:
        root = ET.fromstring(_fix_entities(text))
    except Exception:
        try:
            body = re.sub(r"<!DOCTYPE[^>]*\s*(\[[^\]]*\])?>", "", _fix_entities(text), flags=re.I)
            body = re.sub(r"<(br|img|meta|link|hr|input)([^>]*?)/?>", r"<\1\2/>", body)
            root = ET.fromstring("<root>%s</root>" % body)
        except Exception:
            return _blocks_from_markdown(re.sub(r"<[^>]+>", " ", text))
    out = []
    for path, pid, tag, txt in _iter_block_elements(root):
        out.append((pid or "%s-%03d" % (tag, len(out) + 1), tag, txt))
    return out


class SourceDoc:
    """One paper: paragraphs with stable ids + verbatim text."""

    def __init__(self, source_id, title="", doi="", authors=None, origin="",
                 origin_kind="", paragraphs=None, notes=None, sha256="", license=""):
        self.source_id = source_id
        self.title = title
        self.doi = doi
        self.authors = authors or []
        self.origin = origin            # file name inside the case
        self.origin_kind = origin_kind  # jats-xml | markdown | txt | html | json-array
        self.license = license
        self.notes = notes or []
        self.sha256 = sha256
        self.paragraphs = paragraphs or []   # dict(paragraph_id, kind, text)
        self.author_names = []
        for a in (authors or []):
            if isinstance(a, str) and a.strip():
                self.author_names.append(a.strip())
            elif isinstance(a, dict):
                nm = a.get("name") or " ".join(x for x in (a.get("given"), a.get("surname")) if x)
                if str(nm).strip():
                    self.author_names.append(str(nm).strip())

    def para_ids(self):
        return [p["paragraph_id"] for p in self.paragraphs]

    def get_para(self, pid):
        for p in self.paragraphs:
            if p["paragraph_id"] == pid:
                return p
        return None

    def find_para_id(self, pid):
        """Resolve a paragraph id (exact first, then case-insensitive)."""
        if pid is None:
            return None
        if self.get_para(pid):
            return pid
        low = str(pid).strip().lower()
        for p in self.paragraphs:
            if p["paragraph_id"].lower() == low:
                return p["paragraph_id"]
        return None

    def to_dict(self):
        return {"source_id": self.source_id, "title": self.title, "doi": self.doi,
                "authors": self.author_names, "origin": self.origin,
                "origin_kind": self.origin_kind, "sha256": self.sha256,
                "license": self.license, "notes": self.notes,
                "paragraph_count": len(self.paragraphs), "paragraphs": self.paragraphs}


def _blocks_from_json(data, path=""):
    """Accept list[dict] with paragraph/text-ish keys, else a text blob."""
    out = []
    if isinstance(data, list):
        for i, item in enumerate(data):
            if isinstance(item, dict):
                pid = (item.get("paragraph_id") or item.get("id") or item.get("p_id")
                       or item.get("xml:id") or "p%03d" % (i + 1))
                txt = (item.get("text") or item.get("content") or item.get("body")
                       or item.get("value") or "")
                kind = item.get("type") or item.get("kind") or "p"
                if isinstance(txt, str) and txt.strip():
                    out.append((str(pid), str(kind), norm_ws(txt)))
            elif isinstance(item, str) and item.strip():
                out.append(("p%03d" % (i + 1), "p", norm_ws(item)))
        return out
    if isinstance(data, dict):
        for key in ("paragraphs", "body", "sections", "text_blocks", "blocks"):
            if key in data:
                return _blocks_from_json(data[key], path)
        return [("p001", "p", json.dumps(data, ensure_ascii=False))]
    return []


def _load_file_paragraphs(path: str):
    ext = os.path.splitext(path)[1].lower()
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        text = fh.read()
    if ext in (".xml", ".nxml", ".html", ".htm"):
        return ("jats-xml" if ext in (".xml", ".nxml") else "html"), _blocks_from_html(text)
    if ext == ".json":
        return "json-array", _blocks_from_json(json.loads(text), path)
    return ("markdown" if ext in (".md", ".markdown") else "txt"), _blocks_from_markdown(text)


def make_source(source_id, payload, origin=""):
    """payload: list of (pid, kind, text) blocks or {'paragraphs': [...]}."""
    if isinstance(payload, dict) and "paragraphs" in payload:
        blocks = [(p.get("paragraph_id") or p.get("id"), p.get("kind", "p"), p.get("text", ""))
                  for p in payload["paragraphs"]]
    else:
        blocks = payload
    paras, seen = [], set()
    for i, (pid, kind, txt) in enumerate(blocks):
        pid = str(pid or ("p%03d" % (i + 1)))
        base, k = pid, 2
        while pid in seen:
            pid = "%s~%d" % (base, k)
            k += 1
        seen.add(pid)
        paras.append({"paragraph_id": pid, "kind": kind or "p", "text": txt})
    return SourceDoc(source_id=source_id, paragraphs=paras, origin=origin)


def load_case(input_dir: str, case_meta: dict = None):
    """Return (sources: dict[source_id -> SourceDoc], meta: dict).

    Understands the platform layout: primary-material.xml /
    secondary-material.xml / *.md / material.json / corpus-manifest.json /
    case.json.  source_ids are derived from the file name so that root-DOI
    metadata of the first paper is never applied to the second one.
    """
    meta = {"input_dir": input_dir, "files": {}, "warnings": [], "notes": []}
    sources = {}
    if not os.path.isdir(input_dir):
        meta["warnings"].append("input dir not found: %s" % input_dir)
        return sources, meta

    files = sorted(os.listdir(input_dir))
    manifest = None
    for name in files:
        if name in ("corpus-manifest.json", "manifest.json"):
            try:
                manifest = read_json(os.path.join(input_dir, name))
                meta["corpus_manifest"] = manifest
            except Exception as exc:
                meta["warnings"].append("%s unreadable: %s" % (name, exc))

    def manifest_entry(sid, fname):
        if not manifest:
            return {}
        cands = manifest if isinstance(manifest, list) else []
        for key in ("documents", "papers", "entries", "items", "sources", "corpus"):
            if isinstance(manifest.get(key), list):
                cands = manifest[key]
                break
        for e in cands:
            if not isinstance(e, dict):
                continue
            for k in ("file", "filename", "path", "name", "source_file"):
                if isinstance(e.get(k), str) and os.path.basename(e[k]).lower() == fname.lower():
                    return e
            for k in ("source_id", "id", "paper_id", "key"):
                if isinstance(e.get(k), str) and e[k].strip().lower() in (sid.lower(),
                                                                          os.path.splitext(fname)[0].lower()):
                    return e
        return {}

    def sid_from_name(fname):
        stem = os.path.splitext(fname)[0]
        low = stem.lower()
        m = re.search(r"(primary|secondary|third|supplementary)[\-_]?material", low)
        if m:
            return m.group(1).lower()
        if "primary" in low:
            return "primary"
        if "secondary" in low:
            return "secondary"
        return stem

    skip_names = {"corpus-manifest.json", "manifest.json", "material.json", "materials.json",
                  "case.json", "task.md", "task.json", "config.json", "resources.yaml"}
    text_exts = (".xml", ".nxml", ".html", ".htm", ".md", ".markdown", ".txt", ".text", ".json")
    for name in files:
        path = os.path.join(input_dir, name)
        if not os.path.isfile(path):
            continue
        meta["files"][name] = sha256_file(path)
        if name in skip_names or not name.lower().endswith(text_exts):
            continue
        try:
            kind, blocks = _load_file_paragraphs(path)
        except Exception as exc:
            meta["warnings"].append("cannot parse %s: %s" % (name, exc))
            continue
        if not blocks:
            meta["warnings"].append("no citable paragraph blocks found in %s" % name)
            continue
        sid = sid_from_name(name)
        if sid in sources:
            sid = "%s::%s" % (sid, name)
        doc = make_source(sid, blocks, origin=name)
        doc.origin_kind = kind
        doc.sha256 = meta["files"][name]
        ent = manifest_entry(sid, name)
        doc.doi = str(ent.get("doi") or ent.get("DOI") or "")
        doc.title = str(ent.get("title") or "")
        doc.license = str(ent.get("license") or ent.get("licence") or "")
        au = ent.get("authors") or ent.get("author") or []
        if isinstance(au, list):
            doc.authors = au
            doc.author_names = [a if isinstance(a, str) else
                                (a.get("name") or " ".join(x for x in
                                 (a.get("given"), a.get("surname")) if x))
                                for a in au if isinstance(a, (str, dict))]
        elif au:
            doc.authors = [str(au)]
            doc.author_names = [str(au)]
        src_h = ent.get("source_hash") or ent.get("sha256") or ent.get("hash")
        if src_h and str(src_h) not in (doc.sha256, ""):
            doc.notes.append("manifest source_hash differs from recomputed sha256 of the file")
        sources[sid] = doc

    if isinstance(case_meta, dict):
        for key in ("primary", "secondary"):
            blob = case_meta.get(key)
            if isinstance(blob, dict) and isinstance(blob.get("xml"), str):
                sid = "%s(zip)" % key
                try:
                    root = ET.fromstring(_fix_entities(blob["xml"]))
                    blocks = [(pid or "%s-%03d" % (tag, i + 1), tag, txt)
                              for i, (path, pid, tag, txt) in enumerate(_iter_block_elements(root))]
                    doc = make_source(sid, blocks, origin=blob.get("name", key))
                    doc.origin_kind = "jats-xml"
                    doc.doi = str(blob.get("doi", ""))
                    doc.title = str(blob.get("title", ""))
                    doc.authors = blob.get("authors", []) or []
                    doc.author_names = [a for a in doc.authors if isinstance(a, str)]
                    sources[sid] = doc
                except Exception as exc:
                    meta["warnings"].append("cannot parse embedded %s xml: %s" % (key, exc))

    if not sources:
        meta["warnings"].append("no parsable material documents in %s" % input_dir)
    meta["notes"].append("paragraph ids are the source markup (JATS) ids, not PDF page numbers")
    return sources, meta


# --------------------------------------------------------------------------
# provenance index
# --------------------------------------------------------------------------

class ProvenanceIndex:
    """Maps normalised paragraph text -> paragraph, plus a document-wide map."""

    def __init__(self, sources: dict):
        self.sources = sources
        self.doc_map = {}     # source_id -> {norm_text: paragraph_id}
        self.global_map = {}  # norm_text -> [(source_id, paragraph_id)]
        for sid, doc in sources.items():
            m = {}
            for p in doc.paragraphs:
                key = normalize_text(p["text"])
                if key:
                    m.setdefault(key, p["paragraph_id"])
                    self.global_map.setdefault(key, []).append((sid, p["paragraph_id"]))
            self.doc_map[sid] = m

    def locate(self, norm_quote, source_id=None):
        if not norm_quote:
            return []
        if source_id and source_id in self.doc_map:
            pid = self.doc_map[source_id].get(norm_quote)
            return [(source_id, pid)] if pid else []
        return list(self.global_map.get(norm_quote, []))

    def substring_hits(self, norm_quote, source_id=None, min_len=8):
        """Quote is a contiguous substring of paragraphs -> (sid, pid, ctx_len)."""
        hits = []
        if len(norm_quote) < min_len:
            return hits
        docs = [source_id] if source_id in self.doc_map else list(self.doc_map.keys())
        for sid in docs:
            for p in self.sources[sid].paragraphs:
                if norm_quote in normalize_text(p["text"]):
                    hits.append((sid, p["paragraph_id"], len(normalize_text(p["text"]))))
        return hits

    def fuzzy_hits(self, norm_quote, source_id=None, threshold=0.88):
        hits = []
        docs = [source_id] if source_id in self.doc_map else list(self.doc_map.keys())
        for sid in docs:
            for p in self.sources[sid].paragraphs:
                r = fuzzy_ratio(norm_quote, normalize_text(p["text"]))
                if r >= threshold:
                    hits.append((sid, p["paragraph_id"], round(r, 4)))
        hits.sort(key=lambda x: -x[2])
        return hits


def build_evidence(doc: SourceDoc, quote: str):
    """Return (state, paragraph_ids, matched_text).  state: exact|partial|fuzzy|not_found."""
    nq = normalize_text(quote)
    if not nq:
        return "not_found", [], ""
    for p in doc.paragraphs:
        if normalize_text(p["text"]) == nq:
            return "exact", [p["paragraph_id"]], p["text"]
    subs = [p for p in doc.paragraphs if nq in normalize_text(p["text"])]
    if subs:
        return "partial", [p["paragraph_id"] for p in subs], subs[0]["text"]
    best, bestr = None, 0.0
    for p in doc.paragraphs:
        r = fuzzy_ratio(nq, normalize_text(p["text"]))
        if r > bestr:
            best, bestr = p, r
    if best is not None and bestr >= 0.85:
        return "fuzzy", [best["paragraph_id"]], best["text"]
    return "not_found", [], ""


# --------------------------------------------------------------------------
# vocabularies
# --------------------------------------------------------------------------

def load_vocab(skill_dir: str):
    path = os.path.join(skill_dir, "schema", "kg_schema.json")
    vocab = read_json(path) if os.path.isfile(path) else {}
    alias_path = os.path.join(skill_dir, "schema", "vocab", "alias_rules.json")
    aliases = read_json(alias_path) if os.path.isfile(alias_path) else {}
    return vocab or {}, aliases


# --------------------------------------------------------------------------
# normalisation / aliasing primitives
# --------------------------------------------------------------------------

_STOPWORD = re.compile(r"^(the|a|an|of|and|for|on|in|to|with|using|via|by)$", re.I)


def canon_label(label: str) -> str:
    """Canonical key of a mention: NFKC, case-fold, punctuation-stripped.

    Simple latin plural folding so 'Graph Neural Networks' == 'graph neural
    network'.  A '+' or '#' directly after an alphanumeric is KEPT, so
    'MEGNet+' != 'MEGNet'.
    """
    t = unicodedata.normalize("NFKC", str(label or ""))
    t = norm_ws(t).lower()
    t = re.sub(r"[’']", "", t)
    # a standalone '+' (formula operator) is dropped; 'x+' keeps its sign
    t = re.sub(r"(?<![0-9a-z\u0370-\u03ff\u4e00-\u9fff])\+", " ", t)
    t = re.sub(r"[^0-9a-z\u0370-\u03ff\u4e00-\u9fff+#]+", " ", t)
    toks = [x for x in t.split() if not _STOPWORD.match(x)]
    out = []
    for x in toks:
        if len(x) > 4 and x.endswith("s") and not x.endswith("ss"):
            x = x[:-1]
        out.append(x)
    return " ".join(out)


def strip_parenthetical_alias(label: str):
    m = re.match(r"^(.*?)\s*[\(（]\s*(.*?)\s*[\)）]\s*$", str(label or "").strip())
    if m and m.group(1) and m.group(2):
        return m.group(1).strip(), m.group(2).strip()
    return str(label or "").strip(), None


def acronym_expansion_match(short: str, long_: str) -> bool:
    """True if `short` is the initialism of `long_` (GNN / graph neural network)."""
    s = unicodedata.normalize("NFKC", str(short or "")).strip()
    l = unicodedata.normalize("NFKC", str(long_ or "")).strip()
    if not s or not l:
        return False
    parts = [w for w in re.split(r"[^0-9A-Za-z\u4e00-\u9fff]+", l) if w]
    if len(parts) < 2:
        return False
    ini = "".join(p[0] for p in parts).upper()
    sup = "".join(c for c in l if c.isalpha()).upper()
    core = re.sub(r"[^A-Za-z0-9]", "", s).upper()
    if not core:
        return False
    return core == ini or (len(core) >= 2 and core in sup)


def alias_mergeable(a: str, b: str):
    """Decide whether two surface labels can be merged by alias rules alone.

    Returns (mergeable, reason, confidence).
    """
    ca, cb = canon_label(a), canon_label(b)
    if not ca or not cb:
        return False, "empty label", 0.0
    if ca == cb:
        return True, "same canonical form (case/whitespace/punctuation only)", 1.0
    la, lb = strip_parenthetical_alias(a), strip_parenthetical_alias(b)
    for x, y in ((la[0], la[1]), (lb[0], lb[1]), (la[0], lb[0]), (la[1] or "", lb[1] or "")):
        if x and y and canon_label(x) == canon_label(y) and x != y:
            return True, "explicit full-form/short-form pair in one mention", 0.95
    for short, long_ in ((a, b), (b, a)):
        if acronym_expansion_match(short, long_):
            return True, "acronym equals initialism of the full form", 0.9
    return False, "no alias evidence (case-insensitive canonical forms differ)", 0.0


# --------------------------------------------------------------------------
# numeric value primitives
# --------------------------------------------------------------------------

def is_numberish(s) -> bool:
    return bool(re.fullmatch(r"[-+−]?[0-9][0-9.,/\s~%x×\-–—]*", str(s or "").strip()))


def parse_value(raw):
    """Parse a reported value into (value, span_end, unit) or None."""
    t = unicodedata.normalize("NFKC", str(raw or "")).strip()
    t = t.replace("−", "-").replace(",", "")
    m = re.match(r"^([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)(?:\s*(?:~|-|–|to)\s*"
                 r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?))?\s*"
                 r"(?:[x×]\s*10\^?([-+]?\d+))?\s*"
                 r"([A-Za-z%°μµΩ/²³]*)?$", t)
    if not m:
        return None
    v = float(m.group(1))
    span = float(m.group(2)) if m.group(2) else None
    if m.group(3):
        v = v * (10 ** float(m.group(3)))
    unit = (m.group(4) or "").strip().rstrip(".").replace("µ", "μ").lower()
    return (v, span, unit)


def value_conflict(a, b) -> str:
    """'same' | 'different' | 'unknown' for two reported values."""
    pa = a if isinstance(a, tuple) else parse_value(a)
    pb = b if isinstance(b, tuple) else parse_value(b)
    if pa is None or pb is None:
        return "unknown"
    if pa[2] != pb[2]:
        return "unknown"
    return "same" if pa[0] == pb[0] else "different"


# --------------------------------------------------------------------------
# alignment decision primitive
# --------------------------------------------------------------------------

def compare_candidate_pair(a: dict, b: dict):
    """Cross-document same-concept decision.

    a/b: {source_id, label, type, paragraph_id, context, attributes{sample,
    dataset,model,condition}, authors:[str]}
    Returns {action: merge|review|reject, confidence, reasons, conflicts}.
    """
    reasons, conflicts = [], []
    t1, t2 = a.get("type"), b.get("type")
    if t1 and t2 and t1 != t2:
        conflicts.append("different entity types: %s vs %s" % (t1, t2))
        return {"action": "reject", "confidence": 0.99, "reasons": reasons, "conflicts": conflicts}
    merge, why, conf = alias_mergeable(a.get("label", ""), b.get("label", ""))
    if merge:
        reasons.append(why)
    else:
        reasons.append("label evidence insufficient: " + why)
    ctx_sim = jaccard(char_bigrams(a.get("context", "")), char_bigrams(b.get("context", "")))
    if ctx_sim > 0.35:
        reasons.append("paragraph contexts overlap (bigram jaccard %.2f)" % ctx_sim)
    for key in ("sample", "dataset", "model", "condition"):
        v1 = (a.get("attributes") or {}).get(key)
        v2 = (b.get("attributes") or {}).get(key)
        if v1 and v2:
            st = value_conflict(v1, v2)
            if st == "different":
                conflicts.append("different %s attribute: %s vs %s" % (key, v1, v2))
            elif st == "same":
                reasons.append("matching %s attribute" % key)
            else:
                conflicts.append("unparsable/ambiguous %s attribute: %s vs %s" % (key, v1, v2))
    if not merge and ctx_sim <= 0.35:
        reasons.append("generic method/material term shared: not evidence of the same physical object")
        return {"action": "reject", "confidence": 0.8, "reasons": reasons, "conflicts": conflicts}
    if conflicts:
        return {"action": "reject", "confidence": 0.9, "reasons": reasons, "conflicts": conflicts}
    if merge and ctx_sim > 0.15:
        return {"action": "merge", "confidence": round(max(0.7, conf), 2),
                "reasons": reasons, "conflicts": conflicts}
    if merge:
        return {"action": "review", "confidence": 0.45, "reasons": reasons, "conflicts": conflicts}
    return {"action": "review", "confidence": 0.3, "reasons": reasons, "conflicts": conflicts}


# --------------------------------------------------------------------------
# relation direction helpers
# --------------------------------------------------------------------------

OPPOSITE_PAIRS = [("uses", "used_by"), ("compares", "compared_by"), ("compares_with", "compared_with_by"),
                  ("outperforms", "outperformed_by"), ("supports", "supported_by"),
                  ("contradicts", "contradicted_by"), ("proposes", "proposed_by"),
                  ("evaluates_on", "evaluated_on_by"), ("applied", "applies"),
                  ("reports", "reported_by"), ("introduces", "introduced_by"),
                  ("extends", "extended_by"), ("improves_over", "worse_than"),
                  ("studies", "studied_by"), ("measured_by", "measures"),
                  ("reports_result", "result_of")]


def opposite_type(rtype: str):
    for a, b in OPPOSITE_PAIRS:
        if rtype == a:
            return b
        if rtype == b:
            return a
    return None


def is_generic_type(rtype: str) -> bool:
    return str(rtype or "").lower() in {"related_to", "related", "associated_with",
                                        "mentions", "co_occurs", "same_as"}


def surface_forms(label, aliases=None):
    """All literal surface forms to search for in a paragraph."""
    forms = [display_normalize(label)] if label else []
    for a in (aliases or []):
        if a and display_normalize(a) not in forms:
            forms.append(display_normalize(a))
    return [f for f in forms if f]


def find_surface(forms, text):
    """Return (index, matched_surface) of the first surface found, else (-1, '')."""
    low = norm_ws(text).lower()
    best = (-1, "")
    for f in forms:
        i = low.find(f.lower())
        if i >= 0 and (best[0] < 0 or i < best[0]):
            best = (i, f)
    return best


NEG_HEAD = re.compile(r"(?:not|never|no|rarely|cannot|fail(?:s|ed)?\s+to|difficult\s+to)\s+$", re.I)


def find_all(hay_low: str, needle: str):
    out, start = [], 0
    if not needle:
        return out
    while True:
        i = hay_low.find(needle, start)
        if i < 0:
            return out
        out.append(i)
        start = i + 1


def cue_hit(cue: str, hay_low: str, at: int) -> bool:
    """True if the cue occurrence at `at` is not negated immediately before it."""
    return not NEG_HEAD.search(hay_low[max(0, at - 26):at])


SENT_BOUND = re.compile(r"[.;:!?]\s+|\n+")


def direction_verdict(src_label, dst_label, src_aliases, dst_aliases, spec, paragraph_text):
    """Classify surface evidence for an asymmetric edge src->dst.

    Cue attachment happens inside the cue's own sentence only (never across
    sentence boundaries).  A cue attaches its agent to the nearest entity
    surface on its left and the patient to the nearest surface on its right
    (forward cue); passive or multi-word cues ('was outperformed by',
    'compared with') swap the roles; reverse cues ('used by') invert them.
    Returns ('consistent'|'reversed'|'no-cue'|'not-mentioned', evidence_window).
    """
    t = norm_ws(paragraph_text)
    low = t.lower()
    sf = surface_forms(src_label, src_aliases)
    df = surface_forms(dst_label, dst_aliases)
    si = sorted({(i, i + len(f)) for f in sf for i in find_all(low, f.lower())})
    di = sorted({(i, i + len(f)) for f in df for i in find_all(low, f.lower())})
    if not si or not di:
        return "not-mentioned", ""
    fwd = sorted({c.lower() for c in ((spec or {}).get("forward_cues")
                                      or (spec or {}).get("cues") or []) if len(c) >= 3})
    rev = sorted({c.lower() for c in ((spec or {}).get("reverse_cues") or []) if len(c) >= 3})
    # sentence spans: (start, end) of every sentence in the paragraph
    spans = []
    start = 0
    for m in SENT_BOUND.finditer(low):
        spans.append((start, m.start()))
        start = m.end()
    spans.append((start, len(low)))
    spans = [sp for sp in spans if sp[1] - sp[0] > 3] or [(0, len(low))]

    def sentence_of(pos):
        for a, b in spans:
            if a <= pos <= b:
                return (a, b)
        return spans[-1]

    def nearest_left(pos):
        a0, b0 = sentence_of(pos)
        best, bd = None, None
        for kind, arr in (("src", si), ("dst", di)):
            for a, b in arr:
                if a0 <= a and b <= pos and (bd is None or pos - b < bd):
                    best, bd = kind, pos - b
        return best

    def nearest_right(pos):
        a0, b0 = sentence_of(pos)
        best, bd = None, None
        for kind, arr in (("src", si), ("dst", di)):
            for a, b in arr:
                if b <= b0 and a >= pos and (bd is None or a - pos < bd):
                    best, bd = kind, a - pos
        return best

    def passive_or_prep(cue, c):
        after = low[c + len(cue):c + len(cue) + 8].lstrip()
        before = low[max(0, c - 16):c]
        if after.startswith("by") and (cue.endswith("ed") or cue.endswith("d")):
            return True
        if re.search(r"(?:was|were|is|are|been|being|be)\s+$", before):
            return True
        if " " in cue.strip() and cue.endswith((" with", " to", " against", " than", " by", " over")):
            return True
        return False

    cands = [(c, cue, "fwd") for cue in fwd for c in find_all(low, cue)] + \
            [(c, cue, "rev") for cue in rev for c in find_all(low, cue)]
    cands.sort(key=lambda x: -len(x[1]))
    taken, consistent, reversed_flag, win = [], 0, 0, ""
    for c, cue, kind in cands:
        if any(c < b and c + len(cue) > a for a, b in taken) or not cue_hit(cue, low, c):
            continue
        taken.append((c, c + len(cue)))
        win = t[max(0, c - 60):c + len(cue) + 60][:160]
        if kind == "fwd":
            swap = passive_or_prep(cue, c)
            ag = nearest_right(c + len(cue)) if swap else nearest_left(c)
            pt = nearest_left(c) if swap else nearest_right(c + len(cue))
        else:
            pt = nearest_left(c)
            ag = nearest_right(c + len(cue))
        if ag is None and pt is not None:
            ag, pt = pt, ag
        if ag == "src":
            consistent += 1
        elif ag == "dst":
            reversed_flag += 1
        elif pt == "dst":
            reversed_flag += 1
        elif pt == "src":
            consistent += 1
    if reversed_flag and not consistent:
        return "reversed", win
    if consistent:
        return "consistent", win
    return "no-cue", win


def jptr_get(obj, pointer, default=None):
    cur = obj
    for tok in str(pointer).split("."):
        if cur is None:
            return default
        m = re.fullmatch(r"(.*?)\[(\d+)\]", tok)
        if m and isinstance(cur, list):
            idx = int(m.group(2))
            cur = cur[idx] if 0 <= idx < len(cur) else None
            if m.group(1):
                cur = cur.get(m.group(1)) if isinstance(cur, dict) else None
        elif isinstance(cur, dict):
            cur = cur.get(tok)
        elif isinstance(cur, list):
            try:
                cur = cur[int(tok)]
            except Exception:
                return default
        else:
            return default
    return default if cur is None else cur


def as_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]
