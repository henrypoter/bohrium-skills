#!/usr/bin/env python3
"""科研检索工具 v3：去重 / 计数闭合审计 / 双人一致性 / 结果校验 / 增量追踪 / 回放 / 增益对照。纯标准库。

命令:
  dedup     <records.json>        精确键去重 + 近似标题候选合并组（预印本/正式版）
  audit     <result.json>         PRISMA 式计数闭合审计，不闭合返回 1
  agreement <pairs.json>          双人独立标注一致率与 Cohen's kappa，列分歧
  schema    <result.json>         交付契约校验（协议/理由码/依据片段/计数）
  track     <run.json>            订阅追踪：水位快照比对 -> 增量分类 + 提醒合并 + 新快照 + 回放 digest
  replay    <archive.json>        用存档的 run 记录复算增量并核对 digest，不一致返回 1
  gain      <gain.json>           同窗口/同快照/同调度的基础 Agent vs Skill 公平对照指标
"""
import hashlib
import json
import re
import sys
import unicodedata
from datetime import datetime, timezone

STATUSES = {"pass", "issues", "partial", "failed"}
DECISIONS = {"include", "exclude", "maybe"}


def _norm_title(s):
    s = unicodedata.normalize("NFKC", str(s or "")).lower()
    s = re.sub(r"[^\w\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _norm_author(s):
    s = str(s or "").strip()
    if not s:
        return ""
    first = re.split(r"[;,]", s)[0].strip()
    return first.split()[-1].lower() if first else ""


def _exact_key(r):
    doi = (r.get("doi") or "").strip().lower()
    if doi:
        return ("doi", doi)
    arx = (r.get("arxiv") or "").strip().lower()
    if arx:
        return ("arxiv", arx)
    t, a, y = _norm_title(r.get("title")), _norm_author(r.get("authors")), str(r.get("year") or "").strip()
    if t and a and y:
        return ("title", "%s|%s|%s" % (t, a, y))
    return ("title", t) if t else ("none", str(r.get("id", "")))


def _tokens(s):
    return {w for w in _norm_title(s).split() if len(w) > 2}


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def cmd_dedup(path):
    try:
        recs = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "error": "json 解析失败: %s" % e}, ensure_ascii=False))
        return 1
    if isinstance(recs, dict):
        recs = recs.get("records", [])
    groups = {}
    for i, r in enumerate(recs):
        groups.setdefault(_exact_key(r), []).append(r.get("id") or r.get("title", "")[:40])
    exact_dup = [{"key": k[1], "members": ms} for k, ms in groups.items() if len(ms) > 1]

    # 近似候选：不同精确键、同年、标题 Jaccard>=0.55 -> 预印本/正式版候选，交由人工裁决，不自动合并
    near = []
    keys = list(groups)
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            ra = next(r for r in recs if (r.get("id") or r.get("title", "")[:40]) == groups[keys[i]][0])
            rb = next(r for r in recs if (r.get("id") or r.get("title", "")[:40]) == groups[keys[j]][0])
            if str(ra.get("year")) != str(rb.get("year")):
                continue
            sim = _jaccard(_tokens(ra.get("title")), _tokens(rb.get("title")))
            if sim >= 0.55:
                near.append({"a": groups[keys[i]][0], "b": groups[keys[j]][0],
                             "title_jaccard": round(sim, 3),
                             "reason": "标题近似且同年：疑预印本/正式版，需人工确认",
                             "doi_a": ra.get("doi") or "", "doi_b": rb.get("doi") or ""})
    print(json.dumps({"ok": True, "input": len(recs), "unique_exact": len(groups),
                      "exact_duplicate_groups": len(exact_dup), "exact_detail": exact_dup,
                      "near_duplicate_candidates": near}, ensure_ascii=False))
    return 0


