#!/usr/bin/env python3
"""gain_tool.py — 客观质量/效率指标的机械测量与同输入同权限增益对照。仅标准库+python-pptx。
  measure <deck.pptx> <metrics.json> [--evidence evidence_map.json --text paper.txt]
          [--pdf deck.pdf --png-glob 'preview-*.png']
          对**任意** deck(基础 Agent 版或 Skill 版)用同一套规则数指标: 页数/讲稿齐备/证据齐备/
          密度/溢出/图片变形/页码联动/母版完整/渲染回归。规则一致 ⇒ 可比。
  compare --base base.json --skill skill.json --out gain.json [--claim claim.json]
          [--base-log base_log.json --skill-log skill_log.json] [--control control.json]
          重算逐指标 delta 与合计分; 有 claim 时校验"自述提升"与实测一致(不一致即 fail)。
          缺侧数据一律写 unknown, 不编造。
  inject --result /app/output/result.json --gain gain.json
          把 gain 块(含 computation_commands / control_conditions)写入 result.json。
质量分是**文件层机械代理指标**, 只支撑可比对照, 不认证演示科学质量。
退出码 0 通过, 1 compare 校验不通过, 2 用法错误。"""
import glob
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True      # 不在 Skill 目录里留 __pycache__
sys.path.insert(0, HERE)

# 指标方向: +1 越大越好, -1 越小越好, 权重(合计分用)
SPEC = [("notes_coverage", +1, 2, "有讲稿页占比"),
        ("evidence_coverage", +1, 3, "有可回链证据页占比"),
        ("pagenum_coverage", +1, 1, "有页码页占比"),
        ("mean_chars_per_slide", -1, 1, "单页平均字数(密度)"),
        ("max_chars_per_slide", -1, 1, "最挤一页字数"),
        ("overflow_shapes", -1, 2, "估算溢出文本框数"),
        ("distorted_pictures", -1, 2, "显示比例变形图片数"),
        ("stale_pagenum", -1, 2, "页码未联动处数"),
        ("empty_titles", -1, 1, "空标题页数"),
        ("master_intact", +1, 3, "母版/版式/主题零改动(1/0)"),
        ("render_ok", +1, 2, "PDF 页数==幻灯片数且 PNG 非空(1/0)")]
KEYS = [s[0] for s in SPEC]
DIRN = {k: d for k, d, _, _ in SPEC}
WGT = {k: w for k, _, w, _ in SPEC}
LABEL = {k: lb for k, _, _, lb in SPEC}


def _load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _dump(o, p):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, ensure_ascii=False, indent=1)


def _unknown(v):
    return v is None or v == "unknown"


def measure(deck, out, evidence=None, text=None, pdf=None, png_glob=None, template=None):
    import deck_tool as dt
    from pptx import Presentation
    prs = Presentation(deck)
    n = len(prs.slides)
    notes = ev = pnumcov = 0
    chars, over, distorted, stale, empty_t = [], 0, 0, 0, 0
    for i, s in enumerate(prs.slides, 1):
        txt = []
        has_note = s.has_notes_slide and s.notes_slide.notes_text_frame.text.strip() != ""
        notes += 1 if has_note else 0
        t = s.shapes.title
        if t is None or not t.text_frame.text.strip():
            empty_t += 1
        for sh in s.shapes:
            if sh.has_text_frame:
                if sh.text_frame.text.strip():
                    txt.append(sh.text_frame.text)
                if dt._pt(sh.height) > 60:
                    need, box, _ = dt._need(sh)
                    if box and need / box > 1.0:
                        over += 1
                if dt._is_pnum(sh) and dt._renum_text(sh.text_frame.text, i, n) != sh.text_frame.text:
                    stale += 1
            if hasattr(sh, "image") and dt._dev(sh) > 0.02:
                distorted += 1
            if dt._is_pnum(sh):
                pnumcov += 1
        chars.append(sum(len(x) for x in txt))
    evcov = "unknown"
    if evidence:
        em = _load(evidence)
        pages = em.get("pages", em if isinstance(em, list) else [])
        tot = len(pages)
        good = 0
        for p in pages:
            es = p.get("evidence") or []
            ok = bool(es)
            if ok and text:
                src = re_flat(open(text, encoding="utf-8").read())
                ok = any(re_flat(e.get("quote", "")) in src for e in es if e.get("quote"))
            good += 1 if ok else 0
        evcov = round(good / tot, 4) if tot else "unknown"
    elif text:
        evcov = 0.0 if n else "unknown"   # 有原文却无证据映射 => 齐备度 0(如实)
    m = {"deck": os.path.basename(deck), "slides": n,
         "notes_coverage": round(notes / n, 4) if n else 0,
         "evidence_coverage": evcov,
         "pagenum_coverage": round(min(pnumcov, n) / n, 4) if n else 0,
         "mean_chars_per_slide": round(sum(chars) / n, 1) if n else 0,
         "max_chars_per_slide": max(chars) if chars else 0,
         "overflow_shapes": over, "distorted_pictures": distorted,
         "stale_pagenum": stale, "empty_titles": empty_t,
         "master_intact": "unknown", "render_ok": "unknown",
         "metric_directions": {k: ("higher_better" if d > 0 else "lower_better") for k, d, _, _ in SPEC},
         "note": "文件层机械代理指标; 不认证演示科学质量"}
    tpl = template or deck
    if os.path.isfile(tpl):
        g = dt._master_guard(tpl, deck)
        m["master_intact"] = 1 if not (g["violations"] or g["removed_parts"]) else 0
    if pdf and os.path.isfile(pdf):
        pages = None
        try:
            r = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True, timeout=60)
            import re
            mt = re.search(r"^Pages:\s+(\d+)", r.stdout, re.M)
            pages = int(mt.group(1)) if mt else None
        except Exception:
            pages = None
        pngs = glob.glob(png_glob) if png_glob else []
        sizes = [os.path.getsize(p) for p in pngs]
        ok = pages is not None and pages == n and len(pngs) == n and bool(sizes) and min(sizes) > 1000
        m["render_ok"] = 1 if ok else 0
        m["render_detail"] = {"pdf_pages": pages, "png_count": len(pngs),
                              "png_min_bytes": min(sizes) if sizes else 0}
    _dump(m, out)
    print("measure: %s slides=%d -> %s" % (m["deck"], n, out))
    return 0


