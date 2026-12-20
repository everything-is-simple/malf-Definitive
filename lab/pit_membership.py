"""Exercise the actual historical CSV builder on two versions of one raw day file."""
import argparse
import contextlib
import csv
from pathlib import Path
import sys
from unittest.mock import patch

import pit_audit as audit


def run(out):
    history = audit.history
    symbol = '301718'
    path, raw, issues = audit.source(symbol)
    if issues or len(raw) < 30:
        raise ValueError('missing or invalid source bars')
    cutoff = audit.daily.fmt(raw[28][0])
    source = path.read_bytes()
    events = {symbol: [e for e in history.load_gbbq().get(symbol, []) if e[0] <= raw[28][0]]}
    audit.save(out/'events.json', events)
    samples = []
    for n in (29, 30):
        root = out/str(n)
        day = root/'sz'/'lday'/path.name
        day.parent.mkdir(parents=True)
        day.write_bytes(source[:n*32])
        target = root/'bars.csv'
        with patch.multiple(history, VIP=str(root), OUT_DIR=str(root), YEARLY_DIR=str(root/'years'),
                            OUT_ALL=str(target), MANIFEST=str(root/'manifest.json'), YEAR_FROM=2026,
                            YEAR_TO=2026, load_gbbq=lambda: events), \
                (root/'build.log').open('w', encoding='utf-8') as log, contextlib.redirect_stdout(log):
            history.main()
        with target.open(encoding='utf-8') as f:
            rows = [r for r in csv.DictReader(f) if r['date'] <= cutoff]
        records = audit.service.build_wave_positions(symbol, rows, **audit.IDS) if rows else []
        audit.save(root/'positions.json', records)
        samples.append((rows, records))
    a, b = samples
    result = dict(symbol=symbol, asof=cutoff, appended=audit.daily.fmt(raw[29][0]),
                  rows=[len(a[0]), len(b[0])], positions=[len(a[1]), len(b[1])],
                  passed=a == b and len(a[0]) == 29 and len(a[1]) == 58, inputs={str(p): audit.sha(p) for p in
                  (path, Path(history.GBBQ), Path(history.__file__), Path(audit.service.__file__), Path(__file__))},
                  artifacts={str(p.relative_to(out)): audit.sha(p) for p in out.rglob('*') if p.is_file()})
    audit.save(out/'summary.json', result)
    print({k: v for k, v in result.items() if k not in ('inputs', 'artifacts')})
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tag')
    tag = parser.parse_args().tag
    if not tag.isalnum():
        parser.error('tag must be alphanumeric')
    directory = audit.ROOT/'data/processed'/f'pit_20261220_membership_{tag}'
    directory.mkdir(exist_ok=False)
    sys.exit(run(directory))
