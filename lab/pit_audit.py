"""T-137. Offline point-in-time probes. No sync, production writes or strategy runs."""
import argparse
from bisect import bisect_left, bisect_right, insort
from collections import Counter
import hashlib
import json
from pathlib import Path
import platform
import struct
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build_history as history
import daily_state as daily
from malf import core, service

END = 20261218
ANCHOR = 20201231
STOCKS = ('600000.SH', '000001', '600519.SH')
IDS = dict(source_run_id='pit-current-vintage', run_id='pit-replay', sample_version='pit-subset')
LAYERS = ('small', 'big')


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def compare(expected, actual):
    """Compare values including nulls, types, ordering and surplus/missing rows."""
    fields = Counter()
    first = None
    if len(expected) != len(actual):
        fields['row_count'] = abs(len(expected) - len(actual))
        first = [len(expected), len(actual)]
    for a, b in zip(expected, actual):
        for k in a.keys() | b.keys():
            if k not in a or k not in b or type(a[k]) != type(b[k]) or a[k] != b[k]:
                fields[k] += 1
                if first is None:
                    first = [a.get('symbol'), a.get('bar_dt', a.get('dd')), a.get('layer'), k,
                             a.get(k), b.get(k)]
    return dict(rows=len(expected), differences=dict(fields), first=first)


def source(sym, until=END):
    mkt, code = ('sh' if sym.endswith('.SH') else 'sz'), sym[:6]
    path = Path(history.VIP) / mkt / 'lday' / f'{mkt}{code}.day'
    raw, issues = [], []
    if not path.exists():
        return path, raw, [dict(symbol=sym, date=None, reason='missing_file')]
    for i, (d, o, h, l, c, _, vol, _) in enumerate(struct.iter_unpack('<iiiiifii', path.read_bytes())):
        if d > until:
            continue
        if d < 19900101 or not (0 < l <= min(o, c) <= max(o, c) <= h) or (raw and d <= raw[-1][0]):
            issues.append(dict(symbol=sym, date=d, row=i, reason='invalid_date_order_or_OHLC'))
            continue
        raw.append((d, o / 100, h / 100, l / 100, c / 100, vol))
    return path, raw, issues


def adjusted(sym, events, until, mode='prefix'):
    # Cut off raw rows and events before either adjustment implementation runs.
    _, raw, issues = source(sym, until)
    if issues or not raw:
        raise ValueError((sym, issues[:2]))
    ev = [e for e in events[sym[:6]] if e[0] <= until]
    if mode == 'prices':
        raw = [r if r[0] <= ANCHOR else (r[0], 11., 12., 10., 11., r[5]) for r in raw]
    if mode == 'distribution':
        insort(ev, (20210101, 0., 0., 10., 0.))
    f = history.adj_series(raw, ev)
    if f != daily.adj_series(raw, ev):
        raise ValueError('factor disagreement: ' + sym)
    bars = [(daily.fmt(r[0]), *(round(x * m, 6) for x in r[1:5])) for r, m in zip(raw, f)]
    return bars, f


def merged(deaths):
    return {k: [w for stock in deaths.values() for w in stock[k]] for k in LAYERS}


def replay(events, until, mode='prefix'):
    data = {s: adjusted(s, events, until, mode) for s in STOCKS}
    if mode == 'listing':
        future = [b for b in data[STOCKS[0]][0] if b[0] > daily.fmt(ANCHOR)]
        data['TEST_NEW'] = future, [1.] * len(future)
    deaths = {s: service.collect_dead_waves(s, bars) for s, (bars, _) in data.items()}
    pools = service.build_rank_pools(merged(deaths))
    positions = {s: service.build_wave_positions(s, bars, rank_pools=pools, **IDS)
                 for s, (bars, _) in data.items()}
    return data, deaths, positions


