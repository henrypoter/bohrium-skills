#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""methodkit.py — acad-review R2 方法学审查内核（纯 Python 3 标准库）。

实现 revkit 的 R2 三个子命令（签名固定 ``(env, ns)``，信封由 revkit.py 统一收尾）：

  preflight  --manuscript ms.txt [--manifest m.json] [--variables] [--out report.json]
      ① 研究设计审查：DESIGN_QUESTION_MISMATCH / CONTROL_DECLARATION_MISSING /
        ENDPOINT_UNCLEAR
      ② 变量定义审查（--variables 或默认开）：VARIABLE_UNDEFINED /
        VARIABLE_BASIS_MISSING / VARIABLE_MODEL_MISMATCH
      ③ 统计方法审查：TEST_DESIGN_MISMATCH / ASSUMPTION_UNSTATED /
        MULTIPLICITY_UNADDRESSED
  statcheck  --manuscript ms.txt [--tables t.json] [--alpha 0.05] [--methods]
             [--report] [--out report.json]
      ① 正文 vs 表格数值一致性 STAT_INCONSISTENT；② 摘要/方法/结果样本量一致性
      N_INCONSISTENT；③ 显著性表述 SIGNIFICANCE_MISMATCH；④ 统计量与自由度配对
      DF_MISMATCH；⑤ 效应量与 CI 报告规范 EFFECT_SIZE_MISSING
  power      --manuscript ms.txt [--spec power.json] [--out report.json]
      ① POWER_BASIS_MISSING；② POWER_PARAMS_MISSING；③ N_DEVIATION_UNEXPLAINED
      （偏差 >20% 未解释）；④ ATTRITION_UNADDRESSED；⑤ spec 提供时按两独立组
      t 检验正态近似真算所需 n → N_INSUFFICIENT

复用来源：
  - 确定性闸门/违例码思路、正态近似样本量公式
      ← competition-p5/dec-review-q2/submission/scripts/review_tool.py
    （cmd_preflight / cmd_statcheck / cmd_power，82/82 bench 已验证）
  - 正态分位（z）← 同包 stat.py 的 t_ppf（不完全 Beta 实算，df=1e6 逼近正态），
    不查表、不依赖第三方库。

铁律：
  1. 纯标准库（json/re/os/math + 同包 envelope/stat）。禁第三方/网络。
  2. 绝不裸异常：输入级失败 → FigkitError（信封 exit 2）；
     局部文本解析失败 → mark_unchecked，绝不崩。
  3. 每条审查意见落到稿件具体行号（locator，1 起），不黑箱。
  4. 数字真提取真比对；效能真计算。
  5. env['next_actions'] 写人工接管步骤。
