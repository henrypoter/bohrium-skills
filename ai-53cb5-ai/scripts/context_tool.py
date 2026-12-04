#!/usr/bin/env python3
"""语境判别机检工具（纯 Python 3 标准库，无第三方依赖）。

面向赛题「科研写作｜语境判别：AI 特征是否构成编辑问题」(ai-53cb5f80)。

子命令（0=通过 1=输入/质量/契约失败 2=用法错误）：
  extract   从 .docx 抽取段落文本与黄色高亮候选锚点（zipfile+ElementTree，不用 python-docx）
  schema    校验 result.json 统一外层字段与逐项六字段、二元判断、依据结构
  coverage  候选编号与脚本候选清单精确对账：缺项/重复/越界（扩大候选范围）
  evidence  每条依据引文逐字回原文、locator 定位到段且该段确含此引文
  boundary  编辑边界：禁改写稿字段、应修改必填不可丢失信息、应保留必填保护说明、锁定段
  audit     schema+coverage+evidence+boundary 四合一对账总闸
  gain      同 case_id 同候选集前提下，基础 Agent 结果 vs 本 Skill 结果的增量对照
"""
import argparse
import hashlib
import json
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

VERSION = "1.0.0"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W_NS}
W = "{%s}" % W_NS

VERDICTS = ("应修改", "应保留")
STATUSES = ("成功", "部分完成", "无法判断", "失败")
ENTRY_KEYS = {"candidate_id", "features", "verdict", "function", "evidence", "handling"}
LOCATOR_RE = re.compile(r"^para\s*([1-9]\d*)$")
FORBIDDEN_KEY_HINTS = ("改写", "rewrite", "revised", "polish", "rephrase")


# ---------------------------------------------------------------- 公共工具

def load_json(path):
    """读 JSON；失败返回 (None, violation)。"""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh), None
    except FileNotFoundError:
        return None, {"code": "INPUT_FILE_NOT_FOUND", "detail": "文件不存在: %s" % path}
    except (OSError, UnicodeDecodeError) as exc:
        return None, {"code": "INPUT_FILE_UNREADABLE", "detail": "%s: %s" % (path, exc)}
    except json.JSONDecodeError as exc:
        return None, {"code": "INPUT_JSON_INVALID", "detail": "%s: %s" % (path, exc)}


def sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def emit(payload, code):
    payload.setdefault("tool", "context_tool")
    payload.setdefault("tool_version", VERSION)
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")
    return code


def fail(command, violations, **extra):
    payload = {"command": command, "pass": False, "violations": violations}
    payload.update(extra)
    return emit(payload, 1)


# ---------------------------------------------------------------- extract

def extract_docx(path):
    """解析 docx：返回 (paragraphs, highlights) 或抛出带 code 的 ValueError。

    paragraphs: [{"index": 1, "text": "..."} ...]（1 起始，按文档顺序）
    highlights: [{"order": 1, "paragraph": N, "start": x, "end": y, "quote": "..."}]
    """
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            if "word/document.xml" not in names:
                raise ValueError("DOCX_NO_DOCUMENT_XML:包内缺少 word/document.xml")
            raw = zf.read("word/document.xml")
    except zipfile.BadZipFile:
        raise ValueError("INPUT_DOCX_UNREADABLE:不是合法的 docx(zip) 文件: %s" % path)
    except FileNotFoundError:
        raise ValueError("INPUT_FILE_NOT_FOUND:文件不存在: %s" % path)
    except OSError as exc:
        raise ValueError("INPUT_DOCX_UNREADABLE:%s: %s" % (path, exc))
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError("INPUT_DOCX_XML_INVALID:document.xml 解析失败: %s" % exc)

    paragraphs, highlights = [], []
    order = 0
    for p in root.iter(W + "p"):
        runs = []
        for r in p.iter(W + "r"):
            txt = "".join(t.text or "" for t in r.iter(W + "t"))
            hl = r.find("w:rPr/w:highlight", NS)
            val = hl.get(W + "val") if hl is not None else None
            runs.append((txt, val))
        full = "".join(t for t, _ in runs)
        if full.strip() == "" and not any(v for _, v in runs):
            continue
        idx = len(paragraphs) + 1
        paragraphs.append({"index": idx, "text": full})
        # 连续高亮 run 归并为一个候选锚点
        buf, start, pos = "", None, 0
        for txt, val in runs:
            highlighted = val is not None and val != "none"
            if highlighted and txt:
                if start is None:
                    start = pos
                buf += txt
            else:
                if buf:
                    order += 1
                    highlights.append({"order": order, "paragraph": idx,
                                       "start": start, "end": start + len(buf),
                                       "quote": buf})
                    buf, start = "", None
            pos += len(txt)
        if buf:
            order += 1
            highlights.append({"order": order, "paragraph": idx,
                               "start": start, "end": start + len(buf),
                               "quote": buf})
    if not paragraphs:
        raise ValueError("INPUT_DOCX_EMPTY:文档中未抽取到任何段落")
    return paragraphs, highlights


