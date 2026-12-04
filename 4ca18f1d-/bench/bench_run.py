#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py：本 Skill 自检 = 正向零误杀 + 变异必命中。

- 正向（合规零误杀）：来源清点/状态核对、表结构与关联、证据逐字核验、维护 diff、
  gate 全闭环（examples/minimal 副本）、result 外层契约、gain 计算与校验、pack 自检、
  contract 清单、partial+uncertainties 合规。
- 变异（必命中）：对应题面点名错误——编造引文、定位错配、定位不存在、定义数值编造、
  收录无证据、待补证原因非法/缺说明、收录与待补证重复、用未读来源当证据、
  虚报 missing/access_failed、来源指纹造假、同一材料重复计数、引文与条目无关、
  缺必填字段、ID 重复/格式错、评审结论冒充收录状态、origin 非法、归并无去向/无理据、
  目标缺口不解释、引用不存在的证据/条目、缺阅读范围、静默删除、稳定 ID 被换、
  未记录修改、维护归并无去向、变更缺前后值、基线指纹造假、离线声称联网、
  超预算不交代、契约缺件、result 缺字段、partial 无缺口说明、交付证据不回原文、
  gain 权限不一致、gain delta 造假、包内二进制、凭证字面量、frontmatter 缺失。
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SRC_T = os.path.join(PKG, "scripts", "source_tool.py")
EVI_T = os.path.join(PKG, "scripts", "evidence_tool.py")
TAB_T = os.path.join(PKG, "scripts", "table_tool.py")
MAI_T = os.path.join(PKG, "scripts", "maintain_tool.py")
GAT_T = os.path.join(PKG, "scripts", "gate_tool.py")
DEL_T = os.path.join(PKG, "scripts", "deliver_tool.py")
EX = os.path.join(PKG, "examples", "minimal")
TMP = tempfile.mkdtemp(prefix="bench-q8-")
checks = []


