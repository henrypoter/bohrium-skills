#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""query.py — lit-research R1：问题结构化与检索规划内核（纯 Python 3 标准库）。

命令（签名固定 (env, ns)，就地填 env，绝不 finalize/exit）：
  decompose  研究问题文本 → 六要素槽位抽取 + 子问题清单 + 依赖 DAG（拓扑校验、
             去重）+ 槽位覆盖核对 → plan.json
  plan       decompose 产物 → 布尔检索式（括号/大小写/字段前缀校验、同义词 OR
             展开、时间/语言限制子句）+ 拓扑调度（前置/可并行）+ 每子问题停止
             条件 + 同 query 去重 → search_plan.json

复用来源：bohrium/competition-p5/dec-research-q1/submission/scripts/research_tool.py
的 decompose / treecheck / plan / plancheck（36/36 bench）：六要素槽位正则、
子问题依赖规则、Kahn 拓扑排序、重复检索去重、可并行标注，按 litkit 信封契约
（envelope.py）重构。

铁律：
  1. 纯标准库（json / re / os）。禁第三方、禁网络。
  2. 绝不裸异常：破损 JSON / 缺文件 / 超大输入（>16MiB）→ FigkitError 或
     mark_unchecked；信封出口保证 exit 2 且无 traceback。
  3. 判断可解释：每个槽位判定的命中词/正则/span 作为 locator 写入 metrics。
  4. 出现违例时 env['next_actions'] 写人工接管步骤。
