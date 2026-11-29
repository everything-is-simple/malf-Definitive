# -*- coding: utf-8 -*-
"""V-04b：池子按"当前总市值"静态三分，看分位读数能不能跨市值层引用。

数据来源：通达信 tdx_screener 返回的"最新总市值(元)，口径 2026.11.27"，
按市值区间分 5 段各取 100 条，共 500 只（样本池，非全市场成分池）。
口径限制：用**今日**市值给**全历史**分层 → 存在前视偏差（今日的小票，早年可能是大票），
故本轮只能算"一次粗略对照"，不做正式结论。

做法：
  ① 500 只按当前总市值在样本内三分（低 / 中 / 高），每只票固定一个层；
  ② 只对这 500 只重跑引擎，按"票所属层"归档全部波段与逐日四格；
  ③ 层内建分位池，与"样本全池"和"全市场基线"两个参照对照。

判据（沿用 V-04 口径，跑前定死）：只数 P90 相对差 ≤10%、四格 ≤3pp → 视为可跨层引用；
但先要看"样本池 vs 全市场"这一列的漂移有多大，超过判据时任何层间差异都不可解释。

用法：python lab/market_cap_strata.py [pass1|pass2|merge]
产物：data/processed/history/market_cap_strata/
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

from malf.core import small_run, small_waves, big_run, big_snaps, _px, layer_relation

BARS = os.environ.get('MALF_BARS') or os.path.join(ROOT, 'data', 'raw', 'history', 'bars_all_history.csv')
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'market_cap_strata')
CAPS = os.path.join(OUT, 'caps.csv')
TIERS = os.path.join(OUT, 'tiers.json')
HZ = (5, 20)
START = '2005-01-04'
SUF = {'0': '', '1': '.SH', '2': '.BJ'}   # 行情表口径：深市裸码、沪市 .SH、北交所 .BJ


class Stat:
    def __init__(self):
        self.symbols = self.bars = 0
        self.small_dead = self.small_alive = 0
        self.n_small = array.array('i')
        self.life_small = array.array('i')
        self.cnt_up = array.array('i')
        self.cnt_dn = array.array('i')
        self.life_big = array.array('i')
        self.big_dead = 0
        self.by_kill = 0
        self.rel = collections.Counter()
        self.ev = {}


def q(a, p):
    if not len(a):
        return None
    v = sorted(a)
    return v[min(len(v) - 1, int(p * len(a)))]


def med(a):
    return statistics.median(a) if len(a) else None


def read_bars(keep=None):
    cur_sym, cur = None, []
    with open(BARS, encoding='utf-8') as fh:
        for row in csv.DictReader(fh):
            s = row['symbol']
            if s != cur_sym:
                if cur_sym is not None and (keep is None or cur_sym in keep):
                    yield cur_sym, cur
                cur_sym, cur = s, []
            cur.append((row['date'], float(row['open']), float(row['high']),
                        float(row['low']), float(row['close'])))
        if cur_sym is not None and (keep is None or cur_sym in keep):
            yield cur_sym, cur


def pass1():
    """把 500 只样本按当前总市值三分。"""
    os.makedirs(OUT, exist_ok=True)
    rows = []
    with open(CAPS, encoding='utf-8-sig') as fh:
        for r in csv.DictReader(fh):
            sym = r['code'] + SUF.get(r['market'], '')
            rows.append(dict(sym=sym, code=r['code'], name=r['name'], cap=int(r['cap_yuan'])))
    rows.sort(key=lambda d: -d['cap'])
    n = len(rows)
    i1, i2 = int(n / 3), int(2 * n / 3)
    up_cut, dn_cut = rows[i1]['cap'], rows[i2]['cap']   # 上三分 / 下三分切点
    tiers = {}
    for d in rows:
        d['tier'] = 1 if d['cap'] > up_cut else 2 if d['cap'] > dn_cut else 3
        tiers[d['sym']] = d['tier']
        d['cut_note'] = ''
    a, b = up_cut, dn_cut
    bounds = {1: [rows[0]['cap'], rows[i1]['cap']],
              2: [rows[i1 + 1]['cap'], rows[i2]['cap']],
              3: [rows[i2 + 1]['cap'], rows[-1]['cap']]}
    json.dump(dict(n=n, cut=[a, b], bounds=bounds, tiers=tiers, samples=rows),
              open(TIERS, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    for t in (1, 2, 3):
        lst = [d for d in rows if d['tier'] == t]
        print('层%d %d 只｜市值 %.1f 亿 ~ %.1f 亿｜中位 %.1f 亿'
              % (t, len(lst), bounds[t][0] / 1e8, bounds[t][1] / 1e8,
                 med([d['cap'] for d in lst]) / 1e8))
    print('三分切点：%.1f 亿 / %.1f 亿' % (a / 1e8, b / 1e8))


def pass2():
    T = json.load(open(TIERS, encoding='utf-8'))
    tiers = T['tiers']
    tag = ''
    if os.environ.get('MALF_SPLIT') == 'random':
        # 对照组：同一批 500 只随机三分，量出"抽样噪声底"（P90 这种尾部读数在层间的自然抖动）
        import random
        rnd = random.Random(20261129)
        syms = sorted(tiers)
        rnd.shuffle(syms)
        k3 = len(syms) // 3
        tiers = {}
        for i, s in enumerate(syms):
            tiers[s] = 1 if i < k3 else 2 if i < 2 * k3 else 3
        tag = '_random'
    S = {1: Stat(), 2: Stat(), 3: Stat(), 'all': Stat()}
    for st in S.values():
        for fam in ('small_born', 'big_dead'):
            for h in HZ:
                st.ev[(fam, h)] = dict(n=0, hit=0)
    seen = set()
    t0 = time.time()
    for k, (sym, bars) in enumerate(read_bars(keep=set(tiers)), 1):
        n = len(bars)
        if n < 2:
            continue
        t = tiers[sym]
        seen.add(sym)
        H = [_px(b[2]) for b in bars]
        L = [_px(b[3]) for b in bars]
        ev, snaps_s = small_run(bars)
        SW = small_waves(ev)
        bigs, alive = big_run(H, L, SW)
        snaps_b = big_snaps(H, L, bigs, alive)
        allb = bigs + ([alive] if alive is not None else [])
        allb.sort(key=lambda w: w['since'])
        bb = [w['since'] for w in allb]

        def bump(st, kind, w, i0):
            if kind == 'small':
                if w['d'] is None:
                    st.small_alive += 1
                else:
                    st.small_dead += 1
                    st.n_small.append(w['n'])
                    st.life_small.append(w['d'] - w['b'])
            else:
                st.big_dead += 1
                if w['by_kill']:
                    st.by_kill += 1
                (st.cnt_up if w['dir'] == 'UP' else st.cnt_dn).append(w['cnt'])
                st.life_big.append(w['d'] - w['b'])
            anchor = i0 if kind == 'small' else w.get('d')
            if anchor is None or bars[anchor][0] < START or n < 60:
                return
            for h in HZ:
                if anchor + h >= n:
                    continue
                if kind == 'small':
                    acc = st.ev[('small_born', h)]
                    acc['n'] += 1
                    if w['d'] is not None and w['d'] - anchor <= h:
                        acc['hit'] += 1
                else:
                    j = bisect.bisect_left(bb, anchor)
                    if j < len(bb) and allb[j] is w:
                        j += 1
                    acc = st.ev[('big_dead', h)]
                    acc['n'] += 1
                    if j < len(bb) and bb[j] - anchor <= h:
                        acc['hit'] += 1

        for w in SW:
            bump(S['all'], 'small', w, w['b'])
            bump(S[t], 'small', w, w['b'])
        for w in bigs:
            bump(S['all'], 'big', w, w['b'])
            bump(S[t], 'big', w, w['b'])
        for i in range(len(snaps_s)):
            r = layer_relation(snaps_s[i], snaps_b[i])['rel']
            S['all'].rel[r] += 1
            S[t].rel[r] += 1
            S['all'].bars += 1
            S[t].bars += 1
        S['all'].symbols += 1
        S[t].symbols += 1
        if k % 100 == 0:
            print('  pass2 %d 只，%.0fs' % (k, time.time() - t0), flush=True)

    missing = sorted(set(tiers) - seen)
    for t in (1, 2, 3, 'all'):
        d = S[t]
        json.dump(dict(
            tier=t, symbols=d.symbols, bars=d.bars, missing=len(missing),
            small=dict(dead=d.small_dead, alive=d.small_alive, med=med(d.n_small),
                       p10=q(d.n_small, .1), p25=q(d.n_small, .25), p50=q(d.n_small, .5),
                       p75=q(d.n_small, .75), p90=q(d.n_small, .9), life_med=med(d.life_small)),
            big=dict(dead=d.big_dead,
                     by_kill=round(100.0 * d.by_kill / d.big_dead, 1) if d.big_dead else None,
                     up=dict(med=med(d.cnt_up), p90=q(d.cnt_up, .9)),
                     dn=dict(med=med(d.cnt_dn), p90=q(d.cnt_dn, .9)),
                     life_med=med(d.life_big)),
            rel={k2: round(100.0 * v / max(1, sum(d.rel.values())), 2) for k2, v in d.rel.items()},
            event={fam + '_' + str(h): dict(n=d.ev[(fam, h)]['n'],
                                            rate=round(100.0 * d.ev[(fam, h)]['hit'] / d.ev[(fam, h)]['n'], 1)
                                            if d.ev[(fam, h)]['n'] else None)
                   for fam in ('small_born', 'big_dead') for h in HZ},
            seconds=round(time.time() - t0, 1)),
            open(os.path.join(OUT, 'tier_%s%s.json' % (t, tag)), 'w'), ensure_ascii=False, indent=1)
        print('tier %s｜%d 只｜小 %d 死（P50 %s / P90 %s）｜大 %d 死（UP P50 %s / P90 %s，接管 %s%%）｜同向 %s%%'
              % (t, d.symbols, d.small_dead, med(d.n_small), q(d.n_small, .9), d.big_dead,
                 med(d.cnt_up), q(d.cnt_up, .9),
                 round(100.0 * d.by_kill / d.big_dead, 1) if d.big_dead else None,
                 round(100.0 * d.rel['same'] / max(1, sum(d.rel.values())), 2)), flush=True)
    if missing:
        print('行情表里没找到的样本 %d 只：%s' % (len(missing), ','.join(missing[:20])), flush=True)


def merge():
    D = {t: json.load(open(os.path.join(OUT, 'tier_%s.json' % t), encoding='utf-8'))
         for t in ('1', '2', '3', 'all')}
    R = {}
    if os.path.exists(os.path.join(OUT, 'tier_all_random.json')):
        R = {t: json.load(open(os.path.join(OUT, 'tier_%s_random.json' % t), encoding='utf-8'))
             for t in ('1', '2', '3', 'all')}
    base_full = json.load(open(os.path.join(ROOT, 'data', 'processed', 'history', 'pool_strata',
                                            'tier_all.json'), encoding='utf-8'))
    names = {'1': '大市值', '2': '中市值', '3': '小市值', 'all': '样本全池'}

    def build(D, ref):
        rows = []

        def add(metric, fn):
            rows.append([metric] + [fn(D[t]) for t in ('1', '2', '3', 'all')] + [fn(base_full)])

        add('只数', lambda d: d['symbols'])
        add('K 线根数', lambda d: d['bars'])
        add('小波段 已死 / 活', lambda d: '%d / %d' % (d['small']['dead'], d['small']['alive']))
        add('小波段 只数 P50 / P90', lambda d: '%s / %s' % (d['small']['p50'], d['small']['p90']))
        add('小波段 只数 P90 相对样本全池',
            lambda d: '%+.1f%%' % (100.0 * (d['small']['p90'] / ref['small']['p90'] - 1)))
        add('大波段 只数 UP P50 / P90', lambda d: '%s / %s' % (d['big']['up']['med'], d['big']['up']['p90']))
        add('大波段 只数 P90 相对样本全池',
            lambda d: '%+.1f%%' % (100.0 * (d['big']['up']['p90'] / ref['big']['up']['p90'] - 1)))
        add('小波段 寿命中位（根）', lambda d: d['small']['life_med'])
        add('大波段 寿命中位（根）', lambda d: d['big']['life_med'])
        add('接管占比（%）', lambda d: d['big']['by_kill'])
        add('四格 同向（%）', lambda d: d['rel'].get('same'))
        add('四格 小逆大 / 小空大在 / 都空 / 小在大空（%）',
            lambda d: '%.2f / %.2f / %.2f / %.2f' % (d['rel'].get('counter', 0), d['rel'].get('small_gap', 0),
                                                     d['rel'].get('none', 0), d['rel'].get('small_only', 0)))
        for fam, h in (('big_dead', 5), ('big_dead', 20), ('small_born', 5), ('small_born', 20)):
            add('%s %d 根内（%%）' % ('大死→新' if fam == 'big_dead' else '小生→死', h),
                lambda d, fam=fam, h=h: (d['event'].get('%s_%d' % (fam, h)) or {}).get('rate'))
        return rows

    def spread(D, path):
        vals = []
        for t in ('1', '2', '3'):
            cur = D[t]
            for p in path:
                cur = cur[p]
            vals.append(cur)
        return round(100.0 * (max(vals) / min(vals) - 1), 1)

    rows = build(D, D['all'])
    rows.append(['大波段 只数 P90 层间极差（市值层）', '%+.1f%%' % spread(D, ('big', 'up', 'p90'))])
    rows.append(['四格 同向 层间极差（pp）',
                 '%.2f' % (max(D[t]['rel']['same'] for t in ('1', '2', '3'))
                           - min(D[t]['rel']['same'] for t in ('1', '2', '3')))])

    with open(os.path.join(OUT, 'compare.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['口径', names['1'], names['2'], names['3'], names['all'], '全市场基线(5,913只)'])
        w.writerows(rows)

    out = dict(tiers=D, baseline_full=base_full, compare=rows)
    print('\n'.join(' | '.join(str(x) for x in r) for r in rows))

    if R:
        rows_r = build(R, R['all'])
        rows_r.append(['大波段 只数 P90 层间极差（随机对照）', '%+.1f%%' % spread(R, ('big', 'up', 'p90'))])
        same_r = [R[t]['rel']['same'] for t in ('1', '2', '3')]
        rows_r.append(['四格 同向 层间极差（随机对照）', '%.2f' % (max(same_r) - min(same_r))])
        with open(os.path.join(OUT, 'compare_random.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
            w = csv.writer(fh)
            w.writerow(['口径', '随机L(166)', '随机M(166)', '随机H(167)', '样本全池'])
            w.writerows(rows_r)
        out['random'] = rows_r
        print('\n【随机三分对照组（同一批 500 只打乱后三分，量抽样噪声底）】')
        print('\n'.join(' | '.join(str(x) for x in r) for r in rows_r))

    json.dump(out, open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('->', os.path.join(OUT, 'summary.json'))


if __name__ == '__main__':
    a = sys.argv[1:] or ['pass1']
    if a[0] == 'pass1':
        pass1()
    elif a[0] == 'pass2':
        pass2()
    elif a[0] == 'merge':
        merge()