def re_flat(s):
    import re
    return re.sub(r"\s+", "", str(s))


def _score(m):
    """加权归一分(0-100): 计数/密度类指标做饱和归一, 比例类直接取值。缺指标不计入。"""
    got, tot = 0.0, 0.0
    for k, d, w, _ in SPEC:
        v = m.get(k, "unknown")
        if _unknown(v):
            continue
        v = float(v)
        if k in ("mean_chars_per_slide", "max_chars_per_slide"):
            x = max(0.0, 1 - v / 600.0)
        elif k in ("overflow_shapes", "distorted_pictures", "stale_pagenum", "empty_titles"):
            x = 1 / (1 + v)
        else:
            x = min(1.0, max(0.0, v))
        got += w * x
        tot += w
    return round(100 * got / tot, 2) if tot else "unknown"


def compare(base_p, skill_p, out, claim=None, base_log=None, skill_log=None, control=None):
    base, skill = _load(base_p), _load(skill_p)
    fails, rows = [], []
    for k in KEYS:
        vb, vs = base.get(k, "unknown"), skill.get(k, "unknown")
        if _unknown(vb) or _unknown(vs):
            rows.append({"metric": k, "label": LABEL[k], "base": vb, "skill": vs,
                         "delta": "unknown", "better": "unknown"})
            continue
        d = round(float(vs) - float(vb), 4)
        better = "skill" if d * DIRN[k] > 0 else ("base" if d * DIRN[k] < 0 else "tie")
        rows.append({"metric": k, "label": LABEL[k], "base": vb, "skill": vs,
                     "delta": d, "better": better})
    sb, ss = _score(base), _score(skill)
    gain = {"method": "同案例输入/同模板/同运行条件下对两份 deck 用同一套规则 measure 再逐指标比较",
            "control_conditions": control or {"same_input": "unknown", "same_template": "unknown",
                                              "same_permissions": "unknown", "repetitions": "unknown"},
            "inputs": {"base": os.path.basename(base_p), "skill": os.path.basename(skill_p)},
            "metrics": rows,
            "score_base": sb, "score_skill": ss,
            "score_delta": (round(ss - sb, 2) if not _unknown(sb) and not _unknown(ss) else "unknown"),
            "wins": sum(1 for r in rows if r["better"] == "skill"),
            "losses": sum(1 for r in rows if r["better"] == "base"),
            "ties": sum(1 for r in rows if r["better"] == "tie"),
            "unknown_metrics": [r["metric"] for r in rows if r["better"] == "unknown"],
            "efficiency": _eff(base_log, skill_log),
            "caveat": "质量分为文件层机械代理指标(页数/密度/溢出/比例/页码/证据齐备/母版/渲染), 不认证科学质量; 缺侧数据记 unknown, 不编造"}
    gain["computation_commands"] = [
        "python3 $SKILL/scripts/gain_tool.py measure <BASE_DECK> /app/work/base_metrics.json --evidence /app/work/base_evidence.json --text /app/work/paper.txt --pdf /app/work/base.pdf --png-glob '/app/work/base-preview-*.png' --template <TEMPLATE>",
        "python3 $SKILL/scripts/gain_tool.py measure <SKILL_DECK> /app/work/skill_metrics.json --evidence /app/output/evidence_map.json --text /app/work/paper.txt --pdf /app/output/deck.pdf --png-glob '/app/output/preview-*.png' --template <TEMPLATE>",
        "python3 $SKILL/scripts/gain_tool.py compare --base /app/work/base_metrics.json --skill /app/work/skill_metrics.json --out /app/output/gain.json --control /app/work/control.json",
        "python3 $SKILL/scripts/gain_tool.py inject --result /app/output/result.json --gain /app/output/gain.json"]
    if claim:
        c = _load(claim)
        sc = c.get("score")
        if sc is not None and not _unknown(ss):
            if abs(float(sc) - ss) > 0.5:
                fails.append("自述质量分 %s != 实测 skill 分 %s" % (sc, ss))
        for r in c.get("metrics", []) or []:
            k = r.get("metric")
            got = next((x for x in rows if x["metric"] == k), None)
            if got is None:
                continue
            if r.get("delta") is not None and not _unknown(got["delta"]) \
                    and abs(float(r["delta"]) - float(got["delta"])) > 0.001:
                fails.append("自述 delta %s=%s 与实测 %s 不符" % (k, r["delta"], got["delta"]))
            if r.get("delta") is not None and _unknown(got["delta"]):
                fails.append("自述 delta %s=%s 但实测缺该指标数据(不可宣称)" % (k, r["delta"]))
        if c.get("better") == "skill" and gain["score_delta"] != "unknown" and gain["score_delta"] <= 0:
            fails.append("自述优于基线但实测 delta<=0")
    gain["self_claim_check"] = "ok" if not fails else "FAILED"
    gain["self_claim_fails"] = fails
    gain["ok"] = not fails
    _dump(gain, out)
    print("compare: base=%s skill=%s delta=%s wins=%d losses=%d unknown=%d claims=%s -> %s"
          % (sb, ss, gain["score_delta"], gain["wins"], gain["losses"],
             len(gain["unknown_metrics"]), gain["self_claim_check"], out))
    for f in fails:
        print("  FAIL:", f)
    return 1 if fails else 0


