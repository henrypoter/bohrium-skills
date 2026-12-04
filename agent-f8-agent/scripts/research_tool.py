#!/usr/bin/env python3
"""深度研究 Agent 工具：问题拆解 / 拆解树校验 / 检索计划生成与校验 / 结果契约校验 / 增益对照。纯标准库。

  decompose <question.txt> [--out tree.json]   抽取六要素槽位，生成结构化可检索子问题树
  treecheck <tree.json>                        拆解树硬校验：可检索性 / 依赖 DAG / 去重 / 槽位覆盖
  plan <tree.json> [--sources a,b,c]           生成带顺序、来源范围、停止条件的检索计划
  plancheck <plan.json> --tree <tree.json>     计划硬校验：全覆盖 / 拓扑序 / 字段齐 / 无重复检索
  schema <result.json>                         result.json 交付契约校验
  gain <baseline.json> <skill.json>            同输入同权限增益对照（不一致拒绝比较）

所有命令 stdout 输出 JSON；通过退出码 0，失败退出码 1 且 errors[] 带机检错误码。
"""
import json
import os
import re
import sys

VERSION = "1.0.0"

# ---- 六要素槽位：研究对象 / 机制 / 方法 / 时间范围 / 比较关系 / 证据要求 ----
SLOT_PATTERNS = {
    "time_range": [r"(?:19|20)\d{2}\s*[-–—~至到]\s*(?:19|20)\d{2}", r"近\s*\d+\s*年", r"\d+\s*年内"],
    "comparison": [r"相比", r"对比", r"比较", r"差异", r"vs\.?", r"versus"],
    "mechanism": [r"机制", r"通路", r"靶点", r"机理", r"mechanism"],
    "method": [r"随机对照", r"RCT", r"队列", r"病例对照", r"横断面", r"荟萃", r"[Mm]eta", r"系统综述", r"回归"],
    "evidence_requirement": [r"证据强度", r"纳入标准", r"纳排", r"样本量", r"随访", r"终点"],
}
OBJECT_PATTERNS = [
    r"针对(.{2,40}?)在(.{2,30}?)中",
    r"^(.{2,40}?)在(.{2,30}?)中",
    r"关于(.{2,40}?)的",
    r"围绕(.{2,40}?)的",
]
STOPWORDS = {"比较", "分析", "评估", "影响", "并按", "以及", "进行", "研究", "探讨", "基于"}
DEFAULT_EVIDENCE_REQ = {
    "comparison": "效应量与 95% 置信区间，注明研究设计",
    "mechanism": "机制性证据（生理/分子/中间指标），注明直接还是间接证据",
    "evidence_requirement": "纳入标准、样本量、随访时长与终点定义",
    "generic": "来源、年份、研究设计与关键数值",
}


def emit(obj, rc=0):
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    return rc


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def extract_slots(text):
    slots = {}
    for slot, pats in SLOT_PATTERNS.items():
        for pat in pats:
            m = re.search(pat, text)
            if m:
                slots[slot] = m.group(0)
                break
    obj = None
    for pat in OBJECT_PATTERNS:
        m = re.search(pat, text)
        if m:
            obj = m.group(1)
            break
    if obj is None:
        obj = re.split(r"[，。；;：:]", text)[0].strip()[:40]
    slots["object"] = obj
    return slots


def split_clauses(text):
    parts = [p.strip() for p in re.split(r"[；;。]|，(?![^（(]*[）)])", text) if p.strip()]
    return parts


def keywords_of(object_str, clause):
    toks = [t for t in re.split(r"[与和、/]", object_str or "") if t.strip()]
    words = [w for w in re.findall(r"[0-9A-Za-z一-鿿μ%\-]{2,}", clause)
             if w not in STOPWORDS and not re.fullmatch(r"[0-9]+", w)]
    seen, kw = set(), []
    for w in toks + words:
        w = w.strip()
        if w and w not in seen:
            seen.add(w)
            kw.append(w)
    return kw[:6]


def covers_of(clause, first):
    covers = []
    if re.search(r"比较|对比|差异|相比|vs", clause):
        covers.append("comparison")
    if re.search(r"机制|通路|靶点|机理", clause):
        covers.append("mechanism")
    if re.search(r"纳入|纳排|证据强度|样本量|随访|终点", clause):
        covers += ["evidence_requirement", "method"]
    if first:
        covers.append("time_range")
    return sorted(set(covers))


