#!/usr/bin/env python3
"""syn_tool 自测：所有命令均有正向零误杀与变异必命中。"""
import copy
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures")
TOOL = os.path.join(HERE, "..", "scripts", "syn_tool.py")
TMP = tempfile.mkdtemp(prefix="topic-bench-")
checks = []

with open(os.path.join(FIXTURES, "good_result.json"), encoding="utf-8") as f:
    GOOD = json.load(f)


def run(*args):
    result = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True)
    try:
        return result.returncode, json.loads(result.stdout)
    except Exception:
        return result.returncode, {"raw": result.stdout[:200], "stderr": result.stderr[:200]}


def dump(name, value):
    path = os.path.join(TMP, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False)
    return path


def changed(name, fn, base=None):
    value = copy.deepcopy(base if base is not None else GOOD)
    fn(value)
    return dump(name, value)


def add(name, condition, detail=""):
    checks.append((name, condition, detail))


path = dump("good.json", GOOD)
rc, out = run("cite_check", path)
add("cite 正向：引用回路零误杀", rc == 0 and out.get("ok"), str(out))
rc, out = run("cite_check", changed("cite-missing.json", lambda d: d["claims"][0].update(citations=[])))
add("cite 变异：无引用必命中", rc == 1 and out.get("uncited_claims"), str(out))
rc, out = run("cite_check", changed("cite-dangling.json", lambda d: d["claims"][0]["citations"][0].update(record_id="R9")))
add("cite 变异：悬空引用必命中", rc == 1 and out.get("dangling_citations"), str(out))
rc, out = run("cite_check", changed("cite-location.json", lambda d: d["claims"][0]["citations"][0].pop("location")))
add("cite 变异：缺定位必命中", rc == 1 and any("location" in e for e in out.get("errors", [])), str(out))

rc, out = run("theme_check", path)
add("theme 正向：主题覆盖零误杀", rc == 0 and out.get("ok"), str(out))
rc, out = run("theme_check", changed("theme-empty.json", lambda d: d["themes"].append({"name": "空主题"})))
add("theme 变异：空主题必命中", rc == 1 and "空主题" in out.get("themes_without_claims", []), str(out))
rc, out = run("theme_check", changed("theme-weak.json", lambda d: [c.update(citations=[]) for c in d["claims"]]))
add("theme 变异：主题无带引用论断必命中", rc == 1 and out.get("themes_without_cited_claim"), str(out))

rc, out = run("schema", path)
add("schema 正向：附加字段契约零误杀", rc == 0 and out.get("ok"), str(out))
rc, out = run("schema", changed("schema-required.json", lambda d: d.pop("screening_criteria")))
add("schema 变异：缺筛选标准必命中", rc == 1, str(out))
rc, out = run("schema", changed("schema-count.json", lambda d: d["counts"].update(excluded=99)))
add("schema 变异：计数矛盾必命中", rc == 1, str(out))

rc, out = run("question_check", path)
add("question 正向：可检验问题零误杀", rc == 0 and out.get("ok"), str(out))
rc, out = run("question_check", changed("question-falsify.json", lambda d: d["research_question"].update(falsification_conditions=[])))
add("question 变异：缺可证伪条件必命中", rc == 1 and any("falsification" in e for e in out.get("errors", [])), str(out))

rc, out = run("search_check", path)
add("search 正向：检索覆盖零误杀", rc == 0 and out.get("ok"), str(out))
rc, out = run("search_check", changed("search-query.json", lambda d: d["search_log"][0].update(query="")))
add("search 变异：缺检索式必命中", rc == 1 and any("query" in e for e in out.get("errors", [])), str(out))

rc, out = run("novelty_check", path)
add("novelty 正向：最近邻差异零误杀", rc == 0 and out.get("ok"), str(out))
rc, out = run("novelty_check", changed("novelty-nearest.json", lambda d: d["novelty_claims"][0].update(nearest_record_ids=["R9"])))
add("novelty 变异：创新未回链最近邻必命中", rc == 1 and any("nearest_record_ids" in e for e in out.get("errors", [])), str(out))

rc, out = run("feasibility_check", path)
add("feasibility 正向：来源/假设前提零误杀", rc == 0 and out.get("ok"), str(out))
rc, out = run("feasibility_check", changed("feasibility-evidence.json", lambda d: d["feasibility"]["premises"][0].update(evidence=[])))
add("feasibility 变异：已核实前提无来源必命中", rc == 1 and any("evidence" in e for e in out.get("errors", [])), str(out))

