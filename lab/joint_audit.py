# -*- coding: utf-8 -*-
"""系统审查探针（2026-11-27）：HH(n)·HL(m)·no_new_span 在大/小两层各自量到了什么，合在一起多不多给信息。

只读 data/raw，不改引擎，不立规则。全部是结构统计，不涉及收益，也不构成预测力证据。

A. 两层的结构格子：每根 bar 上大波段、小波段各在不在、同向还是反向（占全部 bar 的比例）。
B. 同层合看：未推进时长分档 × 三态（进 / 守已抬 / 等）-> 这条波段「不再创新高就死」的比例。
   进 = 本根创新高；守已抬 = 停顿中，且最近一次新高之后确认了新的 HL / LH；等 = 停顿中，没有。
C. 跨层合看（同向）：小波段停顿 × 大波段停顿 -> 两层各自「不再创新高就死」的比例，各与「只看一层」对比。
D. 跨层合看（反向，即大波段里的回调小波段）：回调小波段的只数 -> 大波段「不再创新高就死」的比例。
E. 大波段死前 1/5/10/20 根，小波段在干什么（有没有先报）；同一时点大波段自己的停顿档。
F. 往后固定根数内死（小 10 根、大 20 根）的对照尺子。
注意：按 bar 计，同一段停顿里的 bar 共享同一个结局，样本不独立，比例只作结构描述。
       活到数据末、之后没再创新高的 bar 属删失，不计入分母。
用法：python lab/joint_audit.py [data/raw/bars_all.csv]
产物：data/processed/joint_audit/joint_audit.json
"""
import csv
import json
import os
import sys
from bisect import bisect_right
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
from malf.core import small_run, small_waves, big_run, big_snaps, _px  # noqa: E402

BARS = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'data', 'raw', 'bars_all.csv')
OUT = os.path.join(ROOT, 'data', 'processed', 'joint_audit')
os.makedirs(OUT, exist_ok=True)

K_S, K_B = 10, 20          # F 的尺子：小波段往后 10 根、大波段往后 20 根
BK = ('0', '1-4', '5-9', '10+')      # 未推进时长分档（两层同一把尺）
NB = ('1', '2-3', '4-7', '8+')       # 只数分档
ST = ('进', '守已抬', '等')
NAME = {'small': '小波段', 'big': '大波段'}


def bk(s):
    return '0' if s == 0 else '1-4' if s <= 4 else '5-9' if s <= 9 else '10+'


def nb(n):
    return '1' if n == 1 else '2-3' if n <= 3 else '4-7' if n <= 7 else '8+'


def outcome(dbar, nn):
    """dbar：这根 bar 上活着的波段的死亡 bar（None = 活到数据末）；nn：这根之后第一根新高的下标（None = 没有）。
    返回 'die'（死前不再创新高）/ 'adv'（先再创新高）/ None（删失）。死亡那根同根创新高（P26）记 adv。"""
    if nn is not None and (dbar is None or nn <= dbar):
        return 'adv'
    return 'die' if dbar is not None else None


def nxt(news, i):
    j = bisect_right(news, i)
    return news[j] if j < len(news) else None


def Z4():
    return [0, 0, 0, 0]


def Z3():
    return [0, 0, 0]


rows = defaultdict(list)
for x in csv.DictReader(open(BARS, encoding='utf-8')):
    rows[x['symbol']].append((x['date'], float(x['open']), float(x['high']), float(x['low']), float(x['close'])))
for k in rows:
    rows[k].sort(key=lambda t: t[0])

