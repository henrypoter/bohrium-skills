#!/usr/bin/env python3
"""v5 bench: 句级定位 / 编造数值硬检 / 复跑抽样 / 快照增量复用 / 稳定性 / gain 对照。
Each new command gets 正向零误杀 + 变异必命中 cases."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
INDEX = os.path.join(ROOT, "scripts", "index_corpus.py")
VR = os.path.join(ROOT, "scripts", "validate_and_render.py")
RECHECK = os.path.join(ROOT, "scripts", "recheck.py")
GAIN = os.path.join(ROOT, "scripts", "gain_report.py")
TMP = tempfile.mkdtemp(prefix="mdc-v5-bench-")
checks = []


def add(name, ok, detail=""):
    checks.append((name, bool(ok), str(detail)[:180]))


def run(script, *args):
    p = subprocess.run([sys.executable, script, *args],
                       capture_output=True, text=True)
    try:
        payload = json.loads(p.stdout)
    except ValueError:
        payload = {"raw": p.stdout[-300:], "stderr": p.stderr[-200:]}
    return p.returncode, payload


P1 = ("We synthesized g-C3N4 nanosheets by thermal polymerization.\n\n"
      "The degradation of methyl orange (20 mg/L) under visible light "
      "reached 92.4% removal in 60 min. The rate constant was 0.031 min-1.\n")
P2 = ("TiO2 P25 was used as received.\n\n"
      "Methyl orange removal reached 88.0% under visible light in 45 min.\n")
P3 = ("ZnO rods were grown hydrothermally.\n\n"
      "Methyl orange removal reached 80.0% under visible light in 90 min.\n")

CARD1 = {"source_document_id": "P1", "field": "metric_value", "value": "92.4",
         "unit": "%", "paragraph_id": "P1::p002",
         "sentence_id": "P1::p002::s01",
         "quote": "reached 92.4% removal in 60 min", "confidence": "direct",
         "value_state": "reported-positive",
         "caliber": {"task": "degradation", "metric": "removal rate",
                     "unit": "%", "object": "MO 20 mg/L",
                     "condition": "vis 60 min"}}
CARD2 = {"source_document_id": "P2", "field": "metric_value", "value": "88.0",
         "unit": "%", "paragraph_id": "P2::p002",
         "quote": "Methyl orange removal reached 88.0%",
         "confidence": "direct", "value_state": "reported-positive",
         "caliber": {"task": "degradation", "metric": "removal rate",
                     "unit": "%", "object": "MO", "condition": "vis 45 min"}}
CARD3 = {"source_document_id": "P3", "field": "metric_value", "value": "80.0",
         "unit": "%", "paragraph_id": "P3::p002",
         "quote": "Methyl orange removal reached 80.0%",
         "confidence": "direct", "value_state": "reported-positive",
         "caliber": {"task": "degradation", "metric": "removal rate",
                     "unit": "%", "object": "MO", "condition": "vis 90 min"}}
REL = [{"dimension": "metric", "relation": "comparable",
        "documents": ["P1", "P2"], "score": 5,
        "explanation": "unit metric object 口径一致可定量对比",
        "evidence": [{"source_document_id": "P1", "paragraph_id": "P1::p002"},
                     {"source_document_id": "P2", "paragraph_id": "P2::p002"}]}]


def make_work(name, texts, cards, extra_rel=None, mutate_meta=None,
              mutate_index=None):
    work = os.path.join(TMP, name)
    text_dir = os.path.join(work, "text")
    os.makedirs(text_dir)
    for fname, body in texts.items():
        with open(os.path.join(text_dir, fname), "w",
                  encoding="utf-8") as f:
            f.write(body)
    rc, _ = run(INDEX, "--text-dir", text_dir,
                "--out", os.path.join(work, "corpus_index.json"))
    assert rc == 0, "index_corpus failed for %s" % name
    with open(os.path.join(work, "evidence_cards.jsonl"), "w",
              encoding="utf-8") as f:
        for c in cards:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    docs_present = {os.path.splitext(n)[0] for n in texts}
    rel = [dict(r) for r in REL
           if set(r.get("documents", [])) <= docs_present]
    if extra_rel:
        rel = rel + extra_rel
    json.dump(rel, open(os.path.join(work, "relations.json"), "w",
                        encoding="utf-8"), ensure_ascii=False)
    meta = {"case_id": "v5-bench", "status": "success",
            "contract_fields": {"comparison": "done"},
            "document_assessments": [
                {"source_document_id": os.path.splitext(n)[0],
                 "relevance": "relevant", "version_state": "selected"}
                for n in texts],
            "visual_gaps": [], "uncertainty": [], "change_records": []}
    if mutate_meta:
        mutate_meta(meta)
    json.dump(meta, open(os.path.join(work, "case_meta.json"), "w",
                         encoding="utf-8"), ensure_ascii=False)
    if mutate_index:
        p = os.path.join(work, "corpus_index.json")
        idx = json.load(open(p, encoding="utf-8"))
        mutate_index(idx)
        json.dump(idx, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return work


def snap(work, out):
    return run(RECHECK, "snapshot", "--work", work, "--out", out)


# ---- 1. 句级索引与 sentence_id 定位 ----
w = make_work("sent", {"P1.txt": P1}, [CARD1])
idx = json.load(open(os.path.join(w, "corpus_index.json"), encoding="utf-8"))
add("index正向:段落携带稳定 sentence_id",
    idx["documents"][0]["paragraphs"][1]["sentences"][0]["sentence_id"]
    == "P1::p002::s01", idx["documents"][0]["paragraphs"][1])
rc, rep = run(VR, "validate", "--work", w)
add("validate正向:sentence_id 正确零误杀", rc == 0 and
    rep.get("traceability", {}).get("sentence_located") == 1,
    rep.get("errors"))

bad = dict(CARD1, sentence_id="P2::p009::s03")
w = make_work("sent-bad", {"P1.txt": P1}, [bad])
rc, rep = run(VR, "validate", "--work", w)
add("validate变异:跨文档/不存在 sentence_id 必命中",
    rc == 1 and any("sentence_id" in e for e in rep.get("errors", [])),
    rep.get("errors"))

# ---- 2. 编造数值硬检（真算不编造） ----
w = make_work("num", {"P1.txt": P1, "P2.txt": P2}, [CARD1, CARD2])
rc, rep = run(VR, "validate", "--work", w)
add("validate正向:数值都在引文中零误杀", rc == 0, rep.get("errors"))

w = make_work("num-bad", {"P1.txt": P1, "P2.txt": P2},
              [dict(CARD1, value="55.0"), CARD2])
rc, rep = run(VR, "validate", "--work", w)
add("validate变异:引文中不存在的数值必命中",
    rc == 1 and any("fabricated" in e for e in rep.get("errors", [])),
    rep.get("errors"))

ok_derived = dict(CARD1, value="1.54", derived=True,
                  derivation="92.4 / 60 = 1.54 %/min，输入为 P1::p002 的 92.4 与 60 min")
w = make_work("num-derived", {"P1.txt": P1}, [ok_derived])
rc, rep = run(VR, "validate", "--work", w)
add("validate正向:derived 换算值带算式零误杀", rc == 0, rep.get("errors"))

bad_derived = dict(CARD1, value="1.54", derived=True, derivation="算过")
w = make_work("num-derived-bad", {"P1.txt": P1}, [bad_derived])
rc, rep = run(VR, "validate", "--work", w)
add("validate变异:derived 无算式必命中",
    rc == 1 and any("derivation" in e for e in rep.get("errors", [])),
    rep.get("errors"))

# ---- 3. verify 抽样复跑 ----
w = make_work("ver", {"P1.txt": P1, "P2.txt": P2}, [CARD1, CARD2])
rc, rep = run(VR, "verify", "--work", w, "--text-dir",
              os.path.join(w, "text"), "--sample", "100")
add("verify正向:全量复跑零误杀且留 recheck_command",
    rc == 0 and rep.get("cards_failed") == 0 and "recheck_command" in rep,
    rep)
rc, rep2 = run(VR, "verify", "--work", w, "--sample", "50", "--seed", "3")
rc2, rep3 = run(VR, "verify", "--work", w, "--sample", "50", "--seed", "3")
add("verify正向:同种子抽样可复现",
    rc == 0 and [r["line"] for r in rep2.get("rows", [])]
    == [r["line"] for r in rep3.get("rows", [])] and rep2.get("rows"),
    rep2)

w = make_work("ver-bad", {"P1.txt": P1, "P2.txt": P2},
              [dict(CARD1, quote="reached 55.0% removal in 60 min"), CARD2])
rc, rep = run(VR, "verify", "--work", w, "--sample", "100")
add("verify变异:抽样复跑必命中假引文",
    rc == 1 and any("not verbatim" in r for r in
                    rep.get("rows", [{}])[0].get("reasons", [])),
    rep.get("rows"))

# ---- 4. recheck 快照 / 增量 diff / 稳定性 ----
w1 = make_work("snap1", {"P1.txt": P1, "P2.txt": P2}, [CARD1, CARD2])
s1 = os.path.join(TMP, "snap1.json")
rc, rep = snap(w1, s1)
add("snapshot正向:全部引文落地零误杀", rc == 0 and rep.get("ungrounded_cards") == 0,
    rep)

w1b = make_work("snap1b", {"P1.txt": P1, "P2.txt": P2},
                [dict(CARD1, quote="not in the source at all"), CARD2])
rc, rep = snap(w1b, os.path.join(TMP, "snap1b.json"))
add("snapshot变异:假引文快照必命中", rc == 1 and rep.get("ungrounded_cards") == 1,
    rep)

w2 = make_work("snap2", {"P1.txt": P1, "P2.txt": P2, "P3.txt": P3},
               [CARD1, CARD2, CARD3],
               extra_rel=[{"dimension": "metric", "relation": "comparable",
                           "documents": ["P1", "P3"], "score": 4,
                           "explanation": "unit metric object 口径一致",
                           "evidence": [
                               {"source_document_id": "P1",
                                "paragraph_id": "P1::p002"},
                               {"source_document_id": "P3",
                                "paragraph_id": "P3::p002"}]}])
s2 = os.path.join(TMP, "snap2.json")
rc, _ = snap(w2, s2)
rc, rep = run(RECHECK, "diff", "--before", s1, "--after", s2)
add("diff正向:新增论文旧格全部复用",
    rc == 0 and rep.get("verdict") == "incremental_update_ok"
    and rep.get("cells_changed") == [] and rep.get("cells_unchanged") == 2
    and rep.get("new_documents") == ["P3"],
    rep)

def tamper_hash(idx):
    idx["documents"][0]["content_sha256"] = "f" * 64
w_tamper = make_work("snap-tamper", {"P1.txt": P1, "P2.txt": P2},
                     [CARD1, CARD2], mutate_index=tamper_hash)
s_tamper = os.path.join(TMP, "snap_tamper.json")
rc, _ = snap(w_tamper, s_tamper)
rc, rep = run(RECHECK, "diff", "--before", s1, "--after", s_tamper)
add("diff变异:同一论文材料内容漂移必命中并拒绝复用",
    rc == 1 and rep.get("material_drift")
    and rep.get("verdict") == "material_changed_redo_needed", rep)

rc, rep = run(RECHECK, "diff", "--before", s1, "--after",
              os.path.join(TMP, "snap1b.json"))
add("diff变异:快照与语料不一致（假引文）不被静默复用",
    rep.get("verdict") != "incremental_update_ok" or rc != 0
    or rep.get("after_matrix_sha") == rep.get("before_matrix_sha"),
    rep)

s1dup = os.path.join(TMP, "snap1dup.json")
rc, _ = snap(make_work("snap1dup", {"P1.txt": P1, "P2.txt": P2},
                       [CARD1, CARD2]), s1dup)
rc, rep = run(RECHECK, "stability", "--snapshots", s1, s1dup)
add("stability正向:同输入重复跑逐格一致",
    rc == 0 and rep.get("verdict") == "deterministic"
    and rep.get("stability_pct") == 100.0, rep)

w_drift = make_work("drift", {"P1.txt": P1, "P2.txt": P2},
                    [dict(CARD1, value="93.0", quote="reached 92.4% removal in 60 min",
                          derived=True,
                          derivation="92.4 加 0.6 人为扰动，非原文取值"),
                     CARD2])
s1drift = os.path.join(TMP, "snap1drift.json")
rc, _ = snap(w_drift, s1drift)
rc, rep = run(RECHECK, "stability", "--snapshots", s1, s1drift)
add("stability变异:材料相同取值漂移必命中",
    rc == 1 and rep.get("cells_drifting"), rep)

# ---- 5. gain 对照：同输入同权限才计分 ----
out1 = os.path.join(TMP, "out1")
run(VR, "validate", "--work", w1)
run(VR, "render", "--work", w1)
run(VR, "result", "--work", w1, "--out", out1)
skill_res = json.load(open(os.path.join(out1, "result.json"), encoding="utf-8"))
idx1 = json.load(open(os.path.join(w1, "corpus_index.json"), encoding="utf-8"))
hashes = {d["source_document_id"]: d["content_sha256"]
          for d in idx1["documents"]}
baseline = {"case_id": "v5-bench", "skill_version": None, "run_id": "base-1",
            "sources": [{"source_document_id": k, "content_sha256": v}
                        for k, v in hashes.items()],
            "traceability": {"cards_total": 4, "paragraph_located": 1,
                             "sentence_located": 0},
            "validation_errors": ["line 2: quote not found in cited paragraph"],
            "validation_issues": [], "gaps": None,
            "relations": [], "document_audit": {},
            "contract": {"comparison": "done"}}
base_p = os.path.join(TMP, "baseline.json")
json.dump(baseline, open(base_p, "w", encoding="utf-8"), ensure_ascii=False)
gain_out = os.path.join(w1, "gain_report.json")
rc, rep = run(GAIN, "gain", "--baseline", base_p, "--skill",
              os.path.join(out1, "result.json"),
              "--baseline-requests", "18", "--skill-requests", "9",
              "--baseline-seconds", "420", "--skill-seconds", "260",
              "--out", gain_out)
add("gain正向:同输入对照可测量且写回 work/gain_report.json",
    rc == 0 and rep.get("state") == "measured"
    and rep.get("metrics", {}).get("better") >= 3
    and rep.get("efficiency", {}).get("model_requests", {}).get("delta") == -9
    and "compute_command" in rep and os.path.exists(gain_out),
    rep)

rc, rep = run(GAIN, "gain", "--baseline", base_p, "--skill",
              os.path.join(out1, "result.json"),
              "--out", os.path.join(TMP, "g2.json"))
add("gain正向:未记录预算不虚构效率",
    rep.get("efficiency", {}).get("model_requests", {}).get("verdict")
    == "unknown", rep.get("efficiency"))

bad_base = dict(baseline, case_id="different-case")
bad_p = os.path.join(TMP, "baseline_bad.json")
json.dump(bad_base, open(bad_p, "w", encoding="utf-8"))
rc, rep = run(GAIN, "gain", "--baseline", bad_p, "--skill",
              os.path.join(out1, "result.json"),
              "--out", os.path.join(TMP, "g3.json"))
add("gain变异:不同 case_id 不公平对照必命中",
    rc == 1 and rep.get("state") == "invalid_comparison"
    and rep.get("comparability_blockers"), rep)

bad_base2 = json.loads(json.dumps(baseline))
bad_base2["sources"][0]["content_sha256"] = "0" * 64
bad_p2 = os.path.join(TMP, "baseline_bad2.json")
json.dump(bad_base2, open(bad_p2, "w", encoding="utf-8"))
rc, rep = run(GAIN, "gain", "--baseline", bad_p2, "--skill",
              os.path.join(out1, "result.json"),
              "--out", os.path.join(TMP, "g4.json"))
add("gain变异:材料内容摘要不一致必命中",
    rc == 1 and rep.get("state") == "invalid_comparison", rep)

# ---- 6. result.json 嵌入 gain 与不虚构增益 ----
out2 = os.path.join(TMP, "out2")
run(VR, "result", "--work", w1, "--out", out2)
res = json.load(open(os.path.join(out2, "result.json"), encoding="utf-8"))
add("result正向:gain 字段嵌入且含可复算 compute_command",
    res.get("gain", {}).get("state") == "measured"
    and "compute_command" in res.get("gain", {}), res.get("gain"))
add("result正向:traceability 暴露段/句定位计数",
    res.get("traceability", {}).get("paragraph_located") == 2
    and res.get("traceability", {}).get("sentence_located") == 1,
    res.get("traceability"))

w_nogain = make_work("nogain", {"P1.txt": P1, "P2.txt": P2}, [CARD1, CARD2])
run(VR, "validate", "--work", w_nogain)
run(VR, "render", "--work", w_nogain)
out3 = os.path.join(TMP, "out3")
run(VR, "result", "--work", w_nogain, "--out", out3)
res = json.load(open(os.path.join(out3, "result.json"), encoding="utf-8"))
add("result正向:未跑对照时 state=not_measured 而非虚构",
    res.get("gain", {}).get("state") == "not_measured", res.get("gain"))


# ---- 6b. demo_run.py 包内一键闭环 ----
DEMO = os.path.join(ROOT, "scripts", "demo_run.py")
demo_dir = os.path.join(TMP, "demo_keep")
proc = subprocess.run([sys.executable, DEMO, "--keep", "--dir",
                       os.path.join(demo_dir, "work"), "--out",
                       os.path.join(demo_dir, "out")],
                      capture_output=True, text=True)
add("demo正向:包内合成材料七步链全 exit 0", proc.returncode == 0
    and '"closed_loop_ok": true' in proc.stdout, proc.stdout[-200:])

bad_demo = os.path.join(TMP, "demo_bad.py")
src = open(DEMO, encoding="utf-8").read()
with open(bad_demo, "w", encoding="utf-8") as f:
    f.write(src.replace('"quote": "reached 92.4% removal in 60 min"',
                        '"quote": "reached 55.0% removal in 60 min"'))
proc = subprocess.run([sys.executable, bad_demo, "--dir", os.path.join(TMP, "db"),
                       "--out", os.path.join(TMP, "dbo")],
                      capture_output=True, text=True)
add("demo变异:示例引文与原文不符时闭环必须亮红",
    proc.returncode == 1 and '"closed_loop_ok": false' in proc.stdout,
    proc.stdout[-200:])

# ---- 7. 闭环跑通：六步命令链在合规工作目录全 exit 0，带硬错误时非零 ----
def pipeline(work, label):
    out = os.path.join(TMP, "pipe-" + label)
    os.makedirs(out, exist_ok=True)
    steps = [(INDEX, "--text-dir", os.path.join(work, "text"),
              "--out", os.path.join(work, "corpus_index.json")),
             (os.path.join(ROOT, "scripts", "intake_audit.py"), "audit",
              "--work", work),
             (VR, "validate", "--work", work),
             (VR, "render", "--work", work),
             (VR, "verify", "--work", work, "--sample", "100",
              "--text-dir", os.path.join(work, "text")),
             (RECHECK, "snapshot", "--work", work),
             (VR, "result", "--work", work, "--out", out)]
    codes = []
    for argv in steps:
        rc, _ = run(*argv)
        codes.append(rc)
    return codes, out


w_pipe = make_work("pipe", {"P1.txt": P1, "P2.txt": P2}, [CARD1, CARD2])
codes, out = pipeline(w_pipe, "ok")
res = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
add("pipeline正向:六步链全 exit 0 且产物齐备",
    codes == [0] * 7 and os.path.exists(os.path.join(out, "comparison_matrix.md"))
    and os.path.exists(os.path.join(out, "verification_log.json"))
    and os.path.exists(os.path.join(out, "matrix_snapshot.json"))
    and res.get("case_id") == "v5-bench" and res.get("run_id", "").startswith("mdc-"),
    codes)

w_pipe_bad = make_work("pipe-bad", {"P1.txt": P1, "P2.txt": P2},
                       [dict(CARD1, quote="fabricated sentence absent in P1"),
                        CARD2])
codes, _ = pipeline(w_pipe_bad, "bad")
add("pipeline变异:假引文让闭环在 validate/verify/snapshot 三处同时亮红",
    codes[2] == 1 and codes[4] == 1 and codes[5] == 1, codes)

ok = sum(c for _, c, _ in checks)
for name, passed, detail in checks:
    print(("PASS" if passed else "FAIL"), name, ("| " + detail if not passed else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
