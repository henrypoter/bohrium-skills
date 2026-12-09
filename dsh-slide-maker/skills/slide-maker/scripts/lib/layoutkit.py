#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""layoutkit.py — slide-maker D3 模板与版面内核（纯 Python 3 标准库）。

子命令（签名固定 (env, ns)，就地填 env，绝不 finalize/exit）：
  template  逐页对 theme：版式合法性 / 标题长度上限 / 字号阶梯 / 主题色 / 页脚必需
  batch     整册一致性：页码连续 / 同版式字号一致 / 标题位置漂移 / 模板化页脚一致
  figfit    图适配：宽高比变形 / Fig. N 引用与声明编号对账 / 尺寸合法性

复用来源：competition-p5/dec-slides-q2/submission/scripts/deck_tool.py
  - 页脚页码整串模式 PNUM 家族（第N页/共M页/Page i/j/p. i）→ _FOOTER_PNUM
  - 图片宽高比偏差公式 _dev: |disp/orig − 1|（居中裁切语义）→ _aspect_dev

铁律：纯标准库；绝不裸异常（输入问题一律 FigkitError）；每条命中带 slide/figure id；
阈值全部做成本模块常量；颜色/位置/页脚为启发式项，命中记 unchecked 级（不翻转
status 为 violation），由人工复核；env['next_actions'] 写人工接管步骤。
"""
import json
import os
import re

from .envelope import (FigkitError, add_violation, bind_artifact,  # noqa: F401
                       fail_command, mark_unchecked, read_json, sha256_file)

MODULE_VERSION = "1.0.0"

# ---------------------------------------------------------------- 阈值常量
ASPECT_TOL = 0.05               # 宽高比相对偏差容忍（deck_tool._dev 同口径的 5%）
TITLE_Y_VAR_THRESHOLD_PT = 2.0  # 跨页 title_y 总体方差阈值（pt^2，题面默认 2.0pt）
TITLE_DRIFT_MIN_PAGES = 3       # 标题位置漂移判定所需最少样本页数
DIM_KEYS = ("orig_w", "orig_h", "disp_w", "disp_h")

# 页脚页码模式（复用 deck_tool.py PNUM：整串页码/分数页码/裸尾号 → '#'）
_FOOTER_PNUM = re.compile(
    r"第\s*\d+\s*页|共\s*\d+\s*页"
    r"|(?:page|p\.)\s*\d+(?:\s*(?:of|/|／)\s*\d+)?"
    r"|\b\d+\s*[/／]\s*(?:共\s*)?\d+\b"
    r"|(?<=\D)\d+\s*$",
    re.IGNORECASE)

# 正文/备注中的图引用："Fig. 3" / "fig 3" / "Figure 3" / "图 3"
_FIGREF = re.compile(r"\bfig(?:ure)?\.?\s*#?\s*(\d+)|图\s*(\d+)", re.IGNORECASE)

_WS = re.compile(r"\s+")


# ================================================================ 输入与落盘

def _load_deck(ns):
    path = getattr(ns, "deck", None)
    if not path:
        fail_command("MISSING_INPUT", "需要 --deck <deck.json>", {"field": "deck"})
    deck = read_json(path)
    if not isinstance(deck, dict) or not isinstance(deck.get("slides"), list):
        fail_command("DECK_INVALID",
                     "deck.json 须为 {slides: [...]} 结构: %s" % path,
                     {"path": path})
    if not deck["slides"]:
        fail_command("DECK_EMPTY", "deck.json 的 slides 为空，无页面可校验",
                     {"path": path})
    return deck["slides"]


def _load_theme(ns):
    path = getattr(ns, "theme", None)
    if not path:
        fail_command("MISSING_INPUT", "需要 --theme <theme.json>", {"field": "theme"})
    theme = read_json(path)
    if not isinstance(theme, dict):
        fail_command("THEME_INVALID", "theme.json 须为 JSON 对象: %s" % path,
                     {"path": path})
    if not isinstance(theme.get("layouts"), list) or not theme["layouts"]:
        fail_command("THEME_INVALID",
                     "theme.layouts 缺失或不是非空列表: %s" % path,
                     {"path": path})
    return theme


def _write_out(env, ns):
    """--out 指定时把 env 快照 JSON 写盘并 bind_artifact（报告落盘惯例）。

    --out 为目录时写入 <command>-report.json；未给 --out 但给 --outdir 时同理。
    """
    out, outdir = getattr(ns, "out", None), getattr(ns, "outdir", None)
    path = None
    if out:
        path = out
        if os.path.isdir(path):
            path = os.path.join(path, "%s-report.json" % env["command"])
    elif outdir:
        try:
            os.makedirs(outdir, exist_ok=True)
        except OSError as exc:
            fail_command("OUT_UNWRITABLE", "无法创建输出目录 %s: %s" % (outdir, exc),
                         {"path": outdir})
        path = os.path.join(outdir, "%s-report.json" % env["command"])
    if not path:
        return None
    snap = json.loads(json.dumps(env, ensure_ascii=False))  # 快照：此后 bind 不回写
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(snap, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        fail_command("OUT_UNWRITABLE", "无法写入报告 %s: %s" % (path, exc),
                     {"path": path})
    bind_artifact(env, path, must_exist=False)
    return path


def _act(env, text):
    if text not in env["next_actions"]:
        env["next_actions"].append(text)


def _sid(slide, i):
    return str(slide.get("id") or "slide#%d" % i)


def _num(v):
    """尽力解析有限数值；失败返回 None（不做静默置零）。"""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


# ================================================================ template

def cmd_template(env, ns):
    """逐页 theme 合规：LAYOUT_UNKNOWN / PLACEHOLDER_OVERFLOW /
    FONT_SIZE_OUT_OF_SCALE（硬违例）；COLOR_NOT_IN_PALETTE /
    FOOTER_MISSING（启发式，unchecked 级）。"""
    theme = _load_theme(ns)
    slides = _load_deck(ns)
    bind_artifact(env, ns.deck)
    bind_artifact(env, ns.theme)

    layout_set = {str(x) for x in theme["layouts"]}
    max_chars = _num(theme.get("max_title_chars"))
    fscale = theme.get("font_scale") if isinstance(theme.get("font_scale"), dict) else {}
    palette = theme.get("palette")
    pal_norm = ({str(c).strip().lower() for c in palette}
                if isinstance(palette, list) else None)
    footer_required = bool(theme.get("footer_required", False))
    if pal_norm is None:
        mark_unchecked(env, "COLOR_NOT_IN_PALETTE",
                       "theme.palette 缺失，颜色检查整项跳过（启发式项，需人工核对）")
    if max_chars is None:
        mark_unchecked(env, "PLACEHOLDER_OVERFLOW",
                       "theme.max_title_chars 缺失，标题长度检查整项跳过")

    layouts_used, title_lens, fonts_seen = {}, [], {"title": [], "body": []}
    for i, slide in enumerate(slides, 1):
        sid = _sid(slide, i)
        loc = "slides[%d]" % (i - 1)

        # ① 版式合法性
        layout = str(slide.get("layout", ""))
        layouts_used[layout] = layouts_used.get(layout, 0) + 1
        if layout not in layout_set:
            add_violation(env, "LAYOUT_UNKNOWN", target=sid, locator=loc,
                          expected="one of %s" % sorted(layout_set), actual=layout)
            _act(env, "slide %s：版式 %r 不在 theme.layouts，改用已声明版式或先在 "
                      "theme 中注册，再重跑 template" % (sid, layout))

        # ② 标题长度（title_chars 优先，缺省按 title 实算字符数）
        if max_chars is not None:
            tchars = _num(slide.get("title_chars"))
            if tchars is None:
                tchars = float(len(str(slide.get("title", ""))))
            title_lens.append(tchars)
            if tchars > max_chars:
                add_violation(env, "PLACEHOLDER_OVERFLOW", target=sid, locator=loc,
                              expected="<= %d chars" % int(max_chars),
                              actual=int(tchars),
                              field="title")
                _act(env, "slide %s：标题 %d 字超上限 %d，缩写或拆页后重跑 template"
                          % (sid, int(tchars), int(max_chars)))

        # ③ 字号阶梯（fonts.title/body 落在 theme.font_scale 区间）
        fonts = slide.get("fonts") if isinstance(slide.get("fonts"), dict) else {}
        for role in ("title", "body"):
            rng = fscale.get(role)
            if not (isinstance(rng, (list, tuple)) and len(rng) == 2):
                continue
            lo, hi = _num(rng[0]), _num(rng[1])
            if lo is None or hi is None:
                continue
            v = _num(fonts.get(role))
            if v is None:
                mark_unchecked(env, "FONT_SIZE_OUT_OF_SCALE slide=%s" % sid,
                               "fonts.%s 缺失或非数值，无法核对阶梯（启发式留痕）" % role)
                continue
            fonts_seen[role].append(v)
            if not lo <= v <= hi:
                add_violation(env, "FONT_SIZE_OUT_OF_SCALE", target=sid, locator=loc,
                              expected="%.4g..%.4g pt" % (lo, hi), actual=v,
                              field="fonts.%s" % role)
                _act(env, "slide %s：fonts.%s=%.4gpt 越出阶梯 %.4g..%.4g，"
                          "改回区间值后重跑 template" % (sid, role, v, lo, hi))

        # ④ 主题色（启发式：色值拼写/透明度差异，unchecked 级）
        if pal_norm is not None:
            for c in slide.get("colors") or []:
                cn = str(c).strip().lower()
                if cn not in pal_norm:
                    mark_unchecked(env,
                                   "COLOR_NOT_IN_PALETTE slide=%s color=%s" % (sid, c),
                                   "色值不在 theme.palette；启发式项，人工确认是否为 "
                                   "有意强调色或拼写差异")

        # ⑤ 页脚必需（启发式：footer 字段空白，unchecked 级）
        if footer_required:
            foot = slide.get("footer")
            if foot is None or not str(foot).strip():
                mark_unchecked(env, "FOOTER_MISSING slide=%s" % sid,
                               "theme.footer_required=true 而该页 footer 为空；"
                               "启发式项，人工确认是否由母版页脚兜底")

    env["metrics"].update({
        "slides": len(slides),
        "layouts_used": layouts_used,
        "title_chars_range": ([min(title_lens), max(title_lens)]
                              if title_lens else None),
        "font_sizes_seen": {r: sorted(set(v)) for r, v in fonts_seen.items()},
        "theme": {"layouts": sorted(layout_set),
                  "max_title_chars": max_chars,
                  "palette_size": len(pal_norm) if pal_norm is not None else None,
                  "footer_required": footer_required},
        "thresholds": {"module": "layoutkit", "version": MODULE_VERSION},
    })
    if env["violations"]:
        _act(env, "逐条按 target(slide id) 修正后重跑 template；unchecked 项由人工 "
                  "复核（颜色/页脚为启发式判定，不阻断通过）")
    _write_out(env, ns)


# ================================================================ batch

def _norm_footer(text):
    """模板化页脚归一：页码整串/分数页码/裸尾号 → '#'，压缩空白，小写。"""
    t = _FOOTER_PNUM.sub("#", str(text))
    return _WS.sub(" ", t).strip().lower()


def cmd_batch(env, ns):
    """整册一致性：PAGE_NUMBER_GAP / PAGE_NUMBER_DUP / FONT_INCONSISTENT
    （硬违例）；TITLE_POS_DRIFT / FOOTER_INCONSISTENT（启发式，unchecked 级）。"""
    slides = _load_deck(ns)
    bind_artifact(env, ns.deck)
    n = len(slides)

    # ① 页码连续（1..N 无缺/重号）
    nums, by_num = [], {}
    for i, s in enumerate(slides, 1):
        sid = _sid(s, i)
        pn = _num(s.get("page_number"))
        if pn is None or pn != int(pn):
            mark_unchecked(env, "PAGE_NUMBER_MISSING slide=%s" % sid,
                           "page_number 缺失或非整数，未纳入连续性检查")
            continue
        pn = int(pn)
        nums.append(pn)
        by_num.setdefault(pn, []).append(sid)
    for pn, sids in sorted(by_num.items()):
        if len(sids) > 1:
            add_violation(env, "PAGE_NUMBER_DUP", target=",".join(sids),
                          expected="page_number %d 唯一" % pn,
                          actual="%d 页共用" % len(sids))
            _act(env, "页码 %d 被 %s 共用：重排为 1..%d 唯一连续后重跑 batch"
                      % (pn, "/".join(sids), n))
    missing = [k for k in range(1, n + 1) if k not in by_num]
    if missing:
        add_violation(env, "PAGE_NUMBER_GAP",
                      target=",".join(_sid(s, i) for i, s in enumerate(slides, 1)),
                      expected="1..%d 连续无缺" % n,
                      actual="缺号 %s" % missing)
        _act(env, "页码缺号 %s：按 1..%d 连续重编后重跑 batch" % (missing, n))

    # ② 同版式页面 fonts.title 一致
    by_layout = {}
    for i, s in enumerate(slides, 1):
        fonts = s.get("fonts") if isinstance(s.get("fonts"), dict) else {}
        v = _num(fonts.get("title"))
        if v is None:
            continue
        lay = str(s.get("layout", ""))
        by_layout.setdefault(lay, []).append((_sid(s, i), v))
    font_dist = {}
    for lay, items in sorted(by_layout.items()):
        sizes = sorted({v for _, v in items})
        for _, v in items:
            font_dist[v] = font_dist.get(v, 0) + 1
        if len(sizes) > 1:
            offenders = ["%s=%.4gpt" % (sid, v) for sid, v in items]
            add_violation(env, "FONT_INCONSISTENT", target=lay,
                          expected="同版式 fonts.title 唯一",
                          actual="; ".join(offenders))
            _act(env, "版式 %r 的标题字号不统一（%s）：统一后重跑 batch"
                      % (lay, "; ".join(offenders)))

    # ③ 标题位置漂移（≥3 页才判定；启发式，unchecked 级）
    ys = [(_sid(s, i), _num(s.get("title_y")))
          for i, s in enumerate(slides, 1)]
    ys = [(sid, y) for sid, y in ys if y is not None]
    title_y_metric = None
    if len(ys) >= TITLE_DRIFT_MIN_PAGES:
        vals = [y for _, y in ys]
        mean = sum(vals) / len(vals)
        var = sum((y - mean) ** 2 for y in vals) / len(vals)  # 总体方差
        title_y_metric = {"n": len(vals), "mean": round(mean, 4),
                          "var": round(var, 4),
                          "range": [min(vals), max(vals)],
                          "threshold_var": TITLE_Y_VAR_THRESHOLD_PT}
        if var > TITLE_Y_VAR_THRESHOLD_PT:
            mark_unchecked(env,
                           "TITLE_POS_DRIFT slides=%s"
                           % ",".join(sid for sid, _ in ys),
                           "title_y 总体方差 %.4f > 阈值 %.4f pt^2（范围 %.4g..%.4g）；"
                           "启发式项，人工确认是否为有意分层排版"
                           % (var, TITLE_Y_VAR_THRESHOLD_PT, min(vals), max(vals)))
            _act(env, "title_y 跨页漂移（方差 %.4f）：人工核对标题占位符位置，"
                      "统一后重跑 batch" % var)
    elif ys:
        mark_unchecked(env, "TITLE_POS_DRIFT",
                       "仅 %d 页提供 title_y（<%d），不足以判定漂移"
                       % (len(ys), TITLE_DRIFT_MIN_PAGES))

    # ④ 模板化页脚一致（忽略页码占位；启发式，unchecked 级）
    foot_norm = {}
    for i, s in enumerate(slides, 1):
        foot = s.get("footer")
        if foot is None or not str(foot).strip():
            continue
        foot_norm.setdefault(_norm_footer(foot), []).append(_sid(s, i))
    footer_metric = {"normalized_variants": len(foot_norm),
                     "pages_with_footer": sum(len(v) for v in foot_norm.values())}
    if len(foot_norm) > 1:
        variants = ["%r: %s" % (k, "/".join(v)) for k, v in sorted(foot_norm.items())]
        mark_unchecked(env, "FOOTER_INCONSISTENT variants=%d" % len(foot_norm),
                       "归一化（去页码占位）后页脚仍有 %d 种：%s；启发式项，"
                       "人工确认是否为有意分区页脚"
                       % (len(foot_norm), "; ".join(variants)))
        _act(env, "页脚文本跨页不一致（归一化后 %d 种）：人工核对模板页脚，"
                  "统一后重跑 batch" % len(foot_norm))

    # ⑤ metrics：页数 / 字号分布 / 位置范围
    env["metrics"].update({
        "slides": n,
        "page_numbers": sorted(nums),
        "page_numbers_missing_from_1_to_N": missing,
        "title_font_size_distribution": {"%.4g" % k: v
                                         for k, v in sorted(font_dist.items())},
        "title_y": title_y_metric,
        "footer": footer_metric,
        "thresholds": {"title_y_var_pt": TITLE_Y_VAR_THRESHOLD_PT,
                       "title_drift_min_pages": TITLE_DRIFT_MIN_PAGES},
    })
    if env["violations"]:
        _act(env, "逐条按 target(slide id/版式) 修正后重跑 batch；unchecked 项由 "
                  "人工复核（位置/页脚为启发式判定，不阻断通过）")
    _write_out(env, ns)


# ================================================================ figfit

def _aspect_dev(disp_w, disp_h, orig_w, orig_h):
    """deck_tool._dev 同口径：|disp/orig − 1|，0 = 不变形。"""
    return abs((disp_w / disp_h) / (orig_w / orig_h) - 1.0)


def _fig_num(fig_id):
    m = re.search(r"\d+", str(fig_id))
    return int(m.group(0)) if m else None


def cmd_figfit(env, ns):
    """图适配：ASPECT_DISTORTED（>5% 相对偏差且未锁比例）/ FIG_NUM_MISMATCH
    （正文引用未声明的 Fig. N）；DIMENSION_INVALID 为 FigkitError 级输入校验。"""
    slides = _load_deck(ns)
    bind_artifact(env, ns.deck)

    declared = {}          # fig 编号 -> (slide_id, figure_id)
    fig_count = distorted = 0
    for i, s in enumerate(slides, 1):
        sid = _sid(s, i)
        loc = "slides[%d]" % (i - 1)
        for j, fig in enumerate(s.get("figures") or [], 1):
            if not isinstance(fig, dict):
                fail_command("DIMENSION_INVALID",
                             "slide %s 第 %d 个 figure 不是对象" % (sid, j),
                             {"slide": sid, "index": j})
            fid = str(fig.get("id") or "fig#%d" % j)
            # ③ 尺寸合法性（FigkitError 级：缺/非数/非正一律输入错误）
            dims = {}
            for k in DIM_KEYS:
                v = _num(fig.get(k))
                if v is None or v <= 0:
                    fail_command(
                        "DIMENSION_INVALID",
                        "slide %s figure %s 的 %s 必须为正数，实际 %r"
                        % (sid, fid, k, fig.get(k)),
                        {"slide": sid, "figure": fid, "key": k,
                         "value": repr(fig.get(k))})
                dims[k] = v
            fig_count += 1
            num = _fig_num(fid)
            if num is not None:
                declared[num] = (sid, fid)
            # ① 宽高比变形（aspect_lock 缺失或为 false 才判定）
            if not fig.get("aspect_lock"):
                dev = _aspect_dev(dims["disp_w"], dims["disp_h"],
                                  dims["orig_w"], dims["orig_h"])
                if dev > ASPECT_TOL:
                    distorted += 1
                    add_violation(env, "ASPECT_DISTORTED", target=fid, locator=loc,
                                  expected="aspect dev <= %.2f" % ASPECT_TOL,
                                  actual=round(dev, 4), slide=sid)
                    _act(env, "slide %s figure %s：按原图宽高比 %.4g 重设 disp_w/h "
                              "（居中裁切，勿拉伸），或确有锁比例设计时置 "
                              "aspect_lock=true，再重跑 figfit"
                              % (sid, fid, dims["orig_w"] / dims["orig_h"]))

    # ② Fig. N 引用与声明编号对账（bullets/notes 全文本扫描）
    refs, mismatched = [], 0
    for i, s in enumerate(slides, 1):
        sid = _sid(s, i)
        loc = "slides[%d]" % (i - 1)
        chunks = []
        for b in s.get("bullets") or []:
            chunks.append(b[0] if isinstance(b, (list, tuple)) else b)
        if s.get("notes"):
            chunks.append(s["notes"])
        text = "\n".join(str(c) for c in chunks)
        for m in _FIGREF.finditer(text):
            num = int(m.group(1) or m.group(2))
            refs.append({"slide": sid, "ref": num})
            if num not in declared:
                mismatched += 1
                add_violation(env, "FIG_NUM_MISMATCH", target=sid, locator=loc,
                              expected="已声明编号 %s" % sorted(declared),
                              actual="Fig. %d 未声明" % num)
                _act(env, "slide %s 引用了未声明的 Fig. %d：在 figures 中补声明"
                          "（或改正文引用编号）后重跑 figfit" % (sid, num))

    env["metrics"].update({
        "slides": len(slides),
        "figures": fig_count,
        "figures_distorted": distorted,
        "fig_ids_declared": sorted(declared),
        "fig_refs_found": refs,
        "fig_refs_mismatched": mismatched,
        "fig_ids_unreferenced": sorted(set(declared) - {r["ref"] for r in refs}),
        "thresholds": {"aspect_tol": ASPECT_TOL},
    })
    if env["violations"]:
        _act(env, "逐条按 target(figure/slide id) 修正后重跑 figfit")
    _write_out(env, ns)