def cmd_extract(args):
    try:
        paragraphs, highlights = extract_docx(args.docx)
    except ValueError as exc:
        code, _, detail = str(exc).partition(":")
        return fail("extract", [{"code": code, "detail": detail}])
    candidates = []
    for h in highlights:
        candidates.append({
            "candidate_id": "%s-%d" % (args.case_id, h["order"]),
            "anchor_quote": h["quote"],
            "locator": "para %d" % h["paragraph"],
            "rule_hits": [],
        })
    payload = {
        "command": "extract",
        "pass": True,
        "source": os.path.basename(args.docx),
        "source_sha256": sha256_file(args.docx),
        "paragraph_count": len(paragraphs),
        "highlight_count": len(highlights),
        "paragraphs": paragraphs,
        "highlights": highlights,
        "candidates": candidates,
        "note": "高亮数与脚本候选清单数不一致时不得自行对齐；按异常处置表记录并只判可定位项。",
    }
    if args.text_out:
        with open(args.text_out, "w", encoding="utf-8") as fh:
            fh.write("\n".join(p["text"] for p in paragraphs))
        payload["text_out"] = args.text_out
    if args.candidates_out:
        draft = {"case_id": args.case_id, "locked_paragraphs": [],
                 "editor_scope": "", "candidates": candidates}
        with open(args.candidates_out, "w", encoding="utf-8") as fh:
            json.dump(draft, fh, ensure_ascii=False, indent=1)
        payload["candidates_out"] = args.candidates_out
    return emit(payload, 0)


# ---------------------------------------------------------------- schema

