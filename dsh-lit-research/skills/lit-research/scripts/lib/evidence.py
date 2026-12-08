#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""evidence.py — lit-research 证据链内核：R2 逐字引文回查 / 证据矩阵审计 / R5 复跑链校验。

 Handler 签名固定 (env, ns)，由 litkit.py 调度；所有失败走信封，绝不抛裸异常。

   quote   --source SRC --claims CLAIMS.json
             每条 quote 在对应 source_file 里逐字回查（空白归一化后子串匹配），
             定位 L<n>；找不到 → GHOST_QUOTE；来源文件不存在 → GHOST_SOURCE。
   matrix  --plan PLAN.json --evidence EVIDENCE.json [--source DIR] [--out OUT]
             ①证据逐字校验 ②结论↔证据↔子问题回链（无直接证据 → EVIDENCE_INSUFFICIENT）
             ③子问题覆盖（未覆盖 → SUBQUESTION_UNCOVERED + 检索缺口说明）
             ④冲突双向披露（漏一边 → CONFLICT_UNDISCLOSED）⑤研究空白挂检索缺口。
             输出 matrix.md + matrix.json。
   replay  --trace TRACE.jsonl [--out OUT]
             工具调用链可复跑校验：uses 引用前置且编号更小、args 非空可序列化、
             返回计数非负、重试留痕。不可复放 → status=violation（不是崩溃）。

 逻辑复用自已验证提交 competition-p5/dec-research-q1/submission/scripts/evidence_tool.py
 （quote_errors / matrix_check / cmd_replay），按 figkit 信封契约重构。

 铁律：纯标准库（json/re/os/hashlib）；单文件 16MiB 上限；幽灵文献/幽灵引文必拦。
