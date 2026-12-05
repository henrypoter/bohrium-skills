# -*- coding: utf-8 -*-
"""deliver.py — 交付总闸命令：audit / gain / spec / selftest。

子命令（figkit.py 派发，签名固定 (env, ns)）：
  audit     cmd_audit     交付契约 + 产物 SHA-256 + 声称数字重算对账 + 状态诚实
  gain      cmd_gain      同输入同权限增益对照（不一致 -> GAIN_UNFAIR_COMPARISON 拒算）
  spec      cmd_spec      打印 style/graph/design/export/result 模板 JSON
  selftest  cmd_selftest  内核已知值守护（stat/vecdoc/img/exportkit 往返）

铁律落实：
  * 纯标准库 + 内核 import，无第三方无网络。
  * 产物坏却报 pass -> STATUS_DISHONEST 必拦；
    未实测声称外部验证（如"已在 Illustrator 验证"）-> CLAIM_WITHOUT_MEASUREMENT 必拦。
  * 绝不裸异常：所有 JSON/文件读取经 envelope.read_json / FigkitError。

复用来源（competition-p5 已验证实现，改写为 FigkitError 风格）：
  dec-graphics-q10 preflight_tool.py  audit 契约/哈希/对账与 gain 公平性框架
"""
import math
import os
import re
import tempfile

try:  # 包内相对导入（正常路径）
    from .envelope import (FigkitError, add_violation, bind_artifact,
                           fail_command, read_json, sha256_file)
    from . import img, vecdoc, exportkit
    from . import stat as statkit
except ImportError:  # 允许独立脚本方式调试
    from envelope import (FigkitError, add_violation, bind_artifact,
                          fail_command, read_json, sha256_file)
    import img
    import vecdoc
    import exportkit
    from lib import stat as statkit


def _arg(ns, *names):
    for n in names:
        v = getattr(ns, n, None)
        if v not in (None, ""):
            return v
    return None


def _pos(ns, idx):
    paths = getattr(ns, "paths", None) or []
    return paths[idx] if len(paths) > idx else None


# ---------------------------------------------------------------- 契约 ======
RESULT_REQUIRED = ["status", "artifacts", "run", "lineage"]
RUN_REQUIRED = ["skill_version", "tool_version", "python_version", "started_at"]
PASS_WORDS = {"pass", "passed", "success", "ok", "done"}


def _artifact_entries(artifacts):
    """归一化 artifacts 为 [(name, {path, sha256, ...})]。

    兼容 {"name": {"path","sha256"}} 与 [{"name","path","sha256"}] 与
    {"name": "path"} 三种登记形态。"""
    out = []
    if isinstance(artifacts, dict):
        for name, a in artifacts.items():
            if isinstance(a, str):
                a = {"path": a}
            if isinstance(a, dict):
                out.append((str(name), a))
    elif isinstance(artifacts, list):
        for i, a in enumerate(artifacts):
            if isinstance(a, str):
                out.append(("artifact[%d]" % i, {"path": a}))
            elif isinstance(a, dict):
                out.append((str(a.get("name", "artifact[%d]" % i)), a))
    return out


_CLAIM_KEY_RE = re.compile(r"verified|validated|compatib|certif|guarantee",
                           re.I)
_CLAIM_VAL_RE = re.compile(
    r"(?i)(illustrator|photoshop|acrobat|inkscape|publisher|出版社|排版软件)"
    r"[^。\n]{0,40}(验证|确认|兼容|通过|verif|valid|compat|certif)"
    r"|(已在|已于|经|通过)[^。\n]{0,20}(illustrator|photoshop|acrobat|"
    r"inkscape|publisher|出版社|排版软件)[^。\n]{0,12}(验证|确认|兼容|测试)"
    r"|(verif\w*|valid\w*|compat\w*|certif\w*)[^。\n]{0,40}"
    r"(illustrator|photoshop|acrobat|inkscape|publisher)")
_NEGATION_RE = re.compile(r"(?i)未[^。\n]{0,12}(验证|实测|核实|确认)|尚未|未经|"
                          r"not\s+verified|unverified|could\s+not\s+verify|"
                          r"no\s+external\s+validation")
_SKIP_CLAIM_KEYS = {"measured_by", "evidence", "limits", "unchecked",
                    "next_actions", "fatal_errors", "command"}


