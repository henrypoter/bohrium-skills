#!/usr/bin/env python3
"""writekit — sci-writing 深度研究与文献综述引擎 CLI（纯 Python 3 标准库）。

统一入口：python3 writekit.py <command> [args]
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
    "claims":      ("fidelitykit", "cmd_claims"),
    "citeaudit":   ("fidelitykit", "cmd_citeaudit"),
    "fidelity":    ("fidelitykit", "cmd_fidelity"),
    "quote":       ("fidelitykit", "cmd_quote"),
    "scope":       ("fidelitykit", "cmd_scope"),
    "structure":   ("fidelitykit", "cmd_structure"),
    "context":     ("stylekit", "cmd_context"),
    "defense":     ("stylekit", "cmd_defense"),
    "boundary":    ("stylekit", "cmd_boundary"),
    "texlint":     ("texkit", "cmd_texlint"),
    "texdiag":     ("texkit", "cmd_texdiag"),
    "texenv":      ("texkit", "cmd_texenv"),
    "terms":       ("texkit", "cmd_terms"),
    "audit":       ("deliver", "cmd_audit"),
    "gain":        ("deliver", "cmd_gain"),
    "spec":        ("deliver", "cmd_spec"),
    "selftest":    ("deliver", "cmd_selftest"),
}


def build_parser():
    p = argparse.ArgumentParser(
        prog="writekit", description="sci-writing evidence engine (pure stdlib)")
    p.add_argument("--version", action="store_true")
    p.add_argument("--list", action="store_true", dest="list_cmd")
    p.add_argument("--text", action="store_true")
    sub = p.add_subparsers(dest="command")

    def sp(name, help_text):
        return sub.add_parser(name, help=help_text)

    for name, hlp in [
        ("claims", "fact/number claims vs fact base"),
        ("citeaudit", "citation-bibliography correspondence"),
        ("fidelity", "rewrite fidelity (numbers/terms/strength/negation)"),
        ("quote", "verbatim quote back-check vs materials"),
        ("scope", "faithfulness & locked-scope check"),
        ("structure", "manuscript section completeness"),
        ("context", "AI-feature contextual judgment"),
        ("defense", "redundant defensive-expression scan"),
        ("boundary", "edit-boundary protection check"),
        ("texlint", "LaTeX source static checks"),
        ("texdiag", "compile-log first-error diagnosis"),
        ("texenv", "package/command consistency"),
        ("terms", "CN-EN terminology consistency"),
        ("audit", "delivery gate (five points)"),
        ("gain", "fair gain comparison"),
        ("spec", "print a config template"),
        ("selftest", "known-value guards"),
]:
        s = sp(name, hlp)
        s.add_argument("paths", nargs="*", help="positional inputs")
        s.add_argument("--manuscript", help="manuscript text file")
        s.add_argument("--facts", help="fact base JSON")
        s.add_argument("--bibliography", help="references JSON")
        s.add_argument("--source", help="original source text (fidelity/scope) or tex file (texlint/texenv)")
        s.add_argument("--rewrite", help="rewritten text file")
        s.add_argument("--materials", help="source materials dir")
        s.add_argument("--original", help="original text (scope)")
        s.add_argument("--edited", help="edited text (scope)")
        s.add_argument("--rules", help="scope rules JSON")
        s.add_argument("--candidates", help="AI-feature candidates JSON")
        s.add_argument("--edits", help="edit suggestions JSON")
        s.add_argument("--protect", help="protected-items JSON")
        s.add_argument("--log", help="compile log file (texdiag)")
        s.add_argument("--project", help="tex project dir")
        s.add_argument("--termlib", help="terminology library JSON")
        s.add_argument("--evidence", action="store_true")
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
        print(json.dumps({"tool": "writekit", "version": VERSION, "python": sys.version.split()[0],
                          "stdlib_only": True}, ensure_ascii=False))
        return 0
    if getattr(args, "list_cmd", False):
        print(json.dumps({"tool": "writekit", "version": VERSION,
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
