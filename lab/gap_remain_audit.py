"""AQ-11 遗留三项审计（2026-12-01）。

补 `11-AQ11…` §5「未覆盖」里的三条空白：
  R1 活波段跨缺口：仍存活到数据末的大波段里，有多少跨过停牌缺口（第 2 段只统计了已死波段）
  R2 1990–2004 已死波段：第 2 段只从 2005 起算，补早期区间
  R3 尾部缺口拆解：347 只 / 651,087 天，按"末根日期"分桶，粗拆退市 vs 长期停牌

口径（与 AQ-11 v1 一致）：日历 = sh000001.day 唯一来源；缺口 = 相邻两根 bar 在日历上的位置差 > 1；
跨缺口 = 波段 bar 区间 [b, end] 内存在缺口（缺口日数 = Σ(位置差-1)）；
只报频率与分布，不给概率、不做显著性检验。

用法：python lab\\gap_remain_audit.py
产物：data/processed/gap_remain_20261201/{summary.json, tail_gap_by_year.csv, alive_cross.csv}
"""
import bisect
import collections
import csv
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf.core import small_run, small_waves, big_run, _px, cum_gap  # noqa: E402
from lab.daily_state import load_bars, read_day  # noqa: E402

OUT = os.path.join(ROOT, 'data', 'processed', 'gap_remain_20261201')


def year_of(d):
    return int(str(d)[:4]) if d else 0


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    rows, syms = load_bars(limit, verbose=True)
    cal_rows = read_day('sh', '000001') or []
    CAL = [r[0] for r in cal_rows]
    CAL_IDX = {d: k for k, d in enumerate(CAL)}
    cal_last = len(CAL) - 1

    dead = collections.Counter()
    alive = collections.Counter()
    alive_cross_rows = []
    tail = collections.Counter()
    tail_bars = collections.Counter()
    outside = 0

    for n, s in enumerate(syms, 1):
        bars = rows[s]
        if len(bars) < 2:
            continue
        try:
            H = [_px(b[2]) for b in bars]
            L = [_px(b[3]) for b in bars]
            intdates = [int(str(b[0]).replace('-', '')) for b in bars]
            cg = cum_gap(intdates, CAL_IDX)
            outside += sum(1 for d in intdates if d not in CAL_IDX)
            ev, _ = small_run(bars)
            SW = small_waves(ev)
            bigs, alive_w = big_run(H, L, SW)
        except Exception:
            continue

        def span_gap(i0, i1):
            return cg[i1] - cg[i0] if i1 > i0 else 0

        # R2 / 已死波段
        for w in bigs:
            b, d = w['b'], (w['d'] if w['d'] is not None else len(bars) - 1)
            y = year_of(bars[b][0])
            seg = '1990-2004' if y <= 2004 else '2005+'
            g = span_gap(b, d)
            dead[(seg, 'all')] += 1
            dead[(seg, 'bars')] += d - b + 1
            if g > 0:
                dead[(seg, 'cross')] += 1
                dead[(seg, 'cross_days')] += g
                dead[(seg, 'cross_max')] = max(dead[(seg, 'cross_max')], g)

        # R1 活波段
        if alive_w is not None:
            b = alive_w['b']
            d = len(bars) - 1
            g = span_gap(b, d)
            alive['all'] += 1
            alive['bars'] += d - b + 1
            if g > 0:
                alive['cross'] += 1
                alive['cross_days'] += g
                alive_cross_rows.append([s, bars[b][0], bars[d][0], d - b + 1, alive_w['dir'], g])

        # R3 尾部缺口
        lastd = intdates[-1]
        k = CAL_IDX.get(lastd)
        if k is None:
            k = bisect.bisect_left(CAL, lastd) - 1
        t = cal_last - k
        if t > 0:
            tail['syms'] += 1
            tail['bars'] += t
            yl = year_of(bars[-1][0])
            tail_bars[yl] += 1
            tail_bars[('days', yl)] += t

        if n % 500 == 0:
            print('  %d/%d 只  %.0fs' % (n, len(syms), time.time() - t0), flush=True)

    # 尾部缺口按末根年份
    ycsv = os.path.join(OUT, 'tail_gap_by_year.csv')
    with open(ycsv, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['last_year', 'syms', 'tail_gap_days'])
        for y in sorted(k for k in tail_bars if isinstance(k, int)):
            w.writerow([y, tail_bars[y], tail_bars[('days', y)]])

    acsv = os.path.join(OUT, 'alive_cross.csv')
    with open(acsv, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['symbol', 'wave_start', 'last_bar', 'bars', 'dir', 'gap_days'])
        for r in sorted(alive_cross_rows, key=lambda x: -x[5]):
            w.writerow(r)

    def blk(c, seg):
        a = c[(seg, 'all')]
        return dict(all=a, cross=c[(seg, 'cross')],
                    cross_pct=round(100.0 * c[(seg, 'cross')] / a, 2) if a else None,
                    cross_days=c[(seg, 'cross_days')], cross_max=c[(seg, 'cross_max')],
                    bars=c[(seg, 'bars')],
                    gap_share=round(100.0 * c[(seg, 'cross_days')] / c[(seg, 'bars')], 3) if c[(seg, 'bars')] else None)

    summary = dict(
        generated=time.strftime('%Y-%m-%d %H:%M'),
        universe=dict(syms=len(syms), bars=sum(len(v) for v in rows.values()),
                      cal_days=len(CAL), cal_first=CAL[0], cal_last=CAL[-1],
                      bars_outside_calendar=outside),
        R2_dead_1990_2004=blk(dead, '1990-2004'),
        R2_dead_2005plus=blk(dead, '2005+'),
        R1_alive=dict(all=alive['all'], cross=alive['cross'],
                      cross_pct=round(100.0 * alive['cross'] / alive['all'], 2) if alive['all'] else None,
                      cross_days=alive['cross_days'], bars=alive['bars'],
                      gap_share=round(100.0 * alive['cross_days'] / alive['bars'], 3) if alive['bars'] else None),
        R3_tail=dict(syms=tail['syms'], days=tail['bars'],
                     by_year={y: tail_bars[y] for y in sorted(k for k in tail_bars if isinstance(k, int))}),
        seconds=round(time.time() - t0, 1),
    )
    with open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8') as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