cover = Counter()                                   # A  结构格子 -> bar 数
state = {'small': defaultdict(Z4), 'big': defaultdict(Z4)}   # B  (未推进档, 三态) -> [bar 数, 不再新高就死, 尺子内死, 删失]
fs = defaultdict(Z3)                                # C  (小停顿档, 大停顿档) -> [停顿中的小 bar 数, 小不再新高就死, 删失]
fb = defaultdict(Z3)                                # C  (小停顿档, 大停顿档) -> [停顿中的大 bar 数, 大不再新高就死, 删失]
fk = defaultdict(Z3)                                # F  (小停顿档, 大停顿档) -> [bar 数, 小 10 根内死, 大 20 根内死]
opp = defaultdict(Z3)                               # D  (回调只数档,) -> [bar 数, 大不再新高就死, 删失]
oppn = defaultdict(Z3)                              # D  (回调只数档, 大停顿档) -> 同上
KS = (1, 5, 10, 20)
pre = {k: Counter() for k in KS}                    # E
pre_own = {k: Counter() for k in KS}                # E' 同一时点大波段自己的未推进档
pre_k = {k: Counter() for k in KS}                  # E'' 两层合看
AGES = ('不足 5 根', '5-9 根', '10-19 根', '20 根以上')
big_age = Counter()                                 # 已死大波段：可知寿命分档
m_dist = {'small': Counter(), 'big': Counter()}
m_pair = {'small': Counter(), 'big': Counter()}
n_bars = n_big_dead = 0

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

    # ---- 小波段：每根的死亡 bar、最近一次新高 bar、最近一个守护点（HL 的低点）在哪根 ----
    sd = [None] * n
    lns, lhs = [-1] * n, [-1] * n
    evs = defaultdict(list)
    for e in ev:
        evs[e['i']].append(e)
    b0 = None
    a = h = -1
    for i in range(n):
        for e in evs[i]:
            if e['kind'] == 'born':
                b0, a, h = i, i, i          # HH(1) 与 HL(1) 同在出生那根
            elif e['kind'] == 'new':
                a = i                      # HH(n)
            elif e['kind'] == 'guard':
                h = e['at']                # HL(m)：低点在哪根（晚 2 根确认）
            elif e['kind'] == 'dead':
                for t in range(b0, i):
                    sd[t] = i
        lns[i], lhs[i] = a, h

    # ---- 大波段：同样的三样，外加每根的 m（= 1 + 已确认的换位次数）----
    bd = [None] * n
    lnb, lbh, bm = [-1] * n, [-1] * n, [0] * n
    for w in allb:
        u = w['dir'] == 'UP'
        d = w.get('d')
        end = d if d is not None else n - 1
        if d is not None:
            n_big_dead += 1
            life = d - w['since']
            big_age[AGES[0] if life < 5 else AGES[1] if life < 10 else AGES[2] if life < 20 else AGES[3]] += 1
        mv, mi, nbars, ni = w['moves'], 0, w['newbars'], 0
        a = h = w['b']
        for i in range(w['b'], end + 1):
            while ni < len(nbars) and nbars[ni] <= i:
                a = nbars[ni]
                ni += 1
            while mi < len(mv) and mv[mi]['i'] <= i:
                t = mv[mi]['top'][0]
                h = (min if u else max)(range(t, mv[mi]['i'] + 1), key=lambda t2: L[t2] if u else H[t2])
                mi += 1
            if i >= w['since']:
                lnb[i], lbh[i], bm[i] = a, h, 1 + mi
            if d is not None and i < d:
                bd[i] = d

    # ---- 逐根合看 ----
    for i in range(n):
        s_, b = ss[i], bs[i]
        if b is None:
            cell = '都空' if s_ is None else '小在大空'
        elif s_ is None:
            cell = '小空大在'
        else:
            cell = '同向' if s_['dir'] == b['dir'] else '小逆大'
        cover[cell] += 1
        o_s = outcome(sd[i], nxt(news_s, i)) if s_ is not None else None
        o_b = outcome(bd[i], nxt(news_b, i)) if b is not None else None

        if s_ is not None:
            st = '进' if s_['no_new_span'] == 0 else '守已抬' if lhs[i] > lns[i] else '等'
            c = state['small'][(bk(s_['no_new_span']), st)]
            c[0] += 1
            c[1] += o_s == 'die'
            c[2] += sd[i] is not None and sd[i] - i <= K_S
            c[3] += o_s is None
            m_dist['small'][min(s_['hl_count'], 6)] += 1
            m_pair['small']['n>m' if s_['n'] > s_['hl_count'] else 'n=m' if s_['n'] == s_['hl_count'] else 'n<m'] += 1
        if b is not None:
            st = '进' if b['no_new_span'] == 0 else '守已抬' if lbh[i] > lnb[i] else '等'
            c = state['big'][(bk(b['no_new_span']), st)]
            c[0] += 1
            c[1] += o_b == 'die'
            c[2] += bd[i] is not None and bd[i] - i <= K_B
            c[3] += o_b is None
            m_dist['big'][min(bm[i], 6)] += 1
            m_pair['big']['n>m' if b['n'] > bm[i] else 'n=m' if b['n'] == bm[i] else 'n<m'] += 1

        if s_ is not None and b is not None:
            key = (bk(s_['no_new_span']), bk(b['no_new_span']))
            if s_['dir'] == b['dir']:
                c = fk[key]
                c[0] += 1
                c[1] += sd[i] is not None and sd[i] - i <= K_S
                c[2] += bd[i] is not None and bd[i] - i <= K_B
                if s_['no_new_span'] > 0:
                    c = fs[key]
                    c[0] += 1
                    c[1] += o_s == 'die'
                    c[2] += o_s is None
                if b['no_new_span'] > 0:
                    c = fb[key]
                    c[0] += 1
                    c[1] += o_b == 'die'
                    c[2] += o_b is None
            else:
                for dd, k2 in ((opp, (nb(s_['n']),)), (oppn, (nb(s_['n']), bk(b['no_new_span'])))):
                    c = dd[k2]
                    c[0] += 1
                    c[1] += o_b == 'die'
                    c[2] += o_b is None

    # ---- E 大波段死前几根 ----
    for w in bigs:
        d = w['d']
        for k in KS:
            i = d - k
            if i < w['since']:
                pre[k]['看不全'] += 1
                pre_own[k]['看不全'] += 1
                pre_k[k]['看不全'] += 1
                continue
            sv = ss[i]
            if sv is None:
                cat = '空（过渡）'
            elif sv['dir'] == w['dir']:
                cat = '同向活着'
            else:
                cat = '反向·只数 ' + nb(sv['n'])
            pre[k][cat] += 1
            pre_own[k][bk(bs[i]['no_new_span'])] += 1
            both = bs[i]['no_new_span'] > 4 and sv is not None and sv['no_new_span'] > 4
            pre_k[k]['两层都停 5 根以上' if both else '至少一层在 4 根内创新高'] += 1


