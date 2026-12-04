#!/usr/bin/env python3
"""多步骤数据分析闭环 Skill bench：正向零误杀 + 变异必命中；仅标准库与临时合成数据。"""
import copy
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "pipeline_tool.py")
TMP = tempfile.mkdtemp(prefix="pipeline-bench-")
os.chmod(TMP, 0o711)  # 允许降权子进程穿越，用于权限变异
checks = []


import shutil
TOOL_COPY = os.path.join(TMP, "pipeline_tool.py")
shutil.copyfile(TOOL, TOOL_COPY)
os.chmod(TOOL_COPY, 0o644)


def run(*args, demote=False):
    kw = {}
    tool = TOOL
    if demote and os.geteuid() == 0:
        def _drop():
            os.setgroups([])
            os.setgid(65534)
            os.setuid(65534)
        kw["preexec_fn"] = _drop
        tool = TOOL_COPY  # 挂载路径对 nobody 不可穿越，降权用 /tmp 副本
    r = subprocess.run([sys.executable, tool, *map(str, args)],
                       capture_output=True, text=True, **kw)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:300], "stderr": r.stderr[:300]}


def dump(name, obj):
    p = os.path.join(TMP, name)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    return p


def text(name, content, encoding="utf-8"):
    p = os.path.join(TMP, name)
    with open(p, "w", encoding=encoding, newline="") as fh:
        fh.write(content)
    return p


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def add(name, cond, detail=""):
    checks.append((name, bool(cond), detail))


# ---------------------------------------------------------------- 自检
rc, d = run("selftest")
add("selftest:t/F尾概率已知值", rc == 0 and d.get("ok"), str(d))

# ---------------------------------------------------------------- profile
CSV = ("id,g,x,y\n"
       "1,A,10,1.5\n"
       "2,A,20,2.5\n"
       "3,B,30,3.5\n"
       "4,B,40,4.5\n"
       "5,B,50,5.5\n"
       "1,A,10,1.5\n"
       "6,A,,oops\n")
csvp = text("data.csv", CSV)
rc, d = run("profile", csvp)
cols = {c["column"]: c for c in d.get("columns", [])}
add("profile正向:行/重复/缺失/脏数值零误杀", rc == 0 and d.get("rows") == 7
    and d.get("duplicate_rows") == 1 and cols["x"]["missing"] == 1
    and cols["y"]["dirty_numeric_count"] == 1 and len(d["input"]["sha256"]) == 64, str(d)[:400])

rc, d = run("profile", text("empty.csv", "a,b\n"))
add("profile变异:空表必命中", rc == 1 and d.get("error_code") == "EMPTY_TABLE", str(d))
rc, d = run("profile", text("ragged.csv", "a,b\n1,2,3\n"))
add("profile变异:字段数不齐必命中", rc == 1 and d.get("error_code") == "FILE_CORRUPT"
    and d.get("line") == 2, str(d))
rc, d = run("profile", text("bad-enc.csv", "a,b\n", ) and os.path.join(TMP, "ghost-enc.csv"))
with open(os.path.join(TMP, "ghost-enc.csv"), "wb") as fh:
    fh.write(b"a,b\n\xff\xff\xff,1\n")
rc, d = run("profile", os.path.join(TMP, "ghost-enc.csv"))
add("profile变异:编码错误必命中", rc == 1 and d.get("error_code") == "ENCODING_UNKNOWN", str(d))
rc, d = run("profile", os.path.join(TMP, "nosuch.csv"))
add("profile变异:输入不存在必命中", rc == 1 and d.get("error_code") == "INPUT_NOT_FOUND", str(d))

perm_dir = os.path.join(TMP, "perm")
os.makedirs(perm_dir, mode=0o755, exist_ok=True)
os.chmod(perm_dir, 0o755)
perm_csv = text("perm/secret.csv", "a\n1\n")
os.chmod(perm_csv, 0o000)
rc, d = run("profile", perm_csv, demote=True)
add("profile变异:权限不足必命中", rc == 1 and d.get("error_code") == "PERMISSION_DENIED", str(d))
os.chmod(perm_csv, 0o644)

# ---------------------------------------------------------------- align（方向1）
left = text("left.csv", "id,batch,conc\n A01 ,x,1.2\nB02,y,2.4\n")
right = text("right.csv", "sample_id,batch,mass\na01,x,10\nB02,y,20\n")
rc, d = run("align", left, right, "--left-key", "id", "--right-key", "sample_id")
add("align正向:归一键对齐且原值保留零误杀", rc == 0 and d.get("rows", {}).get("matched_keys") == 2
    and d["normalization_map"][0]["left_original"] == " A01 "
    and any(m["left_column"] == "batch" for m in d.get("field_mapping", [])), str(d)[:400])
