#!/usr/bin/env python3
"""selftest.py — deck_tool 自证夹具（提交前/改动后回归）。
自造 4 页 deck（图/表/页脚/备注）→ 9 op 全量应用 → 断言幂等字节一致、母版门禁、换图比例、
表格、页码联动、备注不被覆盖、删页无孤儿、异常留痕不中断、硬校验仍拦截；`--render` 追加渲染回归。
用法: python3 selftest.py [--render]；退出码 0=全通过, 1=有失败。仅标准库+python-pptx(+soffice)。
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "deck_tool.py")
FAIL = []


def check(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " | %s" % (info,)))
    if not cond:
        FAIL.append(name)


def png(path, w, h, rgb):
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(t, d):
        c = t + d
        return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n"
                           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def fixture(d):
    from pptx import Presentation
    from pptx.util import Inches, Pt
    png(d + "/a43.png", 400, 300, (200, 40, 60))
    png(d + "/a169.png", 480, 270, (30, 90, 200))
    prs = Presentation()
    L = prs.slide_layouts
    s = prs.slides.add_slide(L[0])
    s.shapes.title.text = "示例研究：界面钝化"
    s.placeholders[1].text = "组会 | 2026-11"
    s = prs.slides.add_slide(L[1])
    s.shapes.title.text = "背景"
    s.placeholders[1].text = "缺陷密度高\n复合损失占 60%\n研究问题：能否兼得？"
    s.placeholders[1].text_frame.paragraphs[1].level = 1
    s = prs.slides.add_slide(L[8])
    s.shapes.title.text = "结果：PCE 23.7%"
    s.placeholders[1].insert_picture(d + "/a43.png")
    s.placeholders[2].text = "Fig.2 J-V 曲线"
    s.notes_slide.notes_text_frame.text = "强调提升来自钝化。"
    s = prs.slides.add_slide(L[5])
    s.shapes.title.text = "数据"
    tb = s.shapes.add_table(3, 2, Inches(1), Inches(2), Inches(6), Inches(2)).table
    for r, row in enumerate([["样品", "PCE"], ["对照", "21.3"], ["目标", "23.7"]]):
        for c, v in enumerate(row):
            tb.cell(r, c).text = v
    for i, sl in enumerate(prs.slides, 1):
        t = sl.shapes.add_textbox(Inches(8), Inches(6.7), Inches(1.4), Inches(0.3))
        t.text_frame.text = "第 %d 页 / 共 %d 页" % (i, len(prs.slides))
        t.text_frame.paragraphs[0].font.size = Pt(10)
    prs.save(d + "/src.pptx")
    return d + "/src.pptx"


def run(*a):
    return subprocess.run([sys.executable, TOOL] + [str(x) for x in a], capture_output=True, text=True)


def jload(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def jdump(o, p):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, ensure_ascii=False, indent=1)


def main():
    from pptx import Presentation
    d = tempfile.mkdtemp(prefix="deck_selftest_")
    src = fixture(d)
    plan = {"meta": {"case_id": "selftest", "source_deck": src, "max_slides": 6}, "ops": [
        {"op_id": "01", "op": "set_title", "slide": 3, "text": "界面钝化使 PCE 达 23.7%"},
        {"op_id": "02", "op": "set_body", "slide": 2, "ph_idx": 1,
         "bullets": [["缺陷密度 1e17 cm-3", 0], ["复合占 55%", 1], ["问题：能否兼得？", 0]]},
        {"op_id": "03", "op": "replace_text", "slide": 2, "ph_idx": 1, "find": "55%", "replace": "58%"},
        {"op_id": "04", "op": "set_notes", "slide": 3, "mode": "append", "text": "对照 Fig.2 填充因子。"},
        {"op_id": "05", "op": "set_image", "slide": 3, "ph_idx": 1, "image": d + "/a169.png"},
        {"op_id": "06", "op": "set_table", "slide": 4, "shape": 1,
         "cells": [{"r": 2, "c": 1, "text": "23.7"}]},
        {"op_id": "07", "op": "add_slide", "layout": "Title and Content", "after": 4,
         "title": "后续工作", "bullets": ["放大组件"]},
        {"op_id": "08", "op": "move_slide", "slide": 4, "to": 3},
        {"op_id": "09", "op": "delete_slide", "slide": 1}]}
    pp = d + "/plan.json"
    jdump(plan, pp)

    r = run("inspect", src, d + "/map.json")
    m = jload(d + "/map.json")
    check("inspect: 4 页 + 图片/表格元数据", r.returncode == 0 and len(m["slides"]) == 4
          and any("image" in s for s in m["slides"][2]["shapes"])
          and any("table" in s for s in m["slides"][3]["shapes"]))
    r = run("lint", pp, d + "/map.json", d + "/lint.json")
    check("lint: 干净计划 0 fail", r.returncode == 0 and not jload(d + "/lint.json")["fails"])

    r = run("apply", pp, src, d + "/o1.pptx", d + "/cl1.json")
    log, e = jload(d + "/cl1.json"), {}
    e = {x["op_id"]: x for x in log["entries"]}
    check("apply: 9/9 且退出码 0", r.returncode == 0 and log["ops_applied"] == 9
          and log["ops_total"] == 9, [(x["op_id"], x["status"]) for x in log["entries"]])
    check("母版门禁: OK 且零违规", log["master_guard_ok"] and not log["master_guard"]["violations"])
    check("replace_text: 保留层级/字重(mode=run)", e["03"].get("replace_mode") == "run", e["03"])
    check("set_image: 记录比例偏差 dev<0.01",
          float(e["05"]["after"]["preview"].split("dev")[-1]) < 0.01, e["05"]["after"])
    check("set_table: 改到指定格", e["06"].get("cells_changed") == 1, e["06"])
    check("删/移页后页码联动", len(log["pagenum_sync"]["updated"]) >= 2, log["pagenum_sync"])
    check("新增页补页脚", e["07"].get("footer_cloned") is not None, e["07"])

    p = Presentation(d + "/o1.pptx")
    check("成稿页数 4-1+1=4", len(p.slides) == 4, len(p.slides))
    check("层级未被压平", [q.level for q in p.slides[0].placeholders[1].text_frame.paragraphs] == [0, 1, 0])
    pic = [s for s in p.slides[2].shapes if hasattr(s, "image")][0]
    disp = (pic.width * (1 - pic.crop_left - pic.crop_right)) / \
        (pic.height * (1 - pic.crop_top - pic.crop_bottom))
    check("换图后显示比例==原生比例", abs(disp / (pic.image.size[0] / pic.image.size[1]) - 1) < 0.01,
          (disp, pic.image.size))
    nt = p.slides[2].notes_slide.notes_text_frame.text
    check("备注 append 未覆盖原文", "强调" in nt and "Fig.2" in nt, nt)
    check("删页不留孤儿 part", len([n for n in zipfile.ZipFile(d + "/o1.pptx").namelist()
                                if n.startswith("ppt/slides/slide")]) == 4)

    run("apply", pp, src, d + "/o2.pptx", d + "/cl2.json")
    check("幂等: 两次 apply 字节一致", open(d + "/o1.pptx", "rb").read()
          == open(d + "/o2.pptx", "rb").read())
    check("幂等: change_log 一致", jload(d + "/cl1.json")["entries"] == jload(d + "/cl2.json")["entries"])

    bad = {"meta": {}, "ops": [
        {"op_id": "01", "op": "set_image", "slide": 3, "ph_idx": 1, "image": d + "/none.png"},
        {"op_id": "02", "op": "set_table", "slide": 4, "shape": 1, "cells": [{"r": 9, "c": 9, "text": "x"}]},
        {"op_id": "03", "op": "replace_text", "slide": 2, "ph_idx": 1, "find": "无此串", "replace": "x"},
        {"op_id": "04", "op": "set_title", "slide": 2, "text": "仍生效"}]}
    jdump(bad, d + "/bad.json")
    r = run("apply", d + "/bad.json", src, d + "/bad.pptx", d + "/clbad.json")
    lb = {x["op_id"]: x for x in jload(d + "/clbad.json")["entries"]}
    check("异常: 逐 op 留痕且不中断", r.returncode == 0
          and [lb[k]["status"] for k in ("01", "02", "03")] == ["failed", "failed", "skipped"]
          and lb["04"]["status"] == "applied", {k: lb[k]["status"] for k in lb})
    r = run("lint", d + "/bad.json", d + "/map.json", d + "/lintbad.json")
    check("lint: 缺图仍硬拦截(未放宽)", r.returncode == 1
          and any("image 不存在" in x for x in jload(d + "/lintbad.json")["fails"]))

    sys.path.insert(0, HERE)
    sys.dont_write_bytecode = True      # 不在 Skill 目录里留 __pycache__
    import deck_tool
    tam = d + "/tampered.pptx"
    zin, zout = zipfile.ZipFile(d + "/o1.pptx"), zipfile.ZipFile(tam, "w", zipfile.ZIP_DEFLATED)
    for n in zin.namelist():
        zout.writestr(n, zin.read(n) + (b"<!--x-->" if n == "ppt/slideMasters/slideMaster1.xml" else b""))
    zout.close()
    check("母版变异必被检出", deck_tool._master_guard(d + "/o1.pptx", tam)["violations"]
          == ["ppt/slideMasters/slideMaster1.xml"])

    if "--render" in sys.argv:
        r = run("audit", pp, d + "/o1.pptx", d + "/audit.json", "--render")
        a = jload(d + "/audit.json")
        check("audit: PDF 页数==幻灯片数==PNG 数", r.returncode == 0
              and a["render"]["pdf_pages"] == a["slides"] == a["render"]["png_count"], a.get("render"))
        check("audit: 逐页 PNG 非空", a["render"]["png_min_bytes"] > 1000, a["render"])
        check("audit: 比例/页码无异常", not a["picture_aspect"] and not a["page_numbering_stale"])

    print("\n%d checks failed" % len(FAIL))
    if FAIL:
        print("artifacts kept:", d)
    else:
        shutil.rmtree(d, ignore_errors=True)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
