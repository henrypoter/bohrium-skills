#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""正向零误杀 + 变异必命中 bench，覆盖 check/audit/gain/report 全部命令。"""
import copy
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "scripts", "nanopub_check.py")
VOCAB = os.path.join(ROOT, "templates", "relation_vocab.json")
TMP = tempfile.mkdtemp(prefix="nanopub-bench-")
checks = []


def add(name, condition, detail=""):
    checks.append((name, bool(condition), detail))


def run(*args):
    return subprocess.run([sys.executable, TOOL] + list(args), text=True, capture_output=True)


def dump(name, obj):
    path = os.path.join(TMP, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    return path


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def write_jsonl(name, rows):
    path = os.path.join(TMP, name)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


SOURCE = (
    "Synthetic bench paper on dapagliflozin. doi:10.0000/example.bench version v1.\n"
    "\n"
    "Dapagliflozin reduced HbA1c by 0.8 percentage points relative to placebo. "
    "Genital infections occurred more often with dapagliflozin than with placebo.\n"
    "\n"
    "Metformin remained the reference treatment for type 2 diabetes. "
    "SGLT2 inhibitors block the sodium-glucose cotransporter 2 in the proximal tubule.\n"
    "\f"
    "Patients did not show weight gain with dapagliflozin. "
    "HbA1c was measured by ion-exchange HPLC at the central laboratory.\n"
    "\n"
    "Figure 1. Dapagliflozin lowered systolic blood pressure by 4 mmHg compared with placebo.\n"
    "\n"
    "Canagliflozin outperformed glimepiride in durability of glycemic control. "
    "Dapagliflozin increased ketone risk when insulin was stopped abruptly.\n"
)
source_path = os.path.join(TMP, "paper.txt")
with open(source_path, "w", encoding="utf-8") as f:
    f.write(SOURCE)

PROV = {"paper": "Synthetic bench paper on dapagliflozin", "authors": ["Bench, A."],
        "year": 2024, "version": "v1", "identifier": "doi:10.0000/example.bench",
        "identifier_source": "material"}


def assertion(aid, subject, predicate, obj, text, quote, polarity="positive",
              qualifiers=None, etype="direct", container=None, prov=None, conf=None):
    ev = {"quote": quote, "type": etype}
    if container:
        ev["container"] = container
    return {"id": aid, "text": text, "subject": subject, "predicate": predicate,
            "object": obj, "polarity": polarity, "qualifiers": qualifiers or {},
            "evidence": [ev], "provenance": prov or dict(PROV),
            "conf": None,
            "confidence": conf or {"level": "high", "basis": "direct verbatim evidence"}}


GOOD = [
    assertion("A001", "Dapagliflozin", "decreases", "HbA1c",
              "Dapagliflozin reduces HbA1c relative to placebo.",
              "Dapagliflozin reduced HbA1c by 0.8 percentage points relative to placebo."),
    assertion("A002", "Dapagliflozin", "increases", "Genital infections",
              "Dapagliflozin increases the rate of genital infections.",
              "Genital infections occurred more often with dapagliflozin than with placebo."),
    assertion("A003", "SGLT2 inhibitors", "inhibits", "the sodium-glucose cotransporter 2",
              "SGLT2 inhibitors inhibit the sodium-glucose cotransporter 2.",
              "SGLT2 inhibitors block the sodium-glucose cotransporter 2 in the proximal tubule."),
    assertion("A004", "Dapagliflozin", "increases", "weight gain",
              "Dapagliflozin did not increase weight gain in treated patients.",
              "Patients did not show weight gain with dapagliflozin.", polarity="negative"),
    assertion("A005", "Dapagliflozin", "decreases", "systolic blood pressure",
              "Dapagliflozin decreases systolic blood pressure.",
              "Dapagliflozin lowered systolic blood pressure by 4 mmHg compared with placebo.",
              container={"kind": "figure", "label": "Figure 1"}),
    assertion("A006", "Canagliflozin", "superior_to", "glimepiride",
              "Canagliflozin outperforms glimepiride in durability of glycemic control.",
              "Canagliflozin outperformed glimepiride in durability of glycemic control."),
    assertion("A007", "HbA1c", "measured_by", "ion-exchange HPLC",
              "HbA1c is measured by ion-exchange HPLC.",
              "HbA1c was measured by ion-exchange HPLC at the central laboratory."),
    assertion("A008", "Dapagliflozin", "increases", "ketone risk",
              "Dapagliflozin increases ketone risk when insulin is stopped abruptly.",
              "Dapagliflozin increased ketone risk when insulin was stopped abruptly.",
              qualifiers={"condition": "when insulin was stopped abruptly"}),
]
for a in GOOD:
    a.pop("conf", None)

good_path = write_jsonl("good.jsonl", GOOD)
case_path = dump("case.json", {"case_id": "BENCH-Q8",
                               "output_contract": {"required": ["case_id", "status", "custom_note"]}})
out1 = os.path.join(TMP, "out1")
r = run("check", "--assertions", good_path, "--source", source_path,
        "--vocab", VOCAB, "--case", case_path, "--out", out1)
res1 = load(os.path.join(out1, "result.json")) if r.returncode == 0 else {}
add("check 正向命令成功", r.returncode == 0, r.stdout + r.stderr)
add("check 正向零误杀", res1.get("status") == "success" and res1.get("review") == [],
    str(res1.get("review"))[:300])
add("check 断言不被合并", res1.get("summary", {}).get("output_assertions") == 8)
add("check 证据全部逐字命中", res1.get("summary", {}).get("evidence_verbatim") == 8)
add("check 词表别名映射成 id",
    res1["assertions"][5].get("predicate_id") == "outperforms"
    and any(c["action"] == "vocab_alias_map" for c in res1["change_records"]))
add("check 保留原 output_contract 字段并诚实占位",
    "custom_note" in res1 and res1.get("custom_note") is None and "contract_note" in res1)
add("check case_id 来自 case.json", res1.get("case_id") == "BENCH-Q8")
ev1 = load(os.path.join(out1, "evidence.json"))
add("check 证据定位到页/段/句/偏移",
    ev1[0]["location"]["page"] == 1 and ev1[0]["location"]["paragraph"] == 2
    and ev1[0]["location"]["sentence"] == 1 and isinstance(ev1[0]["location"]["char_offset"], int),
    json.dumps(ev1[0], ensure_ascii=False)[:200])
add("check 跨页证据定位到第 2 页", ev1[3]["location"]["page"] == 2)
fig_ev = [e for e in ev1 if e["assertion_id"] == "A005"][0]
add("check 图注证据带 container 定位", fig_ev["location"].get("container") == "Figure 1")
nanopub = load(os.path.join(out1, "nanopub.json"))
add("check 导出 nanopub.json 可被 json.load 直接解析且四层齐全",
    all(k in nanopub["nanopublications"][0] for k in ("assertion", "evidence", "provenance", "pubinfo")))

r = run("audit", "--out", out1, "--source", source_path)
add("audit 正向零误杀", r.returncode == 0 and json.loads(r.stdout)["ok"], r.stdout + r.stderr)

# ---- 去重：完整签名相同才合并；同签名异极性是真冲突，全保留 ----
dup_rows = copy.deepcopy(GOOD) + [dict(copy.deepcopy(GOOD[0]), id="A001b",
                                       text="Dapagliflozin lowers HbA1c versus placebo.")]
dup_path = write_jsonl("dup.jsonl", dup_rows)
out_dup = os.path.join(TMP, "dup")
r = run("check", "--assertions", dup_path, "--source", source_path, "--vocab", VOCAB,
        "--case-id", "DUP", "--out", out_dup)
dup_res = load(os.path.join(out_dup, "result.json"))
add("check 精确重复合并", r.returncode == 0 and dup_res["summary"]["duplicates_merged"] == 1
    and dup_res["summary"]["output_assertions"] == 8)
dup_changes = [json.loads(x) for x in open(os.path.join(out_dup, "changes.jsonl"), encoding="utf-8") if x.strip()]
add("check 合并记判定键", any(c.get("decision_key") for c in dup_changes
                              if c["action"] == "exact_duplicate_merge"))


def dirty_case(name, mutate, expected_type, expected_status="partial"):
    rows = copy.deepcopy(GOOD)
    mutate(rows)
    path = write_jsonl(name + ".jsonl", rows)
    out = os.path.join(TMP, name)
    r = run("check", "--assertions", path, "--source", source_path, "--vocab", VOCAB,
            "--case-id", name, "--out", out)
    doc = load(os.path.join(out, "result.json"))
    types = [q["type"] for q in doc["review"]]
    add("变异命中 " + name, r.returncode == 0 and expected_type in types
        and doc["status"] == expected_status, str(doc["review"])[:260])
    return doc, out


def set_a0(rows, **kw):
    rows[0].update(kw)


dirty_case("overbroad_multisentence",
           lambda x: set_a0(x, text="Dapagliflozin reduces HbA1c. It also changes body weight."),
           "OVERBROAD_ASSERTION")
dirty_case("overbroad_long", lambda x: set_a0(x, text="Dapagliflozin " + "x" * 300 + "."),
           "OVERBROAD_ASSERTION")
dirty_case("overbroad_compound",
           lambda x: set_a0(x, text="Dapagliflozin reduces HbA1c and increases genital infections."),
           "OVERBROAD_ASSERTION")
dirty_case("unknown_predicate", lambda x: set_a0(x, predicate="mystifies"), "RELATION_TYPE_ERROR")
dirty_case("polarity_direction",
           lambda x: set_a0(x, text="Dapagliflozin did not reduce HbA1c.", polarity="positive"),
           "RELATION_TYPE_ERROR")
dirty_case("subject_equals_object", lambda x: set_a0(x, object="Dapagliflozin"), "SUBJECT_CONFUSION")
dirty_case("subject_not_in_source", lambda x: set_a0(x, subject="Aspirin"), "SUBJECT_CONFUSION")
dirty_case("insufficient_evidence", lambda x: set_a0(x, evidence=[]), "INSUFFICIENT_EVIDENCE")
dirty_case("evidence_too_broad", lambda x: set_a0(
    x, evidence=[{"quote": "Dapagliflozin reduced HbA1c by 0.8 percentage points relative to placebo. "
                           "Genital infections occurred more often with dapagliflozin than with placebo. "
                           "Metformin remained the reference treatment for type 2 diabetes.",
                  "type": "direct"}]), "EVIDENCE_TOO_BROAD")
dirty_case("direct_support_missing", lambda x: set_a0(x, object="diabetic ketoacidosis"),
           "DIRECT_SUPPORT_MISSING")
dirty_case("conflicting_evidence", lambda x: x[3].update(polarity="positive",
           text="Dapagliflozin increases weight gain in treated patients."),
           "CONFLICTING_EVIDENCE")
dirty_case("figure_not_found", lambda x: x[4]["evidence"][0].update(
    container={"kind": "figure", "label": "Figure 9"}), "FIGURE_NOT_FOUND")
dirty_case("qualifier_dropped", lambda x: x[7].update(qualifiers={}), "QUALIFIER_DROPPED")
dirty_case("missing_source", lambda x: x[0]["provenance"].pop("year"), "MISSING_SOURCE")
dirty_case("invalid_year", lambda x: x[0]["provenance"].update(year="2024-ish"), "FIELD_INVALID")
dirty_case("fabricated_identifier",
           lambda x: x[0]["provenance"].update(identifier="doi:10.9999/nope"),
           "FABRICATED_IDENTIFIER")
dirty_case("confidence_unjustified",
           lambda x: (x[0]["evidence"][0].update(type="indirect"),
                      x[0].update(confidence={"level": "high", "basis": "only indirect"})),
           "CONFIDENCE_UNJUSTIFIED")
conflict_doc, _ = dirty_case(
    "conflicting_assertions",
    lambda x: x.append(dict(copy.deepcopy(x[0]), id="A001c", polarity="negative",
                            text="Dapagliflozin did not reduce HbA1c.")),
    "CONFLICTING_ASSERTIONS")
add("冲突断言全部保留不合并", conflict_doc["summary"]["output_assertions"] == 9
    and conflict_doc["summary"]["duplicates_merged"] == 0)

# 编造引文：check 记 EVIDENCE_NOT_VERBATIM，audit 硬失败
fab_doc, fab_out = dirty_case(
    "fabricated_quote",
    lambda x: set_a0(x, evidence=[{"quote": "Dapagliflozin reduced HbA1c by 9.9 points.", "type": "direct"}]),
    "EVIDENCE_NOT_VERBATIM")
r = run("audit", "--out", fab_out, "--source", source_path)
add("audit 变异命中 编造引文", r.returncode == 1 and "未逐字命中" in r.stdout, r.stdout[:200])

dup_id_path = write_jsonl("dup_id.jsonl", [GOOD[0], GOOD[0]])
r = run("check", "--assertions", dup_id_path, "--source", source_path, "--vocab", VOCAB,
        "--out", os.path.join(TMP, "dup_id"))
add("变异命中 断言 id 重复", r.returncode == 1 and "id 重复" in r.stderr, r.stderr[:160])

empty_src = os.path.join(TMP, "empty.txt")
open(empty_src, "w").close()
r = run("check", "--assertions", good_path, "--source", empty_src, "--vocab", VOCAB,
        "--out", os.path.join(TMP, "empty_src"))
add("变异命中 空原文/扫描版无文本层", r.returncode == 1 and "EMPTY_SOURCE" in r.stderr, r.stderr[:160])

empty_assertions = write_jsonl("empty.jsonl", [])
r = run("check", "--assertions", empty_assertions, "--source", source_path, "--vocab", VOCAB,
        "--case-id", "EMPTY", "--out", os.path.join(TMP, "empty_assertions"))
add("变异命中 空断言集 status=failed",
    r.returncode == 0 and load(os.path.join(TMP, "empty_assertions", "result.json"))["status"] == "failed")

bad_enc = os.path.join(TMP, "latin.jsonl")
with open(bad_enc, "wb") as f:
    f.write('{"id": "A1", "text": "caf\ufffd"}\n'.encode("utf-8")[:-3] + b"\xff\xfe\n")
r = run("check", "--assertions", bad_enc, "--source", source_path, "--vocab", VOCAB,
        "--out", os.path.join(TMP, "encoding"))
add("变异命中 编码错乱", r.returncode == 1 and "ENCODING_ERROR" in r.stderr, r.stderr[:160])

bad_vocab = load(VOCAB)
bad_vocab["relations"].append({"id": "x1", "aliases": ["blocks"], "category": "c", "direction": "d"})
bad_vocab_path = dump("bad_vocab.json", bad_vocab)
r = run("check", "--assertions", good_path, "--source", source_path, "--vocab", bad_vocab_path,
        "--out", os.path.join(TMP, "bad_vocab"))
add("变异命中 词表别名冲突", r.returncode == 1 and "词表别名冲突" in r.stderr, r.stderr[:160])

r = run("check", "--assertions", good_path, "--source", os.path.join(TMP, "nope.txt"),
        "--vocab", VOCAB, "--out", os.path.join(TMP, "missing_src"))
add("变异命中 原文无法访问", r.returncode == 1 and "材料缺失" in r.stderr, r.stderr[:160])

# ---- 确定性：同输入同规则重跑字节一致 ----
out2 = os.path.join(TMP, "out2")
run("check", "--assertions", good_path, "--source", source_path, "--vocab", VOCAB,
    "--case", case_path, "--out", out2)
add("check 重跑字节确定", all(
    open(os.path.join(out1, n), "rb").read() == open(os.path.join(out2, n), "rb").read()
    for n in ("assertions.json", "evidence.json", "review.json", "changes.jsonl",
              "nanopub.json", "result.json")))

# ---- audit 变异 ----
def clone_out(name):
    dst = os.path.join(TMP, name)
    os.makedirs(dst)
    for n in os.listdir(out1):
        with open(os.path.join(out1, n), "rb") as src, open(os.path.join(dst, n), "wb") as dstf:
            dstf.write(src.read())
    return dst


bad_out = clone_out("audit_pending")
doc = load(os.path.join(bad_out, "result.json"))
doc["review"] = [{"id": "Q000001", "type": "OVERBROAD_ASSERTION", "rule_id": "R-GRAN-001",
                  "signal": "s", "action": "a", "assertion_id": "A001",
                  "field": "text", "status": "pending"}]
doc["status"] = "success"
write_json(os.path.join(bad_out, "result.json"), doc)
write_json(os.path.join(bad_out, "review.json"), doc["review"])
r = run("audit", "--out", bad_out)
add("audit 变异命中 待确认却成功", r.returncode == 1 and "有待确认项" in r.stdout, r.stdout[:200])

bad_out = clone_out("audit_nanopub")
np_doc = load(os.path.join(bad_out, "nanopub.json"))
for np_ in np_doc["nanopublications"]:
    np_.pop("provenance", None)
write_json(os.path.join(bad_out, "nanopub.json"), np_doc)
r = run("audit", "--out", bad_out)
add("audit 变异命中 导出缺 provenance 层", r.returncode == 1 and "provenance" in r.stdout, r.stdout[:200])

r = run("audit", "--out", out1, "--source", os.path.join(TMP, "paper_other.txt"))
add("audit 变异命中 原文哈希错配或缺失", r.returncode == 1, r.stdout + r.stderr)

# ---- gain：同输入同权限公平对照 ----
run_meta = {"input_sha256": "a" * 64, "permissions": "no-network/read-only",
            "model": "same-model", "budget_seconds": 900}
baseline = {"run": run_meta, "correct_assertions": 6, "total_assertions": 8,
            "unsupported_assertions": 1, "manual_fixes": 5, "runtime_seconds": 200}
skill = {"run": run_meta, "correct_assertions": 8, "total_assertions": 8,
         "unsupported_assertions": 0, "manual_fixes": 1, "runtime_seconds": 120}
gain_path = os.path.join(TMP, "gain.json")
r = run("gain", "--baseline", dump("baseline.json", baseline),
        "--skill", dump("skill.json", skill), "--out", gain_path)
gain = load(gain_path) if r.returncode == 0 else {}
add("gain 正向公平对照零误杀", r.returncode == 0
    and abs(gain.get("delta", {}).get("assertion_accuracy", 0) - 0.25) < 1e-12
    and gain["delta"]["unsupported_assertions"] == -1, r.stdout + r.stderr)
bad_skill = copy.deepcopy(skill)
bad_skill["run"] = dict(run_meta, input_sha256="b" * 64)
r = run("gain", "--baseline", dump("baseline.json", baseline),
        "--skill", dump("bad_skill.json", bad_skill), "--out", gain_path)
add("gain 变异命中 不同输入硬失败", r.returncode == 1 and "input_sha256" in r.stdout, r.stdout[:180])
bad_skill = copy.deepcopy(skill)
bad_skill["correct_assertions"] = 9
r = run("gain", "--baseline", dump("baseline.json", baseline),
        "--skill", dump("bad_skill2.json", bad_skill), "--out", gain_path)
add("gain 变异命中 不可能指标", r.returncode == 1 and "非法" in r.stdout, r.stdout[:180])

# gain 结果并入 result.json 后 audit 仍通过
gain_out = clone_out("with_gain")
doc = load(os.path.join(gain_out, "result.json"))
doc["gain"] = load(gain_path) if os.path.isfile(gain_path) else load(
    dump("gain_ok.json", load(gain_path) if False else {"status": "complete"}))
run("gain", "--baseline", dump("baseline.json", baseline),
    "--skill", dump("skill.json", skill), "--out", gain_path)
doc["gain"] = load(gain_path)
write_json(os.path.join(gain_out, "result.json"), doc)
r = run("audit", "--out", gain_out, "--source", source_path)
add("audit 正向 并入 gain 后仍闭环", r.returncode == 0 and json.loads(r.stdout)["ok"], r.stdout + r.stderr)

# ---- report：五类点名报告从实际产物生成 ----
r = run("report", "--out", out1)
rep = load(os.path.join(out1, "report.json")) if r.returncode == 0 else {}
add("report 正向零误杀", r.returncode == 0 and rep.get("pending_reviews") == 0
    and set(rep.get("sections", {})) == {"granularity", "evidence", "relation", "subject",
                                         "provenance", "coverage"},
    r.stdout + r.stderr)
add("report 覆盖节真实统计", rep["sections"]["coverage"]["assertions_total"] == 8
    and rep["sections"]["coverage"]["evidence_verbatim_rate"] == 1.0)
rep_out = clone_out("report_mut")
mut_review = load(os.path.join(rep_out, "review.json"))
mut_review.append({"id": "Q999999", "type": "OVERBROAD_ASSERTION", "rule_id": "R-GRAN-001",
                   "signal": "3 句", "action": "拆", "assertion_id": "A001",
                   "field": "text", "status": "pending"})
write_json(os.path.join(rep_out, "review.json"), mut_review)
run("report", "--out", rep_out)
rep_mut = load(os.path.join(rep_out, "report.json"))
add("report 变异注入必现", rep_mut.get("pending_reviews") == 1
    and any(i.get("id") == "Q999999" for i in rep_mut["sections"]["granularity"]["items"]))
broken_out = os.path.join(TMP, "report_broken")
os.makedirs(broken_out)
for n in ("result.json", "review.json", "evidence.json", "assertions.json"):
    with open(os.path.join(out1, n), "rb") as src, open(os.path.join(broken_out, n), "wb") as dstf:
        dstf.write(src.read())
r = run("report", "--out", broken_out)
add("report 变异命中 缺产物不编造", r.returncode == 1 and "changes.jsonl" in r.stdout, r.stdout[:200])

# ---- 规模稳定：2000 条断言跑完且重跑字节一致 ----
big = [dict(copy.deepcopy(GOOD[i % 8]), id="B%05d" % i,
            qualifiers={"batch": "c%d" % i}) for i in range(2000)]
big_path = write_jsonl("big.jsonl", big)
big1, big2 = os.path.join(TMP, "big1"), os.path.join(TMP, "big2")
r = run("check", "--assertions", big_path, "--source", source_path, "--vocab", VOCAB,
        "--case-id", "BIG", "--out", big1)
big_ok = r.returncode == 0 and load(os.path.join(big1, "result.json"))["summary"]["output_assertions"] == 2000
run("check", "--assertions", big_path, "--source", source_path, "--vocab", VOCAB,
    "--case-id", "BIG", "--out", big2)
add("规模 2000 条稳定跑完且重跑字节一致", big_ok and all(
    open(os.path.join(big1, n), "rb").read() == open(os.path.join(big2, n), "rb").read()
    for n in ("assertions.json", "evidence.json", "review.json", "changes.jsonl",
              "nanopub.json", "result.json")), r.stdout + r.stderr)

# ---- 生态复用：examples 的 20 条断言样例端到端零误杀 ----
ex_out = os.path.join(TMP, "examples")
r = run("check", "--assertions", os.path.join(ROOT, "examples", "assertion_samples.jsonl"),
        "--source", os.path.join(ROOT, "examples", "sample_source.txt"),
        "--vocab", VOCAB, "--case-id", "SAMPLES", "--out", ex_out)
ex_res = load(os.path.join(ex_out, "result.json")) if r.returncode == 0 else {}
add("examples 20 条样例端到端零误杀", r.returncode == 0 and ex_res.get("status") == "success"
    and ex_res.get("summary", {}).get("output_assertions") == 20, r.stdout + r.stderr)
r = run("audit", "--out", ex_out, "--source", os.path.join(ROOT, "examples", "sample_source.txt"))
add("examples 样例 audit 闭环", r.returncode == 0 and json.loads(r.stdout)["ok"], r.stdout + r.stderr)

passed = sum(c for _, c, _ in checks)
for name, ok, detail in checks:
    print(("PASS" if ok else "FAIL") + " " + name + ((" | " + detail) if not ok else ""))
print("BENCH %s (%d/%d)" % ("PASS" if passed == len(checks) else "FAIL", passed, len(checks)))
sys.exit(0 if passed == len(checks) else 1)
