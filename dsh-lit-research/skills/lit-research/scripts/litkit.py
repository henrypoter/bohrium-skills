#!/usr/bin/env python3
"""litkit — lit-research 深度研究与文献综述引擎 CLI（纯 Python 3 标准库）。

统一入口：python3 litkit.py <command> [args]
所有子命令 stdout 恒为一个 JSON 信封，退出码 0=通过 / 1=违例命中 / 2=用法或环境错误。
任何输入都不得产生 Python traceback（0 分题教训：AI 必须总能读到失败原因）。
"""
import argparse
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lib.envelope import (ERROR, PASS, VERSION, VIOLATION, FigkitError,  # noqa: E402
                          error_envelope, exit_code_of, finalize, new_envelope)

# command -> (module, function)
COMMANDS = {
    "decompose":   ("query", "cmd_decompose"),
    "plan":        ("query", "cmd_plan"),
    "quote":       ("evidence", "cmd_quote"),
    "matrix":      ("evidence", "cmd_matrix"),
    "screen":      ("review", "cmd_screen"),
    "kappa":       ("review", "cmd_kappa"),
    "quality":     ("review", "cmd_quality"),
    "trend":       ("trend", "cmd_trend"),
    "replay":      ("evidence", "cmd_replay"),
    "assess":      ("assess", "cmd_assess"),
    "audit":       ("deliver", "cmd_audit"),
    "gain":        ("deliver", "cmd_gain"),
    "spec":        ("deliver", "cmd_spec"),
    "selftest":    ("deliver", "cmd_selftest"),
}


def build_parser():
    p = argparse.ArgumentParser(
        prog="litkit", description="lit-research evidence engine (pure stdlib)")
    p.add_argument("--version", action="store_true")
    p.add_argument("--list", action="store_true", dest="list_cmd")
    p.add_argument("--text", action="store_true")
    sub = p.add_subparsers(dest="command")

    def sp(name, help_text):
        return sub.add_parser(name, help=help_text)

    for name, hlp in [
        ("decompose", "research question -> subquestions + dependency DAG"),
        ("plan", "search plan: queries, order, stop conditions"),
        ("quote", "verbatim quotes back to source files"),
        ("matrix", "evidence matrix: conclusions <-> evidence <-> subquestions"),
        ("screen", "PRISMA screening with dedup + reasons + counts"),
        ("kappa", "Cohen's kappa agreement between two screeners"),
        ("quality", "quality appraisal per dimension with scale"),
        ("trend", "yearly distribution, inflection, themes, canon, gaps"),
        ("replay", "tool-call trace reproducibility"),
        ("assess", "question|compare|novelty|feasibility topic assessment"),
        ("audit", "delivery gate: six-point + contract + honesty"),
        ("gain", "same-input same-permission gain comparison"),
        ("spec", "print a config template"),
        ("selftest", "known-value guards for all kernels"),
    ]:
        s = sp(name, hlp)
        s.add_argument("paths", nargs="*", help="positional inputs")
        s.add_argument("--question", help="research question text file")
        s.add_argument("--source", help="source text file/dir")
        s.add_argument("--claims", help="claims JSON")
        s.add_argument("--evidence", help="evidence JSON")
        s.add_argument("--plan", help="plan/search-plan JSON")
        s.add_argument("--corpus", help="corpus JSONL")
        s.add_argument("--criteria", help="inclusion/exclusion criteria JSON")
        s.add_argument("--scale", help="quality scale JSON")
        s.add_argument("--included", help="included studies JSONL")
        s.add_argument("--a", dest="screener_a", help="screener A decisions")
        s.add_argument("--b", dest="screener_b", help="screener B decisions")
        s.add_argument("--trace", help="tool-call trace JSONL")
        s.add_argument("--input", help="assess input JSON")
        s.add_argument("--what", choices=["question", "compare", "novelty", "feasibility"])
        s.add_argument("--themes", action="store_true")
        s.add_argument("--canon", action="store_true")
        s.add_argument("--gaps", action="store_true")
        s.add_argument("--result", help="result JSON to audit")
        s.add_argument("--baseline", help="baseline result JSON")
        s.add_argument("--skill", help="skill-side result JSON")
        s.add_argument("--name", help="template name for spec")
        s.add_argument("--case", help="case definition JSON")
        s.add_argument("--bind", action="append", default=[])
        s.add_argument("--out", help="output file or directory")
        s.add_argument("--outdir", help="output directory")
        s.add_argument("--text", action="store_true")
    return p


