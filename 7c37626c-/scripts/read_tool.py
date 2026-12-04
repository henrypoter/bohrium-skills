#!/usr/bin/env python3
"""文献阅读工具：证据逐字核验(回链原文) + 支持度分档统计 + 交付校验。纯标准库。

  support_check <answers.json> [--text source.txt]  每条答案的支持度 + 证据引文是否在原文
  schema <result.json>                              交付契约校验
  symbol_check <result.json>                        变量表 origin 纪律机检(讲得清)
  deriv_check <result.json>                         推导步骤机检:operation/assumptions/depends_on 闭环(推得顺)
  gain_check <result.json>                          使用增益对照机检:同输入同权限 baseline vs skill 数值指标
"""
import json, re, sys, unicodedata

SUPPORT = {"full", "partial", "none", "unknown"}
ORIGIN = {"explicit_in_text", "inferred_from_context", "unknown"}

def _norm(s):
    s = unicodedata.normalize("NFKC", str(s or ""))
    return re.sub(r"\s+", "", s)

def cmd_support_check(path, text_path=None):
    d = json.load(open(path, encoding="utf-8"))
    answers = d.get("answers", d if isinstance(d, list) else [])
    text = None
    if text_path:
        try:
            text = _norm(open(text_path, encoding="utf-8", errors="replace").read())
        except Exception as e:
            print(json.dumps({"ok": False, "error": "原文读取失败: %s" % e}, ensure_ascii=False)); return 1
    errs, not_found, no_support = [], [], []
    dist = {s: 0 for s in SUPPORT}
    for i, a in enumerate(answers):
        sup = a.get("support")
        if sup not in SUPPORT:
            no_support.append(a.get("id") or "answer[%d]" % i)
        else:
            dist[sup] += 1
        ev = a.get("evidence", [])
        if sup in ("full", "partial") and not ev:
            errs.append("answers[%d] 支持度为 %s 但无证据" % (i, sup))
        for j, e in enumerate(ev):
            if not e.get("location"):
                errs.append("answers[%d].evidence[%d] 缺 location" % (i, j))
            if text is not None:
                q = _norm(e.get("quote"))
                if not q:
                    errs.append("answers[%d].evidence[%d] quote 为空" % (i, j))
                elif q not in text:
                    not_found.append({"answer": a.get("id"), "quote": str(e.get("quote"))[:50]})
    out = {"ok": not errs and not not_found and not no_support, "n_answers": len(answers),
           "support_distribution": dist, "quote_not_in_source": not_found,
           "missing_support_level": no_support, "errors": errs}
    if text is None:
        out["note"] = "未提供 --text，跳过逐字核验"
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1

def cmd_schema(path):
    d = json.load(open(path, encoding="utf-8"))
    errs = []
    for k in ("case_id", "status", "material_version", "answers", "gain",
              "unchecked", "sources", "uncertainty", "change_log"):
        if k not in d:
            errs.append("缺顶层字段 %s" % k)
    if d.get("status") not in {"pass", "issues", "partial", "failed"}:
        errs.append("status 非法")
    if not d.get("material_version"):
        errs.append("material_version 为空(材料版本须记录才能复核)")
    for i, a in enumerate(d.get("answers", [])):
        if not a.get("question") or not a.get("answer"):
            errs.append("answers[%d] 缺 question/answer" % i)
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False)); return 1
    print(json.dumps({"ok": True, "answers": len(d.get("answers", []))}, ensure_ascii=False))
    return 0

def cmd_symbol_check(path):
    """变量表 origin 纪律：explicit 必有出处、inferred 必写依据、unknown 禁止常识补写。"""
    d = json.load(open(path, encoding="utf-8"))
    st = d.get("symbol_table", [])
    errs = []
    for i, s in enumerate(st):
        o = s.get("origin")
        name = s.get("latex") or s.get("symbol") or "symbol_table[%d]" % i
        if o not in ORIGIN:
            errs.append("%s origin 非法: %r (须为 explicit_in_text/inferred_from_context/unknown)"
                        % (name, o))
        if o == "explicit_in_text" and not s.get("sources"):
            errs.append("%s origin=explicit_in_text 但 sources 为空(定义须指回原文位置)" % name)
        if o == "inferred_from_context" and not s.get("basis"):
            errs.append("%s origin=inferred_from_context 但缺 basis(推断依据)" % name)
        if o == "unknown" and (s.get("meaning") or s.get("unit")):
            errs.append("%s origin=unknown 却写了 meaning/unit(禁止按常识补写)" % name)
    print(json.dumps({"ok": not errs, "n_symbols": len(st), "errors": errs},
                     ensure_ascii=False))
    return 0 if not errs else 1

