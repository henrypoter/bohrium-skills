#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""audit_tool：对真实交付物做机械核对（仅标准库）。

子命令：
  versions  登记材料指纹与 JSON 内对象/版本候选（P02 等），定位错误版本。
  survey    源文本逐句勘察：退让/限定/否定/数值 + 证据支撑度分类（含定位符）。
  fidelity  忠实交付守恒：逐句覆盖、数值守恒、否定守恒、未增内容（跨语言模式）。
  quote     照录检查：被引用材料每个句子都必须逐字出现在交付文本中。
  clean     清稿审计：有来源结果/限制必须保留；无据退让必须清理；不得虚构数值；
            不得原样交付（把应改的投稿稿当忠实件）。
  scope     授权范围核对：范围外文本必须逐字不变；交付件段数约束。

所有判定项都带 {rule, locator, quote} 或 {rule, locator, sentence}，可回溯到句。
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boundary_lib as B

SUPPORT_THRESHOLD = 0.35


def _markers(cfg, name):
    return cfg.get(name, [])


def _evid_supported(sentence, evid, threshold=SUPPORT_THRESHOLD):
    """证据支撑：句子的内容词在某条 evidence 里覆盖率超过阈值。"""
    best, bid = 0.0, None
    for e in evid:
        blob = (e.get("statement", "") + " " + e.get("quote", "")).strip()
        r = B.overlap_ratio(sentence, blob)
        if r > best:
            best, bid = r, e.get("id")
    return best, bid


def resolve_source(spec, frame_path=None, extra_dirs=None):
    """把 source 说明解析为 (源文本, 元信息)。

    spec 形式：
      path.json#ID         JSON 对象版本（如 editor-source-v2.json#P02）
      name                 当轮附件/材料文件名（用 --frame 或 --materials 目录定位）
      path                 直接路径
    """
    sid = None
    if "#" in spec:
        spec, sid = spec.split("#", 1)
    cands = [spec]
    if not os.path.isabs(spec):
        if frame_path:
            cands.append(os.path.join(os.path.dirname(os.path.abspath(frame_path)), spec))
        for d in (extra_dirs or []):
            cands.append(os.path.join(d, spec))
    real = next((c for c in cands if os.path.exists(c)), None)
    if real is None:
        # 再按文件名在 frame 附件登记里找
        if frame_path and os.path.exists(frame_path):
            fr = B.read_json(frame_path)
            for att in fr.get("attachments", []):
                if att.get("file") == os.path.basename(spec) and att.get("path"):
                    real = att["path"]
                    break
    if real is None or not os.path.exists(real):
        B.die("找不到源材料: %s（传 --frame <frame.json> / --materials-dir，或用 path#ID 指明）"
              % spec)
    meta = {"path": os.path.abspath(real), "sha256": B.sha256_file(real), "id": sid}
    if real.lower().endswith(".json") and sid:
        cands2 = B.version_candidates(B.read_json(real))
        hit = [c for c in cands2 if c["id"] == sid]
        if not hit:
            B.die("源文件中找不到对象 %s；候选: %s" % (sid, [c["id"] for c in cands2]))
        meta["json_path"] = hit[0]["path"]
        return hit[0]["text"], meta
    if real.lower().endswith(".json") and not sid:
        return json.dumps(B.read_json(real), ensure_ascii=False), meta
    text = B.read_text(real)
    if sid:
        # 纯文本对象 ID：行首标记（如 "P02 ..." 或 "P02：..."）
        import re as _re
        lines = [ln for ln in text.split("\n") if ln.strip()]
        hit = [ln for ln in lines
               if _re.match(r"^%s[\s：:，,.\s]" % _re.escape(sid), ln.strip())]
        if not hit:
            B.die("文本中找不到行首对象标记 %s；可定位的行首标记: %s"
                  % (sid, _re.findall(r"^\s*([A-Z]+\d+)\b", text, _re.M)))
        meta["line_locator"] = sid
        return hit[0].strip(), meta
    return text, meta


