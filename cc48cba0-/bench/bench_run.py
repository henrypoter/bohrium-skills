#!/usr/bin/env python3
"""evidence-citation-workbench bench：正向零误杀 + 变异必命中；纯标准库 + 临时合成语料。

题面判据 -> 机检映射：
  逐字引文回原文  -> verify(QUOTE_NOT_FOUND/QUOTE_NOT_AT_LOCATOR/SOURCE_CHANGED)
  定位到句或字段  -> locate(行号+小节+表格字段) / extract(locator)
  真算不编造      -> calc(Decimal/UNIT_MIXED/VALUE_NOT_NUMERIC) + VALUE_NOT_IN_QUOTE
  闭环跑通        -> run(exit_code + schema_self_check) / schema
  使用增益对照    -> gain(同快照公平性 + delta + 净收益)
"""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "cite_tool.py")
TMP = tempfile.mkdtemp(prefix="cite-bench-")
checks = []


def run(*args):
    r = subprocess.run([sys.executable, TOOL, *map(str, args)], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:400], "stderr": r.stderr[:400]}


def text(name, content, sub=""):
    d = os.path.join(TMP, sub) if sub else TMP
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8", newline="") as fh:
        fh.write(content)
    return p


def dump(name, obj, sub=""):
    d = os.path.join(TMP, sub) if sub else TMP
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    return p


def add(name, condition, detail=""):
    checks.append((name, bool(condition), detail))


PAPER_A = """# Paper A: Distillation for Compact QA Models

## 2 Results

| Model | Params (M) | Accuracy (%) |
| --- | --- | --- |
| Base-7B | 7000 | 81.4 |
| Ours-1B | 1000 | 78.9 |

Training used 8 GPUs for 3 days.
"""
PAPER_B = """# Paper B: Retrieval-Augmented Review Screening

## 3 Evaluation

| Dataset | Accuracy (%) |
| --- | --- |
| LitRev-50 | 87.3 |

The screened corpus contains 312 papers in total.
"""
TRANSCRIPT = """# Interview Transcript I-03

## Session 2

The annotation round took 45 minutes per interview on average.

Interrater agreement reached 0.81 Cohen's kappa before adjudication.
"""
CLAIMS = {"spec_version": "claims-1", "case_id": "demo-review", "claims": [
    {"id": "c1", "paper": "paper_a.txt", "metric": "accuracy", "value": "78.9", "unit": "%",
     "quote": "| Ours-1B | 1000 | 78.9 |"},
    {"id": "c2", "paper": "paper_b.txt", "metric": "accuracy", "value": "87.3", "unit": "%",
     "quote": "| LitRev-50 | 87.3 |"},
    {"id": "c3", "paper": "transcript_i03.txt", "metric": "annotation_minutes", "value": "45",
     "unit": "minutes", "quote": "The annotation round took 45 minutes per interview on average."}]}
DRAFT = ("Our compact model reaches 78.9 % accuracy [@c1: 78.9], close to baseline 87.3 % [@c2: 87.3].\n"
         "Transcript annotation cost 45 minutes per session [@c3: 45].\n")

CORPUS = os.path.join(TMP, "corpus")
os.makedirs(CORPUS)
text("paper_a.txt", PAPER_A, "corpus")
text("paper_b.txt", PAPER_B, "corpus")
text("transcript_i03.txt", TRANSCRIPT, "corpus")
claims_p = dump("claims.json", CLAIMS)


def find_line(relpath, quote):
    with open(os.path.join(CORPUS, relpath), encoding="utf-8") as fh:
        t = fh.read()
    return t.count("\n", 0, t.find(quote)) + 1


# ---------------- extract：正向零误杀 + 四道闸变异 ----------------
tab_p = os.path.join(TMP, "compare_table.json")
rc, d = run("extract", claims_p, "--corpus", CORPUS, "--out", tab_p)
with open(tab_p, encoding="utf-8") as fh:
    TAB = json.load(fh)
