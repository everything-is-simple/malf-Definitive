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
    python lab/incr_update.py ... --snapshots data/state/snapshots
                                                      # E-1 续算（缺快照/边界/版本不符自动回退）

依赖：Python 3.13 标准库，无第三方；引擎调用 malf/service.py（v1.3）。

边界（已知且有意）：
- 上轮 JSONL 只读，不重写；本轮只产出 delta_*.jsonl。合并视图由调用方按 (symbol, bar_dt, layer) 拼接。
- "无新增根"的标的只报数量，不区分停牌 / 退市（日线数据本身无法区分，需上市元数据）。
- 无 --snapshots 时仍整只回放（有新增根的标的），这是传统路径，也是快照路径的回退路径。
- --snapshots 时快照末根必须等于上轮末根，否则回退（防止重发已输出过的记录）。
- IN-4（2026-12-05）：增量前先过三道闸——历史段被改（复权口径变更 / 数据修订）、数据倒退、
  未来日期。任一触发即 SystemExit(2)，**不写任何产物**，stderr 给出全量命令。
  指纹默认 `data/state/input_fingerprint.json`；全量重跑后须 `--rebuild-fingerprint`。
  `--limit` 与 `--manifest-only` 只校验不落指纹（避免用部分标的覆盖全量基线）。
