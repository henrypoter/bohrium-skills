"""E2 实验方案审查 kit — review / resources / ethics / verify（纯标准库）。

逻辑复用自 dec-experiment-q2/submission/scripts/exp_tool.py（75/75 bench）：
- review      ← audit/check 的七类检查 + conditional 条件 + 总结论一致性（L189-199）
- resources   ← resource_check 的四态/精度/配件耗材比对（L234-355）
- ethics      ← ethics_check 的条目化覆盖 + 依据 + 审批非空（L419-488）
- verify      ← verify_files 的路径越界防护 + 行号定位 + SHA-256 留痕（L501-565）

信封内核：lib/envelope.py（FigkitError / add_violation / mark_unchecked /
fail_command / read_json / bind_artifact / sha256_file），绝不裸异常、绝不
traceback 逃逸（expkit.py 主循环兜底）。
"""
import json
import os
import re

from .envelope import (FigkitError, add_violation, bind_artifact,  # noqa: F401
                       fail_command, mark_unchecked, read_json, sha256_file)

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

CHECK_CATEGORIES = ["equipment", "materials", "time", "samples",
                    "ethics_safety", "params", "risks"]
ITEM_RESULTS = {"pass", "conditional", "fail"}
VERDICTS = {"feasible", "conditional", "infeasible"}

DEFAULT_ETHICS_ITEMS = ["受试者知情同意", "数据保密", "废弃物处置",
                        "生物安全等级", "辐射防护"]
# 方案类型适配触发器：protocol.involves 中对应 flag 为 true 才要求该条目
ETHICS_TRIGGERS = {
    "受试者知情同意": ("subjects", "human", "participants", "clinical"),
    "数据保密": ("personal_data", "subjects", "human", "clinical"),
    "废弃物处置": ("hazardous", "biohazard", "chemical", "biological"),
    "生物安全等级": ("biological", "cells", "microbes", "virus"),
    "辐射防护": ("radiation", "radioactive", "isotope"),
}
APPROVAL_KEYS_NO = ("approval_no", "approval_number", "approval_id",
                    "ethics_approval_no", "审批编号", "批件号")
APPROVAL_KEYS_INSTITUTION = ("institution", "committee", "irb", "机构",
                             "伦理委员会")
# ethics 对象里这些是审批元数据，不构成"条目覆盖"
ETHICS_META_KEYS = set(APPROVAL_KEYS_NO) | set(APPROVAL_KEYS_INSTITUTION) | {
    "status", "date", "note"}

PROCUREMENT_HINT_KEYS = ("supplier", "catalog_no", "price", "lead_time_days",
                         "procureable", "vendor", "url")

LINE_LOC = re.compile(r"^L(\d+)(?:\s*[-–]\s*L?(\d+))?$", re.IGNORECASE)
PAGE_LOC = re.compile(r"^P(\d+)$", re.IGNORECASE)

# 精度单位换算（→ 基础单位），仿 stat.UNIT_FACTORS；温度/转速同量纲直接比
_PRECISION_UNITS = {
    "mass": ({"ng": 1e-9, "ug": 1e-6, "µg": 1e-6, "μg": 1e-6,
              "mg": 1e-3, "g": 1.0, "kg": 1e3}, "g"),
    "length": ({"nm": 1e-9, "um": 1e-6, "µm": 1e-6, "μm": 1e-6,
                "mm": 1e-3, "cm": 1e-2, "m": 1.0}, "m"),
    "volume": ({"nl": 1e-9, "ul": 1e-6, "µl": 1e-6, "μl": 1e-6,
                "ml": 1e-3, "l": 1.0}, "l"),
    "temperature": ({"℃": 1.0, "°c": 1.0, "c": 1.0, "k": 1.0}, "℃"),
    "speed": ({"rpm": 1.0, "r/min": 1.0, "rps": 60.0}, "rpm"),
    "concentration": ({"ppm": 1.0, "ppb": 1e-3, "mg/l": 1.0}, "ppm"),
}
PRECISION_RE = re.compile(
    r"^\s*(?:±|\+/-)?\s*([0-9]*\.?[0-9]+(?:[eE][-+]?\d+)?)\s*([^\s0-9±+].*?)\s*$")


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------

