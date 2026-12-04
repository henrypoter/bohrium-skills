#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""科研协作插件 Skill bench：正向零误杀 + 变异必命中；仅标准库与临时合成数据。

覆盖题面判据：
  链路1 文献双筛（合并/只列分歧/对照摘要与理由/最终决定写回该文献）
  链路2 配图裁剪核对（关联原图/裁剪框几何/并排视图/图上批注闭环）
  交接闭环（跨成员消费、修订仍可走通、贡献可归因、哈希可核对）
  交付机检（契约/哈希/evidence 定位到句或字段/逐字引文/数字独立复算/状态诚实）
  增益对照（同输入同权限前提）与真实协作（模拟协作拦截）
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "scripts", "collab_tool.py")
TMP = tempfile.mkdtemp(prefix="collab-bench-")
os.chmod(TMP, 0o711)  # 允许降权子进程穿越（权限变异用）
checks = []


import shutil as _sh
TOOL_COPY = os.path.join(TMP, "collab_tool.py")
_sh.copyfile(TOOL, TOOL_COPY)
os.chmod(TOOL_COPY, 0o644)


def run(*args, demote=False):
    kw = {}
    tool = TOOL
    if demote and hasattr(os, "geteuid") and os.geteuid() == 0:
        def _drop():
            os.setgroups([])
            os.setgid(65534)
            os.setuid(65534)
        kw["preexec_fn"] = _drop
        tool = TOOL_COPY  # 挂载路径对 nobody 不可穿越，降权用 /tmp 副本
    r = subprocess.run([sys.executable, tool, *map(str, args)],
                       capture_output=True, text=True, **kw)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[:300], "stderr": r.stderr[:300]}


def dump(name, obj):
    p = os.path.join(TMP, name)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    return p


def text(name, content):
    p = os.path.join(TMP, name)
    with open(p, "w", encoding="utf-8", newline="") as fh:
        fh.write(content)
    return p


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def add(name, cond, detail=""):
    checks.append((name, bool(cond), detail))


def make_png(path, w, h):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff))
    raw = bytearray()
    for yy in range(h):
        raw.append(0)
        for xx in range(w):
            raw += bytes((xx % 256, yy % 256, (xx + yy) % 256))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
                 + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b""))


# ================================================================ 固定夹具
CORPUS = (
    '{"id":"P1","title":"Urban green space use during COVID-19: a survey","abstract":"We surveyed 1200 residents about park visits during lockdown periods in 2020."}\n'
    '{"id":"P2","title":"Traffic noise mapping","abstract":"A sensor network study of urban noise."}\n'
    '{"id":"P3","title":"Street greenery perception","abstract":"Interviews about street trees and wellbeing in residential areas."}\n'
    '{"id":"P4","title":"Remote sensing of cropland","abstract":"Satellite classification of farmland dynamics."}\n'
    '{"id":"P5","title":"Park access equity","abstract":"Spatial analysis of park accessibility for vulnerable groups."}\n'
)
corpus = text("corpus.jsonl", CORPUS)

ALICE = ("id,decision,reason,reviewer,reviewed_at\n"
         'P1,include,"疫情期公园使用调查，直接相关",alice,2026-11-03\n'
         'P2,exclude,"噪声制图，与绿地使用无关",alice,2026-11-03\n'
         'P3,include,"街道绿化感知，属于城市绿地体验",alice,2026-11-03\n'
         'P4,exclude,"农田遥感，主题不符",alice,2026-11-03\n'
         'P5,include,"公园可达性公平，相关",alice,2026-11-03\n')
BOB = ("id,decision,reason,reviewer,reviewed_at\n"
       'P1,include,"封控期公园访问数据，纳入",bob,2026-11-04\n'
       'P2,exclude,"主题是噪声不是绿地",bob,2026-11-04\n'
       'P3,exclude,"访谈聚焦街道树木而非绿地使用变化",bob,2026-11-04\n'
       'P4,exclude,"农业遥感无关",bob,2026-11-04\n'
       'P5,include,"可达性分析可支撑讨论",bob,2026-11-04\n')
alice = text("alice.csv", ALICE)
bob = text("bob.csv", BOB)

DECISIONS = ("id,final,decided_by,rationale,ack_a,ack_b\n"
             'P3,exclude,bob,"摘要显示访谈对象是街道树木感知而非绿地使用变化，按纳入标准第2条排除",yes,yes\n')
decisions = text("decisions.csv", DECISIONS)

# 共享目录：原图 100x80，裁剪框 [10,10,40,32]（比例1.25），小图 50x40（比例1.25）
os.makedirs(os.path.join(TMP, "shared", "raw"), exist_ok=True)
os.makedirs(os.path.join(TMP, "shared", "panels"), exist_ok=True)
SHARED = os.path.join(TMP, "shared")
ORIG = os.path.join(SHARED, "raw", "slice_017.png")
PANEL = os.path.join(SHARED, "panels", "fig2b.png")
make_png(ORIG, 100, 80)
make_png(PANEL, 50, 40)
FIGSPEC = {"spec_version": "figspec-v1", "shared_root": SHARED,
           "panels": [{"panel_id": "fig2b", "panel_file": PANEL,
                       "original": ORIG, "crop_box": [10, 10, 40, 32],
                       "notes": "稿中图2B 对应原图切片017 的左中区"}]}
figspec = dump("figure_spec.json", FIGSPEC)

