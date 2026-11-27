# -*- coding: utf-8 -*-
"""未编号看图：一段真实日线上，小波段「现在 / 若接着数」和大波段「死亡那根清掉」各是什么样（2026-11-27）。

选段：314 只里第一条满足条件的大波段（上涨、含 3 条以上同向小波段、活 50–80 根、
其中一条同向重生后读数接着数并且后来高过前顶、死亡那根没有被新大波段接管）。
读数：现在 = 引擎快照（malf/core.py，大波段死亡那根已清）；接着数 = 候选乙的推演口径
（与 lab/whatif_continue_span.py 同一写法），不是规则。
用法：python lab/fig_death_bar_continue.py
输出：lab/figs/fig-death-bar-continue.svg
"""
import csv
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
from malf.core import small_run, small_waves, big_run, big_snaps, _px  # noqa: E402

RED, GREEN, BLUE, TEAL, AMBER, INK, MUTE, GRID = '#D93636', '#1F9E55', '#2F7FD6', '#159A72', '#D98A1A', '#222222', '#777777', '#DDDDDD'
FONT = "font-family=\"'Microsoft YaHei','PingFang SC',sans-serif\""


def continue_clock(H, L, SW, ss, n):
    """与 lab/whatif_continue_span.py 同一写法：候选乙口径下每个小波段活着的各根读数。"""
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


rows = defaultdict(list)
for x in csv.DictReader(open(os.path.join(ROOT, 'data', 'raw', 'bars.csv'), encoding='utf-8')):
    rows[x['symbol']].append((x['date'], float(x['open']), float(x['high']), float(x['low']), float(x['close'])))
for k in rows:
    rows[k].sort(key=lambda t: t[0])

pick = None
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
    for bi, w in enumerate(bigs):
        d = w['d']
        if w['dir'] != 'UP' or not (50 <= d - w['b'] + 1 <= 80) or w['nsw'] < 3 or d + 6 >= n:
            continue
        nxt = bigs[bi + 1] if bi + 1 < len(bigs) else alive
        if nxt is not None and nxt['by_kill'] and nxt['since'] == d:
            continue                                   # 死亡那根被新大波段接管，换一段
        hit = None
        for k in w['sw'][1:]:
            vals = what[k]
            if not vals:
                continue
            v = list(vals.values())
            if 8 <= v[0] <= 14 and 0 in v[1:]:
                hit = k
                break
        if hit is not None:
            pick = dict(sym=s, bars=bars, n=n, ev=ev, ss=ss, SW=SW, w=w, bi=bi, bs=bs, what=what, k=hit, d=d)
            break
    if pick:
        break

assert pick, '没找到合适的段'
sym, bars, ss, SW, w, bs, what = pick['sym'], pick['bars'], pick['ss'], pick['SW'], pick['w'], pick['bs'], pick['what']
a0, a1 = w['b'], pick['d'] + 6                          # 画出来的范围
N = a1 - a0 + 1
k = pick['k']
wk = SW[k]
kprev = k - 1
seg = bars[a0:a1 + 1]
hi = max(b[2] for b in seg)
lo = min(b[3] for b in seg)

W, X0, X1 = 960, 74, 936
BW = (X1 - X0) / N
YA0, YA1, YB0, YB1, YC0, YC1 = 46, 326, 372, 532, 572, 732
cx = lambda i: X0 + (i - a0) * BW + BW / 2
yp = lambda p: YA1 - (p - lo) / (hi - lo) * (YA1 - YA0 - 16) - 8
# 小波段面板的最高值：范围内所有小波段的两种读数
vmax_b = 0
for t, sw in enumerate(SW):
    for i, v in what[t].items():
        if a0 <= i <= a1:
            vmax_b = max(vmax_b, v, ss[i]['no_new_span'])
vcmax = max(bs[i]['no_new_span'] for i in range(a0, a1 + 1) if bs[i] is not None)
yb = lambda v: YB1 - 8 - v / max(1, vmax_b) * (YB1 - YB0 - 24)
yc = lambda v: YC1 - 8 - v / max(1, vcmax) * (YC1 - YC0 - 24)
o = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d 800" width="%d" %s>' % (W, W, FONT)]
o.append('<rect width="%d" height="800" fill="#FFFFFF"/>' % W)
o.append('<text x="20" y="20" font-size="14" font-weight="500" fill="%s">%s　%s 到 %s，%d 根日线。上：K 线；中：小波段多久没新高；下：大波段多久没新高</text>' % (
    INK, sym, bars[a0][0], bars[a1][0], N))


