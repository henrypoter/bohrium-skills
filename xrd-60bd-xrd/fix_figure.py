#!/usr/bin/env python3
"""fix_figure.py <图稿包目录> <输出目录>

XRD 双面板图稿自查与修复入口（平台约定调用方式）。纯标准库。

流程：加载图稿包 -> 对照 data.json 逐项判定 -> 只修复判定错误的元素
（曲线与无误元素保持原样）-> 写出 figure.svg -> 调用图稿包内
tools/svg2png.py 重新导出 figure.png -> svgmini 逐像素一致性机检 ->
写出 issues.json 与 result.json。

退出码：0=完成（可能含已修复问题）；2=输入不可恢复（缺文件/解析失败），
此时仍尽力在输出目录写出 status=failed 的 result.json，不伪造产物。
"""
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "scripts"))
import svgmini  # noqa: E402
import xrd_pack as xp  # noqa: E402

RENDER_SCALE = 2


def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_result(out_dir, result):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)


def _base_result(pkg_dir, status):
    return {"case_id": os.path.basename(os.path.abspath(pkg_dir)),
            "status": status,
            "run": {"skill": "xrd-figure-fix", "skill_version": xp.SKILL_VERSION,
                    "python_version": platform.python_version(),
                    "started_at": _utc_now(), "renderer": "svgmini scale=%d" % RENDER_SCALE},
            "gain": {"baseline_issues_found": None, "skill_issues_found": None,
                     "baseline_issues_fixed": None, "skill_issues_fixed": None,
                     "baseline_false_positives": None,
                     "note": "基线字段须由同输入同权限的基础 Agent 对照实测填入，未实测保持 null",
                     "measured_by": "python3 scripts/xrd_audit.py gain baseline_result.json result.json"},
            "unchecked": [], "uncertainty": [], "change_log": []}


def export_png(pkg, out_svg, out_png, change_log):
    """优先调用图稿包自带 tools/svg2png.py；缺失时回退 svgmini 并记录。"""
    env = dict(os.environ)
    env["XRD_SVGMINI"] = os.path.join(HERE, "scripts", "svgmini.py")
    if pkg["tool_path"]:
        proc = subprocess.run([sys.executable, pkg["tool_path"], out_svg, out_png,
                               "--scale", str(RENDER_SCALE)],
                              capture_output=True, text=True, env=env)
        if proc.returncode == 0 and os.path.isfile(out_png):
            change_log.append("figure.png 由图稿包 tools/svg2png.py 重新导出")
            return "tools/svg2png.py"
        change_log.append("tools/svg2png.py 调用失败(stderr=%s)，回退 svgmini"
                          % proc.stderr.strip()[:200])
    canvas, _w, _h = svgmini.render_svg(out_svg, scale=RENDER_SCALE)
    svgmini.png_write(canvas, out_png)
    change_log.append("图稿包缺少可用 tools/svg2png.py，figure.png 由 Skill 内 svgmini 导出")
    return "svgmini(fallback)"


def main(argv):
    if len(argv) != 2:
        sys.stderr.write("用法: fix_figure.py <图稿包目录> <输出目录>\n")
        return 2
    pkg_dir, out_dir = os.path.abspath(argv[0]), os.path.abspath(argv[1])
    os.makedirs(out_dir, exist_ok=True)

    try:
        pkg = xp.load_pack(pkg_dir)
    except xp.PackError as exc:
        result = _base_result(pkg_dir, "failed")
        result["unchecked"].append({"reason": str(exc)})
        _write_result(out_dir, result)
        sys.stderr.write("PACK_ERROR: %s\n" % exc)
        return 2

    result = _base_result(pkg_dir, "ok")
    data, root = pkg["data"], pkg["tree"].getroot()
    before = xp.snapshot_states(root)

    issues, unchecked = xp.run_checks(data, root)
    result["unchecked"].extend(unchecked)

    out_svg = os.path.join(out_dir, "figure.svg")
    if issues:
        xp.apply_fixes(root, issues)
        with open(out_svg, "w", encoding="utf-8") as fh:
            fh.write(xp.serialize_svg(pkg["tree"]))
        result["change_log"].append("修复 %d 处判定错误；无误图稿时执行逐字节复制"
                                    % len(issues))
    else:
        shutil.copyfile(pkg["svg_path"], out_svg)  # 零问题：逐字节保留原稿
        result["change_log"].append("未发现问题，figure.svg 逐字节保留原稿")

    # 曲线完整性（修改前后元素级快照必须一致）
    after_tree = xp.ET.parse(out_svg)
    after = xp.snapshot_states(after_tree.getroot())
    curve_bad = xp.curve_violations(before, after)
    if curve_bad:
        result["status"] = "failed"
        result["unchecked"].extend(curve_bad)
        _write_result(out_dir, result)
        sys.stderr.write("CURVE_VIOLATION: %s\n" % curve_bad)
        return 2

    out_png = os.path.join(out_dir, "figure.png")
    renderer = export_png(pkg, out_svg, out_png, result["change_log"])

    # 矢量图与位图一致性机检
    consistency = svgmini.compare_svg_png(out_svg, out_png, scale=RENDER_SCALE)
    if not consistency["ok"]:
        result["status"] = "issues"
        result["unchecked"].append({"element": "figure.png",
                                    "reason": "svg/png 不一致: %s" % consistency,
                                    "action": "reported"})

    extras = {"curves_preserved": not curve_bad,
              "svg_png_consistent": bool(consistency["ok"]),
              "renderer": renderer}
    xp.write_issues_json(os.path.join(out_dir, "issues.json"), pkg_dir,
                         issues, unchecked, extras)

    if unchecked and result["status"] == "ok":
        result["status"] = "issues"
    result["summary"] = {"issues_found": len(issues),
                         "issues_fixed": sum(1 for i in issues if i.get("action") == "fixed"),
                         "curves_preserved": not curve_bad,
                         "svg_png_consistent": bool(consistency["ok"])}
    result["gain"]["skill_issues_found"] = len(issues)
    result["gain"]["skill_issues_fixed"] = result["summary"]["issues_fixed"]
    result["issues_file"] = "issues.json"
    result["inputs"] = [{"path": pkg["svg_path"], "sha256": xp.sha256_file(pkg["svg_path"])},
                        {"path": pkg["data_path"], "sha256": xp.sha256_file(pkg["data_path"])}]
    result["artifacts"] = [
        {"path": out_svg, "sha256": xp.sha256_file(out_svg), "type": "figure_svg"},
        {"path": out_png, "sha256": xp.sha256_file(out_png), "type": "figure_png"},
        {"path": os.path.join(out_dir, "issues.json"),
         "sha256": xp.sha256_file(os.path.join(out_dir, "issues.json")), "type": "issues_json"}]
    _write_result(out_dir, result)
    json.dump({"ok": True, "status": result["status"], "summary": result["summary"]},
              sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
