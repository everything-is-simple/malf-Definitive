# -*- coding: utf-8 -*-
"""倒算继承敏感度（P17 / P28）：小波段层完全不动，大波段按三档开关各跑一遍。

问题：大波段层有 37.9% 的波段是"旧大波段死那根，反向小波段当根接管、读数接着数"（P28）。
      拿掉这根拐杖，大波段层还站得住吗？站住的靠的是"结构"还是"读数"？

三档（只动继承这一处，八步与四条细则原样）：
  A 现行     旧大波段死那根，反向小波段当根接管，读数 = 它已记到第几只（P28）
  B 接管不继承  结构同 A（边界逐点相同），接管那根读数从 1 起
  C 不接管    旧大波段死后留空，等下一条小波段出生再起

口径：
- 引擎：malf.core 的 small_run / small_waves / big_snaps / big_final_span / _px / layer_relation
- 大波段：本文件 big_run_mode() 是 core.big_run 的逐行复制，只加 mode 开关（core.py 不动）
- B 与 A 的边界（dir/b/since/d/by_kill）逐只校验相同；寿命、四格、三态、事件由 A 直接借用
- 事件族：与 lab/event_study.py 的 big_dead 同口径（2005-01-04 起、len(bars)>=60、i0+h<n、
          big_all 按 since 排序后 bisect_left）
- 只作频率报告，不给概率、不给显著性；不含收益

用法：python lab\\inherit_sensitivity.py [bars_csv]
输出：data/processed/history/inherit_sensitivity/summary.json、compare.csv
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

from malf.core import (small_run, small_waves, big_run, big_snaps, big_final_span,
                       _px, layer_relation, _refresh_count)

BARS = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'data', 'raw', 'history', 'bars_all_history.csv')
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'inherit_sensitivity')
LIMIT = int(os.environ.get('MALF_LIMIT', '0') or 0)     # 冒烟测试用：只跑前 N 只
START = '2005-01-04'
HZ = (5, 10, 20, 60)

MODES = {
    'A': '现行：当根接管 + 继承读数（P28）',
    'B': '当根接管，读数从 1 起',
    'C': '不接管，等下一条小波段出生再起',
}


def big_run_mode(H, L, SW, mode):
    """core.big_run 的逐行复制，只把"死亡那根怎么处理"换成 mode。
    mode='A' 与 core.big_run 完全一致（脚本里逐只核对）。"""
    n = len(H)
    bigs, big, tops, pend, maxtop, k = [], None, [], None, None, -1
    for i in range(n):
        if k + 1 < len(SW) and SW[k + 1]['b'] == i:
            k += 1
            w = SW[k]
            if big is None:
                big = dict(dir=w['dir'], b=i, since=i, guard=w['guard'], cnt=1, nsw=1, by_kill=False,
                           ext=H[i] if w['dir'] == 'UP' else L[i], sw=[k], moves=[], newbars=[], tops=[], cnt0=1)
                tops, pend, maxtop = [], None, None
            elif w['dir'] == big['dir']:
                big['nsw'] += 1
                big['sw'].append(k)
                pend = (tops[-1], w['guard']) if tops else None
        if big is None:
            continue
        u = big['dir'] == 'UP'
        if i > big['since'] and (H[i] > big['ext'] if u else L[i] < big['ext']):
            big['cnt'] += 1
            big['ext'] = H[i] if u else L[i]
            big['newbars'].append(i)
        if pend is not None and (H[i] > pend[0][1] if u else L[i] < pend[0][1]):
            g = min(L[pend[0][0]:i + 1]) if u else max(H[pend[0][0]:i + 1])
            big['moves'].append(dict(i=i, g=g, top=list(pend[0]), cnt=big['cnt'],
                                     is_max=pend[0] is maxtop, same_low=(g == pend[1])))
            big['guard'] = g
            pend = None
        dead = L[i] < big['guard'] if u else H[i] > big['guard']
        if dead:
            big['d'] = i
            bigs.append(big)
            cur = SW[k] if k >= 0 and SW[k]['b'] <= i and (SW[k]['d'] is None or SW[k]['d'] >= i) else None
            if mode != 'C' and cur is not None and cur['dir'] != big['dir']:
                cu = cur['dir'] == 'UP'
                cnt0 = _refresh_count(H if cu else L, cur['b'], i, cu) if mode == 'A' else 1
                big = dict(dir=cur['dir'], b=cur['b'], since=i, guard=cur['guard'], cnt=cnt0, nsw=1, by_kill=True,
                           ext=max(H[cur['b']:i + 1]) if cu else min(L[cur['b']:i + 1]),
                           sw=[k], moves=[], newbars=[], tops=[], cnt0=cnt0)
                tops, pend, maxtop = [], None, None
            else:
                big = None
        if big is not None and k >= 0 and SW[k]['d'] == i and SW[k]['dir'] == big['dir']:
            bu = big['dir'] == 'UP'
            j = (max if bu else min)(range(SW[k]['b'], i + 1), key=lambda t: H[t] if bu else L[t])
            top = (j, H[j] if bu else L[j], SW[k]['n'])
            is_max = (H[j] >= big['ext'] if bu else L[j] <= big['ext'])
            tops.append(top)
            big['tops'].append(dict(j=j, price=top[1], n=top[2], is_max=is_max))
            if is_max:
                maxtop = top
    return bigs, big


class Stat:
    """一档的全部累计器。B 的寿命 / 四格 / 三态 / 事件直接引用 A 的（结构逐点相同）。"""

    def __init__(self):
        self.dead = 0
        self.alive = 0
        self.by_kill = 0
        self.cnt = {'UP': array.array('i'), 'DN': array.array('i')}          # 已死：最终只数
        self.cnt_alive = {'UP': array.array('i'), 'DN': array.array('i')}    # 活到末：末根只数
        self.cnt0 = array.array('i')                                   # 接管那根的起点只数
        self.life = array.array('i')                                   # d - b（结构长度）
        self.vis = array.array('i')                                    # d - since（可知长度）
        self.span = array.array('i')                                   # 临终未推进
        self.ages_alive = array.array('i')                             # 活到末：结构长度
        self.ev = {h: dict(n=0, hit=0, gaps=[], same=0, other=0) for h in HZ}
        self.rel = collections.Counter()
        self.phase_b = collections.Counter()
        self.phase_s = collections.Counter()
        self.below = collections.Counter()
        self.nbar = 0


def q(a, p):
    """描述性分位（与 malf.percentile 无关）。"""
    if not a:
        return None
    v = sorted(a) if not isinstance(a, list) else sorted(a)
    return v[min(len(v) - 1, int(p * len(v)))]


def share_le(a, k):
    return round(100.0 * sum(1 for x in a if x <= k) / len(a), 1) if a else None


def share_lt(a, k):
    """分位口径（P25 严格小于）：池里小于 k 的占比。"""
    return round(100.0 * sum(1 for x in a if x < k) / len(a), 1) if a else None


def dist_out(a):
    if not a:
        return dict(n=0, med=None, p90=None, max=None, ge8=None, ge16=None)
    return dict(n=len(a), med=q(a, .5), p90=q(a, .9), max=max(a),
                ge8=round(100.0 * sum(1 for x in a if x >= 8) / len(a), 1),
                ge16=round(100.0 * sum(1 for x in a if x >= 16) / len(a), 1))


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    S = {m: Stat() for m in MODES}
    uni, bars_all, dates = set(), 0, set()
    small = dict(dead=0, alive=0)      # 小波段层（三档共用，只记一次）
    chk_a = [0, 0]                     # A vs core.big_run
    chk_ab = [0, 0]                    # A vs B 边界
    EXAMPLES = []

    def sig(bigs, alive):
        return [(w['dir'], w['b'], w['since'], w.get('d'), w['by_kill'], w['cnt']) for w in bigs] + \
               ([(alive['dir'], alive['b'], alive['since'], None, alive['by_kill'], alive['cnt'])] if alive else [])

    def run_symbol(sym, bars):
        nonlocal bars_all
        n = len(bars)
        if n < 2:
            return
        uni.add(sym)
        bars_all += n
        dates.update(b[0] for b in bars)
        H = [_px(b[2]) for b in bars]
        L = [_px(b[3]) for b in bars]
        ev, snaps_s = small_run(bars)
        SW = small_waves(ev)
        small['dead'] += sum(1 for w in SW if w['d'] is not None)
        small['alive'] += sum(1 for w in SW if w['d'] is None)

        # ---- A 现行（顺带与 core.big_run 核对） ----
        bigs_a, alive_a = big_run_mode(H, L, SW, 'A')
        bigs_ref, alive_ref = big_run(H, L, SW)
        if chk_a[0] < 400:
            chk_a[0] += 1
            if sig(bigs_a, alive_a) != sig(bigs_ref, alive_ref):
                chk_a[1] += 1
                if len(EXAMPLES) < 3:
                    EXAMPLES.append(sym)
        snaps_a = big_snaps(H, L, bigs_a, alive_a)
        for w in bigs_a:
            w['final_span'] = big_final_span(w, snaps_a)

        st_a = S['A']
        for w in bigs_a + ([alive_a] if alive_a else []):
            if w.get('d') is None:
                st_a.alive += 1
                st_a.cnt_alive[w['dir']].append(w['cnt'])
                st_a.ages_alive.append(n - 1 - w['b'])
            else:
                st_a.dead += 1
                if w['by_kill']:
                    st_a.by_kill += 1
                    st_a.cnt0.append(w['cnt0'])
                st_a.cnt[w['dir']].append(w['cnt'])
                st_a.life.append(w['d'] - w['b'])
                st_a.vis.append(w['d'] - w['since'])
                st_a.span.append(w['final_span'])
        for sn, bn in zip(snaps_s, snaps_a):
            r = layer_relation(sn, bn)
            st_a.rel[r['rel']] += 1
            st_a.nbar += 1
            if sn is not None:
                st_a.phase_s[sn['phase']] += 1
            if bn is not None:
                st_a.phase_b[bn['phase']] += 1
            if r['rel'] == 'same':
                st_a.below['没过大波段前高' if r['small_below_big_high'] else '已过大波段前高'] += 1

        # 事件族（与 event_study 的 big_dead 同口径）
        if n >= 60:
            allb = bigs_a + ([alive_a] if alive_a else [])
            allb.sort(key=lambda w: w['since'])
            bb = [w['since'] for w in allb]
            for w in allb:
                if w.get('d') is None:
                    continue
                i0 = w['d']
                if bars[i0][0] < START:
                    continue
                j = bisect.bisect_left(bb, i0)
                if j < len(bb) and allb[j] is w:       # 接管波段不会在 since 那根死，理论上不发生
                    j += 1
                for h in HZ:
                    if i0 + h >= n:
                        continue
                    acc = st_a.ev[h]
                    acc['n'] += 1
                    if j < len(bb) and bb[j] - i0 <= h:
                        acc['hit'] += 1
                        acc['gaps'].append(bb[j] - i0)
                        if allb[j]['dir'] == w['dir']:
                            acc['same'] += 1
                        else:
                            acc['other'] += 1

        # ---- B 接管不继承（结构应与 A 逐点相同；只有读数不同） ----
        bigs_b, alive_b = big_run_mode(H, L, SW, 'B')
        if chk_ab[0] < 400:
            chk_ab[0] += 1
            if [(w['dir'], w['b'], w['since'], w.get('d'), w['by_kill']) for w in bigs_b] + \
               ([(alive_b['dir'], alive_b['b'], alive_b['since'], None, alive_b['by_kill'])] if alive_b else []) \
               != [(w['dir'], w['b'], w['since'], w.get('d'), w['by_kill']) for w in bigs_a] + \
               ([(alive_a['dir'], alive_a['b'], alive_a['since'], None, alive_a['by_kill'])] if alive_a else []):
                chk_ab[1] += 1
        st_b = S['B']
        st_b.dead, st_b.alive, st_b.by_kill, st_b.nbar = st_a.dead, st_a.alive, st_a.by_kill, st_a.nbar
        # 结构同 A：寿命 / 四格 / 三态 / 事件直接引用（不重复计算，也不可能不同）
        st_b.life, st_b.vis, st_b.span = st_a.life, st_a.vis, st_a.span
        st_b.ages_alive, st_b.ev = st_a.ages_alive, st_a.ev
        st_b.rel, st_b.phase_b, st_b.phase_s, st_b.below = st_a.rel, st_a.phase_b, st_a.phase_s, st_a.below
        for w in bigs_b + ([alive_b] if alive_b else []):
            if w.get('d') is None:
                st_b.cnt_alive[w['dir']].append(w['cnt'])
            else:
                if w['by_kill']:
                    st_b.cnt0.append(w['cnt0'])
                st_b.cnt[w['dir']].append(w['cnt'])

        # ---- C 不接管 ----
        bigs_c, alive_c = big_run_mode(H, L, SW, 'C')
        snaps_c = big_snaps(H, L, bigs_c, alive_c)
        for w in bigs_c:
            w['final_span'] = big_final_span(w, snaps_c)
        st_c = S['C']
        for w in bigs_c + ([alive_c] if alive_c else []):
            if w.get('d') is None:
                st_c.alive += 1
                st_c.cnt_alive[w['dir']].append(w['cnt'])
                st_c.ages_alive.append(n - 1 - w['b'])
            else:
                st_c.dead += 1
                if w['by_kill']:
                    st_c.by_kill += 1
                    st_c.cnt0.append(w['cnt0'])
                st_c.cnt[w['dir']].append(w['cnt'])
                st_c.life.append(w['d'] - w['b'])
                st_c.vis.append(w['d'] - w['since'])
                st_c.span.append(w['final_span'])
        for sn, bn in zip(snaps_s, snaps_c):
            r = layer_relation(sn, bn)
            st_c.rel[r['rel']] += 1
            st_c.nbar += 1
            if sn is not None:
                st_c.phase_s[sn['phase']] += 1
            if bn is not None:
                st_c.phase_b[bn['phase']] += 1
            if r['rel'] == 'same':
                st_c.below['没过大波段前高' if r['small_below_big_high'] else '已过大波段前高'] += 1
        if n >= 60:
            allc = bigs_c + ([alive_c] if alive_c else [])
            allc.sort(key=lambda w: w['since'])
            bc = [w['since'] for w in allc]
            for w in allc:
                if w.get('d') is None:
                    continue
                i0 = w['d']
                if bars[i0][0] < START:
                    continue
                j = bisect.bisect_left(bc, i0)
                for h in HZ:
                    if i0 + h >= n:
                        continue
                    acc = st_c.ev[h]
                    acc['n'] += 1
                    if j < len(bc) and bc[j] - i0 <= h:
                        acc['hit'] += 1
                        acc['gaps'].append(bc[j] - i0)
                        if allc[j]['dir'] == w['dir']:
                            acc['same'] += 1
                        else:
                            acc['other'] += 1

    cur_sym, cur, done = None, [], 0
    with open(BARS, encoding='utf-8') as fh:
        rd = csv.DictReader(fh)
        for row in rd:
            s = row['symbol']
            if s != cur_sym:
                if cur_sym is not None:
                    run_symbol(cur_sym, cur)
                    done += 1
                    if LIMIT and done >= LIMIT:
                        break
                cur_sym, cur = s, []
            cur.append((row['date'], float(row['open']), float(row['high']),
                        float(row['low']), float(row['close'])))
        if cur_sym is not None and not (LIMIT and done >= LIMIT):
            run_symbol(cur_sym, cur)
    print('数据：%d 只、%d 根、%s ~ %s（%.0fs）'
          % (len(uni), bars_all, min(dates), max(dates), time.time() - t0), flush=True)

    REL = dict(same='同向', counter='小逆大', small_gap='小空大在', none='都空', small_only='小在大空')
    PH = dict(advance='进', raised='守已抬', wait='等')
    out = dict(window=dict(universe=len(uni), bars=bars_all, start=min(dates), end=max(dates),
                           horizons=list(HZ), event_start=START),
               small_shared=dict(dead=small['dead'], alive=small['alive']), modes={})
    for m in MODES:
        st = S[m]
        nbar = max(1, st.nbar)
        d = dict(label=MODES[m], dead=st.dead, alive=st.alive, by_kill=st.by_kill,
                 by_kill_share=round(100.0 * st.by_kill / st.dead, 1) if st.dead else None,
                 cnt0_med=int(q(st.cnt0, .5)) if st.cnt0 else None,
                 cnt_dead={k: dist_out(st.cnt[k]) for k in ('UP', 'DN')},
                 cnt_alive={k: dist_out(st.cnt_alive[k]) for k in ('UP', 'DN')},
                 life=dict(med=q(st.life, .5), p90=q(st.life, .9), vis_med=q(st.vis, .5)),
                 span=dist_out(st.span),
                 age_alive=dict(med=q(st.ages_alive, .5), p90=q(st.ages_alive, .9)),
                 event={str(h): dict(n=st.ev[h]['n'],
                                     rate=round(100.0 * st.ev[h]['hit'] / st.ev[h]['n'], 1) if st.ev[h]['n'] else None,
                                     gap_med=statistics.median(st.ev[h]['gaps']) if st.ev[h]['gaps'] else None,
                                     same=round(100.0 * st.ev[h]['same'] / (st.ev[h]['same'] + st.ev[h]['other']), 1)
                                     if (st.ev[h]['same'] + st.ev[h]['other']) else None) for h in HZ},
                 rel={REL[k]: [st.rel[k], round(100.0 * st.rel[k] / nbar, 2)] for k in REL},
                 phase_big={PH[k]: [st.phase_b[k], round(100.0 * st.phase_b[k] / max(1, sum(st.phase_b.values())), 2)]
                            for k in PH},
                 phase_small={PH[k]: [st.phase_s[k], round(100.0 * st.phase_s[k] / max(1, sum(st.phase_s.values())), 2)]
                              for k in PH},
                 below={k: [v, round(100.0 * v / max(1, sum(st.below.values())), 2)] for k, v in st.below.items()},
                 cdf={k: [share_le(st.cnt[k], x) for x in range(1, 41)] for k in ('UP', 'DN')},
                 pool_pct={k: {str(v): share_lt(st.cnt[k], v) for v in (2, 3, 4, 5, 8, 12, 16, 20, 24)}
                           for k in ('UP', 'DN')},
                 bars_aligned=st.nbar)
        out['modes'][m] = d
        print('== %s｜死 %d / 活 %d / 接管 %d（%.1f%%）｜UP 只数 中位 %s P90 %s｜死亡→新大波段 5/10/20/60 = %s/%s/%s/%s（同向 %s→%s）'
              % (m, st.dead, st.alive, st.by_kill, d['by_kill_share'] or 0,
                 d['cnt_dead']['UP']['med'], d['cnt_dead']['UP']['p90'],
                 d['event']['5']['rate'], d['event']['10']['rate'], d['event']['20']['rate'], d['event']['60']['rate'],
                 d['event']['5']['same'], d['event']['60']['same']), flush=True)
        if st.rel:
            print('   四格：' + '，'.join('%s %.1f%%' % (REL[k], 100.0 * st.rel[k] / nbar) for k in REL if st.rel[k])
                  + '｜大波段三态：' + '，'.join('%s %.1f%%' % (PH[k], 100.0 * st.phase_b[k] / max(1, sum(st.phase_b.values())))
                                            for k in PH), flush=True)

    out['checks'] = dict(a_vs_core=dict(checked=chk_a[0], mismatch=chk_a[1], examples=EXAMPLES),
                         a_vs_b_boundary=dict(checked=chk_ab[0], mismatch=chk_ab[1]))
    json.dump(out, open(os.path.join(OUT, 'summary.json'), 'w'), ensure_ascii=False, indent=1)

    rows = []

    def add(metric, fn):
        rows.append([metric] + [fn(out['modes'][m]) for m in MODES])

    add('大波段：已死（条）', lambda d: d['dead'])
    add('大波段：活到末（条）', lambda d: d['alive'])
    add('其中接管出生（条 / %）', lambda d: '%d / %.1f%%' % (d['by_kill'], d['by_kill_share'] or 0))
    add('接管那根起点只数中位', lambda d: d['cnt0_med'])
    add('只数中位（UP / DN）', lambda d: '%s / %s' % (d['cnt_dead']['UP']['med'], d['cnt_dead']['DN']['med']))
    add('只数 P90（UP / DN）', lambda d: '%s / %s' % (d['cnt_dead']['UP']['p90'], d['cnt_dead']['DN']['p90']))
    add('只数 ≥8 占比（UP / DN，%）', lambda d: '%s / %s' % (d['cnt_dead']['UP']['ge8'], d['cnt_dead']['DN']['ge8']))
    add('寿命中位 d-b（根）', lambda d: d['life']['med'])
    add('寿命中位 d-since（根）', lambda d: d['life']['vis_med'])
    add('临终未推进中位（根）', lambda d: d['span']['med'])
    for h in HZ:
        add('死亡→新大波段 %d 根内（%%）' % h, lambda d, h=h: d['event'][str(h)]['rate'])
    add('死亡→新大波段 中位间隔（根）', lambda d: d['event']['20']['gap_med'])
    add('新大波段同向（≤5 / ≤60 根，%）', lambda d: '%s / %s' % (d['event']['5']['same'], d['event']['60']['same']))
    add('四格 同向 / 小逆大（%）', lambda d: '%.2f / %.2f' % (d['rel']['同向'][1], d['rel']['小逆大'][1]))
    add('四格 小空大在 / 都空（%）', lambda d: '%.2f / %.2f' % (d['rel']['小空大在'][1], d['rel']['都空'][1]))
    add('四格 小在大空（根，自检应 0）', lambda d: d['rel']['小在大空'][0])
    add('大波段三态 进/守已抬/等（%）',
        lambda d: '%.2f / %.2f / %.2f' % (d['phase_big']['进'][1], d['phase_big']['守已抬'][1], d['phase_big']['等'][1]))
    add('同向里没过前高（%）', lambda d: d['below'].get('没过大波段前高', [0, None])[1])
    for v in (3, 5, 8, 12, 16):
        add('池分位：只数 %d 的排位（%%）' % v, lambda d, v=v: d['pool_pct']['UP'][str(v)])
    with open(os.path.join(OUT, 'compare.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['口径'] + ['%s %s' % (m, MODES[m]) for m in MODES])
        w.writerows(rows)
    print('->', os.path.join(OUT, 'summary.json'), '| compare.csv')
    print('自检：A vs core.big_run 核对 %d 只、不一致 %d 只 %s；A vs B 边界核对 %d 只、不一致 %d 只'
          % (chk_a[0], chk_a[1], EXAMPLES, chk_ab[0], chk_ab[1]))
    print('小波段层（三档共用）：已死 %d / 活 %d' % (small['dead'], small['alive']))
    print('总耗时 %.0fs' % (time.time() - t0))


if __name__ == '__main__':
    main()