def step(y, vals, color, width, dash=''):
    """阶梯线；读数为空处断开。"""
    pts, run = [], []
    for i in range(a0, a1 + 1):
        v = vals(i)
        if v is None:
            if run:
                pts.append(run)
                run = []
        else:
            run.append('%.1f,%.1f' % (cx(i), y(v)))
    if run:
        pts.append(run)
    return ''.join('<polyline points="%s" fill="none" stroke="%s" stroke-width="%s" stroke-linejoin="round" stroke-linecap="round"%s/>' % (
        ' '.join(r), color, width, (' stroke-dasharray="%s"' % dash) if dash else '') for r in pts)


# ---- 网格与刻度 ----
for yy in (YA1, YB1, YC1):
    o.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="1"/>' % (X0, yy, X1, yy, INK))
for i in range(a0, a1 + 1):
    if (i - a0) % 10 == 0:
        for y0, y1 in ((YA0, YA1), (YB0, YB1), (YC0, YC1)):
            o.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="%s" stroke-width="0.6"/>' % (cx(i), y0, cx(i), y1, GRID))
        o.append('<text x="%.1f" y="%d" font-size="11" fill="%s" text-anchor="middle">%s</text>' % (cx(i), YA1 + 18, MUTE, bars[i][0][5:]))
for p in (lo, hi):
    o.append('<text x="%d" y="%.1f" font-size="11" fill="%s" text-anchor="end">%.2f</text>' % (X0 - 6, yp(p) + 4, MUTE, p))
o.append('<text x="20" y="%d" font-size="13" font-weight="500" fill="%s">上　K 线</text>' % (YA0 - 8, INK))
o.append('<text x="20" y="%d" font-size="13" font-weight="500" fill="%s">中　小波段多久没新高</text>' % (YB0 - 8, INK))
o.append('<text x="20" y="%d" font-size="13" font-weight="500" fill="%s">下　大波段多久没新高</text>' % (YC0 - 8, INK))
o.append('<text x="%d" y="%d" font-size="11" fill="%s" text-anchor="end">%d 根</text>' % (X0 - 6, yb(vmax_b) + 4, MUTE, vmax_b))
o.append('<text x="%d" y="%d" font-size="11" fill="%s" text-anchor="end">%d 根</text>' % (X0 - 6, yc(vcmax) + 4, MUTE, vcmax))
o.append('<text x="%d" y="%d" font-size="11" fill="%s" text-anchor="end">0</text>' % (X0 - 6, YB1 - 4, MUTE))
o.append('<text x="%d" y="%d" font-size="11" fill="%s" text-anchor="end">0</text>' % (X0 - 6, YC1 - 4, MUTE))

# ---- K 线 ----
cw = max(3.0, BW * 0.62)
for i in range(a0, a1 + 1):
    b = bars[i]
    c = RED if b[4] >= b[1] else GREEN
    o.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="1"/>' % (cx(i), yp(b[2]), cx(i), yp(b[3]), c))
    yto, ybo = yp(max(b[1], b[4])), yp(min(b[1], b[4]))
    o.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s"/>' % (cx(i) - cw / 2, yto, cw, max(1.2, ybo - yto), c))

# ---- 前顶参考线（候选乙的归零参照） ----
ext_prev = max(H[SW[kprev]['b']:SW[kprev]['d'] + 1])
j_reset = min(i for i in sorted(what[k]) if what[k][i] == 0 and i > wk['b'])
bfirst = wk['b']
o.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="1.4" stroke-dasharray="5 4"/>' % (
    cx(SW[kprev]['d'] - 1), yp(ext_prev / 100.0), cx(j_reset), yp(ext_prev / 100.0), TEAL))
o.append('<text x="%.1f" y="%.1f" font-size="11" fill="%s" text-anchor="middle">%s</text>' % (
    cx((SW[kprev]['d'] - 1 + j_reset) / 2), yp(ext_prev / 100.0) - 6, TEAL, '前顶（上一条同向小波段的顶）'))

