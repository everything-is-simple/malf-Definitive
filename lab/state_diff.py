"""V-07 真实次日 diff：对比相邻两个交易日的 state 表，检查结构是否跳变。

用法：
  python lab\state_diff.py 2026-11-27 2026-11-30

检查项：
  D1 bars 增量分布（每只新增几根；正常应全部为 1，跨停牌可为 1 但 gap_bars 增加）
  D2 无新 bar 却变化的结构字段（应为 0，出现即说明判定不一致）
  D3 小/大波段 phase 转移矩阵
  D4 gap_bars 增量与日历位置差是否一致
"""
import csv
import os
import sys
import collections
import json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'daily')

SMALL = ['small_phase', 'small_dir', 'small_n', 'small_nsw', 'small_age', 'small_gap_bars']
BIG = ['big_phase', 'big_dir', 'big_cnt', 'big_nsw', 'big_age', 'big_gap_bars']
OTHER = ['rel', 'small_below_big_high']


def load(d):
    p = os.path.join(OUT, 'state_%s.csv' % d)
    with open(p, encoding='utf-8-sig') as fh:
        return {r['sym']: r for r in csv.DictReader(fh)}


def main():
    a, b = sys.argv[1], sys.argv[2]
    old, new = load(a), load(b)
    common = sorted(set(old) & set(new))
    added = sorted(set(new) - set(old))
    gone = sorted(set(old) - set(new))

    out = {'date_from': a, 'date_to': b, 'common': len(common), 'only_new': len(added), 'only_old': len(gone)}

    # D1 bars 增量
    d1 = collections.Counter()
    for s in common:
        try:
            dd = int(new[s]['bars']) - int(old[s]['bars'])
        except ValueError:
            continue
        d1[dd] += 1
    out['bars_delta_dist'] = dict(sorted(d1.items()))

    # D2 无新 bar 却变化（bars 差 0 但结构字段变了）
    no_bar_changed = []
    for s in common:
        try:
            if int(new[s]['bars']) - int(old[s]['bars']) != 0:
                continue
        except ValueError:
            continue
        diff = [f for f in SMALL + BIG + OTHER if (old[s].get(f) or '') != (new[s].get(f) or '')]
        if diff:
            no_bar_changed.append({'sym': s, 'fields': diff,
                                   'old': [old[s].get(f) for f in diff],
                                   'new': [new[s].get(f) for f in diff]})
    out['no_bar_changed'] = len(no_bar_changed)
    out['no_bar_changed_sample'] = no_bar_changed[:20]

    # D3 phase 转移矩阵（只统计确实新增 bar 的标的）
    def matrix(field, dirfield):
        m = collections.Counter()
        for s in common:
            try:
                if int(new[s]['bars']) - int(old[s]['bars']) <= 0:
                    continue
            except ValueError:
                continue
            k = ((old[s].get(field) or '-'), (new[s].get(field) or '-'),
                 (old[s].get(dirfield) or '-'), (new[s].get(dirfield) or '-'))
            m[k] += 1
        return {'%s>%s %s>%s' % k: v for k, v in sorted(m.items(), key=lambda x: -x[1])}

    out['small_phase_transition'] = matrix('small_phase', 'small_dir')
    out['big_phase_transition'] = matrix('big_phase', 'big_dir')

    # D4 gap_bars 增量
    g = collections.Counter()
    for s in common:
        for f in ('small_gap_bars', 'big_gap_bars'):
            try:
                va, vb = old[s].get(f) or '', new[s].get(f) or ''
                va = int(va) if va not in ('', None) else None
                vb = int(vb) if vb not in ('', None) else None
            except ValueError:
                continue
            if va is None or vb is None:
                continue
            g['%s:%+d' % (f.split('_')[0], vb - va)] += 1
    out['gap_bars_delta_dist'] = dict(sorted(g.items(), key=lambda x: -(x[1])))

    path = os.path.join(OUT, 'diff_%s_%s.json' % (a.replace('-', ''), b.replace('-', '')))
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2)[:4000])
    print('\n写入：' + path)


if __name__ == '__main__':
    main()
