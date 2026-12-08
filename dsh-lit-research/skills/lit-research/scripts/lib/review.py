#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""review.py — lit-research R3 系统性综述流程内核（纯 Python 3 标准库）。

实现三个子命令（签名固定 (env, ns)，信封协议见 envelope.py）：

  screen   题录去重（DOI/标题归一）+ 两轮 PRISMA 筛选 + 理由码合法集与条款
           引用校验 + 双人判定分歧集 + PRISMA 计数闭合重算 → screen_log.json
  kappa    双判定人 Cohen's kappa（复用 stat.cohens_kappa）+ 完整分歧清单
           → kappa.json
  quality  纳入研究逐维度质量评价：逐字引文核验、等级合法性、维度覆盖、
           加权总分与 low/moderate/high 等级 → quality_report.json

screen 的判定来源（按优先级，逐条留痕可复核）：
  1. 记录自带 screeners 双判定 → 共识规则（任一方 exclude 则暂定 exclude，
     provisional=True）并自动输出分歧集；
  2. 记录自带 decisions 判定 → 校验 decision 值、理由码合法集、条款引用；
  3. 无判定 → 按 criteria 的 test 规则自动判定（微型规则 DSL，screener=auto）。

test 规则 DSL（criteria 条款 {id, desc, test[, stage, reason_code]}）：
  "<field> <op> <rhs>"，op ∈ ==, !=, <, <=, >, >=, contains, not_contains,
  matches(正则), in, not_in（rhs 为 [a,b] 或 a|b）, present, missing（无 rhs）。
  field 为题录字段；虚拟字段 fulltext（全文文件存在性）与 title_abstract。
  field==fulltext 的条款归入 round2_fulltext，其余归入 round1_title_abstract。

违例码：DUPLICATE_RECORD / REASON_INVALID / REASON_CODE_INVALID /
DECISION_INVALID / PRISMA_COUNT_MISMATCH / SCREENER_ID_MISMATCH /
QUALITY_QUOTE_NOT_FOUND / QUALITY_GRADE_INVALID / QUALITY_DIMENSION_MISSING。
违例走 add_violation（exit 1）；输入缺失/坏 JSON(L)/配置非法走
fail_command（exit 2，信封承载，绝不裸 traceback）。

参考实现（已验证 84/84 bench，优先复用其逻辑）：
  bohrium/competition-p5/dec-research-q2/submission/scripts/syn_tool.py
  —— 去重保留首条并留存归一化依据、两轮筛选计数恒等式重算、理由码合法集、
     逐字引文 + 空白归一回退核验、质量逐维度重算与阈值等级。
