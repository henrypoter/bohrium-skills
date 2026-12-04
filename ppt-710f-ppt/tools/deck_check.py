#!/usr/bin/env python3
"""deck_check.py — pptx 机检(纯标准库): 模板真实套用/版式继承链/占位符/文本框溢出估算/
批量一致性/导出一致性/gain 对照。退出码 0=pass 1=fail 2=用法错误。

  audit <deck.pptx> [report.json]      整册审计: 继承链/溢出/一致性/字体主题
  inherit <template.pptx> <deck.pptx>  验证模板被真实套用(母版/版式/主题字节级继承+占位符可查)
  export_check <deck.pptx> <out.pdf>   导出一致性: 页数核对+文件有效
  gain <base.json> <skill.json> [--write result.json]  同输入同权限增益对照
"""
import json, re, sys, zipfile
import xml.etree.ElementTree as ET

EMU_PT = 12700  # 1pt = 12700 EMU
DEF_SZ = 1800   # 默认字号(百分之一磅)
INS_L, INS_T = 91440, 45720


def _tag(e):
    return e.tag.rsplit("}", 1)[-1]


def _iter(e, name):
    return (x for x in e.iter() if _tag(x) == name)


def _read_zip(path):
    try:
        z = zipfile.ZipFile(path)
        bad = z.testzip()
        if bad:
            return None, "zip 损坏: %s" % bad
        return z, None
    except Exception as e:
        return None, "无法打开: %s" % e


def _rels_map(z, rels_path):
    """{Type尾缀: 解析后的Target路径}"""
    if rels_path not in z.namelist():
        return {}
    base = rels_path.rsplit("/_rels/", 1)
    out = {}
    try:
        root = ET.fromstring(z.read(rels_path))
    except Exception:
        return {}
    for r in root:
        t = r.get("Type", "").rsplit("/", 1)[-1]
        tg = r.get("Target", "")
        if tg.startswith("/"):
            full = tg.lstrip("/")
        else:
            full = "/".join((base[0] + "/" + tg).split("/"))
            parts = []
            for p in full.split("/"):
                if p == "..":
                    parts.pop()
                elif p and p != ".":
                    parts.append(p)
            full = "/".join(parts)
        out.setdefault(t, []).append(full)
    return out


def _ph_list(xml_bytes):
    """占位符清单 [(type,idx)]"""
    out = []
    try:
        root = ET.fromstring(xml_bytes)
    except Exception:
        return out
    for ph in _iter(root, "ph"):
        out.append((ph.get("type", "body"), ph.get("idx", "0")))
    return out


def _shape_text(sp):
    """返回 (paras:[(chars_width_units, sz_pt)], off, ext, has_ph)"""
    off = ext = None
    for xf in _iter(sp, "xfrm"):
        o = xf.find("{*}off")
        x = xf.find("{*}ext")
        if o is not None and x is not None:
            off = (int(o.get("x", 0)), int(o.get("y", 0)))
            ext = (int(x.get("cx", 0)), int(x.get("cy", 0)))
            break
    body = None
    for tb in _iter(sp, "txBody"):
        body = tb
        break
    if body is None:
        return [], off, ext, any(True for _ in _iter(sp, "ph"))
    li = ri = ti = bi = None
    for bp in _iter(body, "bodyPr"):
        li, ti = int(bp.get("lIns", INS_L)), int(bp.get("tIns", INS_T))
        ri, bi = int(bp.get("rIns", INS_L)), int(bp.get("bIns", INS_T))
        break
    li = INS_L if li is None else li
    ti = INS_T if ti is None else ti
    ri = INS_L if ri is None else ri
    bi = INS_T if bi is None else bi
    paras = []
    for p in _iter(body, "p"):
        sizes = []
        width = 0.0
        for r in _iter(p, "r"):
            for c in r:
                if _tag(c) == "rPr" and c.get("sz"):
                    sizes.append(int(c.get("sz")))
            for t in _iter(r, "t"):
                for ch in (t.text or ""):
                    width += 1.0 if ord(ch) > 0x2E7F else 0.55
        sz = max(sizes) if sizes else DEF_SZ
        paras.append((width, sz / 100.0))
    insets = (li, ti, ri, bi)
    return paras, off, ext, any(True for _ in _iter(sp, "ph")), insets


