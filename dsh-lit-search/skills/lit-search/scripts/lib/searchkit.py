"""S1 筛选与覆盖：screen / rank / coverage / dedup 四个机检命令。纯标准库。

逻辑复用自已验证参考实现：
  - dec-search-q1 search_tool.py：verdict/理由码/稳定排序/逐字引文回原文
  - dec-search-q4 search_tool.py：冻结参考集、逐条命中判定、漏检归因、覆盖率复算、_norm_doi
  - dec-search-q2 search_tool.py：_norm_title/_norm_author/_tokens/_jaccard 去重近似键
差异：不再裸 except/裸 print，输入经 envelope.read_json 读入，命中逐条带 id 入信封。
"""
import difflib
import hashlib
import json
import os
import re
import unicodedata

from .envelope import (FigkitError, add_violation, bind_artifact,  # noqa: F401
                       fail_command, mark_unchecked, read_json)

# ---------------- 模块常量（归一化与模糊阈值在此声明，亦可由输入覆盖） ----------------
VERDICTS = ("include", "pending", "exclude")
MATCH_BASES = ("exact_doi", "fuzzy_title", "manual")
MISS_CLASSES = ("synonym_gap", "field_narrow", "time_window", "source_absent", "id_anomaly")
FUZZY_THRESHOLD = 0.90          # difflib 标题模糊匹配默认阈值
NEAR_TITLE_JACCARD = 0.55       # dedup 近似标题候选（预印本/正式版）阈值，人工裁决
TIE_KEYS = ("id", "title", "year")  # rank 同分时 tie_policy 允许声明的次级排序键
COVERAGE_TOLERANCE = 1e-6
RANK_SCORE_TOLERANCE = 1e-9


# ---------------- 归一化原语（复用 q1/q2/q4） ----------------
def _norm_title(s):
    s = unicodedata.normalize("NFKC", str(s or "")).lower()
    s = re.sub(r"[^\w一-鿿]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _norm_space(s):
    """空白归一（逐字回查用）：NFKC + 折叠空白 + 小写，不改标点。"""
    s = unicodedata.normalize("NFKC", str(s or ""))
    return re.sub(r"\s+", " ", s).strip().lower()


def _norm_doi(v):
    v = str(v or "").strip().lower()
    for p in ("https://doi.org/", "http://doi.org/", "doi.org/", "doi:"):
        if v.startswith(p):
            v = v[len(p):]
    return v.strip()


def _is_normalized_doi(v):
    return bool(v) and _norm_doi(v) == str(v).strip()


def _norm_arxiv(v):
    v = str(v or "").strip().lower()
    for p in ("https://arxiv.org/abs/", "http://arxiv.org/abs/", "arxiv.org/abs/", "arxiv:"):
        if v.startswith(p):
            v = v[len(p):]
    return v.strip()


def _is_normalized_arxiv(v):
    return bool(v) and _norm_arxiv(v) == str(v).strip()


def _first_author_surname(authors):
    """authors 为 str（;/, 分隔）或 list[str] / list[{name}]。"""
    if isinstance(authors, list):
        if not authors:
            return ""
        first = authors[0]
        if isinstance(first, dict):
            first = first.get("name") or ""
        first = str(first or "").strip()
    else:
        first = re.split(r"[;,]", str(authors or ""))[0].strip()
    if not first:
        return ""
    if "," in first:  # "姓, 名" 形式
        first = first.split(",", 1)[0].strip()
    else:
        first = first.split()[-1]
    return first.lower()


def _tokens(s):
    return {w for w in _norm_title(s).split() if len(w) > 2}


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def _title_sim(a, b):
    return difflib.SequenceMatcher(None, _norm_title(a), _norm_title(b)).ratio()


def _year_eq(a, b):
    ya, yb = str(a or "").strip(), str(b or "").strip()
    if not ya or not yb:
        return True  # 年份缺失不阻断匹配，但召回率因此只是估计
    return ya == yb


def _canonical_sha256(obj):
    payload = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _finite_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# ---------------- 输入装载（绝不裸异常，逐条给 id） ----------------
def _require(ns, attr, what):
    path = getattr(ns, attr, None)
    if not path:
        fail_command("INPUT_MISSING", "需要 --%s（%s），未提供" % (attr, what), {"flag": "--" + attr})
    return path


def _require_list(data, path, what):
    if not isinstance(data, list):
        fail_command("INPUT_SHAPE", "%s 必须是 JSON 数组（%s）" % (path, what), {"path": path})
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            fail_command("INPUT_SHAPE", "%s[%d] 必须是对象" % (path, i), {"path": path})
    return data


def _item_id(item, i):
    return str(item.get("id") or item.get("title") or "[%d]" % i)


def _write_out(env, ns):
    """--out 指定时把 env 快照 JSON 写盘并 bind_artifact（自实现，handler 内调用）。"""
    out = getattr(ns, "out", None)
    if not out:
        return
    if os.path.isdir(out):
        out = os.path.join(out, "%s-report.json" % env["command"])
    try:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(env, ensure_ascii=False, indent=2, sort_keys=True))
    except OSError as exc:
        fail_command("OUT_UNWRITABLE", "cannot write %s: %s" % (out, exc), {"path": out})
    bind_artifact(env, out)


