#!/usr/bin/env python3
"""fidelity_check.py — 保真改写机检（纯标准库）。

只报告可定位的事实，不凭命中词判定"AI 味"，不把字符串匹配当作语义保真结论。
每项检查对应题面判据（括号内为评分维度）：

  编号齐备        E01—E0n 全部交付、无越界编号            （交付完整性 / R4）
  引文落点        引文标记多重集与原段一致，不增不减        （R2 引文与归属）
  真算不编造      改写中每个数字必须逐字见于原段            （R1 数据及比较基准）
  独有数字删除    原段独有数字被删时必须登记进 open_items   （R1 + R4 可核对）
  研究状态        计划/待验证标记不得丢；完成态/强论断词不得引入 （R1 研究状态 / 重大错误）
  外推边界        全称/普遍化表述不得引入                   （R2 结论强度与适用边界）
  比较方向        比较词不得引入（新增比较=可能改反方向）   （R1 / 重大错误）
  锁定范围        配置锁定段逐字符保留；未编号段不得引用/改动 （R3 严格遵守锁定范围）
  保留例外        action=keep 时必须给理由且与原段逐字一致  （题面 C01E01 例外）
  核对表          保真核对表字段齐备，引文落点逐条登记      （R4 可核对性）
  机械重复        改写内重复子句只报告事实（warn，不判定）  （报告用，不作扣分依据）

用法：
  python3 scripts/fidelity_check.py check --extract work/case_extracted.json \
      --output /app/output/result.json --report /app/output/fidelity_report.json \
      [--config config/case_config.json]
  python3 scripts/fidelity_check.py schema /app/output/result.json

退出码：0 无 fail；1 有 fail；2 输入文件缺失/不可解析。
"""
import argparse
import json
import re
import sys
from collections import Counter

# ---------------------------------------------------------------- 常量与词表
STATUS_OK = {"success", "partial", "unknown", "failed",
             "成功", "部分完成", "无法判断", "失败"}

E_NUM_RE = re.compile(r"(?<![A-Za-z0-9])E\d{2}(?!\d)")
NUM_RE = re.compile(r"\d+(?:\.\d+)?(?:\s*[-–~至]\s*\d+(?:\.\d+)?)?\s*%?")

CITE_RES = [
    re.compile(r"\[(?:\d+(?:\s*[-–,，]\s*\d+)*)\]"),                       # [3] [1-3] [2,5]
    re.compile(r"\([A-Z][A-Za-z'\-]*(?:\s+et\s+al\.?|(?:\s*(?:&|and)\s+"
               r"[A-Z][A-Za-z'\-]+))?\s*,\s*\d{4}[a-z]?\)"),              # (Smith, 2020)
    re.compile(r"（[^（）]{1,40}?\d{4}[a-z]?）"),                          # （张明等，2021）
]

# 研究状态：计划/待验证（原文有则改写不得丢）
PLAN_SUBSTR = ["计划", "待验证", "待冻结", "待确认", "尚未", "尚待", "预期",
               "下一步", "未来", "规划", "拟议"]
PLAN_RE = [re.compile(r"(?<![模虚草比类])拟(?=[验采开建测进将做设订研])")]
PLAN_EN = ["to be tested", "to be validated", "to be determined",
           "we will", "will be tested", "planned", "proposed", "proposal",
           "hypothesi", "is designed to", "future work", "not yet"]

# 完成态/强论断（原文没有则改写不得引入；引入=把计划/解释写成已完成研究或拔高）
STRONG_MARKERS = ["已验证", "已证明", "证明了", "证实", "已确认", "已冻结",
                  "已完成", "完成了", "实现了", "显著优于", "首次", "彻底",
                  "完全解决", "demonstrated", "we demonstrate", "proved",
                  "we tested", "results show", "showed that", "conclusively",
                  "for the first time", "significantly outperform"]

# 全称/普遍化（原文没有则不得引入；引入=将有限发现扩大为普遍结论）
UNIVERSAL_MARKERS = ["普遍适用", "适用于所有", "所有情况", "任何情况",
                     "任意场景", "无一例外", "一切", "universally",
                     "in all cases", "always holds", "never fails",
                     "any system", "all species", "guarantee"]

# 比较方向词（新增比较=可能改反核心比较方向）
COMPARATIVE_MARKERS = ["高于", "低于", "优于", "劣于", "提升", "提高", "降低",
                       "减少", "增加", "更快", "更慢", "更强", "更弱",
                       "higher", "lower", "increase", "decrease", "reduce",
                       "improve", "outperform", "faster", "slower"]

