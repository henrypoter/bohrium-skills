#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""科研绘图·文字修正与中英双语排版 机检工具（仅 Python 3 标准库）。

子命令：
  plan    spec.json                     由规范化案例生成逐字替换计划（对照表唯一来源）
  verify  spec.json plan.json           复核（可被人/模型改过的）计划：逐字回对照表、来源可定位
  layout  layout.json [--fix]           换行/字号/位置实算：溢出、重叠、遮挡、字号失衡
  diff    original.png edited.png --mask spec.json  非标签区像素保护对比（纯标准库解码 PNG）
  schema  result.json                   result.json 契约存在性/类型检查
  audit   result.json --spec spec.json [--layout layout.json --original a.png --edited b.png]
                                        闭环重算：final_text 重导对照表、artifact 哈希、
                                        layout/preservation 声明数字重算对账
  gain    baseline_result.json skill_result.json    同输入同权限增益对照

退出码：0=通过；1=机检失败/阻断；2=用法或输入文件不可读。
所有命令把机器可读 JSON 打到 stdout，错误带 code 与定位信息。
"""
import argparse
import hashlib
import json
import os
import re
import struct
import sys
import zlib

VERSION = "1.0.0"
LANGUAGES = ("zh", "en", "bilingual")
STATUSES = ("ok", "issues", "partial", "failed")
LINE_SPACING = 1.25
DEFAULT_MIN_FONT_PT = 6.0
DEFAULT_MAX_FONT_RATIO = 2.0


# ---------------------------------------------------------------- 基础工具
def emit(obj, code=0):
    json.dump(obj, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")
    sys.exit(code)


def fail(code_, message, **kw):
    obj = {"ok": False, "error_code": code_, "error": message}
    obj.update(kw)
    emit(obj, 1)


def load_json(path, what="json"):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        emit({"ok": False, "error_code": "INPUT_NOT_FOUND", "error": "%s 不存在: %s" % (what, path)}, 2)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        emit({"ok": False, "error_code": "INPUT_INVALID", "error": "%s 解析失败: %s: %s" % (what, path, exc)}, 2)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def has_cjk(text):
    return any("㐀" <= c <= "鿿" or "豈" <= c <= "﫿" for c in text)


# ---------------------------------------------------------------- 文字与语言
def expected_text(entry, lang):
    """按语言版本从对照表条目导出唯一合法替换文字（逐字，不得改写）。"""
    if lang == "en":
        return entry.get("en")
    if lang == "zh":
        return entry.get("zh")
    if lang == "bilingual":
        zh, en = entry.get("zh"), entry.get("en")
        if zh is None or en is None:
            return None
        return zh + "\n" + en
    return None


SYMBOL_LINT = [
    (re.compile(r"\bum\b"), "μm"),
    (re.compile(r"\buL\b"), "μL"),
    (re.compile(r"\bdeg\s?C\b"), "°C"),
    (re.compile(r"\bohm\b"), "Ω"),
    (re.compile(r"[x×]10\^\{?-?\d+\}?"), "科学计数法上标（如 ×10³）"),
    (re.compile(r"(?<![\d.])10\^-?\d+"), "科学计数法上标（如 10³）"),
]


def symbol_lint(text):
    hits = []
    for pat, hint in SYMBOL_LINT:
        for m in pat.finditer(text):
            hits.append({"match": m.group(0), "hint": hint})
    return hits


def normalize_spec(spec):
    """校验并规范化案例 spec，返回 (labels, glossary_map, blockers)。"""
    blockers = []
    lang = spec.get("language_version")
    if lang not in LANGUAGES:
        blockers.append({"code": "LANGUAGE_VERSION_INVALID",
                         "detail": "language_version 必须是 zh/en/bilingual，实际: %r" % (lang,)})
    glossary = {}
    for entry in spec.get("glossary", []):
        gid = entry.get("id")
        if not gid:
            blockers.append({"code": "GLOSSARY_ENTRY_NO_ID", "detail": "对照表条目缺 id"})
            continue
        if gid in glossary:
            blockers.append({"code": "GLOSSARY_DUPLICATE_ID", "id": gid})
        glossary[gid] = entry
    labels = spec.get("labels", [])
    seen = set()
    for lab in labels:
        lid = lab.get("id")
        if not lid or lid in seen:
            blockers.append({"code": "LABEL_ID_INVALID", "id": lid})
        seen.add(lid)
        if "original_text" not in lab:
            blockers.append({"code": "LABEL_ORIGINAL_MISSING", "id": lid,
                             "question": "标签 %s 的原图文字是什么？需逐字引用以便核对。" % lid})
    return labels, glossary, blockers


def cmd_plan(args):
    spec = load_json(args.spec, "correction_spec")
    labels, glossary, blockers = normalize_spec(spec)
    lang = spec.get("language_version")
    plan_labels = []
    for lab in labels:
        lid = lab.get("id")
        ref = lab.get("target_ref")
        entry = glossary.get(ref)
        if entry is None:
            blockers.append({"code": "GLOSSARY_REF_MISSING", "id": lid, "target_ref": ref,
                             "question": "标签 %s 指向的对照表条目 %s 不存在，请提供确认的中英对照写法，"
                                         "Skill 不自行翻译。" % (lid, ref)})
            continue
        eff_lang = lab.get("keep_language") or lang
        text = expected_text(entry, eff_lang)
        if text is None:
            blockers.append({"code": "GLOSSARY_LANGUAGE_MISSING", "id": lid, "target_ref": ref,
                             "language": eff_lang,
                             "question": "对照表条目 %s 缺少 %s 写法，请补全；不得编造翻译。" % (ref, eff_lang)})
            continue
        warnings = symbol_lint(text)
        plan_labels.append({
            "id": lid,
            "locator": lab.get("locator"),
            "original_text": lab.get("original_text"),
            "replacement_text": text,
            "language": eff_lang,
            "language_forced": bool(lab.get("keep_language")),
            "source": "glossary.%s.%s" % (ref, eff_lang),
            "symbol_warnings": warnings,
        })
    out = {"plan_version": "1", "tool_version": VERSION, "case_id": spec.get("case_id"),
           "language_version": lang, "labels": plan_labels, "blockers": blockers}
    if blockers:
        out["ok"] = False
        emit(out, 1)
    out["ok"] = True
    emit(out, 0)


def cmd_verify(args):
    spec = load_json(args.spec, "correction_spec")
    plan = load_json(args.plan, "correction_plan")
    errors = []
    if plan.get("case_id") != spec.get("case_id"):
        errors.append({"code": "CASE_ID_MISMATCH", "expected": spec.get("case_id"),
                       "got": plan.get("case_id")})
    _, glossary, _ = normalize_spec(spec)
    lang = spec.get("language_version")
    spec_labels = {l.get("id"): l for l in spec.get("labels", [])}
    seen = set()
    for pl in plan.get("labels", []):
        lid = pl.get("id")
        seen.add(lid)
        slab = spec_labels.get(lid)
        if slab is None:
            errors.append({"code": "LABEL_UNKNOWN", "id": lid,
                           "detail": "计划中出现案例中不存在的标签"})
            continue
        src = pl.get("source") or ""
        m = re.match(r"^glossary\.([A-Za-z0-9_.-]+)\.(zh|en|bilingual)$", src)
        if not m or m.group(1) not in glossary:
            errors.append({"code": "SOURCE_NOT_TRACEABLE", "id": lid, "source": src,
                           "detail": "source 必须形如 glossary.<条目id>.<zh|en|bilingual> 且条目真实存在"})
            continue
        eff_lang = slab.get("keep_language") or lang
        if m.group(2) != eff_lang:
            errors.append({"code": "LANGUAGE_VERSION_MISMATCH", "id": lid,
                           "expected_language": eff_lang, "source_language": m.group(2)})
        expected = expected_text(glossary[m.group(1)], eff_lang)
        got = pl.get("replacement_text")
        if expected is None:
            errors.append({"code": "GLOSSARY_LANGUAGE_MISSING", "id": lid,
                           "target_ref": m.group(1), "language": eff_lang})
        elif got != expected:
            errors.append({"code": "REPLACEMENT_NOT_VERBATIM", "id": lid,
                           "expected": expected, "got": got,
                           "source": "glossary.%s.%s" % (m.group(1), eff_lang),
                           "detail": "替换文字必须逐字等于对照表条目；不得删改科学限定语、单位或自行翻译"})
        elif eff_lang == "en" and has_cjk(got or ""):
            errors.append({"code": "LANGUAGE_VIOLATION", "id": lid,
                           "detail": "要求保持英文的标签被改成中文"})
        if pl.get("original_text") != slab.get("original_text"):
            errors.append({"code": "ORIGINAL_QUOTE_MISMATCH", "id": lid,
                           "expected": slab.get("original_text"), "got": pl.get("original_text"),
                           "detail": "计划中的原文引用必须与案例给定的原图文字逐字一致"})
    for lid in spec_labels:
        if lid not in seen:
            errors.append({"code": "LABEL_MISSING", "id": lid,
                           "detail": "案例中要求修正的标签在计划里缺失"})
    out = {"ok": not errors, "tool_version": VERSION, "errors": errors,
           "checked_labels": len(seen & set(spec_labels))}
    emit(out, 0 if not errors else 1)


# ---------------------------------------------------------------- 排版实算
def char_em(ch):
    """纯标准库字宽估计（em 为单位）；用于换行/溢出风险实算，非像素级精确排版。"""
    o = ord(ch)
    if o >= 0x2E80:  # CJK、全角、部首等
        return 1.0
    if ch == " ":
        return 0.30
    if ch in "iIlj.,;:'!|()[]/°":
        return 0.30
    if ch in "mwMW":
        return 0.85
    if ch.isdigit():
        return 0.56
    return 0.52


def tokenize(line):
    """CJK 逐字可断；拉丁按词不断词；空格是独立可丢弃 token。"""
    tokens, buf = [], ""
    for ch in line:
        if ord(ch) >= 0x2E80 or ch == " ":
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(ch)
        else:
            buf += ch
    if buf:
        tokens.append(buf)
    return tokens


def wrap_measure(text, font_pt, width_px):
    """返回 (行数, 需要高度px, 不可断超宽token列表)。"""
    lines = 0
    unbreakable = []
    for raw in text.split("\n"):
        tokens = tokenize(raw)
        cur = 0.0
        lines += 1
        for tok in tokens:
            w = sum(char_em(c) for c in tok) * font_pt
            if tok.strip() == "":
                if cur + w <= width_px:
                    cur += w
                continue
            if w > width_px:
                unbreakable.append(tok)
            if cur > 0 and cur + w > width_px:
                lines += 1
                cur = w
            else:
                cur += w
    return lines, lines * font_pt * LINE_SPACING, unbreakable


def boxes_overlap(a, b):
    return (a["x"] < b["x"] + b["w"] and a["x"] + a["w"] > b["x"]
            and a["y"] < b["y"] + b["h"] and a["y"] + a["h"] > b["y"])


def overlap_area(a, b):
    dx = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    dy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    return max(0, dx) * max(0, dy)


def layout_check(layout):
    canvas = layout.get("canvas", {})
    cw, ch = canvas.get("width"), canvas.get("height")
    cons = layout.get("constraints", {})
    min_font = float(cons.get("min_font_pt", DEFAULT_MIN_FONT_PT))
    max_ratio = float(cons.get("max_font_ratio", DEFAULT_MAX_FONT_RATIO))
    labels = layout.get("labels", [])
    protected = layout.get("protected_regions", [])
    issues = []
    for lab in labels:
        box, lid = lab.get("box", {}), lab.get("id")
        font = float(lab.get("font_pt", min_font))
        if cw and ch:
            if box.get("x", 0) < 0 or box.get("y", 0) < 0 \
                    or box.get("x", 0) + box.get("w", 0) > cw \
                    or box.get("y", 0) + box.get("h", 0) > ch:
                issues.append({"code": "OUT_OF_CANVAS", "id": lid, "box": box,
                               "canvas": {"width": cw, "height": ch}})
        if font < min_font:
            issues.append({"code": "FONT_TOO_SMALL", "id": lid, "font_pt": font,
                           "min_font_pt": min_font})
        nlines, need_h, unbreakable = wrap_measure(lab.get("text", ""), font, box.get("w", 0))
        if need_h > box.get("h", 0) + 1e-9 or unbreakable:
            issues.append({"code": "TEXT_OVERFLOW", "id": lid,
                           "needed_height": round(need_h, 2), "box_height": box.get("h"),
                           "lines": nlines, "unbreakable_tokens": unbreakable,
                           "suggestion": "减小字号（不小于 min_font_pt）、增加行数或扩大标签盒"})
        for reg in protected:
            if boxes_overlap(box, reg.get("box", {})):
                issues.append({"code": "PROTECTED_OCCLUSION", "id": lid,
                               "region": reg.get("id"),
                               "overlap_area": overlap_area(box, reg.get("box", {})),
                               "suggestion": "平移标签盒或缩短文字，不得遮挡关键图形"})
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            a, b = labels[i], labels[j]
            if boxes_overlap(a.get("box", {}), b.get("box", {})):
                issues.append({"code": "LABEL_OVERLAP", "ids": [a.get("id"), b.get("id")],
                               "overlap_area": overlap_area(a.get("box", {}), b.get("box", {}))})
    by_role = {}
    for lab in labels:
        by_role.setdefault(lab.get("role", "label"), []).append(float(lab.get("font_pt", min_font)))
    for role, fonts in by_role.items():
        if len(fonts) > 1 and min(fonts) > 0 and max(fonts) / min(fonts) > max_ratio:
            issues.append({"code": "FONT_IMBALANCE", "role": role,
                           "fonts": fonts, "max_ratio": max_ratio,
                           "suggestion": "同角色标签字号差异不应超过 %.1f 倍" % max_ratio})
    metrics = {
        "overlap_count": sum(1 for x in issues if x["code"] == "LABEL_OVERLAP"),
        "occlusion_count": sum(1 for x in issues if x["code"] == "PROTECTED_OCCLUSION"),
        "overflow_count": sum(1 for x in issues if x["code"] == "TEXT_OVERFLOW"),
        "min_font_pt": min((float(l.get("font_pt", min_font)) for l in labels), default=None),
    }
    return issues, metrics


def layout_fix(layout, issues, min_font):
    """尝试修复：溢出→压缩字号重排；重叠/遮挡→网格候选平移。返回 (labels, changes, blockers)。"""
    labels = [dict(l, box=dict(l.get("box", {}))) for l in layout.get("labels", [])]
    protected = layout.get("protected_regions", [])
    canvas = layout.get("canvas", {})
    changes, blockers = [], []
    by_id = {l.get("id"): l for l in labels}

    def fits(lab):
        box, font = lab["box"], float(lab.get("font_pt", min_font))
        _, need_h, unbreakable = wrap_measure(lab.get("text", ""), font, box.get("w", 0))
        return need_h <= box.get("h", 0) + 1e-9 and not unbreakable

    for iss in issues:
        if iss["code"] == "TEXT_OVERFLOW":
            lab = by_id.get(iss["id"])
            if lab is None:
                continue
            font = float(lab.get("font_pt", min_font))
            fixed = False
            f = font
            while f >= min_font:
                lab["font_pt"] = f
                if fits(lab):
                    fixed = True
                    break
                f -= 0.5
            if fixed:
                changes.append({"id": iss["id"], "action": "shrink_font",
                                "from": font, "to": lab["font_pt"]})
            else:
                lab["font_pt"] = font
                blockers.append({"code": "TEXT_OVERFLOW_UNFIXABLE", "id": iss["id"],
                                 "detail": "字号降到 min_font_pt 仍放不下，需扩大标签盒或分行位置，"
                                           "不得删除科学限定语"})
    placed = []

    def conflicts(lab):
        box = lab["box"]
        if canvas:
            if box["x"] < 0 or box["y"] < 0 or box["x"] + box["w"] > canvas.get("width", 0) \
                    or box["y"] + box["h"] > canvas.get("height", 0):
                return True
        for other in placed:
            if boxes_overlap(box, other["box"]):
                return True
        return any(boxes_overlap(box, r.get("box", {})) for r in protected)

    movable = {x.get("id") for x in issues if x["code"] in ("LABEL_OVERLAP", "PROTECTED_OCCLUSION")}
    for x in issues:
        movable.update(x.get("ids", []))
    for lab in labels:
        if lab.get("id") in movable and conflicts(lab):
            orig = dict(lab["box"])
            found = False
            for step in (4, 8, 12, 16, 24, 32, 48, 64):
                for dx, dy in ((0, step), (step, 0), (0, -step), (-step, 0),
                               (step, step), (-step, step), (step, -step), (-step, -step)):
                    lab["box"] = dict(orig, x=orig["x"] + dx, y=orig["y"] + dy)
                    if not conflicts(lab):
                        found = True
                        break
                if found:
                    break
            if found:
                changes.append({"id": lab.get("id"), "action": "move_box",
                                "from": orig, "to": lab["box"]})
            else:
                lab["box"] = orig
                blockers.append({"code": "POSITION_UNFIXABLE", "id": lab.get("id"),
                                 "detail": "画布内找不到不重叠不遮挡的位置，需人工指定标签位置"})
        placed.append(lab)
    return labels, changes, blockers


def cmd_layout(args):
    layout = load_json(args.layout, "layout_spec")
    cons = layout.get("constraints", {})
    min_font = float(cons.get("min_font_pt", DEFAULT_MIN_FONT_PT))
    issues, metrics = layout_check(layout)
    out = {"tool_version": VERSION, "case_id": layout.get("case_id"),
           "issues": issues, "metrics": metrics,
           "note": "字宽为 em 启发式实算，用于风险拦截；最终渲染仍需按字体要求复核。"}
    if args.fix and issues:
        labels, changes, blockers = layout_fix(layout, issues, min_font)
        out["fixed_labels"] = labels
        out["changes"] = changes
        out["blockers"] = blockers
        if blockers:
            out["ok"] = False
            emit(out, 1)
        fixed_layout = dict(layout, labels=labels)
        recheck_issues, recheck_metrics = layout_check(fixed_layout)
        out["recheck_issues"] = recheck_issues
        out["recheck_metrics"] = recheck_metrics
        if args.out:
            with open(args.out, "w", encoding="utf-8") as fh:
                json.dump(fixed_layout, fh, ensure_ascii=False, indent=1)
            out["fixed_layout_path"] = args.out
        out["ok"] = not recheck_issues
        emit(out, 0 if not recheck_issues else 1)
    out["ok"] = not issues
    emit(out, 0 if not issues else 1)


# ---------------------------------------------------------------- PNG 保护对比
class PngError(Exception):
    pass


def read_png(path):
    """纯标准库 PNG 解码：8-bit、非隔行、灰度/RGB/灰度+α/RGBA。返回 (w,h,channels,bytes)。"""
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise PngError("不是 PNG 文件: %s" % path)
    pos, idat, ihdr = 8, b"", None
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        if len(chunk) != length:
            raise PngError("PNG 块截断: %s" % path)
        if ctype == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"IDAT":
            idat += chunk
        elif ctype == b"IEND":
            break
        pos += 12 + length
    if ihdr is None or not idat:
        raise PngError("PNG 缺 IHDR/IDAT: %s" % path)
    w, h, depth, color, _c, _f, interlace = ihdr
    if depth != 8 or interlace != 0 or color not in (0, 2, 4, 6):
        raise PngError("不支持的 PNG 格式(bit_depth=%d,color=%d,interlace=%d)，"
                       "请转换为 8-bit 非隔行 PNG 后再机检" % (depth, color, interlace))
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color]
    try:
        raw = zlib.decompress(idat)
    except zlib.error as exc:
        raise PngError("PNG 解压失败: %s" % exc)
    stride = w * channels
    if len(raw) != h * (stride + 1):
        raise PngError("PNG 数据长度不符")
    out = bytearray(h * stride)
    prev = bytearray(stride)
    i = 0

    def paeth(a, b, c):
        p = a + b - c
        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
        if pa <= pb and pa <= pc:
            return a
        return b if pb <= pc else c

    for y in range(h):
        f = raw[i]
        i += 1
        line = bytearray(raw[i:i + stride])
        i += stride
        if f == 1:
            for x in range(channels, stride):
                line[x] = (line[x] + line[x - channels]) & 0xFF
        elif f == 2:
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 0xFF
        elif f == 3:
            for x in range(stride):
                a = line[x - channels] if x >= channels else 0
                line[x] = (line[x] + ((a + prev[x]) >> 1)) & 0xFF
        elif f == 4:
            for x in range(stride):
                a = line[x - channels] if x >= channels else 0
                c = prev[x - channels] if x >= channels else 0
                line[x] = (line[x] + paeth(a, prev[x], c)) & 0xFF
        elif f != 0:
            raise PngError("未知 PNG 滤波器 %d" % f)
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return w, h, channels, bytes(out)


def diff_images(orig_path, edited_path, mask_boxes, margin, pixel_tol):
    wo, ho, co, bo = read_png(orig_path)
    we, he, ce, be = read_png(edited_path)
    if (wo, ho) != (we, he):
        return {"ok": False, "error_code": "SIZE_MISMATCH",
                    "original": {"width": wo, "height": ho},
                    "edited": {"width": we, "height": he},
                    "detail": "画布尺寸必须与原图一致，不得重排整图"}
    if co != ce:
        return {"ok": False, "error_code": "CHANNEL_MISMATCH",
                    "original_channels": co, "edited_channels": ce}
    w, h, c = wo, ho, co
    masked = bytearray(w * h)
    for box in mask_boxes:
        x0 = max(0, int(box.get("x", 0)) - margin)
        y0 = max(0, int(box.get("y", 0)) - margin)
        x1 = min(w, int(box.get("x", 0) + box.get("w", 0)) + margin + 1)
        y1 = min(h, int(box.get("y", 0) + box.get("h", 0)) + margin + 1)
        for yy in range(y0, y1):
            masked[yy * w + x0:yy * w + x1] = b"\x01" * (x1 - x0)
    changed = 0
    compared = 0
    cell = 32
    cells = {}
    for yy in range(h):
        base = yy * w * c
        for xx in range(w):
            if masked[yy * w + xx]:
                continue
            compared += 1
            off = base + xx * c
            if any(abs(bo[off + k] - be[off + k]) > pixel_tol for k in range(c)):
                changed += 1
                key = (yy // cell, xx // cell)
                cells[key] = cells.get(key, 0) + 1
    worst = [{"cell_y": k[0], "cell_x": k[1], "changed_pixels": v}
             for k, v in sorted(cells.items(), key=lambda kv: -kv[1])[:5]]
    ratio = (changed / compared) if compared else 0.0
    return {"ok": True, "width": w, "height": h, "changed_pixels": changed,
            "compared_pixels": compared, "changed_pixel_ratio": ratio,
            "worst_cells": worst}


def load_mask_boxes(path):
    obj = load_json(path, "mask/spec")
    boxes = []
    for lab in obj.get("labels", []):
        if isinstance(lab.get("box"), dict):
            boxes.append(lab["box"])
    return boxes


def cmd_diff(args):
    boxes = load_mask_boxes(args.mask)
    try:
        res = diff_images(args.original, args.edited, boxes, args.margin, args.pixel_tolerance)
    except PngError as exc:
        fail("PNG_UNSUPPORTED", str(exc))
    if not res.get("ok"):
        emit(res, 1)
    res["threshold"] = args.ratio
    res["tool_version"] = VERSION
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    if res["changed_pixel_ratio"] > args.ratio:
        res["ok"] = False
        res["error_code"] = "NON_TARGET_MODIFIED"
        res["detail"] = ("非标签区像素改动比例 %.6f 超过阈值 %.6f；除目标文字标签外的图形结构、"
                         "颜色和指示关系必须保持不变" % (res["changed_pixel_ratio"], args.ratio))
        emit(res, 1)
    res["ok"] = True
    emit(res, 0)


# ---------------------------------------------------------------- result.json 契约
def cmd_schema(args):
    res = load_json(args.result, "result.json")
    errors = []

    def need(cond, field, detail):
        if not cond:
            errors.append({"field": field, "detail": detail})

    need(isinstance(res.get("case_id"), str) and res.get("case_id"), "case_id", "必须为非空字符串")
    need(res.get("status") in STATUSES, "status", "必须是 ok/issues/partial/failed")
    need(res.get("language_version") in LANGUAGES, "language_version", "必须是 zh/en/bilingual")
    labels = res.get("labels")
    need(isinstance(labels, list) and bool(labels), "labels", "必须为非空数组")
    for i, lab in enumerate(labels or []):
        for f, t in (("id", str), ("final_text", str), ("source", str)):
            need(isinstance(lab.get(f), t), "labels[%d].%s" % (i, f), "缺失或类型错误")
        need(lab.get("verified") is True or lab.get("verified") is False,
             "labels[%d].verified" % i, "必须为布尔值")
    arts = res.get("artifacts")
    need(isinstance(arts, list) and bool(arts), "artifacts", "必须为非空数组")
    for i, a in enumerate(arts or []):
        need(isinstance(a.get("path"), str), "artifacts[%d].path" % i, "缺失")
        need(isinstance(a.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", a.get("sha256", "")),
             "artifacts[%d].sha256" % i, "必须为 64 位小写十六进制")
        need(isinstance(a.get("type"), str), "artifacts[%d].type" % i, "缺失")
    lay = res.get("layout_report")
    need(isinstance(lay, dict), "layout_report", "缺失")
    for f in ("overlap_count", "occlusion_count", "overflow_count"):
        need(isinstance((lay or {}).get(f), int), "layout_report." + f, "必须为整数实算值")
    pre = res.get("preservation")
    need(isinstance(pre, dict), "preservation", "缺失")
    need(isinstance((pre or {}).get("changed_pixel_ratio"), (int, float)),
         "preservation.changed_pixel_ratio", "必须为 diff 实算值")
    need(isinstance((pre or {}).get("threshold"), (int, float)), "preservation.threshold", "缺失")
    lin = res.get("lineage")
    need(isinstance(lin, dict) and re.fullmatch(r"[0-9a-f]{64}", str((lin or {}).get("input_sha256", ""))),
         "lineage.input_sha256", "必须为输入材料真实 SHA-256")
    gain = res.get("gain")
    need(isinstance(gain, dict), "gain", "缺失；无公平对照时各值置 null 并写 note")
    if isinstance(gain, dict):
        need("baseline" in gain and "skill" in gain, "gain.baseline/skill",
             "必须含基础 Agent 与本 Skill 对照字段（未实测为 null）")
        need("measured_by" in gain, "gain.measured_by",
             "必须写明计算命令：python3 scripts/graphics_tool.py gain baseline_result.json result.json")
    need(isinstance(res.get("metrics"), dict), "metrics", "缺失")
    need(isinstance(res.get("unchecked"), list), "unchecked", "必须为数组")
    need(isinstance(res.get("change_log"), list), "change_log", "必须为数组")
    need(isinstance(res.get("sources"), list), "sources", "必须为数组")
    emit({"ok": not errors, "tool_version": VERSION, "errors": errors}, 0 if not errors else 1)


# ---------------------------------------------------------------- 闭环审计
def cmd_audit(args):
    res = load_json(args.result, "result.json")
    spec = load_json(args.spec, "correction_spec")
    errors = []
    _, glossary, _ = normalize_spec(spec)
    lang = spec.get("language_version")
    if res.get("case_id") != spec.get("case_id"):
        errors.append({"code": "CASE_ID_MISMATCH", "expected": spec.get("case_id"),
                       "got": res.get("case_id")})
    if res.get("language_version") != lang:
        errors.append({"code": "LANGUAGE_VERSION_MISMATCH", "expected": lang,
                       "got": res.get("language_version"),
                       "detail": "输出图稿语言版本必须严格符合案例要求"})
    res_labels = {l.get("id"): l for l in res.get("labels", [])}
    for slab in spec.get("labels", []):
        lid = slab.get("id")
        rl = res_labels.get(lid)
        if rl is None:
            errors.append({"code": "LABEL_MISSING", "id": lid})
            continue
        eff_lang = slab.get("keep_language") or lang
        entry = glossary.get(slab.get("target_ref"), {})
        expected = expected_text(entry, eff_lang)
        if expected is not None and rl.get("final_text") != expected:
            errors.append({"code": "FINAL_TEXT_NOT_VERBATIM", "id": lid,
                           "expected": expected, "got": rl.get("final_text"),
                           "source": "glossary.%s.%s" % (slab.get("target_ref"), eff_lang)})
        if "original_text" in rl and rl.get("original_text") != slab.get("original_text"):
            errors.append({"code": "ORIGINAL_QUOTE_MISMATCH", "id": lid,
                           "expected": slab.get("original_text"), "got": rl.get("original_text")})
        src = rl.get("source") or ""
        m = re.match(r"^glossary\.([A-Za-z0-9_.-]+)\.(zh|en|bilingual)$", src)
        if not m or m.group(1) not in glossary:
            errors.append({"code": "SOURCE_NOT_TRACEABLE", "id": lid, "source": src})
    base_dir = os.path.dirname(os.path.abspath(args.result))
    for a in res.get("artifacts", []):
        p = a.get("path", "")
        full = p if os.path.isabs(p) else os.path.join(base_dir, p)
        if not os.path.exists(full):
            errors.append({"code": "ARTIFACT_MISSING", "path": p})
            continue
        actual = sha256_file(full)
        if actual != a.get("sha256"):
            errors.append({"code": "ARTIFACT_HASH_MISMATCH", "path": p,
                           "expected": a.get("sha256"), "actual": actual})
    if args.layout:
        layout = load_json(args.layout, "layout_spec")
        issues, metrics = layout_check(layout)
        claimed = res.get("layout_report", {})
        for key in ("overlap_count", "occlusion_count", "overflow_count"):
            if claimed.get(key) != metrics[key]:
                errors.append({"code": "LAYOUT_CLAIM_MISMATCH", "field": key,
                               "claimed": claimed.get(key), "recomputed": metrics[key]})
    if args.original and args.edited:
        try:
            r = diff_images(args.original, args.edited, load_mask_boxes(args.spec),
                            args.margin, args.pixel_tolerance)
        except PngError as exc:
            errors.append({"code": "PNG_UNSUPPORTED", "detail": str(exc)})
            r = None
        if r and r.get("ok"):
            claimed_ratio = res.get("preservation", {}).get("changed_pixel_ratio")
            if claimed_ratio is None or abs(claimed_ratio - r["changed_pixel_ratio"]) > 1e-12:
                errors.append({"code": "PRESERVATION_CLAIM_MISMATCH",
                               "claimed": claimed_ratio,
                               "recomputed": r["changed_pixel_ratio"]})
            threshold = res.get("preservation", {}).get("threshold", 0.001)
            if r["changed_pixel_ratio"] > threshold:
                errors.append({"code": "NON_TARGET_MODIFIED",
                               "changed_pixel_ratio": r["changed_pixel_ratio"],
                               "threshold": threshold, "worst_cells": r["worst_cells"]})
    out = {"ok": not errors, "tool_version": VERSION, "errors": errors,
           "checked_labels": len(res_labels), "measured_by":
           "python3 scripts/graphics_tool.py audit result.json --spec spec.json "
           "[--layout layout.json --original a.png --edited b.png]"}
    emit(out, 0 if not errors else 1)


# ---------------------------------------------------------------- 增益对照
def cmd_gain(args):
    base = load_json(args.baseline, "baseline_result")
    skill = load_json(args.skill, "skill_result")
    if base.get("case_id") != skill.get("case_id"):
        fail("GAIN_UNFAIR_COMPARISON", "case_id 不同，拒绝比较",
             baseline_case=base.get("case_id"), skill_case=skill.get("case_id"))
    b_in = (base.get("lineage") or {}).get("input_sha256")
    s_in = (skill.get("lineage") or {}).get("input_sha256")
    if not b_in or not s_in or b_in != s_in:
        fail("GAIN_UNFAIR_COMPARISON", "输入材料 SHA-256 不同或缺失，拒绝比较；"
                                       "只有同输入同权限的对照才允许计算增益",
             baseline_input=b_in, skill_input=s_in)
    keys = sorted(set((base.get("metrics") or {})) | set((skill.get("metrics") or {})))
    deltas, bvals, svals = {}, {}, {}
    for k in keys:
        bv, sv = (base.get("metrics") or {}).get(k), (skill.get("metrics") or {}).get(k)
        bvals[k], svals[k] = bv, sv
        if isinstance(bv, (int, float)) and isinstance(sv, (int, float)):
            deltas[k] = sv - bv
        else:
            deltas[k] = None
    block = {"baseline": bvals, "skill": svals, "delta": deltas,
             "fair": {"same_case": True, "same_input": True, "input_sha256": s_in},
             "measured_by": "python3 scripts/graphics_tool.py gain %s %s"
                            % (args.baseline, args.skill),
             "tool_version": VERSION,
             "note": "仅机算双方 metrics 数值字段差值；端到端耗时与返工轮次须来自平台同预算对照，"
                     "未实测保持 null，禁止自报。"}
    emit({"ok": True, "metrics": deltas, "result_gain_block": block}, 0)


def main():
    ap = argparse.ArgumentParser(description="科研绘图文字修正与中英双语排版机检工具（纯标准库）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="由案例 spec 生成逐字替换计划")
    p.add_argument("spec")
    p.set_defaults(fn=cmd_plan)
    p = sub.add_parser("verify", help="复核替换计划（逐字回对照表）")
    p.add_argument("spec")
    p.add_argument("plan")
    p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("layout", help="换行/字号/位置实算")
    p.add_argument("layout")
    p.add_argument("--fix", action="store_true", help="尝试自动修复并输出 fixed_labels")
    p.add_argument("--out", help="--fix 时把修复后的 layout 写到该路径")
    p.set_defaults(fn=cmd_layout)
    p = sub.add_parser("diff", help="非标签区像素保护对比")
    p.add_argument("original")
    p.add_argument("edited")
    p.add_argument("--mask", required=True, help="含 labels[].box 的 spec/layout JSON")
    p.add_argument("--margin", type=int, default=1, help="标签盒外扩像素（默认 1）")
    p.add_argument("--pixel-tolerance", type=int, default=8, help="单通道容差（默认 8）")
    p.add_argument("--ratio", type=float, default=0.001, help="允许的非标签区改动比例")
    p.add_argument("--report", help="把对比报告写到该路径")
    p.set_defaults(fn=cmd_diff)
    p = sub.add_parser("schema", help="result.json 契约检查")
    p.add_argument("result")
    p.set_defaults(fn=cmd_schema)
    p = sub.add_parser("audit", help="闭环重算对账")
    p.add_argument("result")
    p.add_argument("--spec", required=True)
    p.add_argument("--layout")
    p.add_argument("--original")
    p.add_argument("--edited")
    p.add_argument("--margin", type=int, default=1)
    p.add_argument("--pixel-tolerance", type=int, default=8)
    p.set_defaults(fn=cmd_audit)
    p = sub.add_parser("gain", help="同输入同权限增益对照")
    p.add_argument("baseline")
    p.add_argument("skill")
    p.set_defaults(fn=cmd_gain)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
