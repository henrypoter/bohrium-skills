#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""factkit.py — acad-review R1 引用与事实核验内核（纯 Python 3 标准库）。

四个命令，签名固定 (env, ns)，就地填 env，绝不 finalize/exit：

  verify     引用主张核验：① 来源文件存在性（SOURCE_MISSING）
             ② cited_quote 逐字回查、空白归一（GHOST_QUOTE）
             ③ 词面重叠支持度四态判定（full_support/partial_support/
             unsupported/undeterminable，Jaccard on 关键词命中的来源句）
             ④ 因果 vs 相关词表语义一致性（OVERCLAIM）
             ⑤ claim 数值 vs 来源数值（NUMBER_MISMATCH）
  locate     双侧定位串生成与回查："MS:P3-L12 -> SRC:S1-P2-L8"；
             行号越界 LOCATOR_INVALID；只给章节名 LOCATOR_TOO_COARSE
  provenance 出版登记核验：登记（SOURCE_UNREGISTERED）/ 撤稿
             （SOURCE_RETRACTED，必拦）/ 更正（unchecked）/ 预印本版本风险 /
             DOI 格式（DOI_INVALID，^10.\\d+/ 前缀）
  align      预印本 vs 正式版差异：同一 work 两版 version 不同且提供两版文本
             路径时比对 cited_quote 存在性（VERSION_MISMATCH）；只引预印本而
             正式版已出（STALE_PREPRINT，unchecked 提示更新引用）

复用来源（已验证参考实现，85/85 bench）：
  bohrium/competition-p5/dec-review-q1/submission/scripts/review_tool.py
    - _norm/_canonical：NFKC + 空白归一（引文逐字回查）
    - _claims：载荷解包（{"claims": [...]} 或裸数组）
    - _semantic_conflicts：因果/相关/因果设计词表（OVERCLAIM 判定）
    - _number_tokens：数值抽取（NUMBER_MISMATCH）
    - _source_texts：逐来源容错读取思路（单来源坏不拖垮整批）

铁律：仅标准库；坏 JSON/缺文件 → FigkitError（exit 2）或 mark_unchecked；
每条判定带 locator；env['next_actions'] 写人工接管步骤。
"""
import json
import math
import os
import re
import unicodedata

try:  # 包内引用（revkit 引擎）
    from .envelope import (FigkitError, add_violation, mark_unchecked,
                           fail_command, read_json, bind_artifact,
                           sha256_file)
except ImportError:  # 允许脱离包上下文单独加载
    from envelope import (FigkitError, add_violation, mark_unchecked,
                          fail_command, read_json, bind_artifact,
                          sha256_file)

__all__ = ["cmd_verify", "cmd_locate", "cmd_provenance", "cmd_align"]

MODULE_VERSION = "1.0.0"

# 支持度阈值：Jaccard(claim 关键词集, 最佳命中来源句)
FULL_SUPPORT_MIN = 0.40
PARTIAL_SUPPORT_MIN = 0.15

# ---- 语义词表（复用 review_tool._semantic_conflicts）----
CAUSAL_WORDS = ["causes", "caused by", "leads to", "prove", "导致", "因果", "证明"]
ASSOC_WORDS = ["associated", "correlated", "association", "相关", "关联"]
CAUSAL_DESIGN_WORDS = ["randomized", "randomised", "causal", "随机",
                       "工具变量", "自然实验"]

# 关键词停用：英文小词 + CJK 虚字（双字 gram 两字皆虚才停用）
STOPWORDS_EN = {
    "a", "an", "the", "of", "in", "on", "at", "to", "and", "or", "is", "are",
    "was", "were", "be", "been", "by", "for", "with", "as", "that", "this",
    "it", "its", "we", "our", "their", "than", "then", "thus", "also", "not",
    "no", "et", "al", "via", "from", "into", "between", "among", "can", "may",
}
CJK_FUNC_CHARS = set("的了是在和有与及或等中上对为于之其这那们也就都而但因所着")

# 定位串：MS:P3-L12 -> SRC:S1-P2-L8
_LOCATOR_RE = re.compile(
    r"^\s*MS:P(?P<mp>\d+)-L(?P<ml>\d+)\s*->\s*"
    r"SRC:(?P<sid>[A-Za-z0-9_.\-]+)-P(?P<sp>\d+)-L(?P<sl>\d+)\s*$")
_DOI_RE = re.compile(r"^10\.\d+/\S+$")

VERDICTS = ["full_support", "partial_support", "unsupported", "undeterminable"]


# ================================================================ 基础工具

def _norm(s):
    """NFKC 归一后删除所有空白（引文逐字回查的空白归一口径，复用 review_tool）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(s or "")))


