"""真实次日 diff（同日重算版）：排除"跨数据版本重算"造成的虚拟换向。

背景：`state_2026-11-27.csv` 是 11-27 当晚用"截至 11-27"的序列算的，
      `state_2026-11-30.csv` 是 11-30 用"截至 11-30"的序列算的。
      两份文件的差（2 层 dir 变化 250 只）里混着两件事：
        (a) 11-30 新增一根 bar 引发的真实判定变化；
        (b) 新数据加入后引擎对历史波段重新划分，使"11-27 那天的状态"本身被改写（重算噪声）。
      只比两份文件分不开这两者。本脚本对每只股票在同一份数据上做两次重算：
        A = 引擎(bars[:i27+1])   B = 引擎(bars)
      再比 A/B 末根状态 —— 这是"同一数据口径下的真实次日变化"。

用法：python lab\\state_pair_diff.py
产物：data/processed/state_pair_20261201/{summary.json, by_symbol.csv}
"""
import collections
import csv
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf.core import (small_run, small_waves, big_run, big_snaps, _px,
                       cum_gap, layer_relation)  # noqa: E402
from lab.daily_state import load_bars, read_day  # noqa: E402

OUT = os.path.join(ROOT, 'data', 'processed', 'state_pair_20261201')
PREV = '2026-11-27'
CUR = '2026-11-30'


def snap(bars, H, L, CAL_IDX):
    ev, ss = small_run(bars)
    SW = small_waves(ev)
    bigs, alive = big_run(H, L, SW)
    sn_b = big_snaps(H, L, bigs, alive)
    cg = cum_gap([b[0] for b in bars], CAL_IDX)
    last = len(bars) - 1
    s = ss[last] if ss else None
    b = sn_b[last] if sn_b else None
    if s is not None:
        s = dict(s)
        s['gap_bars'] = cg[last]
    if b is not None:
        b = dict(b)
        b['gap_bars'] = cg[last]
    rel = None if (s is None or b is None) else layer_relation(s, b)
    return s, b, rel, bars[last][0]


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    rows, syms = load_bars(limit, verbose=True)
    CAL = [r[0] for r in (read_day('sh', '000001') or [])]
    CAL_IDX = {d: k for k, d in enumerate(CAL)}

    trans = collections.Counter()        # 真实 dir 变化
    rewrite = 0                          # 11-27 当天状态被重算改写的只数（A vs B 在 PREV 那根不同 → 用 state 文件）
    no_bar = 0
    skipped = 0
    rows_out = []

    for n, s in enumerate(syms, 1):
        bars = rows[s]
        if len(bars) < 3:
            skipped += 1
            continue
        dates = [b[0] for b in bars]
        if dates[-1] != CUR:
            no_bar += 1
            continue
        try:
            i27 = len(dates) - 1 - dates[::-1].index(PREV)
        except ValueError:
            skipped += 1
            continue
        if i27 < 1:
            skipped += 1
            continue
        H = [_px(b[2]) for b in bars]
        L = [_px(b[3]) for b in bars]
        try:
            sa, ba, ra, da = snap(bars[:i27 + 1], H[:i27 + 1], L[:i27 + 1], CAL_IDX)
            sb, bb, rb, db = snap(bars, H, L, CAL_IDX)
        except Exception:
            skipped += 1
            continue

        pa = (ba or {}).get('dir') or 'EMPTY'
        pb = (bb or {}).get('dir') or 'EMPTY'
        if pa != pb:
            trans['%s>%s' % (pa, pb)] += 1
        fa = (ba or {}).get('phase') or '-'
        fb = (bb or {}).get('phase') or '-'
        trans['phase:%s>%s' % (fa, fb)] += 1
        rows_out.append([s, da, db, pa, pb, fa, fb,
                         (ba or {}).get('n'), (bb or {}).get('n'),
                         (ba or {}).get('gap_bars'), (bb or {}).get('gap_bars'),
                         (ra or {}).get('rel'), (rb or {}).get('rel')])
        if n % 500 == 0:
            print('  %d/%d 只  %.0fs' % (n, len(syms), time.time() - t0), flush=True)

    d = collections.Counter()
    for r in rows_out:
        if r[3] != r[4]:
            d['%s>%s' % (r[3], r[4])] += 1

    summary = dict(
        generated=time.strftime('%Y-%m-%d %H:%M'),
        prev=PREV, cur=CUR,
        processed=len(rows_out), no_new_bar=no_bar, skipped=skipped,
        real_dir_flips=sum(d.values()), real_dir_breakdown=dict(d),
        gap_bars_increase=sum(1 for r in rows_out if (r[9] or 0) < (r[10] or 0)),
        seconds=round(time.time() - t0, 1),
    )
    with open(os.path.join(OUT, 'by_symbol.csv'), 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['symbol', 'date_from', 'date_to', 'big_dir_from', 'big_dir_to',
                    'phase_from', 'phase_to', 'n_from', 'n_to', 'gap_from', 'gap_to',
                    'rel_from', 'rel_to'])
        for r in rows_out:
            w.writerow(r)
    with open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8') as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
