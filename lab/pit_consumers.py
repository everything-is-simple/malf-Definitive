"""Consumer probes for pit_audit.py; run adjacent projects read-only with -B."""
import csv
import hashlib
import inspect
import json
from pathlib import Path
import re
import sqlite3
import sys
from collections import Counter
from datetime import date
from unittest.mock import patch

import daily_state as daily
import malf_report_builder as report


def archive(out, inputs):
    """Survey complete local CSVs, then run the real daily CLI on an isolated subset."""
    import pit_audit as audit
    import math
    stocks = (*audit.STOCKS, '301196', '301718', '002518', '601456.SH')
    inputs.extend([Path(daily.BASE), Path(daily.DELTA), Path(daily.__file__), Path(audit.history.GBBQ)])
    errors, summary, details = [], {}, {}
    for key, name in [('base', daily.BASE), ('delta', daily.DELTA)]:
        sizes = Counter()
        last = {}
        with open(name, encoding='utf-8') as f, (out/key).open('w', encoding='utf-8', newline='') as subset:
            reader = csv.reader(f)
            writer = csv.writer(subset)
            writer.writerow(next(reader))
            for i, row in enumerate(reader, 2):
                sym, dt = row[:2]
                sizes[sym] += 1
                try:
                    if date.fromisoformat(dt).isoformat() != dt or dt <= last.get(sym, ''):
                        raise ValueError('invalid date/order')
                    o, h, l, c = map(float, row[2:])
                    if not (0 < l <= min(o,c) <= max(o,c) <= h and all(map(math.isfinite, (o,h,l,c)))):
                        raise ValueError('invalid OHLC')
                except ValueError as exc:
                    errors.append(dict(symbol=sym, date=dt, reason=str(exc), file=key, line=i))
                last[sym] = dt
                if sym in stocks:
                    if sym in audit.STOCKS:
                        writer.writerow(row)
                    details.setdefault(sym, {}).setdefault(key, []).append((dt, *map(float, row[2:])))
        summary[key] = dict(symbols=len(sizes), rows=sum(sizes.values()), under30=sum(n < 30 for n in sizes.values()))
    audit.save(out/'errors.json', errors)
    events = audit.history.load_gbbq()
    for sym in stocks:
        path, raw, issues = audit.source(sym)
        inputs.append(path)
        values = details.get(sym, {})
        rows = values.get('base', []) + values.get('delta', [])
        factors = daily.adj_series(raw, events.get(sym[:6], []))
        rebuilt = {daily.fmt(r[0]): tuple(round(v*m, 6) for v in r[1:5]) for r, m in zip(raw, factors)}
        diff = [r for r in rows if r[0] in rebuilt and r[1:] != rebuilt[r[0]]]
        changed_cents = sum(any(audit.core._px(a) != audit.core._px(b) for a,b in zip(r[1:], rebuilt[r[0]])) for r in diff)
        seam_errors = None
        if values.get('base') and values.get('delta'):
            seam = values['base'][-1]
            if seam[0] in rebuilt:
                i = list(rebuilt).index(seam[0])
                ratio = seam[-1] / raw[i][4]
                stitched = {daily.fmt(r[0]): tuple(round(v*(ratio*(m/factors[i])), 6) for v in r[1:5])
                            for r, m in zip(raw[i+1:], factors[i+1:])}
                seam_errors = sum(r[1:] != stitched.get(r[0]) for r in values['delta'])
        keys = {r[0] for r in rows}
        details[sym] = dict(archive_start=rows[0][0] if rows else None, archive_end=rows[-1][0] if rows else None,
                            raw_start=next(iter(rebuilt), None), raw_end=next(reversed(rebuilt), None),
                            only_archive=len(keys-rebuilt.keys()), only_raw=len(rebuilt.keys()-keys),
                            different=len(diff), changed_cents=changed_cents, seam_errors=seam_errors,
                            first_diff=diff[:1], issues=issues,
                            oct30=next((r[-1] for r in rows if r[0]=='2026-10-30'), None))
    audit.save(out/'sources.json', details)
    t = '2026-11-27'
    with patch.multiple(daily, BASE=str(out/'base'), DELTA=str(out/'delta')), \
            patch.object(sys, 'argv', ['daily_state.py', '--asof', t, '--out-dir', str(out/'daily')]), \
            patch.object(daily, 'read_day', return_value=[]):
        daily.main()
    bars = {s: audit.adjusted(s, events, 20261127)[0] for s in audit.STOCKS}
    deaths = {s: audit.service.collect_dead_waves(s, b) for s,b in bars.items()}
    pools = audit.service.build_rank_pools(audit.merged(deaths))
    real = report._read_csv(out/'daily'/f'state_{t}.csv')
    differences = []
    for row in real:
        sym = row['sym']
        for rec in audit.service.build_wave_positions(sym, bars[sym], rank_pools=pools, **audit.IDS)[-2:]:
            k = rec['layer']
            cnt = 'cnt' if k == 'big' else 'n'
            expected = {'phase': rec['phase'], 'dir': rec['direction'] if rec['wave_id'] else None,
                        cnt: rec['new_count'], 'nsw': rec['no_new_span'], 'age': rec['wave_age'],
                        'pct_'+cnt: rec['update_rank'], 'pct_span': rec['stagnation_rank'],
                        'guard': rec['active_guard_price']/100 if rec['active_guard_price'] is not None else None}
            for field, value in expected.items():
                col = k+'_'+field
                if row[col] != ('' if value is None else str(value)):
                    differences.append([sym, col, row[col], value])
    return dict(passed=not errors and not differences and len(real)==len(audit.STOCKS)
                and not any(d['only_archive'] or d['only_raw'] or d['different'] for d in details.values()),
                inputs=summary, errors=len(errors), daily_rows=len(real), daily_differences=differences, sources=details)


