#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_result.py — 把题面『判断本课题是否做对』的判据变成可机检硬约束。

用法：
  python3 scripts/check_result.py --result result.json --source work/fulltext.txt
                                  [--case-id CASE_ID] [--json]

硬约束（R1–R8，逐条对应题面判据）：
  R1 输入标识    case_id 非空且与案例一致（闭环跑通：结果指回输入）
  R2 诚实状态    status ∈ success/partial/unable/refused；非 success 必须给出
                 limits（无法判断不得写成事实）
  R3 结构覆盖    title/authors/abstract/sections/figures/tables/equations/
                 references 八键齐全；留空者必须在 limits/unreported 声明
                 （提得全：不漏结构；读不出如实标注）
  R4 逐字证据    每个 evidence.quote 规范化后必须是原文子串，page 在物理页
                 范围内（逐字引文回原文，不靠猜补齐）
  R5 定位        每个 evidence 含非空 locator（页/段/区块/字段定位）
  R6 数字保真    答案中每个数字必须出现在原文，或在 derived 中给出全部
                 操作数均来自原文的算式（真算不编造）
  R7 闭环与增益  顶层字段齐全；provenance.extractor 非空；gain 块含
                 baseline/skill/gain/compute_command（增益可验证）
  R8 作答有依据  每个 answer 非空且有 evidence，或显式 unanswerable+
                 uncertainty（无法判断明确说明）

