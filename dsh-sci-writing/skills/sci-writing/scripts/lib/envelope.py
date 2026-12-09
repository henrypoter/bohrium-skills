"""figkit result envelope + no-traceback guard.

Every subcommand returns this envelope; figkit.py guarantees stdout is exactly
one JSON object and that no Python traceback ever escapes.
"""
import hashlib
import json
import os
import sys

VERSION = "1.0.0"
TOOL = "writekit"

PASS = "pass"
VIOLATION = "violation"
ERROR = "error"


class FigkitError(Exception):
    """Recoverable, user-facing failure. Carries an error code, never a traceback."""

    def __init__(self, code, message, detail=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}


def new_envelope(command):
    return {
        "tool": TOOL,
        "command": command,
        "version": VERSION,
        "status": PASS,
        "summary": "",
        "metrics": {},
        "violations": [],
        "unchecked": [],
        "next_actions": [],
        "artifacts": [],
        "sha256": {},
    }


def add_violation(env, code, target="", expected=None, actual=None, locator="", **extra):
    v = {"code": code, "target": target, "expected": expected, "actual": actual, "locator": locator}
    v.update(extra)
    env["violations"].append(v)
    env["status"] = VIOLATION
    return v


def mark_unchecked(env, item, reason):
    env["unchecked"].append({"item": item, "reason": reason})


def fail_command(code, message, detail=None):
    raise FigkitError(code, message, detail)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def bind_artifact(env, path, must_exist=True):
    ap = os.path.abspath(path)
    if not os.path.exists(ap):
        if must_exist:
            add_violation(env, "ARTIFACT_MISSING", target=ap, expected="exists", actual="missing")
        return None
    digest = sha256_file(ap)
    if ap not in env["artifacts"]:
        env["artifacts"].append(ap)
    env["sha256"][ap] = digest
    return digest


def finalize(env, text=False):
    if not env["summary"]:
        nv = len(env["violations"])
        if env["status"] == PASS:
            env["summary"] = "all checks passed"
        elif env["status"] == VIOLATION:
            env["summary"] = "%d violation(s) found" % nv
        else:
            env["summary"] = "command did not complete"
    counts = {
        "violations": len(env["violations"]),
        "unchecked": len(env["unchecked"]),
        "artifacts": len(env["artifacts"]),
    }
    env["counts"] = counts
    if text:
        lines = ["[%s %s] %s -> %s" % (TOOL, env["command"], env["status"].upper(), env["summary"])]
        for v in env["violations"]:
            lines.append("  ! %s @ %s%s: expected %r actual %r"
                         % (v["code"], v.get("target") or "-", (" (line %s)" % v["locator"]) if v.get("locator") else "",
                            v.get("expected"), v.get("actual")))
        for u in env["unchecked"]:
            lines.append("  ? %s: %s" % (u["item"], u["reason"]))
        for na in env["next_actions"]:
            lines.append("  -> %s" % na)
        return "\n".join(lines), exit_code_of(env)
    return json.dumps(env, ensure_ascii=False, indent=2, sort_keys=False), exit_code_of(env)


def exit_code_of(env):
    if env["status"] == VIOLATION:
        return 1
    if env["status"] == ERROR:
        return 2
    return 0


def error_envelope(command, code, message, detail=None):
    env = new_envelope(command)
    env["status"] = ERROR
    env["summary"] = message
    env["metrics"]["error"] = {"code": code, "detail": detail or {}}
    env["next_actions"].append(
        "Fix the input or environment, then rerun this command; if it cannot run, "
        "continue the task manually and record the limitation in result.json.limits."
    )
    return env


def read_json(path, required=True):
    if not os.path.exists(path):
        if required:
            fail_command("INPUT_NOT_FOUND", "%s does not exist" % path, {"path": path})
        return None
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        fail_command("FILE_UNREADABLE", "cannot read %s: %s" % (path, exc), {"path": path})
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:
        fail_command("ENCODING_UNKNOWN", "%s is not valid UTF-8" % path, {"path": path})
    except ValueError as exc:
        fail_command("JSON_INVALID", "%s is not valid JSON: %s" % (path, exc), {"path": path})
