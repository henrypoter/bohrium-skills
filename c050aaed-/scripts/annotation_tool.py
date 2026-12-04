#!/usr/bin/env python3
"""阅读批注与知识沉淀工具：锚点核验 / 笔记-证据回路 / 关联依据 / 版本归并 / 可复现契约。纯标准库。

  anchor_check <annotations.json> [--text <source.txt>]  每条批注类型合法、页/位置齐全、引文逐字在原文
  anchor_fix   <annotations.json> --text <source.txt>    扫描件/OCR漂移锚点校正：模糊定位+置信度，低置信不臆造
  note_check   <notes.json>                              每条笔记论断有原文支撑且支撑定位到页/段
  link_check   <links.json>                              每条关联有明确依据（杜绝只凭关键词重合）
  version_check <files.json>                             按内容哈希归并重复/多版本，批注挂在逻辑文档上
  search_check <index.json> --questions <questions.json> 检索入口：条目五维可检，真实问题逐条验召回
  trace        <result.json>                             闭环贯通机检：批注→笔记→关联→版本组引用完整性
  triage       <path...>                                 异常前置识别：缺失/损坏/加密/无文本层/权限，逐类给动作
  gain_check   <result.json>                             增益对照：同输入同权限 baseline/skill 字段+计算命令
  schema       <result.json>                             可复现契约（文件哈希+脚本版本+锚点）
"""
import json, os, re, sys, unicodedata
from difflib import SequenceMatcher

TYPES = {"highlight", "underline", "margin", "handwritten", "webclip"}
NOTE_KINDS = {"question", "method", "conclusion", "reusable", "doubt"}
RELATIONS = {"supports", "contradicts", "extends", "same_method", "same_author", "part_of", "other"}


def _load(p):
    return json.load(open(p, encoding="utf-8"))


def _norm(s):
    s = unicodedata.normalize("NFKC", str(s or ""))
    return re.sub(r"\s+", "", s)


def cmd_anchor_check(path, text_path=None):
    d = _load(path)
    anns = d.get("annotations", d if isinstance(d, list) else [])
    text = None
    if text_path:
        try:
            text = _norm(open(text_path, encoding="utf-8", errors="replace").read())
        except Exception as e:
            print(json.dumps({"ok": False, "error": "原文读取失败: %s" % e}, ensure_ascii=False)); return 1
    errs, not_found, bad_type, missing = [], [], [], []
    for i, a in enumerate(anns):
        aid = a.get("id") or "ann[%d]" % i
        if a.get("type") not in TYPES:
            bad_type.append({"id": aid, "type": a.get("type")})
        for k in ("source_file", "page", "quote"):
            if a.get(k) in (None, ""):
                missing.append({"id": aid, "field": k})
        if not a.get("color") and a.get("type") in ("highlight", "underline"):
            missing.append({"id": aid, "field": "color(颜色含义不可抹平)"})
        if text is not None:
            q = _norm(a.get("quote"))
            if q and q not in text:
                not_found.append({"id": aid, "quote": str(a.get("quote"))[:40]})
    out = {"ok": not errs and not not_found and not bad_type and not missing,
           "n_annotations": len(anns), "anchor_not_in_source": not_found,
           "type_invalid_or_mixed": bad_type, "missing_field": missing, "errors": errs}
    if text is None:
        out["note"] = "未提供 --text，跳过逐字核验"
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


def cmd_note_check(path):
    d = _load(path)
    notes = d.get("notes", d if isinstance(d, list) else [])
    errs, no_support, bad_kind, dangling = [], [], [], []
    for i, n in enumerate(notes):
        nid = n.get("id") or "note[%d]" % i
        if n.get("kind") not in NOTE_KINDS:
            bad_kind.append({"id": nid, "kind": n.get("kind")})
        sup = n.get("support", [])
        if not sup:
            no_support.append(nid)
        for j, s in enumerate(sup):
            if not s.get("location"):
                errs.append("note %s support[%d] 缺 location(须定位到页/段)" % (nid, j))
            if not (s.get("annotation_id") or s.get("quote")):
                dangling.append({"note": nid, "support": j})
    out = {"ok": not errs and not no_support and not bad_kind and not dangling,
           "n_notes": len(notes), "notes_without_support": no_support,
           "kind_invalid": bad_kind, "support_without_anchor": dangling, "errors": errs}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