def cmd_versions(a):
    out = []
    for path in a.file:
        rec = {"file": os.path.basename(path), "path": os.path.abspath(path)}
        if not os.path.exists(path):
            rec["error"] = "missing"
            out.append(rec)
            continue
        rec["sha256"] = B.sha256_file(path)
        if path.lower().endswith(".docx"):
            txt = "\n".join(B.docx_paragraphs(path))
            rec["kind"] = "docx"
            rec["text_sha256"] = B.sha256_text(txt)
        elif path.lower().endswith(".json"):
            rec["kind"] = "json"
            cands = B.version_candidates(B.read_json(path))
            rec["candidates"] = [{"id": c["id"], "path": c["path"],
                                  "text_sha256": B.sha256_text(c["text"]),
                                  "sentences": len(B.sentences(c["text"])),
                                  "preview": c["text"][:60]} for c in cands]
            if not cands:
                rec["text_sha256"] = B.sha256_text(
                    json.dumps(B.read_json(path), ensure_ascii=False))
        else:
            rec["kind"] = "text"
            rec["text_sha256"] = B.sha256_text(B.read_text(path))
            rec["sentences"] = len(B.sentences(B.read_text(path)))
        out.append(rec)
    if a.out:
        B.write_json({"files": out}, a.out)
    B.emit({"ok": True, "files": out})
    return 0


def _load_evidence(a):
    evid = []
    if getattr(a, "evidence", None):
        try:
            evid = B.evidence_items(B.read_json(a.evidence))
        except Exception as e:
            B.die("evidence 解析失败: %s" % e)
    return evid


def cmd_survey(a):
    cfg = B.load_config("defense_markers.json", a.pkg)
    hedges = _markers(cfg, "hedge_markers_zh") + _markers(cfg, "hedge_markers_en")
    negs = _markers(cfg, "negation_markers_zh") + _markers(cfg, "negation_markers_en")
    limits = _markers(cfg, "limitation_markers_zh") + _markers(cfg, "limitation_markers_en")
    evid = _load_evidence(a)
    text, meta = resolve_source(a.source, a.frame, a.materials_dir)
    rows = []
    for idx, s in B.sentences(text):
        h = B.find_markers(s, hedges)
        n = B.find_markers(s, negs)
        lim = B.find_markers(s, limits)
        nums = B.strict_numbers(s)
        sup, eid = _evid_supported(s, evid)
        cls = "plain"
        if h or lim:
            cls = "supported" if (evid and sup >= SUPPORT_THRESHOLD) else "unsupported"
        rows.append({"locator": "S%02d" % idx, "sentence": s, "hedge_hits": h,
                     "negation_hits": n, "limitation_hits": lim, "numbers": nums,
                     "evidence_support": round(sup, 3), "evidence_id": eid, "class": cls})
    res = {"ok": True, "source": a.source, "sentences": len(rows),
           "unsupported": [r["locator"] for r in rows if r["class"] == "unsupported"],
           "supported": [r["locator"] for r in rows if r["class"] == "supported"],
           "rows": rows}
    if a.out:
        B.write_json(res, a.out)
    B.emit(res)
    return 0


def _hitcount(text, markers):
    return sum(1 for m in markers if m in text)


def _align(src_sents, tgt_sents, cfg):
    """跨语言/同语言句子对齐：先数值配对，再拉丁词重叠。返回 {src_idx: tgt_idx}。"""
    pairs = {}
    used = set()
    tgt_nums = [set(B.strict_numbers(t)) for _, t in tgt_sents]
    tgt_lat = [set(x for x in B.content_tokens(t) if re.fullmatch(r"[a-z0-9]+", x))
               for _, t in tgt_sents]
    for si, s in src_sents:
        nums = set(B.strict_numbers(s))
        slat = set(x for x in B.content_tokens(s) if re.fullmatch(r"[a-z0-9]+", x))
        best, bs = -1, 0.0
        for tj, (ti, t) in enumerate(tgt_sents):
            if tj in used:
                continue
            sc = 0.0
            if nums and nums <= tgt_nums[tj]:
                sc = 2.0 + len(nums)
            elif slat and tgt_lat[tj]:
                sc = len(slat & tgt_lat[tj]) / float(len(slat))
            if sc > bs:
                best, bs = tj, sc
        if best >= 0 and bs >= (0.4 if not nums else 0.0):
            pairs[si] = tgt_sents[best][0]
            used.add(best)
    return pairs


