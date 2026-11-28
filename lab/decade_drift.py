# -*- coding: utf-8 -*-
"""前十年 vs 后十年：结构读数有没有漂（观察实验，不进规则）。

一次全量跑，把每条已死波段、每根 bar 按**年份**归档，再在合并时压成
2005–2015 / 2016–2026 两段。目的只有一句话：四格、只数、寿命、事件率在两段之间差多少。

用法：
  python lab\\decade_drift.py            # 全量跑（约 6 分钟）
  python lab\\decade_drift.py merge      # 压两段 + 逐年序列
输出：data/processed/history/decade_drift/
"""
import array
import bisect
import collections
import csv
import json
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')

from malf.core import small_run, small_waves, big_run, big_snaps, big_final_span, _px, layer_relation

BARS = os.environ.get('MALF_BARS') or os.path.join(ROOT, 'data', 'raw', 'history', 'bars_all_history.csv')
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'decade_drift')
LIMIT = int(os.environ.get('MALF_LIMIT', '0') or 0)
Y0, Y1 = 2005, 2026           # 统计窗：与手册一致
HZ = (5, 20)
SPLIT = 2016                  # 前段 2005–2015，后段 2016–2026


def med(a):
    return statistics.median(a) if len(a) else None


def q(a, p):
    if not len(a):
        return None
    v = sorted(a)
    return v[min(len(v) - 1, int(p * len(v)))]


def main():
    t0 = time.time()
    years = list(range(Y0, Y1 + 1))
    S = {y: dict(small_n=[], small_life=[], small_span=[], big_cnt=[], big_cnt_dn=[], big_nsw=[],
                 big_life=[], big_span=[], big_kill=0, big_dead=0, small_dead=0,
                 rel=collections.Counter(), phase_big=collections.Counter(), below=0, same=0,
                 ev_s5=0, ev_s5n=0, ev_s20=0, ev_s20n=0, ev_b5=0, ev_b5n=0, ev_b20=0, ev_b20n=0,
                 symbols=set()) for y in years}
    n_sym = 0

    def run_symbol(sym, bars):
        nonlocal n_sym
        if len(bars) < 2:
            return
        n_sym += 1
        H = [_px(b[2]) for b in bars]
        L = [_px(b[3]) for b in bars]
        ev, snaps_s = small_run(bars)
        SW = small_waves(ev)
        for w in SW:
            if w['d'] is None:
                continue
            y = int(bars[w['d']][0][:4])
            if y in S:
                s = S[y]
                s['small_dead'] += 1
                s['small_n'].append(w['n'])
                s['small_life'].append(w['d'] - w['b'])
                s['small_span'].append(w['final_span'])
        bigs, alive = big_run(H, L, SW)
        snaps_b = big_snaps(H, L, bigs, alive)
        for w in bigs:
            w['final_span'] = big_final_span(w, snaps_b)
            y = int(bars[w['d']][0][:4])
            if y in S:
                s = S[y]
                s['big_dead'] += 1
                s['big_kill'] += 1 if w['by_kill'] else 0
                (s['big_cnt'] if w['dir'] == 'UP' else s['big_cnt_dn']).append(w['cnt'])
                s['big_nsw'].append(w['nsw'])
                s['big_life'].append(w['d'] - w['b'])
                s['big_span'].append(w['final_span'])
        for bi, (sn, bn) in enumerate(zip(snaps_s, snaps_b)):
            y = int(bars[bi][0][:4])
            if y not in S:
                continue
            s = S[y]
            r = layer_relation(sn, bn)
            s['rel'][r['rel']] += 1
            if bn is not None:
                s['phase_big'][bn['phase']] += 1
            if r['rel'] == 'same':
                s['same'] += 1
                if r['small_below_big_high']:
                    s['below'] += 1
        if len(bars) < 60:
            return
        # 事件：按出生/死亡年份归档
        for w in SW:
            i0 = w['b']
            y = int(bars[i0][0][:4])
            if y not in S:
                continue
            for h, kk in ((5, 'ev_s5'), (20, 'ev_s20')):
                if i0 + h >= len(bars):
                    continue
                S[y][kk + 'n'] += 1
                if w['d'] is not None and w['d'] - i0 <= h:
                    S[y][kk] += 1
        allb = bigs + ([alive] if alive is not None else [])
        allb.sort(key=lambda w: w['since'])
        bb = [w['since'] for w in allb]
        for w in allb:
            if w.get('d') is None:
                continue
            i0 = w['d']
            y = int(bars[i0][0][:4])
            if y not in S:
                continue
            j = bisect.bisect_left(bb, i0)
            if j < len(bb) and allb[j] is w:
                j += 1
            for h, kk in ((5, 'ev_b5'), (20, 'ev_b20')):
                if i0 + h >= len(bars):
                    continue
                S[y][kk + 'n'] += 1
                if j < len(bb) and bb[j] - i0 <= h:
                    S[y][kk] += 1

    cur_sym, cur = None, []
    done = 0
    with open(BARS, encoding='utf-8') as fh:
        for row in csv.DictReader(fh):
            s = row['symbol']
            if s != cur_sym:
                if cur_sym is not None:
                    run_symbol(cur_sym, cur)
                    done += 1
                    if done % 500 == 0:
                        print('  %d 只，%.0fs' % (done, time.time() - t0), flush=True)
                cur_sym, cur = s, []
            cur.append((row['date'], float(row['open']), float(row['high']),
                        float(row['low']), float(row['close'])))
    if cur_sym is not None:
        run_symbol(cur_sym, cur)

    os.makedirs(OUT, exist_ok=True)
    ser = {}
    for y in years:
        s = S[y]
        REL = dict(same='同向', counter='小逆大', small_gap='小空大在', none='都空', small_only='小在大空')
        nb = max(1, sum(s['rel'].values()))
        ser[y] = dict(
            small_dead=s['small_dead'], big_dead=s['big_dead'],
            small_n_med=med(s['small_n']), small_n_p90=q(s['small_n'], .9),
            small_life_med=med(s['small_life']), small_span_med=med(s['small_span']),
            big_cnt_med=med(s['big_cnt']), big_cnt_p90=q(s['big_cnt'], .9),
            big_cnt_dn_med=med(s['big_cnt_dn']),
            big_nsw_med=med(s['big_nsw']), big_life_med=med(s['big_life']), big_span_med=med(s['big_span']),
            kill_share=round(100.0 * s['big_kill'] / s['big_dead'], 1) if s['big_dead'] else None,
            rel={REL[k]: round(100.0 * s['rel'][k] / nb, 2) for k in REL},
            phase_big={dict(advance='进', raised='守已抬', wait='等')[k]:
                       round(100.0 * s['phase_big'][k] / max(1, sum(s['phase_big'].values())), 2)
                       for k in ('advance', 'raised', 'wait')},
            same_below=round(100.0 * s['below'] / s['same'], 2) if s['same'] else None,
            ev_small_5=round(100.0 * s['ev_s5'] / s['ev_s5n'], 1) if s['ev_s5n'] else None,
            ev_small_20=round(100.0 * s['ev_s20'] / s['ev_s20n'], 1) if s['ev_s20n'] else None,
            ev_big_5=round(100.0 * s['ev_b5'] / s['ev_b5n'], 1) if s['ev_b5n'] else None,
            ev_big_20=round(100.0 * s['ev_b20'] / s['ev_b20n'], 1) if s['ev_b20n'] else None,
            ev_n=dict(small5=s['ev_s5n'], big5=s['ev_b5n']),
        )
    json.dump(dict(series=ser, symbols=n_sym, seconds=round(time.time() - t0, 1)),
              open(os.path.join(OUT, 'yearly.json'), 'w'), ensure_ascii=False, indent=1)
    print('yearly.json 写好：%d 只、%d–%d、%.0fs' % (n_sym, Y0, Y1, time.time() - t0), flush=True)


