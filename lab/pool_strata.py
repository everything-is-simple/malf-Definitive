# -*- coding: utf-8 -*-
"""V-04（波动率部分）：池子按"当年波动率"三分，看分位读数能不能跨池引用。

为什么只做波动率层：市值层需要"股本 / 总市值"序列，本机行情表只有 OHLC、没有股本，
MCP 侧的市值只在"当前快照"，不支持 22 个历史截面（要按票逐只取 5,913 × 22 次）。
故本轮先做能真历史复算的波动率层；市值层单列为 V-04b，等数据源定下来再做。

做法：
  ① 逐年、逐票算年化波动率（日对数收益标准差 × √252，年内至少 120 根才计）；
  ② 每年按截面三分（低 / 中 / 高），每只票每年一个层；
  ③ 重跑引擎，只把结果按"出生年的层"归档；
  ④ 每层各建各的分位池，与全池对照：只数分位、寿命、四格、接管、事件。

判据（跑前定死）：只数 P90 相对差 ≤10%、四格 ≤3pp → 视为"可跨池引用"；破任一 → 必须分层。

用法：python lab/pool_strata.py [pass1|pass2|merge]
产物：data/processed/history/pool_strata/
"""
import array
import bisect
import collections
import csv
import json
import math
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')

from malf.core import small_run, small_waves, big_run, big_snaps, big_final_span, _px, layer_relation

BARS = os.environ.get('MALF_BARS') or os.path.join(ROOT, 'data', 'raw', 'history', 'bars_all_history.csv')
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'pool_strata')
VOL = os.path.join(OUT, 'vol_by_symbol_year.json')
TIERS = os.path.join(OUT, 'tiers.json')
HZ = (5, 20)
MIN_BARS = 120
START = '2005-01-04'


class Stat:
    def __init__(self):
        self.symbols = self.bars = 0
        self.small_dead = self.small_alive = 0
        self.n_small = array.array('i')
        self.life_small = array.array('i')
        self.cnt_up = array.array('i')
        self.cnt_dn = array.array('i')
        self.life_big = array.array('i')
        self.big_dead = self.big_alive = self.by_kill = 0
        self.rel = collections.Counter()
        self.ev = {}


def q(a, p):
    if not len(a):
        return None
    v = sorted(a)
    return v[min(len(v) - 1, int(p * len(a)))]


def med(a):
    return statistics.median(a) if len(a) else None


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


def pass1():
    """逐年逐票算年化波动。"""
    os.makedirs(OUT, exist_ok=True)
    vol = {}
    t0 = time.time()
    for k, (sym, bars) in enumerate(read_bars(), 1):
        cur_y, rets, cnt = None, [], 0
        prev = None
        for b in bars:
            y = b[0][:4]
            if y != cur_y:
                if cur_y is not None and cnt >= 2:
                    vol.setdefault(sym, {})[cur_y] = round(100 * math.sqrt(sum(r * r for r in rets) / len(rets) * 252), 2)
                cur_y, rets, cnt, prev = y, [], 0, None
            c = b[4]
            if prev and prev > 0 and c > 0:
                rets.append(math.log(c / prev))
            prev = c
            cnt += 1
        if cur_y is not None and cnt >= 2:
            vol.setdefault(sym, {})[cur_y] = round(100 * math.sqrt(sum(r * r for r in rets) / len(rets) * 252), 2)
        if k % 500 == 0:
            print('  pass1 %d 只，%.0fs' % (k, time.time() - t0), flush=True)
    json.dump(vol, open(VOL, 'w'), ensure_ascii=False)
    # 每年三分
    by_year = collections.defaultdict(list)
    for sym, d in vol.items():
        for y, v in d.items():
            by_year[y].append((v, sym))
    tiers = {}
    cut = {}
    for y, lst in by_year.items():
        lst.sort()
        n = len(lst)
        if n < MIN_BARS:
            continue
        a, b = lst[int(n / 3)][0], lst[int(2 * n / 3)][0]
        cut[y] = [a, b, n]
        for v, sym in lst:
            tiers.setdefault(sym, {})[y] = 1 if v <= a else 2 if v <= b else 3
    json.dump(dict(tiers=tiers, cut=cut), open(TIERS, 'w'), ensure_ascii=False)
    print('pass1 完成：%d 只，%d 年，%.0fs' % (len(vol), len(cut), time.time() - t0), flush=True)