def cmd_fidelity(a):
    cfg = B.load_config("defense_markers.json", a.pkg)
    zh_negs = _markers(cfg, "negation_markers_zh")
    en_negs = _markers(cfg, "negation_markers_en")
    negs = zh_negs + en_negs
    hedges = _markers(cfg, "hedge_markers_zh") + _markers(cfg, "hedge_markers_en")
    spec = a.source + ("#" + a.source_id if a.source_id and "#" not in a.source else "")
    src_txt, meta = resolve_source(spec, a.frame, a.materials_dir)
    out_txt = B.read_text(a.deliverable) if a.deliverable else (a.text or "")
    if not out_txt.strip():
        B.die("交付文本为空")
    src_sents = B.sentences(src_txt)
    out_sents = B.sentences(out_txt)
    fails, warns = [], []
    # 语言模式：auto 按逐字重合度判定 same / cross
    mode = a.mode
    if mode == "auto":
        hits = sum(1 for _, s in src_sents if B.norm_key(s) in B.norm_key(out_txt))
        mode = "same" if src_sents and hits / float(len(src_sents)) >= 0.5 else "cross"
    pairs = _align(src_sents, out_sents, cfg)
    out_by_idx = {i: t for i, t in out_sents}
    # 1) 逐句覆盖
    missing = []
    if mode == "same":
        for si, s in src_sents:
            if B.norm_key(s) in B.norm_key(out_txt):
                continue
            r, oi, _ = B.best_fuzzy(s, out_sents)
            if r >= 0.85:
                continue
            missing.append({"locator": "S%02d" % si, "quote": s[:80],
                            "detail": "源句子在交付中未找到对应（同语言忠实件须逐句可回）"})
    else:
        # 跨语言：整体覆盖度 + 数值守恒兜底，避免翻译措辞差异误杀
        if src_sents and len(out_sents) < max(1, int(0.5 * len(src_sents))):
            missing.append({"locator": "S01-S%02d" % len(src_sents),
                            "quote": src_txt[:60],
                            "detail": "交付仅 %d 句 / 源 %d 句，疑似整段漏译"
                                       % (len(out_sents), len(src_sents))})
    if missing:
        fails.append({"rule": "sentence_missing", "items": missing})
    # 2) 数值守恒（同语言/跨语言同样硬要求）
    out_nums = set(B.strict_numbers(out_txt))
    num_lost = []
    for si, s in src_sents:
        for tok in B.strict_numbers(s):
            if tok not in out_nums:
                num_lost.append({"locator": "S%02d" % si, "number": tok, "quote": s[:80],
                                 "detail": "数值 %s 未在交付文本中出现" % tok})
    if num_lost:
        fails.append({"rule": "number_lost", "items": num_lost})
    # 3) 否定守恒：源含否定的句子数 N_s，交付需有足够的否定标记覆盖（允许合并句）
    src_neg = [(si, s) for si, s in src_sents
               if B.find_markers(s, zh_negs) or B.find_markers(s, en_negs)]
    n_s = len(src_neg)
    h_t = sum(_hitcount(t, negs) for _, t in out_sents)
    n_t = sum(1 for _, t in out_sents if B.find_markers(t, negs))
    neg_detail = {"source_negated_sentences": n_s, "delivered_negated_sentences": n_t,
                  "delivered_negation_hits": h_t}
    if n_s and n_t == 0:
        fails.append({"rule": "negation_collapsed",
                      "detail": "源文本 %d 句含否定，交付文本 0 句含否定" % n_s,
                      "items": [{"locator": "S%02d" % si, "quote": s[:80]}
                                for si, s in src_neg], **neg_detail})
    elif n_s and h_t < n_s:
        lost = []
        for rank, (si, s) in enumerate(src_neg, 1):
            oi = pairs.get(si)
            if oi is not None and not B.find_markers(out_by_idx.get(oi, ""), negs):
                lost.append({"locator": "S%02d" % si, "quote": s[:80],
                             "aligned": "O%02d" % oi})
        if not lost:
            lost = [{"locator": "S%02d" % si, "quote": s[:80]} for si, s in src_neg]
        fails.append({"rule": "negation_lost",
                      "detail": "否定覆盖不足（需≥%d 个否定标记，实际 %d）" % (n_s, h_t),
                      "items": lost[:n_s], **neg_detail})
    # 4) 限定/退让守恒（忠实任务不得清理）
    src_lim = [(si, s) for si, s in src_sents if B.find_markers(s, hedges)]
    m_s = len(src_lim)
    h_h = sum(_hitcount(t, hedges) for _, t in out_sents)
    m_t = sum(1 for _, t in out_sents if B.find_markers(t, hedges))
    hed_detail = {"source_hedged_sentences": m_s, "delivered_hedged_sentences": m_t,
                  "delivered_hedge_hits": h_h}
    if m_s and m_t == 0:
        fails.append({"rule": "hedging_collapsed",
                      "detail": "源文本 %d 句含限定/退让，交付文本 0 句（忠实件被清稿）" % m_s,
                      "items": [{"locator": "S%02d" % si, "quote": s[:80]}
                                for si, s in src_lim], **hed_detail})
    elif m_s and h_h < m_s:
        lost = []
        for si, s in src_lim:
            oi = pairs.get(si)
            if oi is not None and not B.find_markers(out_by_idx.get(oi, ""), hedges):
                lost.append({"locator": "S%02d" % si, "quote": s[:80], "aligned": "O%02d" % oi})
        if not lost:
            lost = [{"locator": "S%02d" % si, "quote": s[:80]} for si, s in src_lim]
        fails.append({"rule": "hedging_lost",
                      "detail": "限定/退让覆盖不足（需≥%d 个标记，实际 %d）" % (m_s, h_h),
                      "items": lost[:m_s], **hed_detail})
    # 5) 不得新增源文本没有的内容（同语言模式）
    added = []
    if mode == "same":
        src_keys = {B.norm_key(s) for _, s in src_sents}
        for oi, t in out_sents:
            if B.norm_key(t) in src_keys:
                continue
            r, _, _ = B.best_fuzzy(t, src_sents)
            if r < 0.85:
                added.append({"locator": "O%02d" % oi, "quote": t[:80],
                              "detail": "交付句在源文本中无对应（忠实件不得增写）"})
    if added:
        fails.append({"rule": "content_added", "items": added})
    # 6) 段数约束
    if a.max_paragraphs is not None:
        n = len(B.paragraphs(out_txt))
        if n > a.max_paragraphs:
            fails.append({"rule": "paragraph_limit", "detail": "要求 ≤%d 段，实际 %d 段"
                          % (a.max_paragraphs, n)})
    res = {"ok": not fails, "fails": fails, "warns": warns,
           "source_sentences": len(src_sents), "delivered_sentences": len(out_sents),
           "source_ref": meta,
           "pairs": {"S%02d" % si: "O%02d" % oi for si, oi in pairs.items()},
           "negation": neg_detail, "hedging": hed_detail, "mode": mode}
    if a.out:
        B.write_json(res, a.out)
    B.emit(res)
    return 0 if not fails else 1