def _canonical(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(s or ""))).strip()


def _has_any(text, phrases):
    lowered = unicodedata.normalize("NFKC", str(text or "")).lower()
    return any(p.lower() in lowered for p in phrases)


def _number_tokens(text):
    return re.findall(r"\d+(?:\.\d+)?", unicodedata.normalize("NFKC", str(text or "")))


def _number_values(text):
    values = set()
    for tok in _number_tokens(text):
        try:
            v = float(tok)
        except ValueError:
            continue
        if math.isfinite(v):
            values.add(v)
    return values


def _tokens(text):
    """词面 token 集：英文词/数字 + CJK 双字 gram（纯标准库的近似分词）。"""
    s = unicodedata.normalize("NFKC", str(text or "")).lower()
    toks = set(re.findall(r"[a-z0-9]+", s))
    for run in re.findall(r"[一-鿿]+", s):
        if len(run) == 1:
            toks.add(run)
        else:
            for i in range(len(run) - 1):
                toks.add(run[i:i + 2])
    return toks


def _is_stop(tok):
    if tok in STOPWORDS_EN:
        return True
    if all(c in CJK_FUNC_CHARS for c in tok):
        return True
    return False


def _keywords(text):
    return {t for t in _tokens(text) if not _is_stop(t)}


def _sentences(text):
    """切句：中文句读/换行必切；英文句点仅在非小数点后切。"""
    parts = re.split(r"(?<!\d)[.!?]+|[。！？!?；;\r\n]+",
                     unicodedata.normalize("NFKC", str(text or "")))
    return [p.strip() for p in parts if p and p.strip()]


def _read_text(path, required=True):
    """读 UTF-8 文本；required 时失败即 FigkitError，否则返回 None。"""
    if not path or not os.path.exists(path):
        if required:
            fail_command("INPUT_NOT_FOUND", "%s does not exist" % path,
                         {"path": path})
        return None
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        if required:
            fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (path, exc),
                         {"path": path})
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        if required:
            fail_command("ENCODING_UNKNOWN", "%s is not valid UTF-8" % path,
                         {"path": path})
        return None


def _load_claims(env, ns):
    """解包 claims JSON（{"claims": [...]} 或裸数组），坏输入 → FigkitError。"""
    path = getattr(ns, "claims", None)
    if not path:
        paths = getattr(ns, "paths", None) or []
        path = paths[0] if paths else None
    if not path:
        fail_command("USAGE_ERROR", "%s requires --claims <claims.json>"
                     % env.get("command", "this command"))
    payload = read_json(path)  # 缺文件/坏 JSON → FigkitError（exit 2）
    claims = payload.get("claims", payload) if isinstance(payload, dict) else payload
    if not isinstance(claims, list):
        fail_command("CLAIMS_INVALID", "claims 必须为数组或含 claims 数组的对象",
                     {"path": path})
    for i, c in enumerate(claims):
        if not isinstance(c, dict):
            fail_command("CLAIMS_INVALID", "claims[%d] 必须为对象" % i,
                         {"path": path})
    env["sha256"][os.path.abspath(path)] = sha256_file(path)
    return claims, path


def _resolve_source_file(sources_dir, sid):
    """cited_source 解析为 sources 目录下的文件；尝试原名与 .txt 后缀。"""
    if not sid or not sources_dir:
        return None
    for cand in (sid, sid + ".txt"):
        full = os.path.join(sources_dir, cand)
        if os.path.isfile(full):
            return full
    return None


def _read_source(sources_dir, sid):
    """逐来源容错读取：返回 (path, text, err_kind)；err_kind ∈ None/missing/unreadable。"""
    full = _resolve_source_file(sources_dir, sid)
    if full is None:
        return None, None, "missing"
    try:
        with open(full, "rb") as fh:
            raw = fh.read()
        return full, raw.decode("utf-8"), None
    except (OSError, UnicodeDecodeError):
        return full, None, "unreadable"


def _locate_in_text(text, needle):
    """在文本中定位 needle（空白归一后子串），返回 (page, line)，页按 \\f 切分。

    先逐行查，再尝试跨行窗口（至多 3 行拼接）；needle 尾部句读可能被稿件中的
    引文标记（如 [1]）隔断，剥掉尾部句读后再试。找不到返回 (None, None)。
    """
    q = _norm(needle)
    if not q or text is None:
        return None, None
    needles = [q]
    stripped = q.rstrip("。！？!?；;，,.、")
    if stripped and stripped != q:
        needles.append(stripped)
    for page_no, page in enumerate(str(text).split("\f"), 1):
        lines = page.splitlines()
        normed = [_norm(ln) for ln in lines]
        for qq in needles:
            for i, nl in enumerate(normed):
                if qq in nl:
                    return page_no, i + 1
            for width in (2, 3):
                for i in range(0, max(0, len(normed) - width + 1)):
                    if qq in "".join(normed[i:i + width]):
                        return page_no, i + 1
    return None, None