def _require_arg(ns, attr):
    value = getattr(ns, attr, None)
    if not value:
        fail_command("USAGE_ERROR", "missing --%s" % attr,
                     {"argument": "--" + attr})
    return value


def _write_report(env, ns, default_name, report):
    """报告落盘（--out 优先，其次 --outdir，最后 cwd）并绑定为产物。"""
    out = getattr(ns, "out", None)
    if not out:
        outdir = getattr(ns, "outdir", None)
        out = os.path.join(outdir, default_name) if outdir else default_name
    try:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
    except OSError as exc:
        fail_command("REPORT_UNWRITABLE", "cannot write %s: %s" % (out, exc),
                     {"path": out})
    bind_artifact(env, out)
    return out


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _norm(s):
    return re.sub(r"\s+", "", str(s)).lower()


def _norm_model(s):
    return re.sub(r"\s+", " ", str(s).strip().lower())


def _parse_precision(text):
    """解析 '0.1mg' / '±0.5℃' → (base_value, base_unit)；失败返回 None。

    只接受可换算单位，绝不静默置零或猜测。
    """
    m = PRECISION_RE.match(str(text))
    if not m:
        return None
    try:
        value = float(m.group(1))
    except ValueError:
        return None
    unit = m.group(2).strip().lower()
    for _kind, (factors, base) in _PRECISION_UNITS.items():
        if unit in factors:
            return value * factors[unit], base
    return None


def _precision_compare(required_text, available_text):
    """→ ('ok'|'insufficient'|'incomparable', detail)。

    分辨率/允差类指标：数值越小精度越高，要求值 < 库存值即不足。
    """
    req = _parse_precision(required_text)
    avail = _parse_precision(available_text)
    if req is None or avail is None:
        return "incomparable", "unparseable unit(s): %r vs %r" % (
            required_text, available_text)
    if req[1] != avail[1]:
        return "incomparable", "incompatible units: %r (%s) vs %r (%s)" % (
            required_text, req[1], available_text, avail[1])
    if req[0] < avail[0]:
        return "insufficient", "required %s < available %s (base %s)" % (
            required_text, available_text, req[1])
    return "ok", "required %s >= available %s (base %s)" % (
        required_text, available_text, req[1])


def _model_approx(a, b):
    """型号近似：互相包含 或 词元 Jaccard ≥ 0.6。"""
    na, nb = _norm_model(a), _norm_model(b)
    if not na or not nb:
        return False
    if na in nb or nb in na:
        return True
    ta, tb = set(na.split()), set(nb.split())
    return bool(ta & tb) and len(ta & tb) / len(ta | tb) >= 0.6


def _get_resource_list(proto, kind):
    """protocol.resources.<kind> 或 protocol.<kind>。"""
    res = proto.get("resources")
    if isinstance(res, dict):
        got = res.get(kind)
        if isinstance(got, list):
            return got
    got = proto.get(kind)
    return got if isinstance(got, list) else []


# ---------------------------------------------------------------------------
# review：检查项体系审查
# ---------------------------------------------------------------------------

def _iter_checklist(proto):
    """checklist 归一化为 [{category, item, result, basis, locator, conditions}]。

    支持三种写法：list（每项自带 category）、dict（category→条目）、
    或顶层七类键直接挂条目。
    """
    items = []
    raw = proto.get("checklist")
    if isinstance(raw, dict):
        for cat, val in raw.items():
            for it in _as_list(val):
                if isinstance(it, dict):
                    merged = dict(it)
                    merged.setdefault("category", cat)
                    items.append(merged)
    elif isinstance(raw, list):
        items.extend(dict(it) for it in raw if isinstance(it, dict))
    else:
        for cat in CHECK_CATEGORIES:
            for it in _as_list(proto.get(cat)):
                if isinstance(it, dict):
                    merged = dict(it)
                    merged.setdefault("category", cat)
                    items.append(merged)
    return items


def _empty_conditions(value):
    return not (isinstance(value, list) and
                any(isinstance(c, str) and c.strip() for c in value))