def _eff(base_log, skill_log):
    if not base_log or not skill_log:
        return {"status": "unknown", "reason": "未提供两侧运行日志(请求数/耗时)"}
    b, s = _load(base_log), _load(skill_log)
    out = {"status": "measured"}
    for k in ("model_requests", "elapsed_seconds", "manual_edit_pages"):
        vb, vs = b.get(k), s.get(k)
        if vb is None or vs is None:
            out[k] = {"base": vb, "skill": vs, "saved_pct": "unknown"}
            continue
        out[k] = {"base": vb, "skill": vs,
                  "saved_pct": round(100.0 * (float(vb) - float(vs)) / float(vb), 1) if vb else "unknown"}
    return out


def inject(result_p, gain_p):
    res = _load(result_p)
    res["gain"] = _load(gain_p)
    _dump(res, result_p)
    print("inject: gain 块(score_delta=%s, wins=%s)写入 %s"
          % (res["gain"].get("score_delta"), res["gain"].get("wins"), result_p))
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 3 and a[0] == "measure":
        kw = {}
        i = 3
        while i < len(a):
            if a[i] == "--evidence":
                kw["evidence"] = a[i + 1]
            elif a[i] == "--text":
                kw["text"] = a[i + 1]
            elif a[i] == "--pdf":
                kw["pdf"] = a[i + 1]
            elif a[i] == "--png-glob":
                kw["png_glob"] = a[i + 1]
            elif a[i] == "--template":
                kw["template"] = a[i + 1]
            i += 2
        sys.exit(measure(a[1], a[2], **kw))
    if a and a[0] == "compare":
        args = a[1:]
        g = lambda k: args[args.index(k) + 1] if k in args else None
        sys.exit(compare(g("--base"), g("--skill"), g("--out"), claim=g("--claim"),
                         base_log=g("--base-log"), skill_log=g("--skill-log"), control=g("--control")))
    if a and a[0] == "inject":
        args = a[1:]
        sys.exit(inject(args[args.index("--result") + 1], args[args.index("--gain") + 1]))
    sys.exit(__doc__ or 2)
