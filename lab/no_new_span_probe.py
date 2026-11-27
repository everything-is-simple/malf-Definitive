# -*- coding: utf-8 -*-
"""探针：未推进时长（no_new_span）在小/大两层实际量到了什么（2026-11-27）。

问四件事（全部是结构统计，不涉及收益）：
  A. 停了 s 根之后，是再创新高，还是死？——小波段对大波段。
     停滞段 = 连续不推进的 bar，直到下一根推进（段结束）或死亡（段结束，长度冻结）。
     停 s 根还活着 = 段长 >= s；死在停 s 根后 = 段长恰为 s 且以死亡结束。
  B. 同向重生有多像「同一条波停了一下再走」：间隔几根、跌破守护点多深、之后过没过前顶。
  C. 把同向链并成一条波会是什么样（只数、未推进时长）；大波段吸收了多少次同向重生。
  D. 顺带：大波段死亡那根有没有被分位采样到（小波段死亡那根快照为 None，大波段不是）。
用法：python lab/no_new_span_probe.py [data/raw/bars.csv]
"""
import csv
import os
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
from malf.core import small_run, small_waves, big_run, big_snaps, _px  # noqa: E402

BARS = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'data', 'raw', 'bars.csv')


def q(v, p):
    v = sorted(v)
    return v[min(int(p * len(v)), len(v) - 1)]


def dist(v, cuts):
    """v 里 <= 各切点的占比，按切点从小到大。"""
    v = sorted(v)
    return ['<=%g: %.1f%%' % (c, 100.0 * sum(1 for x in v if x <= c) / max(1, len(v))) for c in cuts]


rows = defaultdict(list)
for x in csv.DictReader(open(BARS, encoding='utf-8')):
    rows[x['symbol']].append((x['date'], float(x['open']), float(x['high']), float(x['low']), float(x['close'])))
for k in rows:
    rows[k].sort(key=lambda t: t[0])

# ---- A. 停滞段 ----
ep_s, ep_b = [], []                      # (段长, 结局 'adv' / 'die')
fs_s, fs_b, mx_s, mx_b, age_s, age_b, nc_s, nc_b = [], [], [], [], [], [], [], []
n_small = 0
alive_bars_s, alive_bars_b = Counter(), Counter()
# ---- B. 同向重生 ----
pair = Counter()                         # 死后下一条：同向 / 反向 / 没有
gap_same, depth_same, depth_opp = Counter(), [], []
same_resumed = same_n = same_gap_le5_resumed = 0
merged_stall, merged_stall_none = [], 0
stall_like = 0
deaths = 0
# ---- C. 同向链 / 大波段吸收 ----
chains = []                              # dict(nw, cnt, fspan, mspan, life)
absorbed = not_absorbed = 0
big_at_rebirth, big_at_death, small_at_death = [], [], []
big_next = Counter()
# ---- D. 死亡那根被采样 ----
big_death_sampled = 0