def cmd_review(env, ns):
    proto = read_json(_require_arg(ns, "protocol"))
    if not isinstance(proto, dict):
        fail_command("PROTOCOL_INVALID", "protocol JSON must be an object")

    raw_items = _iter_checklist(proto)
    report_items = []
    by_category = {}
    any_fail = any_conditional = False

    for idx, it in enumerate(raw_items):
        cat = str(it.get("category") or "").strip()
        label = "checklist[%d]" % idx
        result = it.get("result")
        basis = it.get("basis")
        locator = it.get("locator")
        conditions = it.get("conditions")
        name = str(it.get("item") or it.get("name") or cat or label)

        judgable = result in ITEM_RESULTS and bool(
            isinstance(basis, str) and basis.strip())
        by_category.setdefault(cat, {"items": 0, "judgable": 0})
        by_category[cat]["items"] += 1
        if judgable:
            by_category[cat]["judgable"] += 1
        if result == "fail":
            any_fail = True
        elif result == "conditional":
            any_conditional = True

        entry = {"category": cat, "item": name, "result": result,
                 "basis": basis, "locator": locator,
                 "judgable": judgable}
        if result not in ITEM_RESULTS:
            add_violation(env, "INVALID_RESULT", target=label + " " + name,
                          expected=sorted(ITEM_RESULTS), actual=result,
                          locator=locator or "")
        else:
            if not (isinstance(basis, str) and basis.strip()):
                add_violation(env, "BASIS_MISSING", target=label + " " + name,
                              expected="非空 basis（SOP/手册/伦理规范条目定位）",
                              actual=basis, locator=locator or "")
            if not (isinstance(locator, str) and locator.strip()):
                add_violation(env, "LOCATOR_MISSING",
                              target=label + " " + name,
                              expected="依据定位（章节/页码/条目号）",
                              actual=locator, locator="")
            if result == "conditional":
                if _empty_conditions(conditions):
                    add_violation(env, "CONDITIONAL_WITHOUT_CONDITIONS",
                                  target=label + " " + name,
                                  expected="conditional 判定须附具体条件清单",
                                  actual=conditions, locator=locator or "")
                else:
                    entry["conditions"] = conditions
        report_items.append(entry)

    # ① 七类各至少 1 条可判定检查项
    for cat in CHECK_CATEGORIES:
        stats = by_category.get(cat)
        if not stats or stats["judgable"] < 1:
            add_violation(env, "CHECKLIST_ITEM_MISSING", target=cat,
                          expected="≥1 条可判定检查项（result∈pass/conditional/fail 且有 basis）",
                          actual=stats, locator="checklist")

    # ④ 总结论一致性（复用 exp_tool L197 规则并推导期望结论）
    summary = proto.get("summary") if isinstance(proto.get("summary"), dict) else {}
    verdict = proto.get("verdict", summary.get("verdict"))
    vconditions = proto.get("verdict_conditions", summary.get("conditions"))
    if any_fail:
        derived = "infeasible"
    elif any_conditional:
        derived = "conditional"
    else:
        derived = "feasible"
    if verdict not in VERDICTS:
        add_violation(env, "VERDICT_MISSING", target="verdict",
                      expected=sorted(VERDICTS), actual=verdict,
                      locator="protocol.verdict")
    else:
        if verdict != derived:
            add_violation(env, "VERDICT_INCONSISTENT", target="verdict",
                          expected=derived, actual=verdict,
                          locator="protocol.verdict",
                          reason="存在 fail 时不得总结论 feasible；"
                                 "无 fail 有 conditional 时总结论应为 conditional")
        if verdict == "conditional" and _empty_conditions(vconditions):
            add_violation(env, "CONDITIONAL_WITHOUT_CONDITIONS",
                          target="verdict",
                          expected="总结论 conditional 须附条件清单",
                          actual=vconditions, locator="protocol.verdict")

    report = {
        "protocol": getattr(ns, "protocol", None),
        "categories": {cat: by_category.get(cat, {"items": 0, "judgable": 0})
                       for cat in CHECK_CATEGORIES},
        "items": report_items,
        "declared_verdict": verdict,
        "derived_verdict": derived,
        "consistent": verdict in VERDICTS and verdict == derived,
    }
    env["metrics"].update({
        "check_items": len(report_items),
        "categories_covered": sum(1 for c in CHECK_CATEGORIES
                                  if by_category.get(c, {}).get("judgable")),
        "fail_items": sum(1 for i in report_items if i["result"] == "fail"),
    })
    out = _write_report(env, ns, "review.json", report)
    if env["status"] == "violation":
        env["next_actions"].append(
            "按 review.json 中 violations 逐条整改：补缺失检查项/依据定位/"
            "条件清单或修正总结论后重跑 expkit review。")
    env["summary"] = "review: %d 项检查, %d/7 类可判定, 声明结论 %s, 推导结论 %s" % (
        len(report_items),
        env["metrics"]["categories_covered"],
        report["declared_verdict"], report["derived_verdict"])
    env["metrics"]["report"] = out
    return env


