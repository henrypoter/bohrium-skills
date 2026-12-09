#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""optkit.py — exp-design E3 实验参数优化内核（纯 Python 3 标准库）。

实现 4 个子命令（签名固定 (env, ns)，就地填 env，绝不 finalize/exit）：

  optimize  可行域网格构造（step 网格 + 互斥剪枝）+ history 最小二乘响应面
            （线性+交互项，纯 Python 高斯消元）+ 网格点预测选最优 +
            predicted_response/uncertainty/cost 三件套 + 可选帕累托权衡表
  fit       历史数据纯 Python 最小二乘线性拟合（设计矩阵→正规方程→高斯消元），
            R² / 残差标准误 / n_points / input_sha256；--validate 对存储模型
            做 canonical（sort_keys）SHA-256 重算比对
  diagnose  不可行域诊断：空区间 / 互斥覆盖全部组合 → kind=infeasible +
            conflicting_constraints + relief_options；可行但 <1% → kind=narrow
  replay    按 problem 重跑 optimize 同逻辑，canonical JSON（sort_keys,
            allow_nan=False）SHA-256 比对 + recommended 组合一致性

来源：competition-p5/dec-experiment-q3/submission/scripts/exp_tool.py（84/84 bench）
  - fit_model/_solve_square：正规方程 + 高斯消元主元选取、奇异即拒的诚实拟合
  - canonical/object_hash：sort_keys + allow_nan=False 的确定性哈希口径
  - diagnose_problem：拒绝原因直方图 + 单旋钮最小放宽量的诊断结构
  - _score_and_pareto：多目标支配关系的帕累托前沿判定
（数值内核按本模块铁律改用 float+部分主元；仅 json/os/math/hashlib，不用
Fraction/Decimal/itertools。）

铁律（与 envelope.py / ENGINE-CONTRACT.md 对齐）：
  1. 仅标准库（json / os / math / hashlib）。禁止第三方、网络、numpy。
  2. 绝不裸异常：坏 JSON/缺字段/奇异矩阵 → FigkitError（error 信封 exit 2）
     或 mark_unchecked；可行域真网格、拟合真最小二乘、复跑真哈希。
  3. 推荐组合必须落在可行网格内（RECOMMEND_OUT_OF_FEASIBLE 守卫）；
     每条权衡必须有响应+成本双口径依据（TRADEOFF_UNJUSTIFIED 守卫）。
  4. 违例/错误命中时 env['next_actions'] 写人工接管步骤。

互斥语义约定（problem.params[x].mutex_with=[y,...]）：互斥对不同时取非默认
值；默认值 = 该参数网格首点（即 min）。全默认组合恒可行（区间合法时）。
成本口径：cost_model.per_hour × 运行小时（hours_per_run 或 time_param 时长
参数换算）+ cost_model.per_unit{param: rate} × 取值的线性加和；任一口径缺
失则 cost=None 并 mark_unchecked，权衡表触发 TRADEOFF_UNJUSTIFIED。
"""
import hashlib
import json
import math
import os

try:  # 包内引用（expkit 引擎）
    from .envelope import (FigkitError, add_violation, bind_artifact,
                           fail_command, mark_unchecked, read_json)
except ImportError:  # 允许脱离包上下文直接调试
    from envelope import (FigkitError, add_violation, bind_artifact,
                          fail_command, mark_unchecked, read_json)

__all__ = ["cmd_optimize", "cmd_fit", "cmd_diagnose", "cmd_replay"]

MODULE_VERSION = "1.0.0"
OPT_SCHEMA = "expkit.optimize/v1"
FIT_SCHEMA = "expkit.fit/v1"
DIAG_SCHEMA = "expkit.diagnose/v1"
REPLAY_SCHEMA = "expkit.replay/v1"

MAX_GRID_POINTS = 200000        # 可行域网格上限，超限拒绝静默截断
NARROW_RATIO = 0.01             # 可行点占比 < 1% → kind=narrow
PARETO_MAX_ROWS = 5             # 权衡表 3-5 点：前沿不足则全给
_EPS = 1e-9

_TIME_HINTS = ("time", "duration", "时间", "时长")
_MIN_HINTS = ("min", "分钟")
_HOUR_HINTS = ("hour", "小时", "hr")


# ================================================================ 基础工具

def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _round(x, nd=10):
    """输出统一舍入（确定性，消灭 float 漂移尾巴；-0.0 → 0.0）。"""
    if x is None:
        return None
    r = round(float(x), nd)
    return 0.0 if r == 0 else r


def _canonical(value):
    """确定性 JSON 序列化（复用 exp_tool.py canonical 口径）。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _object_hash(value):
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _ns_get(ns, name, default=None):
    return getattr(ns, name, default)


def _first_path(ns):
    paths = _ns_get(ns, "paths") or []
    return paths[0] if paths else None


def _resolve_input(ns, attr, pos_index=0):
    """从 --<attr> 或位置参数取输入路径；缺失报 USAGE 错误。"""
    p = _ns_get(ns, attr)
    if not p:
        paths = _ns_get(ns, "paths") or []
        if len(paths) > pos_index:
            p = paths[pos_index]
    if not p:
        fail_command("USAGE_ERROR", "missing input: pass --%s or a positional path" % attr,
                     {"arg": attr})
    return p


def _out_path(ns, default_name):
    out = _ns_get(ns, "out")
    if out:
        return out
    outdir = _ns_get(ns, "outdir")
    if outdir:
        if not os.path.isdir(outdir):
            fail_command("OUTDIR_NOT_FOUND", "outdir does not exist: %s" % outdir,
                         {"path": outdir})
        return os.path.join(outdir, default_name)
    return None