ANNOTATIONS = (
    '{"id":"AN-1","panel_id":"fig2b","author":"bob","x":12,"y":8,"text":"左上角疑似伪影，请核对原图","status":"open"}\n'
    '{"id":"AN-2","panel_id":"fig2b","author":"bob","x":30,"y":25,"text":"对比度与正文描述不符","status":"resolved","reply":"已用原始16bit重新导出并更新小图","resolved_by":"alice"}\n')
annotations = text("annotations.jsonl", ANNOTATIONS)

os.makedirs(os.path.join(TMP, "notes"), exist_ok=True)
NOTES = ("# 组会纪要 2026-11-02\n"
         "共同课题：疫情期间城市绿地使用变化综述（双人独立筛选）\n"
         "卡点：两人筛完逐行对表，分歧需逐条翻摘要，一轮要两小时\n"
         "配图问题：审稿人反复问图2B截的是原图哪一块，靠截图加文字描述\n"
         "原有工具：共享网盘加逐行对表脚本 screen_diff.py\n")
notes = text(os.path.join("notes", "meeting_notes.md"), NOTES)

DOSSIER = {"case_id": "collab-demo",
           "research_topic": "疫情期间城市绿地使用变化综述的双人筛选与配图核对协作",
           "members": [{"name": "alice", "role": "筛选人A/制图"},
                       {"name": "bob", "role": "筛选人B/审稿核对"}],
           "pain_step": "标题摘要双筛后的分歧对表与配图裁剪核对",
           "impact": "每轮对表约两小时，分歧漏记导致返工；裁剪位置不清导致来回发截图",
           "baseline_tools": [{"name": "screen_diff.py",
                               "why": "只列行号差异，无法对照摘要与理由，也不覆盖配图核对"}],
           "claims": [{"text": "双筛分歧逐条翻摘要，一轮要两小时",
                       "evidence": {"file": os.path.relpath(notes, TMP),
                                    "locator": "line 3", "quote": "一轮要两小时"}},
                      {"text": "审稿人反复追问裁剪位置",
                       "evidence": {"file": os.path.relpath(notes, TMP),
                                    "locator": "line 4",
                                    "quote": "靠截图加文字描述"}}]}
dossier = dump("dossier.json", DOSSIER)

# ================================================================ selftest
rc, d = run("selftest")
add("selftest:内部例程已知值全过", rc == 0 and d.get("ok"), str(d)[:300])

# ================================================================ dossier
rc, d = run("dossier", dossier)
add("dossier正向:成员/原有工具/引文逐字回纪要零误杀", rc == 0
    and d.get("claims_verified") and len(d["claims_verified"]) == 2
    and d.get("members") == ["alice", "bob"], str(d)[:300])
bad = json.loads(json.dumps(DOSSIER)); bad["members"] = [{"name": "alice", "role": "全部"}]
rc, d = run("dossier", dump("dossier-1mem.json", bad))
add("dossier变异:全作者模拟必命中", rc == 1
    and any(e["code"] == "SIMULATED_COLLABORATION" for e in d.get("errors", [])), str(d)[:300])
bad = json.loads(json.dumps(DOSSIER)); bad["baseline_tools"] = []
rc, d = run("dossier", dump("dossier-nobase.json", bad))
add("dossier变异:未结合原有工具必命中", rc == 1
    and any(e["code"] == "DOSSIER_BASELINE_MISSING" for e in d.get("errors", [])), str(d)[:300])
bad = json.loads(json.dumps(DOSSIER)); bad["claims"][0]["evidence"]["quote"] = "根本不存在的话"
rc, d = run("dossier", dump("dossier-badquote.json", bad))
add("dossier变异:引文未逐字回原文必命中", rc == 1
    and any(e["code"] == "EVIDENCE_QUOTE_MISMATCH" for e in d.get("errors", [])), str(d)[:300])
bad = json.loads(json.dumps(DOSSIER)); bad["claims"][0]["evidence"]["locator"] = "line 99"
rc, d = run("dossier", dump("dossier-badline.json", bad))
add("dossier变异:行号越界必命中", rc == 1
    and any(e["code"] == "EVIDENCE_LINE_OUT_OF_RANGE" for e in d.get("errors", [])), str(d)[:300])
bad = json.loads(json.dumps(DOSSIER)); bad["claims"][0]["evidence"]["file"] = "ghost.md"
rc, d = run("dossier", dump("dossier-badfile.json", bad))
add("dossier变异:证据文件不存在必命中", rc == 1
    and any(e["code"] == "EVIDENCE_FILE_NOT_FOUND" for e in d.get("errors", [])), str(d)[:300])

# ================================================================ screen-merge
MERGED = os.path.join(TMP, "merged.json")
rc, d = run("screen-merge", alice, bob, "--corpus", corpus, "--out", MERGED)
# 独立复算：po=4/5=0.8; A:i3/e2 B:i2/e3; pe=0.6*0.4+0.4*0.6=0.48; kappa=(0.8-0.48)/0.52
KAPPA = (0.8 - 0.48) / 0.52
add("merge正向:只列分歧且分歧率/kappa真算零误杀", rc == 0
    and {k: v for k, v in d.get("stats", {}).items() if k != "cohen_kappa"}
    == {"n": 5, "agreed": 4, "disagreed": 1, "pct_disagreement": 0.2}
    and abs(d["stats"]["cohen_kappa"] - KAPPA) < 1e-12
    and [e["id"] for e in d["discussion_list"]] == ["P3"]
    and d["reviewers"] == ["alice", "bob"], str(d)[:400])
p3 = d["table"][2]
add("merge正向:双方理由逐字保留并定位到行", p3["a"]["reason"] == "街道绿化感知，属于城市绿地体验"
    and p3["b"]["reason"] == "访谈聚焦街道树木而非绿地使用变化"
    and p3["a"]["locator"].endswith(":line 4")
    and p3["b"]["locator"].endswith(":line 4"), str(p3)[:300])