# ---------------------------------------------------------------------------
# resources：资源核验（四态）
# ---------------------------------------------------------------------------

def _match_inventory(model, inv_entries):
    """→ (status, index, basis)。exact→available；approx→outsource。"""
    target = _norm_model(model)
    for i, e in enumerate(inv_entries):
        if _norm_model(e.get("model")) == target:
            if e.get("outsource") or e.get("shared") or e.get("external"):
                return "outsource", i, "型号精确匹配但库存标注外协/共享"
            return "available", i, "型号精确匹配 inventory.equipment[%d]" % i
    for i, e in enumerate(inv_entries):
        if _model_approx(model, e.get("model")):
            return "outsource", i, (
                "型号近似（%s ≈ inventory.equipment[%d] %s），走外协"
                % (model, i, e.get("model")))
    return None, None, "inventory 无型号匹配"


def _check_accessories(required, inv_entry, label):
    missing = []
    stock = [_norm(a) for a in _as_list(inv_entry.get("accessories"))]
    for acc in required:
        n = _norm(acc)
        if not any(n in s or s in n for s in stock if s):
            missing.append(acc)
    return missing


def _check_consumables(required, pool, label):
    """pool: 归一化字符串列表。→ (missing[], mismatch[(req, found)])。"""
    missing, mismatch = [], []
    for con in required:
        if isinstance(con, dict):
            name, spec = con.get("name"), con.get("spec")
        else:
            name, spec = con, None
        if not name:
            continue
        n = _norm(name)
        hit = next((p for p in pool if n in p), None)
        if hit is None:
            missing.append(name)
        elif spec and _norm(spec) not in hit:
            mismatch.append({"required": "%s %s" % (name, spec),
                             "inventory": hit})
    return missing, mismatch