# ================= screen =================
def cmd_screen(env, ns):
    """筛选三态校验：verdict 齐备合法、理由码在纳排条件内、引文逐字回查、
    排除必有理由、同题重复必须标 duplicate_of。"""
    cand = _require_list(read_json(_require(ns, "candidates", "候选判定 JSON")), ns.candidates, "候选列表")
    crit = read_json(_require(ns, "criteria", "纳排条件 JSON"))
    if not isinstance(crit, dict) or not isinstance(crit.get("inclusion"), list) \
            or not isinstance(crit.get("exclusion"), list):
        fail_command("INPUT_SHAPE", "%s 必须含 inclusion/exclusion 数组" % ns.criteria,
                     {"path": ns.criteria})
    known_criteria = set()
    for side in ("inclusion", "exclusion"):
        for c in crit[side]:
            if not isinstance(c, dict) or not c.get("id"):
                fail_command("INPUT_SHAPE", "criteria.%s 每条必须有 id" % side, {"path": ns.criteria})
            known_criteria.add(str(c["id"]))

    n_checked = n_reasons = 0
    titles = {}
    for i, item in enumerate(cand):
        rid = _item_id(item, i)
        v = item.get("verdict")
        if v is None or v == "":
            add_violation(env, "VERDICT_MISSING", target=rid,
                          expected="verdict in include|pending|exclude", actual=None)
        elif v not in VERDICTS:
            add_violation(env, "VERDICT_INVALID", target=rid,
                          expected="verdict in include|pending|exclude", actual=v)
        else:
            n_checked += 1
        reasons = item.get("reasons") or []
        if not isinstance(reasons, list):
            fail_command("INPUT_SHAPE", "%s 的 reasons 必须是数组" % rid, {"id": rid})
        abstract_norm = _norm_space(item.get("abstract"))
        for j, reason in enumerate(reasons):
            if not isinstance(reason, dict):
                fail_command("INPUT_SHAPE", "%s reasons[%d] 必须是对象" % (rid, j), {"id": rid})
            n_reasons += 1
            cid = str(reason.get("criterion") or "")
            if cid not in known_criteria:
                add_violation(env, "CRITERION_UNKNOWN", target=rid,
                              expected="criterion in criteria ids", actual=cid or None,
                              criterion=cid)
            quote = reason.get("quote")
            if quote in (None, "") or _norm_space(quote) not in abstract_norm:
                add_violation(env, "REASON_NO_EVIDENCE", target=rid,
                              expected="quote 逐字出现在该候选 abstract（空白归一后）",
                              actual=(str(quote)[:80] if quote not in (None, "") else None),
                              criterion=cid)
        if v == "exclude" and not reasons:
            add_violation(env, "EXCLUDE_NO_REASON", target=rid,
                          expected="verdict=exclude 至少一条 reason", actual="no reasons")
        nt = _norm_title(item.get("title"))
        if nt:
            titles.setdefault(nt, []).append(rid)

    for members in titles.values():
        if len(members) < 2:
            continue
        unflagged = [m for m in members
                     if not next((x.get("duplicate_of") for x in cand if _item_id(x, -1) == m), None)]
        if len(unflagged) > 1:
            add_violation(env, "DUPLICATE_UNFLAGGED", target=";".join(unflagged),
                          expected="同题多条须互相标 duplicate_of", actual="未标记",
                          members=members)

    env["metrics"].update({
        "candidates": len(cand), "verdicts_ok": n_checked, "reasons_checked": n_reasons,
        "criteria_ids": sorted(known_criteria),
        "verdict_counts": {v: sum(1 for x in cand if x.get("verdict") == v) for v in VERDICTS},
    })
    env["summary"] = ("screen: %d candidates, %d violations"
                      % (len(cand), len(env["violations"])))
    env["next_actions"].append(
        "人工复核全部 violation 指向的候选 id：补 verdict/理由或更正引文；"
        "pending 条目需第二人独立判定后方可定稿。")
    _write_out(env, ns)


