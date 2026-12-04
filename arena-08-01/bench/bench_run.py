#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
bench_run.py — 阅读01 Skill 的自检 bench：正向零误杀 + 变异必命中 + 工具闭环。

  python3 bench/bench_run.py

- POSITIVE x3：构造完好的 result.json，check_result.py 必须全部通过（零误杀）。
- MUTANT  x10：对正例各做一处破坏（缺 case_id / 假引文 / 越界页码 / 编造数字 /
  partial 无 limits / 缺结构键 / 空表未声明 / 答案无证据 / 缺增益命令 / 空
  locator），check_result.py 必须命中对应规则（变异必命中）。
- TOOLS   x7：pdf_extract 在程序生成的最小 PDF 上的提取、双栏阅读顺序、
  加密识别、扫描件识别、章节/公式/特殊字符识别、页眉页脚剔除、
  gain_report 增益计算。

全部 fixture 在 bench/tmp 内现场生成，不携带任何预写答案。
退出码 0 = 全绿；1 = 存在失败。
"""
import copy
import json
import os
import shutil
import subprocess
import sys
import zlib

BENCH = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BENCH)
SCRIPTS = os.path.join(ROOT, 'scripts')
TMP = os.path.join(BENCH, 'tmp')
PY = sys.executable

# ---------------------------------------------------------------- 最小 PDF 生成

TITLE = 'Novel Superconductor Study'
AUTHORS = 'Alice A, Bob B (Dept. of Physics)'
ABSTRACT = 'Abstract: We report a novel superconductor with gap 3.2 meV measured at 2 K.'
SEC1 = '1 Introduction'
BODY1 = 'Superconductivity remains a central topic.'
SEC2 = '2 Methods'
BODY2 = 'The critical field slope is 0.1 T/K.'
EQUATION = 'G = µ0 ± 0.1 (1)'
FIGCAP = 'Figure 1: Resistance vs temperature.'
TABCAP = 'Table 1: Sample parameters.'
HEADER = 'Journal of Tests 12 (2024)'
REF1 = '[1] Smith, J. et al. (2020). Prior work.'
LEFT_A = 'LEFT-A first column starts here.'
LEFT_B = 'LEFT-B continues the flow.'
RIGHT_A = 'RIGHT-A second column text.'
RIGHT_B = 'RIGHT-B more right text.'
REFERENCES = 'References'


def pdf_string(s: str) -> bytes:
    raw = s.encode('latin-1')
    raw = raw.replace(b'\\', b'\\\\').replace(b'(', b'\\(').replace(b')', b'\\)')
    return b'(' + raw + b')'


def make_pdf(pages, encrypt=False) -> bytes:
    """pages: [{'width','height','spans':[(x,y,size,text)],'image':bool}]"""
    objs = [(1, b'<< /Type /Catalog /Pages 2 0 R >>')]
    kids = b' '.join(b'%d 0 R' % (3 + 2 * i) for i in range(len(pages)))
    objs.append((2, b'<< /Type /Pages /Kids [ %s ] /Count %d >>' % (kids, len(pages))))
    objs.append((4, b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'))
    for i, pg in enumerate(pages):
        pnum, cnum = 3 + 2 * i, 10 + i
        res = b'<< /Font << /F1 4 0 R >>'
        content = bytearray()
        if pg.get('image'):
            res += b' /XObject << /Im1 90 0 R >>'
            content += b'q 200 0 0 200 100 300 cm /Im1 Do Q\n'
        res += b' >>'
        for (x, y, size, text) in pg.get('spans', []):
            content += b'BT /F1 %g Tf 1 0 0 1 %g %g Tm %s Tj ET\n' % (
                size, x, y, pdf_string(text))
        comp = zlib.compress(bytes(content))
        objs.append((pnum, b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %g %g] '
                           b'/Resources %s /Contents %d 0 R >>'
                     % (pg.get('width', 612), pg.get('height', 792), res, cnum)))
        objs.append((cnum, b'<< /Length %d /Filter /FlateDecode >>\nstream\n'
                     % len(comp) + comp + b'\nendstream'))
    if any(pg.get('image') for pg in pages):
        img = bytes(range(256))
        objs.append((90, b'<< /Type /XObject /Subtype /Image /Width 16 /Height 16 '
                         b'/ColorSpace /DeviceGray /BitsPerComponent 8 /Length %d '
                         b'>>\nstream\n' % len(img) + img + b'\nendstream'))
    objs.sort(key=lambda t: t[0])
    out = bytearray(b'%PDF-1.4\n')
    offsets = {}
    for num, body in objs:
        offsets[num] = len(out)
        out += b'%d 0 obj\n' % num + body + b'\nendobj\n'
    xref_pos = len(out)
    maxnum = max(offsets)
    out += b'xref\n0 %d\n' % (maxnum + 1)
    out += b'0000000000 65535 f \n'
    for num in range(1, maxnum + 1):
        out += b'%010d 00000 n \n' % offsets.get(num, 0)
    enc = b' /Encrypt 99 0 R' if encrypt else b''
    out += b'trailer\n<< /Size %d /Root 1 0 R%s >>\nstartxref\n%d\n%%%%EOF\n' % (
        maxnum + 1, enc, xref_pos)
    return bytes(out)


def write(path, data):
    mode = 'wb' if isinstance(data, bytes) else 'w'
    with open(path, mode, encoding=None if isinstance(data, bytes) else 'utf-8') as f:
        f.write(data)


# ---------------------------------------------------------------- result 构造

CASE_ID = 'bench-case-001'


def ev(page, locator, quote):
    return {'page': page, 'locator': locator, 'quote': quote}


def gain_block():
    return {
        'baseline_command': 'platform DeepSeek Harness, no skill loaded (same case input)',
        'compute_command': ('python3 scripts/gain_report.py --baseline '
                            'baseline_result.json --skill result.json '
                            '--source work/fulltext.txt --out gain.json'),
        'same_input': True, 'same_permission': True,
        'baseline': {'composite': 0.0},
        'skill': {'composite': 0.0},
        'gain': {'composite': 0.0},
        'note': 'bench 占位：正式运行时由 gain_report.py 用真实对照重算',
    }


def base_document():
    return {
        'page_count': 2,
        'title': {'text': TITLE, 'evidence': ev(1, 'page1-title-block', TITLE)},
        'authors': [{'name': 'Alice A', 'affiliation': 'Dept. of Physics',
                     'evidence': ev(1, 'page1-author-line', AUTHORS)}],
        'abstract': {'text': ABSTRACT.replace('Abstract: ', ''),
                     'evidence': ev(1, 'page1-abstract', ABSTRACT)},
        'sections': [{'number': '1', 'title': 'Introduction', 'level': 1, 'page': 1},
                     {'number': '2', 'title': 'Methods', 'level': 1, 'page': 1},
                     {'number': '', 'title': 'References', 'level': 1, 'page': 2}],
        'figures': [{'label': 'Figure 1', 'caption': 'Resistance vs temperature.',
                     'page': 1, 'evidence': ev(1, 'page1-fig1-caption', FIGCAP)}],
        'tables': [{'label': 'Table 1', 'caption': 'Sample parameters.', 'page': 1,
                    'markdown': '| sample | gap |\n|---|---|',
                    'evidence': ev(1, 'page1-table1-caption', TABCAP)}],
        'equations': [{'number': '(1)', 'text': 'G = µ0 ± 0.1', 'page': 1,
                       'evidence': ev(1, 'page1-eq1', EQUATION)}],
        'references': [{'key': '[1]', 'text': 'Smith, J. et al. (2020). Prior work.',
                        'page': 2, 'evidence': ev(2, 'page2-ref1', REF1)}],
    }


def make_p1():
    return {
        'case_id': CASE_ID, 'skill': 'reading-pdf-evidence-parse',
        'status': 'success', 'limits': [],
        'document': base_document(),
        'answers': [{
            'question': 'What gap and critical field slope are reported?',
            'answer': 'The gap is 3.2 meV (measured at 2 K) and the critical '
                      'field slope is 0.1 T/K.',
            'numbers_used': ['3.2', '2', '0.1'],
            'evidence': [ev(1, 'page1-abstract', 'gap 3.2 meV measured at 2 K'),
                         ev(1, 'page1-methods', 'critical field slope is 0.1 T/K')],
            'uncertainty': ''}],
        'unreported': [], 'conflicts': [],
        'gain': gain_block(),
        'provenance': {'extractor': 'scripts/pdf_extract.py bundle',
                       'source_text': 'work/fulltext.txt', 'skill_version': '1.0.0'},
    }


def make_p2():
    r = make_p1()
    r['status'] = 'partial'
    r['document']['figures'] = []
    r['document']['tables'] = []
    r['limits'] = ['tables: 表格为图片型区域，未取得文字层，未结构化',
                   'figures: 仅题注可读，图内曲线数据未提取']
    r['unreported'] = ['figures 图像内容未报告', 'tables 单元格未报告']
    return r


def make_p3():
    r = make_p1()
    r['answers'] = [
        {'question': 'What is twice the reported gap?',
         'answer': 'Twice the gap 3.2 meV is 6.4 meV.',
         'numbers_used': ['3.2'], 'derived': {'6.4': '3.2 * 2'},
         'evidence': [ev(1, 'page1-abstract', 'gap 3.2 meV')],
         'uncertainty': ''},
        {'question': 'What is the Curie temperature of the sample?',
         'answer': '材料中未报告该样品的居里温度。',
         'unanswerable': True,
         'uncertainty': '全文未出现 Curie temperature 相关字段，无法判断，不臆造。'}]
    return r


MUTANTS = [
    ('M1_missing_case_id', lambda r: r.pop('case_id'), 'R1'),
    ('M2_fake_quote', lambda r: r['document']['title'].update(
        {'evidence': ev(1, 'page1-title-block', 'Not In Source At All')}), 'R4'),
    ('M3_page_out_of_range', lambda r: r['document']['abstract'].update(
        {'evidence': ev(999, 'page1-abstract', ABSTRACT)}), 'R4'),
    ('M4_fabricated_number', lambda r: r['answers'][0].update(
        {'answer': r['answers'][0]['answer'] + ' Tc is 99.9 K.'}), 'R6'),
    ('M5_partial_no_limits', lambda r: r.update({'status': 'partial', 'limits': []}),
     'R2'),
    ('M6_missing_references', lambda r: r['document'].pop('references'), 'R3'),
    ('M7_empty_table_undeclared', lambda r: r['document'].update({'tables': []}),
     'R3'),
    ('M8_answer_no_evidence', lambda r: r['answers'][0].pop('evidence'), 'R8'),
    ('M9_missing_gain_command', lambda r: r['gain'].pop('compute_command'), 'R7'),
    ('M10_empty_locator', lambda r: r['document']['title'].update(
        {'evidence': ev(1, '', TITLE)}), 'R5'),
]


# ---------------------------------------------------------------- 运行工具

def run(script, *argv):
    p = subprocess.run([PY, os.path.join(SCRIPTS, script)] + list(argv),
                       capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


class Bench:
    def __init__(self):
        self.ok = 0
        self.total = 0
        self.failures = []

    def expect(self, name, cond, detail=''):
        self.total += 1
        if cond:
            self.ok += 1
            print('PASS %s' % name)
        else:
            self.failures.append(name)
            print('FAIL %s  %s' % (name, detail))


def main():
    if os.path.isdir(TMP):
        shutil.rmtree(TMP)
    os.makedirs(TMP)
    b = Bench()

    # ---- 造 PDF fixture
    paper = os.path.join(TMP, 'paper.pdf')
    write(paper, make_pdf([
        {'spans': [(72, 760, 9, HEADER), (72, 720, 18, TITLE),
                   (72, 690, 10, AUTHORS), (72, 660, 11, ABSTRACT),
                   (72, 630, 13, SEC1), (72, 612, 11, BODY1),
                   (72, 594, 13, SEC2), (72, 576, 11, BODY2),
                   (150, 540, 11, EQUATION), (72, 510, 10, FIGCAP),
                   (72, 492, 10, TABCAP), (300, 30, 9, '1')]},
        {'spans': [(72, 760, 9, HEADER),
                   (60, 700, 11, LEFT_A), (60, 680, 11, LEFT_B),
                   (60, 660, 13, REFERENCES), (60, 640, 11, REF1),
                   (330, 700, 11, RIGHT_A), (330, 680, 11, RIGHT_B),
                   (300, 30, 9, '2')]},
    ]))
    scanned = os.path.join(TMP, 'scanned.pdf')
    write(scanned, make_pdf([{'image': True, 'spans': []}]))
    encrypted = os.path.join(TMP, 'encrypted.pdf')
    write(encrypted, make_pdf([{'spans': [(72, 700, 11, 'secret')]}], encrypt=True))

    # ---- TOOLS：提取闭环
    work = os.path.join(TMP, 'work')
    rc, out, err = run('pdf_extract.py', 'bundle', paper, work)
    b.expect('T1_bundle_extract', rc == 0 and os.path.isfile(
        os.path.join(work, 'fulltext.txt')), 'rc=%s %s' % (rc, err.strip()))
    fulltext = open(os.path.join(work, 'fulltext.txt'), encoding='utf-8').read()
    structure = json.load(open(os.path.join(work, 'structure.json'), encoding='utf-8'))
    spans = json.load(open(os.path.join(work, 'spans.json'), encoding='utf-8'))

    def idx(s):
        return fulltext.find(s)

    b.expect('T2_two_column_order',
             -1 < idx(LEFT_A) < idx(LEFT_B) < idx(RIGHT_A) < idx(RIGHT_B)
             and spans['pages'][1]['two_column'] is True,
             'order idx: %d %d %d %d' % (idx(LEFT_A), idx(LEFT_B),
                                         idx(RIGHT_A), idx(RIGHT_B)))
    rc, out, _ = run('pdf_extract.py', 'diagnose', encrypted)
    b.expect('T3_diagnose_encrypted', rc == 2 and 'encrypted_pdf' in out, 'rc=%s' % rc)
    rc, out, _ = run('pdf_extract.py', 'diagnose', scanned)
    b.expect('T4_diagnose_scanned', rc == 2 and 'no_text_layer' in out, 'rc=%s' % rc)
    secs = [(s.get('number'), s['title']) for s in structure['sections']]
    eqs = [e['number'] for e in structure['equations']]
    b.expect('T5_structure_sections_equations',
             ('1', 'Introduction') in secs and ('2', 'Methods') in secs
             and '(1)' in eqs
             and structure['special_chars'].get('1', {}).get('count', 0) >= 1,
             'secs=%r eqs=%r' % (secs, eqs))
    b.expect('T6_header_footer_removed',
             HEADER not in fulltext
             and any(h['text'] == HEADER for h in structure['headers_footers']),
             'headers_footers=%r' % structure['headers_footers'])

    # ---- TOOLS：增益对照
    base = make_p1()
    base['document']['figures'] = []
    base['document']['tables'] = []
    base['document']['equations'] = []
    base['answers'][0]['evidence'] = [{'quote': 'gap 3.2 meV'}]  # 无页码/locator
    base['document']['title']['evidence']['quote'] = 'Superconductor Study!!'  # 非逐字
    skill_res = make_p1()
    bp = os.path.join(TMP, 'baseline_result.json')
    sp = os.path.join(TMP, 'skill_result.json')
    write(bp, json.dumps(base, ensure_ascii=False))
    write(sp, json.dumps(skill_res, ensure_ascii=False))
    rc, out, err = run('gain_report.py', '--baseline', bp, '--skill', sp,
                       '--source', os.path.join(work, 'fulltext.txt'),
                       '--out', os.path.join(TMP, 'gain.json'))
    gainj = json.load(open(os.path.join(TMP, 'gain.json'), encoding='utf-8')) \
        if rc == 0 else {}
    b.expect('T7_gain_report', rc == 0
             and gainj.get('gain', {}).get('composite', 0) > 0
             and gainj.get('same_input') is True
             and 'compute_command' in gainj,
             'rc=%s %s' % (rc, err.strip()))

    # ---- POSITIVE：零误杀
    for name, maker in [('P1_full_success', make_p1),
                        ('P2_honest_partial', make_p2),
                        ('P3_derived_and_unanswerable', make_p3)]:
        rp = os.path.join(TMP, name + '.json')
        write(rp, json.dumps(maker(), ensure_ascii=False))
        rc, out, err = run('check_result.py', '--result', rp,
                           '--source', os.path.join(work, 'fulltext.txt'),
                           '--case-id', CASE_ID)
        b.expect('POS_%s' % name, rc == 0,
                 'rc=%s\n%s' % (rc, '\n'.join((out + err).splitlines()[:6])))

    # ---- MUTANT：变异必命中
    for name, mutate, rule in MUTANTS:
        r = make_p1()
        mutate(r)
        rp = os.path.join(TMP, name + '.json')
        write(rp, json.dumps(r, ensure_ascii=False))
        rc, out, err = run('check_result.py', '--result', rp,
                           '--source', os.path.join(work, 'fulltext.txt'))
        hit = rc != 0 and ('FAIL %s' % rule) in out
        b.expect('MUT_%s' % name, hit,
                 'rc=%s expect FAIL %s\n%s' % (rc, rule,
                                               '\n'.join(out.splitlines()[:8])))

    print('\nBENCH TOTAL: %d/%d %s' % (
        b.ok, b.total, 'ALL GREEN' if b.ok == b.total
        else 'FAILED: %s' % ','.join(b.failures)))
    sys.exit(0 if b.ok == b.total else 1)


if __name__ == '__main__':
    main()