"""
import argparse
import hashlib
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lab"))

from malf.service import (SERVICE_VERSION, build_rank_pools, build_wave_positions,
                          build_wave_positions_resume, write_run_metadata)
from malf import snapshot as snapshot_mod
from build_service_history import (OrderedJsonlWriter, build_pools, group_spans,
                                   _read_json, _write_json_atomic,
                                   _scan_snapshot_entries)
import input_fingerprint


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
    """上一轮每个标的的最大 bar_dt。文件按 symbol 连续、日期升序，故每段末行即最大。

    cache_path 给定时按 (size, mtime_ns) 校验后复用——64GB JSONL 重扫约 5 分钟，
    缓存命中后为毫秒级。JSONL 一变（size 或 mtime 变）即重扫，不做模糊匹配。
    """
    jsonl = os.path.join(prev_run_dir, "wave_positions.jsonl")
    if not os.path.exists(jsonl):
        raise SystemExit("prev run has no wave_positions.jsonl: %s" % prev_run_dir)
    stat = os.stat(jsonl)
    stamp = dict(path=os.path.abspath(jsonl), size=stat.st_size, mtime_ns=stat.st_mtime_ns)
    if cache_path and os.path.exists(cache_path):
        try:
            cached = _read_json(cache_path)
        except (ValueError, OSError):
            cached = None
        if isinstance(cached, dict) and cached.get("stamp") == stamp \
                and isinstance(cached.get("index"), dict) and cached["index"]:
            return cached["index"]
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
    if cache_path:
        try:
            _write_json_atomic(cache_path, dict(stamp=stamp, index=index))
        except OSError:
            pass  # 缓存只是加速，写不进去不影响正确性
    return index


def scan_input(input_path, spans, prev_index, complete_universe=True, today=None,
               want_fingerprint=False):
    """按标的比对：新增根数、首末日期；分出新股 / 有新增 / 无新增。

    IN-4（2026-12-05）一次扫描顺带产出三样东西，不再二次读库：
    - fingerprint：该标的历史段（date <= 上轮末根）的 SHA256（见 lab/input_fingerprint.py）；
    - regressed：本轮末根早于上轮末根（数据倒退）；
    - future：出现晚于 today 的根（today 为 None 时不查）。
    """
    extended, fresh, stale = [], [], []
    new_rows = 0
    delta_first = delta_last = None
    regressed, future = [], []
    fingerprints = {}
    present = {span[0] for span in spans}
    with open(input_path, "rb") as stream:
        for symbol, start, end in spans:
            if want_fingerprint and symbol in fingerprints:
                raise SystemExit(
                    "输入 CSV 不满足『按 symbol 连续』约定：%s 出现多个段；"
                    "指纹会被后段覆盖，请先归并输入" % symbol)
            prev_last = prev_index.get(symbol)
            count = 0
            last = None
            hasher = hashlib.sha256()
            hist_rows = 0
            stream.seek(start)
            while stream.tell() < end:
                line = stream.readline()
                if not line:
                    break
                raw = line.rstrip(b"\r\n")
                if not raw:
                    continue
                fields = raw.split(b",")
                date = fields[1].decode("utf-8")
                last = date if last is None else (date if date > last else last)
                if today is not None and date > today:
                    if symbol not in future:
                        future.append(symbol)
                if prev_last is None or date > prev_last:
                    count += 1
                    delta_first = date if delta_first is None else min(delta_first, date)
                    delta_last = date if delta_last is None else max(delta_last, date)
                else:
                    hasher.update(raw)
                    hasher.update(b"\n")
                    hist_rows += 1
            if want_fingerprint:
                fingerprints[symbol] = dict(hist_sha256=hasher.hexdigest(),
                                            hist_rows=hist_rows,
                                            prev_last_bar_dt=prev_last)
            if prev_last is not None and last is not None and last < prev_last:
                regressed.append(symbol)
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
                delta_last_bar_dt=delta_last,
                fingerprint=(dict(symbols=fingerprints,
                                  regressed=sorted(regressed),
                                  future=sorted(future)) if want_fingerprint else None),
                regressed=sorted(regressed),
                future=sorted(future))


def _boundary_text(boundary):
    """manifest 的边界摘要：只由输入事实决定，同一天同输入必须可复现。"""
    if not boundary:
        return "未校验"
    if boundary.get("skipped"):
        return "未校验（--no-boundary）"
    if not boundary.get("ok"):
        return "未通过：%s" % "；".join(boundary.get("blocked_by") or [])
    return "通过（历史段未变；新股 %d 只）" % len(boundary.get("appeared") or [])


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
        "| 输入边界（IN-4） | %s |" % _boundary_text(manifest.get("boundary")),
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
    """对"有新增根"的标的算增量：只写末根之后的记录。

    --snapshots（E-1）：优先从快照续算；边界/版本/缺失任一不符即回退整只回放并重建快照。
    回退原因逐类计数写入 manifest 与 run_metadata——快照只影响速度，不影响读数。
    """
    by_symbol = {row["symbol"]: row for row in delta["extended"]}
    targets = [span for span in spans
               if span[0] in by_symbol or span[0] in set(delta["new_symbols"])]
    delta_path = os.path.join(out_dir, "delta_wave_positions.jsonl")
    temp_jsonl = delta_path + ".tmp"
    checkpoint_path = os.path.join(out_dir, "incr_checkpoint.json")
    metadata_path = os.path.join(out_dir, "delta_metadata.json")

    stats = dict(record_count=0, symbol_count=0, first_bar_dt=None, last_bar_dt=None,
                 rank_pool=None, engine_seconds=0.0, snapshots_written=0)
    rank_pools = None
    if not args.no_rank:
        pool_stats = dict(rank_pool=None)
        rank_pools = build_pools(args.bars, pool_stats, spans)
        stats["rank_pool"] = pool_stats["rank_pool"]

    entries = {}
    if args.snapshots:
        os.makedirs(args.snapshots, exist_ok=True)
        if args.resume and os.path.exists(os.path.join(out_dir, "incr_checkpoint.json")):
            entries = _scan_snapshot_entries(args.snapshots)
        else:
            existing = snapshot_mod.read_manifest(args.snapshots)
            if existing is not None and not snapshot_mod.version_mismatches(existing):
                entries = dict(existing.get("symbols") or {})
    fallbacks = dict(no_snapshot=0, boundary=0, version=0, error=0)

    resume = bool(args.resume and os.path.exists(checkpoint_path)
                  and os.path.exists(temp_jsonl))
    if resume:
        checkpoint = _read_json(checkpoint_path)
        if checkpoint["run_id"] != args.run_id or checkpoint["bars_path"] != args.bars:
            raise SystemExit("checkpoint belongs to a different run/input")
        if checkpoint.get("limit") != args.limit:
            raise SystemExit("checkpoint limit mismatch")
        if checkpoint.get("snapshots") != args.snapshots:
            raise SystemExit("checkpoint snapshots dir mismatch")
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
    if args.snapshots:
        extra["snapshot_dir"] = args.snapshots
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
            started = time.time()
            if args.snapshots:
                snapshot = snapshot_mod.load_snapshot(args.snapshots, symbol)
                reason = None
                if snapshot is None:
                    reason = "no_snapshot"
                elif snapshot.get("symbol") != symbol:
                    reason = "boundary"
                elif snapshot_mod.version_mismatches(snapshot):
                    reason = "version"
                elif (snapshot["last_bar_dt"] != prev_last
                      or snapshot["bar_count"] > len(bars)
                      or bars[snapshot["bar_count"] - 1][0] != snapshot["last_bar_dt"]):
                    reason = "boundary"
                records = None
                if reason is None:
                    try:
                        records, snapshot_new = build_wave_positions_resume(
                            symbol, bars, snapshot, source_run_id=args.source_run_id,
                            run_id=args.run_id, rank_pools=rank_pools)
                    except ValueError:
                        reason = "error"
                if reason is not None:
                    fallbacks[reason] += 1
                    records, snapshot_new = build_wave_positions(
                        symbol, bars, source_run_id=args.source_run_id,
                        run_id=args.run_id, rank_pools=rank_pools, collect_snapshot=True)
                stats["engine_seconds"] += time.time() - started
                snapshot_mod.write_snapshot(args.snapshots, snapshot_new)
                stats["snapshots_written"] += 1
                entries[symbol] = dict(bar_count=snapshot_new["bar_count"],
                                       last_bar_dt=snapshot_new["last_bar_dt"])
            else:
                records = build_wave_positions(
                    symbol, bars, source_run_id=args.source_run_id, run_id=args.run_id,
                    rank_pools=rank_pools)
                stats["engine_seconds"] += time.time() - started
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
                snapshots=args.snapshots,
                next_index=index + 1, bytes=writer.tell(),
                last_order_key=list(writer.previous) if writer.previous else None,
                stats={k: stats[k] for k in
                       ("record_count", "symbol_count", "first_bar_dt", "last_bar_dt")}))
        writer.close()
        if args.snapshots:
            snapshot_mod.write_manifest(args.snapshots, entries, run_id=args.run_id)
            extra["snapshot_count"] = len(entries)
            extra["snapshot_fallback"] = dict(fallbacks)
            stats["fallback"] = dict(fallbacks)
        extra["engine_seconds"] = round(stats["engine_seconds"], 3)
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
    parser.add_argument("--snapshots", default=None,
                        help="E-1：快照目录；优先续算，边界/版本不符自动回退整只回放")
    parser.add_argument("--fingerprint", default=None,
                        help="IN-4：输入指纹路径（默认 data/state/input_fingerprint.json）")
    parser.add_argument("--today", default=None,
                        help="IN-4 闸三上限日期 YYYY-MM-DD（默认系统当天）")
    parser.add_argument("--rebuild-fingerprint", action="store_true",
                        help="IN-4：跳过校验直接重建指纹（全量重跑后必做）")
    parser.add_argument("--no-boundary", action="store_true",
                        help="IN-4：跳过边界校验（仅供历史脚本复现，勿用于生产）")
    args = parser.parse_args()

    os.makedirs(args.out, exist_ok=True)
    prev_meta = _read_json(os.path.join(args.prev_run, "run_metadata.json"))
    if prev_meta.get("service_version") != SERVICE_VERSION:
        raise SystemExit("prev run service_version=%s != current %s; run a full rebuild first"
                         % (prev_meta.get("service_version"), SERVICE_VERSION))

    # 上轮末根索引缓存放 data/state（不写进产物 run 目录，保持基线只读）
    prev_index = prev_last_bar(
        args.prev_run,
        cache_path=os.path.join(ROOT, "data", "state", "prev_index_cache.json"))
    spans = sorted(group_spans(args.bars))
    if args.limit is not None:
        spans = spans[:args.limit]

    # IN-4 三道闸：历史段被改 / 数据倒退 / 未来日期。不通过就中止，不写任何产物。
    # 注意：manifest 的 boundary 段只放"输入事实"（同一天同输入必须逐字节可复现），
    # 不放 first_run / summary 这类运行态字段。
    fingerprint_path = args.fingerprint or input_fingerprint.default_path(ROOT)
    today = args.today or time.strftime("%Y-%m-%d")
    want_fp = not args.no_boundary
    delta = scan_input(args.bars, spans, prev_index,
                       complete_universe=args.limit is None,
                       today=today if want_fp else None,
                       want_fingerprint=want_fp)

    boundary = dict(skipped=bool(args.no_boundary), fingerprint_path=fingerprint_path,
                    today=today, ok=True, blocked_by=[], changed=[], vanished=[],
                    regressed=[], future=[], appeared=[])
    if want_fp:
        old_fp = None if args.rebuild_fingerprint else input_fingerprint.load(fingerprint_path)
        report = input_fingerprint.guard(old_fp, delta["fingerprint"], prev_index, today=today)
        boundary.update(ok=report["ok"], blocked_by=report["blocked_by"],
                        changed=report["changed"], vanished=report["vanished"],
                        regressed=report["regressed"], future=report["future"],
                        appeared=report["appeared"])
        print("boundary: %s" % input_fingerprint.summary_line(report))
        if not report["ok"]:
            print(report["message"], file=sys.stderr)
            # 不写 manifest（避免被当成"已出产物"），但留一份可机读的阻断记录
            _write_json_atomic(os.path.join(args.out, "boundary_blocked.json"), report)
            raise SystemExit(2)

    manifest = dict(
        run_id=args.run_id,
        prev_run=args.prev_run,
        bars_path=args.bars,
        prev=dict(symbol_count=prev_meta["symbol_count"],
                  record_count=prev_meta["record_count"],
                  first_bar_dt=prev_meta["first_bar_dt"],
                  last_bar_dt=prev_meta["last_bar_dt"]),
        input=dict(symbol_count=len(spans)),
        boundary=boundary,
        delta={k: v for k, v in delta.items() if k != "fingerprint"},
        reproduce=("python lab/incr_update.py --prev-run %s --bars %s --out %s "
                   "--run-id %s --source-run-id %s" % (
                       args.prev_run, args.bars, args.out, args.run_id, args.source_run_id)),
    )
    _write_manifest(args.out, manifest)
    print("manifest: new_rows=%d extended=%d new_symbols=%d no_new=%d" % (
        delta["new_rows"], len(delta["extended"]), len(delta["new_symbols"]),
        len(delta["no_new_bars"])))
    # 指纹描述的是"输入 CSV 的历史段"，与是否跑引擎无关，故 --manifest-only 也落盘；
    # --limit 只覆盖部分标的，绝不落盘（否则会用局部覆盖全量基线）。
    if want_fp and args.limit is None:
        payload = input_fingerprint.save(fingerprint_path, delta["fingerprint"],
                                         run_id=args.run_id)
        print("fingerprint: %s (%d symbols)" % (fingerprint_path, payload["symbol_count"]))
    if args.manifest_only:
        return
    stats = emit_delta(args, spans, prev_index, delta, args.out)
    print("delta records=%d symbols=%d dates=%s..%s engine_seconds=%.2f" % (
        stats["record_count"], stats["symbol_count"],
        stats["first_bar_dt"], stats["last_bar_dt"], stats["engine_seconds"]))
    if stats.get("fallback"):
        print("snapshot fallback=%s" % (stats["fallback"],))


if __name__ == "__main__":
    main()