# ================= rank =================
def cmd_rank(env, ns):
    """排序可复算校验：tie_policy 声明、逐项分解、rank 与 score 降序一致、冻结哈希比对。"""
    ranking = read_json(_require(ns, "ranking", "排序结果 JSON"))
    if not isinstance(ranking, dict) or not isinstance(ranking.get("items"), list):
        fail_command("INPUT_SHAPE", "%s 必须是含 items 数组的对象" % ns.ranking,
                     {"path": ns.ranking})
    items = ranking["items"]
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            fail_command("INPUT_SHAPE", "items[%d] 必须是对象" % i, {"path": ns.ranking})

    tie_policy = str(ranking.get("tie_policy") or "").strip()
    if not tie_policy:
        add_violation(env, "TIE_POLICY_MISSING", target="tie_policy",
                      expected="非空平局策略声明", actual=tie_policy or None)

    ids, order = [], []
    for i, it in enumerate(items):
        rid = str(it.get("id") or "[%d]" % i)
        ids.append(rid)
        if not isinstance(it.get("score_breakdown"), dict) or not it.get("score_breakdown"):
            add_violation(env, "SCORE_NO_BREAKDOWN", target=rid,
                          expected="非空 score_breakdown 对象",
                          actual=type(it.get("score_breakdown")).__name__)
        if not _finite_number(it.get("score")):
            add_violation(env, "RANK_INCONSISTENT", target=rid,
                          expected="score 为数值", actual=it.get("score"))
            continue
        order.append((rid, float(it["score"])))

    # rank 与 score 降序一致；同分按 tie_policy 声明的键
    tie_key = None
    for k in TIE_KEYS:
        if k in tie_policy.lower():
            tie_key = k
            break

    def _sort_key(t):
        rid, score = t
        it = next(x for x in items if str(x.get("id") or "") == rid)
        if tie_key == "year":
            try:
                return (-score, -float(it.get("year") or 0), rid)
            except (TypeError, ValueError):
                return (-score, 0.0, rid)
        if tie_key == "title":
            return (-score, _norm_title(it.get("title")), rid)
        return (-score, rid)

    expected_order = [rid for rid, _ in sorted(order, key=_sort_key)]
    actual_order = [rid for rid, _ in order]
    declared_ranks = {}
    for it in items:
        rid = str(it.get("id") or "")
        if rid:
            declared_ranks[rid] = it.get("rank")
    rank_ok = True
    for pos, rid in enumerate(actual_order, 1):
        exp_rank = expected_order.index(rid) + 1
        act = declared_ranks.get(rid)
        if act is None:
            # 未声明 rank：以数组顺序当 rank
            act = pos
        if act != exp_rank:
            rank_ok = False
            add_violation(env, "RANK_INCONSISTENT", target=rid,
                          expected="rank %d（score 降序%s）" % (exp_rank, ("，同分按 " + tie_policy) if tie_key else ""),
                          actual=act, score=next(s for r, s in order if r == rid))
    # 重复 rank 也算不一致
    rank_vals = [declared_ranks[r] for r in declared_ranks if declared_ranks[r] is not None]
    if rank_ok and len(rank_vals) != len(set(rank_vals)):
        add_violation(env, "RANK_INCONSISTENT", target="rank",
                      expected="rank 互不相同", actual=sorted(rank_vals))

    frozen = ranking.get("frozen_sha256")
    if frozen:
        actual_sha = _canonical_sha256(items)
        env["metrics"]["items_sha256"] = actual_sha
        if str(frozen).lower() != actual_sha:
            add_violation(env, "RANK_UNSTABLE", target="frozen_sha256",
                          expected=actual_sha, actual=frozen,
                          detail="items canonical(sort_keys) sha256 与声明不符，排序输入疑似漂移")

    env["metrics"].update({"items": len(items), "tie_policy": tie_policy or None,
                           "tie_key_used": tie_key, "frozen_declared": bool(frozen)})
    env["summary"] = ("rank: %d items, %d violations" % (len(items), len(env["violations"])))
    env["next_actions"].append(
        "RANK_INCONSISTENT/RANK_UNSTABLE 命中时：重跑排序并重新冻结 frozen_sha256；"
        "同分组在报告中逐条保留 tie_resolution，稳定次序不代表组内科学差异。")
    _write_out(env, ns)