add("merge正向:摘要原文附在分歧条目下", "Interviews about street trees"
    in p3["abstract_excerpt"] and p3["corpus_locator"].endswith(":line 3")
    and len(p3["abstract_sha256"]) == 64, str(p3)[:300])
add("merge正向:无静默裁决标志与产物落盘", d.get("no_silent_override") is True
    and os.path.isfile(MERGED), "")

rc, d = run("screen-merge", text("ragged.csv", "id,decision,reason\nP1,include\n"), bob,
            "--corpus", corpus)
add("merge变异:CSV字段数不齐必命中", rc == 1 and d.get("error_code") == "FILE_CORRUPT"
    and d.get("line") == 2, str(d)[:300])
rc, d = run("screen-merge", text("baddec.csv", ALICE.replace(
    'P2,exclude,"噪声制图，与绿地使用无关"',
    'P2,maybe,"噪声制图，与绿地使用无关"')), bob, "--corpus", corpus)
add("merge变异:非法决定词必命中", rc == 1 and d.get("error_code") == "DECISION_INVALID"
    and d.get("id") == "P2" and d.get("line") == 3, str(d)[:300])
rc, d = run("screen-merge", text("noreason.csv", ALICE.replace(
    'P2,exclude,"噪声制图，与绿地使用无关"', 'P2,exclude,""')), bob, "--corpus", corpus)
add("merge变异:理由为空必命中", rc == 1 and d.get("error_code") == "REASON_EMPTY"
    and d.get("id") == "P2", str(d)[:300])
rc, d = run("screen-merge", alice,
            text("dup.csv", BOB + BOB.splitlines(True)[1]), "--corpus", corpus)
add("merge变异:同侧重复编号必命中", rc == 1 and d.get("error_code") == "DUPLICATE_ID"
    and d.get("id") == "P1", str(d)[:300])
rc, d = run("screen-merge", alice, text("half.csv", "\n".join(BOB.splitlines()[:3]) + "\n"),
            "--corpus", corpus)
add("merge变异:单侧漏筛必命中", rc == 1 and d.get("error_code") == "SIDE_MISMATCH"
    and d.get("only_a") == ["P3", "P4", "P5"], str(d)[:300])
bob_p6 = text("bobp6.csv", BOB.replace(
    'P5,include,"可达性分析可支撑讨论"', 'P6,exclude,"新加入一篇，与主题无关"'))
alice_p6 = text("alicep6.csv", ALICE.replace(
    'P5,include,"公园可达性公平，相关"', 'P6,include,"新加入一篇，建议保留"'))
rc, d = run("screen-merge", alice_p6, bob_p6, "--corpus", corpus)
add("merge变异:讨论文献缺摘要必命中", rc == 1 and d.get("error_code") == "CORPUS_MISSING_ID"
    and d.get("ids") == ["P6"], str(d)[:300])
rc, d = run("screen-merge", text("nocol.csv", "id,decision\nP1,include\n"), bob,
            "--corpus", corpus)
add("merge变异:缺reason列必命中", rc == 1 and d.get("error_code") == "COLUMN_MISSING",
    str(d)[:300])
enc = os.path.join(TMP, "badenc.csv")
with open(enc, "wb") as fh:
    fh.write(b"id,decision,reason\nP1,include,\xff\xff\n")
rc, d = run("screen-merge", enc, bob, "--corpus", corpus)
add("merge变异:编码错误必命中", rc == 1 and d.get("error_code") == "ENCODING_UNKNOWN",
    str(d)[:300])
rc, d = run("screen-merge", os.path.join(TMP, "nosuch.csv"), bob, "--corpus", corpus)
add("merge变异:输入不存在必命中", rc == 1 and d.get("error_code") == "INPUT_NOT_FOUND",
    str(d)[:300])
os.makedirs(os.path.join(TMP, "perm"), exist_ok=True)
perm_csv = text(os.path.join("perm", "secret.csv"), ALICE)
os.chmod(perm_csv, 0o000)
rc, d = run("screen-merge", perm_csv, bob, "--corpus", corpus, demote=True)
add("merge变异:权限不足必命中", rc == 1 and d.get("error_code") == "PERMISSION_DENIED",
    str(d)[:300])
os.chmod(perm_csv, 0o644)

# ================================================================ screen-resolve
RESOLVED = os.path.join(TMP, "resolved.json")
rc, d = run("screen-resolve", MERGED, "--decisions", decisions, "--out", RESOLVED)
add("resolve正向:分歧闭环且最终决定写回该文献零误杀", rc == 0
    and d.get("stats") == {"n": 5, "closed": 1, "open": 0, "include": 2, "exclude": 3}
    and d["closed_table"][2]["final"]["decision"] == "exclude"
    and d["closed_table"][2]["final"]["decided_by"] == "bob"
    and d["closed_table"][2]["final"]["source"] == "discussion"
    and d["closed_table"][0]["final"]["source"] == "agreement", str(d)[:400])
rc, d = run("screen-resolve", MERGED, "--decisions",
            text("emptydec.csv", "id,final,decided_by,rationale,ack_a,ack_b\n"))
add("resolve变异:空决定表必命中", rc == 1 and d.get("error_code") == "EMPTY_TABLE",
    str(d)[:300])
rc, d = run("screen-resolve", MERGED, "--decisions", text("miss.csv",
            "id,final,decided_by,rationale,ack_a,ack_b\nP9,include,bob,无关项待查,yes,yes\n"))
