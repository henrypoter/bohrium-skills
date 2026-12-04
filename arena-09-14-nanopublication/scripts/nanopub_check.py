#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Nanopublication 断言拆解/证据绑定/来源追溯机检工具；仅 Python 标准库。

命令
  check  --assertions A.jsonl [--source PAPER.txt] [--vocab vocab.json]
         [--rules rules.json] [--case case.json] [--case-id ID] [--gain gain.json] --out DIR
  audit  --out DIR [--source PAPER.txt]
  gain   --baseline METRICS.json --skill METRICS.json --out gain.json
  report --out DIR

设计原则（对应题面"拆得细/对得上/追得回/读得懂"）：
- 断言粒度由可复现规则机检：单句、长度上限、复合连接词黑名单（R-GRAN-001..003）。
- 证据引文只做 NFKC+空白规范化后的逐字匹配，定位到页/段/句/字符偏移；
  改写、近义替换或凭记忆生成的引文必失败并阻塞 audit（R-EVD-002）。
- 关系谓词必须命中受控词表（id 或别名）；方向（极性）与否定词一致性可机检。
- 来源元数据逐字段必填；声明来自材料的标识符必须真在原文出现，否则记 FABRICATED_IDENTIFIER。
- 仅在完整签名相同（主体+谓词+客体+限定+极性+标识符）时合并精确重复；
  同签名异极性是真冲突，全部保留并进入人工接管清单，绝不投票或平均。
