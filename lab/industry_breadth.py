# -*- coding: utf-8 -*-
"""行业指数层：90 个同花顺一级行业指数的逐日结构与末根截面。

输入 data/raw/history/industry_index/bars_industry_881_current.csv（滚动文件，由
     fetch_industry_index.py --daily 维护；首次建库文件 bars_industry_881.csv 止于 2026-11-27，不再更新）
输出 data/processed/history/industry_index/
  breadth_industry_daily.csv   逐日：n / up / dn / none / up_sh / phase 计数
  last_state.csv              末根：指数、方向、只数、未推进、年龄、分位
  summary.json

口径：一个指数 = 一个标的；分母 = 当日有 bar 的指数（90 个）。
"""
import collections
import csv
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from malf.core import small_run, small_waves, big_run, big_snaps, big_final_span, _px, layer_relation
from malf.percentile import pct

BARS = os.path.join(ROOT, 'data', 'raw', 'history', 'industry_index', 'bars_industry_881_current.csv')
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'industry_index')
META = os.path.join(ROOT, 'data', 'raw', 'history', 'industry_index', 'meta_current.json')


def main(argv=None):
    import argparse
    global BARS, META, OUT
    ap = argparse.ArgumentParser(description='行业指数层：逐日结构 + 末根截面')
    ap.add_argument('--bars', default=BARS, help='输入 K 线 CSV（bars_industry_881*.csv）')
    ap.add_argument('--meta', default=META, help='输入 meta*.json')
    ap.add_argument('--out', default=OUT, help='输出目录')
    a = ap.parse_args(argv)
    BARS, META, OUT = a.bars, a.meta, a.out
    rows = collections.defaultdict(list)
    for x in csv.DictReader(open(BARS, encoding='utf-8')):
        rows[x['symbol']].append((x['date'], float(x['open']), float(x['high']),
                                  float(x['low']), float(x['close'])))
    for k in rows:
        rows[k].sort(key=lambda t: t[0])
    names = json.load(open(META, encoding='utf-8'))['names']

    daily = collections.OrderedDict()
    last, dead = {}, []
    for s in sorted(rows):
        bars = rows[s]
        H = [_px(b[2]) for b in bars]
        L = [_px(b[3]) for b in bars]
        ev, snaps_s = small_run(bars)
        SW = small_waves(ev)
        bigs, alive = big_run(H, L, SW)
        snaps_b = big_snaps(H, L, bigs, alive)
        for w in bigs:
            w['dd'] = bars[w['d']][0]
            w['final_span'] = big_final_span(w, snaps_b)
            dead.append(w)
        last[s] = (snaps_s[-1], snaps_b[-1], bars[-1][0], len(bars))
        for i, b in enumerate(bars):
            d = daily.setdefault(b[0], dict(n=0, up=0, dn=0, none=0, rel_n=0, same=0, counter=0, gap=0, relnone=0,
                                            s_adv=0, s_raised=0, s_wait=0,
                                            b_adv=0, b_raised=0, b_wait=0))
            d['n'] += 1
            bn, sn = snaps_b[i], snaps_s[i]
            if bn is None:
                d['none'] += 1
            else:
                d['up' if bn['dir'] == 'UP' else 'dn'] += 1
                d[{'advance': 'b_adv', 'raised': 'b_raised', 'wait': 'b_wait'}[bn['phase']]] += 1
            if sn is not None:
                d[{'advance': 's_adv', 'raised': 's_raised', 'wait': 's_wait'}[sn['phase']]] += 1
            if sn is not None and bn is not None:
                r = layer_relation(sn, bn)['rel']
                d['rel_n'] += 1
                d[{'same': 'same', 'counter': 'counter', 'small_gap': 'gap', 'none': 'relnone'}[r]] += 1

    # 末根分位池：全部已死大波段
    pool = {dd: ([w['cnt'] for w in dead if w['dir'] == dd], [w['final_span'] for w in dead if w['dir'] == dd])
            for dd in ('UP', 'DN')}
    for dd in pool:
        pool[dd] = (sorted(pool[dd][0]), sorted(pool[dd][1]))

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, 'breadth_industry_daily.csv'), 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['date', 'n', 'up', 'dn', 'none', 'up_sh', 'rel_n', 'same', 'counter', 'small_gap', 'none_rel',
                    'small_adv', 'small_raised', 'small_wait', 'big_adv', 'big_raised', 'big_wait'])
        for d, v in daily.items():
            w.writerow([d, v['n'], v['up'], v['dn'], v['none'],
                        round(v['up'] / v['n'], 4) if v['n'] else '',
                        v['rel_n'], v['same'], v['counter'], v['gap'], v['relnone'],
                        v['s_adv'], v['s_raised'], v['s_wait'],
                        v['b_adv'], v['b_raised'], v['b_wait']])

    with open(os.path.join(OUT, 'last_state.csv'), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['thscode', 'name', 'date', 'big_dir', 'big_phase', 'big_cnt', 'big_nsw',
                    'big_age', 'pct_cnt', 'pct_span', 'small_dir', 'small_n', 'small_nsw',
                    'small_age', 'rel'])
        for s in sorted(last):
            sn, bn, d, _ = last[s]
            if bn is None:
                w.writerow([s, names.get(s, ''), d, '', '', '', '', '', '', '', '', '', '', '', ''])
                continue
            r = layer_relation(sn, bn) if sn is not None else None
            w.writerow([s, names.get(s, ''), d, bn['dir'], bn['phase'], bn['n'], bn['no_new_span'],
                        bn.get('wave_age'), pct(pool[bn['dir']][0], bn['n']),
                        pct(pool[bn['dir']][1], bn['no_new_span']),
                        '' if sn is None else sn['dir'], '' if sn is None else sn['n'],
                        '' if sn is None else sn['no_new_span'], '' if sn is None else sn.get('wave_age'),
                        '' if r is None else r['rel']])

    # 汇总
    vals = [v['up'] / v['n'] for v in daily.values() if v['n']]
    ser = list(daily.items())
    hi = max(ser, key=lambda kv: kv[1]['up'] / kv[1]['n'])
    lo = min(ser, key=lambda kv: kv[1]['up'] / kv[1]['n'])
    lm = ser[-1]
    up_days = sum(1 for v in vals if v >= 0.70)
    dn_days = sum(1 for v in vals if v < 0.15)
    summary = dict(
        indices=len(rows), days=len(daily), bars=sum(v['n'] for v in daily.values()),
        window=[ser[0][0], ser[-1][0]],
        up_sh=dict(mean=round(sum(vals) / len(vals), 4), min=[lo[0], round(lo[1]['up'] / lo[1]['n'], 4)],
                   max=[hi[0], round(hi[1]['up'] / hi[1]['n'], 4)],
                   days_ge70=up_days, days_lt15=dn_days),
        last=dict(date=lm[0], n=lm[1]['n'], up=lm[1]['up'], dn=lm[1]['dn'], none=lm[1]['none']),
        dead_big=len(dead),
    )
    json.dump(summary, open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
