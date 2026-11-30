"""大波段换向频率基线（V-07 后续观察项）。

问题：2026-11-30 当日大波段换向 250 只（活 5,322，占 4.7%），这个量级算不算异常？
做法：对全历史逐 bar 复算大波段方向，统计"每日换向只数"的时间序列，再取 11-30 的分位。
口径：与 `daily_state.py` 一致——同一标的相邻两根 bar 的 big.dir 变化（空 <-> UP/DN、UP <-> DN 都算），
     当日有效只数 = 当日有 bar 的标的数；换向率 = 换向只数 / 有效只数。
     只报频率与分位，不做显著性检验（单市场时间序列，样本不独立）。

用法：python lab\\flip_baseline.py
产物：data/processed/flip_baseline_20261201/{flip_daily.csv,summary.json}
"""
import collections
import csv
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf.core import small_run, small_waves, big_run, big_snaps, attach_gap_bars, cum_gap  # noqa: E402
from lab.daily_state import load_bars, read_day  # noqa: E402

OUT = os.path.join(ROOT, 'data', 'processed', 'flip_baseline_20261201')

LAB = {'': 'EMPTY'}


def tag(d):
    return LAB.get(d or '', d or 'EMPTY')


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    rows, syms = load_bars(limit, verbose=True)
    cal_rows = read_day('sh', '000001') or []
    CAL_IDX = {r[0]: k for k, r in enumerate(cal_rows)}

    active = collections.Counter()          # date -> 有 bar 的标的数
    flips = collections.Counter()           # (date, from, to) -> 只数
    gapflip = collections.Counter()         # 换向且跨停牌（gap_bars 增加）的只数，用于剔除"停牌复牌伪换向"

    for n, s in enumerate(syms, 1):
        bars = rows[s]
        if len(bars) < 2:
            continue
        try:
            H = [b[2] for b in bars]
            L = [b[3] for b in bars]
            ev, snaps_s = small_run(bars)
            SW = small_waves(ev)
            bigs, alive = big_run(H, L, SW)
            snaps_b = big_snaps(H, L, bigs, alive)
            if CAL_IDX:
                cg = cum_gap([b[0] for b in bars], CAL_IDX)
                attach_gap_bars(snaps_b, cg)
        except Exception:
            continue

        for i, b in enumerate(bars):
            active[b[0]] += 1
            if i == 0:
                continue
            prev = snaps_b[i - 1]
            cur = snaps_b[i]
            pd = prev['dir'] if prev else None
            cd = cur['dir'] if cur else None
            if pd == cd:
                continue
            flips[(b[0], tag(pd), tag(cd))] += 1
            if cur and cur.get('gap_bars') and prev and prev.get('gap_bars') is not None:
                if cur['gap_bars'] > prev['gap_bars']:
                    gapflip[(b[0], tag(pd), tag(cd))] += 1
        if n % 500 == 0:
            print('  %d/%d 只  %.0fs' % (n, len(syms), time.time() - t0), flush=True)

    # 汇总成每日一行
    dates = sorted(active)
    per = collections.defaultdict(lambda: collections.Counter())
    for (d, a, b), v in flips.items():
        per[d]['n_flip'] += v
        per[d]['f_%s>%s' % (a, b)] += v
        if gapflip.get((d, a, b)):
            per[d]['n_flip_after_gap'] += gapflip[(d, a, b)]
    csvp = os.path.join(OUT, 'flip_daily.csv')
    keys = ['n_active', 'n_flip', 'n_flip_after_gap', 'flip_rate',
            'f_EMPTY>UP', 'f_EMPTY>DN', 'f_UP>EMPTY', 'f_DN>EMPTY', 'f_UP>DN', 'f_DN>UP']
    with open(csvp, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['date'] + keys)
        for d in dates:
            c = per[d]
            na = active[d]
            w.writerow([d, na, c['n_flip'], c['n_flip_after_gap'],
                        ('%.4f' % (c['n_flip'] / na)) if na else '',
                        c['f_EMPTY>UP'], c['f_EMPTY>DN'], c['f_UP>EMPTY'], c['f_DN>EMPTY'],
                        c['f_UP>DN'], c['f_DN>UP']])

    # 分位：只看 2010 以后（早期标的少、结构口径随历史不同，单列参考）
    def stats(series):
        v = sorted(series)
        n = len(v)
        if not n:
            return None
        return dict(n=n, p50=v[n // 2], p90=v[int(n * .9)], p95=v[int(n * .95)], p99=v[int(n * .99)],
                    max=v[-1], mean=round(sum(v) / n, 1))

    target = '2026-11-30'
    allv = [(d, per[d]['n_flip']) for d in dates]
    modern = [(d, per[d]['n_flip']) for d in dates if d >= '2010-01-01']
    recent5 = [(d, per[d]['n_flip']) for d in dates if d >= '2021-01-01']
    tval = per[target]['n_flip'] if target in per else None
    tac = active[target]

    def rank(vals, tail):
        s = sorted(vals)
        k = sum(1 for x in s if x < tail)
        return dict(below=k, equal=sum(1 for x in s if x == tail), n=len(s), pct_below=round(100 * k / len(s), 2))

    summary = dict(
        generated=time.strftime('%Y-%m-%d %H:%M'),
        target=target, target_active=tac, target_flip=tval,
        target_rate=round(tval / tac, 4) if tval and tac else None,
        target_breakdown={k.split('f_')[1]: per[target][k] for k in per[target] if k.startswith('f_')},
        target_after_gap=per[target]['n_flip_after_gap'],
        dist_all=stats([v for _, v in allv]),
        dist_2010=stats([v for _, v in modern]),
        dist_2021=stats([v for _, v in recent5]),
        rank_all=rank([v for _, v in allv], tval),
        rank_2010=rank([v for _, v in modern], tval),
        rank_2021=rank([v for _, v in recent5], tval),
        days=len(dates), first=dates[0], last=dates[-1], seconds=round(time.time() - t0, 1),
    )
    with open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8') as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
