#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bench_run.py — 文献翻译 Skill 自检 bench（纯标准库，可重复运行）。

正向（零误杀）：完整管线 extract→align→terms→anchors→metrics→assemble→validate
  在 2 个样例上必须全部通过（exit=0）。
变异（必命中）：对译文/术语表/result 注入题面点名的典型错误，对应机检必须 FAIL
  （脚本 exit!=0 且输出含预期 check 名）。

运行：python3 bench/bench_run.py   （从 submission/ 目录内任意位置均可）
"""
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TT = os.path.join(ROOT, "scripts", "term_tool.py")
VR = os.path.join(ROOT, "scripts", "validate_result.py")
FX = os.path.join(ROOT, "bench", "fixtures")
EX = os.path.join(ROOT, "examples")

RESULTS = []


def run(args, cwd=None):
    p = subprocess.run([sys.executable] + args, capture_output=True, text=True, cwd=cwd or ROOT)
    return p.returncode, p.stdout + p.stderr


def record(name, ok, detail=""):
    RESULTS.append((name, ok, detail))
    print("%s %-58s %s" % ("PASS" if ok else "FAIL", name, detail))


def pipeline(work, source, tmap, gloss, case_id):
    """跑完整正向管线，返回 (ok, paths, last_output)。"""
    p = {}
    p["manifest"] = os.path.join(work, "manifest.json")
    p["align"] = os.path.join(work, "align.json")
    p["terms"] = os.path.join(work, "terms.json")
    p["anchors"] = os.path.join(work, "anchors.json")
    p["metrics"] = os.path.join(work, "metrics.json")
    p["result"] = os.path.join(work, "result.json")
    p["validation"] = os.path.join(work, "validation.json")
    steps = [
        [TT, "extract", "--source", source, "--out", p["manifest"]],
        [TT, "align", "--manifest", p["manifest"], "--translation-map", tmap, "--out", p["align"]],
        [TT, "terms", "--manifest", p["manifest"], "--translation-map", tmap,
         "--glossary", gloss, "--out", p["terms"]],
        [TT, "anchors", "--manifest", p["manifest"], "--translation-map", tmap, "--out", p["anchors"]],
        [TT, "metrics", "--align", p["align"], "--terms", p["terms"], "--anchors", p["anchors"],
         "--out", p["metrics"]],
        [TT, "assemble", "--manifest", p["manifest"], "--translation-map", tmap,
         "--glossary", gloss, "--align", p["align"], "--terms", p["terms"],
         "--anchors", p["anchors"], "--metrics", p["metrics"],
         "--case-id", case_id, "--out", p["result"]],
        [VR, "verify", "--result", p["result"], "--manifest", p["manifest"],
         "--align", p["align"], "--terms", p["terms"], "--anchors", p["anchors"],
         "--out", p["validation"]],
    ]
    out_all = ""
    for s in steps:
        rc, out = run(s)
        out_all += out
        if rc != 0:
            return False, p, out_all
    v = json.load(open(p["validation"], encoding="utf-8"))
    return v["ok"], p, out_all


def write(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def main():
    tmp = tempfile.mkdtemp(prefix="bench_reading_q3_")
    print("bench workspace:", tmp)

    src1 = os.path.join(EX, "sample_extraction.txt")
    map1 = os.path.join(EX, "translation_map.json")
    glo1 = os.path.join(EX, "glossary.tsv")

    # ================= 正向：零误杀 =================
    w1 = os.path.join(tmp, "pos1"); os.makedirs(w1)
    ok, paths, out = pipeline(w1, src1, map1, glo1, "bench-pos-1")
    record("pos1 完整管线样例一（16段/跨页页眉dup/图注）", ok, out.strip().split("\n")[-1][:80])

    src2 = os.path.join(FX, "fixture2_source.txt")
    w2 = os.path.join(tmp, "pos2_src"); os.makedirs(w2)
    rc, out = run([TT, "extract", "--source", src2, "--out", os.path.join(w2, "manifest.json")])
    man = json.load(open(os.path.join(w2, "manifest.json"), encoding="utf-8"))
    xpage = [pp["para_id"] for pp in man["paragraphs"] if pp["cross_page"]]
    caps = [pp["para_id"] for pp in man["paragraphs"] if pp["type"] == "caption"]
    record("pos2 extract 跨页接续识别（第二篇：跨页段+图注+表注）",
           rc == 0 and len(xpage) >= 1 and len(caps) >= 2,
           "cross_page=%s captions=%s" % (xpage, caps))

    # 第二篇正向全管线：含 uncertain 标注段 -> status=partial 且 validate 通过
    w3 = os.path.join(tmp, "pos2_full"); os.makedirs(w3)
    tmap2 = []
    tr = {
        "Electrocatalytic nitrate reduction on a copper-foam electrode":
            "铜泡沫电极上的电催化硝酸盐还原",
    }
    term_tr = {"electrocatalytic nitrate reduction": "电催化硝酸盐还原",
               "copper-foam electrode": "铜泡沫电极",
               "Faradaic efficiency": "法拉第效率",
               "nitrate reduction": "硝酸盐还原",
               "ammonia": "氨", "nitrate": "硝酸盐"}
    for pp in man["paragraphs"]:
        t = pp["text"]
        e = {"para_id": pp["para_id"], "status": "translated", "rationale": "bench 合成译文（保留全部锚点）"}
        if pp["type"] == "heading":
            e["status"] = "skipped_heading"; e["rationale"] = "栏目标记保留原文"
        elif pp["dup_of"]:
            e["status"] = "duplicate_review"; e["rationale"] = "跨页重复页眉"
        else:
            zh = tr.get(t, "")
            if not zh:
                zh = "（bench 合成译文）" + t  # 保锚点：先直嵌原文再让术语命中由 glossary 控制
                for k, v in term_tr.items():
                    if re.search(r"(?<![A-Za-z0-9])" + re.escape(k) + r"s?\b", t, re.I):
                        zh += "【" + v + "】"
            e["translation"] = zh
        tmap2.append(e)
    gloss2 = os.path.join(w3, "glossary.tsv")
    with open(gloss2, "w", encoding="utf-8") as f:
        f.write("term\ttarget\tfreq\tfirst_para\tvariants\tstatus\tnotes\n")
        for k, v in term_tr.items():
            f.write("%s\t%s\t2\tP0001\t%s\tlocked\t\n" % (k, v, k))
    rc, _ = run([TT, "extract", "--source", src2, "--out", os.path.join(w3, "manifest.json")])
    assert rc == 0
    map2 = os.path.join(w3, "map2.json"); write(map2, tmap2)
    # 标注一段 uncertain（含 rationale），验证 status=partial 路径
    for e in tmap2:
        if e["para_id"] == caps[0]:
            e["status"] = "uncertain"
            e["translation"] = ""
            e["rationale"] = "图注含未提供的原始曲线语境，暂标 uncertain，待人工核对 Figure 1 后回填。"
            break
    write(map2, tmap2)
    # 两遍收敛：合成译文按 anchors 的允许中文线索回填否定/限定词（线索表与脚本同源，不另建词表）
    anchors_path = os.path.join(w3, "anchors_pass.json")
    for _ in range(4):
        rc, out = run([TT, "anchors", "--manifest", os.path.join(w3, "manifest.json"),
                       "--translation-map", map2, "--out", anchors_path])
        if rc == 0:
            break
        rep = json.load(open(anchors_path, encoding="utf-8"))
        byid = {e["para_id"]: e for e in tmap2}
        for x in rep["paragraphs"]:
            for fobj in x["fails"]:
                if fobj["check"] == "anchor_negation":
                    hints = fobj["detail"].split("允许 ", 1)[1].rstrip("）").split("/")
                    zh = byid[x["para_id"]]["translation"]
                    if hints[0] not in zh:
                        byid[x["para_id"]]["translation"] = zh + "（" + hints[0] + "）"
        write(map2, tmap2)
    ok2, paths2, out2 = pipeline(w3, src2, map2, gloss2, "bench-pos-2")
    r2 = json.load(open(paths2["result"], encoding="utf-8"))
    record("pos2 完整管线样例二（含 uncertain 标注段 -> partial 不被误杀）",
           ok2 and r2["status"] == "partial", "status=%s" % r2["status"])

    # ================= 变异：必命中 =================
    base_map = json.load(open(map1, encoding="utf-8"))

    def mutate_map(fn):
        m = [dict(e) for e in base_map]
        fn(m)
        p = os.path.join(tmp, "mut_map.json"); write(p, m)
        return p

    def expect_fail(name, script_args, check_kw, pre=None):
        d = os.path.join(tmp, name.split(" ")[0]); os.makedirs(d, exist_ok=True)
        man = os.path.join(d, "manifest.json")
        rc, _ = run([TT, "extract", "--source", src1, "--out", man])
        args = [a.replace("{MAN}", man) for a in script_args]
        rc, out = run(args)
        ok = rc != 0 and check_kw in out
        record(name, ok, "rc=%d kw=%s" % (rc, check_kw))

    # M1 术语不一致（标题用“光解水”而非锁定译名）
    def m1(m):
        m[0]["translation"] = "掺杂钙钛矿氧化物上的光解水"
    expect_fail("mut1 术语不一致必被抓", [TT, "terms", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m1), "--glossary", glo1,
                "--out", os.path.join(tmp, "m1.json")], "term_consistency")

    # M2 漏段（删掉 P0011 条目）
    def m2(m):
        del m[10]
    expect_fail("mut2 漏段必被抓", [TT, "align", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m2), "--out", os.path.join(tmp, "m2.json")],
                "align_missing")

    # M3 段落错位（P0011/P0012 译文对调）
    def m3(m):
        m[10]["translation"], m[11]["translation"] = m[11]["translation"], m[10]["translation"]
        m[10]["translation"] = m[10]["translation"].replace("128 µmol/h", "").replace("3.1 eV", "").replace("Figure 2", "").replace("Table 1", "")
    expect_fail("mut3 段错位/锚点丢失必被抓", [TT, "anchors", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m3), "--out", os.path.join(tmp, "m3.json")],
                "anchor_")

    # M4 数字单位篡改（128 µmol/h -> 128 mmol/h）
    def m4(m):
        for e in m:
            if e["para_id"] == "P0011":
                e["translation"] = e["translation"].replace("128 µmol/h", "128 mmol/h")
    expect_fail("mut4 数字单位篡改必被抓", [TT, "anchors", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m4), "--out", os.path.join(tmp, "m4.json")],
                "anchor_number")

    # M5 引用编号丢失（去掉 [12]）
    def m5(m):
        for e in m:
            if e["para_id"] == "P0006":
                e["translation"] = e["translation"].replace(" [12]", "")
    expect_fail("mut5 引用编号丢失必被抓", [TT, "anchors", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m5), "--out", os.path.join(tmp, "m5.json")],
                "anchor_citation")

    # M6 否定翻转（未发生降解 -> 发生降解）
    def m6(m):
        for e in m:
            if e["para_id"] == "P0003":
                e["translation"] = e["translation"].replace("未发生降解", "发生降解")
    expect_fail("mut6 否定关系翻转必被抓", [TT, "anchors", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m6), "--out", os.path.join(tmp, "m6.json")],
                "anchor_negation")

    # M7 图表编号丢失（Figure 2 -> 下图）
    def m7(m):
        for e in m:
            if e["para_id"] == "P0011":
                e["translation"] = e["translation"].replace("Figure 2", "下图").replace("Table 1", "下表")
    expect_fail("mut7 图表编号丢失必被抓", [TT, "anchors", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m7), "--out", os.path.join(tmp, "m7.json")],
                "anchor_figtab")

    # M8 公式编号丢失（(3) 删除）
    def m8(m):
        for e in m:
            if e["para_id"] == "P0008":
                e["translation"] = e["translation"].replace(" (3)", "")
    expect_fail("mut8 公式编号丢失必被抓", [TT, "anchors", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m8), "--out", os.path.join(tmp, "m8.json")],
                "anchor_eqref")

    # M9 图注不译
    def m9(m):
        for e in m:
            if e["para_id"] == "P0012":
                e["status"] = "untranslated"; e["translation"] = ""
    expect_fail("mut9 图注漏译必被抓", [TT, "align", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m9), "--out", os.path.join(tmp, "m9.json")],
                "align_caption_missing")

    # M10 result 编造引文（source_excerpt 非原文）
    w10 = os.path.join(tmp, "mut10"); os.makedirs(w10)
    ok10, p10, _ = pipeline(w10, src1, map1, glo1, "bench-mut10")
    r10 = json.load(open(p10["result"], encoding="utf-8"))
    r10["bilingual"][0]["source_excerpt"] = "This excerpt was fabricated and never appeared."
    write(p10["result"], r10)
    rc, out = run([VR, "verify", "--result", p10["result"], "--manifest", p10["manifest"],
                   "--align", p10["align"], "--terms", p10["terms"],
                   "--anchors", p10["anchors"], "--out", p10["validation"]])
    record("mut10 编造引文必被抓", rc != 0 and "evidence_verbatim_source" in out, "rc=%d" % rc)

    # M11 result 编造指标（coverage 手写 1.0 而实际漏段）
    w11 = os.path.join(tmp, "mut11"); os.makedirs(w11)
    m11p = mutate_map(lambda m: m.__delitem__(10))
    rc, _ = run([TT, "align", "--manifest", os.path.join(w1, "manifest.json"),
                 "--translation-map", m11p, "--out", os.path.join(w11, "align.json")])
    for k in ("terms", "anchors", "metrics"):
        import shutil; shutil.copy(os.path.join(w1, k + ".json"), os.path.join(w11, k + ".json"))
    rc, out = run([VR, "verify", "--result", p10["result"], "--manifest", p10["manifest"],
                   "--align", os.path.join(w11, "align.json"),
                   "--terms", os.path.join(w11, "terms.json"),
                   "--anchors", os.path.join(w11, "anchors.json"),
                   "--out", os.path.join(w11, "validation.json")])
    record("mut11 指标与机检不一致必被抓", rc != 0 and "metrics_recomputed_not_fabricated" in out,
           "rc=%d" % rc)

    # M12 gain 输入不一致拒绝计算
    b = {"input_sha256": "aaa", "permissions": "p", "model": "m", "metrics": {"coverage_rate": 0.8}}
    s = {"input_sha256": "bbb", "permissions": "p", "model": "m", "metrics": {"coverage_rate": 1.0}}
    write(os.path.join(tmp, "b.json"), b); write(os.path.join(tmp, "s.json"), s)
    rc, out = run([TT, "gain", "--baseline", os.path.join(tmp, "b.json"),
                   "--skill", os.path.join(tmp, "s.json"), "--out", os.path.join(tmp, "g.json")])
    record("mut12 gain 输入哈希不一致必拒绝", rc != 0 and "不一致" in out, "rc=%d" % rc)

    # M13 重复段号 map 条目
    def m13(m):
        m.append(dict(m[0]))
    expect_fail("mut13 重复段号必被抓", [TT, "align", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m13), "--out", os.path.join(tmp, "m13.json")],
                "align_duplicate")

    # M14 限定词丢失（provided that -> 直接陈述）
    def m14(m):
        for e in m:
            if e["para_id"] == "P0014":
                e["translation"] = e["translation"].replace("仅当 pH 保持在 7 时，", "").replace("，前提是不存在牺牲剂", "")
    expect_fail("mut14 限定条件丢失必被抓", [TT, "anchors", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m14), "--out", os.path.join(tmp, "m14.json")],
                "anchor_negation")

    # M15 空文字层（扫描件）处置：extract 必须报 empty_text_layer，assemble 必须记 gap
    w15 = os.path.join(tmp, "mut15"); os.makedirs(w15)
    empty_src = os.path.join(w15, "empty.txt")
    open(empty_src, "w", encoding="utf-8").write("")
    rc, out = run([TT, "extract", "--source", empty_src, "--out", os.path.join(w15, "manifest.json")])
    man15 = json.load(open(os.path.join(w15, "manifest.json"), encoding="utf-8"))
    record("mut15 文字层缺失信号必出现（禁止编造内容）",
           rc == 0 and man15["anomalies"]["empty_text_layer"] is True,
           "empty_text_layer=%s" % man15["anomalies"]["empty_text_layer"])

    # M16 术语表未真正执行（只写在提示里）：术语表新增条目，正文用了别的译名
    def m16(m):
        for e in m:
            if e["para_id"] == "P0006":
                e["translation"] = e["translation"].replace("光催化水分解", "光照下水的分解")
    g16 = os.path.join(tmp, "gloss16.tsv")
    open(g16, "w", encoding="utf-8").write(
        open(glo1, encoding="utf-8").read() + "hydrogen production\t制氢\t2\tP0003\thydrogen production\tlocked\t\n")
    w16 = os.path.join(tmp, "mut16"); os.makedirs(w16)
    rc, _ = run([TT, "extract", "--source", src1, "--out", os.path.join(w16, "manifest.json")])
    rc16, out16 = run([TT, "terms", "--manifest", os.path.join(w16, "manifest.json"),
                       "--translation-map", mutate_map(m16), "--glossary", g16,
                       "--out", os.path.join(w16, "terms.json")])
    record("mut16 术语表只写不执行必被抓", rc16 != 0 and "term_consistency" in out16, "rc=%d" % rc16)

    # M17 术语表有词未填译名（锁定不完整）
    g17 = os.path.join(tmp, "gloss17.tsv")
    open(g17, "w", encoding="utf-8").write(open(glo1, encoding="utf-8").read()
                                          + "visible light\t\t1\tP0003\tvisible light\tdraft\t\n")
    rc17, out17 = run([TT, "terms", "--manifest", os.path.join(w16, "manifest.json"),
                       "--translation-map", map1, "--glossary", g17,
                       "--out", os.path.join(tmp, "m17.json")])
    record("mut17 术语表未填译名必被抓", rc17 != 0 and "terms_without_target" in json.dumps(
        json.load(open(os.path.join(tmp, "m17.json"), encoding="utf-8"))), "rc=%d" % rc17)

    # M18 段落错位：map 顺序被打乱（P0003/P0004 互换位置）-> align_order
    def m18(m):
        m[2], m[3] = m[3], m[2]
    expect_fail("mut18 段序错乱必被抓", [TT, "align", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m18), "--out", os.path.join(tmp, "m18.json")],
                "align_order")

    # M19 编造未报告内容：result 里出现原文不存在的段号
    w19 = os.path.join(tmp, "mut19"); os.makedirs(w19)
    ok19, p19, _ = pipeline(w19, src1, map1, glo1, "bench-mut19")
    r19 = json.load(open(p19["result"], encoding="utf-8"))
    r19["bilingual"].append({"para_id": "P9999", "page": "9", "type": "body",
                            "source_excerpt": "fabricated paragraph", "translation": "编造段",
                            "status": "translated", "rationale": "x"})
    write(p19["result"], r19)
    rc, out = run([VR, "verify", "--result", p19["result"], "--manifest", p19["manifest"],
                   "--align", p19["align"], "--terms", p19["terms"],
                   "--anchors", p19["anchors"], "--out", p19["validation"]])
    record("mut19 凭空增段必被抓", rc != 0 and "evidence_locate_para_page" in out, "rc=%d" % rc)

    # M20 success 造假：机检未过仍写 status=success
    w20 = os.path.join(tmp, "mut20"); os.makedirs(w20)
    ok20, p20, _ = pipeline(w20, src1, map1, glo1, "bench-mut20")
    r20 = json.load(open(p20["result"], encoding="utf-8"))
    r20["metrics"]["anchor_failures"] = 7          # 编造指标
    r20["status"] = "success"
    write(p20["result"], r20)
    rc, out = run([VR, "verify", "--result", p20["result"], "--manifest", p20["manifest"],
                   "--align", p20["align"], "--terms", p20["terms"],
                   "--anchors", p20["anchors"], "--out", p20["validation"]])
    record("mut20 指标编造+状态造假必被抓",
           rc != 0 and "metrics_recomputed_not_fabricated" in out, "rc=%d" % rc)

    # M21 未译段含混处理：uncertain 但不写依据 -> align 必须抓
    def m21(m):
        for e in m:
            if e["para_id"] == "P0006":
                e["status"] = "uncertain"; e["translation"] = ""; e["rationale"] = ""
    expect_fail("mut21 不确定段不写依据必被抓", [TT, "align", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m21), "--out", os.path.join(tmp, "m21.json")],
                "align_uncertain_no_rationale")

    # M22 语言混杂/乱码信号：替换符超标须被 extract 报告
    w22 = os.path.join(tmp, "mut22"); os.makedirs(w22)
    bad_src = os.path.join(w22, "garbled.txt")
    open(bad_src, "w", encoding="utf-8").write(
        "Abstract\n\n" + ("This sentence is readable. \ufffd\ufffd\ufffd\ufffd " * 30) + "\n")
    rc, out = run([TT, "extract", "--source", bad_src, "--out", os.path.join(w22, "manifest.json")])
    man22 = json.load(open(os.path.join(w22, "manifest.json"), encoding="utf-8"))
    record("mut22 乱码/语言混杂信号必上报",
           rc == 0 and man22["anomalies"]["replacement_char_count"] > 0,
           "replacement_char_count=%d" % man22["anomalies"]["replacement_char_count"])

    # M23 PDF 扫描件（无文字层）：pdf_text 必须退出码 3 且不产出内容
    w23 = os.path.join(tmp, "mut23"); os.makedirs(w23)
    scan = os.path.join(w23, "scan.pdf")
    open(scan, "wb").write(b"%PDF-1.4\n1 0 obj\n<< /Type /Page /Contents 2 0 R >>\nendobj\n"
                           b"2 0 obj\n<< /Length 0 >>\nstream\n\nendstream\nendobj\n"
                           b"trailer\n<< /Root 1 0 R >>\n%%EOF\n")
    rc, out = run([os.path.join(ROOT, "scripts", "pdf_text.py"), scan,
                   os.path.join(w23, "out.txt"), "--report", os.path.join(w23, "rep.json")])
    rep23 = json.load(open(os.path.join(w23, "rep.json"), encoding="utf-8"))
    record("mut23 扫描件无文字层必以退出码3报信号", rc == 3 and rep23["empty_text_layer"] is True,
           "rc=%d empty=%s" % (rc, rep23["empty_text_layer"]))

    # M24 gain 正常路径：同输入同权限必须算出 delta（正向，防误杀）
    b24 = {"input_sha256": "same", "permissions": "same", "model": "same",
           "metrics": {"coverage_rate": 0.73, "term_consistency_rate": 0.61,
                       "anchor_failures": 11, "manual_rechecks": 9, "runtime_seconds": 620}}
    s24 = {"input_sha256": "same", "permissions": "same", "model": "same",
           "metrics": {"coverage_rate": 1.0, "term_consistency_rate": 1.0,
                       "anchor_failures": 0, "manual_rechecks": 2, "runtime_seconds": 430}}
    write(os.path.join(tmp, "b24.json"), b24); write(os.path.join(tmp, "s24.json"), s24)
    rc, out = run([TT, "gain", "--baseline", os.path.join(tmp, "b24.json"),
                   "--skill", os.path.join(tmp, "s24.json"), "--out", os.path.join(tmp, "g24.json")])
    g24 = json.load(open(os.path.join(tmp, "g24.json"), encoding="utf-8")) if rc == 0 else {}
    record("pos3 gain 同输入同权限必须真算出 delta",
           rc == 0 and g24.get("deltas", {}).get("coverage_rate", {}).get("delta") == 0.27,
           "delta(coverage)=%s" % g24.get("deltas", {}).get("coverage_rate", {}).get("delta"))

    # pos4 用运行时生成的最小 PDF（提交内不放二进制资源）
    def build_min_pdf(path):
        c1 = b"BT /F1 12 Tf (Hello photocatalysis ) Tj [(water splitting)-200(an oxide)] TJ ET"
        c2 = b"BT /F1 12 Tf (Second page text here.) Tj ET"
        objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
                b"<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >>",
                b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R >>",
                b"<< /Length %d >>\nstream\n" % len(c1) + c1 + b"\nendstream",
                b"<< /Type /Page /Parent 2 0 R /Contents 6 0 R >>",
                b"<< /Length %d >>\nstream\n" % len(c2) + c2 + b"\nendstream"]
        out = bytearray(b"%PDF-1.4\n")
        offs = []
        for i, o in enumerate(objs, 1):
            offs.append(len(out)); out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
        x = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        for off in offs:
            out += b"%010d 00000 n \n" % off
        out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)
        open(path, "wb").write(bytes(out))

    # pos4 PDF 闭环：pdf_text 抽文本层 -> extract 分段（证明真实 PDF 路径跑通，不只吃 txt）
    w25 = os.path.join(tmp, "pos4_pdf"); os.makedirs(w25)
    pdf = os.path.join(w25, "sample_min.pdf")
    build_min_pdf(pdf)
    rc, out = run([os.path.join(ROOT, "scripts", "pdf_text.py"), pdf,
                   os.path.join(w25, "paper.txt"), "--report", os.path.join(w25, "rep.json")])
    rc2, out2 = run([TT, "extract", "--source", os.path.join(w25, "paper.txt"),
                     "--out", os.path.join(w25, "manifest.json")])
    man25 = json.load(open(os.path.join(w25, "manifest.json"), encoding="utf-8")) if rc2 == 0 else {"paragraphs": []}
    txt_all = " ".join(p["text"] for p in man25["paragraphs"])
    record("pos4 PDF→文本层→分段闭环跑通（未编造，字符来自 PDF）",
           rc == 0 and rc2 == 0 and man25.get("anomalies", {}).get("empty_text_layer") is False
           and "water splitting" in txt_all and man25["n_pages"] == 2,
           "paras=%d pages=%s" % (man25.get("n_paragraphs", 0), man25.get("n_pages")))

    # M25 著者-年份引用被改写（Zhang et al. (2021) → 张团队 2021 年）
    def m25(m):
        for e in m:
            if e["para_id"] == "P0006":
                e["translation"] = e["translation"].replace("Zhang et al. (2021)", "张团队 2021 年")
    expect_fail("mut25 著者-年份引用被改写必被抓", [TT, "anchors", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m25), "--out", os.path.join(tmp, "m25.json")],
                "anchor_citation")

    # M26 单位符号被替换为中文（约定：单位符号原样保留，便于数值核对）
    def m26(m):
        for e in m:
            if e["para_id"] == "P0003":
                e["translation"] = e["translation"].replace("100 h", "一百小时")
    expect_fail("mut26 数字单位改写必被抓", [TT, "anchors", "--manifest", "{MAN}",
                "--translation-map", mutate_map(m26), "--out", os.path.join(tmp, "m26.json")],
                "anchor_number")

    # pos5 / mut24 glossary_bank：同译名合并通过；异译名冲突必被 check 裁决（不许静默覆盖）
    GB = os.path.join(ROOT, "scripts", "glossary_bank.py")
    w26 = os.path.join(tmp, "bank"); os.makedirs(w26)
    rc, _ = run([GB, "merge", "--bank", os.path.join(ROOT, "templates", "glossary_bank.tsv"),
                 "--new", glo1, "--case", "bench-A", "--out", os.path.join(w26, "b1.tsv")])
    rc2, _ = run([GB, "check", "--bank", os.path.join(w26, "b1.tsv"),
                  "--out", os.path.join(w26, "b1.check.json")])
    record("pos5 术语库同译名合并不被误杀", rc == 0 and rc2 == 0, "merge=%d check=%d" % (rc, rc2))
    conf = os.path.join(w26, "conflict.tsv")
    open(conf, "w", encoding="utf-8").write(
        "term\ttarget\tfreq\tfirst_para\tvariants\tstatus\tnotes\nband gap\t能隙\t2\tP0003\tband gap\tlocked\t\n")
    rc3, _ = run([GB, "merge", "--bank", os.path.join(w26, "b1.tsv"), "--new", conf,
                  "--case", "bench-B", "--out", os.path.join(w26, "b2.tsv")])
    rc4, out4 = run([GB, "check", "--bank", os.path.join(w26, "b2.tsv"),
                     "--out", os.path.join(w26, "b2.check.json")])
    record("mut24 术语库异译名静默覆盖必被裁决", rc3 == 0 and rc4 != 0 and "conflict" in out4,
           "merge=%d check=%d" % (rc3, rc4))

    n_ok = sum(1 for _, ok, _ in RESULTS if ok)
    n_all = len(RESULTS)
    print("\n==== bench: %d/%d 全绿 ====" % (n_ok, n_all))
    return 0 if n_ok == n_all else 1


if __name__ == "__main__":
    sys.exit(main())