def _write_report(env, ns, payload, default_name):
    """把数据载荷写到 --out/--outdir 并绑定哈希；无则只留信封 metrics。"""
    path = _out_path(ns, default_name)
    env["metrics"]["report"] = payload
    if not path:
        mark_unchecked(env, "report_file",
                       "未提供 --out/--outdir，报告仅存在于信封 metrics.report")
        return None
    try:
        parent = os.path.dirname(os.path.abspath(path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
    except OSError as exc:
        fail_command("OUTPUT_UNWRITABLE", "cannot write %s: %s" % (path, exc),
                     {"path": path})
    bind_artifact(env, path)
    return path


def _add_next_action(env, text):
    step = "[人工接管] " + text
    if step not in env["next_actions"]:
        env["next_actions"].append(step)


# ================================================================ 最小二乘内核

def _gauss_solve(matrix, rhs):
    """高斯消元（部分主元）解方阵系统；奇异即 FigkitError，绝不静默给假解。

    复用 exp_tool.py _solve_square 的思路：主元列内选最大、零主元即拒。
    """
    n = len(matrix)
    a = [list(matrix[i]) + [rhs[i]] for i in range(n)]
    scale = max(1.0, max(abs(v) for row in a for v in row))
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) <= 1e-12 * scale:
            fail_command("FIT_SINGULAR",
                         "正规方程矩阵奇异（数据点共线/重复或参数冗余），无法诚实拟合",
                         {"column": col})
        a[col], a[piv] = a[piv], a[col]
        base = a[col][col]
        for r in range(col + 1, n):
            factor = a[r][col] / base
            if factor:
                for c in range(col, n + 1):
                    a[r][c] -= factor * a[col][c]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        s = a[i][n]
        for j in range(i + 1, n):
            s -= a[i][j] * x[j]
        x[i] = s / a[i][i]
    return x


def _least_squares(xrows, ys):
    """普通最小二乘：构造正规方程 X'X β = X'y 并求解。

    返回 (beta, r_squared, residual_se, sse, residual_df)。
    residual_df==0 时 residual_se=None（无自由度估计残差）。
    """
    n = len(xrows)
    p = len(xrows[0])
    xtx = [[0.0] * p for _ in range(p)]
    xty = [0.0] * p
    for r in range(n):
        row, y = xrows[r], ys[r]
        for i in range(p):
            xi = row[i]
            xty[i] += xi * y
            for j in range(i, p):
                xtx[i][j] += xi * row[j]
    for i in range(p):
        for j in range(i):
            xtx[i][j] = xtx[j][i]
    beta = _gauss_solve(xtx, xty)
    residuals = [ys[r] - sum(beta[j] * xrows[r][j] for j in range(p))
                 for r in range(n)]
    sse = sum(e * e for e in residuals)
    mean_y = sum(ys) / n
    sst = sum((y - mean_y) ** 2 for y in ys)
    df = n - p
    if sst <= 0.0:
        r2 = 1.0 if sse <= 1e-20 else None
    else:
        r2 = 1.0 - sse / sst
        if -1e-12 < r2 < 0.0:
            r2 = 0.0
    se = math.sqrt(sse / df) if df > 0 else None
    return beta, r2, se, sse, df


# ================================================================ 问题解析与可行域

def _load_problem(ns, pos_index=0):
    path = _resolve_input(ns, "problem", pos_index)
    prob = read_json(path)
    if not isinstance(prob, dict):
        fail_command("PROBLEM_INVALID", "%s 顶层必须是 JSON 对象" % path,
                     {"path": path})
    return prob, path


def _param_names(problem, strict=True):
    params = problem.get("params")
    if not isinstance(params, dict) or not params:
        if strict:
            fail_command("PROBLEM_INVALID", "problem.params 必须是非空对象 "
                         "{name: {min,max,step,mutex_with?}}", {"locator": "params"})
        return None, ["problem.params 必须是非空对象"]
    return params, []


def _grid(lo, hi, step, name):
    """step 网格：min + k*step <= max（含端点容差）；超限拒绝静默截断。"""
    vals = []
    k = 0
    tol = _EPS * max(1.0, abs(hi))
    while True:
        v = lo + k * step
        if v > hi + tol:
            break
        vals.append(_round(min(v, hi) if v > hi else v))
        k += 1
        if len(vals) > MAX_GRID_POINTS:
            fail_command("GRID_TOO_LARGE",
                         "参数 %s 网格超过 %d 点，拒绝静默截断；请增大 step 或缩区间"
                         % (name, MAX_GRID_POINTS), {"param": name})
    if not vals:  # lo<=hi 且 step>0 时不可达，防御
        vals = [_round(lo)]
    return vals


def _validate_params_strict(problem):
    """optimize/replay 用严格解析：任何规格破损 → PROBLEM_INVALID。"""
    params, _ = _param_names(problem, strict=True)
    issues = []
    names = sorted(params)
    specs = {}
    for name in names:
        spec = params[name]
        if not isinstance(spec, dict):
            issues.append("params.%s 必须是对象" % name)
            continue
        lo, hi, step = spec.get("min"), spec.get("max"), spec.get("step")
        if not (_num(lo) and _num(hi)):
            issues.append("params.%s.min/max 必须是有限数值" % name)
            continue
        if lo > hi:
            issues.append("params.%s min(%s) > max(%s)" % (name, lo, hi))
            continue
        if not _num(step) or step <= 0:
            issues.append("params.%s.step 必须是正有限数" % name)
            continue
        mutex = spec.get("mutex_with") or []
        if not isinstance(mutex, list) or any(not isinstance(m, str) for m in mutex):
            issues.append("params.%s.mutex_with 必须是参数名数组" % name)
            continue
        for m in mutex:
            if m not in params:
                issues.append("params.%s.mutex_with 引用了未声明参数 %s" % (name, m))
        specs[name] = {"min": float(lo), "max": float(hi), "step": float(step),
                       "mutex_with": list(mutex)}
    if issues:
        fail_command("PROBLEM_INVALID", "问题规格非法: " + "; ".join(issues),
                     {"issues": issues})
    return names, specs


def _mutex_pairs(names, specs):
    """互斥对对称化去重：[(a,b)]，a<b。默认值=网格首点（min）。"""
    seen = set()
    pairs = []
    for a in names:
        for b in specs[a]["mutex_with"]:
            if b not in specs:
                continue
            key = (min(a, b), max(a, b))
            if key not in seen and key[0] != key[1]:
                seen.add(key)
                pairs.append(key)
    return pairs


def _build_grids(names, specs):
    grids = {n: _grid(specs[n]["min"], specs[n]["max"], specs[n]["step"], n)
             for n in names}
    total = 1
    for n in names:
        total *= len(grids[n])
        if total > MAX_GRID_POINTS:
            fail_command("GRID_TOO_LARGE",
                         "总网格 %s… 超过 %d 点，拒绝静默截断；请增大 step 或缩区间"
                         % (total, MAX_GRID_POINTS), {"params": names})
    return grids, total


def _iter_combos(names, grids):
    """确定性笛卡尔积（names 序，字典序递增），不用 itertools。"""
    sizes = [len(grids[n]) for n in names]
    idx = [0] * len(names)
    while True:
        yield tuple(grids[names[i]][idx[i]] for i in range(len(names)))
        p = len(names) - 1
        while p >= 0:
            idx[p] += 1
            if idx[p] < sizes[p]:
                break
            idx[p] = 0
            p -= 1
        if p < 0:
            return


def _mutex_ok(names, pairs, defaults, combo):
    """互斥剪枝：互斥对不同时取非默认值（默认=网格首点 min）。"""
    pos = {n: i for i, n in enumerate(names)}
    for a, b in pairs:
        if (combo[pos[a]] != defaults[a]) and (combo[pos[b]] != defaults[b]):
            return False
    return True


# ================================================================ 响应面拟合

def _surface_pairs(names):
    return [(names[i], names[j]) for i in range(len(names))
            for j in range(i + 1, len(names))]


def _surface_row(names, pairs, values, with_inter):
    row = [1.0] + [values[n] for n in names]
    if with_inter:
        row.extend(values[a] * values[b] for a, b in pairs)
    return row


def _fit_surface(names, history):
    """history 最小二乘响应面：线性+全交互项；点数不足退化为纯线性并记录。

    返回 (model_public, predict, notes)。奇异/点数不足 → FigkitError。
    """
    pairs = _surface_pairs(names)
    notes = []
    rows_x, rows_y = [], []
    for i, h in enumerate(history):
        if not isinstance(h, dict) or not isinstance(h.get("params"), dict):
            fail_command("HISTORY_INVALID",
                         "history[%d] 必须是 {params:{...}, response: x} 对象" % i,
                         {"locator": "history[%d]" % i})
        values = {}
        for n in names:
            v = h["params"].get(n)
            if not _num(v):
                fail_command("HISTORY_INVALID",
                             "history[%d].params.%s 必须是有限数值" % (i, n),
                             {"locator": "history[%d].params.%s" % (i, n)})
            values[n] = float(v)
        y = h.get("response")
        if not _num(y):
            fail_command("HISTORY_INVALID",
                         "history[%d].response 必须是有限数值" % i,
                         {"locator": "history[%d].response" % i})
        rows_x.append(values)
        rows_y.append(float(y))
    n = len(rows_x)
    with_inter = bool(pairs)
    n_coeff = 1 + len(names) + (len(pairs) if with_inter else 0)
    if with_inter and n < n_coeff:
        with_inter = False
        n_coeff = 1 + len(names)
        notes.append("history %d 点不足以拟合 %d 个系数（线性+交互项），"
                     "退化为纯线性模型" % (n, 1 + len(names) + len(pairs)))
    if n < n_coeff:
        fail_command("HISTORY_INSUFFICIENT",
                     "history %d 点不足以拟合 %d 个系数；补充历史实验点后重跑"
                     % (n, n_coeff), {"n_points": n, "n_coefficients": n_coeff})
    xrows = [_surface_row(names, pairs, v, with_inter) for v in rows_x]
    beta, r2, se, sse, df = _least_squares(xrows, rows_y)
    model = {
        "terms": "linear+interaction" if with_inter else "linear",
        "intercept": _round(beta[0]),
        "coefficients": {names[i]: _round(beta[1 + i]) for i in range(len(names))},
        "interactions": ({"%s*%s" % p: _round(beta[1 + len(names) + k])
                          for k, p in enumerate(pairs)} if with_inter else {}),
        "r_squared": _round(r2),
        "residual_se": _round(se),
        "n_points": n,
        "residual_df": df,
        "honesty": "least_squares_on_declared_history_not_new_measurement",
    }

    def predict(values):
        y = beta[0]
        for i, nm in enumerate(names):
            y += beta[1 + i] * values[nm]
        if with_inter:
            for k, (a, b) in enumerate(pairs):
                y += beta[1 + len(names) + k] * values[a] * values[b]
        return y

    return model, predict, notes


# ================================================================ 成本估算

def _detect_time_param(names, cm):
    tp = cm.get("time_param")
    if isinstance(tp, str) and tp in names:
        return tp
    for n in names:
        low = n.lower()
        if any(h in low for h in _TIME_HINTS):
            return n
    return None


def _run_hours(cm, names, values, notes):
    """运行小时数：hours_per_run 优先，其次 time_param 时长换算。"""
    if _num(cm.get("hours_per_run")) and cm["hours_per_run"] >= 0:
        return float(cm["hours_per_run"]), "hours_per_run=%g" % cm["hours_per_run"]
    tp = _detect_time_param(names, cm)
    if tp is None:
        notes.append("cost_model 无 hours_per_run 且无可识别时长参数，按 1 小时/次估算")
        return 1.0, "no time param, assumed 1h/run"
    raw = values.get(tp)
    unit = cm.get("time_unit")
    low = tp.lower()
    if unit not in ("min", "h", "hour", "s"):
        if any(h in low for h in _MIN_HINTS):
            unit = "min"
        elif any(h in low for h in _HOUR_HINTS):
            unit = "h"
        else:
            unit = "min"
            notes.append("时长参数 %s 未声明 time_unit，按 min 换算" % tp)
    hours = raw / 60.0 if unit == "min" else raw / 3600.0 if unit == "s" else raw
    return hours, "%s=%g %s → %g h" % (tp, raw, unit, hours)


def _estimate_cost(problem, names, values, notes):
    """成本 = per_hour × hours + Σ per_unit[p] × value[p]。无可估口径 → (None, None)。"""
    cm = problem.get("cost_model")
    if not isinstance(cm, dict):
        notes.append("cost_model 缺失，成本不可估")
        return None, None
    parts = []
    total = 0.0
    per_hour = cm.get("per_hour")
    if _num(per_hour) and per_hour >= 0:
        hours, hdesc = _run_hours(cm, names, values, notes)
        total += per_hour * hours
        parts.append("per_hour=%g × %s" % (per_hour, hdesc))
    per_unit = cm.get("per_unit")
    if isinstance(per_unit, dict):
        for p in sorted(per_unit):
            rate = per_unit[p]
            if p in values and _num(rate):
                total += rate * values[p]
                parts.append("per_unit[%s]=%g × %g" % (p, rate, values[p]))
    if not parts:
        notes.append("cost_model 无可用口径（per_hour/per_unit 均缺失或非法）")
        return None, None
    return total, " + ".join(parts)


# ================================================================ 优化内核

def _optimize_core(problem, want_tradeoffs):
    """cmd_optimize / cmd_replay 共享的确定性内核。

    返回 (payload, info)；info 携带守卫标记，由调用方转成 violations/unchecked。
    """
    objective = problem.get("objective")
    if objective not in ("maximize", "minimize"):
        fail_command("PROBLEM_INVALID",
                     "problem.objective 必须是 maximize|minimize",
                     {"actual": objective})
    maximize = objective == "maximize"
    names, specs = _validate_params_strict(problem)
    pairs = _mutex_pairs(names, specs)
    grids, total = _build_grids(names, specs)
    defaults = {n: grids[n][0] for n in names}

    history = problem.get("history")
    if not isinstance(history, list) or not history:
        fail_command("HISTORY_MISSING",
                     "problem.history 必须是非空历史点数组（响应面拟合的数据基础）",
                     {"locator": "history"})
    model, predict, notes = _fit_surface(names, history)
    uncertainty = model["residual_se"]

    # ① 可行域扫描：step 网格 + 互斥剪枝；③ 网格点预测选最优
    feasible = []           # (combo_tuple, params_dict, predicted, cost, cost_basis)
    pruned = 0
    for combo in _iter_combos(names, grids):
        if not _mutex_ok(names, pairs, defaults, combo):
            pruned += 1
            continue
        values = {names[i]: combo[i] for i in range(len(names))}
        cost, cost_basis = _estimate_cost(problem, names, values, notes)
        feasible.append((combo, values, predict(values), cost, cost_basis))
    if not feasible:
        fail_command("NO_FEASIBLE_POINT",
                     "可行域为空（互斥剪枝剔除全部 %d 网格点）；先跑 diagnose 诊断"
                     % total, {"grid_points": total})

    # ③ 选最优：maximize→预测最大 / minimize→预测最小；平局取字典序最小组
    def _key(item):
        pred = item[2]
        return ((-pred) if maximize else pred, _canonical(item[1]))

    best = min(feasible, key=_key)

    # ④ RECOMMEND_OUT_OF_FEASIBLE 守卫：推荐点必须落在可行网格内
    combo, values = best[0], best[1]
    recommend_feasible = _mutex_ok(names, pairs, defaults, combo)
    for i, n in enumerate(names):
        if combo[i] not in grids[n]:
            recommend_feasible = False

    resp = problem.get("response") if isinstance(problem.get("response"), dict) else {}
    response_basis = None
    if uncertainty is not None:
        response_basis = ("OLS %s fit on %d history points, r_squared=%s, "
                          "residual_se=%s" % (model["terms"], model["n_points"],
                                              model["r_squared"], model["residual_se"]))
    recommended = {
        "params": {n: _round(values[n]) for n in names},
        "predicted_response": _round(best[2]),
        "uncertainty": uncertainty,
        "cost": _round(best[3]),
        "basis": {
            "response": response_basis,
            "cost": best[4],
            "feasibility": ("grid point: each param in [min,max] step-aligned; "
                            "mutex pairs not both non-default"),
        },
    }

    # ⑤⑥ 帕累托权衡表：response vs cost 双目标前沿，3-5 点，逐行双口径依据
    tradeoffs = []
    tradeoff_unjustified = False
    if want_tradeoffs:
        if any(f[3] is None for f in feasible):
            tradeoff_unjustified = True
            notes.append("成本不可估，帕累托权衡表无法给出成本口径，已置空")
        else:
            front = []
            for i, a in enumerate(feasible):
                dominated = False
                for j, b in enumerate(feasible):
                    if i == j:
                        continue
                    if maximize:
                        better_eq = b[2] >= a[2]
                        strict = b[2] > a[2] or b[3] < a[3]
                    else:
                        better_eq = b[2] <= a[2]
                        strict = b[2] < a[2] or b[3] < a[3]
                    if better_eq and b[3] <= a[3] and strict:
                        dominated = True
                        break
                if not dominated:
                    front.append(a)
            front.sort(key=lambda f: (f[3], (-f[2]) if maximize else f[2],
                                      _canonical(f[1])))
            if len(front) > PARETO_MAX_ROWS:
                picks = sorted({round(k * (len(front) - 1) / (PARETO_MAX_ROWS - 1))
                                for k in range(PARETO_MAX_ROWS)})
                front = [front[k] for k in picks]
            for f in front:
                tradeoffs.append({
                    "params": {n: _round(f[1][n]) for n in names},
                    "predicted_response": _round(f[2]),
                    "uncertainty": uncertainty,
                    "cost": _round(f[3]),
                    "basis": {"response": response_basis, "cost": f[4]},
                })

    payload = {
        "schema": OPT_SCHEMA,
        "module_version": MODULE_VERSION,
        "problem_sha256": _object_hash(problem),
        "objective": objective,
        "response": {"name": resp.get("name"), "unit": resp.get("unit"),
                     "tolerance": resp.get("tolerance")},
        "model": model,
        "recommended": recommended,
        "tradeoffs": tradeoffs,
        "stats": {"grid_points": total, "feasible_points": len(feasible),
                  "pruned_by_mutex": pruned, "mutex_pairs": [list(p) for p in pairs]},
    }
    info = {
        "recommend_feasible": recommend_feasible,
        "uncertainty_missing": uncertainty is None,
        "tradeoff_unjustified": tradeoff_unjustified,
        "notes": notes,
    }
    return payload, info


# ================================================================ E3-1 optimize

def cmd_optimize(env, ns):
    """可行域参数优化：网格 + 互斥剪枝 + 响应面预测 + 三件套推荐 + 权衡表。"""
    problem, path = _load_problem(ns)
    want_tradeoffs = bool(_ns_get(ns, "tradeoffs", False))
    payload, info = _optimize_core(problem, want_tradeoffs)
    rec = payload["recommended"]
    stats = payload["stats"]

    # ④ RECOMMEND_OUT_OF_FEASIBLE 守卫（网格内取点天然满足；防御性复核）
    if not info["recommend_feasible"]:
        add_violation(env, "RECOMMEND_OUT_OF_FEASIBLE", target="recommended.params",
                      expected="落在 step 网格且满足互斥剪枝", actual=rec["params"],
                      locator="recommended.params")
        _add_next_action(env, "推荐点被可行性守卫拦下：人工核对 params 网格/互斥声明，"
                              "不得直接采用该推荐")
    # ⑥ 不确定度缺失 → 可推荐但标出（df=0 无残差自由度）
    if info["uncertainty_missing"]:
        mark_unchecked(env, "recommended.uncertainty",
                       "history 点数=系数数，残差自由度为 0，无法估计残差标准误")
        _add_next_action(env, "补至少 1 个历史点使残差自由度>0 后重跑 optimize，"
                              "以获得 uncertainty")
    # ⑤ 权衡表缺成本口径 → TRADEOFF_UNJUSTIFIED
    if info["tradeoff_unjustified"]:
        add_violation(env, "TRADEOFF_UNJUSTIFIED", target="tradeoffs",
                      expected="每条权衡同时具备响应指标与成本口径依据",
                      actual="cost_model 无可用口径", locator="tradeoffs")
        _add_next_action(env, "在 problem.cost_model 补 per_hour（及 time_param/"
                              "per_unit）后重跑 optimize --tradeoffs")
    # 逐行双口径依据复核（构造时缺依据则拦）
    for i, row in enumerate(payload["tradeoffs"]):
        basis = row.get("basis") or {}
        if not basis.get("response") or not basis.get("cost"):
            add_violation(env, "TRADEOFF_UNJUSTIFIED",
                          target="tradeoffs[%d]" % i,
                          expected="basis.response 与 basis.cost 均非空",
                          actual=basis, locator="tradeoffs[%d].basis" % i)
    for note in info["notes"]:
        mark_unchecked(env, "optimize.note", note)

    env["metrics"]["optimize"] = {
        "objective": payload["objective"],
        "grid_points": stats["grid_points"],
        "feasible_points": stats["feasible_points"],
        "pruned_by_mutex": stats["pruned_by_mutex"],
        "recommended_params": rec["params"],
        "predicted_response": rec["predicted_response"],
        "uncertainty": rec["uncertainty"],
        "cost": rec["cost"],
        "r_squared": payload["model"]["r_squared"],
        "tradeoff_rows": len(payload["tradeoffs"]),
    }
    env["summary"] = ("推荐 %s，预测响应 %s±%s，成本 %s（可行点 %d/%d）"
                      % (_canonical(rec["params"]), rec["predicted_response"],
                         rec["uncertainty"], rec["cost"],
                         stats["feasible_points"], stats["grid_points"]))
    _add_next_action(env, "按 recommended.params 安排下一轮实验前，人工核对 "
                          "predicted_response±uncertainty 是否达到 response.tolerance，"
                          "并将新实测点追加到 history 后重跑 optimize")
    _write_report(env, ns, payload, "result.json")


# ================================================================ E3-2 fit

def _load_fit_data(ns):
    path = _resolve_input(ns, "data")
    data = read_json(path)
    if not isinstance(data, dict):
        fail_command("DATA_INVALID", "%s 顶层必须是 JSON 对象" % path, {"path": path})
    points = data.get("points")
    if not isinstance(points, list) or not points:
        fail_command("DATA_INVALID", "data.points 必须是非空数组 "
                     "[{x:{p:v,...}, y:v}]", {"locator": "points"})
    names = None
    xs, ys = [], []
    for i, pt in enumerate(points):
        if not isinstance(pt, dict) or not isinstance(pt.get("x"), dict) or not pt["x"]:
            fail_command("DATA_INVALID",
                         "points[%d].x 必须是非空 {参数: 数值} 对象" % i,
                         {"locator": "points[%d].x" % i})
        keys = sorted(pt["x"])
        if names is None:
            names = keys
        elif keys != names:
            fail_command("DATA_INVALID",
                         "points[%d].x 参数集 %s 与首点 %s 不一致" % (i, keys, names),
                         {"locator": "points[%d].x" % i})
        row = []
        for k in keys:
            v = pt["x"][k]
            if not _num(v):
                fail_command("DATA_INVALID",
                             "points[%d].x.%s 必须是有限数值" % (i, k),
                             {"locator": "points[%d].x.%s" % (i, k)})
            row.append(float(v))
        y = pt.get("y")
        if not _num(y):
            fail_command("DATA_INVALID", "points[%d].y 必须是有限数值" % i,
                         {"locator": "points[%d].y" % i})
        xs.append(row)
        ys.append(float(y))
    return data, names, xs, ys, path


_FIT_COMPARE_KEYS = ("model", "r_squared", "residual_se", "n_points", "input_sha256")


def cmd_fit(env, ns):
    """线性最小二乘拟合 y = b0 + Σ bi·xi；R²/残差标准误/n_points/input_sha256。"""
    data, names, xs, ys, path = _load_fit_data(ns)
    n = len(xs)
    p = len(names) + 1
    exploratory = bool(data.get("exploratory"))
    input_sha = _object_hash({"points": data["points"],
                              "response_unit": data.get("response_unit")})

    if n < p:
        # 违例（非错误）：点数 < 参数数+1，无法拟合
        add_violation(env, "FIT_UNDERDETERMINED", target="points",
                      expected="n_points >= 参数数+1 = %d" % p, actual=n,
                      locator="points")
        _add_next_action(env, "补采至少 %d 个数据点（当前 %d 点拟合 %d 个系数）后重跑 fit"
                         % (p, n, p))
        env["summary"] = "欠定：%d 点拟合 %d 个系数" % (n, p)
        _write_report(env, ns, {
            "schema": FIT_SCHEMA, "module_version": MODULE_VERSION,
            "status": "underdetermined", "n_points": n, "n_coefficients": p,
            "parameters": names, "input_sha256": input_sha,
        }, "model.json")
        return

    xrows = [[1.0] + row for row in xs]
    beta, r2, se, sse, df = _least_squares(xrows, ys)
    if df == 0 or se is None:
        add_violation(env, "UNCERTAINTY_MISSING", target="residual_se",
                      expected="残差自由度 n-(参数数+1) > 0", actual="df=%d" % df,
                      locator="points")
        _add_next_action(env, "补至少 1 个点使残差自由度>0 后重跑 fit，"
                              "以获得残差标准误")
    if r2 is None:
        mark_unchecked(env, "r_squared", "y 无变异（sst=0），R² 不可定义")
    elif r2 < 0.5 and not exploratory:
        add_violation(env, "R_SQUARED_LOW", target="r_squared",
                      expected=">= 0.5（或在 data 标注 exploratory=true）",
                      actual=_round(r2), locator="r_squared")
        _add_next_action(env, "R²=%s 过低：人工复核是否漏交互/非线性项，或确属探索性 "
                              "拟合时在 data 标注 exploratory=true 后重跑" % _round(r2))

    payload = {
        "schema": FIT_SCHEMA,
        "module_version": MODULE_VERSION,
        "status": "fitted",
        "response_unit": data.get("response_unit"),
        "exploratory": exploratory,
        "parameters": names,
        "n_points": n,
        "n_coefficients": p,
        "residual_df": df,
        "model": {"intercept": _round(beta[0]),
                  "coefficients": {names[i]: _round(beta[1 + i])
                                   for i in range(len(names))}},
        "r_squared": _round(r2),
        "residual_se": _round(se),
        "max_abs_residual": _round(max(abs(ys[r] - sum(beta[j] * xrows[r][j]
                                                       for j in range(p)))
                                       for r in range(n))),
        "input_sha256": input_sha,
        "honesty": "least_squares_fit_on_declared_points_not_new_measurement",
    }

    # --validate：与存储模型 canonical 哈希比对（sort_keys 序列化后 SHA-256）
    validate_path = _ns_get(ns, "validate")
    if validate_path:
        stored = read_json(validate_path)
        if not isinstance(stored, dict):
            fail_command("MODEL_INVALID", "%s 顶层必须是 JSON 对象" % validate_path,
                         {"path": validate_path})
        subset = {k: payload.get(k) for k in _FIT_COMPARE_KEYS}
        stored_subset = {k: stored.get(k) for k in _FIT_COMPARE_KEYS}
        recomputed_sha = _object_hash(subset)
        stored_sha = _object_hash(stored_subset)
        match = recomputed_sha == stored_sha
        env["metrics"]["validate"] = {"match": match,
                                      "stored_sha256": stored_sha,
                                      "recomputed_sha256": recomputed_sha,
                                      "model_file": os.path.abspath(validate_path)}
        if match:
            env["summary"] = "validate 通过：存储模型可由 data 重算（canonical 一致）"
        else:
            add_violation(env, "MODEL_HASH_MISMATCH", target=validate_path,
                          expected=recomputed_sha, actual=stored_sha,
                          locator="validate")
            _add_next_action(env, "存储模型与重算不一致：核对 --data 是否与建模时相同，"
                                  "一致则以重算 model.json 覆盖存储模型")
    else:
        env["summary"] = ("拟合完成：R²=%s，残差标准误=%s，n=%d"
                          % (payload["r_squared"], payload["residual_se"], n))
    env["metrics"]["fit"] = {
        "n_points": n, "n_coefficients": p, "residual_df": df,
        "r_squared": payload["r_squared"], "residual_se": payload["residual_se"],
        "input_sha256": input_sha,
    }
    _write_report(env, ns, payload, "model.json")


# ================================================================ E3-3 diagnose

def cmd_diagnose(env, ns):
    """不可行域诊断：空区间/互斥全覆盖 → infeasible + 缓解路径；<1% → narrow。"""
    problem, path = _load_problem(ns)
    params = problem.get("params")
    if not isinstance(params, dict) or not params:
        fail_command("PROBLEM_INVALID", "problem.params 必须是非空对象",
                     {"locator": "params"})

    conflicts, reliefs, grids = [], [], {}
    total = 1
    too_large = False
    for name in sorted(params):
        spec = params[name]
        spec = spec if isinstance(spec, dict) else {}
        lo, hi, step = spec.get("min"), spec.get("max"), spec.get("step", 1)
        if not (_num(lo) and _num(hi)):
            # 非数值端点：无法计算任何放宽量 → 无缓解路径
            conflicts.append({"type": "invalid_spec", "param": name,
                              "min": lo if _num(lo) else repr(lo),
                              "max": hi if _num(hi) else repr(hi),
                              "detail": "min/max 必须是有限数值，无法自动计算放宽量"})
            continue
        lo, hi = float(lo), float(hi)
        if lo > hi:
            conflicts.append({"type": "empty_interval", "param": name,
                              "min": lo, "max": hi,
                              "detail": "min > max，区间交集为空"})
            reliefs.append({
                "action": "relax_param_%s_to" % name,
                "param": name,
                "new_range": [_round(hi), _round(lo)],
                "rationale": ("min(%g) > max(%g)，交换端点恢复非空区间；"
                              "若端点是安全限值，须人工确认后调整" % (lo, hi)),
            })
            continue
        if not _num(step) or step <= 0:
            conflicts.append({"type": "invalid_step", "param": name,
                              "step": step if _num(step) else repr(step),
                              "detail": "step 必须是正有限数"})
            suggested = (hi - lo) / 4.0 if hi > lo else 1.0
            reliefs.append({
                "action": "fix_param_step",
                "param": name,
                "new_range": [_round(lo), _round(hi)],
                "suggested_step": _round(suggested),
                "rationale": "step 非法；区间保持 [%g, %g]，建议 step=%g"
                             % (lo, hi, suggested),
            })
            continue
        grids[name] = _grid(lo, hi, float(step), name)
        total *= len(grids[name])
        if total > MAX_GRID_POINTS:
            too_large = True

    names = sorted(grids)
    mutex_raw = []
    for n in names:
        spec = params[n]
        for m in (spec.get("mutex_with") or []):
            if isinstance(m, str) and m in grids:
                key = (min(n, m), max(n, m))
                if key not in mutex_raw and key[0] != key[1]:
                    mutex_raw.append(key)

    feasible_count = None
    prune_hist = {}
    if not conflicts and not too_large:
        defaults = {n: grids[n][0] for n in names}
        pos = {n: i for i, n in enumerate(names)}
        feasible_count = 0
        for combo in _iter_combos(names, grids):
            bad = [pr for pr in mutex_raw
                   if combo[pos[pr[0]]] != defaults[pr[0]]
                   and combo[pos[pr[1]]] != defaults[pr[1]]]
            if bad:
                for pr in bad:
                    prune_hist["%s+%s" % pr] = prune_hist.get("%s+%s" % pr, 0) + 1
            else:
                feasible_count += 1
    elif too_large:
        mark_unchecked(env, "feasible_count",
                       "总网格超过 %d 点，跳过穷举计数" % MAX_GRID_POINTS)

    hint = None
    if conflicts:
        kind = "infeasible"
    elif feasible_count == 0:
        kind = "infeasible"
        conflicts.append({
            "type": "mutex_covers_all",
            "pairs": [list(pr) for pr in mutex_raw],
            "detail": "互斥剪枝剔除全部 %d 个网格组合（仅全默认组合本可豁免，"
                      "但默认点自身亦被剔除或不存在）" % total,
        })
        for pr in mutex_raw:
            reliefs.append({
                "action": "relax_mutex_pair",
                "pair": list(pr),
                "new_range": None,
                "rationale": ("互斥对 %s+%s 贡献 %d 次剪枝；若两参数实验上可同取 "
                              "非默认值，移除该互斥声明或改为区间互斥"
                              % (pr[0], pr[1], prune_hist.get("%s+%s" % pr, 0))),
            })
    elif feasible_count is not None and feasible_count < NARROW_RATIO * total:
        kind = "narrow"
        hint = ("可行网格点 %d/%d（%.2f%%）< 1%%：可行域极窄，优化结果对边界与"
                "互斥声明高度敏感；建议人工复核区间与互斥，必要时放宽区间或"
                "增大 step 后重跑 diagnose"
                % (feasible_count, total, 100.0 * feasible_count / total))
        for pr in mutex_raw:
            reliefs.append({
                "action": "relax_mutex_pair",
                "pair": list(pr),
                "new_range": None,
                "rationale": ("互斥对 %s+%s 贡献 %d 次剪枝，是可行域收窄主因之一；"
                              "若实验上可共存则移除" % (pr[0], pr[1],
                                                        prune_hist.get("%s+%s" % pr, 0))),
            })
    elif feasible_count is not None:
        kind = "feasible"
    else:
        kind = "unknown"

    if kind == "infeasible" and not reliefs:
        add_violation(env, "DIAGNOSIS_NO_RELIEF", target="params",
                      expected="infeasible 诊断必须给出至少一条缓解路径",
                      actual=conflicts, locator="conflicting_constraints")
        _add_next_action(env, "无法自动计算缓解路径：人工检查 "
                              "conflicting_constraints 中的非法规格，手工给出合法 "
                              "min/max/step 后重跑 diagnose")

    payload = {
        "schema": DIAG_SCHEMA,
        "module_version": MODULE_VERSION,
        "problem_file": os.path.abspath(path),
        "kind": kind,
        "conflicting_constraints": conflicts,
        "relief_options": reliefs,
        "feasible_count": feasible_count,
        "total_grid_points": (total if not too_large and not conflicts else None),
        "mutex_prune_histogram": prune_hist,
        "hint": hint,
    }
    env["metrics"]["diagnose"] = {
        "kind": kind, "conflicts": len(conflicts), "relief_options": len(reliefs),
        "feasible_count": feasible_count,
        "total_grid_points": payload["total_grid_points"],
    }
    env["summary"] = {"infeasible": "不可行：%d 处冲突，%d 条缓解路径"
                      % (len(conflicts), len(reliefs)),
                      "narrow": "可行但极窄：%s" % hint,
                      "feasible": "可行域正常：%d/%d 网格点可行"
                      % (feasible_count or 0, total),
                      "unknown": "网格过大未穷举；静态冲突 %d 处" % len(conflicts)}[kind]
    if kind == "narrow":
        _add_next_action(env, hint)
    _write_report(env, ns, payload, "diagnosis.json")


# ================================================================ E3-4 replay

def cmd_replay(env, ns):
    """复跑核验：按 problem 重算 optimize，canonical SHA-256 与推荐组合比对。"""
    problem, prob_path = _load_problem(ns, pos_index=0)
    # --result 或（problem 来自 --problem 时）paths[0] /（problem 来自位置参数时）paths[1]
    result_path = _ns_get(ns, "result")
    if not result_path:
        paths = _ns_get(ns, "paths") or []
        idx = 0 if _ns_get(ns, "problem") else 1
        if len(paths) > idx:
            result_path = paths[idx]
    if not result_path:
        fail_command("USAGE_ERROR", "missing input: pass --result or a positional path",
                     {"arg": "result"})
    stored = read_json(result_path)
    if not isinstance(stored, dict):
        fail_command("RESULT_INVALID", "%s 顶层必须是 JSON 对象" % result_path,
                     {"path": result_path})

    want_tradeoffs = bool(stored.get("tradeoffs"))
    expected, _info = _optimize_core(problem, want_tradeoffs)
    expected_sha = _object_hash(expected)
    actual_sha = _object_hash(stored)

    exp_params = (expected.get("recommended") or {}).get("params")
    act_params = (stored.get("recommended") or {}).get("params")
    recommended_match = (
        exp_params is not None and act_params is not None
        and _canonical(exp_params) == _canonical(act_params))
    ok = expected_sha == actual_sha

    payload = {
        "schema": REPLAY_SCHEMA,
        "module_version": MODULE_VERSION,
        "ok": ok,
        "expected_sha256": expected_sha,
        "actual_sha256": actual_sha,
        "recommended_match": recommended_match,
        "expected_recommended_params": exp_params,
        "actual_recommended_params": act_params,
        "problem_file": os.path.abspath(prob_path),
        "result_file": os.path.abspath(result_path),
    }
    if not ok:
        add_violation(env, "REPLAY_MISMATCH", target=result_path,
                      expected=expected_sha, actual=actual_sha,
                      locator="result", recommended_match=recommended_match)
        _add_next_action(env, "复跑哈希不一致：核对 problem/result 是否同源同版本；"
                              "若 problem 未变而 result 不一致，以重跑 result.json "
                              "覆盖并人工复核差异字段")
    elif not recommended_match:
        add_violation(env, "REPLAY_MISMATCH", target="recommended.params",
                      expected=exp_params, actual=act_params,
                      locator="recommended.params", recommended_match=False)
    env["metrics"]["replay"] = {"ok": ok, "recommended_match": recommended_match,
                                "expected_sha256": expected_sha,
                                "actual_sha256": actual_sha}
    env["summary"] = ("replay %s：canonical %s，recommended_match=%s"
                      % ("通过" if ok else "不一致",
                         "一致" if ok else "不一致", recommended_match))
    _write_report(env, ns, payload, "replay.json")