def cmd_decompose(question_path, out_path=None):
    with open(question_path, encoding="utf-8") as fh:
        text = fh.read().strip()
    if not text:
        return emit({"ok": False, "errors": [{"code": "QUESTION_EMPTY"}]}, 1)
    slots = extract_slots(text)
    question_slots = sorted(s for s in SLOT_PATTERNS if s in slots)
    clauses = split_clauses(text)
    actions = [c for c in clauses[1:]] if len(clauses) > 1 else clauses
    if not actions:
        actions = [text]
    subqs = []
    for i, clause in enumerate(actions):
        covers = covers_of(clause, first=(i == 0))
        slot_key = "comparison" if "comparison" in covers else (
            "mechanism" if "mechanism" in covers else (
                "evidence_requirement" if "evidence_requirement" in covers else "generic"))
        subqs.append({
            "id": "SQ%d" % (i + 1),
            "text": clause,
            "object": slots.get("object") or "",
            "keywords": keywords_of(slots.get("object") or "", clause),
            "evidence_requirement": DEFAULT_EVIDENCE_REQ[slot_key],
            "depends_on": [],
            "covers": covers,
        })
    # 依赖规则：机制类子问题依赖第一个比较/事实类子问题；证据评估类依赖其余全部
    if len(subqs) > 1:
        for sq in subqs[1:]:
            if "mechanism" in sq["covers"]:
                sq["depends_on"] = [subqs[0]["id"]]
        for sq in subqs[1:]:
            if "evidence_requirement" in sq["covers"]:
                sq["depends_on"] = [x["id"] for x in subqs if x["id"] != sq["id"]]
    tree = {"tree_version": "dt-%s" % VERSION, "question": text,
            "aspects": slots, "question_slots": question_slots,
            "subquestions": subqs, "tool_version": VERSION}
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(tree, fh, ensure_ascii=False, indent=2)
    return emit(tree, 0)


def topo_order(subqs):
    by_id = {s["id"]: s for s in subqs}
    indeg = {s["id"]: 0 for s in subqs}
    for s in subqs:
        for d in s.get("depends_on", []):
            if d in indeg:
                indeg[s["id"]] += 1
    queue = [s["id"] for s in subqs if indeg[s["id"]] == 0]
    order = []
    while queue:
        nid = queue.pop(0)
        order.append(nid)
        for s in subqs:
            if nid in s.get("depends_on", []) and s["id"] not in order and s["id"] not in queue:
                queue.append(s["id"])
    return order if len(order) == len(subqs) else None


def treecheck_errors(tree):
    errors = []
    subqs = tree.get("subquestions") or []
    if not subqs:
        errors.append({"code": "TREE_EMPTY"})
        return errors, None
    ids = set()
    for sq in subqs:
        sid = sq.get("id", "?")
        ids.add(sid)
        text = (sq.get("text") or "").strip()
        kws = sq.get("keywords") or []
        if len(text) < 6 or text == (tree.get("question") or "").strip() or not kws:
            errors.append({"code": "SUBQUESTION_NOT_SEARCHABLE", "subquestion": sid,
                           "reason": "表层改写或无检索词"})
        if not (sq.get("object") or "").strip() or len(kws) < 2 \
                or not (sq.get("evidence_requirement") or "").strip():
            errors.append({"code": "SUBQUESTION_NOT_SEARCHABLE", "subquestion": sid,
                           "reason": "缺研究对象/检索词/证据要求"})
    for sq in subqs:
        for d in sq.get("depends_on", []):
            if d not in ids:
                errors.append({"code": "DEPENDENCY_UNKNOWN", "subquestion": sq.get("id"), "depends_on": d})
    if topo_order(subqs) is None:
        errors.append({"code": "DEPENDENCY_CYCLE"})
    seen = {}
    for sq in subqs:
        key = tuple(sorted(k.strip().lower() for k in (sq.get("keywords") or [])))
        if key and key in seen:
            errors.append({"code": "DUPLICATE_SCOPE", "subquestions": [seen[key], sq.get("id")],
                           "reason": "两个子问题检索词完全相同，会重复查同一批文献"})
        else:
            seen[key] = sq.get("id")
    covered = set()
    for sq in subqs:
        covered.update(sq.get("covers") or [])
    for slot in tree.get("question_slots") or []:
        if slot not in covered:
            errors.append({"code": "SLOT_UNCOVERED", "slot": slot,
                           "reason": "原问题槽位无任何子问题承接"})
    return errors, subqs


def cmd_treecheck(tree_path):
    tree = load_json(tree_path)
    errors, subqs = treecheck_errors(tree)
    if errors:
        return emit({"ok": False, "errors": errors}, 1)
    return emit({"ok": True, "subquestions": len(subqs), "order": topo_order(subqs)}, 0)