rc, d = run("align", left, right, "--left-key", "nosuch", "--right-key", "sample_id")
add("align变异:键列缺失必命中", rc == 1 and d.get("error_code") == "COLUMN_MISSING", str(d))
conflict_right = text("conflict-right.csv", "sample_id,batch,mass\na01,Z,10\nB02,y,20\n")
rc, d = run("align", left, conflict_right, "--left-key", "id", "--right-key", "sample_id")
add("align变异:同键跨表值冲突必命中", rc == 1 and d.get("error_code") == "ALIGN_BLOCKED"
    and any(e["code"] == "CROSS_TABLE_VALUE_CONFLICT" for e in d.get("errors", [])), str(d)[:400])
dup_left = text("dup-left.csv", "id,batch\nA01,x\na01,y\n")
rc, d = run("align", dup_left, right, "--left-key", "id", "--right-key", "sample_id")
add("align变异:归一后主键冲突必命中", rc == 1 and d.get("error_code") == "ALIGN_BLOCKED"
    and any(e["code"] == "PRIMARY_KEY_CONFLICT" for e in d.get("errors", [])), str(d)[:400])

# ---------------------------------------------------------------- impact（方向2）
plan = {"ruleset_version": "r1",
        "rules": [{"id": "dedup", "action": "drop_exact_duplicates"},
                  {"id": "range_x", "action": "filter_range", "column": "x",
                   "min": 0, "max": 45},
                  {"id": "flagx", "action": "flag_missing", "columns": ["x"]}]}
cleaned = os.path.join(TMP, "cleaned.csv")
logp = os.path.join(TMP, "impact_log.json")
rc, d = run("impact", dump("plan.json", plan), "--input", csvp,
            "--out", cleaned, "--log", logp)
with open(logp, encoding="utf-8") as fh:
    log = json.load(fh)
add("impact正向:逐条规则行数/原值/分布留痕零误杀", rc == 0
    and log["rows_in"] == 7 and log["rows_out"] == 5
    and log["steps"][0]["removed"][0]["values"]["id"] == "1"
    and log["steps"][1]["removed"][0]["values"]["x"] == "50"
    and "x" in log["steps"][1]["distribution"]["before"]
    and log.get("no_silent_loss"), json.dumps(log, ensure_ascii=False)[:500])
n_out = sum(1 for _ in open(cleaned, encoding="utf-8")) - 1
add("impact正向:清洗表实算行数=日志零误杀", n_out == log["rows_out"] == 5,
    "%d vs %s" % (n_out, log.get("rows_out")))
bad_plan = {"rules": [{"id": "r", "action": "filter_range", "column": "nosuch", "min": 0, "max": 1}]}
rc, d = run("impact", dump("bad-plan.json", bad_plan), "--input", csvp,
            "--out", os.path.join(TMP, "no1.csv"), "--log", os.path.join(TMP, "no1.json"))
add("impact变异:规则列缺失必命中", rc == 1 and d.get("error_code") == "COLUMN_MISSING", str(d))
bad_plan2 = {"rules": [{"id": "r", "action": "filter_range", "column": "y", "min": 0, "max": 9}]}
rc, d = run("impact", dump("bad-plan2.json", bad_plan2), "--input", csvp,
            "--out", os.path.join(TMP, "no2.csv"), "--log", os.path.join(TMP, "no2.json"))
add("impact变异:类型不符不静默置零必命中", rc == 1 and d.get("error_code") == "TYPE_MISMATCH"
    and d.get("value") == "oops" and d.get("row") == 8, str(d))

# ---------------------------------------------------------------- stats（方向3）
spec = {"descriptive": ["x"], "group_by": "g",
        "tests": [{"kind": "welch_t", "value": "x"}], "alpha": 0.05}
rc, d = run("stats", dump("stats-spec.json", spec), "--csv", csvp)
add("stats正向:描述统计真算", rc == 0 and d["n"] == 7
    and abs(d["descriptive"]["x"]["mean"] - 160 / 6) < 1e-9
    and d["descriptive"]["x"]["n"] == 6, str(d)[:300])