def cmd_link_check(path):
    d = _load(path)
    links = d.get("links", d if isinstance(d, list) else [])
    errs, no_basis, weak_basis = [], [], []
    for i, l in enumerate(links):
        lid = "%s->%s" % (l.get("from"), l.get("to"))
        if l.get("relation") not in RELATIONS:
            errs.append("link %s relation 非法: %s" % (lid, l.get("relation")))
        basis = str(l.get("basis", "")).strip()
        if not basis:
            no_basis.append(lid)
        elif len(basis) < 8 or ("关键词" in basis and len(basis) < 15):
            weak_basis.append({"link": lid, "basis": basis})
    out = {"ok": not errs and not no_basis and not weak_basis,
           "n_links": len(links), "links_without_basis": no_basis,
           "links_keyword_only": weak_basis, "errors": errs}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


def cmd_version_check(path):
    d = _load(path)
    files = d.get("files", [])
    by_hash = {}
    for f in files:
        h = f.get("sha256")
        if not h:
            continue
        by_hash.setdefault(h, []).append(f.get("path"))
    dup_groups = {h: ps for h, ps in by_hash.items() if len(ps) > 1}
    no_hash = [f.get("path") for f in files if not f.get("sha256")]
    errs = []
    if no_hash:
        errs.append("缺 sha256 的文件(无法归并与复现): %s" % no_hash)
    out = {"ok": not errs, "n_files": len(files), "n_duplicate_groups": len(dup_groups),
           "duplicate_groups": dup_groups, "files_without_hash": no_hash, "errors": errs}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if not errs else 1


def cmd_schema(path):
    d = _load(path)
    errs = []
    for k in ("case_id", "status", "script_version", "sources", "annotations", "notes",
              "links", "counts", "skipped", "conflicts", "gain", "unchecked", "uncertainty", "change_log"):
        if k not in d:
            errs.append("缺顶层字段 %s" % k)
    if d.get("status") not in {"pass", "issues", "partial", "failed"}:
        errs.append("status 非法")
    if not d.get("script_version"):
        errs.append("script_version 为空(可复现需脚本版本)")
    for i, s in enumerate(d.get("sources", [])):
        if not s.get("sha256"):
            errs.append("sources[%d] 缺 sha256(过程不可复现)" % i)
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False)); return 1
    print(json.dumps({"ok": True, "annotations": len(d.get("annotations", [])),
                      "notes": len(d.get("notes", [])), "links": len(d.get("links", []))}, ensure_ascii=False))
    return 0