"""
import json
import os
import re

from . import stat as _stat
from .envelope import (FigkitError, add_violation, mark_unchecked,
                       fail_command, read_json, bind_artifact, sha256_file)

__all__ = ["cmd_screen", "cmd_kappa", "cmd_quality"]

MAX_JSONL_LINES = 500000  # 铁律：JSONL 50 万行上限

# 排除理由码合法集（题面固定）
REASON_CODES = ("NOT_POPULATION", "NOT_DESIGN", "NOT_TIME", "NOT_LANGUAGE",
                "NO_FULLTEXT", "OUT_OF_SCOPE", "DUPLICATE")

ROUND_TA = "title_abstract"
ROUND_FT = "fulltext"
ROUND_LABELS = {ROUND_TA: "round1_title_abstract", ROUND_FT: "round2_fulltext"}

_ROUND_ALIASES = {
    "round1_title_abstract": ROUND_TA, "title_abstract": ROUND_TA,
    "title-abstract": ROUND_TA, "round1": ROUND_TA, "ta": ROUND_TA, "1": ROUND_TA,
    "round2_fulltext": ROUND_FT, "fulltext": ROUND_FT, "full_text": ROUND_FT,
    "full-text": ROUND_FT, "round2": ROUND_FT, "ft": ROUND_FT, "2": ROUND_FT,
}

# 由 test 字段名推导默认理由码（条款未显式给 reason_code 时）
_FIELD_REASON = {
    "language": "NOT_LANGUAGE", "year": "NOT_TIME",
    "type": "NOT_DESIGN", "design": "NOT_DESIGN",
    "population": "NOT_POPULATION", "fulltext": "NO_FULLTEXT",
}

# 质量等级阈值缺省带（rules.bands 未提供时）：归一化得分 → 等级
# 质量等级语义序：未显式给 score 时按此派分（数值大=质量高），与 levels 列表位置无关
_GRADE_RANK = {"critical": 5, "very high": 4.5, "high": 4, "moderate": 3,
               "medium": 2.5, "fair": 2, "low": 1, "very low": 0.5,
               "unclear": 0.25, "poor": 0.1}

_DEFAULT_BANDS = ({"rating": "high", "min": 0.75},
                  {"rating": "moderate", "min": 0.40},
                  {"rating": "low", "min": 0.0})

_TEST_RE_SYM = re.compile(r"^\s*([\w.\-]+)\s*(==|!=|>=|<=|>|<)\s*(.*?)\s*$")
_TEST_RE_WORD = re.compile(
    r"^\s*([\w.\-]+)\s+(not_contains|not_in|contains|matches|missing|present|in)\b\s*(.*)$")
_PUNCT_RE = re.compile(r"[^\w]+", re.UNICODE)
_WS_RE = re.compile(r"\s+")
_DOI_PREFIX_RE = re.compile(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", re.I)


# ---------------------------------------------------------------- 通用小件

def _as_list(value):
    return value if isinstance(value, list) else []


def _nth(paths, i):
    paths = list(paths or [])
    return paths[i] if len(paths) > i else None


def _norm_ws(text):
    return _WS_RE.sub(" ", str(text)).strip()


def _norm_doi(doi):
    """DOI 归一：去前缀 → 小写 → 去全部空白 → 去尾斜杠。"""
    if not doi:
        return ""
    s = _DOI_PREFIX_RE.sub("", str(doi).strip())
    s = re.sub(r"\s+", "", s).lower().rstrip("/")
    return s


def _norm_title(title):
    """标题归一：小写 → 去标点（保留各国文字与数字）→ 空白折叠。"""
    if not title:
        return ""
    s = _PUNCT_RE.sub(" ", str(title).lower())
    return _WS_RE.sub(" ", s).strip()


def _canon_round(label):
    return _ROUND_ALIASES.get(str(label or "").strip().lower())


def _read_jsonl(path, what):
    """读 JSONL；任何输入问题 → fail_command（error 信封，exit 2）。"""
    if not path:
        fail_command("USAGE_ERROR", "缺少 %s 输入文件参数" % what)
    if not os.path.exists(path):
        fail_command("INPUT_NOT_FOUND", "%s 不存在: %s" % (what, path),
                     {"path": path})
    rows = []
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            for lineno, line in enumerate(fh, 1):
                if lineno > MAX_JSONL_LINES:
                    fail_command("JSONL_TOO_LARGE",
                                 "%s 超过 %d 行上限" % (path, MAX_JSONL_LINES),
                                 {"path": path, "limit": MAX_JSONL_LINES})
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append((lineno, json.loads(line)))
                except ValueError as exc:
                    fail_command("JSONL_INVALID",
                                 "%s 第 %d 行不是合法 JSON: %s" % (path, lineno, exc),
                                 {"path": path, "line": lineno})
    except UnicodeDecodeError:
        fail_command("ENCODING_UNKNOWN", "%s 不是合法 UTF-8" % path,
                     {"path": path})
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "无法读取 %s: %s" % (path, exc),
                     {"path": path})
    return rows


def _out_path(ns, default_name):
    out = getattr(ns, "out", None)
    outdir = getattr(ns, "outdir", None)
    if out:
        if os.path.isdir(out):
            return os.path.join(out, default_name)
        return out
    if outdir:
        return os.path.join(outdir, default_name)
    return os.path.abspath(default_name)


def _write_json(env, path, payload):
    directory = os.path.dirname(os.path.abspath(path))
    if directory and not os.path.isdir(directory):
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False, indent=2))
    bind_artifact(env, path)


# ---------------------------------------------------------------- 规则 DSL

def _parse_test(test):
    """解析 test 字符串 → (field, op, rhs)；不可解析 → (None, None, None)。"""
    # dict 形态：{"field": "type", "in": ["rct"]} 或 {"field": "year", "lt": 2015}
    if isinstance(test, dict):
        field = test.get("field")
        _alias = {"eq": "==", "ne": "!=", "lt": "<", "le": "<=",
                  "gt": ">", "ge": ">="}
        for op in ("in", "not_in", "eq", "ne", "lt", "le", "gt", "ge",
                   "missing", "present"):
            if op in test:
                if op in ("missing", "present"):
                    return str(field), op, ""
                rhs = test[op]
                if isinstance(rhs, list):
                    rhs = "|".join(str(x) for x in rhs)
                return str(field), _alias.get(op, op), str(rhs)
        return None, None, None
    text = str(test or "")
    m = _TEST_RE_SYM.match(text)
    if m:
        return m.group(1), m.group(2), m.group(3).strip()
    m = _TEST_RE_WORD.match(text)
    if m:
        return m.group(1), m.group(2), m.group(3).strip()
    return None, None, None


def _field_value(rec, field, base_dir):
    """取记录字段值；fulltext 解析为存在的全文文件绝对路径（无 → None）。"""
    if field in ("title_abstract", "title+abstract"):
        return _norm_ws("%s %s" % (rec.get("title") or "", rec.get("abstract") or ""))
    if field == "fulltext":
        p = rec.get("fulltext") or rec.get("fulltext_path")
        if not p:
            return None
        p = p if os.path.isabs(p) else os.path.join(base_dir, str(p))
        return p if os.path.isfile(p) else None
    return rec.get(field)


def _apply_test(test, rec, base_dir):
    """对记录应用一条 test 规则。

    返回 (applicable, condition_holds)：
      applicable=False 表示字段缺失/类型不符，该条款无法判定（不触发排除）；
      condition_holds=True 表示条款条件成立（排除条款被触发 / 纳入条款通过）。
    """
    field, op, rhs = _parse_test(test)
    if field is None:
        return False, False
    value = _field_value(rec, field, base_dir)
    if op == "missing":
        return True, value in (None, "")
    if op == "present":
        return True, value not in (None, "")
    if value is None:
        return False, False
    rhs = rhs.strip().strip('"').strip("'")
    if op in ("in", "not_in"):
        items = [x.strip().lower() for x in re.split(r"[|,]", rhs.strip("[]"))
                 if x.strip()]
        hit = str(value).strip().lower() in set(items)
        return True, hit if op == "in" else not hit
    if op in ("==", "!="):
        eq = str(value).strip().lower() == rhs.lower()
        return True, eq if op == "==" else not eq
    if op in ("contains", "not_contains"):
        hit = rhs.lower() in str(value).lower()
        return True, hit if op == "contains" else not hit
    if op == "matches":
        try:
            return True, bool(re.search(rhs, str(value), re.I))
        except re.error:
            return False, False
    try:  # 数值比较；任一侧非数值 → 不可判定
        lhs, r = float(value), float(rhs)
    except (TypeError, ValueError):
        return False, False
    return True, {"<": lhs < r, "<=": lhs <= r,
                  ">": lhs > r, ">=": lhs >= r}[op]


# ---------------------------------------------------------------- screen

def _prepare_criteria(env, criteria):
    """规范化 criteria：条款 id 唯一、推导理由码与轮次、按 priority 排序。"""
    if not isinstance(criteria, dict):
        fail_command("CRITERIA_INVALID", "criteria 顶层必须是 JSON 对象")

    def norm_item(c, kind):
        if not isinstance(c, dict) or not c.get("id"):
            fail_command("CRITERIA_INVALID",
                         "criteria.%s 存在缺 id 的条款" % kind)
        cid = str(c["id"])
        test = c.get("test")          # 保留 dict 形态，交由 _parse_test 归一
        if not isinstance(test, (dict, str)) or test in (None, ""):
            test = ""
        field, _, _ = _parse_test(test)
        stage = str(c.get("stage") or "").strip().lower()
        if stage in ("fulltext", "full_text", "round2"):
            rnd = ROUND_FT
        elif stage == "both":
            rnd = "both"
        elif stage in ("", "title_abstract", "round1"):
            rnd = ROUND_FT if field == "fulltext" else ROUND_TA
        else:
            fail_command("CRITERIA_INVALID",
                         "条款 %s 的 stage 非法: %s" % (cid, stage))
        reason = c.get("reason_code")
        if reason is not None and reason not in REASON_CODES:
            add_violation(env, "REASON_CODE_INVALID", target=cid,
                          expected="|".join(REASON_CODES), actual=str(reason),
                          locator="criteria.%s" % kind)
            reason = None
        if reason is None:
            reason = _FIELD_REASON.get(field or "", "OUT_OF_SCOPE")
        return {"id": cid, "desc": str(c.get("desc") or ""), "test": test,
                "_field": field or "", "_round": rnd, "_reason": reason}

    include = [norm_item(c, "include") for c in _as_list(criteria.get("include"))]
    exclude = [norm_item(c, "exclude") for c in _as_list(criteria.get("exclude"))]
    ids = [c["id"] for c in include + exclude]
    if not ids:
        fail_command("CRITERIA_INVALID",
                     "criteria 至少声明一条 include 或 exclude 条款")
    if len(ids) != len(set(ids)):
        fail_command("CRITERIA_INVALID", "criteria 条款 id 重复",
                     {"ids": sorted(ids)})
    priority = criteria.get("priority")
    order = {}
    if isinstance(priority, list):
        order = {str(x): i for i, x in enumerate(priority)}
    elif isinstance(priority, dict):
        order = {str(k): -float(v) for k, v in priority.items()
                 if isinstance(v, (int, float))}
    if order:
        exclude.sort(key=lambda c: order.get(c["id"], len(order)))
    return {"include": include, "exclude": exclude,
            "include_ids": [c["id"] for c in include],
            "exclude_ids": [c["id"] for c in exclude],
            "priority": priority, "conflicts": criteria.get("conflicts")}


def _auto_decide(rec, crit, base_dir, round_name):
    """无人工判定时的规则兜底：先排除条款（priority 序、首中即停），再纳入条款。"""
    for c in crit["exclude"]:
        if c["_round"] not in (round_name, "both"):
            continue
        applicable, hit = _apply_test(c["test"], rec, base_dir)
        if applicable and hit:
            return {"decision": "exclude", "reason_code": c["_reason"],
                    "criterion_id": c["id"],
                    "reason_text": "触发排除条款 %s: %s" % (c["id"], c["desc"] or c["test"]),
                    "screener": "auto"}
    for c in crit["include"]:
        if c["_round"] not in (round_name, "both"):
            continue
        applicable, passed = _apply_test(c["test"], rec, base_dir)
        if applicable and passed:
            continue
        note = "不满足纳入条款" if applicable else "纳入条款无法判定（字段缺失）"
        return {"decision": "exclude", "reason_code": "OUT_OF_SCOPE",
                "criterion_id": c["id"],
                "reason_text": "%s %s: %s" % (note, c["id"], c["desc"] or c["test"]),
                "screener": "auto"}
    return {"decision": "include", "reason_code": None, "criterion_id": None,
            "reason_text": "未触发任何排除条款且通过全部可判定纳入条款",
            "screener": "auto"}


def _criterion_refs(decision):
    refs = (decision.get("criterion_id") or decision.get("criterion")
            or decision.get("criterion_ids") or [])
    if isinstance(refs, str):
        refs = [refs]
    return [str(x) for x in _as_list(refs) if x]


def _round_of(rounds, round_name):
    if isinstance(rounds, dict):
        for key, d in rounds.items():
            if _canon_round(key) == round_name and isinstance(d, dict):
                return d
    elif isinstance(rounds, list):
        for d in rounds:
            if isinstance(d, dict) and _canon_round(d.get("round")) == round_name:
                return d
    return None


def _record_votes(rec, round_name):
    """提取一条记录某一轮的全部判定人投票 [(screener, decision_dict)]。"""
    votes = []
    scr = rec.get("screeners")
    if isinstance(scr, dict):
        for name, rounds in scr.items():
            d = _round_of(rounds, round_name)
            if d:
                votes.append((str(name), d))
    elif isinstance(scr, list):
        for item in scr:
            if isinstance(item, dict):
                name = item.get("name") or item.get("screener") or "?"
                d = _round_of(item.get("rounds") or item.get("decisions"), round_name)
                if d:
                    votes.append((str(name), d))
    decs = rec.get("decisions")
    if isinstance(decs, list):
        for d in decs:
            if isinstance(d, dict) and _canon_round(d.get("round")) == round_name:
                votes.append((str(d.get("screener") or "screener"), d))
    elif isinstance(decs, dict):
        d = _round_of(decs, round_name)
        if d:
            votes.append((str(d.get("screener") or "screener"), d))
    return votes


def _check_round_labels(env, rec, rid):
    """记录里出现的不可识别轮次标签 → DECISION_INVALID（绝不静默丢弃）。"""
    labels = []
    for d in _as_list(rec.get("decisions")):
        if isinstance(d, dict) and d.get("round") is not None:
            labels.append(d.get("round"))
    scr = rec.get("screeners")
    if isinstance(scr, dict):
        for rounds in scr.values():
            if isinstance(rounds, dict):
                labels.extend(rounds.keys())
    elif isinstance(scr, list):
        for item in scr:
            if isinstance(item, dict):
                rounds = item.get("rounds") or item.get("decisions")
                if isinstance(rounds, dict):
                    labels.extend(rounds.keys())
    for lab in sorted({str(x) for x in labels}):
        if _canon_round(lab) is None:
            add_violation(env, "DECISION_INVALID", target=rid,
                          expected="round ∈ {round1_title_abstract, round2_fulltext}",
                          actual=lab)


def _final_decision(env, rec, round_name, crit, criteria_ids, base_dir,
                    disagreements, rid):
    """得出一条记录某一轮的最终判定。返回 (decision_dict, used_auto)。"""
    votes = _record_votes(rec, round_name)
    if not votes:
        return _auto_decide(rec, crit, base_dir, round_name), True
    locator = ROUND_LABELS[round_name]
    valid = []
    for screener, d in votes:
        dec = str(d.get("decision") or "").strip().lower()
        if dec not in ("include", "exclude"):
            add_violation(env, "DECISION_INVALID", target=rid,
                          expected="decision ∈ {include, exclude}",
                          actual=str(d.get("decision")), locator=locator)
            continue
        reason_code = d.get("reason_code")
        cids = _criterion_refs(d)
        if dec == "exclude":
            if not cids:
                add_violation(env, "REASON_INVALID", target=rid,
                              expected="排除判定必须引用 criteria 中存在的条款 id",
                              actual="未引用任何条款", locator=locator)
            for cid in cids:
                if cid not in criteria_ids:
                    add_violation(env, "REASON_INVALID", target=rid,
                                  expected="criteria 已声明的条款 id: %s"
                                           % ", ".join(sorted(criteria_ids)),
                                  actual=cid, locator=locator)
            if reason_code not in REASON_CODES:
                add_violation(env, "REASON_CODE_INVALID", target=rid,
                              expected="|".join(REASON_CODES),
                              actual=str(reason_code), locator=locator)
                reason_code = None
        valid.append({"decision": dec, "reason_code": reason_code,
                      "criterion_id": cids[0] if cids else None,
                      "criterion_ids": cids,
                      "reason_text": str(d.get("reason_text") or ""),
                      "screener": screener})
    if not valid:
        mark_unchecked(env, "screen:%s:%s" % (rid, locator),
                       "人工判定全部无效，已按 criteria 规则自动兜底")
        return _auto_decide(rec, crit, base_dir, round_name), True
    decides = {v["decision"] for v in valid}
    names = ",".join(v["screener"] for v in valid)
    if len(valid) >= 2 and len(decides) > 1:
        disagreements.append({"id": rid, "round": locator,
                              "votes": {v["screener"]: v["decision"] for v in valid}})
    if "exclude" in decides:  # 共识规则：任一方排除 → 暂定排除
        out = dict(next(v for v in valid if v["decision"] == "exclude"))
        if len(valid) > 1:
            out["screener"] = "consensus(%s)" % names
        if len(decides) > 1:
            out["provisional"] = True
            out["reason_text"] = (out["reason_text"]
                                  + " [双人分歧，暂定排除，待裁决]").strip()
        return out, False
    out = dict(valid[0])
    if len(valid) > 1:
        out["screener"] = "consensus(%s)" % names
    return out, False


def _read_corpus(path):
    rows = _read_jsonl(path, "corpus 题录")
    records, meta = [], {}
    for lineno, row in rows:
        if not isinstance(row, dict):
            fail_command("JSONL_INVALID",
                         "%s 第 %d 行不是 JSON 对象" % (path, lineno),
                         {"path": path, "line": lineno})
        if "_meta" in row or row.get("record_type") == "meta":
            m = row.get("_meta") if isinstance(row.get("_meta"), dict) else row
            for k, v in m.items():
                if k not in ("_meta", "record_type"):
                    meta[k] = v
            continue
        if not row.get("id"):
            fail_command("INPUT_INVALID",
                         "corpus 第 %d 行缺 id 字段" % lineno,
                         {"path": path, "line": lineno})
        records.append(row)
    seen = set()
    for rec in records:
        if rec["id"] in seen:
            fail_command("INPUT_INVALID",
                         "corpus 记录 id 重复: %s" % rec["id"],
                         {"path": path, "id": rec["id"]})
        seen.add(rec["id"])
    return records, meta


def cmd_screen(env, ns):
    """PRISMA 两轮筛选：去重 → 判定校验/兜底 → 计数闭合 → screen_log.json。"""
    paths = getattr(ns, "paths", None)
    corpus_path = getattr(ns, "corpus", None) or _nth(paths, 0)
    criteria_path = getattr(ns, "criteria", None) or _nth(paths, 1)
    if not corpus_path:
        fail_command("USAGE_ERROR", "screen 需要 --corpus 题录 JSONL")
    if not criteria_path:
        fail_command("USAGE_ERROR", "screen 需要 --criteria 纳入/排除标准 JSON")

    records, meta = _read_corpus(corpus_path)
    criteria = read_json(criteria_path)
    crit = _prepare_criteria(env, criteria)
    criteria_ids = set(crit["include_ids"]) | set(crit["exclude_ids"])
    base_dir = os.path.dirname(os.path.abspath(corpus_path))

    # ---- ① 题录级去重：DOI 归一 + 标题归一，重复保留首条 -------------------
    survivors, dup_entries = [], []
    seen_doi, seen_title = {}, {}
    for rec in records:
        rid = rec["id"]
        doi_k = _norm_doi(rec.get("doi"))
        title_k = _norm_title(rec.get("title"))
        survivor = basis = norm_val = None
        if doi_k and doi_k in seen_doi:
            survivor, basis, norm_val = seen_doi[doi_k], "doi", doi_k
        elif title_k and title_k in seen_title:
            survivor, basis, norm_val = seen_title[title_k], "title", title_k
        if survivor is not None:
            dup_entries.append({"survivor_id": survivor, "duplicate_id": rid,
                                "match_basis": basis,
                                "normalized_value": norm_val})
            add_violation(env, "DUPLICATE_RECORD", target=rid,
                          expected="唯一题录（保留首条 %s）" % survivor,
                          actual="与 %s 重复（%s 归一值 %r）"
                                 % (survivor, basis, norm_val))
            continue
        if doi_k:
            seen_doi[doi_k] = rid
        if title_k:
            seen_title[title_k] = rid
        survivors.append(rec)

    # ---- ② 两轮筛选：逐条记录得出 round1 / round2 最终判定 -----------------
    by_id = {r["id"]: r for r in records}
    log_records = [dict(by_id[d["duplicate_id"]], status="duplicate",
                       duplicate_of=d["survivor_id"])
                   for d in dup_entries if d["duplicate_id"] in by_id]
    flat_decisions, disagreements, no_fulltext = [], [], []
    n_auto = 0
    for rec in survivors:
        rid = rec["id"]
        _check_round_labels(env, rec, rid)
        entry = {"id": rid, "title": rec.get("title"), "doi": rec.get("doi"),
                 "status": "unique", "rounds": {}}
        d1, auto = _final_decision(env, rec, ROUND_TA, crit, criteria_ids,
                                   base_dir, disagreements, rid)
        n_auto += auto
        entry["rounds"]["round1_title_abstract"] = d1
        flat_decisions.append(dict(d1, id=rid, round="round1_title_abstract"))
        if d1["decision"] == "include":
            d2, auto = _final_decision(env, rec, ROUND_FT, crit, criteria_ids,
                                       base_dir, disagreements, rid)
            n_auto += auto
            entry["rounds"]["round2_fulltext"] = d2
            flat_decisions.append(dict(d2, id=rid, round="round2_fulltext"))
            if d2.get("reason_code") == "NO_FULLTEXT":
                no_fulltext.append(rid)
        else:
            stray = _record_votes(rec, ROUND_FT)
            if stray:
                if d1.get("provisional"):
                    # round1 双人分歧暂定排除：round2 投票不丢弃、不计数，
                    # 记入 rounds_pending 待裁决后复算。
                    d2p, autop = _final_decision(env, rec, ROUND_FT, crit,
                                                 criteria_ids, base_dir,
                                                 disagreements, rid)
                    n_auto += autop
                    entry["rounds_pending"] = {"round2_fulltext": d2p}
                    mark_unchecked(
                        env, "screen:%s:round2_fulltext" % rid,
                        "round1 分歧暂定排除，round2 已有 %d 条投票挂起待裁决"
                        % len(stray))
                else:
                    add_violation(env, "DECISION_INVALID", target=rid,
                                  expected="round1 排除的记录不得出现 round2 判定",
                                  actual="%d 条 round2 判定（判定人: %s）"
                                         % (len(stray), ", ".join(s for s, _ in stray)),
                                  locator="round2_fulltext")
        log_records.append(entry)

    # ---- ④ PRISMA 计数真算 + 算术闭合校验 ----------------------------------
    n_identified = len(survivors)
    ta_inc = [r for r in log_records
              if r.get("status") == "unique"
              and r["rounds"]["round1_title_abstract"]["decision"] == "include"]
    ta_exc = n_identified - len(ta_inc)
    ft_inc = [r for r in ta_inc
              if r["rounds"].get("round2_fulltext", {}).get("decision") == "include"]
    ft_exc = len(ta_inc) - len(ft_inc)
    prisma = {"records_identified": n_identified,
              "duplicates_removed": len(dup_entries),
              "records_screened_title_abstract": n_identified,
              "title_abstract_included": len(ta_inc),
              "title_abstract_excluded": ta_exc,
              "fulltext_assessed": len(ta_inc),
              "fulltext_included": len(ft_inc),
              "fulltext_excluded": ft_exc,
              "studies_included": len(ft_inc)}
    closure = [("title_abstract_excluded + title_abstract_included",
                ta_exc + len(ta_inc), n_identified),
               ("fulltext_excluded + fulltext_included",
                ft_exc + len(ft_inc), len(ta_inc))]
    for name, lhs, rhs in closure:
        if lhs != rhs:  # 防御性：计数全部由判定实算，正常永不触发
            add_violation(env, "PRISMA_COUNT_MISMATCH", target="prisma",
                          expected="%s == %d" % (name, rhs), actual=str(lhs))
    # 输入侧手填的 PRISMA 计数（criteria.prisma 或 corpus meta 行）→ 重算比对
    claimed = {}
    if isinstance(criteria.get("prisma"), dict):
        claimed.update(criteria["prisma"])
    if isinstance(meta.get("prisma"), dict):
        claimed.update(meta["prisma"])
    for key, want in sorted(claimed.items()):
        got = prisma.get(key)
        if got != want:
            add_violation(env, "PRISMA_COUNT_MISMATCH",
                          target="prisma.%s" % key,
                          expected=got, actual=want,
                          locator="claimed in input")

    # ---- 输出 screen_log.json ----------------------------------------------
    log = {"corpus": os.path.abspath(corpus_path),
           "corpus_sha256": sha256_file(corpus_path),
           "criteria": os.path.abspath(criteria_path),
           "criteria_sha256": sha256_file(criteria_path),
           "reason_codes_allowed": list(REASON_CODES),
           "prisma": prisma,
           "duplicates": dup_entries,
           "disagreements": disagreements,
           "decisions": flat_decisions,
           "records": log_records}
    if crit.get("conflicts"):
        log["criteria_conflicts"] = crit["conflicts"]
    out_path = _out_path(ns, "screen_log.json")
    _write_json(env, out_path, log)

    env["metrics"]["prisma"] = prisma
    env["metrics"]["duplicates"] = len(dup_entries)
    env["metrics"]["disagreements"] = len(disagreements)
    env["metrics"]["auto_decisions"] = n_auto
    env["summary"] = ("screen: identified=%d(去重后) TA in/ex=%d/%d "
                      "FT in/ex=%d/%d dup=%d 分歧=%d"
                      % (n_identified, len(ta_inc), ta_exc,
                         len(ft_inc), ft_exc, len(dup_entries),
                         len(disagreements)))

    # ---- 人工接管步骤 --------------------------------------------------------
    if disagreements:
        env["next_actions"].append(
            "双人筛选分歧 %d 条待第三人裁决（screen_log.json → disagreements: %s）；"
            "裁决前这些记录按暂定排除计数"
            % (len(disagreements), ", ".join(d["id"] for d in disagreements)))
    if dup_entries:
        env["next_actions"].append(
            "人工复核 %d 条 DUPLICATE_RECORD（均保留首条），确认非同一研究的不同报告"
            % len(dup_entries))
    if no_fulltext:
        env["next_actions"].append(
            "尝试获取 %d 条 NO_FULLTEXT 记录的全文（%s）后复筛"
            % (len(no_fulltext), ", ".join(no_fulltext)))
    if n_auto:
        env["next_actions"].append(
            "%d 条判定由 criteria 规则自动生成（screener=auto），需人工抽查复核" % n_auto)
    env["next_actions"].append(
        "screen_log.json 中每条判定均可按 reason_code/criterion_id 回溯 criteria 条款")


# ---------------------------------------------------------------- kappa

def _read_screener(path, who):
    rows = _read_jsonl(path, "%s 判定人 JSONL" % who)
    out = {}
    for lineno, row in rows:
        if not isinstance(row, dict) or not row.get("id") or "decision" not in row:
            fail_command("JSONL_INVALID",
                         "%s 第 %d 行需为 {\"id\": ..., \"decision\": ...}"
                         % (path, lineno),
                         {"path": path, "line": lineno})
        rid = str(row["id"])
        if rid in out:
            fail_command("INPUT_INVALID",
                         "%s 中 id 重复: %s" % (path, rid),
                         {"path": path, "id": rid})
        out[rid] = row["decision"]
    return out


def cmd_kappa(env, ns):
    """两判定人 Cohen's kappa + 完整分歧清单 → kappa.json。"""
    paths = getattr(ns, "paths", None)
    pa = getattr(ns, "screener_a", None) or _nth(paths, 0)
    pb = getattr(ns, "screener_b", None) or _nth(paths, 1)
    if not pa or not pb:
        fail_command("USAGE_ERROR", "kappa 需要 --a 与 --b 两个判定人 JSONL")

    a = _read_screener(pa, "A")
    b = _read_screener(pb, "B")
    only_a = [i for i in a if i not in b]
    only_b = [i for i in b if i not in a]
    if only_a or only_b:
        add_violation(env, "SCREENER_ID_MISMATCH", target="screener ids",
                      expected="两判定人 id 集合完全一致（A=%d, B=%d）"
                               % (len(a), len(b)),
                      actual="仅 A 有: %s；仅 B 有: %s" % (only_a, only_b))

    common = [i for i in a if i in b]
    result = {"kappa": None, "n": 0, "agreement": None, "confusion": {},
              "disagreements": [], "unpaired": {"only_a": only_a,
                                                "only_b": only_b},
              "note": None}
    if common:
        res = _stat.cohens_kappa([a[i] for i in common],
                                 [b[i] for i in common])
        result.update(res)
        result["disagreements"] = [{"id": i, "a": a[i], "b": b[i]}
                                   for i in common if a[i] != b[i]]
        if only_a or only_b:
            result["note"] = ((result.get("note") or "") +
                              "；kappa 仅在 %d 个共同 id 上计算" % len(common)).strip("；")
    else:
        mark_unchecked(env, "kappa", "两判定人无共同 id，无法计算一致率")

    out_path = _out_path(ns, "kappa.json")
    _write_json(env, out_path, result)

    env["metrics"]["kappa"] = result["kappa"]
    env["metrics"]["n"] = result["n"]
    env["metrics"]["agreement"] = result["agreement"]
    env["metrics"]["n_disagreements"] = len(result["disagreements"])
    ktxt = "未定义" if result["kappa"] is None else "%.6f" % result["kappa"]
    env["summary"] = ("kappa: n=%d agreement=%s kappa=%s 分歧=%d 条"
                      % (result["n"],
                         "未定义" if result["agreement"] is None
                         else "%.6f" % result["agreement"],
                         ktxt, len(result["disagreements"])))
    if result["disagreements"]:
        env["next_actions"].append(
            "逐条裁决 %d 条分歧（kappa.json → disagreements: %s）"
            % (len(result["disagreements"]),
               ", ".join(d["id"] for d in result["disagreements"])))
    if result["kappa"] is not None and result["kappa"] < 0.6:
        env["next_actions"].append(
            "kappa=%.3f < 0.6，一致性不足：先校准判定人对 criteria 条款的理解，"
            "再复筛分歧集" % result["kappa"])
    if only_a or only_b:
        env["next_actions"].append(
            "补齐仅单方判定的记录（仅 A: %d 条；仅 B: %d 条）后重跑 kappa"
            % (len(only_a), len(only_b)))


