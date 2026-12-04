#!/usr/bin/env python3
"""把 manuscript.txt + candidates.json 合成一个带黄色高亮锚点的演示 .docx。

仅用于本地闭环演练（extract → 判断 → audit），纯标准库；生成的 .docx
是二进制文件，只可写入临时目录，绝不可放进提交包（题面文件类型约定）。

用法：
  python3 examples/make_demo_docx.py examples/minimal/manuscript.txt \
      examples/minimal/candidates.json /tmp/demo.docx
"""
import json
import sys
import zipfile
from xml.sax.saxutils import escape

CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '</Types>'
)
RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
    '</Relationships>'
)
DOC_HEAD = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
)
DOC_TAIL = '</w:body></w:document>'


def run_xml(text, highlighted):
    rpr = '<w:rPr><w:highlight w:val="yellow"/></w:rPr>' if highlighted else ''
    return '<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % (rpr, escape(text))


def paragraph_xml(text, anchors):
    """按锚点把段落切成普通/高亮 run；锚点必须逐字命中且互不重叠。"""
    segs, pos = [], 0
    for start, end in anchors:
        if start > pos:
            segs.append((text[pos:start], False))
        segs.append((text[start:end], True))
        pos = end
    if pos < len(text):
        segs.append((text[pos:], False))
    return '<w:p>%s</w:p>' % ''.join(run_xml(t, h) for t, h in segs)


def build_docx(manuscript_path, candidates_path, out_path):
    with open(manuscript_path, "r", encoding="utf-8") as fh:
        paragraphs = fh.read().split("\n")
    with open(candidates_path, "r", encoding="utf-8") as fh:
        candidates = json.load(fh)["candidates"]
    marks = {}
    for c in candidates:
        locator = str(c.get("locator", "")).strip().split()
        if len(locator) != 2 or locator[0] != "para":
            raise SystemExit("候选 %s locator 非法: %r" % (c.get("candidate_id"), c.get("locator")))
        n = int(locator[1])
        quote = c["anchor_quote"]
        body = paragraphs[n - 1]
        start = body.find(quote)
        if start < 0:
            raise SystemExit("候选 %s 锚点未逐字出现在 para %d" % (c.get("candidate_id"), n))
        marks.setdefault(n, []).append((start, start + len(quote)))
    body_xml = []
    for i, text in enumerate(paragraphs, start=1):
        if text == "":
            continue
        anchors = sorted(marks.get(i, []))
        for (s1, e1), (s2, e2) in zip(anchors, anchors[1:]):
            if s2 < e1:
                raise SystemExit("para %d 锚点重叠，无法合成演示 docx" % i)
        body_xml.append(paragraph_xml(text, anchors))
    document = DOC_HEAD + "".join(body_xml) + DOC_TAIL
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES)
        zf.writestr("_rels/.rels", RELS)
        zf.writestr("word/document.xml", document)
    json.dump({"pass": True, "docx": out_path,
               "paragraphs": len(body_xml), "candidates": len(candidates)},
              sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.stderr.write("usage: make_demo_docx.py MANUSCRIPT.txt CANDIDATES.json OUT.docx\n")
        sys.exit(2)
    build_docx(sys.argv[1], sys.argv[2], sys.argv[3])