def _support_score(claim_text, source_text):
    """Jaccard 词面重叠：提取来源中含 claim 关键词的句子，取最佳得分。

    返回 (score, matched_sentences)；无法判定（空关键词/空来源）返回 (None, [])。
    """
    claim_kw = _keywords(claim_text)
    if not claim_kw or not (source_text or "").strip():
        return None, []
    matched = []
    for sent in _sentences(source_text):
        stoks = _keywords(sent)
        if stoks and claim_kw & stoks:
            matched.append(sent)
    if not matched:
        return 0.0, []
    best = 0.0
    union = set()
    for sent in matched:
        stoks = _keywords(sent)
        union |= stoks
        uni = len(claim_kw | stoks)
        if uni:
            best = max(best, len(claim_kw & stoks) / uni)
    uni = len(claim_kw | union)
    if uni:
        best = max(best, len(claim_kw & union) / uni)
    return best, matched


def _verdict_of(score):
    if score is None:
        return "undeterminable"
    if score >= FULL_SUPPORT_MIN:
        return "full_support"
    if score >= PARTIAL_SUPPORT_MIN:
        return "partial_support"
    return "unsupported"


def _write_report(env, ns, report):
    """report 写 ns.out（bind_artifact 留哈希）；无 --out 时结果并入 metrics。"""
    out = getattr(ns, "out", None)
    if not out:
        env["metrics"]["results"] = report["results"]
        return
    try:
        parent = os.path.dirname(os.path.abspath(out))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write report %s: %s" % (out, exc),
                     {"path": out})
    bind_artifact(env, out)
    env["metrics"]["report_path"] = os.path.abspath(out)


def _registry_load(ns):
    path = getattr(ns, "registry", None)
    if not path:
        fail_command("USAGE_ERROR", "%s requires --registry <registry.json>"
                     % (getattr(ns, "_figkit_key", None) or "provenance"))
    reg = read_json(path)
    if isinstance(reg, dict) and "sources" in reg:
        reg = reg["sources"]
    if not isinstance(reg, dict):
        fail_command("REGISTRY_INVALID", "registry 必须是以 source_id 为键的对象",
                     {"path": path})
    return reg, path


def _cited_sources_in_order(claims):
    seen, order = set(), []
    for i, c in enumerate(claims):
        sid = str(c.get("cited_source") or c.get("source_id") or "").strip()
        if sid and sid not in seen:
            seen.add(sid)
            order.append(sid)
    return order


# ================================================================ verify

