#!/usr/bin/env python3
"""trend_tool 自测：趋势时间证据回路、年度分布真算、逐字引文回链、代表作覆盖、
增益对照防编造、交付校验、闭环。正向零误杀 + 变异必命中。"""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "trend_tool.py")
TMP = tempfile.mkdtemp()
checks = []


def run(*a):
    r = subprocess.run([sys.executable, TOOL, *a], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:150]}


def dump(n, o):
    p = os.path.join(TMP, n); json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False); return p


def add(n, c, d=""):
    checks.append((n, c, d))


# GOOD：满足全部机检（含 trigger/terms/why/criteria/quote/增益声明）
GOOD = {"case_id": "c1", "status": "issues", "analysis_version": "v1",
        "records": [
            {"id": "R1", "title": "A", "year": 2019, "topic": "机制X",
             "text": "机制X在细胞模型中被首次验证，2021年出现拐点。"},
            {"id": "R2", "title": "B", "year": 2023, "topic": "深度学习",
             "text": "深度学习把机制X扩展到人群队列，长期随访仍然缺失。"}],
        "trends": [{"id": "T1", "text": "机制X上升", "year_range": "2018-2024", "direction": "rise",
                    "citations": [{"record_id": "R1", "location": "图2", "quote": "出现拐点"},
                                  {"record_id": "R2", "location": "第3段", "quote": "扩展到人群队列"}]}],
        "evolution": [
            {"stage": "早期", "period": "2018-2020", "terms": ["机制X"],
             "trigger": "2019 首验(R1)", "citations": [{"record_id": "R1", "location": "图2"}]},
            {"stage": "成熟", "period": "2021-2024", "terms": ["机制X", "深度学习"],
             "trigger": "2023 方法迁移(R2)", "citations": [{"record_id": "R2", "location": "第3段"}]}],
        "gaps": [{"text": "无长期随访",
                  "evidence": "排除证据: PubMed/CNKI/WoS 三库检索 '机制X AND long-term follow-up' 均0命中(2024-10)"}],
        "representative_works": [
            {"period": "2019", "record_id": "R1", "why": "方法首创", "criteria": "各阶段方法首创+时间分布峰值,不只总被引"},
            {"period": "2023", "record_id": "R2", "why": "尺度扩展", "criteria": "各阶段方法首创+时间分布峰值,不只总被引"}],
        "gain": {"baseline_traceability": 0.5, "skill_traceability": 1.0,
                 "protocol": "同case.json同文献集同权限各跑一次,统计可回链论断比例",
                 "inputs_identical": True, "permissions_identical": True,
                 "command": "python3 scripts/trend_tool.py gain_report result.json"},
        "unchecked": [], "sources": [], "uncertainty": [], "change_log": []}

G = dump("g.json", GOOD)

# ---- 既有回归：trend_check / schema（保留自 v95689，已验证有效） ----
rc, d = run("trend_check", G)
add("trend正向:时间证据闭合", rc == 0 and d.get("ok"), str(d)[:150])

bad = json.loads(json.dumps(GOOD)); bad["trends"][0].pop("year_range")
rc, d = run("trend_check", dump("b1.json", bad))
add("trend变异:缺时间被抓", rc == 1 and d.get("trends_without_time"), str(d.get("trends_without_time")))

bad = json.loads(json.dumps(GOOD)); bad["trends"][0]["citations"] = [{"record_id": "R9", "location": "p1"}]
rc, d = run("trend_check", dump("b2.json", bad))
add("trend变异:悬空引用被抓", rc == 1 and d.get("dangling_citations"), str(d.get("dangling_citations")))

bad = json.loads(json.dumps(GOOD)); bad["trends"][0]["citations"] = []
rc, d = run("trend_check", dump("b3.json", bad))
add("trend变异:趋势无引用被抓", rc == 1 and any("无引用" in e for e in d.get("errors", [])), str(d.get("errors")))

bad = json.loads(json.dumps(GOOD)); bad["gaps"][0].pop("evidence")
rc, d = run("trend_check", dump("b4.json", bad))
add("trend变异:空白无证据被抓", rc == 1 and any("排除证据" in e for e in d.get("errors", [])), str(d.get("errors")))