# 独立复算 Welch t 与 F（bench 内独立公式）
t_entry = d["tests"][0]
ma, mb = 40 / 3, 120 / 3
va = ((10 - ma) ** 2 + (20 - ma) ** 2 + (10 - ma) ** 2) / 2
vb = ((30 - mb) ** 2 + (40 - mb) ** 2 + (50 - mb) ** 2) / 2
t_expected = (ma - mb) / ((va / 3 + vb / 3) ** 0.5)
add("stats正向:Welch t 独立复算一致", abs(t_entry["statistic"] - t_expected) < 1e-9
    and 0 < t_entry["p"] < 0.05 and "cohens_d" in t_entry["effect"], str(t_entry)[:300])
add("stats正向:前提校验含Levene/偏度/样本量", "levene_p" in t_entry["assumption_checks"]
    and "normality_proxy_skew_gt1" in t_entry["assumption_checks"]
    and t_entry["assumption_checks"]["min_group_n"] == 3, str(t_entry)[:400])

spec2 = {"descriptive": ["x"], "group_by": "g",
         "tests": [{"kind": "anova", "value": "x"}, {"kind": "welch_t", "value": "x"}]}
rc, d = run("stats", dump("stats-spec2.json", spec2), "--csv", csvp)
f_entry = d["tests"][0]
grand = 160 / 6
ssb = 3 * (40 / 3 - grand) ** 2 + 3 * (120 / 3 - grand) ** 2
ssw = 2 * va + 2 * vb
f_expected = (ssb / 1) / (ssw / 4)
add("stats正向:ANOVA F 独立复算+Bonferroni校正", rc == 0
    and abs(f_entry["statistic"] - f_expected) < 1e-9
    and abs(d["multiple_comparisons"]["bonferroni_alpha"] - 0.025) < 1e-12, str(d)[:300])

zerovar = text("zerovar.csv", "g,v\nA,5\nA,5\nB,7\nB,7\n")
rc, d = run("stats", dump("zv-spec.json", {"group_by": "g", "tests": [{"kind": "welch_t", "value": "v"}]}),
            "--csv", zerovar)
add("stats变异:零方差除零必命中", rc == 1 and d.get("error_code") == "DIVISION_BY_ZERO", str(d))
rc, d = run("stats", dump("ty-spec.json", {"descriptive": ["y"]}), "--csv", csvp)
add("stats变异:文本列当数值必命中", rc == 1 and d.get("error_code") == "TYPE_MISMATCH"
    and d.get("rows", [{}])[0].get("row") == 8, str(d))
rc, d = run("stats", dump("cm-spec.json", {"descriptive": ["ghost"]}), "--csv", csvp)
add("stats变异:统计列缺失必命中", rc == 1 and d.get("error_code") == "COLUMN_MISSING", str(d))
stats_p = dump("stats-good.json", json.loads(subprocess.run(
    [sys.executable, TOOL, "stats", dump("stats-spec.json", spec), "--csv", csvp],
    capture_output=True, text=True).stdout))

# ---------------------------------------------------------------- chart（方向4）
# 组均值（缺失行不计）：A=(10+20+10)/3=13.333…，B=40；sd A=5.7735…，sd B=10
fspec = {"figure_id": "fig1", "intent": "comparison", "chart_type": "box",
         "x": {"column": "g", "role": "categorical"},
         "y": {"column": "x", "role": "continuous"}, "group_by": "g",
         "aggregates": [{"column": "x", "op": "mean",
                         "expected": {"A": 40 / 3, "B": 40.0}}],
         "error": {"kind": "sd", "column": "x",
                   "expected": {"A": 5.773502691896257, "B": 10.0}}}
rc, d = run("chart", dump("fig-good.json", fspec), "--csv", csvp)
add("chart正向:选型合规且图值/误差回算零误杀", rc == 0
    and d.get("recomputed", {}).get("x.mean", {}).get("B") == 40.0, str(d)[:300])
bad = copy.deepcopy(fspec)
bad["chart_type"] = "scatter"
rc, d = run("chart", dump("fig-badtype.json", bad), "--csv", csvp)
add("chart变异:图型与数据形态不符必命中", rc == 1
    and d.get("error_code") == "CHART_TYPE_MISMATCH", str(d))
bad = copy.deepcopy(fspec)
bad["aggregates"][0]["expected"]["A"] = 15.0
rc, d = run("chart", dump("fig-badval.json", bad), "--csv", csvp)
add("chart变异:图值与底层数据不符必命中", rc == 1 and d.get("error_code") == "CHART_AUDIT_FAILED"
    and any(m["code"] == "CHART_VALUE_MISMATCH" for m in d.get("mismatches", [])), str(d)[:400])
