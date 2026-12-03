# -*- coding: utf-8 -*-
"""what-if 探针（2026-12-02）：小波段「死亡 = 反向出生」统一机制。只读，不改引擎。

现行 v3.1：死亡 = 击穿最近确认的守护点（结构判定）；出生 = 盘整 → 上破盘整高值（P20 装置）。
    死后那段逆向走势不是波段（无计数、无守护点），所以出生要另造装置，并带来过渡区 / 门禁 / 作废 / 候选。
统一 what-if（本脚本）：上涨小波段死那根，下跌小波段同根出生（反之镜像）。只用一套机制：
    ① 新波段出生根 = 击穿根；新高（低）第 1 只 = 击穿根。
    ② 出生守护点 = 死去那条波段的最终极值（上涨波段死 → 新下跌波段的 LH(1) = 旧顶），不等确认。
       这正是现行"出生守护点 = 盘整低点（逆向走势的最终低点）"的镜像。
    ③ 之后守护点随最近确认的 LH / HL 上（下）移，k=2 分形，与现行完全相同。
    ④ 同根先记后死（P31）照旧：击穿根若同时刷新极值，先记一只再死。
    无盘整、无门禁、无过渡区、无同向重生（方向严格交替）。冷启动第一根沿用现行出生，之后全走统一机制。

对比口径（与现行产物同一份价格）：
    波段数、只数分布、过渡 bar 占比、出生时点差（统一 − 现行）、配对波段极值是否同一根、大波段倒算继承占比。

用法：python lab/whatif_unified_birth.py
输出：data/processed/whatif_unified_birth_20261202/summary.json
"""
import collections
import csv
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf.core import _px, small_run, small_waves, big_run, _refresh_count  # noqa: E402

MATCH_WIN = 30      # 出生时点差在此窗口内算配对
OUT_DIR = os.path.join(ROOT, 'data', 'processed', 'whatif_unified_birth_20261202')


def unified_waves(H, L, seed):
    """统一机制的小波段。seed = (b, dir, guard)，取现行第一次出生。"""
    n = len(H)
    b0, d0, g0 = seed
    out = []
    st = dict(dir=d0, b=b0, n=1, guard=g0, guard0=g0, ext=H[b0] if d0 == 'UP' else L[b0],
              ext_i=b0, last_frac=b0, hl=1)
    for i in range(b0 + 1, n):
        u = st['dir'] == 'UP'
        adv = H[i] > st['ext'] if u else L[i] < st['ext']
        if adv:
            st['n'] += 1
            st['ext'] = H[i] if u else L[i]
            st['ext_i'] = i
        if i - 2 > st['last_frac'] and i - 2 >= 2:
            frac = (all(L[i - 2] < L[t] for t in range(i - 4, i + 1) if t != i - 2) if u else
                    all(H[i - 2] > H[t] for t in range(i - 4, i + 1) if t != i - 2))
            if frac:
                cand = L[i - 2] if u else H[i - 2]
                st['last_frac'] = i - 2
                if (cand > st['guard']) if u else (cand < st['guard']):
                    st['guard'] = cand
                    st['hl'] += 1
        dead = L[i] < st['guard'] if u else H[i] > st['guard']
        if dead:
            out.append(dict(dir=st['dir'], b=st['b'], d=i, n=st['n'], ext_i=st['ext_i'],
                            guard=st['guard0'], final_guard=st['guard'], hl=st['hl'], ambig=bool(adv)))
            nd = 'DN' if u else 'UP'
            st = dict(dir=nd, b=i, n=1, guard=st['ext'], guard0=st['ext'],
                      ext=L[i] if nd == 'DN' else H[i], ext_i=i, last_frac=i, hl=1)
    out.append(dict(dir=st['dir'], b=st['b'], d=None, n=st['n'], ext_i=st['ext_i'],
                    guard=st['guard0'], final_guard=st['guard'], hl=st['hl']))
    return out


def big_run_unified(H, L, SW):
    """big_run 的同根出生版：现行 big_run 在循环末尾读 SW[k] 找"这根死的同向小波段"，
    默认死亡与重生不同根（过渡区隔开）。统一机制下死亡与反向出生同根，SW[k] 已是新生儿，
    要连同 SW[k-1] 一起看。其余逐行同 malf/core.py::big_run。"""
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
            if cur is not None and cur['dir'] != big['dir']:
                cu = cur['dir'] == 'UP'
                cnt0 = _refresh_count(H if cu else L, cur['b'], i, cu)
                big = dict(dir=cur['dir'], b=cur['b'], since=i, guard=cur['guard'], cnt=cnt0, nsw=1, by_kill=True,
                           ext=max(H[cur['b']:i + 1]) if cu else min(L[cur['b']:i + 1]),
                           sw=[k], moves=[], newbars=[], tops=[], cnt0=cnt0)
                tops, pend, maxtop = [], None, None
            else:
                big = None
        if big is not None:
            for kk in (k, k - 1):      # 同根出生：死掉的那条可能是 SW[k-1]
                if kk < 0:
                    continue
                sk = SW[kk]
                if sk['d'] != i or sk['dir'] != big['dir']:
                    continue
                bu = big['dir'] == 'UP'
                j = (max if bu else min)(range(sk['b'], i + 1), key=lambda t: H[t] if bu else L[t])
                top = (j, H[j] if bu else L[j], sk['n'])
                is_max = (H[j] >= big['ext'] if bu else L[j] <= big['ext'])
                tops.append(top)
                big['tops'].append(dict(j=j, price=top[1], n=top[2], is_max=is_max))
                if is_max:
                    maxtop = top
    return bigs, big


