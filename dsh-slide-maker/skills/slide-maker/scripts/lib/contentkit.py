#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""contentkit.py — slide-maker D1 叙事与结构 + D2 证据与编辑内核（纯 Python 3 标准库）。

实现 deckkit 的 5 个子命令（签名固定 ``(env, ns)``，就地填 env，
绝不 finalize/exit；信封与退出码由 deckkit.py 统一收口）：

  storyline  叙事骨架：角色齐全(ROLE_MISSING)/角色枚举合法(ROLE_INVALID)/
             主结论页 claim 标记(MAIN_UNMARKED)/结论先于证据(ORDER_ANOMALY, unchecked)/
             标题-论文相关性抽样(unchecked)
  density    页密度：bullets 数(DENSITY_OVERLOAD)/词数(WORD_OVERFLOW)/
             缩进层级(LEVEL_TOO_DEEP)/claim|title 非空(CLAIM_MISSING) + 分布 metrics
  figref     图表证据：引用编号回原文(REF_NOT_IN_PAPER)/locator(REF_NO_LOCATOR, unchecked)/
             单位保留(UNIT_DROPPED, unchecked)/重绘依据(REDRAW_NO_BASIS)/
             跨页 caption 一致(CAPTION_INCONSISTENT)
  notes      讲稿：逐页非空(NOTES_MISSING)/不复述页面(NOTES_DUPLICATE_SLIDE)/
             非末页过渡(TRANSITION_MISSING, unchecked) + 词数 metrics
  iterate    版本史：changelog(CHANGELOG_MISSING)/版本单调(VERSION_ORDER_BROKEN)/
             回滚指针(ROLLBACK_BROKEN)/相邻 diff(DIFF_MISSING, unchecked)

复用来源（12 月赛已验证提交，仅取纯标准库机检逻辑，重实现不照抄）：
  - competition-p5/dec-slides-q1/scripts/paper2slides.py：
    _squash 空白折叠、_bigrams 字符二元组相似度、ARC 叙事阶段与
    ref_grounded（引用编号须真实存在于原文）思路、密度阈值硬校验。
  - competition-p5/dec-slides-q2/scripts/deck_tool.py：bullets>7、单页字数、
    逐 op 留痕与「估算不渲染替代目检」的诚实降级口径。
  - competition-p5/dec-slides-q2/scripts/evidence_tool.py：locator 锚点、
    引用编号掩码、逐字回链的违规结构 {type, where, fix}。