bad = json.loads(json.dumps(GOOD)); bad["evolution"][0].pop("stage")
rc, d = run("trend_check", dump("b5.json", bad))
add("trend变异:演化缺阶段被抓", rc == 1 and any("stage" in e for e in d.get("errors", [])), str(d.get("errors")))

bad = json.loads(json.dumps(GOOD)); bad["evolution"][0].pop("trigger")
rc, d = run("trend_check", dump("b5b.json", bad))
add("trend变异:演化缺触发被抓(何时因何变化)", rc == 1 and any("trigger" in e for e in d.get("errors", [])), str(d.get("errors")))

rc, d = run("schema", G)
add("schema正向:合规零误杀", rc == 0 and d.get("ok"), str(d.get("errors")))

bad = json.loads(json.dumps(GOOD)); bad["representative_works"][0].pop("record_id")
rc, d = run("schema", dump("b6.json", bad))
add("schema变异:代表作缺record_id->失败", rc == 1, str(d.get("errors"))[:120])

# ---- 新增：yearstats 年度分布真算 ----
rc, d = run("yearstats", G)
add("yearstats正向:从records算出分布且趋势有支撑",
    rc == 0 and d.get("ok") and d.get("year_counts") == {"2019": 1, "2023": 1}
    and d.get("computed_from_records") and "2023" in d.get("yoy_growth", {})
    and "深度学习" in d.get("topic_stats", {}), str(d)[:160])

bad = json.loads(json.dumps(GOOD))
bad["records"] = [{"id": "R1", "year": 2019}, {"id": "R2", "year": 2019},
                  {"id": "R3", "year": 2019}, {"id": "R4", "year": 2021}]
bad["trends"][0]["year_range"] = "2019-2021"; bad["trends"][0]["direction"] = "rise"
bad["trends"][0]["citations"] = [{"record_id": "R1", "location": "p1"}]
rc, d = run("yearstats", dump("y1.json", bad))
add("yearstats变异:方向与分布冲突被抓(以分布为准)",
    rc == 1 and d.get("trend_direction_conflicts"), str(d.get("errors"))[:150])

bad = json.loads(json.dumps(GOOD)); bad["trends"][0]["year_range"] = "2001-2005"
rc, d = run("yearstats", dump("y2.json", bad))
add("yearstats变异:区间无数据支撑被抓", rc == 1 and "T1" in d.get("trends_without_data_support", []),
    str(d.get("errors"))[:150])

# 孤立尖峰识别：区分离散波动与真实拐点（题面突破方向1点名）
SPK = json.loads(json.dumps(GOOD))
SPK["records"] = [{"id": "R%d" % i, "year": y} for i, y in
                  enumerate([2018, 2019, 2020, 2020, 2020, 2020, 2020, 2021, 2022])]
SPK["trends"] = [{"id": "T1", "text": "峰值", "year_range": "2018-2022",
                  "citations": [{"record_id": "R1", "location": "p1"}]}]
rc, d = run("yearstats", dump("y3.json", SPK))
add("yearstats正向:孤立尖峰标记为待核验离散波动",
    rc == 0 and 2020 in d.get("isolated_spikes_verify_not_fluctuation", []), str(d.get("isolated_spikes"))[:120])

# ---- 新增：quote_check 逐字引文回原文 + 定位到句/字段 ----
rc, d = run("quote_check", G)
add("quote正向:逐字引文回链且定位到句/字段",
    rc == 0 and d.get("ok") and d.get("citations_checked") == 2 and d.get("skipped_no_source_text") == 0,
    str(d)[:160])

bad = json.loads(json.dumps(GOOD))
bad["trends"][0]["citations"][0]["quote"] = "完全没写过的编造句"
rc, d = run("quote_check", dump("q1.json", bad))
add("quote变异:编造引文被抓(回原文失败)", rc == 1 and d.get("quotes_not_in_source"), str(d)[:150])

bad = json.loads(json.dumps(GOOD))
bad["trends"][0]["citations"][1]["location"] = "见文献里"
rc, d = run("quote_check", dump("q2.json", bad))
add("quote变异:定位未到句/字段被抓", rc == 1 and d.get("location_not_sentence_or_field"), str(d)[:150])

bad = json.loads(json.dumps(GOOD)); bad["trends"][0]["citations"][0].pop("quote")
rc, d = run("quote_check", dump("q3.json", bad))
add("quote变异:有源文本却无逐字quote被抓", rc == 1 and d.get("quotes_missing"), str(d)[:150])

