# -*- coding: utf-8 -*-
"""Stream the sorted all-history OHLC input through the one-symbol Service API.

Usage:
    python lab/build_service_history.py data/raw/history/bars_all_history.csv \
        data/processed/o7_service_full_20261201 --source-run-id c27-bars-20261127 \
        --run-id o7-service-full-20261201

Input must be sorted by symbol, then date.  Only one symbol's bars and
WavePosition records are held at a time.
"""
import argparse
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf.service import build_wave_positions, write_run_metadata, write_wave_positions


def iter_symbol_records(input_path, source_run_id, run_id, stats):
    current_symbol = None
    bars = []
    previous_symbol = None
    with open(input_path, encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            symbol = row["symbol"]
            if current_symbol is not None and symbol != current_symbol:
                if symbol <= current_symbol:
                    raise ValueError("input must be strictly grouped by sorted symbol")
                records = build_wave_positions(
                    current_symbol, bars, source_run_id=source_run_id, run_id=run_id)
                stats["symbol_count"] += 1
                stats["record_count"] += len(records)
                if stats["symbol_count"] % 100 == 0:
                    print("symbols=%d records=%d" %
                          (stats["symbol_count"], stats["record_count"]), flush=True)
                yield from records
                bars = []
            if symbol != current_symbol and previous_symbol is not None and symbol <= previous_symbol:
                raise ValueError("input symbols are not sorted")
            current_symbol = symbol
            previous_symbol = symbol
            date = row["date"]
            # B4: streaming min/max for first/last_bar_dt (robust to unsorted input)
            if stats["first_bar_dt"] is None:
                stats["first_bar_dt"] = date
            else:
                stats["first_bar_dt"] = min(stats["first_bar_dt"], date)
            if stats["last_bar_dt"] is None:
                stats["last_bar_dt"] = date
            else:
                stats["last_bar_dt"] = max(stats["last_bar_dt"], date)
            bars.append((date, float(row["open"]), float(row["high"]),
                         float(row["low"]), float(row["close"])))
    if current_symbol is not None:
        records = build_wave_positions(
            current_symbol, bars, source_run_id=source_run_id, run_id=run_id)
        stats["symbol_count"] += 1
        stats["record_count"] += len(records)
        yield from records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_path")
    parser.add_argument("output_dir")
    parser.add_argument("--source-run-id", required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    jsonl_path = os.path.join(args.output_dir, "wave_positions.jsonl")
    metadata_path = os.path.join(args.output_dir, "run_metadata.json")
    temp_jsonl = jsonl_path + ".tmp"
    temp_metadata = metadata_path + ".tmp"
    stats = dict(record_count=0, symbol_count=0, first_bar_dt=None, last_bar_dt=None)
    try:
        write_wave_positions(
            iter_symbol_records(args.input_path, args.source_run_id, args.run_id, stats),
            temp_jsonl,
            ordered=True,
        )
        write_run_metadata(
            temp_metadata,
            source_run_id=args.source_run_id,
            run_id=args.run_id,
            input_path=args.input_path,
            record_count=stats["record_count"],
            symbol_count=stats["symbol_count"],
            first_bar_dt=stats["first_bar_dt"],
            last_bar_dt=stats["last_bar_dt"],
        )
        os.replace(temp_jsonl, jsonl_path)
        os.replace(temp_metadata, metadata_path)
    except Exception:
        for path in (temp_jsonl, temp_metadata):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
        raise
    print("records=%d symbols=%d dates=%s..%s" % (
        stats["record_count"], stats["symbol_count"],
        stats["first_bar_dt"], stats["last_bar_dt"]))
    print("JSONL=%s" % jsonl_path)
    print("metadata=%s" % metadata_path)


if __name__ == "__main__":
    main()
