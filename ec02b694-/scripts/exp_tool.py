#!/usr/bin/env python3
"""Constraint-aware bounded parameter optimization; standard library only.

Commands:
  optimize PROBLEM --out OPTIMIZATION   finite grid (exhaustive or staged) + constraints + Pareto + cost
  replay PROBLEM RESULT                 recompute and byte-compare result.optimization
  audit RESULT                          versions, evidence, metrics/search/cost/exceptions/gain
  params RESULT --spec LIMITS           inverse-check limits, steps and selected values
  verify RESULT --source-root DIR       SHA-256 + JSON pointer/verbatim quote validation
  gain BASELINE SKILL --out OUTPUT      fair same-input measured quality/efficiency record
  fit DATA --out FITMODEL               least-squares response model + residual uncertainty (stdlib)
  fit DATA --validate FITMODEL          recompute the fit and compare stored coefficients/hash
  diagnose PROBLEM --out REPORT         infeasibility relief report from real arithmetic
  contract RESULT --case CASE           every output_contract field present, non-empty, case_id bound
  gate RESULT --problem P [--spec S] [--source-root D] [--case C]
                                        the three "did we do it right" conditions, machine checked
  schema RESULT                         alias for audit

The optimizer evaluates only models explicitly supplied in PROBLEM. It does not invent
scientific responses or call measured predictions observations. All arithmetic uses Decimal.
"""
import copy
import hashlib
import itertools
import json
import math
import os
import re
import sys
from decimal import Decimal, InvalidOperation, getcontext
from fractions import Fraction

getcontext().prec = 28
TOOL_VERSION = "parameter-exp-tool-4.0.0"
SCHEMA_VERSION = "parameter-result-4.0.0"
OPT_SCHEMA = "bounded-grid-optimization-1.1.0"
FIT_SCHEMA = "response-fit-1.0.0"
STRATEGIES = {"exhaustive_grid", "staged_coarse_to_fine"}
STAGED_STOPS = {"budget_exhausted", "no_improvement_for_R_rounds", "staged_covered_full_domain"}
EXHAUSTIVE_STOPS = {"exhaustive_grid_complete", "no_feasible_solution_after_complete_grid"}
EXCEPTIONS = {"no_feasible_solution", "conflicting_constraints", "missing_data",
              "equipment_error", "conflicting_metrics", "insufficient_permissions"}
UNCHECKED_KINDS = {"missing_material", "undecidable", "run_failure", "not_applicable"}
CONFIRM_CATEGORIES = {"safety", "ethics", "equipment_availability", "method_review"}
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def reject_constant(value):
    raise ValueError("non-finite JSON number: " + value)


def load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle, parse_constant=reject_constant)