add("resolve变异:对非分歧项做决定必命中", rc == 1
    and d.get("error_code") == "RESOLVE_UNKNOWN_ID", str(d)[:300])
rc, d = run("screen-resolve", MERGED, "--decisions",
            text("badfin.csv", DECISIONS.replace("P3,exclude", "P3,maybe")))
add("resolve变异:非法最终决定必命中", rc == 1 and d.get("error_code") == "DECISION_INVALID",
    str(d)[:300])
rc, d = run("screen-resolve", MERGED, "--decisions",
            text("badwho.csv", DECISIONS.replace("P3,exclude,bob", "P3,exclude,carol")))
add("resolve变异:记录人非筛选人必命中", rc == 1 and d.get("error_code") == "DECIDER_UNKNOWN",
    str(d)[:300])
rc, d = run("screen-resolve", MERGED, "--decisions", text("thin.csv", DECISIONS.replace(
    '"摘要显示访谈对象是街道树木感知而非绿地使用变化，按纳入标准第2条排除"', '"嗯"')))
add("resolve变异:理由过薄必命中", rc == 1 and d.get("error_code") == "RATIONALE_EMPTY",
    str(d)[:300])
rc, d = run("screen-resolve", MERGED, "--decisions",
            text("noack.csv", DECISIONS.replace("yes,yes", "yes,no")))
add("resolve变异:单方未确认必命中", rc == 1 and d.get("error_code") == "ACK_MISSING",
    str(d)[:300])
# 两条分歧只讨论一条 -> DISCUSSION_OPEN
bob2 = text("bob2.csv", BOB.replace('P5,include,"可达性分析可支撑讨论"',
                                    'P5,exclude,"与疫情时间窗无关"'))
merged2 = os.path.join(TMP, "merged2.json")
run("screen-merge", alice, bob2, "--corpus", corpus, "--out", merged2)
dec_partial = text("dec_partial.csv", "id,final,decided_by,rationale,ack_a,ack_b\n"
                   + DECISIONS.splitlines(True)[1])
rc, d = run("screen-resolve", merged2, "--decisions", dec_partial)
add("resolve变异:遗留未讨论分歧必命中", rc == 1 and d.get("error_code") == "DISCUSSION_OPEN"
    and d.get("missing") == ["P5"], str(d)[:300])
dec2 = text("decisions2.csv", "id,final,decided_by,rationale,ack_a,ack_b\n"
            + DECISIONS.splitlines(True)[1]
            + 'P5,exclude,bob,"与疫情时间窗无关，按纳入标准第1条排除",yes,yes\n')
resolved2 = os.path.join(TMP, "resolved2.json")
rc, d2 = run("screen-resolve", merged2, "--decisions", dec2, "--out", resolved2)
add("resolve正向:修订一版（bob改P5）后仍走通", rc == 0
    and d2["stats"] == {"n": 5, "closed": 2, "open": 0, "include": 1, "exclude": 4},
    str(d2)[:300])

# ================================================================ figcheck
FIGCHECK = os.path.join(TMP, "figcheck.json")
rc, d = run("figcheck", figspec, "--out", FIGCHECK)
add("figcheck正向:几何/尺寸/宽高比/哈希零误杀", rc == 0
    and d.get("summary") == {"panels": 1, "ok": 1}
    and d["panels"][0]["original"]["size"] == [100, 80]
    and d["panels"][0]["panel"]["size"] == [50, 40]
    and d["panels"][0]["aspect"]["crop"] == 1.25
    and d["panels"][0]["scale"] == [1.25, 1.25]
    and len(d["panels"][0]["original"]["sha256"]) == 64, str(d)[:400])


def spec_with(tag, **panel_kw):
    p = dict(FIGSPEC["panels"][0])
    p.update(panel_kw)
    return dump("spec-%s.json" % tag, {"spec_version": "figspec-v1",
                                       "shared_root": SHARED, "panels": [p]})


rc, d = run("figcheck", spec_with("oob", crop_box=[90, 10, 40, 32]))
add("figcheck变异:裁剪框越界必命中", rc == 1 and d.get("error_code") == "CROP_OUT_OF_BOUNDS"
    and d.get("image_size") == [100, 80], str(d)[:300])
rc, d = run("figcheck", spec_with("zero", crop_box=[10, 10, 0, 32]))
add("figcheck变异:零宽裁剪框必命中", rc == 1 and d.get("error_code") == "CROP_INVALID",
    str(d)[:300])
make_png(os.path.join(SHARED, "panels", "fig2c.png"), 40, 40)
rc, d = run("figcheck", spec_with("aspect", panel_file=os.path.join(SHARED, "panels", "fig2c.png")))
add("figcheck变异:小图不是声明的那一块必命中", rc == 1
    and d.get("error_code") == "CROP_ASPECT_MISMATCH"
    and d.get("panel_aspect") == 1.0, str(d)[:300])
rc, d = run("figcheck", spec_with("norig", original=os.path.join(SHARED, "raw", "ghost.png")))
add("figcheck变异:原图缺失必命中", rc == 1 and d.get("error_code") == "ORIGINAL_MISSING",
    str(d)[:300])
rc, d = run("figcheck", spec_with("npanel", panel_file=os.path.join(SHARED, "panels", "ghost.png")))
add("figcheck变异:小图缺失必命中", rc == 1 and d.get("error_code") == "PANEL_FILE_MISSING",
    str(d)[:300])
fake = os.path.join(SHARED, "raw", "note.png")
with open(fake, "w", encoding="utf-8") as fh:
    fh.write("not an image at all")