def cmd_verify(env, ns):
    """引用主张四态核验 + 逐字回查 + 语义一致性 + 数值一致性。"""
    claims, _ = _load_claims(env, ns)
    sources_dir = getattr(ns, "sources", None)
    if not sources_dir or not os.path.isdir(sources_dir):
        fail_command("INPUT_NOT_FOUND",
                     "verify requires --sources <existing directory>",
                     {"sources": sources_dir})
    ms_text, ms_path = None, getattr(ns, "manuscript", None)
    if ms_path:
        ms_text = _read_text(ms_path, required=False)
        if ms_text is None:
            mark_unchecked(env, "manuscript",
                           "%s 不可读，仅做来源侧核验" % ms_path)
        else:
            env["sha256"][os.path.abspath(ms_path)] = sha256_file(ms_path)
    else:
        mark_unchecked(env, "manuscript",
                       "--manuscript 未提供，无法给出 MS 侧 locator")

    results, verdict_counts = [], {v: 0 for v in VERDICTS}
    codes_seen = set()
    for i, claim in enumerate(claims):
        cid = str(claim.get("id") or "claims[%d]" % i)
        sid = str(claim.get("cited_source") or "").strip()
        claim_text = str(claim.get("claim_text") or "")
        cited_quote = claim.get("cited_quote")
        issues = []
        res = {"id": cid, "cited_source": sid, "issues": issues}
        mp, ml = _locate_in_text(ms_text, claim_text) if ms_text else (None, None)
        if mp:
            res["ms_locator"] = "MS:P%d-L%d" % (mp, ml)
            res["locator"] = res["ms_locator"]

        # ① 来源存在性
        src_path, src_text, err = _read_source(sources_dir, sid)
        if err == "missing":
            add_violation(env, "SOURCE_MISSING", target=sid or cid,
                          expected="file under %s" % sources_dir,
                          actual="missing",
                          locator=res.get("ms_locator", ""), claim_id=cid)
            issues.append("SOURCE_MISSING")
            codes_seen.add("SOURCE_MISSING")
        elif err == "unreadable":
            mark_unchecked(env, cid, "来源文件 %s 不可读/非 UTF-8，无法核验" % src_path)
            issues.append("SOURCE_UNREADABLE")
        else:
            res["source_file"] = src_path
            env["sha256"][os.path.abspath(src_path)] = sha256_file(src_path)

            # ② 逐字引文回查（空白归一）
            if cited_quote:
                qp, ql = _locate_in_text(src_text, cited_quote)
                if qp is None:
                    add_violation(env, "GHOST_QUOTE", target=cid,
                                  expected="cited_quote 逐字存在于 %s" % src_path,
                                  actual=str(cited_quote)[:80],
                                  locator=res.get("ms_locator", ""),
                                  claim_id=cid)
                    issues.append("GHOST_QUOTE")
                    codes_seen.add("GHOST_QUOTE")
                else:
                    res["quote_locator"] = "SRC:%s-P%d-L%d" % (sid, qp, ql)

            # ③ 支持度四态判定（词面重叠）
            score, matched = _support_score(claim_text, src_text)
            verdict = _verdict_of(score)
            res["score"] = round(score, 4) if score is not None else None
            res["verdict"] = verdict
            if matched:
                res["evidence"] = matched[0][:160]
            if verdict == "undeterminable":
                mark_unchecked(env, cid,
                               "claim 或来源为空，支持度无法判定，须人工通读来源")
            relevant = "。".join(matched) if matched else ""

            # ④ 语义一致性：因果词表 vs 相关词表（不凭字符串相等）
            if matched and _has_any(claim_text, CAUSAL_WORDS) \
                    and _has_any(relevant, ASSOC_WORDS) \
                    and not _has_any(relevant, CAUSAL_WORDS) \
                    and not _has_any(relevant, CAUSAL_DESIGN_WORDS):
                add_violation(env, "OVERCLAIM", target=cid,
                              expected="引文结论不超出原文（相关≠因果）",
                              actual="claim 含因果措辞，来源仅述相关",
                              locator=res.get("ms_locator", ""),
                              claim_id=cid, evidence=matched[0][:160])
                issues.append("OVERCLAIM")
                codes_seen.add("OVERCLAIM")

            # ⑤ 数值一致性
            if matched:
                c_nums = _number_values(claim_text)
                s_nums = _number_values(relevant)
                bad = sorted(v for v in c_nums
                             if not any(abs(v - s) < 1e-9 for s in s_nums))
                if bad:
                    add_violation(env, "NUMBER_MISMATCH", target=cid,
                                  expected="claim 数值出现在来源相关段落: %s"
                                  % sorted(s_nums),
                                  actual=bad,
                                  locator=res.get("ms_locator", ""),
                                  claim_id=cid)
                    issues.append("NUMBER_MISMATCH")
                    codes_seen.add("NUMBER_MISMATCH")

        if "verdict" not in res:
            res["verdict"] = "undeterminable"
        verdict_counts[res["verdict"]] += 1
        results.append(res)

    env["metrics"].update({"claims_total": len(claims),
                           "verdicts": verdict_counts,
                           "thresholds": {"full": FULL_SUPPORT_MIN,
                                          "partial": PARTIAL_SUPPORT_MIN}})
    env["summary"] = ("verify: %d claims, " % len(claims) + "/".join(
        "%s=%d" % (v, verdict_counts[v]) for v in VERDICTS)
        + ", %d violation(s)" % len(env["violations"]))
    if "SOURCE_MISSING" in codes_seen:
        env["next_actions"].append(
            "SOURCE_MISSING：把缺失来源文件放入 sources 目录（或修正 cited_source）后重跑 verify")
    if "GHOST_QUOTE" in codes_seen:
        env["next_actions"].append(
            "GHOST_QUOTE：人工回查来源原文，引文改为逐字句或去掉引号改为转述")
    if "OVERCLAIM" in codes_seen:
        env["next_actions"].append(
            "OVERCLAIM：将因果措辞降级为相关性表述，或补充因果设计证据后人工复核")
    if "NUMBER_MISMATCH" in codes_seen:
        env["next_actions"].append(
            "NUMBER_MISMATCH：人工核对 claim 数值与来源相关段落，更正稿件或引文")
    if verdict_counts["unsupported"] or verdict_counts["partial_support"]:
        env["next_actions"].append(
            "partial/unsupported：词面重叠为保守近似，须人工通读来源确认支持强度")
    if verdict_counts["undeterminable"]:
        env["next_actions"].append(
            "undeterminable：来源缺失/不可读/为空的主张须人工补证，不得默认通过")
    env["next_actions"].append(
        "词面重叠判定不是语义蕴含证明；所有 full_support 结论抽样人工复核")
    _write_report(env, ns, {"tool": "revkit", "command": "verify",
                            "module_version": MODULE_VERSION,
                            "verdicts": verdict_counts, "results": results})