# ---------------------------------------------------------------- quality

def _split_locator(locator):
    """source_locator 解析为 (file_path, anchor)；'path#anchor' 或裸路径。"""
    s = str(locator or "").strip()
    if "#" in s:
        path, anchor = s.split("#", 1)
        return path.strip(), anchor.strip()
    return s, ""


def _prepare_scale(scale, scale_path):
    if not isinstance(scale, dict):
        fail_command("SCALE_INVALID", "scale 顶层必须是 JSON 对象",
                     {"path": scale_path})
    raw_dims = scale.get("dimensions")
    if not isinstance(raw_dims, list) or not raw_dims:
        fail_command("SCALE_INVALID", "scale.dimensions 必须是非空数组",
                     {"path": scale_path})
    dims = []
    for d in raw_dims:
        if not isinstance(d, dict) or not d.get("id"):
            fail_command("SCALE_INVALID", "scale 存在缺 id 的维度",
                         {"path": scale_path})
        did = str(d["id"])
        levels = d.get("levels")
        if not isinstance(levels, list) or not levels:
            fail_command("SCALE_INVALID", "维度 %s 缺 levels" % did,
                         {"path": scale_path})
        scores = {}
        for idx, lv in enumerate(levels):
            if not isinstance(lv, dict) or lv.get("grade") is None:
                fail_command("SCALE_INVALID",
                             "维度 %s 的 levels[%d] 缺 grade" % (did, idx),
                             {"path": scale_path})
            g = str(lv["grade"])
            s = lv.get("score")
            if s is not None and not isinstance(s, (int, float)):
                fail_command("SCALE_INVALID",
                             "维度 %s 等级 %s 的 score 非数值" % (did, g),
                             {"path": scale_path})
            scores[g] = s
        # 未显式给 score 的等级：按质量语义序派分（low<moderate<high），
        # 绝不按 levels 列表位置派分——否则把 high 写在第一位的模板会得 0 分（完全反向）。
        unset = [str(lv["grade"]) for lv in levels if scores.get(str(lv["grade"])) is None]
        if unset:
            ranked = sorted(unset, key=lambda g: (_GRADE_RANK.get(g.lower(), 99), g))
            base = max((float(v) for v in scores.values() if v is not None),
                       default=-1.0)
            for i, g in enumerate(ranked):
                scores[g] = base + 1.0 + float(i)
            unknown = [g for g in unset if g.lower() not in _GRADE_RANK]
            if unknown:
                mark_unchecked(env, "scale.scores.%s" % did,
                               "等级 %s 无显式 score 且非标准质量词，"
                               "按名称排序派分（顺序可能影响结果），建议显式给 score"
                               % ",".join(unknown))
        scores = {g: float(v) for g, v in scores.items()}
        w = d.get("weight", 1)
        if not isinstance(w, (int, float)) or w < 0:
            fail_command("SCALE_INVALID", "维度 %s 的 weight 非法" % did,
                         {"path": scale_path})
        dims.append({"id": did, "name": str(d.get("name") or did),
                     "levels": list(scores), "scores": scores,
                     "weight": float(w), "max": max(scores.values())})
    if len({d["id"] for d in dims}) != len(dims):
        fail_command("SCALE_INVALID", "scale 维度 id 重复",
                     {"path": scale_path})
    rules = scale.get("rules") if isinstance(scale.get("rules"), dict) else {}
    bands = rules.get("bands") or rules.get("rating_thresholds")
    if isinstance(bands, dict):  # {"high": 0.8, "moderate": 0.5} -> 列表形态
        bands = [{"rating": k, "min": v} for k, v in bands.items()]
    if not bands:
        bands = [dict(b) for b in _DEFAULT_BANDS]
    bands = sorted([b for b in _as_list(bands)
                    if isinstance(b, dict) and b.get("rating")],
                   key=lambda b: float(b.get("min", 0)), reverse=True)
    if not bands:
        bands = [dict(b) for b in _DEFAULT_BANDS]
    cweight = rules.get("conclusion_weight") \
        if isinstance(rules.get("conclusion_weight"), dict) else {}
    return dims, rules, bands, cweight


