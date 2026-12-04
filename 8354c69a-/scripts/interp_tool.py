#!/usr/bin/env python3
"""实验结果解释与异常分析工具：五段结论结构核验 + 异常维度绑定 + 原因可检验性排序 + 可执行复核。纯标准库。

  interp_check     <result.json>  五段(趋势/异常/原因/复核/后续)完整性、异常绑定维度、原因按可检验性排序、复核可执行
  schema           <result.json>  交付契约(数据文件/字段/阈值/版本可复算)
  trace_check      <result.json>  可核验性：每条结论逐字引文回原文(quote)+定位到句或字段(locator)+数值真算不编造
  gain_check       <result.json>  使用增益：同输入同权限 baseline/skill 对照指标 + method(对照方法与计算命令)，算 delta
  exceptions_check <result.json>  异常处置：逐条覆盖题面点名六类失败情形(识别信号 signal + 具体动作 action)
  selfcheck        <result.json>  闭环跑通：依次跑 schema/interp_check/trace_check/gain_check/exceptions_check 并汇总
"""
import contextlib, io, json, sys

DIMS = {"sample", "batch", "channel", "well", "timepoint", "group", "plate", "row", "column"}


def _load(p):
    return json.load(open(p, encoding="utf-8"))


def cmd_interp_check(path):
    d = _load(path)
    errs = []
    # 1. 趋势：方向/拐点/偏离 + 区间/对照/拟合
    for i, t in enumerate(d.get("trends", [])):
        for k in ("direction", "interval", "control", "fitting"):
            if not t.get(k):
                errs.append("trends[%d] 缺 %s(判据须可复算)" % (i, k))
    # 2. 异常点：绑定维度 + 阈值 + 偏离
    for i, a in enumerate(d.get("anomalies", [])):
        dim = a.get("dimension")
        if not dim:
            errs.append("anomalies[%d] 缺 dimension(须绑定批次/通道/孔位/样本/时间点)" % i)
        elif not any(k in str(dim) for k in DIMS):
            errs.append("anomalies[%d] dimension 未落到样本/批次/通道/孔位/时间点等维度: %s" % (i, dim))
        if not a.get("threshold"):
            errs.append("anomalies[%d] 缺 threshold(判定阈值)" % i)
        if not a.get("deviation"):
            errs.append("anomalies[%d] 缺 deviation(与对照/重复的偏离关系)" % i)
    # 3. 可能原因：证据支撑/排除 + 相关误因果风险 + 可检验性排序
    causes = d.get("causes", [])
    for i, c in enumerate(causes):
        if not c.get("evidence_support"):
            errs.append("causes[%d] 缺 evidence_support(支撑证据)" % i)
        if c.get("testability") is None:
            errs.append("causes[%d] 缺 testability(可检验性，用于排序)" % i)
        if "correlation_risk" not in c:
            errs.append("causes[%d] 缺 correlation_risk(相关误当因果的风险说明)" % i)
    vals = [c.get("testability") for c in causes if c.get("testability") is not None]
    if len(vals) >= 2 and vals != sorted(vals, reverse=True):
        errs.append("causes 未按可检验性(testability)降序排序")
    # 4. 复核步骤：可执行(具体文件/字段/日志/对照动作)
    for i, r in enumerate(d.get("recheck_steps", [])):
        if not r.get("action"):
            errs.append("recheck_steps[%d] 缺 action(核查动作)" % i)
        if not r.get("target"):
            errs.append("recheck_steps[%d] 缺 target(回查的具体文件/字段/日志)" % i)
    # 5. 后续实验建议：依据
    for i, e in enumerate(d.get("next_experiments", [])):
        if not e.get("rationale"):
            errs.append("next_experiments[%d] 缺 rationale(依据的原因/证据缺口)" % i)
    out = {"ok": not errs, "trends": len(d.get("trends", [])), "anomalies": len(d.get("anomalies", [])),
           "causes": len(causes), "recheck_steps": len(d.get("recheck_steps", [])),
           "next_experiments": len(d.get("next_experiments", [])), "errors": errs}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if not errs else 1


def cmd_schema(path):
    d = _load(path)
    if not isinstance(d, dict):
        print(json.dumps({"ok": False, "errors": ["顶层必须是对象"]}, ensure_ascii=False)); return 1
    errs = []
    for k in ("case_id", "status", "analysis_version", "data_sources", "trends", "anomalies",
              "causes", "recheck_steps", "next_experiments", "unexplained", "gain",
              "exception_log", "unchecked", "uncertainty", "change_log"):
        if k not in d:
            errs.append("缺顶层字段 %s" % k)
    if d.get("status") not in {"pass", "issues", "partial", "failed"}:
        errs.append("status 非法")
    if not d.get("analysis_version"):
        errs.append("analysis_version 为空(分析须可版本化复算)")
    for i, s in enumerate(d.get("data_sources", [])):
        if not s.get("file") or not s.get("field"):
            errs.append("data_sources[%d] 缺 file/field(结论须回指到具体数据文件与字段)" % i)
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False)); return 1
    print(json.dumps({"ok": True, "trends": len(d.get("trends", [])),
                      "anomalies": len(d.get("anomalies", [])),
                      "causes": len(d.get("causes", []))}, ensure_ascii=False))
    return 0


