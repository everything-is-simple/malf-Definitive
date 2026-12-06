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
    python lab/dead_pool.py data/raw/history/bars_all_history.csv --snapshots data/state/snapshots
                                                      # E-5 一次性建池（约 8 分钟；之后每日增量建池）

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
- E-5（2026-12-05）：`--snapshots` 时分位池写在快照目录 `dead_pools.json`，每日只补本轮新死波段，
  不再全市场重建。旧池只在 IN-4 闸对着已有指纹校验通过时才读；首次 / 重建指纹 / 跳过闸时全量重建。
  池条目与该标的快照不一致（新标的、回退标的、续跑时已完成的标的）→ 对该标的整只重算，不猜。
  `--limit` 只读不写池。
"""
import argparse
import contextlib
import hashlib
import json
import multiprocessing as mp
import os
import re
import sys
import tempfile
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lab"))

from malf.service import (SERVICE_VERSION, build_rank_pools, build_wave_positions,
                          build_wave_positions_resume, collect_dead_waves,
                          write_run_metadata)
from malf import snapshot as snapshot_mod
from build_service_history import (OrderedJsonlWriter, group_spans,
                                   _read_json, _write_json_atomic,
                                   _scan_snapshot_entries)
import dead_pool
import input_fingerprint

# 分段计时（T-103）：阶段名 → 累计秒数。只写 delta_metadata 的 stage_seconds 与终端，
# 不进 incr_manifest（清单须同输入逐字节可复现），不影响任何读数。
STAGES = {}


def _stage(name, started):
    """把 [started, now) 计入阶段 name，返回 now 供下一阶段接着用。"""
    now = time.time()
    STAGES[name] = STAGES.get(name, 0.0) + (now - started)
    return now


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

    cache_path 给定时按 (size, mtime_ns) 校验后复用——64GB JSONL 重扫约 3–5 分钟，
    缓存命中后为毫秒级。JSONL 一变（size 或 mtime 变）即重扫，不做模糊匹配。

    多条目（T-104）：缓存文件按"上轮 run 的 JSONL 绝对路径"各存一份（最多
    _CACHE_MAX_ENTRIES 份，超出淘汰最久未更新的一份），互不挤占。此前是单条目：
    tests 用小样本跑 incr_update 会把生产那条（基线 5,913 只）覆盖掉，下一次真实
    增量未命中、重扫 64GB 多付约 217s（T-103 实测）。旧的单条目文件读入时转成一条。
    """
    jsonl = os.path.join(prev_run_dir, "wave_positions.jsonl")
    if not os.path.exists(jsonl):
        raise SystemExit("prev run has no wave_positions.jsonl: %s" % prev_run_dir)
    stat = os.stat(jsonl)
    stamp = dict(path=os.path.abspath(jsonl), size=stat.st_size, mtime_ns=stat.st_mtime_ns)
    key = _cache_key(jsonl)
    entries = {}
    if cache_path and os.path.exists(cache_path):
        try:
            entries = _cache_entries(_read_json(cache_path))
        except (ValueError, OSError):
            entries = {}
        hit = entries.get(key)
        if isinstance(hit, dict) and hit.get("stamp") == stamp \
                and isinstance(hit.get("index"), dict) and hit["index"]:
            return hit["index"]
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
            # 只留 JSONL 仍在盘上的条目（tests 的临时目录跑完即删，顺手清掉）
            fresh = {}
            for name, entry in entries.items():
                path = (entry.get("stamp") or {}).get("path") if isinstance(entry, dict) else None
                if path and os.path.exists(path):
                    fresh[name] = entry
            fresh.pop(key, None)
            fresh[key] = dict(stamp=stamp, index=index)   # 放到最后 = 最近更新
            while len(fresh) > _CACHE_MAX_ENTRIES:
                fresh.pop(next(iter(fresh)))
            _write_json_atomic(cache_path, dict(format=_CACHE_FORMAT, entries=fresh))
        except OSError:
            pass  # 缓存只是加速，写不进去不影响正确性
    return index