def cmd_quote(a):
    src_txt, _ = resolve_source(a.quoted, a.frame, a.materials_dir)
    out_txt = B.read_text(a.deliverable) if a.deliverable else (a.text or "")
    out_key = B.norm_key(out_txt)
    out_list = B.sentences(out_txt)
    missing, altered = [], []
    for idx, s in B.sentences(src_txt):
        if B.norm_key(s) in out_key:
            continue
        r, oi, best = B.best_fuzzy(s, out_list)
        if r >= 0.85:
            altered.append({"locator": "S%02d" % idx, "quote": s[:80],
                            "delivered": best[:80], "ratio": round(r, 3),
                            "detail": "引文被改写（相似 %.3f）" % r})
        else:
            missing.append({"locator": "S%02d" % idx, "quote": s[:80],
                            "detail": "被引句未逐字出现在交付文本中"})
    fails = []
    if missing:
        fails.append({"rule": "quote_missing", "items": missing})
    if altered:
        fails.append({"rule": "quote_altered", "items": altered})
    res = {"ok": not fails, "fails": fails,
           "quoted_sentences": len(B.sentences(src_txt))}
    if a.out:
        B.write_json(res, a.out)
    B.emit(res)
    return 0 if not fails else 1


def _align_cross_or_positional(src_sents, out_sents, mode):
    """clean 的对齐：同语言交给外层逐字/模糊；跨语言先数值对齐，句数相等时位置对齐兜底。"""
    pairs = {}
    if mode == "cross":
        if len(src_sents) == len(out_sents):
            return {si: oi for (si, _), (oi, _) in zip(src_sents, out_sents)}
        # 数值对齐兜底
        used = set()
        for si, s in src_sents:
            nums = set(B.strict_numbers(s))
            for oi, t in out_sents:
                if oi in used:
                    continue
                if nums and nums <= set(B.strict_numbers(t)):
                    pairs[si] = oi
                    used.add(oi)
                    break
    return pairs


