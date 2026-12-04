#!/usr/bin/env python3
"""evidence_tool.py — 证据逐字回原文 + 定位锚点 + 数字真算不编造。仅标准库。
  verify <edit_plan.json|evidence_map.json> --text <paper.txt> [--out report.json]
    1) 逐字引文回原文: 每条 evidence.quote 折叠空白后必须是 paper.txt 的连续子串;
    2) 定位到句/字段: locator 必须含锚点(§/Sec/Fig/Table/图N/表N/式/Eq/p.N/第X章节段页/附录),
       quote 过短(<6字)给 warn(不足以定位到句);
    3) 真算不编造: 页面文案(op 的 title/bullets/notes/cells/replace 与页级 claim)中每个数字
       token 必须在原文出现; 不在的只能由同 op 的 derived 声明解释:
       derived=[{"value":"2.4","expr":"23.7-21.3"}] —— expr 只允许数字与 +-*/(),
       每个数字字面量本身须在原文出现, 且计算值必须等于声称值(相对误差 1e-6)。
       图表引用编号(Fig.2/Table 1/p.5/第3页)不计入数字检查。
  退出码 0 通过(可有 warn), 1 有 fail, 2 用法错误。"""
import ast
import json
import re
import sys

ANCHOR = re.compile(
    r"(§|Sec\.?|Fig\.?|Figure|Table|图\s*\d|表\s*\d|式\s*\(|Eq\.?|p\.\s*\d|"
    r"第\s*\S{1,6}[章节段页]|页|附录|Appendix)", re.I)
NUM = re.compile(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+|×10\^?-?\d+)?")  # 支持科学计数法 1e17 / 1×10^17
REFNUM = re.compile(   # 引用编号先掩掉, 不算页面数字主张
    r"(Fig\.?|Figure|Table|§|Sec\.?|Eq\.?|p\.|第|页|slide|Slide)\s*\d+(?:\.\d+)?")
MIN_QUOTE = 6


def _load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _dump(o, p):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, ensure_ascii=False, indent=1)


def _flat(s):
    return re.sub(r"\s+", "", str(s))


def _evidence_items(doc):
    """[(where, evidence_dict)] — 兼容 edit_plan(ops[].evidence) 与 evidence_map(pages[].evidence)。"""
    items = []
    if isinstance(doc, dict):
        for o in doc.get("ops", []) or []:
            for e in o.get("evidence", []) or []:
                items.append(("op %s" % o.get("op_id"), e))
        for p in doc.get("pages", []) or []:
            for e in p.get("evidence", []) or []:
                items.append(("page %s" % p.get("n", p.get("page", "?")), e))
        for e in doc.get("evidence", []) or []:
            items.append(("evidence", e))
    return items


def _texts(doc):
    """[(where, text)] — 数字反编造扫描的页面文案字段。"""
    out = []
    if isinstance(doc, dict):
        for o in doc.get("ops", []) or []:
            w = "op %s" % o.get("op_id")
            for k in ("title", "text"):
                if isinstance(o.get(k), str):
                    out.append((w, o[k]))
            for b in o.get("bullets", []) or []:
                out.append((w, b[0] if isinstance(b, list) else b))
            if isinstance(o.get("notes"), str):
                out.append((w, o["notes"]))
            for c in o.get("cells", []) or []:
                out.append((w, str(c.get("text", ""))))
            if isinstance(o.get("replace"), str):
                out.append((w, o["replace"]))
        for p in doc.get("pages", []) or []:
            w = "page %s" % p.get("n", p.get("page", "?"))
            for k in ("claim", "title"):
                if isinstance(p.get(k), str):
                    out.append((w, p[k]))
    return out


_ALLOWED = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Add, ast.Sub, ast.Mult,
            ast.Div, ast.USub, ast.UAdd, ast.Constant, ast.Load)


