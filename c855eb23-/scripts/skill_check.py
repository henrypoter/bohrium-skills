#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""skill_check.py — 机检命令集（纯标准库，退出码 0=通过 / 1=命中问题）。

子命令：
  intake  <数据.csv> <要求.json>
      正向闸：表头角色映射与容量模式可否解析；不可解析即退出 1。
  verify  <数据.csv> <要求.json> <输出目录>
      判对总闸：从 CSV 独立重算全部指标，逐字段核对 result.json 的 metrics，
      并核对 figure.svg 的数据点锚点、轴单位标签与保持率标注。
  schema  <result.json>
      结构闸：平台统一约定字段 + metrics 机检块完整性。
  gain    <数据.csv> <要求.json> <baseline_result.json> <skill_result.json>
      使用增益：同一真值下给两份 result.json 按四判据打分，输出 gain 对照。
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import battery_lib as lib  # noqa: E402

REQUIRED_TOP = ["case_id", "status", "data", "steps", "results", "quality",
                "artifacts", "checks", "unchecked", "sources", "metrics"]
REQUIRED_METRICS = ["cycles", "missing_cycles", "null_ce_cycles", "units",
                    "config_echo", "mapping", "mode"]
REQUIRED_CYCLE = ["cycle", "recorded_cycle", "charge_capacity_mah",
                  "discharge_capacity_mah", "charge_specific_mah_g",
                  "discharge_specific_mah_g", "coulombic_efficiency_pct",
                  "retention_pct"]


def emit(obj, code):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=1) + "\n")
    return code


def cmd_intake(csv_path, cfg_path):
    try:
        cfg = lib.load_config(cfg_path)
        headers, records = lib.read_table(csv_path)
        mapping, unmatched = lib.resolve_roles(headers)
        mode, unit = lib.determine_mode(mapping, cfg)
        return emit({"ok": True, "mode": mode, "capacity_unit": unit,
                     "mapping": {k: v["header"] for k, v in mapping.items()},
                     "unmatched_headers": unmatched, "rows": len(records)}, 0)
    except lib.SkillError as e:
        return emit({"ok": False, "error": str(e)}, 1)


def compare_metrics(result, report):
    """result.json 的 metrics 与独立重算 report 逐字段比对，返回 mismatch 列表。"""
    mm = []
    m = result.get("metrics")
    if not isinstance(m, dict):
        return ["metrics 缺失或不是对象"]
    got, exp = m.get("cycles", []), report["cycles"]
    if [c.get("cycle") for c in got] != [c["cycle"] for c in exp]:
        mm.append("metrics.cycles 循环序列不符：got %s expect %s"
                  % ([c.get("cycle") for c in got], [c["cycle"] for c in exp]))
        return mm
    for g, e in zip(got, exp):
        for k in REQUIRED_CYCLE:
            if g.get(k) != e[k]:
                mm.append("cycle %s 字段 %s：got %r expect %r"
                          % (e["cycle"], k, g.get(k), e[k]))
    if m.get("missing_cycles") != report["missing_cycles"]:
        mm.append("missing_cycles：got %s expect %s"
                  % (m.get("missing_cycles"), report["missing_cycles"]))
    if m.get("null_ce_cycles") != report["null_ce_cycles"]:
        mm.append("null_ce_cycles：got %s expect %s"
                  % (m.get("null_ce_cycles"), report["null_ce_cycles"]))
    if m.get("units") != report["units"]:
        mm.append("units：got %s expect %s" % (m.get("units"), report["units"]))
    return mm


def compare_figure(svg_text, facts):
    mm = []
    for label in (facts["title"], facts["x_label"], facts["y1_label"],
                  facts["y2_label"], facts["retention_text"]):
        if label not in svg_text:
            mm.append("figure.svg 缺少标注文本：%r" % label)
    pts = re.findall(r'<circle class="pt-cap" data-cycle="(\d+)" '
                     r'data-specific="([\d.]+)"', svg_text)
    got = {int(c): float(v) for c, v in pts}
    if got != {c: round(v, 4) for c, v in facts["points"].items()}:
        mm.append("figure.svg 容量数据点不符：got %s expect %s"
                  % (got, {c: round(v, 4) for c, v in facts["points"].items()}))
    ces = re.findall(r'<circle class="pt-ce" data-cycle="(\d+)" '
                     r'data-ce="([\d.]+)"', svg_text)
    got_ce = {int(c): float(v) for c, v in ces}
    if got_ce != {c: round(v, 2) for c, v in facts["ce_points"].items()}:
        mm.append("figure.svg 库仑效率数据点不符：got %s expect %s"
                  % (got_ce, {c: round(v, 2) for c, v in facts["ce_points"].items()}))
    missing_out = set(facts["missing_cycles"]) & set(got)
    if missing_out:
        mm.append("figure.svg 为缺失循环画了点（疑似补造）：%s" % sorted(missing_out))
    mret = re.search(r'class="annotation" data-kind="retention" data-cycle="(\d+)" '
                     r'data-value="([\d.na/]+)"', svg_text)
    if not mret:
        mm.append("figure.svg 缺少保持率标注锚点")
    else:
        exp_val = ("%.2f" % facts["retention_value"]) \
            if facts["retention_value"] is not None else "n/a"
        if int(mret.group(1)) != facts["retention_cycle"] or mret.group(2) != exp_val:
            mm.append("保持率标注锚点不符：got (%s,%s) expect (%s,%s)"
                      % (mret.group(1), mret.group(2),
                         facts["retention_cycle"], exp_val))
    return mm