# ================================================================ locate

def _check_ms_anchor(env, cid, pages, mp, ml, locator_str):
    """MS 侧页/行范围校验；越界 → LOCATOR_INVALID。返回 True=有效。"""
    if not (1 <= mp <= len(pages)):
        add_violation(env, "LOCATOR_INVALID", target=cid,
                      expected="1 <= page <= %d" % len(pages),
                      actual="P%d" % mp, locator=locator_str, claim_id=cid,
                      side="manuscript")
        return False
    n_lines = len(pages[mp - 1].splitlines())
    if not (1 <= ml <= max(1, n_lines)):
        add_violation(env, "LOCATOR_INVALID", target=cid,
                      expected="1 <= line <= %d" % n_lines,
                      actual="L%d" % ml, locator=locator_str, claim_id=cid,
                      side="manuscript")
        return False
    return True


def _check_src_anchor(env, cid, sources_dir, sid, sp, sl, locator_str):
    """SRC 侧来源存在性与页/行范围校验。返回 True=有效。"""
    src_path, src_text, err = _read_source(sources_dir, sid)
    if err == "missing":
        add_violation(env, "SOURCE_MISSING", target=sid,
                      expected="file under %s" % sources_dir, actual="missing",
                      locator=locator_str, claim_id=cid)
        return False
    if err == "unreadable":
        mark_unchecked(env, cid, "来源文件 %s 不可读，无法验证 SRC 定位" % src_path)
        return False
    pages = src_text.split("\f")
    if not (1 <= sp <= len(pages)):
        add_violation(env, "LOCATOR_INVALID", target=cid,
                      expected="1 <= page <= %d" % len(pages),
                      actual="P%d" % sp, locator=locator_str, claim_id=cid,
                      side="source", source_id=sid)
        return False
    n_lines = len(pages[sp - 1].splitlines())
    if not (1 <= sl <= max(1, n_lines)):
        add_violation(env, "LOCATOR_INVALID", target=cid,
                      expected="1 <= line <= %d" % n_lines,
                      actual="L%d" % sl, locator=locator_str, claim_id=cid,
                      side="source", source_id=sid)
        return False
    return True