_CACHE_FORMAT = "prev-index-v2"
_CACHE_MAX_ENTRIES = 8


def _cache_key(jsonl_path):
    return os.path.normcase(os.path.abspath(jsonl_path))


def _cache_entries(cached):
    """把盘上缓存统一成 {key: dict(stamp, index)}：v2 原样；旧单条目格式转成一条；其余当空。"""
    if isinstance(cached, dict) and isinstance(cached.get("entries"), dict):
        return cached["entries"]
    if isinstance(cached, dict) and isinstance(cached.get("stamp"), dict) \
            and isinstance(cached.get("index"), dict) and cached["index"]:
        stamp = cached["stamp"]
        return {_cache_key(stamp.get("path", "")): dict(stamp=stamp, index=cached["index"])}
    return {}


_DATE_FIELD = re.compile(rb",(\d{4}-\d{2}-\d{2}),")


def _scan_span_fast(data, prev_last, today):
    """整块扫描一个 symbol 段；返回 dict(last, count, first, last_new, future,
    hist_sha256, hist_rows, full_sha256) 或 None（不满足快路径条件，调用方走逐行）。

    快路径条件：无 \\r、无空行、每行都是 6 字段且日期为 YYYY-MM-DD、新旧根不交错
    （全部新根构成段尾）。条件不满足就返回 None，由逐行版处理——两版输出逐字段相同
    （tests/test_scan_fast.py 对照；全历史 CSV 上 5,913 只 hist 哈希与 T-101 逐行版全等）。
    """
    if not data or b"\r" in data or b"\n\n" in data or data[:1] == b"\n":
        return None
    if not data.endswith(b"\n"):
        data = data + b"\n"          # 逐行版对每行都补一个 \\n 再哈希
    dates = _DATE_FIELD.findall(data)
    n = len(dates)
    if n == 0 or n != data.count(b"\n"):
        return None
    newest = max(dates)
    if prev_last is None:
        tail = total = n
    else:
        limit = prev_last.encode("utf-8")
        if newest <= limit:
            tail = total = 0
        else:
            tail = 0
            while tail < n and dates[n - 1 - tail] > limit:
                tail += 1
            total = sum(1 for d in dates if d > limit)
    if tail != total:
        return None                  # 日期乱序、新旧根交错 → 逐行
    offset = len(data)
    end = len(data)
    for _ in range(tail):            # 段尾新根很少，逐根回退找第一根新根的字节偏移
        offset = data.rfind(b"\n", 0, end - 1) + 1
        end = offset
    new_dates = dates[n - tail:]
    return dict(last=newest.decode("utf-8"), count=tail,
                first=(min(new_dates).decode("utf-8") if tail else None),
                last_new=(max(new_dates).decode("utf-8") if tail else None),
                future=(today is not None and newest > today.encode("utf-8")),
                hist_sha256=hashlib.sha256(data[:offset]).hexdigest(),
                hist_rows=n - tail,
                full_sha256=hashlib.sha256(data).hexdigest(),
                full_rows=n)


def _scan_span_lines(stream, start, end, prev_last, today):
    """逐行版（对照实现兼回退）。"""
    count = 0
    last = None
    first = last_new = None
    future = False
    hasher = hashlib.sha256()
    hasher_full = hashlib.sha256()
    hist_rows = full_rows = 0
    stream.seek(start)
    while stream.tell() < end:
        line = stream.readline()
        if not line:
            break
        raw = line.rstrip(b"\r\n")
        if not raw:
            continue
        date = raw.split(b",")[1].decode("utf-8")
        last = date if last is None else (date if date > last else last)
        if today is not None and date > today:
            future = True
        if prev_last is None or date > prev_last:
            count += 1
            first = date if first is None else min(first, date)
            last_new = date if last_new is None else max(last_new, date)
        else:
            hasher.update(raw)
            hasher.update(b"\n")
            hist_rows += 1
        hasher_full.update(raw)
        hasher_full.update(b"\n")
        full_rows += 1
    return dict(last=last, count=count, first=first, last_new=last_new, future=future,
                hist_sha256=hasher.hexdigest(), hist_rows=hist_rows,
                full_sha256=hasher_full.hexdigest(), full_rows=full_rows)