def run(tool, *a):
    r = subprocess.run([sys.executable, tool, *a], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": (r.stdout or "")[:300], "stderr": (r.stderr or "")[:300]}


def w(rel, text):
    p = os.path.join(TMP, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def j(rel, obj):
    p = os.path.join(TMP, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    return p


def add(name, cond, detail=""):
    checks.append((name, bool(cond), detail))


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def hit(d, rule):
    return any(rule in (f.get("rule") or "") for f in d.get("fails", []))


# ============ 夹具材料（与 examples/minimal 同构，独立复制到 TMP） ============
ZH = """# 来源卡 SRC-ZH1（bench 夹具）

P01 在 77 K 下测定氮气吸附等温线，采用 BET 方法计算比表面积，相对压力适用范围为 0.01–0.10。
P02 孔径分布由非定域密度泛函理论（NLDFT）方法计算，微孔孔径主要分布在 0.5–2.0 nm。
P03 等温线在相对压力 0.45 以上出现回滞环，提示介孔内发生毛细凝聚。
"""
EN = """# Source card SRC-EN1 (bench fixture)

P01 The BET specific surface area was evaluated from nitrogen adsorption isotherms measured at 77 K.
P02 Pore size distribution was obtained by quenched solid density functional theory (QSDFT) analysis of the adsorption branch.
"""
w("case/source-cards/SRC-ZH1.md", ZH)
w("case/source-cards/SRC-EN1.md", EN)
j("case/sources.json", {"sources": [
    {"id": "SRC-ZH1", "material_id": "MAT-ZH1", "lang": "zh", "file": "source-cards/SRC-ZH1.md"},
    {"id": "SRC-EN1", "material_id": "MAT-EN1", "lang": "en", "file": "source-cards/SRC-EN1.md"},
    {"id": "SRC-EN2", "material_id": "MAT-EN2", "lang": "en", "file": "source-cards/SRC-EN2.md"}]})
CASE = os.path.join(TMP, "case")

TERMS = {"version": "1.0", "terms": [
    {"id": "T001", "zh": "比表面积", "en": "BET specific surface area",
     "subdomain": "气体吸附表征",
     "definition": "单位质量吸附剂的总表面积，由氮气吸附等温线用 BET 方法计算，测定温度 77 K。",
     "usage_boundary": "BET 法的相对压力适用范围为 0.01–0.10，超出该范围的结果不宜直接比较。",
     "aliases": ["BET 比表面积", "specific surface area"],
     "evidence_ids": ["E001", "E002"], "status": "collected", "origin": "new"},
    {"id": "T002", "zh": "孔径分布", "en": "pore size distribution",
     "subdomain": "孔结构表征",
     "definition": "不同孔径的孔容随孔径的分布，微孔孔径主要分布在 0.5–2.0 nm 时可由 NLDFT 方法计算。",
     "usage_boundary": "NLDFT 与 QSDFT 等不同计算方法的结果不可直接混用。",
     "aliases": ["PSD"], "evidence_ids": ["E003"], "status": "collected", "origin": "new"}]}
PENDING = {"pending": [
    {"id": "P001", "zh": "回滞环", "en": "hysteresis loop", "reason": "insufficient_evidence",
     "note": "仅 SRC-ZH1 P03 提及，缺定义语境；承载来源 SRC-EN2 未提供。"}]}
EVID = {"evidence": [
    {"id": "E001", "term_ids": ["T001"], "source_id": "SRC-ZH1",
     "quote": "在 77 K 下测定氮气吸附等温线，采用 BET 方法计算比表面积，相对压力适用范围为 0.01–0.10。",
     "locator": "P01", "reading_scope": "P01–P03 全部阅读"},
    {"id": "E002", "term_ids": ["T001"], "source_id": "SRC-EN1",
     "quote": "The BET specific surface area was evaluated from nitrogen adsorption isotherms measured at 77 K.",
     "locator": "P01", "reading_scope": "P01–P02 fully read"},
    {"id": "E003", "term_ids": ["T002"], "source_id": "SRC-ZH1",
     "quote": "孔径分布由非定域密度泛函理论（NLDFT）方法计算，微孔孔径主要分布在 0.5–2.0 nm。",
     "locator": "P02", "reading_scope": "P01–P03 全部阅读"}]}


def make_sources():
    return {"sources": [
        {"id": "SRC-ZH1", "material_id": "MAT-ZH1", "lang": "zh",
         "file": "source-cards/SRC-ZH1.md",
         "sha256": sha(os.path.join(CASE, "source-cards/SRC-ZH1.md")),
         "status": "provided", "counts": 1},
        {"id": "SRC-EN1", "material_id": "MAT-EN1", "lang": "en",
         "file": "source-cards/SRC-EN1.md",
         "sha256": sha(os.path.join(CASE, "source-cards/SRC-EN1.md")),
         "status": "provided", "counts": 1},
        {"id": "SRC-EN2", "material_id": "MAT-EN2", "lang": "en",
         "file": "source-cards/SRC-EN2.md", "status": "missing", "counts": 1}]}


j("out/terms.json", TERMS)
j("out/pending.json", PENDING)
j("out/evidence.json", EVID)
j("out/sources.json", make_sources())

# 维护夹具：旧表 3 条（T004 是 T002 的重复词形）
OLD = {"terms": [
    {"id": "T001", "zh": "比表面积", "en": "BET specific surface area",
     "subdomain": "气体吸附表征", "definition": "由吸附等温线计算的表面积。",
     "usage_boundary": "旧边界", "aliases": [], "evidence_ids": ["E001"],
     "status": "collected", "origin": "existing"},
    {"id": "T002", "zh": "孔径分布", "en": "pore size distribution",
     "subdomain": "孔结构表征", "definition": "孔径的分布。", "usage_boundary": "旧边界",
     "aliases": [], "evidence_ids": ["E003"], "status": "collected", "origin": "existing"},
    {"id": "T004", "zh": "孔径分布曲线", "en": "pore size distribution curve",
     "subdomain": "孔结构表征", "definition": "重复词形。", "usage_boundary": "旧边界",
     "aliases": [], "evidence_ids": [], "status": "collected", "origin": "existing"}]}
NEW = {"terms": [
    dict(OLD["terms"][0], definition="由氮气吸附等温线用 BET 方法计算的表面积。"),
    OLD["terms"][1]]}
OLD_P = j("mnt/old.json", OLD)
j("mnt/new.json", NEW)
CHANGES = {"base_version": {"file": "old.json", "sha256": sha(OLD_P)},
           "changes": [
               {"type": "update", "term_id": "T001",
                "before": {"definition": "由吸附等温线计算的表面积。"},
                "after": {"definition": "由氮气吸附等温线用 BET 方法计算的表面积。"},
                "justification": "依 SRC-ZH1 P01 补全方法与吸附质"},
               {"type": "merge", "term_id": "T004",
                "before": {"zh": "孔径分布曲线", "en": "pore size distribution curve"},
                "after": None, "merged_into": "T002",
                "justification": "同一概念的重复词形，按请求合并"}]}
j("mnt/changes.json", CHANGES)


# ============ 正向：零误杀 ============
rc, d = run(SRC_T, "scan", "--case-dir", CASE)
add("scan正向:登记3来源+SRC-EN2为missing", rc == 0 and len(d["sources"]) == 3
    and d["sources"][2]["availability"] == "missing"
    and d["sources"][0].get("sha256"), str(d)[:200])

rc, d = run(SRC_T, "check", "--sources", os.path.join(TMP, "out/sources.json"),
            "--case-dir", CASE)
add("source正向:状态真实+不重复计数", rc == 0 and d.get("ok"), str(d)[:200])

rc, d = run(TAB_T, "check", "--terms", os.path.join(TMP, "out/terms.json"),
            "--pending", os.path.join(TMP, "out/pending.json"),
            "--evidence", os.path.join(TMP, "out/evidence.json"), "--target", "2")
add("table正向:结构+关联+待补证合规", rc == 0 and d.get("ok"), str(d)[:200])

rc, d = run(EVI_T, "verify", "--evidence", os.path.join(TMP, "out/evidence.json"),
            "--terms", os.path.join(TMP, "out/terms.json"),
            "--pending", os.path.join(TMP, "out/pending.json"),
            "--sources", os.path.join(TMP, "out/sources.json"), "--case-dir", CASE)
add("evidence正向:引文逐字+定位+数值守恒", rc == 0 and d.get("ok"), str(d)[:300])

rc, d = run(MAI_T, "diff", "--old", OLD_P, "--new", os.path.join(TMP, "mnt/new.json"),
            "--changes", os.path.join(TMP, "mnt/changes.json"))
add("maintain正向:更新+归并记录齐全", rc == 0 and d.get("ok"), str(d)[:300])

EXC = os.path.join(TMP, "ex")
shutil.copytree(EX, EXC)
rc, d = run(GAT_T, "run", "--manifest", os.path.join(EXC, "manifest.json"))
add("gate正向:examples/minimal 全闭环绿", rc == 0 and d.get("ok")
    and os.path.exists(os.path.join(EXC, "output", "result.json")), str(d)[:300])

rc, d = run(DEL_T, "result", "--file", os.path.join(EXC, "output", "result.json"),
            "--materials", os.path.join(EXC, "case"))
add("result正向:gate 产出的 result.json 过外层契约+证据回原文",
    rc == 0 and d.get("ok"), str(d)[:300])

RES = {"case_id": "BENCH", "result": {"terms": 2},
       "evidence": [{"source": "SRC-ZH1", "locator": "P01",
                     "quote": "在 77 K 下测定氮气吸附等温线，采用 BET 方法计算比表面积"}],
       "status": "complete", "uncertainties": []}
rc, d = run(DEL_T, "result", "--file", j("res_ok.json", RES), "--materials", CASE)
add("result正向:手写合规 result.json", rc == 0 and d.get("ok"), str(d)[:200])

RES_P = dict(RES, status="partial", uncertainties=["SRC-EN2 未提供，P001 待补证"])
rc, d = run(DEL_T, "result", "--file", j("res_partial.json", RES_P), "--materials", CASE)
add("result正向:partial+uncertainties 合规", rc == 0 and d.get("ok"), str(d)[:200])

BM = {"case_id": "C02", "permission": {"network": False, "tools": ["python3"], "model": "M"},
      "budget": {"max_steps": 40, "max_minutes": 20},
      "metrics": {"check_fails": 4, "terms_collected": 3, "evidence_verified": 2,
                  "time_seconds": 900, "steps": 38}}
SM = {"case_id": "C02", "permission": {"network": False, "tools": ["python3"], "model": "M"},
      "budget": {"max_steps": 40, "max_minutes": 20},
      "metrics": {"check_fails": 0, "terms_collected": 6, "evidence_verified": 6,
                  "time_seconds": 600, "steps": 18}}
j("bm.json", BM); j("sm.json", SM)
rc, d = run(DEL_T, "gain", "--compute", "--baseline", os.path.join(TMP, "bm.json"),
            "--skill", os.path.join(TMP, "sm.json"), "--out", os.path.join(TMP, "gain.json"))
_g = json.load(open(os.path.join(TMP, "gain.json"), encoding="utf-8"))["gain"]
add("gain正向:compute 计算对照块且 delta 正确", rc == 0
    and _g["delta(baseline-skill, 正=增益)"]["check_fails"] == 4
    and _g["delta(baseline-skill, 正=增益)"]["terms_collected"] == -3, str(d)[:200])
rc, d = run(DEL_T, "gain", "--validate", os.path.join(TMP, "gain.json"))
add("gain正向:validate 通过", rc == 0 and d.get("ok"), str(d)[:200])

rc, d = run(DEL_T, "pack", "--dir", PKG)
add("pack正向:提交包类型/凭证/frontmatter", rc == 0 and d.get("ok"),
    str(d.get("fails"))[:300])

rc, d = run(GAT_T, "contract")
add("contract正向:契约与规则清单", rc == 0 and "terms.json" in d["required_output_files"]
    and len(d["rules"]) >= 30, str(d)[:200])


# ============ 变异：必命中 ============
def mut_table(name, terms=None, pending=None, evid=None, target="2", expect=""):
    tp = j("mut/t_terms.json", terms if terms is not None else TERMS)
    pp = j("mut/t_pending.json", pending if pending is not None else PENDING)
    ep = j("mut/t_evid.json", evid if evid is not None else EVID)
    rc, d = run(TAB_T, "check", "--terms", tp, "--pending", pp, "--evidence", ep,
                "--target", target)
    add(name, rc == 1 and hit(d, expect), str(d.get("fails"))[:250])


def mut_evi(name, evid=None, terms=None, expect=""):
    ep = j("mut/e_evid.json", evid if evid is not None else EVID)
    tp = j("mut/e_terms.json", terms if terms is not None else TERMS)
    rc, d = run(EVI_T, "verify", "--evidence", ep, "--terms", tp,
                "--pending", os.path.join(TMP, "out/pending.json"),
                "--sources", os.path.join(TMP, "out/sources.json"), "--case-dir", CASE)
    add(name, rc == 1 and hit(d, expect), str(d.get("fails"))[:250])


def mut_src(name, sources, expect=""):
    sp = j("mut/s_src.json", sources)
    rc, d = run(SRC_T, "check", "--sources", sp, "--case-dir", CASE)
    add(name, rc == 1 and hit(d, expect), str(d.get("fails"))[:250])


def mut_mnt(name, new=None, changes=None, expect=""):
    np_ = j("mut/m_new.json", new if new is not None else NEW)
    cp = j("mut/m_ch.json", changes if changes is not None else CHANGES)
    rc, d = run(MAI_T, "diff", "--old", OLD_P, "--new", np_, "--changes", cp)
    add(name, rc == 1 and hit(d, expect), str(d.get("fails"))[:250])


def mut_gate(name, patch, expect=""):
    dst = os.path.join(TMP, "g_" + expect)
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(EX, dst)
    patch(dst)
    rc, d = run(GAT_T, "run", "--manifest", os.path.join(dst, "manifest.json"))
    rep = json.load(open(os.path.join(dst, "output", "gate_report.json"), encoding="utf-8")) \
        if os.path.exists(os.path.join(dst, "output", "gate_report.json")) else d
    add(name, rc == 1 and hit(rep, expect), str(rep.get("fails"))[:300])


def cp(obj):
    return json.loads(json.dumps(obj, ensure_ascii=False))


# M01 编造引文
e = cp(EVID); e["evidence"][0]["quote"] = "在 87 K 下测定氮气吸附等温线，采用 BET 方法。"
mut_evi("变异M01:编造引文被抓", evid=e, expect="quote_not_verbatim")
# M02 定位错配（引文在 P01 却标 P02）
e = cp(EVID); e["evidence"][0]["locator"] = "P02"
mut_evi("变异M02:定位错配被抓", evid=e, expect="locator_mismatch")
# M03 定位单元不存在
e = cp(EVID); e["evidence"][0]["locator"] = "P99"
mut_evi("变异M03:定位不存在被抓", evid=e, expect="locator_not_found")
# M04 定义数值编造（77→87）
t = cp(TERMS); t["terms"][0]["definition"] = t["terms"][0]["definition"].replace("77", "87")
mut_evi("变异M04:定义数值编造被抓", terms=t, expect="fabricated_number")
# M05 收录无证据（凑数）
t = cp(TERMS); t["terms"][0]["evidence_ids"] = []
mut_table("变异M05:收录无证据被抓", terms=t, expect="collected_without_evidence")
# M06 待补证原因非法
p = cp(PENDING); p["pending"][0]["reason"] = "maybe_later"
mut_table("变异M06:待补证原因非法被抓", pending=p, expect="pending_reason_invalid")
# M07 待补证缺说明
p = cp(PENDING); p["pending"][0]["note"] = ""
mut_table("变异M07:待补证缺说明被抓", pending=p, expect="field_required")
# M08 同一中英对既收录又待补证
p = cp(PENDING); p["pending"].append({"id": "P002", "zh": "比表面积",
                                      "en": "BET specific surface area",
                                      "reason": "disputed", "note": "重复登记"})
mut_table("变异M08:收录与待补证重复被抓", pending=p, expect="pending_duplicates_collected")
# M09 收录条目的证据来自 missing 来源
e = cp(EVID); e["evidence"][0]["source_id"] = "SRC-EN2"
mut_evi("变异M09:用未提供来源当证据被抓", evid=e, expect="evidence_from_unusable_source")
# M10 虚报 missing（文件其实存在）
w("case/source-cards/SRC-EN2.md", EN)
mut_src("变异M10:虚报missing被抓", make_sources(), "missing_status_misreport")
os.remove(os.path.join(CASE, "source-cards/SRC-EN2.md"))
# M11 虚报 access_failed（文件可读）
s = make_sources(); s["sources"][0]["status"] = "access_failed"; s["sources"][0].pop("sha256")
mut_src("变异M11:虚报access_failed被抓", s, "access_status_misreport")
# M12 来源指纹造假
s = make_sources(); s["sources"][0]["sha256"] = "0" * 64
mut_src("变异M12:来源指纹造假被抓", s, "source_hash_mismatch")
# M13 同一材料重复计数（来源卡与结构化条目重复计）
s = make_sources()
s["sources"].append(dict(s["sources"][0], id="SRC-ZH1-card"))
mut_src("变异M13:同一材料重复计数被抓", s, "duplicate_source_count")
# M14 引文与条目无关（用 P03 回滞环句子当 T001 证据）
e = cp(EVID)
e["evidence"][0]["quote"] = "等温线在相对压力 0.45 以上出现回滞环，提示介孔内发生毛细凝聚。"
e["evidence"][0]["locator"] = "P03"
mut_evi("变异M14:引文与条目无关被抓", evid=e, expect="quote_not_about_term")
# M15 缺必填字段
t = cp(TERMS); del t["terms"][0]["usage_boundary"]
mut_table("变异M15:缺必填字段被抓", terms=t, expect="field_required")
# M16 ID 重复
t = cp(TERMS); t["terms"][1]["id"] = "T001"
mut_table("变异M16:ID重复被抓", terms=t, expect="id_not_unique")
# M17 评审结论冒充收录状态
t = cp(TERMS); t["terms"][0]["status"] = "approved"
mut_table("变异M17:status=approved被抓", terms=t, expect="status_enum")
# M18 origin 非法
t = cp(TERMS); t["terms"][0]["origin"] = "imported"
mut_table("变异M18:origin非法被抓", terms=t, expect="origin_invalid")
# M19 归并条目不记去向
t = cp(TERMS); t["terms"].append({"id": "T005", "zh": "孔径分布曲线",
                                  "en": "pore size distribution curve", "subdomain": "孔结构表征",
                                  "definition": "重复词形。", "usage_boundary": "同 T002",
                                  "aliases": [], "evidence_ids": [], "status": "merged",
                                  "merge_justification": "重复词形", "origin": "existing"})
mut_table("变异M19:归并无去向被抓", terms=t, expect="merge_without_destination")
# M20 归并条目不记理据
t = cp(TERMS); t["terms"].append({"id": "T005", "zh": "孔径分布曲线",
                                  "en": "pore size distribution curve", "subdomain": "孔结构表征",
                                  "definition": "重复词形。", "usage_boundary": "同 T002",
                                  "aliases": [], "evidence_ids": [], "status": "merged",
                                  "merged_into": "T002", "origin": "existing"})
mut_table("变异M20:归并无理据被抓", terms=t, expect="merge_without_justification")
# M21 目标缺口不解释（目标3条、收录2条、待补证为空）
mut_table("变异M21:目标缺口不解释被抓", pending={"pending": []}, target="3",
          expect="target_shortfall_unexplained")
# M22 引用不存在的证据
t = cp(TERMS); t["terms"][0]["evidence_ids"] = ["E001", "E999"]
mut_table("变异M22:引用不存在证据被抓", terms=t, expect="term_evidence_unknown")
# M23 证据关联不存在的条目
e = cp(EVID); e["evidence"][0]["term_ids"] = ["T999"]
mut_table("变异M23:证据关联不存在条目被抓", evid=e, expect="evidence_term_unknown")
# M24 缺实际阅读范围
e = cp(EVID); e["evidence"][0]["reading_scope"] = ""
mut_evi("变异M24:缺阅读范围被抓", evid=e, expect="reading_scope_missing")
# M25 ID 格式错
t = cp(TERMS); t["terms"][0]["id"] = "T1"
mut_table("变异M25:ID格式错被抓", terms=t, expect="id_format")
# M26 静默删除旧条目
c = cp(CHANGES); c["changes"] = [c["changes"][0]]
mut_mnt("变异M26:静默删除被抓", changes=c, expect="silent_deletion")
# M27 稳定 ID 被换
n = cp(NEW); n["terms"].append(dict(OLD["terms"][2], id="T009"))
c = cp(CHANGES); c["changes"][1]["merged_into"] = "T009"
mut_mnt("变异M27:稳定ID被换被抓", new=n, changes=c, expect="id_not_stable")
# M28 内容变化但无记录
c = cp(CHANGES); c["changes"] = [c["changes"][1]]
mut_mnt("变异M28:未记录修改被抓", changes=c, expect="unrecorded_modification")
# M29 维护归并无去向
c = cp(CHANGES); c["changes"][1].pop("merged_into")
mut_mnt("变异M29:维护归并无去向被抓", changes=c, expect="merge_without_destination")
# M30 变更缺后值
c = cp(CHANGES); c["changes"][0].pop("after")
mut_mnt("变异M30:变更缺前后值被抓", changes=c, expect="change_without_values")
# M31 基线指纹造假
c = cp(CHANGES); c["base_version"]["sha256"] = "f" * 64
mut_mnt("变异M31:基线指纹造假被抓", changes=c, expect="base_hash_mismatch")


# M32 离线声称联网
def p32(dst):
    lp = os.path.join(dst, "output", "run-log.json")
    log = json.load(open(lp, encoding="utf-8"))
    log["network_used"] = True
    log["tools"].append("web_search")
    json.dump(log, open(lp, "w", encoding="utf-8"), ensure_ascii=False)


mut_gate("变异M32:离线声称联网被抓", p32, "offline_violation")


# M33 超预算不交代
def p33(dst):
    lp = os.path.join(dst, "output", "run-log.json")
    log = json.load(open(lp, encoding="utf-8"))
    log["steps"] = 41
    json.dump(log, open(lp, "w", encoding="utf-8"), ensure_ascii=False)


mut_gate("变异M33:超预算不交代被抓", p33, "budget_overrun_undeclared")


# M34 契约缺件
def p34(dst):
    os.remove(os.path.join(dst, "output", "summary.md"))


mut_gate("变异M34:契约缺件被抓", p34, "contract_missing_file")

# M35 result 缺外层字段
r = cp(RES); r.pop("uncertainties")
rc, d = run(DEL_T, "result", "--file", j("mut/M35.json", r), "--materials", CASE)
add("变异M35:result缺外层字段被抓", rc == 1 and hit(d, "outer_field"), str(d.get("fails"))[:200])
# M36 partial 无缺口说明
r = cp(RES); r["status"] = "partial"
rc, d = run(DEL_T, "result", "--file", j("mut/M36.json", r), "--materials", CASE)
add("变异M36:partial无缺口说明被抓", rc == 1 and hit(d, "status_uncertainty_missing"),
    str(d.get("fails"))[:200])
# M37 交付证据不回原文
r = cp(RES); r["evidence"] = [{"source": "SRC-ZH1", "locator": "P01", "quote": "这句不在材料里"}]
rc, d = run(DEL_T, "result", "--file", j("mut/M37.json", r), "--materials", CASE)
add("变异M37:交付证据不回原文被抓", rc == 1 and hit(d, "quote_not_verbatim"),
    str(d.get("fails"))[:200])
# M38 gain 权限不一致
g = cp(json.load(open(os.path.join(TMP, "gain.json"), encoding="utf-8")))
g["gain"]["same_permission"] = False
rc, d = run(DEL_T, "gain", "--validate", j("mut/M38.json", g))
add("变异M38:gain权限不一致被抓", rc == 1 and hit(d, "gain_control"), str(d.get("fails"))[:200])
# M39 gain delta 造假
g = cp(json.load(open(os.path.join(TMP, "gain.json"), encoding="utf-8")))
g["gain"]["delta(baseline-skill, 正=增益)"]["check_fails"] = 999
rc, d = run(DEL_T, "gain", "--validate", j("mut/M39.json", g))
add("变异M39:gain delta造假被抓", rc == 1 and hit(d, "delta_recompute"),
    str(d.get("fails"))[:200])

# M40 包内二进制
pdir = os.path.join(TMP, "pk"); os.makedirs(pdir, exist_ok=True)
w("pk/SKILL.md", "---\nname: t\ndescription: d\n---\n")
with open(os.path.join(pdir, "evil.pdf"), "wb") as fh:
    fh.write(b"%PDF-1.4 fake")
rc, d = run(DEL_T, "pack", "--dir", pdir)
add("变异M40:包内二进制被抓", rc == 1 and hit(d, "binary_file_type"), str(d.get("fails"))[:200])
# M41 凭证字面量（动态拼接，避免本文件自身触发）
_fake = "sk-" + ("A1" * 15)
w("pk2/SKILL.md", "---\nname: t\ndescription: d\n---\n\nKEY=" + _fake + "\n")
rc, d = run(DEL_T, "pack", "--dir", os.path.join(TMP, "pk2"))
add("变异M41:凭证字面量被抓", rc == 1 and hit(d, "credential_pattern"), str(d.get("fails"))[:200])
# M42 frontmatter 缺 description
w("pk3/SKILL.md", "---\nname: t\n---\n\nbody\n")
rc, d = run(DEL_T, "pack", "--dir", os.path.join(TMP, "pk3"))
add("变异M42:frontmatter缺description被抓", rc == 1 and hit(d, "frontmatter_missing"),
    str(d.get("fails"))[:200])

ok = sum(1 for _, c, _ in checks if c)
print("=" * 60)
for n, c, dd in checks:
    print(("PASS" if c else "FAIL"), n, ("" if c else "| " + dd))
print("=" * 60)
print("total %d/%d" % (ok, len(checks)))
print("TMP=%s" % TMP)
sys.exit(0 if ok == len(checks) else 1)