rc, d = run("figcheck", spec_with("fake", original=fake))
add("figcheck变异:伪图像格式必命中", rc == 1
    and d.get("error_code") == "IMAGE_FORMAT_UNKNOWN", str(d)[:300])
trunc = os.path.join(SHARED, "raw", "trunc.png")
with open(trunc, "wb") as fh:
    fh.write(open(ORIG, "rb").read()[:10])
rc, d = run("figcheck", spec_with("trunc", original=trunc))
add("figcheck变异:截断图像必命中", rc == 1 and d.get("error_code") == "IMAGE_CORRUPT",
    str(d)[:300])
rc, d = run("figcheck", dump("spec-dup.json",
            {"spec_version": "figspec-v1", "shared_root": SHARED,
             "panels": [FIGSPEC["panels"][0], FIGSPEC["panels"][0]]}))
add("figcheck变异:重复panel必命中", rc == 1 and d.get("error_code") == "DUPLICATE_PANEL",
    str(d)[:300])
rc, d = run("figcheck", dump("spec-noroot.json",
            {"spec_version": "figspec-v1", "shared_root": os.path.join(TMP, "ghost"),
             "panels": [FIGSPEC["panels"][0]]}))
add("figcheck变异:共享目录不可用必命中", rc == 1 and d.get("error_code") == "SHARED_ROOT_MISSING",
    str(d)[:300])

# ================================================================ figview
SVG = os.path.join(TMP, "figview_fig2b.svg")
rc, d = run("figview", figspec, "--panel", "fig2b", "--out", SVG, "--annotations", annotations)
svg_text = open(SVG, encoding="utf-8").read()
add("figview正向:原图红框+小图并排+批注定点零误杀", rc == 0
    and 'rect x="11" y="34" width="40" height="32"' in svg_text
    and "slice_017.png" in svg_text and "fig2b.png" in svg_text
    and d.get("annotations_drawn") == 2 and svg_text.count("<circle") == 2, str(d)[:300])
rc, d = run("figview", figspec, "--panel", "fig9z", "--out", os.path.join(TMP, "x.svg"))
add("figview变异:未知panel必命中", rc == 1 and d.get("error_code") == "PANEL_UNKNOWN",
    str(d)[:300])

# ================================================================ ann-check
ANNREP = os.path.join(TMP, "ann_report.json")
rc, d = run("ann-check", FIGCHECK, "--annotations", annotations, "--out", ANNREP)
add("ann正向:open/resolved分流+制图人清单零误杀", rc == 0
    and d.get("summary") == {"total": 2, "open": 1, "resolved": 1}
    and d["maker_checklist"][0]["point"] == [12.0, 8.0]
    and d["maker_checklist"][0]["panel"] == "fig2b", str(d)[:400])
ANN_ALL = ANNOTATIONS.replace('{"id":"AN-1","panel_id":"fig2b","author":"bob","x":12,"y":8,"text":"左上角疑似伪影，请核对原图","status":"open"}',
                              '{"id":"AN-1","panel_id":"fig2b","author":"bob","x":12,"y":8,"text":"左上角疑似伪影，请核对原图","status":"resolved","reply":"已核对原图确为镜头污渍，图注已说明","resolved_by":"alice"}')
rc, d = run("ann-check", FIGCHECK, "--annotations", text("ann_closed.jsonl", ANN_ALL),
            "--require-closed")
add("ann正向:全部闭环require-closed零误杀", rc == 0 and d["summary"]["open"] == 0,
    str(d)[:300])
rc, d = run("ann-check", FIGCHECK, "--annotations", annotations, "--require-closed")
add("ann变异:未闭环批注阻断交付必命中", rc == 1 and d.get("error_code") == "ANN_UNRESOLVED"
    and d.get("open") == ["AN-1"] and d.get("checklist"), str(d)[:300])
rc, d = run("ann-check", FIGCHECK, "--annotations", text("ann_oob.jsonl",
            '{"id":"A1","panel_id":"fig2b","author":"bob","x":99,"y":8,"text":"位置越界","status":"open"}\n'))
add("ann变异:锚点出界必命中", rc == 1 and d.get("error_code") == "ANN_OUT_OF_BOUNDS"
    and d.get("panel_size") == [50, 40], str(d)[:300])
rc, d = run("ann-check", FIGCHECK, "--annotations", text("ann_empty.jsonl",
            '{"id":"A1","panel_id":"fig2b","author":"bob","x":9,"y":8,"text":"  ","status":"open"}\n'))
add("ann变异:空批注必命中", rc == 1 and d.get("error_code") == "ANN_EMPTY", str(d)[:300])
rc, d = run("ann-check", FIGCHECK, "--annotations", text("ann_unk.jsonl",
            '{"id":"A1","panel_id":"fig9z","author":"bob","x":9,"y":8,"text":"位置","status":"open"}\n'))
add("ann变异:批注指向不存在小图必命中", rc == 1
    and d.get("error_code") == "ANN_PANEL_UNKNOWN", str(d)[:300])
rc, d = run("ann-check", FIGCHECK, "--annotations", text("ann_noreply.jsonl",
            '{"id":"A1","panel_id":"fig2b","author":"bob","x":9,"y":8,"text":"位置","status":"resolved","resolved_by":"alice"}\n'))
add("ann变异:闭环无回复必命中", rc == 1 and d.get("error_code") == "ANN_REPLY_MISSING",
    str(d)[:300])
rc, d = run("ann-check", FIGCHECK, "--annotations", text("ann_self.jsonl",
            '{"id":"A1","panel_id":"fig2b","author":"bob","x":9,"y":8,"text":"位置","status":"resolved","reply":"不用改","resolved_by":"bob"}\n'))