def cmd_audit(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    c = d.get("counts") or {}
    scr = d.get("screening") or []
    dec = {k: sum(1 for s in scr if s.get("decision") == k) for k in DECISIONS}
    raw = int(c.get("records_raw") or 0)
    ded = int(c.get("records_dedup") or 0)
    rows, errs = [], []
    rows.append(("raw→dedup", raw, ded, "去重不应增加记录"))
    if ded > raw:
        errs.append("去重后(%d) > 原始(%d)" % (ded, raw))
    rows.append(("dedup→screened", ded, sum(dec.values()), "每条去重后记录都应有判定"))
    if sum(dec.values()) != ded:
        errs.append("筛选合计(%d) != 去重后(%d)" % (sum(dec.values()), ded))
    if (c.get("included") is not None and int(c.get("included")) != dec["include"]):
        errs.append("counts.included(%s) != 实际 include(%d)" % (c.get("included"), dec["include"]))
    # 每条 include/exclude 必须有理由码与依据片段
    for i, s in enumerate(scr):
        if s.get("decision") in ("include", "exclude") and not (s.get("reason_code") and s.get("evidence_snippet")):
            errs.append("screening[%d] 缺理由码或依据片段" % i)
    # 理由码必须在使用字典内，且族别与判定方向一致（I=纳入码，E=排除码）
    rcd = d.get("reason_code_dict") or {}
    for i, s in enumerate(scr):
        rc = s.get("reason_code") or ""
        if rcd and rc and rc not in rcd:
            errs.append("screening[%d] 理由码 %s 不在字典内" % (i, rc))
        dv = s.get("decision")
        if rc[:1].upper() == "I" and dv == "exclude":
            errs.append("screening[%d] 用纳入码 %s 却判 exclude（码族与判定方向矛盾）" % (i, rc))
        if rc[:1].upper() == "E" and dv == "include":
            errs.append("screening[%d] 用排除码 %s 却判 include（码族与判定方向矛盾）" % (i, rc))
    table = [{"step": r[0], "input": r[1], "output": r[2], "note": r[3]} for r in rows]
    print(json.dumps({"ok": not errs, "closure_table": table, "decisions": dec, "errors": errs},
                     ensure_ascii=False))
    return 0 if not errs else 1


def cmd_agreement(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "error": "json 解析失败: %s" % e}, ensure_ascii=False))
        return 1
    pairs = d.get("pairs", d if isinstance(d, list) else [])
    pairs = [p for p in pairs if p.get("a") and p.get("b")]
    n = len(pairs)
    if n == 0:
        print(json.dumps({"ok": False, "error": "无有效 pairs"}, ensure_ascii=False))
        return 1
    agree = sum(1 for p in pairs if p["a"].get("decision") == p["b"].get("decision"))
    po = agree / float(n)
    cats = sorted({p["a"].get("decision") for p in pairs} | {p["b"].get("decision") for p in pairs})
    pe = 0.0
    for k in cats:
        pa = sum(1 for p in pairs if p["a"].get("decision") == k) / float(n)
        pb = sum(1 for p in pairs if p["b"].get("decision") == k) / float(n)
        pe += pa * pb
    kappa = 0.0 if pe == 1 else (po - pe) / (1 - pe)
    # 同为 include 时理由码一致性
    both_inc = [p for p in pairs if p["a"].get("decision") == p["b"].get("decision") == "include"]
    rc_ag = sum(1 for p in both_inc if p["a"].get("reason_code") == p["b"].get("reason_code"))
    disagree = [{"record_id": p.get("record_id"), "a": p["a"], "b": p["b"],
                 "type": "decision" if p["a"].get("decision") != p["b"].get("decision") else "reason_code"}
                for p in pairs
                if p["a"].get("decision") != p["b"].get("decision")
                or (p["a"].get("decision") == p["b"].get("decision") == "include"
                    and p["a"].get("reason_code") != p["b"].get("reason_code"))]
    print(json.dumps({"ok": True, "n": n, "decision_agreement": round(po, 4),
                      "cohen_kappa": round(kappa, 4),
                      "reason_code_agreement_on_includes": round(rc_ag / len(both_inc), 4) if both_inc else None,
                      "disagreements": disagree}, ensure_ascii=False))
    return 0