def pass2():
    """重跑引擎，按出生年的层归档。"""
    T = json.load(open(TIERS, encoding='utf-8'))
    tiers, cut = T['tiers'], T['cut']
    S = {1: Stat(), 2: Stat(), 3: Stat(), 'all': Stat()}
    for st in S.values():
        for fam in ('small_born', 'big_dead'):
            for h in HZ:
                st.ev[(fam, h)] = dict(n=0, hit=0)
    t0 = time.time()

    for k, (sym, bars) in enumerate(read_bars(), 1):
        n = len(bars)
        if n < 2:
            continue
        ty = tiers.get(sym, {})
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
                if w['d'] is not None:
                    st.big_dead += 1
                    if w['by_kill']:
                        st.by_kill += 1
                    (st.cnt_up if w['dir'] == 'UP' else st.cnt_dn).append(w['cnt'])
                    st.life_big.append(w['d'] - w['b'])
                else:
                    st.big_alive += 1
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
            i0 = w['b']
            t = ty.get(bars[i0][0][:4])
            bump(S['all'], 'small', w, i0)
            if t:
                bump(S[t], 'small', w, i0)
        for w in bigs:
            i0 = w['b']
            t = ty.get(bars[i0][0][:4])
            bump(S['all'], 'big', w, i0)
            if t:
                bump(S[t], 'big', w, i0)
        years = [b[0][:4] for b in bars]
        S['all'].symbols += 1
        for i in range(len(snaps_s)):
            r = layer_relation(snaps_s[i], snaps_b[i])
            S['all'].rel[r['rel']] += 1
            S['all'].bars += 1
            t = ty.get(years[i])
            if t:
                S[t].rel[r['rel']] += 1
                S[t].bars += 1
                S[t].symbols += 1
        if k % 500 == 0:
            print('  pass2 %d 只，%.0fs' % (k, time.time() - t0), flush=True)

    for t in (1, 2, 3, 'all'):
        d = S[t]
        json.dump(dict(
            tier=t, cut=cut, symbols=d.symbols, bars=d.bars,
            small=dict(dead=d.small_dead, alive=d.small_alive, med=med(d.n_small), p10=q(d.n_small, .1),
                       p25=q(d.n_small, .25), p50=q(d.n_small, .5), p75=q(d.n_small, .75), p90=q(d.n_small, .9),
                       life_med=med(d.life_small)),
            big=dict(dead=d.big_dead, alive=d.big_alive,
                     by_kill=round(100.0 * d.by_kill / d.big_dead, 1) if d.big_dead else None,
                     up=dict(med=med(d.cnt_up), p90=q(d.cnt_up, .9)),
                     dn=dict(med=med(d.cnt_dn), p90=q(d.cnt_dn, .9)),
                     life_med=med(d.life_big)),
            rel={k2: round(100.0 * v / max(1, sum(d.rel.values())), 2) for k2, v in d.rel.items()},
            event={fam + '_' + str(h): dict(n=d.ev[(fam, h)]['n'],
                                            rate=round(100.0 * d.ev[(fam, h)]['hit'] / d.ev[(fam, h)]['n'], 1)
                                            if d.ev[(fam, h)]['n'] else None) for fam in ('small_born', 'big_dead') for h in HZ},
            seconds=round(time.time() - t0, 1)), open(os.path.join(OUT, 'tier_%s.json' % t), 'w'), ensure_ascii=False, indent=1)
        print('tier %s｜小 %d 死（只数中位 %s / P90 %s）｜大 %d 死（UP 中位 %s / P90 %s，接管 %s%%）｜同向 %s%%'
              % (t, d.small_dead, med(d.n_small), q(d.n_small, .9), d.big_dead,
                 med(d.cnt_up), q(d.cnt_up, .9), round(100.0 * d.by_kill / d.big_dead, 1) if d.big_dead else None,
                 round(100.0 * d.rel['same'] / max(1, sum(d.rel.values())), 2)), flush=True)


def merge():
    D = {}
    for t in ('1', '2', '3', 'all'):
        p = os.path.join(OUT, 'tier_%s.json' % t)
        if os.path.exists(p):
            D[t] = json.load(open(p, encoding='utf-8'))
    base = D.get('all') or D['1']
    rows = []
    names = {'1': '低波', '2': '中波', '3': '高波', 'all': '全池'}

    def add(metric, fn):
        rows.append([metric] + [fn(D[t]) if t in D else '' for t in ('all', '1', '2', '3')])

    add('小波段 已死 / 活', lambda d: '%d / %d' % (d['small']['dead'], d['small']['alive']))
    add('小波段 只数 P10/P50/P90', lambda d: '%s / %s / %s' % (d['small']['p10'], d['small']['p50'], d['small']['p90']))
    add('小波段 只数 P90 相对全池', lambda d: '%+.1f%%' % (100.0 * (d['small']['p90'] / base['small']['p90'] - 1))
        if d['small']['p90'] else None)
    add('大波段 只数 UP 中位 / P90', lambda d: '%s / %s' % (d['big']['up']['med'], d['big']['up']['p90']))
    add('大波段 只数 P90 相对全池', lambda d: '%+.1f%%' % (100.0 * (d['big']['up']['p90'] / base['big']['up']['p90'] - 1))
        if d['big']['up']['p90'] else None)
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

    with open(os.path.join(OUT, 'compare.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['口径'] + [names[t] for t in ('all', '1', '2', '3')])
        w.writerows(rows)
    json.dump(dict(tiers=D, compare=rows), open(os.path.join(OUT, 'summary.json'), 'w'), ensure_ascii=False, indent=1)
    print('\n'.join(' | '.join(str(x) for x in r) for r in rows))
    print('->', os.path.join(OUT, 'summary.json'))


if __name__ == '__main__':
    a = sys.argv[1:] or ['pass1']
    if a[0] == 'pass1':
        pass1()
    elif a[0] == 'pass2':
        pass2()
    elif a[0] == 'merge':
        merge()
