#!/usr/bin/env python3
"""xrd_audit：XRD 图稿自查与修复的机检命令集（纯标准库）。

命令：
  check <图稿包目录>
      只读判定：对照 data.json 检查 figure.svg，有问题退出码 1，无问题 0。
  fix 已在 fix_figure.py（平台约定入口）。
  consistency <figure.svg> <figure.png> [--scale N]
      光栅化 SVG 并与 PNG 逐像素比对；一致 0，不一致 1。
  verify <图稿包目录> <输出目录>
      交付总闸：产物齐全；曲线零改动；实际差异与 issues.json 修复记录逐条对账；
      svg/png 一致；result.json 摘要与哈希属实。通过 0，任一失败 1。
  gain <baseline_result.json> <skill_result.json>
      同输入（输入文件 SHA-256 完全一致）才计算增益，否则拒绝比较（退出 2）；
      输出可直接并入 result.json.gain 的指标块，基线缺实测字段时增量为 null。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import svgmini  # noqa: E402
import xrd_pack as xp  # noqa: E402


def _print(obj):
    json.dump(obj, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


def cmd_check(pkg_dir):
    try:
        pkg = xp.load_pack(pkg_dir)
    except xp.PackError as exc:
        _print({"ok": False, "error": str(exc)})
        return 2
    issues, unchecked = xp.run_checks(pkg["data"], pkg["tree"].getroot())
    _print({"ok": not issues, "issues_found": len(issues),
            "issues": [{k: v for k, v in i.items() if k != "fix"} for i in issues],
            "unchecked": unchecked})
    return 1 if issues else 0


def cmd_consistency(argv):
    scale = 2
    if "--scale" in argv:
        i = argv.index("--scale")
        scale = int(argv[i + 1])
    report = svgmini.compare_svg_png(argv[0], argv[1], scale=scale)
    _print(report)
    return 0 if report["ok"] else 1


def cmd_verify(pkg_dir, out_dir):
    report = {"ok": True, "failures": []}

    def fail(msg):
        report["ok"] = False
        report["failures"].append(msg)

    # 1) 产物齐全
    paths = {k: os.path.join(out_dir, k) for k in
             ("figure.svg", "figure.png", "issues.json", "result.json")}
    for k, p in paths.items():
        if not os.path.isfile(p):
            fail("缺少产物 %s" % p)
    if not report["ok"]:
        _print(report)
        return 1
    try:
        pkg = xp.load_pack(pkg_dir)
    except xp.PackError as exc:
        fail(str(exc))
        _print(report)
        return 1

    # 2) 曲线零改动
    before = xp.snapshot_states(pkg["tree"].getroot())
    after = xp.snapshot_states(xp.ET.parse(paths["figure.svg"]).getroot())
    for v in xp.curve_violations(before, after):
        fail("曲线完整性: %s %s" % (v["element"], v["reason"]))

    # 3) 实际改动与修复记录对账
    with open(paths["issues.json"], encoding="utf-8") as fh:
        issues_doc = json.load(fh)
    diffs = xp.diff_states(before, after)
    for err in xp.reconcile(diffs, issues_doc.get("issues", [])):
        fail("对账: %s" % err)
    report["diff_count"] = len(diffs)

    # 4) svg/png 一致
    cons = svgmini.compare_svg_png(paths["figure.svg"], paths["figure.png"])
    report["svg_png_consistent"] = cons["ok"]
    if not cons["ok"]:
        fail("svg/png 不一致: %s" % cons)

    # 5) result.json 摘要与哈希属实
    with open(paths["result.json"], encoding="utf-8") as fh:
        result = json.load(fh)
    summ = result.get("summary", {})
    if summ.get("issues_found") != len(issues_doc.get("issues", [])):
        fail("result.summary.issues_found 与 issues.json 不符")
    if summ.get("issues_fixed") != sum(1 for i in issues_doc.get("issues", [])
                                       if i.get("action") == "fixed"):
        fail("result.summary.issues_fixed 与 issues.json 不符")
    for art in result.get("artifacts", []):
        if not os.path.isfile(art["path"]):
            fail("artifact 不存在: %s" % art["path"])
        elif xp.sha256_file(art["path"]) != art.get("sha256"):
            fail("artifact 哈希不符: %s" % art["path"])
    for inp in result.get("inputs", []):
        if os.path.isfile(inp["path"]) and xp.sha256_file(inp["path"]) != inp.get("sha256"):
            fail("input 哈希不符: %s" % inp["path"])
    _print(report)
    return 0 if report["ok"] else 1


def cmd_gain(baseline_path, skill_path):
    with open(baseline_path, encoding="utf-8") as fh:
        base = json.load(fh)
    with open(skill_path, encoding="utf-8") as fh:
        skill = json.load(fh)

    def sig(r):
        return sorted((os.path.basename(i["path"]), i.get("sha256"))
                      for i in r.get("inputs", []))

    if not sig(base) or sig(base) != sig(skill):
        _print({"ok": False,
                "error": "输入签名不一致或缺失，拒绝跨输入比较（同输入同权限前提不满足）",
                "baseline_inputs": sig(base), "skill_inputs": sig(skill)})
        return 2
    bs = base.get("summary", {})
    ss = skill.get("summary", {})

    def delta(key):
        b, s = bs.get(key), ss.get(key)
        return {"baseline": b, "skill": s,
                "delta": (s - b) if isinstance(b, int) and isinstance(s, int) else None}

    out = {"ok": True, "same_input": True,
           "gain": {"issues_found": delta("issues_found"),
                    "issues_fixed": delta("issues_fixed"),
                    "baseline_false_positives": None,
                    "note": "False positive 须有金标准标注方可实测，未知保持 null",
                    "measured_by": "python3 scripts/xrd_audit.py gain %s %s"
                                   % (baseline_path, skill_path)}}
    _print(out)
    return 0


def main(argv):
    if not argv:
        sys.stderr.write(__doc__)
        return 2
    cmd, rest = argv[0], argv[1:]
    try:
        if cmd == "check" and len(rest) == 1:
            return cmd_check(rest[0])
        if cmd == "consistency" and len(rest) >= 2:
            return cmd_consistency(rest)
        if cmd == "verify" and len(rest) == 2:
            return cmd_verify(rest[0], rest[1])
        if cmd == "gain" and len(rest) == 2:
            return cmd_gain(rest[0], rest[1])
        sys.stderr.write(__doc__)
        return 2
    except Exception as exc:
        _print({"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)})
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
