#!/usr/bin/env python3
"""xrd_pack：XRD 双面板图稿包的加载、判定规则、修复与差异对账（纯标准库）。

约定模板绑定（详见 SKILL.md 与 templates/data.template.json）：
  data.json  schema="xrd-figure-pack/v1"，含 axes.{x,y}.ticks、
             samples[].{id,name,color,pdf_card,peaks[].{two_theta,label},pattern}
  figure.svg 元素按 id 绑定：
    curve-<样品id>             实验曲线（polyline/path，严禁修改）
    peak-label-<样品id>-<i>    峰位标签文本
    legend-label-<样品id>      图例样品名文本
    legend-swatch-<样品id>     图例色样（stroke）
    pdf-card-<样品id>          PDF 标准卡片编号文本
    x-tick-<i> / y-tick-<i>    坐标刻度文本
判定容差：峰位数值容差 PEAK_TOL；刻度数值容差 TICK_TOL；颜色按 #rrggbb 规范化比较；
样品名与卡片编号逐字符比较（去首尾空白）。凡绑定元素缺失或类型未知，记入
unchecked 并保守不修，绝不猜测。
"""
import hashlib
import json
import os
import re
import xml.etree.ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)

SKILL_VERSION = "1.0.0"
DATA_SCHEMA = "xrd-figure-pack/v1"
ISSUES_SCHEMA = "xrd-issues/v1"
PEAK_TOL = 0.005
TICK_TOL = 1e-9
COMPARE_ATTRS = ("stroke", "fill", "stroke-width", "points", "d", "x", "y",
                 "x1", "y1", "x2", "y2", "cx", "cy", "r", "width", "height",
                 "font-size", "text-anchor", "transform")


class PackError(Exception):
    """图稿包不可恢复的输入错误。"""


# --------------------------------------------------------------- 基础工具 ---
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for blk in iter(lambda: fh.read(65536), b""):
            h.update(blk)
    return h.hexdigest()


def norm_color(value):
    """颜色规范化为 #rrggbb 小写；无法解析返回 None。"""
    if value is None:
        return None
    v = value.strip().lower()
    m = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", v)
    if not m:
        return None
    h = m.group(1)
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return "#" + h


def as_number(text):
    try:
        return float(str(text).strip())
    except (TypeError, ValueError):
        return None


def fmt_number(x):
    f = float(x)
    return str(int(f)) if f.is_integer() else ("%.10g" % f)


def expected_peak_label(peak):
    if peak.get("label") is not None:
        return str(peak["label"]).strip()
    return "%.2f" % float(peak["two_theta"])


def num_equal(a, b, tol):
    na, nb = as_number(a), as_number(b)
    if na is None or nb is None:
        return str(a).strip() == str(b).strip()
    return abs(na - nb) <= tol