def reports(out, inputs):
    import pit_audit as audit
    t = '2026-11-27'
    dates = report.available_state_dates()
    inputs.extend([Path(report.__file__), Path(daily.__file__), report.DEAD_POOLS_PATH, report.IND_STATE,
                   report.BREADTH_CSV, report.BREADTH_STATE_CSV])
    inputs.extend(report.STATE_DIR / f'state_{d}.csv' for d in dates)
    def frequency(day):
        # Run the same probe against the pre-fix implementation, which accepted no date.
        if 'asof' in inspect.signature(report.load_dead_pool_freq).parameters:
            return report.load_dead_pool_freq(day)
        return report.load_dead_pool_freq()

    rows = report.load_state(t)
    freq = frequency(t)
    query = report.render_on_demand(t, rows, symbols=['600000'], pool_freq=freq)
    (out / 'query.md').write_text(query, encoding='utf-8')
    future = [d for d in dates if d > t and d in query]
    index = report.render_index(t)
    future_indices = [r['date'] for r in report._read_csv(report.IND_STATE) if r['date'] > t and r['date'] in index]
    # Bypass breadth cache writes. The dates are passed directly to the real renderer.
    bh = [r for path in (report.BREADTH_CSV, report.BREADTH_STATE_CSV) for r in report._read_csv(path)
          if r['big_up_sh']]
    with patch.object(report, 'freshness_banner', return_value=''):
        old = report.render_market(t, rows, [r for r in bh if r['date'] <= t])
        whole = report.render_market(t, rows, bh)
    early = '2026-09-07'
    previous = frequency(early)
    latest = report.render_on_demand(dates[-1], report.load_state(dates[-1]), symbols=['600000'], pool_freq=frequency(dates[-1]))
    again = frequency(t)
    same = query == report.render_on_demand(t, report.load_state(t), symbols=['600000'], pool_freq=again) and freq == again
    store = json.loads(report.DEAD_POOLS_PATH.read_text(encoding='utf-8'))
    counts = {}
    for day, pool in [(early, previous), (t, freq)]:
        for k in ('small', 'big'):
            expected = sum(w[1] <= day for x in store['symbols'].values() for w in x[k])
            actual = sum(sum(g['n'].values()) for g in pool[k].values())
            counts[day+'_'+k] = dict(expected=expected, actual=actual, extra=actual-expected)
    inventory = []
    for path in sorted((audit.ROOT/'reports').rglob('*.md')):
        day = path.parent.name
        if re.fullmatch(r'\d{4}-\d\d-\d\d', day):
            candidates = sorted({d for d in re.findall(r'\d{4}-\d\d-\d\d', path.read_text(encoding='utf-8')) if d > day})
            inventory.append(dict(path=str(path.relative_to(audit.ROOT)), sha256=audit.sha(path), later_dates=candidates))
    audit.save(out/'report_inventory.json', inventory)
    result = dict(date=t, rows=len(rows), future_dates=future, future_index_rows=len(future_indices),
                  breadth_equal=old == whole, pool=counts, order_equal=same, query_sha256=hashlib.sha256(query.encode()).hexdigest())
    result['passed'] = bool(rows and '600000.SH' in query and '600000.SH' in latest and same and not future and not future_indices and old == whole
                            and all(x['extra'] == 0 for x in counts.values()))
    return result