"""
import json
import math
import os
import re

try:  # 包内引用（revkit 引擎）
    from .envelope import (FigkitError, add_violation, mark_unchecked,
                           fail_command, read_json, bind_artifact)
    from .stat import t_ppf
except ImportError:  # 允许脱离包上下文直接自测
    from envelope import (FigkitError, add_violation, mark_unchecked,
                          fail_command, read_json, bind_artifact)
    from stat import t_ppf

__all__ = ["cmd_preflight", "cmd_statcheck", "cmd_power"]

MODULE_VERSION = "1.0.0"

# 偏差解释阈值：实际入组 vs 估算样本量相对偏差超过 20% 必须解释（题面口径）
N_DEVIATION_TOL = 0.20


# ================================================================ 基础工具

def _read_text(path, what):
    """读取 UTF-8 稿件文本；任何失败 → FigkitError（信封 exit 2），绝不裸异常。"""
    if not path:
        fail_command("INPUT_MISSING", "%s path not provided (use --manuscript)" % what)
    if not os.path.exists(path):
        fail_command("INPUT_NOT_FOUND", "%s does not exist: %s" % (what, path),
                     {"path": path})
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


def _guard(env, item, fn):
    """局部解析保护：失败 → mark_unchecked，绝不把异常抛出命令边界。"""
    try:
        fn()
    except FigkitError:
        raise
    except Exception as exc:  # noqa: BLE001 —— 铁律 2：诚实降级
        mark_unchecked(env, item, "parse failed: %s: %s" % (type(exc).__name__, exc))


def _find_line(lines, *regexes):
    """返回首个命中行 (lineno, text)；locator 从 1 开始。"""
    for i, ln in enumerate(lines, 1):
        for rx in regexes:
            if rx.search(ln):
                return i, ln.strip()
    return None, ""


def _tokens(text):
    """文本 → 比对用 token 集：拉丁词（小写）+ CJK 二元组。"""
    latin = set(w for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]*", str(text).lower()))
    grams = set()
    for seg in re.findall(r"[一-鿿]+", str(text)):
        for i in range(len(seg) - 1):
            grams.add(seg[i:i + 2])
        if len(seg) == 1:
            grams.add(seg)
    return latin | grams


def _decimals(num_str):
    s = str(num_str)
    return len(s.split(".")[1]) if "." in s else 0


def _cell_num(cell):
    """表格单元格 → float；非数值返回 None（绝不静默置零）。"""
    if isinstance(cell, bool):
        return None
    if isinstance(cell, (int, float)):
        v = float(cell)
        return v if math.isfinite(v) else None
    try:
        return float(str(cell).strip().replace(",", "").rstrip("%"))
    except (TypeError, ValueError):
        return None


def _write_report(env, ns, payload):
    """把审查报告写到 ns.out 并绑定工件哈希；写失败降级为 unchecked。"""
    out = getattr(ns, "out", None)
    if not out:
        return None
    payload = dict(payload)
    payload["methodkit_version"] = MODULE_VERSION
    try:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False, indent=2))
    except OSError as exc:
        mark_unchecked(env, "report:%s" % out, "cannot write report: %s" % exc)
        return None
    bind_artifact(env, out, must_exist=True)
    return out


def _report_payload(command, env, inputs):
    return {
        "command": command,
        "status": env["status"],
        "inputs": inputs,
        "metrics": env["metrics"],
        "violations": env["violations"],
        "unchecked": env["unchecked"],
        "next_actions": env["next_actions"],
    }


def _z(p):
    """标准正态分位：用 stat.t_ppf(df=1e6) 逼近（t→N 极限），纯 Python 实算。"""
    return t_ppf(p, 1e6)


# ================================================================ 稿件分段

_SECTION_RULES = [
    ("abstract", re.compile(r"^\s*(?:\d+[.、．]\s*)?(摘要|abstract)[\s:：]*$", re.I)),
    ("intro", re.compile(r"^\s*(?:\d+[.、．]\s*)?(引言|前言|introduction|background)[\s:：]*$", re.I)),
    ("methods", re.compile(r"^\s*(?:\d+[.、．]\s*)?(方法|材料与方法|资料与方法|methods?|materials\s+and\s+methods|patients\s+and\s+methods)[\s:：]*$", re.I)),
    ("results", re.compile(r"^\s*(?:\d+[.、．]\s*)?(结果|results)[\s:：]*$", re.I)),
    ("discussion", re.compile(r"^\s*(?:\d+[.、．]\s*)?(讨论|discussion)[\s:：]*$", re.I)),
    ("conclusion", re.compile(r"^\s*(?:\d+[.、．]\s*)?(结论|conclusions?)[\s:：]*$", re.I)),
]


def _section_of(line):
    """短行（<=14 字符去空白）且以节名开头才判定为节标题，避免误判正文句。"""
    s = line.strip()
    if len(s) > 20:
        return None
    for name, rx in _SECTION_RULES:
        if rx.match(s):
            return name
    return None


def _tag_sections(lines):
    """逐行打节标签，返回 [(lineno, section, text)]。"""
    sec = "other"
    out = []
    for i, ln in enumerate(lines, 1):
        s = _section_of(ln)
        if s:
            sec = s
        out.append((i, sec, ln))
    return out


# ================================================================ 数字声明提取

_RX_N = re.compile(r"(?<![A-Za-z])[nN]\s*=\s*(\d{1,6})")
_RX_P = re.compile(r"(?<![A-Za-z])p\s*([<≤>≥]=?|=)\s*(0?\.\d+|\d+\.\d+)", re.I)
_RX_MEAN = re.compile(r"(?:mean|均值|平均值|平均|均数)\s*[:=为]?\s*(-?\d+(?:\.\d+)?)", re.I)
_RX_SD = re.compile(r"(?<![A-Za-z])SD\s*[:=为]?\s*(\d+(?:\.\d+)?)|标准差\s*[:=为]?\s*(\d+(?:\.\d+)?)", re.I)
_RX_T = re.compile(r"(?<![A-Za-z])t\s*\(\s*(\d+)\s*\)\s*=\s*(-?\d+(?:\.\d+)?)")


def _extract_claims(tagged):
    """从稿件提取数字声明：n / p / mean / SD / t(df)=x，带行号与节标签。"""
    claims = []
    for lineno, sec, ln in tagged:
        for m in _RX_N.finditer(ln):
            claims.append({"kind": "n", "value": float(m.group(1)), "raw": m.group(0),
                           "line": lineno, "section": sec, "decimals": 0,
                           "tokens": _tokens(ln)})
        for m in _RX_P.finditer(ln):
            sign = m.group(1).replace("≤", "<=").replace("≥", ">=")
            claims.append({"kind": "p", "value": float(m.group(2)),
                           "sign": sign, "raw": m.group(0), "line": lineno,
                           "section": sec, "decimals": _decimals(m.group(2)),
                           "tokens": _tokens(ln)})
        for m in _RX_MEAN.finditer(ln):
            claims.append({"kind": "mean", "value": float(m.group(1)), "raw": m.group(0),
                           "line": lineno, "section": sec,
                           "decimals": _decimals(m.group(1)), "tokens": _tokens(ln)})
        for m in _RX_SD.finditer(ln):
            num = m.group(1) if m.group(1) is not None else m.group(2)
            claims.append({"kind": "sd", "value": float(num), "raw": m.group(0),
                           "line": lineno, "section": sec,
                           "decimals": _decimals(num), "tokens": _tokens(ln)})
        for m in _RX_T.finditer(ln):
            claims.append({"kind": "t", "df": int(m.group(1)),
                           "value": float(m.group(2)), "raw": m.group(0),
                           "line": lineno, "section": sec, "tokens": _tokens(ln)})
    return claims


# ================================================================ preflight

_DESIGN_RULES = [
    ("rct", re.compile(r"随机对照|随机分组|随机临床试验|randomi[sz]ed|\brct\b", re.I)),
    ("cohort", re.compile(r"队列|cohort", re.I)),
    ("case_control", re.compile(r"病例对照|case[- ]?control", re.I)),
    ("cross_sectional", re.compile(r"横断面|cross[- ]?sectional|现况调查", re.I)),
]
_OBSERVATIONAL = {"cohort", "case_control", "cross_sectional"}
_RX_CAUSAL_Q = re.compile(
    r"因果|效应|疗效|是否(能|可)?(够)?(降低|提高|改善|导致|引起|减少|增加)|"
    r"causal|efficacy|effect\s+of|reduce[sd]?|improve[sd]?|prevent[sd]?", re.I)
_RX_CONTROL = re.compile(r"对照组|control\s+group|placebo|安慰剂", re.I)
_RX_RANDOM = re.compile(r"随机|randomi[sz]", re.I)
_RX_BLIND = re.compile(r"盲法|双盲|单盲|blind|mask", re.I)
_RX_BIAS = re.compile(r"偏倚|混杂|bias|confound|匹配|matching|propensity|校正混杂", re.I)
_RX_ENDPOINT = re.compile(
    r"主要终点|主要结局|主要指标|主要假设|primary\s+(endpoint|outcome|hypothesis)|"
    r"primary\s+aim|预设终点", re.I)

_RX_PAIRED_DS = re.compile(r"配对|paired|重复测量|repeated|前后|pre[- ]?post|自身对照", re.I)
_RX_PAIRED_TEST = re.compile(r"配对|paired|重复测量|repeated|mixed|wilcoxon|符号秩|mcnemar", re.I)
_RX_INDEP = re.compile(r"独立|independent|two[- ]?sample|成组|unpaired|between", re.I)
_RX_CORRECT = re.compile(r"校正|矫正|bonferroni|bonferroni|tukey|holm|fdr|scheffe|"
                         r"bonfer|correction|adjusted?|多重比较|multiplicity", re.I)
_ZH_DIGIT = {"两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6}
_RX_GROUPS = re.compile(r"([两二三四五六2-9])\s*组|(\d+)[^\d]{0,20}?groups?", re.I)

_RX_CONTINUOUS_TEST = re.compile(
    r"t\s*检验|t[- ]?test|方差分析|anova|线性回归|linear\s+regression|pearson", re.I)
_RX_CATEGORICAL_TEST = re.compile(
    r"卡方|chi[- ]?square|fisher|logistic|逻辑回归|秩和|wilcoxon|mann[- ]?whitney", re.I)
_RX_CONTINUOUS_VAR = re.compile(
    r"连续|计量|数值|均数|mean|mmhg|mmol|mg|量表|score|评分|浓度|水平", re.I)
_RX_CATEGORICAL_VAR = re.compile(
    r"分类|计数|二分类|率|比例|是否|阳性|阴性|categorical|binary|incidence|发生", re.I)
_RX_CUTPOINT = re.compile(r"切点|截断|cutoff|cut[- ]?off|threshold|[≥>]=?\s*\d", re.I)


def _group_count(*texts):
    """从文本识别比较组数；识别不到返回 None（不猜）。"""
    for t in texts:
        m = _RX_GROUPS.search(str(t))
        if m:
            tok = m.group(1) or m.group(2)
            return _ZH_DIGIT.get(tok, None) if not tok.isdigit() else int(tok)
    return None


def _locate_test(lines, test):
    """把 manifest 里的检验名落到稿件行号；落不到则回链 manifest。"""
    t = str(test)
    cands = [k for k in ("t检验", "t 检验", "t-test", "卡方", "chi", "方差分析",
                         "anova", "回归", "regression", "秩和", "wilcoxon", "fisher")
             if k.lower() in t.lower()]
    rxs = [re.compile(re.escape(k), re.I) for k in cands]
    if rxs:
        lineno, text = _find_line(lines, *rxs)
        if lineno:
            return str(lineno), text
    return "manifest", ""


def _pf_design(env, lines, manifest):
    """① 研究设计审查。"""
    text = "\n".join(lines)
    design, dline = None, None
    for name, rx in _DESIGN_RULES:
        ln, _ = _find_line(lines, rx)
        if ln and (dline is None or ln < dline):
            design, dline = name, ln
    if isinstance(manifest, dict) and manifest.get("design"):
        design = str(manifest["design"]).strip().lower() or design
        dline = dline or 1
    env["metrics"]["design_detected"] = design
    if design is None:
        mark_unchecked(env, "design_review",
                       "manuscript 中未识别到设计类型声明（RCT/队列/病例对照/横断面）")
        return
    qln, qtext = _find_line(lines, _RX_CAUSAL_Q)
    question = "causal" if qln else "unknown"
    # manifest 显式声明的研究问题类型也参与判定（并集语义：
    # 正文正则检出 causal 或 manifest 声明 causal 均视为 causal；
    # 否则用 manifest 声明值，避免该字段形同虚设）
    if isinstance(manifest, dict) and manifest.get("research_question_type"):
        mq = str(manifest["research_question_type"]).strip().lower()
        question = "causal" if (question == "causal" or mq == "causal") else mq
    env["metrics"]["question_type"] = question
    # 设计类型与研究问题匹配
    if design in _OBSERVATIONAL and question == "causal":
        add_violation(env, "DESIGN_QUESTION_MISMATCH",
                      target="study design vs research question",
                      expected="因果问题需 RCT 等实验性设计（或显式因果推断框架）",
                      actual="%s 观察性设计回答因果问题" % design,
                      locator=str(dline or qln),
                      design=design, question_line=qln)
    # 对照/分组/盲法/偏倚控制声明
    has_ctrl = _RX_CONTROL.search(text)
    has_rand = _RX_RANDOM.search(text)
    has_blind = _RX_BLIND.search(text)
    has_bias = _RX_BIAS.search(text)
    if design == "rct":
        missing = [lab for lab, ok in
                   (("对照组", has_ctrl), ("随机化", has_rand), ("盲法", has_blind))
                   if not ok]
        if missing:
            add_violation(env, "CONTROL_DECLARATION_MISSING",
                          target="RCT 控制声明",
                          expected="随机/对照/盲法声明齐全",
                          actual="缺: %s" % ",".join(missing),
                          locator=str(dline or 1), missing=missing)
    elif design in _OBSERVATIONAL and not (has_bias and has_ctrl):
        add_violation(env, "CONTROL_DECLARATION_MISSING",
                      target="观察性研究偏倚控制声明",
                      expected="对照/比较组 + 混杂/偏倚控制声明",
                      actual="对照组=%s 偏倚控制=%s" % (bool(has_ctrl), bool(has_bias)),
                      locator=str(dline or 1))
    # 主要终点与假设事先明确
    eln, _ = _find_line(lines, _RX_ENDPOINT)
    if not eln:
        add_violation(env, "ENDPOINT_UNCLEAR",
                      target="primary endpoint / hypothesis",
                      expected="主要终点与主要假设事先明确声明",
                      actual="未检索到主要终点/主要假设声明",
                      locator=str(dline or 1))


def _pf_variables(env, lines, manifest):
    """② 变量定义审查（--variables 或默认开）。"""
    if not isinstance(manifest, dict) or not isinstance(manifest.get("variables"), list):
        mark_unchecked(env, "variables_review",
                       "未提供 manifest.variables，变量定义审查无法机器核对")
        return
    outcome_types = []
    for idx, var in enumerate(manifest["variables"]):
        if not isinstance(var, dict):
            mark_unchecked(env, "variables[%d]" % idx, "条目不是对象，跳过")
            continue
        name = str(var.get("name") or "variables[%d]" % idx)
        lineno, _ = _find_line(lines, re.compile(re.escape(name), re.I))
        loc = str(lineno) if lineno else "manifest"
        definition = str(var.get("definition") or "").strip()
        measure = str(var.get("measure") or "").strip()
        # definition / measure 非空
        if not definition or not measure:
            add_violation(env, "VARIABLE_UNDEFINED", target=name,
                          expected="definition 与 measure 均非空",
                          actual="definition=%r measure=%r"
                                 % (definition[:40], measure[:40]),
                          locator=loc, variable=name)
        # 切点/单位/缺失值处理有依据
        basis_missing = []
        if not str(var.get("unit") or "").strip():
            basis_missing.append("unit")
        if not str(var.get("missing_policy") or "").strip():
            basis_missing.append("missing_policy")
        if _RX_CUTPOINT.search(definition + " " + measure) \
                and not str(var.get("basis") or "").strip():
            basis_missing.append("cutpoint_basis")
        if basis_missing:
            add_violation(env, "VARIABLE_BASIS_MISSING", target=name,
                          expected="单位与缺失值处理齐全；有切点时须给依据(basis)",
                          actual="缺: %s" % ",".join(basis_missing),
                          locator=loc, variable=name, missing=basis_missing)
        # 记录结局变量类型供模型匹配
        if str(var.get("role") or "").strip().lower() == "outcome":
            blob = definition + " " + measure + " " + str(var.get("unit") or "")
            if _RX_CATEGORICAL_VAR.search(blob) and not _RX_CONTINUOUS_VAR.search(blob):
                outcome_types.append((name, "categorical"))
            elif _RX_CONTINUOUS_VAR.search(blob):
                outcome_types.append((name, "continuous"))
            else:
                outcome_types.append((name, "unknown"))
    env["metrics"]["variables_checked"] = len(manifest["variables"])
    env["metrics"]["outcome_types"] = {n: t for n, t in outcome_types}

    # 变量类型与统计模型匹配：结局变量 vs 主分析检验
    methods = manifest.get("stats_methods")
    if not isinstance(methods, list) or not methods or not outcome_types:
        if not outcome_types:
            mark_unchecked(env, "variable_model_match",
                           "manifest 未声明 role=outcome 的变量，类型匹配无法核对")
        return
    oname, otype = outcome_types[0]
    if otype == "unknown":
        mark_unchecked(env, "variable_model_match",
                       "结局变量 %s 的类型无法从 definition/measure 判定" % oname)
        return
    # 优先选择提到结局变量名的检验；否则取第一个（视为主分析）
    primary = None
    for mth in methods:
        if isinstance(mth, dict) and oname in (str(mth.get("test", ""))
                                               + str(mth.get("data_structure", ""))
                                               + str(mth.get("variable", ""))):
            primary = mth
            break
    if primary is None:
        primary = methods[0] if isinstance(methods[0], dict) else None
    if primary is None:
        return
    test = str(primary.get("test", ""))
    cont = bool(_RX_CONTINUOUS_TEST.search(test))
    cate = bool(_RX_CATEGORICAL_TEST.search(test))
    loc, _ = _locate_test(lines, test)
    if (otype == "continuous" and cate and not cont) or \
       (otype == "categorical" and cont and not cate):
        add_violation(env, "VARIABLE_MODEL_MISMATCH", target=oname,
                      expected="结局变量类型(%s)与主分析检验匹配" % otype,
                      actual="检验 %r 与 %s 结局不匹配" % (test, otype),
                      locator=loc, variable=oname, test=test)


def _pf_stats_methods(env, lines, manifest):
    """③ 统计方法审查。"""
    if not isinstance(manifest, dict) or not isinstance(manifest.get("stats_methods"), list):
        mark_unchecked(env, "stats_methods_review",
                       "未提供 manifest.stats_methods，统计方法审查无法机器核对")
        return
    env["metrics"]["stats_methods_checked"] = len(manifest["stats_methods"])
    for idx, mth in enumerate(manifest["stats_methods"]):
        if not isinstance(mth, dict):
            mark_unchecked(env, "stats_methods[%d]" % idx, "条目不是对象，跳过")
            continue
        test = str(mth.get("test", "")).strip()
        ds = str(mth.get("data_structure", "")).strip()
        assumptions = mth.get("assumptions")
        loc, _ = _locate_test(lines, test or "stats_methods[%d]" % idx)
        # 检验与数据结构匹配
        if test:
            if _RX_PAIRED_DS.search(ds) and _RX_INDEP.search(test) \
                    and not _RX_PAIRED_TEST.search(test):
                add_violation(env, "TEST_DESIGN_MISMATCH", target=test,
                              expected="配对/重复测量数据须用配对检验",
                              actual="配对数据 (%s) 使用独立检验 %r" % (ds, test),
                              locator=loc, data_structure=ds)
            elif re.search(r"独立|independent", ds, re.I) \
                    and _RX_PAIRED_TEST.search(test) and not _RX_INDEP.search(test):
                add_violation(env, "TEST_DESIGN_MISMATCH", target=test,
                              expected="独立样本数据须用独立检验",
                              actual="独立数据 (%s) 使用配对检验 %r" % (ds, test),
                              locator=loc, data_structure=ds)
        # 分布假设声明
        if not assumptions or (isinstance(assumptions, (str, list, dict))
                               and not str(assumptions).strip(" []{}'\"")):
            add_violation(env, "ASSUMPTION_UNSTATED", target=test or
                          "stats_methods[%d]" % idx,
                          expected="声明分布/方差齐性等前提假设",
                          actual="assumptions 为空",
                          locator=loc)
        # 多重比较校正
        ngroups = _group_count(ds, test, mth.get("groups", ""))
        if ngroups and ngroups > 2:
            blob = test + " " + ds + " " + str(assumptions or "") \
                + " " + str(mth.get("correction", ""))
            if not _RX_CORRECT.search(blob):
                add_violation(env, "MULTIPLICITY_UNADDRESSED", target=test,
                              expected="%d 组比较须声明多重比较校正" % ngroups,
                              actual="未声明 Bonferroni/Tukey/FDR 等校正",
                              locator=loc, n_groups=ngroups)


def cmd_preflight(env, ns):
    """R2 方法学预检：研究设计 / 变量定义 / 统计方法 三段审查。"""
    text = _read_text(getattr(ns, "manuscript", None), "manuscript")
    lines = text.splitlines()
    manifest = None
    mpath = getattr(ns, "manifest", None)
    if mpath:
        manifest = read_json(mpath, required=True)
        if not isinstance(manifest, dict):
            fail_command("MANIFEST_INVALID", "manifest 顶层必须是对象",
                         {"path": mpath})
    env["metrics"]["manuscript"] = os.path.abspath(ns.manuscript)
    env["metrics"]["lines"] = len(lines)
    env["metrics"]["manifest"] = os.path.abspath(mpath) if mpath else None
    env["metrics"]["variables_flag"] = bool(getattr(ns, "variables", False))

    _guard(env, "design_review", lambda: _pf_design(env, lines, manifest))
    _guard(env, "variables_review", lambda: _pf_variables(env, lines, manifest))
    _guard(env, "stats_methods_review", lambda: _pf_stats_methods(env, lines, manifest))

    env["next_actions"] = [
        "DESIGN_* 违例：由方法学审稿人核对研究方案/注册信息，确认设计类型与"
        "研究问题是否匹配，必要时要求作者改写问题或补充因果推断框架",
        "VARIABLE_* 违例：要求作者在变量定义表中补齐 definition/measure/unit/"
        "missing_policy 与切点依据，并逐条回链稿件方法节",
        "TEST_*/ASSUMPTION_*/MULTIPLICITY_* 违例：核对统计分析计划(SAP)，"
        "确认检验-数据结构匹配、假设检验前提与多重性校正声明",
    ]
    env["summary"] = "preflight: %d violation(s), %d unchecked" % (
        len(env["violations"]), len(env["unchecked"]))
    _write_report(env, ns, _report_payload("preflight", env, {
        "manuscript": env["metrics"]["manuscript"],
        "manifest": env["metrics"]["manifest"]}))


# ================================================================ statcheck

_TABLE_ANCHOR = {
    "mean": {"mean", "均值", "平均", "均数"},
    "sd": {"sd", "标准差"},
    "p": {"p", "p值", "pvalue"},
}

_RX_NEGSIG = re.compile(
    r"不显著|无显著|未见显著|没有显著|差异无统计学|无统计学意义|"
    r"not\s+statistically\s+significant|no\s+significant|not\s+significant|"
    r"non[- ]?significant", re.I)
_RX_POSSIG = re.compile(r"显著|significant", re.I)
_RX_EFFECT = re.compile(
    r"95\s*%\s*CI|置信区间|confidence\s+interval|效应量|effect\s+size|"
    r"cohen'?s?\s*d|mean\s+difference|均数差|\bOR\b|\bRR\b|\bHR\b|\bMD\b", re.I)


def _parse_tables(data):
    """tables JSON → [{'table','label','tokens','numbers'}]；label=标题+表头+行首。"""
    if not isinstance(data, dict):
        fail_command("TABLES_INVALID", "tables 顶层必须是 {table_id: {...}} 对象")
    rows = []
    for tid, tbl in data.items():
        if not isinstance(tbl, dict):
            mark_rows = rows.append({"table": str(tid), "label": str(tbl),
                                     "tokens": _tokens(str(tbl)), "numbers": []})
            continue
        caption = str(tbl.get("caption", ""))
        rws = tbl.get("rows")
        if not isinstance(rws, list) or not rws:
            rows.append({"table": str(tid), "label": caption,
                         "tokens": _tokens(caption), "numbers": []})
            continue
        header = " ".join(str(c) for c in rws[0]) if isinstance(rws[0], (list, tuple)) else ""
        for r in rws[1:]:
            if not isinstance(r, (list, tuple)):
                continue
            label = "%s %s %s" % (caption, header, str(r[0] if r else ""))
            nums = [v for v in (_cell_num(c) for c in r) if v is not None]
            rows.append({"table": str(tid), "label": label.strip(),
                         "tokens": _tokens(label), "numbers": nums})
    return rows


def _sc_table_consistency(env, claims, rows):
    """① 正文 vs 表格数值一致性（n 由 ② 专查，此处跳过）。"""
    compared = 0
    for c in claims:
        if c["kind"] not in _TABLE_ANCHOR:
            continue
        anchor = _TABLE_ANCHOR[c["kind"]]
        cand = [r for r in rows if r["numbers"]
                and (r["tokens"] & anchor)
                and ((r["tokens"] & c["tokens"]) - anchor)]
        if not cand:
            continue
        compared += 1
        nums = [v for r in cand for v in r["numbers"]]
        tol = 0.5 * 10 ** (-c.get("decimals", 6)) + 1e-12
        hit = any(abs(v - c["value"]) <= tol for v in nums)
        if not hit and c["kind"] == "p" and c.get("sign") in ("<", "<="):
            hit = any(v <= c["value"] + tol for v in nums)
        if not hit:
            nearest = min(nums, key=lambda v: abs(v - c["value"]))
            add_violation(env, "STAT_INCONSISTENT",
                          target="line %d vs tables %s"
                                 % (c["line"], sorted({r['table'] for r in cand})),
                          expected="表格对应值 %g" % nearest,
                          actual="正文 %s=%s" % (c["kind"], c["raw"]),
                          locator=str(c["line"]),
                          kind=c["kind"],
                          table_rows=[r["label"][:60] for r in cand])
    env["metrics"]["claims_compared_to_tables"] = compared


def _sc_n_consistency(env, claims):
    """② 摘要/方法/结果三处 n 一致性（以各节最大 n 为总样本量）。"""
    per_sec = {}
    for c in claims:
        if c["kind"] == "n":
            per_sec.setdefault(c["section"], []).append(int(c["value"]))
    totals = {s: max(v) for s, v in per_sec.items()
              if s in ("abstract", "methods", "results") and v}
    env["metrics"]["n_by_section"] = totals
    if len(set(totals.values())) > 1:
        first_line = min(c["line"] for c in claims
                         if c["kind"] == "n" and c["section"] in totals)
        add_violation(env, "N_INCONSISTENT", target="sample size across sections",
                      expected="摘要/方法/结果 n 一致",
                      actual="; ".join("%s n=%d" % kv for kv in sorted(totals.items())),
                      locator=str(first_line), n_by_section=totals)


def _sc_significance(env, tagged, claims, alpha):
    """③ p 值与显著性表述一致。"""
    by_line = {}
    for c in claims:
        if c["kind"] == "p":
            by_line.setdefault(c["line"], []).append(c)
    for lineno, sec, ln in tagged:
        pcs = by_line.get(lineno)
        if not pcs:
            continue
        if _RX_NEGSIG.search(ln):
            wording = "not_significant"
        elif _RX_POSSIG.search(ln):
            wording = "significant"
        else:
            continue
        for c in pcs:
            if c.get("sign") in ("<", "<="):
                is_sig = c["value"] <= alpha
            elif c.get("sign") in (">", ">="):
                is_sig = False
            else:
                is_sig = c["value"] < alpha
            if is_sig and wording == "not_significant":
                add_violation(env, "SIGNIFICANCE_MISMATCH", target=c["raw"],
                              expected="p%s%g < alpha=%g 应表述为显著"
                                       % (c.get("sign", "="), c["value"], alpha),
                              actual="同行表述为不显著/无显著差异",
                              locator=str(lineno))
            elif not is_sig and wording == "significant":
                add_violation(env, "SIGNIFICANCE_MISMATCH", target=c["raw"],
                              expected="p=%g >= alpha=%g 不得表述为显著"
                                       % (c["value"], alpha),
                              actual="同行表述为显著",
                              locator=str(lineno))


def _sc_df(env, claims):
    """④ 统计量与自由度配对：t(df) 的 df ∈ {n-2, n-1}（n 为稿件最大样本量）。"""
    tclaims = [c for c in claims if c["kind"] == "t"]
    ns = [int(c["value"]) for c in claims if c["kind"] == "n"]
    if not tclaims:
        return
    if not ns:
        mark_unchecked(env, "df_check", "稿件中无 n 声明，t(df) 自由度无法核对")
        return
    n = max(ns)
    ok = {n - 2, n - 1}
    for c in tclaims:
        if c["df"] not in ok:
            add_violation(env, "DF_MISMATCH", target=c["raw"],
                          expected="n=%d 时 t 检验 df ∈ %s" % (n, sorted(ok)),
                          actual="df=%d" % c["df"],
                          locator=str(c["line"]), n=n)


def _sc_effect_size(env, text, claims):
    """⑤ 效应量与 CI 齐全（结果报告规范）。"""
    inferential = [c for c in claims if c["kind"] in ("p", "t")]
    if not inferential:
        mark_unchecked(env, "effect_size_reporting",
                       "稿件中无 p/t 统计声明，结果报告规范不适用")
        return
    if not _RX_EFFECT.search(text):
        first = min(c["line"] for c in inferential)
        add_violation(env, "EFFECT_SIZE_MISSING", target="results reporting",
                      expected="报告效应量与 95% CI（精确 p 值之外）",
                      actual="检索到 %d 处 p/t 声明但无效应量/CI" % len(inferential),
                      locator=str(first))


def cmd_statcheck(env, ns):
    """R2 数值与统计一致性核对：正文/表格/摘要数字真提取真比对。"""
    text = _read_text(getattr(ns, "manuscript", None), "manuscript")
    lines = text.splitlines()
    tagged = _tag_sections(lines)
    alpha = float(getattr(ns, "alpha", 0.05) or 0.05)
    if not 0 < alpha < 1:
        fail_command("ALPHA_INVALID", "alpha 必须在 (0,1): %r" % alpha)
    tpath = getattr(ns, "tables", None)
    rows = None
    if tpath:
        rows = _parse_tables(read_json(tpath, required=True))
    env["metrics"]["manuscript"] = os.path.abspath(ns.manuscript)
    env["metrics"]["alpha"] = alpha
    env["metrics"]["tables"] = os.path.abspath(tpath) if tpath else None

    claims = []
    _guard(env, "claim_extraction",
           lambda: claims.extend(_extract_claims(tagged)))
    env["metrics"]["claims"] = {
        k: sum(1 for c in claims if c["kind"] == k)
        for k in ("n", "p", "mean", "sd", "t")}

    if rows is None:
        mark_unchecked(env, "stat_inconsistency_vs_tables",
                       "未提供 --tables，正文/表格数值比对无法执行")
    else:
        _guard(env, "stat_inconsistency_vs_tables",
               lambda: _sc_table_consistency(env, claims, rows))
    _guard(env, "n_consistency", lambda: _sc_n_consistency(env, claims))
    _guard(env, "significance_check",
           lambda: _sc_significance(env, tagged, claims, alpha))
    _guard(env, "df_check", lambda: _sc_df(env, claims))
    _guard(env, "effect_size_reporting",
           lambda: _sc_effect_size(env, text, claims))

    env["next_actions"] = [
        "STAT_INCONSISTENT/N_INCONSISTENT：回查原始数据表与统计软件输出，"
        "逐处更正正文或表格，更正后重跑本命令复核",
        "SIGNIFICANCE_MISMATCH：核对统计输出 p 值与正文表述，统一以 alpha=%g 口径"
        % alpha,
        "DF_MISMATCH/EFFECT_SIZE_MISSING：要求作者补报自由度、效应量与 95% CI，"
        "并按报告规范（如 CONSORT/STROBE）逐条勾销",
    ]
    env["summary"] = "statcheck: %d violation(s), %d unchecked" % (
        len(env["violations"]), len(env["unchecked"]))
    _write_report(env, ns, _report_payload("statcheck", env, {
        "manuscript": env["metrics"]["manuscript"],
        "tables": env["metrics"]["tables"], "alpha": alpha}))


# ================================================================ power

_RX_ESTIM = re.compile(
    r"样本量\s*(估算|计算|估计)|估算.{0,8}样本量|所需样本量|检验效能|把握度|"
    r"power\s*(analysis|calculation)|sample\s*size\s*(estimation|calculation)",
    re.I)
_RX_BASIS = re.compile(
    r"文献|预实验|预试验|前期|既往|pilot|previous|prior|preliminary|"
    r"based\s+on|参考|报道", re.I)
_RX_ALPHA_DECL = re.compile(r"α|alpha|检验水准|显著性水准", re.I)
_RX_POWER_DECL = re.compile(r"把握度|检验效能|power", re.I)
_RX_EST_N = re.compile(
    r"(?:估算|估计|计划|所需|estimated|planned|required)\D{0,14}?(\d{1,6})", re.I)
_RX_ENR_N = re.compile(
    r"(?:实际入组|入组|纳入|enrolled|recruited|included)\D{0,14}?(\d{1,6})", re.I)
_RX_EXPLAIN = re.compile(
    r"由于|原因|解释|补偿|考虑|because|to\s+account|inflat|扩大|留出|expected\s+attrition",
    re.I)
_RX_FOLLOWUP = re.compile(r"随访|follow[- ]?up|队列|cohort|纵向|longitudinal", re.I)
_RX_ATTRITION = re.compile(
    r"失访|脱落|剔除|dropout|attrition|lost\s+to\s+follow|删失|censor|排除标准",
    re.I)


def _pw_two_sample_t_n(effect, alpha, power):
    """两独立组 t 检验正态近似：每组 n = 2(z_{1-α/2}+z_{power})²/d²。

    复用 dec-review-q2 review_tool._pow_row 的 two_mean 公式（sd=1 的 Cohen's d
    口径）；z 由 stat.t_ppf(df=1e6) 实算。返回 (每组n, 总n, za, zb)。
    """
    za = _z(1.0 - alpha / 2.0)
    zb = _z(power)
    per_group = 2.0 * (za + zb) ** 2 / effect ** 2
    return math.ceil(per_group), math.ceil(per_group) * 2, za, zb


def cmd_power(env, ns):
    """R2 样本量与检验效能审查。"""
    text = _read_text(getattr(ns, "manuscript", None), "manuscript")
    lines = text.splitlines()
    spec = None
    spath = getattr(ns, "spec", None)
    if spath:
        spec = read_json(spath, required=True)
        if not isinstance(spec, dict):
            fail_command("SPEC_INVALID", "power spec 顶层必须是对象",
                         {"path": spath})
    env["metrics"]["manuscript"] = os.path.abspath(ns.manuscript)
    env["metrics"]["spec"] = os.path.abspath(spath) if spath else None

    estim_ln, estim_text = _find_line(lines, _RX_ESTIM)
    env["metrics"]["estimation_reported"] = bool(estim_ln)

    # ① 样本量估算依据（效应量来源：文献/预实验）
    def _basis():
        if not estim_ln:
            add_violation(env, "POWER_BASIS_MISSING", target="sample size estimation",
                          expected="报告样本量估算及效应量来源（文献/预实验）",
                          actual="未检索到样本量估算声明", locator="1")
            return
        if not _RX_BASIS.search(text):
            add_violation(env, "POWER_BASIS_MISSING", target="effect size basis",
                          expected="效应量来源（文献/预实验）",
                          actual="有估算声明但无效应量来源依据",
                          locator=str(estim_ln))
    _guard(env, "power_basis", _basis)

    # ② α 与把握度设定报告
    def _params():
        if not estim_ln:
            mark_unchecked(env, "power_params", "无估算声明，α/把握度核对不适用")
            return
        missing = []
        if not _RX_ALPHA_DECL.search(text):
            missing.append("alpha")
        if not _RX_POWER_DECL.search(text):
            missing.append("power")
        if missing:
            add_violation(env, "POWER_PARAMS_MISSING", target="power parameters",
                          expected="报告 α 与把握度设定",
                          actual="缺: %s" % ",".join(missing),
                          locator=str(estim_ln), missing=missing)
    _guard(env, "power_params", _params)

    # ③ 实际入组量 vs 估算量一致性（>20% 未解释 → 违例）
    def _deviation():
        est_m = _RX_EST_N.search(text)
        enr_ms = _RX_ENR_N.findall(text)
        if not est_m or not enr_ms:
            if not estim_ln:
                return  # ① 已记违例，此处不重复
            mark_unchecked(env, "n_deviation",
                           "未能同时提取估算样本量与实际入组量")
            return
        est = int(est_m.group(1))
        enr = max(int(v) for v in enr_ms)
        env["metrics"]["n_estimated"] = est
        env["metrics"]["n_enrolled"] = enr
        if est <= 0:
            mark_unchecked(env, "n_deviation", "估算样本量解析为 0，无法比对")
            return
        dev = abs(enr - est) / float(est)
        env["metrics"]["n_deviation"] = round(dev, 4)
        if dev > N_DEVIATION_TOL and not _RX_EXPLAIN.search(text):
            add_violation(env, "N_DEVIATION_UNEXPLAINED",
                          target="enrolled vs estimated n",
                          expected="偏差 >20% 时须解释原因",
                          actual="估算 n=%d, 实际入组 n=%d, 偏差 %.1f%% 未解释"
                                 % (est, enr, dev * 100),
                          locator=str(estim_ln or 1),
                          n_estimated=est, n_enrolled=enr, deviation=round(dev, 4))
    _guard(env, "n_deviation", _deviation)

    # ④ 失访/剔除处理说明
    def _attrition():
        fu_ln, _ = _find_line(lines, _RX_FOLLOWUP)
        if not fu_ln:
            env["metrics"]["followup_design"] = False
            return
        env["metrics"]["followup_design"] = True
        if not _RX_ATTRITION.search(text):
            add_violation(env, "ATTRITION_UNADDRESSED",
                          target="attrition handling",
                          expected="随访/队列设计须说明失访/剔除处理",
                          actual="未检索到失访/脱落/剔除/删失处理说明",
                          locator=str(fu_ln))
    _guard(env, "attrition", _attrition)

    # ⑤ spec 提供时：按设计真算所需 n 并与报告值比对
    if spec is not None:
        def _recompute():
            design = str(spec.get("design", "two_sample_t"))
            if design not in ("two_sample_t", "two_mean"):
                mark_unchecked(env, "n_recompute",
                               "design=%r 仅支持 two_sample_t 正态近似；其他设计"
                               "（分层/非劣效/聚类）转人工复核" % design)
                return
            try:
                effect = float(spec.get("expected_effect"))
                alpha = float(spec.get("alpha", 0.05))
                power = float(spec.get("power", 0.8))
            except (TypeError, ValueError):
                fail_command("SPEC_INVALID",
                             "spec.expected_effect/alpha/power 必须为数值")
            if not (effect > 0 and 0 < alpha < 1 and 0 < power < 1):
                fail_command("SPEC_INVALID",
                             "spec 需 effect>0, 0<alpha<1, 0<power<1")
            per_group, total, za, zb = _pw_two_sample_t_n(effect, alpha, power)
            env["metrics"]["power_calc"] = {
                "design": design, "expected_effect": effect, "alpha": alpha,
                "power": power, "z_alpha_2": round(za, 4), "z_power": round(zb, 4),
                "required_n_per_group": per_group, "required_n_total": total,
                "approximation": "normal (z via t_ppf df=1e6), no continuity correction"}
            reported = spec.get("n_reported")
            if reported is None:
                ns_in_text = [int(m.group(1)) for m in _RX_N.finditer(text)]
                reported = max(ns_in_text) if ns_in_text else None
            if reported is None:
                mark_unchecked(env, "n_recompute",
                               "spec 无 n_reported 且稿件无 n 声明，无法比对")
                return
            reported = int(reported)
            env["metrics"]["power_calc"]["n_reported"] = reported
            if reported < total:
                ln, _ = _find_line(lines, _RX_N)
                add_violation(env, "N_INSUFFICIENT", target="reported sample size",
                              expected="按 d=%g, α=%g, power=%g 需总 n>=%d"
                                       % (effect, alpha, power, total),
                              actual="报告 n=%d" % reported,
                              locator=str(ln or estim_ln or 1),
                              required_n_total=total, n_reported=reported)
        _guard(env, "n_recompute", _recompute)
    else:
        mark_unchecked(env, "n_recompute",
                       "未提供 --spec，所需样本量复算跳过（①-④ 已执行）")

    env["next_actions"] = [
        "POWER_BASIS/PARAMS 违例：要求作者补充样本量估算的效应量来源（文献或预实验）"
        "与 α/把握度设定，并注明软件或公式",
        "N_DEVIATION_UNEXPLAINED：要求作者解释实际入组与估算量的偏差（如补偿失访），"
        "或修正估算",
        "N_INSUFFICIENT：按给定 spec 复算结果显示样本量不足，建议作者扩大样本或"
        "下调效应量预期并说明依据；非 two_sample_t 设计转统计学家人工复核",
    ]
    env["summary"] = "power: %d violation(s), %d unchecked" % (
        len(env["violations"]), len(env["unchecked"]))
    _write_report(env, ns, _report_payload("power", env, {
        "manuscript": env["metrics"]["manuscript"],
        "spec": env["metrics"]["spec"]}))