def cmd_resources(env, ns):
    proto = read_json(_require_arg(ns, "protocol"))
    inv = read_json(_require_arg(ns, "inventory"))
    if not isinstance(proto, dict) or not isinstance(inv, dict):
        fail_command("INPUT_INVALID", "protocol/inventory JSON must be objects")

    inv_equipment = [e for e in _as_list(inv.get("equipment"))
                     if isinstance(e, dict)]
    inv_materials = [m for m in _as_list(inv.get("materials"))
                     if isinstance(m, dict)]
    consumable_pool = []
    for i, e in enumerate(inv_equipment):
        for c in _as_list(e.get("consumables")):
            consumable_pool.append(_norm(
                c if isinstance(c, str) else "%s %s" % (c.get("name", ""),
                                                       c.get("spec", ""))))
    for m in inv_materials:
        consumable_pool.append(_norm("%s %s" % (m.get("name", ""),
                                                m.get("spec", ""))))

    report = {"equipment": [], "materials": []}
    status_count = {}

    def _record(kind, name, status, basis, **extra):
        status_count[status] = status_count.get(status, 0) + 1
        entry = {"item": name, "kind": kind, "status": status,
                 "basis": basis}
        entry.update(extra)
        report[kind].append(entry)
        return entry

    # ---- equipment ----
    for i, item in enumerate(_get_resource_list(proto, "equipment")):
        if not isinstance(item, dict):
            mark_unchecked(env, "equipment[%d]" % i, "条目不是对象，跳过")
            continue
        label = "resources.equipment[%d]" % i
        name = str(item.get("name") or item.get("item") or item.get("model")
                   or label)
        model = item.get("model")
        if not model:
            mark_unchecked(env, label + " " + name,
                           "方案未声明型号，无法与 inventory 比对")
            _record("equipment", name, "unchecked", "方案缺型号字段")
            continue
        status, idx, basis = _match_inventory(model, inv_equipment)
        matched = inv_equipment[idx] if idx is not None else None
        extra = {"required_model": model, "locator": label}
        if matched is not None:
            extra["matched_model"] = matched.get("model")
            extra["matched_ref"] = "inventory.equipment[%d]" % idx
        if status is None:
            hints = [k for k in PROCUREMENT_HINT_KEYS if item.get(k)]
            if hints:
                status, basis = "procurement", (
                    "inventory 无匹配，但方案给出采购信息(%s)，需采购"
                    % ",".join(hints))
            else:
                status, basis = "unavailable", (
                    "inventory 无匹配且方案未给采购渠道/替代")
                if not item.get("alternative"):
                    add_violation(env, "RESOURCE_UNAVAILABLE",
                                  target=label + " " + name,
                                  expected="不可获得项须给出替代方案或采购路径",
                                  actual=basis, locator=label)
                extra["alternative"] = item.get("alternative")

        # ② 精度比对（仅当有匹配库存时）
        req_prec = item.get("required_precision", item.get("precision"))
        if matched is not None and req_prec and matched.get("precision"):
            verdict, detail = _precision_compare(req_prec,
                                                 matched.get("precision"))
            extra["precision_check"] = {"required": req_prec,
                                        "available": matched.get("precision"),
                                        "verdict": verdict, "detail": detail}
            if verdict == "insufficient":
                add_violation(env, "PRECISION_INSUFFICIENT",
                              target=label + " " + name,
                              expected="库存精度 %s 满足方案要求 %s"
                                       % (matched.get("precision"), req_prec),
                              actual=detail,
                              locator=extra["matched_ref"])
            elif verdict == "incomparable":
                mark_unchecked(env, label + " 精度比对",
                               "单位不可换算/不可解析：" + detail)
        elif req_prec and matched is None:
            extra["precision_check"] = {"verdict": "not_checked",
                                        "detail": "无匹配库存，无法比对精度"}

        # 配件
        req_acc = item.get("required_accessories") or item.get("accessories")
        if matched is not None and req_acc:
            miss = _check_accessories(_as_list(req_acc), matched, label)
            extra["accessories_check"] = {"required": _as_list(req_acc),
                                          "missing": miss}
            if miss:
                add_violation(env, "ACCESSORY_MISSING",
                              target=label + " " + name,
                              expected="配件齐备", actual=miss,
                              locator=extra["matched_ref"])
        # 耗材规格
        req_con = item.get("consumables")
        if matched is not None and req_con:
            miss, mismatch = _check_consumables(_as_list(req_con),
                                                consumable_pool, label)
            extra["consumables_check"] = {"missing": miss,
                                          "mismatch": mismatch}
            for m in miss:
                add_violation(env, "CONSUMABLE_MISSING",
                              target=label + " " + name,
                              expected="耗材在库存中可找到", actual=m,
                              locator=extra["matched_ref"])
            for mm in mismatch:
                add_violation(env, "CONSUMABLE_SPEC_MISMATCH",
                              target=label + " " + name,
                              expected=mm["required"],
                              actual=mm["inventory"],
                              locator=extra["matched_ref"])

        _record("equipment", name, status, basis, **extra)

    # ---- materials ----
    for i, item in enumerate(_get_resource_list(proto, "materials")):
        if not isinstance(item, dict):
            mark_unchecked(env, "materials[%d]" % i, "条目不是对象，跳过")
            continue
        label = "resources.materials[%d]" % i
        name = str(item.get("name") or item.get("item") or label)
        spec = item.get("spec")
        extra = {"required_spec": spec, "locator": label}
        entry = next((m for m in inv_materials
                      if _norm(m.get("name")) == _norm(name)), None)
        if entry is not None:
            extra["matched_ref"] = "inventory.materials[%d]" % (
                inv_materials.index(entry),)
            if spec and entry.get("spec") and _norm(spec) != _norm(entry.get("spec")):
                status, basis = "procurement", (
                    "库存有同名材料但规格不符（%s vs %s），需采购"
                    % (spec, entry.get("spec")))
                add_violation(env, "CONSUMABLE_SPEC_MISMATCH",
                              target=label + " " + name,
                              expected=spec, actual=entry.get("spec"),
                              locator=extra["matched_ref"])
            else:
                status, basis = "available", "名称/规格与 inventory 匹配"
                if spec and not entry.get("spec"):
                    mark_unchecked(env, label + " 规格比对",
                                   "库存未记录规格，仅按名称匹配")
        elif any(_norm(name) in p for p in consumable_pool):
            status, basis = "available", "在库存 equipment.consumables 中找到"
        elif any(k in item for k in PROCUREMENT_HINT_KEYS):
            status, basis = "procurement", "inventory 无该材料，方案给出采购信息"
        else:
            status, basis = "unavailable", "inventory 无该材料且无采购信息"
            if not item.get("alternative"):
                add_violation(env, "RESOURCE_UNAVAILABLE",
                              target=label + " " + name,
                              expected="不可获得项须给出替代方案",
                              actual=basis, locator=label)
        # 数量
        req_q, av_q = item.get("qty"), None
        if entry is not None:
            av_q = entry.get("qty")
        if isinstance(req_q, (int, float)) and isinstance(av_q, (int, float)):
            extra["qty_check"] = {"required": req_q, "available": av_q,
                                  "shortage": max(0, req_q - av_q)}
        _record("materials", name, status, basis, **extra)

    env["metrics"].update({
        "equipment_items": len(report["equipment"]),
        "material_items": len(report["materials"]),
        "status_count": status_count,
    })
    out = _write_report(env, ns, "resources_report.json", report)
    if env["status"] == "violation":
        env["next_actions"].append(
            "按 resources 报告处理 PRECISION_INSUFFICIENT / 缺配件耗材 / "
            "RESOURCE_UNAVAILABLE：升级设备精度、补采购或给出替代后重跑。")
    env["summary"] = "resources: %d 设备 + %d 材料，状态分布 %s" % (
        len(report["equipment"]), len(report["materials"]), status_count)
    env["metrics"]["report"] = out
    return env