def _ext_i(H, L, w, n):
    end = w['d'] if w.get('d') is not None else n - 1
    if w['dir'] == 'UP':
        return max(range(w['b'], end + 1), key=lambda t: H[t])
    return min(range(w['b'], end + 1), key=lambda t: L[t])


def analyze(bars):
    H = [_px(b[2]) for b in bars]
    L = [_px(b[3]) for b in bars]
    n = len(bars)
    ev, snaps = small_run(bars)
    cur = small_waves(ev)
    born = [e for e in ev if e['kind'] == 'born']
    if not born:
        return collections.Counter(), None
    first = born[0]
    uni = unified_waves(H, L, (first['i'], first['dir'], first['guard']))
    for w in cur:
        w['ext_i'] = _ext_i(H, L, w, n)

    r = collections.Counter()
    r['symbols'] += 1
    r['bars_after_first'] = n - first['i']
    r['transition_bars'] = sum(1 for i in range(first['i'], n) if snaps[i] is None)
    for name, ws in (('cur', cur), ('uni', uni)):
        for w in ws:
            r[name + '_waves'] += 1
            r[name + '_n_' + str(min(w['n'], 10))] += 1
            r[name + '_nsum'] += w['n']
            r[name + '_hl1'] += int(w.get('hl', 1) == 1)
            if name == 'uni':
                r['uni_ambig'] += int(bool(w.get('ambig')))
            if w.get('d') is not None:
                r[name + '_life_' + str(min(w['d'] - w['b'], 10))] += 1
                r[name + '_lifesum'] += w['d'] - w['b']
    r['cur_same_rebirth'] = sum(1 for e in born if e.get('same'))
    r['cur_ambig'] = sum(1 for e in ev if e['kind'] == 'dead' and e.get('ambig'))

    # 出生配对：每条统一波段，找最近的同向现行波段
    used = set()
    for w in uni:
        best, bi = None, None
        for j, c in enumerate(cur):
            if c['dir'] != w['dir']:
                continue
            lag = w['b'] - c['b']
            if abs(lag) <= MATCH_WIN and (best is None or abs(lag) < abs(best)):
                best, bi = lag, j
        if best is None:
            r['pair_unmatched'] += 1
            continue
        used.add(bi)
        r['pair_matched'] += 1
        key = ('0' if best == 0 else '1-2' if abs(best) <= 2 else '3-5' if abs(best) <= 5
               else '6-10' if abs(best) <= 10 else '11-30')
        r['lag_' + key] += 1
        r['lag_earlier' if best < 0 else 'lag_same' if best == 0 else 'lag_later'] += 1
        r['lag_abs_sum'] += abs(best)
        if cur[bi]['ext_i'] == w['ext_i']:
            r['pair_same_extreme'] += 1
        r['pair_n_cur'] += cur[bi]['n']
        r['pair_n_uni'] += w['n']
    r['cur_only'] = len(cur) - len(used)

    # 大波段：同一套 big_run 规则，分别喂现行 / 统一的小波段
    for name, sw in (('cur', cur), ('uni', uni)):
        bigs, alive = big_run_unified(H, L, sw) if name == 'uni' else big_run(H, L, sw)
        allb = bigs + ([alive] if alive is not None else [])
        for w in allb:
            r['big_' + name] += 1
            r['big_' + name + '_bykill'] += int(w['by_kill'])
            r['big_' + name + '_cnt_sum'] += w['cnt']
            r['big_' + name + '_nsw_sum'] += w['nsw']
            if w.get('d') is not None:
                r['big_' + name + '_life_sum'] += w['d'] - w['since']
                r['big_' + name + '_dead'] += 1
    return r, dict(cur=cur, uni=uni)


def load_600519():
    p = os.path.join(ROOT, '.workbuddy', 'tmp', '600519_2015_2026.json')
    return [tuple(x) for x in json.load(io.open(p, encoding='utf-8'))]


def load_314():
    by = collections.OrderedDict()
    with io.open(os.path.join(ROOT, 'data', 'raw', 'bars.csv'), encoding='utf-8') as f:
        for r in csv.DictReader(f):
            by.setdefault(r['symbol'], []).append(
                (r['date'], float(r['open']), float(r['high']), float(r['low']), float(r['close'])))
    for s in by:
        by[s].sort(key=lambda x: x[0])
    return by


