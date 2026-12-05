#!/usr/bin/env python3
"""figkit — sci-figure 工作台引擎 CLI（纯 Python 3 标准库）。

统一入口：python3 figkit.py <command> [args]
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
    "check style":      ("checks", "cmd_style"),
    "check graph":      ("checks", "cmd_graph"),
    "check text":       ("checks", "cmd_text"),
    "check diff":       ("checks", "cmd_diff"),
    "check chain":      ("checks", "cmd_chain"),
    "check vector":     ("exportkit", "cmd_vector_editable"),
    "check consistency": ("exportkit", "cmd_consistency"),
    "check data":       ("chartkit", "cmd_data"),
    "check fidelity":   ("chartkit", "cmd_fidelity"),
    "stats":            ("chartkit", "cmd_stats"),
    "calibrate":        ("chartkit", "cmd_calibrate"),
    "render":           ("exportkit", "cmd_render"),
    "vector":           ("exportkit", "cmd_vector"),
    "export":           ("exportkit", "cmd_export"),
    "preflight":        ("exportkit", "cmd_preflight"),
    "audit":            ("deliver", "cmd_audit"),
    "gain":             ("deliver", "cmd_gain"),
    "spec":             ("deliver", "cmd_spec"),
    "selftest":         ("deliver", "cmd_selftest"),
}


def build_parser():
    p = argparse.ArgumentParser(
        prog="figkit", description="sci-figure verification engine (pure stdlib)")
    p.add_argument("--version", action="store_true", help="print version and exit")
    p.add_argument("--list", action="store_true", dest="list_cmd",
                   help="list available commands")
    p.add_argument("--text", action="store_true",
                   help="human-readable output instead of JSON")
    sub = p.add_subparsers(dest="command")

    def sp(name, help_text):
        return sub.add_parser(name, help=help_text)

    # C1/C2/C3
    c = sp("check", "run a verification check")
    c.add_argument("what", choices=["style", "graph", "text", "diff", "chain",
                                     "vector", "consistency", "data", "fidelity"])
    c.add_argument("paths", nargs="*", help="positional inputs")
    c.add_argument("--config", help="style/graph/export spec JSON")
    c.add_argument("--spec", help="alias of --config")
    c.add_argument("--base", help="baseline file (diff/chain)")
    c.add_argument("--result", help="result file (diff/chain/audit)")
    c.add_argument("--region", nargs=4, type=int, metavar=("X", "Y", "W", "H"))
    c.add_argument("--mask", help="protected-region JSON")
    c.add_argument("--expect-color", dest="expect_color")
    c.add_argument("--glossary", help="bilingual glossary JSON")
    c.add_argument("--plan", help="replacement plan JSON")
    c.add_argument("--lang", choices=["zh", "en", "bilingual", "auto"])
    c.add_argument("--layout", help="layout spec JSON")
    c.add_argument("--csv", help="source data CSV")
    c.add_argument("--design", help="design/config JSON")
    c.add_argument("--figure", help="figure.svg to reconcile")
    c.add_argument("--image", help="raster image to verify against data")
    c.add_argument("--meta", help="calibration meta JSON")
    c.add_argument("--caption", help="caption text file to reconcile")
    c.add_argument("--threshold", type=float, default=None)
    c.add_argument("--ratio", type=float, default=None)
    c.add_argument("--tol", type=float, default=None)
    c.add_argument("--out", help="write report JSON here")

    # C4/C5 + deliver
    for name, hlp in [("stats", "recompute stats from raw data"),
                      ("calibrate", "pixel<->data calibration and scalebars"),
                      ("render", "deterministic SVG -> PNG export"),
                      ("vector", "build an editable vector figure from data"),
                      ("export", "export TIFF/PDF/EPS per technical spec"),
                      ("preflight", "measure a delivered artwork file byte-by-byte"),
                      ("audit", "delivery gate: report vs recomputation"),
                      ("gain", "same-input same-permission gain comparison"),
                      ("spec", "print a config template"),
                      ("selftest", "known-value guards for all kernels")]:
        s = sp(name, hlp)
        s.add_argument("paths", nargs="*", help="positional inputs")
        s.add_argument("--config", help="spec JSON")
        s.add_argument("--spec", help="spec JSON (alias)")
        s.add_argument("--csv", help="source data CSV")
        s.add_argument("--design", help="design JSON")
        s.add_argument("--figure", help="figure.svg")
        s.add_argument("--image", help="raster image")
        s.add_argument("--meta", help="calibration meta JSON")
        s.add_argument("--out", help="output file or directory")
        s.add_argument("--outdir", help="output directory")
        s.add_argument("--in", dest="infile", help="input file")
        s.add_argument("--file", dest="file", help="artwork file to measure")
        s.add_argument("--result", help="result.json to audit")
        s.add_argument("--case", help="case definition JSON")
        s.add_argument("--bind", action="append", default=[],
                       help="artifact=path pairs to hash-bind")
        s.add_argument("--baseline", help="baseline result.json")
        s.add_argument("--skill", help="skill-side result.json")
        s.add_argument("--name", help="template name for spec")
        s.add_argument("--scale", type=float, default=None)
        s.add_argument("--dpi", type=int, default=None)
        s.add_argument("--verify", action="store_true",
                       help="recompute and reconcile an existing report")
        s.add_argument("--text", action="store_true")
    return p


def dispatch(env_name, args, rest):
    """Resolve command key, load module, run handler."""
    if args.command == "check":
        key = "check %s" % args.what
        ns = args
    else:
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
    if out_path and key.startswith("check"):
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
        print(json.dumps({"tool": "figkit", "version": VERSION, "python": sys.version.split()[0],
                          "stdlib_only": True}, ensure_ascii=False))
        return 0
    if getattr(args, "list_cmd", False):
        print(json.dumps({"tool": "figkit", "version": VERSION,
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