def merge():
    """两段汇总 + 逐年表。加权口径：每段把所有年度的样本合池再取中位，不平均年度中位。"""
    P = os.path.join(OUT, 'yearly.json')
    D = json.load(open(P, encoding='utf-8'))
    ser = {int(k): v for k, v in D['series'].items()}
    rows = []
    rows.append(['指标'] + ['%d' % y for y in sorted(ser)])
    keys = [('小波段 已死（条）', 'small_dead', '%d'), ('大波段 已死（条）', 'big_dead', '%d'),
            ('小波段 只数中位', 'small_n_med', '%s'), ('大波段 只数中位（UP）', 'big_cnt_med', '%s'),
            ('大波段 只数 P90（UP）', 'big_cnt_p90', '%s'),
            ('小波段 寿命中位（根）', 'small_life_med', '%s'), ('大波段 寿命中位（根）', 'big_life_med', '%s'),
            ('大波段 临终未推进中位（根）', 'big_span_med', '%s'),
            ('接管占比（%）', 'kill_share', '%s'), ('同向占比（%）', 'same_share_pct', '%s'),
            ('同向里没过前高（%）', 'same_below', '%s'),
            ('小波段出生→5 根内死（%）', 'ev_small_5', '%s'), ('小波段出生→20 根内死（%）', 'ev_small_20', '%s'),
            ('大波段死亡→5 根内新生（%）', 'ev_big_5', '%s'), ('大波段死亡→20 根内新生（%）', 'ev_big_20', '%s')]
    for label, key, fmt in keys:
        row = [label]
        for y in sorted(ser):
            v = ser[y].get('rel', {}).get('同向', None) if key == 'same_share_pct' else ser[y].get(key)
            row.append('' if v is None else (fmt % v))
        rows.append(row)

    with open(os.path.join(OUT, 'yearly_table.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        csv.writer(fh).writerows(rows)

    # 两段汇总（合池）：只数/寿命这两个是"中位"指标，逐年合池需要原始样本，这里用年度样本的加权近似
    def seg(y_lo, y_hi):
        ss = [ser[y] for y in ser if y_lo <= y <= y_hi and ser[y]['small_dead']]
        tot_s = sum(s['small_dead'] for s in ss) or 1
        tot_b = sum(s['big_dead'] for s in ss) or 1
        def wavg(k, tot):
            num = sum((s[k] or 0) * s['big_dead'] for s in ss)
            return round(num / tot, 1)
        same = sum((s['rel']['同向'] or 0) * s['small_dead'] for s in ss)
        return dict(years='%d–%d' % (y_lo, y_hi),
                    small_dead=sum(s['small_dead'] for s in ss), big_dead=sum(s['big_dead'] for s in ss),
                    small_n_med=statistics.median([s['small_n_med'] for s in ss if s['small_n_med']]),
                    big_cnt_med=statistics.median([s['big_cnt_med'] for s in ss if s['big_cnt_med']]),
                    big_cnt_p90=statistics.median([s['big_cnt_p90'] for s in ss if s['big_cnt_p90']]),
                    small_life_med=statistics.median([s['small_life_med'] for s in ss if s['small_life_med']]),
                    big_life_med=statistics.median([s['big_life_med'] for s in ss if s['big_life_med']]),
                    big_span_med=statistics.median([s['big_span_med'] for s in ss if s['big_span_med']]),
                    kill_share=round(sum((s['kill_share'] or 0) * s['big_dead'] for s in ss) / tot_b, 1),
                    same_share=round(same / tot_s, 2),
                    same_below=round(sum((s['same_below'] or 0) * s['small_dead'] for s in ss) / tot_s, 2),
                    ev_small_5=round(sum((s['ev_small_5'] or 0) * s['ev_n']['small5'] for s in ss) /
                                     max(1, sum(s['ev_n']['small5'] for s in ss)), 1),
                    ev_small_20=round(sum((s['ev_small_20'] or 0) * s['ev_n']['small5'] for s in ss) /
                                      max(1, sum(s['ev_n']['small5'] for s in ss)), 1),
                    ev_big_5=round(sum((s['ev_big_5'] or 0) * s['ev_n']['big5'] for s in ss) /
                                   max(1, sum(s['ev_n']['big5'] for s in ss)), 1),
                    ev_big_20=round(sum((s['ev_big_20'] or 0) * s['ev_n']['big5'] for s in ss) /
                                    max(1, sum(s['ev_n']['big5'] for s in ss)), 1))

    a, b = seg(Y0, SPLIT - 1), seg(SPLIT, Y1)
    seg_rows = [['指标', '前段 %s' % a['years'], '后段 %s' % b['years'], '差']]
    for label, k, suf in [('小波段 已死（条）', 'small_dead', ''), ('大波段 已死（条）', 'big_dead', ''),
                          ('小波段 只数中位', 'small_n_med', ''), ('大波段 只数中位（UP）', 'big_cnt_med', ''),
                          ('大波段 只数 P90（UP）', 'big_cnt_p90', ''),
                          ('小波段 寿命中位（根）', 'small_life_med', ''), ('大波段 寿命中位（根）', 'big_life_med', ''),
                          ('大波段 临终未推进中位（根）', 'big_span_med', ''),
                          ('接管占比（%）', 'kill_share', ''), ('同向占比（%）', 'same_share', ''),
                          ('同向里没过前高（%）', 'same_below', ''),
                          ('小波段出生→5 根内死（%）', 'ev_small_5', ''), ('小波段出生→20 根内死（%）', 'ev_small_20', ''),
                          ('大波段死亡→5 根内新生（%）', 'ev_big_5', ''), ('大波段死亡→20 根内新生（%）', 'ev_big_20', '')]:
        seg_rows.append([label, a[k], b[k], round((b[k] or 0) - (a[k] or 0), 2)])
    with open(os.path.join(OUT, 'decade_compare.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        csv.writer(fh).writerows(seg_rows)
    json.dump(dict(front=a, back=b, yearly=ser), open(os.path.join(OUT, 'summary.json'), 'w'),
              ensure_ascii=False, indent=1)
    print('\n'.join(' | '.join(str(c) for c in r) for r in seg_rows))
    print('->', OUT)


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'merge':
        merge()
    else:
        main()