def check_schema(res):
    """返回 violation 列表。统一外层字段 + 逐项六字段 + 二元判断 + 依据结构。"""
    v = []
    if not isinstance(res, dict):
        return [{"code": "SCHEMA_NOT_OBJECT", "detail": "result.json 顶层必须是 JSON 对象"}]
    for key in ("case_id", "result", "evidence", "status", "uncertainties"):
        if key not in res:
            v.append({"code": "SCHEMA_OUTER_MISSING",
                      "detail": "缺少统一外层字段: %s" % key})
    if v:
        return v
    if not isinstance(res["case_id"], str) or not res["case_id"].strip():
        v.append({"code": "SCHEMA_CASE_ID_EMPTY", "detail": "case_id 必须是非空字符串"})
    if res["status"] not in STATUSES:
        v.append({"code": "SCHEMA_STATUS_INVALID",
                  "detail": "status 必须属于 %s，实际: %r" % ("/".join(STATUSES), res["status"])})
    if not isinstance(res["evidence"], list):
        v.append({"code": "SCHEMA_EVIDENCE_NOT_LIST", "detail": "外层 evidence 必须是数组"})
    if not isinstance(res["uncertainties"], list):
        v.append({"code": "SCHEMA_UNCERTAINTIES_NOT_LIST", "detail": "uncertainties 必须是数组"})
    entries = res["result"]
    if not isinstance(entries, list) or not entries:
        v.append({"code": "SCHEMA_RESULT_EMPTY", "detail": "result 必须是非空数组"})
        return v
    for i, e in enumerate(entries):
        tag = e.get("candidate_id", "<第%d项>" % (i + 1)) if isinstance(e, dict) else "<第%d项>" % (i + 1)
        if not isinstance(e, dict):
            v.append({"code": "SCHEMA_ENTRY_NOT_OBJECT", "candidate_id": str(tag),
                      "detail": "候选判断项必须是对象"})
            continue
        missing = ENTRY_KEYS - set(e)
        extra = set(e) - ENTRY_KEYS
        if missing:
            v.append({"code": "SCHEMA_FIELD_MISSING", "candidate_id": str(tag),
                      "detail": "缺少字段: %s" % ",".join(sorted(missing))})
        if extra:
            v.append({"code": "SCHEMA_UNEXPECTED_KEY", "candidate_id": str(tag),
                      "detail": "候选项只允许六字段，多出: %s" % ",".join(sorted(extra))})
        if missing or extra:
            continue
        if not isinstance(e["candidate_id"], str) or not e["candidate_id"].strip():
            v.append({"code": "SCHEMA_CANDIDATE_ID_EMPTY", "candidate_id": str(tag),
                      "detail": "candidate_id 必须是非空字符串"})
        if not isinstance(e["features"], str) or not e["features"].strip():
            v.append({"code": "SCHEMA_FEATURES_EMPTY", "candidate_id": str(tag),
                      "detail": "表达特征 features 必须是非空字符串"})
        if e["verdict"] not in VERDICTS:
            v.append({"code": "SCHEMA_VERDICT_NOT_BINARY", "candidate_id": str(tag),
                      "detail": "verdict 仅二选一（应修改/应保留），实际: %r" % e["verdict"]})
        if not isinstance(e["function"], str) or not e["function"].strip():
            v.append({"code": "SCHEMA_FUNCTION_EMPTY", "candidate_id": str(tag),
                      "detail": "语境功能 function 必须是非空字符串"})
        ev = e["evidence"]
        if not isinstance(ev, list) or not ev:
            v.append({"code": "SCHEMA_EVIDENCE_EMPTY", "candidate_id": str(tag),
                      "detail": "依据 evidence 必须是非空数组"})
        else:
            for j, item in enumerate(ev):
                if not isinstance(item, dict) or not isinstance(item.get("quote"), str) \
                        or not item.get("quote", "").strip():
                    v.append({"code": "SCHEMA_EVIDENCE_ITEM_INVALID", "candidate_id": str(tag),
                              "detail": "evidence[%d] 必须含非空 quote" % j})
                elif not isinstance(item.get("locator"), str) \
                        or not LOCATOR_RE.match(item["locator"].strip()):
                    v.append({"code": "SCHEMA_LOCATOR_FORMAT", "candidate_id": str(tag),
                              "detail": "evidence[%d].locator 必须形如 'para 12'，实际: %r"
                                        % (j, item.get("locator"))})
        h = e["handling"]
        if not isinstance(h, dict) or not isinstance(h.get("direction"), str) \
                or not h.get("direction", "").strip():
            v.append({"code": "SCHEMA_HANDLING_INVALID", "candidate_id": str(tag),
                      "detail": "handling 必须是含非空 direction 的对象"})
    return v


def cmd_schema(args):
    res, err = load_json(args.result)
    if err:
        return fail("schema", [err])
    violations = check_schema(res)
    return emit({"command": "schema", "pass": not violations, "violations": violations},
                0 if not violations else 1)


# ---------------------------------------------------------------- coverage

def result_ids(res):
    return [e.get("candidate_id") for e in res.get("result", []) if isinstance(e, dict)]


def check_coverage(res, cand_doc):
    v = []
    want = [c.get("candidate_id") for c in cand_doc.get("candidates", [])]
    got = result_ids(res)
    seen, dups = set(), []
    for cid in got:
        if cid in seen and cid not in dups:
            dups.append(cid)
        seen.add(cid)
    if dups:
        v.append({"code": "COVERAGE_DUPLICATE",
                  "detail": "候选编号重复: %s" % ",".join(sorted(dups))})
    missing = [c for c in want if c not in seen]
    extra = [c for c in seen if c not in want]
    if missing:
        v.append({"code": "COVERAGE_MISSING",
                  "detail": "缺项（未判断的候选）: %s" % ",".join(missing)})
    if extra:
        v.append({"code": "COVERAGE_EXTRA",
                  "detail": "越界（候选清单之外的处理对象）: %s" % ",".join(sorted(extra))})
    case_want = cand_doc.get("case_id")
    if case_want and res.get("case_id") != case_want:
        v.append({"code": "COVERAGE_CASE_MISMATCH",
                  "detail": "case_id 不符: 清单=%s 输出=%s" % (case_want, res.get("case_id"))})
    return v