def pct(a, b):
    return round(100.0 * a / b, 1) if b else None


def _med_bucket(tot, pre):
    total = sum(tot[pre + str(k)] for k in range(11))
    acc = 0
    for k in range(11):
        acc += tot[pre + str(k)]
        if acc * 2 >= total:
            return k
    return None


def summarize(name, tot):
    print('\n== %s ==' % name)
    cw, uw = max(1, tot['cur_waves']), max(1, tot['uni_waves'])
    bc, bu = max(1, tot['big_cur']), max(1, tot['big_uni'])
    rows = [
        ('标的数 / 小波段数', '%d / %d' % (tot['symbols'], tot['cur_waves']), '%d' % tot['uni_waves']),
        ('  每只标的波段数', round(tot['cur_waves'] / max(1, tot['symbols']), 1),
         round(tot['uni_waves'] / max(1, tot['symbols']), 1)),
        ('  只数中位', _med_bucket(tot, 'cur_n_'), _med_bucket(tot, 'uni_n_')),
        ('  只记 1 只就死 %', pct(tot['cur_n_1'], tot['cur_waves']), pct(tot['uni_n_1'], tot['uni_waves'])),
        ('  寿命 ≤3 根 %', pct(sum(tot['cur_life_%d' % k] for k in range(4)), tot['cur_waves']),
         pct(sum(tot['uni_life_%d' % k] for k in range(4)), tot['uni_waves'])),
        ('  守护点上移过的波段（hl≥2）%', pct(tot['cur_waves'] - tot['cur_hl1'], tot['cur_waves']),
         pct(tot['uni_waves'] - tot['uni_hl1'], tot['uni_waves'])),
        ('  同根推进+击穿（P31）%', pct(tot['cur_ambig'], tot['cur_waves']), pct(tot['uni_ambig'], tot['uni_waves'])),
        ('大波段数', tot['big_cur'], tot['big_uni']),
        ('  倒算继承占比 %', pct(tot['big_cur_bykill'], tot['big_cur']), pct(tot['big_uni_bykill'], tot['big_uni'])),
        ('  平均只数', round(tot['big_cur_cnt_sum'] / bc, 1), round(tot['big_uni_cnt_sum'] / bu, 1)),
        ('  平均含同向小波段数', round(tot['big_cur_nsw_sum'] / bc, 2), round(tot['big_uni_nsw_sum'] / bu, 2)),
        ('  可知后平均寿命（根）', round(tot['big_cur_life_sum'] / max(1, tot['big_cur_dead']), 1),
         round(tot['big_uni_life_sum'] / max(1, tot['big_uni_dead']), 1)),
    ]
    print('%-28s %16s %16s' % ('指标', '现行 v3.1', '统一 what-if'))
    for row in rows:
        print('%-28s %16s %16s' % row)
    print('过渡 bar 占比（现行）%s%%；同向重生 %s 条 = %s%%（统一机制下恒为 0）' % (
        pct(tot['transition_bars'], tot['bars_after_first']), tot['cur_same_rebirth'],
        pct(tot['cur_same_rebirth'], tot['cur_waves'])))
    m = tot['pair_matched']
    print('出生配对：%d 对，未配上 %d，现行独有 %d' % (m, tot['pair_unmatched'], tot['cur_only']))
    print('  时点差：同根 %s%%｜1–2 根 %s%%｜3–5 根 %s%%｜6–10 根 %s%%｜11–30 根 %s%%' % tuple(
        pct(tot['lag_' + k], m) for k in ('0', '1-2', '3-5', '6-10', '11-30')))
    print('  统一更早 %s%% / 统一更晚 %s%%；绝对差均值 %.1f 根' % (
        pct(tot['lag_earlier'], m), pct(tot['lag_later'], m), tot['lag_abs_sum'] / max(1, m)))
    print('  配对波段极值同一根 %s%%；配对只数 现行 %.2f → 统一 %.2f' % (
        pct(tot['pair_same_extreme'], m), tot['pair_n_cur'] / max(1, m), tot['pair_n_uni'] / max(1, m)))


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    mout, _ = analyze(load_600519())
    summarize('600519 茅台 2015–2026', mout)
    tot = collections.Counter()
    by = load_314()
    for s in by:
        r, _ = analyze(by[s])
        tot.update(r)
    summarize('314 只 2020–2024', tot)
    with io.open(os.path.join(OUT_DIR, 'summary.json'), 'w', encoding='utf-8') as f:
        json.dump(dict(moutai_600519=dict(mout), sample_314=dict(tot), match_window=MATCH_WIN),
                  f, ensure_ascii=False, indent=1)
    print('\nwritten', os.path.join(OUT_DIR, 'summary.json'))


if __name__ == '__main__':
    main()
