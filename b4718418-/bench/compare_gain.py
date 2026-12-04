#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""compare_gain.py <case_input_dir> <baseline_out_dir> <skill_out_dir>
                  <result_json_out>

Usage-gain measurement (same input, same permissions): runs
tools/validate_figure.py on the basic-agent output and on the skill output,
counts passed checks, and writes a result.json whose "gain" block is filled
with both scores and the gain value.
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VALIDATOR = os.path.join(ROOT, "tools", "validate_figure.py")


def score(input_dir, out_dir):
    proc = subprocess.run([sys.executable, VALIDATOR, input_dir, out_dir,
                           "--json"], capture_output=True, text=True)
    try:
        rep = json.loads(proc.stdout)
        return rep["passed"], rep["total"]
    except ValueError:
        return 0, -1


def main(argv):
    if len(argv) != 5:
        sys.stderr.write("usage: compare_gain.py <case_input_dir> "
                         "<baseline_out_dir> <skill_out_dir> "
                         "<result_json_out>\n")
        return 2
    input_dir, base_out, skill_out, result_out = argv[1:5]
    b_pass, b_tot = score(input_dir, base_out)
    s_pass, s_tot = score(input_dir, skill_out)
    src = os.path.join(skill_out, "result.json")
    with open(src, encoding="utf-8") as fh:
        result = json.load(fh)
    gain = result.setdefault("gain", {})
    gain["comparison"] = ("basic agent (no skill) vs this skill; same "
                          "input, same permissions (pure stdlib, offline)")
    gain["command"] = ("python3 bench/compare_gain.py %s %s %s %s"
                       % (input_dir, base_out, skill_out, result_out))
    gain["baseline_agent"] = {"passed_checks": b_pass, "total_checks": b_tot}
    gain["this_skill"] = {"passed_checks": s_pass, "total_checks": s_tot}
    gain["gain"] = (s_pass - b_pass) if b_tot >= 0 else None
    with open(result_out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, ensure_ascii=False)
    print("baseline %d/%d | skill %d/%d | gain %+d -> %s"
          % (b_pass, b_tot, s_pass, s_tot, gain["gain"], result_out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