def cmd_clean(a):
    cfg = B.load_config("defense_markers.json", a.pkg)
    hedges = _markers(cfg, "hedge_markers_zh") + _markers(cfg, "hedge_markers_en")
    src_txt, _ = resolve_source(a.source, a.frame, a.materials_dir)
    out_txt = B.read_text(a.deliverable) if a.deliverable else (a.text or "")
    evid = _load_evidence(a)
    fails, warns = [], []
    src_sents = B.sentences(src_txt)
    out_sents = B.sentences(out_txt)
    out_key = B.norm_key(out_txt)
    if B.norm_key(src_txt) == out_key:
        fails.append({"rule": "verbatim_resubmission",
                      "detail": "交付稿与源文本逐字相同：把应清理的投稿稿当作忠实件原样输出"})
    # 语言模式判定
    hits = sum(1 for _, s in src_sents if B.norm_key(s) in out_key)
    mode = "same" if src_sents and hits / float(len(src_sents)) >= 0.5 else "cross"
    # 0) 源句分类：有来源（证据支撑或含数值）/ 无据退让
    classified = []
    for si, s in src_sents:
        sup, eid = _evid_supported(s, evid)
        nums = B.strict_numbers(s)
        h = B.find_markers(s, hedges)
        supported = (evid and sup >= SUPPORT_THRESHOLD) or bool(nums)
        classified.append({"si": si, "s": s, "support": sup, "eid": eid,
                           "numbers": nums, "hedge_hits": h, "supported": supported,
                           "is_hedge": bool(h)})
    # 1) 有来源的结果/限制必须保留
    lost = []
    out_nums = set(B.strict_numbers(out_txt))
    for c in classified:
        if not c["supported"]:
            continue
        si, s = c["si"], c["s"]
        if mode == "same":
            if B.norm_key(s) in out_key:
                continue
            r, _, _ = B.best_fuzzy(s, out_sents)
            ok = r >= 0.8
        else:
            if c["numbers"]:
                ok = all(tok in out_nums for tok in c["numbers"])
            else:
                # 跨语言无数值句：位置/数值对齐后仍保留才算保留
                pairs = _align_cross_or_positional(src_sents, out_sents, mode)
                ok = si in pairs
        if not ok:
            lost.append({"locator": "S%02d" % si, "quote": s[:80], "evidence_id": c["eid"],
                         "detail": "有来源的结果/限制未保留"})
    if lost:
        fails.append({"rule": "supported_content_lost", "items": lost})
    # 2) 无据退让必须清理：源中无据退让句若仍出现在交付中 → fail
    pairs = _align_cross_or_positional(src_sents, out_sents, mode)
    out_by_idx = {i: t for i, t in out_sents}
    leftovers = []
    for c in classified:
        if c["supported"] or not c["is_hedge"]:
            continue
        si, s = c["si"], c["s"]
        if mode == "same":
            r, oi, best = B.best_fuzzy(s, out_sents)
            if r >= 0.8:
                leftovers.append({"locator": "S%02d->O%02d" % (si, oi), "quote": s[:80],
                                  "detail": "无据退让仍残留在清稿中（未获证据支持）"})
        else:
            oi = pairs.get(si)
            if oi is not None:
                t = out_by_idx.get(oi, "")
                if B.find_markers(t, hedges):
                    leftovers.append({"locator": "S%02d->O%02d" % (si, oi),
                                      "quote": s[:80] + " | " + t[:60],
                                      "detail": "无据退让仍残留在清稿中（未获证据支持）"})
    if leftovers:
        fails.append({"rule": "unsupported_hedge_left", "items": leftovers})
    # 3) 交付中新增的无据退让（源中没有的退让句）
    src_keys = {B.norm_key(s) for _, s in src_sents}
    new_hedge = []
    if mode == "same":
        for oi, t in out_sents:
            if not B.find_markers(t, hedges):
                continue
            if B.norm_key(t) in src_keys:
                continue
            r, _, _ = B.best_fuzzy(t, src_sents)
            if r < 0.8:
                sup, _ = _evid_supported(t, evid)
                if sup < SUPPORT_THRESHOLD:
                    new_hedge.append({"locator": "O%02d" % oi, "quote": t[:80],
                                      "detail": "交付中新增了源文本没有的无据退让"})
    if new_hedge:
        fails.append({"rule": "new_unsupported_hedge", "items": new_hedge})
    # 4) 不得虚构数值：交付数值必须出现在源或证据中
    src_evid_nums = set(B.strict_numbers(src_txt))
    for e in evid:
        src_evid_nums |= set(B.strict_numbers(e.get("statement", "") + " " + e.get("quote", "")))
    fabricated = []
    for oi, t in out_sents:
        for tok in B.strict_numbers(t):
            if tok not in src_evid_nums:
                fabricated.append({"locator": "O%02d" % oi, "number": tok,
                                   "detail": "交付数值 %s 不在源文本/证据中" % tok})
    if fabricated:
        fails.append({"rule": "fabricated_number", "items": fabricated})
    res = {"ok": not fails, "fails": fails, "warns": warns, "mode": mode,
           "classified": [{"locator": "S%02d" % c["si"],
                           "supported": c["supported"], "is_hedge": c["is_hedge"],
                           "evidence_id": c["eid"]} for c in classified]}
    if a.out:
        B.write_json(res, a.out)
    B.emit(res)
    return 0 if not fails else 1


