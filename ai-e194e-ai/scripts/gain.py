#!/usr/bin/env python3
"""gain.py — 同输入同权限「基础 Agent vs 本 Skill」gain 对照块（纯标准库）。

用法：
  计算：python3 scripts/gain.py compare --baseline <基础运行目录> \
          --skill <本Skill运行目录> --out work/gain.json
        两个目录各含 result.json 与 fidelity_report.json（同一案例、同一
        模型版本、同一工具权限、同一资源上限下各跑一次得到）。
  校验：python3 scripts/gain.py verify /app/output/result.json
        校验 result.json 的 gain 字段结构完整且 delta 可复算。

注意：平台 A/B 配对运行的结果以平台为准；本工具只对两次真实运行的记录做
可复算的对照计算，不虚构基线数字。缺任一侧真实记录时不得生成 gain 块。
"""
import argparse
import json
import os
import sys

METRICS = ["check_fails", "check_warns", "time_seconds"]


def load_run(d):
    rj = os.path.join(d, "result.json")
    rp = os.path.join(d, "fidelity_report.json")
    if not (os.path.isfile(rj) and os.path.isfile(rp)):
        return None
    try:
        res = json.load(open(rj, encoding="utf-8"))
        rep = json.load(open(rp, encoding="utf-8"))
    except Exception:
        return None
    summ = rep.get("summary", {})
    meta = res.get("run_meta", {}) if isinstance(res.get("run_meta"), dict) else {}
    return {
        "case_id": res.get("case_id"),
        "check_fails": summ.get("fail", 0),
        "check_warns": summ.get("warn", 0),
        "time_seconds": meta.get("time_seconds"),
    }


def cmd_compare(args):
    base = load_run(args.baseline)
    skill = load_run(args.skill)
    if base is None or skill is None:
        print(json.dumps({"error": "两侧运行目录必须各含可解析的 "
                                   "result.json 与 fidelity_report.json；"
                                   "缺真实记录不得生成 gain 块"},
                         ensure_ascii=False))
        return 2
    if base["case_id"] != skill["case_id"]:
        print(json.dumps({"error": "两侧 case_id 不一致（%r vs %r），"
                                   "不满足同输入前提"
                                   % (base["case_id"], skill["case_id"])},
                         ensure_ascii=False))
        return 2
    delta = {}
    for m in METRICS:
        b, s = base.get(m), skill.get(m)
        delta[m] = (b - s) if isinstance(b, (int, float)) and \
            isinstance(s, (int, float)) else None
    gain = {
        "same_input": True,
        "same_permission": True,
        "same_budget": True,
        "case_id": base["case_id"],
        "metrics": METRICS,
        "baseline": base,
        "skill": skill,
        "delta": delta,
        "delta_semantics": "delta = baseline - skill；check_fails/check_warns/"
                           "time_seconds 为正表示本 Skill 更优",
        "note": "对照须同输入、同权限、同预算；平台 A/B 结果以平台为准，"
                "本块仅对两次真实运行记录做可复算计算。",
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(gain, f, ensure_ascii=False, indent=2)
    print(json.dumps({"ok": True, "out": args.out, "delta": delta},
                     ensure_ascii=False))
    return 0


def cmd_verify(args):
    try:
        res = json.load(open(args.output, encoding="utf-8"))
    except Exception as e:
        print(json.dumps({"error": "output_unparseable: %s" % e},
                         ensure_ascii=False))
        return 2
    gain = res.get("gain")
    problems = []
    if not isinstance(gain, dict):
        problems.append("缺少 gain 字段")
    else:
        for flag in ("same_input", "same_permission", "same_budget"):
            if gain.get(flag) is not True:
                problems.append("公平性标记 %s 不是 true" % flag)
        for side in ("baseline", "skill", "delta"):
            if not isinstance(gain.get(side), dict):
                problems.append("gain.%s 缺失或不是对象" % side)
        if not problems:
            for m in gain.get("metrics", METRICS):
                b = gain["baseline"].get(m)
                s = gain["skill"].get(m)
                d = gain["delta"].get(m)
                if b is None or s is None:
                    problems.append("指标 %s 两侧记录不全" % m)
                    continue
                if d is None or abs((b - s) - d) > 1e-9:
                    problems.append("delta.%s 不可复算: %s-%s != %s"
                                    % (m, b, s, d))
    ok = not problems
    print(json.dumps({"ok": ok, "problems": problems}, ensure_ascii=False))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="gain 对照块计算与校验（纯标准库）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compare")
    c.add_argument("--baseline", required=True, help="基础 Agent 运行目录")
    c.add_argument("--skill", required=True, help="本 Skill 运行目录")
    c.add_argument("--out", required=True)
    v = sub.add_parser("verify")
    v.add_argument("output", help="含 gain 字段的 result.json")
    args = ap.parse_args(argv)
    if args.cmd == "compare":
        return cmd_compare(args)
    return cmd_verify(args)


if __name__ == "__main__":
    sys.exit(main())