def p_die(c, k=2):     # B/C/D：不再创新高就死 的比例（去掉删失；k = 删失计数在第几位，B 的格子多一位「尺子内死」）
    return 100.0 * c[1] / (c[0] - c[k]) if c[0] - c[k] else None


def pc(v):
    return None if v is None else round(v, 2)


def fmt(v, cnt, w=6):
    return '%5.1f%% (%*d)' % (v, w, cnt) if v is not None else '      - (%*d)' % (w, cnt)


def cell(c, w=7, k=2):
    return '%-18s' % (fmt(p_die(c, k), c[0], w) if c[0] else '-')


def total(dd, keys, z=3):
    return [sum(dd[k][j] for k in keys) for j in range(z)]


R = dict(file=os.path.basename(BARS), symbols=len(rows), bars=n_bars, K_S=K_S, K_B=K_B, big_dead=n_big_dead)
print('标的 %d 只，bar %d 根，已死大波段 %d 条；文件 %s' % (len(rows), n_bars, n_big_dead, R['file']))

print('\n== A 每根 bar 上两层的结构格子（占全部 bar）')
R['cover'] = {k: [v, round(100.0 * v / n_bars, 2)] for k, v in cover.items()}
for k, v in cover.most_common():
    print('  %-10s %9d  %5.1f%%' % (k, v, 100.0 * v / n_bars))

print('\n== HL(m) / LH(m) 分布（活着的 bar）')
R['m_dist'] = {L_: {str(k): v for k, v in sorted(m_dist[L_].items())} for L_ in m_dist}
R['m_pair'] = {L_: dict(m_pair[L_]) for L_ in m_pair}
for L_ in ('small', 'big'):
    tot = sum(m_dist[L_].values())
    print('  %s：m=1 %.1f%%  m=2 %.1f%%  m=3 %.1f%%  m>=4 %.1f%%；n>m %.1f%%  n=m %.1f%%  n<m %.1f%%' % (
        NAME[L_], *[100.0 * m_dist[L_][k] / tot for k in (1, 2, 3)],
        100.0 * sum(v for k, v in m_dist[L_].items() if k >= 4) / tot,
        *[100.0 * m_pair[L_][k] / tot for k in ('n>m', 'n=m', 'n<m')]))

print('\n== B 同层合看：未推进时长 × 三态 -> 这条波段「不再创新高就死」')
R['state'] = {}
for L_ in ('small', 'big'):
    print('  %s（每格：比例 (bar 数)）' % NAME[L_])
    print('    %-8s' % '未推进' + ''.join('%-18s' % st for st in ST))
    R['state'][L_] = {}
    for k in BK:
        line = '    %-8s' % k
        R['state'][L_][k] = {}
        for st in ST:
            c = state[L_][(k, st)]
            line += cell(c, k=3)
            R['state'][L_][k][st] = [c[0], pc(p_die(c, 3)), c[2], c[3]]
        print(line)

print('\n== C 同向时合看。每格：不再创新高就死（bar 数）')
print('  C1 小波段停顿中，小波段的结局。行 = 小波段未推进，列 = 大波段未推进')
R['fs'], R['fb'] = {}, {}
for ks in BK[1:]:
    line = '    小 %-6s' % ks
    for kb in BK:
        c = fs[(ks, kb)]
        line += cell(c)
        R['fs'][ks + '|' + kb] = [c[0], pc(p_die(c)), c[2]]
    print(line)
R['fs_small_only'], R['fs_big_only'] = {}, {}
print('    只看小波段一层（行加总）：')
for ks in BK[1:]:
    t = total(fs, [(ks, kb) for kb in BK])
    R['fs_small_only'][ks] = [t[0], pc(p_die(t))]
    print('      小 %-6s %s' % (ks, fmt(p_die(t), t[0], 8)))