"""
import json
import os
import re

try:  # 包内引用（litkit 引擎）
    from .envelope import (FigkitError, add_violation, mark_unchecked,
                           fail_command, read_json, bind_artifact, sha256_file)
except ImportError:  # 允许脱离包上下文单独自测
    from envelope import (FigkitError, add_violation, mark_unchecked,
                          fail_command, read_json, bind_artifact, sha256_file)

__all__ = ["cmd_quote", "cmd_matrix", "cmd_replay"]

MODULE_VERSION = "1.0.0"
MAX_BYTES = 16 * 1024 * 1024  # 单文件 16MiB 上限

_WS_RUN = re.compile(r"\s+")


# ================================================================ 基础工具

def _read_text(path):
    """读 UTF-8 文本，16MiB 上限；任何失败都是 FigkitError，绝不裸异常。"""
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot stat %s: %s" % (path, exc), {"path": path})
    if size > MAX_BYTES:
        fail_command("INPUT_TOO_LARGE",
                     "%s is %d bytes (> 16MiB cap)" % (path, size),
                     {"path": path, "bytes": size})
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (path, exc), {"path": path})
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        fail_command("ENCODING_UNKNOWN", "%s is not valid UTF-8" % path, {"path": path})


def _norm(s):
    """空白归一化：任意空白串折叠为单个空格，两端去空白。"""
    return _WS_RUN.sub(" ", s or "").strip()


def _quote_pattern(quote):
    """把 quote 编译成正则：非空白字符逐字（re.escape），空白串匹配任意空白串。

    等价于「normalize 空白后子串匹配」，但能同时给出在原串中的偏移，
    从而算出行号。绝不做模糊匹配。
    """
    parts = _WS_RUN.split(quote.strip())
    return re.compile(r"\s+".join(re.escape(p) for p in parts if p != ""))


def _find_quote(lines, quote, multi_line=False):
    """在 lines 中逐字定位 quote。返回行号（1 起始）或 None。

    默认必须在单行内逐字命中；multi_line=True 才允许跨行（返回起始行）。
    """
    pat = _quote_pattern(quote)
    for idx, line in enumerate(lines):
        if pat.search(line):
            return idx + 1
    if multi_line:
        text = "\n".join(lines)
        m = pat.search(text)
        if m:
            return text.count("\n", 0, m.start()) + 1
    return None


def _resolve_source(source_arg, source_file, base_dir=None):
    """解析证据来源文件路径。返回真实路径或 None（→ GHOST_SOURCE）。

    --source 为目录时把 source_file 拼到目录下，且拒绝越出该目录（防路径逃逸）；
    --source 为单文件时仅当 source_file 为空 / 同名 / 同路径才接受。
    """
    sf = (source_file or "").strip()
    if source_arg:
        if os.path.isdir(source_arg):
            root = os.path.realpath(source_arg)
            cand = os.path.realpath(os.path.join(root, sf))
            if not (cand == root or cand.startswith(root + os.sep)):
                return None
            return cand if os.path.isfile(cand) else None
        if os.path.isfile(source_arg):
            if (not sf or os.path.basename(source_arg) == sf
                    or os.path.abspath(source_arg) == os.path.abspath(sf)):
                return os.path.abspath(source_arg)
            return None
        return None
    # 未给 --source：按 source_file 本身 / 相对输入 JSON 所在目录解析
    cands = [sf] if sf else []
    if base_dir and sf:
        cands.append(os.path.join(base_dir, sf))
    for c in cands:
        if os.path.isfile(c):
            return os.path.abspath(c)
    return None


def _first_positional(ns):
    paths = list(getattr(ns, "paths", None) or [])
    return paths[0] if paths else None


def _require(value, code, message, detail=None):
    if value is None or (isinstance(value, str) and not value.strip()):
        fail_command(code, message, detail or {})
    return value


# ================================================================ quote

def _check_claim(env, claim, source_arg, base_dir=None):
    """校验单条引文声明。返回结果 dict {id, found, line, sha256_of_source, ...}。"""
    cid = str(claim.get("id", "?"))
    quote = claim.get("quote")
    src_name = claim.get("source_file")
    res = {"id": cid, "source_file": src_name, "found": False,
           "line": None, "sha256_of_source": None}
    if not isinstance(quote, str) or not quote.strip():
        add_violation(env, "CLAIM_INVALID", target=cid,
                      expected="non-empty quote string", actual=quote)
        return res
    path = _resolve_source(source_arg, src_name, base_dir)
    if path is None:
        add_violation(env, "GHOST_SOURCE", target=cid,
                      expected="existing source file", actual=src_name,
                      reason="引文指向的来源文件不存在，疑似幽灵文献，必须人工核实")
        env["next_actions"].append(
            "人工核实引文 %s 的来源文件 %r：确认路径拼写，若文献不存在则从综述中删除该条。" % (cid, src_name))
        return res
    res["sha256_of_source"] = sha256_file(path)
    lines = _read_text(path).splitlines()
    line_no = _find_quote(lines, quote, multi_line=bool(claim.get("multi_line")))
    if line_no is None:
        add_violation(env, "GHOST_QUOTE", target=cid, locator=path,
                      expected="verbatim quote in source", actual=quote[:80],
                      reason="引文未逐字落在来源文件任一行内，禁止改写、拼接或编造")
        env["next_actions"].append(
            "打开 %s 逐字核对引文 %s；若原文无此句，替换为真实句子或删除该引文。" % (path, cid))
        return res
    res["found"] = True
    res["line"] = "L%d" % line_no
    res["path"] = path
    return res


def cmd_quote(env, ns):
    """逐字引文回查：每条 quote 必须在对应 source_file 单行内逐字命中。"""
    claims_path = getattr(ns, "claims", None) or _first_positional(ns)
    _require(claims_path, "USAGE_ERROR", "quote requires --claims CLAIMS.json")
    source_arg = getattr(ns, "source", None)
    obj = read_json(claims_path)
    if isinstance(obj, dict):
        claims = obj.get("claims") or obj.get("quotes") or []
    elif isinstance(obj, list):
        claims = obj
    else:
        fail_command("JSON_INVALID", "claims JSON must be a list or object",
                     {"path": claims_path})
    base_dir = os.path.dirname(os.path.abspath(claims_path))
    results = []
    for c in claims:
        if not isinstance(c, dict):
            mark_unchecked(env, repr(c)[:60], "claim entry is not an object")
            continue
        results.append(_check_claim(env, c, source_arg, base_dir))
    env["metrics"]["checked"] = len(results)
    env["metrics"]["found"] = sum(1 for r in results if r["found"])
    env["metrics"]["quotes"] = results
    if not env["violations"]:
        env["summary"] = "%d/%d quotes verified verbatim" % (
            env["metrics"]["found"], env["metrics"]["checked"])
    else:
        env["summary"] = "%d/%d quotes verified, %d ghost(s) blocked" % (
            env["metrics"]["found"], env["metrics"]["checked"], len(env["violations"]))


# ================================================================ matrix

def _plan_subquestions(plan):
    """从 plan JSON 提取子问题 id 列表。接受 list 或 {subquestions:[...]}。"""
    if isinstance(plan, dict):
        subs = (plan.get("subquestions") or plan.get("sub_questions")
                or (plan.get("decomposition") or {}).get("subquestions") or [])
    elif isinstance(plan, list):
        subs = plan
    else:
        subs = []
    ids = []
    for s in subs:
        if isinstance(s, str):
            ids.append(s)
        elif isinstance(s, dict):
            sid = (s.get("id") or s.get("subquestion_id") or s.get("sq")
                   or s.get("qid") or s.get("step_id"))
            if sid is not None:
                ids.append(str(sid))
    return ids


def _evidence_entries(obj):
    """返回 (entries, declared_conflicts)。接受 list 或 {evidence:[...], conflicts:[...]}。"""
    if isinstance(obj, list):
        return obj, []
    if isinstance(obj, dict):
        return (obj.get("evidence") or obj.get("entries") or [],
                obj.get("conflicts") or [])
    return [], []


def _matrix_out_paths(ns):
    """解析 matrix.md / matrix.json 输出路径。--out 可为目录或 .md/.json 文件。"""
    out = getattr(ns, "out", None) or getattr(ns, "outdir", None)
    if not out:
        out = os.getcwd()
    if out.endswith(".md"):
        return out, out[:-3] + ".json"
    if out.endswith(".json"):
        return out[:-5] + ".md", out
    try:
        os.makedirs(out, exist_ok=True)
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot create %s: %s" % (out, exc),
                     {"path": out})
    return os.path.join(out, "matrix.md"), os.path.join(out, "matrix.json")


def _stance(entry):
    """supports:true→for / false→against / 其他→neutral。"""
    v = entry.get("supports")
    if v is True:
        return "for"
    if v is False:
        return "against"
    return "neutral"


def cmd_matrix(env, ns):
    """证据矩阵：逐字校验 + 结论↔证据↔子问题回链 + 冲突双向披露 + 空白挂缺口。"""
    plan_path = getattr(ns, "plan", None)
    ev_path = getattr(ns, "evidence", None)
    paths = list(getattr(ns, "paths", None) or [])
    if not plan_path and paths:
        plan_path = paths.pop(0)
    if not ev_path and paths:
        ev_path = paths.pop(0)
    _require(plan_path, "USAGE_ERROR", "matrix requires --plan PLAN.json")
    _require(ev_path, "USAGE_ERROR", "matrix requires --evidence EVIDENCE.json")
    source_arg = getattr(ns, "source", None)
    base_dir = os.path.dirname(os.path.abspath(ev_path))

    subq_ids = _plan_subquestions(read_json(plan_path))
    if not subq_ids:
        fail_command("PLAN_EMPTY", "plan JSON contains no subquestions",
                     {"path": plan_path})
    entries, declared_conflicts = _evidence_entries(read_json(ev_path))

    # ① 每条证据先过 quote 逐字校验
    rows = []
    for e in entries:
        if not isinstance(e, dict):
            mark_unchecked(env, repr(e)[:60], "evidence entry is not an object")
            continue
        cid = str(e.get("id", "?"))
        quote_ok = False
        line_no = None
        if not isinstance(e.get("quote"), str) or not e["quote"].strip():
            add_violation(env, "CLAIM_INVALID", target=cid,
                          expected="non-empty quote string", actual=e.get("quote"))
        else:
            path = _resolve_source(source_arg, e.get("source_file"), base_dir)
            if path is None:
                add_violation(env, "GHOST_SOURCE", target=cid,
                              expected="existing source file",
                              actual=e.get("source_file"))
            else:
                lines = _read_text(path).splitlines()
                line_no = _find_quote(lines, e["quote"],
                                      multi_line=bool(e.get("multi_line")))
                if line_no is None:
                    add_violation(env, "GHOST_QUOTE", target=cid, locator=path,
                                  expected="verbatim quote in source",
                                  actual=e["quote"][:80])
                else:
                    quote_ok = True
        sq = e.get("subquestion_id")
        if sq is not None and str(sq) not in subq_ids:
            add_violation(env, "SUBQUESTION_ID_UNKNOWN", target=cid,
                          expected="one of %s" % subq_ids, actual=sq)
        rows.append({
            "id": cid, "subquestion_id": None if sq is None else str(sq),
            "stance": _stance(e), "claim": e.get("claim") or "",
            "quote": e.get("quote") or "", "source_file": e.get("source_file"),
            "line": ("L%d" % line_no) if line_no else None,
            "quote_verified": quote_ok,
        })

    # ② 结论↔证据回链：每个 claim 至少 1 条逐字核验通过的直接证据
    # （反对证据不算支持该结论句；中立证据逐字核验通过可佐证事实陈述）
    by_claim = {}
    for r in rows:
        by_claim.setdefault(r["claim"], []).append(r)
    for claim, group in by_claim.items():
        direct = [r for r in group if r["quote_verified"] and r["stance"] != "against"]
        if not direct:
            add_violation(env, "EVIDENCE_INSUFFICIENT", target=(claim or "?")[:80],
                          expected=">=1 verbatim direct evidence",
                          actual=len(direct),
                          reason="结论句找不到逐字支持它的文献原句")
            env["next_actions"].append(
                "为结论 %r 补充检索并摘录逐字原文；找不到证据时把结论降级为「未决」。" % claim[:60])

    # ③ 子问题覆盖 + ⑤ 研究空白挂检索缺口说明
    covered = {r["subquestion_id"] for r in rows if r["subquestion_id"]}
    gaps = []
    for sq in subq_ids:
        if sq not in covered:
            add_violation(env, "SUBQUESTION_UNCOVERED", target=sq,
                          expected=">=1 evidence entry", actual=0)
            # 子问题零证据 ⇒ 其结论必然无直接证据，两个闸门同时报
            add_violation(env, "EVIDENCE_INSUFFICIENT", target=sq,
                          expected=">=1 verbatim direct evidence", actual=0,
                          reason="子问题无任何证据，其结论句找不到逐字支持")
            gaps.append({
                "subquestion_id": sq,
                "note": "检索缺口：现有检索未返回可引用证据，需换关键词/数据库补检，"
                        "补检前该子问题结论只能标记为研究空白，不得凭常识填充。",
            })
            env["next_actions"].append(
                "针对子问题 %s 追加检索（换同义词/扩大年份/换库），仍无结果则在综述中显式声明研究空白。" % sq)

    # ④ 冲突双向披露：同一子问题下支持与反对并存时必须两边都列出
    by_sq = {}
    for r in rows:
        by_sq.setdefault(r["subquestion_id"], []).append(r)
    conflicts = []
    for sq, group in sorted(by_sq.items(), key=lambda kv: str(kv[0])):
        fors = [r for r in group if r["stance"] == "for" and r["quote_verified"]]
        againsts = [r for r in group if r["stance"] == "against" and r["quote_verified"]]
        if not (fors and againsts):
            continue
        declared = None
        for dc in declared_conflicts:
            if isinstance(dc, dict) and str(dc.get("subquestion_id")) == str(sq):
                declared = dc
                break
        d_for = set(declared.get("for") or []) if declared else set()
        d_against = set(declared.get("against") or []) if declared else set()
        missing_side = []
        if not (d_for & {r["id"] for r in fors}):
            missing_side.append("for")
        if not (d_against & {r["id"] for r in againsts}):
            missing_side.append("against")
        entry = {"subquestion_id": sq,
                 "for": [{"id": r["id"], "quote": r["quote"],
                          "source_file": r["source_file"], "line": r["line"]} for r in fors],
                 "against": [{"id": r["id"], "quote": r["quote"],
                              "source_file": r["source_file"], "line": r["line"]} for r in againsts]}
        conflicts.append(entry)
        if missing_side:
            add_violation(env, "CONFLICT_UNDISCLOSED", target=str(sq),
                          expected="both sides listed in conflicts", actual=missing_side,
                          reason="相互冲突的研究结论必须双向并列披露，不得只取一方")
            env["next_actions"].append(
                "在综述冲突小节同时列出子问题 %s 的支持与反对证据（%s），如实并列呈现。" % (sq, missing_side))
    # 声明了冲突但某一侧证据在矩阵中整体缺失 → 同样算漏披露
    for dc in declared_conflicts:
        if not isinstance(dc, dict):
            continue
        sq = str(dc.get("subquestion_id"))
        ids = {r["id"] for r in rows}
        for side in ("for", "against"):
            refed = set(dc.get(side) or [])
            if refed and not (refed & ids):
                add_violation(env, "CONFLICT_UNDISCLOSED", target=sq,
                              expected="declared %s-side evidence present" % side,
                              actual=sorted(refed),
                              reason="冲突声明中该侧证据全部缺失，双向披露不完整")
                env["next_actions"].append(
                    "找回子问题 %s 冲突 %s 侧证据 %s 的原文，或撤回该侧冲突声明。" % (sq, side, sorted(refed)))

    # 输出 matrix.md + matrix.json
    md_path, json_path = _matrix_out_paths(ns)
    matrix = {
        "version": MODULE_VERSION,
        "subquestions": subq_ids,
        "evidence": rows,
        "conflicts": conflicts,
        "gaps": gaps,
        "stats": {
            "evidence": len(rows),
            "quotes_verified": sum(1 for r in rows if r["quote_verified"]),
            "subquestions": len(subq_ids),
            "covered": len(covered & set(subq_ids)),
            "conflicts": len(conflicts),
        },
    }
    md = ["# Evidence Matrix", ""]
    md.append("| id | subquestion | stance | claim | quote | source |")
    md.append("|----|-------------|--------|-------|-------|--------|")
    for r in rows:
        loc = "%s:%s" % (r["source_file"], r["line"] or "?")
        md.append("| %s | %s | %s | %s | %s | %s |" % (
            r["id"], r["subquestion_id"] or "-", r["stance"],
            str(r["claim"]).replace("|", "\\|")[:60],
            str(r["quote"]).replace("|", "\\|")[:60], loc))
    md.append("")
    md.append("## Conflicts (both sides disclosed)")
    if conflicts:
        for cf in conflicts:
            md.append("### %s" % cf["subquestion_id"])
            for side in ("for", "against"):
                for it in cf[side]:
                    md.append("- **%s** [%s] %s:%s — %s" % (
                        side, it["id"], it["source_file"], it["line"] or "?", it["quote"]))
    else:
        md.append("- none")
    md.append("")
    md.append("## Research gaps")
    if gaps:
        for g in gaps:
            md.append("- %s：%s" % (g["subquestion_id"], g["note"]))
    else:
        md.append("- none")
    md.append("")
    try:
        with open(md_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(md))
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump(matrix, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write matrix output: %s" % exc,
                     {"path": md_path})
    bind_artifact(env, md_path)
    bind_artifact(env, json_path)
    env["metrics"].update(matrix["stats"])
    env["metrics"]["matrix_md"] = md_path
    env["metrics"]["matrix_json"] = json_path
    env["summary"] = ("matrix: %d evidence, %d/%d subquestions covered, %d conflict(s), "
                      "%d gap(s), %d violation(s)" % (
                          len(rows), matrix["stats"]["covered"], len(subq_ids),
                          len(conflicts), len(gaps), len(env["violations"])))


# ================================================================ replay

def _step_no(step, fallback):
    """提取步骤序号用于前序比较。int 直接用；字符串取首段数字；否则用行序兜底。"""
    if isinstance(step, bool):
        return fallback
    if isinstance(step, int):
        return step
    m = re.search(r"\d+", str(step))
    return int(m.group(0)) if m else fallback


def cmd_replay(env, ns):
    """复跑链校验：uses 只许指向前置且已存在的 step，args 非空，计数非负，重试留痕。"""
    trace_path = getattr(ns, "trace", None) or _first_positional(ns)
    _require(trace_path, "USAGE_ERROR", "replay requires --trace TRACE.jsonl")
    if not os.path.exists(trace_path):
        fail_command("INPUT_NOT_FOUND", "%s does not exist" % trace_path,
                     {"path": trace_path})
    text = _read_text(trace_path)
    steps = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except ValueError as exc:
            fail_command("JSON_INVALID",
                         "%s line %d is not valid JSON: %s" % (trace_path, lineno, exc),
                         {"path": trace_path, "line": lineno})
        if not isinstance(obj, dict):
            fail_command("JSON_INVALID",
                         "%s line %d must be a JSON object" % (trace_path, lineno),
                         {"path": trace_path, "line": lineno})
        steps.append(obj)

    seen = {}
    edges = 0
    for idx, t in enumerate(steps):
        sid = t.get("step", t.get("step_id"))
        if sid is None:
            add_violation(env, "TRACE_STEP_MISSING", target="line %d" % (idx + 1),
                          expected="step identifier", actual=None)
            continue
        sid = str(sid)
        no = _step_no(t.get("step", t.get("step_id")), idx + 1)
        if sid in seen:
            add_violation(env, "TRACE_STEP_DUPLICATE", target=sid,
                          expected="unique step id", actual="duplicate")
        # ① uses 引用必须存在且编号更小（无环、无未来引用）
        for u in t.get("uses") or []:
            edges += 1
            uid = str(u)
            if uid not in seen:
                if any(str(x.get("step", x.get("step_id"))) == uid for x in steps):
                    add_violation(env, "FUTURE_REFERENCE", target=sid,
                                  expected="uses < current step", actual=uid,
                                  reason="引用了未来步骤的产物，无法按记录顺序复跑")
                else:
                    add_violation(env, "TRACE_STEP_MISSING", target=sid,
                                  expected="existing prior step", actual=uid,
                                  reason="引用的前置步骤在 trace 中不存在")
                env["next_actions"].append(
                    "人工核对步骤 %s 的 uses=%s：补齐缺失步骤记录或改为真实的产物来源步骤。" % (sid, uid))
                continue
            if seen[uid] >= no:
                add_violation(env, "FUTURE_REFERENCE", target=sid,
                              expected="uses step number < %d" % no,
                              actual=seen[uid],
                              reason="引用编号不小于当前步骤，存在环或未来引用")
        # ② args 非空且可 JSON 序列化
        args = t.get("args")
        if not isinstance(args, dict) or not args:
            add_violation(env, "ARGS_EMPTY", target=sid,
                          expected="non-empty args object", actual=args)
        else:
            try:
                json.dumps(args)
            except (TypeError, ValueError):
                add_violation(env, "ARGS_EMPTY", target=sid,
                              expected="JSON-serializable args",
                              actual=repr(args)[:60])
        # ③ 返回计数非负
        rc = t.get("returned_count")
        if rc is None:
            mark_unchecked(env, sid, "returned_count 未记录，无法核对检索回量")
        elif isinstance(rc, bool) or not isinstance(rc, int) or rc < 0:
            add_violation(env, "RETURNS_NEGATIVE", target=sid,
                          expected="returned_count >= 0", actual=rc)
        # ④ 重试次数留痕
        rt = t.get("retries")
        if rt is None:
            mark_unchecked(env, sid, "retries 未记录，限流/失败时无法复现调用代价")
        elif isinstance(rt, bool) or not isinstance(rt, int) or rt < 0:
            add_violation(env, "RETRIES_INVALID", target=sid,
                          expected="retries >= 0 integer", actual=rt)
        seen[sid] = no

    replayable = not env["violations"]
    report = {"steps": len(steps), "edges": edges, "replayable": replayable}
    env["metrics"]["replay_report"] = report
    out = getattr(ns, "out", None) or getattr(ns, "outdir", None)
    if out:
        rpath = out if out.endswith(".json") else os.path.join(out, "replay_report.json")
        try:
            os.makedirs(os.path.dirname(os.path.abspath(rpath)), exist_ok=True)
            with open(rpath, "w", encoding="utf-8") as fh:
                json.dump(report, fh, ensure_ascii=False, indent=2)
            bind_artifact(env, rpath)
        except OSError as exc:
            fail_command("OUTPUT_UNWRITABLE",
                         "cannot write replay report: %s" % exc, {"path": rpath})
    if replayable:
        env["summary"] = "trace replayable: %d steps, %d edges" % (len(steps), edges)
        env["next_actions"].append(
            "复跑链完整；如需真正复跑，按 trace 步骤序依次重放 uses 依赖即可。")
    else:
        env["summary"] = "trace NOT replayable: %d steps, %d edges, %d violation(s)" % (
            len(steps), edges, len(env["violations"]))
        env["next_actions"].append(
            "trace 不可复放：人工按上述违例逐条修复调用记录；修复前不要声称结果可复现。")