def cmd_schema(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    if not isinstance(d, dict):
        print(json.dumps({"ok": False, "errors": ["顶层必须是对象"]}, ensure_ascii=False))
        return 1
    errs = []
    for k in ("case_id", "status", "research_question", "queries", "records",
              "screening", "counts", "coverage", "sources", "uncertainty", "change_log"):
        if k not in d:
            errs.append("缺顶层字段 %s" % k)
    if d.get("status") not in STATUSES:
        errs.append("status 非法: %s" % d.get("status"))
    for i, q in enumerate(d.get("queries", [])):
        for k in ("id", "query", "database", "run_date"):
            if k not in q:
                errs.append("queries[%d] 缺 %s" % (i, k))
    for i, r in enumerate(d.get("records", [])):
        for k in ("id", "title", "source"):
            if k not in r:
                errs.append("records[%d] 缺 %s" % (i, k))
    for i, s in enumerate(d.get("screening", [])):
        if s.get("decision") not in DECISIONS:
            errs.append("screening[%d] decision 非法" % i)
        if not s.get("reason_code") or not s.get("evidence_snippet"):
            errs.append("screening[%d] 缺理由码/依据片段" % i)
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, "queries": len(d.get("queries", [])),
                      "records": len(d.get("records", [])),
                      "screening": len(d.get("screening", []))}, ensure_ascii=False))
    return 0


def _parse_ts(s):
    """解析时间戳；无时区视为配置错误（时区错位会整段漏检/重复覆盖，必须显式）。"""
    if not isinstance(s, str) or not s.strip():
        return None, "时间戳为空"
    try:
        dt = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except Exception:
        return None, "时间戳无法解析: %s" % s
    if dt.tzinfo is None:
        return None, "时间戳缺时区（须带 Z 或 ±hh:mm）: %s" % s
    return dt.astimezone(timezone.utc), None


def _all_keys(r):
    """一条记录的全部候选去重键（DOI 与 arXiv 并存时都要比对水位）。"""
    keys = []
    doi = (r.get("doi") or "").strip().lower()
    if doi:
        keys.append("doi:" + doi)
    arx = (r.get("arxiv") or "").strip().lower()
    if arx:
        keys.append("arxiv:" + arx)
    t, a, y = _norm_title(r.get("title")), _norm_author(r.get("authors")), str(r.get("year") or "").strip()
    if t and a and y:
        keys.append("title:%s|%s|%s" % (t, a, y))
    if not keys and t:
        keys.append("title:" + t)
    return keys or ["none:%s" % (r.get("id") or "?")]


