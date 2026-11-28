# -*- coding: utf-8 -*-
"""多尺度不变性（观察实验，**不进规则**；P11 / P18 原文不动）。

问题：把同一批日线聚合成 k=2 / 3 / 5 / 一周一根，同一套规则各跑一遍：
  Q1 计数量（只数）换粗尺子后怎么变 —— 绝对值必然收缩，看"形状"（P90/中位）稳不稳
  Q2 比例量（四格、三态、同向、事件率折算到交易日）是否与采样尺度无关

口径（跑之前定死）：
- 聚合：按每只股票自身的 bar 序列（停牌日本来不计 bar，§5.3）连续分组，
        k 根合 1 根：开=首根开、高=max、低=min、收=末根收；末尾不足 k 根照常成一根（记 partial）
  周线：自然周（ISO 周一起算），date 取该周最后一根；不足 3 根记 partial（节假日周属正常，另报分布）
- 统计窗：每只标的上市首根 ~ 2026-11-27（日历等价，不按根数对齐）；事件族按 2005-01-04 起
- 跨尺度换算：事件窗口按**交易日**折算 N_k = half_up(H / k_equiv)，k_equiv：k=1→1，k=2→2，k=3→3，k=5/周→5
- 只报频率，不给概率、不给显著性；不含收益、不打分、不说哪个尺度更好

用法：
  python lab\\scale_invariance.py 1          # 只跑 k=1（自检用），写 mode_k1.json
  python lab\\scale_invariance.py 2 3 5 week  # 其余各档
  python lab\\scale_invariance.py merge       # 合并 summary.json + compare.csv
输出：data/processed/history/scale_invariance/
"""
import array
import bisect
import collections
import csv
import datetime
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
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'scale_invariance')
LIMIT = int(os.environ.get('MALF_LIMIT', '0') or 0)
START = '2005-01-04'
HZ = (5, 10, 20, 60)           # 交易日

MODES = {
    'k1': dict(k=1, equiv=1, label='k=1 日线'),
    'k2': dict(k=2, equiv=2, label='k=2'),
    'k3': dict(k=3, equiv=3, label='k=3'),
    'k5': dict(k=5, equiv=5, label='k=5'),
    'week': dict(k=5, equiv=5, label='周线', week=True),
}


def half_up(x):
    return int(x + 0.5)


def aggregate(bars, mode):
    """返回 [(date, open, high, low, close, is_partial)]。"""
    n = len(bars)
    out = []
    if mode.get('week'):
        cur, key = [], None
        for b in bars:
            iso = datetime.date.fromisoformat(b[0]).isocalendar()
            wk = (iso[0], iso[1])
            if key is not None and wk != key:
                out.append((cur[-1][0], cur[0][1], max(r[2] for r in cur), min(r[3] for r in cur),
                            cur[-1][4], 0 if len(cur) >= 3 else 1))
                cur = []
            key = wk
            cur.append(b)
        if cur:
            out.append((cur[-1][0], cur[0][1], max(r[2] for r in cur), min(r[3] for r in cur),
                        cur[-1][4], 0 if len(cur) >= 3 else 1))
        return out
    k = mode['k']
    for i in range(0, n, k):
        c = bars[i:i + k]
        out.append((c[-1][0], c[0][1], max(r[2] for r in c), min(r[3] for r in c), c[-1][4],
                    0 if len(c) == k else 1))
    return out


class Stat:
    def __init__(self, mode):
        self.mode = mode
        self.bars = 0
        self.symbols = 0
        self.partial = 0
        self.per_sym = array.array('i')
        self.n_small = array.array('i')
        self.life_small = array.array('i')
        self.span_small = array.array('i')
        self.small_dead = 0
        self.small_alive = 0
        self.cnt_big = {'UP': array.array('i'), 'DN': array.array('i')}
        self.life_big = array.array('i')
        self.span_big = array.array('i')
        self.big_dead = 0
        self.big_alive = 0
        self.by_kill = 0
        self.rel = collections.Counter()
        self.phase_big = collections.Counter()
        self.phase_small = collections.Counter()
        self.below = collections.Counter()
        self.ev = {}          # (family, H) -> dict(n, hit, gaps, same, other)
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


