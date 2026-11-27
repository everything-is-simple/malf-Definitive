# -*- coding: utf-8 -*-
"""【推演，不是规则】若小波段的未推进时长在「同向重生」时接着数（候选乙），波及多大（2026-11-27）。

候选乙的口径（只在这里假设，引擎没改）：
  同向重生的小波段，未推进时长不从 0 起，接着前一条同向小波段的读数往下数；
  这条小波段的最高价高过前一条同向小波段的顶那根才归 0（前顶 = 上一条同向小波段，同八步细则③）。
  高过前顶之前，自己的新高不归 0；高过之后，照自己的新高归 0。反向重生照旧从 0 起。
  只数不变（仍出生记第 1 只）。自检：接着数的读数处处不小于现在的读数。
算五本账：
  1 哪些小波段的读数会变；2 活着的时候读数的分布；3 临终未推进（停滞分位的池子）；
  4 停滞分位（扩展窗 + 全历史池）各有多少采样点的分位会变；5 和大波段的读数有多重复。
用法：python lab/whatif_continue_span.py data/raw/bars_all.csv
产物：data/processed/whatif_continue_span/<行情文件名>.json
"""
import csv
import json
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
from malf.core import small_run, small_waves, big_run, big_snaps, _px  # noqa: E402
from malf.percentile import ExpandingPool, pct  # noqa: E402

BARS = sys.argv[1]
OUT_DIR = os.path.join(ROOT, 'data', 'processed', 'whatif_continue_span')


def q(v, p):
    v = sorted(v)
    return v[min(int(p * len(v)), len(v) - 1)]


def share(v, lo):
    return round(100.0 * sum(1 for x in v if x >= lo) / max(1, len(v)), 2)


rows = defaultdict(list)
for x in csv.DictReader(open(BARS, encoding='utf-8')):
    rows[x['symbol']].append((x['date'], float(x['open']), float(x['high']), float(x['low']), float(x['close'])))
for k in rows:
    rows[k].sort(key=lambda t: t[0])


def continue_clock(H, L, SW, ss, n):
    """每个小波段：活着的各根在候选乙口径下的读数 {i: 值}。"""
    what = [None] * len(SW)
    k = 0
    while k < len(SW):
        e = k
        while e + 1 < len(SW) and SW[e + 1]['dir'] == SW[k]['dir']:
            e += 1
        last_reset = prev_ext = None
        for t in range(k, e + 1):
            w = SW[t]
            u = w['dir'] == 'UP'
            P = H if u else L
            b = w['b']
            end = w['d'] if w['d'] is not None else n - 1
            vals = {}
            passed = False                           # 本波段是否已经高过前顶
            for i in range(b, end + 1):
                if ss[i] is None:
                    continue
                if t == k or passed:                # 链的第一条、以及高过前顶之后：照自己的新高归 0
                    if ss[i]['no_new_span'] == 0:
                        last_reset = i
                elif (P[i] > prev_ext) if u else (P[i] < prev_ext):
                    last_reset = i
                    passed = True
                vals[i] = i - last_reset
            what[t] = vals
            prev_ext = (max if u else min)(P[b:end + 1])
        k = e + 1
    return what