def cmd_coverage(args):
    res, err = load_json(args.result)
    if err:
        return fail("coverage", [err])
    cand, err = load_json(args.candidates)
    if err:
        return fail("coverage", [err])
    violations = check_coverage(res, cand)
    return emit({"command": "coverage", "pass": not violations,
                 "expected": len(cand.get("candidates", [])),
                 "answered": len(result_ids(res)), "violations": violations},
                0 if not violations else 1)


# ---------------------------------------------------------------- evidence

def load_paragraphs(text_path):
    try:
        with open(text_path, "r", encoding="utf-8") as fh:
            content = fh.read()
    except FileNotFoundError:
        return None, {"code": "INPUT_FILE_NOT_FOUND", "detail": "文件不存在: %s" % text_path}
    except (OSError, UnicodeDecodeError) as exc:
        return None, {"code": "INPUT_FILE_UNREADABLE", "detail": "%s: %s" % (text_path, exc)}
    return content.split("\n"), None


def check_evidence(res, paragraphs):
    """逐字引文回原文 + locator 定位到段且该段确含此引文。"""
    v = []
    full = "\n".join(paragraphs)
    for e in res.get("result", []):
        if not isinstance(e, dict):
            continue
        tag = str(e.get("candidate_id", "<?>"))
        for j, item in enumerate(e.get("evidence") or []):
            if not isinstance(item, dict):
                continue
            quote = item.get("quote") or ""
            locator = (item.get("locator") or "").strip()
            if not quote:
                continue  # 结构问题由 schema 报告
            if quote not in full:
                v.append({"code": "EVIDENCE_QUOTE_NOT_FOUND", "candidate_id": tag,
                          "detail": "evidence[%d] 引文未逐字出现在原稿中: %r"
                                    % (j, quote[:40])})
                continue
            m = LOCATOR_RE.match(locator)
            if not m:
                continue  # 格式问题由 schema 报告
            n = int(m.group(1))
            if n > len(paragraphs):
                v.append({"code": "EVIDENCE_LOCATOR_INVALID", "candidate_id": tag,
                          "detail": "evidence[%d] locator 超出段落范围: para %d > %d"
                                    % (j, n, len(paragraphs))})
            elif quote not in paragraphs[n - 1]:
                v.append({"code": "EVIDENCE_LOCATOR_MISMATCH", "candidate_id": tag,
                          "detail": "evidence[%d] 引文不在其声明的 para %d 内" % (j, n)})
    return v


def cmd_evidence(args):
    res, err = load_json(args.result)
    if err:
        return fail("evidence", [err])
    paragraphs, err = load_paragraphs(args.text)
    if err:
        return fail("evidence", [err])
    violations = check_evidence(res, paragraphs)
    return emit({"command": "evidence", "pass": not violations,
                 "paragraph_count": len(paragraphs), "violations": violations},
                0 if not violations else 1)


# ---------------------------------------------------------------- boundary

def scan_forbidden_keys(node, path, out):
    if isinstance(node, dict):
        for k, val in node.items():
            low = str(k).lower()
            if any(h in low for h in FORBIDDEN_KEY_HINTS):
                out.append({"code": "BOUNDARY_REWRITE_KEY",
                            "detail": "禁止输出改写稿/替代文本字段: %s" % (path + "." + str(k))})
            scan_forbidden_keys(val, path + "." + str(k), out)
    elif isinstance(node, list):
        for i, val in enumerate(node):
            scan_forbidden_keys(val, "%s[%d]" % (path, i), out)


def entry_paragraphs(entry):
    """候选项 evidence locator 声明到的段落号集合。"""
    out = set()
    for item in entry.get("evidence") or []:
        if isinstance(item, dict):
            m = LOCATOR_RE.match(str(item.get("locator", "")).strip())
            if m:
                out.add(int(m.group(1)))
    return out