def rank_check(positions, deaths):
    # Independent oracle: no ExpandingPool or pct, deaths sorted by settlement day.
    checks = Counter()
    for layer, waves in merged(deaths).items():
        ordered = sorted(waves, key=lambda w: w['dd'])
        rows = sorted((r for seq in positions.values() for r in seq if r['layer'] == layer),
                      key=lambda r: r['bar_dt'])
        by_dir = {d: ([], []) for d in ('UP', 'DN')}
        j = 0
        for r in rows:
            while j < len(ordered) and ordered[j]['dd'] <= r['bar_dt']:
                w = ordered[j]
                n, span = by_dir[w['dir']]
                insort(n, w['n' if layer == 'small' else 'cnt'])
                insort(span, w['final_span'])
                j += 1
            pools = by_dir[r['direction']] if r['wave_core_state'] == 'alive' else ([], [])
            for pool, target, field in zip(pools, ('new_count', 'no_new_span'), ('update_rank', 'stagnation_rank')):
                expected = None if len(pool) < 30 else round(bisect_left(pool, r[target]) / len(pool), 4)
                checks['null' if expected is None else 'numeric'] += 1
                if expected != r[field]:
                    checks['wrong'] += 1
    return checks


def boundaries(bars, events, positions, out):
    dates = [b[0] for b in bars]
    h, l = ([core._px(r[k]) for r in bars] for k in (2, 3))
    waves, _ = core.big_run(h, l, core.small_waves(core.small_run(bars)[0]))
    w = next(w for w in waves if w['by_kill'] and w['b'] < w['since'] < w['d'] < len(bars)-1
             and dates[w['since']] >= '2020-01-01')
    b, sd, dd = w['b'], w['since'], w['d']
    ex = next(bisect_left(dates, daily.fmt(e[0])) for e in events if 20200101 <= e[0] < END)
    seq = positions[1::2]
    wid = seq[sd]['wave_id']
    case = dict(bd=dates[b], sd=dates[sd], dd=dates[dd], by_kill=w['by_kill'], wave_id=wid,
                ex=dates[ex], initial=w['cnt0'], settled_count=w['cnt'], settled_length=dd-b)
    case['correct'] = (wid is not None and not any(r['wave_id'] == wid for r in seq[:sd])
                       and all(r['wave_id'] == wid for r in seq[sd:dd]) and seq[dd]['wave_id'] != wid
                       and seq[sd]['new_count'] == w['cnt0'] and seq[sd]['confirmed_wave_id'] == wid)
    save(out / 'inheritance.json', dict(case=case, daily=seq[b:dd+1]))
    cuts = {ANCHOR, 20261127} | {int(dates[i+j].replace('-', '')) for i in (sd, dd, ex) for j in (-1, 0, 1)}
    return case, sorted(cuts)


def incremental(data, deaths, positions):
    earlier, states, result = {}, {}, {}
    for s, (bars, _) in data.items():
        _, states[s] = service.build_wave_positions(s, bars[:-20], collect_snapshot=True, **IDS)
        earlier[s] = service.collect_dead_waves(s, bars[:-20])
    dates = sorted({r[0] for bars, _ in data.values() for r in bars[-20:]})
    steps = []
    for dt in dates:
        today = {}
        for s, (bars, _) in data.items():
            n = states[s]['bar_count']
            if n >= len(bars) or bars[n][0] != dt:
                continue
            today[s] = bars[:n+1]
            _, _, added = service.build_wave_positions_resume(s, today[s], json.loads(json.dumps(states[s])),
                                                               collect_dead=True, emit_records=False, **IDS)
            for layer in LAYERS:
                earlier[s][layer].extend(added[layer])
        pools = service.build_rank_pools(merged(earlier))
        for s, prefix in today.items():
            records, states[s] = service.build_wave_positions_resume(s, prefix, json.loads(json.dumps(states[s])),
                                                                      rank_pools=pools, **IDS)
            end = len(prefix) * 2
            steps.append(dict(symbol=s, date=dt, **compare(positions[s][end-2:end], records)))
    for s, (bars, _) in data.items():
        try:
            service.build_wave_positions_resume(s, bars[:-1], states[s], **IDS)
        except ValueError as exc:
            result[s] = str(exc)
    return dict(steps=steps, rejected_future_snapshots=result,
                deaths=[compare(deaths[s][k], earlier[s][k]) for s in data for k in LAYERS])