def cmd_locate(env, ns):
    """生成并回查 "MS:P<n>-L<n> -> SRC:<sid>-P<n>-L<n>" 定位串。

    claim 自带 locator 字段时做严格格式与存在性校验；未带则由工具双侧搜索生成。
    """
    claims, _ = _load_claims(env, ns)
    sources_dir = getattr(ns, "sources", None)
    if not sources_dir or not os.path.isdir(sources_dir):
        fail_command("INPUT_NOT_FOUND",
                     "locate requires --sources <existing directory>",
                     {"sources": sources_dir})
    ms_path = getattr(ns, "manuscript", None)
    ms_text = _read_text(ms_path, required=True)
    env["sha256"][os.path.abspath(ms_path)] = sha256_file(ms_path)
    pages = ms_text.split("\f")

    results = []
    n_generated = n_validated = 0
    for i, claim in enumerate(claims):
        cid = str(claim.get("id") or "claims[%d]" % i)
        sid = str(claim.get("cited_source") or "").strip()
        claim_text = str(claim.get("claim_text") or "")
        cited_quote = claim.get("cited_quote")
        supplied = claim.get("locator")
        res = {"id": cid, "cited_source": sid, "issues": []}

        if supplied:
            # 校验人工提供的定位串
            res["locator"] = str(supplied)
            res["generated"] = False
            m = _LOCATOR_RE.match(str(supplied))
            if not m:
                # 只给章节名/不给行页 → 精度不足
                add_violation(env, "LOCATOR_TOO_COARSE", target=cid,
                              expected="MS:P<p>-L<l> -> SRC:<sid>-P<p>-L<l>",
                              actual=str(supplied)[:120],
                              locator=str(supplied)[:120], claim_id=cid)
                res["issues"].append("LOCATOR_TOO_COARSE")
                res["valid"] = False
            else:
                mp, ml = int(m.group("mp")), int(m.group("ml"))
                sp, sl = int(m.group("sp")), int(m.group("sl"))
                lsid = m.group("sid")
                ok_ms = _check_ms_anchor(env, cid, pages, mp, ml, str(supplied))
                ok_src = _check_src_anchor(env, cid, sources_dir, lsid, sp, sl,
                                           str(supplied))
                res["valid"] = ok_ms and ok_src
                if ok_ms and ok_src:
                    n_validated += 1
                else:
                    for code in ("LOCATOR_INVALID", "SOURCE_MISSING"):
                        if any(v["code"] == code and v.get("claim_id") == cid
                               for v in env["violations"]):
                            res["issues"].append(code)
        else:
            # 生成定位串：MS 侧定位 claim_text，SRC 侧定位 cited_quote/最佳命中句
            mp, ml = _locate_in_text(ms_text, claim_text)
            if mp is None:
                mark_unchecked(env, cid,
                               "claim_text 未在 manuscript 中定位到，须人工指出处")
                res["issues"].append("MS_NOT_FOUND")
                res["valid"] = False
                results.append(res)
                continue
            src_path, src_text, err = _read_source(sources_dir, sid)
            if err == "missing":
                add_violation(env, "SOURCE_MISSING", target=sid,
                              expected="file under %s" % sources_dir,
                              actual="missing",
                              locator="MS:P%d-L%d" % (mp, ml), claim_id=cid)
                res["issues"].append("SOURCE_MISSING")
                res["valid"] = False
                results.append(res)
                continue
            if err == "unreadable":
                mark_unchecked(env, cid, "来源文件 %s 不可读" % src_path)
                res["issues"].append("SOURCE_UNREADABLE")
                res["valid"] = False
                results.append(res)
                continue
            sp, sl = (None, None)
            if cited_quote:
                sp, sl = _locate_in_text(src_text, cited_quote)
            if sp is None:
                _, matched = _support_score(claim_text, src_text)
                if matched:
                    sp, sl = _locate_in_text(src_text, matched[0])
            if sp is None:
                mark_unchecked(env, cid,
                               "来源 %s 中未定位到证据句，须人工指证" % sid)
                res["issues"].append("SRC_NOT_FOUND")
                res["valid"] = False
                results.append(res)
                continue
            res["locator"] = "MS:P%d-L%d -> SRC:%s-P%d-L%d" % (mp, ml, sid, sp, sl)
            res["generated"] = True
            res["valid"] = True
            n_generated += 1
        results.append(res)

    env["metrics"].update({"claims_total": len(claims),
                           "generated": n_generated,
                           "validated": n_validated,
                           "invalid": sum(1 for r in results if not r.get("valid"))})
    env["summary"] = ("locate: %d claims, %d generated, %d validated, %d violation(s)"
                      % (len(claims), n_generated, n_validated,
                         len(env["violations"])))
    codes = {v["code"] for v in env["violations"]}
    if "LOCATOR_INVALID" in codes:
        env["next_actions"].append(
            "LOCATOR_INVALID：人工核对页/行号是否越界，修正为真实存在的行后重跑 locate")
    if "LOCATOR_TOO_COARSE" in codes:
        env["next_actions"].append(
            "LOCATOR_TOO_COARSE：只给章节名不可回查，补页码+行号后重跑 locate")
    if "SOURCE_MISSING" in codes:
        env["next_actions"].append(
            "SOURCE_MISSING：补齐 sources 目录下缺失来源文件后重跑 locate")
    if any("NOT_FOUND" in i for r in results for i in r["issues"]):
        env["next_actions"].append(
            "存在无法自动定位的主张：人工给出页/行坐标，禁止整段引用充当定位")
    _write_report(env, ns, {"tool": "revkit", "command": "locate",
                            "module_version": MODULE_VERSION,
                            "locator_format": "MS:P<p>-L<l> -> SRC:<sid>-P<p>-L<l>",
                            "results": results})


# ================================================================ provenance

