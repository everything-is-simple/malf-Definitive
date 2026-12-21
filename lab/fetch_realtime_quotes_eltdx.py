#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only eltdx smoke/export for MALF auxiliary data.

This script never writes MALF raw data or changes the Core baseline.  It writes
only a small JSON artifact under ``data/processed`` when ``--out`` is given.
The source remains the user's local TDX installation and the 7709 service.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--codes', default='sz000001,sh600000')
    p.add_argument('--history-date', default=None)
    p.add_argument('--count', type=int, default=5)
    p.add_argument('--timeout', type=float, default=8.0)
    p.add_argument('--out', type=Path, default=None)
    a = p.parse_args()

    from eltdx import TdxClient, to_jsonable

    codes = [x.strip() for x in a.codes.split(',') if x.strip()]
    with TdxClient(timeout=a.timeout, connections_per_server=1,
                   connect_concurrency=1, heartbeat_interval=None) as client:
        quotes = client.quotes.get_snapshots(codes)
        bars = {code: client.bars.get(code, period='day', count=a.count,
                                      adjust='none') for code in codes}
        result = {
            'source': 'eltdx/7709',
            'observed_at': datetime.now().isoformat(timespec='seconds'),
            'codes': codes,
            'quote_count': len(quotes),
            'quotes': to_jsonable(quotes),
            'bars': {code: to_jsonable(value) for code, value in bars.items()},
            'history_date_requested': a.history_date,
            'basis': 'none; auxiliary smoke only; not MALF Core input',
        }
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(a.out)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