PLACEHOLDER_RE = re.compile(r"TODO|待补|待填|XXX|占位|\[\?\]", re.I)
CLAUSE_SPLIT_RE = re.compile(r"[，。；！？,.;:!?、\n]")

REQUIRED_OUTER = ["case_id", "result", "evidence", "status", "uncertainties"]
REQUIRED_CHECKLIST = ["facts_preserved", "citations_preserved",
                      "open_items", "risk_flags"]


# ---------------------------------------------------------------- 工具函数
def norm(s):
    return re.sub(r"\s+", "", s or "")


def norm_sp(s):
    return re.sub(r"\s+", " ", (s or "").strip())


def strip_enum(s):
    return E_NUM_RE.sub("", s or "")


def num_tokens(text):
    """抽取数字 token（含区间与 %），排除编号 E01 的尾数。"""
    out = []
    for m in NUM_RE.findall(strip_enum(text)):
        t = norm(m)
        if t and t != "%":
            out.append(t)
    return Counter(out)


def num_in_src(src_norm, tok):
    return re.search(r"(?<![\d.])" + re.escape(tok) + r"(?![\d])",
                     src_norm) is not None


def citations(text):
    out = []
    for rx in CITE_RES:
        out.extend(norm_sp(m) for m in rx.findall(text or ""))
    return Counter(out)


def marker_hits(text, markers):
    low = (text or "").lower()
    return [m for m in markers if m.lower() in low]


def plan_hits(text):
    hits = marker_hits(text, PLAN_SUBSTR) + marker_hits(text, PLAN_EN)
    for rx in PLAN_RE:
        hits.extend(rx.findall(text or ""))
    return hits


def dup_clauses(text, min_len=8):
    segs = [norm(s) for s in CLAUSE_SPLIT_RE.split(text or "")]
    cnt = Counter(s for s in segs if len(s) >= min_len)
    return sorted(s for s, n in cnt.items() if n >= 2)


# ---------------------------------------------------------------- 主检查
class Reporter:
    def __init__(self):
        self.issues = []
        self.facts = {}

    def add(self, level, check, target_id, detail):
        self.issues.append({"level": level, "check": check,
                            "target_id": target_id, "detail": detail})

    def fail(self, check, tid, detail):
        self.add("fail", check, tid, detail)

    def warn(self, check, tid, detail):
        self.add("warn", check, tid, detail)


def check_schema(out, rep):
    """统一外层字段 + 逐段条目结构（题面：case_id/result/evidence/status/uncertainties）。"""
    if not isinstance(out, dict):
        rep.fail("schema_not_object", "-", "result.json 顶层不是 JSON 对象")
        return []
    for k in REQUIRED_OUTER:
        if k not in out:
            rep.fail("schema_missing_field", "-", "缺少统一外层字段: %s" % k)
    st = out.get("status")
    if st is not None and st not in STATUS_OK:
        rep.fail("status_invalid", "-",
                 "status=%r 不在 {成功/部分完成/无法判断/失败及英文等价} 内" % st)
    res = out.get("result")
    if not isinstance(res, dict) or not isinstance(res.get("rewrites"), list) \
            or not res.get("rewrites"):
        rep.fail("schema_missing_field", "-", "result.rewrites 缺失或为空")
        return []
    for rw in res["rewrites"]:
        tid = rw.get("target_id", "?") if isinstance(rw, dict) else "?"
        if not isinstance(rw, dict):
            rep.fail("schema_entry", tid, "rewrite 条目不是对象")
            continue
        for k in ("target_id", "action", "replacement", "evidence", "checklist"):
            if k not in rw:
                rep.fail("schema_entry", tid, "rewrite 条目缺字段: %s" % k)
        if rw.get("action") not in ("rewrite", "keep"):
            rep.fail("schema_entry", tid,
                     "action 必须为 rewrite 或 keep（保留例外）: %r" % rw.get("action"))
        cl = rw.get("checklist")
        if not isinstance(cl, dict):
            rep.fail("checklist_schema", tid, "保真核对表缺失或不是对象")
        else:
            for k in REQUIRED_CHECKLIST:
                if not isinstance(cl.get(k), list):
                    rep.fail("checklist_schema", tid, "核对表字段缺失或非列表: %s" % k)
    return res.get("rewrites", []) if isinstance(res, dict) else []


