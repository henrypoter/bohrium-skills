#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py — exp-design expkit 回归 bench（黑盒，仅 subprocess 调引擎）。

用法：python3 bench_run.py
  - 全部夹具在临时目录内生成，不依赖 samples/ 与任何外部文件；
  - 每个命令：≥1 正向（零误杀：exit 0 / status pass / violations 空）
              + ≥1 变异（必命中：exit 1 / status violation / 期望码 ⊆ violations）
              + 鲁棒性（随机字节/缺文件/坏 JSON → exit 2 / status error / 无 traceback）；
  - 末尾打印 PASS x/y 并以 0/1 退出；结束后清理引擎 __pycache__。
"""
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
EXPKIT = os.path.normpath(os.path.join(HERE, "..", "scripts", "expkit.py"))
PYCACHE_DIRS = [
    os.path.join(HERE, "..", "scripts", "__pycache__"),
    os.path.join(HERE, "..", "scripts", "lib", "__pycache__"),
]

RESULTS = []  # (name, ok, detail)


def record(name):
    def deco(fn):
        try:
            fn()
            RESULTS.append((name, True, ""))
        except Exception as exc:  # noqa: BLE001 - bench 自身断言失败要落账
            RESULTS.append((name, False, "%s: %s" % (type(exc).__name__, exc)))
        return fn
    return deco


def run(args, cwd=None):
    """黑盒调用引擎。返回 (exit_code, envelope, stderr)。"""
    proc = subprocess.run([sys.executable, EXPKIT] + args,
                          capture_output=True, text=True, cwd=cwd)
    assert "Traceback" not in proc.stderr, "stderr 泄漏 traceback: %s" % proc.stderr[:400]
    env = None
    if proc.stdout.strip():
        env = json.loads(proc.stdout)  # stdout 恒为单个 JSON 信封
    return proc.returncode, env, proc.stderr


def codes(env):
    return [v.get("code") for v in (env or {}).get("violations", [])]


def assert_positive(env, code):
    assert code == 0, "正向应 exit 0，实际 %d: %s" % (code, json.dumps(env, ensure_ascii=False)[:300])
    assert env["status"] == "pass", "正向应 pass，实际 %s" % env["status"]
    assert env["violations"] == [], "正向误杀: %s" % codes(env)


def assert_mutation(env, code, expect_codes):
    assert code == 1, "变异应 exit 1，实际 %d" % code
    assert env["status"] == "violation", "变异应 violation，实际 %s" % env["status"]
    missing = [c for c in expect_codes if c not in codes(env)]
    assert not missing, "必中码 %s 未命中，实际 %s" % (missing, codes(env))


def assert_error(env, code):
    assert code == 2, "鲁棒性应 exit 2，实际 %d" % code
    assert env is not None and env["status"] == "error", "错误信封缺失: %r" % (env,)


# ================================================================ 夹具

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def wjson(d, name, obj):
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    return p


def make_proto():
    return {
        "title": "bench 酶催化工艺（临时夹具）",
        "objective": "温度与时间对产率的影响",
        "hypothesis": [
            {"statement": "升温提高产率",
             "falsifiable": "250℃ 组不显著高于 150℃ 组则证伪", "variables": ["temperature"]},
            {"statement": "延长时间提高产率并趋于平台",
             "falsifiable": "120min 组不显著高于 30min 组则证伪", "variables": ["temperature"]},
        ],
        "variables": [
            {"name": "temperature", "kind": "independent", "unit": "℃",
             "range": "150-250", "measure": "热电偶 ±0.5℃"},
            {"name": "yield", "kind": "dependent", "unit": "%", "range": "0-100",
             "measure": {"method": "HPLC 峰面积归一法", "n_per_group": 3}},
            {"name": "enzyme_batch_activity", "kind": "confounder", "unit": "批次",
             "range": "不同批次", "measure": "记录批号并随机化"},
        ],
        "steps": [
            {"id": "s1", "action": "酶液配制", "duration_min": 30, "parallel_group": "G1",
             "cost": 120, "equipment": ["RFS-250Pro"], "materials": ["酶制剂"]},
            {"id": "s2", "action": "底物预热", "duration_min": 45, "parallel_group": "G1",
             "cost": 60, "equipment": ["RFS-250Pro"], "materials": ["底物"]},
            {"id": "s3", "action": "恒温反应", "duration_min": 90, "parallel_group": "G2",
             "cost": 200, "equipment": ["RFS-250Pro"], "materials": ["反应体系"]},
            {"id": "s4", "action": "淬冷与检测", "duration_min": 40, "parallel_group": "G3",
             "cost": 150, "equipment": ["HPLC LC-20AD"], "materials": ["流动相"]},
        ],
        "controls": [
            {"type": "blank", "excludes_confounder": "底物自分解背景",
             "covers": ["temperature", "yield"]},
            {"type": "negative", "excludes_confounder": "酶批次活性差异",
             "covers": ["temperature", "yield"]},
            {"type": "dose_gradient", "excludes_confounder": "仪器漂移", "covers": ["temperature"]},
        ],
        "params": [
            {"name": "temperature", "value": 200, "unit": "℃", "source": "manual.txt M-02"},
            {"name": "time", "value": 60, "unit": "min", "source": "SOP.txt S-03"},
            {"name": "stirring", "value": 300, "unit": "rpm", "source": "manual.txt M-03"},
            {"name": "rapid_quench", "value": 1, "unit": "flag", "source": "manual.txt M-04"},
            {"name": "slow_cool", "value": 0, "unit": "flag",
             "source": "manual.txt M-04", "enabled": False},
        ],
        "risks": [
            {"failure_mode": "污染：杂菌污染", "criterion": "空白产率>2%",
             "stop_loss": "连续2批超标停线", "fallback": "换灭菌批次重做"},
            {"failure_mode": "无信号：无产物峰", "criterion": "峰面积低于检出限",
             "stop_loss": "3次重复无峰", "fallback": "外协 LC-MS 确认"},
            {"failure_mode": "重复性差：RSD 过大", "criterion": "平行样 RSD>10%",
             "stop_loss": "连续2批超标", "fallback": "排查温控后重做"},
            {"failure_mode": "样本不足：取样失败", "criterion": "有效平行样<3",
             "stop_loss": "单组<2作废", "fallback": "补做同条件批次"},
        ],
        "checklist": {
            "equipment": [{"item": "温度上限确认", "result": "pass",
                           "basis": "manual.txt M-02", "locator": "params[0]"}],
            "materials": [{"item": "酶制剂库存", "result": "pass",
                           "basis": "SOP.txt S-01", "locator": "steps[0]"}],
            "time": [{"item": "单批时长在班次内", "result": "pass",
                      "basis": "SOP.txt S-03", "locator": "steps[*]"}],
            "samples": [{"item": "每组3平行", "result": "pass",
                         "basis": "SOP.txt S-05", "locator": "variables[1]"}],
            "ethics_safety": [{"item": "高温防护覆盖", "result": "pass",
                               "basis": "ethics.txt E-01", "locator": "ethics"}],
            "params": [{"item": "温度在可行域", "result": "pass",
                        "basis": "manual.txt M-02", "locator": "params[0]"}],
            "risks": [{"item": "分光光度计需采购", "result": "conditional",
                       "basis": "inventory 无匹配", "locator": "resources.equipment[2]",
                       "conditions": ["到货验收后放行", "到货前走外协"]}],
        },
        "verdict": "conditional",
        "verdict_conditions": ["采购到货并完成验收", "到货前走外协平台"],
        "ethics": {
            "高温防护": {"basis": "ethics.txt E-01", "locator": "E-01"},
            "废弃物处置": {"basis": "ethics.txt E-02", "locator": "E-02"},
            "生物安全等级": {"basis": "ethics.txt E-03", "locator": "E-03"},
            "应急喷淋": {"basis": "ethics.txt E-04", "locator": "E-04"},
        },
        "resources": {"equipment": [
            {"name": "恒温振荡反应釜", "model": "RFS-250Pro", "required_precision": "±1℃"},
            {"name": "高效液相色谱仪", "model": "HPLC LC-20AD"},
            {"name": "微量分光光度计", "model": "NanoDrop One",
             "supplier": "脱敏供应商A", "price": 98000, "lead_time_days": 30},
            {"name": "旋转蒸发仪", "model": "RE-52AA-1998",
             "alternative": "外协平台 RE-501"},
        ]},
    }


def make_feasible():
    return {
        "params": {
            "temperature": {"unit": "℃", "min": 150, "max": 250},
            "time": {"unit": "min", "min": 30, "max": 120},
            "stirring": {"unit": "rpm", "min": 100, "max": 500},
            "rapid_quench": {"unit": "flag", "min": 0, "max": 1},
            "slow_cool": {"unit": "flag", "min": 0, "max": 1},
        },
        "mutex": [["rapid_quench", "slow_cool"]],
    }


def make_inventory():
    return {"equipment": [
        {"model": "RFS-250Pro", "precision": "±0.5℃",
         "accessories": ["快速淬冷模块"], "consumables": ["进样瓶"], "status": "owned"},
        {"model": "HPLC LC-20A", "precision": "±0.05mL",
         "accessories": [], "consumables": ["流动相"], "status": "owned"},
    ]}


def make_problem():
    pts = [(T, t, 20 + 0.2 * T + 0.15 * t)
           for T in (150, 200, 250) for t in (30, 75, 120)]
    return {
        "objective": "maximize",
        "response": {"name": "yield", "unit": "%", "tolerance": 0.5},
        "params": {"temperature": {"min": 150, "max": 250, "step": 25},
                   "time": {"min": 30, "max": 120, "step": 30}},
        "cost_model": {"per_hour": 50, "time_param": "time", "time_unit": "min"},
        "history": [{"params": {"temperature": T, "time": t},
                     "response": round(y, 6)} for T, t, y in pts],
    }


def make_fitdata():
    pts = [(T, t, 20 + 0.2 * T + 0.15 * t)
           for T in (150, 200, 250) for t in (30, 75, 120)]
    return {"response_unit": "%",
            "points": [{"x": {"temperature": T, "time": t}, "y": round(y, 6)}
                       for T, t, y in pts]}


DATA_CSV = ("time_min,value\n0,12.0\n10,25.1\n20,38.2\n30,50.0\n40,58.4\n"
            "50,64.0\n60,88.0\n70,68.5\n80,69.2\n90,69.6\n100,69.8\n")


def make_interp_input():
    return {
        "trend": {"direction": "increasing", "inflection_points": ["row 8"],
                  "plateau": ["row 8-11"], "deviation": 0.0,
                  "basis": {"interval": "0-10", "control": "无酶空白对照",
                            "fit_method": "linear"},
                  "evidence": [{"source_file": "data.csv", "locator": "value"}]},
        "anomalies": [{"dimension": "sample", "locator": "row 7", "magnitude": 24.0,
                       "threshold": 5.0, "deviation_from": "median",
                       "evidence": [{"source_file": "data.csv", "locator": "row 7"}]}],
        "cause_candidates": [
            {"id": "C1", "hypothesis": "尖峰由气泡干扰检测导致",
             "supporting_evidence": ["data.csv#row 7"],
             "excluding_evidence": ["docs/SOP.txt#S-04"],
             "strength": "high",
             "correlation_caveat": "时间相关不等于因果，需复测"},
            {"id": "C2", "hypothesis": "平台期由底物耗尽导致",
             "supporting_evidence": ["data.csv#row 8"],
             "excluding_evidence": ["docs/SOP.txt#S-03"],
             "strength": "medium",
             "correlation_caveat": "相关不等于因果，需补底物浓度实测"},
        ],
        "recheck_steps": [{"action": "复测 t=60min 留样", "target_file": "data.csv",
                           "target_field": "value"}],
        "next_experiments": [{"change": "加密 t=55/60/65min 取样", "rationale": "定位拐点",
                              "based_on_candidate": "C1"}],
    }


DOCS = {
    "manual.txt": "手册\nM-02 温度不得超过 250℃。\nM-03 转速 100-500 rpm。\nM-04 快冷与慢冷互斥。\n",
    "SOP.txt": "规程\nS-03 时间窗口 30-120 min。\nS-04 淬冷后 40 min 内上样。\nS-05 每批设空白与阴性对照。\n",
    "ethics.txt": "规范\nE-01 高温防护。\nE-02 废弃物处置。\nE-03 生物安全等级 BSL-1。\nE-04 应急喷淋。\n",
}


class Fx:
    """单测试临时目录夹具。"""

    def __init__(self):
        self.td = tempfile.mkdtemp(prefix="expkit_bench_")
        os.makedirs(os.path.join(self.td, "docs"))
        for name, text in DOCS.items():
            with open(os.path.join(self.td, "docs", name), "w", encoding="utf-8") as fh:
                fh.write(text)
        with open(os.path.join(self.td, "data.csv"), "w", encoding="utf-8") as fh:
            fh.write(DATA_CSV)
        self.proto = wjson(self.td, "proto.json", make_proto())
        self.feasible = wjson(self.td, "feasible.json", make_feasible())
        self.inventory = wjson(self.td, "inventory.json", make_inventory())
        self.rules = wjson(self.td, "rules.json",
                           {"required_items": ["高温防护", "废弃物处置",
                                               "生物安全等级", "应急喷淋"]})
        self.problem = wjson(self.td, "problem.json", make_problem())
        self.fitdata = wjson(self.td, "fitdata.json", make_fitdata())
        self.interp_input = wjson(self.td, "interp_input.json", make_interp_input())
        self.evidence = wjson(self.td, "evidence.json", {"evidence": [
            {"claim": "温度上限 250℃", "source_file": "manual.txt", "locator": "M-02"},
            {"claim": "40min 内上样", "source_file": "SOP.txt", "locator": "S-04"},
            {"claim": "废弃物处置", "source_file": "ethics.txt", "locator": "E-02"},
        ]})
        # 回归夹具：parallel_group 为 int（spec 模板原样形态）
        self.proto_int = wjson(self.td, "proto_int.json", {
            "title": "t", "objective": "o",
            "hypothesis": [{"statement": "X improves Y", "falsifiable": "no diff"}],
            "variables": [{"name": "v", "kind": "independent",
                           "unit": "u", "measure": "m"}],
            "steps": [
                {"id": "s1", "action": "a", "duration_min": 30,
                 "parallel_group": 1, "cost": 100,
                 "equipment": ["e"], "materials": ["m"]},
                {"id": "s2", "action": "b", "duration_min": 90,
                 "parallel_group": 1, "cost": 200,
                 "equipment": ["e"], "materials": ["m"]},
                {"id": "s3", "action": "c", "duration_min": 60,
                 "parallel_group": 2, "cost": 150,
                 "equipment": ["e"], "materials": ["m"]}],
            "controls": [], "params": [], "risks": []})

    def mutate_proto(self, fn):
        obj = json.load(open(self.proto, encoding="utf-8"))
        fn(obj)
        return wjson(self.td, "proto_mut.json", obj)

    def cleanup(self):
        shutil.rmtree(self.td, ignore_errors=True)


def make_result_pair(fx):
    """audit/gain 用：result.json（skill 侧）+ baseline.json，真实哈希。"""
    art = wjson(fx.td, "art_check.json", {"check": "ok"})
    review = wjson(fx.td, "art_review.json", {"review": "ok"})
    opt = wjson(fx.td, "art_opt.json", {"optimize": "ok"})
    interp = wjson(fx.td, "art_interp.json", {"interp": "ok"})
    run = {"skill_version": "1.0.0", "tool_version": "1.0.0", "python_version": "3.x",
           "model": "bench", "permissions": "offline", "budget": "cpu-only"}
    lineage = {"case_id": "bench-case-1",
               "inputs": [{"path": "proto.json", "sha256": sha256_file(fx.proto)}]}
    five = {k: {"evidence": "art_%s.json" % k}
            for k in ("design_complete", "review_grounded", "params_feasible",
                      "optimize_replayable", "interp_traceable")}
    result = {
        "status": "pass",
        "artifacts": {
            "protocol": {"path": "proto.json", "sha256": sha256_file(fx.proto)},
            "review": {"path": "art_review.json", "sha256": sha256_file(review)},
            "optimize": {"path": "art_opt.json", "sha256": sha256_file(opt)},
            "interp": {"path": "art_interp.json", "sha256": sha256_file(interp)},
        },
        "metrics": {"five_points": five, "external_verified": None,
                    "experiments_total": 12, "predicted_yield_pct": 88.0},
        "run": run, "lineage": lineage,
        "gain": {"baseline_not_provided": True},
        "limits": ["bench 临时夹具"],
    }
    res_path = wjson(fx.td, "result.json", result)
    baseline = {"status": "pass", "artifacts": {},
                "metrics": {"experiments_total": 20, "predicted_yield_pct": 74.5},
                "run": run, "lineage": lineage, "limits": []}
    base_path = wjson(fx.td, "baseline.json", baseline)
    return res_path, base_path


# ================================================================ selftest / spec

@record("selftest.positive")
def t_selftest():
    code, env, _ = run(["selftest"])
    assert_positive(env, code)
    st = env["metrics"]["selftest"]["total"]
    assert st["pass"] > 0 and st["fail"] == 0, "冒烟计数异常: %s" % st


@record("spec.templates_valid")
def t_spec():
    for name in ("protocol", "inventory", "problem", "interp", "result"):
        code, env, _ = run(["spec", "--name", name])
        assert_positive(env, code)
        assert isinstance(env["metrics"]["template"], dict), "模板非对象: %s" % name


@record("spec.unknown_template_exit2")
def t_spec_bad():
    code, env, _ = run(["spec", "--name", "nope"])
    assert_error(env, code)


# ================================================================ check

@record("check.positive")
def t_check_pos():
    fx = Fx()
    try:
        code, env, _ = run(["check", "--protocol", fx.proto,
                            "--out", os.path.join(fx.td, "r.json")])
        assert_positive(env, code)
    finally:
        fx.cleanup()


@record("check.mutation_no_falsifiable")
def t_check_mut():
    fx = Fx()
    try:
        p = fx.mutate_proto(lambda o: o["hypothesis"][0].pop("falsifiable"))
        code, env, _ = run(["check", "--protocol", p])
        assert_mutation(env, code, ["HYPOTHESIS_NOT_FALSIFIABLE"])
    finally:
        fx.cleanup()


# ================================================================ controls

@record("controls.positive")
def t_controls_pos():
    fx = Fx()
    try:
        code, env, _ = run(["controls", "--protocol", fx.proto])
        assert_positive(env, code)
    finally:
        fx.cleanup()


@record("controls.mutation_insufficient")
def t_controls_mut():
    fx = Fx()
    try:
        p = fx.mutate_proto(lambda o: o.__setitem__("controls", o["controls"][:1]))
        code, env, _ = run(["controls", "--protocol", p])
        assert_mutation(env, code, ["CONTROL_INSUFFICIENT"])
    finally:
        fx.cleanup()


# ================================================================ params

@record("params.positive")
def t_params_pos():
    fx = Fx()
    try:
        code, env, _ = run(["params", "--protocol", fx.proto, "--spec", fx.feasible])
        assert_positive(env, code)
    finally:
        fx.cleanup()


@record("params.mutation_out_of_range")
def t_params_range():
    fx = Fx()
    try:
        p = fx.mutate_proto(lambda o: o["params"][0].__setitem__("value", 260))
        code, env, _ = run(["params", "--protocol", p, "--spec", fx.feasible])
        assert_mutation(env, code, ["PARAM_OUT_OF_RANGE"])
    finally:
        fx.cleanup()


@record("params.mutation_mutex")
def t_params_mutex():
    fx = Fx()
    try:
        def mut(o):
            o["params"][4]["enabled"] = True
            o["params"][4]["value"] = 1
        p = fx.mutate_proto(mut)
        code, env, _ = run(["params", "--protocol", p, "--spec", fx.feasible])
        assert_mutation(env, code, ["MUTEX_VIOLATION"])
    finally:
        fx.cleanup()


# ================================================================ schedule（手算核对）

@record("schedule.positive_handcheck")
def t_schedule_pos():
    fx = Fx()
    try:
        out = os.path.join(fx.td, "schedule.json")
        code, env, _ = run(["schedule", "--protocol", fx.proto, "--out", out])
        assert_positive(env, code)
        rep = json.load(open(out, encoding="utf-8"))
        # 手算：G1=max(30,45)=45，G2=90，G3=40 → 175；成本 120+60+200+150=530
        assert rep["total_minutes"] == 175.0, "总时长手算不符: %s" % rep["total_minutes"]
        assert rep["total_cost"] == 530.0, "总成本手算不符: %s" % rep["total_cost"]
        assert rep["critical_path"] == ["s2", "s3", "s4"], rep["critical_path"]
    finally:
        fx.cleanup()


@record("schedule.int_group_regression")
def t_schedule_int_group():
    """回归（2026-12-08 修复）：parallel_group 为整数（spec 模板原样打印 int）
    时 cmd_schedule 曾崩 'int' object has no attribute 'startswith'。
    修复后应不崩，并按整数组号归一为字符串组实算并行时长。"""
    fx = Fx()
    try:
        # 同并行组（int 1）应不崩且并行为 max(30,90)+60=150
        out = os.path.join(fx.td, "schedule_int.json")
        code, env, _ = run(["schedule", "--protocol", fx.proto_int,
                            "--out", out])
        assert_positive(env, code)
        rep = json.load(open(out, encoding="utf-8"))
        assert rep["total_minutes"] == 150.0, \
            "int 并行组手算不符: %s" % rep["total_minutes"]
        assert rep["parallel_groups"][0]["group"] == "1", rep["parallel_groups"][0]
    finally:
        fx.cleanup()


# ================================================================ risks

@record("risks.positive")
def t_risks_pos():
    fx = Fx()
    try:
        code, env, _ = run(["risks", "--protocol", fx.proto])
        assert_positive(env, code)
    finally:
        fx.cleanup()


@record("risks.mutation_no_fallback")
def t_risks_mut():
    fx = Fx()
    try:
        p = fx.mutate_proto(lambda o: o["risks"][0].pop("fallback"))
        code, env, _ = run(["risks", "--protocol", p])
        assert_mutation(env, code, ["RISK_INCOMPLETE"])
    finally:
        fx.cleanup()


# ================================================================ review

@record("review.positive")
def t_review_pos():
    fx = Fx()
    try:
        code, env, _ = run(["review", "--protocol", fx.proto,
                            "--out", os.path.join(fx.td, "review.json")])
        assert_positive(env, code)
        assert env["metrics"]["categories_covered"] == 7
    finally:
        fx.cleanup()


@record("review.mutation_conditional_no_conditions")
def t_review_mut():
    fx = Fx()
    try:
        def mut(o):
            o["verdict_conditions"] = []
            o["checklist"]["risks"][0]["conditions"] = []
        p = fx.mutate_proto(mut)
        code, env, _ = run(["review", "--protocol", p,
                            "--out", os.path.join(fx.td, "review.json")])
        assert_mutation(env, code, ["CONDITIONAL_WITHOUT_CONDITIONS"])
    finally:
        fx.cleanup()


# ================================================================ resources

@record("resources.positive_four_states")
def t_resources_pos():
    fx = Fx()
    try:
        code, env, _ = run(["resources", "--protocol", fx.proto,
                            "--inventory", fx.inventory,
                            "--out", os.path.join(fx.td, "res.json")])
        assert_positive(env, code)
        sc = env["metrics"]["status_count"]
        assert sc == {"available": 1, "outsource": 1, "procurement": 1,
                      "unavailable": 1}, "四态计数不符: %s" % sc
    finally:
        fx.cleanup()


@record("resources.mutation_precision_insufficient")
def t_resources_mut():
    fx = Fx()
    try:
        def mut(o):
            o["resources"]["equipment"][0]["required_precision"] = "±0.1℃"
        p = fx.mutate_proto(mut)
        code, env, _ = run(["resources", "--protocol", p, "--inventory", fx.inventory,
                            "--out", os.path.join(fx.td, "res.json")])
        assert_mutation(env, code, ["PRECISION_INSUFFICIENT"])
    finally:
        fx.cleanup()


# ================================================================ ethics

@record("ethics.positive")
def t_ethics_pos():
    fx = Fx()
    try:
        code, env, _ = run(["ethics", "--protocol", fx.proto, "--rules", fx.rules,
                            "--out", os.path.join(fx.td, "eth.json")])
        assert_positive(env, code)
        assert env["metrics"]["covered"] == env["metrics"]["ethics_items"] == 4
    finally:
        fx.cleanup()


@record("ethics.mutation_item_missing")
def t_ethics_mut():
    fx = Fx()
    try:
        p = fx.mutate_proto(lambda o: o["ethics"].pop("生物安全等级"))
        code, env, _ = run(["ethics", "--protocol", p, "--rules", fx.rules,
                            "--out", os.path.join(fx.td, "eth.json")])
        assert_mutation(env, code, ["ETHICS_ITEM_MISSING"])
    finally:
        fx.cleanup()


# ================================================================ verify

@record("verify.positive")
def t_verify_pos():
    fx = Fx()
    try:
        code, env, _ = run(["verify", "--result", fx.evidence,
                            "--source-root", os.path.join(fx.td, "docs"),
                            "--out", os.path.join(fx.td, "ver.json")])
        assert_positive(env, code)
        assert env["metrics"]["evidence_verified"] == env["metrics"]["evidence_total"] == 3
    finally:
        fx.cleanup()


@record("verify.mutation_file_missing")
def t_verify_mut():
    fx = Fx()
    try:
        ev = json.load(open(fx.evidence, encoding="utf-8"))
        ev["evidence"][0]["source_file"] = "no_such.txt"
        p = wjson(fx.td, "evidence_mut.json", ev)
        code, env, _ = run(["verify", "--result", p,
                            "--source-root", os.path.join(fx.td, "docs"),
                            "--out", os.path.join(fx.td, "ver_mut.json")])
        assert_mutation(env, code, ["EVIDENCE_FILE_MISSING"])
    finally:
        fx.cleanup()


# ================================================================ fit

@record("fit.positive_exact_linear")
def t_fit_pos():
    fx = Fx()
    try:
        code, env, _ = run(["fit", "--data", fx.fitdata,
                            "--out", os.path.join(fx.td, "model.json")])
        assert_positive(env, code)
        m = env["metrics"]["fit"]
        assert abs(m["r_squared"] - 1.0) < 1e-9, "R² 应精确为 1: %s" % m["r_squared"]
        assert m["residual_df"] == 6
    finally:
        fx.cleanup()


@record("fit.mutation_underdetermined")
def t_fit_mut():
    fx = Fx()
    try:
        d = json.load(open(fx.fitdata, encoding="utf-8"))
        d["points"] = d["points"][:2]  # 2 点 < 3 系数
        p = wjson(fx.td, "fitdata_mut.json", d)
        code, env, _ = run(["fit", "--data", p])
        assert_mutation(env, code, ["FIT_UNDERDETERMINED"])
    finally:
        fx.cleanup()


# ================================================================ optimize

@record("optimize.positive_feasible_tradeoffs")
def t_optimize_pos():
    fx = Fx()
    try:
        out = os.path.join(fx.td, "opt.json")
        code, env, _ = run(["optimize", "--problem", fx.problem,
                            "--tradeoffs", "--out", out])
        assert_positive(env, code)
        m = env["metrics"]["optimize"]
        rec = m["recommended_params"]
        assert 150 <= rec["temperature"] <= 250 and 30 <= rec["time"] <= 120, rec
        rep = json.load(open(out, encoding="utf-8"))
        assert rep["tradeoffs"], "权衡表为空"
        for row in rep["tradeoffs"]:
            assert row["basis"]["response"] and row["basis"]["cost"], row
    finally:
        fx.cleanup()


# ================================================================ diagnose

@record("diagnose.positive_feasible")
def t_diagnose_pos():
    fx = Fx()
    try:
        code, env, _ = run(["diagnose", "--problem", fx.problem,
                            "--out", os.path.join(fx.td, "diag.json")])
        assert_positive(env, code)
        assert env["metrics"]["diagnose"]["kind"] == "feasible"
        assert env["metrics"]["diagnose"]["feasible_count"] == 20
    finally:
        fx.cleanup()


@record("diagnose.mutation_no_relief")
def t_diagnose_mut():
    fx = Fx()
    try:
        prob = json.load(open(fx.problem, encoding="utf-8"))
        prob["params"]["temperature"]["min"] = "abc"  # 非数值端点：无法自动给缓解
        p = wjson(fx.td, "problem_mut.json", prob)
        code, env, _ = run(["diagnose", "--problem", p])
        assert_mutation(env, code, ["DIAGNOSIS_NO_RELIEF"])
    finally:
        fx.cleanup()


# ================================================================ replay

@record("replay.positive_canonical")
def t_replay_pos():
    fx = Fx()
    try:
        out = os.path.join(fx.td, "opt.json")
        code, env, _ = run(["optimize", "--problem", fx.problem, "--out", out])
        assert_positive(env, code)
        code, env, _ = run(["replay", "--problem", fx.problem, "--result", out])
        assert_positive(env, code)
        assert env["metrics"]["replay"]["ok"] is True
        assert (env["metrics"]["replay"]["expected_sha256"]
                == env["metrics"]["replay"]["actual_sha256"])
    finally:
        fx.cleanup()


@record("replay.mutation_tampered")
def t_replay_mut():
    fx = Fx()
    try:
        out = os.path.join(fx.td, "opt.json")
        code, env, _ = run(["optimize", "--problem", fx.problem, "--out", out])
        assert_positive(env, code)
        rep = json.load(open(out, encoding="utf-8"))
        rep["recommended"]["params"]["temperature"] = 175.0  # 篡改推荐
        tampered = wjson(fx.td, "opt_tampered.json", rep)
        code, env, _ = run(["replay", "--problem", fx.problem, "--result", tampered])
        assert_mutation(env, code, ["REPLAY_MISMATCH"])
    finally:
        fx.cleanup()


# ================================================================ interp

@record("interp.positive")
def t_interp_pos():
    fx = Fx()
    try:
        code, env, _ = run(["interp", "--result", fx.interp_input,
                            "--data", os.path.join(fx.td, "data.csv"),
                            "--out", os.path.join(fx.td, "interp.json")])
        assert_positive(env, code)
        assert env["metrics"]["data_recalc"]["slope"] > 0
    finally:
        fx.cleanup()


@record("interp.mutation_no_exclusion")
def t_interp_mut():
    fx = Fx()
    try:
        obj = json.load(open(fx.interp_input, encoding="utf-8"))
        for c in obj["cause_candidates"]:
            c.pop("excluding_evidence")
        p = wjson(fx.td, "interp_mut.json", obj)
        code, env, _ = run(["interp", "--result", p,
                            "--data", os.path.join(fx.td, "data.csv")])
        assert_mutation(env, code, ["CANDIDATE_NO_EXCLUSION"])
    finally:
        fx.cleanup()


# ================================================================ trace

@record("trace.positive")
def t_trace_pos():
    fx = Fx()
    try:
        code, env, _ = run(["trace", "--interp", fx.interp_input,
                            "--source-root", fx.td,
                            "--out", os.path.join(fx.td, "trace.json")])
        assert_positive(env, code)
        ch = env["metrics"]["chains"]
        assert ch["verified"] == ch["total"] > 0, ch
    finally:
        fx.cleanup()


@record("trace.mutation_file_missing")
def t_trace_mut():
    fx = Fx()
    try:
        obj = json.load(open(fx.interp_input, encoding="utf-8"))
        obj["trend"]["evidence"] = [{"source_file": "ghost.csv", "locator": "row 1"}]
        p = wjson(fx.td, "interp_mut.json", obj)
        code, env, _ = run(["trace", "--interp", p, "--source-root", fx.td])
        assert_mutation(env, code, ["TRACE_FILE_MISSING"])
    finally:
        fx.cleanup()


# ================================================================ audit

@record("audit.positive")
def t_audit_pos():
    fx = Fx()
    try:
        res_path, _ = make_result_pair(fx)
        code, env, _ = run(["audit", "--result", res_path])
        assert_positive(env, code)
    finally:
        fx.cleanup()


@record("audit.mutation_hash_tampered")
def t_audit_mut():
    fx = Fx()
    try:
        res_path, _ = make_result_pair(fx)
        res = json.load(open(res_path, encoding="utf-8"))
        res["artifacts"]["review"]["sha256"] = "0" * 64
        p = wjson(fx.td, "result_tampered.json", res)
        code, env, _ = run(["audit", "--result", p])
        assert_mutation(env, code, ["ARTIFACT_HASH_MISMATCH", "STATUS_DISHONEST"])
    finally:
        fx.cleanup()


# ================================================================ gain

@record("gain.positive_same_input_delta")
def t_gain_pos():
    fx = Fx()
    try:
        res_path, base_path = make_result_pair(fx)
        code, env, _ = run(["gain", "--baseline", base_path, "--skill", res_path])
        assert_positive(env, code)
        deltas = env["metrics"]["gain"]["metric_deltas"]
        assert deltas["experiments_total"] == -8.0, deltas
        assert deltas["predicted_yield_pct"] == 13.5, deltas
    finally:
        fx.cleanup()


@record("gain.mutation_unfair_comparison")
def t_gain_mut():
    fx = Fx()
    try:
        res_path, base_path = make_result_pair(fx)
        base = json.load(open(base_path, encoding="utf-8"))
        base["lineage"]["inputs"][0]["sha256"] = "f" * 64  # 跨输入
        p = wjson(fx.td, "baseline_mut.json", base)
        code, env, _ = run(["gain", "--baseline", p, "--skill", res_path])
        assert_mutation(env, code, ["GAIN_UNFAIR_COMPARISON"])
    finally:
        fx.cleanup()


# ================================================================ 鲁棒性：缺文件 → exit 2

@record("robustness.missing_input_exit2")
def t_robust_missing():
    fx = Fx()
    try:
        ghost = os.path.join(fx.td, "no_such.json")
        cases = [
            ["check", "--protocol", ghost],
            ["controls", "--protocol", ghost],
            ["params", "--protocol", ghost, "--spec", fx.feasible],
            ["params", "--protocol", fx.proto, "--spec", ghost],
            ["schedule", "--protocol", ghost],
            ["risks", "--protocol", ghost],
            ["review", "--protocol", ghost],
            ["resources", "--protocol", ghost, "--inventory", fx.inventory],
            ["resources", "--protocol", fx.proto, "--inventory", ghost],
            ["ethics", "--protocol", ghost],
            ["verify", "--result", ghost, "--source-root", fx.td],
            ["optimize", "--problem", ghost],
            ["fit", "--data", ghost],
            ["diagnose", "--problem", ghost],
            ["replay", "--problem", ghost, "--result", ghost],
            ["interp", "--result", ghost],
            ["trace", "--interp", ghost, "--source-root", fx.td],
            ["audit", "--result", ghost],
            ["gain", "--baseline", ghost, "--skill", ghost],
        ]
        for args in cases:
            code, env, _ = run(args)
            assert_error(env, code)
    finally:
        fx.cleanup()


@record("robustness.bad_json_exit2")
def t_robust_badjson():
    fx = Fx()
    try:
        bad = os.path.join(fx.td, "bad.json")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("{not valid json")
        for args in (["check", "--protocol", bad],
                     ["optimize", "--problem", bad],
                     ["fit", "--data", bad],
                     ["audit", "--result", bad]):
            code, env, _ = run(args)
            assert_error(env, code)
    finally:
        fx.cleanup()


@record("robustness.random_bytes_exit2")
def t_robust_random():
    fx = Fx()
    try:
        rb = os.path.join(fx.td, "rand.bin")
        with open(rb, "wb") as fh:
            fh.write(b"\xff\xfe\x00\x9c" + os.urandom(64))  # 必非合法 UTF-8 JSON
        for args in (["check", "--protocol", rb],
                     ["review", "--protocol", rb],
                     ["audit", "--result", rb]):
            code, env, _ = run(args)
            assert_error(env, code)
    finally:
        fx.cleanup()


# ================================================================ main

def main():
    for name, ok, detail in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name,
                           ("  -- " + detail) if not ok else ""))
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    total = len(RESULTS)
    print("PASS %d/%d" % (passed, total))
    for d in PYCACHE_DIRS:
        shutil.rmtree(os.path.normpath(d), ignore_errors=True)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
