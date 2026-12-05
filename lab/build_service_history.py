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

Resume:
    --resume 复用 output_dir/pass2_checkpoint.json 与 wave_positions.jsonl.tmp，
    从中断的 symbol 继续写；pass1 重跑（约 10 分钟），pass2 不重算已完成 symbol。
    中断时保留 .tmp 与 checkpoint，成功后才原子替换正式文件。

Parallel:
    --workers N（默认 1 = 既有顺序行为）用 multiprocessing（Windows spawn）按 symbol
    切分并行跑 pass2；每个 worker 持一份独立分位池副本（每只标的开始时
    build_wave_positions 会 pool.seek(该股首日)，按 symbol 切分天然独立）。
    结果用 pool.imap 按任务顺序返回，写入顺序、断点续传与统计口径与顺序模式一致。
    方式依据：TASK-LOG T-93 实测（threading 0.54x 否决；multiprocessing 2.15x；
    三模式逐记录 0 不一致）。
"""
import argparse
import json
import multiprocessing as mp
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf.service import (WAVE_POSITION_KEYS, build_rank_pools, build_wave_positions,
                          collect_dead_waves, validate_wave_position,
                          write_run_metadata)
from malf import snapshot as snapshot_mod


def group_spans(path):
    """One (symbol, byte_start, byte_end) span per contiguous symbol block.

    整块读取（2026-12-05，T-102）：结果与逐行 readline 版逐字节相同
    （对照实现 _group_spans_lines；tests/test_scan_fast.py 覆盖 LF / CRLF / 空行 /
    末行无换行 / 跨块边界，并对全历史 CSV 实跑对照）。"""
    spans = []
    state = [None, None]     # prev(bytes), start

    def feed(lines, pos):
        """lines[0] 的起始偏移为 pos；每行后跟一个 \\n。返回其后一行的起始偏移。"""
        prev, start = state
        off = pos
        for line in lines:
            cut = line.find(b",")
            symbol = line[:cut] if cut >= 0 else line
            if symbol != prev:
                if prev is not None:
                    spans.append((prev.decode("utf-8"), start, off))
                start = off
                prev = symbol
            off += len(line) + 1
        state[0], state[1] = prev, start
        return off

    with open(path, "rb") as stream:
        stream.readline()
        pos = stream.tell()
        carry = b""
        while True:
            chunk = stream.read(1 << 24)
            if not chunk:
                break
            data = carry + chunk
            cut = data.rfind(b"\n")
            if cut < 0:
                carry = data
                continue
            carry = data[cut + 1:]
            pos = feed(data[:cut].split(b"\n"), pos)
        end = pos
        if carry:                       # 末行没有换行符
            end = pos + len(carry)
            feed([carry], pos)
    if state[0] is not None:
        spans.append((state[0].decode("utf-8"), state[1], end))
    return spans


def _group_spans_lines(path):
    """逐行 readline 版（group_spans 的对照实现，只供测试）。"""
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


def build_pools(input_path, stats, spans):
    """v1.1 第一遍：只跑 Core，收全市场已死波段建分位池（与 `python -m malf` 同口径）。"""
    dead = dict(small=[], big=[])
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


_POOLS = None  # 多进程 worker 内的分位池（每个 worker 一份独立副本）


def _init_worker(pools):
    global _POOLS
    _POOLS = pools


def _pass2_task(task):
    """一个 symbol 的 pass2 计算单元：读该股 bars → build_wave_positions。

    E-1：snapshots_dir 非空时同一次运行导出快照（原子写），并回传 manifest 条目。
    """
    input_path, span, source_run_id, run_id, snapshots_dir = task
    bars = list(iter_group_bars(input_path, span))
    if snapshots_dir is None:
        records = build_wave_positions(
            span[0], bars, source_run_id=source_run_id, run_id=run_id, rank_pools=_POOLS)
        entry = None
    else:
        records, snapshot = build_wave_positions(
            span[0], bars, source_run_id=source_run_id, run_id=run_id,
            rank_pools=_POOLS, collect_snapshot=True)
        snapshot_mod.write_snapshot(snapshots_dir, snapshot)
        entry = dict(span=span[0], bar_count=snapshot["bar_count"],
                     last_bar_dt=snapshot["last_bar_dt"])
    return (span[0], records,
            bars[0][0] if bars else None,
            bars[-1][0] if bars else None,
            entry)


class OrderedJsonlWriter:
    """Byte-addressable JSONL writer so pass2 can resume at a checkpoint offset."""

    def __init__(self, path, *, resume=False, checkpoint=None):
        self.path = path
        self.previous = None
        if resume:
            self.stream = open(path, "ab")
            if checkpoint and checkpoint.get("last_order_key"):
                self.previous = tuple(checkpoint["last_order_key"])
        else:
            self.stream = open(path, "wb")

    def write(self, record):
        validate_wave_position(record)
        order_key = (record["symbol"], record["timeframe"], record["bar_dt"],
                     0 if record["layer"] == "small" else 1, record["service_version"])
        if self.previous is not None and order_key <= self.previous:
            raise ValueError("ordered records must be unique and sorted")
        self.previous = order_key
        ordered_record = {field: record[field] for field in WAVE_POSITION_KEYS}
        line = json.dumps(ordered_record, ensure_ascii=False, separators=(",", ":")) + "\n"
        self.stream.write(line.encode("utf-8"))

    def flush(self):
        self.stream.flush()
        os.fsync(self.stream.fileno())

    def tell(self):
        return self.stream.tell()

    def close(self):
        self.stream.close()


def _read_json(path):
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)


def _write_json_atomic(path, obj):
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(obj, stream, ensure_ascii=False, separators=(",", ":"))
    os.replace(temp, path)


def _scan_snapshot_entries(directory):
    """manifest 缺失/过期时，从目录内快照文件重建条目（只取 bar_count / last_bar_dt）。"""
    entries = {}
    if not os.path.isdir(directory):
        return entries
    for name in os.listdir(directory):
        if not name.endswith(".json") or name == snapshot_mod.MANIFEST_NAME:
            continue
        try:
            snapshot = snapshot_mod.read_snapshot(os.path.join(directory, name))
        except (OSError, ValueError):
            continue
        entries[snapshot["symbol"]] = dict(bar_count=snapshot["bar_count"],
                                           last_bar_dt=snapshot["last_bar_dt"])
    return entries


def _stats_snapshot(stats):
    return {key: stats[key] for key in
            ("record_count", "symbol_count", "first_bar_dt", "last_bar_dt")}


def run_pass2(input_path, spans, start_index, writer, stats, source_run_id, run_id,
              rank_pools, checkpoint_path, no_rank, limit, workers=1,
              snapshots_dir=None, entries=None):
    if workers > 1:
        _run_pass2_parallel(input_path, spans, start_index, writer, stats, source_run_id,
                            run_id, rank_pools, checkpoint_path, no_rank, limit, workers,
                            snapshots_dir=snapshots_dir, entries=entries)
        return
    for idx in range(start_index, len(spans)):
        symbol = spans[idx][0]
        bars = list(iter_group_bars(input_path, spans[idx]))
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
        if snapshots_dir is None:
            records = build_wave_positions(
                symbol, bars, source_run_id=source_run_id, run_id=run_id, rank_pools=rank_pools)
        else:
            records, snapshot = build_wave_positions(
                symbol, bars, source_run_id=source_run_id, run_id=run_id,
                rank_pools=rank_pools, collect_snapshot=True)
            snapshot_mod.write_snapshot(snapshots_dir, snapshot)
            entries[symbol] = dict(bar_count=snapshot["bar_count"],
                                   last_bar_dt=snapshot["last_bar_dt"])
        for record in records:
            writer.write(record)
        stats["symbol_count"] += 1
        stats["record_count"] += len(records)
        writer.flush()
        if stats["symbol_count"] % 100 == 0:
            print("symbols=%d records=%d" %
                  (stats["symbol_count"], stats["record_count"]), flush=True)
        checkpoint = dict(
            run_id=run_id,
            input_path=input_path,
            no_rank=no_rank,
            limit=limit,
            next_index=idx + 1,
            bytes=writer.tell(),
            last_order_key=list(writer.previous) if writer.previous else None,
            stats=_stats_snapshot(stats),
        )
        _write_json_atomic(checkpoint_path, checkpoint)


def _run_pass2_parallel(input_path, spans, start_index, writer, stats, source_run_id,
                        run_id, rank_pools, checkpoint_path, no_rank, limit, workers,
                        snapshots_dir=None, entries=None):
    """并行 pass2：按 symbol 切分，pool.imap 保序返回，逐只写盘 + 落 checkpoint。"""
    tasks = [(input_path, spans[idx], source_run_id, run_id, snapshots_dir)
             for idx in range(start_index, len(spans))]
    context = mp.get_context("spawn")
    with context.Pool(workers, initializer=_init_worker, initargs=(rank_pools,)) as pool:
        for offset, (_symbol, records, first_dt, last_dt, entry) in enumerate(
                pool.imap(_pass2_task, tasks, chunksize=1)):
            idx = start_index + offset
            if entry is not None:
                entries[entry["span"]] = dict(bar_count=entry["bar_count"],
                                              last_bar_dt=entry["last_bar_dt"])
            if first_dt is not None:
                stats["first_bar_dt"] = (first_dt if stats["first_bar_dt"] is None
                                         else min(stats["first_bar_dt"], first_dt))
                stats["last_bar_dt"] = (last_dt if stats["last_bar_dt"] is None
                                        else max(stats["last_bar_dt"], last_dt))
            for record in records:
                writer.write(record)
            stats["symbol_count"] += 1
            stats["record_count"] += len(records)
            writer.flush()
            if stats["symbol_count"] % 100 == 0:
                print("symbols=%d records=%d" %
                      (stats["symbol_count"], stats["record_count"]), flush=True)
            checkpoint = dict(
                run_id=run_id,
                input_path=input_path,
                no_rank=no_rank,
                limit=limit,
                next_index=idx + 1,
                bytes=writer.tell(),
                last_order_key=list(writer.previous) if writer.previous else None,
                stats=_stats_snapshot(stats),
            )
            _write_json_atomic(checkpoint_path, checkpoint)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_path")
    parser.add_argument("output_dir")
    parser.add_argument("--source-run-id", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--limit", type=int, default=None,
                        help="only process the first N symbols (smoke / test)")
    parser.add_argument("--resume", action="store_true",
                        help="resume pass2 from pass2_checkpoint.json")
    parser.add_argument("--no-rank", action="store_true",
                        help="skip pass 1 and leave update_rank / stagnation_rank null")
    parser.add_argument("--workers", type=int, default=1,
                        help="pass2 并行 worker 数（multiprocessing spawn；默认 1 = 顺序）")
    parser.add_argument("--snapshots", default=None,
                        help="E-1：快照目录（每标的 <symbol>.json + manifest）；与 --workers 兼容")
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    if args.snapshots:
        os.makedirs(args.snapshots, exist_ok=True)
    jsonl_path = os.path.join(args.output_dir, "wave_positions.jsonl")
    metadata_path = os.path.join(args.output_dir, "run_metadata.json")
    checkpoint_path = os.path.join(args.output_dir, "pass2_checkpoint.json")
    temp_jsonl = jsonl_path + ".tmp"
    temp_metadata = metadata_path + ".tmp"

    spans = sorted(group_spans(args.input_path))
    if args.limit is not None:
        spans = spans[:args.limit]

    stats = dict(record_count=0, symbol_count=0, first_bar_dt=None, last_bar_dt=None,
                 rank_pool=None)
    rank_pools = None
    if not args.no_rank:
        t0 = time.time()
        rank_pools = build_pools(args.input_path, stats, spans)
        print("pass1 done in %.0fs" % (time.time() - t0), flush=True)

    resume = bool(args.resume and os.path.exists(checkpoint_path)
                  and os.path.exists(temp_jsonl))
    if resume:
        checkpoint = _read_json(checkpoint_path)
        if checkpoint["run_id"] != args.run_id or checkpoint["input_path"] != args.input_path:
            raise SystemExit("checkpoint belongs to a different run/input: %s" % checkpoint_path)
        if bool(checkpoint.get("no_rank")) != bool(args.no_rank):
            raise SystemExit("checkpoint no_rank mismatch: %s" % checkpoint_path)
        if checkpoint.get("limit") != args.limit:
            raise SystemExit("checkpoint limit %s != current limit %s"
                             % (checkpoint.get("limit"), args.limit))
        if checkpoint.get("snapshots") != args.snapshots:
            raise SystemExit("checkpoint snapshots dir mismatch: %s"
                             % checkpoint.get("snapshots"))
        stats.update(checkpoint["stats"])
        with open(temp_jsonl, "r+b") as stream:
            stream.truncate(checkpoint["bytes"])
        start_index = checkpoint["next_index"]
        writer = OrderedJsonlWriter(temp_jsonl, resume=True, checkpoint=checkpoint)
        print("resume at symbol_index=%d records=%d" %
              (start_index, stats["record_count"]), flush=True)
    else:
        for path in (temp_jsonl, checkpoint_path):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
        start_index = 0
        writer = OrderedJsonlWriter(temp_jsonl, resume=False)

    entries = {}
    if args.snapshots:
        existing = snapshot_mod.read_manifest(args.snapshots)
        if resume:
            entries = _scan_snapshot_entries(args.snapshots)
            print("snapshot entries scanned=%d" % len(entries), flush=True)
        elif existing is not None and not snapshot_mod.version_mismatches(existing):
            entries = dict(existing.get("symbols") or {})
        else:
            if existing is not None:
                print("snapshot manifest version mismatch; entries reset", flush=True)
            else:
                entries = _scan_snapshot_entries(args.snapshots)

    # limit is stored so a later resume cannot silently change the universe.
    _write_json_atomic(checkpoint_path, dict(
        run_id=args.run_id, input_path=args.input_path, no_rank=args.no_rank,
        limit=args.limit, snapshots=args.snapshots,
        next_index=start_index, bytes=writer.tell(),
        last_order_key=None, stats=_stats_snapshot(stats)))

    extra = dict(rank_injected=rank_pools is not None, rank_pool=stats["rank_pool"],
                 rank_rule="malf/percentile.py ExpandingPool; same level+direction, dd<=bar date, MIN_POOL=30",
                 resumed=resume, workers=args.workers)
    if args.snapshots:
        extra["snapshot_dir"] = args.snapshots
    try:
        run_pass2(args.input_path, spans, start_index, writer, stats,
                  args.source_run_id, args.run_id, rank_pools, checkpoint_path,
                  args.no_rank, args.limit, workers=args.workers,
                  snapshots_dir=args.snapshots, entries=entries)
        writer.close()
        if args.snapshots:
            extra["snapshot_count"] = len(entries)
            snapshot_mod.write_manifest(args.snapshots, entries, run_id=args.run_id)
            print("snapshots=%d manifest=%s" % (
                len(entries), snapshot_mod.manifest_path(args.snapshots)), flush=True)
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
        try:
            os.remove(checkpoint_path)
        except FileNotFoundError:
            pass
    except Exception:
        # Keep temp_jsonl + checkpoint so --resume can continue.
        try:
            os.remove(temp_metadata)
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