def scan_input(input_path, spans, prev_index, complete_universe=True, today=None,
               want_fingerprint=False):
    """按标的比对：新增根数、首末日期；分出新股 / 有新增 / 无新增。

    IN-4（2026-12-05）一次扫描顺带产出三样东西，不再二次读库：
    - fingerprint：该标的历史段（date <= 上轮末根）的 SHA256（见 lab/input_fingerprint.py）；
    - regressed：本轮末根早于上轮末根（数据倒退）；
    - future：出现晚于 today 的根（today 为 None 时不查）。

    T-102：每段整块读入走 _scan_span_fast（哈希与逐行版逐字节相同）；不满足快路径条件
    （CRLF / 空行 / 日期乱序）的段自动回退 _scan_span_lines。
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
            stream.seek(start)
            row = _scan_span_fast(stream.read(end - start), prev_last, today)
            if row is None:
                row = _scan_span_lines(stream, start, end, prev_last, today)
            if want_fingerprint:
                # hist：闸一直接比的段（<= 上轮末根）；full：本轮全部行 = 引擎处理到的位置
                fingerprints[symbol] = dict(
                    hist_sha256=row["hist_sha256"], hist_rows=row["hist_rows"],
                    prev_last_bar_dt=prev_last, full_sha256=row["full_sha256"],
                    full_rows=row["full_rows"], full_last_bar_dt=row["last"])
            count, last = row["count"], row["last"]
            if row["future"]:
                future.append(symbol)
            if count:
                delta_first = (row["first"] if delta_first is None
                               else min(delta_first, row["first"]))
                delta_last = (row["last_new"] if delta_last is None
                              else max(delta_last, row["last_new"]))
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


def _read_bars(path, span):
    """读一个 symbol 段的全部 K 线 (date, open, high, low, close)。

    整块读（T-104 乙）：一段一次 seek + read，内存里再切行；旧版逐行 readline + tell
    留作 _read_bars_lines 对照（tests/test_read_bars_fast.py）。span 的 end 是行边界
    （group_spans 按 symbol 连续块切），故读 [start, end) 与逐行读到 end 之前等价。
    """
    _, start, end = span
    with open(path, "rb") as stream:
        stream.seek(start)
        data = stream.read(end - start)
    bars = []
    append = bars.append
    for line in data.decode("utf-8").split("\n"):
        if line == "" or line == "\r":
            continue
        f = line.rstrip("\r").split(",")
        append((f[1], float(f[2]), float(f[3]), float(f[4]), float(f[5])))
    return bars


def _read_bars_lines(path, span):
    """旧版逐行读（对照用，勿在生产路径调用）。"""
    bars = []
    _, start, end = span
    with open(path, "rb") as stream:
        stream.seek(start)
        while stream.tell() < end:
            line = stream.readline()
            if not line:
                break
            f = line.decode("utf-8").rstrip("\r\n").split(",")
            bars.append((f[1], float(f[2]), float(f[3]), float(f[4]), float(f[5])))
    return bars


def _snapshot_reason(snapshot, symbol, prev_last, bars):
    """快照能否用于续算；None = 可用，否则给出回退原因（no_snapshot / boundary / version / error）。"""
    if snapshot is None:
        return "no_snapshot"
    if snapshot.get("symbol") != symbol:
        return "boundary"
    if snapshot_mod.version_mismatches(snapshot):
        return "version"
    if (snapshot["last_bar_dt"] != prev_last
            or snapshot["bar_count"] > len(bars)
            or bars[snapshot["bar_count"] - 1][0] != snapshot["last_bar_dt"]):
        return "boundary"
    return None


_POOL_WORKERS = 4          # E-5 第一遍的子进程数上限（E-3 实测 4 worker 最优，T-94）
_POOL_MIN_TARGETS = 200    # 目标少于这个数时起进程的开销不划算，直接顺序跑


def _pool_task(task):
    """E-5 第一遍的计算单元：对一个标的给出"截至当前 K 线已死的全部波段"。

    返回 dict(dead, resumed, new, bar_count, last_bar_dt)。
    - 快照可用且池里旧条目与快照同状态 → 续算导出本段新死，dead = 旧条目 + 新死；
    - 否则（新标的 / 回退 / 续跑时已完成的标的 / 条目与快照不一致）→ 整只重算。
    纯计算、无共享状态，可顺序调用也可交给 multiprocessing。
    """
    bars_path, span, snapshots_dir, prev_last, source_run_id, run_id, old = task
    symbol = span[0]
    bars = _read_bars(bars_path, span)
    result = dict(dead=None, resumed=False, new=dict(small=0, big=0),
                  bar_count=len(bars), last_bar_dt=bars[-1][0] if bars else None)
    if old is not None and bars:
        snapshot = snapshot_mod.load_snapshot(snapshots_dir, symbol)
        if (snapshot is not None
                and _snapshot_reason(snapshot, symbol, prev_last, bars) is None
                and (old["bar_count"], old["last_bar_dt"]) == (snapshot["bar_count"],
                                                               snapshot["last_bar_dt"])):
            try:
                _, _, fresh = build_wave_positions_resume(
                    symbol, bars, snapshot, source_run_id=source_run_id, run_id=run_id,
                    collect_dead=True, emit_records=False)
            except ValueError:
                fresh = None
            if fresh is not None:
                # 新条目 = 旧条目（截至快照末根已死的）+ 本段新死；顺序与全量重建一致。
                prior = dead_pool.unpack(old)
                result.update(
                    dead={layer: prior[layer] + fresh[layer] for layer in dead_pool.LAYERS},
                    resumed=True,
                    new=dict(small=len(fresh["small"]), big=len(fresh["big"])))
                return symbol, result
    result["dead"] = collect_dead_waves(symbol, bars) if bars else dict(small=[], big=[])
    return symbol, result


def _rank_pools_for_delta(args, spans, targets, prev_index, start_index, trusted):
    """建分位池，返回 (rank_pools, pool_state, info)。

    pool_state：dict(store, replace)，供全部标的成功后落池；None = 不落盘（无 --snapshots
    或 --limit）。info：池来源与耗时，写进 delta_metadata，不进 incr_manifest。

    E-5（2026-12-05）：--snapshots 且 IN-4 闸「对着已有指纹校验通过」时读旧池，只对
    本轮有新增根的标的续算出"新死波段"，旧池 + 新死 == 全市场重建；其余情形全量重建
    （口径同 build_service_history.build_pools：每只 collect_dead_waves）。
    两遍结构：先收新死波段建池（不算记录），再算记录——当日死的波段当日就要进分位
    （4.3.3 含当日跨股），所以池必须先于任何一条带分位的记录定下来。
    """
    t0 = time.time()
    store = dead_pool.load(args.snapshots) if (args.snapshots and trusted) else None
    if store is not None:
        # 池里缺的标的必须都是本轮目标（新股 / 回退标的会在下面逐只补条目）；
        # 否则说明池本身残缺（例如是 --limit 写的）→ 不猜，全量重建。
        target_set = {span[0] for span in targets}
        if any(span[0] not in store["symbols"] and span[0] not in target_set
               for span in spans):
            store = None
    t = _stage("pool_load", t0)
    if store is None:
        fresh = dead_pool.rebuild(args.bars, spans, progress=False)
        t = _stage("pool_rebuild", t)
        dead = dead_pool.flatten(fresh, {})
        info = dict(source="rebuild", symbols=len(fresh["symbols"]),
                    seconds=round(time.time() - t0, 3), pool_counts=dead_pool.counts(dead))
        print("rank pool: full rebuild symbols=%d seconds=%.1f" % (
            info["symbols"], info["seconds"]), flush=True)
        state = dict(store=fresh, replace={}) if (args.snapshots and args.limit is None) else None
        t = _stage("pool_flatten", t)
        pools = build_rank_pools(dead)
        _stage("pool_build_rank_pools", t)
        return pools, state, info

    replace = {}
    info = dict(source="incremental", symbols=len(store["symbols"]),
                resume=0, recomputed=0, new_dead=dict(small=0, big=0))

    def _absorb(symbol, result):
        if result["resumed"]:
            info["resume"] += 1
            info["new_dead"]["small"] += result["new"]["small"]
            info["new_dead"]["big"] += result["new"]["big"]
        else:
            info["recomputed"] += 1
        replace[symbol] = dead_pool.make_entry(result["dead"], result["bar_count"],
                                               result["last_bar_dt"])
    # 每个标的一个任务，交给 _pool_task；标的数够多时用多进程（与 E-3 同一做法）。
    # 续跑（--resume）时已完成的标的（index < start_index）快照已前移、池条目没跟上，
    # 不给旧条目，任务里对其整只重算。
    tasks = [(args.bars, span, args.snapshots, prev_index.get(span[0]),
              args.source_run_id, args.run_id,
              store["symbols"].get(span[0]) if index >= start_index else None)
             for index, span in enumerate(targets)]
    workers = min(_POOL_WORKERS, os.cpu_count() or 1)
    t = time.time()
    if len(tasks) >= _POOL_MIN_TARGETS and workers > 1:
        context = mp.get_context("spawn")
        with context.Pool(workers) as pool:
            results = pool.imap(_pool_task, tasks, chunksize=16)
            for symbol, result in results:
                _absorb(symbol, result)
    else:
        for task in tasks:
            symbol, result = _pool_task(task)
            _absorb(symbol, result)
    t = _stage("pool_pass1", t)
    merged = dead_pool.flatten(store, replace)
    t = _stage("pool_flatten", t)
    info["seconds"] = round(time.time() - t0, 3)
    info["pool_counts"] = dead_pool.counts(merged)
    print("rank pool: incremental resume=%d recomputed=%d new_dead=%s seconds=%.1f" % (
        info["resume"], info["recomputed"], info["new_dead"], info["seconds"]), flush=True)
    state = dict(store=store, replace=replace) if args.limit is None else None
    pools = build_rank_pools(merged)
    _stage("pool_build_rank_pools", t)
    return pools, state, info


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
    t = time.time()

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

    rank_pools = None
    pool_state = None
    if not args.no_rank:
        rank_pools, pool_state, pool_info = _rank_pools_for_delta(
            args, spans, targets, prev_index, start_index, args.pool_trusted)
        stats["rank_pool"] = pool_info.pop("pool_counts")   # 与 run_metadata 的 rank_pool 同形
        stats["rank_pool_source"] = pool_info

    entries = {}
    t = time.time()
    if args.snapshots:
        os.makedirs(args.snapshots, exist_ok=True)
        if args.resume and os.path.exists(os.path.join(out_dir, "incr_checkpoint.json")):
            entries = _scan_snapshot_entries(args.snapshots)
        else:
            existing = snapshot_mod.read_manifest(args.snapshots)
            if existing is not None and not snapshot_mod.version_mismatches(existing):
                entries = dict(existing.get("symbols") or {})
    _stage("setup", t)
    fallbacks = dict(no_snapshot=0, boundary=0, version=0, error=0)

    extra = dict(rank_injected=rank_pools is not None, rank_pool=stats["rank_pool"],
                 resumed=resume, mode="delta", prev_run=args.prev_run)
    if args.snapshots:
        extra["snapshot_dir"] = args.snapshots
    try:
        for index in range(start_index, len(targets)):
            symbol = targets[index][0]
            prev_last = prev_index.get(symbol)
            t = time.time()
            bars = _read_bars(args.bars, targets[index])
            t = _stage("read_bars", t)
            if args.snapshots:
                snapshot = snapshot_mod.load_snapshot(args.snapshots, symbol)
                reason = _snapshot_reason(snapshot, symbol, prev_last, bars)
                t = _stage("load_snapshot", t)
                records = None
                if reason is None:
                    try:
                        records, snapshot_new = build_wave_positions_resume(
                            symbol, bars, snapshot, source_run_id=args.source_run_id,
                            run_id=args.run_id, rank_pools=rank_pools)
                    except ValueError:
                        reason = "error"
                t = _stage("engine_core", t)
                if reason is not None:
                    fallbacks[reason] += 1
                    records, snapshot_new = build_wave_positions(
                        symbol, bars, source_run_id=args.source_run_id,
                        run_id=args.run_id, rank_pools=rank_pools, collect_snapshot=True)
                    t = _stage("engine_fallback", t)
                snapshot_mod.write_snapshot(args.snapshots, snapshot_new)
                stats["snapshots_written"] += 1
                entries[symbol] = dict(bar_count=snapshot_new["bar_count"],
                                       last_bar_dt=snapshot_new["last_bar_dt"])
                t = _stage("write_snapshot", t)
            else:
                records = build_wave_positions(
                    symbol, bars, source_run_id=args.source_run_id, run_id=args.run_id,
                    rank_pools=rank_pools)
                t = _stage("engine_core", t)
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
            t = _stage("emit_records", t)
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
            t = _stage("checkpoint", t)
        # engine_seconds 口径不变（E-1 起 = 读快照 + 续算 / 回放），改由分段累计得到
        stats["engine_seconds"] += (STAGES.get("load_snapshot", 0.0)
                                    + STAGES.get("engine_core", 0.0)
                                    + STAGES.get("engine_fallback", 0.0))
        t = time.time()
        writer.close()
        if args.snapshots:
            snapshot_mod.write_manifest(args.snapshots, entries, run_id=args.run_id)
            extra["snapshot_count"] = len(entries)
            extra["snapshot_fallback"] = dict(fallbacks)
            stats["fallback"] = dict(fallbacks)
        t = _stage("write_snapshot_manifest", t)
        if pool_state is not None:
            # E-5：全部标的成功后才落池（原子写）；中途失败则旧池原样保留，
            # 下次按「条目与快照不一致 → 该标的整只重算」自愈。
            store = pool_state["store"]
            store["symbols"].update(pool_state["replace"])
            dead_pool.save(args.snapshots, store, args.run_id, args.source_run_id)
        t = _stage("pool_save", t)
        extra["engine_seconds"] = round(stats["engine_seconds"], 3)
        extra["stage_seconds"] = {k: round(v, 3) for k, v in STAGES.items()}
        if not args.no_rank:
            extra["rank_pool_source"] = stats["rank_pool_source"]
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
        _stage("finalize", t)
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

    STAGES.clear()
    t = time.time()
    os.makedirs(args.out, exist_ok=True)
    prev_meta = _read_json(os.path.join(args.prev_run, "run_metadata.json"))
    if prev_meta.get("service_version") != SERVICE_VERSION:
        raise SystemExit("prev run service_version=%s != current %s; run a full rebuild first"
                         % (prev_meta.get("service_version"), SERVICE_VERSION))

    # 上轮末根索引缓存放 data/state（不写进产物 run 目录，保持基线只读）
    t = _stage("startup", t)
    prev_index = prev_last_bar(
        args.prev_run,
        cache_path=os.path.join(ROOT, "data", "state", "prev_index_cache.json"))
    t = _stage("prev_index", t)
    spans = sorted(group_spans(args.bars))
    if args.limit is not None:
        spans = spans[:args.limit]
    t = _stage("group_spans", t)

    # IN-4 三道闸：历史段被改 / 数据倒退 / 未来日期。不通过就中止，不写任何产物。
    # 注意：manifest 的 boundary 段只放"输入事实"（同一天同输入必须逐字节可复现），
    # 不放 first_run / summary 这类运行态字段。
    fingerprint_path = args.fingerprint or input_fingerprint.default_path(ROOT)
    today = args.today or time.strftime("%Y-%m-%d")
    want_fp = not args.no_boundary
    pool_trusted = False
    delta = scan_input(args.bars, spans, prev_index,
                       complete_universe=args.limit is None,
                       today=today if want_fp else None,
                       want_fingerprint=want_fp)
    t = _stage("scan_input", t)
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
        # E-5：只有"对着已有指纹校验通过"才证明历史段自上次以来逐字节未变，
        # 盘上的旧池才可信。首次运行 / --rebuild-fingerprint / --no-boundary 一律重建。
        pool_trusted = not report["first_run"]
    args.pool_trusted = pool_trusted
    t = _stage("boundary", t)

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
    t = _stage("write_manifest", t)
    print("manifest: new_rows=%d extended=%d new_symbols=%d no_new=%d" % (
        delta["new_rows"], len(delta["extended"]), len(delta["new_symbols"]),
        len(delta["no_new_bars"])))
    # 指纹描述的是"引擎已处理到的输入"。--manifest-only 没跑引擎，原样落 hist（不推进）；
    # 正常增量在成功之后才落 full（见下），失败 / 被拦都不推进。
    # --limit 只覆盖部分标的，绝不落盘（否则会用局部覆盖全量基线）。
    if args.manifest_only:
        if want_fp and args.limit is None:
            payload = input_fingerprint.save(fingerprint_path, delta["fingerprint"],
                                             run_id=args.run_id, processed=False)
            print("fingerprint: %s (%d symbols, manifest-only)" % (
                fingerprint_path, payload["symbol_count"]))
        return
    stats = emit_delta(args, spans, prev_index, delta, args.out)
    if want_fp and args.limit is None:
        payload = input_fingerprint.save(fingerprint_path, delta["fingerprint"],
                                         run_id=args.run_id)
        print("fingerprint: %s (%d symbols)" % (fingerprint_path, payload["symbol_count"]))
    print("delta records=%d symbols=%d dates=%s..%s engine_seconds=%.2f" % (
        stats["record_count"], stats["symbol_count"],
        stats["first_bar_dt"], stats["last_bar_dt"], stats["engine_seconds"]))
    if stats.get("fallback"):
        print("snapshot fallback=%s" % (stats["fallback"],))
    if stats.get("rank_pool_source"):
        print("rank pool source=%s" % (stats["rank_pool_source"],))
    print("stages=%s total=%.1fs" % (
        " ".join("%s=%.1f" % (k, v) for k, v in STAGES.items()), sum(STAGES.values())))


# ---------------------------------------------------------------------------
# 运行账（2026-12-06 T-106，工程变更路径：只加账，不改业务）
# 目的：人推一把时留下可查日志与一条状态；失败不再只剩终端一行。
# 边界：不改引擎调用、不改产物字段、不改退出码；路径可用环境变量外指
#       （MALF_LOG_DIR / MALF_STATUS_PATH），供 smoke 与测试隔离。
# ---------------------------------------------------------------------------
class _TeeStream(object):
    """同时写终端与日志文件；写出的内容与原先完全相同。"""

    def __init__(self, *streams):
        self._streams = streams

    def write(self, data):
        for stream in self._streams:
            stream.write(data)

    def flush(self):
        for stream in self._streams:
            try:
                stream.flush()
            except Exception:
                pass

    def __getattr__(self, name):
        return getattr(self._streams[0], name)


def _peek_argv(argv, names):
    found = {}
    for i, item in enumerate(argv):
        if item in names and i + 1 < len(argv):
            found[item.lstrip("-").replace("-", "_")] = argv[i + 1]
    return found


def _isolated(out_path):
    """out 落在系统临时目录时视为隔离运行（测试 / 演练）：账本不进生产路径。

    否则 tests 里以 subprocess 调本脚本，会把生产 data/state/incr_status.json
    覆盖成 2 只临时数据的状态（与 T-103 缓存被覆盖同类）。
    """
    if not out_path:
        return False
    base = os.path.normcase(os.path.abspath(tempfile.gettempdir()))
    target = os.path.normcase(os.path.abspath(out_path))
    return target == base or target.startswith(base + os.sep)


def _runlog_path(run_id, out_path=None):
    if _isolated(out_path):
        os.makedirs(out_path, exist_ok=True)
        return os.path.join(out_path, "incr_run.log")
    log_dir = os.environ.get("MALF_LOG_DIR") or os.path.join(ROOT, "data", "logs")
    os.makedirs(log_dir, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in run_id)[:60]
    return os.path.join(log_dir, "incr_%s_%s.log" % (stamp, safe))


def _status_file(out_path=None):
    if _isolated(out_path):
        return os.path.join(out_path, "incr_status.json")
    return os.environ.get("MALF_STATUS_PATH") or os.path.join(
        ROOT, "data", "state", "incr_status.json")


def _emit_status(base, status, exit_code, started, detail=None):
    payload = dict(base)
    payload.update(
        status=status,
        exit_code=exit_code,
        finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        duration_s=round(time.time() - started, 2),
        stages={k: round(v, 2) for k, v in STAGES.items()},
        stages_total_s=round(sum(STAGES.values()), 2),
    )
    if detail:
        payload["error"] = detail
    try:
        _write_json_atomic(_status_file(base.get("out")), payload)
    except Exception as exc:
        print("[runlog] status not written: %s" % exc, file=sys.stderr)


def _run_logged(fn):
    """给 main 套一层账：stdout 双写日志、退出码与状态落盘。行为与退出码不变。"""
    started = time.time()
    started_at = time.strftime("%Y-%m-%d %H:%M:%S")
    peeked = _peek_argv(sys.argv[1:], ("--run-id", "--out", "--prev-run", "--limit"))
    run_id = peeked.get("run_id") or "unknown"
    limit = peeked.get("limit")
    base = dict(run_id=run_id, out=peeked.get("out"),
                prev_run=peeked.get("prev_run"),
                limit=int(limit) if limit and limit.isdigit() else None,
                started_at=started_at, pid=os.getpid())
    try:
        log_path = _runlog_path(run_id, peeked.get("out"))
        base["log_path"] = log_path
        log = open(log_path, "a", encoding="utf-8")
    except Exception as exc:
        print("[runlog] log unavailable (%s); continue without log" % exc, file=sys.stderr)
        return fn()

    try:
        log.write("# argv: %s\n" % " ".join(sys.argv))
        log.write("# start: %s pid=%d\n" % (started_at, os.getpid()))
        log.flush()
        tee = _TeeStream(sys.stdout, log)
        with contextlib.redirect_stdout(tee), contextlib.redirect_stderr(tee):
            try:
                fn()
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
                detail = None if code == 0 else "exit %s" % (exc.code,)
                if run_id != "unknown":
                    _emit_status(base, "ok" if code == 0 else "blocked", code, started, detail)
                raise
            except BaseException:
                trace = traceback.format_exc()
                log.write("\n# traceback\n%s\n" % trace)
                if run_id != "unknown":
                    _emit_status(base, "failed", 1, started, trace.strip().splitlines()[-1])
                raise
            else:
                if run_id != "unknown":
                    _emit_status(base, "ok", 0, started)
            finally:
                log.flush()
    finally:
        log.close()


if __name__ == "__main__":
    _run_logged(main)