rc, out = run("decision_check", path)
add("decision 正向：冲突与综合结论零误杀", rc == 0 and out.get("ok"), str(out))
rc, out = run("decision_check", changed("decision-mismatch.json", lambda d: d["conclusion"].update(feasibility_decision="feasible")))
add("decision 变异：综合结论与可行性不一致必命中", rc == 1 and any("不一致" in e for e in out.get("errors", [])), str(out))

prov_args = (path, "--input", os.path.join(FIXTURES, "case.json"), "--source-root", os.path.join(FIXTURES, "sources"))
rc, out = run("provenance_check", *prov_args)
add("provenance 正向：版本与哈希零误杀", rc == 0 and out.get("ok") and out.get("sources_checked") == 3, str(out))
bad_path = changed("provenance-hash.json", lambda d: d["sources"][0].update(sha256="0" * 64))
rc, out = run("provenance_check", bad_path, "--input", os.path.join(FIXTURES, "case.json"), "--source-root", os.path.join(FIXTURES, "sources"))
add("provenance 变异：来源哈希篡改必命中", rc == 1 and any("SHA-256" in e for e in out.get("errors", [])), str(out))

rc, out = run("quote_check", path, "--source-root", os.path.join(FIXTURES, "sources"),
              "--input", os.path.join(FIXTURES, "case.json"))
add("quote 正向：逐字引文回原文零误杀", rc == 0 and out.get("ok") and out.get("quotes_verbatim") == out.get("quotes_total"), str(out))
sub = os.path.join(TMP, "sub", "papers")
os.makedirs(sub, exist_ok=True)
for name in ("r1.txt", "r2.txt", "r3.txt"):
    with open(os.path.join(FIXTURES, "sources", name), encoding="utf-8") as src:
        with open(os.path.join(sub, name), "w", encoding="utf-8") as dst:
            dst.write(src.read())
rc, out = run("quote_check", path, "--source-root", TMP,
              "--input", os.path.join(FIXTURES, "case.json"))
add("quote 正向：子目录原文零误杀", rc == 0 and out.get("ok") and out.get("quotes_verbatim") == out.get("quotes_total"), str(out))
bad_path = changed("quote-fabricated.json", lambda d: d["claims"][0]["citations"][0].update(quote="方法M1在数据D9上得到F1=0.99"))
rc, out = run("quote_check", bad_path, "--source-root", os.path.join(FIXTURES, "sources"),
              "--input", os.path.join(FIXTURES, "case.json"))
add("quote 变异：编造引文必命中", rc == 1 and out.get("errors"), str(out))
bad_path = changed("quote-paraphrase.json", lambda d: d["novelty_claims"][0]["differences"][0]["citations"][0].update(quote="M1没有做任何约束处理"))
rc, out = run("quote_check", bad_path, "--source-root", os.path.join(FIXTURES, "sources"),
              "--input", os.path.join(FIXTURES, "case.json"))
add("quote 变异：改写复述冒充引文必命中", rc == 1 and any("引文" in e for e in out.get("errors", [])), str(out))
bad_path = changed("quote-case-input.json", lambda d: d["feasibility"]["premises"][2]["evidence"][0].update(quote="已有两台设备E"))
rc, out = run("quote_check", bad_path, "--source-root", os.path.join(FIXTURES, "sources"),
              "--input", os.path.join(FIXTURES, "case.json"))
add("quote 变异：case_input 引文与输入不符必命中", rc == 1 and any("case_input" in e for e in out.get("errors", [])), str(out))

rc, out = run("compute_check", path)
add("compute 正向：公式重算一致零误杀", rc == 0 and out.get("ok") and out.get("quantities_checked") == 1, str(out))
bad_path = changed("compute-fabricated.json", lambda d: d["quantities"][0].update(value=9.9))
rc, out = run("compute_check", bad_path)
add("compute 变异：手填数值与公式不符必命中", rc == 1 and any("≠" in e or "重算" in e for e in out.get("errors", [])), str(out))
bad_path = changed("compute-unsource.json", lambda d: d["quantities"][0]["inputs"][0].pop("quote"))
rc, out = run("compute_check", bad_path)
add("compute 变异：数字无回链必命中", rc == 1 and any("回链" in e for e in out.get("errors", [])), str(out))

