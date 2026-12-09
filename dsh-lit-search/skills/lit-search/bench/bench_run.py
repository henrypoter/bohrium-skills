#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py — lit-search 引擎（seekit.py）黑盒回归。

用法：python3 bench_run.py
  * 全程只经 subprocess 调用 seekit.py（黑盒），fixture 用 tempfile.mkdtemp 自建，不依赖 samples/。
  * 16 个命令各至少 1 个正向（零误杀）+ 至少 1 个变异（必命中拦截码）。
  * 鲁棒性：随机字节 / 缺文件 / 坏 JSON → 退出码 2 且 stderr 无 Traceback、stdout 为可解析错误信封。
末尾打印 PASS x/y，全过 exit 0，否则 exit 1。
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SEEKIT = os.path.normpath(os.path.join(HERE, "..", "scripts", "seekit.py"))

RESULTS = []  # (name, ok, detail)


def run_cli(args, cwd=None):
    return subprocess.run([sys.executable, SEEKIT] + args,
                          capture_output=True, text=True, cwd=cwd)


def check(name, proc, expect_rc, expect_status=None, must_codes=(), expect_clean=False):
    ok, details, env = True, [], None
    if proc.returncode != expect_rc:
        ok = False
        details.append("exit=%s want %s" % (proc.returncode, expect_rc))
    try:
        env = json.loads(proc.stdout)
    except ValueError:
        ok = False
        details.append("stdout is not a single JSON envelope")
    if "Traceback" in (proc.stderr or ""):
        ok = False
        details.append("stderr contains Traceback")
    if env is not None:
        if expect_status is not None and env.get("status") != expect_status:
            ok = False
            details.append("status=%r want %r" % (env.get("status"), expect_status))
        if (env.get("metrics", {}).get("error", {}) or {}).get("code") == "TOOL_INTERNAL_ERROR":
            ok = False
            details.append("TOOL_INTERNAL_ERROR (traceback escaped into envelope)")
        codes = {v.get("code") for v in env.get("violations", [])}
        missing = sorted(set(must_codes) - codes)
        if missing:
            ok = False
            details.append("violations missing %s (got %s)" % (missing, sorted(codes)))
        if expect_clean and env.get("violations"):
            ok = False
            details.append("false positive: %s" % sorted(codes))
    RESULTS.append((name, ok, "; ".join(details) or "ok"))
    return env