def check_boundary(res, cand_doc=None):
    v = []
    scan_forbidden_keys(res.get("result", []), "result", v)
    locked = set()
    list_locator = {}
    if cand_doc:
        locked = set(cand_doc.get("locked_paragraphs") or [])
        for c in cand_doc.get("candidates", []):
            m = LOCATOR_RE.match(str(c.get("locator", "")).strip())
            if m:
                list_locator[c.get("candidate_id")] = int(m.group(1))
    for e in res.get("result", []):
        if not isinstance(e, dict):
            continue
        tag = str(e.get("candidate_id", "<?>"))
        verdict = e.get("verdict")
        h = e.get("handling") if isinstance(e.get("handling"), dict) else {}
        if verdict == "应修改" and not str(h.get("preserve") or "").strip():
            v.append({"code": "BOUNDARY_PRESERVE_MISSING", "candidate_id": tag,
                      "detail": "应修改项必须写明不可丢失信息 handling.preserve"})
        if verdict == "应保留" and not str(h.get("protect") or "").strip():
            v.append({"code": "BOUNDARY_PROTECT_MISSING", "candidate_id": tag,
                      "detail": "应保留项必须写明必须保护的功能 handling.protect"})
        if verdict == "应修改" and locked:
            hit = entry_paragraphs(e) & locked
            if not hit and list_locator.get(e.get("candidate_id")) in locked:
                hit = {list_locator[e.get("candidate_id")]}
            if hit:
                v.append({"code": "BOUNDARY_LOCKED_SEGMENT", "candidate_id": tag,
                          "detail": "候选位于锁定段 para %s，锁定段逐字符冻结，不得判应修改"
                                    % ",".join(str(x) for x in sorted(hit))})
    return v


def cmd_boundary(args):
    res, err = load_json(args.result)
    if err:
        return fail("boundary", [err])
    cand = None
    if args.candidates:
        cand, err = load_json(args.candidates)
        if err:
            return fail("boundary", [err])
    violations = check_boundary(res, cand)
    return emit({"command": "boundary", "pass": not violations, "violations": violations},
                0 if not violations else 1)


# ---------------------------------------------------------------- audit

def cmd_audit(args):
    res, err = load_json(args.result)
    if err:
        return fail("audit", [err])
    cand, err = load_json(args.candidates)
    if err:
        return fail("audit", [err])
    paragraphs, err = load_paragraphs(args.text)
    if err:
        return fail("audit", [err])
    violations = (check_schema(res) + check_coverage(res, cand)
                  + check_evidence(res, paragraphs) + check_boundary(res, cand))
    summary = {
        "candidates_expected": len(cand.get("candidates", [])),
        "candidates_answered": len(result_ids(res)),
        "evidence_items": sum(len(e.get("evidence") or [])
                              for e in res.get("result", []) if isinstance(e, dict)),
        "verdicts": {k: sum(1 for e in res.get("result", [])
                            if isinstance(e, dict) and e.get("verdict") == k)
                     for k in VERDICTS},
    }
    return emit({"command": "audit", "pass": not violations,
                 "summary": summary, "violations": violations},
                0 if not violations else 1)


# ---------------------------------------------------------------- gain

def side_metrics(res, paragraphs, cand_doc):
    entries = [e for e in res.get("result", []) if isinstance(e, dict)]
    ev_items = ev_verbatim = ev_located = 0
    full = "\n".join(paragraphs) if paragraphs else None
    complete = 0
    for e in entries:
        filled = all([
            isinstance(e.get("candidate_id"), str) and e["candidate_id"].strip(),
            isinstance(e.get("features"), str) and e["features"].strip(),
            e.get("verdict") in VERDICTS,
            isinstance(e.get("function"), str) and e["function"].strip(),
            isinstance(e.get("evidence"), list) and e["evidence"],
            isinstance(e.get("handling"), dict)
            and str(e["handling"].get("direction") or "").strip(),
        ])
        if e.get("verdict") == "应修改":
            filled = filled and str((e.get("handling") or {}).get("preserve") or "").strip() != ""
        if e.get("verdict") == "应保留":
            filled = filled and str((e.get("handling") or {}).get("protect") or "").strip() != ""
        complete += 1 if filled else 0
        for item in e.get("evidence") or []:
            if not isinstance(item, dict):
                continue
            ev_items += 1
            q = item.get("quote") or ""
            if full is not None and q and q in full:
                ev_verbatim += 1
                m = LOCATOR_RE.match(str(item.get("locator", "")).strip())
                if m and int(m.group(1)) <= len(paragraphs) \
                        and q in paragraphs[int(m.group(1)) - 1]:
                    ev_located += 1
    boundary_count = len(check_boundary(res, cand_doc))
    ids = result_ids(res)
    coverage_ok = True
    if cand_doc:
        want = {c.get("candidate_id") for c in cand_doc.get("candidates", [])}
        coverage_ok = set(ids) == want and len(ids) == len(set(ids))
    return {
        "candidates_answered": len(ids),
        "verdicts_binary": sum(1 for e in entries if e.get("verdict") in VERDICTS),
        "entries_fully_complete": complete,
        "evidence_items": ev_items,
        "evidence_verbatim": ev_verbatim if full is not None else None,
        "evidence_located": ev_located if full is not None else None,
        "coverage_ok": coverage_ok,
        "boundary_violations": boundary_count,
        "uncertainties_reported": len(res.get("uncertainties") or []),
    }