rc, out = run("dedup_check", path)
add("dedup 正向：无重复记录零误杀", rc == 0 and out.get("ok"), str(out))


def _dup(d):
    d["records"].append({"id": "R4", "title": "合成M1研究", "doi": "10.0000/syn-r1", "origin": "search"})
    d["included"].append({"id": "R4", "title": "合成M1研究"})
bad_path = changed("dedup-dup.json", _dup)
rc, out = run("dedup_check", bad_path)
add("dedup 变异：同DOI重复计入included必命中", rc == 1 and any("重复" in e for e in out.get("errors", [])), str(out))
bad_path = changed("dedup-count.json", lambda d: d["counts"].update(included=99))
rc, out = run("dedup_check", bad_path)
add("dedup 变异：counts与included不符必命中", rc == 1 and any("counts.included" in e for e in out.get("errors", [])), str(out))

rc, out = run("gain_check", path)
add("gain 正向：对照契约零误杀", rc == 0 and out.get("ok"), str(out))
bad_path = changed("gain-handwritten.json", lambda d: d["gain"]["metrics"][0].update(baseline=10, skill=50, delta=999, reason=None))
rc, out = run("gain_check", bad_path)
add("gain 变异：手填delta≠skill-baseline必命中", rc == 1 and any("delta" in e for e in out.get("errors", [])), str(out))
bad_path = changed("gain-null.json", lambda d: d["gain"]["metrics"][0].update(reason=None))
rc, out = run("gain_check", bad_path)
add("gain 变异：未实测不写reason必命中", rc == 1 and any("reason" in e for e in out.get("errors", [])), str(out))
bad_path = changed("gain-diff-access.json", lambda d: d["gain"]["conditions"].update(skill_access="联网数据库"))
rc, out = run("gain_check", bad_path)
add("gain 变异：双方权限不同必命中", rc == 1 and any("权限" in e for e in out.get("errors", [])), str(out))

baseline = os.path.join(FIXTURES, "baseline_result.json")
rc, out = run("gain_compare", "--baseline", baseline, "--skill", path,
              "--source-root", os.path.join(FIXTURES, "sources"), "--input", os.path.join(FIXTURES, "case.json"))
add("gain_compare 正向：同输入下skill不劣化", rc == 0 and out.get("ok") and not out.get("regressed_metrics")
    and any(m["metric"] == "verbatim_quote_rate_percent" and m["delta"] > 0 for m in out.get("metrics", [])), str(out))
rc, out = run("gain_compare", "--baseline", path, "--skill", baseline,
              "--source-root", os.path.join(FIXTURES, "sources"), "--input", os.path.join(FIXTURES, "case.json"))
add("gain_compare 变异：劣化侧当skill必命中", rc == 1 and out.get("regressed_metrics"), str(out))
bad_path = changed("gain-case.json", lambda d: d.update(case_id="another-case"))
rc, out = run("gain_compare", "--baseline", bad_path, "--skill", path,
              "--source-root", os.path.join(FIXTURES, "sources"), "--input", os.path.join(FIXTURES, "case.json"))
add("gain_compare 变异：不同case_id必拒绝", rc == 1 and any("case_id" in e for e in out.get("errors", [])), str(out))

rc, out = run("verify_all", path, "--source-root", os.path.join(FIXTURES, "sources"),
              "--input", os.path.join(FIXTURES, "case.json"))
add("verify_all 正向：全闸闭环零误杀", rc == 0 and out.get("ok") and out.get("gates") == 13, str(out))
bad_path = changed("verify-bad.json", lambda d: d["claims"][0].update(citations=[]))
rc, out = run("verify_all", bad_path, "--source-root", os.path.join(FIXTURES, "sources"),
              "--input", os.path.join(FIXTURES, "case.json"))
add("verify_all 变异：任一闸失败总闸必命中", rc == 1 and out.get("failed_gates"), str(out))

passed = sum(1 for _, condition, _ in checks if condition)
for name, condition, detail in checks:
    print(("PASS" if condition else "FAIL"), name, ("| " + detail if not condition else ""))
print("total %d/%d" % (passed, len(checks)))
sys.exit(0 if passed == len(checks) else 1)
