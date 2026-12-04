#!/usr/bin/env python3
"""deck_tool.py — 母版约束下 PPTX 检视/幂等编辑/密度校验/成稿审计。仅标准库+python-pptx。
  inspect <deck> <map.json>                 页/版式/占位符/图片/表格清单
  apply <plan.json> <src> <dst> <log.json>  从原始 src 幂等重放 9 种 op, 逐 op 留痕
  lint <plan.json> <map.json> <report.json> 页数/密度/溢出/素材硬校验
  audit <plan.json> <dst> <report.json> [--render]  溢出/图片比例裁切/表格/页码/字体/渲染回归
apply 不写字体名与颜色(继承母版); 保存后对 slideMasters|slideLayouts|theme 逐字节门禁,
违规记 master_guard 且须降级 partial。退出码 0 成功(可含 warn), 1 lint/audit fail, 2 用法。
"""
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile

EMU_PT = 12700
OPS = ("set_title", "set_body", "set_notes", "replace_text", "set_image",
       "set_table", "add_slide", "delete_slide", "move_slide")
GUARD_ROOTS = ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")
STRUCT = ("add_slide", "delete_slide", "move_slide")
# 页脚页码整串匹配(只改整串短文本, 不碰正文数字): i=当前页, j=总页
PNUM = (re.compile(r"^(?P<a>第\s*)(?P<i>\d+)(?P<b>\s*页)(?P<c>\s*[/／]\s*共\s*)(?P<j>\d+)(?P<d>\s*页)$"),
        re.compile(r"^(?P<a>第\s*)(?P<i>\d+)(?P<b>\s*页)$"),
        re.compile(r"^(?P<a>共\s*)(?P<j>\d+)(?P<d>\s*页)$"),
        re.compile(r"^(?P<a>(?:Page|page|p\.)\s*)(?P<i>\d+)(?P<b>\s*(?:/|of)\s*)(?P<j>\d+)$"))


def _load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _dump(o, p):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, ensure_ascii=False, indent=1)


def _dig(t):
    return hashlib.sha1(str(t).encode("utf-8")).hexdigest()[:10]


def _pt(v):
    return (v or 0) / EMU_PT


def _zip_parts(path):
    out = {}
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            for r in GUARD_ROOTS:
                if n.startswith(r) and not n.endswith("/"):
                    out[n] = z.read(n)
    return out


def _master_guard(src, dst):
    """母版门禁: slideMasters|slideLayouts|theme 逐字节比对, 改动/删除即违规。"""
    a, b = _zip_parts(src), _zip_parts(dst)
    v, ad, rm = [], [], []
    for n in sorted(set(a) | set(b)):
        va, vb = a.get(n), b.get(n)
        if va is None:
            ad.append(n)
        elif vb is None:
            rm.append(n)
        elif va != vb:
            v.append(n)
    return {"violations": v, "added_parts": ad, "removed_parts": rm}


def _set_tf(tf, paras):
    """全量替换文本框; paras: [str] 或 [[text, level], ...]; 不动字体/颜色。"""
    tf.clear()
    for i, item in enumerate(paras):
        text, lv = (item, 0) if isinstance(item, str) else (item[0], int(item[1]) if len(item) > 1 else 0)
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text, p.level = str(text), min(max(lv, 0), 4)


def _one_para(tf, text):
    """压成一个段落, 保留首 run 的 rPr(字号/加粗), 不碰 pPr 层级。"""
    p = tf.paragraphs[0]
    if p.runs:
        p.runs[0].text = text
        for r in p.runs[1:]:
            r._r.getparent().remove(r._r)
    else:
        p.add_run().text = text
    for q in list(tf.paragraphs[1:]):
        q._p.getparent().remove(q._p)


def _replace_tf(tf, find, repl):
    """run 级替换以保留 rPr/层级; 跨 run 命中时合并到该段首 run, mode=merged 如实记录。"""
    n, mode = 0, ""
    for p in tf.paragraphs:
        for r in p.runs:
            if find in r.text:
                n += r.text.count(find)
                r.text = r.text.replace(find, repl)
    if n:
        return n, "run"
    for p in tf.paragraphs:
        txt = "".join(r.text for r in p.runs)
        if find in txt and p.runs:
            n += txt.count(find)
            p.runs[0].text = txt.replace(find, repl)
            for r in p.runs[1:]:
                r._r.getparent().remove(r._r)
            mode = "merged"
    return n, mode