def right(inputs):
    from pit_audit import source, ANCHOR, END
    import exdiv, engine_io, wave_record, engine32
    path, raw, problems = source('600000.SH')
    if problems:
        raise ValueError(problems)
    cache = Path(exdiv.CACHE)
    inputs.extend([path, cache, *(Path(m.__file__) for m in (exdiv, engine_io, wave_record, engine32))])
    # Read the CSV directly: load_cat1 may rebuild the external cache on a miss.
    with cache.open(encoding='utf-8') as f:
        events = {daily.fmt(int(r['date'])): (float(r['fenhong']), float(r['songgu']))
                  for r in csv.DictReader(f) if r['code'] == '600000'}
    t = daily.fmt(ANCHOR)
    anchor = [r[0] for r in raw].index(ANCHOR)

    def run(cut, ev, disturb=False):
        bars = [(daily.fmt(d), h, l, c, v) for d, _, h, l, c, v in raw if d <= cut]
        if disturb:
            bars[anchor+1:] = [(d, 30., 3., 10., v) for d, _, _, _, v in bars[anchor+1:]]
        h, l, fac, m = exdiv.load_lday_px_exdiv(bars, '600000', {'600000': ev})
        engine = engine_io.run(h, l, [r[4] for r in bars], [r[0] for r in bars])
        sn = engine['snap']
        values = dict(guard=sn['guard'][anchor], extreme=wave_record.extreme_series(engine, h, l)[anchor])
        factor = fac[anchor] if fac else 1.
        price = dict(date=t, end=bars[-1][0], close=bars[anchor][3], multiplier=m*100, factor=factor,
                     raw=values, yuan_at_t={k: v/(m*100*factor) if v is not None else None for k, v in values.items()})
        return price, {k: v[:anchor+1] for k, v in sn.items()}

    prefix = {k: v for k, v in events.items() if k <= t}
    a, sa = run(ANCHOR, prefix)
    b, sb = run(END, events)
    _, sc = run(END, prefix, True)
    plain, _ = run(ANCHOR, {})
    injected, _ = run(ANCHOR, {'2021-01-04': (0., 10.)})
    delta = {k: abs(v-b['yuan_at_t'][k]) for k, v in a['yuan_at_t'].items() if v is not None}
    return dict(prefix=a, full=b, yuan_abs_difference=delta, comparable=all(v <= 1e-5 for v in delta.values()),
                first_future_event=[plain, injected],
                changed_fixed_events=[k for k in sa if sa[k] != sc[k]],
                changed_full_basis={k: sum(x != y for x, y in zip(sa[k], sb[k])) for k in sa if sa[k] != sb[k]})