for s in sorted(rows):
    bars = rows[s]
    n = len(bars)
    H = [_px(b[2]) for b in bars]
    L = [_px(b[3]) for b in bars]
    ev, ss = small_run(bars)
    SW = small_waves(ev)
    born = {e['i']: e for e in ev if e['kind'] == 'born'}
    deadg = {e['i']: e for e in ev if e['kind'] == 'dead'}
    bigs, alive = big_run(H, L, SW)
    bs = big_snaps(H, L, bigs, alive)

    # ---- A 小波段 ----
    for w in SW:
        m = 0
        end = w['d'] if w['d'] is not None else n - 1
        for i in range(w['b'], end + 1):
            sn = ss[i]
            if sn is None:                       # 死亡那根
                out = 'adv' if deadg[i].get('ambig') else 'die'
                if m > 0:
                    ep_s.append((m, out))
                break
            alive_bars_s[min(sn['no_new_span'], 5)] += 1
            if sn['no_new_span'] == 0:
                if m > 0:
                    ep_s.append((m, 'adv'))
                m = 0
            else:
                m = sn['no_new_span']
        if w['d'] is not None:
            fs_s.append(w['final_span'])
            age_s.append(w['d'] - w['b'] + 1)
            nc_s.append(w['n'])
    # 全程最大未推进时长
    for w in SW:
        end = w['d'] if w['d'] is not None else n - 1
        mx_s.append(max([ss[i]['no_new_span'] for i in range(w['b'], end + 1) if ss[i] is not None] or [0]))

    # ---- A 大波段 ----
    allb = bigs + ([alive] if alive is not None else [])
    for w in allb:
        m = 0
        d = w.get('d')
        end = d if d is not None else n - 1
        for i in range(w['since'], end + 1):
            if d is not None and i == d:
                out = 'adv' if d in w['newbars'] else 'die'
                if m > 0:
                    ep_b.append((m, out))
                break
            sp = bs[i]['no_new_span']
            alive_bars_b[min(sp, 10)] += 1
            if sp == 0:
                if m > 0:
                    ep_b.append((m, 'adv'))
                m = 0
            else:
                m = sp
        if d is not None:
            fs_b.append(bs[d - 1]['no_new_span'] if d - 1 >= w['since'] else 0)
            age_b.append(d - w['since'] + 1)
            nc_b.append(w['cnt'])
        mx_b.append(m)
    for bi, w in enumerate(bigs):
        if w['d'] % 60 == 0:
            nxt = bigs[bi + 1] if bi + 1 < len(bigs) else alive
            if not (nxt is not None and nxt['by_kill'] and nxt['since'] == w['d']):
                big_death_sampled += 1
        nxt = bigs[bi + 1] if bi + 1 < len(bigs) else alive
        if nxt is not None:
            big_next['同向' if nxt['dir'] == w['dir'] else '反向'] += 1

    # ---- B / C ----
    n_small += len(SW)
    sw2big = {}
    for bi, w in enumerate(allb):
        for k in w['sw']:
            sw2big[k] = bi
    for k, a in enumerate(SW):
        if a['d'] is None:
            pair['没有下一条（数据末）'] += 1
            continue
        deaths += 1
        b = SW[k + 1] if k + 1 < len(SW) else None
        if b is None:
            pair['没有下一条（数据末）'] += 1
            continue
        u = a['dir'] == 'UP'
        P, Q = (H, L) if u else (L, H)
        ext_a = (max if u else min)(P[a['b']:a['d'] + 1])
        t_last = [i for i in range(a['b'], a['d'] + 1) if P[i] == ext_a][-1]     # 最后一根新高
        # 同向链到哪为止
        e = k
        while e + 1 < len(SW) and SW[e + 1]['dir'] == a['dir']:
            e += 1
        chain_end = SW[e]['d'] if SW[e]['d'] is not None else n - 1
        if b['dir'] == a['dir']:
            pair['同向重生'] += 1
            g = b['b'] - a['d']
            gap_same['2 根' if g == 2 else '3 根' if g == 3 else '4-5 根' if g <= 5 else '6-10 根' if g <= 10 else '11 根以上'] += 1
            pb = (min if u else max)(Q[a['d']:b['b']])                        # 回落最低点（含死亡那根）
            gd = deadg[a['d']]['guard']
            depth_same.append(abs(gd - pb) / gd * 100)
            same_n += 1
            j = next((i for i in range(b['b'], chain_end + 1) if (P[i] > ext_a if u else P[i] < ext_a)), None)
            if j is not None:
                same_resumed += 1
                merged_stall.append(j - t_last)
                if g <= 5:
                    same_gap_le5_resumed += 1
            else:
                merged_stall_none += 1
            if sw2big.get(k) == sw2big.get(k + 1):
                absorbed += 1
                big_at_rebirth.append(bs[b['b']]['no_new_span'])      # 同一根：小波段报 0（刚出生），大波段报多少
                big_at_death.append(bs[a['d'] - 1]['no_new_span'])    # 小波段死前一天：两层各报多少
                small_at_death.append(a['final_span'])
            else:
                not_absorbed += 1
        else:
            pair['反向重生'] += 1
            pb = (min if u else max)(Q[a['d']:b['b']])
            gd = deadg[a['d']]['guard']
            depth_opp.append(abs(gd - pb) / gd * 100)
    # 同向链
    k = 0
    while k < len(SW):
        e = k
        while e + 1 < len(SW) and SW[e + 1]['dir'] == SW[k]['dir']:
            e += 1
        a, z = SW[k], SW[e]
        u = a['dir'] == 'UP'
        P = H if u else L
        b0 = a['b']
        ze = z['d'] if z['d'] is not None else n - 1
        died = z['d'] is not None
        ext = P[b0]
        cnt = m = sp = 1
        mspan = 0
        last_ref = b0
        for i in range(b0 + 1, ze + (0 if died else 1)):
            if (P[i] > ext if u else P[i] < ext):
                ext = P[i]
                cnt += 1
                last_ref = i
            else:
                sp += 1
                mspan = max(mspan, sp)
        chains.append(dict(nw=e - k + 1, cnt=cnt, fspan=(ze - 1 if died else ze) - last_ref, mspan=mspan, life=ze - b0 + 1))
        k = e + 1