bad = copy.deepcopy(fspec)
bad["error"]["expected"]["B"] = 9.0
rc, d = run("chart", dump("fig-baderr.json", bad), "--csv", csvp)
add("chart变异:误差表示不符必命中", rc == 1
    and any(m["code"] == "ERROR_BAR_MISMATCH" for m in d.get("mismatches", [])), str(d)[:400])
bad = copy.deepcopy(fspec)
bad["axis"] = {"y_min": 20.0, "y_max": 45.0}
rc, d = run("chart", dump("fig-badaxis.json", bad), "--csv", csvp)
add("chart变异:截断轴掩盖差异必命中", rc == 1
    and any(m["code"] == "AXIS_TRUNCATION" for m in d.get("mismatches", [])), str(d)[:400])

# ---------------------------------------------------------------- backfill（方向5）
tpl = text("report_tpl.md",
           "样本 {{n}} 行；x 均值 {{descriptive.x.mean}}；"
           "t 检验 p={{tests.0.p}}；版本口径见附录。\n")
rep = os.path.join(TMP, "report.md")
baudit = os.path.join(TMP, "backfill_audit.json")
rc, d = run("backfill", tpl, "--stats", stats_p, "--out", rep, "--audit", baudit)
rt = open(rep, encoding="utf-8").read()
add("backfill正向:槽位同源回填+哈希留痕零误杀", rc == 0 and "{{" not in rt
    and "7 行" in rt and d.get("n_filled") == 3
    and len(d["report"]["sha256"]) == 64 and len(d["stats_source"]["sha256"]) == 64, str(d)[:400])
bad_tpl = text("report_bad_tpl.md", "均值 {{descriptive.ghost.mean}}。\n")
rc, d = run("backfill", bad_tpl, "--stats", stats_p,
            "--out", os.path.join(TMP, "must-not-exist.md"),
            "--audit", os.path.join(TMP, "must-not-exist.json"))
add("backfill变异:槽位不可解析不产报告必命中", rc == 1
    and d.get("error_code") == "REPORT_SLOT_UNRESOLVED"
    and not os.path.exists(os.path.join(TMP, "must-not-exist.md")), str(d))

# ---------------------------------------------------------------- dbcheck
db = os.path.join(TMP, "lab.sqlite")
conn = sqlite3.connect(db)
conn.execute("CREATE TABLE runs (id INTEGER PRIMARY KEY, grp TEXT, val REAL)")
conn.executemany("INSERT INTO runs (grp, val) VALUES (?, ?)",
                 [("A", 1.1), ("A", 2.2), ("B", 3.3)])
conn.commit()
conn.close()
rc, d = run("dbcheck", db, "--query", "SELECT grp, COUNT(*), AVG(val) FROM runs GROUP BY grp")
add("dbcheck正向:只读聚合查询零误杀", rc == 0 and d.get("row_count") == 2
    and d.get("status") == "ok" and len(d["db"]["sha256"]) == 64, str(d)[:300])
rc, d = run("dbcheck", os.path.join(TMP, "ghost.sqlite"), "--query", "SELECT 1")
add("dbcheck变异:连接失败必命中", rc == 1 and d.get("error_code") == "DB_CONNECT_FAILED", str(d))
rc, d = run("dbcheck", db, "--query", "DELETE FROM runs")
add("dbcheck变异:非只读查询拒绝必命中", rc == 1 and d.get("error_code") == "QUERY_NOT_READONLY", str(d))
rc, d = run("dbcheck", db, "--query", "SELECT * FROM ghost_table")
add("dbcheck变异:缺表必命中", rc == 1 and d.get("error_code") == "DB_SCHEMA_ERROR", str(d))
rc, d = run("dbcheck", db, "--query", "SELECT * FROM runs WHERE grp = 'ZZZ'")
add("dbcheck正向:空结果与错误显式区分", rc == 0 and d.get("status") == "QUERY_EMPTY"
    and d.get("empty_result_note"), str(d)[:300])
perm_db = text("perm/secret.sqlite", open(db, "rb").read().decode("latin1"), "latin1")
os.chmod(perm_db, 0o000)
rc, d = run("dbcheck", perm_db, "--query", "SELECT 1", demote=True)
add("dbcheck变异:权限不足必命中", rc == 1 and d.get("error_code") == "PERMISSION_DENIED", str(d))
os.chmod(perm_db, 0o644)