def emit(value):
    print(json.dumps(value, ensure_ascii=False, sort_keys=True))


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def object_hash(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def dec(value, label, errors):
    if value is None or isinstance(value, bool):
        errors.append(label + " 必须为有限数值")
        return None
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            raise InvalidOperation
        return number
    except (InvalidOperation, ValueError, TypeError):
        errors.append(label + " 必须为有限数值")
        return None


def decimal_text(value):
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def linear(model, values, label, errors):
    if not isinstance(model, dict):
        errors.append(label + " 缺显式线性模型")
        return None
    answer = dec(model.get("intercept"), label + ".intercept", errors)
    coefficients = model.get("coefficients")
    if not isinstance(coefficients, dict):
        errors.append(label + ".coefficients 必须为对象")
        return answer
    for name, coefficient in coefficients.items():
        if name not in values:
            errors.append(label + " 引用了未声明参数 " + name)
            continue
        c = dec(coefficient, label + ".coefficients." + name, errors)
        if answer is not None and c is not None:
            answer += c * values[name]
    return answer


def evidence_errors(evidence, label):
    errors = []
    if not isinstance(evidence, list) or not evidence:
        return [label + " 至少一条 evidence"]
    for i, ev in enumerate(evidence):
        where = "%s[%d]" % (label, i)
        if not isinstance(ev, dict):
            errors.append(where + " 必须为对象")
            continue
        for key in ("source_id", "location", "quote", "sha256"):
            if not isinstance(ev.get(key), str) or not ev.get(key):
                errors.append(where + "." + key + " 缺失")
        if not HEX64.match(str(ev.get("sha256", ""))):
            errors.append(where + ".sha256 非法")
    return errors


def evidence_items(d):
    for i, row in enumerate(d.get("judgments") or []):
        yield "judgments[%d].evidence" % i, row.get("evidence")
    for i, row in enumerate(d.get("parameters") or []):
        yield "parameters[%d].evidence" % i, row.get("evidence")
    for i, row in enumerate(d.get("response_metrics") or []):
        yield "response_metrics[%d].evidence" % i, row.get("evidence")


def validate_problem(problem):
    errors = []
    if not isinstance(problem, dict):
        return ["problem 顶层必须为对象"]
    for key in ("problem_version", "parameters", "limits", "responses", "costs", "search"):
        if key not in problem:
            errors.append("problem 缺 " + key)
    parameters = problem.get("parameters") or {}
    if not parameters:
        errors.append("至少一个有限参数域")
    domains = {}
    total = 1
    for name, row in parameters.items():
        values = row.get("values") if isinstance(row, dict) else None
        if not isinstance(values, list) or not values:
            errors.append("parameters.%s.values 必须为非空有限数组" % name)
            continue
        if not row.get("unit"):
            errors.append("parameters.%s.unit 缺失" % name)
        domain = []
        seen = set()
        for i, value in enumerate(values):
            number = dec(value, "parameters.%s.values[%d]" % (name, i), errors)
            if number is not None:
                key = decimal_text(number)
                if key in seen:
                    errors.append("parameters.%s.values 重复 %s" % (name, key))
                seen.add(key)
                domain.append(number)
        domains[name] = domain
        total *= len(domain)
    maximum = (problem.get("search") or {}).get("max_evaluations")
    if not isinstance(maximum, int) or isinstance(maximum, bool) or maximum < 1:
        errors.append("search.max_evaluations 必须为正整数")
    elif total > maximum and (problem.get("search") or {}).get("strategy") == "exhaustive_grid":
        errors.append("网格规模 %d 超过 max_evaluations=%d；拒绝静默截断" % (total, maximum))
    strategy = (problem.get("search") or {}).get("strategy")
    if strategy not in STRATEGIES:
        errors.append("search.strategy 必须是 %s 之一；其它策略声明不适用并转专用流程" % "|".join(sorted(STRATEGIES)))
    if strategy == "staged_coarse_to_fine":
        patience = (problem.get("search") or {}).get("patience")
        if not isinstance(patience, int) or isinstance(patience, bool) or patience < 1:
            errors.append("staged_coarse_to_fine 需要 search.patience>=1（无改进多少轮即停）")
        if maximum < 1:
            errors.append("staged 需要 search.max_evaluations>=1")
    limits = problem.get("limits") or {}
    for name, domain in domains.items():
        limit = limits.get(name)
        if not isinstance(limit, dict):
            errors.append("limits.%s 缺失" % name)
            continue
        if limit.get("unit") != parameters[name].get("unit"):
            errors.append("limits.%s 单位与参数域不一致" % name)
        lo = dec(limit.get("min"), "limits.%s.min" % name, errors)
        hi = dec(limit.get("max"), "limits.%s.max" % name, errors)
        step = dec(limit.get("step"), "limits.%s.step" % name, errors)
        if not limit.get("source"):
            errors.append("limits.%s.source 缺失" % name)
        if lo is not None and hi is not None and lo > hi:
            errors.append("limits.%s min>max" % name)
        if step is not None and step <= 0:
            errors.append("limits.%s.step 必须>0" % name)
    for i, constraint in enumerate(problem.get("constraints") or []):
        label = "constraints[%d]" % i
        if not constraint.get("id") or constraint.get("op") not in {"<=", ">=", "=="}:
            errors.append(label + " 缺 id 或 op 非法")
        coefficients = constraint.get("coefficients")
        if not isinstance(coefficients, dict) or not coefficients:
            errors.append(label + ".coefficients 必须非空")
            continue
        for name, coefficient in coefficients.items():
            if name not in domains:
                errors.append(label + " 未声明参数 " + name)
            dec(coefficient, label + "." + name, errors)
        dec(constraint.get("value"), label + ".value", errors)
        if not constraint.get("source"):
            errors.append(label + ".source 缺失")
    responses = problem.get("responses") or {}
    if not responses:
        errors.append("至少一个响应指标")
    for name, response in responses.items():
        if response.get("direction") not in {"maximize", "minimize"}:
            errors.append("responses.%s.direction 非法" % name)
        weight = dec(response.get("weight"), "responses.%s.weight" % name, errors)
        if weight is not None and weight <= 0:
            errors.append("responses.%s.weight 必须>0" % name)
        if not response.get("unit"):
            errors.append("responses.%s.unit 缺失" % name)
        # Validate model shape with zero values; real evaluation repeats the arithmetic.
        linear(response.get("model"), {key: Decimal(0) for key in domains}, "responses.%s.model" % name, errors)
        for key in ("acceptable_min", "acceptable_max"):
            if key in response:
                dec(response[key], "responses.%s.%s" % (name, key), errors)
    costs = problem.get("costs") or {}
    for name in ("time_hours", "money", "samples"):
        cost = costs.get(name)
        if not isinstance(cost, dict):
            errors.append("costs.%s 缺失；时间/费用/样本必须共同权衡" % name)
            continue
        dec(cost.get("max"), "costs.%s.max" % name, errors)
        linear(cost.get("model"), {key: Decimal(0) for key in domains}, "costs.%s.model" % name, errors)
    return errors


def _evaluate_point(problem, names, values):
    """One grid point: hard filters + real response/cost arithmetic. No fabrication."""
    reasons = []
    for name in names:
        limit = problem["limits"][name]
        lo, hi, step = Decimal(str(limit["min"])), Decimal(str(limit["max"])), Decimal(str(limit["step"]))
        if values[name] < lo or values[name] > hi:
            reasons.append("parameter_range:" + name)
        if (values[name] - lo) % step != 0:
            reasons.append("parameter_step:" + name)
    for constraint in problem.get("constraints") or []:
        left = sum((Decimal(str(c)) * values[n] for n, c in constraint["coefficients"].items()), Decimal(0))
        right = Decimal(str(constraint["value"]))
        op = constraint["op"]
        valid = left <= right if op == "<=" else left >= right if op == ">=" else left == right
        if not valid:
            reasons.append("constraint:" + constraint["id"])
    responses = {}
    response_values = {}
    for name, response in problem["responses"].items():
        local_errors = []
        value = linear(response["model"], values, "responses." + name, local_errors)
        if local_errors:
            raise ValueError("; ".join(local_errors))
        response_values[name] = value
        responses[name] = decimal_text(value)
        if "acceptable_min" in response and value < Decimal(str(response["acceptable_min"])):
            reasons.append("response_min:" + name)
        if "acceptable_max" in response and value > Decimal(str(response["acceptable_max"])):
            reasons.append("response_max:" + name)
    costs, cost_values = {}, {}
    for name in ("time_hours", "money", "samples"):
        row = problem["costs"][name]
        value = linear(row["model"], values, "costs." + name, [])
        cost_values[name] = value
        costs[name] = decimal_text(value)
        if value > Decimal(str(row["max"])):
            reasons.append("budget:" + name)
    row = {"parameters": {n: decimal_text(values[n]) for n in names},
           "responses": responses, "costs": costs}
    return sorted(set(reasons)), row, response_values, cost_values


def _score_and_pareto(problem, feasible):
    """feasible: list of (row, response_values, cost_values). Returns (scored_rows, pareto_indices)."""
    response_names = sorted(problem["responses"])
    ranges = {}
    for name in response_names:
        vals = [item[1][name] for item in feasible]
        ranges[name] = (min(vals), max(vals)) if vals else (Decimal(0), Decimal(0))
    weight_sum = sum((Decimal(str(problem["responses"][n]["weight"])) for n in response_names), Decimal(0))
    scored = []
    for row, response_values, cost_values in feasible:
        desirability = {}
        utility = Decimal(0)
        for name in response_names:
            lo, hi = ranges[name]
            value = response_values[name]
            if hi == lo:
                score = Decimal(1)
            elif problem["responses"][name]["direction"] == "maximize":
                score = (value - lo) / (hi - lo)
            else:
                score = (hi - value) / (hi - lo)
            desirability[name] = decimal_text(score)
            utility += Decimal(str(problem["responses"][name]["weight"])) * score
        utility /= weight_sum
        new_row = copy.deepcopy(row)
        new_row["desirability"] = desirability
        new_row["score"] = decimal_text(utility)
        scored.append((new_row, response_values, cost_values))
    scored.sort(key=lambda item: (-Decimal(item[0]["score"]), canonical(item[0]["parameters"])))
    pareto = []
    for i, candidate in enumerate(scored):
        dominated = False
        for j, other in enumerate(scored):
            if i == j:
                continue
            better_or_equal = True
            strictly_better = False
            for name in response_names:
                a, b = candidate[1][name], other[1][name]
                direction = problem["responses"][name]["direction"]
                if direction == "maximize":
                    better_or_equal &= b >= a
                    strictly_better |= b > a
                else:
                    better_or_equal &= b <= a
                    strictly_better |= b < a
            for name in ("time_hours", "money", "samples"):
                a, b = candidate[2][name], other[2][name]
                better_or_equal &= b <= a
                strictly_better |= b < a
            if better_or_equal and strictly_better:
                dominated = True
                break
        if not dominated:
            pareto.append(candidate[0]["index"])
    return [item[0] for item in scored], pareto


def _combo_index(pos, sizes):
    index = 0
    for i, p in enumerate(pos):
        index = index * sizes[i] + p
    return index


def _run_exhaustive(problem, names, domains):
    rejected, feasible = [], []
    index = 0
    for combo in itertools.product(*domains):
        values = dict(zip(names, combo))
        reasons, row, response_values, cost_values = _evaluate_point(problem, names, values)
        row["index"] = index
        if reasons:
            row["rejection_reasons"] = reasons
            rejected.append(row)
        else:
            feasible.append((row, response_values, cost_values))
        index += 1
    stop = "exhaustive_grid_complete" if feasible else "no_feasible_solution_after_complete_grid"
    return rejected, feasible, stop, index


def _run_staged(problem, names, domains):
    """Coarse grid -> neighbour refinement around incumbent. Deterministic, budget-honest."""
    sizes = [len(d) for d in domains]
    total = 1
    for s in sizes:
        total *= s
    budget = problem["search"]["max_evaluations"]
    patience = problem["search"]["patience"]
    coarse = []
    for s in sizes:
        if s <= 3:
            coarse.append(list(range(s)))
        else:
            coarse.append(sorted({0, (s - 1) // 2, s - 1}))
    coarse_count = 1
    for c in coarse:
        coarse_count *= len(c)
    if coarse_count > budget:
        raise ValueError("粗网格点数 %d 超出 max_evaluations=%d；拒绝静默截断" % (coarse_count, budget))
    evaluated = {}
    rejected = []

    def evaluate_pos(pos):
        values = {names[i]: domains[i][pos[i]] for i in range(len(names))}
        reasons, row, rv, cv = _evaluate_point(problem, names, values)
        row["index"] = _combo_index(pos, sizes)
        evaluated[pos] = (reasons, row, rv, cv)
        if reasons:
            rejected_row = copy.deepcopy(row)
            rejected_row["rejection_reasons"] = reasons
            rejected.append(rejected_row)

    for combo in itertools.product(*coarse):
        evaluate_pos(combo)

    def feasible_items():
        return [(v[1], v[2], v[3]) for v in evaluated.values() if not v[0]]

    def incumbent():
        feas = feasible_items()
        if not feas:
            return None, None, None
        scored, _ = _score_and_pareto(problem, feas)
        best = scored[0]
        for pos, v in evaluated.items():
            if not v[0] and v[1]["index"] == best["index"]:
                return pos, best["index"], Decimal(best["score"])
        return None, None, None

    best_pos, best_index, best_score = incumbent()
    rounds = [{"round": 1, "action": "coarse_grid", "evaluated_new": coarse_count,
               "evaluated_total": len(evaluated), "incumbent_index": best_index,
               "incumbent_score": decimal_text(best_score) if best_score is not None else None}]
    stale = 0
    stop = None
    while stop is None:
        if len(evaluated) == total:
            stop = "staged_covered_full_domain"
            break
        if best_pos is None:
            center = min(evaluated.items(), key=lambda kv: (len(kv[1][0]), kv[0]))[0]
        else:
            center = best_pos
        neighbours = []
        for i in range(len(names)):
            for delta in (-1, 1):
                pos = list(center)
                pos[i] += delta
                if 0 <= pos[i] < sizes[i] and tuple(pos) not in evaluated:
                    neighbours.append(tuple(pos))
        if not neighbours:
            remaining = [p for p in itertools.product(*[range(s) for s in sizes]) if p not in evaluated]
            if not remaining:
                stop = "staged_covered_full_domain"
                break
            neighbours = [min(remaining)]
        room = budget - len(evaluated)
        if room <= 0:
            stop = "budget_exhausted"
            break
        batch = sorted(neighbours)[:room]
        for pos in batch:
            evaluate_pos(pos)
        new_pos, new_index, new_score = incumbent()
        if new_score is not None and (best_score is None or new_score > best_score):
            stale = 0
        else:
            stale += 1
        rounds.append({"round": len(rounds) + 1, "action": "refine_neighbours",
                       "center_index": _combo_index(center, sizes),
                       "evaluated_new": len(batch), "evaluated_total": len(evaluated),
                       "incumbent_index": new_index,
                       "incumbent_score": decimal_text(new_score) if new_score is not None else None,
                       "improved": bool(new_score is not None and (best_score is None or new_score > best_score))})
        best_pos, best_index, best_score = new_pos, new_index, new_score
        if len(evaluated) == total:
            stop = "staged_covered_full_domain"
        elif len(evaluated) >= budget:
            stop = "budget_exhausted"
        elif stale >= patience:
            stop = "no_improvement_for_R_rounds"
    return rejected, feasible_items(), stop, len(evaluated), rounds


def optimize_problem(problem):
    errors = validate_problem(problem)
    if errors:
        raise ValueError("; ".join(errors))
    names = sorted(problem["parameters"])
    domains = [[Decimal(str(v)) for v in problem["parameters"][n]["values"]] for n in names]
    strategy = problem["search"]["strategy"]
    if strategy == "exhaustive_grid":
        rejected, feasible, stop, evaluated_count = _run_exhaustive(problem, names, domains)
        search_meta = {"strategy": "exhaustive_grid", "initial_design": "all_declared_finite_domain_points",
                       "next_round_rule": "none_after_complete_grid", "stopping_rule": "evaluated_count==domain_size"}
    else:
        rejected, feasible, stop, evaluated_count, rounds = _run_staged(problem, names, domains)
        search_meta = {"strategy": "staged_coarse_to_fine", "initial_design": "coarse_evenly_spaced_endpoints_mid",
                       "next_round_rule": "evaluate_unevaluated_neighbours_of_incumbent_within_budget",
                       "stopping_rule": "stop_at_budget_exhausted_or_no_improvement_for_R_rounds_or_full_domain",
                       "patience": problem["search"]["patience"], "budget": problem["search"]["max_evaluations"],
                       "rounds": rounds}
    feasible_rows, pareto = _score_and_pareto(problem, feasible)
    recommended = feasible_rows[0] if feasible_rows else None
    status = ("complete" if strategy == "exhaustive_grid" else "complete_within_budget") if recommended \
        else ("no_feasible_solution" if strategy == "exhaustive_grid" else "no_feasible_within_budget")
    out = {
        "optimization_schema_version": OPT_SCHEMA,
        "tool_version": TOOL_VERSION,
        "problem_version": problem["problem_version"],
        "problem_sha256": object_hash(problem),
        "model_status": "explicit_declared_models_not_measurements",
        "search": search_meta,
        "evaluated_count": evaluated_count, "feasible_count": len(feasible_rows),
        "status": status,
        "stopping_reason": stop,
        "feasible_candidates": feasible_rows, "rejected_candidates": rejected,
        "pareto_indices": pareto, "recommended": recommended,
    }
    if strategy == "staged_coarse_to_fine":
        out["rounds"] = rounds
    return out


def validate_result(d):
    errors = []
    if not isinstance(d, dict):
        return ["顶层必须为对象"], {}
    required = ["case_id", "status", "plan_version", "result_schema_version", "tool_version",
                "input_digest", "permissions_digest", "research_goal", "variables", "controls", "steps",
                "resources", "parameters", "response_metrics", "search", "cost_budget", "optimization",
                "risks", "judgments", "expert_confirmation", "gain", "unchecked", "sources",
                "uncertainty", "change_log", "exception_register"]
    errors += ["缺顶层字段 " + key for key in required if key not in d]
    if d.get("status") not in {"pass", "issues", "partial", "failed"}:
        errors.append("status 非法")
    if d.get("result_schema_version") != SCHEMA_VERSION:
        errors.append("result_schema_version 必须为 " + SCHEMA_VERSION)
    if d.get("tool_version") != TOOL_VERSION:
        errors.append("tool_version 必须为 " + TOOL_VERSION)
    if not d.get("plan_version"):
        errors.append("plan_version 为空")
    for key in ("input_digest", "permissions_digest"):
        if not HEX64.match(str(d.get(key, ""))):
            errors.append(key + " 必须为64位SHA-256")
    ids = set()
    for i, source in enumerate(d.get("sources") or []):
        sid = source.get("source_id") if isinstance(source, dict) else None
        if not sid or sid in ids:
            errors.append("sources[%d].source_id 缺失或重复" % i)
        ids.add(sid)
        if not isinstance(source, dict) or not HEX64.match(str(source.get("sha256", ""))):
            errors.append("sources[%d].sha256 非法" % i)
    for label, evidence in evidence_items(d):
        errors += evidence_errors(evidence, label)
        if isinstance(evidence, list):
            for ev in evidence:
                if isinstance(ev, dict) and ev.get("source_id") not in ids:
                    errors.append(label + " 引用未登记 source_id")
    responses = d.get("response_metrics") or []
    if not responses:
        errors.append("response_metrics 不得为空")
    response_names = set()
    for i, response in enumerate(responses):
        label = "response_metrics[%d]" % i
        response_names.add(response.get("name"))
        for key in ("name", "unit", "measurement_method", "direction", "acceptable_variation", "model_ref"):
            if not response.get(key):
                errors.append(label + " 缺 " + key)
        if response.get("direction") not in {"maximize", "minimize"}:
            errors.append(label + ".direction 非法")
        uncertainty = response.get("uncertainty")
        if not isinstance(uncertainty, dict) or not uncertainty.get("method") or uncertainty.get("value") is None:
            errors.append(label + ".uncertainty 必须含 method/value")
    optimization = d.get("optimization") or {}
    if optimization.get("optimization_schema_version") != OPT_SCHEMA:
        errors.append("optimization_schema_version 不匹配")
    if optimization.get("tool_version") != TOOL_VERSION:
        errors.append("optimization.tool_version 不匹配")
    if not HEX64.match(str(optimization.get("problem_sha256", ""))):
        errors.append("optimization.problem_sha256 非法")
    OPT_STATUSES = {"complete", "no_feasible_solution", "complete_within_budget", "no_feasible_within_budget"}
    if optimization.get("status") not in OPT_STATUSES:
        errors.append("optimization.status 非法")
    opt_strategy = (optimization.get("search") or {}).get("strategy")
    if opt_strategy not in STRATEGIES:
        errors.append("optimization.search.strategy 非法或缺失")
    if opt_strategy == "exhaustive_grid" and optimization.get("status") in {"complete_within_budget", "no_feasible_within_budget"}:
        errors.append("穷举网格不得使用 within_budget 状态")
    if opt_strategy == "staged_coarse_to_fine" and optimization.get("status") in {"complete", "no_feasible_solution"}:
        errors.append("预算内分阶段搜索不得声称全网 complete；须用 within_budget 状态")
    stop = optimization.get("stopping_reason")
    if opt_strategy == "exhaustive_grid" and stop not in EXHAUSTIVE_STOPS:
        errors.append("穷举网格停止原因非法：禁止用未完整网格冒充收敛")
    if opt_strategy == "staged_coarse_to_fine":
        if stop not in STAGED_STOPS:
            errors.append("分阶段搜索停止原因非法；预算内停止不得声称全网收敛")
        rounds = optimization.get("rounds")
        if not isinstance(rounds, list) or not rounds:
            errors.append("staged 必须记录 rounds")
        else:
            if sum(int(r.get("evaluated_new", 0)) for r in rounds) != optimization.get("evaluated_count"):
                errors.append("staged rounds.evaluated_new 之和必须等于 evaluated_count")
            for i, r in enumerate(rounds):
                if r.get("round") != i + 1 or int(r.get("evaluated_new", 0)) < 1:
                    errors.append("staged rounds[%d] 轮次或评估数非法" % i)
    if optimization.get("evaluated_count") != len(optimization.get("feasible_candidates") or []) + len(optimization.get("rejected_candidates") or []):
        errors.append("optimization.evaluated_count 与候选记录数不符")
    if optimization.get("feasible_count") != len(optimization.get("feasible_candidates") or []):
        errors.append("optimization.feasible_count 算术不符")
    if optimization.get("status") in {"complete", "complete_within_budget"}:
        recommended = optimization.get("recommended")
        if not recommended:
            errors.append("complete 但 recommended 为空")
        else:
            if set((recommended.get("responses") or {})) != response_names:
                errors.append("推荐响应与 response_metrics 名称不一致")
            if not optimization.get("feasible_candidates") or optimization["feasible_candidates"][0] != recommended:
                errors.append("recommended 必须为确定排序后的首条可行候选")
    elif optimization.get("recommended") is not None:
        errors.append("无可行解时 recommended 必须为 null")
    search = d.get("search") or {}
    for key in ("strategy", "initial_design", "stopping_rule", "stop_reason"):
        if not search.get(key):
            errors.append("search 缺 " + key)
    if search.get("strategy") in STRATEGIES and search.get("strategy") != opt_strategy:
        errors.append("search.strategy 与 optimization.search.strategy 不一致")
    if search.get("strategy") and search.get("strategy") not in STRATEGIES:
        errors.append("search.strategy 非法；其它策略须声明不适用")
    if not search.get("tradeoff"):
        errors.append("search.tradeoff 缺失；必须说明成本受限时响应牺牲口径")
    if search.get("evaluated_count") != optimization.get("evaluated_count"):
        errors.append("search.evaluated_count 与 optimization 不一致")
    if search.get("stop_reason") != optimization.get("stopping_reason"):
        errors.append("search.stop_reason 与 optimization 不一致")
    if opt_strategy == "staged_coarse_to_fine" and search.get("rounds") != optimization.get("rounds"):
        errors.append("search.rounds 必须与 optimization.rounds 一致")
    cost = d.get("cost_budget") or {}
    for key in ("currency", "budget", "time_budget_hours", "sample_budget"):
        if cost.get(key) is None:
            errors.append("cost_budget 缺 " + key)
    if not cost.get("response_sacrifice"):
        errors.append("cost_budget.response_sacrifice 缺失；成本-响应牺牲口径必须写明")
    if optimization.get("recommended"):
        selected = optimization["recommended"].get("costs") or {}
        for final_key, candidate_key in (("selected_time_hours", "time_hours"), ("selected_cost", "money"), ("selected_samples", "samples")):
            if dec(cost.get(final_key), "cost_budget." + final_key, []) != dec(selected.get(candidate_key), "candidate." + candidate_key, []):
                errors.append("cost_budget.%s 与推荐候选不一致" % final_key)
    codes = {}
    for i, row in enumerate(d.get("exception_register") or []):
        code = row.get("code"); codes[code] = codes.get(code, 0) + 1
        for key in ("signal", "action", "owner"):
            if not row.get(key):
                errors.append("exception_register[%d] 缺 %s" % (i, key))
        if row.get("disposition") not in {"downgrade", "label", "manual", "stop"}:
            errors.append("exception_register[%d].disposition 非法" % i)
        targets = row.get("linked_fields")
        if not isinstance(targets, list) or not targets:
            errors.append("exception_register[%d].linked_fields 为空" % i)
    for code in sorted(EXCEPTIONS):
        if codes.get(code) != 1:
            errors.append("异常必须且仅登记一次: " + code)
    for i, risk in enumerate(d.get("risks") or []):
        for key in ("trigger", "mitigation", "stop_rule"):
            if not risk.get(key):
                errors.append("risks[%d] 缺 %s" % (i, key))
    if not d.get("risks"):
        errors.append("risks 不得为空；风险与异常处置是完成标准的一部分")
    goal = d.get("research_goal") or {}
    for key in ("objective", "hypothesis"):
        if not goal.get(key):
            errors.append("research_goal 缺 %s；假设必须显式交代" % key)
    if not d.get("variables"):
        errors.append("variables 不得为空")
    if not d.get("controls"):
        errors.append("controls 不得为空；对照组是完成标准的一部分")
    if not d.get("steps"):
        errors.append("steps 不得为空")
    for i, variable in enumerate(d.get("variables") or []):
        if variable.get("type") not in {"independent", "dependent", "confounder"}:
            errors.append("variables[%d].type 非法" % i)
        for key in ("operational_definition", "unit", "range"):
            if not variable.get(key):
                errors.append("variables[%d] 缺 %s" % (i, key))
    for i, control in enumerate(d.get("controls") or []):
        if not control.get("confounder_excluded"):
            errors.append("controls[%d] 缺 confounder_excluded" % i)
    confirmations = d.get("expert_confirmation")
    if not isinstance(confirmations, list) or not confirmations:
        errors.append("expert_confirmation 不得为空；安全/伦理/设备可用性/方法确认必须逐项登记")
    else:
        seen_categories = set()
        for i, item in enumerate(confirmations):
            if not isinstance(item, dict) or item.get("category") not in CONFIRM_CATEGORIES:
                errors.append("expert_confirmation[%d].category 必须是 safety/ethics/equipment_availability/method_review 之一" % i)
                continue
            seen_categories.add(item["category"])
            for key in ("item", "status"):
                if not item.get(key):
                    errors.append("expert_confirmation[%d] 缺 %s" % (i, key))
            if item.get("status") not in {"confirmed", "pending", "not_applicable"}:
                errors.append("expert_confirmation[%d].status 非法；未确认不得写成已确认" % i)
        for category in sorted(CONFIRM_CATEGORIES):
            if category not in seen_categories:
                errors.append("expert_confirmation 缺类别 " + category)
    for i, item in enumerate(d.get("unchecked") or []):
        if not isinstance(item, dict) or item.get("kind") not in UNCHECKED_KINDS:
            errors.append("unchecked[%d].kind 必须是 missing_material/undecidable/run_failure/not_applicable；材料缺失/无法判断/运行失败要分别说明" % i)
        elif not item.get("reason"):
            errors.append("unchecked[%d] 缺 reason" % i)
    gain = d.get("gain") or {}
    design = gain.get("design") or {}
    if design.get("same_case_id") != d.get("case_id") or design.get("same_input_digest") != d.get("input_digest") or design.get("same_permissions") is not True:
        errors.append("gain 未绑定同 case/input/permissions")
    if not isinstance(design.get("repetitions"), int) or design.get("repetitions") < 1:
        errors.append("gain.design.repetitions 必须为正整数")
    if gain.get("status") not in {"completed", "not_run"}:
        errors.append("gain.status 非法")
    if gain.get("status") == "not_run" and not gain.get("reason"):
        errors.append("gain not_run 缺 reason")
    if not isinstance(gain.get("quality"), dict) or not isinstance(gain.get("efficiency"), dict):
        errors.append("gain.quality/efficiency 必须为对象")
    if gain.get("status") == "completed" and gain.get("quality", {}).get("same_rubric") is not True:
        errors.append("completed gain 必须 same_rubric=true")
    return errors, {"response_count": len(responses), "exception_coverage": codes,
                    "evaluated_count": optimization.get("evaluated_count"), "feasible_count": optimization.get("feasible_count")}


def parameter_check(d, spec):
    violations, derived = [], {}
    limits = spec.get("limits") or {}
    for i, parameter in enumerate(d.get("parameters") or []):
        name = parameter.get("name")
        raw = limits.get(name)
        rows = raw if isinstance(raw, list) else ([raw] if raw else [])
        if not rows:
            violations.append({"param": name, "issue": "未声明限值"})
            continue
        lows, highs = [], []
        for row in rows:
            if row.get("unit") != parameter.get("unit"):
                violations.append({"param": name, "issue": "单位不一致"})
            if not row.get("source"):
                violations.append({"param": name, "issue": "限值缺来源"})
            lo = dec(row.get("min"), name + ".min", violations)
            hi = dec(row.get("max"), name + ".max", violations)
            if lo is not None: lows.append(lo)
            if hi is not None: highs.append(hi)
        if not lows or not highs:
            violations.append({"param": name, "issue": "限值不完整"})
            continue
        lo, hi = max(lows), min(highs)
        derived[name] = {"min": decimal_text(lo), "max": decimal_text(hi)}
        if lo > hi:
            violations.append({"param": name, "issue": "约束交集为空"})
        value = dec(parameter.get("value"), name + ".value", violations)
        dlo = dec(parameter.get("derived_min"), name + ".derived_min", violations)
        dhi = dec(parameter.get("derived_max"), name + ".derived_max", violations)
        if dlo is not None and dlo != lo:
            violations.append({"param": name, "issue": "derived_min 反推错误", "expected": decimal_text(lo)})
        if dhi is not None and dhi != hi:
            violations.append({"param": name, "issue": "derived_max 反推错误", "expected": decimal_text(hi)})
        if value is not None and (value < lo or value > hi):
            violations.append({"param": name, "issue": "推荐值越出可行交集"})
        for row in rows:
            step = dec(row.get("step"), name + ".step", violations)
            base = dec(row.get("min"), name + ".min", violations)
            if value is not None and step is not None and base is not None:
                if step <= 0:
                    violations.append({"param": name, "issue": "step 必须>0"})
                elif (value - base) % step != 0:
                    violations.append({"param": name, "issue": "不满足步进"})
    return violations, derived


def pointer(root, location):
    if not location.startswith("#/"):
        raise ValueError("not a JSON pointer")
    node = root
    for token in location[2:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        node = node[int(token)] if isinstance(node, list) else node[token]
    return node


def verify_files(d, root):
    errors, checked, cache = [], 0, {}
    root = os.path.realpath(root)
    for source in d.get("sources") or []:
        sid = source.get("source_id")
        full = os.path.realpath(os.path.join(root, source.get("path", "")))
        if os.path.commonpath([root, full]) != root:
            errors.append(sid + " 路径越界")
            continue
        try:
            actual = file_hash(full)
            if actual != source.get("sha256"):
                errors.append(sid + " 源 SHA-256 不匹配")
            text_full = os.path.realpath(os.path.join(root, source.get("text_path", source.get("path", ""))))
            if os.path.commonpath([root, text_full]) != root:
                errors.append(sid + " text_path 越界")
                continue
            with open(text_full, encoding="utf-8") as handle:
                raw = handle.read()
            parsed = json.loads(raw) if text_full.endswith(".json") else None
            cache[sid] = raw, parsed, actual
        except (OSError, ValueError, UnicodeError) as exc:
            errors.append(sid + " 不可读: " + str(exc))
    for label, evidence in evidence_items(d):
        for ev in evidence or []:
            if not isinstance(ev, dict) or ev.get("source_id") not in cache:
                errors.append(label + " source 不可核验")
                continue
            raw, parsed, actual = cache[ev["source_id"]]
            if ev.get("sha256") != actual:
                errors.append(label + " evidence SHA-256 不匹配")
            try:
                if ev.get("location", "").startswith("#/") and parsed is not None:
                    value = pointer(parsed, ev["location"])
                    expected = value if isinstance(value, str) else canonical(value)
                    if ev.get("quote") != expected:
                        errors.append(label + " quote 与 JSON 指针值不同")
                elif ev.get("quote", "") not in raw:
                    errors.append(label + " quote 不是逐字子串")
                checked += 1
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                errors.append(label + " 定位失败: " + str(exc))
    return errors, checked


def quality(d):
    sections = ["research_goal", "variables", "controls", "steps", "resources", "parameters", "response_metrics", "search", "cost_budget", "risks"]
    present = sum(bool(d.get(key)) for key in sections)
    located = sum(not evidence_errors(row.get("evidence"), "evidence") for row in d.get("judgments") or [])
    exceptions = len({row.get("code") for row in d.get("exception_register") or []} & EXCEPTIONS)
    feasible = int(bool((d.get("optimization") or {}).get("recommended")))
    return {"sections_present": present, "located_judgments": located, "exceptions_covered": exceptions, "feasible_recommendation": feasible}


def make_gain(base, skill):
    if base.get("case_id") != skill.get("case_id"):
        raise ValueError("case_id 不同，拒绝不公平对照")
    if base.get("input_digest") != skill.get("input_digest"):
        raise ValueError("input_digest 不同，拒绝不公平对照")
    if base.get("permissions_digest") != skill.get("permissions_digest"):
        raise ValueError("permissions_digest 不同，拒绝不公平对照")
    b, s = quality(base), quality(skill)
    q = {"same_rubric": True, "rubric": "ten sections + evidence + six exceptions + feasible recommendation"}
    for key in b:
        q["baseline_" + key], q["skill_" + key] = b[key], s[key]
    efficiency = {"measurement_status": "not_measured", "baseline_runtime_s": None, "skill_runtime_s": None,
                  "baseline_candidate_rework": None, "skill_candidate_rework": None,
                  "baseline_rework_rounds": None, "skill_rework_rounds": None}
    bt, st = base.get("telemetry") or {}, skill.get("telemetry") or {}
    for key in ("runtime_s", "candidate_rework", "rework_rounds"):
        if isinstance(bt.get(key), (int, float)) and not isinstance(bt.get(key), bool) and isinstance(st.get(key), (int, float)) and not isinstance(st.get(key), bool):
            efficiency["baseline_" + key], efficiency["skill_" + key] = bt[key], st[key]
            efficiency["measurement_status"] = "measured"
    return {"status": "completed", "reason": None,
            "design": {"same_case_id": skill.get("case_id"), "same_input_digest": skill.get("input_digest"),
                       "same_permissions": True, "permissions_digest": skill.get("permissions_digest"), "repetitions": 1},
            "quality": q, "efficiency": efficiency}


def _solve_square(matrix, rhs):
    """Exact Gaussian elimination on Fractions; raises on singular matrix."""
    n = len(matrix)
    a = [row[:] + [rhs[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if a[pivot][col] == 0:
            raise ValueError("设计矩阵奇异（参数共线或重复点），无法诚实拟合")
        a[col], a[pivot] = a[pivot], a[col]
        base = a[col][col]
        for r in range(n):
            if r != col and a[r][col] != 0:
                factor = a[r][col] / base
                for c in range(col, n + 1):
                    a[r][c] -= factor * a[col][c]
    return [a[i][n] / a[i][i] for i in range(n)]


def _frac(value, label):
    try:
        f = Fraction(str(value))
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError(label + " 必须为有限数值: " + str(exc))
    return f


def fit_model(data):
    """Ordinary least squares y = intercept + Σ coef*x on declared points. Stdlib, exact core."""
    if not isinstance(data, dict):
        raise ValueError("fit 输入必须为对象")
    for key in ("parameters", "response", "points"):
        if key not in data:
            raise ValueError("fit 输入缺 " + key)
    names = list(data["parameters"])
    if not names or len(set(names)) != len(names):
        raise ValueError("fit.parameters 必须为非空不重复列表")
    points = data["points"]
    if not isinstance(points, list):
        raise ValueError("fit.points 必须为数组")
    p = len(names) + 1
    n = len(points)
    if n < p + 1:
        raise ValueError("点数 %d 不足以拟合 %d 个系数并估计残差（至少需要 %d 个）" % (n, p, p + 1))
    rows, ys = [], []
    for i, point in enumerate(points):
        values = point.get("values") if isinstance(point, dict) else None
        observed = point.get("observed") if isinstance(point, dict) else None
        if not isinstance(values, dict) or set(values) != set(names):
            raise ValueError("points[%d].values 必须与 parameters 同名同集" % i)
        rows.append([Fraction(1)] + [_frac(values[name], "points[%d].values.%s" % (i, name)) for name in names])
        ys.append(_frac(observed, "points[%d].observed" % i))
    xtx = [[sum(rows[r][i] * rows[r][j] for r in range(n)) for j in range(p)] for i in range(p)]
    xty = [sum(rows[r][i] * ys[r] for r in range(n)) for i in range(p)]
    beta = _solve_square(xtx, xty)
    residuals = [ys[r] - sum(beta[j] * rows[r][j] for j in range(p)) for r in range(n)]
    sse = sum(r * r for r in residuals)
    mean_y = sum(ys) / n
    sst = sum((y - mean_y) ** 2 for y in ys)
    df = n - p
    sigma2 = Fraction(sse, df)
    sigma_dec = Decimal(sigma2.numerator) / Decimal(sigma2.denominator)
    r_squared = None if sst == 0 else decimal_text(Decimal(1) - Decimal(sse.numerator) / Decimal(sse.denominator) / (Decimal(sst.numerator) / Decimal(sst.denominator)))
    return {
        "fit_schema_version": FIT_SCHEMA,
        "tool_version": TOOL_VERSION,
        "response": data["response"],
        "unit": data.get("unit"),
        "source": data.get("source"),
        "n_points": n, "n_coefficients": p, "residual_df": df,
        "model": {"intercept": decimal_text(Decimal(beta[0].numerator) / Decimal(beta[0].denominator)),
                  "coefficients": {names[j - 1]: decimal_text(Decimal(beta[j].numerator) / Decimal(beta[j].denominator)) for j in range(1, p)}},
        "uncertainty": {"method": "ols_residual_standard_error_not_prediction_interval",
                        "value": decimal_text(sigma_dec.sqrt()), "df": df},
        "r_squared": r_squared,
        "max_abs_residual": decimal_text(Decimal(max(abs(r) for r in residuals).numerator) / Decimal(max(abs(r) for r in residuals).denominator)),
        "input_sha256": object_hash({"parameters": names, "response": data["response"], "points": points}),
        "honesty": "least_squares_fit_on_declared_points_not_new_measurement",
    }


def diagnose_problem(problem):
    """Infeasibility relief report: every number recomputed, no auto-relaxation."""
    errors = validate_problem(problem)
    if errors:
        kind = "conflicting_constraints" if any("min>max" in e or "单位" in e for e in errors) else "invalid_input"
        return {"kind": kind, "input_errors": errors, "action": "列出冲突字段并停止；禁止自动放宽安全阈值"}, 2
    names = sorted(problem["parameters"])
    domains = [[Decimal(str(v)) for v in problem["parameters"][n]["values"]] for n in names]
    histogram = {}
    single = {}
    multi = 0
    evaluated = 0
    feasible_count = 0
    for combo in itertools.product(*domains):
        values = dict(zip(names, combo))
        reasons, _, _, _ = _evaluate_point(problem, names, values)
        evaluated += 1
        if not reasons:
            feasible_count += 1
            continue
        for r in reasons:
            histogram[r] = histogram.get(r, 0) + 1
        if len(reasons) == 1:
            reason = reasons[0]
            knob, _, target = reason.partition(":")
            relax = None
            if knob == "parameter_range":
                limit = problem["limits"][target]
                lo, hi = Decimal(str(limit["min"])), Decimal(str(limit["max"]))
                relax = max(lo - values[target], values[target] - hi)
                relax = max(relax, Decimal(0))
            elif knob == "constraint":
                constraint = next(c for c in problem.get("constraints") or [] if c["id"] == target)
                left = sum((Decimal(str(c)) * values[n] for n, c in constraint["coefficients"].items()), Decimal(0))
                right = Decimal(str(constraint["value"]))
                relax = left - right if constraint["op"] == "<=" else right - left if constraint["op"] == ">=" else abs(left - right)
            elif knob == "response_min":
                model = problem["responses"][target]["model"]
                v = linear(model, values, "responses." + target, [])
                relax = Decimal(str(problem["responses"][target]["acceptable_min"])) - v
            elif knob == "response_max":
                model = problem["responses"][target]["model"]
                v = linear(model, values, "responses." + target, [])
                relax = v - Decimal(str(problem["responses"][target]["acceptable_max"]))
            elif knob == "budget":
                model = problem["costs"][target]["model"]
                v = linear(model, values, "costs." + target, [])
                relax = v - Decimal(str(problem["costs"][target]["max"]))
            if relax is not None and relax > 0:
                current = single.get(reason)
                if current is None or relax < current["minimal_relaxation"]:
                    single[reason] = {"knob": reason, "minimal_relaxation": relax,
                                      "at_parameters": {n: decimal_text(values[n]) for n in names}}
        elif len(reasons) > 1:
            multi += 1
    reliefs = [{"knob": k, "minimal_relaxation": decimal_text(v["minimal_relaxation"]),
                "at_parameters": v["at_parameters"]} for k, v in sorted(single.items(), key=lambda kv: kv[1]["minimal_relaxation"])]
    if feasible_count:
        return {"kind": "already_feasible", "evaluated_count": evaluated, "feasible_count": feasible_count,
                "action": "问题存在可行解；直接运行 optimize 获取确定排序推荐"}, 0
    return {"kind": "no_feasible_solution", "evaluated_count": evaluated,
            "rejection_histogram": histogram,
            "single_knob_reliefs": reliefs,
            "multi_reason_points": multi,
            "structural_step_conflicts": histogram.get("parameter_step", 0),
            "action": "以上放宽方向仅供人工确认；工具不自动放宽任何安全/预算阈值"}, 0


def contract_check(result, case):
    """Every output_contract field of the case present and non-empty in result."""
    errors = []
    case_id = case.get("case_id") or case.get("id")
    if case_id is not None and result.get("case_id") != case_id:
        errors.append("case_id 与案例不符: %r != %r" % (result.get("case_id"), case_id))
    contract = case.get("output_contract")
    required = []
    if isinstance(contract, list):
        required = [str(x) for x in contract]
    elif isinstance(contract, dict):
        fields = contract.get("fields")
        required = [str(x) for x in fields] if isinstance(fields, list) else [str(k) for k in contract]
    elif isinstance(contract, str):
        required = [x.strip() for x in re.split(r"[,，\n]", contract) if x.strip()]
    for field in required:
        value = result.get(field)
        if field not in result:
            errors.append("缺 output_contract 字段 " + field)
        elif value is None or value == "" or value == [] or value == {}:
            errors.append("output_contract 字段为空 " + field)
    return errors, required


def gate_check(result, problem, spec, source_root, case):
    """Three pass conditions from the task: feasibility, grounding, replayability."""
    audit_errors, _ = validate_result(result)
    cond1, cond2, cond3 = [], [], []
    # 1. 建议参数落在真实可行域内
    if spec is not None:
        violations, derived = parameter_check(result, spec)
        cond1 += ["params: " + json.dumps(v, ensure_ascii=False) for v in violations]
    opt = result.get("optimization") or {}
    if opt.get("status") in {"complete", "complete_within_budget"}:
        if opt.get("recommended") != (opt.get("feasible_candidates") or [None])[0]:
            cond1.append("推荐不是真实搜索确定排序首项")
    cond1 += [e for e in audit_errors if "越出" in e or "recommended" in e or "推荐" in e]
    # 2. 每条权衡有明确响应指标与成本口径支撑
    for i, metric in enumerate(result.get("response_metrics") or []):
        for key in ("unit", "measurement_method", "direction", "acceptable_variation"):
            if not metric.get(key):
                cond2.append("response_metrics[%d] 缺 %s" % (i, key))
        unc = metric.get("uncertainty")
        if not isinstance(unc, dict) or not unc.get("method") or unc.get("value") is None:
            cond2.append("response_metrics[%d].uncertainty 缺 method/value" % i)
    cost = result.get("cost_budget") or {}
    for key in ("currency", "budget", "time_budget_hours", "sample_budget", "response_sacrifice"):
        if cost.get(key) in (None, ""):
            cond2.append("cost_budget 缺 " + key)
    if not (result.get("search") or {}).get("tradeoff"):
        cond2.append("search.tradeoff 缺失")
    cond2 += [e for e in audit_errors if "cost_budget" in e or "tradeoff" in e or "uncertainty" in e]
    # 3. 整条建议链路可复跑核对
    if problem is not None:
        expected = optimize_problem(problem)
        if canonical(opt) != canonical(expected):
            cond3.append("replay 失败：optimization 与 problem 重算不一致")
    cond3 += list(audit_errors)
    if source_root is not None:
        verrors, checked = verify_files(result, source_root)
        cond3 += verrors
        if checked < 1:
            cond3.append("无任何 evidence 被 verify 实际核对")
    if case is not None:
        cerrors, _ = contract_check(result, case)
        cond3 += cerrors
    conditions = {"feasible_domain": not cond1, "grounded_tradeoffs": not cond2, "replayable_chain": not cond3}
    return {"ok": all(conditions.values()), "conditions": conditions,
            "errors": {"feasible_domain": cond1, "grounded_tradeoffs": cond2, "replayable_chain": cond3}}


def main(argv):
    if not argv:
        print(__doc__); return 2
    command = argv[0]
    try:
        if command == "optimize":
            out_path = argv[argv.index("--out") + 1]
            problem = load(argv[1])
            result = optimize_problem(problem)
            with open(out_path, "w", encoding="utf-8") as handle:
                json.dump(result, handle, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
                handle.write("\n")
            ok = result["status"] in {"complete", "complete_within_budget"}
            emit({"ok": ok, "out": out_path, "evaluated_count": result["evaluated_count"],
                  "feasible_count": result["feasible_count"], "recommended": result["recommended"],
                  "status": result["status"], "stopping_reason": result["stopping_reason"]})
            return 0 if ok else 1
        if command == "replay":
            problem, result = load(argv[1]), load(argv[2])
            actual = result.get("optimization", result)
            expected = optimize_problem(problem)
            same = canonical(actual) == canonical(expected)
            emit({"ok": same, "expected_sha256": object_hash(expected), "actual_sha256": object_hash(actual),
                  "recommended_match": actual.get("recommended") == expected.get("recommended")})
            return 0 if same else 1
        if command in {"audit", "check", "schema"}:
            errors, details = validate_result(load(argv[1]))
            emit({"ok": not errors, **details, "errors": errors})
            return 0 if not errors else 1
        if command == "params":
            violations, derived = parameter_check(load(argv[1]), load(argv[argv.index("--spec") + 1]))
            emit({"ok": not violations, "derived_intersections": derived, "violations": violations})
            return 0 if not violations else 1
        if command == "verify":
            errors, checked = verify_files(load(argv[1]), argv[argv.index("--source-root") + 1])
            emit({"ok": not errors, "verified_evidence": checked, "errors": errors})
            return 0 if not errors else 1
        if command == "gain":
            out_path = argv[argv.index("--out") + 1]
            result = copy.deepcopy(load(argv[2]))
            result["gain"] = make_gain(load(argv[1]), result)
            with open(out_path, "w", encoding="utf-8") as handle:
                json.dump(result, handle, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
                handle.write("\n")
            emit({"ok": True, "out": out_path, "gain": result["gain"]})
            return 0
        if command == "fit":
            data = load(argv[1])
            fitted = fit_model(data)
            if "--validate" in argv:
                stored = load(argv[argv.index("--validate") + 1])
                same = canonical({k: stored.get(k) for k in ("fit_schema_version", "model", "uncertainty", "n_points", "r_squared", "input_sha256")}) == \
                    canonical({k: fitted.get(k) for k in ("fit_schema_version", "model", "uncertainty", "n_points", "r_squared", "input_sha256")})
                emit({"ok": same, "recomputed": fitted,
                      "stored_sha256": object_hash(stored), "recomputed_sha256": object_hash(fitted)})
                return 0 if same else 1
            out_path = argv[argv.index("--out") + 1]
            with open(out_path, "w", encoding="utf-8") as handle:
                json.dump(fitted, handle, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
                handle.write("\n")
            emit({"ok": True, "out": out_path, "model": fitted["model"], "uncertainty": fitted["uncertainty"],
                  "n_points": fitted["n_points"], "r_squared": fitted["r_squared"]})
            return 0
        if command == "diagnose":
            problem = load(argv[1])
            report, code = diagnose_problem(problem)
            report["diagnose_schema_version"] = "infeasibility-relief-1.0.0"
            report["tool_version"] = TOOL_VERSION
            report["problem_sha256"] = object_hash(problem)
            if "--out" in argv:
                out_path = argv[argv.index("--out") + 1]
                with open(out_path, "w", encoding="utf-8") as handle:
                    json.dump(report, handle, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
                    handle.write("\n")
            emit({"ok": code == 0, "kind": report["kind"], "report": report})
            return code
        if command == "contract":
            result, case = load(argv[1]), load(argv[argv.index("--case") + 1])
            errors, required = contract_check(result, case)
            emit({"ok": not errors, "required_fields": required, "errors": errors})
            return 0 if not errors else 1
        if command == "gate":
            result = load(argv[1])
            problem = load(argv[argv.index("--problem") + 1]) if "--problem" in argv else None
            spec = load(argv[argv.index("--spec") + 1]) if "--spec" in argv else problem
            source_root = argv[argv.index("--source-root") + 1] if "--source-root" in argv else None
            case = load(argv[argv.index("--case") + 1]) if "--case" in argv else None
            report = gate_check(result, problem, spec, source_root, case)
            emit(report)
            return 0 if report["ok"] else 1
        print(__doc__); return 2
    except (OSError, ValueError, KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        emit({"ok": False, "command": command, "error": str(exc), "action": "标 failed/not_checked；禁止静默截断或编造响应"})
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