def _shape(slide, op, title=False):
    """定位: ph_idx > name > shape(序号) > (title=True) 标题占位符。"""
    if "ph_idx" in op:
        try:
            return slide.placeholders[int(op["ph_idx"])]
        except KeyError:
            return None
    if op.get("name"):
        for sh in slide.shapes:
            if sh.name == str(op["name"]):
                return sh
        return None
    if op.get("shape") is not None:
        sl = list(slide.shapes)
        i = int(op["shape"])
        return sl[i] if 0 <= i < len(sl) else None
    return slide.shapes.title if title else None


def _loc(op):
    return "".join("%s=%s" % (k, op[k]) for k in ("ph_idx", "name", "shape") if op.get(k) is not None) or "title"


def _crop(sh):
    from pptx.oxml.ns import qn
    sr = sh._element.blipFill.find(qn("a:srcRect"))
    return (0.0, 0.0, 0.0, 0.0) if sr is None else (sr.l, sr.t, sr.r, sr.b)


def _set_crop(sh, c):
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    bf = sh._element.blipFill
    sr = bf.find(qn("a:srcRect"))
    if sr is None:
        sr = OxmlElement("a:srcRect")
        bf.insert(1, sr)
    sr.l, sr.t, sr.r, sr.b = [round(v, 5) for v in c]


def _dev(sh):
    """显示宽高比相对图片原生比的偏差, 0=不变形。"""
    try:
        nw, nh = sh.image.size
        fw, fh = sh.width or 0, sh.height or 0
        l, t, r, b = _crop(sh)
        if not (nw and nh and fw and fh):
            return 0.0
        return abs((fw * (1 - l - r)) / (fh * (1 - t - b)) / (nw / nh) - 1)
    except Exception:
        return 0.0


def _aspect_crop(fw, fh, iw, ih, keep=None):
    """算 (l,t,r,b) 使显示宽高比==图片原生比: 兼容的原裁切沿用, 否则居中裁切(绝不变形)。"""
    if not (fw and fh and iw and ih):
        return (0.0, 0.0, 0.0, 0.0)
    f, i = fw / fh, iw / ih
    if keep:
        l, t, r, b = keep
        if abs(f * (1 - l - r) / max(1e-9, 1 - t - b) - i) / i <= 0.01:
            return keep
    if abs(i - f) / f <= 0.01:
        return (0.0, 0.0, 0.0, 0.0)
    if i > f:                      # 图更宽: 裁上下
        y = (1 - f / i) / 2
        return (0.0, y, 0.0, y)
    x = (1 - i / f) / 2            # 图更高: 裁左右
    return (x, 0.0, x, 0.0)


def _renum_text(t, i, n):
    """整串匹配页脚页码并换成本页/总页; 不匹配返回 None。"""
    for rx in PNUM:
        m = rx.match(t)
        if not m:
            continue
        spans = sorted([(m.span(g), v) for g, v in (("i", i), ("j", n))
                        if g in rx.groupindex and m.group(g)], key=lambda x: x[0][0])
        out, last = [], 0
        for (s, e), v in spans:
            out.append(t[last:s] + str(v))
            last = e
        return "".join(out) + t[last:]
    return None


def _is_pnum(sh):
    return (sh.has_text_frame and 0 < len(sh.text_frame.text) <= 40
            and _renum_text(sh.text_frame.text, 1, 1) is not None)


def _sync_numbers(prs):
    """结构变更后同步静态页脚页码(只改整串匹配的 ≤40 字文本, 逐条留痕)。"""
    n, changed = len(prs.slides), []
    for i, s in enumerate(prs.slides, 1):
        for sh in s.shapes:
            if not _is_pnum(sh):
                continue
            t = sh.text_frame.text
            new = _renum_text(t, i, n)
            if new != t:
                _one_para(sh.text_frame, new)
                changed.append([i, sh.name, t, new])
    return {"slides": n, "updated": changed}


