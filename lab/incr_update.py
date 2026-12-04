# -*- coding: utf-8 -*-
"""每日增量：按上轮末根只处理新增 bars，产出增量 JSONL 与可复算清单。

关联：TODO §三·补-2 IN-1（增量输入）/ IN-3（幂等与原子）；TASK-LOG T-87。
用法：
    # 只看清单，不跑引擎（IN-1 完成判定：新增行数 / symbol 数 / 日期区间）
    python lab/incr_update.py --prev-run data/processed/o7_v12_backfill_20261214 \
        --bars data/raw/history/bars_all_history.csv \
        --out data/processed/incr_20261214 --run-id incr-20261214 \
        --source-run-id c27-bars-all-history --manifest-only

    # 清单 + 增量产出（只对"有新增根"的标的回放引擎，只写新增根的记录）
    python lab/incr_update.py --prev-run data/processed/o7_v12_backfill_20261214 \
        --bars data/raw/history/bars_all_history.csv \
        --out data/processed/incr_20261214 --run-id incr-20261214 \
        --source-run-id c27-bars-all-history

    python lab/incr_update.py ... --limit 20          # 20 只 smoke
    python lab/incr_update.py ... --resume            # 中断后续跑
    python lab/incr_update.py ... --no-rank           # 跳过分位池（smoke 用）

依赖：Python 3.13 标准库，无第三方；引擎调用 malf/service.py（v1.2）。

边界（已知且有意）：
- 上轮 JSONL 只读，不重写；本轮只产出 delta_*.jsonl。合并视图由调用方按 (symbol, bar_dt, layer) 拼接。
- "无新增根"的标的只报数量，不区分停牌 / 退市（日线数据本身无法区分，需上市元数据）。
- 引擎无状态快照，有新增根的标的需整只回放，再按末根截取；这是当前算力下界，见 TODO IN-1b。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lab"))

from malf.service import (SERVICE_VERSION, build_rank_pools, build_wave_positions,
                          write_run_metadata)
from build_service_history import (OrderedJsonlWriter, build_pools, group_spans,
                                   _read_json, _write_json_atomic)


def _json_string_field(line, key):
    """取一行 JSONL 里某个字符串字段，兼容 `"k":"v"` 与 `"k": "v"` 两种写法。"""
    marker = '"%s"' % key
    k = line.find(marker)
    if k < 0:
        raise ValueError("line without %s: %s" % (key, line[:120]))
    i = line.find(":", k)
    if i < 0:
        raise ValueError("line without value for %s: %s" % (key, line[:120]))
    i += 1
    while i < len(line) and line[i] in " \t":
        i += 1
    if i >= len(line) or line[i] != '"':
        raise ValueError("line has non-string %s: %s" % (key, line[:120]))
    j = line.find('"', i + 1)
    return line[i + 1:j]


def _parse_line_symbol_date(line):
    """从一行 JSONL 里取 (symbol, bar_dt)，不走 json.loads（36M 行时差一个数量级）。"""
    return _json_string_field(line, "symbol"), _json_string_field(line, "bar_dt")


def prev_last_bar(prev_run_dir, cache_path=None):
    """上一轮每个标的的最大 bar_dt。文件按 symbol 连续、日期升序，故每段末行即最大。"""
    jsonl = os.path.join(prev_run_dir, "wave_positions.jsonl")
    if not os.path.exists(jsonl):
        raise SystemExit("prev run has no wave_positions.jsonl: %s" % prev_run_dir)
    if cache_path and os.path.exists(cache_path):
        return _read_json(cache_path)
    index = {}
    prev_symbol = None
    with open(jsonl, encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            symbol, date = _parse_line_symbol_date(line)
            if symbol != prev_symbol:
                index.setdefault(symbol, date)
                prev_symbol = symbol
            index[symbol] = date if date > index[symbol] else index[symbol]
    if not index:
        raise SystemExit("prev run JSONL is empty: %s" % jsonl)
    return index


def scan_input(input_path, spans, prev_index, complete_universe=True):
    """按标的比对：新增根数、首末日期；分出新股 / 有新增 / 无新增。"""
    extended, fresh, stale = [], [], []
    new_rows = 0
    delta_first = delta_last = None
    present = {span[0] for span in spans}
    for symbol, start, end in spans:
        prev_last = prev_index.get(symbol)
        count = 0
        last = None
        with open(input_path, "rb") as stream:
            stream.seek(start)
            while stream.tell() < end:
                line = stream.readline()
                if not line:
                    break
                fields = line.decode("utf-8").rstrip("\r\n").split(",")
                date = fields[1]
                last = date if last is None else max(last, date)
                if prev_last is None or date > prev_last:
                    count += 1
                    delta_first = date if delta_first is None else min(delta_first, date)
                    delta_last = date if delta_last is None else max(delta_last, date)
        if prev_last is None:
            fresh.append(symbol)
            new_rows += count
        elif count:
            extended.append(dict(symbol=symbol, new_rows=count,
                                 prev_last_bar_dt=prev_last, last_bar_dt=last))
            new_rows += count
        else:
            stale.append(dict(symbol=symbol, last_bar_dt=prev_last))
    if complete_universe:
        for symbol in prev_index:
            if symbol not in present:
                stale.append(dict(symbol=symbol, last_bar_dt=prev_index[symbol]))
    return dict(extended=sorted(extended, key=lambda x: x["symbol"]),
                new_symbols=sorted(fresh),
                no_new_bars=sorted(stale, key=lambda x: x["symbol"]),
                new_rows=new_rows,
                delta_first_bar_dt=delta_first,
                delta_last_bar_dt=delta_last)


def _write_manifest(out_dir, manifest):
    _write_json_atomic(os.path.join(out_dir, "incr_manifest.json"), manifest)
    lines = [
        "# 增量清单 %s" % manifest["run_id"],
        "",
        "| 项 | 值 |",
        "|---|---|",
        "| 上轮 run | `%s` |" % manifest["prev_run"],
        "| 上轮标的 / 记录 | %s / %s |" % (
            manifest["prev"]["symbol_count"], manifest["prev"]["record_count"]),
        "| 上轮末根 | %s |" % manifest["prev"]["last_bar_dt"],
        "| 本轮输入 | `%s` |" % manifest["bars_path"],
        "| 新增根 | **%s** |" % manifest["delta"]["new_rows"],
        "| 有新增标的 | %s |" % len(manifest["delta"]["extended"]),
        "| 新股（上市首日不在上轮） | %s |" % len(manifest["delta"]["new_symbols"]),
        "| 无新增根标的（停牌或退市，数据无法区分） | %s |" % len(manifest["delta"]["no_new_bars"]),
        "| 增量日期区间 | %s .. %s |" % (
            manifest["delta"]["delta_first_bar_dt"], manifest["delta"]["delta_last_bar_dt"]),
        "",
        "## 复现",
        "",
        "```",
        manifest["reproduce"],
        "```",
        "",
    ]
    temp = os.path.join(out_dir, "incr_manifest.md.tmp")
    with open(temp, "w", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines))
    os.replace(temp, os.path.join(out_dir, "incr_manifest.md"))


def emit_delta(args, spans, prev_index, delta, out_dir):
    """对"有新增根"的标的整只回放，只写末根之后的记录；输出到 delta JSONL。"""
    by_symbol = {row["symbol"]: row for row in delta["extended"]}
    targets = [span for span in spans
               if span[0] in by_symbol or span[0] in set(delta["new_symbols"])]
    delta_path = os.path.join(out_dir, "delta_wave_positions.jsonl")
    temp_jsonl = delta_path + ".tmp"
    checkpoint_path = os.path.join(out_dir, "incr_checkpoint.json")
    metadata_path = os.path.join(out_dir, "delta_metadata.json")

    stats = dict(record_count=0, symbol_count=0, first_bar_dt=None, last_bar_dt=None,
                 rank_pool=None)
    rank_pools = None
    if not args.no_rank:
        pool_stats = dict(rank_pool=None)
        rank_pools = build_pools(args.bars, pool_stats, spans)
        stats["rank_pool"] = pool_stats["rank_pool"]

    resume = bool(args.resume and os.path.exists(checkpoint_path)
                  and os.path.exists(temp_jsonl))
    if resume:
        checkpoint = _read_json(checkpoint_path)
        if checkpoint["run_id"] != args.run_id or checkpoint["bars_path"] != args.bars:
            raise SystemExit("checkpoint belongs to a different run/input")
        if checkpoint.get("limit") != args.limit:
            raise SystemExit("checkpoint limit mismatch")
        stats.update(checkpoint["stats"])
        with open(temp_jsonl, "r+b") as stream:
            stream.truncate(checkpoint["bytes"])
        start_index = checkpoint["next_index"]
        writer = OrderedJsonlWriter(temp_jsonl, resume=True, checkpoint=checkpoint)
        print("resume at target_index=%d records=%d" % (start_index, stats["record_count"]),
              flush=True)
    else:
        for path in (temp_jsonl, checkpoint_path):
            if os.path.exists(path):
                os.remove(path)
        start_index = 0
        writer = OrderedJsonlWriter(temp_jsonl, resume=False)

    extra = dict(rank_injected=rank_pools is not None, rank_pool=stats["rank_pool"],
                 resumed=resume, mode="delta", prev_run=args.prev_run)
    try:
        for index in range(start_index, len(targets)):
            symbol = targets[index][0]
            prev_last = prev_index.get(symbol)
            bars = []
            _, start, end = targets[index]
            with open(args.bars, "rb") as stream:
                stream.seek(start)
                while stream.tell() < end:
                    line = stream.readline()
                    if not line:
                        break
                    f = line.decode("utf-8").rstrip("\r\n").split(",")
                    bars.append((f[1], float(f[2]), float(f[3]), float(f[4]), float(f[5])))
            records = build_wave_positions(
                symbol, bars, source_run_id=args.source_run_id, run_id=args.run_id,
                rank_pools=rank_pools)
            emitted = [r for r in records if prev_last is None or r["bar_dt"] > prev_last]
            for record in emitted:
                writer.write(record)
            stats["symbol_count"] += 1
            stats["record_count"] += len(emitted)
            for record in emitted:
                date = record["bar_dt"]
                stats["first_bar_dt"] = (date if stats["first_bar_dt"] is None
                                         else min(stats["first_bar_dt"], date))
                stats["last_bar_dt"] = (date if stats["last_bar_dt"] is None
                                        else max(stats["last_bar_dt"], date))
            writer.flush()
            if stats["symbol_count"] % 100 == 0:
                print("symbols=%d delta_records=%d" %
                      (stats["symbol_count"], stats["record_count"]), flush=True)
            _write_json_atomic(checkpoint_path, dict(
                run_id=args.run_id, bars_path=args.bars, limit=args.limit,
                next_index=index + 1, bytes=writer.tell(),
                last_order_key=list(writer.previous) if writer.previous else None,
                stats={k: stats[k] for k in
                       ("record_count", "symbol_count", "first_bar_dt", "last_bar_dt")}))
        writer.close()
        temp_metadata = metadata_path + ".tmp"
        write_run_metadata(
            temp_metadata, source_run_id=args.source_run_id, run_id=args.run_id,
            input_path=args.bars, record_count=stats["record_count"],
            symbol_count=stats["symbol_count"], first_bar_dt=stats["first_bar_dt"],
            last_bar_dt=stats["last_bar_dt"], extra=extra)
        os.replace(temp_jsonl, delta_path)
        os.replace(temp_metadata, metadata_path)
        if os.path.exists(checkpoint_path):
            os.remove(checkpoint_path)
    except Exception:
        if os.path.exists(metadata_path + ".tmp"):
            os.remove(metadata_path + ".tmp")
        raise
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prev-run", required=True, help="上一轮 run 目录（含 wave_positions.jsonl）")
    parser.add_argument("--bars", required=True, help="本轮全量 K 线 CSV（按 symbol 连续、日期升序）")
    parser.add_argument("--out", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--source-run-id", required=True)
    parser.add_argument("--manifest-only", action="store_true", help="只出清单，不跑引擎")
    parser.add_argument("--limit", type=int, default=None, help="只处理前 N 只（smoke）")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--no-rank", action="store_true")
    args = parser.parse_args()

    os.makedirs(args.out, exist_ok=True)
    prev_meta = _read_json(os.path.join(args.prev_run, "run_metadata.json"))
    if prev_meta.get("service_version") != SERVICE_VERSION:
        raise SystemExit("prev run service_version=%s != current %s; run a full rebuild first"
                         % (prev_meta.get("service_version"), SERVICE_VERSION))

    prev_index = prev_last_bar(args.prev_run)
    spans = sorted(group_spans(args.bars))
    if args.limit is not None:
        spans = spans[:args.limit]
    delta = scan_input(args.bars, spans, prev_index, complete_universe=args.limit is None)

    manifest = dict(
        run_id=args.run_id,
        prev_run=args.prev_run,
        bars_path=args.bars,
        prev=dict(symbol_count=prev_meta["symbol_count"],
                  record_count=prev_meta["record_count"],
                  first_bar_dt=prev_meta["first_bar_dt"],
                  last_bar_dt=prev_meta["last_bar_dt"]),
        input=dict(symbol_count=len(spans)),
        delta=delta,
        reproduce=("python lab/incr_update.py --prev-run %s --bars %s --out %s "
                   "--run-id %s --source-run-id %s" % (
                       args.prev_run, args.bars, args.out, args.run_id, args.source_run_id)),
    )
    _write_manifest(args.out, manifest)
    print("manifest: new_rows=%d extended=%d new_symbols=%d no_new=%d" % (
        delta["new_rows"], len(delta["extended"]), len(delta["new_symbols"]),
        len(delta["no_new_bars"])))
    if args.manifest_only:
        return
    stats = emit_delta(args, spans, prev_index, delta, args.out)
    print("delta records=%d symbols=%d dates=%s..%s" % (
        stats["record_count"], stats["symbol_count"],
        stats["first_bar_dt"], stats["last_bar_dt"]))


if __name__ == "__main__":
    main()
