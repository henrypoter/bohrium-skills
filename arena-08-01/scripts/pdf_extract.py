#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pdf_extract.py — 纯标准库科研 PDF 文字层提取与版面分析器（本题创新方向的可执行载体）。

子命令：
  extract   <pdf>  提取逐页 spans（含坐标）并按版面阅读顺序输出纯文本
  structure <pdf>  识别章节层级 / 图表题注 / 公式编号 / 参考文献 / 页眉页脚 / 特殊字符
  diagnose  <pdf>  异常识别：加密、无文字层扫描件、图片型表格、乱码字体、页码错乱
  bundle    <pdf> <outdir>  一次产出 fulltext.txt / spans.json / structure.json / diagnose.json

仅依赖 Python 标准库（re/zlib/json/argparse）。实现最小 PDF 对象解析、
FlateDecode 解压、ToUnicode CMap（bfchar/bfrange）与文字绘制算子解释
（BT/ET/Td/TD/Tm/T*/Tf/Tj/TJ/'/"），并做双栏/多栏阅读顺序重建。
定位：本脚本是无 pdftotext/PyMuPDF 环境下的保底提取器；若平台镜像已装
pdftotext 等工具可优先使用，本脚本保证工作流处处可执行、可复核。
"""
import argparse
import json
import os
import re
import sys
import zlib

# ---------------------------------------------------------------- 低层解析

OBJ_RE = re.compile(rb'(\d+)\s+(\d+)\s+obj\b')


def parse_objects(data: bytes) -> dict:
    """{obj_num: body_bytes}，regex 定位，不依赖 xref。"""
    objs = {}
    for m in OBJ_RE.finditer(data):
        end = data.find(b'endobj', m.end())
        if end < 0:
            continue
        objs[int(m.group(1))] = data[m.end():end]
    return objs


def get_stream(body: bytes):
    """返回 (dict_header, decoded_stream_bytes)；非流对象返回 (None, None)。"""
    i = body.find(b'stream')
    if i < 0:
        return None, None
    j = body.find(b'endstream', i)
    if j < 0:
        j = len(body)
    header = body[:i]
    raw = body[i + 6:j]
    if raw[:2] == b'\r\n':
        raw = raw[2:]
    elif raw[:1] in (b'\n', b'\r'):
        raw = raw[1:]
    if b'FlateDecode' in header:
        for wbits in (15, -15):
            try:
                return header, zlib.decompress(raw, wbits)
            except Exception:
                pass
        return header, raw
    return header, raw


def _hex_to_str(h: str) -> str:
    if len(h) % 4 == 0:
        return ''.join(chr(int(h[i:i + 4], 16)) for i in range(0, len(h), 4))
    return chr(int(h, 16))


def collect_cmap(objs: dict) -> dict:
    """合并全文所有 ToUnicode CMap（bfchar/bfrange）。多字体分别映射是已知限制。"""
    cmap = {}
    for body in objs.values():
        _, raw = get_stream(body)
        if not raw or b'beginbf' not in raw:
            continue
        s = raw.decode('latin-1', 'replace')
        for blk in re.findall(r'beginbfchar(.*?)endbfchar', s, re.S):
            for a, b in re.findall(r'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>', blk):
                cmap[int(a, 16)] = _hex_to_str(b)
        for blk in re.findall(r'beginbfrange(.*?)endbfrange', s, re.S):
            for a, b, c in re.findall(
                    r'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>', blk):
                lo, hi, base = int(a, 16), int(b, 16), int(c, 16)
                for k in range(lo, min(hi, lo + 65535) + 1):
                    cmap[k] = chr(base + (k - lo))
    return cmap


_ESC = {110: b'\n', 114: b'\r', 116: b'\t', 98: b'\b', 102: b'\f',
        40: b'(', 41: b')', 92: b'\\'}


def unescape(s: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(s):
        c = s[i]
        if c == 0x5C and i + 1 < len(s):
            n = s[i + 1]
            if 48 <= n <= 55:  # 八进制 \ddd
                j = i + 1
                digits = b''
                while j < len(s) and j < i + 4 and 48 <= s[j] <= 55:
                    digits += bytes([s[j]])
                    j += 1
                out.append(int(digits, 8) & 0xFF)
                i = j
                continue
            if n in _ESC:
                out += _ESC[n]
                i += 2
                continue
            if n in (0x0D, 0x0A):  # 行续接
                i += 2
                if n == 0x0D and i < len(s) and s[i] == 0x0A:
                    i += 1
                continue
            out.append(n)
            i += 2
            continue
        out.append(c)
        i += 1
    return bytes(out)


def decode_text(raw: bytes, cmap: dict) -> str:
    if not raw:
        return ''
    if cmap:
        wide = any(k > 255 for k in cmap)
        out = []
        if wide:
            for i in range(0, len(raw) - 1, 2):
                code = (raw[i] << 8) | raw[i + 1]
                out.append(cmap.get(code, '�'))
        else:
            out = [cmap.get(b, chr(b)) for b in raw]
        return ''.join(out)
    return raw.decode('latin-1', 'replace')


def tokenize(buf: bytes):
    """产出 (kind, value)：kind ∈ str/num/name/[/]/op。"""
    i, n = 0, len(buf)
    while i < n:
        c = buf[i:i + 1]
        if c in b' \t\r\n\x00\x0c':
            i += 1
            continue
        if c == b'%':
            while i < n and buf[i:i + 1] not in b'\r\n':
                i += 1
            continue
        if c == b'(':
            depth, j = 1, i + 1
            while j < n and depth:
                if buf[j:j + 1] == b'\\':
                    j += 2
                    continue
                if buf[j:j + 1] == b'(':
                    depth += 1
                elif buf[j:j + 1] == b')':
                    depth -= 1
                j += 1
            yield ('str', buf[i + 1:j - 1])
            i = j
            continue
        if c == b'[':
            yield ('[', None)
            i += 1
            continue
        if c == b']':
            yield (']', None)
            i += 1
            continue
        if c == b'/':
            j = i + 1
            while j < n and buf[j:j + 1] not in b' \t\r\n[]()/<>%':
                j += 1
            yield ('name', buf[i + 1:j].decode('latin-1'))
            i = j
            continue
        if c == b'<':
            if buf[i + 1:i + 2] == b'<':
                yield ('op', '<<')
                i += 2
                continue
            j = buf.find(b'>', i)
            if j < 0:
                break
            hexs = re.sub(rb'\s+', b'', buf[i + 1:j])
            if len(hexs) % 2:
                hexs += b'0'
            try:
                yield ('str', bytes.fromhex(hexs.decode('ascii')))
            except ValueError:
                pass
            i = j + 1
            continue
        if c == b'>':
            yield ('op', '>>')
            i += 2
            continue
        j = i
        while j < n and buf[j:j + 1] not in b' \t\r\n[]()/<>%':
            j += 1
        word = buf[i:j]
        try:
            yield ('num', float(word))
        except ValueError:
            yield ('op', word.decode('latin-1', 'replace'))
        i = j


_ARR = object()


def interpret(buf: bytes, cmap: dict) -> list:
    """解释文字绘制算子，返回 spans: [{x,y,size,text}]（PDF 坐标，y 向上）。"""
    spans = []
    operands = []
    x = y = 0.0
    lead = 0.0
    fsize = 11.0

    def show(s):
        nonlocal x
        txt = decode_text(unescape(s), cmap)
        if txt:
            spans.append({'x': round(x, 1), 'y': round(y, 1),
                          'size': round(fsize, 1), 'text': txt})
            x += len(txt) * fsize * 0.5  # 近似字宽，仅供排序/分栏

    for t, v in tokenize(buf):
        if t == '[':
            operands.append(_ARR)
        elif t == ']':
            arr = []
            while operands and operands[-1] is not _ARR:
                arr.append(operands.pop())
            if operands:
                operands.pop()
            arr.reverse()
            operands.append(arr)
        elif t in ('str', 'num', 'name'):
            operands.append(v)
        else:  # operator
            op = v
            try:
                if op == 'BT':
                    x = y = 0.0
                elif op in ('Td', 'TD'):
                    tx, ty = float(operands[-2]), float(operands[-1])
                    x += tx
                    y += ty
                    if op == 'TD':
                        lead = -ty
                elif op == 'Tm':
                    vals = [float(o) for o in operands[-6:]]
                    x, y = vals[4], vals[5]
                elif op == 'T*':
                    y -= lead if lead else fsize * 1.2
                elif op == 'Tf':
                    fsize = float(operands[-1])
                elif op == 'Tj':
                    show(operands[-1])
                elif op == "'":
                    y -= lead if lead else fsize * 1.2
                    show(operands[-1])
                elif op == '"':
                    y -= lead if lead else fsize * 1.2
                    show(operands[-1])
                elif op == 'TJ':
                    for item in operands[-1]:
                        if isinstance(item, bytes):
                            show(item)
            except (IndexError, TypeError, ValueError):
                pass
            operands = []
    return spans


# ---------------------------------------------------------------- 页面组织

def page_order(objs: dict) -> list:
    """按 /Pages /Kids 顺序返回页面对象号；失败则按对象号排序。"""
    for num, body in objs.items():
        if re.search(rb'/Type\s*/Catalog', body):
            m = re.search(rb'/Pages\s+(\d+)\s+\d+\s+R', body)
            if m:
                root = objs.get(int(m.group(1)), b'')
                kids = re.search(rb'/Kids\s*\[(.*?)\]', root, re.S)
                if kids:
                    return [int(x) for x in
                            re.findall(rb'(\d+)\s+\d+\s+R', kids.group(1))]
    return sorted(n for n, b in objs.items()
                  if re.search(rb'/Type\s*/Page(?![a-zA-Z])', b))


def _contents_refs(body: bytes) -> list:
    m = re.search(rb'/Contents\s*(\[(.*?)\]|(\d+)\s+\d+\s+R)', body, re.S)
    if not m:
        return []
    if m.group(2) is not None:
        return [int(x) for x in re.findall(rb'(\d+)\s+\d+\s+R', m.group(2))]
    return [int(m.group(3))]


def _mediabox(body: bytes, data: bytes):
    m = re.search(rb'/MediaBox\s*\[([0-9.\s\-]+)\]', body)
    if not m:
        m = re.search(rb'/MediaBox\s*\[([0-9.\s\-]+)\]', data)
    if m:
        vals = [float(v) for v in m.group(1).split()]
        if len(vals) == 4:
            return vals[2] - vals[0], vals[3] - vals[1]
    return 612.0, 792.0


def extract_pages(data: bytes):
    """返回 (page_dicts, cmap, encrypted)。page_dict: {page,width,height,spans}。"""
    objs = parse_objects(data)
    cmap = collect_cmap(objs)
    encrypted = b'/Encrypt' in data
    pages = []
    for idx, num in enumerate(page_order(objs)):
        body = objs.get(num, b'')
        if not re.search(rb'/Type\s*/Page(?![a-zA-Z])', body):
            continue
        w, h = _mediabox(body, data)
        spans = []
        for cnum in _contents_refs(body):
            _, raw = get_stream(objs.get(cnum, b''))
            if raw:
                spans.extend(interpret(raw, cmap))
        pages.append({'page': idx + 1, 'width': w, 'height': h, 'spans': spans})
    return pages, cmap, encrypted


# ---------------------------------------------------------------- 版面重建

def lines_from_spans(spans: list, width: float):
    """分栏 + 按阅读顺序聚行。返回 (lines, two_column)。"""
    if not spans:
        return [], False
    mid = (width or 612.0) / 2.0
    left = [s for s in spans if s['x'] < mid]
    right = [s for s in spans if s['x'] >= mid]

    def right_edge(s):
        return s['x'] + len(s['text']) * s['size'] * 0.5

    two_col = False
    if len(left) >= 2 and len(right) >= 2:
        band = max(right_edge(s) for s in left) < min(s['x'] for s in right) - 5
        if band:
            two_col = True
    columns = [left, right] if two_col else [spans]
    lines = []
    for ci, col in enumerate(columns):
        col = sorted(col, key=lambda s: (-s['y'], s['x']))
        cur, cy = [], None
        for s in col:
            tol = max(2.0, s['size'] * 0.4)
            if cy is None or abs(s['y'] - cy) <= tol:
                cur.append(s)
                cy = s['y'] if cy is None else cy
            else:
                lines.append(_make_line(cur, ci))
                cur, cy = [s], s['y']
        if cur:
            lines.append(_make_line(cur, ci))
    for order, ln in enumerate(lines):
        ln['order'] = order
    return lines, two_col


def _make_line(spans: list, column: int) -> dict:
    spans = sorted(spans, key=lambda s: s['x'])
    parts, prev_end, size = [], None, 11.0
    for s in spans:
        size = s['size']
        if prev_end is not None and s['x'] - prev_end > s['size'] * 0.3:
            parts.append(' ')
        parts.append(s['text'])
        prev_end = s['x'] + len(s['text']) * s['size'] * 0.5
    return {'column': column, 'y': round(max(s['y'] for s in spans), 1),
            'size': size, 'text': ''.join(parts).strip(), 'kind': 'body'}


def mark_headers_footers(pages: list) -> list:
    """同一规范化行文本出现在 ≥2 页且贴近页顶/页脚 → 页眉页脚，不混入正文。"""
    seen = {}
    for pg in pages:
        for ln in pg['lines']:
            key = re.sub(r'\s+', ' ', ln['text']).strip()
            if not key:
                continue
            near_edge = ln['y'] > pg['height'] - 60 or ln['y'] < 50
            seen.setdefault(key, set()).add(pg['page'] if near_edge else -pg['page'])
    hf = {k for k, pgs in seen.items()
          if len({p for p in pgs if p > 0}) >= 2}
    found = []
    for pg in pages:
        for ln in pg['lines']:
            key = re.sub(r'\s+', ' ', ln['text']).strip()
            if key in hf and (ln['y'] > pg['height'] - 60 or ln['y'] < 50):
                ln['kind'] = 'header_footer'
                found.append({'text': key, 'page': pg['page']})
    return found


# ---------------------------------------------------------------- 结构识别

SEC_NUM = re.compile(r'^(\d+(?:\.\d+)*)\.?\s+([A-Z][\w ,:\-()&/]{1,80})$')
SEC_KW = re.compile(
    r'^(abstract|introduction|background|related work|methods?|methodology|'
    r'experiments?|results?|discussion|conclusions?|acknowledg(e)?ments?|'
    r'references|appendix)\b', re.I)
FIG_RE = re.compile(r'^(Figure|Fig\.?)\s*(\d+)\s*[.:)]?\s*(.*)$', re.I)
TAB_RE = re.compile(r'^Table\s*(\d+)\s*[.:]?\s*(.*)$', re.I)
EQ_RE = re.compile(r'^(.*?)\((\d+(?:\.\d+)?)\)\s*$')
REF_RE = re.compile(r'^(\[\d{1,3}\]|\d{1,3}[.)])\s+(\S.*)$')
MATH_HINT = set('=±×÷∑∫√∂∇≈≤≥<>µπλσΔΩαβγδεθφψω')


def is_special(ch: str) -> bool:
    o = ord(ch)
    return (0x00B0 <= o <= 0x00BF) or (0x0370 <= o <= 0x03FF) or \
           (0x2070 <= o <= 0x209C) or (0x2190 <= o <= 0x22FF) or o in (0xD7, 0xF7)


def build_structure(pages: list) -> dict:
    sections, figures, tables, equations, references = [], [], [], [], []
    special = {}
    in_refs = False
    for pg in pages:
        chars = []
        for ln in pg['lines']:
            if ln['kind'] != 'body':
                continue
            t = ln['text']
            chars += [c for c in t if is_special(c)]
            m = SEC_NUM.match(t)
            if m:
                sections.append({'number': m.group(1), 'title': m.group(2).strip(),
                                 'level': m.group(1).count('.') + 1, 'page': pg['page']})
                in_refs = m.group(2).strip().lower().startswith('reference')
                continue
            if SEC_KW.match(t) and len(t) < 60:
                kw = SEC_KW.match(t).group(0)
                sections.append({'number': '', 'title': t, 'level': 1, 'page': pg['page']})
                in_refs = kw.lower().startswith('reference')
                continue
            m = FIG_RE.match(t)
            if m:
                figures.append({'label': 'Figure %s' % m.group(2),
                                'caption': m.group(3).strip(), 'page': pg['page']})
                continue
            m = TAB_RE.match(t)
            if m:
                tables.append({'label': 'Table %s' % m.group(1),
                               'caption': m.group(2).strip(), 'page': pg['page']})
                continue
            m = EQ_RE.match(t)
            if m and (set(m.group(1)) & MATH_HINT):
                equations.append({'number': '(%s)' % m.group(2),
                                  'text': m.group(1).strip(), 'page': pg['page']})
                continue
            if in_refs:
                m = REF_RE.match(t)
                if m:
                    references.append({'key': m.group(1), 'text': m.group(2).strip(),
                                       'page': pg['page']})
        if chars:
            special[str(pg['page'])] = {
                'count': len(chars),
                'samples': sorted(set(chars))[:20]}
    return {'page_count': len(pages), 'sections': sections, 'figures': figures,
            'tables': tables, 'equations': equations, 'references': references,
            'special_chars': special}


# ---------------------------------------------------------------- 异常诊断

def diagnose(data: bytes, pages: list, encrypted: bool) -> list:
    """返回 [{issue, signal, action, pages?}]，覆盖题面点名失败情形。"""
    findings = []
    has_image = b'/Image' in data or b'/XObject' in data
    if encrypted:
        findings.append({
            'issue': 'encrypted_pdf',
            'signal': 'trailer 中存在 /Encrypt 条目',
            'action': 'status 置 refused/unable 并写明原因；不得猜测内容；'
                      '请求解密版或密码，标注可人工接管位置'})
    textless = [pg['page'] for pg in pages if not pg['spans']]
    if textless and (has_image or not pages):
        findings.append({
            'issue': 'no_text_layer',
            'signal': '页面无文字绘制算子但存在图像对象（扫描件）',
            'action': 'status 置 partial；相关结构键留空并在 limits/unreported 声明；'
                      '逐页列出不可读页码；不外接 OCR 时绝不编造文字',
            'pages': textless})
    all_text = ''.join(s['text'] for pg in pages for s in pg['spans'])
    if all_text:
        bad = sum(1 for c in all_text
                  if c == '�' or (ord(c) < 32 and c not in '\t\n\r'))
        if bad / max(len(all_text), 1) > 0.01:
            findings.append({
                'issue': 'garbled_font',
                'signal': '提取文本中 U+FFFD/控制字符占比 %.1f%% > 1%%'
                          % (100.0 * bad / len(all_text)),
                'action': '乱码区间以 [unreadable] 标注并列入 uncertainty/limits；'
                          '逐页列出受影响页；不硬猜字形'})
    captions = {ln['text'] for pg in pages for ln in pg.get('lines', [])
                if TAB_RE.match(ln['text'])}
    if textless and has_image and not captions:
        findings.append({
            'issue': 'image_table_possible',
            'signal': '页面为纯图像，表格区域无法取得文字层',
            'action': 'tables 留空并声明 needs_ocr；不臆造单元格数值',
            'pages': textless})
    folios = []
    for pg in pages:
        for ln in pg.get('lines', []):
            if re.fullmatch(r'\d{1,4}', ln['text']) and ln['y'] < 60:
                folios.append(int(ln['text']))
    if len(folios) >= 2 and any(b <= a for a, b in zip(folios, folios[1:])):
        findings.append({
            'issue': 'page_number_disorder',
            'signal': '页脚数字序列 %s 非单调递增' % folios,
            'action': '证据统一使用物理页序并同时记录印刷页码；冲突写入 conflicts'})
    if b'/PageLabels' in data:
        findings.append({
            'issue': 'page_labels_present',
            'signal': '文档含 /PageLabels（印刷页码与物理页序可能不一致）',
            'action': '证据页码以物理页序为准，并注明印刷页码映射'})
    return findings


# ---------------------------------------------------------------- 命令入口

def _load(pdf_path: str):
    with open(pdf_path, 'rb') as f:
        data = f.read()
    pages, cmap, encrypted = extract_pages(data)
    for pg in pages:
        pg['lines'], pg['two_column'] = lines_from_spans(pg['spans'], pg['width'])
    return data, pages, encrypted


def cmd_extract(args):
    _, pages, _ = _load(args.pdf)
    mark_headers_footers(pages)
    text_parts = []
    out_pages = []
    for pg in pages:
        body = [ln['text'] for ln in pg['lines'] if ln['kind'] == 'body']
        text_parts.append('\n'.join(body))
        out_pages.append({'page': pg['page'], 'width': pg['width'],
                          'height': pg['height'], 'two_column': pg['two_column'],
                          'spans': pg['spans'], 'lines': pg['lines']})
    fulltext = '\n\n'.join(text_parts)
    if args.text:
        with open(args.text, 'w', encoding='utf-8') as f:
            f.write(fulltext)
    if args.spans:
        with open(args.spans, 'w', encoding='utf-8') as f:
            json.dump({'pages': out_pages}, f, ensure_ascii=False, indent=1)
    if not args.text and not args.spans:
        sys.stdout.write(fulltext + '\n')


def cmd_structure(args):
    _, pages, _ = _load(args.pdf)
    hf = mark_headers_footers(pages)
    st = build_structure(pages)
    st['headers_footers'] = hf
    txt = json.dumps(st, ensure_ascii=False, indent=1)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            f.write(txt)
    else:
        sys.stdout.write(txt + '\n')


def cmd_diagnose(args):
    data, pages, encrypted = _load(args.pdf)
    for pg in pages:
        pass
    findings = diagnose(data, pages, encrypted)
    out = {'encrypted': encrypted, 'page_count': len(pages),
           'has_text_layer': any(pg['spans'] for pg in pages),
           'findings': findings}
    txt = json.dumps(out, ensure_ascii=False, indent=1)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            f.write(txt)
    else:
        sys.stdout.write(txt + '\n')
    sys.exit(2 if any(f['issue'] in ('encrypted_pdf', 'no_text_layer')
                      for f in findings) else 0)


def cmd_bundle(args):
    os.makedirs(args.outdir, exist_ok=True)
    data, pages, encrypted = _load(args.pdf)
    hf = mark_headers_footers(pages)
    st = build_structure(pages)
    st['headers_footers'] = hf
    text_parts, out_pages = [], []
    for pg in pages:
        text_parts.append('\n'.join(ln['text'] for ln in pg['lines']
                                    if ln['kind'] == 'body'))
        out_pages.append({'page': pg['page'], 'width': pg['width'],
                          'height': pg['height'], 'two_column': pg['two_column'],
                          'spans': pg['spans'], 'lines': pg['lines']})
    fulltext = '\n\n'.join(text_parts)
    diag = {'encrypted': encrypted, 'page_count': len(pages),
            'has_text_layer': any(pg['spans'] for pg in pages),
            'findings': diagnose(data, pages, encrypted)}
    with open(os.path.join(args.outdir, 'fulltext.txt'), 'w', encoding='utf-8') as f:
        f.write(fulltext)
    with open(os.path.join(args.outdir, 'spans.json'), 'w', encoding='utf-8') as f:
        json.dump({'pages': out_pages}, f, ensure_ascii=False, indent=1)
    with open(os.path.join(args.outdir, 'structure.json'), 'w', encoding='utf-8') as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    with open(os.path.join(args.outdir, 'diagnose.json'), 'w', encoding='utf-8') as f:
        json.dump(diag, f, ensure_ascii=False, indent=1)
    print(json.dumps({'bundle_dir': args.outdir, 'page_count': len(pages),
                      'two_column_pages': [p['page'] for p in out_pages if p['two_column']],
                      'sections': len(st['sections']), 'tables': len(st['tables']),
                      'equations': len(st['equations']),
                      'findings': [f_['issue'] for f_ in diag['findings']]},
                     ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description='纯标准库科研 PDF 文字层提取与版面分析')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('extract')
    p.add_argument('pdf')
    p.add_argument('--text')
    p.add_argument('--spans')
    p.set_defaults(fn=cmd_extract)
    p = sub.add_parser('structure')
    p.add_argument('pdf')
    p.add_argument('--out')
    p.set_defaults(fn=cmd_structure)
    p = sub.add_parser('diagnose')
    p.add_argument('pdf')
    p.add_argument('--out')
    p.set_defaults(fn=cmd_diagnose)
    p = sub.add_parser('bundle')
    p.add_argument('pdf')
    p.add_argument('outdir')
    p.set_defaults(fn=cmd_bundle)
    args = ap.parse_args()
    args.fn(args)


if __name__ == '__main__':
    main()
