#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""designkit.py — exp-design E1 实验方案设计内核（纯 Python 3 标准库）。

实现 5 个子命令（签名固定 (env, ns)，就地填 env，绝不 finalize/exit）：

  check     结构完整性核对：可检验假设 / 变量操作定义 / 三类变量标注 / 设备材料绑定
  controls  对照组设计核对：≥2 类对照 / 每个对照声明排除的混杂 / 对照覆盖目标变量
  params    参数范围核对：spec 区间内 / 单位一致 / 互斥对 / 取值依据回链
  schedule  排期与成本：并行组取最大、串行求和、关键路径、预算、样本量
  risks     风险预案核对：四类失败模式覆盖 / 判据+止损点+替代路径三字段

来源：competition-p5/dec-experiment-q1/submission/scripts/exp_tool.py（76/76 bench）
  - cmd_check/cmd_controls/cmd_params 的逐字段缺漏核对与 locator 风格
  - cmd_schedule 的时长解析与关键路径思想（此处按 parallel_group 语义实算）
  - cmd_riskgen 的失败模式关键词覆盖判定

铁律：纯标准库；破损 JSON/缺字段 → FigkitError 或 mark_unchecked，绝不裸异常；
每条判断给 locator（字段路径）；排期/成本真算；next_actions 给人工接管步骤。
"""
import json
import math
import os

try:  # 包内引用（expkit 引擎）
    from .envelope import (FigkitError, add_violation, bind_artifact,
                           fail_command, mark_unchecked, read_json)
except ImportError:  # 允许脱离包上下文直接调试
    from envelope import (FigkitError, add_violation, bind_artifact,
                          fail_command, mark_unchecked, read_json)

__all__ = ["cmd_check", "cmd_controls", "cmd_params", "cmd_schedule", "cmd_risks"]

MODULE_VERSION = "1.0.0"

VARIABLE_KINDS = ("independent", "dependent", "confounder")
CONTROL_TYPES = ("blank", "positive", "negative", "dose_gradient")
RISK_MODES = ("污染", "无信号", "重复性差", "样本不足")


# ================================================================ 基础工具

def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _load_protocol(ns):
    path = getattr(ns, "protocol", None)
    if not path:
        fail_command("USAGE_ERROR", "缺少 --protocol 方案 JSON 路径")
    proto = read_json(path)
    if not isinstance(proto, dict):
        fail_command("PROTOCOL_INVALID", "%s 顶层必须是 JSON 对象" % path,
                     {"path": path})
    return proto


def _write_report(env, ns, payload):
    """把报告数据写到 ns.out 并绑定哈希；无 --out 时只留信封指标。"""
    out = getattr(ns, "out", None)
    if not out:
        mark_unchecked(env, "report_file", "未提供 --out，报告仅存在于信封 metrics")
        return None
    try:
        parent = os.path.dirname(os.path.abspath(out))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "无法写出报告 %s: %s" % (out, exc),
                     {"path": out})
    bind_artifact(env, out, must_exist=True)
    return out


def _require_list(proto, key):
    value = proto.get(key)
    if not isinstance(value, list) or not value:
        return []
    return value


# ================================================================ E1-1 check

def cmd_check(env, ns):
    """结构完整性核对：假设可检验 / 变量操作定义 / 三类标注 / 步骤资源绑定。"""
    proto = _load_protocol(ns)

    # ① 可检验假设：hypothesis 非空且每条 falsifiable 非空
    hyps = proto.get("hypothesis")
    if not isinstance(hyps, list) or not hyps:
        add_violation(env, "HYPOTHESIS_NOT_FALSIFIABLE", target="hypothesis",
                      expected="非空假设数组", actual=hyps, locator="hypothesis")
        hyps = []
    for i, h in enumerate(hyps):
        if not isinstance(h, dict):
            add_violation(env, "HYPOTHESIS_NOT_FALSIFIABLE",
                          target="hypothesis[%d]" % i,
                          expected="对象{statement,falsifiable}", actual=type(h).__name__,
                          locator="hypothesis[%d]" % i)
            continue
        if not h.get("statement"):
            add_violation(env, "HYPOTHESIS_NOT_FALSIFIABLE",
                          target="hypothesis[%d].statement" % i,
                          expected="非空假设陈述", actual=h.get("statement"),
                          locator="hypothesis[%d].statement" % i)
        if not h.get("falsifiable"):
            add_violation(env, "HYPOTHESIS_NOT_FALSIFIABLE",
                          target="hypothesis[%d].falsifiable" % i,
                          expected="非空可证伪判据", actual=h.get("falsifiable"),
                          locator="hypothesis[%d].falsifiable" % i)

    # ② 变量操作定义：kind/unit/measure 必填
    variables = proto.get("variables")
    kinds = []
    if not isinstance(variables, list) or not variables:
        add_violation(env, "VARIABLE_UNDEFINED", target="variables",
                      expected="非空变量数组", actual=variables, locator="variables")
        variables = []
    for i, v in enumerate(variables):
        if not isinstance(v, dict):
            add_violation(env, "VARIABLE_UNDEFINED", target="variables[%d]" % i,
                          expected="对象{name,kind,unit,measure}", actual=type(v).__name__,
                          locator="variables[%d]" % i)
            continue
        kind = v.get("kind")
        if kind not in VARIABLE_KINDS:
            add_violation(env, "VARIABLE_UNDEFINED", target="variables[%d].kind" % i,
                          expected="independent|dependent|confounder", actual=kind,
                          locator="variables[%d].kind" % i)
        else:
            kinds.append(kind)
        for key in ("unit", "measure"):
            if not v.get(key):
                add_violation(env, "VARIABLE_UNDEFINED",
                              target="variables[%d].%s" % (i, key),
                              expected="非空操作定义字段", actual=v.get(key),
                              locator="variables[%d].%s" % (i, key))

    # ③ 三类标注齐全：混杂必须列出
    for needed in VARIABLE_KINDS:
        if needed not in kinds:
            code = "CONFOUNDER_MISSING" if needed == "confounder" else "VARIABLE_UNDEFINED"
            add_violation(env, code, target="variables",
                          expected="至少一个 kind=%s 的变量" % needed,
                          actual=sorted(set(kinds)), locator="variables")

    # ④ 设备材料绑定：每步有 equipment/materials
    steps = proto.get("steps")
    if not isinstance(steps, list) or not steps:
        add_violation(env, "STEP_RESOURCE_UNBOUND", target="steps",
                      expected="非空步骤数组且每步绑定 equipment/materials",
                      actual=steps, locator="steps")
        steps = []
    for i, s in enumerate(steps):
        if not isinstance(s, dict):
            add_violation(env, "STEP_RESOURCE_UNBOUND", target="steps[%d]" % i,
                          expected="对象{equipment,materials}", actual=type(s).__name__,
                          locator="steps[%d]" % i)
            continue
        for key in ("equipment", "materials"):
            if not s.get(key):
                add_violation(env, "STEP_RESOURCE_UNBOUND",
                              target="steps[%d].%s" % (i, key),
                              expected="非空设备/材料绑定", actual=s.get(key),
                              locator="steps[%d].%s" % (i, key))

    env["metrics"]["check"] = {
        "title": proto.get("title"), "hypotheses": len(hyps),
        "variables": len(variables), "variable_kinds": sorted(set(kinds)),
        "steps": len(steps),
    }
    env["next_actions"].append(
        "按 violations[].locator 逐条补齐 hypothesis/variables/steps 字段后重跑 "
        "expkit.py check --protocol <proto.json> --out <report.json>")
    _write_report(env, ns, {
        "command": "check", "module_version": MODULE_VERSION,
        "protocol_title": proto.get("title"),
        "counts": env["metrics"]["check"],
        "violations": env["violations"], "unchecked": env["unchecked"],
    })


# ================================================================ E1-2 controls

def cmd_controls(env, ns):
    """对照组设计核对：≥2 类 / 每个对照声明排除的混杂 / 覆盖目标变量。"""
    proto = _load_protocol(ns)
    controls = _require_list(proto, "controls")

    # ① controls ≥2 类（blank/positive/negative/dose_gradient 任一组合）
    present = []
    for i, c in enumerate(controls):
        if not isinstance(c, dict):
            add_violation(env, "CONTROL_PURPOSE_MISSING", target="controls[%d]" % i,
                          expected="对照对象", actual=type(c).__name__,
                          locator="controls[%d]" % i)
            continue
        ctype = c.get("type")
        if ctype in CONTROL_TYPES:
            present.append(ctype)
        else:
            mark_unchecked(env, "controls[%d].type" % i,
                           "未知对照类型 %r，不计入 ≥2 类统计" % (ctype,))
    if len(set(present)) < 2:
        add_violation(env, "CONTROL_INSUFFICIENT", target="controls",
                      expected="≥2 类对照（%s）" % "/".join(CONTROL_TYPES),
                      actual=sorted(set(present)), locator="controls")

    # ② 每个对照声明排除的混杂
    for i, c in enumerate(controls):
        if isinstance(c, dict) and not c.get("excludes_confounder"):
            add_violation(env, "CONTROL_PURPOSE_MISSING",
                          target="controls[%d].excludes_confounder" % i,
                          expected="非空：声明该对照排除的混杂", actual=c.get("excludes_confounder"),
                          locator="controls[%d].excludes_confounder" % i)

    # ③ 对照与研究目标匹配：hypothesis 涉及的变量须被 controls[].covers 覆盖
    variables = _require_list(proto, "variables")
    var_names = {v.get("name") for v in variables
                 if isinstance(v, dict) and v.get("name")}
    targets = set()
    for h in _require_list(proto, "hypothesis"):
        if isinstance(h, dict):
            targets.update(x for x in (h.get("variables") or []) if x in var_names)
    if not targets:  # 假设未显式点名变量时，至少覆盖全部自变量
        targets = {v.get("name") for v in variables
                   if isinstance(v, dict) and v.get("kind") == "independent"}
    covered = set()
    for i, c in enumerate(controls):
        if not isinstance(c, dict):
            continue
        covers = c.get("covers")
        if covers is None:
            mark_unchecked(env, "controls[%d].covers" % i,
                           "对照未声明 covers 变量列表，无法核对目标匹配")
        else:
            covered.update(x for x in covers if isinstance(x, str))
    for name in sorted(targets):
        if name not in covered:
            add_violation(env, "CONTROL_TARGET_MISMATCH", target=name,
                          expected="至少一个对照 covers 覆盖该目标变量",
                          actual=sorted(covered), locator="controls[*].covers")

    env["metrics"]["controls"] = {
        "controls": len(controls), "control_types": sorted(set(present)),
        "target_variables": sorted(targets), "covered_variables": sorted(covered),
    }
    env["next_actions"].append(
        "对照不足或目标未覆盖时，由人工按研究目标补设对照并在 covers 中点名变量，"
        "重跑 expkit.py controls --protocol <proto.json> --out <report.json>")
    _write_report(env, ns, {
        "command": "controls", "module_version": MODULE_VERSION,
        "protocol_title": proto.get("title"),
        "counts": env["metrics"]["controls"],
        "violations": env["violations"], "unchecked": env["unchecked"],
    })


# ================================================================ E1-3 params

def cmd_params(env, ns):
    """参数范围核对：spec [min,max] / 单位一致 / 互斥对 / 取值依据。"""
    proto = _load_protocol(ns)
    spec_path = getattr(ns, "spec", None)
    if not spec_path:
        fail_command("USAGE_ERROR", "缺少 --spec 可行域 spec JSON 路径")
    spec = read_json(spec_path)
    if not isinstance(spec, dict):
        fail_command("SPEC_INVALID", "%s 顶层必须是 JSON 对象" % spec_path,
                     {"path": spec_path})
    spec_params = spec.get("params")
    if not isinstance(spec_params, dict):
        fail_command("SPEC_INVALID", "spec.params 必须是 {name:{unit,min,max,...}} 对象",
                     {"locator": "params"})
    mutex = spec.get("mutex") or []
    if not isinstance(mutex, list):
        fail_command("SPEC_INVALID", "spec.mutex 必须是互斥参数对数组",
                     {"locator": "mutex"})

    params = _require_list(proto, "params")
    enabled = {}
    for i, p in enumerate(params):
        if not isinstance(p, dict):
            add_violation(env, "PARAM_OUT_OF_RANGE", target="params[%d]" % i,
                          expected="参数对象{name,value,unit,source}",
                          actual=type(p).__name__, locator="params[%d]" % i)
            continue
        name = p.get("name")
        if p.get("enabled", True):
            enabled[name] = True
        rule = spec_params.get(name)
        # ④ 参数有依据（source 回链手册/文献/预实验）
        if not p.get("source"):
            add_violation(env, "PARAM_SOURCE_MISSING",
                          target="params[%d].source" % i,
                          expected="非空：手册/文献/预实验出处", actual=p.get("source"),
                          locator="params[%d].source" % i)
        if rule is None:
            mark_unchecked(env, "params[%d](%s)" % (i, name),
                           "spec.params 未声明该参数限值，无法核对范围")
            continue
        # ② 单位与 spec 一致
        if p.get("unit") != rule.get("unit"):
            add_violation(env, "UNIT_MISMATCH", target="params[%d].unit" % i,
                          expected=rule.get("unit"), actual=p.get("unit"),
                          locator="params[%d].unit" % i)
            continue  # 单位不一致则数值不可比，不再判范围
        # ① 每参数在 spec [min,max] 内
        value, lo, hi = p.get("value"), rule.get("min"), rule.get("max")
        if not _num(value):
            add_violation(env, "PARAM_OUT_OF_RANGE",
                          target="params[%d].value" % i,
                          expected="有限数值", actual=value,
                          locator="params[%d].value" % i)
            continue
        if not (_num(lo) and _num(hi)) or lo > hi:
            mark_unchecked(env, "spec.params.%s" % name,
                           "spec 限值非法(min=%r,max=%r)，无法核对" % (lo, hi))
            continue
        if value < lo or value > hi:
            add_violation(env, "PARAM_OUT_OF_RANGE",
                          target="params[%d].value" % i,
                          expected=[lo, hi], actual=value,
                          locator="params[%d].value" % i)

    # ③ 互斥参数对未同时启用
    for j, pair in enumerate(mutex):
        if (isinstance(pair, list) and len(pair) == 2
                and pair[0] in enabled and pair[1] in enabled):
            add_violation(env, "MUTEX_VIOLATION", target="spec.mutex[%d]" % j,
                          expected="互斥参数对不同时启用", actual=pair,
                          locator="mutex[%d]" % j)

    env["metrics"]["params"] = {"params": len(params), "enabled": sorted(enabled),
                                "mutex_pairs": len(mutex)}
    env["next_actions"].append(
        "越界参数仅在 spec [min,max] 内由人工重取样并保留 source 回链；"
        "互斥对由人工二选一后将另一个 enabled=false，重跑 expkit.py params")
    _write_report(env, ns, {
        "command": "params", "module_version": MODULE_VERSION,
        "protocol_title": proto.get("title"),
        "counts": env["metrics"]["params"],
        "violations": env["violations"], "unchecked": env["unchecked"],
    })


# ================================================================ E1-4 schedule

def cmd_schedule(env, ns):
    """排期与成本：并行组取最大、串行组求和、关键路径、预算、样本量。

    steps[i] = {id, duration_min, parallel_group, cost}：
    同一 parallel_group 的步骤并行（组时长取最大），不同组按出现顺序串行；
    无 parallel_group 的步骤视为独立串行组。关键路径 = 每组时长最大步骤的序列。
    """
    proto = _load_protocol(ns)
    steps = _require_list(proto, "steps")
    if not steps:
        add_violation(env, "STEP_MISSING", target="steps",
                      expected="非空步骤数组", actual=steps, locator="steps")

    groups = []          # [(group_key, [step,...])]，按首次出现排序
    seen = {}
    total_cost = 0.0
    for i, s in enumerate(steps):
        if not isinstance(s, dict):
            add_violation(env, "STEP_DURATION_INVALID", target="steps[%d]" % i,
                          expected="步骤对象{duration_min,cost}", actual=type(s).__name__,
                          locator="steps[%d]" % i)
            continue
        sid = s.get("id") or "steps[%d]" % i
        dur = s.get("duration_min")
        if not _num(dur) or dur < 0:
            add_violation(env, "STEP_DURATION_INVALID",
                          target="steps[%d].duration_min" % i,
                          expected="非负有限分钟数", actual=dur,
                          locator="steps[%d].duration_min" % i)
            dur = 0.0
        cost = s.get("cost", 0.0)
        if not _num(cost) or cost < 0:
            add_violation(env, "STEP_COST_INVALID",
                          target="steps[%d].cost" % i,
                          expected="非负有限数", actual=cost,
                          locator="steps[%d].cost" % i)
            cost = 0.0
        total_cost += cost
        gkey = s.get("parallel_group")
        # 组号允许整数（spec 模板印的就是 int），统一归一为字符串 key
        gkey = str(gkey) if gkey is not None and gkey != "" else "__serial__%d" % i
        if gkey not in seen:
            seen[gkey] = len(groups)
            groups.append((gkey, []))
        groups[seen[gkey]][1].append({"id": sid, "duration_min": dur,
                                      "explicit_group": bool(s.get("parallel_group"))})

    critical_path, parallel_groups = [], []
    total_minutes = 0.0
    for gkey, members in groups:
        gdur = max(m["duration_min"] for m in members)
        total_minutes += gdur
        critical_path.extend(m["id"] for m in members
                             if m["duration_min"] == gdur)
        if gkey and not gkey.startswith("__serial__"):
            parallel_groups.append({"group": gkey,
                                    "steps": [m["id"] for m in members],
                                    "duration_min": gdur})

    # ④ 样本量估计：dependent 变量的 measure.n_per_group
    sample_sizes = {}
    for i, v in enumerate(_require_list(proto, "variables")):
        if not isinstance(v, dict) or v.get("kind") != "dependent":
            continue
        measure = v.get("measure")
        npg = measure.get("n_per_group") if isinstance(measure, dict) else None
        if _num(npg) and npg > 0:
            sample_sizes[v.get("name") or "variables[%d]" % i] = npg
        else:
            mark_unchecked(env, "variables[%d].measure.n_per_group" % i,
                           "因变量未给 n_per_group，样本量无法估计")

    schedule = {"critical_path": critical_path,
                "total_minutes": round(total_minutes, 6),
                "total_cost": round(total_cost, 6),
                "parallel_groups": parallel_groups,
                "sample_size": {"n_per_group": sample_sizes,
                                "total_samples": (sum(sample_sizes.values())
                                                  if sample_sizes else None)}}
    env["metrics"]["schedule"] = {"total_minutes": schedule["total_minutes"],
                                  "total_cost": schedule["total_cost"],
                                  "steps": len(steps),
                                  "parallel_groups": len(parallel_groups)}
    env["next_actions"].append(
        "核对 critical_path 与 total_cost 后由人工确认档期与预算；"
        "超窗口时给并行/分批/缩样本三个选项由 decision_owner 选择，不得静默压缩")
    _write_report(env, ns, schedule)


# ================================================================ E1-5 risks

def cmd_risks(env, ns):
    """风险预案核对：四类失败模式覆盖 + 每条 risks 三字段齐全。"""
    proto = _load_protocol(ns)
    risks = _require_list(proto, "risks")
    if not risks:
        add_violation(env, "RISK_MODE_UNCOVERED", target="risks",
                      expected="非空风险数组", actual=risks, locator="risks")

    # ② 每条 risks 有 criterion / stop_loss / fallback
    mode_texts = []
    for i, r in enumerate(risks):
        if not isinstance(r, dict):
            add_violation(env, "RISK_INCOMPLETE", target="risks[%d]" % i,
                          expected="风险对象{criterion,stop_loss,fallback}",
                          actual=type(r).__name__, locator="risks[%d]" % i)
            continue
        for key in ("criterion", "stop_loss", "fallback"):
            if not r.get(key):
                add_violation(env, "RISK_INCOMPLETE",
                              target="risks[%d].%s" % (i, key),
                              expected="非空字段", actual=r.get(key),
                              locator="risks[%d].%s" % (i, key))
        mode_texts.append(str(r.get("failure_mode") or r.get("mode") or ""))

    # ① 每类常见失败模式至少 1 条覆盖
    covered, uncovered = [], []
    for mode in RISK_MODES:
        if any(mode in t for t in mode_texts):
            covered.append(mode)
        else:
            uncovered.append(mode)
            add_violation(env, "RISK_MODE_UNCOVERED", target=mode,
                          expected="risks 中至少 1 条覆盖该失败模式",
                          actual=sorted(t for t in mode_texts if t),
                          locator="risks[*].failure_mode")

    env["metrics"]["risks"] = {"risks": len(risks), "covered_modes": covered,
                               "uncovered_modes": uncovered}
    env["next_actions"].append(
        "为未覆盖失败模式 %s 各补一条 {failure_mode,criterion,stop_loss,fallback}，"
        "由人工确认止损点后重跑 expkit.py risks" % ("/".join(uncovered) or "无"))
    _write_report(env, ns, {
        "command": "risks", "module_version": MODULE_VERSION,
        "protocol_title": proto.get("title"),
        "counts": env["metrics"]["risks"],
        "violations": env["violations"], "unchecked": env["unchecked"],
    })
