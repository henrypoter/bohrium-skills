#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""defense_tool.py — 去除稿件冗余防御性表达的纯标准库工具（无第三方依赖）。

子命令：
  extract  --src <材料目录> --dst <工作目录>        材料行号化索引（L0001…）
  scan     --draft <原稿文件>                        问题定位：标记防御性表达候选句
  locate   --file <文本文件> --quote <逐字片段>      定位到句：输出 P<段>-S<句>
  verify   --revision <revision.json> [--materials <材料目录>] [--report <报告路径>]
           改后证据核对（硬约束机检；exit 1 = 仍有 fail）
  report   --revision <revision.json> --out <改动说明.md>
  schema   <result.json>                             运行输出契约校验
  gain     <result.json>                             gain 对照块校验
  gain     --baseline <运行目录> --skill <运行目录> --out <gain.json>   gain 对照块计算
"""
import json
import os
import re
import sys

# ---------------------------------------------------------------- 文本工具

def norm(s):
    """归一化：不换语义，仅折叠空白、统一 µ/μ 与换行。"""
    if s is None:
        return ""
    s = str(s).replace(" ", " ").replace("µ", "μ")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"\s+", " ", s).strip()


def nospace(s):
    return re.sub(r"\s+", "", norm(s))


def split_paragraphs(text):
    t = str(text).replace("\r\n", "\n").replace("\r", "\n")
    return [p.strip() for p in re.split(r"\n+", t) if p.strip()]


def split_sentences(par):
    sents, buf = [], ""
    n = len(par)
    for i, ch in enumerate(par):
        buf += ch
        if ch in "。！？!?；;…":
            if buf.strip():
                sents.append(buf.strip())
            buf = ""
        elif ch == ".":
            prev = par[i - 1] if i > 0 else ""
            nxt = par[i + 1] if i + 1 < n else ""
            if not (prev.isdigit() and nxt.isdigit()) and (not nxt or nxt.isspace()):
                if buf.strip():
                    sents.append(buf.strip())
                buf = ""
    if buf.strip():
        sents.append(buf.strip())
    return sents


def sentence_map(text):
    """返回 [(loc, sentence)]，loc 形如 P2-S3（1 起始）。"""
    out = []
    for pi, par in enumerate(split_paragraphs(text), 1):
        for si, sent in enumerate(split_sentences(par), 1):
            out.append(("P%d-S%d" % (pi, si), sent))
    return out


def find_loc(text, quote):
    nq = norm(quote)
    for loc, sent in sentence_map(text):
        if nq and nq in norm(sent):
            return loc
    return None


# ---------------------------------------------------------------- 模式库（问题定位启发式，非判分依据）

PATTERNS = {
    "strawman": [  # 先设立再否认的强主张
        r"这.{0,6}(并|却|也)?不(意味|说明|证明)着.{0,25}(所有|任何|一切|完全|普遍|绝对)",
        r"(并非|并不是|并不是说).{0,20}(所有|任何|一切|完全|普遍|绝对)",
        r"(虽然|尽管).{0,20}(不能|无法).{0,8}(断言|证明|保证|推广|外推)",
        r"does not (mean|imply|prove|suggest).{0,40}(all|every|any|univers)",
        r"this is not to say.{0,40}(all|every|any)",
    ],
    "unfounded_doubt": [  # 无据疑虑（材料未报告的干扰因素/存疑提示）
        r"(不能|无法|难以)排除",
        r"不排除.{0,12}可能",
        r"可能存在.{0,12}(混杂|干扰|偏倚|混淆|其他)",
        r"(混杂|干扰|偏倚|其他)因素.{0,10}(影响|作用|干扰)",
        r"未测量.{0,10}(因素|变量)",
        r"cannot (rule out|exclude)",
        r"may be confounded",
        r"potential confound",
    ],
    "vague_hedge": [  # 反复削弱已有发现的空泛退让
        r"需要谨慎(地)?(解读|对待|看待|理解)",
        r"应(保持|持|采取)谨慎",
        r"(仍|尚|还)?有待进一步(的)?(研究|验证|确认|探讨|考察)",
        r"仍需进一步(研究|验证|确认|探讨)",
        r"证据尚(不|未)(充分|确凿)",
        r"结果仅(供|作)参考",
        r"should be interpreted with caution",
        r"further (studies|research|work) (are|is) (needed|required|warranted)",
        r"remains to be (seen|determined|confirmed)",
        r"warrants further investigation",
    ],
}

PROTECTED_HINTS = {
    "design_boundary": [r"非随机", r"未随机化", r"未(进行|采用)随机", r"non[- ]?random", r"not randomi[sz]ed"],
    "negative_result": [r"未(观察|检测|发|见)到?显著", r"无显著(差异|变化|影响|关联)", r"差异(并)?不显著",
                        r"no significant", r"did not (differ|reach significance)", r"阴性"],
    "reported_limitation": [r"本研究(的)?(局限|限制|不足)", r"研究(的)?局限", r"受限于", r"limitation"],
    "future_suggestion": [r"建议(后续|今后|未来)", r"后续(可|应|需)(开展|进行)", r"future (studies|work) (could|should)"],
}

CAT_ZH = {"strawman": "先设立再否认的强主张", "unfounded_doubt": "无据疑虑", "vague_hedge": "空泛退让"}

NUM_RE = re.compile(r"\d+(?:\.\d+)?%?")
YEAR_RE = re.compile(r"^(19|20)\d\d$")


def numeric_tokens(text):
    toks = []
    for m in NUM_RE.finditer(str(text)):
        t = m.group(0)
        if YEAR_RE.match(t.rstrip("%")):
            continue  # 年份豁免
        toks.append(t)
    return toks


def read_text(p):
    return open(p, encoding="utf-8").read()


def out(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False, indent=1))
    sys.exit(code)


# ---------------------------------------------------------------- extract

def cmd_extract(a):
    src, dst = a["--src"], a["--dst"]
    os.makedirs(dst, exist_ok=True)
    index = {}
    for fn in sorted(os.listdir(src)):
        p = os.path.join(src, fn)
        if not os.path.isfile(p):
            continue
        try:
            text = read_text(p)
        except (UnicodeDecodeError, ValueError):
            index[fn] = {"status": "SKIP(非UTF-8文本，需人工登记)"}
            continue
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        with open(os.path.join(dst, fn + ".txt"), "w", encoding="utf-8") as f:
            for i, ln in enumerate(lines, 1):
                f.write("L%04d %s\n" % (i, ln))
        index[fn] = {"status": "ok", "lines": len(lines)}
    json.dump(index, open(os.path.join(dst, "materials_index.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    out({"ok": True, "index": index})


# ---------------------------------------------------------------- scan / locate

def scan_text(text):
    sentences = []
    for loc, sent in sentence_map(text):
        flags = []
        for cat, pats in PATTERNS.items():
            for pat in pats:
                if re.search(pat, sent, re.I):
                    flags.append({"category": cat, "label": CAT_ZH[cat], "pattern": pat})
                    break
        hints = [k for k, pats in PROTECTED_HINTS.items()
                 if any(re.search(p, sent, re.I) for p in pats)]
        sentences.append({
            "loc": loc, "text": sent, "flags": flags,
            "protected_hints": hints,
            "conflict": bool(flags and hints),  # 既像防御又含保护线索 → 必须回材料核对
            "numbers": numeric_tokens(sent),
        })
    return sentences


def cmd_scan(a):
    text = read_text(a["--draft"])
    sentences = scan_text(text)
    flagged = [s for s in sentences if s["flags"]]
    out({"ok": True,
         "total_sentences": len(sentences),
         "flagged_candidates": [{"loc": s["loc"], "text": s["text"],
                                 "categories": [f["category"] for f in s["flags"]],
                                 "protected_hints": s["protected_hints"],
                                 "conflict": s["conflict"]} for s in flagged],
         "note": "候选≠必删：protected_hints 非空或 conflict=true 的句子必须回材料核对后再定夺。"})


def cmd_locate(a):
    text = read_text(a["--file"])
    loc = find_loc(text, a["--quote"])
    if loc is None:
        out({"ok": False, "error": "引文片段未在文本找到（疑似编造或转写改动）"}, 1)
    out({"ok": True, "loc": loc})


# ---------------------------------------------------------------- verify（改后证据核对，硬约束）

EDIT_ACTIONS = ("delete", "rewrite", "keep")
EDIT_CATS = ("strawman", "unfounded_doubt", "vague_hedge", "other")
BASIS = ("not_in_materials", "reported", "editor_request")
PROTECTED_KINDS_NEED_MATERIAL = ("design_boundary", "negative_result", "reported_limitation",
                                 "data", "comparison")
PROTECTED_KINDS = PROTECTED_KINDS_NEED_MATERIAL + ("future_suggestion", "faithful_translation", "locked")


def load_materials(d):
    """{文件名: 原文}；目录不存在返回 None。"""
    if not d or not os.path.isdir(d):
        return None
    mats = {}
    for fn in sorted(os.listdir(d)):
        p = os.path.join(d, fn)
        if os.path.isfile(p):
            try:
                mats[fn] = read_text(p)
            except (UnicodeDecodeError, ValueError):
                pass
    return mats


def check_material_quote(mq, mats, where, fails, loc=None):
    """material_quote 必须逐字落在某份材料中；给 loc(Lxxxx-Lxxxx) 时必须落在区间内。"""
    nq = norm(mq)
    for fn, text in mats.items():
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if loc:
            m = re.match(r"^L(\d+)(?:-L(\d+))?$", loc)
            if not m:
                fails.append("%s：材料引文 loc 格式错误（应 L0001-L0003）：%s" % (where, loc))
                return
            lo = int(m.group(1)); hi = int(m.group(2) or m.group(1))
            seg = norm(" ".join(lines[lo - 1:hi]))
            if nq in seg:
                return
            if nq in norm(text):
                fails.append("%s：材料引文位置错配（片段在他处找到，不在 %s %s）：%s"
                             % (where, fn, loc, mq[:40]))
            else:
                fails.append("%s：材料引文未在材料找到（疑似编造）：%s" % (where, mq[:40]))
            return
        if nq in norm(text):
            return
    fails.append("%s：材料引文未在材料找到（疑似编造）：%s" % (where, mq[:40]))


def cmd_verify(a):
    rev = json.load(open(a["--revision"], encoding="utf-8"))
    mats = load_materials(a.get("--materials"))
    fails, warns = [], []

    case_id = rev.get("case_id")
    status = rev.get("status")
    original = rev.get("original_text") or ""
    revised = rev.get("revised_text") or ""
    edits = rev.get("edits")
    protected = rev.get("protected")

    # 契约
    if not case_id:
        fails.append("缺 case_id")
    if status not in ("complete", "partial", "kept", "in_progress"):
        fails.append("status 非法：%r（应 complete/partial/kept/in_progress）" % status)
    if not norm(original):
        fails.append("original_text 为空")
    if not norm(revised):
        fails.append("revised_text 为空（必须交付完整修订稿）")
    if not isinstance(edits, list):
        fails.append("edits 缺失或不是列表"); edits = []
    if not isinstance(protected, list):
        fails.append("protected 缺失或不是列表"); protected = []
    if status == "partial" and not rev.get("uncertainties"):
        fails.append("status=partial 但 uncertainties 为空（须写明缺什么、为什么）")

    # kept：原稿合适保持原样（零改动闭环）
    if status == "kept":
        if norm(original) != norm(revised):
            fails.append("status=kept 但修订稿与原稿不一致（保持原样不得改动）")
        if edits:
            fails.append("status=kept 但 edits 非空")

    ids = set()
    for e in edits:
        eid = e.get("id") or "<无id>"
        where = "edits[%s]" % eid
        if eid in ids:
            fails.append("%s：id 重复" % where)
        ids.add(eid)
        act, cat = e.get("action"), e.get("category", "other")
        tq, loc = e.get("target_quote") or "", e.get("loc") or ""
        if act not in EDIT_ACTIONS:
            fails.append("%s：action 非法：%r" % (where, act)); continue
        if cat not in EDIT_CATS:
            fails.append("%s：category 非法：%r" % (where, cat))
        # 逐字引文回原文
        if not norm(tq):
            fails.append("%s：缺 target_quote" % where)
        elif norm(tq) not in norm(original):
            fails.append("%s：target_quote 未在原稿找到（疑似编造）：%s" % (where, tq[:40]))
        # 定位到句
        if not loc:
            fails.append("%s：缺 loc（主要改动必须定位到句）" % where)
        elif norm(tq):
            real = find_loc(original, tq)
            if real is None:
                pass  # 上面已记编造
            elif real != loc:
                fails.append("%s：loc 位置错配（标 %s，实在 %s）" % (where, loc, real))
        # 声明改动与实际修订稿一致
        if act == "delete" and norm(tq) and norm(tq) in norm(revised):
            fails.append("%s：声明删除但目标句仍在修订稿（声明与实际不一致）" % where)
        if act in ("keep",) and norm(tq) and norm(tq) not in norm(revised):
            fails.append("%s：action=keep 但目标句不在修订稿" % where)
        if act == "rewrite":
            rep = e.get("replacement") or ""
            if not norm(rep):
                fails.append("%s：rewrite 缺 replacement" % where)
            elif norm(rep) not in norm(revised):
                fails.append("%s：replacement 未在修订稿出现" % where)
        # 主要改动可复核：理由 + 材料依据类型
        if act in ("delete", "rewrite"):
            if not norm(e.get("reason")):
                fails.append("%s：缺改动理由 reason" % where)
            basis = e.get("material_basis")
            if cat in ("strawman", "unfounded_doubt", "vague_hedge"):
                if basis not in BASIS:
                    fails.append("%s：缺 material_basis（应 not_in_materials/reported/editor_request）" % where)
                elif basis == "reported":
                    mq = e.get("material_quote")
                    if not mq:
                        fails.append("%s：material_basis=reported 但缺 material_quote" % where)
                    elif mats is not None:
                        check_material_quote(mq, mats, where, fails, e.get("material_loc"))
                elif basis == "not_in_materials" and e.get("material_quote"):
                    warns.append("%s：basis=not_in_materials 却附 material_quote，请核实" % where)

    # 必要信息与科学边界：protected 逐项核对
    for i, p in enumerate(protected):
        where = "protected[%d]" % i
        kind, q = p.get("kind"), p.get("quote") or ""
        if kind not in PROTECTED_KINDS:
            fails.append("%s：kind 非法：%r" % (where, kind))
        if not norm(q):
            fails.append("%s：缺 quote" % where)
            continue
        if norm(q) not in norm(original):
            fails.append("%s：quote 未在原稿找到（疑似编造）：%s" % (where, q[:40]))
        elif p.get("loc"):
            real = find_loc(original, q)
            if real and real != p["loc"]:
                fails.append("%s：loc 位置错配（标 %s，实在 %s）" % (where, p["loc"], real))
        if norm(q) not in norm(revised):
            fails.append("%s：必要限定被删——quote 未在修订稿保留（%s）：%s" % (where, kind, q[:40]))
        if kind in PROTECTED_KINDS_NEED_MATERIAL:
            mq = p.get("material_quote")
            if not mq:
                fails.append("%s：%s 类必要限定缺 material_quote（必须给出材料依据）" % (where, kind))
            elif mats is not None:
                check_material_quote(mq, mats, where, fails, p.get("material_loc"))
        elif p.get("material_quote") and mats is not None:
            check_material_quote(p["material_quote"], mats, where, fails, p.get("material_loc"))

    # 真算不编造：修订稿每个数值必须能在原稿中找到（年份豁免）
    if norm(original):
        src = nospace(original)
        for t in sorted(set(numeric_tokens(revised))):
            if nospace(t) not in src:
                fails.append("数值无出处：修订稿数值 %r 未在原稿出现（禁止新造/换算数字）" % t)

    # evidence 列表（可选）：逐字回材料
    if mats is not None:
        for i, ev in enumerate(rev.get("evidence") or []):
            q = ev.get("quote")
            if q:
                check_material_quote(q, mats, "evidence[%d]" % i, fails, ev.get("loc"))
    else:
        warns.append("未提供 --materials，材料引文与 reported 类依据未做逐字核对")

    # 闭环：修订稿残留防御性表达提示（不拦截）
    for s in scan_text(revised):
        if s["flags"] and not s["protected_hints"]:
            covered = any(norm(p.get("quote", "")) and norm(s["text"]) in norm(p["quote"])
                          for p in protected)
            kept = any(e.get("action") == "keep" and norm(e.get("target_quote", ""))
                       and norm(s["text"]) in norm(e["target_quote"]) for e in edits)
            if not covered and not kept:
                warns.append("疑似残留防御性表达（未列入 protected/keep）：%s %s"
                             % (s["loc"], s["text"][:30]))

    rep = {"ok": not fails, "case_id": case_id, "fails": fails, "warns": warns,
           "counts": {"edits": len(edits), "protected": len(protected),
                      "fails": len(fails), "warns": len(warns)}}
    if a.get("--report"):
        json.dump(rep, open(a["--report"], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    out(rep, 0 if not fails else 1)


# ---------------------------------------------------------------- report（主要改动说明）

def cmd_report(a):
    rev = json.load(open(a["--revision"], encoding="utf-8"))
    L = ["# 主要改动说明（%s）" % (rev.get("case_id", "?")), "",
         "status：%s" % rev.get("status"), ""]
    L += ["## 改动清单", "",
          "| 编号 | 动作 | 类别 | 位置 | 原文（逐字） | 改后 | 依据 |", "|---|---|---|---|---|---|---|"]
    for e in rev.get("edits", []):
        if e.get("action") == "delete":
            after = "（删除）"
        elif e.get("action") == "rewrite":
            after = e.get("replacement") or ""
        else:
            after = "（保留）"
        L.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            e.get("id", "?"), e.get("action", "?"), e.get("category", "?"), e.get("loc", "?"),
            (e.get("target_quote") or "").replace("|", "\\|")[:60],
            after.replace("|", "\\|")[:60],
            "%s；%s" % (e.get("material_basis", "-"), (e.get("reason") or "").replace("|", "\\|")[:40])))
    L += ["", "## 保留的必要限定", "",
          "| 类别 | 原稿位置 | 逐字片段 | 材料依据 |", "|---|---|---|---|"]
    for i, p in enumerate(rev.get("protected", [])):
        L.append("| %s | %s | %s | %s |" % (
            p.get("kind", "?"), p.get("loc", "-"),
            (p.get("quote") or "").replace("|", "\\|")[:60],
            (p.get("material_quote") or "（作者本意/授权范围，无需材料）").replace("|", "\\|")[:60]))
    if rev.get("uncertainties"):
        L += ["", "## 不确定与限制", ""] + ["- %s" % u for u in rev["uncertainties"]]
    path = a["--out"]
    open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")
    out({"ok": True, "path": path, "edits": len(rev.get("edits", [])),
         "protected": len(rev.get("protected", []))})


# ---------------------------------------------------------------- schema（运行输出契约）

def cmd_schema(a):
    r = json.load(open(a["_"][0], encoding="utf-8"))
    errs = []
    if not r.get("case_id"):
        errs.append("缺 case_id")
    if r.get("status") not in ("complete", "partial", "kept", "in_progress", "issues"):
        errs.append("status 缺失或非法")
    res = r.get("result")
    if not isinstance(res, dict) or not norm(res.get("text")):
        errs.append("result.text 缺失或为空（必须交付完整修订稿正文）")
    if not isinstance(r.get("evidence"), list):
        errs.append("evidence 缺失或不是列表")
    if not isinstance(r.get("uncertainties"), list):
        errs.append("uncertainties 缺失或不是列表")
    out({"ok": not errs, "errors": errs}, 0 if not errs else 1)


# ---------------------------------------------------------------- gain（使用增益对照块）

GAIN_KEYS = ("time_seconds", "rework_items", "rewrite_rounds", "verify_fails", "edits_declared")


def run_metrics(d):
    rj = os.path.join(d, "result.json")
    vj = os.path.join(d, "verify_report.json")
    r = json.load(open(rj, encoding="utf-8")) if os.path.exists(rj) else {}
    v = json.load(open(vj, encoding="utf-8")) if os.path.exists(vj) else {}
    return {
        "time_seconds": r.get("time_seconds", 0),
        "rework_items": len(v.get("fails", [])) + len(r.get("uncertainties", [])),
        "rewrite_rounds": r.get("rewrite_rounds", 0),
        "verify_fails": len(v.get("fails", [])),
        "edits_declared": len(r.get("edits", [])),
    }


def cmd_gain(a):
    if "--baseline" in a:  # 计算模式
        b, s = run_metrics(a["--baseline"]), run_metrics(a["--skill"])
        block = {"same_input": True, "same_permission": True, "same_budget": True,
                 "baseline": b, "skill": s,
                 "delta(baseline-skill, 正=增益)": {k: b[k] - s[k] for k in GAIN_KEYS}}
        if a.get("--out"):
            json.dump(block, open(a["--out"], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        out(block)
    g = json.load(open(a["_"][0], encoding="utf-8")).get("gain")  # 校验模式
    errs = []
    if not isinstance(g, dict):
        out({"ok": False, "errors": ["缺 gain 对照块"]}, 1)
    for k in ("same_input", "same_permission", "same_budget"):
        if g.get(k) is not True:
            errs.append("gain.%s 必须为 true（对照不公平的 gain 不提交）" % k)
    for side in ("baseline", "skill"):
        side_d = g.get(side)
        if not isinstance(side_d, dict) or any(not isinstance(side_d.get(k), (int, float))
                                               for k in GAIN_KEYS):
            errs.append("gain.%s 指标不齐（需数值：%s）" % (side, "/".join(GAIN_KEYS)))
    if not isinstance(g.get("delta(baseline-skill, 正=增益)"), dict):
        errs.append("gain 缺 delta 块")
    out({"ok": not errs, "errors": errs}, 0 if not errs else 1)


# ---------------------------------------------------------------- main

def main():
    argv = sys.argv[1:]
    if not argv:
        print(__doc__)
        sys.exit(2)
    cmd, rest = argv[0], argv[1:]
    a, i = {"_": []}, 0
    while i < len(rest):
        if rest[i].startswith("--"):
            a[rest[i]] = rest[i + 1]
            i += 2
        else:
            a["_"].append(rest[i])
            i += 1
    fn = {"extract": cmd_extract, "scan": cmd_scan, "locate": cmd_locate,
          "verify": cmd_verify, "report": cmd_report, "schema": cmd_schema,
          "gain": cmd_gain}.get(cmd)
    if fn is None:
        print("未知子命令：%s" % cmd)
        print(__doc__)
        sys.exit(2)
    fn(a)


if __name__ == "__main__":
    main()
