#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pdf_text.py — 纯标准库 PDF 文本层抽取器（FlateDecode + Tj/TJ，无第三方依赖）。

用法：
  python3 scripts/pdf_text.py input.pdf out.txt          # 抽取全部文字层
  python3 scripts/pdf_text.py input.pdf out.txt --report work/pdf_report.json

输出约定（供异常处置表判定，绝不猜内容）：
  - 每页前加 "<<<PAGE n>>>" 标记，供 term_tool extract 分页/跨页接续；
  - out.txt 为空 -> 文字层缺失（扫描件/图片型 PDF）信号，--report 里 empty_text_layer=true；
  - 替换符 \ufffd 比例 > 1% -> 编码异常（字体缺 ToUnicode）信号 garbled_suspect=true，
    此时禁止把乱码文本直接送翻译，须走 OCR/人工核对处置。
退出码：0 正常；3 抽取为空（文字层缺失）；4 疑似乱码；2 文件损坏/非 PDF。
"""
import re
import sys
import zlib
import json
import os


def stream_data(raw, i):
    j = raw.find(b"stream", i)
    if j < 0:
        return None, i
    k = j + len(b"stream")
    while k < len(raw) and raw[k] not in (0x0A, 0x0D):
        k += 1
    if raw[k:k + 2] == b"\r\n":
        k += 2
    elif raw[k:k + 1] in (b"\n", b"\r"):
        pass
    e = raw.find(b"endstream", k)
    if e < 0:
        return None, i
    return raw[k:e], e


def inflate(d):
    for skip in (0, 1, 2):
        try:
            return zlib.decompress(d[skip:])
        except zlib.error:
            pass
    try:
        return zlib.decompressobj().decompress(d)
    except zlib.error:
        return None


def find_contents(objs, page_val):
    """从 Page 对象字典解析 /Contents 引用的对象号列表。"""
    if not isinstance(page_val, bytes):
        return []
    head = page_val.split(b"stream", 1)[0]
    arr = re.search(rb"/Contents\s*\[([^\]]*)\]", head)
    if arr:
        return [int(x) for x in re.findall(rb"(\d+)\s+0\s+R", arr.group(1))]
    m = re.search(rb"/Contents\s+(\d+)\s+0\s+R", head)
    if m:
        return [int(m.group(1))]
    # 内联 stream 的 Page（少见）
    if b"stream" in page_val and (b"BT" in page_val):
        return [n for n in objs if page_val is objs[n] and b"stream" in page_val]
    return []


def parse_object(raw, m):
    """返回 (obj_num, 头部+字典 或 头)。在 m.end() 之后定位 <<...>> 字典。"""
    dict_start = raw.find(b"<<", m.end())
    if dict_start < 0 or dict_start - m.end() > 64:
        return (int(m.group(1)), m.group(0))
    depth, i = 0, dict_start
    while i < len(raw):
        if raw[i:i + 2] in (b"<<", b">>"):
            depth += 1 if raw[i:i + 2] == b"<<" else -1
            i += 2
            if depth == 0:
                # 若字典后紧跟 stream，也一并含入（供 FlateDecode 判定）
                j = i
                while j < len(raw) and raw[j:j + 1] in (b" ", b"\r", b"\n"):
                    j += 1
                if raw[j:j + 6] == b"stream":
                    e = raw.find(b"endstream", j)
                    if e > 0:
                        return (int(m.group(1)), raw[m.start():e])
                return (int(m.group(1)), raw[m.start():i])
        else:
            i += 1
    return (int(m.group(1)), m.group(0))


def pdf_lines(content, hex_map=None):
    """从 content 流提取 Tj/TJ 文本，尽量保留换行。"""
    out = []
    for m in re.finditer(rb"\((?P<s>(?:\\.|[^\\()])*)\)\s*Tj"
                         rb"|(?P<h><(?:[0-9A-Fa-f\s]+)>)\s*Tj"
                         rb"|(?P<arr>\[[^\]]*\])\s*TJ", content, re.S):
        if m.group("arr"):
            buf = []
            for im in re.finditer(rb"\((?:\\.|[^\\()])*\)|<(?:[0-9A-Fa-f\s]+)>|(-?[\d.]+)",
                                  m.group("arr")):
                tok = im.group(0)
                if tok.startswith(b"("):
                    buf.append(unescape(tok[1:-1]))
                elif tok.startswith(b"<"):
                    buf.append(decode_hex(tok.strip(b"<>"), hex_map))
                elif im.start() > 0 and abs(float(im.group(1))) > 120:
                    buf.append(" ")
            out.append("".join(buf))
        elif m.group("h"):
            out.append(decode_hex(m.group("h").strip(b"<>"), hex_map))
        else:
            out.append(unescape(m.group("s")))
    return "\n".join(x for x in out if x is not None)


HEX4 = re.compile(rb"(?:[0-9A-Fa-f]{4})+")


def decode_hex(h, hex_map):
    h = re.sub(rb"\s", b"", h)
    if len(h) % 4 == 0 and HEX4.match(h):
        try:
            return "".join(chr(int(h[i:i + 4], 16)) for i in range(0, len(h), 4))
        except Exception:
            pass
    if len(h) % 2 == 0:
        try:
            return bytes.fromhex(h.decode("ascii")).decode("latin-1")
        except Exception:
            return ""
    return ""


def unescape(b):
    out, i = [], 0
    while i < len(b):
        c = b[i:i + 1]
        if c == b"\\":
            n = b[i + 1:i + 2]
            mp = {b"n": 0x0A, b"r": 0x0D, b"t": 0x09, b"b": 0x08, b"f": 0x0C,
                  b"(": 0x28, b")": 0x29, b"\\": 0x5C}
            if n in mp:
                out.append(mp[n]); i += 2; continue
            m = re.match(rb"[0-7]{1,3}", b[i + 1:])
            if m:
                out.append(int(m.group(0), 8)); i += 1 + len(m.group(0)); continue
            i += 2; continue
        out.append(c[0]); i += 1
    try:
        return bytes(out).decode("utf-8")
    except UnicodeDecodeError:
        return bytes(out).decode("latin-1", errors="replace")


def main():
    if len(sys.argv) < 3:
        sys.stderr.write(__doc__)
        sys.exit(2)
    path, outp = sys.argv[1], sys.argv[2]
    report = None
    if "--report" in sys.argv:
        report = sys.argv[sys.argv.index("--report") + 1]
    raw = open(path, "rb").read()
    if not raw.startswith(b"%PDF"):
        sys.stderr.write("ERROR: 非 PDF 文件或文件损坏（无 %%PDF 头）\n")
        sys.exit(2)

    objs = {}
    for m in re.finditer(rb"(\d+)\s+0\s+obj", raw):
        num = int(m.group(1))
        if num not in objs:
            objs[num] = parse_object(raw, m)[1]

    pages = []
    for num, val in sorted(objs.items()):
        if isinstance(val, bytes) and re.search(rb"/Type\s*/Page(?![/s])", val.split(b"stream")[0]):
            pages.append(num)
    if not pages:  # 无 /Pages 树时按 content 流顺序退化处理
        pages = [n for n, v in sorted(objs.items()) if b"BT" in (v or b"")]

    hex_map = None
    lines_all, per_page, page_texts = [], [], []
    for pi, pnum in enumerate(pages):
        nums = find_contents(objs, objs.get(pnum, b"")) or []
        blob = b""
        for cn in nums:
            v = objs.get(cn, b"")
            om = re.search(rb"(?<![0-9])%d 0 obj" % cn, raw)
            d, _ = stream_data(raw, om.start()) if (om and isinstance(v, bytes)) else (None, 0)
            if d is None:
                continue
            if b"FlateDecode" in v[:400]:
                dec = inflate(d.strip(b"\r\n"))
                blob += dec if dec else b""
            else:
                blob += d.strip(b"\r\n")
        txt = pdf_lines(blob, hex_map)
        page_texts.append(txt)
        per_page.append({"page": pi + 1, "n_chars": len(txt), "n_ops": blob.count(b"Tj") + blob.count(b"TJ")})
        lines_all.append("<<<PAGE %d>>>\n%s" % (pi + 1, txt))

    out_text = "\n".join(lines_all)
    os.makedirs(os.path.dirname(os.path.abspath(outp)) or ".", exist_ok=True)
    with open(outp, "w", encoding="utf-8") as f:
        f.write(out_text)

    # total 只统计正文文字（不含 <<<PAGE n>>> 标记）
    total = sum(len(re.sub(r"\s+", "", t)) for t in page_texts)
    repl = out_text.count("\ufffd")
    garbled = repl > max(4, 0.01 * max(1, total))
    empty = total == 0
    rep = {"file": os.path.basename(path), "n_pages_object": len(pages),
           "empty_text_layer": empty, "garbled_suspect": garbled,
           "replacement_chars": repl, "chars_per_page": per_page}
    if report:
        with open(report, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
    sys.stderr.write("pdf_text: pages=%d chars=%d empty=%s garbled=%s -> %s\n"
                     % (len(pages), total, empty, garbled, outp))
    if empty:
        sys.exit(3)
    if garbled:
        sys.exit(4)
    return 0


if __name__ == "__main__":
    sys.exit(main())