def left(out, inputs):
    inputs.extend([Path(history.GBBQ), Path(history.__file__), Path(daily.__file__), Path(service.__file__),
                   Path(core.__file__), ROOT / 'malf/percentile.py'])
    events = history.load_gbbq()
    coverage = {}
    for s in (*STOCKS, '301196', '301718', '002518', '601456.SH'):
        path, raw, issues = source(s)
        if path.exists():
            inputs.append(path)
        coverage[s] = dict(first=raw[0][0] if raw else None, last=raw[-1][0] if raw else None,
                           rows=len(raw), issues=issues, oct30_close=next((r[4] for r in raw if r[0] == 20261030), None))
    save(out / 'coverage.json', coverage)
    data, deaths, full = replay(events, END)
    s0 = STOCKS[0]
    case, cuts = boundaries(data[s0][0], events[s0[:6]], full[s0], out)
    ranks = rank_check(full, deaths)
    checks, prices = [], []
    for mode, t in [('prefix', t) for t in cuts] + [(m, ANCHOR) for m in ('prices', 'distribution', 'listing')]:
        date = daily.fmt(t)
        sample, dead, records = replay(events, t if mode == 'prefix' else END, mode)
        for s in sample:
            base = data.get(s, ([], []))
            n = bisect_right([r[0] for r in base[0]], date)
            observed = [r for r in records[s] if r['bar_dt'] <= date]
            check = compare(full.get(s, [])[:2*n], observed)
            check.update(mode=mode, date=date, symbol=s,
                         inputs_equal=all(a[:n] == b[:n] for a, b in zip(base, sample[s])),
                         pools=[compare([w for w in deaths.get(s, {}).get(k, []) if w['dd'] <= date],
                                        [w for w in dead[s][k] if w['dd'] <= date]) for k in LAYERS])
            checks.append(check)
        if t == ANCHOR and mode == 'prefix':
            for bars, seq in ((sample, records), (data, full)):
                ix = len(sample[s0][0])-1
                prices.append(dict(cutoff=bars[s0][0][-1][0], date=date, symbol=s0, factor=bars[s0][1][ix],
                                   hfq_close=bars[s0][0][ix][4], unit=100, layers=seq[s0][2*ix:2*ix+2]))
        print(mode, date, flush=True)
    save(out / 'left_prices.json', prices)
    save(out / 'checks.json', checks)
    inc = incremental(data, deaths, full)
    save(out / 'resume.json', inc)
    seq = full[s0]
    i = next(i for i, r in enumerate(seq) if r['bar_dt'] == daily.fmt(ANCHOR))
    leaked = dict(seq[i], progress_extreme_price=core._px(data[s0][0][i//2+1][4]))
    control = compare([seq[i]], [leaked])
    failed = [c for c in checks if c['differences'] or not c['inputs_equal'] or any(p['differences'] for p in c['pools'])]
    inc_fail = [c for c in inc['steps'] + inc['deaths'] if c['differences']]
    passed = (not failed and not inc_fail and case['correct'] and ranks['numeric'] and not ranks['wrong']
              and len(inc['steps']) == 60 and len(inc['rejected_future_snapshots']) == 3
              and control['differences'] == {'progress_extreme_price': 1})
    return dict(passed=passed, cuts=cuts, case=case, rank_fields=ranks, negative_control=control,
                comparisons={m: sum(c['rows'] for c in checks if c['mode'] == m) for m in sorted({c['mode'] for c in checks})},
                failed=failed, incremental_rows=sum(c['rows'] for c in inc['steps']), incremental_failures=inc_fail)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('probe', choices=['left', 'external', 'reports', 'archive'])
    parser.add_argument('tag', type=str)
    args = parser.parse_args()
    if not args.tag.isalnum():
        parser.error('tag must be alphanumeric')
    out = ROOT / 'data/processed' / f'pit_20261220_{args.probe}_{args.tag}'
    out.mkdir(exist_ok=False)
    start = time.monotonic()
    inputs = [Path(__file__)]
    if args.probe == 'left':
        probe = left
    else:
        from pit_consumers import external, reports, archive
        probe = {'external': external, 'reports': reports, 'archive': archive}[args.probe]
        inputs.append(Path(probe.__code__.co_filename))
    try:
        result = probe(out, inputs)
        save(out / 'summary.json', result)
        print(json.dumps(result, ensure_ascii=False)[:2200])
    finally:
        save(out / 'run.json', dict(command=[sys.executable, '-B', *sys.argv], python=platform.python_version(),
                                    seconds=round(time.monotonic()-start, 3),
                                    inputs={str(p): dict(sha256=sha(p), mtime=p.stat().st_mtime) for p in inputs},
                                    artifacts={str(p.relative_to(out)): sha(p) for p in out.rglob('*') if p.is_file()}))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