def cmd_provenance(env, ns):
    """出版登记核验：登记/撤稿/更正/预印本/DOI 格式。"""
    claims, _ = _load_claims(env, ns)
    registry, reg_path = _registry_load(ns)
    env["sha256"][os.path.abspath(reg_path)] = sha256_file(reg_path)

    results, blocking = [], []
    for sid in _cited_sources_in_order(claims):
        rec = registry.get(sid)
        res = {"source_id": sid, "flags": []}
        if not isinstance(rec, dict):
            add_violation(env, "SOURCE_UNREGISTERED", target=sid,
                          expected="registry 中有登记", actual="missing",
                          locator="registry:%s" % sid)
            res["flags"].append("SOURCE_UNREGISTERED")
            blocking.append(sid)
            results.append(res)
            continue
        res.update({"tier": rec.get("tier"), "status": rec.get("status"),
                    "version": rec.get("version"), "doi": rec.get("doi")})
        status = str(rec.get("status") or "")
        tier = str(rec.get("tier") or "")
        if status == "retracted":
            add_violation(env, "SOURCE_RETRACTED", target=sid,
                          expected="status != retracted", actual="retracted",
                          locator="registry:%s" % sid,
                          doi=rec.get("doi"))
            res["flags"].append("SOURCE_RETRACTED")
            blocking.append(sid)
        if status == "corrected":
            mark_unchecked(env, sid,
                           "来源已发布更正(corrected)，须人工核对更正内容是否影响引文")
            res["flags"].append("CORRECTED_UNCHECKED")
        if tier == "preprint" or status == "preprint":
            mark_unchecked(env, sid,
                           "预印本(tier=preprint, version=%s)，存在版本风险；"
                           "须确认是否已有正式版并评估更新引用" % rec.get("version"))
            res["flags"].append("PREPRINT_FLAGGED")
        doi = str(rec.get("doi") or "").strip()
        if doi and not _DOI_RE.match(doi):
            add_violation(env, "DOI_INVALID", target=sid,
                          expected="DOI 匹配 ^10.\\d+/ 前缀", actual=doi,
                          locator="registry:%s" % sid)
            res["flags"].append("DOI_INVALID")
            blocking.append(sid)
        results.append(res)

    env["metrics"].update({"sources_checked": len(results),
                           "blocking": len(blocking),
                           "preprint_flagged": sum(
                               1 for r in results if "PREPRINT_FLAGGED" in r["flags"])})
    env["summary"] = ("provenance: %d cited source(s), %d blocking, %d unchecked"
                      % (len(results), len(blocking), len(env["unchecked"])))
    codes = {v["code"] for v in env["violations"]}
    if "SOURCE_RETRACTED" in codes:
        env["next_actions"].append(
            "SOURCE_RETRACTED（必拦）：撤稿来源不得作为证据，人工替换来源或删除相关主张后重跑")
    if "SOURCE_UNREGISTERED" in codes:
        env["next_actions"].append(
            "SOURCE_UNREGISTERED：人工补登记（tier/status/version/doi）后重跑 provenance")
    if "DOI_INVALID" in codes:
        env["next_actions"].append(
            "DOI_INVALID：人工核对 DOI 拼写（须以 10.<registrant>/ 开头）后重跑")
    if any("PREPRINT_FLAGGED" in r["flags"] for r in results):
        env["next_actions"].append(
            "预印本标记：人工确认正式版是否已出；已出则更新引用与版本号（见 align）")
    if any("CORRECTED_UNCHECKED" in r["flags"] for r in results):
        env["next_actions"].append(
            "corrected 来源：人工比对更正前后文本，确认引文仍成立")
    env["next_actions"].append(
        "registry 是离线快照；输出仅声称快照状态，不冒充实时数据库核验")
    _write_report(env, ns, {"tool": "revkit", "command": "provenance",
                            "module_version": MODULE_VERSION,
                            "blocking_sources": blocking, "results": results})


# ================================================================ align

def _work_key(sid, rec):
    """同一 work 的分组键：显式 work 字段优先，其次 doi，最后 source_id 自身。"""
    if rec.get("work"):
        return "work:" + str(rec["work"])
    if rec.get("doi"):
        return "doi:" + str(rec["doi"]).lower()
    return "sid:" + sid


def _registry_text(rec, reg_dir):
    """registry 条目提供的版本文本（text_path/path，相对 registry 所在目录）。"""
    rel = rec.get("text_path") or rec.get("path")
    if not rel:
        return None, None
    full = rel if os.path.isabs(rel) else os.path.join(reg_dir, rel)
    text = _read_text(full, required=False)
    return full, text