# ================= coverage =================
def cmd_coverage(env, ns):
    """覆盖率闭环：参考集冻结哈希、逐条 hit/miss 判定、漏检分类、覆盖率复算。"""
    ref = read_json(_require(ns, "reference", "冻结参考集 JSON"))
    if not isinstance(ref, dict) or not isinstance(ref.get("items"), list):
        fail_command("INPUT_SHAPE", "%s 必须是含 items 数组的对象" % ns.reference,
                     {"path": ns.reference})
    results = _require_list(read_json(_require(ns, "results", "检索结果 JSON")),
                            ns.results, "检索结果")

    items = ref["items"]
    frozen = ref.get("frozen_sha256")
    if frozen:
        actual_sha = _canonical_sha256(items)
        env["metrics"]["reference_items_sha256"] = actual_sha
        if str(frozen).lower() != actual_sha:
            add_violation(env, "REFSET_NOT_FROZEN", target="frozen_sha256",
                          expected=actual_sha, actual=frozen,
                          detail="参考集 items 与冻结哈希不符，分母不可信")
    else:
        mark_unchecked(env, "reference.frozen_sha256", "未提供冻结哈希，参考集冻结状态无法机检")

    threshold = ref.get("fuzzy_threshold", FUZZY_THRESHOLD)
    if not _finite_number(threshold) or not (0.0 < float(threshold) <= 1.0):
        mark_unchecked(env, "fuzzy_threshold",
                       "阈值 %r 非法或未提供，按默认 %.2f 判定并声明" % (threshold, FUZZY_THRESHOLD))
        threshold = FUZZY_THRESHOLD
    threshold = float(threshold)

    res_by_doi, res_rows = {}, []
    for i, r in enumerate(results):
        rid = str(r.get("id") or "[%d]" % i)
        row = {"id": rid, "title": r.get("title") or "",
               "surname": _first_author_surname(r.get("authors")),
               "year": str(r.get("year") or "").strip()}
        res_rows.append(row)
        d = _norm_doi(r.get("doi"))
        if d:
            res_by_doi.setdefault(d, []).append(rid)

    n_hit = n_miss = 0
    misses = []
    for i, r in enumerate(items):
        if not isinstance(r, dict):
            fail_command("INPUT_SHAPE", "reference.items[%d] 必须是对象" % i, {"path": ns.reference})
        rid = str(r.get("id") or "[%d]" % i)
        d = _norm_doi(r.get("doi"))
        hit = None
        if d and d in res_by_doi:
            hit = res_by_doi[d][0]
        elif d:
            hit = None  # 有 DOI 未精确命中：仍可走模糊兜底
        if hit is None and r.get("title"):
            best_sim, best_id = 0.0, None
            ref_sur = _first_author_surname(r.get("authors"))
            for row in res_rows:
                if not row["title"]:
                    continue
                sim = _title_sim(r["title"], row["title"])
                if sim < threshold:
                    continue
                if ref_sur and row["surname"] and ref_sur != row["surname"]:
                    continue
                if not _year_eq(r.get("year"), row["year"]):
                    continue
                if sim > best_sim:
                    best_sim, best_id = sim, row["id"]
            hit = best_id
        if hit:
            n_hit += 1
        else:
            n_miss += 1
            misses.append((rid, r))

    declared = ref.get("miss_classification") or ref.get("miss_attribution") or {}
    if isinstance(declared, list):
        declared = {str(x.get("id")): x.get("class") or x.get("miss_class")
                    for x in declared if isinstance(x, dict)}
    for rid, r in misses:
        cls = declared.get(rid) or r.get("miss_class")
        if not cls:
            add_violation(env, "MISS_UNCLASSIFIED", target=rid,
                          expected="漏检分类 in " + "|".join(MISS_CLASSES), actual=None)
        elif cls not in MISS_CLASSES:
            add_violation(env, "MISS_UNCLASSIFIED", target=rid,
                          expected="漏检分类 in " + "|".join(MISS_CLASSES), actual=cls)

    total = len(items)
    rate = (n_hit / float(total)) if total else None
    env["metrics"].update({
        "reference_total": total, "hits": n_hit, "misses": n_miss,
        "miss_ids": [m[0] for m in misses],
        "coverage_rate": rate, "fuzzy_threshold": threshold,
    })
    reported = ref.get("coverage_rate")
    if reported is None:
        reported = ref.get("reported_coverage_rate")
    if reported is not None:
        if rate is None:
            add_violation(env, "COVERAGE_MISMATCH", target="coverage_rate",
                          expected="null（空参考集不得报覆盖率）", actual=reported)
        elif not _finite_number(reported) or abs(float(reported) - rate) > COVERAGE_TOLERANCE:
            add_violation(env, "COVERAGE_MISMATCH", target="coverage_rate",
                          expected=rate, actual=reported)
    else:
        mark_unchecked(env, "coverage_rate", "报告未声明 coverage_rate，仅给出实算值 %.4f" % (rate or 0.0))

    env["summary"] = ("coverage: %d/%d hit (rate=%s), %d violations"
                      % (n_hit, total, ("%.4f" % rate) if rate is not None else "null",
                         len(env["violations"])))
    if misses:
        env["next_actions"].append(
            "逐条处理漏检 %s：按 miss 分类执行补检（synonym_gap→扩同义词重写查询；"
            "field_narrow→放宽字段限定；time_window→扩时间窗；source_absent→补来源；"
            "id_anomaly→人工核对标识符），补检后冻结新参考集哈希并复算覆盖率。"
            % [m[0] for m in misses])
    else:
        env["next_actions"].append("参考集全命中；如需增益对照，请与基线在同一冻结参考集上复算。")
    _write_out(env, ns)