def _track_digest(window, classification, alerts):
    canon = {
        "window": {"start": window["_start_utc"], "end": window["_end_utc"]},
        "classification": sorted(
            ({"record_id": c["record_id"], "class": c["class"], "dedup_key": c["dedup_key"]}
             for c in classification),
            key=lambda c: (c["record_id"] or "", c["dedup_key"])),
        "alerts": sorted(
            (a["type"], tuple(a["dedup_keys"]), tuple(a["record_ids"])) for a in alerts),
    }
    blob = json.dumps(canon, sort_keys=True, ensure_ascii=False)
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _run_track(run):
    """执行一次增量追踪；返回 (errors, output)。幂等：同输入必得同 digest，不产生二次推送。"""
    errs = []
    sub = run.get("subscription") or {}
    for k in ("id", "query", "sources", "rule_version"):
        if k not in sub:
            errs.append("subscription 缺 %s（订阅配置不全无法回放）" % k)
    win = run.get("window") or {}
    prev = run.get("previous_snapshot") or {}
    records = run.get("records")
    if not isinstance(records, list):
        errs.append("records 必须是列表")
        records = []
    ws, e = _parse_ts(win.get("start"))
    if e:
        errs.append("window.start %s" % e)
    we, e = _parse_ts(win.get("end"))
    if e:
        errs.append("window.end %s" % e)
    pe, e = _parse_ts(prev.get("window_end"))
    if e:
        errs.append("previous_snapshot.window_end %s" % e)
    if ws and we and ws >= we:
        errs.append("window.start(%s) >= window.end(%s)：窗口非法" % (win.get("start"), win.get("end")))
    if ws and pe and ws != pe:
        errs.append("窗口不连续：本窗起点 %s != 上次窗口终点 %s（断档漏检或重叠重复覆盖，禁止窗口漂移）"
                    % (win.get("start"), prev.get("window_end")))
    if not isinstance(prev.get("seen_keys"), list):
        errs.append("previous_snapshot.seen_keys 必须是列表（水位缺失就无法做增量判定）")
    if errs:
        return errs, None
    win = dict(win, _start_utc=ws.isoformat(), _end_utc=we.isoformat())
    seen = set(prev.get("seen_keys") or [])

    # 记录级日期缺失：不猜日期、不静默当新增，进 unresolved 待补
    ok_records, unresolved = [], []
    for r in records:
        ts, e = _parse_ts(r.get("ingested_at"))
        if e:
            unresolved.append({"record_id": r.get("id"), "reason": "ingested_at %s；不猜日期，待补后下窗重判" % e})
            continue
        ok_records.append(r)

    # 同文多源 / 预印本-正式版：同年且标题 Jaccard>=0.55 并为一组（union-find）
    n = len(ok_records)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(n):
        for j in range(i + 1, n):
            a, b = ok_records[i], ok_records[j]
            if str(a.get("year")) != str(b.get("year")):
                continue
            if _jaccard(_tokens(a.get("title")), _tokens(b.get("title"))) >= 0.55:
                pi, pj = find(i), find(j)
                if pi != pj:
                    parent[pj] = pi
    works = {}
    for i in range(n):
        works.setdefault(find(i), []).append(i)

    classification, alerts = [], []
    for members in sorted(works.values(), key=lambda ms: min(ok_records[m].get("id") or "" for m in ms)):
        recs = [ok_records[m] for m in members]
        keys = sorted({k for r in recs for k in _all_keys(r)})
        primaries = {id(r): _all_keys(r)[0] for r in recs}
        ids = sorted(r.get("id") or "" for r in recs)
        title = recs[0].get("title") or ""
        hit_seen = [k for k in keys if k in seen]
        retracted = any((r.get("status") or "new") == "retracted" for r in recs)
        if retracted:
            cls = "retraction_notice"
            reason = "撤稿/更正记录：单列为撤稿提醒，不并入新发现"
        elif hit_seen and all(primaries[id(r)] in seen for r in recs):
            cls = "duplicate_suppressed"
            reason = "主去重键已在水位中：上次快照已见的纯重抓，压制重复提醒"
        elif hit_seen:
            cls = "version_update"
            reason = "去重键 %s 已在水位中：同一工作的版本更新（如预印本->正式版），不重复当新发现" % ",".join(hit_seen)
        else:
            cls = "new_discovery"
            reason = "全部去重键不在水位中：本窗口新增"
        for r in recs:  # 逐条记主键与分类
            rcls = cls
            rreason = reason
            if cls == "new_discovery" and len(recs) > 1 and r is not recs[0]:
                rcls, rreason = "duplicate_suppressed", "同文多源收录：并入同一条新发现提醒，不重复推送"
            if cls == "version_update" and primaries[id(r)] in seen:
                rcls, rreason = "duplicate_suppressed", "该版本已见于上次快照：压制重复提醒"
            classification.append({"record_id": r.get("id"), "dedup_key": primaries[id(r)],
                                   "class": rcls, "reason": rreason})
        # 提醒合并：同一工作（预印本/正式版/多源）只产生一条提醒；纯重抓不提醒
        if cls in ("retraction_notice", "version_update", "new_discovery"):
            alerts.append({"type": cls, "dedup_keys": keys, "record_ids": ids,
                           "title": title, "reason": reason})
    alerts.sort(key=lambda a: (a["type"], a["dedup_keys"][0]))
    for i, a in enumerate(alerts):
        a["alert_id"] = "A%d" % (i + 1)

    new_keys = sorted(seen | {c["dedup_key"] for c in classification})
    counts = {"fetched": len(records),
              "new_discovery": sum(1 for c in classification if c["class"] == "new_discovery"),
              "version_update": sum(1 for c in classification if c["class"] == "version_update"),
              "retraction_notice": sum(1 for c in classification if c["class"] == "retraction_notice"),
              "duplicate_suppressed": sum(1 for c in classification if c["class"] == "duplicate_suppressed"),
              "unresolved": len(unresolved), "alerts": len(alerts)}
    out = {"ok": True,
           "status_note": "empty_window" if not records and not unresolved else "ok",
           "subscription": sub, "window": {k: v for k, v in win.items() if not k.startswith("_")},
           "previous_snapshot_id": prev.get("id"),
           "counts": counts,
           "classification": sorted(classification, key=lambda c: c["record_id"] or ""),
           "alerts": alerts, "unresolved": unresolved,
           "new_snapshot": {"window_end": win["_end_utc"], "seen_keys": new_keys},
           "replay": {"digest": _track_digest(win, classification, alerts),
                      "algorithm": "sha256 over canonical(window+classification+alerts)"}}
    return [], out