def cmd_align(env, ns):
    """预印本 vs 正式版差异核验：VERSION_MISMATCH / STALE_PREPRINT。"""
    claims, _ = _load_claims(env, ns)
    registry, reg_path = _registry_load(ns)
    env["sha256"][os.path.abspath(reg_path)] = sha256_file(reg_path)
    reg_dir = os.path.dirname(os.path.abspath(reg_path))

    groups = {}
    for sid, rec in registry.items():
        if isinstance(rec, dict):
            groups.setdefault(_work_key(sid, rec), {})[sid] = rec

    results = []
    n_mismatch = n_stale = 0
    for i, claim in enumerate(claims):
        cid = str(claim.get("id") or "claims[%d]" % i)
        sid = str(claim.get("cited_source") or "").strip()
        cited_quote = claim.get("cited_quote")
        rec = registry.get(sid)
        res = {"id": cid, "cited_source": sid, "issues": []}
        if not isinstance(rec, dict):
            mark_unchecked(env, cid, "cited_source %s 未登记，align 跳过"
                           "（登记核验见 provenance）" % sid)
            res["issues"].append("SKIPPED_UNREGISTERED")
            results.append(res)
            continue
        group = groups.get(_work_key(sid, rec), {sid: rec})
        published = {s: r for s, r in group.items()
                     if str(r.get("status") or "") == "published"}
        cited_is_preprint = (str(rec.get("tier") or "") == "preprint"
                             or str(rec.get("status") or "") == "preprint")
        res["work"] = _work_key(sid, rec)
        res["cited_version"] = rec.get("version")

        # ③ 只引预印本而正式版已出 → STALE_PREPRINT（unchecked 提示更新引用）
        if cited_is_preprint and published:
            n_stale += 1
            pub_desc = ", ".join("%s(version=%s)" % (s, r.get("version"))
                                 for s, r in sorted(published.items()))
            mark_unchecked(env, cid,
                           "STALE_PREPRINT: 只引预印本 %s(version=%s)，正式版已出: %s；"
                           "须人工更新引用为正式版并复核引文"
                           % (sid, rec.get("version"), pub_desc))
            res["issues"].append("STALE_PREPRINT")

        # ① 同一 work 有 preprint+published 且 version 不同 → 比对两版引文存在性
        others = {s: r for s, r in group.items()
                  if s != sid and str(r.get("version") or "") != str(rec.get("version") or "")}
        for osid, orec in sorted(others.items()):
            pair = {"other_source": osid, "other_version": orec.get("version")}
            cited_path, cited_text = _registry_text(rec, reg_dir)
            other_path, other_text = _registry_text(orec, reg_dir)
            pair["cited_text_path"] = cited_path
            pair["other_text_path"] = other_path
            if cited_quote and cited_text is not None and other_text is not None:
                in_cited = _norm(cited_quote) in _norm(cited_text)
                in_other = _norm(cited_quote) in _norm(other_text)
                pair["quote_in_cited"] = in_cited
                pair["quote_in_other"] = in_other
                if in_cited != in_other:
                    # ② 版本不一致：引文只在其中一个版本逐字存在
                    n_mismatch += 1
                    add_violation(env, "VERSION_MISMATCH", target=cid,
                                  expected="cited_quote 在两版中均逐字存在",
                                  actual="in %s(v%s)=%s, in %s(v%s)=%s" % (
                                      sid, rec.get("version"), in_cited,
                                      osid, orec.get("version"), in_other),
                                  locator="registry:%s" % sid, claim_id=cid)
                    res["issues"].append("VERSION_MISMATCH")
            elif str(orec.get("version") or "") != str(rec.get("version") or ""):
                mark_unchecked(env, cid,
                               "%s(v%s) 与 %s(v%s) 版本不一致，但 registry 未提供两版"
                               "文本路径或 claim 无 cited_quote，无法比对引文差异，"
                               "须人工核对" % (sid, rec.get("version"),
                                               osid, orec.get("version")))
                pair["compared"] = False
            res.setdefault("version_pairs", []).append(pair)
        results.append(res)

    env["metrics"].update({"claims_total": len(claims),
                           "version_mismatch": n_mismatch,
                           "stale_preprint": n_stale})
    env["summary"] = ("align: %d claims, %d VERSION_MISMATCH, %d STALE_PREPRINT"
                      % (len(claims), n_mismatch, n_stale))
    if n_mismatch:
        env["next_actions"].append(
            "VERSION_MISMATCH：人工比对两版原文，引文改引正式版对应句或注明版本差异后重跑 align")
    if n_stale:
        env["next_actions"].append(
            "STALE_PREPRINT：正式版已出，人工更新引用（来源条目、版本号、DOI）并复核引文逐字性")
    if not results:
        env["next_actions"].append(
            "无 claims 可对齐：确认 --claims 输入是否正确")
    _write_report(env, ns, {"tool": "revkit", "command": "align",
                            "module_version": MODULE_VERSION,
                            "version_mismatch": n_mismatch,
                            "stale_preprint": n_stale, "results": results})