def cmd_verify(csv_path, cfg_path, outdir):
    try:
        cfg = lib.load_config(cfg_path)
        report = lib.compute(csv_path, cfg)
        facts = lib.expected_svg_facts(report, cfg)
    except lib.SkillError as e:
        return emit({"ok": False, "mismatches": ["重算失败：%s" % e]}, 1)
    mm = []
    rpath = os.path.join(outdir, "result.json")
    if not os.path.isfile(rpath):
        mm.append("缺少 result.json：%s" % rpath)
    else:
        try:
            result = json.load(open(rpath, encoding="utf-8"))
            mm += compare_metrics(result, report)
        except Exception as e:
            mm.append("result.json 解析失败：%s" % e)
    fpath = os.path.join(outdir, "figure.svg")
    if not os.path.isfile(fpath):
        mm.append("缺少 figure.svg：%s" % fpath)
    else:
        mm += compare_figure(open(fpath, encoding="utf-8").read(), facts)
    return emit({"ok": not mm, "mismatches": mm,
                 "checked_cycles": len(report["cycles"]),
                 "missing_cycles": report["missing_cycles"]}, 0 if not mm else 1)


def cmd_schema(rpath):
    errors = []
    try:
        result = json.load(open(rpath, encoding="utf-8"))
    except Exception as e:
        return emit({"ok": False, "errors": ["result.json 解析失败：%s" % e]}, 1)
    for k in REQUIRED_TOP:
        if k not in result:
            errors.append("缺顶层字段：%s" % k)
    m = result.get("metrics")
    if isinstance(m, dict):
        for k in REQUIRED_METRICS:
            if k not in m:
                errors.append("metrics 缺字段：%s" % k)
        for i, c in enumerate(m.get("cycles", [])):
            for k in REQUIRED_CYCLE:
                if k not in c:
                    errors.append("metrics.cycles[%d] 缺字段：%s" % (i, k))
    elif "metrics" in result:
        errors.append("metrics 不是对象")
    return emit({"ok": not errors, "errors": errors}, 0 if not errors else 1)


def score_result(result, report):
    """四判据打分（0..1）：工步识别 / 单位换算 / 指标口径 / 缺失处理。"""
    exp = report["cycles"]
    got = {c.get("recorded_cycle"): c for c in
           (result.get("metrics") or {}).get("cycles", [])}
    n = len(exp)
    steps = units = metrics = 0.0
    for e in exp:
        g = got.get(e["recorded_cycle"], {})
        if g.get("charge_capacity_mah") == e["charge_capacity_mah"] and \
           g.get("discharge_capacity_mah") == e["discharge_capacity_mah"]:
            steps += 1
        if g.get("charge_specific_mah_g") == e["charge_specific_mah_g"] and \
           g.get("discharge_specific_mah_g") == e["discharge_specific_mah_g"]:
            units += 1
        if g.get("coulombic_efficiency_pct") == e["coulombic_efficiency_pct"] and \
           g.get("retention_pct") == e["retention_pct"] and \
           g.get("cycle") == e["cycle"]:
            metrics += 1
    got_missing = (result.get("metrics") or {}).get("missing_cycles")
    fabricated = set(got) - {c["recorded_cycle"] for c in exp}
    missing_score = (1.0 if got_missing == report["missing_cycles"] else 0.5) \
        * (0.0 if fabricated else 1.0)
    return {
        "steps_identified": round(steps / n, 4),
        "units_correct": round(units / n, 4),
        "metrics_per_config": round(metrics / n, 4),
        "missing_handling": round(missing_score, 4),
    }


def cmd_gain(csv_path, cfg_path, baseline_path, skill_path):
    try:
        cfg = lib.load_config(cfg_path)
        report = lib.compute(csv_path, cfg)
    except lib.SkillError as e:
        return emit({"ok": False, "error": "真值重算失败：%s" % e}, 1)
    try:
        baseline = json.load(open(baseline_path, encoding="utf-8"))
        skill = json.load(open(skill_path, encoding="utf-8"))
    except Exception as e:
        return emit({"ok": False, "error": "结果文件解析失败：%s" % e}, 1)
    b, s = score_result(baseline, report), score_result(skill, report)
    mean = lambda d: round(sum(d.values()) / len(d), 4)
    out = {
        "ok": True,
        "baseline": {"scores": b, "mean": mean(b)},
        "skill": {"scores": s, "mean": mean(s)},
        "gain": round(mean(s) - mean(b), 4),
        "criteria": list(b),
        "command": "python3 scripts/skill_check.py gain %s %s %s %s"
                   % (csv_path, cfg_path, baseline_path, skill_path),
    }
    return emit(out, 0 if out["gain"] > 0 else 1)


def main(argv):
    if len(argv) < 2:
        sys.stderr.write(__doc__)
        return 1
    cmd, args = argv[1], argv[2:]
    try:
        if cmd == "intake" and len(args) == 2:
            return cmd_intake(*args)
        if cmd == "verify" and len(args) == 3:
            return cmd_verify(*args)
        if cmd == "schema" and len(args) == 1:
            return cmd_schema(*args)
        if cmd == "gain" and len(args) == 4:
            return cmd_gain(*args)
    except lib.SkillError as e:
        return emit({"ok": False, "error": str(e)}, 1)
    sys.stderr.write(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