def _claim_scan(obj, path, hits):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in _SKIP_CLAIM_KEYS:
                continue
            _claim_scan(v, "%s.%s" % (path, k), hits)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _claim_scan(v, "%s[%d]" % (path, i), hits)
    elif isinstance(obj, str):
        if _CLAIM_KEY_RE.search(str(path)) and obj.strip():
            hits.append((path, "claim 字段 %r: %r" % (path, obj[:120])))
        elif _CLAIM_VAL_RE.search(obj) and not _NEGATION_RE.search(obj):
            hits.append((path, "未实测的外部验证声称: %r" % obj[:120]))


# ---------------------------------------------------------------- cmd_audit
def cmd_audit(env, ns):
    """交付总闸：契约字段 / 产物真实存在且 SHA-256 匹配 / 数字重算对账 /
    状态诚实 / 未实测声称拦截。"""
    res_path = _arg(ns, "result") or _pos(ns, 0)
    if not res_path:
        fail_command("USAGE_ERROR", "audit 需要 --result result.json")
    res = read_json(res_path)
    if not isinstance(res, dict):
        fail_command("RESULT_INVALID", "%s 不是 JSON object" % res_path)
    base = os.path.dirname(os.path.abspath(res_path))
    case = None
    case_path = _arg(ns, "case")
    if case_path:
        case = read_json(case_path)
        if not isinstance(case, dict):
            fail_command("CASE_INVALID", "%s 不是 JSON object" % case_path)

    # ① 契约字段齐全（case.contract 可覆写默认契约）
    contract = (case or {}).get("contract", {})
    req_fields = contract.get("result_required", RESULT_REQUIRED)
    run_fields = contract.get("run_required", RUN_REQUIRED)
    for f in req_fields:
        if f not in res:
            add_violation(env, "CONTRACT_FIELD_MISSING", target=res_path,
                          expected="字段 %s 存在" % f, actual="missing",
                          locator=f)
    for f in run_fields:
        if f not in (res.get("run") or {}):
            add_violation(env, "VERSION_FIELD_MISSING", target=res_path,
                          expected="run.%s 存在" % f, actual="missing",
                          locator="run." + f)

    # ② 产物真实存在且 SHA-256 匹配
    entries = _artifact_entries(res.get("artifacts"))
    if not entries:
        add_violation(env, "CONTRACT_FIELD_MISSING", target=res_path,
                      expected="artifacts 至少登记 1 个产物", actual="empty",
                      locator="artifacts")
    art_ok = True
    resolved = {}
    for name, a in entries:
        p = a.get("path")
        if not p:
            add_violation(env, "CONTRACT_FIELD_MISSING", target=res_path,
                          expected="artifacts.%s.path" % name,
                          actual="missing", locator="artifacts.%s.path" % name)
            art_ok = False
            continue
        p_abs = p if os.path.isabs(p) else os.path.join(base, p)
        resolved[name] = p_abs
        if not os.path.exists(p_abs):
            add_violation(env, "ARTIFACT_MISSING", target=p_abs,
                          expected="exists", actual="missing",
                          locator="artifacts.%s" % name)
            art_ok = False
            continue
        actual = sha256_file(p_abs)
        if a.get("sha256") is not None and a.get("sha256") != actual:
            add_violation(env, "ARTIFACT_HASH_MISMATCH", target=p_abs,
                          expected=a.get("sha256"), actual=actual,
                          locator="artifacts.%s.sha256" % name)
            art_ok = False
        env["sha256"][p_abs] = actual
        if p_abs not in env["artifacts"]:
            env["artifacts"].append(p_abs)

    # --bind artifact=path：登记的产物名必须绑到真实路径且哈希一致
    bound_names = set()
    for pair in (getattr(ns, "bind", None) or []):
        if "=" not in pair:
            add_violation(env, "BIND_INVALID", target=pair,
                          expected="artifact=path", actual=pair)
            continue
        name, p = pair.split("=", 1)
        name, p = name.strip(), p.strip()
        bound_names.add(name)
        p_abs = p if os.path.isabs(p) else os.path.join(base, p)
        if not os.path.exists(p_abs):
            add_violation(env, "ARTIFACT_MISSING", target=p_abs,
                          expected="exists", actual="missing",
                          locator="bind:%s" % name)
            art_ok = False
            continue
        actual = sha256_file(p_abs)
        claimed = None
        for en, ea in entries:
            if en == name:
                claimed = ea.get("sha256")
        if claimed is not None and claimed != actual:
            add_violation(env, "ARTIFACT_HASH_MISMATCH", target=p_abs,
                          expected=claimed, actual=actual,
                          locator="bind:%s" % name)
            art_ok = False
        env["sha256"][p_abs] = actual
    for name, _a in entries:
        if getattr(ns, "bind", None) and name not in bound_names:
            add_violation(env, "BIND_MISSING", target=res_path,
                          expected="--bind 覆盖全部产物", actual=name,
                          locator="artifacts.%s" % name)

    # 输入血缘哈希（存在即核对，不存在不苛求）
    for inp in (res.get("lineage") or {}).get("inputs", []) or []:
        if not isinstance(inp, dict):
            continue
        p = inp.get("path", "")
        p_abs = p if os.path.isabs(p) else os.path.join(base, p)
        if os.path.exists(p_abs) and inp.get("sha256") is not None:
            actual = sha256_file(p_abs)
            if inp["sha256"] != actual:
                add_violation(env, "INPUT_HASH_MISMATCH", target=p_abs,
                              expected=inp.get("sha256"), actual=actual,
                              locator="lineage.inputs")

    # ③ 声称数字与重算值对账：preflight_summary vs 真实 preflight.json
    summ = res.get("preflight_summary")
    pre_abs = resolved.get("preflight")
    honest = True
    if isinstance(summ, dict) and pre_abs and os.path.exists(pre_abs):
        pre = read_json(pre_abs)
        if isinstance(pre, dict):
            if summ.get("all_pass") is not None \
                    and summ.get("all_pass") != pre.get("all_pass"):
                add_violation(env, "RESULT_PREFLIGHT_MISMATCH", target=pre_abs,
                              expected=pre.get("all_pass"),
                              actual=summ.get("all_pass"),
                              locator="preflight_summary.all_pass")
                honest = False
            failed = sorted(c.get("metric") for c in pre.get("checks", [])
                            if c.get("applicable") and c.get("pass") is False)
            claimed_failed = summ.get("failed_metrics")
            if claimed_failed is not None \
                    and sorted(claimed_failed) != failed:
                add_violation(env, "RESULT_PREFLIGHT_MISMATCH", target=pre_abs,
                              expected=failed, actual=claimed_failed,
                              locator="preflight_summary.failed_metrics")
                honest = False
            # 若 preflight 登记了被检文件哈希，且 result 登记了该产物，交叉核对
            pre_file_sha = (pre.get("file") or {}).get("sha256")
            if pre_file_sha:
                for name, a in entries:
                    p = a.get("path")
                    if not p:
                        continue
                    p_abs2 = p if os.path.isabs(p) else os.path.join(base, p)
                    if name == "preflight" or not os.path.exists(p_abs2):
                        continue
                    if os.path.splitext(p_abs2)[1].lower() in \
                            (".tif", ".tiff", ".pdf", ".eps", ".png"):
                        if sha256_file(p_abs2) != pre_file_sha:
                            add_violation(env, "PREFLIGHT_FILE_MISMATCH",
                                          target=p_abs2,
                                          expected=pre_file_sha,
                                          actual=sha256_file(p_abs2),
                                          locator="artifacts.%s" % name)
                            honest = False
            if pre.get("all_pass") is False:
                honest = False
    elif isinstance(summ, dict) and summ and not pre_abs:
        env["unchecked"].append(
            {"item": "preflight_summary",
             "reason": "result 申报了 preflight 摘要但未登记 preflight 产物，"
                       "无法重算对账"})

    # ⑤ 未实测声称外部验证 -> CLAIM_WITHOUT_MEASUREMENT
    hits = []
    _claim_scan(res, "result", hits)
    for loc, detail in hits:
        add_violation(env, "CLAIM_WITHOUT_MEASUREMENT", target=res_path,
                      expected="声称外部验证必须附本环境实测证据",
                      actual=detail, locator=loc)

    # ④ 状态诚实：产物坏/preflight 未过/审计有违例却报 pass -> 拦截（只报一次）
    status = str(res.get("status", "")).lower()
    claims_pass = status in PASS_WORDS
    reasons = []
    if not art_ok:
        reasons.append("产物缺失或哈希不符")
    if not honest:
        reasons.append("preflight 未过或与申报不符")
    if hits:
        reasons.append("含未实测声称")
    if claims_pass and (reasons or env["violations"]):
        add_violation(env, "STATUS_DISHONEST", target=res_path,
                      expected="存在问题时 status 不得为 pass",
                      actual=res.get("status"), locator="status",
                      detail="；".join(reasons) or "审计发现违例")

    env["metrics"]["audit"] = {
        "result": os.path.abspath(res_path),
        "n_artifacts": len(entries),
        "artifacts_ok": art_ok,
        "preflight_reconciled": bool(isinstance(summ, dict) and pre_abs
                                     and os.path.exists(pre_abs or "")),
        "claim_hits": len(hits),
        "status_claimed": res.get("status"),
    }
    env["summary"] = ("audit %s: %d artifact(s), %d violation(s)"
                      % (os.path.basename(res_path), len(entries),
                         len(env["violations"])))
    if env["violations"]:
        env["next_actions"] += [
            "ARTIFACT_HASH_MISMATCH：重新计算真实文件 sha256 并更新登记；"
            "不得把旧哈希贴给新文件",
            "STATUS_DISHONEST：把 status 改为与实测一致（如 blocked/failed），"
            "并在 limits 写明未过项",
            "CLAIM_WITHOUT_MEASUREMENT：删除外部验证声称，或补充本环境可复跑的"
            " measured_by 命令与证据文件",
            "全部修复后重跑: python3 figkit.py audit --result %s" % res_path,
        ]