# ---------------------------------------------------------------- pipeline 五段闭环
profile_p = os.path.join(TMP, "profile.json")
subprocess.run([sys.executable, TOOL, "profile", csvp],
               stdout=open(profile_p, "w"), check=True)
fig_audit_p = os.path.join(TMP, "fig_audit.json")
subprocess.run([sys.executable, TOOL, "chart", dump("fig-good2.json", fspec), "--csv", csvp],
               stdout=open(fig_audit_p, "w"), check=True)
# 闭环口径：stats 消费清洗表（而非原始表），行血缘单调不增
stats_pipe_p = os.path.join(TMP, "stats_pipe.json")
subprocess.run([sys.executable, TOOL, "stats", dump("stats-spec.json", spec),
                "--csv", cleaned],
               stdout=open(stats_pipe_p, "w"), check=True)
manifest = {"case_id": "c-demo", "external_inputs": [csvp, tpl],
            "stages": [
                {"name": "import", "inputs": [csvp],
                 "artifacts": [{"path": profile_p, "sha256": sha(profile_p)}]},
                {"name": "clean", "inputs": [csvp],
                 "artifacts": [{"path": cleaned, "sha256": sha(cleaned)},
                               {"path": logp, "sha256": sha(logp)}]},
                {"name": "stats", "inputs": [cleaned],
                 "artifacts": [{"path": stats_pipe_p, "sha256": sha(stats_pipe_p)}]},
                {"name": "visualize", "inputs": [cleaned, stats_pipe_p],
                 "artifacts": [{"path": fig_audit_p, "sha256": sha(fig_audit_p)}]},
                {"name": "report", "inputs": [stats_pipe_p, fig_audit_p, tpl],
                 "artifacts": [{"path": rep, "sha256": sha(rep)},
                               {"path": baudit, "sha256": sha(baudit)}]}],
            "lineage_rows": {"import": 7, "clean": 5, "stats": 5}}
man_p = dump("manifest.json", manifest)
rc, d = run("pipeline", man_p)
add("pipeline正向:五段哈希链闭环零误杀", rc == 0 and d.get("closed")
    and d.get("artifacts_verified") == 7, str(d)[:300])
bad = copy.deepcopy(manifest)
bad["stages"][2]["artifacts"][0]["sha256"] = "0" * 64
rc, d = run("pipeline", dump("manifest-badhash.json", bad))
add("pipeline变异:产物哈希造假必命中", rc == 1
    and any(e["code"] == "HASH_MISMATCH" for e in d.get("errors", [])), str(d)[:300])
bad = copy.deepcopy(manifest)
bad["stages"][4]["inputs"].append(os.path.join(TMP, "untracked.csv"))
rc, d = run("pipeline", dump("manifest-broken.json", bad))
add("pipeline变异:链路断裂必命中", rc == 1
    and any(e["code"] == "CHAIN_BROKEN" for e in d.get("errors", [])), str(d)[:300])
bad = copy.deepcopy(manifest)
bad["stages"] = [bad["stages"][1]] + [bad["stages"][0]] + bad["stages"][2:]
rc, d = run("pipeline", dump("manifest-badorder.json", bad))
add("pipeline变异:阶段顺序错误必命中", rc == 1 and d.get("error_code") == "STAGE_ORDER_INVALID", str(d))

# ---------------------------------------------------------------- schema / audit / gain
RESULT = {"case_id": "c-demo", "status": "issues",
          "questions": [{"id": "Q1", "answer": "x 均值 26.67，A/B 组 Welch t p=0.0248",
                         "evidence": [{"locator": "%s:descriptive.x.mean" % stats_p,
                                       "quote": "\"mean\""},
                                      "%s:line 2" % csvp,
                                      "%s:x" % csvp]}],
          "aggregates": [{"column": "x", "op": "mean", "value": 160 / 6, "group_by": None},
                         {"column": "x", "op": "n", "value": 6, "group_by": None}],
          "lineage": {"snapshot": "snap-demo",
                      "inputs": [{"path": csvp, "sha256": sha(csvp)}]},
          "run": {"tool_version": "1.0.0", "python_version": "3.12.4",
                  "started_at": "2026-12-04T00:00:00Z"},
          "gain": {"measured_by": "python3 scripts/pipeline_tool.py gain baseline.json result.json",
                   "baseline_accuracy": None, "skill_accuracy": None},
          "quality_summary": {"n_analyzed": 7},
          "artifacts": [{"path": rep, "sha256": sha(rep), "type": "report"}],
          "sources": [csvp], "uncertainty": ["y 列含非数值文本，未纳入统计"],
          "unchecked": [], "change_log": []}