add("extract正向:3条目入表且定位到行", rc == 0 and len(TAB["entries"]) == 3
    and TAB["entries"][0]["locator"]["line"] == find_line("paper_a.txt", "| Ours-1B | 1000 | 78.9 |")
    and TAB["entries"][0]["locator"]["field"] == "Accuracy (%)"
    and len(TAB["corpus_snapshot"]) == 64, str(d))

bad = copy.deepcopy(CLAIMS); bad["claims"][0]["quote"] = "no such sentence anywhere"
ghost_out = os.path.join(TMP, "must-not-exist.json")
rc, d = run("extract", dump("bad1.json", bad), "--corpus", CORPUS, "--out", ghost_out)
add("extract变异:引文不在原文必命中且不落盘", rc == 1
    and any(e["code"] == "QUOTE_NOT_FOUND" for e in d.get("errors", []))
    and not os.path.exists(ghost_out), str(d))

bad = copy.deepcopy(CLAIMS); bad["claims"][0]["value"] = "79.8"
rc, d = run("extract", dump("bad2.json", bad), "--corpus", CORPUS, "--out", ghost_out)
add("extract变异:数值不在引文内必命中(防编造)", rc == 1
    and any(e["code"] == "VALUE_NOT_IN_QUOTE" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(CLAIMS); bad["claims"][0]["unit"] = "mg/L"
rc, d = run("extract", dump("bad3.json", bad), "--corpus", CORPUS, "--out", ghost_out)
add("extract变异:单位不在上下文必命中", rc == 1
    and any(e["code"] == "UNIT_NOT_IN_CONTEXT" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(CLAIMS); bad["claims"][0]["paper"] = "ghost.txt"
rc, d = run("extract", dump("bad4.json", bad), "--corpus", CORPUS, "--out", ghost_out)
add("extract变异:来源文件缺失必命中", rc == 1
    and any(e["code"] == "ENTRY_SOURCE_MISSING" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(CLAIMS); del bad["claims"][0]["quote"]
rc, d = run("extract", dump("bad5.json", bad), "--corpus", CORPUS, "--out", ghost_out)
add("extract变异:claim缺字段必命中", rc == 1
    and any(e["code"] == "CLAIM_FIELD_MISSING" for e in d.get("errors", [])), str(d))

# ---------------- verify：正向零误杀 + 回原文核对变异 ----------------
rc, d = run("verify", tab_p)
add("verify正向:全部条目回原文通过", rc == 0 and d.get("verified") == 3 and d.get("all_passed"), str(d))

bad = copy.deepcopy(TAB); bad["entries"][0]["locator"]["line"] = 1
rc, d = run("verify", dump("v1.json", bad))
add("verify变异:定位行号漂移必命中", rc == 1
    and any(e["code"] == "QUOTE_NOT_AT_LOCATOR" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(TAB); bad["entries"][0]["quote"] = "| Ours-1B | 1000 | 79.8 |"
rc, d = run("verify", dump("v2.json", bad))
add("verify变异:逐字引文被改写必命中", rc == 1
    and any(e["code"] == "QUOTE_NOT_FOUND" for e in d.get("errors", [])), str(d))

corpus2 = os.path.join(TMP, "corpus2")
shutil.copytree(CORPUS, corpus2)
with open(os.path.join(corpus2, "paper_a.txt"), "a", encoding="utf-8") as fh:
    fh.write("\nPost-hoc correction appended.\n")
rc, d = run("verify", tab_p, "--corpus", corpus2)
add("verify变异:原文抽取后被改必命中(SOURCE_CHANGED)", rc == 1
    and any(e["code"] == "SOURCE_CHANGED" for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(TAB); bad["entries"][2]["value"] = "46"
rc, d = run("verify", dump("v3.json", bad))
add("verify变异:编造数值必命中", rc == 1
    and any(e["code"] == "VALUE_NOT_IN_QUOTE" for e in d.get("errors", [])), str(d))

corpus3 = os.path.join(TMP, "corpus3")
shutil.copytree(CORPUS, corpus3)
os.remove(os.path.join(corpus3, "transcript_i03.txt"))
rc, d = run("verify", tab_p, "--corpus", corpus3)
add("verify变异:来源文件丢失必命中", rc == 1
    and any(e["code"] == "ENTRY_SOURCE_MISSING" for e in d.get("errors", [])), str(d))

# ---------------- calc：真算不编造 ----------------
rc, d = run("calc", tab_p, "--metric", "accuracy", "--op", "mean")
add("calc正向:mean真算且单位一致", rc == 0 and d.get("value") == "83.1" and d.get("unit") == "%"
    and d.get("n") == 2 and d.get("formula") == "mean(78.9,87.3)", str(d))

bad = copy.deepcopy(TAB); bad["entries"][1]["unit"] = "pp"
rc, d = run("calc", dump("c1.json", bad), "--metric", "accuracy", "--op", "mean")
add("calc变异:混合单位必命中不猜比例", rc == 1 and d.get("error_code") == "UNIT_MIXED", str(d))

bad = copy.deepcopy(TAB); bad["entries"][0]["value"] = "high"
rc, d = run("calc", dump("c2.json", bad), "--metric", "accuracy", "--op", "mean")
add("calc变异:非数值必命中不静默置零", rc == 1 and d.get("error_code") == "VALUE_NOT_NUMERIC", str(d))

rc, d = run("calc", tab_p, "--metric", "nosuch", "--op", "mean")
add("calc变异:无此指标必命中", rc == 1 and d.get("error_code") == "METRIC_NOT_FOUND", str(d))

# ---------------- locate：定位到句或字段 ----------------
rc, d = run("locate", os.path.join(CORPUS, "paper_a.txt"),
            "--quote", "| Ours-1B | 1000 | 78.9 |", "--value", "78.9")
occ = (d.get("occurrences") or [{}])[0]
add("locate正向:行号+小节+表格字段", rc == 0 and occ.get("line") == find_line("paper_a.txt", "| Ours-1B | 1000 | 78.9 |")
    and "Results" in occ.get("section", "") and occ.get("field") == "Accuracy (%)", str(d))

rc, d = run("locate", os.path.join(CORPUS, "paper_a.txt"), "--quote", "imaginary result 99.9")
add("locate变异:引文不存在必命中", rc == 1 and d.get("error_code") == "QUOTE_NOT_FOUND", str(d))

# ---------------- draft：写作闭环 ----------------
draft_p = text("draft.md", DRAFT)
rc, d = run("draft", draft_p, tab_p)
add("draft正向:三处引用对账通过且返回原处定位", rc == 0 and d.get("all_matched")
    and len(d.get("checks", [])) == 3
    and d["backcheck"][0]["locator"]["line"] == find_line("paper_a.txt", "| Ours-1B | 1000 | 78.9 |")
    and d["backcheck"][0]["quote"] == "| Ours-1B | 1000 | 78.9 |", str(d))

rc, d = run("draft", text("draft-bad1.md", DRAFT.replace("[@c1: 78.9]", "[@c1: 79.8]")), tab_p)
add("draft变异:正文数值与表不符必命中", rc == 1
    and any(e["code"] == "DRAFT_VALUE_MISMATCH" and e.get("claimed") == "79.8" for e in d.get("errors", [])), str(d))

rc, d = run("draft", text("draft-bad2.md", "Value 78.9 % [@c99: 78.9].\n"), tab_p)
add("draft变异:引用不存在条目必命中", rc == 1
    and any(e["code"] == "DRAFT_ENTRY_UNKNOWN" for e in d.get("errors", [])), str(d))

rc, d = run("draft", text("draft-bad3.md", "Our model reaches 78.9 accuracy [@c1: 78.9].\n"), tab_p)
add("draft变异:正文漏写单位必命中", rc == 1
    and any(e["code"] == "DRAFT_UNIT_MISSING" for e in d.get("errors", [])), str(d))

# ---------------- run：闭环跑通 ----------------
OUT = os.path.join(TMP, "out")
rc, d = run("run", claims_p, "--corpus", CORPUS, "--out", OUT,
            "--case-id", "demo-review", "--calc", "accuracy:mean")
res_p = os.path.join(OUT, "result.json")
with open(res_p, encoding="utf-8") as fh:
    RES = json.load(fh)
add("run正向:闭环跑通且自检过", rc == 0 and RES.get("status") == "ok"
    and RES["verification"]["all_passed"] and RES["closed_loop"]["exit_code"] == 0
    and RES["schema_self_check"]["ok"] and RES["calculations"][0]["value"] == "83.1", str(d))

bad = copy.deepcopy(CLAIMS); bad["claims"][0]["quote"] = "totally fabricated quote"
OUT2 = os.path.join(TMP, "out2")
rc, d = run("run", dump("bad-run.json", bad), "--corpus", CORPUS, "--out", OUT2)
add("run变异:坏引文闭环失败且诚实failed", rc == 1 and d.get("status") == "failed"
    and not os.path.exists(os.path.join(OUT2, "compare_table.json")), str(d))

# ---------------- schema：交付契约 ----------------
rc, d = run("schema", res_p)
add("schema正向:合规零误杀", rc == 0 and d.get("ok"), str(d))

bad = copy.deepcopy(RES); del bad["verification"]
rc, d = run("schema", dump("s1.json", bad))
add("schema变异:缺verification块必命中", rc == 1
    and any(e.get("field") == "verification" for e in d.get("errors", [])), str(d))

bad_tab = copy.deepcopy(TAB); del bad_tab["entries"][0]["source_sha256"]
bt_p = dump("compare_table.json", bad_tab, "s2")
bad = copy.deepcopy(RES); bad["comparison_table"]["path"] = bt_p
bad["comparison_table"]["sha256"] = __import__("hashlib").sha256(open(bt_p, "rb").read()).hexdigest()
rc, d = run("schema", dump("s2.json", bad))
add("schema变异:条目缺source_sha256必命中", rc == 1
    and any(e.get("code") == "TABLE_ENTRY_FIELD_MISSING" and e.get("field") == "source_sha256"
            for e in d.get("errors", [])), str(d))

bad = copy.deepcopy(RES); bad["comparison_table"]["sha256"] = "0" * 64
rc, d = run("schema", dump("s3.json", bad))
add("schema变异:比较表哈希造假必命中", rc == 1
    and any(e.get("code") == "TABLE_HASH_MISMATCH" for e in d.get("errors", [])), str(d))

# ---------------- gain：同输入同权限对照 ----------------
snap = TAB["corpus_snapshot"]
BASE = {"case_id": "demo-review", "lineage": {"corpus_snapshot": snap},
        "gain": {"metrics": {"verified_citation_rate": 0.4, "fabricated_citations": 2,
                             "manual_minutes": 180, "setup_minutes": 0}}}
SKILLR = copy.deepcopy(RES)
SKILLR["gain"]["metrics"].update({"manual_minutes": 35, "setup_minutes": 20})
rc, d = run("gain", dump("g-base.json", BASE), dump("g-skill.json", SKILLR))
add("gain正向:同快照对照算增量与净收益", rc == 0 and d.get("fair", {}).get("same_corpus_snapshot")
    and d["metrics"]["verified_citation_rate"]["delta"] == 0.6
    and d["metrics"]["fabricated_citations"]["delta"] == -2
    and d.get("net_minutes_saved_after_setup") == 125
    and "cite_tool.py gain" in d["result_gain_block"]["measured_by"], str(d))

bad = copy.deepcopy(SKILLR); bad["lineage"]["corpus_snapshot"] = "f" * 64
rc, d = run("gain", dump("g-base2.json", BASE), dump("g-bad.json", bad))
add("gain变异:不同输入拒绝比较", rc == 1 and d.get("error") == "GAIN_UNFAIR_COMPARISON", str(d))

ok = sum(1 for _, c, _ in checks if c)
for name, condition, detail in checks:
    print(("PASS" if condition else "FAIL"), name, ("| " + detail if not condition else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