铁律：仅标准库(json/re/os/difflib)；绝不裸异常（输入问题一律 FigkitError，
每条违例带 slide id / 版本号）；阈值从 ns 读取并声明默认值；启发式项记
unchecked；env['next_actions'] 写人工接管步骤。
"""
import difflib
import json
import os
import re

from .envelope import (FigkitError, add_violation, mark_unchecked,
                       fail_command, read_json, bind_artifact, sha256_file)

__all__ = ["cmd_storyline", "cmd_density", "cmd_figref", "cmd_notes", "cmd_iterate"]

# ------------------------------------------------------------------ 常量与默认值
ROLES = ("problem", "background", "method", "evidence",
         "conclusion", "support", "other")
REQUIRED_ROLES = ("problem", "method", "evidence", "conclusion")
DEFAULT_MAX_BULLETS = 7
DEFAULT_MAX_WORDS = 120
MAX_BULLET_LEVEL = 2          # bullet level 允许 0/1/2
DUP_SIM_THRESHOLD = 0.7       # notes 与页面文本相似度上限（bigram Jaccard 或 difflib ratio）
TITLE_OVERLAP_FLOOR = 0.05    # 标题词面与论文词表重叠率低于此值视为「极低」

# 数字+单位词表（源自 paper2slides NUM_RE 单位段，扩充中文单位；长单位在前）
UNIT_AFTER_NUM_RE = re.compile(
    r"\d(?:[.\d]*)?\s*(?:%|°C|℃|MPa|kPa|GPa|Pa|nm|µm|μm|mm|cm|km|mM|mol/L|mol|"
    r"min|mL|μL|µL|mA|mAh|ms|kHz|MHz|Hz|rpm|kDa|keV|eV|kW|ppm|ppb|"
    r"[smkgLAVWKJh]|倍|例|个|篇|组|位|台|小时|分钟|秒|克|毫克|毫升|升|伏|安|瓦)")

_CJK_RE = re.compile(r"[一-鿿぀-ヿ가-힯]")
_LATIN_RE = re.compile(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*")


# ------------------------------------------------------------------ 基础工具（复用参考实现思路）

def _squash(s):
    """空白折叠 + 小写（paper2slides._squash）。"""
    return "".join(str(s).split()).lower()


def _bigrams(s):
    """字符二元组集合（paper2slides._bigrams），用于 CJK/拉丁混排的相似度。"""
    s = "".join(ch for ch in str(s) if not ch.isspace())
    return {s[i:i + 2] for i in range(len(s) - 1)} or ({s} if s else set())


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def _word_count(text):
    """词数启发式：CJK 单字各算一词，拉丁/数字按 token 算。口径写入 metrics。"""
    t = str(text or "")
    return len(_CJK_RE.findall(t)) + len(_LATIN_RE.findall(t))


def _tokens(text, min_latin=3):
    """相关性抽样用词面 token：长度≥min_latin 的拉丁词 + CJK 二元组。"""
    t = str(text or "").lower()
    toks = {w for w in _LATIN_RE.findall(t) if len(w) >= min_latin}
    cjk = "".join(_CJK_RE.findall(t))
    toks.update(cjk[i:i + 2] for i in range(len(cjk) - 1))
    return toks


def _norm_bullets(raw):
    """bullets 归一化为 [{'text','level'}]（兼容 str 条目，参考 norm_b）。"""
    out = []
    for b in raw or []:
        if isinstance(b, str):
            out.append({"text": b, "level": 0})
        elif isinstance(b, dict):
            try:
                lv = int(b.get("level", 0) or 0)
            except (TypeError, ValueError):
                lv = 0
            out.append({"text": str(b.get("text", "") or ""), "level": max(lv, 0)})
        else:
            out.append({"text": str(b), "level": 0})
    return out


def _slide_id(sl, idx):
    if isinstance(sl, dict):
        sid = str(sl.get("id", "") or "").strip()
        if sid:
            return sid
    return "slide-%d" % idx


def _role_of(sl):
    if not isinstance(sl, dict):
        return ""
    return str(sl.get("role", "") or "").strip().lower()


def _version_key(v):
    """版本号 -> 数字元组（'1.2.0' -> (1,2,0)）；无法解析返回 None。"""
    parts = re.findall(r"\d+", str(v))
    return tuple(int(p) for p in parts) if parts else None


def _ref_variants(rid):
    """引用编号 -> 在原文中的合法写法集合（按编号头部限定种类，避免 Fig 误配 Table）。

    'Fig. 1'  -> fig.1/fig1/figure1/图1；'式(1)' -> 式(1)/式（1）/eq.(1)/...
    复用 paper2slides ref_grounded 的 squash 子串思想。
    """
    sq = _squash(rid)
    m = re.search(r"\d+", sq)
    if not m:
        return {sq}
    n = str(int(m.group()))
    head = sq[:m.start()]
    if any(k in head for k in ("fig", "图")):
        pats = ("fig.%s", "fig%s", "figure%s", "图%s")
    elif any(k in head for k in ("tab", "表")):
        pats = ("table%s", "tab.%s", "tab%s", "表%s")
    elif any(k in head for k in ("式", "eq")):
        pats = ("式(%s)", "式（%s）", "eq.(%s)", "eq(%s)", "equation(%s)")
    elif any(k in head for k in ("sec", "节", "章")):
        pats = ("sec.%s", "sec%s", "section%s", "第%s节", "第%s章")
    else:
        pats = ("%s",)
    out = {sq}
    out.update(p % n for p in pats)
    return out


# ------------------------------------------------------------------ 输入装载（裸异常隔离）

def _pick_path(ns, attr, what):
    p = getattr(ns, attr, None)
    if not p:
        paths = list(getattr(ns, "paths", None) or [])
        p = paths[0] if paths else None
    if not p:
        fail_command("INPUT_NOT_FOUND",
                     "no %s given (use --%s or a positional path)" % (what, attr),
                     {"field": attr})
    return p


def _read_text(path, required=True):
    if not path:
        if required:
            fail_command("INPUT_NOT_FOUND", "no paper text given (use --paper)",
                         {"field": "paper"})
        return None
    if not os.path.exists(path):
        if required:
            fail_command("INPUT_NOT_FOUND", "%s does not exist" % path, {"path": path})
        return None
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (path, exc), {"path": path})
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        fail_command("ENCODING_UNKNOWN", "%s is not valid UTF-8" % path, {"path": path})


def _load_deck(ns):
    path = _pick_path(ns, "deck", "deck JSON")
    data = read_json(path)  # read_json 内部已把缺文件/坏 JSON 变成 FigkitError
    if not isinstance(data, dict) or not isinstance(data.get("slides"), list):
        fail_command("DECK_INVALID",
                     "%s must be a JSON object with a 'slides' array" % path,
                     {"path": path})
    env_note_inputs = {"deck": path, "deck_sha256": sha256_file(path)}
    return path, data, env_note_inputs


def _load_versions(ns):
    path = _pick_path(ns, "versions", "version history JSON")
    data = read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("versions"), list):
        fail_command("VERSIONS_INVALID",
                     "%s must be a JSON object with a 'versions' array" % path,
                     {"path": path})
    return path, data


def _write_out(env, ns):
    """报告落盘惯例：--out 指定时写 env 快照 JSON 并 bind_artifact。"""
    out = getattr(ns, "out", None)
    if not out:
        return
    path = out
    if os.path.isdir(path):
        path = os.path.join(path, "%s_report.json" % env.get("command", "report"))
    parent = os.path.dirname(os.path.abspath(path))

    def _dump():
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(env, fh, ensure_ascii=False, indent=2)

    try:
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        _dump()
    except OSError as exc:
        fail_command("OUT_UNWRITABLE", "cannot write %s: %s" % (path, exc),
                     {"path": path})
    bind_artifact(env, path, must_exist=True)
    env.setdefault("metrics", {})["report_path"] = path
    try:
        _dump()  # 二次落盘：让盘上快照带上自身的 artifacts/sha256 绑定
    except OSError as exc:
        fail_command("OUT_UNWRITABLE", "cannot write %s: %s" % (path, exc),
                     {"path": path})


# ================================================================== D1-1 storyline

def cmd_storyline(env, ns):
    """叙事骨架：角色齐全/合法、主结论页标记、结论-证据页序、标题-论文相关性抽样。"""
    _, deck, inputs = _load_deck(ns)
    paper_path = getattr(ns, "paper", None)
    paper = _read_text(paper_path, required=False)
    slides = deck["slides"]
    env["metrics"]["inputs"] = inputs
    env["metrics"]["slide_count"] = len(slides)
    env["metrics"]["roles_required"] = list(REQUIRED_ROLES)

    role_counts = {}
    first_idx = {}
    for i, sl in enumerate(slides, 1):
        sid = _slide_id(sl, i)
        role = _role_of(sl)
        if role not in ROLES:
            add_violation(env, "ROLE_INVALID", target=sid,
                          expected="|".join(ROLES), actual=role or "<missing>",
                          locator="slides[%d].role" % (i - 1))
            role = "other"
        role_counts[role] = role_counts.get(role, 0) + 1
        first_idx.setdefault(role, i)

    missing = [r for r in REQUIRED_ROLES if role_counts.get(r, 0) == 0]
    if missing:
        add_violation(env, "ROLE_MISSING", target="deck",
                      expected="each of %s present >=1" % ",".join(REQUIRED_ROLES),
                      actual="missing: %s" % ",".join(missing),
                      locator="slides")

    # 主结论页标记：conclusion 角色页必须 claim 非空（support 页 claim 空不拦）
    for i, sl in enumerate(slides, 1):
        if not isinstance(sl, dict):
            continue
        if _role_of(sl) == "conclusion" and not str(sl.get("claim", "") or "").strip():
            add_violation(env, "MAIN_UNMARKED", target=_slide_id(sl, i),
                          expected="conclusion slide carries the non-empty main claim",
                          actual="claim missing/empty",
                          locator="slides[%d].claim" % (i - 1))

    # 页序：首个 conclusion 不应早于首个 evidence（叙事启发式 → unchecked）
    if "conclusion" in first_idx and "evidence" in first_idx:
        if first_idx["conclusion"] < first_idx["evidence"]:
            mark_unchecked(env, "ORDER_ANOMALY",
                           "first conclusion slide #%d precedes first evidence slide "
                           "#%d; heuristic check, verify the narrative is intentional"
                           % (first_idx["conclusion"], first_idx["evidence"]))

    # 标题-论文相关性抽样（词面重叠，极低 → unchecked）
    if paper is None:
        mark_unchecked(env, "TITLE_PAPER_RELEVANCE",
                       "--paper not given; title-vs-paper relevance not sampled")
    else:
        vocab = _tokens(paper)
        ratios = []
        for i, sl in enumerate(slides, 1):
            if not isinstance(sl, dict):
                continue
            toks = _tokens(sl.get("title", ""))
            if len(toks) < 2:
                continue
            ratio = sum(1 for t in toks if t in vocab) / float(len(toks))
            ratios.append({"id": _slide_id(sl, i), "overlap": round(ratio, 3)})
            if ratio <= TITLE_OVERLAP_FLOOR:
                mark_unchecked(env, "TITLE_PAPER_MISMATCH",
                               "slide %s title token overlap with paper = %.3f "
                               "(<= %.2f); heuristic, verify relevance manually"
                               % (_slide_id(sl, i), ratio, TITLE_OVERLAP_FLOOR))
        env["metrics"]["title_paper_overlap"] = ratios

    env["metrics"]["role_counts"] = role_counts
    env["metrics"]["first_role_index"] = first_idx
    env["next_actions"].append(
        "ROLE_MISSING/ROLE_INVALID 命中：修正 slides[].role 或补齐 problem/method/"
        "evidence/conclusion 角色页后重跑 storyline 复验。")
    env["next_actions"].append(
        "MAIN_UNMARKED 命中：在 conclusion 页填写主结论 claim（support 页可空）。")
    env["next_actions"].append(
        "unchecked 项（页序/标题相关性为启发式）：人工目检确认后在审稿记录中销项。")
    _write_out(env, ns)


# ================================================================== D1-2 density

def cmd_density(env, ns):
    """页密度：bullets 数/词数/缩进层级/claim|title 非空 + 逐页分布 metrics。"""
    _, deck, inputs = _load_deck(ns)
    max_bullets = getattr(ns, "max_bullets", None) or DEFAULT_MAX_BULLETS
    max_words = getattr(ns, "max_words", None) or DEFAULT_MAX_WORDS
    max_bullets, max_words = int(max_bullets), int(max_words)
    slides = deck["slides"]
    env["metrics"]["inputs"] = inputs
    env["metrics"]["thresholds"] = {
        "max_bullets": max_bullets, "max_words": max_words,
        "max_bullet_level": MAX_BULLET_LEVEL,
        "defaults": {"max_bullets": DEFAULT_MAX_BULLETS,
                     "max_words": DEFAULT_MAX_WORDS},
        "word_count_rule": "CJK 单字=1 词, 拉丁/数字 token=1 词",
    }

    per = []
    for i, sl in enumerate(slides, 1):
        sid = _slide_id(sl, i)
        loc = "slides[%d]" % (i - 1)
        sl = sl if isinstance(sl, dict) else {}
        bullets = _norm_bullets(sl.get("bullets"))
        title = str(sl.get("title", "") or "")
        nb = len(bullets)
        if nb > max_bullets:
            add_violation(env, "DENSITY_OVERLOAD", target=sid,
                          expected="<= %d bullets" % max_bullets, actual=nb,
                          locator=loc + ".bullets")
        computed = _word_count(title) + sum(_word_count(b["text"]) for b in bullets)
        declared = sl.get("word_count")
        declared = int(declared) if isinstance(declared, (int, float)) \
            and not isinstance(declared, bool) else None
        worst = max(computed, declared or 0)
        if worst > max_words:
            add_violation(env, "WORD_OVERFLOW", target=sid,
                          expected="<= %d words" % max_words,
                          actual={"computed": computed, "declared": declared},
                          locator=loc + ".bullets")
        lv = max([b["level"] for b in bullets], default=0)
        if lv > MAX_BULLET_LEVEL:
            add_violation(env, "LEVEL_TOO_DEEP", target=sid,
                          expected="bullet level <= %d" % MAX_BULLET_LEVEL,
                          actual=lv, locator=loc + ".bullets")
        if not str(sl.get("claim", "") or "").strip() and not title.strip():
            add_violation(env, "CLAIM_MISSING", target=sid,
                          expected="non-empty claim or title", actual="both empty",
                          locator=loc)
        per.append({"id": sid, "bullets": nb, "words_computed": computed,
                    "words_declared": declared, "max_level": lv})

    bl = [p["bullets"] for p in per]
    wd = [p["words_computed"] for p in per]
    env["metrics"]["per_slide"] = per
    env["metrics"]["bullets_dist"] = {
        "min": min(bl) if bl else 0, "max": max(bl) if bl else 0,
        "mean": round(sum(bl) / len(bl), 2) if bl else 0}
    env["metrics"]["words_dist"] = {
        "min": min(wd) if wd else 0, "max": max(wd) if wd else 0,
        "mean": round(sum(wd) / len(wd), 2) if wd else 0}
    env["next_actions"].append(
        "DENSITY_OVERLOAD/WORD_OVERFLOW 命中：拆分要点到多页或移入演讲备注"
        "（阈值 --max-bullets/--max-words，默认 %d/%d）后重跑 density。"
        % (DEFAULT_MAX_BULLETS, DEFAULT_MAX_WORDS))
    env["next_actions"].append(
        "LEVEL_TOO_DEEP/CLAIM_MISSING 命中：压平缩进到 level<=2；每页补 claim 或 title。")
    _write_out(env, ns)


# ================================================================== D2-1 figref

def cmd_figref(env, ns):
    """图表证据：引用编号回原文、locator、单位保留、重绘依据、跨页 caption 一致。"""
    _, deck, inputs = _load_deck(ns)
    paper_path = _pick_path(ns, "paper", "paper text")
    paper = _read_text(paper_path, required=True)
    pflat = _squash(paper)
    slides = deck["slides"]
    env["metrics"]["inputs"] = dict(inputs, paper=paper_path,
                                    paper_sha256=sha256_file(paper_path))

    n_refs = 0
    captions = {}  # squash(id) -> (first_sid, first_nonempty_caption)
    for i, sl in enumerate(slides, 1):
        sid = _slide_id(sl, i)
        refs = sl.get("refs") if isinstance(sl, dict) else None
        for j, ref in enumerate(refs or [], 0):
            if not isinstance(ref, dict):
                ref = {"id": str(ref)}
            n_refs += 1
            loc = "slides[%d].refs[%d]" % (i - 1, j)
            rid = str(ref.get("id", "") or "").strip()
            # ① 引用编号须在 paper 文本中出现
            if not rid:
                add_violation(env, "REF_NOT_IN_PAPER", target=sid,
                              expected="non-empty ref id present in paper",
                              actual="<empty id>", locator=loc)
            elif not any(v in pflat for v in _ref_variants(rid)):
                add_violation(env, "REF_NOT_IN_PAPER", target=sid,
                              expected="ref id appears verbatim in paper text",
                              actual=rid, locator=loc)
            # ② locator（页/节）缺失 → unchecked
            if not str(ref.get("locator", "") or "").strip():
                mark_unchecked(env, "REF_NO_LOCATOR",
                               "slide %s ref '%s' has no locator (page/section); "
                               "add one so reviewers can trace it" % (sid, rid or "?"))
            # ③ 数据/图表引用须带单位（unit 字段或文本含数字+单位）
            kind = str(ref.get("kind", "") or "").strip().lower()
            if kind in ("figure", "table", "data"):
                unit = str(ref.get("unit", "") or "").strip()
                ctx = "%s %s" % (ref.get("caption", "") or "",
                                 ref.get("locator", "") or "")
                if not unit and not UNIT_AFTER_NUM_RE.search(ctx):
                    mark_unchecked(env, "UNIT_DROPPED",
                                   "slide %s %s ref '%s' carries no unit (unit field "
                                   "and caption/locator text both lack one); verify "
                                   "quantitative claims keep their units"
                                   % (sid, kind, rid or "?"))
            # ④ 重绘图必须给依据
            if ref.get("redrawn") is True and not str(ref.get("basis", "") or "").strip():
                add_violation(env, "REDRAW_NO_BASIS", target=sid,
                              expected="redrawn:true requires basis (redraw source)",
                              actual="basis missing/empty", locator=loc)
            # ⑤ 同一 id 跨页 caption 一致（仅比较非空 caption）
            cap = str(ref.get("caption", "") or "").strip()
            if rid and cap:
                key = _squash(rid)
                if key in captions and captions[key][1] != cap:
                    add_violation(env, "CAPTION_INCONSISTENT", target=sid,
                                  expected="caption of '%s' as on slide %s: %r"
                                           % (rid, captions[key][0], captions[key][1]),
                                  actual=cap, locator=loc)
                else:
                    captions.setdefault(key, (sid, cap))

    env["metrics"]["refs_checked"] = n_refs
    env["metrics"]["distinct_ref_ids"] = len(captions)
    env["next_actions"].append(
        "REF_NOT_IN_PAPER 命中：引用编号必须逐字来自论文（禁止虚构 Fig./Table/式 "
        "编号）；REDRAW_NO_BASIS 命中：补 basis 说明重绘依据后重跑 figref。")
    env["next_actions"].append(
        "REF_NO_LOCATOR/UNIT_DROPPED 为 unchecked：人工补页/节定位与单位后销项。")
    _write_out(env, ns)


# ================================================================== D2-2 notes

def cmd_notes(env, ns):
    """讲稿：逐页非空、不复述页面文字、非末页有过渡 + 逐页 notes 词数 metrics。"""
    _, deck, inputs = _load_deck(ns)
    slides = deck["slides"]
    env["metrics"]["inputs"] = inputs
    env["metrics"]["thresholds"] = {"duplicate_similarity": DUP_SIM_THRESHOLD,
                                    "rule": "max(bigram Jaccard, difflib ratio)"}
    n = len(slides)
    per = []
    for i, sl in enumerate(slides, 1):
        sid = _slide_id(sl, i)
        loc = "slides[%d].notes" % (i - 1)
        sl = sl if isinstance(sl, dict) else {}
        notes = str(sl.get("notes", "") or "").strip()
        title = str(sl.get("title", "") or "")
        page_text = (title + " " + " ".join(b["text"]
                                            for b in _norm_bullets(sl.get("bullets")))).strip()
        # ① notes 非空
        if not notes:
            add_violation(env, "NOTES_MISSING", target=sid,
                          expected="non-empty speaker notes", actual="empty",
                          locator=loc)
        elif page_text:
            jac = _jaccard(_bigrams(notes), _bigrams(page_text))
            ratio = difflib.SequenceMatcher(None, notes, page_text).ratio()
            sim = max(jac, ratio)
            # ② notes 不得复述页面文字
            if sim > DUP_SIM_THRESHOLD:
                add_violation(env, "NOTES_DUPLICATE_SLIDE", target=sid,
                              expected="notes add speaker value beyond slide text "
                                       "(similarity <= %.2f)" % DUP_SIM_THRESHOLD,
                              actual="similarity=%.3f" % sim, locator=loc)
        # ③ 非末页 transition 非空（unchecked 级）
        if i < n and not str(sl.get("transition", "") or "").strip():
            mark_unchecked(env, "TRANSITION_MISSING",
                           "slide %s is not the last slide but has an empty "
                           "transition" % sid)
        per.append({"id": sid, "notes_words": _word_count(notes)})

    ws = [p["notes_words"] for p in per]
    env["metrics"]["notes_words"] = per
    env["metrics"]["notes_words_dist"] = {
        "min": min(ws) if ws else 0, "max": max(ws) if ws else 0,
        "mean": round(sum(ws) / len(ws), 2) if ws else 0}
    env["next_actions"].append(
        "NOTES_MISSING/NOTES_DUPLICATE_SLIDE 命中：为每页写讲者备注（过渡/强调点/"
        "备询补充），不复述页面文字（相似度阈值 %.2f），重跑 notes 复验。"
        % DUP_SIM_THRESHOLD)
    env["next_actions"].append(
        "TRANSITION_MISSING 为 unchecked：非末页补一句到下一页的过渡语后人工销项。")
    _write_out(env, ns)


# ================================================================== D2-3 iterate

def cmd_iterate(env, ns):
    """版本史：changelog 完整、版本单调递增、rollback_to 有效、相邻 diff 非空。"""
    path, data = _load_versions(ns)
    vers = data["versions"]
    env["metrics"]["inputs"] = {"versions": path,
                                "versions_sha256": sha256_file(path)}
    env["metrics"]["version_count"] = len(vers)

    seen_str, seen_key = set(), set()
    parsed_seq = []  # [(key, label)] 仅含可解析版本，保序
    for idx, v in enumerate(vers):
        v = v if isinstance(v, dict) else {}
        vid = v.get("version")
        label = "v%s" % vid
        # ① changelog.what/why 非空
        cl = v.get("changelog") if isinstance(v.get("changelog"), dict) else {}
        what = str((cl or {}).get("what", "") or "").strip()
        why = str((cl or {}).get("why", "") or "").strip()
        if not what or not why:
            add_violation(env, "CHANGELOG_MISSING", target=label,
                          expected="changelog.what and changelog.why both non-empty",
                          actual={"what": what or "<empty>", "why": why or "<empty>"},
                          locator="versions[%d].changelog" % idx)
        # ② 版本号可解析并保序（不可解析 → unchecked，不黑箱）
        key = _version_key(vid)
        if key is None:
            mark_unchecked(env, "VERSION_UNPARSEABLE",
                           "version %r has no numeric parts; skipped in monotonic "
                           "check" % vid)
        else:
            parsed_seq.append((key, label))
            seen_key.add(key)
        seen_str.add(str(vid))

    for (ka, la), (kb, lb) in zip(parsed_seq, parsed_seq[1:]):
        if kb <= ka:
            add_violation(env, "VERSION_ORDER_BROKEN", target=lb,
                          expected="strictly greater than previous %s" % la,
                          actual="not increasing", locator="versions")

    # ③ rollback_to 指向存在的版本号
    for idx, v in enumerate(vers):
        v = v if isinstance(v, dict) else {}
        rb = v.get("rollback_to")
        if rb is None:
            continue
        if str(rb) not in seen_str and _version_key(rb) not in seen_key:
            add_violation(env, "ROLLBACK_BROKEN", target="v%s" % v.get("version"),
                          expected="rollback_to points to an existing version %s"
                                   % sorted(seen_str),
                          actual=rb, locator="versions[%d].rollback_to" % idx)

    # ④ 相邻版本 diff_summary 非空（unchecked 级）
    for idx in range(1, len(vers)):
        v = vers[idx] if isinstance(vers[idx], dict) else {}
        if not str(v.get("diff_summary", "") or "").strip():
            mark_unchecked(env, "DIFF_MISSING",
                           "version %s has empty diff_summary vs the previous "
                           "version" % v.get("version"))

    env["next_actions"].append(
        "CHANGELOG_MISSING 命中：为每轮版本补 changelog.what（改了什么）与 "
        "changelog.why（为什么改）；ROLLBACK_BROKEN 命中：rollback_to 必须指向 "
        "已存在的版本号。")
    env["next_actions"].append(
        "DIFF_MISSING 为 unchecked：为相邻版本补 diff_summary（相对上一版的差异 "
        "摘要）后人工销项。")
    _write_out(env, ns)