# ================= dedup =================
def cmd_dedup(env, ns):
    """去重校验：标识符归一化、归组依据与阈值/合并策略声明、机检漏组。"""
    data = read_json(_require(ns, "records", "记录/去重结果 JSON"))
    if isinstance(data, list):
        records, groups, merge_policy = data, [], {}
    elif isinstance(data, dict):
        records = data.get("records") or []
        groups = data.get("groups") or []
        merge_policy = data.get("merge_policy") or {}
    else:
        fail_command("INPUT_SHAPE", "%s 必须是数组或含 records 的对象" % ns.records,
                     {"path": ns.records})
    if not isinstance(records, list):
        fail_command("INPUT_SHAPE", "records 必须是数组", {"path": ns.records})
    if not isinstance(groups, list):
        fail_command("INPUT_SHAPE", "groups 必须是数组", {"path": ns.records})
    if not isinstance(merge_policy, dict):
        fail_command("INPUT_SHAPE", "merge_policy 必须是对象", {"path": ns.records})
    for i, r in enumerate(records):
        if not isinstance(r, dict):
            fail_command("INPUT_SHAPE", "records[%d] 必须是对象" % i, {"path": ns.records})

    # ① 标识符归一化
    for i, r in enumerate(records):
        rid = _item_id(r, i)
        for field, checker in (("doi", _is_normalized_doi), ("arxiv", _is_normalized_arxiv)):
            v = r.get(field)
            if v and not checker(v):
                add_violation(env, "ID_NOT_NORMALIZED", target=rid,
                              expected="归一化 %s（小写、去 doi.org/arxiv 前缀、去空白）" % field,
                              actual=v, field=field)

    # ② 归组依据
    grouped = set()
    for i, g in enumerate(groups):
        if not isinstance(g, dict):
            fail_command("INPUT_SHAPE", "groups[%d] 必须是对象" % i, {"path": ns.records})
        members = [str(m) for m in (g.get("members") or [])]
        if len(members) < 2:
            mark_unchecked(env, "groups[%d]" % i, "组成员少于 2 条，跳过：%s" % members)
        grouped.update(members)
        basis = str(g.get("basis") or "").strip()
        if basis not in MATCH_BASES:
            add_violation(env, "MATCH_NO_BASIS", target="groups[%d]" % i,
                          expected="basis in " + "|".join(MATCH_BASES),
                          actual=basis or None, members=members)

    # ③ 模糊阈值声明
    threshold = merge_policy.get("fuzzy_threshold", data.get("threshold") if isinstance(data, dict) else None)
    if threshold is None:
        add_violation(env, "FUZZY_NO_THRESHOLD", target="merge_policy.fuzzy_threshold",
                      expected="0<t<=1 的模糊匹配阈值声明", actual=None)
        threshold = FUZZY_THRESHOLD
    elif not _finite_number(threshold) or not (0.0 < float(threshold) <= 1.0):
        add_violation(env, "FUZZY_NO_THRESHOLD", target="merge_policy.fuzzy_threshold",
                      expected="0<t<=1 的数值", actual=threshold)
        threshold = FUZZY_THRESHOLD
    threshold = float(threshold)

    # ④ 字段合并优先级声明（如 published>preprint）
    field_priority = (merge_policy.get("field_priority") or merge_policy.get("source_priority")
                      or merge_policy.get("priority"))
    if not field_priority:
        add_violation(env, "MERGE_POLICY_MISSING", target="merge_policy",
                      expected="字段/来源优先级声明（如 published>preprint）",
                      actual=merge_policy or None)

    # ⑤ 机检漏组：归一化 DOI / arxiv 相同但未归组
    def _grouped_together(ids):
        for g in groups:
            members = {str(m) for m in (g.get("members") or [])}
            if set(ids) <= members:
                return True
        return False

    for field, norm in (("doi", _norm_doi), ("arxiv", _norm_arxiv)):
        by_key = {}
        for i, r in enumerate(records):
            key = norm(r.get(field))
            if key:
                by_key.setdefault(key, []).append(_item_id(r, i))
        for key, ids in by_key.items():
            if len(ids) > 1 and not _grouped_together(ids):
                add_violation(env, "EXACT_DUP_UNGROUPED", target=";".join(ids),
                              expected="归一化 %s 相同的记录须归组" % field,
                              actual="未归组", key="%s:%s" % (field, key))

    # 机检提示（unchecked）：归一化标题+年份相同未归组
    by_ty = {}
    for i, r in enumerate(records):
        nt = _norm_title(r.get("title"))
        if nt:
            by_ty.setdefault((nt, str(r.get("year") or "").strip()), []).append(_item_id(r, i))
    for (nt, year), ids in by_ty.items():
        if len(ids) > 1 and not _grouped_together(ids):
            mark_unchecked(env, ";".join(ids),
                           "归一化标题+年份相同（%s | %s）未归组：需人工确认是否重复/预印本-正式版"
                           % (nt[:60], year or "无年份"))

    # 近似标题候选（阈值 NEAR_TITLE_JACCARD，只提示不判违规，交人工裁决）
    reps = []
    seen_rep = set()
    for i, r in enumerate(records):
        rid = _item_id(r, i)
        key = (_norm_doi(r.get("doi")) or _norm_arxiv(r.get("arxiv"))
               or _norm_title(r.get("title")) or rid)
        if key in seen_rep:
            continue
        seen_rep.add(key)
        reps.append(r)
    for a in range(len(reps)):
        for b in range(a + 1, len(reps)):
            ra, rb = reps[a], reps[b]
            if str(ra.get("year")) != str(rb.get("year")):
                continue
            sim = _jaccard(_tokens(ra.get("title")), _tokens(rb.get("title")))
            if sim >= NEAR_TITLE_JACCARD:
                mark_unchecked(env, "%s vs %s" % (_item_id(ra, a), _item_id(rb, b)),
                               "标题 Jaccard=%.3f 且同年：疑预印本/正式版，需人工确认合并" % sim)

    env["metrics"].update({
        "records": len(records), "groups": len(groups), "grouped_records": len(grouped),
        "fuzzy_threshold": threshold, "field_priority": field_priority or None,
    })
    env["summary"] = ("dedup: %d records, %d groups, %d violations"
                      % (len(records), len(groups), len(env["violations"])))
    env["next_actions"].append(
        "人工处理：ID_NOT_NORMALIZED 条目先做标识符归一化；EXACT_DUP_UNGROUPED 与 unchecked "
        "提示的疑似重复对逐对裁决归组；归组后按 merge_policy 优先级合并字段并留来源。")
    _write_out(env, ns)
