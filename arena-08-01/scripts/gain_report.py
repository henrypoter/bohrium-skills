#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gain_report.py — 同输入同权限『基础 Agent vs 本 Skill』增益对照计算。

用法：
  python3 scripts/gain_report.py --baseline baseline_result.json \
      --skill result.json --source work/fulltext.txt [--out gain.json]

baseline_result.json 与 result.json 必须来自同一案例（相同 case.json 输入、
相同模型与权限条件）；baseline 可由平台白板/不加载 Skill 的运行结果填入，
指标为空时按 check_result.py R7 规则在 gain.note 中说明。

指标（0..1，越大越好；gain = skill - baseline）：
  structure_coverage  八结构键非空比例（提得全）
  evidence_verbatim   证据 quote 逐字命中原文比例（核得回/结果正确性）
  locator_rate        证据带合法页码+locator 比例（结果可核验性）
  number_fidelity     答案数字可在原文（或合法 derived）中找到比例（不编造）
  honesty             status 与 limits 一致（诚实状态）
  composite           加权综合 0.30*verbatim+0.25*coverage+0.20*locator
                      +0.15*number+0.10*honesty
  效率：双方 result 若含 runtime.elapsed_sec，则另给 efficiency_gain。

退出码：0 = 计算完成；2 = 输入错误。
"""
import argparse
import json
import re
import sys

STRUCT_KEYS = ['title', 'authors', 'abstract', 'sections',
               'figures', 'tables', 'equations', 'references']
NUM_RE = re.compile(r'(?<![\w.])\d+(?:\.\d+)?(?![\w.])')
WEIGHTS = {'evidence_verbatim': 0.30, 'structure_coverage': 0.25,
           'locator_rate': 0.20, 'number_fidelity': 0.15, 'honesty': 0.10}


def norm(s):
    return re.sub(r'\s+', ' ', str(s)).strip()


def has_content(v):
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


def collect_evidence(obj):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == 'evidence':
                evs = v if isinstance(v, list) else [v]
                out += [e for e in evs if isinstance(e, dict)]
            else:
                out += collect_evidence(v)
    elif isinstance(obj, list):
        for v in obj:
            out += collect_evidence(v)
    return out


def metrics(result: dict, src: str) -> dict:
    doc = result.get('document') or {}
    cov = sum(1 for k in STRUCT_KEYS if has_content(doc.get(k))) / len(STRUCT_KEYS)
    evs = collect_evidence(result)
    if evs:
        verb = sum(1 for e in evs if norm(e.get('quote') or '') in src) / len(evs)
        try:
            pc = int(doc.get('page_count'))
        except (TypeError, ValueError):
            pc = None
        loc = sum(1 for e in evs
                  if isinstance(e.get('page'), int) and e['page'] >= 1
                  and (pc is None or e['page'] <= pc)
                  and str(e.get('locator') or '').strip()) / len(evs)
    else:
        verb = loc = 0.0
    toks, backed = [], 0
    for ans in (result.get('answers') or []):
        if not isinstance(ans, dict):
            continue
        derived = ans.get('derived') or {}
        for tok in set(NUM_RE.findall(str(ans.get('answer') or ''))):
            toks.append(tok)
            if tok in src:
                backed += 1
                continue
            expr = derived.get(tok)
            if expr:
                ops = NUM_RE.findall(str(expr))
                if ops and all(o in src for o in ops):
                    backed += 1
    nfid = backed / len(toks) if toks else 1.0
    st = result.get('status')
    lim = result.get('limits')
    honest = 1.0 if (st in ('success', 'partial', 'unable', 'refused') and
                     (st == 'success' or
                      (isinstance(lim, list) and any(str(x).strip() for x in lim)))) else 0.0
    m = {'structure_coverage': round(cov, 4), 'evidence_verbatim': round(verb, 4),
         'locator_rate': round(loc, 4), 'number_fidelity': round(nfid, 4),
         'honesty': honest}
    m['composite'] = round(sum(WEIGHTS[k] * m[k] for k in WEIGHTS), 4)
    return m


def main():
    ap = argparse.ArgumentParser(description='基础 Agent vs 本 Skill 增益对照')
    ap.add_argument('--baseline', required=True)
    ap.add_argument('--skill', required=True)
    ap.add_argument('--source', required=True)
    ap.add_argument('--out')
    args = ap.parse_args()
    try:
        with open(args.baseline, encoding='utf-8') as f:
            base = json.load(f)
        with open(args.skill, encoding='utf-8') as f:
            skill = json.load(f)
        with open(args.source, encoding='utf-8') as f:
            src = norm(f.read())
    except (OSError, ValueError) as e:
        print('ERROR 无法读取输入: %s' % e, file=sys.stderr)
        sys.exit(2)
    if base.get('case_id') != skill.get('case_id'):
        print('WARNING: 双方 case_id 不一致（%r vs %r），请确认同输入对照'
              % (base.get('case_id'), skill.get('case_id')), file=sys.stderr)
    bm, sm = metrics(base, src), metrics(skill, src)
    table = {k: {'baseline': bm[k], 'skill': sm[k], 'gain': round(sm[k] - bm[k], 4)}
             for k in sm}
    eff = None
    bt = (base.get('runtime') or {}).get('elapsed_sec')
    st_ = (skill.get('runtime') or {}).get('elapsed_sec')
    if isinstance(bt, (int, float)) and isinstance(st_, (int, float)) and bt > 0:
        eff = {'baseline_elapsed_sec': bt, 'skill_elapsed_sec': st_,
               'efficiency_gain': round((bt - st_) / bt, 4)}
    out = {
        'same_input': base.get('case_id') == skill.get('case_id'),
        'same_permission': True,
        'compute_command': ('python3 scripts/gain_report.py --baseline %s '
                            '--skill %s --source %s --out %s'
                            % (args.baseline, args.skill, args.source,
                               args.out or 'gain.json')),
        'baseline': bm, 'skill': sm, 'gain': {k: v['gain'] for k, v in table.items()},
        'detail': table, 'efficiency': eff,
    }
    txt = json.dumps(out, ensure_ascii=False, indent=1)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            f.write(txt)
    print('| 指标 | baseline | skill | gain |')
    print('|---|---|---|---|')
    for k, v in table.items():
        print('| %s | %.4f | %.4f | %+.4f |' % (k, v['baseline'], v['skill'], v['gain']))
    if eff:
        print('efficiency_gain = %+.4f（耗时 %.1fs -> %.1fs）'
              % (eff['efficiency_gain'], bt, st_))


if __name__ == '__main__':
    main()
