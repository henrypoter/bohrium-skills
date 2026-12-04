#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""plot_cycles.py — 运行时脚本（题面约定调用方式，纯标准库）。

用法：python3 plot_cycles.py <数据.csv> <要求.json> <输出目录>

产出：
  <输出目录>/figure.svg   电池循环性能图（比容量-循环 + 库仑效率副轴，含机检锚点）
  <输出目录>/result.json  平台统一约定结果（含 metrics 全量机检数据与 gain 对照命令）

失败语义：任何输入/配置问题打印 JSON 错误到 stderr 并以退出码 1 结束，
绝不输出半成品图；缺失数据只标记不补造。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import battery_lib as lib  # noqa: E402


def main(argv):
    if len(argv) != 4:
        sys.stderr.write(json.dumps(
            {"ok": False, "error": "用法: plot_cycles.py <数据.csv> <要求.json> <输出目录>"},
            ensure_ascii=False) + "\n")
        return 1
    csv_path, cfg_path, outdir = argv[1], argv[2], argv[3]
    try:
        if not os.path.isfile(csv_path):
            raise lib.SkillError("数据文件不存在：%s" % csv_path)
        if not os.path.isfile(cfg_path):
            raise lib.SkillError("配置文件不存在：%s" % cfg_path)
        cfg = lib.load_config(cfg_path)
        report = lib.compute(csv_path, cfg)
        facts = lib.expected_svg_facts(report, cfg)
        os.makedirs(outdir, exist_ok=True)
        fig_path = os.path.join(outdir, "figure.svg")
        lib.render_svg(facts, fig_path)

        needed = cfg["capacity_type"]
        results = []
        for c in report["cycles"]:
            if c["recorded_cycle"] in cfg["target_cycles"] or c is report["cycles"][-1]:
                results.append({
                    "id": "R%d" % (len(results) + 1),
                    "label": "cycle %d %s specific capacity" % (c["cycle"], needed),
                    "value": c["%s_specific_mah_g" % needed],
                    "unit": "mAh/g",
                    "source": "%s:%s / active_material_mass" % (
                        os.path.basename(csv_path),
                        report["mapping"].get("capacity_%s" % needed,
                                              report["mapping"].get(
                                                  "capacity_single", {})).get("header", "?")),
                    "retention_pct": c["retention_pct"],
                    "coulombic_efficiency_pct": c["coulombic_efficiency_pct"],
                })
        result = {
            "case_id": cfg.get("case_id", "battery-cycles"),
            "status": "issues" if report["issues"] else "done",
            "data": {
                "files": [os.path.basename(csv_path)],
                "rows": report["rows"],
                "mode": report["mode"],
                "capacity_unit": report["capacity_unit"],
                "cycles_recorded": len(report["valid_cycles_recorded"]) +
                                   len(report["missing_cycles"]),
                "cycles_valid": len(report["cycles"]),
            },
            "steps": [
                {"id": "S1", "action": "表头归一与角色映射",
                 "rule": "大小写/全半角/空白归一后按别名表匹配角色，括号内解析单位",
                 "detail": {k: v["header"] for k, v in report["mapping"].items()},
                 "unmatched_headers": report["unmatched_headers"]},
                {"id": "S2", "action": "充放电工步识别与循环聚合",
                 "rule": "双列模式以容量列方向为准；单列模式按工步分类；"
                         "容量计数方式按 capacity_recording=%s" % cfg["capacity_recording"],
                 "valid_cycles": len(report["cycles"])},
                {"id": "S3", "action": "单位与比容量换算",
                 "rule": "Ah→mAh×1000；比容量 = mAh / mass_g；mass_g=%s（%s）"
                         % (report["units"]["mass_g"], cfg["mass_display"])},
                {"id": "S4", "action": "指标按 JSON 配置计算",
                 "rule": json.dumps(report["config_echo"], ensure_ascii=False)},
                {"id": "S5", "action": "缺失数据处理",
                 "rule": "缺失循环只列入 missing_cycles，不补造、不填 0、不连线跨缺",
                 "missing_cycles": report["missing_cycles"]},
                {"id": "S6", "action": "SVG 渲染与标注",
                 "rule": "标注文本由 expected_svg_facts 唯一生成，带 data-* 机检锚点"},
            ],
            "results": results,
            "quality": {
                "missing_cycles": report["missing_cycles"],
                "null_ce_cycles": report["null_ce_cycles"],
                "mass_g": report["units"]["mass_g"],
            },
            "metrics": report,
            "artifacts": [
                {"path": fig_path, "type": "figure",
                 "description": "循环性能图：%s 比容量 + 库仑效率" % needed},
                {"path": os.path.join(outdir, "result.json"), "type": "result",
                 "description": "平台统一约定结果（含 metrics 机检数据）"},
            ],
            "checks": [
                "机检：python3 scripts/skill_check.py verify %s %s %s"
                % (csv_path, cfg_path, outdir),
                "机检：python3 scripts/skill_check.py schema %s"
                % os.path.join(outdir, "result.json"),
            ],
            "unchecked": report["issues"],
            "sources": [os.path.basename(csv_path), os.path.basename(cfg_path)],
            "uncertainty": report["issues"],
            "change_log": [
                "识别模式 %s，容量单位 %s，有效循环 %d，缺失循环 %d"
                % (report["mode"], report["capacity_unit"],
                   len(report["cycles"]), len(report["missing_cycles"]))],
            "gain": {
                "definition": "同输入同权限『基础 Agent』（固定英文表头、默认首循环基准、"
                              "放电口径、质量按克直接除、缺失循环当 0）与本 Skill 输出，"
                              "按四判据（工步识别/单位换算/指标口径/缺失处理）评分之差",
                "compute_command": "python3 scripts/skill_check.py gain "
                                   "<数据.csv> <要求.json> baseline_result.json "
                                   "<输出目录>/result.json",
                "criteria": ["steps_identified", "units_correct",
                             "metrics_per_config", "missing_handling"],
            },
        }
        with open(os.path.join(outdir, "result.json"), "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=1)
        sys.stdout.write(json.dumps(
            {"ok": True, "figure": fig_path,
             "result": os.path.join(outdir, "result.json"),
             "status": result["status"],
             "valid_cycles": len(report["cycles"]),
             "missing_cycles": report["missing_cycles"]},
            ensure_ascii=False) + "\n")
        return 0
    except lib.SkillError as e:
        sys.stderr.write(json.dumps({"ok": False, "error": str(e)},
                                    ensure_ascii=False) + "\n")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
