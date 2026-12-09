#!/usr/bin/env python3
"""readkit — paper-reader 深度研究与文献综述引擎 CLI（纯 Python 3 标准库）。

统一入口：python3 readkit.py <command> [args]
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
    "parse":       ("parsekit", "cmd_parse"),
    "formula":     ("parsekit", "cmd_formula"),
    "chart":       ("parsekit", "cmd_chart"),
    "translate":   ("comparekit", "cmd_translate"),
    "glossary":    ("comparekit", "cmd_glossary"),
    "compare":     ("comparekit", "cmd_compare"),
    "align":       ("comparekit", "cmd_align"),
    "conflict":    ("comparekit", "cmd_conflict"),
    "repro":       ("evidkit", "cmd_repro"),
    "reprodiff":   ("evidkit", "cmd_reprodiff"),
    "nanopub":     ("evidkit", "cmd_nanopub"),
    "kgcheck":     ("evidkit", "cmd_kgcheck"),
    "kgquery":     ("evidkit", "cmd_kgquery"),
    "audit":       ("deliver", "cmd_audit"),
    "gain":        ("deliver", "cmd_gain"),
    "spec":        ("deliver", "cmd_spec"),
    "selftest":    ("deliver", "cmd_selftest"),
}


def build_parser():
    p = argparse.ArgumentParser(
        prog="readkit", description="paper-reader evidence engine (pure stdlib)")
    p.add_argument("--version", action="store_true")
    p.add_argument("--list", action="store_true", dest="list_cmd")
    p.add_argument("--text", action="store_true")
    sub = p.add_subparsers(dest="command")

    def sp(name, help_text):
        return sub.add_parser(name, help=help_text)

    for name, hlp in [
        ("parse", "parsed-structure verification vs source"),
        ("formula", "formula id/variable/numeric checks"),
        ("chart", "chart data extraction checks"),
        ("translate", "translation fidelity (numbers/units/refs/negation)"),
        ("glossary", "terminology consistency"),
        ("compare", "common-field extraction checks"),
        ("align", "method-condition comparability"),
        ("conflict", "cross-paper conclusion consistency"),
        ("repro", "reproduction checklist checks"),
        ("reprodiff", "reproduction result grading"),
        ("nanopub", "assertion decomposition & evidence binding"),
        ("kgcheck", "knowledge-graph evidence checks"),
        ("kgquery", "graph query result verification"),
        ("audit", "delivery gate (five points)"),
        ("gain", "fair gain comparison"),
        ("spec", "print a config template"),
        ("selftest", "known-value guards"),
]:
        s = sp(name, hlp)
        s.add_argument("paths", nargs="*", help="positional inputs")
        s.add_argument("--extract", help="parsed extraction JSON")
        s.add_argument("--source", help="source text file")
        s.add_argument("--formulas", help="formulas JSON")
        s.add_argument("--numeric", action="store_true")
        s.add_argument("--chart", help="chart extraction JSON")
        s.add_argument("--translation", help="translated text file")
        s.add_argument("--glossary", help="glossary JSON")
        s.add_argument("--fields", help="common-fields JSON")
        s.add_argument("--papers", help="papers dir")
        s.add_argument("--matrix", help="alignment matrix JSON")
        s.add_argument("--claims", help="claims JSON")
        s.add_argument("--checklist", help="repro checklist JSON")
        s.add_argument("--paper", help="paper text file")
        s.add_argument("--report", help="repro report JSON")
        s.add_argument("--assertions", help="nanopub assertions JSON")
        s.add_argument("--graph", help="knowledge graph JSON")
        s.add_argument("--query", help="graph query JSON")
        s.add_argument("--result", help="result JSON (audit)")
        s.add_argument("--case", help="case definition JSON")
        s.add_argument("--seed", type=int)
        s.add_argument("--baseline", help="baseline result JSON")
        s.add_argument("--skill", help="skill-side result JSON")
        s.add_argument("--name", help="template name for spec")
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
        print(json.dumps({"tool": "readkit", "version": VERSION, "python": sys.version.split()[0],
                          "stdlib_only": True}, ensure_ascii=False))
        return 0
    if getattr(args, "list_cmd", False):
        print(json.dumps({"tool": "readkit", "version": VERSION,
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