def hazard(ep, label, smax):
    print('  %s 停滞段 %d 段' % (label, len(ep)))
    for sv in range(1, smax + 1):
        r = sum(1 for m, o in ep if m >= sv)
        d = sum(1 for m, o in ep if m == sv and o == 'die')
        if r < 200:
            break
        print('    停 %d 根还活着 %7d 段 -> 下一根就死 %.1f%%' % (sv, r, 100.0 * d / r))


print('标的 %d 只，文件 %s' % (len(rows), os.path.basename(BARS)))
print('\n== A1 小波段：已死 %d 条' % len(fs_s))
print('  临终未推进 中位 %d P90 %d P99 %d 最大 %d' % (q(fs_s, .5), q(fs_s, .9), q(fs_s, .99), max(fs_s)))
print('  全程最大未推进 中位 %d P90 %d P99 %d 最大 %d' % (q(mx_s, .5), q(mx_s, .9), q(mx_s, .99), max(mx_s)))
print('  活着的 bar 里未推进 =', ', '.join('%s: %.1f%%' % (k if k < 5 else '5+', 100.0 * v / sum(alive_bars_s.values())) for k, v in sorted(alive_bars_s.items())))
print('  寿命（出生到死亡那根）中位 %d P90 %d' % (q(age_s, .5), q(age_s, .9)))
hazard(ep_s, '小波段', 8)
print('\n== A2 大波段：已死 %d 条' % len(fs_b))
print('  临终未推进 中位 %d P90 %d P99 %d 最大 %d' % (q(fs_b, .5), q(fs_b, .9), q(fs_b, .99), max(fs_b)))
print('  全程最大未推进 中位 %d P90 %d P99 %d 最大 %d' % (q(mx_b, .5), q(mx_b, .9), q(mx_b, .99), max(mx_b)))
tot_b = sum(alive_bars_b.values())
print('  活着的 bar 里未推进 =', ', '.join('%s: %.1f%%' % (k if k < 10 else '10+', 100.0 * v / tot_b) for k, v in sorted(alive_bars_b.items())))
print('  可知寿命（可知日到死亡那根）中位 %d P90 %d' % (q(age_b, .5), q(age_b, .9)))
hazard(ep_b, '大波段', 12)
print('  大波段死后下一条：', dict(big_next))