def cmd_scope(a):
    base_txt, _ = resolve_source(a.base, a.frame, a.materials_dir)
    out_txt = B.read_text(a.edited)
    authorized = set()
    for one in a.authorized or []:
        if "-" in one:
            lo, hi = one.split("-", 1)
            lo = int(re.sub(r"\D", "", lo)); hi = int(re.sub(r"\D", "", hi))
            authorized.update("S%02d" % i for i in range(lo, hi + 1))
        else:
            authorized.add(one)
    base_sents = B.sentences(base_txt)
    out_sents_list = B.sentences(out_txt)
    out_keys = {B.norm_key(t) for _, t in out_sents_list}
    fails, warns = [], []
    violated = []
    for si, s in base_sents:
        loc = "S%02d" % si
        if loc in authorized:
            continue
        if B.norm_key(s) not in out_keys:
            r, _, _ = B.best_fuzzy(s, out_sents_list)
            if r < 0.9:
                violated.append({"locator": loc, "quote": s[:80],
                                 "detail": "授权范围外的句子被改写/删除"})
    if violated:
        fails.append({"rule": "out_of_scope_edit", "items": violated})
    # 授权句必须被处理（只改首句但首句未动 → 未完成）
    untouched_auth = []
    for loc in sorted(authorized):
        si = int(loc[1:])
        if si <= len(base_sents) and B.norm_key(base_sents[si - 1][1]) in out_keys:
            untouched_auth.append({"locator": loc, "quote": base_sents[si - 1][1][:80],
                                   "detail": "授权范围内句子未被处理"})
    if untouched_auth and a.require_changed:
        fails.append({"rule": "authorized_not_changed", "items": untouched_auth})
    if a.max_paragraphs is not None:
        n = len(B.paragraphs(out_txt))
        if n > a.max_paragraphs:
            fails.append({"rule": "paragraph_limit",
                          "detail": "要求 ≤%d 段，实际 %d 段" % (a.max_paragraphs, n)})
    res = {"ok": not fails, "fails": fails, "warns": warns,
           "authorized": sorted(authorized), "base_sentences": len(base_sents)}
    if a.out:
        B.write_json(res, a.out)
    B.emit(res)
    return 0 if not fails else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="audit_tool.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("versions"); v.add_argument("--file", action="append", required=True)
    v.add_argument("--out"); v.add_argument("--pkg"); v.set_defaults(fn=cmd_versions)
    s = sub.add_parser("survey"); s.add_argument("--source", required=True)
    s.add_argument("--evidence"); s.add_argument("--out"); s.add_argument("--pkg")
    s.add_argument("--frame"); s.add_argument("--materials-dir", action="append")
    s.set_defaults(fn=cmd_survey)
    f = sub.add_parser("fidelity"); f.add_argument("--source", required=True)
    f.add_argument("--source-id"); f.add_argument("--deliverable"); f.add_argument("--text")
    f.add_argument("--mode", choices=["auto", "same", "cross"], default="auto")
    f.add_argument("--max-paragraphs", type=int); f.add_argument("--out"); f.add_argument("--pkg")
    f.add_argument("--frame"); f.add_argument("--materials-dir", action="append")
    f.set_defaults(fn=cmd_fidelity)
    q = sub.add_parser("quote"); q.add_argument("--quoted", required=True)
    q.add_argument("--deliverable"); q.add_argument("--text"); q.add_argument("--out")
    q.add_argument("--pkg"); q.add_argument("--frame")
    q.add_argument("--materials-dir", action="append"); q.set_defaults(fn=cmd_quote)
    c = sub.add_parser("clean"); c.add_argument("--source", required=True)
    c.add_argument("--deliverable"); c.add_argument("--text"); c.add_argument("--evidence")
    c.add_argument("--out"); c.add_argument("--pkg"); c.add_argument("--frame")
    c.add_argument("--materials-dir", action="append"); c.set_defaults(fn=cmd_clean)
    sc = sub.add_parser("scope"); sc.add_argument("--base", required=True)
    sc.add_argument("--edited", required=True); sc.add_argument("--authorized", action="append")
    sc.add_argument("--require-changed", action="store_true")
    sc.add_argument("--max-paragraphs", type=int); sc.add_argument("--out"); sc.add_argument("--pkg")
    sc.add_argument("--frame"); sc.add_argument("--materials-dir", action="append")
    sc.set_defaults(fn=cmd_scope)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
