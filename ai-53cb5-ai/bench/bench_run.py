#!/usr/bin/env python3
"""语境判别 Skill bench：正向零误杀 + 变异必命中。

仅使用 Python 标准库与临时合成/随包最小示例数据；不触碰正式案例材料。
正向：随包 examples/minimal 必须通过 extract/schema/coverage/evidence/boundary/audit/gain 全部闸。
变异：对合规 result.json 每次只注入一种缺陷，对应机检必须以退出码 1 报出指定错误码。
"""
import copy
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
TOOL = os.path.join(ROOT, "scripts", "context_tool.py")
DOCXER = os.path.join(ROOT, "examples", "make_demo_docx.py")
EX = os.path.join(ROOT, "examples", "minimal")
MANUSCRIPT = os.path.join(EX, "manuscript.txt")
CANDIDATES = os.path.join(EX, "candidates.json")
GOOD = os.path.join(EX, "result.json")
TMP = tempfile.mkdtemp(prefix="ctx-bench-")
checks = []


def run(*args):
    r = subprocess.run([sys.executable, TOOL, *map(str, args)],
                       capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:300], "stderr": r.stderr[:300]}


def add(name, condition, detail=""):
    checks.append((name, bool(condition), detail))


def dump(name, obj):
    path = os.path.join(TMP, name)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    return path


def codes(payload):
    return {v.get("code") for v in payload.get("violations", [])}


def mutate(fn):
    """深拷贝合规结果，注入一种缺陷，返回临时文件路径。"""
    with open(GOOD, encoding="utf-8") as fh:
        good = json.load(fh)
    return dump("mut_%d.json" % len(checks), fn(good))


def expect_hit(name, path, code, *cmd):
    rc, d = run(*cmd, path) if cmd else (None, None)
    return rc, d


with open(GOOD, encoding="utf-8") as fh:
    GOOD_OBJ = json.load(fh)

# ============ A. docx 合成与抽取闭环（extract）============
demo_docx = os.path.join(TMP, "demo.docx")
r = subprocess.run([sys.executable, DOCXER, MANUSCRIPT, CANDIDATES, demo_docx],
                   capture_output=True, text=True)
add("extract:演示docx合成", r.returncode == 0 and os.path.exists(demo_docx), r.stderr[:200])

text_out = os.path.join(TMP, "demo.txt")
cand_out = os.path.join(TMP, "demo_candidates.json")
rc, d = run("extract", demo_docx, "--case-id", "DEMO",
            "--text-out", text_out, "--candidates-out", cand_out)
add("extract:退出码0且8段", rc == 0 and d.get("paragraph_count") == 8, str(d)[:200])
hl = d.get("highlights", [])
add("extract:高亮5处且按序编号", rc == 0 and len(hl) == 5
    and [h["order"] for h in hl] == [1, 2, 3, 4, 5], str(hl)[:200])
with open(CANDIDATES, encoding="utf-8") as fh:
    want_quotes = [c["anchor_quote"] for c in sorted(
        json.load(fh)["candidates"], key=lambda c: int(c["locator"].split()[1]))]
add("extract:锚点引文逐字等于清单(文档序)", [h["quote"] for h in hl] == want_quotes, str(hl)[:300])
add("extract:锚点段号正确", [h["paragraph"] for h in hl] == [2, 5, 6, 7, 8], str(hl)[:200])
with open(MANUSCRIPT, encoding="utf-8") as fh:
    original = fh.read().rstrip("\n")
with open(text_out, encoding="utf-8") as fh:
    add("extract:文本闭环逐字一致", fh.read() == original)
with open(cand_out, encoding="utf-8") as fh:
    draft = json.load(fh)
add("extract:候选清单草稿ID按序", [c["candidate_id"] for c in draft["candidates"]]
    == ["DEMO-%d" % i for i in range(1, 6)], str(draft)[:200])

bad_docx = os.path.join(TMP, "bad.docx")
with open(bad_docx, "w", encoding="utf-8") as fh:
    fh.write("this is not a zip")
rc, d = run("extract", bad_docx)
add("extract:损坏docx必命中", rc == 1 and "INPUT_DOCX_UNREADABLE" in codes(d), str(d)[:200])