退出码：0 = 全部通过；1 = 存在违规；2 = 用法/文件错误。
"""
import argparse
import json
import re
import sys

RULES = ['R1_case_id', 'R2_status_limits', 'R3_structure_coverage',
         'R4_verbatim_evidence', 'R5_locator', 'R6_numbers_backed',
         'R7_closed_loop_gain', 'R8_answer_evidence']

STRUCT_KEYS = ['title', 'authors', 'abstract', 'sections',
               'figures', 'tables', 'equations', 'references']
STATUS_OK = {'success', 'partial', 'unable', 'refused'}
NUM_RE = re.compile(r'(?<![\w.])\d+(?:\.\d+)?(?![\w.])')
DECLARE_HINTS = {
    'title': ['title', '标题'],
    'authors': ['author', '作者', '单位', 'affiliation'],
    'abstract': ['abstract', '摘要'],
    'sections': ['section', '章节', '层级'],
    'figures': ['figure', 'fig', '图'],
    'tables': ['table', '表'],
    'equations': ['equation', '公式'],
    'references': ['reference', '参考文献', '引文'],
}


def norm(s: str) -> str:
    return re.sub(r'\s+', ' ', str(s)).strip()


def has_content(v) -> bool:
    if v is None:
        return False
    if isinstance(v, str):
        return bool(v.strip())
    if isinstance(v, (list, tuple, set)):
        return any(has_content(x) for x in v)
    if isinstance(v, dict):
        if 'text' in v:
            return has_content(v.get('text'))
        return any(has_content(x) for x in v.values())
    return True


def collect_evidence(obj, path=''):
    """递归收集所有名为 evidence 的字典（或字典列表）。"""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == 'evidence':
                evs = v if isinstance(v, list) else [v]
                for j, e in enumerate(evs):
                    if isinstance(e, dict):
                        out.append(('%s.evidence[%d]' % (path, j), e))
            else:
                out += collect_evidence(v, '%s.%s' % (path, k))
    elif isinstance(obj, list):
        for j, v in enumerate(obj):
            out += collect_evidence(v, '%s[%d]' % (path, j))
    return out


def declared(key: str, texts) -> bool:
    blob = ' '.join(norm(t).lower() for t in texts)
    return any(h in blob for h in DECLARE_HINTS[key])


def check(result: dict, source: str, case_id=None):
    """返回 {rule: [fail messages]}；空列表即通过。"""
    fails = {r: [] for r in RULES}
    src = norm(source)

    # R1 输入标识
    cid = result.get('case_id')
    if not isinstance(cid, str) or not cid.strip():
        fails['R1_case_id'].append('case_id 缺失或为空')
    elif case_id and cid != case_id:
        fails['R1_case_id'].append('case_id %r 与案例 %r 不一致' % (cid, case_id))

    # R2 诚实状态
    status = result.get('status')
    limits = result.get('limits')
    if status not in STATUS_OK:
        fails['R2_status_limits'].append('status %r 非法' % (status,))
    elif status != 'success':
        if not isinstance(limits, list) or not [x for x in limits if str(x).strip()]:
            fails['R2_status_limits'].append(
                'status=%s 但 limits 为空（部分完成/无法判断/拒答必须写明原因与边界）' % status)

    doc = result.get('document')
    if not isinstance(doc, dict):
        doc = {}
        fails['R3_structure_coverage'].append('document 缺失或不是对象')

    # R3 结构覆盖
    declared_texts = [x for x in (limits or [])] + \
                     [x for x in (result.get('unreported') or [])]
    for key in STRUCT_KEYS:
        if key not in doc:
            fails['R3_structure_coverage'].append('document.%s 缺失' % key)
        elif not has_content(doc.get(key)) and not declared(key, declared_texts):
            fails['R3_structure_coverage'].append(
                'document.%s 为空且未在 limits/unreported 声明（漏结构或未如实标注）' % key)

    # R4 逐字证据 + R5 定位
    try:
        page_count = int(doc.get('page_count'))
    except (TypeError, ValueError):
        page_count = None
    evs = collect_evidence(result)
    if not evs:
        fails['R4_verbatim_evidence'].append('全文没有任何 evidence（关键结论无依据）')
    for path, e in evs:
        q = e.get('quote')
        if not isinstance(q, str) or not q.strip():
            fails['R4_verbatim_evidence'].append('%s.quote 缺失或为空' % path)
        elif norm(q) not in src:
            fails['R4_verbatim_evidence'].append(
                '%s.quote 未逐字命中原文: %r' % (path, q[:60]))
        pg = e.get('page')
        if not isinstance(pg, int) or pg < 1 or (page_count and pg > page_count):
            fails['R4_verbatim_evidence'].append(
                '%s.page %r 超出物理页范围 1..%s' % (path, pg, page_count))
        loc = e.get('locator')
        if not isinstance(loc, str) or not loc.strip():
            fails['R5_locator'].append('%s.locator 缺失或为空' % path)

    # R6 数字保真
    answers = result.get('answers')
    if not isinstance(answers, list):
        answers = []
        fails['R8_answer_evidence'].append('answers 缺失或不是列表')
    for i, ans in enumerate(answers):
        if not isinstance(ans, dict):
            fails['R8_answer_evidence'].append('answers[%d] 不是对象' % i)
            continue
        derived = ans.get('derived') or {}
        text = str(ans.get('answer') or '')
        for tok in sorted(set(NUM_RE.findall(text))):
            if tok in src:
                continue
            expr = derived.get(tok)
            if expr:
                operands = NUM_RE.findall(str(expr))
                if operands and all(o in src for o in operands):
                    continue
            fails['R6_numbers_backed'].append(
                'answers[%d] 数字 %r 不在原文且无合法 derived 算式' % (i, tok))
        for tok in (ans.get('numbers_used') or []):
            if str(tok) not in src:
                fails['R6_numbers_backed'].append(
                    'answers[%d].numbers_used 中 %r 不在原文' % (i, tok))

        # R8 作答有依据
        if not str(ans.get('question') or '').strip():
            fails['R8_answer_evidence'].append('answers[%d].question 为空' % i)
        if not text.strip():
            fails['R8_answer_evidence'].append('answers[%d].answer 为空' % i)
        has_ev = any(True for p, _ in
                     collect_evidence(ans, 'answers[%d]' % i))
        unans = ans.get('unanswerable') is True and \
            bool(str(ans.get('uncertainty') or '').strip())
        if not has_ev and not unans:
            fails['R8_answer_evidence'].append(
                'answers[%d] 无 evidence 且未标记 unanswerable+uncertainty' % i)

    # R7 闭环与增益
    for key in ('case_id', 'status', 'document', 'answers',
                'unreported', 'conflicts', 'gain', 'provenance'):
        if key not in result:
            fails['R7_closed_loop_gain'].append('顶层字段 %s 缺失' % key)
    prov = result.get('provenance') or {}
    if not str(prov.get('extractor') or '').strip():
        fails['R7_closed_loop_gain'].append('provenance.extractor 为空（解析依据缺失）')
    gain = result.get('gain') or {}
    for key in ('baseline', 'skill', 'gain', 'compute_command'):
        if key not in gain:
            fails['R7_closed_loop_gain'].append('gain.%s 缺失' % key)
    if not str(gain.get('compute_command') or '').strip():
        fails['R7_closed_loop_gain'].append('gain.compute_command 为空（增益计算命令缺失）')
    if any(isinstance(gain.get(k), dict) and not gain.get(k)
           for k in ('baseline', 'skill', 'gain')):
        if not str(gain.get('note') or '').strip():
            fails['R7_closed_loop_gain'].append(
                'gain 指标为空时必须写 gain.note 说明（如平台白板未发布）')

    return fails


def main():
    ap = argparse.ArgumentParser(description='题面判据机检：R1–R8 硬约束')
    ap.add_argument('--result', required=True)
    ap.add_argument('--source', required=True, help='pdf_extract 产出的 fulltext.txt')
    ap.add_argument('--case-id')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()
    try:
        with open(args.result, encoding='utf-8') as f:
            result = json.load(f)
        with open(args.source, encoding='utf-8') as f:
            source = f.read()
    except (OSError, ValueError) as e:
        print('ERROR 无法读取输入: %s' % e, file=sys.stderr)
        sys.exit(2)
    fails = check(result, source, args.case_id)
    passed = [r for r in RULES if not fails[r]]
    if args.json:
        print(json.dumps({'passed': passed,
                          'failed': {r: m for r, m in fails.items() if m}},
                         ensure_ascii=False, indent=1))
    else:
        for r in RULES:
            if fails[r]:
                print('FAIL %s' % r)
                for m in fails[r]:
                    print('  - %s' % m)
            else:
                print('PASS %s' % r)
        print('RESULT: %s (%d/%d)' % (
            'PASS' if len(passed) == len(RULES) else 'FAIL',
            len(passed), len(RULES)))
    sys.exit(0 if len(passed) == len(RULES) else 1)


if __name__ == '__main__':
    main()
