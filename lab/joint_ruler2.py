# -*- coding: utf-8 -*-
"""V-05：两层"合看"的增量，换第二把尺子（往后固定 N 根内死）重做同一组对照。

第一把尺（现行，4.6.8）：这段停顿的结局是"再创新高"还是"死"。
第二把尺（本次）：从这根起，往后固定 10 根（小）/ 20 根（大）内有没有死。

要回答三件事：
1) 同一档里再分外层，比例最多被拉开多少点（"跨层极差"）；
2) 换尺子后，这个极差还落在同一量级、同一方向吗；
3) 跨层极差是否仍小于"自己那一层换档"的极差（即仍是二次信息，不是主信息）。

只读 data/raw，不改引擎、不改规则；按 bar 计，样本不独立，只作结构描述。
用法：python lab/joint_ruler2.py
产物：data/processed/joint_ruler2/{summary.json,compare.csv}
"""
import csv
import json
import os
import sys
from bisect import bisect_right
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
from malf.core import small_run, small_waves, big_run, big_snaps, _px  # noqa: E402

BARS = os.path.join(ROOT, 'data', 'raw', 'history', 'bars_all_history.csv')
OUT = os.path.join(ROOT, 'data', 'processed', 'joint_ruler2')
os.makedirs(OUT, exist_ok=True)

K_S, K_B = 10, 20
BK = ('0', '1-4', '5-9', '10+')
MIN_N = 30


def bk(s):
    return '0' if s == 0 else '1-4' if s <= 4 else '5-9' if s <= 9 else '10+'


def outcome(dbar, nn):
    if nn is not None and (dbar is None or nn <= dbar):
        return 'adv'
    return 'die' if dbar is not None else None


def nxt(news, i):
    j = bisect_right(news, i)
    return news[j] if j < len(news) else None


rows = defaultdict(list)
for x in csv.DictReader(open(BARS, encoding='utf-8')):
    rows[x['symbol']].append((x['date'], float(x['open']), float(x['high']), float(x['low']), float(x['close'])))
for k in rows:
    rows[k].sort(key=lambda t: t[0])

# 同向格子：[bar 数, 结局死, 删失(结局尺), 固定窗内死]
S = defaultdict(lambda: [0, 0, 0, 0])   # (小档, 大档) 小波段停顿
B = defaultdict(lambda: [0, 0, 0, 0])   # (小档, 大档) 大波段停顿
n_bars = 0

for s in sorted(rows):
    bars = rows[s]
    n = len(bars)
    H = [_px(b[2]) for b in bars]
    L = [_px(b[3]) for b in bars]
    ev, ss = small_run(bars)
    SW = small_waves(ev)
    bigs, alive = big_run(H, L, SW)
    allb = bigs + ([alive] if alive is not None else [])
    bs = big_snaps(H, L, bigs, alive)
    n_bars += n
    news_s = sorted(e['i'] for e in ev if e['kind'] == 'new')
    news_b = sorted(i for w in allb for i in w['newbars'])

    sd = [None] * n
    b0 = None
    for e in ev:
        if e['kind'] == 'born':
            b0 = e['i']
        elif e['kind'] == 'dead':
            for t in range(b0, e['i']):
                sd[t] = e['i']

    bd = [None] * n
    for w in allb:
        d = w.get('d')
        if d is None:
            continue
        for i in range(w['b'], d):
            bd[i] = d

    for i in range(n):
        s_, b = ss[i], bs[i]
        if s_ is None or b is None or s_['dir'] != b['dir']:
            continue
        if s_['no_new_span'] > 0:
            c = S[(bk(s_['no_new_span']), bk(b['no_new_span']))]
            c[0] += 1
            c[1] += outcome(sd[i], nxt(news_s, i)) == 'die'
            c[2] += outcome(sd[i], nxt(news_s, i)) is None
            c[3] += sd[i] is not None and sd[i] - i <= K_S
        if b['no_new_span'] > 0:
            c = B[(bk(s_['no_new_span']), bk(b['no_new_span']))]
            c[0] += 1
            c[1] += outcome(bd[i], nxt(news_b, i)) == 'die'
            c[2] += outcome(bd[i], nxt(news_b, i)) is None
            c[3] += bd[i] is not None and bd[i] - i <= K_B