waves = later = changed_waves = 0
alive_bars = alive_changed = 0
dead = []                                   # dict(dd, dir, final_span, fs_what)
samp = []                                  # (date, sym, i, dir, own, what, big)
birth_what, birth_changed = [], 0
for s in sorted(rows):
    bars = rows[s]
    n = len(bars)
    H = [_px(b[2]) for b in bars]
    L = [_px(b[3]) for b in bars]
    ev, ss = small_run(bars)
    SW = small_waves(ev)
    bigs, alive = big_run(H, L, SW)
    bs = big_snaps(H, L, bigs, alive)
    what = continue_clock(H, L, SW, ss, n)
    for t, w in enumerate(SW):
        waves += 1
        b, d = w['b'], w['d']
        end = d if d is not None else n - 1
        A = [i for i in range(b, end + 1) if ss[i] is not None]
        ch = sum(1 for i in A if what[t][i] != ss[i]['no_new_span'])
        alive_bars += len(A)
        alive_changed += ch
        changed_waves += (ch > 0)
        if t > 0 and SW[t - 1]['dir'] == w['dir']:
            later += 1
            birth_what.append(what[t][b])
            birth_changed += (what[t][b] != 0)
        if d is not None:
            dead.append(dict(dd=bars[d][0], dir=w['dir'], final_span=w['final_span'],
                             fs_what=(what[t][d - 1] if d - 1 >= b else 0)))
        for i in A:
            if i % 60 == 0:
                samp.append((bars[i][0], s, i, w['dir'], ss[i]['no_new_span'], what[t][i],
                             bs[i]['no_new_span'] if bs[i] is not None else None))

samp.sort(key=lambda x: (x[0], x[1], x[2]))
pool_now = ExpandingPool([dict(d, fs=d['final_span']) for d in dead], 'fs')
pool_what = ExpandingPool([dict(d, fs=d['fs_what']) for d in dead], 'fs')
in_now = {d: sorted(x['final_span'] for x in dead if x['dir'] == d) for d in ('UP', 'DN')}
in_what = {d: sorted(x['fs_what'] for x in dead if x['dir'] == d) for d in ('UP', 'DN')}
exp_differ = exp_both = in_differ = 0
exp_now, exp_what, in_now_v, in_what_v = [], [], [], []
own_v, what_v, big_v = [], [], []
for date, s, i, dr, own, wh, bg in samp:
    own_v.append(own)
    what_v.append(wh)
    if bg is not None:
        big_v.append(bg)
    a = pct(pool_now.before(date, dr)[1], own)
    b = pct(pool_what.before(date, dr)[1], wh)
    if a is not None and b is not None:
        exp_both += 1
        exp_differ += (a != b)
        exp_now.append(a)
        exp_what.append(b)
    a2, b2 = pct(in_now[dr], own), pct(in_what[dr], wh)
    in_differ += (a2 != b2)
    in_now_v.append(a2)
    in_what_v.append(b2)

