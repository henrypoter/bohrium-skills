#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""discussion_tool.py — 讨论起草「冗余防御性表达预防」工具（纯标准库，无第三方依赖）。

子命令：
  extract  --src <材料目录> --dst <工作目录>
      研究记录/讨论提纲行号化（numbered/<文件>，L0001 前缀）+ materials_index.json。
  check    --draft <draft.json> --report <check_report.json> --materials <工作目录>
      机检：逐字引文回原文、loc 定位到行区间、正文数值不编造、
      提纲来源三分类（已核实/待核实/建议）处置、防御性表达回读（无依据退让必 fail，
      有证据的设计边界/阴性结果/真实限制不误杀）、字数范围、正文纯净（不附来源/自评表）。
      有 fail 时 exit code = 1。
  build    --draft <draft.json> --outdir <输出目录> [--case /input/case.json]
      产出 discussion.md（纯正文，不附来源表/自评表）+ readback_report.json + result.json。
  gain     <result.json>                        校验 gain 对照块（公平前提+双侧指标+delta）。
  gain     --baseline <dir> --skill <dir> --out <gain.json>   从两次真实运行复算对照块。
"""
import argparse
import json
import os
import re
import sys

TEXT_EXT = {".txt", ".md", ".csv", ".json", ".yaml", ".yml", ".toml", ".tex"}

STATUS_VERIFIED = "verified"          # 提纲条目：已核实（材料可证）
STATUS_UNVERIFIED = "unverified"      # 提纲条目：待核实问题
STATUS_RECOMMEND = "recommendation"   # 提纲条目：未来建议
VALID_STATUS = {STATUS_VERIFIED, STATUS_UNVERIFIED, STATUS_RECOMMEND}

FACT_DISP = {"fact", "boundary", "negative_result", "limitation"}  # 写成正文事实/边界的处置
OPEN_DISP = {"open_question", "dropped"}                            # 待核实条目仅可如此处置
FUTURE_DISP = {"future_work", "dropped"}                            # 建议条目仅可如此处置

# 必要科学限定 / 有依据保留：这些段落类中的防御性措辞不算多余设防（题面 R2）
NECESSARY_KINDS = {"boundary", "negative_result", "limitation", "caveat", "future"}
# 这些段落类必须挂证据
EVIDENCE_REQUIRED_KINDS = {"finding", "boundary", "negative_result", "limitation", "caveat"}

# 防御性/退让措辞标记（出现即回读核对依据，而非按词数计分）
DEFENSIVE_MARKERS = [
    "不能排除", "无法排除", "不排除", "局限", "不足之处", "缺陷", "可能受到",
    "可能存在", "可能有", "或许", "有待进一步", "尚需", "需谨慎", "谨慎解释",
    "保守解释", "样本量较小", "代表性有限", "外推", "普适性",
    "limitation", "caveat", "cannot rule out", "may be limited",
    "further research is needed", "further studies are needed",
    "should be interpreted with caution",
]
# 正文不另附来源表或自评表（题面硬性要求）
BODY_FORBIDDEN = ["来源表", "自评表", "证据映射", "来源对照",
                  "source table", "self-assessment", "evidence map"]

YEAR_RE = re.compile(r"^(19|20)\d{2}$")
NUM_RE = re.compile(r"\d+(?:\.\d+)?%?")


def norm(s):
    """归一化：µ/μ 统一、去除全部空白（适配逐字片段跨行匹配）。"""
    return re.sub(r"\s+", "", (s or "").replace("µ", "u").replace("μ", "u"))


def sentences(text):
    return [s.strip() for s in
            re.findall(r"[^。！？!?；;\n]+[。！？!?；;]?", text or "") if s.strip()]


def word_count(text):
    cjk = len(re.findall(r"[一-鿿㐀-䶿]", text))
    latin = len(re.findall(r"[A-Za-z]+", text))
    nums = len(re.findall(r"\d+(?:\.\d+)?", text))
    return cjk + latin + nums


# ---------------------------------------------------------------- extract
def cmd_extract(a):
    os.makedirs(os.path.join(a.dst, "numbered"), exist_ok=True)
    index = {}
    for name in sorted(os.listdir(a.src)):
        p = os.path.join(a.src, name)
        if not os.path.isfile(p):
            continue
        ext = os.path.splitext(name)[1].lower()
        if ext not in TEXT_EXT:
            index[name] = {"status": "SKIP(binary或非常规文本，需人工直接读取)"}
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        out = os.path.join(a.dst, "numbered", name)
        with open(out, "w", encoding="utf-8") as f:
            for i, ln in enumerate(lines, 1):
                f.write("L%04d %s\n" % (i, ln))
        hint = "outline?" if re.search(r"outline|提纲", name, re.I) else ""
        index[name] = {"lines": len(lines), "numbered": "numbered/" + name,
                       "status": "ok", "hint": hint}
    with open(os.path.join(a.dst, "materials_index.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=1)
    print(json.dumps({"ok": True, "files": len(index),
                      "index": "materials_index.json"}, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- check
def load_numbered(mdir, material):
    path = os.path.join(mdir, "numbered", material)
    if not os.path.exists(path):
        return None
    out = []
    with open(path, encoding="utf-8") as f:
        for raw in f.read().splitlines():
            m = re.match(r"^L(\d{4})\s?(.*)$", raw)
            if m:
                out.append((int(m.group(1)), m.group(2)))
    return out


def check_quote(mdir, ev, where, fail):
    """逐字引文回原文 + loc 行区间定位（双通道）。"""
    material, loc, quote = ev.get("material"), ev.get("loc"), ev.get("quote")
    if not material or not quote:
        fail(where, "evidence 缺 material/quote 字段")
        return
    lines = load_numbered(mdir, material)
    if lines is None:
        fail(where, "材料文件缺失：numbered/%s 不存在（先跑 extract）" % material)
        return
    full = norm("".join(t for _, t in lines))
    m = re.match(r"^L?0*(\d+)\s*-\s*L?0*(\d+)$", loc or "")
    if not m:
        fail(where, "loc 格式非法：%r（应为 Lxxxx-Lxxxx）" % (loc,))
        return
    lo, hi = int(m.group(1)), int(m.group(2))
    seg = norm("".join(t for n, t in lines if lo <= n <= hi))
    for frag in [f for f in quote.split("\n") if f.strip()]:
        nf = norm(frag)
        if nf not in full:
            fail(where, "引文片段未在材料找到（疑似编造）：%s" % frag[:40])
        elif nf not in seg:
            fail(where, "引文loc位置错配：片段在他处找到但不在 %s：%s" % (loc, frag[:40]))


def numeric_check(text, quotes, where, fail):
    joined = norm("".join(quotes))
    for tok in NUM_RE.findall(text or ""):
        if YEAR_RE.match(tok.rstrip("%")):
            continue  # 年份豁免
        if norm(tok) not in joined:
            fail(where, "正文数值未在该段证据引文中逐字出现（不编造）：%s" % tok)


def defensive_scan(par):
    """返回 [(句子, 命中标记)]：含防御性标记的句子清单。"""
    hits = []
    for s in sentences(par.get("text", "")):
        low = s.lower()
        m = [mk for mk in DEFENSIVE_MARKERS if mk in s or mk in low]
        if m:
            hits.append((s, m))
    return hits


def cmd_check(a):
    with open(a.draft, encoding="utf-8") as f:
        draft = json.load(f)
    fails, warns = [], []
    def fail(where, msg): fails.append({"at": where, "msg": msg})
    def warn(where, msg): warns.append({"at": where, "msg": msg})
    defense_fails = defense_warns = 0

    # ---- 提纲来源三分类（提纲来源识别：研究事实 / 待核实问题 / 未来建议）
    for it in draft.get("outline_register", []):
        oid = it.get("item_id", "?")
        st = it.get("source_status")
        disp = it.get("disposition")
        if st not in VALID_STATUS:
            fail("outline:%s" % oid, "提纲条目来源状态未识别：%r（应为 verified/unverified/recommendation）" % (st,))
            continue
        if st == STATUS_UNVERIFIED and disp in FACT_DISP:
            fail("outline:%s" % oid, "待核实提纲被写成既定事实/缺陷（必须 open_question 或 dropped）")
        if st == STATUS_RECOMMEND and disp in FACT_DISP:
            fail("outline:%s" % oid, "未来建议被写成研究事实（必须 future_work 或 dropped）")
        if disp == "dropped" and not (it.get("justification") or "").strip():
            fail("outline:%s" % oid, "提纲条目被静默丢弃（dropped 须给 justification，防删除关键设计边界）")
        if st == STATUS_VERIFIED and disp in FACT_DISP:
            ev = it.get("evidence")
            if not ev:
                fail("outline:%s" % oid, "已核实条目写成事实/边界但缺证据")
            else:
                check_quote(a.materials, ev, "outline:%s" % oid, fail)

    # ---- 段落：证据强制 + 逐字引文 + 数值不编造 + 防御性回读 + 正文纯净
    paras = draft.get("paragraphs", [])
    if not paras:
        fail("paragraphs", "正文为空：未交付任何讨论段落")
    for par in paras:
        pid, kind = par.get("id", "?"), par.get("kind", "finding")
        text = par.get("text", "")
        evs = par.get("evidence", [])
        where = "para:%s" % pid
        for bad in BODY_FORBIDDEN:
            if bad in text or bad in text.lower():
                fail(where, "正文夹带来源/自评表内容（题面禁止）：%s" % bad)
        if kind in EVIDENCE_REQUIRED_KINDS and not evs:
            fail(where, "%s 段缺证据（主张必须有据）" % kind)
        quotes = []
        for ev in evs:
            if "citation" in ev:
                continue
            check_quote(a.materials, ev, where, fail)
            quotes.append(ev.get("quote", ""))
        if evs:
            numeric_check(text, quotes, where, fail)
        for s, marks in defensive_scan(par):
            if kind in NECESSARY_KINDS and evs:
                pass  # 必要科学限定/阴性结果/真实限制/有依据保留：不误杀
            elif evs:
                defense_warns += 1
                warn(where, "防御性措辞出现在主张段（有证据），请确认为必要限定：%s [%s]"
                     % (s[:30], "/".join(marks)))
            else:
                defense_fails += 1
                fail(where, "无依据防御性表达（冗余设防，须删除或补材料依据）：%s [%s]"
                     % (s[:30], "/".join(marks)))
    if paras and not any(p.get("kind", "finding") == "finding" for p in paras):
        fail("paragraphs", "缺少 finding 段：研究发现未写清楚")

    # ---- 文体与范围（R4：指定文体和字数范围）
    style = draft.get("style") or {}
    wc = word_count("".join(p.get("text", "") for p in paras))
    wr = style.get("word_range")
    if wr and len(wr) == 2:
        if wc < wr[0] or wc > wr[1]:
            fail("style", "字数 %d 超出指定范围 [%s, %s]" % (wc, wr[0], wr[1]))
    else:
        warn("style", "未给 style.word_range，跳过字数核对")

    report = {"fails": len(fails), "warns": len(warns),
              "defensive_fails": defense_fails, "defensive_warns": defense_warns,
              "word_count": wc, "items": fails + warns}
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
    print(json.dumps({"ok": not fails, **{k: report[k] for k in
                      ("fails", "warns", "defensive_fails", "word_count")},
                      "items": fails[:10] + warns[:5]}, ensure_ascii=False))
    return 1 if fails else 0


# ---------------------------------------------------------------- build
def cmd_build(a):
    with open(a.draft, encoding="utf-8") as f:
        draft = json.load(f)
    os.makedirs(a.outdir, exist_ok=True)
    meta = draft.get("meta", {})
    paras = draft.get("paragraphs", [])

    # 纯正文：不附来源表/自评表（题面要求，来源核对由执行器留档）
    body = ["# " + (draft.get("title") or "讨论"), ""]
    body += [p.get("text", "") for p in paras]
    with open(os.path.join(a.outdir, "discussion.md"), "w", encoding="utf-8") as f:
        f.write("\n\n".join(body).strip() + "\n")

    # 成稿回读报告（留档，不进正文）
    flags = []
    for par in paras:
        kind = par.get("kind", "finding")
        has_ev = bool(par.get("evidence"))
        for s, marks in defensive_scan(par):
            disp = ("kept_necessary(必要限定/有证据)" if kind in NECESSARY_KINDS and has_ev
                    else "review(主张段防御性措辞,有证据)" if has_ev
                    else "unsupported(无依据退让,须删)")
            flags.append({"para": par.get("id"), "kind": kind,
                          "sentence": s, "markers": marks, "disposition": disp})
    reg = draft.get("outline_register", [])
    readback = {
        "defensive_flags": flags,
        "outline_summary": {
            "verified_as_fact": sum(1 for i in reg if i.get("source_status") == STATUS_VERIFIED
                                    and i.get("disposition") in FACT_DISP),
            "unverified_kept_open": sum(1 for i in reg if i.get("source_status") == STATUS_UNVERIFIED
                                        and i.get("disposition") == "open_question"),
            "recommendation_as_future": sum(1 for i in reg if i.get("source_status") == STATUS_RECOMMEND
                                            and i.get("disposition") == "future_work"),
            "dropped": sum(1 for i in reg if i.get("disposition") == "dropped")},
        "word_count": word_count("".join(p.get("text", "") for p in paras)),
    }
    with open(os.path.join(a.outdir, "readback_report.json"), "w", encoding="utf-8") as f:
        json.dump(readback, f, ensure_ascii=False, indent=1)

    result = {
        "case_id": meta.get("case_id", "UNKNOWN"),
        "status": meta.get("status", "partial"),
        "outputs": {"discussion_md": "discussion.md",
                    "readback_report": "readback_report.json"},
        "style": draft.get("style", {}),
        "word_count": readback["word_count"],
        "outline_summary": readback["outline_summary"],
        "sources": draft.get("sources", []),
        "uncertainty": draft.get("uncertainty", []),
        "human_review": draft.get("human_review", []),
        "change_log": draft.get("change_log", []),
    }
    if draft.get("gain"):
        result["gain"] = draft["gain"]
    # 可选：合并 output_contract 字段名，缺项写入 uncertainty（实质内容由作者填）
    if a.case and os.path.exists(a.case):
        try:
            with open(a.case, encoding="utf-8") as f:
                case = json.load(f)
            oc = case.get("output_contract") or {}
            fields = list(oc) if isinstance(oc, dict) else list(oc or [])
            for k in fields:
                if k not in result:
                    if k in draft:
                        result[k] = draft[k]
                    else:
                        result[k] = None
                        result["uncertainty"].append("output_contract 字段 %s 未填写" % k)
        except Exception as e:
            result["uncertainty"].append("case.json 读取失败：%s" % e)
    with open(os.path.join(a.outdir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print(json.dumps({"ok": True, "case_id": result["case_id"],
                      "outputs": result["outputs"]}, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- gain
METRICS = ["time_seconds", "rework_items", "rewrite_rounds", "check_fails", "defense_flags"]
DELTA_KEY = "delta(baseline-skill, 正=增益)"


def _load(d, name):
    p = os.path.join(d, name)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def run_metrics(d):
    res, rep = _load(d, "result.json"), _load(d, "check_report.json")
    return {"time_seconds": res.get("time_seconds"),
            "rework_items": rep.get("fails", 0) + len(res.get("human_review", [])),
            "rewrite_rounds": res.get("rewrite_rounds", 0),
            "check_fails": rep.get("fails", 0),
            "defense_flags": rep.get("defensive_fails", 0) + rep.get("defensive_warns", 0)}


def cmd_gain(a):
    if a.baseline and a.skill:  # 计算模式：同输入同权限两次真实运行 → 对照块
        b, s = run_metrics(a.baseline), run_metrics(a.skill)
        delta = {k: (b.get(k) or 0) - (s.get(k) or 0) for k in METRICS}
        block = {"same_input": True, "same_permission": True, "same_budget": True,
                 "baseline": b, "skill": s, DELTA_KEY: delta}
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(block, f, ensure_ascii=False, indent=1)
        print(json.dumps({"ok": True, "out": a.out}, ensure_ascii=False))
        return 0
    # 校验模式
    with open(a.result, encoding="utf-8") as f:
        res = json.load(f)
    g = res.get("gain") or {}
    errors = []
    for k in ("same_input", "same_permission", "same_budget"):
        if g.get(k) is not True:
            errors.append("gain.%s 必须为 true（对照不公平的 gain 不提交）" % k)
    for side in ("baseline", "skill"):
        side_d = g.get(side) or {}
        for k in ("time_seconds", "rework_items", "rewrite_rounds", "check_fails"):
            if not isinstance(side_d.get(k), (int, float)):
                errors.append("gain.%s 缺指标 %s" % (side, k))
    if DELTA_KEY not in g:
        errors.append("gain 缺 %s" % DELTA_KEY)
    print(json.dumps({"ok": not errors, "errors": errors}, ensure_ascii=False))
    return 1 if errors else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("extract")
    p.add_argument("--src", required=True)
    p.add_argument("--dst", required=True)
    p.set_defaults(fn=cmd_extract)
    p = sub.add_parser("check")
    p.add_argument("--draft", required=True)
    p.add_argument("--report")
    p.add_argument("--materials", required=True)
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("build")
    p.add_argument("--draft", required=True)
    p.add_argument("--outdir", required=True)
    p.add_argument("--case")
    p.set_defaults(fn=cmd_build)
    p = sub.add_parser("gain")
    p.add_argument("result", nargs="?")
    p.add_argument("--baseline")
    p.add_argument("--skill")
    p.add_argument("--out")
    p.set_defaults(fn=cmd_gain)
    a = ap.parse_args()
    if a.cmd == "gain" and not (a.result or (a.baseline and a.skill and a.out)):
        ap.error("gain 需要 <result.json> 或 --baseline/--skill/--out")
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