def _overflow(paras, ext, insets):
    """估算文本所需高度 > 框高 则返回 (needed, avail)"""
    if not ext:
        return None
    cx, cy = ext
    avail_w = max(cx - insets[0] - insets[2], 1)
    avail_h = cy - insets[1] - insets[3]
    need = 0.0
    for w, sz_pt in paras:
        cw = sz_pt * EMU_PT
        lines = max(1, -(-int(w * cw) // int(avail_w))) if w else 1
        need += lines * cw * 1.2
    return (need, avail_h) if need > avail_h * 1.02 else None


def cmd_audit(deck, report=None):
    z, err = _read_zip(deck)
    checks = []
    if err:
        out = {"ok": False, "file": deck, "checks": [{"level": "fail", "where": "zip", "msg": err}]}
        print(json.dumps(out, ensure_ascii=False))
        return 1
    names = set(z.namelist())
    if "ppt/presentation.xml" not in names:
        checks.append(("fail", "pkg", "缺 ppt/presentation.xml,非有效 pptx"))
        slides = []
    else:
        pres = ET.fromstring(z.read("ppt/presentation.xml"))
        slides = sorted((n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                        key=lambda n: int(re.search(r"\d+", n.split("/")[-1]).group()))
        szs = [e for e in _iter(pres, "sldSz")]
        sw, sh = (int(szs[0].get("cx")), int(szs[0].get("cy"))) if szs else (0, 0)
    layouts = sorted(n for n in names if re.match(r"ppt/slideLayouts/slideLayout\d+\.xml$", n))
    masters = sorted(n for n in names if re.match(r"ppt/slideMasters/slideMaster\d+\.xml$", n))
    themes = sorted(n for n in names if re.match(r"ppt/theme/theme\d+\.xml$", n))
    if not layouts:
        checks.append(("fail", "pkg", "缺 slideLayout(模板缺版式)"))
    if not masters:
        checks.append(("fail", "pkg", "缺 slideMaster(母版缺失)"))
    # 继承链: slide->layout->master->theme
    layout_ph = {l: _ph_list(z.read(l)) for l in layouts}
    used_layouts = []
    for s in slides:
        rm = _rels_map(z, s.replace("ppt/slides/", "ppt/slides/_rels/") + ".rels")
        lay = (rm.get("slideLayout") or [None])[0]
        if not lay or lay not in names:
            checks.append(("fail", s, "版式继承链断裂: slide 未引用有效 slideLayout"))
        else:
            used_layouts.append(lay)
            lm = _rels_map(z, lay.replace("slideLayouts/", "slideLayouts/_rels/") + ".rels")
            mas = (lm.get("slideMaster") or [None])[0]
            if not mas or mas not in names:
                checks.append(("fail", lay, "版式继承链断裂: layout 未引用有效 slideMaster"))
            elif mas in names:
                mm = _rels_map(z, mas.replace("slideMasters/", "slideMasters/_rels/") + ".rels")
                th = (mm.get("theme") or [None])[0]
                if not th or th not in names:
                    checks.append(("fail", mas, "版式继承链断裂: master 未引用有效 theme"))
    # 逐页: 溢出估算/元素出界/标题几何/页脚页码
    title_geo, foot_seen = {}, {}
    slide_info = []
    for s in slides:
        root = ET.fromstring(z.read(s))
        n_ph = 0
        geoms = []
        for sp in _iter(root, "sp"):
            paras, off, ext, has_ph, insets = _shape_text(sp)
            n_ph += 1 if has_ph else 0
            if off and ext:
                if sh and (off[1] + ext[1] > sh * 1.01 or off[0] + ext[0] > sw * 1.01):
                    checks.append(("warn", s, "元素超出页面边界 off=%s ext=%s" % (off, ext)))
                ov = _overflow(paras, ext, insets)
                if ov:
                    checks.append(("fail", s, "文本框溢出估算: 需%dEMU>可用%dEMU" % ov))
                geoms.append((off, ext))
        if geoms:
            top = min(geoms, key=lambda g: g[0][1])
            title_geo.setdefault((top[0], top[1]), []).append(s)
        low = any(g[0][1] > sh * 0.9 for g in geoms) if sh else False
        foot_seen[s] = low
        slide_info.append({"slide": s, "placeholders": n_ph})
    if len(title_geo) > 1:
        checks.append(("warn", "batch", "标题/顶部元素几何不一致: %d 种位置" % len(title_geo)))
    if slides and len(set(foot_seen.values())) > 1:
        checks.append(("warn", "batch", "页脚/页码区域不一致: 部分页缺失"))
    if slides and len(set(used_layouts)) > 1:
        checks.append(("warn", "batch", "整册引用了 %d 个不同版式" % len(set(used_layouts))))
    # 字体与主题
    fonts = set()
    for s in slides:
        for lat in _iter(ET.fromstring(z.read(s)), "latin"):
            if lat.get("typeface"):
                fonts.add(lat.get("typeface"))
    for t in themes:
        for lat in _iter(ET.fromstring(z.read(t)), "latin"):
            if lat.get("typeface"):
                fonts.add("theme:" + lat.get("typeface"))
    fails = sum(1 for lv, _, _ in checks if lv == "fail")
    out = {"ok": not fails, "file": deck, "slides": len(slides), "masters": masters,
           "layouts": layouts, "themes": themes, "fonts": sorted(fonts),
           "layout_placeholders": {k.split("/")[-1]: v for k, v in layout_ph.items()},
           "slide_placeholders": slide_info,
           "checks": [{"level": lv, "where": w, "msg": m} for lv, w, m in checks]}
    if report:
        json.dump(out, open(report, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({k: out[k] for k in ("ok", "file", "slides", "masters", "layouts")} |
                     {"fails": fails, "warns": sum(1 for lv, _, _ in checks if lv == "warn")},
                     ensure_ascii=False))
    return 0 if not fails else 1


def cmd_inherit(template, deck):
    zt, err = _read_zip(template)
    if err:
        print(json.dumps({"ok": False, "error": "模板 " + err}, ensure_ascii=False))
        return 1
    zd, err = _read_zip(deck)
    if err:
        print(json.dumps({"ok": False, "error": "成品 " + err}, ensure_ascii=False))
        return 1
    tn, dn = set(zt.namelist()), set(zd.namelist())
    t_masters = sorted(n for n in tn if re.match(r"ppt/slideMasters/slideMaster\d+\.xml$", n))
    t_layouts = sorted(n for n in tn if re.match(r"ppt/slideLayouts/slideLayout\d+\.xml$", n))
    t_themes = sorted(n for n in tn if re.match(r"ppt/theme/theme\d+\.xml$", n))
    checks = []
    if not t_layouts:
        checks.append(("fail", "template", "模板缺版式(slideLayout)"))
    if not t_masters:
        checks.append(("fail", "template", "模板缺母版(slideMaster)"))
    def _inherited(part):
        return part in dn and zt.read(part) == zd.read(part)
    masters_ok = [m for m in t_masters if _inherited(m)]
    layouts_ok = [l for l in t_layouts if _inherited(l)]
    themes_ok = [t for t in t_themes if _inherited(t)]
    if t_masters and not masters_ok:
        checks.append(("fail", "deck", "母版未真实套用: 成品不含模板 slideMaster(字节级比对失败)"))
    if t_layouts and not layouts_ok:
        checks.append(("fail", "deck", "版式未真实套用: 成品不含模板 slideLayout(字节级比对失败)"))
    if t_themes and not themes_ok:
        checks.append(("fail", "deck", "主题未继承: 成品不含模板 theme(主题字体/主题色丢失)"))
    # 每页须引用模板版式之一
    d_slides = sorted(n for n in dn if re.match(r"ppt/slides/slide\d+\.xml$", n))
    used = set()
    for s in d_slides:
        rm = _rels_map(zd, s.replace("ppt/slides/", "ppt/slides/_rels/") + ".rels")
        lay = (rm.get("slideLayout") or [None])[0]
        used.add(lay)
        if lay not in t_layouts:
            checks.append(("fail", s, "页未引用模板版式: %s" % lay))
    ph = {l.split("/")[-1]: _ph_list(zt.read(l)) for l in t_layouts}
    fails = sum(1 for lv, _, _ in checks if lv == "fail")
    print(json.dumps({"ok": not fails, "template": template, "deck": deck,
                      "masters_inherited": masters_ok, "layouts_inherited": layouts_ok,
                      "themes_inherited": themes_ok,
                      "layout_placeholders": ph,
                      "checks": [{"level": lv, "where": w, "msg": m} for lv, w, m in checks]},
                     ensure_ascii=False))
    return 0 if not fails else 1


def cmd_export_check(deck, pdf):
    z, err = _read_zip(deck)
    if err:
        print(json.dumps({"ok": False, "error": err}, ensure_ascii=False))
        return 1
    n_slides = sum(1 for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n))
    checks = []
    try:
        data = open(pdf, "rb").read()
    except Exception as e:
        print(json.dumps({"ok": False, "error": "PDF 读取失败: %s" % e}, ensure_ascii=False))
        return 1
    if not data.startswith(b"%PDF-"):
        checks.append(("fail", pdf, "非有效 PDF(缺 %PDF- 头,导出失败)"))
        pages = 0
    else:
        pages = len(re.findall(rb"/Type\s*/Page(?![A-Za-z])", data))
        if pages == 0:
            checks.append(("fail", pdf, "无法解析 PDF 页数(对象流压缩?), 用 pdfinfo 人工复核"))
        elif pages != n_slides:
            checks.append(("fail", pdf, "导出页数 %d ≠ pptx 页数 %d(导出丢页/多页)" % (pages, n_slides)))
    if len(data) < 200:
        checks.append(("fail", pdf, "PDF 体积异常小(%dB),疑似空导出" % len(data)))
    fails = sum(1 for lv, _, _ in checks if lv == "fail")
    print(json.dumps({"ok": not fails, "pptx_slides": n_slides, "pdf_pages": pages,
                      "checks": [{"level": lv, "where": w, "msg": m} for lv, w, m in checks]},
                     ensure_ascii=False))
    return 0 if not fails else 1


def _metrics(d):
    answers = d.get("answers") or []
    ev = sum(len(a.get("evidence") or []) for a in answers)
    sup = {}
    for a in answers:
        s = a.get("support", "?")
        sup[s] = sup.get(s, 0) + 1
    unc = d.get("uncertainty", d.get("uncertainties")) or []
    return {"n_answers": len(answers), "n_evidence": ev,
            "support_full": sup.get("full", 0), "support_partial": sup.get("partial", 0),
            "support_none_unknown": sup.get("none", 0) + sup.get("unknown", 0),
            "n_uncertainty": len(unc)}


def cmd_gain(base_path, skill_path, write=None):
    try:
        base = json.load(open(base_path, encoding="utf-8"))
        skill = json.load(open(skill_path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "error": "结果读取失败: %s" % e}, ensure_ascii=False))
        return 1
    cb, cs = base.get("case_id"), skill.get("case_id")
    if not cb or cb != cs:
        print(json.dumps({"ok": False, "error": "case_id 不一致(%r vs %r): 对照必须同一输入" % (cb, cs)},
                         ensure_ascii=False))
        return 1
    mb, ms = _metrics(base), _metrics(skill)
    delta = {k: ms[k] - mb[k] for k in mb}
    gain = {"case_id": cb, "same_input_same_budget": True,
            "base_agent": "未加载 Skill", "skill_agent": "加载本 Skill",
            "metrics_base": mb, "metrics_skill": ms, "delta": delta,
            "command": "python3 tools/deck_check.py gain %s %s" % (base_path, skill_path),
            "method": "同一 case_id、同一材料、同一预算下各跑一次,逐指标求差;差异须指到具体条目"}
    if write:
        skill["gain"] = gain
        json.dump(skill, open(write, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"ok": True, "gain": gain}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == "audit":
        sys.exit(cmd_audit(a[1], a[2] if len(a) > 2 else None))
    if len(a) == 3 and a[0] == "inherit":
        sys.exit(cmd_inherit(a[1], a[2]))
    if len(a) == 3 and a[0] == "export_check":
        sys.exit(cmd_export_check(a[1], a[2]))
    if len(a) >= 3 and a[0] == "gain":
        w = a[a.index("--write") + 1] if "--write" in a else None
        sys.exit(cmd_gain(a[1], a[2], w))
    sys.exit(__doc__ or 2)
