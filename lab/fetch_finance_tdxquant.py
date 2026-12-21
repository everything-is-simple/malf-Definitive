#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only TdxAiData/TdxQuant finance probe.

TdxAiData requires an official token in the installed package's
``lib/TdxAiData.ini``.  The probe refuses to guess or write credentials.  It
can query current stock info, current market snapshots, dated share capital,
and report-period finance when the local installation is authorized.
"""
from __future__ import annotations

import argparse
import configparser
import json
from datetime import datetime
from pathlib import Path


def plain(value):
    """Normalize pandas/numpy return objects without optional export helpers."""
    if hasattr(value, 'to_dict'):
        return plain(value.to_dict())
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if hasattr(value, 'item'):
        try:
            return value.item()
        except (ValueError, TypeError):
            pass
    return value


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--code', default='600000.SH')
    p.add_argument('--start', default='2024-01-01')
    p.add_argument('--end', default='2026-12-21')
    p.add_argument('--out', type=Path, default=None)
    a = p.parse_args()

    import tdxaidata
    ini = Path(tdxaidata.__file__).resolve().parent / 'lib' / 'TdxAiData.ini'
    cfg = configparser.ConfigParser()
    cfg.read(ini, encoding='utf-8')
    if not cfg.get('Token', 'token', fallback='').strip():
        raise SystemExit(
            f'TdxAiData installed ({getattr(tdxaidata, "__version__", "unknown")}) but no token: {ini}'
        )

    from tdxaidata import tqs
    # Field names are intentionally discovered/kept explicit; this is not a
    # MALF feature builder and does not infer historical market value.
    result = {
        'source': 'tdxaidata/TdxAiData',
        'observed_at': datetime.now().isoformat(timespec='seconds'),
        'code': a.code,
        'market_snapshot': plain(tqs.get_market_snapshot(
            a.code, ['Now', 'LastClose', 'Volume', 'Amount'])),
        'current_extended_info': plain(tqs.get_more_info(a.code, ['Ltsz', 'Zsz'])),
        'capital_at_start_date': plain(tqs.get_gb_info(a.code, [a.start.replace('-', '')], 1)),
        'capital_history': plain(tqs.get_gb_info_by_date(a.code, a.start, a.end)),
        'finance_sample': plain(tqs.get_financial_data(
            [a.code], ['FN001', 'FN002', 'FN003', 'FN004', 'FN005'],
            a.start, a.end, report_type='announce_time')),
        'historical_market_value_supported': False,
        'basis': 'current snapshot / dated capital / report-period finance; no claim of daily historical market value',
    }
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
        print(a.out)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