print('\n== B 小波段死后下一条：', dict(pair))
print('  同向重生 %d 条：间隔 %s' % (same_n, ', '.join('%s %.1f%%' % (k, 100.0 * v / same_n) for k, v in gap_same.items())))
print('  死亡那段跌破守护点的深度（最低点比守护点低百分之几）')
print('    后来同向重生：中位 %.2f%%  四分位 %.2f%% ~ %.2f%%   <=1%%: %.1f%%   <=3%%: %.1f%%' % (
    q(depth_same, .5), q(depth_same, .25), q(depth_same, .75),
    100.0 * sum(1 for x in depth_same if x <= 1) / len(depth_same), 100.0 * sum(1 for x in depth_same if x <= 3) / len(depth_same)))
print('    后来反向重生：中位 %.2f%%  四分位 %.2f%% ~ %.2f%%   <=1%%: %.1f%%   <=3%%: %.1f%%' % (
    q(depth_opp, .5), q(depth_opp, .25), q(depth_opp, .75),
    100.0 * sum(1 for x in depth_opp if x <= 1) / len(depth_opp), 100.0 * sum(1 for x in depth_opp if x <= 3) / len(depth_opp)))
print('  同向重生 %d 条里，这条链后来过了前顶 %d 条（%.1f%%）；没过就结束 %d 条' % (same_n, same_resumed, 100.0 * same_resumed / same_n, merged_stall_none))
print('  过了前顶的：从旧波最后一根新高到过顶那根，当中间隔 中位 %d P90 %d 最大 %d 根' % (q(merged_stall, .5), q(merged_stall, .9), max(merged_stall)))
print('  间隔 <=5 根且后来过顶：%d 条 = 全部死亡的 %.1f%%' % (same_gap_le5_resumed, 100.0 * same_gap_le5_resumed / deaths))

print('\n== C 同向链（把连续同向的小波段并成一条）：%d 条' % len(chains))
cn = [c['cnt'] for c in chains]
cf = [c['fspan'] for c in chains]
cm = [c['mspan'] for c in chains]
print('  条数对比：小波段 %d  同向链 %d  大波段（已死）%d' % (n_small, len(chains), len(fs_b)))
print('  链里有几条小波段：', ', '.join('%s%s: %.1f%%' % (k, '+' if k == 5 else '', 100.0 * v / len(chains)) for k, v in sorted(Counter(min(c['nw'], 5) for c in chains).items())))
print('  只数     中位 %d P90 %d 最大 %d' % (q(cn, .5), q(cn, .9), max(cn)))
print('            小波段 中位 %d P90 %d 最大 %d；大波段 中位 %d P90 %d 最大 %d' % (
    q(nc_s, .5), q(nc_s, .9), max(nc_s), q(nc_b, .5), q(nc_b, .9), max(nc_b)))
print('  临终未推进 中位 %d P90 %d P99 %d 最大 %d' % (q(cf, .5), q(cf, .9), q(cf, .99), max(cf)))
print('  全程最大未推进 中位 %d P90 %d P99 %d 最大 %d' % (q(cm, .5), q(cm, .9), q(cm, .99), max(cm)))
print('  同向重生 %d 次里大波段没跟着死的 %d 次（%.1f%%）；大波段也死了、重新起一条同向的 %d 次' % (same_n, absorbed, 100.0 * absorbed / max(1, same_n), not_absorbed))
print('  这 %d 次，同一根 bar 两层各报多少（未推进时长）：' % absorbed)
print('    旧小波段死前一天：小波段 中位 %d P90 %d；大波段 中位 %d P90 %d' % (
    q(small_at_death, .5), q(small_at_death, .9), q(big_at_death, .5), q(big_at_death, .9)))
print('    新小波段出生那根：小波段 0；大波段 中位 %d P90 %d，>=5 根 %.1f%%，>=10 根 %.1f%%' % (
    q(big_at_rebirth, .5), q(big_at_rebirth, .9), 100.0 * sum(1 for x in big_at_rebirth if x >= 5) / len(big_at_rebirth),
    100.0 * sum(1 for x in big_at_rebirth if x >= 10) / len(big_at_rebirth)))
print('\n== D 大波段死亡那根落在大波段分位采样点（i %% 60 == 0）上的：%d 条' % big_death_sampled)