add("ann变异:自问自答闭环必命中", rc == 1 and d.get("error_code") == "ANN_SELF_RESOLVED",
    str(d)[:300])

# ================================================================ handover
def build_manifest(files):
    """files: dict(alice, bob, merged, resolved, decisions, figspec, ann_in, svg,
    corpus, figcheck)；默认完整闭环。"""
    F = files
    return {"manifest_version": "handover-v1", "case_id": "collab-demo",
            "members": ["alice", "bob"],
            "external_inputs": [F["corpus"], F["decisions"], F["figspec"], F["ann_in"]],
            "stages": [
                {"name": "screen_a", "member": "alice", "inputs": [F["corpus"]],
                 "artifacts": [{"path": F["alice"], "sha256": sha(F["alice"])}]},
                {"name": "screen_b", "member": "bob", "inputs": [F["corpus"]],
                 "artifacts": [{"path": F["bob"], "sha256": sha(F["bob"])}]},
                {"name": "merge", "member": "alice", "requires": ["screen_a", "screen_b"],
                 "inputs": [F["alice"], F["corpus"], F["bob"]],
                 "artifacts": [{"path": F["merged"], "sha256": sha(F["merged"])}]},
                # 下游消费上游产物时登记所依据的版本哈希（修订对账的关键）
                {"name": "resolve", "member": "bob", "requires": ["merge"],
                 "inputs": [{"path": F["merged"], "sha256": sha(F["merged"])},
                            F["decisions"]],
                 "artifacts": [{"path": F["resolved"], "sha256": sha(F["resolved"])}]},
                {"name": "figcheck", "member": "alice", "inputs": [F["figspec"]],
                 "artifacts": [{"path": F["figcheck"], "sha256": sha(F["figcheck"])}]},
                {"name": "annotate", "member": "alice", "requires": ["figcheck"],
                 "inputs": [F["figcheck"], F["ann_in"]],
                 "artifacts": [{"path": F["annrep"], "sha256": sha(F["annrep"])}]},
                {"name": "review", "member": "bob", "requires": ["annotate"],
                 "inputs": [F["annrep"], F["figspec"]],
                 "artifacts": [{"path": F["svg"], "sha256": sha(F["svg"])}]},
            ]}


FILES = dict(alice=alice, bob=bob, merged=MERGED, resolved=RESOLVED, decisions=decisions,
             figspec=figspec, ann_in=annotations, annrep=ANNREP, svg=SVG,
             corpus=corpus, figcheck=FIGCHECK)
man = dump("handover.json", build_manifest(FILES))
rc, d = run("handover", man)
add("handover正向:七产物哈希链+跨成员交接零误杀", rc == 0 and d.get("closed")
    and d.get("artifacts_verified") == 7
    and any(h["from_member"] != h["to_member"] for h in d.get("handoffs", []))
    and d.get("contributions") == {"alice": 4, "bob": 3}, str(d)[:400])
FILES2 = dict(FILES, bob=bob2, merged=merged2, resolved=resolved2, decisions=dec2)
man2 = dump("handover-rev.json", build_manifest(FILES2))
rc, d = run("handover", man2)
add("handover正向:修订一次重跑后仍能闭环（换一份材料同理）", rc == 0 and d.get("closed")
    and d.get("artifacts_verified") == 7, str(d)[:400])
# 下游引用旧版哈希：resolve 消费 merged 的假哈希（产物另存真实副本，先触发 STALE）
fake_resolved = text("fake_resolved.json", "{}")
m = build_manifest(FILES)
m["stages"][3]["inputs"][0]["sha256"] = "0" * 64
m["stages"][3]["artifacts"] = [{"path": fake_resolved, "sha256": sha(fake_resolved)}]
rc, d = run("handover", dump("handover-stale.json", m))
add("handover变异:上游修订后旧版引用必命中", rc == 1
    and d.get("error_code") == "STALE_HANDOFF" and d.get("stage") == "resolve", str(d)[:300])
m = build_manifest(FILES)
m["stages"][2]["artifacts"][0]["sha256"] = "0" * 64
rc, d = run("handover", dump("handover-badhash.json", m))
add("handover变异:产物哈希造假必命中", rc == 1 and d.get("error_code") == "HASH_MISMATCH"
    and d.get("stage") == "merge", str(d)[:300])
m = build_manifest(FILES)
m["stages"][3]["inputs"].append(os.path.join(TMP, "untracked.csv"))
rc, d = run("handover", dump("handover-broken.json", m))
add("handover变异:链路断裂必命中", rc == 1 and d.get("error_code") == "CHAIN_BROKEN"
    and d.get("stage") == "resolve", str(d)[:300])
m = build_manifest(FILES)
m["stages"][2], m["stages"][3] = m["stages"][3], m["stages"][2]
rc, d = run("handover", dump("handover-reorder.json", m))
add("handover变异:阶段顺序错误必命中", rc == 1
    and d.get("error_code") == "STAGE_ORDER_INVALID", str(d)[:300])
# bob 各自筛完但 alice 的下游从未消费 bob 的记录 -> 无跨成员交接
m = build_manifest(FILES)
m["stages"] = [s for s in m["stages"] if s["name"] not in ("resolve", "review")]
for s in m["stages"]:
    if s["name"] == "merge":
        s["inputs"] = [alice, corpus]
rc, d = run("handover", dump("handover-nocross.json", m))
add("handover变异:一方的记录无人接着用必命中", rc == 1
    and d.get("error_code") == "HANDOFF_MISSING", str(d)[:300])
