#!/usr/bin/env python3
"""docx_extract.py — 从案例 Word(.docx) 中抽取编号高亮编辑目标（纯标准库）。

用途：本题输入为含编辑要求的完整原稿 Word，黄色高亮定位具体表达，
E01—E08（公开开发案例 E01—E09）编号圈定编辑范围，未编号段落不在编辑范围。
本脚本只做可定位事实的抽取，不做任何语义判断：

  - 逐段抽取正文文本与段落序号；
  - 标记每个 run 是否黄色高亮（w:highlight w:val="yellow"）；
  - 识别编号目标（段落文本中的 E 编号，如 E01 / 【E01】 / [E01]）；
  - 记录 docx 的 SHA-256（与题面第五节材料哈希对照用）。

用法：
  python3 scripts/docx_extract.py <case.docx> --out work/case_extracted.json

退出码：0 成功；2 输入缺失/不可读/无编号目标（如实记录，不编造）。
"""
import argparse
import hashlib
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
WT = "{%s}t" % W
WR = "{%s}r" % W
WP = "{%s}p" % W
WRPR = "{%s}rPr" % W
WHL = "{%s}highlight" % W
WVAL = "{%s}val" % W

# 编号目标：E 后两位数字，允许 【E01】 [E01] E01： E01. 等写法
TARGET_RE = re.compile(r"(?<![A-Za-z0-9])E(\d{2})(?!\d)")
HIGHLIGHT_COLORS = {"yellow"}  # 题面：黄色高亮定位具体表达


def run_text(r):
    return "".join(t.text or "" for t in r.iter(WT))


def para_runs(p):
    """返回 [(text, highlighted)]，按文档顺序遍历段落内所有 run（含嵌套）。"""
    out = []
    for r in p.iter(WR):
        txt = run_text(r)
        if not txt:
            continue
        rpr = r.find(WRPR)
        hl = False
        if rpr is not None:
            h = rpr.find(WHL)
            if h is not None and (h.get(WVAL) or "").lower() in HIGHLIGHT_COLORS:
                hl = True
        out.append((txt, hl))
    return out


def extract_docx(path):
    with open(path, "rb") as f:
        raw = f.read()
    sha = hashlib.sha256(raw).hexdigest()
    try:
        zf = zipfile.ZipFile(path)
        xml = zf.read("word/document.xml")
    except Exception as e:  # 材料缺失/损坏：如实报告，不编造内容
        return {"docx_sha256": sha, "error": "unreadable_docx: %s" % e,
                "paragraphs": [], "targets": {}}
    root = ET.fromstring(xml)
    paragraphs = []
    for p in root.iter(WP):
        runs = para_runs(p)
        text = "".join(t for t, _ in runs)
        if not text.strip():
            continue
        spans = [t for t, h in runs if h and t.strip()]
        paragraphs.append({
            "index": len(paragraphs),
            "text": text,
            "highlighted": bool(spans),
            "highlighted_spans": spans,
        })
    # 编号目标识别：优先本段文本中的 E 编号；高亮段无编号时回看上一段（如编号独立成行）
    targets = {}
    for para in paragraphs:
        m = TARGET_RE.search(para["text"])
        tid = None
        if m:
            tid = "E" + m.group(1)
        elif para["highlighted"] and para["index"] > 0:
            prev = paragraphs[para["index"] - 1]["text"]
            m2 = TARGET_RE.search(prev)
            if m2:
                tid = "E" + m2.group(1)
        if tid and (para["highlighted"] or m):
            if tid not in targets:  # 同编号首段为主目标
                targets[tid] = {
                    "target_id": tid,
                    "paragraph_index": para["index"],
                    "text": para["text"],
                    "highlighted_spans": para["highlighted_spans"],
                }
    unnumbered = [p["index"] for p in paragraphs
                  if not TARGET_RE.search(p["text"]) and not p["highlighted"]]
    return {
        "docx_sha256": sha,
        "n_paragraphs": len(paragraphs),
        "paragraphs": paragraphs,
        "targets": targets,
        "target_ids": sorted(targets),
        "unnumbered_paragraphs": unnumbered,
        "note": "仅报告可定位事实；黄色高亮=编辑定位，编号段=编辑范围，未编号段不在编辑范围。",
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="抽取 docx 编号高亮编辑目标（纯标准库）")
    ap.add_argument("docx", help="案例 Word 文件路径")
    ap.add_argument("--out", required=True, help="抽取结果 JSON 输出路径")
    args = ap.parse_args(argv)
    try:
        data = extract_docx(args.docx)
    except FileNotFoundError:
        print(json.dumps({"error": "file_not_found: %s" % args.docx},
                         ensure_ascii=False))
        return 2
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    if data.get("error"):
        print(json.dumps({"error": data["error"]}, ensure_ascii=False))
        return 2
    if not data["targets"]:
        print(json.dumps({"error": "no_numbered_targets_found",
                          "hint": "未识别到 E 编号目标段；请人工核对高亮/编号格式，不得自行圈段"},
                         ensure_ascii=False))
        return 2
    print(json.dumps({"ok": True, "docx_sha256": data["docx_sha256"],
                      "target_ids": data["target_ids"],
                      "n_paragraphs": data["n_paragraphs"],
                      "out": args.out}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