"""
import json
import os
import re

try:  # 包内引用（litkit 引擎）
    from .envelope import (FigkitError, add_violation, mark_unchecked,
                           fail_command, read_json, bind_artifact, sha256_file)
except ImportError:  # 允许脱离包上下文直接调试
    from envelope import (FigkitError, add_violation, mark_unchecked,
                          fail_command, read_json, bind_artifact, sha256_file)

MODULE_VERSION = "1.0.0"
MAX_BYTES = 16 * 1024 * 1024  # 16 MiB 大文本上限
SLOTS = ["object", "mechanism", "method", "timeframe", "comparison", "evidence"]

# ---- 六要素槽位词表/正则（顺序即优先级，首个命中即采信）----
SLOT_PATTERNS = {
    "timeframe": [
        r"(?:19|20)\d{2}\s*[-–—~至到]\s*(?:19|20)\d{2}",
        r"(?:19|20)\d{2}\s*年以来",
        r"近\s*\d+\s*年",
        r"\d+\s*年内",
    ],
    "comparison": [
        r"相比", r"对比", r"较之", r"优于", r"劣于", r"差异", r"比较",
        r"\bvs\.?\b", r"\bversus\b", r"\bcompared\s+(?:to|with)\b",
    ],
    "mechanism": [
        r"通过", r"经由", r"介导", r"机制", r"通路", r"靶点", r"机理",
        r"\bvia\b", r"\bthrough\b", r"\bhow\b", r"\bmechanism\b", r"\bpathway\b",
    ],
    "method": [
        r"随机对照试验", r"队列研究", r"病例对照", r"横断面", r"回归分析",
        r"荟萃分析", r"[Mm]eta[- ]?分析", r"系统综述", r"孟德尔随机化",
        r"倾向评分", r"问卷调查", r"访谈",
        r"\bsystematic review\b", r"\bcohort\b", r"\brandomi[sz]ed\b",
    ],
    "evidence": [
        r"\bRCT\b", r"随机对照", r"\bmeta\b", r"荟萃", r"系统综述", r"队列",
        r"双盲", r"多中心", r"真实世界", r"循证", r"指南", r"共识",
        r"\bevidence\b", r"\bGRADE\b",
    ],
}
# 研究对象：名词短语启发式（中文介词框架优先，英文 effect-of/on、X vs Y 兜底）
OBJECT_PATTERNS = [
    r"对(.{2,40}?)的",
    r"针对(.{2,40}?)[的在，,]",
    r"^(.{2,40}?)在(.{2,30}?)中",
    r"关于(.{2,40}?)的",
    r"围绕(.{2,40}?)的",
    r"[Ee]ffect\s+of\s+(.+?)\s+on",
    r"(.{2,60}?)\s+(?:vs\.?|versus)\s+",
]
# 机制/比较的上下文捕获（供子问题措辞与检索词提取）
MECHANISM_CAPTURE = (r"(?:通过|经由|介导|\bvia\b|\bthrough\b)\s*"
                     r"([0-9A-Za-z一-鿿\-/]{1,25}?)\s*"
                     r"(?:通路|机制|途径|机理|pathway|mechanism)")
COMPARISON_CAPTURE = (r"(?:相比|对比|较之|优于|劣于|versus|vs\.?|"
                      r"compared\s+(?:to|with))\s*"
                      r"([0-9A-Za-z一-鿿\-/（）()]{1,20}?)\s*(?=[，,。；;、]|$)")
STOPWORDS = {"比较", "分析", "评估", "影响", "并按", "以及", "进行", "研究",
             "探讨", "基于", "梳理", "阐明", "核查", "限定", "检索"}

# ---- 检索式常量 ----
FIELD_PREFIXES = {"TI", "AB", "TS", "AU", "AK", "KW", "PY", "LA", "SO", "DO", "DT"}
LANGUAGE_FILTER = 'LA=("English" OR "Chinese")'
DEFAULT_MAX_RESULTS = 50
DEFAULT_STOP = {
    "max_results": DEFAULT_MAX_RESULTS,
    "marginal_benefit_stop": "连续 2 轮检索新增相关结果占比 <10% 即停止该子问题检索",
    "saturation": "≥3 条独立高质量来源结论一致即判证据饱和",
}
# 同义词表（OR 展开；ASCII 键一律小写存储，查询时 term.lower() 回退匹配）
SYNONYMS = {
    "免疫检查点抑制剂": ["immune checkpoint inhibitor", "ICI", "immune checkpoint blockade"],
    "非小细胞肺癌": ["non-small cell lung cancer", "NSCLC"],
    "pd-1": ["programmed cell death protein 1", "programmed death-1"],
    "pd-l1": ["programmed death-ligand 1"],
    "rct": ["randomized controlled trial", "randomised controlled trial"],
    "随机对照试验": ["randomized controlled trial", "RCT"],
    "随机对照": ["randomized controlled trial", "RCT"],
    "荟萃分析": ["meta-analysis", "pooled analysis"],
    "荟萃": ["meta-analysis"],
    "meta分析": ["meta-analysis"],
    "系统综述": ["systematic review"],
    "队列": ["cohort study"],
    "队列研究": ["cohort study"],
    "传统化疗": ["conventional chemotherapy", "chemotherapy"],
    "化疗": ["chemotherapy"],
    "pfs": ["progression-free survival"],
    "os": ["overall survival"],
    "双盲": ["double-blind"],
    "多中心": ["multicenter", "multicentre"],
}


# ================================================================ 输入守卫

def _read_text(path):
    """读问题文本；缺文件/不可读/超大/非 UTF-8 → FigkitError（exit 2，干净信封）。"""
    if not path or not os.path.exists(path):
        fail_command("INPUT_NOT_FOUND",
                     "question file does not exist: %s" % path, {"path": path})
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot stat %s: %s" % (path, exc),
                     {"path": path})
    if size > MAX_BYTES:
        fail_command("INPUT_TOO_LARGE",
                     "%s is %.1f MiB, over the 16 MiB limit"
                     % (path, size / 1048576.0),
                     {"path": path, "bytes": size, "limit": MAX_BYTES})
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (path, exc),
                     {"path": path})
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        fail_command("ENCODING_UNKNOWN", "%s is not valid UTF-8" % path,
                     {"path": path})


def _check_size(path):
    try:
        if os.path.getsize(path) > MAX_BYTES:
            fail_command("INPUT_TOO_LARGE",
                         "%s is over the 16 MiB limit" % path, {"path": path})
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot stat %s: %s" % (path, exc),
                     {"path": path})


def _write_json(path, payload):
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        fail_command("FILE_UNWRITABLE", "cannot write %s: %s" % (path, exc),
                     {"path": path})


# ================================================================ 槽位抽取

def _first_match(patterns, text):
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            return {"value": m.group(0).strip(),
                    "locator": {"pattern": pat, "match": m.group(0),
                                "span": list(m.span())}}
    return None


def _extract_object(text):
    for pat in OBJECT_PATTERNS:
        m = re.search(pat, text)
        if m and m.group(1).strip():
            return {"value": m.group(1).strip(),
                    "locator": {"pattern": pat, "match": m.group(1),
                                "span": list(m.span(1))}}
    first = re.split(r"[，。；;：:]", text.strip())[0].strip()[:40]
    return {"value": first,
            "locator": {"pattern": "fallback:first_clause[:40]",
                        "match": first, "span": [0, len(first)]}}


def extract_slots(text):
    """返回 (slots, locators)：六槽位齐全，未检出为空串，locator 命中词/正则。"""
    slots, locators = {}, {}
    obj = _extract_object(text)
    slots["object"], locators["object"] = obj["value"], obj["locator"]
    for slot in ("mechanism", "method", "timeframe", "comparison", "evidence"):
        hit = _first_match(SLOT_PATTERNS[slot], text)
        slots[slot] = hit["value"] if hit else ""
        locators[slot] = hit["locator"] if hit else None
    return slots, locators


def _capture(pattern, text):
    m = re.search(pattern, text)
    return m.group(1).strip() if m else ""


def _keywords(object_str, text, cap=6):
    toks = [t.strip() for t in re.split(r"[与和、/]", object_str or "") if t.strip()]
    words = [w for w in re.findall(r"[0-9A-Za-z一-鿿μ%\-]{2,}", text)
             if w not in STOPWORDS and not re.fullmatch(r"[0-9]+", w)]
    seen, kw = set(), []
    for w in toks + words:
        if w and w not in seen:
            seen.add(w)
            kw.append(w)
    return kw[:cap]


def _subq_text(slot, slots, question):
    obj = slots.get("object") or "该研究对象"
    if slot == "object":
        return "梳理研究对象「%s」的定义、分型/分期标准与疾病负担" % obj
    if slot == "timeframe":
        return "限定时间窗「%s」：检索该期间 %s 相关研究的演进与代表性文献" % (
            slots["timeframe"], obj)
    if slot == "comparison":
        ctx = _capture(COMPARISON_CAPTURE, question) or slots["comparison"]
        return "比较 %s 中 %s 与对照方案的结局差异（效应量与置信区间）" % (obj, ctx)
    if slot == "mechanism":
        ctx = _capture(MECHANISM_CAPTURE, question) or slots["mechanism"]
        return "阐明 %s 通过/经由「%s」起效的机制与通路证据" % (obj, ctx)
    if slot == "method":
        return "评估 %s 相关「%s」类研究的设计、执行与结果报告质量" % (obj, slots["method"])
    if slot == "evidence":
        return "核查 %s 的疗效/结局结论是否有「%s」级别证据支持" % (obj, slots["evidence"])
    return question


def build_subquestions(question, slots):
    """每个检出槽位 → 一条可独立检索的子问题；文本重复去重；标注前置依赖。"""
    subqs, seen_text, deduped = [], set(), []
    for slot in SLOTS:
        if not slots.get(slot):
            continue
        text = _subq_text(slot, slots, question)
        if text in seen_text:
            deduped.append({"slot": slot, "reason": "identical subquestion text merged"})
            continue
        seen_text.add(text)
        subqs.append({"id": "SQ%d" % (len(subqs) + 1), "text": text, "slot": slot,
                      "keywords": _keywords(slots.get("object") or "", text),
                      "depends_on": []})
    if not subqs:  # 零槽位兜底：整问作为通用子问题，保证下游仍有抓手
        subqs.append({"id": "SQ1", "text": question.strip()[:120], "slot": "generic",
                      "keywords": _keywords("", question), "depends_on": []})
    # 依赖规则（复用参考实现思路：机制/比较/方法依赖研究对象，证据评估依赖方法与比较）
    by_slot = {sq["slot"]: sq["id"] for sq in subqs}
    obj_dep = [by_slot["object"]] if "object" in by_slot else []
    for sq in subqs:
        if sq["slot"] in ("comparison", "mechanism", "method"):
            sq["depends_on"] = list(obj_dep)
        elif sq["slot"] == "evidence":
            sq["depends_on"] = [by_slot[s] for s in ("method", "comparison")
                                if s in by_slot] or list(obj_dep)
    return subqs, deduped


def topo_order(subqs):
    """Kahn 拓扑排序（声明序确定性）；有环返回 None。"""
    ids = [s["id"] for s in subqs]
    indeg = {i: 0 for i in ids}
    for s in subqs:
        for d in s.get("depends_on", []):
            if d in indeg:
                indeg[s["id"]] += 1
    queue = [i for i in ids if indeg[i] == 0]
    order = []
    while queue:
        nid = queue.pop(0)
        order.append(nid)
        for s in subqs:
            if nid in s.get("depends_on", []):
                indeg[s["id"]] -= 1
                if indeg[s["id"]] == 0:
                    queue.append(s["id"])
    return order if len(order) == len(ids) else None


# ================================================================ decompose

def cmd_decompose(env, ns):
    qpath = getattr(ns, "question", None) or (getattr(ns, "paths", None) or [None])[0]
    if not qpath:
        fail_command("INPUT_NOT_FOUND",
                     "decompose needs --question <file> or a positional path")
    text = _read_text(qpath).strip()
    if not text:
        fail_command("QUESTION_EMPTY", "question file %s is empty" % qpath,
                     {"path": qpath})

    slots, locators = extract_slots(text)
    subqs, deduped = build_subquestions(text, slots)
    order = topo_order(subqs)
    if order is None:  # 生成逻辑不会产生环；防御性兜底
        add_violation(env, "CYCLE_IN_DEPENDENCIES", target="subquestions",
                      expected="acyclic dependency DAG", actual="cycle detected")
        order = [s["id"] for s in subqs]
        env["next_actions"].append(
            "人工检查 plan.json 中 subquestions 的 depends_on，解除环后重跑 decompose/plan。")

    covered = {sq["slot"] for sq in subqs}
    coverage = {}
    for slot in SLOTS:
        ok = bool(slots.get(slot)) and slot in covered
        coverage[slot] = ok
        if not ok:
            add_violation(env, "SLOT_UNCOVERED", target=slot,
                          expected="slot detected and covered by ≥1 subquestion",
                          actual="slot not detected in question"
                                 if not slots.get(slot) else "no subquestion covers it",
                          locator=slot)
            env["next_actions"].append(
                "人工补写一条承接「%s」槽位的可检索子问题，加入 plan.json 的 "
                "subquestions（标注 slot=%s 与 depends_on），再运行 plan。" % (slot, slot))

    doc = {"plan_version": "dp-%s" % MODULE_VERSION, "question": text,
           "slots": slots, "subquestions": subqs, "order": order,
           "coverage": coverage, "tool_version": MODULE_VERSION}
    out = getattr(ns, "out", None) or "plan.json"
    _write_json(out, doc)
    bind_artifact(env, out)

    env["metrics"]["slots"] = {
        s: {"value": slots.get(s) or "", "locator": locators.get(s)} for s in SLOTS}
    env["metrics"]["subquestions"] = len(subqs)
    env["metrics"]["deduped"] = deduped
    env["metrics"]["dag"] = {"acyclic": len(order) == len(subqs), "order": order}
    env["metrics"]["coverage"] = coverage
    n_cov = sum(1 for v in coverage.values() if v)
    env["summary"] = ("%d/6 slots covered, %d subquestions, DAG %s"
                      % (n_cov, len(subqs),
                         "acyclic" if len(order) == len(subqs) else "has cycle"))


# ================================================================ 检索式

def _synonyms(term):
    syns = SYNONYMS.get(term) or SYNONYMS.get(term.lower()) or []
    return [s for s in syns if s.lower() != term.lower()]


def _clean_term(term):
    return re.sub(r"\s+", " ", (term or "").replace('"', " ")).strip()


def _term_clause(term, field="TS"):
    """同义词表展开，OR 连接；返回 (clause, expanded_with)。"""
    term = _clean_term(term)
    syns = _synonyms(term)
    grp = " OR ".join('"%s"' % t for t in [term] + syns)
    return "%s=(%s)" % (field, grp), syns


def _time_filter(slots):
    m = re.search(r"((?:19|20)\d{2})\s*[-–—~至到]\s*((?:19|20)\d{2})",
                  slots.get("timeframe") or "")
    return "PY=(%s-%s)" % (m.group(1), m.group(2)) if m else None


def build_query(question, slots, sq):
    """按子问题槽位生成布尔检索式；返回 (query, term_locators)。"""
    clauses, loc = [], []
    obj = _clean_term(slots.get("object"))
    if obj:
        clause, syns = _term_clause(obj)
        clauses.append(clause)
        loc.append({"term": obj, "from": "slots.object", "synonyms": syns})
    slot = sq.get("slot") or "generic"
    term, src = "", ""
    if slot == "mechanism":
        term, src = _capture(MECHANISM_CAPTURE, question), "mechanism_capture"
    elif slot == "comparison":
        term, src = _capture(COMPARISON_CAPTURE, question), "comparison_capture"
    elif slot in ("method", "evidence"):
        term, src = (slots.get(slot) or ""), "slots.%s" % slot
    if slot == "object":
        # 研究对象背景检索固定加综述/流行病学概念组，与其他槽位检索式天然区分
        clauses.append('TS=("综述" OR "review" OR "流行病学" OR "epidemiology")')
        loc.append({"term": "综述/review/流行病学/epidemiology",
                    "from": "object_background_seed", "synonyms": []})
    elif not term and slot == "generic":
        # generic 兜底：取原问题关键词中不属于研究对象、非时间/比较/机制连接词的首词
        for kw in _keywords(slots.get("object") or "", question):
            if obj and obj in kw:
                continue
            if re.search(r"(?:19|20)\d{2}|年|相比|对比|较之|优于|劣于|通过|经由|介导", kw):
                continue  # 时间词/比较词/机制连接词不作检索概念
            if _clean_term(kw) and _clean_term(kw) != obj:
                term, src = kw, "question.keywords"
                break
    if term:
        clause, syns = _term_clause(term)
        if clause not in clauses:
            clauses.append(clause)
            loc.append({"term": _clean_term(term), "from": src, "synonyms": syns})
    query = " AND ".join(clauses) if clauses else 'TS=("%s")' % _clean_term(question)[:40]
    tf = _time_filter(slots)
    if tf:
        query += " AND " + tf
    query += " AND " + LANGUAGE_FILTER
    return query, {"terms": loc, "time_filter": tf, "language_filter": LANGUAGE_FILTER}


def validate_query(query):
    """布尔语法校验：括号配对 / AND-OR-NOT 大写 / 字段前缀合法。返回问题清单。"""
    problems = []
    if not (query or "").strip():
        return [{"reason": "empty query", "locator": ""}]
    noq = re.sub(r'"[^"]*"', " ", query)  # 忽略引号内内容
    depth = 0
    for i, ch in enumerate(noq):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                problems.append({"reason": "unbalanced parentheses: ')' before '('",
                                 "locator": "offset %d" % i})
                break
    if not problems and depth != 0:
        problems.append({"reason": "unbalanced parentheses: %d unclosed '('" % depth,
                         "locator": query[:60]})
    for m in re.finditer(r"[A-Za-z]+", noq):
        tok = m.group(0)
        if tok.lower() in ("and", "or", "not") and tok != tok.upper():
            problems.append({"reason": "boolean operator must be uppercase: %s" % tok,
                             "locator": "offset %d" % m.start()})
    for sym in ("&&", "||"):
        pos = noq.find(sym)
        if pos >= 0:
            problems.append({"reason": "use AND/OR instead of %s" % sym,
                             "locator": "offset %d" % pos})
    for m in re.finditer(r"([A-Za-z]{2,5})=", noq):
        if m.group(1) not in FIELD_PREFIXES:
            problems.append({"reason": "illegal field prefix: %s=" % m.group(1),
                             "locator": "offset %d" % m.start()})
    return problems


def build_stop_condition(raw, sqid):
    """输入自带 stop_condition 则校验后采用，否则给默认；返回 (stop, problems)。"""
    sc = raw.get("stop_condition")
    if sc is None:
        return dict(DEFAULT_STOP), []
    if not isinstance(sc, dict):
        return dict(DEFAULT_STOP), [{
            "expected": "object with max_results + marginal-benefit rule",
            "actual": type(sc).__name__}]
    problems = []
    mr = sc.get("max_results")
    if not isinstance(mr, int) or isinstance(mr, bool) or mr < 1:
        problems.append({"expected": "max_results: positive integer",
                         "actual": repr(mr)})
    rule = sc.get("marginal_benefit_stop") or sc.get("marginal_rule") or sc.get("rule")
    if not (isinstance(rule, str) and rule.strip()):
        problems.append({"expected": "marginal-benefit stop rule text",
                         "actual": repr(rule)})
    if problems:
        return dict(DEFAULT_STOP), problems
    return {"max_results": mr, "marginal_benefit_stop": rule.strip(),
            "saturation": sc.get("saturation") or DEFAULT_STOP["saturation"]}, []


def _annotate_parallel(steps):
    """可并行标注：互相（含传递）无依赖的步骤（复用参考实现 reaches）。"""
    deps = {s["step_id"]: list(s["depends_on"]) for s in steps}

    def reaches(a, b):
        seen, stack = set(), [a]
        while stack:
            cur = stack.pop()
            if cur == b:
                return True
            for d in deps.get(cur, []):
                if d not in seen:
                    seen.add(d)
                    stack.append(d)
        return False

    for s in steps:
        s["parallelizable_with"] = [
            o["step_id"] for o in steps
            if o["step_id"] != s["step_id"]
            and not reaches(s["step_id"], o["step_id"])
            and not reaches(o["step_id"], s["step_id"])]


# ================================================================ plan

def cmd_plan(env, ns):
    ppath = (getattr(ns, "plan", None) or getattr(ns, "input", None)
             or (getattr(ns, "paths", None) or [None])[0])
    if not ppath:
        fail_command("INPUT_NOT_FOUND",
                     "plan needs --plan/--input <plan.json> or a positional path")
    if not os.path.exists(ppath):
        fail_command("INPUT_NOT_FOUND", "plan file does not exist: %s" % ppath,
                     {"path": ppath})
    _check_size(ppath)
    doc = read_json(ppath)  # 坏 JSON → FigkitError(JSON_INVALID)，exit 2 干净信封
    if not isinstance(doc, dict) or not isinstance(doc.get("subquestions"), list):
        fail_command("PLAN_SCHEMA_INVALID",
                     "%s must be a decompose plan.json object with subquestions[]"
                     % ppath, {"path": ppath})
    question = str(doc.get("question") or "")
    raw_slots = doc.get("slots") if isinstance(doc.get("slots"), dict) else {}
    slots = {s: str(raw_slots.get(s) or "") for s in SLOTS}

    subqs, seen_ids = [], set()
    for i, raw in enumerate(doc["subquestions"]):
        if not isinstance(raw, dict) or not str(raw.get("text") or "").strip():
            mark_unchecked(env, "subquestions[%d]" % i,
                           "not an object with non-empty text; skipped")
            continue
        sid = str(raw.get("id") or "SQ%d" % (i + 1))
        if sid in seen_ids:
            new_id = "%s_dup%d" % (sid, i)
            mark_unchecked(env, "subquestions[%d]" % i,
                           "duplicate id %s renamed to %s" % (sid, new_id))
            sid = new_id
        seen_ids.add(sid)
        subqs.append({"id": sid, "text": str(raw["text"]).strip(),
                      "slot": str(raw.get("slot") or "generic"),
                      "keywords": raw.get("keywords") or [],
                      "depends_on": [str(d) for d in (raw.get("depends_on") or [])],
                      "raw": raw})
    if not subqs:
        fail_command("PLAN_SCHEMA_INVALID",
                     "%s has no usable subquestions" % ppath, {"path": ppath})

    for sq in subqs:  # 前置依赖必须指向存在的子问题
        for d in sq["depends_on"]:
            if d not in seen_ids:
                add_violation(env, "DEPENDENCY_UNKNOWN", target=sq["id"],
                              expected="depends_on refers to existing subquestion",
                              actual=d, locator=sq["id"])
    order = topo_order(subqs)
    if order is None:
        add_violation(env, "CYCLE_IN_DEPENDENCIES", target="subquestions",
                      expected="acyclic dependency DAG", actual="cycle detected")
        order = [s["id"] for s in subqs]
        env["next_actions"].append(
            "人工解除 subquestions depends_on 中的环，重跑 plan。")

    covered = {sq["slot"] for sq in subqs}
    for slot in SLOTS:  # 输入声明了槽位却无子问题承接 → 违例
        if slots.get(slot) and slot not in covered:
            add_violation(env, "SLOT_UNCOVERED", target=slot,
                          expected="≥1 subquestion covers detected slot",
                          actual="no subquestion with slot=%s" % slot,
                          locator=slot)
            env["next_actions"].append(
                "人工补写一条 slot=%s 的子问题加入 plan.json 后重跑 plan。" % slot)

    by_id = {s["id"]: s for s in subqs}
    steps, step_of, seen_q, term_locators, deduped_q = [], {}, {}, {}, []
    for n, sqid in enumerate(order, 1):
        sq = by_id[sqid]
        query, tloc = build_query(question, slots, sq)
        explicit = sq["raw"].get("query")  # 输入显式检索式优先，但仍须过机检
        if isinstance(explicit, str) and explicit.strip():
            query, tloc = explicit.strip(), {"terms": [], "source": "input_override"}
        term_locators[sqid] = tloc
        for prob in validate_query(query):
            add_violation(env, "SYNTAX_INVALID", target=sqid,
                          expected="balanced parens, uppercase AND/OR/NOT, "
                                   "legal field prefix (TI/AB/TS/AU/KW/PY/LA/...)",
                          actual=prob["reason"], locator=prob["locator"])
        norm = re.sub(r"\s+", " ", query.strip().lower())
        if norm in seen_q:
            add_violation(env, "DUPLICATE_QUERY", target=sqid,
                          expected="unique query string per subquestion",
                          actual="duplicates %s" % seen_q[norm],
                          locator=query[:80])
            env["next_actions"].append(
                "子问题 %s 与 %s 检索式相同：人工改写其中一条的检索词/限定条件后重跑。"
                % (sqid, seen_q[norm]))
            deduped_q.append({"subquestion": sqid, "duplicates": seen_q[norm]})
            continue  # 禁重复检索：同 query 字符串去重，不生成重复步骤
        seen_q[norm] = sqid
        stop, stop_problems = build_stop_condition(sq["raw"], sqid)
        for prob in stop_problems:
            add_violation(env, "MISSING_STOP_CONDITION", target=sqid,
                          expected=prob["expected"], actual=prob["actual"],
                          locator=sqid)
            env["next_actions"].append(
                "人工为子问题 %s 补 max_results 与边际收益停止规则后重跑 plan。" % sqid)
        sid = "S%d" % n
        step_of[sqid] = sid
        steps.append({"step_id": sid, "subquestion_id": sqid, "slot": sq["slot"],
                      "query": query,
                      "depends_on": [step_of[d] for d in sq["depends_on"]
                                     if d in step_of],
                      "stop_condition": stop})
    _annotate_parallel(steps)

    plan_doc = {"plan_version": "sp-%s" % MODULE_VERSION, "question": question,
                "slots": slots, "order": order,
                "stop_rule": "全局：不为低边际收益追加检索；每步记录检索式与返回数",
                "steps": steps, "tool_version": MODULE_VERSION}
    out = getattr(ns, "out", None) or "search_plan.json"
    _write_json(out, plan_doc)
    bind_artifact(env, out)

    env["metrics"]["plan"] = {
        "subquestions": len(subqs), "steps": len(steps),
        "order": order,
        "deduped_queries": deduped_q,
        "term_locators": term_locators,
        "stop_conditions": {s["step_id"]: s["stop_condition"] for s in steps},
    }
    env["summary"] = ("%d steps scheduled in topological order, %d violation(s)"
                      % (len(steps), len(env["violations"])))