def r_die(c):
    den = c[0] - c[2]
    return 100.0 * c[1] / den if den >= MIN_N else None


def r_win(c):
    return 100.0 * c[3] / c[0] if c[0] >= MIN_N else None


def rng(vals):
    v = [x for x in vals if x is not None]
    return (max(v) - min(v), len(v)) if len(v) >= 2 else (None, len(v))


def report(tag, C, own_key, other_keys, rfun, name):
    # 跨层极差：固定本层档，跨外层档
    print('\n== %s：%s（每格 n>=%d 才计入）' % (tag, name, MIN_N))
    print('    本层档   ' + ''.join('%-16s' % ('外 ' + k) for k in other_keys) + '跨层极差(pp)  计入格')
    rows_out = []
    for k in own_key:
        cells = [rfun(C[(k, o)]) for o in other_keys]
        rg, cnt = rng(cells)
        line = '    %-8s ' % k + ''.join('%s' % (('%6.1f%% (%6d)' % (v, C[(k, o)][0])) if v is not None else '     - (%6d)' % C[(k, o)][0]) for v, o in zip(cells, other_keys))
        print(line + ('%10.1f' % rg if rg is not None else '         -') + '%10d' % cnt)
        rows_out.append(dict(layer=k, cells=[None if v is None else round(v, 2) for v in cells],
                             n=[C[(k, o)][0] for o in other_keys], span=None if rg is None else round(rg, 2), used=cnt))
    # 只按本层分档（把外层加总）：单层极差
    marg = []
    for k in own_key:
        tot = [sum(C[(k, o)][j] for o in other_keys) for j in range(4)]
        marg.append((k, rfun(tot), tot[0]))
    rg_m, cnt_m = rng([m[1] for m in marg])
    print('    只看本层档（外层加总）：' + '  '.join('%s %s' % (k, ('%.1f%%' % v) if v is not None else '-') for k, v, _ in marg)
          + '   极差 %.1f' % rg_m if rg_m is not None else '')
    return dict(tag=tag, cells=rows_out, marginal=[dict(layer=k, v=None if v is None else round(v, 2), n=n) for k, v, n in marg],
                marginal_span=None if rg_m is None else round(rg_m, 2))


R = dict(file=os.path.basename(BARS), symbols=len(rows), bars=n_bars, K_S=K_S, K_B=K_B, MIN_N=MIN_N)
print('标的 %d 只，bar %d 根' % (len(rows), n_bars))
R['small_die'] = report('S-A', S, BK[1:], BK, r_die, '小波段停顿 → 结局死（尺A）')
R['small_win'] = report('S-B', S, BK[1:], BK, r_win, '小波段停顿 → 10 根内死（尺B）')
R['big_die'] = report('B-A', B, BK[1:], BK, r_die, '大波段停顿 → 结局死（尺A）')
R['big_win'] = report('B-B', B, BK[1:], BK, r_win, '大波段停顿 → 20 根内死（尺B）')

print('\n== 汇总：跨层极差 vs 单层极差')
print('    %-22s %14s %14s' % ('', '跨层最大(pp)', '单层极差(pp)'))
R['summary'] = {}
for tag, key in (('小·尺A', 'small_die'), ('小·尺B', 'small_win'), ('大·尺A', 'big_die'), ('大·尺B', 'big_win')):
    sp = max([c['span'] for c in R[key]['cells'] if c['span'] is not None] or [0])
    mp = R[key]['marginal_span']
    print('    %-20s %14.1f %14s' % (tag, sp, ('%.1f' % mp) if mp is not None else '-'))
    R['summary'][tag] = dict(cross=round(sp, 2), own=mp)

json.dump(R, open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
with open(os.path.join(OUT, 'compare.csv'), 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.writer(f)
    w.writerow(['尺子', '层', '本层档', '跨层极差pp', '单层极差pp'] + ['外' + k for k in BK])
    for key, nm, layer in (('small_die', 'A 结局死', '小'), ('small_win', 'B 10根内死', '小'),
                           ('big_die', 'A 结局死', '大'), ('big_win', 'B 20根内死', '大')):
        for c in R[key]['cells']:
            w.writerow([nm, layer, c['layer'], c['span'], R[key]['marginal_span']] + c['cells'])
print('\n->', OUT)
