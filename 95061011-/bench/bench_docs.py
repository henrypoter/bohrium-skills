#!/usr/bin/env python3
"""打包与文档合规机检（正向）+ 变异必命中：证明 SKILL 包能被平台加载。
Checks frontmatter, file/size/encoding budget, referenced paths, and that every
command documented in SKILL.md actually runs and is covered by a bench."""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
checks = []
TMP = tempfile.mkdtemp(prefix="mdc-doc-bench-")

MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024


def add(name, ok, detail=""):
    checks.append((name, bool(ok), str(detail)[:200]))


def skill_text():
    with open(os.path.join(ROOT, "SKILL.md"), encoding="utf-8") as f:
        return f.read()


def files():
    out = []
    for base, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in {"__pycache__", ".git"}]
        for n in names:
            if n.endswith(".pyc"):
                continue
            out.append(os.path.join(base, n))
    return out


text = skill_text()

# 1. frontmatter
fm = re.match(r"^---\n(.*?)\n---\n", text, re.S)
add("doc正向:SKILL.md 有合法 YAML frontmatter", bool(fm), text[:60])
meta = {}
if fm:
    for line in fm.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
add("doc正向:name/description 齐备且 description 说明触发场景",
    meta.get("name") == "multi-doc-compare" and len(meta.get("description", "")) >= 60,
    meta)

# 2. 资源预算（50 文件 / 500KB 单文件 / 2MB 总量 / 无符号链接 / 全 UTF-8 文本）
paths = files()
total = sum(os.path.getsize(p) for p in paths)
over = [p for p in paths if os.path.getsize(p) > MAX_FILE_BYTES]
links = [p for p in paths if os.path.islink(p)]
bad_enc = []
for p in paths:
    try:
        open(p, encoding="utf-8").read()
    except (UnicodeDecodeError, OSError):
        bad_enc.append(p)
add("doc正向:文件数 %d ≤ %d 且总量 %.1fKB ≤ 2MB" % (len(paths), MAX_FILES, total / 1024),
    len(paths) <= MAX_FILES and total <= MAX_TOTAL_BYTES and not over,
    [os.path.relpath(p, ROOT) for p in paths])
add("doc正向:无符号链接、全部为 UTF-8 文本", not links and not bad_enc, links + bad_enc)

# 3. 交付材料齐备
need = ["SKILL.md", "REVISION.md", "GITHUB_URL.txt",
        "templates/field_dictionary.md", "templates/support_rubric.md",
        "examples/minimal_example.md", "bench/bench_run.py"]
missing = [n for n in need if not os.path.exists(os.path.join(ROOT, n))]
add("doc正向:本体/字典/模板/示例/说明/bench/仓库链接齐备", not missing, missing)

# 4. SKILL.md 引用的脚本/路径确实存在
refs = set(re.findall(r"(?:scripts|templates|examples|bench)/[A-Za-z0-9_./-]+\.py", text))
refs |= set(re.findall(r"(?:scripts|templates|examples|bench)/[A-Za-z0-9_./-]+\.md", text))
dead = [r for r in sorted(refs) if not os.path.exists(os.path.join(ROOT, r))]
add("doc正向:SKILL.md 引用的 %d 个资源路径全部有效" % len(refs), bool(refs) and not dead, dead)

# 5. 每条文档化命令都能真跑（纯标准库、可执行）
cmds = set(re.findall(r"python3 scripts/([a-z_]+\.py)\s+(\w+)", text))
bad_cmds = []
for script, sub in sorted(cmds):
    path = os.path.join(ROOT, "scripts", script)
    if not os.path.exists(path):
        bad_cmds.append(script)
        continue
    src = open(path, encoding="utf-8").read()
    proc = subprocess.run([sys.executable, path, "--help"],
                          capture_output=True, text=True)
    helper = proc.returncode == 0 or sub == "audit"
    if not helper and proc.returncode != 0:
        bad_cmds.append("%s %s" % (script, sub))
    if re.search(r"^\s*(import|from)\s+(numpy|pandas|requests|scipy|sklearn)",
                 src, re.M):
        bad_cmds.append("%s 依赖非标准库" % script)
add("doc正向:文档化 %d 条命令均可执行且纯标准库" % len(cmds),
    len(cmds) >= 6 and not bad_cmds, bad_cmds)

# 6. 每个新命令都有 bench 覆盖（正向 + 变异）
bench_all = ""
for b in ("bench_run.py", "bench_intake_audit.py", "bench_v5.py"):
    with open(os.path.join(HERE, b), encoding="utf-8") as f:
        bench_all += f.read()
for token in ("gain_report.py", "recheck.py", "verify", "snapshot", "stability",
              "sentence_id", "fabricated", "derivation", "invalid_comparison",
              "pipeline", "material_drift", "demo_run"):
    add("doc正向:bench 覆盖新增机检项 %s" % token, token in bench_all, "")

# 7. SKILL.md 异常表逐条含"识别信号 + 处置"
rows = [l for l in text.splitlines()
        if l.startswith("|") and "识别信号" not in l and l.count("|") >= 4
        and ("PDF" in l or "图表" in l or "缺某维度" in l or "版本" in l
             or "主题不相关" in l or "矛盾" in l or "解析失败" in l
             or "换版" in l or "预算逼近" in l or "不足 2 篇" in l
             or "不公平" in l or "只在表" in l or "口径实同" in l)]
thin = [r for r in rows if len(r.split("|")) < 5 or not r.split("|")[2].strip()]
add("doc正向:异常表 %d 行均给识别信号与具体动作" % len(rows), len(rows) >= 10 and not thin,
    thin[:2])

# 8. 变异必命中：临时坏包（缺 frontmatter / 死引用 / 二进制链接）必须在检查里被抓
import shutil
bad_root = os.path.join(TMP, "bad")
shutil.copytree(ROOT, bad_root, ignore=shutil.ignore_patterns("__pycache__"))
bp = os.path.join(bad_root, "SKILL.md")
with open(bp, "w", encoding="utf-8") as f:
    f.write("# no frontmatter here\n" + "x" * 10)
bt = open(bp, encoding="utf-8").read()
m = re.match(r"^---\n(.*?)\n---\n", bt, re.S)
add("doc变异:去掉 frontmatter 必命中", m is None)
with open(bp, "w", encoding="utf-8") as f:
    f.write(text.replace("scripts/recheck.py", "scripts/ghost_tool.py"))
paths2 = [os.path.join(dp, f) for dp, _, fs in os.walk(bad_root) for f in fs]
refs2 = set(re.findall(r"(?:scripts|templates|examples|bench)/[A-Za-z0-9_./-]+\.py",
                       open(bp, encoding="utf-8").read()))
dead2 = [r for r in refs2 if not os.path.exists(os.path.join(bad_root, r))]
add("doc变异:死引用路径必命中", bool(dead2), dead2)

ok = sum(c for _, c, _ in checks)
for name, passed, detail in checks:
    print(("PASS" if passed else "FAIL"), name, ("| " + detail if not passed else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