def build_plan(tree, sources):
    subqs = tree["subquestions"]
    order = topo_order(subqs) or [s["id"] for s in subqs]
    by_id = {s["id"]: s for s in subqs}
    steps, step_of = [], {}
    for n, sqid in enumerate(order, 1):
        sq = by_id[sqid]
        sid = "S%d" % n
        step_of[sqid] = sid
        steps.append({
            "step_id": sid,
            "subquestion_id": sqid,
            "query": " ".join(sq.get("keywords") or []),
            "source_range": sources,
            "stop_condition": "证据饱和即停：≥3 条独立来源且结论一致，或连续 2 轮追加检索无新增来源",
            "depends_on": [step_of[d] for d in sq.get("depends_on", []) if d in step_of],
        })
    # 可并行标注：互相（含传递）无依赖的步骤
    def reaches(a, b):
        seen, stack = set(), [a]
        while stack:
            cur = stack.pop()
            if cur == b:
                return True
            for s in steps:
                if s["step_id"] == cur:
                    stack += [d for d in s["depends_on"] if d not in seen]
                    seen.update(s["depends_on"])
        return False
    for i, s1 in enumerate(steps):
        s1["parallelizable_with"] = [s2["step_id"] for s2 in steps
                                     if s2["step_id"] != s1["step_id"]
                                     and not reaches(s1["step_id"], s2["step_id"])
                                     and not reaches(s2["step_id"], s1["step_id"])]
    return {"plan_version": "sp-%s" % VERSION, "sources": sources,
            "stop_rule": "不为低边际收益追加检索；每一步记录检索式与返回数", "steps": steps}


def cmd_plan(tree_path, sources):
    tree = load_json(tree_path)
    errors, _ = treecheck_errors(tree)
    if errors:
        return emit({"ok": False, "errors": errors}, 1)
    return emit(build_plan(tree, sources), 0)


def plancheck_errors(plan, tree):
    errors = []
    steps = plan.get("steps") or []
    tree_ids = [s["id"] for s in (tree.get("subquestions") or [])]
    seen_sq = {}
    for st in steps:
        sqid = st.get("subquestion_id")
        if sqid in seen_sq:
            errors.append({"code": "DUPLICATED_STEP", "subquestion": sqid})
        seen_sq[sqid] = st.get("step_id")
        for f in ("query", "source_range", "stop_condition"):
            if not st.get(f):
                errors.append({"code": "PLAN_FIELD_MISSING", "step": st.get("step_id"), "field": f})
    for sqid in tree_ids:
        if sqid not in seen_sq:
            errors.append({"code": "SUBQUESTION_NOT_PLANNED", "subquestion": sqid})
    position = {st.get("step_id"): i for i, st in enumerate(steps)}
    for st in steps:
        for d in st.get("depends_on", []):
            if d not in position:
                errors.append({"code": "STEP_DEPENDENCY_UNKNOWN", "step": st.get("step_id"), "depends_on": d})
            elif position[d] >= position[st.get("step_id")]:
                errors.append({"code": "PLAN_ORDER_VIOLATION", "step": st.get("step_id"), "depends_on": d,
                               "reason": "前置检索必须排在依赖它的步骤之前"})
    seen_q = {}
    for st in steps:
        key = (re.sub(r"\s+", " ", (st.get("query") or "").strip().lower()),
               tuple(sorted(st.get("source_range") or [])))
        if key in seen_q:
            errors.append({"code": "PLAN_DUPLICATE_QUERY",
                           "steps": [seen_q[key], st.get("step_id")],
                           "reason": "相同检索式+相同来源范围=无边际收益的重复检索"})
        else:
            seen_q[key] = st.get("step_id")
    return errors


def cmd_plancheck(plan_path, tree_path):
    plan, tree = load_json(plan_path), load_json(tree_path)
    errors = plancheck_errors(plan, tree)
    if errors:
        return emit({"ok": False, "errors": errors}, 1)
    return emit({"ok": True, "steps": len(plan.get("steps") or [])}, 0)


STATUS_OK = {"complete", "issues", "partial", "failed"}
KIND_OK = {"fact", "inference", "undetermined"}
POLARITY_OK = {"A", "B", "neutral"}