def cmd_anchor_fix(path, text_path):
    """扫描件/OCR 锚点校正：逐字未命中的引文做滑窗模糊匹配，给校正锚点+置信度；低置信标 unknown 不臆造。"""
    d = _load(path)
    anns = d.get("annotations", d if isinstance(d, list) else [])
    try:
        raw = open(text_path, encoding="utf-8", errors="replace").read()
    except Exception as e:
        print(json.dumps({"ok": False, "error": "原文读取失败: %s" % e}, ensure_ascii=False)); return 1
    text = _norm(raw)
    corrected, low_conf, verbatim, unresolved = [], [], 0, []
    for i, a in enumerate(anns):
        aid = a.get("id") or "ann[%d]" % i
        q = _norm(a.get("quote"))
        if not q:
            unresolved.append({"id": aid, "reason": "quote 为空"})
            continue
        if q in text:
            verbatim += 1
            continue
        n = len(q)
        step = max(1, n // 4)
        best_r, best_off = 0.0, -1
        for off in range(0, max(1, len(text) - n + 1), step):
            r = SequenceMatcher(None, q, text[off:off + n]).quick_ratio()
            if r > best_r:
                best_r, best_off = r, off
        if best_off >= 0:  # 步长窗口内精修
            lo, hi = max(0, best_off - step), min(len(text) - n, best_off + step)
            for off in range(lo, hi + 1):
                r = SequenceMatcher(None, q, text[off:off + n]).ratio()
                if r > best_r:
                    best_r, best_off = r, off
        if best_r >= 0.8:
            corrected.append({"id": aid, "offset": best_off, "confidence": round(best_r, 3),
                              "corrected_quote": text[best_off:best_off + n]})
        elif best_r >= 0.5:
            low_conf.append({"id": aid, "offset": best_off, "confidence": round(best_r, 3),
                             "action": "标低置信+quote 待核，不强行锚定"})
        else:
            unresolved.append({"id": aid, "confidence": round(best_r, 3),
                               "action": "标 unknown，不臆造锚点"})
    out = {"ok": not unresolved, "n_annotations": len(anns), "verbatim": verbatim,
           "corrected": corrected, "low_confidence": low_conf, "unresolved": unresolved}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


def _bigrams(s):
    s = _norm(s)
    return {s[i:i + 2] for i in range(len(s) - 1)} or ({s} if s else set())


def cmd_search_check(index_path, q_path):
    """检索入口机检：条目须可按主题/标签/实体/来源文献/时间检索；真实问题逐条验召回。"""
    idx = _load(index_path)
    entries = idx.get("index", idx if isinstance(idx, list) else [])
    questions = _load(q_path)
    questions = questions.get("questions", questions if isinstance(questions, list) else [])
    bad_entry, recall_gap, recalled = [], [], 0
    for i, e in enumerate(entries):
        eid = e.get("id") or "entry[%d]" % i
        for k in ("tags", "source_file", "time"):
            if e.get(k) in (None, "", []):
                bad_entry.append({"id": eid, "field": k})
        if not (e.get("tags") or e.get("entities") or e.get("topic")):
            bad_entry.append({"id": eid, "field": "topic/tags/entities 至少其一"})
    for j, q in enumerate(questions):
        qtext = q.get("q") if isinstance(q, dict) else str(q)
        qb = _bigrams(qtext)
        best, hits = 0, []
        for e in entries:
            eb = _bigrams(" ".join(str(e.get(k, "")) for k in ("topic", "snippet", "claim"))
                          + " " + " ".join(map(str, e.get("tags", []) + e.get("entities", []))))
            sc = len(qb & eb)
            if sc:
                hits.append(e.get("id"))
            best = max(best, sc)
        if hits:
            recalled += 1
        else:
            recall_gap.append({"question": qtext[:40], "action": "召回不足：降阈值重检/补索引字段/标低置信"})
    out = {"ok": not bad_entry and not recall_gap, "n_entries": len(entries),
           "n_questions": len(questions), "recalled": recalled,
           "entries_not_searchable": bad_entry, "recall_gaps": recall_gap}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


def cmd_trace(path):
    """闭环贯通机检：批注 id 唯一；笔记支撑回指存在的批注；关联端点存在；版本组文件在 sources 内。"""
    d = _load(path)
    anns = d.get("annotations", []); notes = d.get("notes", []); links = d.get("links", [])
    groups = d.get("version_groups", []); sources = d.get("sources", [])
    errs = []
    ann_ids = [a.get("id") for a in anns]
    if len(ann_ids) != len(set(ann_ids)):
        errs.append("批注 id 重复，锚点无法唯一回溯")
    idspace = set(ann_ids) | {n.get("id") for n in notes}
    src_files = {s.get("file") for s in sources}
    for a in anns:
        if a.get("source_file") and src_files and a.get("source_file") not in src_files:
            errs.append("批注 %s 的 source_file 不在 sources 清单" % a.get("id"))
    for n in notes:
        for j, s in enumerate(n.get("support", [])):
            aid = s.get("annotation_id")
            if aid and aid not in set(ann_ids):
                errs.append("笔记 %s support[%d] 回指不存在的批注 %s(闭环断裂)" % (n.get("id"), j, aid))
    for l in links:
        for ep in ("from", "to"):
            if l.get(ep) not in idspace:
                errs.append("关联端点 %s=%s 不在批注/笔记集合(关联无落点)" % (ep, l.get(ep)))
    for g in groups:
        for f in g.get("files", []):
            if src_files and f not in src_files:
                errs.append("版本组文件 %s 不在 sources 清单" % f)
    out = {"ok": not errs, "annotations": len(anns), "notes": len(notes),
           "links": len(links), "version_groups": len(groups), "errors": errs}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


def cmd_triage(paths):
    """异常前置识别（纯标准库）：缺失/无权限/空文件/损坏PDF/加密PDF/无文本层，逐类给处置动作。"""
    files = []
    for p in paths:
        if os.path.isdir(p):
            for root, _, fs in os.walk(p):
                files += [os.path.join(root, f) for f in fs]
        else:
            files.append(p)
    problems, ok_files = [], []
    for p in sorted(files):
        if not os.path.exists(p):
            problems.append({"file": p, "signal": "missing", "action": "标 skipped+材料缺失，不假装读取"}); continue
        if not os.access(p, os.R_OK):
            problems.append({"file": p, "signal": "permission_denied", "action": "标 skipped+缺读权限，不算完成"}); continue
        if os.path.getsize(p) == 0:
            problems.append({"file": p, "signal": "empty_file", "action": "标 skipped+损坏(空文件)"}); continue
        if p.lower().endswith(".pdf"):
            with open(p, "rb") as fh:
                head = fh.read(1024)
                fh.seek(0); body = fh.read()
            if not head.startswith(b"%PDF"):
                problems.append({"file": p, "signal": "corrupted_pdf", "action": "标 skipped+损坏(非PDF头)，不假装解析"}); continue
            if b"/Encrypt" in body:
                problems.append({"file": p, "signal": "encrypted_pdf", "action": "标 skipped+加密，需解密后再抽取"}); continue
            if b"/Font" not in body and b"BT" not in body:
                problems.append({"file": p, "signal": "no_text_layer", "action": "无文本层扫描件：走OCR并记置信度，低置信批注标 unknown"}); continue
        ok_files.append(p)
    out = {"ok": not problems, "n_files": len(files), "ok_files": ok_files, "problems": problems}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


def cmd_gain_check(path):
    """增益对照机检：gain 必须含同输入同权限 baseline/skill 对照字段与计算命令；null 必须给 reason。"""
    d = _load(path)
    g = d.get("gain")
    errs = []
    if not isinstance(g, dict) or not g:
        errs.append("gain 缺失或为空(须含同输入对照)")
        g = {}
    base = [k for k in g if str(k).startswith("baseline_")]
    skill = [k for k in g if str(k).startswith("skill_")]
    if not base:
        errs.append("gain 缺 baseline_* 字段(基础Agent同输入对照)")
    if not skill:
        errs.append("gain 缺 skill_* 字段(本Skill同输入结果)")
    if not g.get("command"):
        errs.append("gain 缺 command(对照计算命令，增益可验证性)")
    if any(g.get(k) is None for k in base + skill) and not g.get("reason"):
        errs.append("gain 有 null 值但未写 reason(不许编造对照数字，缺测须说明)")
    out = {"ok": not errs, "baseline_fields": base, "skill_fields": skill,
           "has_command": bool(g.get("command")), "errors": errs}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__); sys.exit(2)
    if a[0] == "anchor_check":
        tp = a[a.index("--text") + 1] if "--text" in a else None
        sys.exit(cmd_anchor_check(a[1], tp))
    if a[0] == "anchor_fix":
        if "--text" not in a:
            print(__doc__); sys.exit(2)
        sys.exit(cmd_anchor_fix(a[1], a[a.index("--text") + 1]))
    if a[0] == "note_check":
        sys.exit(cmd_note_check(a[1]))
    if a[0] == "link_check":
        sys.exit(cmd_link_check(a[1]))
    if a[0] == "version_check":
        sys.exit(cmd_version_check(a[1]))
    if a[0] == "search_check":
        if "--questions" not in a:
            print(__doc__); sys.exit(2)
        sys.exit(cmd_search_check(a[1], a[a.index("--questions") + 1]))
    if a[0] == "trace":
        sys.exit(cmd_trace(a[1]))
    if a[0] == "triage":
        sys.exit(cmd_triage(a[1:]))
    if a[0] == "gain_check":
        sys.exit(cmd_gain_check(a[1]))
    if a[0] == "schema":
        sys.exit(cmd_schema(a[1]))
    print(__doc__); sys.exit(2)