# ---------------------------------------------------------------------------
# ethics：伦理安全条目核对
# ---------------------------------------------------------------------------

def _iter_ethics_entries(proto):
    """→ [(label, name, basis, locator)]，覆盖 ethics 对象/列表与 steps 内嵌。"""
    entries = []

    def _consume(blob, label):
        if isinstance(blob, dict):
            for k, v in blob.items():
                if k in ETHICS_META_KEYS:
                    continue
                if isinstance(v, dict):
                    entries.append(("%s.%s" % (label, k), str(k),
                                    v.get("basis"), v.get("locator")))
                elif isinstance(v, list):
                    for j, e in enumerate(v):
                        _consume_item(e, "%s.%s[%d]" % (label, k, j), str(k))
                elif v is True:
                    entries.append(("%s.%s" % (label, k), str(k), None, None))
                elif isinstance(v, str):
                    entries.append(("%s.%s" % (label, k), str(k), v, None))

    def _consume_item(e, label, default_name=""):
        if isinstance(e, dict):
            entries.append((label,
                            str(e.get("item") or e.get("name")
                                or default_name),
                            e.get("basis"), e.get("locator")))
        elif isinstance(e, str):
            entries.append((label, e, None, None))

    eth = proto.get("ethics")
    if isinstance(eth, dict):
        _consume(eth, "ethics")
    elif isinstance(eth, list):
        for i, e in enumerate(eth):
            _consume_item(e, "ethics[%d]" % i)
    for i, step in enumerate(_as_list(proto.get("steps"))):
        if isinstance(step, dict) and "ethics" in step:
            blob = step["ethics"]
            if isinstance(blob, list):
                for j, e in enumerate(blob):
                    _consume_item(e, "steps[%d].ethics[%d]" % (i, j))
            else:
                _consume_item(blob, "steps[%d].ethics" % i)
    return entries


def _find_approval(proto):
    blobs = []
    for key in ("ethics", "ethics_approval", "approval", "ethics_compliance"):
        v = proto.get(key)
        if isinstance(v, dict):
            blobs.append(v)
        elif isinstance(v, list):
            blobs.extend(x for x in v if isinstance(x, dict))
    no = inst = None
    for b in blobs:
        for k in APPROVAL_KEYS_NO:
            if isinstance(b.get(k), str) and b[k].strip():
                no = b[k].strip()
                break
        for k in APPROVAL_KEYS_INSTITUTION:
            if isinstance(b.get(k), str) and b[k].strip():
                inst = b[k].strip()
                break
    return no, inst