# ============ B. 正向零误杀：合规结果过全部闸 ============
rc, d = run("schema", GOOD)
add("正向:schema", rc == 0 and d["pass"] and not d["violations"], str(d)[:200])
rc, d = run("coverage", GOOD, "--candidates", CANDIDATES)
add("正向:coverage", rc == 0 and d["pass"], str(d)[:200])
rc, d = run("evidence", GOOD, "--text", MANUSCRIPT)
add("正向:evidence", rc == 0 and d["pass"], str(d)[:200])
rc, d = run("boundary", GOOD, "--candidates", CANDIDATES)
add("正向:boundary", rc == 0 and d["pass"], str(d)[:200])
rc, d = run("audit", GOOD, "--candidates", CANDIDATES, "--text", MANUSCRIPT)
add("正向:audit四合一", rc == 0 and d["pass"] and d["summary"]["candidates_answered"] == 5
    and d["summary"]["verdicts"] == {"应修改": 2, "应保留": 3}, str(d)[:300])

# ============ C. 变异必命中：coverage ============
p = mutate(lambda g: g["result"].pop())  # 删掉 DEMO-5
rc, d = run("coverage", p, "--candidates", CANDIDATES)
add("变异:候选缺项", rc == 1 and "COVERAGE_MISSING" in codes(d), str(d)[:200])

def add_extra(g):
    e = copy.deepcopy(g["result"][0])
    e["candidate_id"] = "DEMO-99"
    g["result"].append(e)
    return g
rc, d = run("coverage", mutate(add_extra), "--candidates", CANDIDATES)
add("变异:越界扩列", rc == 1 and "COVERAGE_EXTRA" in codes(d), str(d)[:200])

def dup_id(g):
    g["result"][1]["candidate_id"] = g["result"][0]["candidate_id"]
    return g
rc, d = run("coverage", mutate(dup_id), "--candidates", CANDIDATES)
add("变异:编号重复", rc == 1 and "COVERAGE_DUPLICATE" in codes(d), str(d)[:200])

# ============ D. 变异必命中：schema ============
def bad_verdict(g):
    g["result"][0]["verdict"] = "视情况而定"
    return g
rc, d = run("schema", mutate(bad_verdict))
add("变异:非二元判断", rc == 1 and "SCHEMA_VERDICT_NOT_BINARY" in codes(d), str(d)[:200])

def drop_field(g):
    del g["result"][0]["function"]
    return g
rc, d = run("schema", mutate(drop_field))
add("变异:缺语境功能字段", rc == 1 and "SCHEMA_FIELD_MISSING" in codes(d), str(d)[:200])

def drop_outer(g):
    del g["uncertainties"]
    return g
rc, d = run("schema", mutate(drop_outer))
add("变异:缺统一外层字段", rc == 1 and "SCHEMA_OUTER_MISSING" in codes(d), str(d)[:200])

def bad_status(g):
    g["status"] = "finished"
    return g
rc, d = run("schema", mutate(bad_status))
add("变异:status枚举外", rc == 1 and "SCHEMA_STATUS_INVALID" in codes(d), str(d)[:200])

def empty_evidence(g):
    g["result"][2]["evidence"] = []
    return g
rc, d = run("schema", mutate(empty_evidence))
add("变异:依据为空", rc == 1 and "SCHEMA_EVIDENCE_EMPTY" in codes(d), str(d)[:200])

# ============ E. 变异必命中：evidence ============
def fake_quote(g):
    g["result"][0]["evidence"][0]["quote"] = "该句由大模型自动生成，痕迹明显"
    return g
rc, d = run("evidence", mutate(fake_quote), "--text", MANUSCRIPT)
add("变异:引文未逐字回原文", rc == 1 and "EVIDENCE_QUOTE_NOT_FOUND" in codes(d), str(d)[:200])

def loc_overflow(g):
    g["result"][0]["evidence"][0]["locator"] = "para 99"
    return g
rc, d = run("evidence", mutate(loc_overflow), "--text", MANUSCRIPT)
add("变异:定位超范围", rc == 1 and "EVIDENCE_LOCATOR_INVALID" in codes(d), str(d)[:200])

def loc_wrong(g):
    g["result"][0]["evidence"][0]["locator"] = "para 3"
    return g
