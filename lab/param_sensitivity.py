# -*- coding: utf-8 -*-
"""参数敏感度（观察实验，**不进规则**；默认参数 = 现行规则，一字不改）。

问的是：把两个规则参数单独挪开，已发布的读数会漂多少？参数只有两个：
  ① P20 盘整区"至少一根" → park_min = 1 / 2 / 3
  ② P1 极值确认分形 k=2 → frac_k = 1 / 2 / 3
（只数没有阈值：cnt 是"刷新极值的根数"，规则里不存在"到 8 只才算"的门槛——2026-11-29 核查确认。）

用法：
  python lab\\param_sensitivity.py base park2 park3 frk1 frk3
  python lab\\param_sensitivity.py merge
输出：data/processed/history/param_sensitivity/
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
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'param_sensitivity')
LIMIT = int(os.environ.get('MALF_LIMIT', '0') or 0)
START = '2005-01-04'
HZ = (5, 10, 20, 60)

MODES = {
    'base': dict(park_min=1, frac_k=2, label='基准 park_min=1 / k=2'),
    'park2': dict(park_min=2, frac_k=2, label='盘整 ≥2 根'),
    'park3': dict(park_min=3, frac_k=2, label='盘整 ≥3 根'),
    'frk1': dict(park_min=1, frac_k=1, label='分形 k=1'),
    'frk3': dict(park_min=1, frac_k=3, label='分形 k=3'),
}


class Stat:
    def __init__(self):
        self.symbols = self.bars = self.partial = 0
        self.n_small = array.array('i')
        self.life_small = array.array('i')
        self.small_dead = self.small_alive = 0
        self.cnt_up = array.array('i')
        self.cnt_dn = array.array('i')
        self.nsw = array.array('i')
        self.life_big = array.array('i')
        self.big_dead = self.big_alive = self.by_kill = 0
        self.rel = collections.Counter()
        self.phase_big = collections.Counter()
        self.phase_small = collections.Counter()
        self.below = collections.Counter()
        self.ev = {}

    def init_ev(self):
        for fam in ('small_born', 'big_dead'):
            for h in HZ:
                self.ev[(fam, h)] = dict(n=0, hit=0, gaps=[], same=0, other=0)


def med(a):
    return statistics.median(a) if len(a) else None


def q(a, p):
    if not len(a):
        return None
    v = sorted(a)
    return v[min(len(v) - 1, int(p * len(v)))]


def share_ge(a, k):
    return round(100.0 * sum(1 for x in a if x >= k) / len(a), 1) if len(a) else None


def run_mode(name, bars_iter):
    mode = MODES[name]
    st = Stat()
    st.init_ev()
    t0 = time.time()
    ker = {k: mode[k] for k in ('park_min', 'frac_k')}

    def run_symbol(bars):
        n = len(bars)
        if n < 2:
            return
        st.symbols += 1
        st.bars += n
        H = [_px(b[2]) for b in bars]
        L = [_px(b[3]) for b in bars]
        ev, snaps_s = small_run(bars, **ker)
        SW = small_waves(ev)
        for w in SW:
            if w['d'] is None:
                st.small_alive += 1
            else:
                st.small_dead += 1
                st.n_small.append(w['n'])
                st.life_small.append(w['d'] - w['b'])
        bigs, alive = big_run(H, L, SW)
        snaps_b = big_snaps(H, L, bigs, alive)
        for w in bigs:
            w['final_span'] = big_final_span(w, snaps_b)
            st.big_dead += 1
            if w['by_kill']:
                st.by_kill += 1
            (st.cnt_up if w['dir'] == 'UP' else st.cnt_dn).append(w['cnt'])
            st.nsw.append(w['nsw'])
            st.life_big.append(w['d'] - w['b'])
        if alive is not None:
            st.big_alive += 1
        for sn, bn in zip(snaps_s, snaps_b):
            r = layer_relation(sn, bn)
            st.rel[r['rel']] += 1
            if sn is not None:
                st.phase_small[sn['phase']] += 1
            if bn is not None:
                st.phase_big[bn['phase']] += 1
            if r['rel'] == 'same':
                st.below['已过前高' if not r['small_below_big_high'] else '没过前高'] += 1
        if n < 60:
            return
        # 小波段出生 → H 根内死
        for w in SW:
            i0 = w['b']
            if bars[i0][0] < START:
                continue
            for h in HZ:
                if i0 + h >= n:
                    continue
                acc = st.ev[('small_born', h)]
                acc['n'] += 1
                if w['d'] is not None and w['d'] - i0 <= h:
                    acc['hit'] += 1
                    acc['gaps'].append(w['d'] - i0)
        # 大波段死亡 → H 根内新大波段（bisect_left，含当根倒算继承）
        allb = bigs + ([alive] if alive is not None else [])
        allb.sort(key=lambda w: w['since'])
        bb = [w['since'] for w in allb]
        for w in allb:
            if w.get('d') is None:
                continue
            i0 = w['d']
            if bars[i0][0] < START:
                continue
            j = bisect.bisect_left(bb, i0)
            if j < len(bb) and allb[j] is w:
                j += 1
            for h in HZ:
                if i0 + h >= n:
                    continue
                acc = st.ev[('big_dead', h)]
                acc['n'] += 1
                if j < len(bb) and bb[j] - i0 <= h:
                    acc['hit'] += 1
                    acc['gaps'].append(bb[j] - i0)
                    if allb[j]['dir'] == w['dir']:
                        acc['same'] += 1
                    else:
                        acc['other'] += 1

    done = 0
    for sym, bars in bars_iter:
        run_symbol(bars)
        done += 1
        if done % 500 == 0:
            print('  %s：%d 只，%.0fs' % (name, done, time.time() - t0), flush=True)
        if LIMIT and done >= LIMIT:
            break

    REL = dict(same='同向', counter='小逆大', small_gap='小空大在', none='都空', small_only='小在大空')
    PH = dict(advance='进', raised='守已抬', wait='等')
    nb = max(1, sum(st.rel.values()))
    d = dict(label=mode['label'], park_min=mode['park_min'], frac_k=mode['frac_k'],
             symbols=st.symbols, bars=st.bars,
             small=dict(dead=st.small_dead, alive=st.small_alive,
                        med=med(st.n_small), p90=q(st.n_small, .9), ge8=share_ge(st.n_small, 8),
                        life_med=med(st.life_small)),
             big=dict(dead=st.big_dead, alive=st.big_alive,
                      by_kill_share=round(100.0 * st.by_kill / st.big_dead, 1) if st.big_dead else None,
                      up=dict(med=med(st.cnt_up), p90=q(st.cnt_up, .9), ge8=share_ge(st.cnt_up, 8),
                              ge16=share_ge(st.cnt_up, 16)),
                      dn=dict(med=med(st.cnt_dn), p90=q(st.cnt_dn, .9), ge8=share_ge(st.cnt_dn, 8),
                              ge16=share_ge(st.cnt_dn, 16)),
                      nsw_med=med(st.nsw), life_med=med(st.life_big)),
             rel={REL[k]: [st.rel[k], round(100.0 * st.rel[k] / nb, 2)] for k in REL},
             phase_big={PH[k]: [st.phase_big[k], round(100.0 * st.phase_big[k] / max(1, sum(st.phase_big.values())), 2)]
                        for k in PH},
             phase_small={PH[k]: [st.phase_small[k],
                                  round(100.0 * st.phase_small[k] / max(1, sum(st.phase_small.values())), 2)] for k in PH},
             below={k: [v, round(100.0 * v / max(1, sum(st.below.values())), 2)] for k, v in st.below.items()},
             event={(fam + '_' + str(h)): dict(n=st.ev[(fam, h)]['n'],
                                               rate=round(100.0 * st.ev[(fam, h)]['hit'] / st.ev[(fam, h)]['n'], 1)
                                               if st.ev[(fam, h)]['n'] else None,
                                               gap_med=med(st.ev[(fam, h)]['gaps']),
                                               same=round(100.0 * st.ev[(fam, h)]['same'] /
                                                          (st.ev[(fam, h)]['same'] + st.ev[(fam, h)]['other']), 1)
                                               if (st.ev[(fam, h)]['same'] + st.ev[(fam, h)]['other']) else None)
                     for fam in ('small_born', 'big_dead') for h in HZ},
             seconds=round(time.time() - t0, 1))
    os.makedirs(OUT, exist_ok=True)
    json.dump(d, open(os.path.join(OUT, 'mode_%s.json' % name), 'w'), ensure_ascii=False, indent=1)
    four = ' '.join('%.1f' % d['rel'][k2][1] for k2 in ('同向', '小逆大', '小空大在', '都空', '小在大空'))
    print('%s｜小波段 %d 死 %d 活（只数中位 %s）｜大波段 %d 死 %d 活（只数 UP %s/DN %s，接管 %s%%）｜四格 %s'
          % (name, st.small_dead, st.small_alive, d['small']['med'], st.big_dead, st.big_alive,
             d['big']['up']['med'], d['big']['dn']['med'], d['big']['by_kill_share'], four),
          flush=True)
    print('   事件 big_dead 5/10/20/60：%s｜small_born 5/20：%s｜%.0fs'
          % (' / '.join('%.1f' % d['event']['big_dead_%d' % h]['rate'] for h in HZ),
             ' / '.join('%.1f' % d['event']['small_born_%d' % h]['rate'] for h in (5, 20)),
             time.time() - t0), flush=True)
    return d


def read_bars():
    cur_sym, cur = None, []
    with open(BARS, encoding='utf-8') as fh:
        for row in csv.DictReader(fh):
            s = row['symbol']
            if s != cur_sym:
                if cur_sym is not None:
                    yield cur_sym, cur
                cur_sym, cur = s, []
            cur.append((row['date'], float(row['open']), float(row['high']),
                        float(row['low']), float(row['close'])))
        if cur_sym is not None:
            yield cur_sym, cur


def merge():
    names = [n for n in MODES if os.path.exists(os.path.join(OUT, 'mode_%s.json' % n))]
    D = {n: json.load(open(os.path.join(OUT, 'mode_%s.json' % n), encoding='utf-8')) for n in names}
    rows = []

    def add(metric, fn):
        rows.append([metric] + [fn(D[n]) if n in D else '' for n in names])

    add('小波段 已死 / 活', lambda d: '%d / %d' % (d['small']['dead'], d['small']['alive']))
    add('小波段 只数 中位 / P90', lambda d: '%s / %s' % (d['small']['med'], d['small']['p90']))
    add('小波段 ≥8 占比（%）', lambda d: d['small']['ge8'])
    add('小波段 寿命中位（根）', lambda d: d['small']['life_med'])
    add('大波段 已死 / 活', lambda d: '%d / %d' % (d['big']['dead'], d['big']['alive']))
    add('大波段 只数 中位（UP / DN）', lambda d: '%s / %s' % (d['big']['up']['med'], d['big']['dn']['med']))
    add('大波段 只数 P90（UP / DN）', lambda d: '%s / %s' % (d['big']['up']['p90'], d['big']['dn']['p90']))
    add('大波段 ≥8（UP / DN，%）', lambda d: '%s / %s' % (d['big']['up']['ge8'], d['big']['dn']['ge8']))
    add('大波段 ≥16（UP / DN，%）', lambda d: '%s / %s' % (d['big']['up']['ge16'], d['big']['dn']['ge16']))
    add('大波段 nsw 中位（内含小波段只数）', lambda d: d['big']['nsw_med'])
    add('大波段 寿命中位（根）', lambda d: d['big']['life_med'])
    add('接管占比（%）', lambda d: d['big']['by_kill_share'])
    add('四格 同向 / 小逆大（%）', lambda d: '%.2f / %.2f' % (d['rel']['同向'][1], d['rel']['小逆大'][1]))
    add('四格 小空大在 / 都空 / 小在大空（%）',
        lambda d: '%.2f / %.2f / %.2f' % (d['rel']['小空大在'][1], d['rel']['都空'][1], d['rel']['小在大空'][1]))
    add('大波段三态 进 / 守已抬 / 等（%）',
        lambda d: '%.2f / %.2f / %.2f' % (d['phase_big']['进'][1], d['phase_big']['守已抬'][1], d['phase_big']['等'][1]))
    add('同向里没过前高（%）', lambda d: d['below'].get('没过前高', [0, None])[1])
    for h in HZ:
        add('大波段死亡 → %d 根内新大波段（%%）' % h, lambda d, h=h: d['event']['big_dead_%d' % h]['rate'])
    add('新大波段同向（5 / 60 根，%）',
        lambda d: '%s / %s' % (d['event']['big_dead_5']['same'], d['event']['big_dead_60']['same']))
    for h in (5, 20):
        add('小波段出生 → %d 根内死（%%）' % h, lambda d, h=h: d['event']['small_born_%d' % h]['rate'])

    with open(os.path.join(OUT, 'compare.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['口径'] + ['%s（%s）' % (n, D[n]['label']) for n in names])
        w.writerows(rows)
    json.dump(dict(modes={n: D[n] for n in names}, compare=rows),
              open(os.path.join(OUT, 'summary.json'), 'w'), ensure_ascii=False, indent=1)
    print('->', os.path.join(OUT, 'summary.json'))


def main():
    args = sys.argv[1:] or ['base']
    if args[0] == 'merge':
        merge()
        return
    for name in args:
        if name not in MODES:
            print('未知档：', name, '可选', list(MODES))
            continue
        run_mode(name, read_bars())


if __name__ == '__main__':
    main()