def cmd_ethics(env, ns):
    proto = read_json(_require_arg(ns, "protocol"))
    if not isinstance(proto, dict):
        fail_command("PROTOCOL_INVALID", "protocol JSON must be an object")
    rules = read_json(ns.rules, required=False) if getattr(ns, "rules", None) \
        else None
    if rules is not None and not isinstance(rules, dict):
        fail_command("RULES_INVALID", "rules JSON must be an object")

    if rules and isinstance(rules.get("required_items"), list) \
            and rules["required_items"]:
        required = [str(r) for r in rules["required_items"] if str(r).strip()]
        rules_source = "rules.required_items"
    else:
        required = list(DEFAULT_ETHICS_ITEMS)
        rules_source = "内置默认五条目"

    # 按方案类型适配：involves 声明时仅要求被触发的条目
    involves = proto.get("involves")
    applicable = required
    if isinstance(involves, dict):
        applicable = [r for r in required
                      if any(involves.get(t) for t in ETHICS_TRIGGERS.get(r, ()))]

    entries = _iter_ethics_entries(proto)
    report_items = []
    for r in applicable:
        hit = next((e for e in entries
                    if e[1] and (r in e[1] or e[1] in r)), None)
        if hit is None:
            add_violation(env, "ETHICS_ITEM_MISSING", target=r,
                          expected="protocol.ethics 或 steps[].ethics 覆盖该条目",
                          actual=None, locator="protocol.ethics")
            report_items.append({"item": r, "applicable": True,
                                 "covered": False, "basis": None,
                                 "locator": None})
        else:
            report_items.append({"item": r, "applicable": True,
                                 "covered": True, "entry": hit[0],
                                 "basis": hit[2], "locator": hit[3]})

    # ② 每条覆盖都要有依据定位
    for label, name, basis, locator in entries:
        if not (isinstance(basis, str) and basis.strip()) and \
                not (isinstance(locator, str) and locator.strip()):
            add_violation(env, "ETHICS_BASIS_MISSING", target=label,
                          expected="条目附 basis（伦理规范条目）或 locator",
                          actual=None, locator=label)

    # ③ 涉及受试者 → 审批编号/机构非空
    approval_required = "受试者知情同意" in applicable
    approval_no, approval_inst = _find_approval(proto)
    if approval_required:
        if not approval_no:
            add_violation(env, "ETHICS_APPROVAL_MISSING",
                          target="ethics_approval.approval_no",
                          expected="涉及受试者时伦理审批编号非空",
                          actual=None, locator="protocol.ethics_approval")
        if not approval_inst:
            add_violation(env, "ETHICS_APPROVAL_MISSING",
                          target="ethics_approval.institution",
                          expected="涉及受试者时审批机构/委员会非空",
                          actual=None, locator="protocol.ethics_approval")

    skipped = [r for r in required if r not in applicable]
    report = {
        "rules_source": rules_source,
        "required_items": required,
        "skipped_by_involves": skipped,
        "applicable_items": applicable,
        "items": report_items,
        "entries_total": len(entries),
        "approval": {"required": approval_required,
                     "approval_no": approval_no,
                     "institution": approval_inst},
    }
    env["metrics"].update({
        "ethics_items": len(applicable),
        "covered": sum(1 for i in report_items if i["covered"]),
        "entries_total": len(entries),
    })
    out = _write_report(env, ns, "ethics_report.json", report)
    if env["status"] == "violation":
        env["next_actions"].append(
            "补齐 ethics 缺条目/依据定位，或取得伦理审批编号后重跑 expkit ethics；"
            "审批未落地前相关受试者步骤不得放行。")
    env["summary"] = "ethics: %d/%d 条目覆盖, 审批 %s" % (
        env["metrics"]["covered"], len(applicable),
        "已登记" if (approval_no and (not approval_required or approval_inst))
        else "缺失/不涉及")
    env["metrics"]["report"] = out
    return env


# ---------------------------------------------------------------------------
# verify：证据回链核验
# ---------------------------------------------------------------------------