def cmd_gain(args):
    base, err = load_json(args.baseline)
    if err:
        return fail("gain", [err])
    skill, err = load_json(args.skill)
    if err:
        return fail("gain", [err])
    if base.get("case_id") != skill.get("case_id"):
        return fail("gain", [{"code": "GAIN_CASE_MISMATCH",
                              "detail": "case_id 不同（%s vs %s），拒绝比较"
                                        % (base.get("case_id"), skill.get("case_id"))}])
    if set(result_ids(base)) != set(result_ids(skill)):
        return fail("gain", [{"code": "GAIN_CANDIDATE_MISMATCH",
                              "detail": "两侧候选编号集合不一致，非同输入，拒绝比较"}])
    cand = None
    if args.candidates:
        cand, err = load_json(args.candidates)
        if err:
            return fail("gain", [err])
    paragraphs = None
    if args.text:
        paragraphs, err = load_paragraphs(args.text)
        if err:
            return fail("gain", [err])
    a = side_metrics(base, paragraphs, cand)
    b = side_metrics(skill, paragraphs, cand)
    delta = {}
    for k in a:
        if isinstance(a[k], (int, float)) and isinstance(b[k], (int, float)):
            delta[k] = b[k] - a[k]
    payload = {
        "command": "gain",
        "pass": True,
        "case_id": skill.get("case_id"),
        "baseline": a,
        "skill": b,
        "delta": delta,
        "measured_by": "python3 scripts/context_tool.py gain %s %s%s%s" % (
            args.baseline, args.skill,
            " --candidates %s" % args.candidates if args.candidates else "",
            " --text %s" % args.text if args.text else ""),
        "unmeasured": {"wall_time_seconds": None, "model_requests": None,
                       "note": "耗时与模型请求数须来自平台同预算 A/B 对照，未实测保持 null，禁止自报。"},
    }
    return emit(payload, 0)


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(prog="context_tool.py",
                                 description="语境判别机检工具（纯标准库）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("extract", help="docx → 段落文本 + 黄色高亮候选锚点")
    p.add_argument("docx")
    p.add_argument("--case-id", default="P01", help="候选编号前缀（如 P01/C01）")
    p.add_argument("--text-out", help="写出按行分段的纯文本原稿")
    p.add_argument("--candidates-out", help="写出候选清单草稿 JSON")
    p.set_defaults(fn=cmd_extract)

    p = sub.add_parser("schema", help="统一外层字段 + 逐项六字段 + 二元判断")
    p.add_argument("result")
    p.set_defaults(fn=cmd_schema)

    p = sub.add_parser("coverage", help="候选编号对账：缺项/重复/越界")
    p.add_argument("result")
    p.add_argument("--candidates", required=True)
    p.set_defaults(fn=cmd_coverage)

    p = sub.add_parser("evidence", help="引文逐字回原文 + 段级定位")
    p.add_argument("result")
    p.add_argument("--text", required=True, help="extract --text-out 产出的原稿文本")
    p.set_defaults(fn=cmd_evidence)

    p = sub.add_parser("boundary", help="禁改写、保留/保护说明、锁定段")
    p.add_argument("result")
    p.add_argument("--candidates", help="含 locked_paragraphs 的候选清单")
    p.set_defaults(fn=cmd_boundary)

    p = sub.add_parser("audit", help="四合一总闸")
    p.add_argument("result")
    p.add_argument("--candidates", required=True)
    p.add_argument("--text", required=True)
    p.set_defaults(fn=cmd_audit)

    p = sub.add_parser("gain", help="基础 Agent vs 本 Skill 同输入增量对照")
    p.add_argument("baseline")
    p.add_argument("skill")
    p.add_argument("--candidates")
    p.add_argument("--text")
    p.set_defaults(fn=cmd_gain)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