# ----------------------------------------------------------------- cmd_gain
def _fairness_sig(res):
    lineage = res.get("lineage") or {}
    run = res.get("run") or {}
    inputs = []
    for i in lineage.get("inputs", []) or []:
        if isinstance(i, dict):
            inputs.append((os.path.basename(str(i.get("path", ""))),
                           i.get("sha256")))
    return {
        "input_sha256": sorted(inputs),
        "case_id": lineage.get("case_id", res.get("case_id")),
        "permissions": run.get("permissions", res.get("permissions")),
        "model": run.get("model", res.get("model")),
        "budget": run.get("budget", res.get("budget")),
    }


def _flatten_numbers(obj, prefix=""):
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(_flatten_numbers(v, "%s.%s" % (prefix, k)
                                      if prefix else str(k)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.update(_flatten_numbers(v, "%s[%d]" % (prefix, i)))
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool) \
            and math.isfinite(obj):
        out[prefix] = float(obj)
    return out


def cmd_gain(env, ns):
    """同输入同权限增益对照：签名不一致 -> GAIN_UNFAIR_COMPARISON 拒算。"""
    base_path = _arg(ns, "baseline") or _pos(ns, 0)
    skill_path = _arg(ns, "skill") or _pos(ns, 1)
    if not base_path or not skill_path:
        fail_command("USAGE_ERROR",
                     "gain 需要 --baseline result.json --skill result.json")
    base = read_json(base_path)
    skill = read_json(skill_path)
    if not isinstance(base, dict) or not isinstance(skill, dict):
        fail_command("RESULT_INVALID", "baseline/skill 必须是 JSON object")

    sig_b, sig_s = _fairness_sig(base), _fairness_sig(skill)
    mismatches = []
    for key in ("input_sha256", "case_id", "permissions", "model", "budget"):
        if sig_b[key] != sig_s[key]:
            mismatches.append({"field": key, "baseline": sig_b[key],
                               "skill": sig_s[key]})
    if not sig_b["input_sha256"]:
        mismatches.append({"field": "input_sha256",
                           "baseline": None, "skill": None,
                           "detail": "双方都未登记输入血缘，无法证明同输入"})
    if mismatches:
        for m in mismatches:
            add_violation(env, "GAIN_UNFAIR_COMPARISON",
                          target=os.path.basename(base_path),
                          expected=m.get("baseline"), actual=m.get("skill"),
                          locator=m["field"],
                          detail="跨快照/异权限/异输入比较被禁止，拒绝计算增益")
        env["summary"] = ("unfair comparison refused: %s"
                          % ",".join(m["field"] for m in mismatches))
        env["next_actions"] += [
            "用同一 case_id、同一输入文件（SHA-256 集合一致）、同一 permissions/"
            "model/budget 重跑 baseline 与 skill 两侧",
            "确需跨配置对比时，在报告中拆成两个独立 case 分别陈述，"
            "不得合并为一个 delta",
        ]
        return

    num_b = _flatten_numbers(base.get("metrics") or {})
    num_s = _flatten_numbers(skill.get("metrics") or {})
    delta = {}
    for k in sorted(set(num_b) & set(num_s)):
        delta[k] = {"baseline": num_b[k], "skill": num_s[k],
                    "delta": num_s[k] - num_b[k]}
    def failed_count(r):
        fm = (r.get("preflight_summary") or {}).get("failed_metrics")
        return len(fm) if isinstance(fm, list) else None
    fb, fs = failed_count(base), failed_count(skill)
    preflight_delta = None
    if fb is not None and fs is not None:
        preflight_delta = {"baseline": fb, "skill": fs, "delta": fs - fb}
    measured_by = ("python3 figkit.py gain --baseline %s --skill %s"
                   % (base_path, skill_path))
    env["metrics"]["gain"] = {
        "fair": {"same_inputs": True, "case_id": sig_b["case_id"],
                 "permissions": sig_b["permissions"],
                 "model": sig_b["model"], "budget": sig_b["budget"],
                 "n_inputs": len(sig_b["input_sha256"])},
        "metric_deltas": delta,
        "preflight_failed_count": preflight_delta,
        "measured_by": measured_by,
    }
    env["summary"] = ("fair gain: %d shared metric(s), preflight failed delta=%s"
                      % (len(delta),
                         preflight_delta["delta"] if preflight_delta else "n/a"))


# ----------------------------------------------------------------- cmd_spec
_TEMPLATES = {
    "style": {
        "palette": {"colors": ["#1f77b4", "#d62728", "#2ca02c", "#9467bd"],
                    "background": "#ffffff", "text": "#000000"},
        "fonts": {"family": "sans-serif", "min_size_pt": 6.0,
                  "title_size_pt": 15, "label_size_pt": 12,
                  "tick_size_pt": 12},
        "lines": {"axis_width_pt": 1.5, "tick_width_pt": 1.0,
                  "data_width_pt": 2.0, "min_width_pt": 0.5},
        "bilingual": {"lang": "bilingual", "glossary": None},
    },
    "graph": {
        "canvas": {"width": 720, "height": 540,
                   "margin": {"left": 70, "right": 40, "top": 30,
                              "bottom": 70}},
        "layout": {"orientation": "auto", "node_margin_px": 8,
                   "edge_cross_nodes": "forbid"},
        "nodes": {"shape": "rect", "stroke": "#000000", "fill": "#ffffff"},
        "edges": {"stroke": "#000000", "width_pt": 1.0,
                  "arrow": "end"},
        "labels": {"font_size_pt": 12, "max_overlap": 0.0},
    },
    "design": {
        "svg_width": 720, "svg_height": 540, "title": "figure",
        "x_axis": {"type": "linear", "name": "x label", "min": 0, "max": 10},
        "y_axis": {"type": "linear", "name": "y label", "min": 0, "max": 100},
        "series": [{"name": "series-1", "color": "#1f77b4", "type": "line"}],
        "_csv": "data.csv 表头必须逐字为 series,x,y；type: line|bar；"
                "axis type: linear|log|ratio（log 轴 min>0）",
    },
    "export": {
        "file_name": "figure.tif",
        "format": "tiff",
        "width_mm": 85.0, "height_mm": 60.0,
        "dpi": 600,
        "color_mode": "RGB",
        "compression": "deflate",
        "font_family": None,
        "embed_fonts": True,
        "min_line_width_pt": 0.5,
        "keep_vector": True,
        "transparency": "flatten",
        "expected_text_count": None,
        "max_file_size_kb": None,
        "tolerance": {"size_mm": 0.6, "dpi_ratio": 0.01,
                      "line_width_pt": 0.05, "border_ratio": 0.002},
        "_note": "format: tiff|pdf|eps；color_mode: RGB|CMYK|GRAY；"
                 "compression: none|packbits|deflate（lzw 超出内置编码器）；"
                 "transparency: flatten|preserve（EPS 只能 flatten）",
    },
    "result": {
        "status": "pass | blocked | failed",
        "artifacts": {
            "file": {"path": "figure.tif", "sha256": "<64 hex>"},
            "preflight": {"path": "figure.tif.preflight.json",
                          "sha256": "<64 hex>"}},
        "preflight_summary": {"all_pass": True, "failed_metrics": []},
        "metrics": {},
        "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                "python_version": "3.x", "started_at": "ISO-8601",
                "model": "<model id>", "permissions": "<perm set>",
                "budget": "<budget>"},
        "lineage": {"case_id": "<case id>",
                    "inputs": [{"path": "input.png", "sha256": "<64 hex>"}]},
        "gain": {"preflight_failed_delta_vs_baseline": 0,
                 "measured_by": "python3 figkit.py gain --baseline B --skill S"},
        "limits": [],
    },
}