def _locate_in_text(text, locator, quote):
    """→ (found, detail)。页码按换页符分页；行号按行；其余按条目编号原文。"""
    lines = text.splitlines()
    m = LINE_LOC.match(locator)
    if m:
        lo = int(m.group(1))
        hi = int(m.group(2) or lo)
        if lo < 1 or hi > len(lines):
            return False, "行号越界 %s（文件共 %d 行）" % (locator, len(lines))
        segment = "\n".join(lines[lo - 1:hi])
        if quote and quote not in segment:
            return False, "quote 不在定位行 %s 内" % locator
        return True, "行 %d-%d 定位成功" % (lo, hi)
    m = PAGE_LOC.match(locator)
    if m:
        pages = text.split("\f")
        pno = int(m.group(1))
        if pno < 1 or pno > len(pages):
            return False, "页码越界 %s（文件共 %d 页）" % (locator, len(pages))
        if quote and quote not in pages[pno - 1]:
            return False, "quote 不在第 %d 页内" % pno
        return True, "第 %d 页定位成功" % pno
    if locator in text:
        return True, "条目编号原文定位成功"
    return False, "条目编号 %r 未在文件中出现" % locator


def cmd_verify(env, ns):
    res = read_json(_require_arg(ns, "result"))
    source_root = _require_arg(ns, "source_root")
    if not isinstance(res, dict):
        fail_command("RESULT_INVALID", "result JSON must be an object")
    if not os.path.isdir(source_root):
        fail_command("SOURCE_ROOT_MISSING",
                     "source root %s is not a directory" % source_root,
                     {"path": source_root})
    root = os.path.realpath(source_root)

    evidence = res.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        add_violation(env, "EVIDENCE_MISSING", target="evidence",
                      expected="非空数组 [{claim, source_file, locator}]",
                      actual=evidence, locator="result.evidence")
        evidence = []

    report = []
    cache = {}
    verified_count = 0
    for i, ev in enumerate(evidence):
        if not isinstance(ev, dict):
            add_violation(env, "EVIDENCE_MALFORMED", target="evidence[%d]" % i,
                          expected="对象", actual=ev, locator="result.evidence")
            continue
        claim = ev.get("claim")
        src = ev.get("source_file")
        locator = ev.get("locator")
        quote = ev.get("quote")
        entry = {"claim": claim, "file": src, "locator": locator,
                 "verified": False, "sha256": None}
        bad = False
        for key, val in (("claim", claim), ("source_file", src),
                         ("locator", locator)):
            if not isinstance(val, str) or not val.strip():
                add_violation(env, "EVIDENCE_MALFORMED",
                              target="evidence[%d].%s" % (i, key),
                              expected="非空字符串", actual=val,
                              locator="result.evidence[%d]" % i)
                bad = True
        if bad:
            report.append(entry)
            continue

        full = os.path.realpath(os.path.join(root, src))
        try:
            within_root = os.path.commonpath([root, full]) == root
        except ValueError:
            within_root = False
        if not within_root or not os.path.isfile(full):
            add_violation(env, "EVIDENCE_FILE_MISSING",
                          target="evidence[%d]" % i,
                          expected="source_file 位于 source_root 下且存在",
                          actual=src, locator=src)
            report.append(entry)
            continue

        try:
            with open(full, encoding="utf-8-sig") as fh:
                text = fh.read()
        except (OSError, UnicodeError) as exc:
            add_violation(env, "EVIDENCE_FILE_UNREADABLE",
                          target="evidence[%d]" % i,
                          expected="可读的 UTF-8 文本", actual=str(exc),
                          locator=src)
            report.append(entry)
            continue

        found, detail = _locate_in_text(text, locator.strip(), quote)
        if not found:
            add_violation(env, "LOCATOR_NOT_FOUND",
                          target="evidence[%d]" % i,
                          expected="locator（页码/行号/条目编号）在文件中可定位",
                          actual="%s @ %s" % (locator, src), locator=src,
                          detail=detail)
            report.append(entry)
            continue

        digest = cache.get(full)
        if digest is None:
            digest = sha256_file(full)
            cache[full] = digest
            bind_artifact(env, full)
        entry.update(verified=True, sha256=digest, detail=detail)
        verified_count += 1
        report.append(entry)

    env["metrics"].update({
        "evidence_total": len(report),
        "evidence_verified": verified_count,
    })
    out = _write_report(env, ns, "verify_report.json", {"evidence": report})
    if env["status"] == "violation":
        env["next_actions"].append(
            "修复 result.evidence：补真实 source_file、把 locator 改为文件中"
            "存在的行号/条目编号后重跑 expkit verify；无法修复的证据按未核实处理。")
    env["summary"] = "verify: %d/%d 条证据回链核验通过" % (
        verified_count, len(report))
    env["metrics"]["report"] = out
    return env