# ---- 小波段：现在 / 接着数 ----
o.append(step(yb, lambda i: ss[i]['no_new_span'] if ss[i] is not None else None, BLUE, 2.4))
o.append(step(yb, lambda i: what[k][i] if (ss[i] is not None and i in what[k]) else None, TEAL, 2.6, '7 5'))
# 其余小波段的接着数读数也画出来，避免绿虚线只覆盖一部分
for t in range(len(SW)):
    if t != k and a0 <= SW[t]['b'] <= a1:
        if t > 0 and SW[t - 1]['dir'] == SW[t]['dir']:
            o.append(step(yb, lambda i, t=t: what[t][i] if (ss[i] is not None and i in what[t]) else None, TEAL, 2.6, '7 5'))

o.append('<circle cx="%.1f" cy="%.1f" r="4" fill="%s"/>' % (cx(wk['b']), yb(what[k][wk['b']]), TEAL))
o.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="0.8" stroke-dasharray="3 3"/>' % (cx(wk['b']), YB0 + 14, cx(wk['b']), yb(what[k][wk['b']]) - 6, TEAL))
o.append('<text x="%.1f" y="%d" font-size="12" font-weight="500" fill="%s" text-anchor="end">%s</text>' % (
    cx(wk['b']) - 6, YB0 + 16, TEAL, '同向重生：现在报 0，接着数报 %d' % what[k][wk['b']]))
o.append('<text x="%.1f" y="%d" font-size="12" font-weight="500" fill="%s">%s</text>' % (cx(j_reset) + 6, YB0 + 16, INK, '高过前顶：两种读法都归 0'))

# ---- 大波段 ----
d = pick['d']
o.append(step(yc, lambda i: bs[i]['no_new_span'] if bs[i] is not None else None, AMBER, 2.4))
lastv = bs[d - 1]['no_new_span']
o.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="%s" stroke-width="1" stroke-dasharray="4 4"/>' % (cx(d), YA0, cx(d), YC1, INK))
o.append('<circle cx="%.1f" cy="%.1f" r="5" fill="#FFFFFF" stroke="%s" stroke-width="2"/>' % (cx(d), yc(lastv), INK))
o.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="2"/>' % (
    cx(d) - 3.5, yc(lastv) - 3.5, cx(d) + 3.5, yc(lastv) + 3.5, INK))
o.append('<text x="%.1f" y="%d" font-size="12" font-weight="500" fill="%s" text-anchor="end">大波段死亡那根：清掉，不报（前一天 %d 根，冻结）</text>' % (cx(d) - 12, YA0 + 12, INK, lastv))
o.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="%s" stroke-width="2" stroke-linecap="round"/>' % (X0 + 4, 770, X0 + 34, 770, BLUE))
o.append('<text x="%d" y="774" font-size="12" fill="%s">小波段现在：自己的新高一出现就归 0</text>' % (X0 + 42, INK))
o.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="%s" stroke-width="2.6" stroke-dasharray="7 5" stroke-linecap="round"/>' % (X0 + 372, 770, X0 + 402, 770, TEAL))
o.append('<text x="%d" y="774" font-size="12" fill="%s">小波段若接着数：高过前顶才归 0</text>' % (X0 + 410, INK))
o.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="2.4" stroke-linecap="round"/>' % (X0 + 672, 770, X0 + 702, 770, AMBER))
o.append('<text x="%d" y="774" font-size="12" fill="%s">大波段：自己的新高归 0，死亡那根不报</text>' % (X0 + 710, INK))

out = os.path.join(ROOT, 'lab', 'figs', 'fig-death-bar-continue.svg')
os.makedirs(os.path.dirname(out), exist_ok=True)
open(out, 'w', encoding='utf-8').write('\n'.join(o) + '\n</svg>\n')
print('选段 %s %s 到 %s：%d 根；大波段 %s 到 %s；同向重生的小波段从第 %d 根起，读数 %d；第 %d 根高过前顶；大波段死于第 %d 根（日期 %s），前一天读数 %d' % (
    sym, bars[a0][0], bars[a1][0], N, bars[w['b']][0], bars[d][0], wk['b'], what[k][wk['b']], j_reset, d, bars[d][0], lastv))
print('输出', out)
