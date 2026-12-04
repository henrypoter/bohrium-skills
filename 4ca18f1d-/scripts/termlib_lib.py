#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""termlib_lib.py：术语库 Skill 共享基础库（纯标准库，无第三方依赖）。

提供：文本归一化（破折号/全角空格/连续空白）、段落定位单元切分（P01…）、
引文逐字回原文核对原语（locate_quote）、数值抽取、sha256 指纹、JSON IO、
材料目录索引（stem -> 路径）。所有工具的判定项都带 rule 名，供 bench 断言。
"""
import hashlib
import json
import os
import re

DASH_MAP = {"–": "-", "—": "-", "−": "-", "‐": "-", "‑": "-"}

# 可用性状态（题面点名）：未提供/已有但未读取/访问失败/概念确实不对应
AVAILABILITY = ["provided", "missing", "unread", "access_failed", "concept_mismatch"]
# 收录状态：collected 表示整理者收录（评审状态单独记录）；merged 表示归并
TERM_STATUS = ["collected", "merged"]
# 来源区分：已有 / 补证 / 新增
ORIGIN = ["existing", "supplemented", "new"]
# 待补证原因
PENDING_REASON = ["missing", "unread", "access_failed", "concept_mismatch",
                  "disputed", "insufficient_evidence"]
# 变更类型
CHANGE_TYPE = ["update", "merge", "supplement", "add", "delete"]
# 运行状态
RUN_STATUS = ["complete", "partial", "blocked", "invalid_run"]

ID_RE = {"term": re.compile(r"^T\d{3,}$"), "pending": re.compile(r"^P\d{3,}$"),
         "evidence": re.compile(r"^E\d{3,}$")}
NUM_RE = re.compile(r"\d+(?:\.\d+)?")
PARA_RE = re.compile(r"^\s*(P\d{2,})\b\s*[:：]?\s*(.*)$")


def norm(text):
    """归一化：统一破折号、全角/不换行空格、压缩连续空白。逐字核对在归一化后进行。"""
    if text is None:
        return ""
    t = str(text)
    for k, v in DASH_MAP.items():
        t = t.replace(k, v)
    t = t.replace("　", " ").replace(" ", " ")
    return re.sub(r"\s+", " ", t).strip()


def key_norm(s):
    return norm(s).lower()


def read_text(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path, obj):
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def emit(obj, fails):
    """统一输出协议：stdout 打印 JSON，有 fail 时 exit 1。"""
    out = dict(obj)
    out["ok"] = not fails
    out["fails"] = fails
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if not fails else 1


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def paragraphs(text):
    """把材料文本切成定位单元：以 'P01 ' 前缀开头的段落 -> {P01: text}；
    段落后的续行并入该段；首个定位单元之前的标题行忽略。"""
    paras = {}
    cur = None
    for raw in text.splitlines():
        m = PARA_RE.match(raw)
        if m:
            cur = m.group(1)
            paras[cur] = m.group(2).strip()
        elif cur is not None and raw.strip():
            paras[cur] = (paras[cur] + " " + raw.strip()).strip()
    return paras


def locate_quote(material_text, locator, quote):
    """核对引文逐字回原文并落在声明的定位单元内。
    返回 (rule_or_None, msg)。locator 为 'FULL' 或 None 时在全文中核对。"""
    q = norm(quote)
    if not q:
        return "quote_not_verbatim", "空引文"
    paras = paragraphs(material_text)
    if locator and locator != "FULL":
        if locator not in paras:
            return "locator_not_found", "定位单元 %s 在材料中不存在" % locator
        if q in norm(paras[locator]):
            return None, ""
        if q in norm(material_text):
            return "locator_mismatch", "引文在材料中但不在定位单元 %s" % locator
        return "quote_not_verbatim", "引文未逐字出现在来源材料中"
    if q in norm(material_text):
        return None, ""
    return "quote_not_verbatim", "引文未逐字出现在来源材料中"


def numbers(text):
    """抽取全部数值 token（含小数），用于『定义/边界中的数值必须能在证据引文中找到』。"""
    return set(NUM_RE.findall(norm(text)))


def index_materials(root):
    """递归索引目录下文本材料：stem -> 绝对路径（.md/.txt/.json）。"""
    idx = {}
    for base, _dirs, files in os.walk(root):
        for name in sorted(files):
            stem, ext = os.path.splitext(name)
            if ext.lower() in (".md", ".txt", ".json"):
                idx.setdefault(stem, os.path.join(base, name))
    return idx


def fail(rule, msg, **kw):
    d = {"rule": rule, "msg": msg}
    d.update(kw)
    return d