def downstream(out, inputs):
    from pit_audit import source, ANCHOR
    import daily_readout_full as readout
    import engine_cache as cache
    import vertical_bars as vertical
    import exdiv
    inputs.extend(Path(m.__file__) for m in (readout, cache, vertical))
    path, raw, _ = source('600000.SH', ANCHOR)
    t = daily.fmt(ANCHOR)
    with Path(exdiv.CACHE).open(encoding='utf-8') as f:
        events = {daily.fmt(int(r['date'])): (float(r['fenhong']), float(r['songgu']))
                  for r in csv.DictReader(f) if r['code'] == '600000'}
    closes = [vertical.load_symbol_bars(path, exdiv_events={'600000': ev}, end=t)[-1]['close']
              for ev in ({d: v for d,v in events.items() if d <= t}, events)]
    divisors = [vertical.guard_divisor_for('600000', ev) for ev in ({}, {'600000': {'2021-01-04': (0.,10.)}})]
    day = out/'sh600000.day'
    day.write_bytes(path.read_bytes()[:len(raw)*32])
    db = str(out/'fixture.sqlite')
    def key(dt):
        return cache.fingerprint(str(day), latest=dt, engine_sha=readout.engine_sha8(), exdiv='on',
                                 alert_win=readout.ALERT_WIN, cat1_stat=readout._stat_sig(exdiv.CACHE))
    def stale(dt):
        return readout._days_behind(t, dt) > readout.STALE_DAYS
    later = '2021-02-01'
    cache.put(db, '600000.SH', key(later), 'ok', row={'stale': '是' if stale(later) else '否'})
    hit = cache.get(db, '600000.SH', key(t))
    bad = {}
    for sym in ('002518', '601456.SH'):
        p, _, _ = source(sym)
        inputs.append(p)
        rows = [r for r in readout.read_lday(p) if r[0] <= '2026-12-18']
        valid = [r for r in rows if r[0] != '0000-00-00']
        def snaps(bars):
            high, low = zip(*[(round(r[1]*100), round(r[2]*100)) for r in bars])
            return readout.engine_run(list(high), list(low), [r[4] for r in bars], [r[0] for r in bars])['snap']
        a, b = snaps(rows), snaps(valid)
        bad[sym] = dict(first=rows[0][0], first_clean=valid[0][0], removed=len(rows)-len(valid),
                        changed_unadjusted={k: sum(x != y for x,y in zip(a[k][-len(valid):], b[k]))
                                            for k in b if a[k][-len(valid):] != b[k]})
    return dict(closes=closes, divisors=divisors, invalid_rows=bad, same_key=key(t)==key(later),
                cold_stale=stale(t), cached_stale=hit['row']['stale']=='是' if hit else None)


def eligibility(inputs, scripts):
    import alpha_combo_validate as combo
    import numpy as np
    import pandas as pd
    inputs.extend(Path(m.__file__) for m in (combo, combo.M, combo.M.SIG))
    refs = {}
    for p in sorted(scripts.glob('*.py')):
        lines = p.read_text(encoding='utf-8-sig').splitlines()
        hits = [i for i, ln in enumerate(lines, 1) if any(k in ln for k in ('r_ext_dist', 'r_guard_dist', 'wave_history_right.parquet'))]
        if hits:
            refs[p.name] = hits
            inputs.append(p)
    n = combo.E3.MIN_N + 10
    codes = [f'fixture{i}' for i in range(n)]
    dates = list(pd.date_range('2018-01-01', periods=400).strftime('%Y-%m-%d'))
    t, t1 = dates[300], dates[331]
    close = pd.DataFrame(10., index=dates, columns=codes)
    row = pd.DataFrame([np.arange(n)+1.], index=[t], columns=codes)
    labels = pd.DataFrame(0., index=[t, t1], columns=codes)
    opens = pd.DataFrame(10., index=codes, columns=[dates[301]])
    listing = pd.Series(pd.Timestamp('2010-01-01'), index=codes)
    listing.iloc[-1] = pd.Timestamp(t) - pd.Timedelta(days=350)
    # Stop at the input to the actual weighting function, before any portfolio is formed.
    class Stop(Exception):
        pass
    def capture(frame, **kwargs):
        raise Stop(frame.code.tolist())
    def candidates():
        with patch.object(combo, 'build_weights', capture):
            try:
                combo.run_one('r_ext_dist', 5, [t], close, close.to_numpy(), opens, labels, row * 1e8,
                              pd.Series('TEST', index=codes), listing, row, row, [301])
            except Stop as exc:
                return exc.args[0]
            raise ValueError('candidate path not reached')
    base = candidates()
    labels.iloc[1, 0] = np.nan
    no_label = candidates()
    labels.iloc[1, 0] = 0.
    opens.iloc[1, 0] = np.nan
    no_open = candidates()
    return dict(synthetic=True, base=len(base), changed_missing_label=sorted(set(base)^set(no_label)),
                changed_missing_open=sorted(set(base)^set(no_open)), too_young_admitted=codes[-1] in base,
                direct_text_references=refs)


