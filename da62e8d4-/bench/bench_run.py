#!/usr/bin/env python3
"""自测 bench：read_tool（证据逐字回链/支持度分档/交付校验）
+ reprokit（复现清单/报告闭环/真算不编造审计/敏感性双签名）
+ gain_report（同输入对照）+ exception_check（6 类失败情形三要素）。
原则：正向零误杀 + 变异必命中。"""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
READ = os.path.join(HERE, "..", "scripts", "read_tool.py")
REPRO = os.path.join(HERE, "..", "scripts", "reprokit.py")
GAIN = os.path.join(HERE, "..", "scripts", "gain_report.py")
EXC = os.path.join(HERE, "..", "scripts", "exception_check.py")
TMP = tempfile.mkdtemp()
checks = []


def run(tool, *a):
    r = subprocess.run([sys.executable, tool, *a], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": (r.stdout + r.stderr)[:200]}


def run_out(tool, out, *a):
    """reprokit 系命令 stdout 前有 'written:' 行；改为读 --out 落盘 JSON。"""
    r = subprocess.run([sys.executable, tool, *a], capture_output=True, text=True)
    try:
        return r.returncode, json.load(open(out, encoding="utf-8"))
    except Exception:
        return r.returncode, {"raw": (r.stdout + r.stderr)[:200]}


def dump(n, o):
    p = os.path.join(TMP, n)
    json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p


def add(n, c, d=""):
    checks.append((n, c, d))


# ============ read_tool（历史已验证，原样保留） ============
SRC = "我们在45例样本中观察到显著差异。机制研究表明X蛋白起关键作用。"
srcp = os.path.join(TMP, "src.txt")
open(srcp, "w", encoding="utf-8").write(SRC)

GOOD = {"case_id": "c1", "status": "issues", "material_version": "v1",
        "answers": [{"id": "A1", "question": "样本量?", "answer": "45例", "support": "full",
                     "evidence": [{"quote": "我们在45例样本中观察到显著差异", "location": "结果第1段"}]},
                    {"id": "A2", "question": "机制?", "answer": "X蛋白", "support": "partial",
                     "evidence": [{"quote": "机制研究表明X蛋白起关键作用", "location": "讨论"}]}],
        "gain": {}, "unchecked": [], "sources": [], "uncertainty": [], "change_log": []}

rc, d = run(READ, "support_check", dump("g.json", GOOD), "--text", srcp)
add("support正向:引文都在原文", rc == 0 and d.get("ok"), str(d)[:150])

bad = json.loads(json.dumps(GOOD)); bad["answers"][0]["evidence"] = [{"quote": "这句话原文里没有", "location": "x"}]
rc, d = run(READ, "support_check", dump("b1.json", bad), "--text", srcp)
add("support变异:引文不在原文被抓", rc == 1 and d.get("quote_not_in_source"), str(d.get("quote_not_in_source"))[:140])

bad = json.loads(json.dumps(GOOD)); bad["answers"][0]["support"] = "high"
rc, d = run(READ, "support_check", dump("b2.json", bad), "--text", srcp)
add("support变异:支持度非法被抓", rc == 1 and d.get("missing_support_level"), str(d.get("missing_support_level")))

bad = json.loads(json.dumps(GOOD)); bad["answers"][0]["evidence"] = []
rc, d = run(READ, "support_check", dump("b3.json", bad), "--text", srcp)
add("support变异:full无证据被抓", rc == 1 and any("无证据" in e for e in d.get("errors", [])), str(d.get("errors"))[:140])

rc, d = run(READ, "support_check", dump("g.json", GOOD))
add("support无原文:仅结构校验零误杀", rc == 0 and d.get("ok"), str(d)[:150])

rc, d = run(READ, "schema", dump("g.json", GOOD))
add("schema正向:合规零误杀", rc == 0 and d.get("ok"), str(d.get("errors"))[:150])

bad = json.loads(json.dumps(GOOD)); bad.pop("material_version")
rc, d = run(READ, "schema", dump("b4.json", bad))
add("schema变异:缺material_version->失败", rc == 1, str(d.get("errors"))[:120])

# ============ reprokit checklist（复现清单：找得齐机检） ============
CHK = {"items": [
    {"item": "候选方法代码", "kind": "code", "source": "case包 methods.py", "version": "sha:abc123", "status": "found"},
    {"item": "积分区间数据", "kind": "data", "source": "论文 §2", "version": "v1", "status": "found"},
    {"item": "n_grid 参数", "kind": "params", "source": "§3.1", "version": "v1", "status": "found"},
    {"item": "python 依赖", "kind": "deps", "source": "env.json", "version": "3.12", "status": "found"},
    {"item": "许可证", "kind": "license", "source": "论文未附仓库", "version": "", "status": "missing",
     "missing_reason": "原始仓库未公开", "blocking_step": "无法核对原始实现，改用独立重实现"}]}
rc, d = run_out(REPRO, os.path.join(TMP, "chk_out.json"), "checklist", "--file", dump("chk.json", CHK), "--out", os.path.join(TMP, "chk_out.json"))
add("checklist正向:五类齐全缺失显式登记", rc == 0 and d.get("ok"), str(d)[:200])

bad = json.loads(json.dumps(CHK)); bad["items"][4] = {"item": "许可证", "kind": "license", "status": "missing"}
rc, d = run_out(REPRO, os.path.join(TMP, "o.json"), "checklist", "--file", dump("chk_bad.json", bad), "--out", os.path.join(TMP, "o.json"))
add("checklist变异:缺失未登记原因被抓", rc == 2 and not d.get("ok"), str(d.get("problems"))[:160])

bad = json.loads(json.dumps(CHK)); bad["items"] = bad["items"][:3]
rc, d = run_out(REPRO, os.path.join(TMP, "o.json"), "checklist", "--file", dump("chk_bad2.json", bad), "--out", os.path.join(TMP, "o.json"))
add("checklist变异:类别未覆盖被抓", rc == 2 and any("未覆盖" in p for p in d.get("problems", [])), str(d.get("problems"))[:160])

# ============ reprokit report（七环节闭环机检 + 报告生成） ============
WORK = os.path.join(TMP, "work"); os.makedirs(WORK, exist_ok=True)
open(os.path.join(WORK, "runA.txt"), "w").write("I=0.4596938633\n")
cmp_rows = [{"metric": "I", "method": "A", "paper": 0.4597, "repro": 0.4596938633, "tolerance": 0.02,
             "abs_err": 6.14e-06, "rel_err": 1.34e-05, "numerical_grade": "复现一致",
             "evidence_grade": "T3", "verdict": "复现一致 × T3", "location": "Table 1"}]
st_rows = [{"metric": "I", "method": "A", "n": 5, "mean": 0.45974, "std": 0.0001,
            "ci95": [0.4596, 0.4599], "paper": 0.4597, "paper_in_ci": True}]
json.dump({"rows": cmp_rows}, open(os.path.join(WORK, "compare.json"), "w"), ensure_ascii=False)
json.dump({"rows": st_rows}, open(os.path.join(WORK, "stats.json"), "w"), ensure_ascii=False)
json.dump({"python": "3.12"}, open(os.path.join(WORK, "env.json"), "w"))

FULL = {"case_id": "c1", "status": "success", "sources": ["Table 1"], "uncertainty": [], "missing_materials": [],
        "gain": {}, "change_log": [{"time_utc": "t", "change": "init"}],
        "reproduction_checklist": CHK["items"],
        "environment": {"snapshot_file": os.path.join(WORK, "env.json"), "mismatch_vs_paper": []},
        "parameter_table": [{"method": "A", "name": "n_grid", "value": 100, "source_class": "paper", "location": "§3.1", "notes": ""}],
        "metric_card": [{"metric": "I", "paper": {"definition": "梯形", "data_split": "-", "aggregation": "-", "precision": "4位", "location": "Table 1"},
                          "repro": {"definition": "梯形", "data_split": "-", "aggregation": "-", "precision": "4位", "location": "runA"}}],
        "runs": [{"method": "A", "command": "python3 methods.py --n 100", "seed": 42, "seeds": [42],
                  "wall_time_s": 0.01, "output_file": os.path.join(WORK, "runA.txt")}],
        "statistics": st_rows, "sensitivity": [], "comparison": cmp_rows,
        "attribution": [{"metric": "I", "cause": "统计波动", "evidence": "CI 内含原文值"}],
        "verdict_summary": "可复现（复现一致 × T3，残差为截断量级）"}
rp = dump("full.json", FULL)
rc, d = run_out(REPRO, os.path.join(TMP, "rep_closure.json"), "report", "--result", rp, "--out", os.path.join(TMP, "rep.md"))
add("report正向:七环节闭环通过", rc == 0 and d.get("ok"), str(d.get("missing_stages"))[:150])
md_ok = os.path.isfile(os.path.join(TMP, "rep.md")) and "可复现" in open(os.path.join(TMP, "rep.md"), encoding="utf-8").read()
add("report正向:md 实际生成含分级结论", md_ok, "")

bad = json.loads(json.dumps(FULL)); bad["attribution"] = []
rc, d = run_out(REPRO, os.path.join(TMP, "rep2_closure.json"), "report", "--result", dump("full_bad.json", bad), "--out", os.path.join(TMP, "rep2.md"))
add("report变异:缺归因环节被抓", rc == 2 and "差异归因" in str(d.get("missing_stages")), str(d.get("missing_stages"))[:150])

bad = json.loads(json.dumps(FULL)); bad["verdict_summary"] = "看起来还行"
rc, d = run_out(REPRO, os.path.join(TMP, "rep3_closure.json"), "report", "--result", dump("full_bad2.json", bad), "--out", os.path.join(TMP, "rep3.md"))
add("report变异:结论未分级被抓", rc == 2, str(d.get("missing_stages"))[:150])

# ============ reprokit audit（真算不编造机检） ============
rc, d = run_out(REPRO, os.path.join(TMP, "audit.json"), "audit", "--result", rp, "--work", WORK, "--out", os.path.join(TMP, "audit.json"))
add("audit正向:数值与产物一致", rc == 0 and d.get("ok"), str(d.get("problems"))[:200])

bad = json.loads(json.dumps(FULL)); bad["comparison"][0]["repro"] = 0.46  # 手填数
rc, d = run_out(REPRO, os.path.join(TMP, "o.json"), "audit", "--result", dump("aud_bad.json", bad), "--work", WORK, "--out", os.path.join(TMP, "o.json"))
add("audit变异:手填repro与产物不一致被抓", rc == 2 and not d.get("ok"), str(d.get("problems"))[:180])

bad = json.loads(json.dumps(FULL)); bad["runs"][0]["output_file"] = "/app/work/runs/not_exist.txt"
rc, d = run_out(REPRO, os.path.join(TMP, "o.json"), "audit", "--result", dump("aud_bad2.json", bad), "--work", WORK, "--out", os.path.join(TMP, "o.json"))
add("audit变异:幽灵output_file被抓", rc == 2 and any("不存在" in p for p in d.get("problems", [])), str(d.get("problems"))[:180])

W2 = os.path.join(TMP, "work2"); os.makedirs(W2, exist_ok=True)  # 空 work：未跑先写
rc, d = run_out(REPRO, os.path.join(TMP, "o.json"), "audit", "--result", rp, "--work", W2, "--out", os.path.join(TMP, "o.json"))
add("audit变异:无compare产物先写结论被抓", rc == 2 and any("compare" in p for p in d.get("problems", [])), str(d.get("problems"))[:180])

# ============ reprokit sensitivity（evaluate(**params) 与 evaluate(cfg) 双签名） ============
m1 = os.path.join(TMP, "m_kwargs.py")
open(m1, "w").write("def evaluate(n_grid=100):\n    import math\n    h=1.0/n_grid\n    return {'I': h*(0.5+sum(math.sin(i*h) for i in range(1,n_grid))+0.5*math.sin(1))}\n")
grid = {"func": "evaluate", "baseline": {"n_grid": 100}, "params": [{"name": "n_grid", "values": [50, 100, 200]}],
        "metrics": ["I"], "tolerance": 0.02}
rc, d = run_out(REPRO, os.path.join(TMP, "sens1.json"), "sensitivity", "--method", m1, "--grid", dump("grid.json", grid), "--out", os.path.join(TMP, "sens1.json"))
add("sensitivity正向:kwargs签名可跑", rc == 0, str(d)[:150])

m2 = os.path.join(TMP, "m_dict.py")
open(m2, "w").write("def evaluate(cfg):\n    n=cfg['n_grid']\n    import math\n    h=1.0/n\n    return {'I': h*(0.5+sum(math.sin(i*h) for i in range(1,n))+0.5*math.sin(1))}\n")
rc, d = run_out(REPRO, os.path.join(TMP, "sens2.json"), "sensitivity", "--method", m2, "--grid", dump("grid2.json", grid), "--out", os.path.join(TMP, "sens2.json"))
add("sensitivity正向:dict签名可跑", rc == 0, str(d)[:150])

mbad = os.path.join(TMP, "m_bad.py")
open(mbad, "w").write("x = 1\n")
rc, d = run_out(REPRO, os.path.join(TMP, "o.json"), "sensitivity", "--method", mbad, "--grid", dump("grid3.json", grid), "--out", os.path.join(TMP, "o.json"))
add("sensitivity变异:无evaluate入口被抓", rc == 2, str(d)[:150])

# ============ gain_report（使用增益：同输入同权限对照） ============
GB = {"case_id": "c1", "agent": "baseline",
      "metrics": {"answers_with_evidence": 3, "quotes_verbatim_verified": 0, "closure_stages": 3,
                  "model_requests": 12, "wall_time_s": 600}}
GS = {"case_id": "c1", "agent": "skill",
      "metrics": {"answers_with_evidence": 8, "quotes_verbatim_verified": 8, "closure_stages": 7,
                  "model_requests": 9, "wall_time_s": 480}}
rc, d = run(GAIN, "--baseline", dump("gb.json", GB), "--skill", dump("gs.json", GS), "--out", os.path.join(TMP, "gain.json"))
add("gain正向:同输入对照算出提升", rc == 0 and d.get("ok") and d.get("quality_improved_metrics") >= 2, str(d)[:160])

bad = json.loads(json.dumps(GS)); bad["case_id"] = "other"
rc, d = run(GAIN, "--baseline", dump("gb2.json", GB), "--skill", dump("gs_bad.json", bad), "--out", os.path.join(TMP, "o.json"))
add("gain变异:case_id不一致对照无效", rc == 2 and not d.get("same_input_verified"), str(d.get("problems"))[:150])

bad = json.loads(json.dumps(GS)); bad["metrics"].pop("wall_time_s")
rc, d = run(GAIN, "--baseline", dump("gb3.json", GB), "--skill", dump("gs_bad2.json", bad), "--out", os.path.join(TMP, "o.json"))
add("gain变异:指标集不对齐被抓", rc == 2, str(d.get("problems"))[:150])

# ============ exception_check（题面点名 6 类失败情形） ============
EXC_T = {"exceptions": [
    {"type": "仓库不可访问", "signal": "clone/下载 404 或超时", "action": "降级为独立重实现并降证据等级至 T3", "register": "missing_materials"},
    {"type": "依赖冲突", "signal": "import 失败或版本不满足", "action": "记录 env.json 不一致，仅用标准库路径", "register": "uncertainty"},
    {"type": "算力不足", "signal": "运行超时或内存不足", "action": "缩小网格/种子数并声明偏离", "register": "status_reason"},
    {"type": "数据需申请", "signal": "数据页要求协议签署", "action": "登记缺失并标注人工接管入口", "register": "missing_materials"},
    {"type": "评价脚本缺失", "signal": "仓库无评测入口", "action": "用 compare 自建带容差对照并声明口径", "register": "uncertainty"},
    {"type": "结果对不上", "signal": "rel_err 超事前容差", "action": "走 8 类归因逐条排除", "register": "attribution"}]}
rc, d = run(EXC, "--table", dump("exc.json", EXC_T), "--out", os.path.join(TMP, "exc_out.json"))
add("exception正向:6类三要素齐全", rc == 0 and d.get("ok"), str(d.get("problems"))[:160])

bad = json.loads(json.dumps(EXC_T)); bad["exceptions"] = bad["exceptions"][:5]
rc, d = run(EXC, "--table", dump("exc_bad.json", bad), "--out", os.path.join(TMP, "o.json"))
add("exception变异:漏点名情形被抓", rc == 2 and any("结果对不上" in p for p in d.get("problems", [])), str(d.get("problems"))[:150])

bad = json.loads(json.dumps(EXC_T)); bad["exceptions"][0]["action"] = "注意"
rc, d = run(EXC, "--table", dump("exc_bad2.json", bad), "--out", os.path.join(TMP, "o.json"))
add("exception变异:笼统动作被抓", rc == 2 and any("action" in p for p in d.get("problems", [])), str(d.get("problems"))[:150])

# ============ 汇总 ============
ok = sum(1 for _, c, _ in checks if c)
for n, c, dd in checks:
    print(("PASS" if c else "FAIL"), n, ("| " + dd if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