def cmd_track(path):
    try:
        run = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    errs, out = _run_track(run)
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False))
    return 0


def cmd_replay(path):
    """回放：存档 = {"run": <当时输入>, "stored_digest": "sha256:..."}；复算并核对。"""
    try:
        arc = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    run, stored = arc.get("run"), arc.get("stored_digest")
    if not isinstance(run, dict) or not stored:
        print(json.dumps({"ok": False, "errors": ["存档须含 run 与 stored_digest"]}, ensure_ascii=False))
        return 1
    errs, out = _run_track(run)
    if errs:
        print(json.dumps({"ok": False, "errors": ["存档输入本身不合法"] + errs}, ensure_ascii=False))
        return 1
    recomputed = out["replay"]["digest"]
    if recomputed != stored:
        print(json.dumps({"ok": False, "errors": ["回放复算 digest(%s) != 存档(%s)：记录被改动或当时判定有误，增量不可信"
                                                  % (recomputed, stored)],
                          "recomputed": recomputed, "stored": stored}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, "digest": recomputed,
                      "counts": out["counts"], "window": out["window"]}, ensure_ascii=False))
    return 0


def cmd_gain(path):
    """公平对照：同窗口、同快照、同调度才允许比较；否则拒绝计算（自述不算证据）。"""
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"ok": False, "errors": ["json 解析失败: %s" % e]}, ensure_ascii=False))
        return 1
    base, skill = d.get("baseline") or {}, d.get("skill") or {}
    truth = set(d.get("truth_new_keys") or [])
    errs = []
    for side, s in (("baseline", base), ("skill", skill)):
        for k in ("window", "snapshot_id", "schedule", "found_new_keys", "alerts_sent", "manual_checks"):
            if k not in s:
                errs.append("%s 缺 %s" % (side, k))
    if not truth:
        errs.append("truth_new_keys 为空：没有本窗口真值就无法算召回/精确率")
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False))
        return 1
    for k in ("window", "snapshot_id", "schedule"):
        if base.get(k) != skill.get(k):
            print(json.dumps({"ok": False, "errors": ["对照不公平：两侧 %s 不一致（%s vs %s），拒绝计算"
                                                      % (k, json.dumps(base.get(k), ensure_ascii=False),
                                                         json.dumps(skill.get(k), ensure_ascii=False))]},
                             ensure_ascii=False))
            return 1

    def metrics(s):
        found = set(s.get("found_new_keys") or [])
        tp = found & truth
        return {"found": len(found), "true_new_hits": len(tp),
                "recall": round(len(tp) / len(truth), 4),
                "precision": round(len(tp) / len(found), 4) if found else None,
                "alerts_sent": s.get("alerts_sent"), "manual_checks": s.get("manual_checks")}

    mb, ms = metrics(base), metrics(skill)
    out = {"ok": True,
           "fairness": {"window": base["window"], "snapshot_id": base["snapshot_id"], "schedule": base["schedule"]},
           "baseline": mb, "skill": ms,
           "delta": {"recall": round(ms["recall"] - mb["recall"], 4),
                     "precision": (round(ms["precision"] - mb["precision"], 4)
                                   if ms["precision"] is not None and mb["precision"] is not None else None),
                     "alerts_reduction": (mb["alerts_sent"] or 0) - (ms["alerts_sent"] or 0),
                     "manual_checks_saved": (mb["manual_checks"] or 0) - (ms["manual_checks"] or 0)}}
    print(json.dumps(out, ensure_ascii=False))
    return 0


CMDS = {"dedup": cmd_dedup, "audit": cmd_audit, "agreement": cmd_agreement, "schema": cmd_schema,
        "track": cmd_track, "replay": cmd_replay, "gain": cmd_gain}

if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] in CMDS:
        sys.exit(CMDS[sys.argv[1]](sys.argv[2]))
    print(__doc__)
    sys.exit(2)