def share_le(a, k):
    return round(100.0 * sum(1 for x in a if x <= k) / len(a), 1) if len(a) else None


def share_ge(a, k):
    return round(100.0 * sum(1 for x in a if x >= k) / len(a), 1) if len(a) else None


def run_mode(name, bars_iter):
    mode = MODES[name]
    st = Stat(mode)
    t0 = time.time()

    def run_symbol(sym, bars):
        ab = aggregate(bars, mode)
        n = len(ab)
        if n < 2:
            return
        st.symbols += 1
        st.bars += n
        st.partial += sum(1 for x in ab if x[5])
        st.per_sym.append(n)
        H = [_px(x[2]) for x in ab]
        L = [_px(x[3]) for x in ab]
        ev, snaps_s = small_run(ab)
        SW = small_waves(ev)
        for w in SW:
            if w['d'] is None:
                st.small_alive += 1
            else:
                st.small_dead += 1
                st.n_small.append(w['n'])
                st.life_small.append(w['d'] - w['b'])
                st.span_small.append(w['final_span'])
        bigs, alive = big_run(H, L, SW)
        snaps_b = big_snaps(H, L, bigs, alive)
        for w in bigs:
            w['final_span'] = big_final_span(w, snaps_b)
            st.big_dead += 1
            if w['by_kill']:
                st.by_kill += 1
            st.cnt_big[w['dir']].append(w['cnt'])
            st.life_big.append(w['d'] - w['b'])
            st.span_big.append(w['final_span'])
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
                st.below['没过大波段前高' if r['small_below_big_high'] else '已过大波段前高'] += 1

        if n < 60:
            return
        NK = {h: max(1, half_up(h / mode['equiv'])) for h in HZ}
        # 小波段出生 → N_k 根内死
        sb = [w['b'] for w in SW]
        for w in SW:
            i0 = w['b']
            if ab[i0][0] < START:
                continue
            for h in HZ:
                if i0 + NK[h] >= n:
                    continue
                acc = st.ev[('small_born', h)]
                acc['n'] += 1
                if w['d'] is not None and w['d'] - i0 <= NK[h]:
                    acc['hit'] += 1
                    acc['gaps'].append(w['d'] - i0)
        # 大波段死亡 → N_k 根内新大波段（bisect_left，含当根倒算继承）
        allb = bigs + ([alive] if alive is not None else [])
        allb.sort(key=lambda w: w['since'])
        bb = [w['since'] for w in allb]
        for w in allb:
            if w.get('d') is None:
                continue
            i0 = w['d']
            if ab[i0][0] < START:
                continue
            j = bisect.bisect_left(bb, i0)
            if j < len(bb) and allb[j] is w:
                j += 1
            for h in HZ:
                if i0 + NK[h] >= n:
                    continue
                acc = st.ev[('big_dead', h)]
                acc['n'] += 1
                if j < len(bb) and bb[j] - i0 <= NK[h]:
                    acc['hit'] += 1
                    acc['gaps'].append(bb[j] - i0)
                    if allb[j]['dir'] == w['dir']:
                        acc['same'] += 1
                    else:
                        acc['other'] += 1

    done = 0
    for sym, bars in bars_iter:
        run_symbol(sym, bars)
        done += 1
        if done % 500 == 0:
            print('  %s：%d 只，%.0fs' % (name, done, time.time() - t0), flush=True)
        if LIMIT and done >= LIMIT:
            break

    REL = dict(same='同向', counter='小逆大', small_gap='小空大在', none='都空', small_only='小在大空')
    PH = dict(advance='进', raised='守已抬', wait='等')
    nbar = max(1, sum(st.rel.values()))
    NK = {str(h): max(1, half_up(h / mode['equiv'])) for h in HZ}
    d = dict(label=mode['label'], k=mode['k'], equiv=mode['equiv'], week=bool(mode.get('week')),
             symbols=st.symbols, bars=st.bars, partial=st.partial,
             bars_med=int(q(st.per_sym, .5)) if len(st.per_sym) else None,
             bars_p90=int(q(st.per_sym, .9)) if len(st.per_sym) else None,
             small=dict(dead=st.small_dead, alive=st.small_alive,
                        n=dict(med=med(st.n_small), p90=q(st.n_small, .9),
                               ge8=share_ge(st.n_small, 8), ge16=share_ge(st.n_small, 16)),
                        life=dict(med=med(st.life_small), p90=q(st.life_small, .9)),
                        span=dict(med=med(st.span_small), p90=q(st.span_small, .9)),
                        cdf=[share_le(st.n_small, x) for x in range(1, 21)]),
             big=dict(dead=st.big_dead, alive=st.big_alive,
                      by_kill=st.by_kill,
                      by_kill_share=round(100.0 * st.by_kill / st.big_dead, 1) if st.big_dead else None,
                      cnt={k: dict(med=med(st.cnt_big[k]), p90=q(st.cnt_big[k], .9),
                                   ge8=share_ge(st.cnt_big[k], 8), ge16=share_ge(st.cnt_big[k], 16))
                           for k in ('UP', 'DN')},
                      life=dict(med=med(st.life_big), p90=q(st.life_big, .9)),
                      span=dict(med=med(st.span_big), p90=q(st.span_big, .9)),
                      cdf={k: [share_le(st.cnt_big[k], x) for x in range(1, 41)] for k in ('UP', 'DN')}),
             rel={REL[k]: [st.rel[k], round(100.0 * st.rel[k] / nbar, 2)] for k in REL},
             phase_big={PH[k]: [st.phase_big[k], round(100.0 * st.phase_big[k] / max(1, sum(st.phase_big.values())), 2)]
                        for k in PH},
             phase_small={PH[k]: [st.phase_small[k],
                                  round(100.0 * st.phase_small[k] / max(1, sum(st.phase_small.values())), 2)] for k in PH},
             below={k: [v, round(100.0 * v / max(1, sum(st.below.values())), 2)] for k, v in st.below.items()},
             nk=NK,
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
    print('%s｜%d 只 / %d 根 / partial %d｜小波段 %d 死 %d 活（只数中位 %s）｜大波段 %d 死 %d 活（只数中位 UP %s DN %s）｜四格 %s'
          % (name, st.symbols, st.bars, st.partial, st.small_dead, st.small_alive, d['small']['n']['med'],
             st.big_dead, st.big_alive, d['big']['cnt']['UP']['med'], d['big']['cnt']['DN']['med'], four),
          flush=True)
    print('   事件（big_dead 折算窗口 %s 根）：%s' % (NK,
          ' / '.join('%.1f' % d['event']['big_dead_%d' % h]['rate'] for h in HZ)), flush=True)
    print('   耗时 %.0fs' % (time.time() - t0), flush=True)
    return d


def read_bars(limit=0):
    cur_sym, cur = None, []
    with open(BARS, encoding='utf-8') as fh:
        rd = csv.DictReader(fh)
        for row in rd:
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
    base = D.get('k1')
    rows = []

    def add(metric, fn):
        rows.append([metric] + [fn(D[n]) if n in D else '' for n in names])

    add('聚合 bar 总数', lambda d: d['bars'])
    add('每只 bar 中位（根）', lambda d: d['bars_med'])
    add('partial bar（条）', lambda d: d['partial'])
    add('小波段 已死 / 活', lambda d: '%d / %d' % (d['small']['dead'], d['small']['alive']))
    add('小波段 只数 中位 / P90', lambda d: '%s / %s' % (d['small']['n']['med'], d['small']['n']['p90']))
    add('小波段 ≥8 占比（%）', lambda d: d['small']['n']['ge8'])
    add('小波段 寿命中位（根）', lambda d: d['small']['life']['med'])
    add('大波段 已死 / 活', lambda d: '%d / %d' % (d['big']['dead'], d['big']['alive']))
    add('大波段 只数 中位（UP / DN）', lambda d: '%s / %s' % (d['big']['cnt']['UP']['med'], d['big']['cnt']['DN']['med']))
    add('大波段 只数 P90（UP / DN）', lambda d: '%s / %s' % (d['big']['cnt']['UP']['p90'], d['big']['cnt']['DN']['p90']))
    add('大波段 ≥8 占比（UP / DN）', lambda d: '%s / %s' % (d['big']['cnt']['UP']['ge8'], d['big']['cnt']['DN']['ge8']))
    add('大波段 寿命中位（根）', lambda d: d['big']['life']['med'])
    add('大波段 接管占比（%）', lambda d: d['big']['by_kill_share'])
    add('P90/中位 小波段', lambda d: round(1.0 * d['small']['n']['p90'] / d['small']['n']['med'], 2)
        if d['small']['n']['med'] else None)
    add('P90/中位 大波段 UP', lambda d: round(1.0 * d['big']['cnt']['UP']['p90'] / d['big']['cnt']['UP']['med'], 2)
        if d['big']['cnt']['UP']['med'] else None)
    add('四格 同向 / 小逆大（%）', lambda d: '%.2f / %.2f' % (d['rel']['同向'][1], d['rel']['小逆大'][1]))
    add('四格 小空大在 / 都空（%）', lambda d: '%.2f / %.2f' % (d['rel']['小空大在'][1], d['rel']['都空'][1]))
    add('四格 小在大空（根，应 0）', lambda d: d['rel']['小在大空'][0])
    add('大波段三态 进/守已抬/等（%）',
        lambda d: '%.2f / %.2f / %.2f' % (d['phase_big']['进'][1], d['phase_big']['守已抬'][1], d['phase_big']['等'][1]))
    add('小波段三态 进/守已抬/等（%）',
        lambda d: '%.2f / %.2f / %.2f' % (d['phase_small']['进'][1], d['phase_small']['守已抬'][1],
                                          d['phase_small']['等'][1]))
    add('同向里没过前高（%）', lambda d: d['below'].get('没过大波段前高', [0, None])[1])
    for h in HZ:
        add('小波段出生 → %d 个交易日内死（折算 %s 根，%%）' % (h, D[names[0]]['nk'][str(h)] if names else ''),
            lambda d, h=h: d['event']['small_born_%d' % h]['rate'])
    for h in HZ:
        add('大波段死亡 → %d 个交易日内新大波段（%%）' % h,
            lambda d, h=h: d['event']['big_dead_%d' % h]['rate'])
    add('新大波段同向（5 日 / 60 日等效窗口，%）',
        lambda d: '%s / %s' % (d['event']['big_dead_5']['same'], d['event']['big_dead_60']['same']))

    with open(os.path.join(OUT, 'compare.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['口径'] + ['%s（%s）' % (n, D[n]['label']) for n in names])
        w.writerows(rows)
    summary = dict(window=dict(start='上市首根', end='2026-11-27', event_start=START),
                   nk={n: D[n]['nk'] for n in names},
                   modes={n: D[n] for n in names},
                   compare=[[r[0]] + r[1:] for r in rows])
    json.dump(summary, open(os.path.join(OUT, 'summary.json'), 'w'), ensure_ascii=False, indent=1)
    # 判定（阈值见计划 §1）
    if base:
        print('== 判定（阈值：形状 |ΔP90/中位| ≤0.10；四格 ≤3pp；事件率 ≤5pp）')
        for n in names:
            d = D[n]
            print('  %-5s 小 P90/中位 %s vs %s；大 UP %s vs %s；四格同向 %s vs %s'
                  % (n, round(1.0 * d['small']['n']['p90'] / d['small']['n']['med'], 2),
                     round(1.0 * base['small']['n']['p90'] / base['small']['n']['med'], 2),
                     round(1.0 * d['big']['cnt']['UP']['p90'] / d['big']['cnt']['UP']['med'], 2),
                     round(1.0 * base['big']['cnt']['UP']['p90'] / base['big']['cnt']['UP']['med'], 2),
                     d['rel']['同向'][1], base['rel']['同向'][1]))
    print('->', os.path.join(OUT, 'summary.json'), '| compare.csv')


def main():
    args = sys.argv[1:]
    if not args:
        print('用法：python lab\\scale_invariance.py 1 | 2 3 5 week | merge')
        return
    if args[0] == 'merge':
        merge()
        return
    for name in args:
        key = name if name in MODES else {'1': 'k1', '2': 'k2', '3': 'k3', '5': 'k5', 'w': 'week'}.get(name, name)
        run_mode(key, read_bars(LIMIT))


if __name__ == '__main__':
    main()