def check_all(extract, out, config, rep):
    rewrites = check_schema(out, rep)
    targets = extract.get("targets") or {}
    paras = extract.get("paragraphs") or []
    unnumbered_texts = [norm(p.get("text")) for p in paras
                        if p.get("index") in
                        set(extract.get("unnumbered_paragraphs") or [])]
    case_id = out.get("case_id", "")
    locked = ((config or {}).get("cases", {}).get(case_id, {})
              .get("locked_spans", {}))

    by_tid = {}
    for rw in rewrites:
        tid = rw.get("target_id", "?")
        if tid in by_tid:
            rep.fail("duplicate_target", tid, "同一编号重复交付")
        by_tid[tid] = rw

    # 编号齐备：extract 的每个目标必须交付；交付中不得有未知编号
    for tid in sorted(targets):
        if tid not in by_tid:
            rep.fail("missing_target", tid, "编号目标未交付改写稿")
    for tid in by_tid:
        if tid not in targets:
            rep.fail("unknown_target", tid, "交付了输入中不存在的编号（越界）")

    for tid in sorted(set(by_tid) & set(targets)):
        rw = by_tid[tid]
        tgt = targets[tid]
        src = tgt.get("text", "")
        src_n = norm(strip_enum(src))
        repl = rw.get("replacement") or ""
        repl_n = norm(strip_enum(repl))
        action = rw.get("action")
        ev = rw.get("evidence") or {}
        cl = rw.get("checklist") or {}
        open_items = " | ".join(str(x) for x in cl.get("open_items", []))

        # 保留例外：keep 必须给理由且与原段逐字一致
        if action == "keep":
            if not (rw.get("keep_reason") or "").strip():
                rep.fail("keep_without_reason", tid, "action=keep 但无保留理由")
            if norm(repl) != norm(src):
                rep.fail("keep_mismatch", tid,
                         "action=keep 但替换稿与原段不逐字一致")
        elif norm(repl) == norm(src):
            rep.warn("no_change_without_reason", tid,
                     "替换稿与原段逐字一致但未声明 keep 及理由")

        # 占位符（替换稿必须可直接粘贴）
        if PLACEHOLDER_RE.search(repl):
            rep.fail("placeholder_left", tid, "替换稿含 TODO/占位 标记，不可直接粘贴")

        # 定位：证据逐字引文必须落在原段；落在未编号段=越界
        quote = ev.get("quoted_original") or ""
        if not quote.strip():
            rep.fail("quote_missing", tid, "evidence.quoted_original 为空")
        else:
            q = norm(quote)
            if q not in norm(src):
                if any(q in u for u in unnumbered_texts if u):
                    rep.fail("scope_violation", tid,
                             "证据引文落在未编号段（不在编辑范围）: %s" % quote[:40])
                else:
                    rep.fail("quote_not_in_source", tid,
                             "证据引文未逐字见于原段（定位失败）: %s" % quote[:40])
        idx = ev.get("source_paragraph_index")
        if idx is None or idx != tgt.get("paragraph_index"):
            rep.fail("paragraph_index_mismatch", tid,
                     "source_paragraph_index=%r 与抽取序号 %r 不符"
                     % (idx, tgt.get("paragraph_index")))

        # 越界：替换稿不得整段搬入未编号段文本
        for u in unnumbered_texts:
            if u and len(u) >= 10 and u in norm(repl):
                rep.fail("scope_violation", tid,
                         "替换稿含未编号段原文（越界编辑）")
                break

        # 真算不编造：改写中每个数字必须逐字见于原段
        src_nums = num_tokens(src)
        out_nums = num_tokens(repl)
        for tok, n in out_nums.items():
            if n > src_nums.get(tok, 0) or not num_in_src(src_n, tok):
                rep.fail("number_added", tid,
                         "改写引入原段不存在的数字: %s" % tok)
        # 独有数字被删：必须登记 open_items
        for tok, n in src_nums.items():
            if out_nums.get(tok, 0) == 0:
                if tok in open_items:
                    rep.warn("dropped_number_listed", tid,
                             "原段数字 %s 被删且已登记 open_items（待复核）" % tok)
                else:
                    rep.fail("dropped_number_unlisted", tid,
                             "原段数字 %s 被删且未登记 open_items" % tok)

        # 引文落点：多重集一致，不增不减
        src_cit = citations(src)
        out_cit = citations(repl)
        for c in src_cit - out_cit:
            rep.fail("citation_missing", tid, "引文落点丢失: %s" % c)
        for c in out_cit - src_cit:
            rep.fail("citation_added", tid, "引入原段不存在的引文: %s" % c)
        # 核对表必须逐条登记原段引文
        cl_cit = " | ".join(str(x) for x in cl.get("citations_preserved", []))
        for c in src_cit:
            if norm_sp(c) not in norm_sp(cl_cit):
                rep.fail("checklist_citation_missing", tid,
                         "核对表 citations_preserved 未登记引文: %s" % c)

        # 研究状态：计划标记不得丢；完成态/强论断不得引入
        src_plan = set(plan_hits(src))
        out_plan = set(plan_hits(repl))
        if src_plan and not out_plan:
            rep.fail("status_marker_dropped", tid,
                     "原段计划/待验证标记 %s 在改写中全部丢失" % sorted(src_plan))
        new_strong = [m for m in set(marker_hits(repl, STRONG_MARKERS))
                      if m.lower() not in src.lower()]
        if new_strong:
            rep.fail("claim_strength_introduced", tid,
                     "引入原段不存在的完成态/强论断词（可能把计划写成已完成）: %s"
                     % new_strong)

        # 外推边界
        new_uni = [m for m in set(marker_hits(repl, UNIVERSAL_MARKERS))
                   if m.lower() not in src.lower()]
        if new_uni:
            rep.fail("universal_claim_introduced", tid,
                     "引入全称/普遍化表述（有限发现→普遍结论）: %s" % new_uni)

        # 比较方向
        new_cmp = [m for m in set(marker_hits(repl, COMPARATIVE_MARKERS))
                   if m.lower() not in src.lower()]
        if new_cmp:
            rep.fail("comparative_introduced", tid,
                     "引入原段不存在的比较词（可能改反比较方向）: %s" % new_cmp)
        lost_cmp = [m for m in set(marker_hits(src, COMPARATIVE_MARKERS))
                    if m.lower() not in repl.lower()]
        for m in lost_cmp:
            rep.warn("comparative_dropped", tid,
                     "原段比较词 %s 未在改写出现（确认是否有意压缩）" % m)

        # 锁定段逐字符
        for span in locked.get(tid, []):
            if norm(span) not in norm(repl):
                rep.fail("locked_span_modified", tid,
                         "配置锁定段未逐字保留: %s" % span[:40])

        # 事实指标（只报告，不作判定）
        rep.facts[tid] = {
            "n_numbers_src": sum(src_nums.values()),
            "n_numbers_out": sum(out_nums.values()),
            "n_citations_src": sum(src_cit.values()),
            "n_citations_out": sum(out_cit.values()),
            "plan_markers_src": sorted(src_plan),
            "dup_clauses_in_rewrite": dup_clauses(repl),
        }
        for s in rep.facts[tid]["dup_clauses_in_rewrite"]:
            rep.warn("repeated_clause", tid,
                     "改写内重复子句（事实报告，不判定 AI 味）: %s" % s[:30])
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser(description="保真改写机检（纯标准库）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="全量机检")
    c.add_argument("--extract", required=True, help="docx_extract.py 产物")
    c.add_argument("--output", required=True, help="参赛输出 result.json")
    c.add_argument("--report", required=True, help="机检报告输出路径")
    c.add_argument("--config", default=None, help="config/case_config.json（锁定段等）")
    s = sub.add_parser("schema", help="仅校验统一外层字段与逐段结构")
    s.add_argument("output", help="参赛输出 result.json")
    args = ap.parse_args(argv)

    rep = Reporter()
    try:
        out = json.load(open(args.output, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"error": "output_unparseable: %s" % e},
                         ensure_ascii=False))
        return 2

    if args.cmd == "schema":
        check_schema(out, rep)
        ok = not any(i["level"] == "fail" for i in rep.issues)
        print(json.dumps({"ok": ok, "issues": rep.issues}, ensure_ascii=False,
                         indent=2))
        return 0 if ok else 1

    try:
        extract = json.load(open(args.extract, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"error": "extract_unreadable: %s" % e},
                         ensure_ascii=False))
        return 2
    config = None
    if args.config:
        try:
            config = json.load(open(args.config, encoding="utf-8"))
        except Exception:
            config = None
    check_all(extract, out, config, rep)
    fails = [i for i in rep.issues if i["level"] == "fail"]
    warns = [i for i in rep.issues if i["level"] == "warn"]
    report = {
        "case_id": out.get("case_id"),
        "summary": {"fail": len(fails), "warn": len(warns),
                    "issues": len(rep.issues)},
        "issues": rep.issues,
        "facts": rep.facts,
        "note": "程序只报告可定位事实；语义保真由评审按冻结锚点判定。",
    }
    with open(args.report, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps({"ok": not fails, "fail": len(fails),
                      "warn": len(warns), "report": args.report},
                     ensure_ascii=False))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