def _weight_explanation(rules, cweight):
    """质量等级如何影响结论权重 → metrics.explanation（题面硬性要求）。"""
    parts = []
    if cweight:
        parts.append("质量等级影响结论权重: "
                     + ", ".join("%s→%s" % (k, cweight[k]) for k in sorted(cweight)))
        down = ["%s 研究结论降权 %g" % (r, 1.0 - float(w))
                for r, w in sorted(cweight.items())
                if isinstance(w, (int, float)) and float(w) < 1.0]
        if down:
            parts.append("；".join(down))
    if rules.get("explanation"):
        parts.append(str(rules["explanation"]))
    if not parts:
        parts.append("scale.rules 未声明 conclusion_weight；质量等级仅作描述性报告，"
                     "需人工定义降权规则后方可用于证据综合")
    return "；".join(parts)


def cmd_quality(env, ns):
    """纳入研究逐维度质量评价：逐字引文核验 + 等级合法 + 加权总分 → 等级。"""
    paths = getattr(ns, "paths", None)
    inc_path = getattr(ns, "included", None) or _nth(paths, 0)
    scale_path = getattr(ns, "scale", None) or _nth(paths, 1)
    if not inc_path:
        fail_command("USAGE_ERROR", "quality 需要 --included 纳入研究 JSONL")
    if not scale_path:
        fail_command("USAGE_ERROR", "quality 需要 --scale 质量量表 JSON")

    scale = read_json(scale_path)
    dims, rules, bands, cweight = _prepare_scale(scale, scale_path)
    explanation = _weight_explanation(rules, cweight)

    rows = _read_jsonl(inc_path, "included 纳入研究")
    if not rows:
        fail_command("INPUT_INVALID", "included 为空：没有可评价的纳入研究",
                     {"path": inc_path})
    base = os.path.dirname(os.path.abspath(inc_path))

    text_cache = {}

    def load_text(path):
        if path not in text_cache:
            try:
                with open(path, "r", encoding="utf-8-sig") as fh:
                    text_cache[path] = fh.read()
            except (OSError, UnicodeError):
                text_cache[path] = None
        return text_cache[path]

    max_total = sum(d["max"] * d["weight"] for d in dims)
    studies_out = []
    rating_counts = {"high": 0, "moderate": 0, "low": 0, "unrated": 0}
    n_quotes = n_verbatim = n_ws = 0
    n_quote_bad = n_grade_bad = n_dim_missing = 0

    for lineno, st in rows:
        if not isinstance(st, dict) or not st.get("id"):
            fail_command("INPUT_INVALID",
                         "included 第 %d 行缺 id 字段" % lineno,
                         {"path": inc_path, "line": lineno})
        sid = str(st["id"])
        by_dim = {}
        for it in _as_list(st.get("appraisal") or st.get("appraisals")):
            if isinstance(it, dict):
                did = it.get("dimension") or it.get("dimension_id")
                if did is not None:
                    by_dim.setdefault(str(did), it)
        entry = {"id": sid, "title": st.get("title"),
                 "fulltext": st.get("fulltext"), "dimensions": {}}
        study_ok = True
        total = 0.0
        for d in dims:
            it = by_dim.get(d["id"])
            if it is None:
                n_dim_missing += 1
                add_violation(env, "QUALITY_DIMENSION_MISSING", target=sid,
                              expected="覆盖量表全部维度；缺 %s（%s）"
                                       % (d["id"], d["name"]),
                              actual="缺失", locator="dimensions")
                study_ok = False
                continue
            grade = str(it.get("grade") or "")
            if grade not in d["scores"]:
                n_grade_bad += 1
                add_violation(env, "QUALITY_GRADE_INVALID", target=sid,
                              expected="|".join(d["levels"]),
                              actual=grade, locator=d["id"])
                study_ok = False
                continue
            quote = it.get("evidence_quote")
            locator = it.get("source_locator") or st.get("fulltext") or ""
            verified = None
            if not isinstance(quote, str) or not quote.strip():
                n_quote_bad += 1
                add_violation(env, "QUALITY_QUOTE_NOT_FOUND", target=sid,
                              expected="非空逐字引文 evidence_quote",
                              actual=repr(quote), locator=d["id"])
                study_ok = False
            else:
                fpath, anchor = _split_locator(locator)
                if not fpath:
                    n_quote_bad += 1
                    add_violation(env, "QUALITY_QUOTE_NOT_FOUND", target=sid,
                                  expected="source_locator 给出全文文件路径",
                                  actual="未给出路径", locator=d["id"])
                    study_ok = False
                else:
                    ap = fpath if os.path.isabs(fpath) else os.path.join(base, fpath)
                    text = load_text(ap)
                    n_quotes += 1
                    if text is None:
                        n_quote_bad += 1
                        add_violation(env, "QUALITY_QUOTE_NOT_FOUND", target=sid,
                                      expected="全文文件 %s 存在且可读" % fpath,
                                      actual="文件不存在或不可读",
                                      locator=d["id"])
                        study_ok = False
                    elif quote in text:
                        n_verbatim += 1
                        verified = "verbatim"
                    elif _norm_ws(quote) and _norm_ws(quote) in _norm_ws(text):
                        n_ws += 1  # 空白归一回退（同 syn_tool quote_check）
                        verified = "whitespace_normalized"
                    else:
                        n_quote_bad += 1
                        add_violation(env, "QUALITY_QUOTE_NOT_FOUND", target=sid,
                                      expected="引文逐字存在于 %s%s"
                                               % (fpath, ("#" + anchor) if anchor else ""),
                                      actual=(quote[:80] + ("…" if len(quote) > 80 else "")),
                                      locator=d["id"])
                        study_ok = False
            points = d["scores"][grade]
            weighted = points * d["weight"]
            total += weighted
            entry["dimensions"][d["id"]] = {
                "grade": grade, "points": points, "weight": d["weight"],
                "weighted": weighted, "evidence_quote": quote,
                "source_locator": locator, "quote_verified": verified}
        if study_ok:
            norm = total / max_total if max_total else 0.0
            rating = None
            for b in bands:
                if norm >= float(b.get("min", 0)):
                    rating = str(b["rating"])
                    break
            entry.update(total_score=total, max_total=max_total,
                         normalized=round(norm, 6), rating=rating)
            key = rating if rating in rating_counts else "unrated"
            rating_counts[key] += 1
        else:
            entry.update(total_score=None, max_total=None, normalized=None,
                         rating=None)
            rating_counts["unrated"] += 1
            mark_unchecked(env, "quality:%s" % sid,
                           "存在违例维度，该研究总分与等级未计算")
        studies_out.append(entry)

    report = {"included": os.path.abspath(inc_path),
              "included_sha256": sha256_file(inc_path),
              "scale": os.path.abspath(scale_path),
              "scale_sha256": sha256_file(scale_path),
              "bands": bands,
              "explanation": explanation,
              "ratings": rating_counts,
              "studies": studies_out}
    out_path = _out_path(ns, "quality_report.json")
    _write_json(env, out_path, report)

    env["metrics"]["studies"] = len(studies_out)
    env["metrics"]["appraised"] = (rating_counts["high"]
                                   + rating_counts["moderate"]
                                   + rating_counts["low"])
    env["metrics"]["ratings"] = rating_counts
    env["metrics"]["quotes"] = {"total": n_quotes, "verbatim": n_verbatim,
                                "whitespace_normalized": n_ws}
    env["metrics"]["explanation"] = explanation
    env["summary"] = ("quality: 研究 %d（high=%d moderate=%d low=%d unrated=%d）"
                      " 引文逐字核验 %d/%d"
                      % (len(studies_out), rating_counts["high"],
                         rating_counts["moderate"], rating_counts["low"],
                         rating_counts["unrated"],
                         n_verbatim + n_ws, n_quotes))

    if n_quote_bad:
        env["next_actions"].append(
            "人工定位 %d 条未命中的证据引文（quality_report.json → "
            "studies[].dimensions[].source_locator），修正为全文中的逐字片段后重跑"
            % n_quote_bad)
    if n_grade_bad:
        env["next_actions"].append(
            "修正 %d 处越级 grade 为量表 levels 内取值后重跑 quality" % n_grade_bad)
    if n_dim_missing:
        env["next_actions"].append(
            "补齐 %d 处缺失维度判定后重跑 quality" % n_dim_missing)
    env["next_actions"].append(
        "证据综合时按 metrics.explanation 的降权规则使用质量等级：%s" % explanation)
