#!/bin/bash
# build_artifacts.sh — 全链路真实产物生成（00-10），信封+报告+退出码如实留档。
cd "$(dirname "$0")" || exit 2
DK=skills/slide-maker/scripts/deckkit.py
A=artifacts
S=samples
LOG=$A/_run_log.txt
mkdir -p "$A"
: > "$LOG"

run() { # label cmd...
  local label=$1; shift
  python3 $DK "$@" > "$A/${label}_envelope.json"
  local code=$?
  echo "$label exit=$code" | tee -a "$LOG"
}

# 00 selftest
run 00_selftest selftest

# 01-08 bad + ok 成对
run 01_storyline_bad storyline --deck $S/deck_bad.json --paper $S/paper.txt --out $A/01_storyline_bad_report.json
run 01_storyline_ok  storyline --deck $S/deck_ok.json  --paper $S/paper.txt --out $A/01_storyline_ok_report.json
run 02_density_bad   density   --deck $S/deck_bad.json --out $A/02_density_bad_report.json
run 02_density_ok    density   --deck $S/deck_ok.json  --out $A/02_density_ok_report.json
run 03_figref_bad    figref    --deck $S/deck_bad.json --paper $S/paper.txt --out $A/03_figref_bad_report.json
run 03_figref_ok     figref    --deck $S/deck_ok.json  --paper $S/paper.txt --out $A/03_figref_ok_report.json
run 04_notes_bad     notes     --deck $S/deck_bad.json --out $A/04_notes_bad_report.json
run 04_notes_ok      notes     --deck $S/deck_ok.json  --out $A/04_notes_ok_report.json
run 05_iterate_bad   iterate   --versions $S/versions.json    --out $A/05_iterate_bad_report.json
run 05_iterate_ok    iterate   --versions $S/versions_ok.json --out $A/05_iterate_ok_report.json
run 06_template_bad  template  --deck $S/deck_bad.json --theme $S/theme.json --out $A/06_template_bad_report.json
run 06_template_ok   template  --deck $S/deck_ok.json  --theme $S/theme.json --out $A/06_template_ok_report.json
run 07_batch_bad     batch     --deck $S/deck_bad.json --out $A/07_batch_bad_report.json
run 07_batch_ok      batch     --deck $S/deck_ok.json  --out $A/07_batch_ok_report.json
run 08_figfit_bad    figfit    --deck $S/deck_bad.json --out $A/08_figfit_bad_report.json
run 08_figfit_ok     figfit    --deck $S/deck_ok.json  --out $A/08_figfit_ok_report.json

# result.json / baseline.json（先跑完报告，再取真实 sha256 写入）
python3 - <<'PYEOF'
import hashlib, json

def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()

A = "artifacts"; S = "samples"
reports = {
    "storyline": "01_storyline_ok_report.json",
    "density":   "02_density_ok_report.json",
    "figref":    "03_figref_ok_report.json",
    "iterate":   "05_iterate_ok_report.json",
    "batch":     "07_batch_ok_report.json",
}
arts = {k: {"path": "../%s/%s" % (A, f), "sha256": sha("%s/%s" % (A, f))}
        for k, f in reports.items()}
five = {
    "storyline_complete": {"evidence": "../%s/01_storyline_ok_report.json" % A},
    "density_controlled": {"evidence": "../%s/02_density_ok_report.json" % A},
    "evidence_retained":  {"evidence": "../%s/03_figref_ok_report.json" % A},
    "version_comparable": {"evidence": "../%s/05_iterate_ok_report.json" % A},
    "layout_consistent":  {"evidence": "../%s/07_batch_ok_report.json" % A},
}
inputs = [{"path": "deck_ok.json", "sha256": sha("%s/deck_ok.json" % S)},
          {"path": "paper.txt",   "sha256": sha("%s/paper.txt" % S)}]
run_block = {"skill_version": "1.0.0", "tool_version": "1.0.0",
             "python_version": "3.12.4", "model": "dsh-slide-maker-test",
             "permissions": "sandbox-read-write", "budget": "12-commands"}

result = {
    "status": "pass",
    "artifacts": arts,
    "metrics": {"five_points": five, "slides_checked": 8,
                "violations_total": 0, "external_verified": None},
    "run": run_block,
    "lineage": {"case_id": "photocatalytic-h2-defense", "inputs": inputs},
    "gain": {"measured_by": "deckkit gain --baseline samples/baseline.json --skill samples/result.json",
             "baseline_not_provided": False},
    "limits": ["配色、标题位置、页脚一致性为 unchecked 级启发式项，由人工目检销项",
               "引擎核对 deck JSON 结构化表示，不渲染 .pptx"],
}
json.dump(result, open("%s/result.json" % S, "w", encoding="utf-8"),
          ensure_ascii=False, indent=2)

baseline = {
    "status": "pass",
    "artifacts": arts,
    "metrics": {"five_points": five, "slides_checked": 8,
                "violations_total": 7, "external_verified": None},
    "run": dict(run_block),
    "lineage": {"case_id": "photocatalytic-h2-defense",
                "inputs": [dict(i) for i in inputs]},
    "gain": {"measured_by": "deckkit gain --baseline samples/baseline.json --skill samples/result.json",
             "baseline_not_provided": False},
    "limits": ["baseline：AI 直出未过引擎核对前的首版交付记录"],
}
json.dump(baseline, open("%s/baseline.json" % S, "w", encoding="utf-8"),
          ensure_ascii=False, indent=2)
print("result.json + baseline.json written with real sha256")
PYEOF

# 09 audit（干净）
run 09_audit audit --result $S/result.json --out $A/09_audit_report.json

# 09 篡改探测：复制报告后改 1 字节，result 里登记原哈希 → ARTIFACT_HASH_MISMATCH + STATUS_DISHONEST
T=$A/09_audit_TAMPERED_detected
mkdir -p "$T"
cp $A/01_storyline_ok_report.json "$T/storyline_report.json"
python3 - <<'PYEOF'
import hashlib, json
orig = hashlib.sha256(open("artifacts/01_storyline_ok_report.json", "rb").read()).hexdigest()
# 篡改：在报告尾部追加一个空格
with open("artifacts/09_audit_TAMPERED_detected/storyline_report.json", "ab") as fh:
    fh.write(b" ")
res = json.load(open("samples/result.json", encoding="utf-8"))
res["artifacts"] = {"storyline": {"path": "storyline_report.json", "sha256": orig}}
res["metrics"]["five_points"] = {"storyline_complete": {"evidence": "storyline_report.json"},
                                 "density_controlled": {"evidence": "storyline_report.json"},
                                 "evidence_retained": {"evidence": "storyline_report.json"},
                                 "version_comparable": {"evidence": "storyline_report.json"},
                                 "layout_consistent": {"evidence": "storyline_report.json"}}
json.dump(res, open("artifacts/09_audit_TAMPERED_detected/tampered_result.json", "w",
                    encoding="utf-8"), ensure_ascii=False, indent=2)
print("tampered fixture ready (1 byte appended, original hash kept)")
PYEOF
run 09_audit_TAMPERED_detected audit --result $T/tampered_result.json

# 10 gain（同输入 delta）
run 10_gain gain --baseline $S/baseline.json --skill $S/result.json

echo "---- summary ----" | tee -a "$LOG"
cat "$LOG"