def dispatch(env_name, args, rest):
    """Resolve command key, load module, run handler."""
    key = args.command
    ns = args
    if key not in COMMANDS:
        return None, key
    mod_name, fn_name = COMMANDS[key]
    mod = __import__("lib.%s" % mod_name, fromlist=[fn_name])
    handler = getattr(mod, fn_name)
    env = new_envelope(key)
    ns._figkit_key = key
    # argparse 的 nargs="*" positional 与选项混排时会吞掉尾部位置参数：
    # parse_known_args 留在 rest 的非选项 token 一并并入 ns.paths。
    if rest and hasattr(ns, "paths"):
        ns.paths = list(getattr(ns, "paths") or []) + [t for t in rest if not t.startswith("-")]
    # assess 允许位置参数给子命令：`assess question ...` 等价于 `--what question`
    if key == "assess" and not getattr(ns, "what", None):
        paths = getattr(ns, "paths", None) or []
        if paths and paths[0] in ("question", "compare", "novelty", "feasibility"):
            ns.what = paths.pop(0)
    handler(env, ns)
    # Report-style commands persist the envelope at --out only when the handler
    # did not already write real data there (stats/spec/preflight own their out).
    out_path = getattr(ns, "out", None)
    if out_path and key in ("audit",):
        if not os.path.exists(out_path):
            env["write_envelope_to"] = out_path
    return env, key


def _cmd_key(args):
    """尽力还原命令名，check 子命令带 what。"""
    key = getattr(args, "_figkit_key", None)
    if key:
        return key
    cmd = getattr(args, "command", None) or "?"
    what = getattr(args, "what", None)
    return "%s %s" % (cmd, what) if (cmd == "check" and what) else cmd


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    try:
        args, rest = parser.parse_known_args(argv)
    except SystemExit:
        # argparse already printed; emit JSON error for machine callers
        out = error_envelope("cli", "USAGE_ERROR", "argument parsing failed")
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 2

    if getattr(args, "version", False):
        print(json.dumps({"tool": "litkit", "version": VERSION, "python": sys.version.split()[0],
                          "stdlib_only": True}, ensure_ascii=False))
        return 0
    if getattr(args, "list_cmd", False):
        print(json.dumps({"tool": "litkit", "version": VERSION,
                          "commands": sorted(COMMANDS)}, ensure_ascii=False, indent=2))
        return 0
    if not args.command:
        out = error_envelope("cli", "USAGE_ERROR", "no command given; try --list")
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 2

    try:
        env, key = dispatch("main", args, rest)
        if env is None:
            out = error_envelope(str(key), "COMMAND_UNAVAILABLE",
                                 "command not implemented")
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 2
        text = bool(getattr(args, "text", False))
        target = env.pop("write_envelope_to", None)
        payload, code = finalize(env, text=text)
        print(payload)
        # Commands own their --out files (stats/spec/preflight write real data).
        # Only report-style commands ask the dispatcher to persist the envelope.
        if target:
            try:
                with open(target, "w", encoding="utf-8") as fh:
                    fh.write(json.dumps(env, ensure_ascii=False, indent=2))
            except OSError:
                pass
        return code
    except FigkitError as exc:
        out = error_envelope(_cmd_key(args), exc.code,
                             exc.message, exc.detail)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 2
    except MemoryError:
        out = error_envelope(_cmd_key(args), "OUT_OF_MEMORY",
                             "input too large for available memory")
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 2
    except BaseException:  # 铁律：任何情况都不许 traceback 逃逸
        tb = traceback.format_exc(limit=4)
        out = error_envelope(_cmd_key(args), "TOOL_INTERNAL_ERROR",
                             "unexpected internal error (report this; task can continue manually)",
                             {"traceback_tail": tb.splitlines()[-3:]})
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    sys.exit(main())