rc, d = run("handover", dump("handover-1mem.json",
            {"manifest_version": "handover-v1", "case_id": "c", "members": ["alice"],
             "external_inputs": [corpus],
             "stages": [{"name": "s1", "member": "alice", "inputs": [corpus],
                         "artifacts": [{"path": alice, "sha256": sha(alice)}]}]}))
add("handover变异:单成员清单必命中", rc == 1
    and d.get("error_code") == "SIMULATED_COLLABORATION", str(d)[:300])
rc, d = run("handover", dump("handover-unknown.json",
            {"manifest_version": "handover-v1", "case_id": "c",
             "members": ["alice", "bob"], "external_inputs": [corpus],
             "stages": [{"name": "s1", "member": "carol", "inputs": [corpus],
                         "artifacts": [{"path": alice, "sha256": sha(alice)}]}]}))
add("handover变异:成员未登记必命中", rc == 1 and d.get("error_code") == "MEMBER_UNKNOWN",
    str(d)[:300])
rc, d = run("handover", dump("handover-noart.json",
            {"manifest_version": "handover-v1", "case_id": "c",
             "members": ["alice", "bob"], "external_inputs": [corpus],
             "stages": [{"name": "s1", "member": "alice", "inputs": [corpus],
                         "artifacts": [{"path": alice, "sha256": sha(alice)}]},
                        {"name": "s2", "member": "bob", "inputs": [alice],
                         "artifacts": []}]}))
add("handover变异:阶段无产物必命中", rc == 1 and d.get("error_code") == "STAGE_NO_ARTIFACT",
    str(d)[:300])
rc, d = run("handover", dump("handover-noartifact.json",
            {"manifest_version": "handover-v1", "case_id": "c",
             "members": ["alice", "bob"], "external_inputs": [corpus],
             "stages": [{"name": "s1", "member": "alice", "inputs": [corpus],
                         "artifacts": [{"path": os.path.join(TMP, "ghost.json"),
                                        "sha256": "0" * 64}]}]}))
add("handover变异:产物文件缺失必命中", rc == 1 and d.get("error_code") == "ARTIFACT_MISSING",
    str(d)[:300])

# ================================================================ schema / audit / gain
RESULT = {"case_id": "collab-demo", "status": "ok",
          "questions": [
              {"id": "Q1", "answer": "5 篇中 1 篇分歧（P3，20%），讨论后定 exclude",
               "evidence": [{"locator": "%s:stats.disagreed" % MERGED, "quote": "1"},
                            {"locator": "%s:line 3" % corpus,
                             "quote": "Interviews about street trees"}]},
              {"id": "Q2", "answer": "图2B 裁剪框为原图 [10,10,40,32]，宽高比核对通过",
               "evidence": [{"locator": "%s:panels.0.panel_id" % FIGCHECK,
                             "quote": "fig2b"}]}],
          "collaboration": {"members": ["alice", "bob"],
                            "handover": "handover.json"},
          "metrics": {"papers_total": 5, "disagreements": 1,
                      "pct_disagreement": 0.2, "cohen_kappa": KAPPA,
                      "resolved_decisions": 1, "open_decisions": 0,
                      "panels_ok": 1, "open_annotations": 1,
                      "resolved_annotations": 1},
          "lineage": {"snapshot": "snap-demo",
                      "inputs": [{"path": alice, "sha256": sha(alice)},
                                 {"path": bob, "sha256": sha(bob)},
                                 {"path": corpus, "sha256": sha(corpus)}]},
          "run": {"tool_version": "1.0.0", "python_version": "3.12.4",
                  "started_at": "2026-12-04T00:00:00Z"},
          "gain": {"measured_by": "python3 scripts/collab_tool.py gain baseline.json result.json",
                   "clarifying_questions": 2, "rework_rounds": 1,
                   "missed_disagreements": 0, "files_exchanged": 5,
                   "screenshots_exchanged": 0,
                   "disagreements_found": 1, "annotations_resolved": 1,
                   "panels_verified": 1},
          "artifacts": [{"path": MERGED, "sha256": sha(MERGED), "type": "merge"},
                        {"path": RESOLVED, "sha256": sha(RESOLVED), "type": "resolve"},
                        {"path": FIGCHECK, "sha256": sha(FIGCHECK), "type": "figcheck"},
                        {"path": SVG, "sha256": sha(SVG), "type": "figview"}],
          "sources": [alice, bob, corpus, figspec],
          "uncertainty": [], "unchecked": [], "change_log": []}
RES_P = dump("result-good.json", RESULT)
rc, d = run("schema", RES_P)
add("schema正向:契约合规零误杀", rc == 0 and d.get("ok"), str(d))
bad = dict(RESULT); bad.pop("lineage")
rc, d = run("schema", dump("result-nolin.json", bad))
add("schema变异:缺lineage必命中", rc == 1
    and any("lineage" in e for e in d.get("errors", [])), str(d)[:300])

AUD_ARGS = ["--screen", MERGED, "--resolved", RESOLVED, "--fig", FIGCHECK,
            "--ann", ANNREP]
rc, d = run("audit", RES_P, *AUD_ARGS)
add("audit正向:哈希/evidence/数字复算/协作/状态全过零误杀", rc == 0 and d.get("ok"),
    str(d)[:400])
bad = json.loads(json.dumps(RESULT))
bad["questions"][0]["evidence"][1]["quote"] = "不存在的引文"
rc, d = run("audit", dump("result-bq.json", bad), *AUD_ARGS)
add("audit变异:引文未逐字回原文必命中", rc == 1
    and any(e["code"] == "EVIDENCE_QUOTE_MISMATCH" for e in d.get("errors", [])),
    str(d)[:400])
