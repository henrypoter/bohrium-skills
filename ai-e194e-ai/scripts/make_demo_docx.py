#!/usr/bin/env python3
"""make_demo_docx.py — 生成合成演示案例 .docx（纯标准库；提交包内不存放 docx）。

提交包只收文本类文件（docx 属非法类型，出现即整包 0 分），因此演示与自测
所需的 Word 输入在运行时由本脚本现写现用：生成最小 OOXML（document.xml
含 w:highlight 黄色高亮 run），供 docx_extract.py 闭环验证。

DEMO 案例（合成，非正式固定案例）：
  E01 概念方案与待验证状态（计划/待冻结标记 + 数字）
  E02 已有研究数据 + 引文落点 + 预期推断（待验证）
  E03 验收条件未冻结 + 阶段顺序（锁定段示例）
  另有未编号段落（标题、说明、范围外段）用于越界检查。

用法：
  python3 scripts/make_demo_docx.py --out work/demo.docx
"""
import argparse
import zipfile
from xml.sax.saxutils import escape

# 每段 = [(run_text, highlighted), ...]
DEMO_PARAGRAPHS = [
    [("风电叶片检测系统可行性报告（节选）", False)],
    [("本报告由项目组编写，供内部评审使用。", False)],
    [("E01 ", False),
     ("本研究拟验证基于无人机巡检的风电叶片缺陷检测方案，计划覆盖 3 个风场、共 12 台风机；", False),
     ("检出率指标待冻结，目标值为 85%（参照 GB/T 29544 方法）。", True)],
    [("E02 ", False),
     ("已有研究表明，图像识别可将叶片裂纹检出率从 65% 提升至 78%（张明等，2021）；亦见 [3]。", True),
     ("本方案在此基础上引入红外通道，预期进一步提高稳定性，该推断尚待实验验证。", False)],
    [("（本节以下内容不在编辑范围。）", False)],
    [("E03 ", False),
     ("需要指出的是，验收条件尚未冻结：连续 30 天试运行且误报率低于 2% 方可进入下一阶段，", True),
     ("阶段顺序不可调整。", False)],
]

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>
"""

RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>
"""


def document_xml(paragraphs):
    parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">',
             "<w:body>"]
    for runs in paragraphs:
        parts.append("<w:p>")
        for text, hl in runs:
            rpr = '<w:rPr><w:highlight w:val="yellow"/></w:rPr>' if hl else ""
            parts.append('<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>'
                         % (rpr, escape(text)))
        parts.append("</w:p>")
    parts.append("</w:body></w:document>")
    return "".join(parts)


def write_docx(path, paragraphs):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml", document_xml(paragraphs))
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成合成演示案例 docx（纯标准库）")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    write_docx(args.out, DEMO_PARAGRAPHS)
    print("written: %s (targets E01-E03)" % args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