def schema_errors(r):
    errors = []
    for f in ("case_id", "status", "research_product", "evidence_matrix", "uncertainty",
              "sources", "decomposition_tree", "search_plan", "tool_call_log", "run",
              "unchecked", "change_log"):
        if f not in r:
            errors.append({"code": "SCHEMA_FIELD_MISSING", "field": f})
    if errors:
        return errors
    if r.get("status") not in STATUS_OK:
        errors.append({"code": "SCHEMA_STATUS_INVALID", "status": r.get("status")})
    if not isinstance(r.get("case_id"), str) or not r.get("case_id"):
        errors.append({"code": "SCHEMA_FIELD_MISSING", "field": "case_id"})
    for c in (r.get("research_product") or {}).get("conclusions") or []:
        if c.get("kind") not in KIND_OK:
            errors.append({"code": "CONCLUSION_KIND_INVALID", "conclusion": c.get("id"),
                           "reason": "必须区分材料事实 fact / 合理推断 inference / 无法确定 undetermined"})
        if c.get("kind") != "undetermined" and not c.get("evidence_ids"):
            errors.append({"code": "CONCLUSION_NO_EVIDENCE", "conclusion": c.get("id")})
        if c.get("kind") == "undetermined" and not (c.get("reason") or "").strip():
            errors.append({"code": "UNDETERMINED_NO_REASON", "conclusion": c.get("id")})
    if not ((r.get("research_product") or {}).get("conclusions")):
        errors.append({"code": "SCHEMA_FIELD_MISSING", "field": "research_product.conclusions"})
    for e in r.get("evidence_matrix") or []:
        for f in ("id", "source_file", "locator", "quote", "field", "polarity", "subquestion_id"):
            if f not in e or (f != "quote" and not str(e.get(f, "")).strip()):
                errors.append({"code": "EVIDENCE_FIELD_MISSING", "evidence": e.get("id"), "field": f})
        if e.get("polarity") and e.get("polarity") not in POLARITY_OK:
            errors.append({"code": "EVIDENCE_FIELD_MISSING", "evidence": e.get("id"),
                           "field": "polarity", "reason": "polarity 限 A/B/neutral"})
    u = r.get("uncertainty") or {}
    for f in ("conflicts", "gaps", "undetermined"):
        if f not in u:
            errors.append({"code": "SCHEMA_FIELD_MISSING", "field": "uncertainty." + f})
    if not ((r.get("decomposition_tree") or {}).get("subquestions")):
        errors.append({"code": "SCHEMA_FIELD_MISSING", "field": "decomposition_tree.subquestions"})
    if not ((r.get("search_plan") or {}).get("steps")):
        errors.append({"code": "SCHEMA_FIELD_MISSING", "field": "search_plan.steps"})
    for f in ("skill_version", "tool_version", "python_version", "started_at"):
        if f not in (r.get("run") or {}):
            errors.append({"code": "VERSION_FIELD_MISSING", "field": "run." + f})
    return errors


def cmd_schema(result_path):
    r = load_json(result_path)
    errors = schema_errors(r)
    if errors:
        return emit({"ok": False, "errors": errors}, 1)
    return emit({"ok": True, "case_id": r.get("case_id"), "status": r.get("status")}, 0)


def cmd_gain(base_path, skill_path):
    base, skill = load_json(base_path), load_json(skill_path)
    fair = {"same_case": base.get("case_id") == skill.get("case_id"),
            "same_snapshot": (base.get("lineage") or {}).get("snapshot")
            and (base.get("lineage") or {}).get("snapshot") == (skill.get("lineage") or {}).get("snapshot")}
    if not all(fair.values()):
        return emit({"ok": False, "error": "GAIN_UNFAIR_COMPARISON", "fair": fair,
                     "reason": "case_id 与输入快照不一致，拒绝比较"}, 1)
    metrics = {}
    for k, sv in (skill.get("metrics") or {}).items():
        bv = (base.get("metrics") or {}).get(k)
        if isinstance(sv, (int, float)) and isinstance(bv, (int, float)):
            metrics[k] = {"baseline": bv, "skill": sv, "delta": round(sv - bv, 6)}
    block = {"measured_by": "python3 scripts/research_tool.py gain baseline.json result.json",
             "fair": fair, "metrics": metrics}
    return emit({"ok": True, "fair": fair, "metrics": metrics, "result_gain_block": block}, 0)


def main(argv):
    if len(argv) < 2:
        return emit({"ok": False, "error": __doc__}, 2)
    cmd, args = argv[1], argv[2:]
    if cmd == "decompose":
        out = args[args.index("--out") + 1] if "--out" in args else None
        pos = [a for a in args if not a.startswith("--") and a != out]
        return cmd_decompose(pos[0], out)
    if cmd == "treecheck":
        return cmd_treecheck(args[0])
    if cmd == "plan":
        sources = ["pubmed", "arxiv", "cnki"]
        if "--sources" in args:
            sources = args[args.index("--sources") + 1].split(",")
        return cmd_plan(args[0], sources)
    if cmd == "plancheck":
        tree = args[args.index("--tree") + 1]
        return cmd_plancheck(args[0], tree)
    if cmd == "schema":
        return cmd_schema(args[0])
    if cmd == "gain":
        return cmd_gain(args[0], args[1])
    return emit({"ok": False, "error": "unknown command: " + cmd}, 2)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