bad = json.loads(json.dumps(RESULT))
bad["questions"][0]["evidence"].append("%s:line 99" % corpus)
rc, d = run("audit", dump("result-bl.json", bad), *AUD_ARGS)
add("audit变异:行号越界必命中", rc == 1
    and any(e["code"] == "EVIDENCE_LINE_OUT_OF_RANGE" for e in d.get("errors", [])),
    str(d)[:400])
bad = json.loads(json.dumps(RESULT))
bad["questions"][0]["evidence"].append("%s:line 1" % os.path.join(TMP, "ghost.md"))
rc, d = run("audit", dump("result-bf.json", bad), *AUD_ARGS)
add("audit变异:evidence指向不存在文件必命中", rc == 1
    and any(e["code"] == "EVIDENCE_FILE_NOT_FOUND" for e in d.get("errors", [])),
    str(d)[:400])
bad = json.loads(json.dumps(RESULT))
bad["questions"][0]["evidence"][0].pop("quote")
bad["questions"][0]["evidence"][0]["locator"] = "%s:line 3" % corpus
bad["questions"][0]["evidence"][0].pop("locator", None)
bad["questions"][0]["evidence"][0] = {"locator": "no-colon"}
rc, d = run("audit", dump("result-bloc.json", bad), *AUD_ARGS)
add("audit变异:定位不到句或字段必命中", rc == 1
    and any(e["code"] == "LOCATOR_INVALID" for e in d.get("errors", [])), str(d)[:400])
bad = json.loads(json.dumps(RESULT))
bad["lineage"]["inputs"][0]["sha256"] = "0" * 64
rc, d = run("audit", dump("result-bh.json", bad), *AUD_ARGS)
add("audit变异:输入哈希造假必命中", rc == 1
    and any(e["code"] == "INPUT_HASH_MISMATCH" for e in d.get("errors", [])), str(d)[:400])
bad = json.loads(json.dumps(RESULT))
bad["artifacts"][0]["path"] = MERGED + ".gone"
rc, d = run("audit", dump("result-bart.json", bad), *AUD_ARGS)
add("audit变异:产物文件不存在必命中", rc == 1
    and any(e["code"] == "ARTIFACT_FILE_NOT_FOUND" for e in d.get("errors", [])),
    str(d)[:400])
bad = json.loads(json.dumps(RESULT))
bad["metrics"]["disagreements"] = 3
rc, d = run("audit", dump("result-bm.json", bad), *AUD_ARGS)
add("audit变异:报告数字与源产物不符必命中", rc == 1
    and any(e["code"] == "RESULT_STATS_MISMATCH" and e.get("metric") == "disagreements"
            for e in d.get("errors", [])), str(d)[:400])
bad = json.loads(json.dumps(RESULT))
bad["collaboration"]["members"] = ["alice", "alice"]
rc, d = run("audit", dump("result-bm2.json", bad), *AUD_ARGS)
add("audit变异:协作成员去重后不足2人必命中", rc == 1
    and any(e["code"] == "SIMULATED_COLLABORATION" for e in d.get("errors", [])),
    str(d)[:400])
bad = json.loads(json.dumps(RESULT))
bad["unchecked"] = ["P3 摘要页码待核"]
rc, d = run("audit", dump("result-bs.json", bad), *AUD_ARGS)
add("audit变异:状态与unchecked矛盾必命中", rc == 1
    and any(e["code"] == "STATUS_INCONSISTENT" for e in d.get("errors", [])), str(d)[:400])
bad = json.loads(json.dumps(RESULT))
bad["metrics"]["cohen_kappa"] = 0.99
rc, d = run("audit", dump("result-bk.json", bad), *AUD_ARGS)
add("audit变异:kappa编造必命中", rc == 1
    and any(e["code"] == "RESULT_STATS_MISMATCH" and e.get("metric") == "cohen_kappa"
            for e in d.get("errors", [])), str(d)[:400])

baseline = json.loads(json.dumps(RESULT))
baseline["gain"] = {"measured_by": "manual",
                    "clarifying_questions": 9, "rework_rounds": 3,
                    "missed_disagreements": 1, "files_exchanged": 14,
                    "screenshots_exchanged": 6,
                    "disagreements_found": 0, "annotations_resolved": 0,
                    "panels_verified": 0}
rc, d = run("gain", dump("baseline.json", baseline), RES_P)
add("gain正向:同输入对照算增量零误杀", rc == 0 and d.get("fair", {}).get("same_inputs")
    and d["metrics"]["clarifying_questions"]["delta"] == -7
    and d["metrics"]["rework_rounds"]["delta"] == -2
    and d["metrics"]["missed_disagreements"]["delta"] == -1
    and d["metrics"]["disagreements_found"]["delta"] == 1
    and d["result_gain_block"]["measured_by"].startswith("python3"), str(d)[:400])
bad = json.loads(json.dumps(RESULT))
bad["lineage"]["snapshot"] = "snap-other"
rc, d = run("gain", dump("baseline2.json", baseline), dump("skill-other.json", bad))
add("gain变异:不同输入拒绝比较必命中", rc == 1
    and d.get("error_code") == "GAIN_UNFAIR_COMPARISON", str(d)[:300])

# ================================================================ 汇总
ok = sum(1 for _, c, _ in checks if c)
for name, cond, detail in checks:
    print(("PASS" if cond else "FAIL"), name, ("| " + detail if not cond else ""))
print("total %d/%d" % (ok, len(checks)))
sys.exit(0 if ok == len(checks) else 1)