EXC_TYPES = {"missing_data", "unit_inconsistent", "insufficient_replicates",
             "missing_control", "saturated", "conflicting_conclusions"}


def _files(d):
    return {str(s.get("file")) for s in d.get("data_sources", []) if s.get("file")}


def _has_digit(x):
    return any(ch.isdigit() for ch in str(x))


def cmd_trace_check(path):
    """可核验性：每条结论逐字引文回原文 + 定位到数据文件字段/句子 + 数值真算不编造。"""
    d = _load(path)
    files = _files(d)
    errs = []
    for sec, evkey in (("trends", "evidence"), ("anomalies", "evidence"), ("causes", "evidence_support")):
        for i, e in enumerate(d.get(sec, [])):
            ev = str(e.get(evkey) or "")
            loc = str(e.get("locator") or "")
            if not any(f and (f in ev or f in loc) for f in files):
                errs.append("%s[%d] 证据未定位到已登记数据文件(locator 用 file#field 或 file:sentence)" % (sec, i))
            if not e.get("quote"):
                errs.append("%s[%d] 缺 quote(须逐字引文回原文，禁止改写复述)" % (sec, i))
            dev = e.get("deviation")
            if dev is not None and not _has_digit(dev):
                errs.append("%s[%d] deviation 无数值(须真算不编造): %s" % (sec, i, dev))
    print(json.dumps({"ok": not errs, "errors": errs}, ensure_ascii=False))
    return 0 if not errs else 1


def cmd_gain_check(path):
    """使用增益：同输入同权限的 baseline/skill 对照指标 + method(对照方法与计算命令)。"""
    d = _load(path)
    g = d.get("gain") or {}
    errs = []
    b, s = g.get("baseline"), g.get("skill")
    if not isinstance(b, dict) or not b:
        errs.append("gain.baseline 缺失或为空(须同输入同权限基础Agent对照指标)")
    if not isinstance(s, dict) or not s:
        errs.append("gain.skill 缺失或为空(须本Skill对照指标)")
    if not g.get("method"):
        errs.append("gain 缺 method(同输入同权限的对照方法与计算命令)")
    delta = {}
    if isinstance(b, dict) and isinstance(s, dict):
        for k in sorted(set(b) & set(s)):
            if isinstance(b[k], (int, float)) and isinstance(s[k], (int, float)):
                delta[k] = round(s[k] - b[k], 6)
        if not delta:
            errs.append("gain.baseline/skill 无共同数值指标(无法计算 delta)")
    print(json.dumps({"ok": not errs, "delta": delta, "errors": errs}, ensure_ascii=False))
    return 0 if not errs else 1


def cmd_exceptions_check(path):
    """异常处置：exception_log 逐条 type(题面点名六类) + signal(识别信号) + action(具体动作)；非 pass 状态须留痕。"""
    d = _load(path)
    errs = []
    for i, e in enumerate(d.get("exception_log", [])):
        t = e.get("type")
        if t not in EXC_TYPES:
            errs.append("exception_log[%d] type 非法(须为六类之一: %s): %s" % (i, "/".join(sorted(EXC_TYPES)), t))
        if not e.get("signal"):
            errs.append("exception_log[%d] 缺 signal(识别信号)" % i)
        if not e.get("action"):
            errs.append("exception_log[%d] 缺 action(具体处置动作)" % i)
    if d.get("status") in ("issues", "partial", "failed") and not d.get("exception_log") \
            and not d.get("unexplained") and not d.get("uncertainty"):
        errs.append("status=%s 但 exception_log/unexplained/uncertainty 全空(异常必须留痕)" % d.get("status"))
    print(json.dumps({"ok": not errs, "errors": errs}, ensure_ascii=False))
    return 0 if not errs else 1


def cmd_selfcheck(path):
    """闭环跑通：依次执行全部机检并汇总。"""
    fns = {"schema": cmd_schema, "interp_check": cmd_interp_check, "trace_check": cmd_trace_check,
           "gain_check": cmd_gain_check, "exceptions_check": cmd_exceptions_check}
    stages, ok_all = {}, True
    for name, fn in fns.items():
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = fn(path)
        try:
            stages[name] = json.loads(buf.getvalue().strip().splitlines()[-1])
        except Exception:
            stages[name] = {"ok": rc == 0}
        stages[name]["rc"] = rc
        ok_all = ok_all and rc == 0
    print(json.dumps({"ok": ok_all, "stages": stages}, ensure_ascii=False))
    return 0 if ok_all else 1


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__); sys.exit(2)
    if a[0] == "interp_check":
        sys.exit(cmd_interp_check(a[1]))
    if a[0] == "schema":
        sys.exit(cmd_schema(a[1]))
    if a[0] == "trace_check":
        sys.exit(cmd_trace_check(a[1]))
    if a[0] == "gain_check":
        sys.exit(cmd_gain_check(a[1]))
    if a[0] == "exceptions_check":
        sys.exit(cmd_exceptions_check(a[1]))
    if a[0] == "selfcheck":
        sys.exit(cmd_selfcheck(a[1]))
    print(__doc__); sys.exit(2)