- 同一输入+同一规则重跑全部产物字节一致。
"""
import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata

STATUSES = {"success", "partial", "failed", "refused"}
POLARITIES = {"positive", "negative"}
CONFIDENCE = {"high", "medium", "low"}
EVIDENCE_TYPES = {"direct", "indirect"}
ID_SOURCES = {"material", "external"}

# 题面质量检查点名五类 → 机检类型
REVIEW_TYPES = {
    "OVERBROAD_ASSERTION", "INSUFFICIENT_EVIDENCE", "RELATION_TYPE_ERROR",
    "SUBJECT_CONFUSION", "MISSING_SOURCE", "FABRICATED_IDENTIFIER",
    "EVIDENCE_NOT_VERBATIM", "EVIDENCE_TOO_BROAD", "DIRECT_SUPPORT_MISSING",
    "CONFLICTING_EVIDENCE", "QUALIFIER_DROPPED", "FIGURE_NOT_FOUND",
    "CONFIDENCE_UNJUSTIFIED", "CONFLICTING_ASSERTIONS", "FIELD_INVALID",
}

DEFAULT_RULES = {
    "version": "builtin-v1",
    "granularity": {
        "max_assertion_chars": 280,
        "max_sentences": 1,
        # 复合句标记：断言文本出现即判过宽（R-GRAN-003），须先拆开
        "compound_markers": ["；", ";", " and ", "以及", "同时", "与此同时",
                             "both ", "respectively", "，并", "并且"],
    },
    "evidence": {
        "max_evidence_chars": 400,
        "max_evidence_sentences": 2,
        # 条件/限定标记：证据或断言文本出现而 qualifiers 为空即 R-QUAL-001
        "condition_markers": ["when ", "if ", "under ", "only when",
                              "after treatment", "in the presence of", "当", "若"],
    },
    "polarity": {
        # 否定标记：与 positive 极性冲突可机检（R-REL-002 / R-EVD-005）
        "negation_markers": ["\\bnot\\b", "\\bno\\b", "n't", "\\bnever\\b",
                             "failed to", "fails to", "\\bwithout\\b",
                             "未能", "没有", "并无", "未见"],
    },
    "provenance": {
        "required": ["paper", "authors", "year", "version", "identifier", "identifier_source"],
        "year_min": 1500,
        "year_max": 2100,
    },
}

SENT_END_RE = re.compile(r"[.!?。！？]+(?:\s|$)")
PARA_BREAK_RE = re.compile(r"\n{2,}")


class CheckError(Exception):
    pass


# ---------------------------------------------------------------- 基础工具

def norm_text(value):
    """字段/引文规范化：NFKC + 全部空白折叠为单空格。"""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value or ""))).strip()


def norm_key(value):
    return norm_text(value).casefold()


def sha256_path(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def read_text(path, encoding="utf-8-sig"):
    try:
        with open(path, encoding=encoding) as f:
            return f.read()
    except UnicodeDecodeError as e:
        raise CheckError("ENCODING_ERROR: %s；确认真实编码后用 --encoding 显式指定，不做猜测转码" % e)


def read_jsonl(path, encoding="utf-8-sig"):
    rows = []
    try:
        with open(path, encoding=encoding) as f:
            for i, line in enumerate(f, 1):
                if line.strip():
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError as e:
                        raise CheckError("JSONL 第 %d 行不是合法 JSON: %s" % (i, e))
                    if not isinstance(obj, dict):
                        raise CheckError("JSONL 第 %d 行必须是对象" % i)
                    rows.append(obj)
    except UnicodeDecodeError as e:
        raise CheckError("ENCODING_ERROR: %s；确认真实编码后用 --encoding 显式指定，不做猜测转码" % e)
    return rows


# ------------------------------------------------------- 原文规范化与定位

def normalize_source(raw):
    """页内 NFKC+空白折叠，保留 \f 分页与空行分段；返回规范化全文。"""
    pages = []
    for page in raw.split("\f"):
        p = unicodedata.normalize("NFKC", page)
        p = re.sub(r"[^\S\n]+", " ", p)
        p = re.sub(r" ?\n ?", "\n", p)
        p = PARA_BREAK_RE.sub("\n\n", p)
        pages.append(p.strip("\n"))
    return "\f".join(pages)


class SourceIndex:
    """在规范化原文上提供 页/段(全局1-based)/句(段内1-based)/字符偏移 定位。

    匹配在"全折叠"文本（所有空白含换行折叠为单空格）上进行，另维护
    flat 偏移 → 规范化原文偏移的映射，保证位置信息可复现。
    """

    def __init__(self, raw):
        self.norm = normalize_source(raw)
        flat_chars = []
        self.flat_to_norm = []
        prev_space = True
        for i, ch in enumerate(self.norm):
            if ch.isspace():
                if not prev_space:
                    flat_chars.append(" ")
                    self.flat_to_norm.append(i)
                prev_space = True
            else:
                flat_chars.append(ch)
                self.flat_to_norm.append(i)
                prev_space = False
        self.flat = "".join(flat_chars)
        self.flat_key = self.flat.casefold()
        # 段落表：(norm_start, norm_end, page, paragraph_global)
        self.paragraphs = []
        para_no = 0
        for page_no, page in enumerate(self.norm.split("\f"), 1):
            base = sum(len(p) + 1 for p in self.norm.split("\f")[:page_no - 1])
            pos = 0
            for chunk in PARA_BREAK_RE.split(page):
                start = page.find(chunk, pos)
                if chunk.strip():
                    para_no += 1
                    self.paragraphs.append((base + start, base + start + len(chunk),
                                            page_no, para_no, chunk))
                    pos = start + len(chunk)

    def find(self, quote):
        """返回规范化原文偏移；未命中返回 -1。"""
        key = norm_key(quote)
        if not key:
            return -1
        idx = self.flat_key.find(key)
        if idx < 0:
            return -1
        return self.flat_to_norm[idx]

    def locate(self, norm_offset):
        """偏移 → {page, paragraph, sentence, char_offset}（均为1-based，偏移基于规范化文本）。"""
        for start, end, page, para_no, chunk in self.paragraphs:
            if start <= norm_offset < end:
                rel = norm_offset - start
                sentence = 1
                pos = 0
                for m in SENT_END_RE.finditer(chunk):
                    if m.end() - 1 < rel:
                        sentence += 1
                        pos = m.end()
                    else:
                        break
                return {"page": page, "paragraph": para_no, "sentence": sentence,
                        "char_offset": norm_offset}
        return {"page": None, "paragraph": None, "sentence": None, "char_offset": norm_offset}

    def find_container(self, label):
        """按图表标签找所在段落（图注/表注）；返回段落元组或 None。"""
        key = norm_key(label)
        for start, end, page, para_no, chunk in self.paragraphs:
            if key in norm_key(chunk):
                return (start, end, page, para_no, chunk)
        return None

    def find_in_span(self, quote, span):
        start, end, _page, _para, chunk = span
        key = norm_key(quote)
        if not key:
            return -1
        flat_chunk = re.sub(r"\s+", " ", chunk).strip().casefold()
        if key in flat_chunk:
            return self.find(quote)
        return -1

    def paragraph_count(self):
        return len(self.paragraphs)


# ---------------------------------------------------------------- 规则/词表

def deep_merge(base, override):
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_rules(path):
    if not path:
        return DEFAULT_RULES
    rules = read_json(path)
    if not isinstance(rules, dict):
        raise CheckError("规则文件必须是 JSON 对象")
    return deep_merge(DEFAULT_RULES, rules)


def load_vocab(path):
    """受控关系词表：{relations:[{id,label,aliases,category,direction}]}。"""
    data = read_json(path)
    relations = data.get("relations")
    if not isinstance(relations, list) or not relations:
        raise CheckError("词表必须含非空 relations 数组")
    ids = set()
    alias_map = {}
    for rel in relations:
        rid = rel.get("id")
        if not rid or not isinstance(rid, str):
            raise CheckError("词表条目缺 id")
        if rid in ids:
            raise CheckError("词表 id 重复: %s" % rid)
        ids.add(rid)
        for alias in rel.get("aliases", []):
            a = norm_key(alias)
            if a in ids:
                raise CheckError("词表别名与 id 冲突: %s" % alias)
            if a in alias_map and alias_map[a] != rid:
                raise CheckError("词表别名冲突: %s 同时映射 %s 与 %s" % (alias, alias_map[a], rid))
            alias_map[a] = rid
    return ids, alias_map


def default_vocab_path():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "templates", "relation_vocab.json")


# ---------------------------------------------------------------- 复核条目

class Review:
    def __init__(self):
        self.items = []
        self._n = 0

    def add(self, rtype, rule_id, signal, action, assertion_id=None, field=None):
        if rtype not in REVIEW_TYPES:
            raise CheckError("内部错误：未知复核类型 %s" % rtype)
        self._n += 1
        item = {"id": "Q%06d" % self._n, "type": rtype, "rule_id": rule_id,
                "signal": signal, "action": action,
                "assertion_id": assertion_id, "field": field, "status": "pending"}
        self.items.append(item)
        return item


def sentence_count(text):
    return len(SENT_END_RE.findall(text or ""))


def has_marker(text, markers, regex=False):
    key = (text or "").casefold()
    if regex:
        return any(re.search(m, key) for m in markers)
    return any(m.casefold() in key for m in markers)


# ---------------------------------------------------------------- check

def cmd_check(args):
    rules = load_rules(args.rules)
    vocab_path = args.vocab or default_vocab_path()
    vocab_ids, alias_map = load_vocab(vocab_path)
    gran = rules["granularity"]
    ev_rules = rules["evidence"]
    pol_rules = rules["polarity"]
    prov_rules = rules["provenance"]

    assertions_path = args.assertions
    if not os.path.isfile(assertions_path):
        raise CheckError("材料缺失/权限不足：断言文件不可读 %s" % assertions_path)
    raw_assertions = read_jsonl(assertions_path, encoding=args.encoding)
    assertions_sha = sha256_path(assertions_path)

    index = None
    source_sha = None
    if args.source:
        if not os.path.isfile(args.source):
            raise CheckError("材料缺失/权限不足：原文材料不可读 %s" % args.source)
        raw_source = read_text(args.source, encoding=args.encoding)
        if not raw_source.strip():
            raise CheckError("EMPTY_SOURCE: 原文材料为空（扫描版无文本层或抽取失败）；"
                             "不 OCR 猜测、不编造引文，按来源缺口处理并标 status")
        source_sha = sha256_path(args.source)
        index = SourceIndex(raw_source)

    os.makedirs(args.out, exist_ok=True)
    review = Review()
    changes = []

    # ---------- 字段与唯一性 ----------
    seen_ids = set()
    for a in raw_assertions:
        aid = a.get("id")
        if not aid or not isinstance(aid, str):
            raise CheckError("存在缺失或非字符串的断言 id，先修正输入")
        if aid in seen_ids:
            raise CheckError("断言 id 重复: %s；逐条唯一后才可机检" % aid)
        seen_ids.add(aid)

    # ---------- 逐条机检 ----------
    checked = []
    for a in raw_assertions:
        aid = a["id"]
        rec = dict(a)
        text = a.get("text") or ""
        subject = a.get("subject")
        predicate = a.get("predicate")
        obj = a.get("object")
        polarity = a.get("polarity", "positive")
        qualifiers = a.get("qualifiers") or {}
        evidence = a.get("evidence")
        provenance = a.get("provenance")
        confidence = a.get("confidence")

        for field in ("text", "subject", "predicate", "object"):
            if not a.get(field) or not isinstance(a.get(field), str):
                review.add("FIELD_INVALID", "R-FIELD-001",
                           "字段 %s 缺失或非字符串: %r" % (field, a.get(field)),
                           "补录该字段后重跑；不得用整段摘要冒充单一字段", aid, field)
        if not isinstance(evidence, list) or not evidence:
            review.add("INSUFFICIENT_EVIDENCE", "R-EVD-001",
                       "断言无任何证据条目",
                       "回原文找最小充分片段；找不到就把该断言标 unsupported，不得保留空证据", aid, "evidence")
            evidence = []
        if not isinstance(provenance, dict):
            review.add("MISSING_SOURCE", "R-SRC-001",
                       "provenance 缺失或非对象",
                       "补论文/作者/年份/版本/标识符；未知版本显式写 unknown", aid, "provenance")
            provenance = {}
        if not isinstance(confidence, dict) or confidence.get("level") not in CONFIDENCE \
                or not norm_text(confidence.get("basis", "")):
            review.add("FIELD_INVALID", "R-CONF-002",
                       "confidence 须为 {level: high|medium|low, basis: 非空依据}",
                       "写明置信度等级与判定依据；依据必须引用证据，不得空泛", aid, "confidence")
            confidence = confidence if isinstance(confidence, dict) else {}

        # 粒度（拆得细）
        if text:
            n_sent = sentence_count(text)
            if n_sent > gran["max_sentences"]:
                review.add("OVERBROAD_ASSERTION", "R-GRAN-001",
                           "断言文本含 %d 句（上限 %d）" % (n_sent, gran["max_sentences"]),
                           "拆成各自可判断真假的多条断言，每句一条", aid, "text")
            if len(norm_text(text)) > gran["max_assertion_chars"]:
                review.add("OVERBROAD_ASSERTION", "R-GRAN-002",
                           "断言文本 %d 字符（上限 %d）"
                           % (len(norm_text(text)), gran["max_assertion_chars"]),
                           "压缩为单一可验证断言；多余背景移到 note，不得塞进断言字段", aid, "text")
            if has_marker(text, gran["compound_markers"]):
                review.add("OVERBROAD_ASSERTION", "R-GRAN-003",
                           "断言文本含复合句标记（并列/因果连接词）",
                           "按并列或因果结构拆开；确属单断言时在 note 说明理由", aid, "text")

        # 关系类型（受控词表 + 方向）
        predicate_id = None
        if predicate and isinstance(predicate, str):
            if predicate in vocab_ids:
                predicate_id = predicate
            elif norm_key(predicate) in alias_map:
                predicate_id = alias_map[norm_key(predicate)]
                changes.append({"rule_id": "R-REL-003", "action": "vocab_alias_map",
                                "assertion_id": aid, "original": predicate,
                                "normalized": predicate_id})
            else:
                review.add("RELATION_TYPE_ERROR", "R-REL-001",
                           "谓词 %r 不在受控词表" % predicate,
                           "改用词表 id 或登记别名；不得自造关系类型", aid, "predicate")
        if polarity not in POLARITIES:
            review.add("FIELD_INVALID", "R-FIELD-002",
                       "polarity 须为 positive|negative，实际 %r" % polarity,
                       "按断言方向修正极性", aid, "polarity")
        elif polarity == "positive" and has_marker(text, pol_rules["negation_markers"], regex=True):
            review.add("RELATION_TYPE_ERROR", "R-REL-002",
                       "断言文本含否定标记但 polarity=positive（关系方向错误）",
                       "核对原文方向：改 polarity=negative 或修正断言文本", aid, "polarity")

        # 主体（主体混淆）
        if subject and obj and norm_key(subject) == norm_key(obj):
            review.add("SUBJECT_CONFUSION", "R-SUB-001",
                       "主体与客体相同: %r" % subject,
                       "核对是否张冠李戴；自洽关系须在 note 论证", aid, "subject")
        if index is not None and subject and norm_key(subject) not in index.flat_key:
            review.add("SUBJECT_CONFUSION", "R-SUB-002",
                       "主体 %r 在原文中不存在" % subject,
                       "回原文核对主体表面形式；疑似主体混淆，不得凭记忆改写", aid, "subject")

        # 限定范围（保留条件）
        cond_hit = has_marker(text, ev_rules["condition_markers"]) or any(
            has_marker(e.get("quote", ""), ev_rules["condition_markers"])
            for e in evidence if isinstance(e, dict))
        if cond_hit and not qualifiers:
            review.add("QUALIFIER_DROPPED", "R-QUAL-001",
                       "证据/断言含条件标记但 qualifiers 为空（限定范围被丢弃）",
                       "把条件、人群、剂量等限定写入 qualifiers；无条件时说明", aid, "qualifiers")

        # 来源元数据（追得回）
        for field in prov_rules["required"]:
            val = provenance.get(field)
            empty = val is None or (isinstance(val, str) and not norm_text(val)) \
                or (isinstance(val, list) and not val)
            if empty:
                review.add("MISSING_SOURCE", "R-SRC-001",
                           "provenance.%s 缺失" % field,
                           "补录来源字段；版本未知显式写 unknown，标识符缺失标 external 缺口",
                           aid, "provenance." + field)
        year = provenance.get("year")
        if year is not None and (not isinstance(year, int)
                                 or not (prov_rules["year_min"] <= year <= prov_rules["year_max"])):
            review.add("FIELD_INVALID", "R-SRC-003",
                       "provenance.year 非法: %r" % year,
                       "年份须为 %d-%d 的整数，回原文版权页核对"
                       % (prov_rules["year_min"], prov_rules["year_max"]), aid, "provenance.year")
        id_source = provenance.get("identifier_source")
        if id_source and id_source not in ID_SOURCES:
            review.add("FIELD_INVALID", "R-SRC-004",
                       "identifier_source 须为 material|external，实际 %r" % id_source,
                       "按标识符真实出处填写", aid, "provenance.identifier_source")
        if index is not None and id_source == "material":
            identifier = provenance.get("identifier")
            if identifier and norm_key(identifier) not in index.flat_key:
                review.add("FABRICATED_IDENTIFIER", "R-SRC-002",
                           "声明来自材料的标识符 %r 在原文中不存在" % identifier,
                           "回原文复制真实标识符；找不到改标 external 并说明出处，不得编造",
                           aid, "provenance.identifier")

        # 证据绑定（对得上）
        checked_evidence = []
        for j, e in enumerate(evidence):
            if not isinstance(e, dict) or not norm_text(e.get("quote", "")):
                review.add("INSUFFICIENT_EVIDENCE", "R-EVD-001",
                           "证据条目 #%d 缺 quote" % (j + 1),
                           "每条证据必须有原文逐字片段；改写无效", aid, "evidence")
                continue
            etype = e.get("type", "direct")
            if etype not in EVIDENCE_TYPES:
                review.add("FIELD_INVALID", "R-EVD-006",
                           "evidence.type 须为 direct|indirect，实际 %r" % etype,
                           "直接证据逐字支持断言；间接推论标 indirect 并在 note 写明推理链",
                           aid, "evidence")
                etype = "direct"
            item = {"assertion_id": aid, "index": j, "quote": e["quote"], "type": etype,
                    "container": e.get("container"), "ok": None, "location": None}
            quote = e["quote"]
            if index is not None:
                container = e.get("container")
                if container:
                    label = (container or {}).get("label", "")
                    span = index.find_container(label) if label else None
                    if span is None:
                        review.add("FIGURE_NOT_FOUND", "R-FIG-001",
                                   "证据声明的图表标签 %r 在原文中不存在" % label,
                                   "核对图注/表注标签；证据只在图中而无法逐字时标 indirect 并说明",
                                   aid, "evidence")
                        item["ok"] = False
                    else:
                        off = index.find_in_span(quote, span)
                        item["ok"] = off >= 0
                        if off >= 0:
                            item["location"] = index.locate(off)
                            item["location"]["container"] = label
                else:
                    off = index.find(quote)
                    item["ok"] = off >= 0
                    if off >= 0:
                        item["location"] = index.locate(off)
                if item["ok"] is False and not any(
                        q["rule_id"] == "R-FIG-001" and q["assertion_id"] == aid
                        for q in review.items):
                    review.add("EVIDENCE_NOT_VERBATIM", "R-EVD-002",
                               "引文不是原文逐字片段: %r" % norm_text(quote)[:120],
                               "回原文复制逐字句；找不到就删除该引文并把断言标 unsupported，"
                               "不得改写/近义替换/凭记忆生成", aid, "evidence")
                if item["ok"]:
                    n_sent = sentence_count(norm_text(quote))
                    if len(norm_text(quote)) > ev_rules["max_evidence_chars"] \
                            or n_sent > ev_rules["max_evidence_sentences"]:
                        review.add("EVIDENCE_TOO_BROAD", "R-EVD-003",
                                   "证据片段 %d 字符/%d 句，超出最小充分上限 %d 字符/%d 句"
                                   % (len(norm_text(quote)), n_sent,
                                      ev_rules["max_evidence_chars"],
                                      ev_rules["max_evidence_sentences"]),
                                   "截取真正支撑断言的最小片段，其余背景移到 note", aid, "evidence")
                    if etype == "direct":
                        missing = [x for x in (subject, obj)
                                   if x and norm_key(x) not in norm_key(quote)]
                        if missing:
                            review.add("DIRECT_SUPPORT_MISSING", "R-EVD-004",
                                       "direct 证据未同时覆盖主体/客体表面形式: %s" % missing,
                                       "换含主客体表面形式的最小片段，或改标 indirect 并写明推理链",
                                       aid, "evidence")
                    if polarity == "positive" and has_marker(
                            quote, pol_rules["negation_markers"], regex=True):
                        review.add("CONFLICTING_EVIDENCE", "R-EVD-005",
                                   "证据引文含否定标记，与 positive 断言冲突",
                                   "核对断言与证据是否矛盾；矛盾时标 unsupported，不得掩盖冲突",
                                   aid, "evidence")
            checked_evidence.append(item)
        if confidence.get("level") == "high" and checked_evidence \
                and not any(e["type"] == "direct" for e in checked_evidence):
            review.add("CONFIDENCE_UNJUSTIFIED", "R-CONF-001",
                       "置信度 high 但没有任何 direct 证据",
                       "补直接证据或把置信度降为 medium/low 并说明理由", aid, "confidence")

        rec["predicate_id"] = predicate_id
        rec["polarity"] = polarity
        rec["qualifiers"] = qualifiers
        rec["_evidence_check"] = checked_evidence
        checked.append(rec)

    # ---------- 去重与冲突（追得回/去重） ----------
    def signature(rec, with_polarity=True):
        parts = [norm_key(rec.get("subject")), rec.get("predicate_id") or norm_key(rec.get("predicate")),
                 norm_key(rec.get("object")),
                 norm_key(json.dumps(rec.get("qualifiers") or {}, sort_keys=True, ensure_ascii=False)),
                 norm_key((rec.get("provenance") or {}).get("identifier"))]
        if with_polarity:
            parts.append(rec.get("polarity", "positive"))
        return "|".join(parts)

    merged = []
    by_sig = {}
    for rec in checked:
        sig = signature(rec)
        if sig in by_sig:
            base = by_sig[sig]
            base["merged_from"] = base.get("merged_from", []) + [rec["id"]]
            existing = {norm_key(e["quote"]) for e in base["_evidence_check"]}
            for e in rec["_evidence_check"]:
                if norm_key(e["quote"]) not in existing:
                    base["_evidence_check"].append(e)
                    existing.add(norm_key(e["quote"]))
            changes.append({"rule_id": "R-DEDUP-001", "action": "exact_duplicate_merge",
                            "assertion_id": base["id"], "merged": rec["id"],
                            "decision_key": sig})
        else:
            by_sig[sig] = rec
            merged.append(rec)

    conflict_groups = {}
    for rec in merged:
        conflict_groups.setdefault(signature(rec, with_polarity=False), []).append(rec)
    for group in conflict_groups.values():
        if len(group) > 1:
            ids = [r["id"] for r in group]
            for r in group:
                review.add("CONFLICTING_ASSERTIONS", "R-DEDUP-002",
                           "同主体/谓词/客体/限定/来源但极性冲突: %s" % ids,
                           "全部保留；回原文裁决哪条为真，不做投票/平均/自动删除", r["id"], "polarity")

    # ---------- 汇总产物 ----------
    evidence_flat = [e for rec in merged for e in rec["_evidence_check"]]
    n_verbatim = sum(1 for e in evidence_flat if e["ok"])
    n_missing = sum(1 for e in evidence_flat if e["ok"] is False)
    cited_paragraphs = sorted({e["location"]["paragraph"] for e in evidence_flat
                               if e["ok"] and e["location"] and e["location"]["paragraph"]})

    for rec in merged:
        rec["evidence"] = [
            {"quote": e["quote"], "type": e["type"],
             **({"container": e["container"]} if e.get("container") else {}),
             **({"verbatim": e["ok"], "location": e["location"]} if index is not None else {})}
            for e in rec["_evidence_check"]]
        rec.pop("_evidence_check")

    if not raw_assertions:
        status = "failed"
    elif review.items or n_missing:
        status = "partial"
    else:
        status = "success"

    case_id = args.case_id
    contract_note = None
    result_extra = {}
    if args.case:
        case_doc = read_json(args.case)
        case_id = case_doc.get("case_id", case_id)
        contract = case_doc.get("output_contract") or {}
        wanted = contract.get("required") or contract.get("fields") or []
        placeholders = []
        for field in wanted:
            if field not in ("case_id", "status") and field not in result_extra:
                result_extra[field] = None
                placeholders.append(field)
        if placeholders:
            contract_note = ("output_contract 字段 %s 为诚实占位 null；"
                             "Agent 须按题面语义补齐后再交付" % placeholders)

    summary = {
        "input_assertions": len(raw_assertions),
        "output_assertions": len(merged),
        "duplicates_merged": len(raw_assertions) - len(merged),
        "evidence_items": len(evidence_flat),
        "evidence_verbatim": n_verbatim,
        "evidence_not_verbatim": n_missing,
        "review_pending": len(review.items),
        "review_by_type": {t: sum(1 for q in review.items if q["type"] == t)
                           for t in sorted({q["type"] for q in review.items})},
        "predicates_used": sorted({r.get("predicate_id") for r in merged if r.get("predicate_id")}),
    }
    if index is not None:
        summary["source_paragraphs"] = index.paragraph_count()
        summary["cited_paragraphs"] = len(cited_paragraphs)

    sources = [{"path": os.path.basename(assertions_path), "sha256": assertions_sha,
                "role": "assertions"}]
    if index is not None:
        sources.append({"path": os.path.basename(args.source), "sha256": source_sha,
                        "role": "source_text",
                        "normalization": "NFKC + 空白折叠；\\f 分页、空行分段保留"})

    gain_obj = {"status": "baseline_not_provided",
                "protocol": {"same_input": True, "same_permissions": True,
                             "same_model": True, "same_budget": True},
                "baseline_metrics": None, "skill_metrics": None, "delta": None}
    if args.gain:
        gain_obj = read_json(args.gain)

    result = {
        "case_id": case_id,
        "status": status,
        "task": "Nanopublication：断言拆解、证据绑定、来源追溯与结构化导出",
        "assertions": merged,
        "review": review.items,
        "sources": sources,
        "uncertainty": ["%s [%s/%s] %s" % (q["id"], q["type"], q["rule_id"], q["signal"])
                        for q in review.items],
        "summary": summary,
        "change_records": changes,
        "gain": gain_obj,
        "rules_version": rules["version"],
        "artifacts": {"assertions": "assertions.json", "evidence": "evidence.json",
                      "review": "review.json", "changes": "changes.jsonl",
                      "nanopub": "nanopub.json"},
    }
    if contract_note:
        result["contract_note"] = contract_note
    result.update(result_extra)

    nanopub = {
        "@context": {"np": "http://www.nanopub.org/nschema#",
                     "prov": "http://www.w3.org/ns/prov#"},
        "format": "nanopub-json-v1",
        "case_id": case_id,
        "source": sources[1] if len(sources) > 1 else None,
        "nanopublications": [
            {"id": rec["id"],
             **({"merged_from": rec["merged_from"]} if rec.get("merged_from") else {}),
             "assertion": {"text": rec.get("text"), "subject": rec.get("subject"),
                           "predicate": rec.get("predicate_id"), "object": rec.get("object"),
                           "polarity": rec.get("polarity"), "qualifiers": rec.get("qualifiers"),
                           "confidence": rec.get("confidence")},
             "evidence": rec["evidence"],
             "provenance": rec.get("provenance"),
             "pubinfo": {"created_by": "nanopub_check.py", "rules_version": rules["version"],
                         "vocab": os.path.basename(vocab_path)}}
            for rec in merged],
    }

    write_json(os.path.join(args.out, "assertions.json"), merged)
    write_json(os.path.join(args.out, "evidence.json"), evidence_flat)
    write_json(os.path.join(args.out, "review.json"), review.items)
    with open(os.path.join(args.out, "changes.jsonl"), "w", encoding="utf-8") as f:
        for c in changes:
            f.write(json.dumps(c, ensure_ascii=False, sort_keys=True) + "\n")
    write_json(os.path.join(args.out, "nanopub.json"), nanopub)
    write_json(os.path.join(args.out, "result.json"), result)
    print(json.dumps({"ok": True, "status": status, "output_assertions": len(merged),
                      "evidence_verbatim": n_verbatim, "evidence_not_verbatim": n_missing,
                      "review_pending": len(review.items)}, ensure_ascii=False))


# ---------------------------------------------------------------- audit

def cmd_audit(args):
    out = args.out
    problems = []

    def need(name):
        path = os.path.join(out, name)
        if not os.path.isfile(path):
            problems.append("缺产物 %s；不得事后补造" % name)
            return None
        return path

    result_p = need("result.json")
    assertions_p = need("assertions.json")
    evidence_p = need("evidence.json")
    review_p = need("review.json")
    changes_p = need("changes.jsonl")
    nanopub_p = need("nanopub.json")
    if problems:
        print(json.dumps({"ok": False, "problems": problems}, ensure_ascii=False))
        sys.exit(1)

    result = read_json(result_p)
    assertions = read_json(assertions_p)
    evidence = read_json(evidence_p)
    review = read_json(review_p)
    nanopub = read_json(nanopub_p)
    changes = [json.loads(x) for x in open(changes_p, encoding="utf-8") if x.strip()]

    if result.get("status") not in STATUSES:
        problems.append("result.status 非法: %r" % result.get("status"))
    pending = [q for q in review if q.get("status") == "pending"]
    if pending and result.get("status") == "success":
        problems.append("有待确认项却标 success：%s" % [q["id"] for q in pending])
    bad_ev = [e for e in evidence if e.get("ok") is False]
    if bad_ev:
        problems.append("存在未逐字命中的证据引文（疑似编造/改写），断言 %s；"
                        "修正前不得交付" % sorted({e["assertion_id"] for e in bad_ev}))
    if result.get("summary", {}).get("output_assertions") != len(assertions):
        problems.append("summary.output_assertions 与 assertions.json 不一致")
    if not isinstance(nanopub.get("nanopublications"), list):
        problems.append("nanopub.json 缺 nanopublications 数组，下游无法直接解析")
    else:
        for np_ in nanopub["nanopublications"]:
            for key in ("assertion", "evidence", "provenance", "pubinfo"):
                if key not in np_:
                    problems.append("nanopub %s 缺 %s 层" % (np_.get("id"), key))
    for c in changes:
        if c.get("action") == "exact_duplicate_merge" and not c.get("decision_key"):
            problems.append("精确合并缺判定键 decision_key")
        if c.get("action") == "vocab_alias_map" and not c.get("normalized"):
            problems.append("词表别名映射缺 normalized")

    if args.source:
        raw = read_text(args.source, encoding=args.encoding)
        recorded = [s for s in result.get("sources", []) if s.get("role") == "source_text"]
        if not recorded:
            problems.append("result.sources 缺 source_text 记录")
        elif recorded[0].get("sha256") != sha256_path(args.source):
            problems.append("原文 SHA256 与 result.sources 记录错配，来源链断裂")
        index = SourceIndex(raw)
        for e in evidence:
            if e.get("ok") and index.find(e["quote"]) < 0:
                problems.append("证据引文复核失败（原样重查未命中）: 断言 %s" % e["assertion_id"])
        for rec in assertions:
            prov = rec.get("provenance") or {}
            if prov.get("identifier_source") == "material" and prov.get("identifier") \
                    and norm_key(prov["identifier"]) not in index.flat_key:
                problems.append("断言 %s 的材料标识符复核失败（疑似编造）" % rec["id"])

    ok = not problems
    print(json.dumps({"ok": ok, "problems": problems}, ensure_ascii=False))
    sys.exit(0 if ok else 1)


# ---------------------------------------------------------------- gain

GAIN_RUN_KEYS = ("input_sha256", "permissions", "model", "budget_seconds")


def cmd_gain(args):
    baseline = read_json(args.baseline)
    skill = read_json(args.skill)

    def fail(msg):
        print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        sys.exit(1)

    for name, doc in (("baseline", baseline), ("skill", skill)):
        run = doc.get("run") or {}
        for key in GAIN_RUN_KEYS:
            if key not in run:
                fail("%s.run 缺公平性字段 %s" % (name, key))
    for key in GAIN_RUN_KEYS:
        if baseline["run"][key] != skill["run"][key]:
            fail("公平性硬门槛失败：两侧 %s 不一致（%r vs %r），不计算不公平提升"
                 % (key, baseline["run"][key], skill["run"][key]))

    def metrics(doc, name):
        total = doc.get("total_assertions")
        correct = doc.get("correct_assertions")
        unsupported = doc.get("unsupported_assertions")
        fixes = doc.get("manual_fixes")
        runtime = doc.get("runtime_seconds")
        for label, val in (("total_assertions", total), ("correct_assertions", correct),
                           ("unsupported_assertions", unsupported),
                           ("manual_fixes", fixes), ("runtime_seconds", runtime)):
            if not isinstance(val, (int, float)) or isinstance(val, bool):
                fail("%s.%s 缺失或非数值" % (name, label))
        if total < 1:
            fail("%s.total_assertions 非法：须 >=1" % name)
        if not (0 <= correct <= total):
            fail("%s.correct_assertions 非法：须 0<=correct<=total" % name)
        if not (0 <= unsupported <= total):
            fail("%s.unsupported_assertions 非法：须 0<=unsupported<=total" % name)
        if fixes < 0 or runtime <= 0:
            fail("%s.manual_fixes/runtime_seconds 非法" % name)
        return {"total_assertions": total, "correct_assertions": correct,
                "unsupported_assertions": unsupported, "manual_fixes": fixes,
                "runtime_seconds": runtime}

    b = metrics(baseline, "baseline")
    s = metrics(skill, "skill")
    delta = {
        "assertion_accuracy": s["correct_assertions"] / s["total_assertions"]
        - b["correct_assertions"] / b["total_assertions"],
        "unsupported_assertions": s["unsupported_assertions"] - b["unsupported_assertions"],
        "manual_fixes": s["manual_fixes"] - b["manual_fixes"],
        "runtime_seconds": s["runtime_seconds"] - b["runtime_seconds"],
    }
    out = {"status": "complete",
           "protocol": {"same_input": True, "same_permissions": True,
                        "same_model": True, "same_budget": True},
           "baseline_metrics": b, "skill_metrics": s, "delta": delta}
    write_json(args.out, out)
    print(json.dumps({"ok": True, "delta": delta}, ensure_ascii=False))


# ---------------------------------------------------------------- report

def cmd_report(args):
    out = args.out

    def fail(msg):
        print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        sys.exit(1)

    for name in ("result.json", "review.json", "evidence.json", "assertions.json", "changes.jsonl"):
        if not os.path.isfile(os.path.join(out, name)):
            fail("缺产物 %s；报告只从实际产物生成，不编造" % name)
    result = read_json(os.path.join(out, "result.json"))
    review = read_json(os.path.join(out, "review.json"))
    evidence = read_json(os.path.join(out, "evidence.json"))
    assertions = read_json(os.path.join(out, "assertions.json"))

    def section(types):
        return {"count": sum(1 for q in review if q["type"] in types),
                "items": [q for q in review if q["type"] in types]}

    sections = {
        "granularity": section({"OVERBROAD_ASSERTION"}),
        "evidence": section({"INSUFFICIENT_EVIDENCE", "EVIDENCE_NOT_VERBATIM",
                             "EVIDENCE_TOO_BROAD", "DIRECT_SUPPORT_MISSING",
                             "CONFLICTING_EVIDENCE", "FIGURE_NOT_FOUND"}),
        "relation": section({"RELATION_TYPE_ERROR"}),
        "subject": section({"SUBJECT_CONFUSION"}),
        "provenance": section({"MISSING_SOURCE", "FABRICATED_IDENTIFIER"}),
    }
    total_ev = len(evidence)
    verbatim = sum(1 for e in evidence if e.get("ok"))
    cited = sorted({e["location"]["paragraph"] for e in evidence
                    if e.get("ok") and e.get("location") and e["location"].get("paragraph")})
    sections["coverage"] = {
        "assertions_total": len(assertions),
        "assertions_with_verbatim_evidence": len({e["assertion_id"] for e in evidence if e.get("ok")}),
        "evidence_verbatim_rate": (verbatim / total_ev) if total_ev else None,
        "paragraphs_cited": cited,
        "source_paragraphs": result.get("summary", {}).get("source_paragraphs"),
    }
    report = {"case_id": result.get("case_id"), "status": result.get("status"),
              "pending_reviews": sum(1 for q in review if q.get("status") == "pending"),
              "sections": sections}
    write_json(os.path.join(out, "report.json"), report)

    lines = ["# 质量检查报告（题面五类点名问题 + 证据覆盖）", "",
             "- case_id: %s" % result.get("case_id"),
             "- status: %s" % result.get("status"),
             "- pending_reviews: %d" % report["pending_reviews"], ""]
    titles = {"granularity": "断言过宽", "evidence": "证据不足/不对齐",
              "relation": "关系类型错误", "subject": "主体混淆", "provenance": "来源缺失/编造"}
    for key in ("granularity", "evidence", "relation", "subject", "provenance"):
        lines.append("## %s（%d 条）" % (titles[key], sections[key]["count"]))
        for q in sections[key]["items"]:
            lines.append("- %s [%s/%s] 断言 %s：%s → %s"
                         % (q["id"], q["type"], q["rule_id"], q.get("assertion_id"),
                            q["signal"], q["action"]))
        if not sections[key]["items"]:
            lines.append("- 无")
        lines.append("")
    cov = sections["coverage"]
    lines.append("## 证据覆盖")
    lines.append("- 断言总数: %s；有逐字证据的断言: %s；引文逐字率: %s"
                 % (cov["assertions_total"], cov["assertions_with_verbatim_evidence"],
                    cov["evidence_verbatim_rate"]))
    lines.append("- 被引段落: %s（全文段落数 %s）" % (cov["paragraphs_cited"], cov["source_paragraphs"]))
    with open(os.path.join(out, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(json.dumps({"ok": True, "pending_reviews": report["pending_reviews"]},
                     ensure_ascii=False))


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", help="断言拆解/证据绑定/来源追溯全量机检")
    p.add_argument("--assertions", required=True)
    p.add_argument("--source")
    p.add_argument("--vocab")
    p.add_argument("--rules")
    p.add_argument("--case")
    p.add_argument("--case-id")
    p.add_argument("--gain")
    p.add_argument("--encoding", default="utf-8-sig")
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("audit", help="闭环审计：产物一致性/引文复核/来源哈希")
    p.add_argument("--out", required=True)
    p.add_argument("--source")
    p.add_argument("--encoding", default="utf-8-sig")
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("gain", help="同输入同权限的公平增益计算")
    p.add_argument("--baseline", required=True)
    p.add_argument("--skill", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_gain)

    p = sub.add_parser("report", help="从实际产物生成五类质量报告")
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_report)

    args = parser.parse_args()
    try:
        args.func(args)
    except CheckError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    except FileNotFoundError as e:
        print("材料缺失/权限不足: %s" % e, file=sys.stderr)
        sys.exit(1)
    except json.JSONDecodeError as e:
        print("JSON 解析失败: %s" % e, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