print('    只看大波段一层（列加总）：')
for kb in BK:
    t = total(fs, [(ks, kb) for ks in BK[1:]])
    R['fs_big_only'][kb] = [t[0], pc(p_die(t))]
    print('      大 %-6s %s' % (kb, fmt(p_die(t), t[0], 8)))

print('  C2 大波段停顿中，大波段的结局。行 = 小波段未推进，列 = 大波段未推进')
for ks in BK:
    line = '    小 %-6s' % ks
    for kb in BK[1:]:
        c = fb[(ks, kb)]
        line += cell(c)
        R['fb'][ks + '|' + kb] = [c[0], pc(p_die(c)), c[2]]
    print(line)
R['fb_big_only'], R['fb_small_only'] = {}, {}
print('    只看大波段一层（行加总）：')
for kb in BK[1:]:
    t = total(fb, [(ks, kb) for ks in BK])
    R['fb_big_only'][kb] = [t[0], pc(p_die(t))]
    print('      大 %-6s %s' % (kb, fmt(p_die(t), t[0], 8)))
print('    只看小波段一层（列加总）：')
for ks in BK:
    t = total(fb, [(ks, kb) for kb in BK[1:]])
    R['fb_small_only'][ks] = [t[0], pc(p_die(t))]
    print('      小 %-6s %s' % (ks, fmt(p_die(t), t[0], 8)))

print('\n== D 小逆大（大波段里的回调小波段）：回调只数 -> 大波段「不再创新高就死」')
tot_opp = sum(c[0] for c in opp.values())
print('  占全部 bar %.1f%%' % (100.0 * tot_opp / n_bars))
R['opp'], R['oppn'] = {}, {}
for kn in NB:
    c = opp[(kn,)]
    R['opp'][kn] = [c[0], pc(p_die(c)), c[2]]
    line = '  回调只数 %-5s %s   | 按大波段未推进：' % (kn, fmt(p_die(c), c[0], 8))
    for kb in BK[1:]:
        c2 = oppn[(kn, kb)]
        R['oppn'][kn + '|' + kb] = [c2[0], pc(p_die(c2))]
        line += ' 大 %s %s' % (kb, fmt(p_die(c2), c2[0], 6))
    print(line)
print('  对照：大波段停顿中、小波段同向时，大波段不再创新高就死：' + '  '.join(
    '大 %s %s' % (kb, fmt(p_die(total(fb, [(ks, kb) for ks in BK])), 0, 0)) for kb in BK[1:]))

print('\n== E 大波段死前 k 根：小波段在干什么（占已死大波段）')
R['pre'] = {str(k): dict(pre[k]) for k in KS}
R['pre_own'] = {str(k): dict(pre_own[k]) for k in KS}
R['pre_k'] = {str(k): dict(pre_k[k]) for k in KS}
cats = ['同向活着', '空（过渡）', '反向·只数 1', '反向·只数 2-3', '反向·只数 4-7', '反向·只数 8+', '看不全']
print('  往前    ' + ''.join('%-14s' % c for c in cats))
for k in KS:
    print('  %2d 根   ' % k + ''.join('%5.1f%%        ' % (100.0 * pre[k][c] / n_big_dead) for c in cats))
print('  同一时点大波段自己的未推进档：')
print('  往前    ' + ''.join('%-9s' % k for k in BK) + '看不全')
for k in KS:
    print('  %2d 根   ' % k + ''.join('%5.1f%%   ' % (100.0 * pre_own[k][c] / n_big_dead) for c in BK)
          + '%5.1f%%' % (100.0 * pre_own[k]['看不全'] / n_big_dead))
print('  两层合看：')
for k in KS:
    print('  %2d 根   ' % k + '  '.join('%s %.1f%%' % (c, 100.0 * v / n_big_dead) for c, v in pre_k[k].most_common()))
print('  已死大波段可知寿命（可知日到死亡那根）：', '  '.join(
    '%s %.1f%%' % (k, 100.0 * big_age[k] / n_big_dead) for k in AGES))
R['big_age'] = {k: big_age[k] for k in AGES}

print('\n== F 对照尺子：往后固定根数内死（小 10 根 / 大 20 根），同向格子。每格：大 20 根内死 / 小 10 根内死 (bar 数)')
R['fk'] = {}
for ks in BK:
    line = '    小 %-6s' % ks
    for kb in BK:
        c = fk[(ks, kb)]
        v = '%5.1f%% / %5.1f%% (%7d)' % (100.0 * c[2] / c[0], 100.0 * c[1] / c[0], c[0]) if c[0] else '-'
        R['fk'][ks + '|' + kb] = [c[0]] + ([round(100.0 * c[2] / c[0], 2), round(100.0 * c[1] / c[0], 2)] if c[0] else [None, None])
        line += '%-24s' % v
    print(line)

json.dump(R, open(os.path.join(OUT, 'joint_audit.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('\n->', os.path.join(OUT, 'joint_audit.json'))