def observer(out, inputs):
    import pit_audit as audit
    import shutil
    from myeye import server, storage, config, dashboard, compare
    db = config.memory_db()
    inputs.extend([db, *(Path(m.__file__) for m in (server, storage, config, dashboard, compare))])
    # No WAL/SHM creation in the observer project. Empty WALs have no committed frames.
    wal = Path(str(db)+'-wal')
    snapshot = out/'observer.sqlite'
    def check():
        if wal.exists() and wal.stat().st_size:
            raise RuntimeError('use a quiescent copy of the memory database')
    check()
    shutil.copyfile(db, snapshot)
    if audit.sha(snapshot) != audit.sha(db):
        raise RuntimeError('observer changed during copy')
    check()
    store = storage.Store.__new__(storage.Store)  # skip schema creation and WAL setup
    store.conn = sqlite3.connect(snapshot.as_uri()+'?mode=ro&immutable=1', uri=True)
    store.conn.row_factory = sqlite3.Row
    h = server.MyEyeHandler.__new__(server.MyEyeHandler)
    h.get_store = lambda: store
    try:
        t, latest = '2026-12-17', '2026-12-18'
        a = h._api_round(t)
        b = h._api_round(latest)
        c = h._api_round(t)
        fields = ('current', 'overview', 'rounds', 'diffs', 'attack_history')
        changed = [k for k in fields if a[k] != c[k]]
        get = store.get_round
        with patch.object(store, 'get_round', lambda d, eye, pool: None if d == t and eye == 'right' else get(d, eye, pool)):
            refused = h._api_round(t) is None
        with patch.object(store, 'get_round', lambda d, eye, pool: None if d == t and eye == 'right' and pool == 'full' else get(d, eye, pool)):
            fallback = h._api_round(t)
        static = dashboard.build_data(store, t, with_audit=False, compact=False, dynamic=False)
        future = [w for seq in static['waves'].values() for w in seq if any(w[i] and w[i] > t for i in (2, 3, 4))]
        return dict(dates=[a['meta']['asof'], b['meta']['asof'], c['meta']['asof']], changed=changed,
                    history_end=a['rounds'][-1]['asof'], missing_refused=refused,
                    full_missing_pool=fallback['meta']['right']['pool'] if fallback else None,
                    static_future_wave_rows=len(future), first=future[:1], dynamic_wave_groups=len(a['waves']))
    finally:
        store.close()


def external(out, inputs):
    import pit_audit as audit
    ws = audit.ROOT.parent
    scripts = ws / 'alphafinder-malf/scripts'
    sys.path[:0] = [str(ws / 'newhnewl-malf-Definitive/lab'), str(ws / 'myeye-malf'), str(scripts)]
    r = right(inputs)
    audit.save(out / 'right.json', r)
    downstream_result = downstream(out, inputs)
    audit.save(out / 'downstream.json', downstream_result)
    obs = observer(out, inputs)
    audit.save(out / 'observer.json', obs)
    # alphafinder has its own package named myeye; keep the two imports separate.
    for name in list(sys.modules):
        if name == 'myeye' or name.startswith('myeye.'):
            del sys.modules[name]
    sys.path.insert(0, str(scripts.parent))
    e = eligibility(inputs, scripts)
    audit.save(out / 'eligibility.json', e)
    passed = (len(set(downstream_result['closes'])) == 1 and len(set(downstream_result['divisors'])) == 1
              and not any(v['removed'] for v in downstream_result['invalid_rows'].values())
              and downstream_result['cached_stale'] in (None, downstream_result['cold_stale'])
              and r['comparable'] and not r['changed_fixed_events'] and not obs['changed'] and obs['missing_refused']
              and not obs['static_future_wave_rows'] and not e['changed_missing_label'] and not e['changed_missing_open']
              and not e['too_young_admitted'] and r['first_future_event'][0]['multiplier'] == r['first_future_event'][1]['multiplier'])
    return dict(passed=passed, right=r, eligibility={k: v for k, v in e.items() if k != 'direct_text_references'}, observer=obs)