def _eval_expr(expr):
    """只允许数字与 +-*/(); 返回 (value, [字面量字符串])。任何其它构造抛 ValueError。"""
    tree = ast.parse(str(expr), mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise ValueError("expr 含非法构造: %s" % type(node).__name__)
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
            raise ValueError("expr 只允许数字字面量")
    val = eval(compile(tree, "<expr>", "eval"), {"__builtins__": {}}, {})  # noqa: S307
    return val, NUM.findall(str(expr))


def verify(doc_path, text_path, out_path=None):
    doc = _load(doc_path)
    src_flat = _flat(open(text_path, encoding="utf-8").read())
    fails, warns = [], []
    nq = nn = nd = 0

    for where, e in _evidence_items(doc):
        q = str(e.get("quote", "") or "")
        loc = str(e.get("locator", "") or "")
        if not q:
            warns.append("%s: 证据缺逐字引文 quote(只有 ref/locator, 无法逐字回链)" % where)
        else:
            nq += 1
            if _flat(q) not in src_flat:
                fails.append({"type": "quote_not_in_source", "where": where,
                              "quote": q[:60], "fix": "引文必须逐字摘自原文, 不改写不取整"})
            elif len(_flat(q)) < MIN_QUOTE:
                warns.append("%s: quote 仅 %d 字, 不足以定位到句" % (where, len(_flat(q))))
        if not ANCHOR.search(loc):
            fails.append({"type": "locator_imprecise", "where": where, "locator": loc,
                          "fix": "locator 需含 §/Fig/Table/图N/表N/p.N/第X章节段页 等锚点"})

    for o in (doc.get("ops", []) or [] if isinstance(doc, dict) else []):
        w = "op %s" % o.get("op_id")
        for d in o.get("derived", []) or []:
            try:
                val, lits = _eval_expr(d.get("expr", ""))
            except (ValueError, SyntaxError) as ex:
                fails.append({"type": "derived_expr_invalid", "where": w,
                              "expr": str(d.get("expr"))[:60], "error": str(ex)})
                continue
            bad = [x for x in lits if x not in src_flat]
            if bad:
                fails.append({"type": "derived_literal_not_in_source", "where": w,
                              "literals": bad, "fix": "参与计算的数字本身必须来自原文"})
                continue
            try:
                claimed = float(str(d.get("value")))
            except ValueError:
                fails.append({"type": "derived_expr_invalid", "where": w,
                              "error": "value 非数字: %s" % d.get("value")})
                continue
            if abs(val - claimed) > max(1e-9, abs(claimed) * 1e-6):
                fails.append({"type": "derived_mismatch", "where": w,
                              "claimed": claimed, "computed": val,
                              "fix": "声称值必须等于真算结果, 禁止按印象取整"})
            else:
                nd += 1

    derived_by_op = {}
    for o in (doc.get("ops", []) or [] if isinstance(doc, dict) else []):
        vals = set()
        for d in o.get("derived", []) or []:
            try:
                vals.add(float(str(d.get("value"))))
            except (TypeError, ValueError):
                pass
        derived_by_op[str(o.get("op_id"))] = vals

    for where, text in _texts(doc):
        masked = REFNUM.sub(" ", text)
        for tok in NUM.findall(masked):
            nn += 1
            if tok in src_flat:
                continue
            opid = where.split(" ", 1)[-1] if where.startswith("op ") else None
            dv = derived_by_op.get(opid, set())
            try:
                if dv and float(tok) in dv:
                    continue
            except ValueError:
                pass
            fails.append({"type": "number_not_in_source", "where": where, "token": tok,
                          "fix": "数字须逐字来自原文; 派生值须在 op 加 derived:{value,expr} 真算声明"})

    rep = {"ok": not fails, "fails": fails, "warns": warns,
           "checked_quotes": nq, "checked_numbers": nn, "derived_ok": nd,
           "rule": "引文逐字回原文 / locator 含锚点 / 数字逐字或 derived 真算"}
    if out_path:
        _dump(rep, out_path)
    print("verify: quotes=%d numbers=%d derived=%d | %d fails, %d warns"
          % (nq, nn, nd, len(fails), len(warns)))
    for f in fails[:10]:
        print("  FAIL:", f["type"], f.get("where"), f.get("token") or f.get("quote") or "")
    return 1 if fails else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 4 and a[0] == "verify" and "--text" in a:
        i = a.index("--text")
        out = a[a.index("--out") + 1] if "--out" in a else None
        sys.exit(verify(a[1], a[i + 1], out))
    sys.exit(__doc__ or 2)