# --------------------------------------------------------------- 图稿包 ---
def load_pack(pkg_dir):
    """加载图稿包，返回 dict；缺文件/坏 JSON/坏 SVG 抛 PackError。"""
    svg_path = os.path.join(pkg_dir, "figure.svg")
    data_path = os.path.join(pkg_dir, "data.json")
    tool_path = os.path.join(pkg_dir, "tools", "svg2png.py")
    for p in (svg_path, data_path):
        if not os.path.isfile(p):
            raise PackError("缺少必需文件: %s" % p)
    try:
        with open(data_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise PackError("data.json 解析失败: %s" % exc)
    if not isinstance(data.get("samples"), list) or not data["samples"]:
        raise PackError("data.json 缺少非空 samples 数组")
    for i, s in enumerate(data["samples"]):
        for key in ("id", "name", "color"):
            if key not in s:
                raise PackError("data.json:samples[%d] 缺字段 %s" % (i, key))
    try:
        tree = ET.parse(svg_path)
    except (OSError, ET.ParseError) as exc:
        raise PackError("figure.svg 解析失败: %s" % exc)
    with open(svg_path, "rb") as fh:
        svg_bytes = fh.read()
    return {"dir": pkg_dir, "svg_path": svg_path, "data_path": data_path,
            "tool_path": tool_path if os.path.isfile(tool_path) else None,
            "data": data, "tree": tree, "svg_bytes": svg_bytes}


def by_id(root):
    return {el.get("id"): el for el in root.iter() if el.get("id")}


# ----------------------------------------------------------- 判定与修复 ---
def run_checks(data, root):
    """对照 data.json 逐项判定 figure.svg。返回 (issues, unchecked)。

    issue: {element,type,found,expected,action,evidence,fix:{kind,...}}
    unchecked: {element,reason,action:"reported"}
    """
    issues = []
    unchecked = []
    ids = by_id(root)

    def miss(eid, why):
        unchecked.append({"element": eid, "reason": why, "action": "reported"})

    for si, sample in enumerate(data["samples"]):
        sid = sample["id"]
        # 1) 峰位标签
        for pi, peak in enumerate(sample.get("peaks", [])):
            eid = "peak-label-%s-%d" % (sid, pi)
            expected = expected_peak_label(peak)
            ev = "data.json:samples[%d].peaks[%d].%s" % (
                si, pi, "label" if peak.get("label") is not None else "two_theta")
            el = ids.get(eid)
            if el is None:
                miss(eid, "绑定元素缺失，保守不修")
                continue
            found = (el.text or "").strip()
            if not num_equal(found, expected, PEAK_TOL):
                issues.append({"element": eid, "type": "peak_label_mismatch",
                               "found": found, "expected": expected,
                               "evidence": ev, "fix": {"kind": "text", "value": expected}})
        # 2) 样品名称（含相互混淆：逐字符与 data.json 权威值比较即可捕获）
        eid = "legend-label-%s" % sid
        el = ids.get(eid)
        if el is None:
            miss(eid, "绑定元素缺失，保守不修")
        else:
            found = (el.text or "").strip()
            expected = str(sample["name"]).strip()
            if found != expected:
                issues.append({"element": eid, "type": "sample_name_mismatch",
                               "found": found, "expected": expected,
                               "evidence": "data.json:samples[%d].name" % si,
                               "fix": {"kind": "text", "value": expected}})
        # 3) PDF 标准卡片编号
        if sample.get("pdf_card") is not None:
            eid = "pdf-card-%s" % sid
            el = ids.get(eid)
            if el is None:
                miss(eid, "绑定元素缺失，保守不修")
            else:
                found = (el.text or "").strip()
                expected = str(sample["pdf_card"]).strip()
                if found != expected:
                    issues.append({"element": eid, "type": "pdf_card_mismatch",
                                   "found": found, "expected": expected,
                                   "evidence": "data.json:samples[%d].pdf_card" % si,
                                   "fix": {"kind": "text", "value": expected}})
        # 4) 图例颜色与曲线/数据对应
        eid = "legend-swatch-%s" % sid
        el = ids.get(eid)
        if el is None:
            miss(eid, "绑定元素缺失，保守不修")
        else:
            want = norm_color(sample.get("color"))
            got = norm_color(el.get("stroke") or el.get("fill"))
            if want is not None and got != want:
                expected = str(sample["color"]).strip()  # 保留 data.json 原始写法
                issues.append({"element": eid, "type": "legend_color_mismatch",
                               "found": (el.get("stroke") or el.get("fill") or "").strip(),
                               "expected": expected,
                               "evidence": "data.json:samples[%d].color" % si,
                               "fix": {"kind": "attr", "attr": "stroke", "value": expected}})
        # 曲线颜色只核对不修改（曲线元素严禁改动）
        curve = ids.get("curve-%s" % sid)
        if curve is not None:
            want = norm_color(sample.get("color"))
            got = norm_color(curve.get("stroke"))
            if want is not None and got != want:
                unchecked.append({"element": "curve-%s" % sid,
                                  "reason": "曲线颜色 %s 与 data.json %s 不符；曲线严禁修改，转人工" % (got, want),
                                  "action": "reported"})
    # 5) 坐标刻度
    axes = data.get("axes") or {}
    for axis in ("x", "y"):
        ticks = ((axes.get(axis) or {}).get("ticks")) or []
        for ti, tick in enumerate(ticks):
            eid = "%s-tick-%d" % (axis, ti)
            expected = fmt_number(tick)
            el = ids.get(eid)
            if el is None:
                miss(eid, "绑定元素缺失，保守不修")
                continue
            found = (el.text or "").strip()
            if not num_equal(found, expected, TICK_TOL):
                issues.append({"element": eid, "type": "tick_mismatch",
                               "found": found, "expected": expected,
                               "evidence": "data.json:axes.%s.ticks[%d]" % (axis, ti),
                               "fix": {"kind": "text", "value": expected}})
    for n, iss in enumerate(issues, 1):
        iss["id"] = "ISS-%03d" % n
        iss["action"] = "fixed"
    return issues, unchecked


def apply_fixes(root, issues):
    """按 issue.fix 就地修改元素；只改文本或指定属性，绝不触碰曲线几何。"""
    ids = by_id(root)
    for iss in issues:
        el = ids.get(iss["element"])
        if el is None:
            iss["action"] = "reported"
            continue
        fix = iss["fix"]
        if fix["kind"] == "text":
            el.text = fix["value"]
        elif fix["kind"] == "attr":
            el.set(fix["attr"], fix["value"])
        else:
            iss["action"] = "reported"


def serialize_svg(tree):
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(
        tree.getroot(), encoding="unicode") + "\n"


# ----------------------------------------------------------- 差异与对账 ---
def snapshot_states(root):
    """元素级快照：id（无 id 用 tag#序号）-> {text, attrs(白名单)}。"""
    out = {}
    counts = {}
    for el in root.iter():
        eid = el.get("id")
        if not eid:
            t = el.tag.split("}")[-1]
            counts[t] = counts.get(t, 0) + 1
            eid = "%s#%d" % (t, counts[t])
        out[eid] = {"text": (el.text or "").strip(),
                    "attrs": {k: v for k, v in sorted(el.attrib.items())
                              if k != "id" and k in COMPARE_ATTRS}}
    return out


def diff_states(before, after):
    """返回元素级差异列表 [{element,field,old,new}]。"""
    diffs = []
    for eid in sorted(set(before) | set(after)):
        if eid not in before:
            diffs.append({"element": eid, "field": "*", "old": None, "new": "added"})
            continue
        if eid not in after:
            diffs.append({"element": eid, "field": "*", "old": "removed", "new": None})
            continue
        a, b = before[eid], after[eid]
        if a["text"] != b["text"]:
            diffs.append({"element": eid, "field": "text",
                          "old": a["text"], "new": b["text"]})
        for attr in sorted(set(a["attrs"]) | set(b["attrs"])):
            va, vb = a["attrs"].get(attr), b["attrs"].get(attr)
            if va != vb:
                diffs.append({"element": eid, "field": "attr:" + attr,
                              "old": va, "new": vb})
    return diffs


def curve_violations(before, after):
    """曲线元素（id 以 curve- 开头）的任何几何/样式改动都是违规。"""
    bad = []
    for eid in before:
        if not eid.startswith("curve-"):
            continue
        if eid not in after:
            bad.append({"element": eid, "reason": "曲线元素被删除"})
            continue
        if before[eid] != after[eid]:
            bad.append({"element": eid, "reason": "曲线元素被修改（严禁修改实验曲线数据）"})
    for eid in after:
        if eid.startswith("curve-") and eid not in before:
            bad.append({"element": eid, "reason": "新增曲线元素"})
    return bad


def reconcile(diffs, issues):
    """修复记录与实际改动对账：每处差异须对应一条 fixed 记录且新值=expected，
    每条 fixed 记录须对应至少一处差异。返回错误列表（空=对账通过）。"""
    errors = []
    fixed = [i for i in issues if i.get("action") == "fixed"]
    text_types = {"peak_label_mismatch", "sample_name_mismatch",
                  "pdf_card_mismatch", "tick_mismatch"}
    for d in diffs:
        hit = None
        for iss in fixed:
            if iss["element"] != d["element"]:
                continue
            t = iss.get("type")
            if t in text_types and d["field"] == "text" and d["new"] == iss["expected"]:
                hit = iss
                break
            if t == "legend_color_mismatch" and d["field"] == "attr:stroke" \
                    and norm_color(d["new"]) == norm_color(iss["expected"]):
                hit = iss
                break
        if hit is None:
            errors.append("改动无修复记录或新值与 expected 不符: %s.%s (%r -> %r)"
                          % (d["element"], d["field"], d["old"], d["new"]))
    for iss in fixed:
        if not any(d["element"] == iss["element"] for d in diffs):
            errors.append("修复记录 %s(%s) 无对应实际改动" % (iss["id"], iss["element"]))
    return errors


def write_issues_json(path, pkg_dir, issues, unchecked, extras):
    doc = {"schema": ISSUES_SCHEMA, "package": os.path.abspath(pkg_dir),
           "summary": {"issues_found": len(issues),
                       "issues_fixed": sum(1 for i in issues if i.get("action") == "fixed"),
                       "unchecked": len(unchecked)},
           "issues": [{k: v for k, v in i.items() if k != "fix"} for i in issues],
           "unchecked": unchecked}
    doc["summary"].update(extras)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)
    return doc