def wjson(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    return path


def wtext(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def sha_file(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def canon_sha(obj):
    payload = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- screen
def bench_screen():
    td = tempfile.mkdtemp()
    crit = wjson(os.path.join(td, "crit.json"),
                 {"inclusion": [{"id": "I1", "text": "镁合金支架"}], "exclusion": []})
    good = wjson(os.path.join(td, "cand.json"), [
        {"id": "c1", "title": "t1", "abstract": "alpha beta gamma",
         "verdict": "include", "reasons": [{"criterion": "I1", "quote": "alpha beta"}]}])
    check("screen_positive", run_cli(["screen", "--candidates", good, "--criteria", crit]),
          0, "pass", expect_clean=True)
    bad = wjson(os.path.join(td, "cand_bad.json"), [
        {"id": "c1", "title": "t1", "abstract": "alpha beta gamma",
         "verdict": "include", "reasons": [{"criterion": "I1", "quote": "not in abstract"}]}])
    check("screen_mutant_reason_no_evidence",
          run_cli(["screen", "--candidates", bad, "--criteria", crit]),
          1, "violation", must_codes=["REASON_NO_EVIDENCE"])
    check("screen_robust_missing_file",
          run_cli(["screen", "--candidates", os.path.join(td, "nope.json"), "--criteria", crit]),
          2, "error")
    badjson = wtext(os.path.join(td, "bad.json"), "{not valid json")
    check("screen_robust_bad_json",
          run_cli(["screen", "--candidates", badjson, "--criteria", crit]), 2, "error")
    with open(os.path.join(td, "rand.bin"), "wb") as fh:
        fh.write(os.urandom(96))
    check("screen_robust_random_bytes",
          run_cli(["screen", "--candidates", os.path.join(td, "rand.bin"), "--criteria", crit]),
          2, "error")


# ---------------------------------------------------------------- rank
def _ranking(td, name, ranks):
    items = [{"id": "a", "score": 0.9, "rank": ranks[0], "score_breakdown": {"rel": 0.9}},
             {"id": "b", "score": 0.5, "rank": ranks[1], "score_breakdown": {"rel": 0.5}}]
    return wjson(os.path.join(td, name), {"tie_policy": "同分按 id 升序", "items": items})


def bench_rank():
    td = tempfile.mkdtemp()
    check("rank_positive", run_cli(["rank", "--ranking", _ranking(td, "r.json", (1, 2))]),
          0, "pass", expect_clean=True)
    check("rank_mutant_rank_inconsistent",
          run_cli(["rank", "--ranking", _ranking(td, "r_bad.json", (2, 1))]),
          1, "violation", must_codes=["RANK_INCONSISTENT"])


# ---------------------------------------------------------------- coverage
def _reference(td, name, items, declared_rate):
    ref = {"frozen_sha256": canon_sha(items), "items": items}
    if declared_rate is not None:
        ref["coverage_rate"] = declared_rate
    return wjson(os.path.join(td, name), ref)


def bench_coverage():
    td = tempfile.mkdtemp()
    items = [{"id": "r1", "doi": "10.1/aaa", "title": "镁合金支架研究甲", "authors": ["Zhang"], "year": 2024},
             {"id": "r2", "doi": "10.1/bbb", "title": "镁合金支架研究乙", "authors": ["Li"], "year": 2023}]
    results = wjson(os.path.join(td, "res.json"), [
        {"id": "s1", "doi": "10.1/aaa", "title": "镁合金支架研究甲", "authors": ["Zhang"], "year": 2024},
        {"id": "s2", "doi": "10.1/bbb", "title": "镁合金支架研究乙", "authors": ["Li"], "year": 2023}])
    check("coverage_positive",
          run_cli(["coverage", "--reference", _reference(td, "ref.json", items, 1.0),
                   "--results", results]), 0, "pass", expect_clean=True)
    items_miss = items + [{"id": "r3", "doi": "10.1/ccc", "title": "镁合金支架研究丙",
                           "authors": ["Wang"], "year": 2022}]
    res_half = wjson(os.path.join(td, "res_half.json"), [
        {"id": "s1", "doi": "10.1/aaa", "title": "镁合金支架研究甲", "authors": ["Zhang"], "year": 2024}])
    check("coverage_mutant_miss_unclassified",
          run_cli(["coverage", "--reference", _reference(td, "ref_miss.json", items_miss, 1 / 3.0),
                   "--results", res_half]), 1, "violation", must_codes=["MISS_UNCLASSIFIED"])
    check("coverage_mutant_coverage_mismatch",
          run_cli(["coverage", "--reference", _reference(td, "ref_mm.json", items, 0.5),
                   "--results", results]), 1, "violation", must_codes=["COVERAGE_MISMATCH"])


# ---------------------------------------------------------------- dedup
def _records_obj(records):
    return {"records": records, "groups": [],
            "merge_policy": {"fuzzy_threshold": 0.9, "field_priority": "published>preprint"}}


def _rec(rid, doi, title):
    return {"id": rid, "doi": doi, "title": title, "authors": ["Zhang"], "year": 2024,
            "source_db": "openalex",
            "query_params": {"db": "openalex", "query": "q", "timestamp": "2026-12-01T00:00:00+08:00"},
            "raw_snippet": "{}", "fields": {"title": {"value": title, "from_field": "display_name"}}}


def bench_dedup():
    td = tempfile.mkdtemp()
    good = wjson(os.path.join(td, "rec.json"),
                 _records_obj([_rec("r1", "10.1/aaa", "研究甲标题"), _rec("r2", "10.1/bbb", "研究乙标题")]))
    check("dedup_positive", run_cli(["dedup", "--records", good]), 0, "pass", expect_clean=True)
    bad_norm = wjson(os.path.join(td, "rec_bad.json"),
                     _records_obj([_rec("r1", "10.1/AAA", "研究甲标题"), _rec("r2", "10.1/bbb", "研究乙标题")]))
    check("dedup_mutant_id_not_normalized", run_cli(["dedup", "--records", bad_norm]),
          1, "violation", must_codes=["ID_NOT_NORMALIZED"])
    dup = wjson(os.path.join(td, "rec_dup.json"),
                _records_obj([_rec("r1", "10.1/aaa", "研究甲标题"),
                              _rec("r2", "10.1/aaa", "研究甲标题（再收录）")]))
    check("dedup_mutant_exact_dup_ungrouped", run_cli(["dedup", "--records", dup]),
          1, "violation", must_codes=["EXACT_DUP_UNGROUPED"])


# ---------------------------------------------------------------- provenance
def bench_provenance():
    td = tempfile.mkdtemp()
    good = wjson(os.path.join(td, "rec.json"), [_rec("r1", "10.1/aaa", "研究甲标题")])
    check("provenance_positive", run_cli(["provenance", "--records", good]),
          0, "pass", expect_clean=True)
    bad = _rec("r1", "10.1/aaa", "研究甲标题")
    del bad["source_db"]
    badp = wjson(os.path.join(td, "rec_bad.json"), [bad])
    check("provenance_mutant_source_missing", run_cli(["provenance", "--records", badp]),
          1, "violation", must_codes=["SOURCE_MISSING"])


# ---------------------------------------------------------------- increment
def bench_increment():
    td = tempfile.mkdtemp()
    state = wjson(os.path.join(td, "state.json"),
                  {"watermark": {"last_seen_id": "W1", "timezone": "UTC"},
                   "window": {"start": "2026-12-01", "end": "2026-12-09", "timezone": "UTC"},
                   "seen_ids": ["W1"]})
    good = wjson(os.path.join(td, "fetch.json"),
                 {"batch_id": "b1", "records": [{"id": "W2", "kind": "new", "date": "2026-12-02"}]})
    check("increment_positive", run_cli(["increment", "--state", state, "--fetch", good]),
          0, "pass", expect_clean=True)
    bad = wjson(os.path.join(td, "fetch_bad.json"),
                {"batch_id": "b2", "records": [{"id": "W1", "kind": "new", "date": "2026-12-02"}]})
    check("increment_mutant_not_idempotent",
          run_cli(["increment", "--state", state, "--fetch", bad]),
          1, "violation", must_codes=["NOT_IDEMPOTENT"])


# ---------------------------------------------------------------- quality
def _assessment(with_evidence=True):
    paper_text = "设计句。样本句。测量句。统计句。"
    dims = []
    for name, quote in (("design", "设计句"), ("sample", "样本句"),
                        ("measurement", "测量句"), ("statistics", "统计句")):
        d = {"name": name, "judgment": "low"}
        if with_evidence:
            d["evidence"] = {"locator": "L1", "quote": quote}
        dims.append(d)
    return {"paper_id": "p1", "dimensions": dims,
            "bias": [{"domain": "selection", "state": "no_indication", "basis": "随机分组"}],
            "grade": "low", "grade_basis": "全部维度 low，按 worst_dimension 汇总为 low",
            "grading_rule": "worst_dimension"}, paper_text


def bench_quality():
    td = tempfile.mkdtemp()
    papers = os.path.join(td, "papers")
    os.makedirs(papers)
    a_ok, text = _assessment(with_evidence=True)
    wtext(os.path.join(papers, "p1.txt"), text)
    check("quality_positive",
          run_cli(["quality", "--assessment", wjson(os.path.join(td, "a.json"), a_ok),
                   "--papers", papers]), 0, "pass", expect_clean=True)
    a_bad, _ = _assessment(with_evidence=False)
    check("quality_mutant_judgment_no_evidence",
          run_cli(["quality", "--assessment", wjson(os.path.join(td, "a_bad.json"), a_bad),
                   "--papers", papers]), 1, "violation", must_codes=["JUDGMENT_NO_EVIDENCE"])


# ---------------------------------------------------------------- patent
def _patent(rid, number, prio, fam):
    return {"id": rid, "publication_number": number, "priority_number": prio, "family_id": fam,
            "legal_status": {"status": "granted", "source": "register", "query_date": "2026-12-01"},
            "risk": {"evidence_strength": "high", "uncertainty": "low"}}


def bench_patent():
    td = tempfile.mkdtemp()
    good = wjson(os.path.join(td, "p.json"), [_patent("p1", "CN123456789A", "CN2023001", "F1")])
    check("patent_positive", run_cli(["patent", "--records", good]), 0, "pass", expect_clean=True)
    bad = wjson(os.path.join(td, "p_bad.json"), [_patent("p1", "XX-BAD-123", "CN2023001", "F1")])
    check("patent_mutant_number_invalid", run_cli(["patent", "--records", bad]),
          1, "violation", must_codes=["NUMBER_INVALID"])
    fam = wjson(os.path.join(td, "p_fam.json"), [_patent("p1", "CN123456789A", "CN2023001", "F1"),
                                                 _patent("p2", "US12345678B2", "CN2023001", "F2")])
    check("patent_mutant_family_unmerged", run_cli(["patent", "--records", fam]),
          1, "violation", must_codes=["FAMILY_UNMERGED"])


# ---------------------------------------------------------------- archive
def bench_archive():
    td = tempfile.mkdtemp()
    root = os.path.join(td, "lib")
    os.makedirs(root)
    fp = wtext(os.path.join(root, "zhang2024mg.txt"), "paper body")
    good = wjson(os.path.join(td, "m.json"),
                 {"entries": [{"path": "zhang2024mg.txt", "sha256": sha_file(fp)}],
                  "naming_pattern": "^[a-z]+\\d{4}.*\\.txt$"})
    check("archive_positive",
          run_cli(["archive", "--manifest", good, "--root", root]), 0, "pass", expect_clean=True)
    bad = wjson(os.path.join(td, "m_bad.json"),
                {"entries": [{"path": "zhang2024mg.txt", "sha256": "0" * 64}],
                 "naming_pattern": "^[a-z]+\\d{4}.*\\.txt$"})
    check("archive_mutant_hash_mismatch",
          run_cli(["archive", "--manifest", bad, "--root", root]),
          1, "violation", must_codes=["HASH_MISMATCH"])


# ---------------------------------------------------------------- classify
def bench_classify():
    td = tempfile.mkdtemp()
    root = os.path.join(td, "lib")
    os.makedirs(root)
    wtext(os.path.join(root, "a.txt"), "content")
    good = wjson(os.path.join(td, "plan.json"),
                 {"actions": [{"op": "move", "path": "a.txt", "target": "sub/a.txt",
                               "basis": "按主题归位"}]})
    check("classify_positive",
          run_cli(["classify", "--plan", good, "--root", root]), 0, "pass", expect_clean=True)
    bad = wjson(os.path.join(td, "plan_bad.json"),
                {"actions": [{"op": "delete", "path": "a.txt", "basis": "重复文件"}]})
    check("classify_mutant_delete_unprotected",
          run_cli(["classify", "--plan", bad, "--root", root]),
          1, "violation", must_codes=["DELETE_UNPROTECTED"])


# ---------------------------------------------------------------- qa
def bench_qa():
    td = tempfile.mkdtemp()
    corpus = os.path.join(td, "corpus")
    os.makedirs(corpus)
    wtext(os.path.join(corpus, "doc.txt"), "镁合金支架 180 天质量损失约 42%。")

    def answer(quote):
        return {"question": "q", "answer": "镁合金支架 180 天质量损失约 42%。",
                "claims": [{"text": "c", "citations": [
                    {"file": "doc.txt", "locator": "L1", "quote": quote, "confidence": "高"}]}]}

    check("qa_positive",
          run_cli(["qa", "--answer", wjson(os.path.join(td, "a.json"), answer("180 天质量损失约 42%")),
                   "--corpus", corpus]), 0, "pass", expect_clean=True)
    check("qa_mutant_citation_not_found",
          run_cli(["qa", "--answer", wjson(os.path.join(td, "a_bad.json"), answer("根本不存在的引文")),
                   "--corpus", corpus]), 1, "violation", must_codes=["CITATION_NOT_FOUND"])


# ---------------------------------------------------------------- notes
def bench_notes():
    td = tempfile.mkdtemp()
    corpus = os.path.join(td, "corpus")
    os.makedirs(corpus)
    wtext(os.path.join(corpus, "doc.txt"), "正文")
    good = wjson(os.path.join(td, "n.json"),
                 {"notes": [{"id": "n1", "type": "highlight",
                             "source": {"file": "doc.txt"}, "text": "批注"}]})
    check("notes_positive", run_cli(["notes", "--notes", good, "--corpus", corpus]),
          0, "pass", expect_clean=True)
    bad = wjson(os.path.join(td, "n_bad.json"),
                {"notes": [{"id": "n1", "type": "highlight",
                            "source": {"file": "../escape.txt"}, "text": "批注"}]})
    check("notes_mutant_path_escape", run_cli(["notes", "--notes", bad, "--corpus", corpus]),
          1, "violation", must_codes=["PATH_ESCAPE"])


# ---------------------------------------------------------------- audit
def _result(td, art_sha):
    five = {k: {"evidence": "rep.json"} for k in
            ("screening_evidenced", "coverage_replayable", "multisource_traceable",
             "quality_graded", "library_consistent")}
    return {"status": "pass",
            "artifacts": {"report": {"path": "rep.json", "sha256": art_sha}},
            "metrics": {"five_points": five, "external_verified": None},
            "run": {"skill_version": "1.0.0", "tool_version": "1.0.0",
                    "model": "m", "permissions": "p", "budget": "b"},
            "lineage": {"case_id": "c", "inputs": []},
            "limits": []}


def bench_audit():
    td = tempfile.mkdtemp()
    rep = wjson(os.path.join(td, "rep.json"), {"ok": True})
    good = wjson(os.path.join(td, "result.json"), _result(td, sha_file(rep)))
    check("audit_positive", run_cli(["audit", "--result", good]), 0, "pass", expect_clean=True)
    bad = wjson(os.path.join(td, "result_bad.json"), _result(td, "0" * 64))
    check("audit_mutant_tampered",
          run_cli(["audit", "--result", bad]), 1, "violation",
          must_codes=["ARTIFACT_HASH_MISMATCH", "STATUS_DISHONEST"])


# ---------------------------------------------------------------- gain
def _side(case_id, x):
    return {"status": "pass",
            "metrics": {"coverage_rate": x},
            "run": {"model": "m", "permissions": "p", "budget": "b"},
            "lineage": {"case_id": case_id,
                        "inputs": [{"path": "in.json", "sha256": "a" * 64}]}}


def bench_gain():
    td = tempfile.mkdtemp()
    b = wjson(os.path.join(td, "b.json"), _side("case1", 0.6))
    s = wjson(os.path.join(td, "s.json"), _side("case1", 0.7))
    env = check("gain_positive", run_cli(["gain", "--baseline", b, "--skill", s]),
                0, "pass", expect_clean=True)
    ok = env is not None and abs(
        (env.get("metrics", {}).get("gain", {}).get("metric_deltas", {}) or {}
         ).get("coverage_rate", -9) - 0.1) < 1e-6
    RESULTS.append(("gain_positive_delta", ok,
                    "delta coverage_rate=+0.1" if ok else "delta wrong"))
    s_bad = wjson(os.path.join(td, "s_bad.json"), _side("case2", 0.7))
    check("gain_mutant_unfair", run_cli(["gain", "--baseline", b, "--skill", s_bad]),
          1, "violation", must_codes=["GAIN_UNFAIR_COMPARISON"])


# ---------------------------------------------------------------- spec / selftest
def bench_spec():
    for name in ("candidates", "reference", "records", "assessment", "manifest", "result"):
        env = check("spec_template_%s" % name, run_cli(["spec", "--name", name]),
                    0, "pass", expect_clean=True)
        if env is not None and "template" not in (env.get("metrics") or {}):
            RESULTS.append(("spec_template_%s_body" % name, False, "metrics.template missing"))
    # 回归（2026-12-09 修复）：assessment 模板 judgment 枚举曾与引擎
    # JUDGMENTS=("low","moderate","high_risk") 不一致、缺 grading_rule。
    _proc = run_cli(["spec", "--name", "assessment"])
    try:
        env = json.loads(_proc.stdout)
    except ValueError:
        env = {}
    tpl = (env.get("metrics") or {}).get("template") or {}
    dim = (tpl.get("dimensions") or [{}])[0]
    judge_hint = str(dim.get("judgment", ""))
    ok = ("low|" in judge_hint and "moderate|" in judge_hint
          and "low_risk|" not in judge_hint and "some_concerns" not in judge_hint
          and tpl.get("grading_rule"))
    RESULTS.append(("spec_assessment_enum_matches_engine", bool(ok),
                    "judgment=%r grading_rule=%r" % (judge_hint, tpl.get("grading_rule"))))


def bench_selftest():
    env = check("selftest", run_cli(["selftest"]), 0, "pass", expect_clean=True)
    n = ((env or {}).get("metrics", {}).get("selftest", {}) or {}).get("total", {}).get("pass", 0)
    RESULTS.append(("selftest_smoke_count", isinstance(n, int) and n > 0,
                    "smoke pass=%s" % n))


def main():
    if not os.path.isfile(SEEKIT):
        print("seekit.py not found at %s" % SEEKIT)
        return 1
    for fn in (bench_screen, bench_rank, bench_coverage, bench_dedup, bench_provenance,
               bench_increment, bench_quality, bench_patent, bench_archive, bench_classify,
               bench_qa, bench_notes, bench_audit, bench_gain, bench_spec, bench_selftest):
        fn()
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    total = len(RESULTS)
    for name, ok, detail in RESULTS:
        print("[%s] %s%s" % ("PASS" if ok else "FAIL", name,
                             "" if ok else "  -- " + detail))
    print("PASS %d/%d" % (passed, total))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