fs_now = [d['final_span'] for d in dead]
fs_what = [d['fs_what'] for d in dead]
pairs = list(zip(own_v, what_v, big_v))
neg = sum(1 for o, w_, _ in pairs if w_ < o)
assert neg == 0, '接着数的读数小于现在的读数：%d 处' % neg
R = dict(
    file=os.path.basename(BARS), symbols=len(rows),
    waves=waves, later_waves=later, changed_waves=changed_waves,
    alive_bars=alive_bars, alive_changed=alive_changed,
    sampled=len(samp), sampled_changed=sum(1 for o, w_, _ in pairs if o != w_),
    read_now=dict(med=q(own_v, .5), p90=q(own_v, .9), ge5=share(own_v, 5), ge10=share(own_v, 10), ge20=share(own_v, 20)),
    read_what=dict(med=q(what_v, .5), p90=q(what_v, .9), ge5=share(what_v, 5), ge10=share(what_v, 10), ge20=share(what_v, 20)),
    dead=len(dead),
    final_now=dict(med=q(fs_now, .5), p90=q(fs_now, .9), ge10=share(fs_now, 10), ge20=share(fs_now, 20)),
    final_what=dict(med=q(fs_what, .5), p90=q(fs_what, .9), ge10=share(fs_what, 10), ge20=share(fs_what, 20)),
    final_changed=sum(1 for a, b in zip(fs_now, fs_what) if a != b),
    birth_med=q(birth_what, .5), birth_p90=q(birth_what, .9), birth_changed=birth_changed,
    exp_both=exp_both, exp_differ=exp_differ,
    exp_now=dict(ge9=share(exp_now, .9), eq1=share(exp_now, 1.0)),
    exp_what=dict(ge9=share(exp_what, .9), eq1=share(exp_what, 1.0)),
    in_differ=in_differ,
    in_now=dict(ge9=share(in_now_v, .9), eq1=share(in_now_v, 1.0)),
    in_what=dict(ge9=share(in_what_v, .9), eq1=share(in_what_v, 1.0)),
    big_n=len(big_v),
    close_now=sum(1 for o, _, g in pairs if g is not None and abs(o - g) <= 2),
    close_what=sum(1 for _, w_, g in pairs if g is not None and abs(w_ - g) <= 2),
    both10_now=sum(1 for o, _, g in pairs if g is not None and o >= 10 and g >= 10),
    both10_what=sum(1 for _, w_, g in pairs if g is not None and w_ >= 10 and g >= 10),
)
os.makedirs(OUT_DIR, exist_ok=True)
json.dump(R, open(os.path.join(OUT_DIR, os.path.basename(BARS) + '.json'), 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)

pc = lambda a, b: round(100.0 * a / max(1, b), 2)
print('文件 %s：%d 只，已死小波段 %d 条，采样点 %d 个' % (R['file'], R['symbols'], R['dead'], R['sampled']))
print('1 读数会变的小波段 %d 条 = %.1f%%（同向重生的 %d 条里 %d 条真变了，其余出生就高过前顶）' % (
    changed_waves, pc(changed_waves, waves), later, changed_waves))
print('  活着的 bar 里读数变了 %d / %d = %.2f%%；采样点里变了 %.2f%%' % (alive_changed, alive_bars, pc(alive_changed, alive_bars), pc(R['sampled_changed'], R['sampled'])))
print('  同向重生那根的读数：现在 0；接着数 中位 %d P90 %d；不是 0 的 %d 条 = %.1f%%' % (R['birth_med'], R['birth_p90'], birth_changed, pc(birth_changed, later)))
for nm, d in (('现在', R['read_now']), ('接着数', R['read_what'])):
    print('2 采样点读数（%s）：中位 %d P90 %d；>=5 根 %.1f%%；>=10 根 %.1f%%；>=20 根 %.1f%%' % (nm, d['med'], d['p90'], d['ge5'], d['ge10'], d['ge20']))
print('3 临终未推进（池子里的数）')
print('  现在  中位 %d P90 %d；>=10 根 %.1f%%；>=20 根 %.1f%%' % (R['final_now']['med'], R['final_now']['p90'], R['final_now']['ge10'], R['final_now']['ge20']))
print('  接着数 中位 %d P90 %d；>=10 根 %.1f%%；>=20 根 %.1f%%；会变的 %d 条 = %.1f%%' % (
    R['final_what']['med'], R['final_what']['p90'], R['final_what']['ge10'], R['final_what']['ge20'], R['final_changed'], pc(R['final_changed'], R['dead'])))
print('4 停滞分位')
print('  扩展窗：有池的采样点 %d，分位会变 %d = %.2f%%；>=0.9 现在 %.1f%% → 接着数 %.1f%%；=1 现在 %.2f%% → %.2f%%' % (
    exp_both, exp_differ, pc(exp_differ, exp_both), R['exp_now']['ge9'], R['exp_what']['ge9'], R['exp_now']['eq1'], R['exp_what']['eq1']))
print('  全历史池：分位会变 %.2f%%；>=0.9 现在 %.1f%% → %.1f%%' % (pc(in_differ, len(samp)), R['in_now']['ge9'], R['in_what']['ge9']))
print('5 和大波段的读数（小、大都活着的采样点 %d 个）' % R['big_n'])
print('  相差不超过 2 根：现在 %.1f%% → 接着数 %.1f%%；两层都 >=10 根：现在 %.1f%% → %.1f%%' % (
    pc(R['close_now'], R['big_n']), pc(R['close_what'], R['big_n']), pc(R['both10_now'], R['big_n']), pc(R['both10_what'], R['big_n'])))