def cmd_deriv_check(path):
    """推导步骤：每步 operation/assumptions 齐全；depends_on 引用必须落在已声明公式或前序步骤；
    evidence 为空时必须有 step 级 evidence_note 或 limitations 说明(不编造推导)。"""
    d = json.load(open(path, encoding="utf-8"))
    steps = d.get("derivation_steps", [])
    fids = {f.get("id") for f in d.get("formulas", []) if f.get("id")}
    lim = _norm(json.dumps(d.get("limitations", []), ensure_ascii=False))
    lim_ok = ("evidence" in lim) or ("推导" in lim)
    errs = []
    for i, s in enumerate(steps):
        sid = s.get("id") or "derivation_steps[%d]" % i
        if not s.get("operation"):
            errs.append("%s 缺 operation(本步做了什么)" % sid)
        if "assumptions" not in s:
            errs.append("%s 缺 assumptions 字段(假设/近似/边界,可空列表)" % sid)
        for dep in s.get("depends_on", []) or []:
            ok = (dep in fids
                  or (isinstance(dep, str) and dep.startswith("step-")
                      and dep[5:].isdigit() and int(dep[5:]) < i)
                  or (isinstance(dep, int) and 0 <= dep < i))
            if not ok:
                errs.append("%s depends_on 悬空引用: %r(须为已声明公式id或前序步骤)" % (sid, dep))
        if not s.get("evidence") and not s.get("evidence_note") and not lim_ok:
            errs.append("%s evidence 为空且未在 evidence_note/limitations 说明(材料未给推导不得编造)"
                        % sid)
    print(json.dumps({"ok": not errs, "n_steps": len(steps), "errors": errs},
                     ensure_ascii=False))
    return 0 if not errs else 1

def cmd_gain_check(path):
    """使用增益对照：同输入同权限下 baseline(不加载Skill) 与 skill 各跑一次，
    必须有同名数值指标可对照 + 计算命令/方法，差异可指到具体条目。"""
    d = json.load(open(path, encoding="utf-8"))
    g = d.get("gain")
    errs = []
    if not isinstance(g, dict) or not g:
        errs.append("gain 缺失或为空(须含同输入同权限对照)")
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False)); return 1
    bm, sm = {}, {}
    for side in ("baseline", "skill"):
        blk = g.get(side)
        if not isinstance(blk, dict) or not isinstance(blk.get("metrics"), dict) or not blk["metrics"]:
            errs.append("gain.%s.metrics 缺失或为空" % side); continue
        m = bm if side == "baseline" else sm
        m.update(blk["metrics"])
        for k, v in blk["metrics"].items():
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                errs.append("gain.%s.metrics.%s 非数值(%r):指标须可计算" % (side, k, v))
    if bm and sm and not (set(bm) & set(sm)):
        errs.append("baseline 与 skill 无同名指标,无法对照: %s vs %s"
                    % (sorted(bm), sorted(sm)))
    if not g.get("same_input"):
        errs.append("gain 缺 same_input 标识(证明同一案例输入)")
    if not g.get("same_budget"):
        errs.append("gain 缺 same_budget 标识(证明同一请求/时间预算)")
    if not (g.get("method") or g.get("commands")):
        errs.append("gain 缺计算命令/方法(method/commands),对照须可复跑")
    print(json.dumps({"ok": not errs, "baseline_metrics": bm, "skill_metrics": sm,
                      "errors": errs}, ensure_ascii=False))
    return 0 if not errs else 1

if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__); sys.exit(2)
    if a[0] == "support_check":
        tp = a[a.index("--text") + 1] if "--text" in a else None
        sys.exit(cmd_support_check(a[1], tp))
    if a[0] == "schema":
        sys.exit(cmd_schema(a[1]))
    if a[0] == "symbol_check":
        sys.exit(cmd_symbol_check(a[1]))
    if a[0] == "deriv_check":
        sys.exit(cmd_deriv_check(a[1]))
    if a[0] == "gain_check":
        sys.exit(cmd_gain_check(a[1]))
    print(__doc__); sys.exit(2)