# ---- 新增：coverage 代表作覆盖各阶段 + 术语漂移 ----
rc, d = run("coverage", G)
add("coverage正向:阶段全覆盖且口径齐全", rc == 0 and d.get("ok") and not d.get("uncovered_stages"), str(d)[:150])

bad = json.loads(json.dumps(GOOD))
bad["representative_works"] = [{"period": "2019", "record_id": "R1", "why": "首创", "criteria": "c"}]
rc, d = run("coverage", dump("v1.json", bad))
add("coverage变异:阶段无代表作被抓", rc == 1 and "成熟" in d.get("uncovered_stages", []), str(d)[:150])

bad = json.loads(json.dumps(GOOD))
bad["representative_works"][0].pop("why"); bad["representative_works"][0].pop("criteria")
rc, d = run("coverage", dump("v2.json", bad))
add("coverage变异:入选口径缺失被抓(不只总被引)", rc == 1 and d.get("works_without_rationale")
    and d.get("works_without_criteria"), str(d)[:150])

bad = json.loads(json.dumps(GOOD))
bad["evolution"][1]["terms"] = ["机制X"]
rc, d = run("coverage", dump("v3.json", bad))
add("coverage变异:各阶段主题词全同=换皮被抓", rc == 1 and d.get("stages_identical_terms"), str(d)[:150])

bad = json.loads(json.dumps(GOOD)); bad["representative_works"][1]["record_id"] = "RX"
rc, d = run("coverage", dump("v4.json", bad))
add("coverage变异:代表作悬空record被抓", rc == 1 and "RX" in d.get("dangling_work_records", []), str(d)[:150])

# ---- 新增：gain_report 同输入同权限对照 + 防编造 ----
rc, d = run("gain_report", G)
add("gain正向:同输入同权限声明齐全且与重算一致",
    rc == 0 and d.get("ok") and d.get("computed_skill_traceability") == d.get("declared_skill_traceability")
    and d.get("delta_gain") == 0.5, str(d)[:160])

bad = json.loads(json.dumps(GOOD)); bad["gain"]["skill_traceability"] = 0.2
rc, d = run("gain_report", dump("n1.json", bad))
add("gain变异:声明回链率与重算不符被抓(真算不编造)", rc == 1 and any("不符" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:150])

bad = json.loads(json.dumps(GOOD)); bad["gain"]["inputs_identical"] = False
rc, d = run("gain_report", dump("n2.json", bad))
add("gain变异:非同输入对照被抓", rc == 1 and any("inputs_identical" in e for e in d.get("errors", [])),
    str(d.get("errors"))[:150])

bad = json.loads(json.dumps(GOOD)); bad["gain"].pop("command"); bad["gain"].pop("protocol")
rc, d = run("gain_report", dump("n3.json", bad))
add("gain变异:缺计算命令/协议被抓", rc == 1 and any("command" in e for e in d.get("errors", []))
    and any("protocol" in e for e in d.get("errors", [])), str(d.get("errors"))[:150])

# ---- 闭环：GOOD 一次跑通全部六项机检（题面"闭环跑通"） ----
rcs = []
for cmd in ("schema", "trend_check", "yearstats", "quote_check", "coverage", "gain_report"):
    rcs.append(run(cmd, G)[0])
add("闭环:六项机检全绿跑通", rcs == [0] * 6, str(rcs))

# 半坏结果闭环能定位失败环节（部分结果须指出限制）
bad = json.loads(json.dumps(GOOD)); bad["records"] = [{"id": "R1", "year": 2019, "text": "机制X在细胞模型中被首次验证"}]
bad["trends"][0]["citations"] = [{"record_id": "R1", "location": "p1", "quote": "不存在"}]
BP = dump("p1.json", bad)
fails = [c for c in ("schema", "trend_check", "yearstats", "quote_check", "coverage", "gain_report")
         if run(c, BP)[0] != 0]
add("闭环变异:编造引文+区间外记录->对应环节被抓", "quote_check" in fails, str(fails))

ok = sum(1 for _, c, _ in checks if c)
for n, c, dd in checks:
    print(("PASS" if c else "FAIL"), n, ("| " + dd if not c else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
