# -*- coding: utf-8 -*-
"""Stream the grouped all-history OHLC input through the one-symbol Service API.

Usage:
    python lab/build_service_history.py data/raw/history/bars_all_history.csv \
        data/processed/o7_service_full_20261201 --source-run-id c27-bars-20261127 \
        --run-id o7-service-full-20261201

Input must be grouped by symbol (one contiguous block per symbol, dates
ascending inside each block).  Symbol blocks may appear in any file order;
they are emitted in sorted-symbol order so the writer can enforce the
ordered-stream contract.  Only one symbol's bars and WavePosition records
are held at a time.
"""
import argparse
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf.service import (build_rank_pools, build_wave_positions, collect_dead_waves,
                          write_run_metadata, write_wave_positions)


def group_spans(path):
    """One (symbol, byte_start, byte_end) span per contiguous symbol block."""
    spans = []
    prev = None
    start = None
    with open(path, "rb") as stream:
        stream.readline()
        offset = stream.tell()
        while True:
            line = stream.readline()
            if not line:
                break
            symbol = line.split(b",", 1)[0].decode("utf-8")
            if prev is None:
                start = offset
                prev = symbol
            elif symbol != prev:
                spans.append((prev, start, offset))
                start = offset
                prev = symbol
            offset = stream.tell()
    if prev is not None:
        spans.append((prev, start, offset))
    return spans


def iter_group_bars(path, span):
    """Yield (date, open, high, low, close) rows of one symbol block."""
    _, start, end = span
    with open(path, "rb") as stream:
        stream.seek(start)
        while stream.tell() < end:
            line = stream.readline()
            if not line:
                break
            fields = line.decode("utf-8").rstrip("\r\n").split(",")
            yield (fields[1], float(fields[2]), float(fields[3]),
                   float(fields[4]), float(fields[5]))


def build_pools(input_path, stats):
    """v1.1 第一遍：只跑 Core，收全市场已死波段建分位池（与 `python -m malf` 同口径）。"""
    dead = dict(small=[], big=[])
    spans = sorted(group_spans(input_path))
    for n, span in enumerate(spans, 1):
        bars = list(iter_group_bars(input_path, span))
        part = collect_dead_waves(span[0], bars)
        dead["small"].extend(part["small"])
        dead["big"].extend(part["big"])
        if n % 500 == 0:
            print("pass1 symbols=%d dead_small=%d dead_big=%d" %
                  (n, len(dead["small"]), len(dead["big"])), flush=True)
    stats["rank_pool"] = {
        layer: {d: sum(1 for w in dead[layer] if w["dir"] == d) for d in ("UP", "DN")}
        for layer in ("small", "big")}
    return build_rank_pools(dead)


def iter_symbol_records(input_path, source_run_id, run_id, stats, rank_pools=None):
    for span in sorted(group_spans(input_path)):
        symbol = span[0]
        bars = list(iter_group_bars(input_path, span))
        for bar in bars:
            date = bar[0]
            if stats["first_bar_dt"] is None:
                stats["first_bar_dt"] = date
            else:
                stats["first_bar_dt"] = min(stats["first_bar_dt"], date)
            if stats["last_bar_dt"] is None:
                stats["last_bar_dt"] = date
            else:
                stats["last_bar_dt"] = max(stats["last_bar_dt"], date)
        records = build_wave_positions(
            symbol, bars, source_run_id=source_run_id, run_id=run_id, rank_pools=rank_pools)
        stats["symbol_count"] += 1
        stats["record_count"] += len(records)
        if stats["symbol_count"] % 100 == 0:
            print("symbols=%d records=%d" %
                  (stats["symbol_count"], stats["record_count"]), flush=True)
        yield from records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_path")
    parser.add_argument("output_dir")
    parser.add_argument("--source-run-id", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--no-rank", action="store_true",
                        help="skip pass 1 and leave update_rank / stagnation_rank null")
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    jsonl_path = os.path.join(args.output_dir, "wave_positions.jsonl")
    metadata_path = os.path.join(args.output_dir, "run_metadata.json")
    temp_jsonl = jsonl_path + ".tmp"
    temp_metadata = metadata_path + ".tmp"
    stats = dict(record_count=0, symbol_count=0, first_bar_dt=None, last_bar_dt=None,
                 rank_pool=None)
    rank_pools = None
    if not args.no_rank:
        import time
        t0 = time.time()
        rank_pools = build_pools(args.input_path, stats)
        print("pass1 done in %.0fs" % (time.time() - t0), flush=True)
    extra = dict(rank_injected=rank_pools is not None, rank_pool=stats["rank_pool"],
                 rank_rule="malf/percentile.py ExpandingPool; same level+direction, dd<=bar date, MIN_POOL=30")
    try:
        write_wave_positions(
            iter_symbol_records(args.input_path, args.source_run_id, args.run_id, stats, rank_pools),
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
            extra=extra,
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