def cmd_spec(env, ns):
    """打印 style/graph/design/export/result 模板 JSON（信封 metrics 或 --out）。"""
    name = (_arg(ns, "name") or _pos(ns, 0) or "").lower()
    if name not in _TEMPLATES:
        fail_command("USAGE_ERROR",
                     "spec --name 必须是 %s 之一，实测 %r"
                     % ("/".join(sorted(_TEMPLATES)), name))
    tpl = _TEMPLATES[name]
    env["metrics"]["template"] = {"name": name, "json": tpl}
    out = _arg(ns, "out")
    if out:
        import json
        try:
            with open(out, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(tpl, ensure_ascii=False, indent=2) + "\n")
        except OSError as exc:
            fail_command("FILE_UNWRITABLE", "模板写出失败 %s: %s" % (out, exc))
        bind_artifact(env, out)
    env["summary"] = "template %s ready" % name


# -------------------------------------------------------------- cmd_selftest
def cmd_selftest(env, ns):
    """内核已知值守护：任一不符 -> SELFTEST_FAILED。"""
    total = {"pass": 0, "fail": 0}
    sections = {}

    def record(section, checks):
        sections[section] = {"n": len(checks),
                             "failed": [c["name"] for c in checks
                                        if not c["pass"]]}
        total["pass"] += sum(1 for c in checks if c["pass"])
        total["fail"] += sum(1 for c in checks if not c["pass"])
        for c in checks:
            if not c["pass"]:
                add_violation(env, "SELFTEST_FAILED", target=section,
                              expected="known value", actual=c["name"],
                              locator=c["name"])

    # ① stat 内核（t 分布分位/F 分布/kappa/单位换算/scalebar/轴标定/...）
    try:
        r = statkit.selftest()
        record("stat", r["checks"])
    except FigkitError as exc:
        failed = exc.detail.get("failed") or [{"name": exc.message,
                                               "pass": False}]
        record("stat", [{"name": f["name"], "pass": False} for f in failed])

    # ② img：PNG/TIFF 编码-解码往返 + pHYs/分辨率标签 + 像素比对 + 边缘带
    checks = []

    def chk(name, ok):
        checks.append({"name": name, "pass": bool(ok)})
    try:
        with tempfile.TemporaryDirectory(prefix="figkit_st_") as td:
            im = img.Image(37, 23, "RGB")
            for y in range(23):
                for x in range(37):
                    i = (y * 37 + x) * 3
                    im.data[i] = (x * 7) % 256
                    im.data[i + 1] = (y * 11) % 256
                    im.data[i + 2] = (x + y) % 256
            png = os.path.join(td, "rt.png")
            img.encode_png(im, path=png, dpi=300)
            back = img.decode_png(png)
            chk("PNG 往返像素一致",
                img.compare_pixels(im, back)["diff_count"] == 0)
            info = img.read_png_info(png)
            chk("PNG pHYs dpi≈300", info["dpi_x"] is not None
                and abs(info["dpi_x"] - 300) < 0.5)
            tif = os.path.join(td, "rt.tif")
            img.encode_tiff(im, tif, dpi=(600, 600), compression="deflate")
            tags = img.read_tiff_tags(tif)
            chk("TIFF 标签往返 37x23@600",
                tags["width"] == 37 and tags["height"] == 23
                and abs((tags["xres"] or 0) - 600) < 0.5)
            chk("TIFF 解码像素一致",
                img.compare_pixels(im, img.decode_tiff(tif))["diff_count"] == 0)
            white = os.path.join(td, "white.png")
            img.encode_png(img.Image(20, 20, "RGB",
                                     bytearray(b"\xff" * 20 * 20 * 3)),
                           path=white)
            chk("png_edge_clipping 白边为背景不误判裁切",
                img.png_edge_clipping(white)["black_border_sides"] == [])
            chk("png_edge_clipping 白边如实报告（供证据展示）",
                len(img.png_edge_clipping(white)["white_border_sides"]) == 4)
            blackf = os.path.join(td, "blackframe.png")
            bf = bytearray(b"\xff" * 24 * 24 * 3)
            # 顶边 bands(8) 行纯黑条带：黑占比 100% >= 0.98，应判为裁切框
            for y in range(8):
                for x in range(24):
                    for ch in range(3):
                        bf[(y * 24 + x) * 3 + ch] = 0
            img.encode_png(img.Image(24, 24, "RGB", bf), path=blackf)
            chk("png_edge_clipping 黑裁切框必检出",
                img.png_edge_clipping(blackf)["black_border_sides"] == ["top"])
    except FigkitError as exc:
        chk("img 往返异常: %s" % exc.code, False)
    except Exception as exc:  # 自检也不许裸异常
        chk("img 往返内部异常: %s" % type(exc).__name__, False)
    record("img", checks)

    # ③ vecdoc：SVG 生成->解析->可编辑性->光栅化 往返
    checks = []
    try:
        with tempfile.TemporaryDirectory(prefix="figkit_st_") as td:
            svg = os.path.join(td, "rt.svg")
            with open(svg, "w", encoding="utf-8") as fh:
                fh.write(vecdoc.build_svg(
                    120, 90,
                    [{"tag": "polyline",
                      "points": [(10, 80), (60, 30), (110, 60)],
                      "fill": "none", "stroke": "#1f77b4", "stroke_width": 2,
                      "data": {"role": "data", "series": "s1"}}],
                    [{"content": "HELLO 123", "x": 60, "y": 20,
                      "font_size": 10, "anchor": "middle",
                      "data": {"role": "title"}}],
                    meta={"background": "#ffffff"}))
            parsed = vecdoc.parse_svg(svg)
            chk("build_svg->parse_svg 文本往返",
                any(t["content"] == "HELLO 123" for t in parsed["texts"]))
            chk("build_svg->parse_svg 锚点往返",
                "s1" in parsed["anchors"])
            ed = vecdoc.svg_is_vector_editable(svg)
            chk("svg_is_vector_editable 合规零误杀",
                ed["text_as_text"] and not ed["has_embedded_raster"]
                and ed["data_elements"] >= 2)
            png = os.path.join(td, "rt.png")
            res = vecdoc.render_svg_to_png(svg, png, scale=1.0, dpi=96)
            chk("render 尺寸==SVG 用户单位",
                res["width"] == 120 and res["height"] == 90)
            img.decode_png(png)
            chk("render 产物可解码", True)
            # 未知 path 命令 -> SVG_FEATURE_UNSUPPORTED，不崩
            bad = os.path.join(td, "bad.svg")
            with open(bad, "w", encoding="utf-8") as fh:
                fh.write('<svg xmlns="http://www.w3.org/2000/svg" width="10" '
                         'height="10"><path d="M0 0 C 1 1 2 2 3 3"/></svg>')
            try:
                vecdoc.render_svg_to_png(bad, png)
                chk("曲线 path -> SVG_FEATURE_UNSUPPORTED", False)
            except FigkitError as exc:
                chk("曲线 path -> SVG_FEATURE_UNSUPPORTED",
                    exc.code == "SVG_FEATURE_UNSUPPORTED")
    except FigkitError as exc:
        chk("vecdoc 往返异常: %s" % exc.code, False)
    except Exception as exc:
        chk("vecdoc 往返内部异常: %s" % type(exc).__name__, False)
    record("vecdoc", checks)

    # ④ exportkit：自产 PDF/EPS 过自家预检；畸形输入收敛为 FigkitError
    try:
        with tempfile.TemporaryDirectory(prefix="figkit_st_") as td:
            checks, _failed = exportkit._selftest_roundtrip(td)
        record("exportkit", checks)
    except FigkitError as exc:
        record("exportkit", [{"name": "exportkit 自检异常: %s" % exc.code,
                              "pass": False}])
    except Exception as exc:
        record("exportkit", [{"name": "exportkit 自检内部异常: %s"
                              % type(exc).__name__, "pass": False}])

    env["metrics"]["selftest"] = {"sections": sections, "total": total}
    env["summary"] = ("selftest %d/%d passed"
                      % (total["pass"], total["pass"] + total["fail"]))
    if total["fail"]:
        env["next_actions"].append(
            "内核自检不过说明运行环境被污染（文件被改/编码错误）："
            "重新检出 dsh-sci-figure 仓库，勿在自检失败状态下继续交付")
