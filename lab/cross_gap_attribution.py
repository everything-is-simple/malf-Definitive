"""R2 早期跨缺口归因 v2（T-58，2026-12-01）。

v1 教训：已死波段的终点是方向翻转点而非股票末根，v1 按"末根长停"分类全部落空
（40,513 条全为 mid_life）。真正的线索在均值：早期跨缺口波段均摊缺口 3.4 个
交易日，2005+ 均摊 19.2 天 —— 早期是"多次短停"，晚期是"少数长停"。

v2 改为按缺口长度分布归因：
  对每条跨缺口已死波段，逐区间统计"股票缺席的市场交易日数"（= 日历位置差-1），
  按 seg 汇总区间长度直方图（条数占比 + 缺口日占比），并给出缺口日贡献 Top15 个股。
  波段级再按最长单区间分桶：short<=7 / medium 8-30 / long 31-100 / xlong>100。

口径与 gap_remain_audit.py 一致：日历=sh000001；跨缺口=波段区间内存在缺口；
缺口日数=Σ(位置差-1)=股票缺席的市场交易日数。只报频率与分布，不给概率、不做显著性。

用法：python lab\\cross_gap_attribution.py
产物：data/processed/cross_gap_attribution_20261201/{waves.csv, summary.json}
"""
import csv
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf.core import small_run, small_waves, big_run, _px, cum_gap  # noqa: E402
from lab.daily_state import load_bars, read_day  # noqa: E402

OUT = os.path.join(ROOT, 'data', 'processed', 'cross_gap_attribution_20261201')
TAIL_SPLIT = os.path.join(ROOT, 'data', 'processed', 'delist_split_20261201', 'tail_split.csv')

BUCKETS = ((1, 1), (2, 2), (3, 5), (6, 10), (11, 30), (31, 100), (101, None))


def bucket_of(n):
    for lo, hi in BUCKETS:
        if n >= lo and (hi is None or n <= hi):
            return '%d-%s' % (lo, hi if hi is not None else '+')
    return '?'


def year_of(d):
    return int(str(d)[:4]) if d else 0


def norm(s):
    return str(s).split('.')[0]


def d2i(s):
    return int(str(s).replace('-', ''))


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)

    stale = {}
    with open(TAIL_SPLIT, encoding='utf-8-sig') as fh:
        for r in csv.DictReader(fh):
            stale[norm(r['code'])] = dict(verdict=r['verdict'], delist_date=r['delist_date'])

    rows, syms = load_bars(0, verbose=True)
    cal_rows = read_day('sh', '000001') or []
    CAL_IDX = {r[0]: k for k, r in enumerate(cal_rows)}

    out_rows = []
    hist = {}        # (seg, bucket) -> [n_intervals, days]
    contrib = {}     # (seg, sym) -> [gap_days, n_waves]
    wave_bucket = {} # (seg, wbucket) -> n

    for n, s in enumerate(syms, 1):
        bars = rows[s]
        if len(bars) < 2:
            continue
        key = norm(s)
        try:
            intdates = [d2i(b[0]) for b in bars]
            cg = cum_gap(intdates, CAL_IDX)
            ev, _ = small_run(bars)
            SW = small_waves(ev)
            bigs, _alive = big_run([_px(b[2]) for b in bars], [_px(b[3]) for b in bars], SW)
        except Exception:
            continue
        nb = len(bars)
        info = stale.get(key)

        for w in bigs:
            b = w['b']
            d = w['d'] if w['d'] is not None else nb - 1
            if d <= b:
                continue
            g = cg[d] - cg[b]
            if g <= 0:
                continue
            seg = '1990-2004' if year_of(bars[b][0]) <= 2004 else '2005+'
            iv_sizes = [cg[i] - cg[i - 1] for i in range(b + 1, d + 1) if cg[i] > cg[i - 1]]
            mx = max(iv_sizes)
            mb = bucket_of(mx)
            wave_bucket[(seg, mb)] = wave_bucket.get((seg, mb), 0) + 1
            for v in iv_sizes:
                h = hist.setdefault((seg, bucket_of(v)), [0, 0])
                h[0] += 1
                h[1] += v
            c = contrib.setdefault((seg, key), [0, 0])
            c[0] += g
            c[1] += 1
            out_rows.append([s, bars[b][0], bars[d][0], d - b + 1, w.get('dir'),
                             g, len(iv_sizes), mx, mb, int(d == nb - 1),
                             (info or {}).get('verdict', ''), (info or {}).get('delist_date', ''), seg])
        if n % 500 == 0:
            print('  %d/%d  %.0fs' % (n, len(syms), time.time() - t0), flush=True)

    with open(os.path.join(OUT, 'waves.csv'), 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['symbol', 'wave_start', 'wave_end', 'bars', 'dir', 'gap_days',
                    'n_gaps', 'max_gap', 'max_bucket', 'd_is_last', 'verdict',
                    'delist_date', 'seg'])
        w.writerows(sorted(out_rows, key=lambda r: (r[12], -r[5])))

    segs = ('1990-2004', '2005+')
    seg_blk = {}
    for seg in segs:
        all_n = sum(v[0] for (sg, _b), v in hist.items() if sg == seg)
        all_d = sum(v[1] for (sg, _b), v in hist.items() if sg == seg)
        wb_all = sum(v for (sg, _b), v in wave_bucket.items() if sg == seg)
        seg_blk[seg] = dict(
            intervals=dict(all=all_n, days=all_d,
                           by_bucket={b: dict(n=v[0], n_pct=round(100.0 * v[0] / all_n, 2),
                                              days=v[1], days_pct=round(100.0 * v[1] / all_d, 2))
                                      for (sg, b), v in sorted(hist.items()) if sg == seg}),
            waves_by_max_gap={b: dict(n=v, n_pct=round(100.0 * v / wb_all, 2))
                              for (sg, b), v in sorted(wave_bucket.items()) if sg == seg},
            top_contrib=sorted(((k[1], v[0], v[1]) for k, v in contrib.items() if k[0] == seg),
                               key=lambda x: -x[1])[:15])

    summary = dict(
        generated=time.strftime('%Y-%m-%d %H:%M'),
        gap_unit='股票缺席的市场交易日数(日历位置差-1)',
        wave_buckets='short<=7 / medium 8-30 / long 31-100 / xlong>100 (按波段最长单区间)',
        segs=seg_blk,
        waves_rows=len(out_rows),
        seconds=round(time.time() - t0, 1),
    )
    with open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8') as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