rc, d = run("schema", dump("result-good.json", RESULT))
add("schema正向:契约合规零误杀", rc == 0 and d.get("ok"), str(d))
bad = copy.deepcopy(RESULT)
bad.pop("lineage")
rc, d = run("schema", dump("result-nolin.json", bad))
add("schema变异:缺lineage必命中", rc == 1
    and any("lineage" in e for e in d.get("errors", [])), str(d))

rc, d = run("audit", dump("result-good.json", RESULT), "--stats", stats_p)
add("audit正向:哈希/evidence/同源复算全过零误杀", rc == 0 and d.get("ok"), str(d)[:400])
bad = copy.deepcopy(RESULT)
bad["questions"][0]["evidence"][0]["quote"] = "不存在的话"
rc, d = run("audit", dump("result-badquote.json", bad), "--stats", stats_p)
add("audit变异:引文未逐字回原文必命中", rc == 1
    and any(e["code"] == "EVIDENCE_QUOTE_MISMATCH" for e in d.get("errors", [])), str(d)[:400])
bad = copy.deepcopy(RESULT)
bad["questions"][0]["evidence"].append("ghost.csv:line 1")
rc, d = run("audit", dump("result-badfile.json", bad), "--stats", stats_p)
add("audit变异:evidence指向不存在文件必命中", rc == 1
    and any(e["code"] == "EVIDENCE_FILE_NOT_FOUND" for e in d.get("errors", [])), str(d)[:400])
bad = copy.deepcopy(RESULT)
bad["questions"][0]["evidence"][1] = "%s:line 99" % csvp
rc, d = run("audit", dump("result-badline.json", bad), "--stats", stats_p)
add("audit变异:行号越界必命中", rc == 1
    and any(e["code"] == "EVIDENCE_LINE_OUT_OF_RANGE" for e in d.get("errors", [])), str(d)[:400])
bad = copy.deepcopy(RESULT)
bad["lineage"]["inputs"][0]["sha256"] = "0" * 64
rc, d = run("audit", dump("result-badhash.json", bad), "--stats", stats_p)
add("audit变异:输入哈希造假必命中", rc == 1
    and any(e["code"] == "INPUT_HASH_MISMATCH" for e in d.get("errors", [])), str(d)[:400])
bad = copy.deepcopy(RESULT)
bad["aggregates"][0]["value"] = 25.0
rc, d = run("audit", dump("result-badagg.json", bad), "--stats", stats_p)
add("audit变异:聚合值与stats不符必命中", rc == 1
    and any(e["code"] == "RESULT_STATS_MISMATCH" for e in d.get("errors", [])), str(d)[:400])
bad = copy.deepcopy(RESULT)
bad["status"] = "ok"
bad["unchecked"] = ["y 列类型待定"]
rc, d = run("audit", dump("result-badstatus.json", bad), "--stats", stats_p)
add("audit变异:状态与unchecked矛盾必命中", rc == 1
    and any(e["code"] == "STATUS_INCONSISTENT" for e in d.get("errors", [])), str(d)[:400])

baseline = copy.deepcopy(RESULT)
baseline["gain"] = {"measured_by": "manual", "accuracy": 0.55}
skill_r = copy.deepcopy(RESULT)
skill_r["gain"] = {"measured_by": "python3 scripts/pipeline_tool.py gain b s", "accuracy": 0.9}
rc, d = run("gain", dump("baseline.json", baseline), dump("skill.json", skill_r))
add("gain正向:同输入对照算增量零误杀", rc == 0 and d.get("fair", {}).get("same_snapshot")
    and d["metrics"]["gain.accuracy"]["delta"] == 0.35
    and d["result_gain_block"]["measured_by"], str(d)[:300])
bad_skill = copy.deepcopy(skill_r)
bad_skill["lineage"]["snapshot"] = "snap-other"
bad_skill["lineage"]["inputs"][0]["sha256"] = "f" * 64
rc, d = run("gain", dump("baseline2.json", baseline), dump("skill-bad.json", bad_skill))
add("gain变异:不同输入拒绝比较必命中", rc == 1 and d.get("error_code") == "GAIN_UNFAIR_COMPARISON", str(d))

# ---------------------------------------------------------------- 汇总
ok = sum(1 for _, c, _ in checks if c)
for name, cond, detail in checks:
    print(("PASS" if cond else "FAIL"), name, ("| " + detail if not cond else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