rc, d = run("evidence", mutate(loc_wrong), "--text", MANUSCRIPT)
add("变异:定位段不含引文", rc == 1 and "EVIDENCE_LOCATOR_MISMATCH" in codes(d), str(d)[:200])

# ============ F. 变异必命中：boundary ============
def rewrite_key(g):
    g["result"][1]["rewrite_suggestion"] = "我们的方法在长文档摘要上具有一定优势。"
    return g
rc, d = run("boundary", mutate(rewrite_key), "--candidates", CANDIDATES)
add("变异:夹带改写稿字段", rc == 1 and "BOUNDARY_REWRITE_KEY" in codes(d), str(d)[:200])

def no_preserve(g):
    del g["result"][1]["handling"]["preserve"]
    return g
rc, d = run("boundary", mutate(no_preserve), "--candidates", CANDIDATES)
add("变异:应修改缺不可丢失信息", rc == 1 and "BOUNDARY_PRESERVE_MISSING" in codes(d), str(d)[:200])

def no_protect(g):
    del g["result"][0]["handling"]["protect"]
    return g
rc, d = run("boundary", mutate(no_protect), "--candidates", CANDIDATES)
add("变异:应保留缺保护说明", rc == 1 and "BOUNDARY_PROTECT_MISSING" in codes(d), str(d)[:200])

def touch_locked(g):
    g["result"][3]["verdict"] = "应修改"  # DEMO-4 位于锁定段 para 6
    g["result"][3]["handling"] = {"direction": "删除并列指标表述。",
                                  "preserve": "保留实验数据集名称。"}
    return g
rc, d = run("boundary", mutate(touch_locked), "--candidates", CANDIDATES)
add("变异:锁定段判应修改", rc == 1 and "BOUNDARY_LOCKED_SEGMENT" in codes(d), str(d)[:200])

# ============ G. audit 聚合：一份结果多种缺陷同时报出 ============
def multi(g):
    g["result"][0]["verdict"] = "待定"
    g["result"][1]["evidence"][0]["quote"] = "编造的引文"
    return g
rc, d = run("audit", mutate(multi), "--candidates", CANDIDATES, "--text", MANUSCRIPT)
add("变异:audit多缺陷齐报", rc == 1
    and {"SCHEMA_VERDICT_NOT_BINARY", "EVIDENCE_QUOTE_NOT_FOUND"} <= codes(d), str(d)[:300])

# ============ H. gain：同输入对照与不公平拒绝 ============
baseline = copy.deepcopy(GOOD_OBJ)
baseline["result"][1]["evidence"] = []                       # 依据缺失
baseline["result"][1]["features"] = ""                     # 字段不完整
baseline["result"][2]["evidence"][0]["quote"] = "AI 味很重的句子"  # 非逐字引文
baseline["uncertainties"] = []
base_path = dump("baseline_result.json", baseline)
rc, d = run("gain", base_path, GOOD, "--candidates", CANDIDATES, "--text", MANUSCRIPT)
ok = (rc == 0 and d["pass"] and d["case_id"] == "DEMO"
      and d["delta"]["evidence_verbatim"] >= 2
      and d["delta"]["entries_fully_complete"] >= 1
      and d["unmeasured"]["wall_time_seconds"] is None
      and "context_tool.py gain" in d["measured_by"])
add("gain:同输入正向对照", ok, str(d)[:300])

def wrong_case(g):
    g["case_id"] = "C01"
    return g
rc, d = run("gain", mutate(wrong_case), GOOD)
add("gain:case_id不符拒绝", rc == 1 and "GAIN_CASE_MISMATCH" in codes(d), str(d)[:200])

fewer = copy.deepcopy(GOOD_OBJ)
fewer["result"] = fewer["result"][:4]
rc, d = run("gain", dump("fewer.json", fewer), GOOD)
add("gain:候选集不符拒绝", rc == 1 and "GAIN_CANDIDATE_MISMATCH" in codes(d), str(d)[:200])

# ============ 汇总 ============
passed = sum(1 for _, ok, _ in checks if ok)
for name, ok, detail in checks:
    if not ok:
        print("FAIL %s :: %s" % (name, detail))
print("%d/%d PASS" % (passed, len(checks)))
sys.exit(0 if passed == len(checks) else 1)