def _clone_footer(prs, slide):
    """给新增页补一条静态页脚文本框(仅纯文本且整串是页码), 保持模板观感一致。"""
    for s in prs.slides:
        if s is slide:
            continue
        for sh in s.shapes:
            if _is_pnum(sh) and not hasattr(sh, "image") and not getattr(sh, "has_table", False):
                slide.shapes._spTree.append(copy.deepcopy(sh._element))
                return sh.name
    return None


def _need(sh):
    """按实际字号估算文本框高度需求: (need_pt, box_pt, lines)。"""
    box, need, lines = _pt(sh.height), 0.0, 0
    for p in sh.text_frame.paragraphs:
        txt = "".join(r.text for r in p.runs) or p.text
        if not txt.strip():
            need += 6.0
            continue
        sz = None
        for r in p.runs:
            if r.font.size:
                sz = r.font.size.pt
                break
        if sz is None and p.font.size:
            sz = p.font.size.pt
        if sz is None:
            sz = 30 if (sh.is_placeholder and sh.placeholder_format.idx == 0) else 18
        k = _est_lines(txt, sz, _pt(sh.width) * (1 - 0.07 * min(p.level, 4)))
        lines += k
        need += k * sz * 1.25
    return need, box, lines


def _save(prs, dst):
    """归一化 zip 时间戳后保存: 同一 plan 多次 apply 产物字节级一致(幂等可实测)。"""
    tmp = dst + ".tmp"
    prs.save(tmp)
    with zipfile.ZipFile(tmp) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for it in zin.infolist():
            zi = zipfile.ZipInfo(it.filename, (1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o600 << 16
            zout.writestr(zi, zin.read(it.filename))
    os.remove(tmp)


def inspect(pptx_path, out_path):
    from pptx import Presentation
    prs = Presentation(pptx_path)
    data = {"slide_w": prs.slide_width, "slide_h": prs.slide_height, "layouts": [], "slides": []}
    for mi, master in enumerate(prs.slide_masters):
        for li, lay in enumerate(master.slide_layouts):
            data["layouts"].append({"master": mi, "i": li, "name": lay.name,
                "phs": [{"idx": ph.placeholder_format.idx, "name": ph.name,
                         "type": str(ph.placeholder_format.type).split(" ")[0]}
                        for ph in lay.placeholders]})
    for n, slide in enumerate(prs.slides, 1):
        sd = {"n": n, "layout": slide.slide_layout.name, "shapes": []}
        for sh in slide.shapes:
            r = {"name": sh.name, "is_ph": bool(sh.is_placeholder),
                 "box": [sh.left, sh.top, sh.width, sh.height]}
            if sh.is_placeholder:
                r["ph_idx"] = sh.placeholder_format.idx
                r["ph_type"] = str(sh.placeholder_format.type).split(" ")[0]
            if sh.has_text_frame and sh.text_frame.text.strip():
                r["chars"] = len(sh.text_frame.text)
                r["preview"] = sh.text_frame.text[:60]
            if hasattr(sh, "image"):
                r["image"] = {"px": list(sh.image.size),
                              "crop": [round(v, 4) for v in _crop(sh)],
                              "aspect_dev": round(_dev(sh), 4)}
            if getattr(sh, "has_table", False):
                r["table"] = {"rows": len(sh.table.rows), "cols": len(sh.table.columns),
                              "row0": [c.text for c in sh.table.rows[0].cells][:5]}
            sd["shapes"].append(r)
        sd["notes_chars"] = (len(slide.notes_slide.notes_text_frame.text)
                             if slide.has_notes_slide else 0)
        data["slides"].append(sd)
    _dump(data, out_path)
    print("inspect: %d slides, %d layouts -> %s" % (len(data["slides"]), len(data["layouts"]), out_path))
    return 0


def _find_layout(prs, name):
    for m in prs.slide_masters:
        for lay in m.slide_layouts:
            if lay.name == name:
                return lay
    return None


def _do_image(slide, op, rec):
    path, sh = str(op.get("image", "")), _shape(slide, op)
    if sh is None:
        return rec("shape", "", "", "failed", "shape not found (ph_idx/name/shape)")
    if not os.path.isfile(path):
        return rec("shape", "", "", "failed", "image file not found: %s" % path)
    if not hasattr(sh, "image"):
        if hasattr(sh, "insert_picture"):          # 空图片占位符: 首次插图
            pic = sh.insert_picture(path)
            c = _aspect_crop(pic.width, pic.height, *pic.image.size, keep=_crop(pic))
            _set_crop(pic, c)
            return rec("pic", "", "%s %dx%d crop%s dev%.3f"
                       % (path, *pic.image.size, [round(v, 3) for v in c], _dev(pic)), "applied")
        return rec("shape", "", "", "failed", "shape is not a picture")
    before = "img%dB crop%s dev%.3f" % (len(sh.image.blob), [round(v, 3) for v in _crop(sh)], _dev(sh))
    old_rid = sh._element.blipFill.blip.rEmbed
    part, rid = slide.part.get_or_add_image_part(path)
    sh._element.blipFill.blip.rEmbed = rid
    c = _aspect_crop(sh.width, sh.height, *sh.image.size, keep=_crop(sh))
    _set_crop(sh, c)
    if old_rid != rid and not [o for o in slide.shapes if o is not sh and hasattr(o, "image")
                               and o._element.blipFill.blip.rEmbed == old_rid]:
        try:
            slide.part.drop_rel(old_rid)          # 旧图不再被引用则连 part 一起丢弃
        except KeyError:
            pass
    return rec("pic", before, "img %dx%d crop%s dev%.3f"
               % (*sh.image.size, [round(v, 3) for v in c], _dev(sh)), "applied")


def _do_table(slide, op, rec):
    sh = _shape(slide, op)
    if sh is None or not getattr(sh, "has_table", False):
        return rec("shape", "", "", "failed", "table shape not found (name/shape)")
    tb = sh.table
    R, C = len(tb.rows), len(tb.columns)
    before = [c.text for row in tb.rows for c in row.cells]
    n = 0
    for spec in op.get("cells") or []:
        r, c = int(spec.get("r", -1)), int(spec.get("c", -1))
        if not (0 <= r < R and 0 <= c < C):
            return rec("table", str(before)[:60], "", "failed",
                       "cell (%d,%d) out of range %dx%d" % (r, c, R, C))
        _one_para(tb.cell(r, c).text_frame, str(spec.get("text", "")))
        n += 1
    if op.get("find") is not None:
        for row in tb.rows:
            for cell in row.cells:
                k, _ = _replace_tf(cell.text_frame, str(op["find"]), str(op.get("replace", "")))
                n += k
    if not n:
        return rec("table", str(before)[:60], "", "failed", "no cells/find matched")
    after = [c.text for row in tb.rows for c in row.cells]
    return rec("table %dx%d" % (R, C), str(before)[:60], str(after)[:60], "applied", "",
               {"cells_changed": n})


def _fit_notes(slide, sh, bullets, notes_before):
    """set_body fit=notes: 估算溢出则从末尾把要点移入演讲备注, 直到放得下或只剩 1 条。"""
    moved = []
    _set_tf(sh.text_frame, bullets)
    while len(bullets) > 1:
        need, box, _ = _need(sh)
        if not box or need <= box:
            break
        moved.insert(0, bullets.pop())
        _set_tf(sh.text_frame, bullets)
    if moved:
        txt = "\n".join(b[0] if isinstance(b, list) else b for b in moved)
        ntf = slide.notes_slide.notes_text_frame
        ntf.text = (notes_before + "\n" if notes_before.strip() else "") + "（页内放不下，转讲稿）\n" + txt
    return moved


def apply(plan_path, src, dst, log_path):
    from pptx import Presentation
    plan = _load(plan_path)
    ops = sorted(plan.get("ops", []), key=lambda o: str(o.get("op_id", "")))
    prs = Presentation(src)
    log = {"source": src, "ops_total": len(ops), "ops_applied": 0, "entries": []}

    for op in ops:
        kind, n = op.get("op"), op.get("slide", 0)

        def rec(target, before, after, status, reason="", extra=None):
            e = {"op_id": op.get("op_id"), "op": kind, "slide": n, "target": target,
                 "status": status, "reason": reason,
                 "before": {"sha1": _dig(before), "preview": str(before)[:60]},
                 "after": {"sha1": _dig(after), "preview": str(after)[:60]}}
            e.update(extra or {})
            log["entries"].append(e)
            if status == "applied":
                log["ops_applied"] += 1

        try:
            if kind in ("delete_slide", "move_slide"):
                ids, els = prs.slides._sldIdLst, list(prs.slides._sldIdLst)
                n = int(n)
                if not 1 <= n <= len(els):
                    rec("sldIdLst", "", "", "failed", "slide out of range")
                    continue
                if kind == "delete_slide":
                    rid = els[n - 1].rId
                    ids.remove(els[n - 1])
                    prs.part.drop_rel(rid)        # 连带移除 slide part, 不留孤儿部件
                    rec("sldIdLst", "slide#%d" % n, "", "applied")
                else:
                    to = min(max(int(op.get("to", n)), 1), len(els))
                    el = els[n - 1]
                    ids.remove(el)
                    ids.insert(to - 1, el)
                    rec("sldIdLst", "pos %d" % n, "pos %d" % to, "applied")
                continue
            if kind == "add_slide":
                lay = _find_layout(prs, str(op.get("layout", "")))
                if lay is None:
                    rec("layout", "", "", "failed", "layout not found")
                    continue
                slide = prs.slides.add_slide(lay)
                ids = prs.slides._sldIdLst
                el = list(ids)[-1]
                ids.remove(el)
                at = min(max(int(op.get("after", len(list(ids)))), 0), len(list(ids)))
                ids.insert(at, el)
                for ph in slide.placeholders:
                    if ph.placeholder_format.idx == 0 and op.get("title"):
                        ph.text_frame.text = str(op["title"])
                    elif ph.placeholder_format.idx != 0 and ph.has_text_frame and op.get("bullets"):
                        _set_tf(ph.text_frame, op["bullets"])
                if op.get("notes"):
                    slide.notes_slide.notes_text_frame.text = str(op["notes"])
                foot = _clone_footer(prs, slide) if op.get("footer", True) else None
                n = at + 1                    # change_log 的 slide 记为插入后的实际页码
                rec("add_slide", "", str(op.get("title", "")), "applied", "",
                    {"inserted_at": n, "footer_cloned": foot})
                continue
            slides = list(prs.slides)
            n = int(n)
            if not 1 <= n <= len(slides):
                rec("", "", "", "failed", "slide out of range")
                continue
            slide = slides[n - 1]
            if kind == "set_notes":
                before = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
                txt = str(op.get("text", ""))
                if op.get("mode") == "append" and before.strip():
                    txt = before + "\n" + txt
                slide.notes_slide.notes_text_frame.text = txt
                rec("notes", before, txt, "applied")
                continue
            if kind == "set_image":
                _do_image(slide, op, rec)
                continue
            if kind == "set_table":
                _do_table(slide, op, rec)
                continue
            sh = _shape(slide, op, title=(kind == "set_title"))
            if sh is None or not sh.has_text_frame:
                rec(_loc(op), "", "", "failed", "shape not found")
                continue
            tf, before = sh.text_frame, sh.text_frame.text
            if kind == "replace_text":
                k, mode = _replace_tf(tf, str(op.get("find", "")), str(op.get("replace", "")))
                if not k:
                    rec(_loc(op), before, "", "skipped", "find not present")
                else:
                    rec(_loc(op), before, tf.text, "applied", "", {"hits": k, "replace_mode": mode or "text"})
            elif kind == "set_title":
                _one_para(tf, str(op.get("text", "")))
                rec(_loc(op), before, tf.text, "applied")
            elif kind == "set_body":
                bullets = list(op.get("bullets", []))
                if op.get("fit") == "notes":
                    nb = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
                    moved = _fit_notes(slide, sh, bullets, nb)
                    rec(_loc(op), before, tf.text, "applied", "",
                        {"fit": "notes", "moved_to_notes": [m[0] if isinstance(m, list) else m for m in moved]})
                else:
                    _set_tf(tf, bullets)
                    rec(_loc(op), before, tf.text, "applied")
            else:
                rec("", "", "", "failed", "unknown op")
        except Exception as e:
            rec("", "", "", "failed", "%s: %s" % (type(e).__name__, e))
    if any(o.get("op") in STRUCT for o in ops) and plan.get("meta", {}).get("sync_pagenum", True):
        log["pagenum_sync"] = _sync_numbers(prs)
    _save(prs, dst)
    log["dst_sha1"] = hashlib.sha1(open(dst, "rb").read()).hexdigest()
    log["master_guard"] = _master_guard(src, dst)
    g = log["master_guard"]
    log["master_guard_ok"] = not (g["violations"] or g["removed_parts"])
    _dump(log, log_path)
    print("apply: %d/%d ops applied -> %s" % (log["ops_applied"], len(ops), dst))
    if log.get("pagenum_sync", {}).get("updated"):
        print("pagenum_sync: %d updated" % len(log["pagenum_sync"]["updated"]))
    print("master_guard:", "OK" if log["master_guard_ok"]
          else "VIOLATION %s" % (g["violations"] + g["removed_parts"]))
    return 0


def _est_lines(text, pt, width_pt):
    lines = 0
    for para in str(text).split("\n"):
        w = sum(1.0 if ord(c) > 0x2E7F else 0.55 for c in para) * pt
        lines += max(1, -(-int(w) // max(int(width_pt), 1)))
    return lines


def lint(plan_path, map_path, out_path):
    """密度/溢出估算 + 页数上限与素材存在性硬校验; fail 必修 plan 后重跑。"""
    plan, dm = _load(plan_path), _load(map_path)
    fails, warns = [], []
    ops = sorted(plan.get("ops", []), key=lambda o: str(o.get("op_id", "")))
    ids = [str(o.get("op_id")) for o in ops]
    if len(ids) != len(set(ids)):
        fails.append("op_id 重复: %s" % ids)
    for o in ops:
        k = o.get("op")
        if k not in OPS:
            fails.append("未知 op: %s" % k)
        if k == "set_image":
            p = str(o.get("image", ""))
            if not p:
                fails.append("op %s: set_image 缺 image 路径" % o.get("op_id"))
            elif not os.path.isfile(p):
                fails.append("op %s: image 不存在 %s" % (o.get("op_id"), p))
            if all(o.get(x) is None for x in ("ph_idx", "name", "shape")):
                fails.append("op %s: set_image 需 ph_idx/name/shape 定位" % o.get("op_id"))
        if k == "set_table" and not (o.get("cells") or o.get("find")):
            fails.append("op %s: set_table 需 cells 或 find" % o.get("op_id"))
    cnt = len(dm.get("slides", []))
    for o in ops:
        cnt += 1 if o.get("op") == "add_slide" else (-1 if o.get("op") == "delete_slide" else 0)
    maxs = plan.get("meta", {}).get("max_slides")
    if maxs and cnt > int(maxs):
        fails.append("编辑后页数 %d 超过上限 %s" % (cnt, maxs))
    boxes = {}
    for s in dm.get("slides", []):
        for sh in s.get("shapes", []):
            if sh.get("is_ph") and sh.get("box") and sh["box"][2]:
                boxes[(s["n"], sh.get("ph_idx"))] = (sh["box"], sh.get("ph_type", "BODY"))
    sw, shh = dm.get("slide_w", 12192000), dm.get("slide_h", 6858000)
    slide_chars = {}
    for o in ops:
        n, k = o.get("slide"), o.get("op")
        if k == "set_body":
            bl = o.get("bullets", [])
            if len(bl) > 7:
                warns.append("slide %s: bullets %d>7" % (n, len(bl)))
            text = "\n".join(b[0] if isinstance(b, list) else b for b in bl)
            slide_chars[n] = slide_chars.get(n, 0) + len(text)
            box, ptype = boxes.get((n, o.get("ph_idx")), ([0, 0, int(sw * 0.86), int(shh * 0.62)], "BODY"))
            pt = 30 if "TITLE" in str(ptype) else 18
            need = _est_lines(text, pt, box[2] / EMU_PT) * pt * 1.25 * EMU_PT
            if need > box[3]:
                warns.append("slide %s ph%s: 估算需要 %dpt 高, 盒高 %dpt, 可能溢出(可用 fit=notes)"
                             % (n, o.get("ph_idx"), int(need / EMU_PT), int(box[3] / EMU_PT)))
        elif k == "set_title" and len(str(o.get("text", ""))) > 50:
            warns.append("slide %s: 标题 %d 字 >50" % (n, len(str(o.get("text", "")))))
        elif k == "add_slide" and len(o.get("bullets", [])) > 7:
            warns.append("add_slide '%s': bullets>7" % o.get("title", ""))
    for n, c in slide_chars.items():
        if c > 450:
            warns.append("slide %s: 单页正文 %d 字 >450, 密度过高" % (n, c))
    if any(o.get("op") in STRUCT for o in ops) and plan.get("meta", {}).get("toc_slide"):
        warns.append("meta.toc_slide 指定且含结构变更: 目录页码为静态文本, 须用 set_body 重写目录")
    rep = {"final_slide_count": cnt, "fails": fails, "warns": warns}
    _dump(rep, out_path)
    print("lint: %d fails, %d warns -> %s" % (len(fails), len(warns), out_path))
    return 1 if fails else 0


def _theme_faces(pptx_path):
    faces = set()
    with zipfile.ZipFile(pptx_path) as z:
        for n in z.namelist():
            if n.startswith("ppt/theme/theme") and n.endswith(".xml"):
                x = z.read(n).decode("utf-8", "replace")
                for f in re.findall(r'<a:(?:latin|ea|cs) typeface="([^"+][^"]*)"', x):
                    faces.add(f)
    return sorted(faces)


def _render(dst, outdir):
    """soffice→PDF→逐页 PNG; 返回页数/PNG 证据(失败如实记录, 不伪造)。"""
    base = os.path.splitext(os.path.basename(dst))[0]
    pdf = os.path.join(outdir, base + ".pdf")
    rep = {"pdf": os.path.basename(pdf), "ok": False}
    try:
        subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", outdir, dst],
                       capture_output=True, timeout=300)
    except Exception as e:
        rep["error"] = "soffice: %s" % e
        return rep
    if not os.path.isfile(pdf):
        rep["error"] = "pdf not produced"
        return rep
    rep["pdf_bytes"] = os.path.getsize(pdf)
    pages = None
    try:
        r = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True, timeout=60)
        m = re.search(r"^Pages:\s+(\d+)", r.stdout, re.M)
        pages = int(m.group(1)) if m else None
    except Exception:
        pages = None
    if pages is None:
        pages = len(re.findall(rb"/Type\s*/Page[^s]", open(pdf, "rb").read()))
    for f in os.listdir(outdir):
        if f.startswith("preview-") and f.endswith(".png"):
            os.remove(os.path.join(outdir, f))
    try:
        subprocess.run(["pdftoppm", "-png", "-r", "50", pdf, os.path.join(outdir, "preview")],
                       capture_output=True, timeout=300)
    except Exception as e:
        rep["error"] = "pdftoppm: %s" % e
        return rep
    pngs = sorted(f for f in os.listdir(outdir) if f.startswith("preview-") and f.endswith(".png"))
    sizes = [os.path.getsize(os.path.join(outdir, f)) for f in pngs]
    rep.update({"pdf_pages": pages, "png_count": len(pngs),
                "png_min_bytes": min(sizes) if sizes else 0,
                "png_empty": [p for p, s in zip(pngs, sizes) if s < 1000],
                "ok": pages > 0 and len(pngs) == pages and bool(sizes) and min(sizes) > 1000})
    return rep


def audit(plan_path, dst, out_path, render=False):
    """成稿审计: 溢出/图片比例裁切/表格/页码一致性/字体 fallback/渲染回归。"""
    from pptx import Presentation
    plan = _load(plan_path)
    prs = Presentation(dst)
    n = len(prs.slides)
    edited = {int(o.get("slide", 0)) for o in plan.get("ops", []) if o.get("op") == "set_image"}
    has_pnum = {i for i, s in enumerate(prs.slides, 1) for sh in s.shapes if _is_pnum(sh)}
    over, pics, tabs, stale = [], [], [], []
    for i, s in enumerate(prs.slides, 1):
        for sh in s.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip() and _pt(sh.height) > 60:
                need, box, lines = _need(sh)
                if box and need / box > 1.0:
                    over.append({"slide": i, "shape": sh.name, "lines": lines,
                                 "need_pt": round(need), "box_pt": round(box), "ratio": round(need / box, 2)})
            if hasattr(sh, "image") and _dev(sh) > 0.02:
                pics.append({"slide": i, "shape": sh.name, "aspect_dev": round(_dev(sh), 3),
                             "edited": i in edited})
            if getattr(sh, "has_table", False):
                tb = sh.table
                tabs.append({"slide": i, "shape": sh.name, "rows": len(tb.rows), "cols": len(tb.columns),
                             "empty_cells": sum(1 for row in tb.rows for c in row.cells if not c.text.strip())})
            if _is_pnum(sh):
                new = _renum_text(sh.text_frame.text, i, n)
                if new != sh.text_frame.text:
                    stale.append({"slide": i, "text": sh.text_frame.text, "should_be": new})
    faces = _theme_faces(dst)
    try:
        fcl = subprocess.run(["fc-list"], capture_output=True, text=True, timeout=60).stdout.lower()
    except Exception:
        fcl = ""
    missing = [f for f in faces if fcl and f.lower() not in fcl]
    rep = {"slides": n, "overflow": over, "picture_aspect": pics, "tables": tabs,
           "page_numbering_stale": stale,
           "pages_without_pagenum": sorted(set(range(1, n + 1)) - has_pnum) if has_pnum else [],
           "theme_fonts": faces, "fonts_missing": missing,
           "font_check": "fc-list 子串近似匹配; 缺字体会触发渲染 fallback, 须记 uncertainties",
           "hard_fails": []}
    if stale:
        rep["hard_fails"].append("页脚页码未联动: %s" % stale)
    bad_pic = [p for p in pics if p["edited"]]
    if bad_pic:
        rep["hard_fails"].append("替换后图片仍变形: %s" % bad_pic)
    if render:
        rep["render"] = _render(dst, os.path.dirname(os.path.abspath(dst)) or ".")
        r = rep["render"]
        if not r.get("ok"):
            rep["hard_fails"].append("渲染回归失败: %s" % r)
        elif r["pdf_pages"] != n or r["png_count"] != n:
            rep["hard_fails"].append("渲染页数 %s/%s != 幻灯片数 %d" % (r.get("pdf_pages"), r.get("png_count"), n))
    rep["ok"] = not rep["hard_fails"]
    _dump(rep, out_path)
    print("audit: %d slides, overflow=%d, picture_aspect=%d, tables=%d, stale_pagenum=%d, "
          "no_pagenum=%d, fonts_missing=%d%s"
          % (n, len(over), len(pics), len(tabs), len(stale), len(rep["pages_without_pagenum"]),
             len(missing), ", render=%s" % ("ok" if rep.get("render", {}).get("ok") else "FAIL") if render else ""))
    for f in rep["hard_fails"]:
        print("  HARD FAIL:", f)
    return 1 if rep["hard_fails"] else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 3 and a[0] == "inspect":
        sys.exit(inspect(a[1], a[2]))
    if len(a) == 5 and a[0] == "apply":
        sys.exit(apply(a[1], a[2], a[3], a[4]))
    if len(a) == 4 and a[0] == "lint":
        sys.exit(lint(a[1], a[2], a[3]))
    if len(a) in (4, 5) and a[0] == "audit":
        sys.exit(audit(a[1], a[2], a[3], render="--render" in a))
    sys.exit(__doc__ or 2)
