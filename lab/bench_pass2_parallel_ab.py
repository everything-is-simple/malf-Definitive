"""E-3 A/B 实测：pass2 按 symbol 切分，sequential vs threading(W) vs multiprocessing(W)。

同一批 N 只标的、同一份全市场分位池（pass1 只建一次），三种模式各跑一遍：
比墙钟时间，并逐记录核对三模式输出完全等价（判断并行是否改变读数）。

用法：
  python lab/bench_pass2_parallel_ab.py data/raw/history/bars_all_history.csv \
      --n 10 --workers 4 --out data/processed/bench_e3_ab_20261204

说明：
- 每只标的开始时 build_wave_positions 会对池执行 pool.seek(该股首日)，
  因此按 symbol 切分天然独立；但多线程必须各持一份池副本（共享会抢游标）。
- 多进程在 Windows 走 spawn，池通过 initializer 一次性 pickle 给每个 worker。
- 计时不含 pass1（单独报告）；三模式计时都含读该股 bars 的 I/O。
"""
import argparse
import copy
import json
import multiprocessing as mp
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8")

import build_service_history as bsh  # noqa: E402
from malf.service import build_wave_positions  # noqa: E402

SOURCE_RUN_ID = "bench-e3-ab"
RUN_ID = "bench-e3-ab"

_POOLS = None  # 多进程 worker 内的全局池


def _init_worker(pools):
    global _POOLS
    _POOLS = pools


def _compute_mp(task):
    input_path, span = task
    bars = list(bsh.iter_group_bars(input_path, span))
    records = build_wave_positions(
        span[0], bars, source_run_id=SOURCE_RUN_ID, run_id=RUN_ID, rank_pools=_POOLS)
    return span[0], records


def compute_one(input_path, span, pools):
    bars = list(bsh.iter_group_bars(input_path, span))
    records = build_wave_positions(
        span[0], bars, source_run_id=SOURCE_RUN_ID, run_id=RUN_ID, rank_pools=pools)
    return span[0], records


def run_sequential(input_path, picked, pools):
    out = {}
    t0 = time.time()
    for span in picked:
        symbol, records = compute_one(input_path, span, pools)
        out[symbol] = records
    return out, time.time() - t0


def run_threading(input_path, picked, pools, workers):
    out = {}
    lock = threading.Lock()
    counter = {"i": 0}
    errors = []

    def worker():
        local_pools = copy.deepcopy(pools)  # 每线程独立池副本，避免抢游标
        while True:
            with lock:
                if counter["i"] >= len(picked):
                    return
                span = picked[counter["i"]]
                counter["i"] += 1
            try:
                symbol, records = compute_one(input_path, span, local_pools)
                with lock:
                    out[symbol] = records
            except Exception as exc:  # noqa: BLE001
                with lock:
                    errors.append(repr(exc))

    t0 = time.time()
    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.time() - t0
    if errors:
        raise RuntimeError("threading worker 报错：%s" % errors[0])
    return out, elapsed


def run_multiprocessing(input_path, picked, pools, workers):
    tasks = [(input_path, span) for span in picked]
    t0 = time.time()
    with mp.get_context("spawn").Pool(
            workers, initializer=_init_worker, initargs=(pools,)) as pool:
        results = pool.map(_compute_mp, tasks, chunksize=1)
    elapsed = time.time() - t0
    return {symbol: records for symbol, records in results}, elapsed


def compare(base, other):
    """逐记录比对（JSON 规范化后字符串相等），返回不一致条数与首个差异。"""
    mismatches = 0
    first = None
    if set(base) != set(other):
        return len(set(base) ^ set(other)), "symbol 集合不同"
    for symbol in base:
        a, b = base[symbol], other[symbol]
        if len(a) != len(b):
            mismatches += 1
            first = first or "%s 记录数 %d vs %d" % (symbol, len(a), len(b))
            continue
        for i, (ra, rb) in enumerate(zip(a, b)):
            if json.dumps(ra, sort_keys=True) != json.dumps(rb, sort_keys=True):
                mismatches += 1
                if first is None:
                    first = "%s 第 %d 条不同" % (symbol, i)
    return mismatches, first


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input_path")
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    print("扫描 spans ...", flush=True)
    spans = bsh.group_spans(args.input_path)
    print("spans=%d" % len(spans), flush=True)

    print("pass1 建全市场分位池 ...", flush=True)
    t0 = time.time()
    pools = bsh.build_pools(args.input_path, {}, spans)
    pass1 = time.time() - t0
    print("pass1 done in %.1fs" % pass1, flush=True)

    step = max(1, len(spans) // args.n)
    picked = [spans[i * step] for i in range(args.n)]
    print("标的：%s" % ", ".join(s[0] for s in picked), flush=True)

    seq_out, seq_t = run_sequential(args.input_path, picked, pools)
    print("sequential %.2fs（%.3fs/只）" % (seq_t, seq_t / len(picked)), flush=True)

    th_out, th_t = run_threading(args.input_path, picked, pools, args.workers)
    print("threading(%d) %.2fs 加速 %.2fx" % (args.workers, th_t, seq_t / th_t), flush=True)

    mp_out, mp_t = run_multiprocessing(args.input_path, picked, pools, args.workers)
    print("multiprocessing(%d) %.2fs 加速 %.2fx" % (args.workers, mp_t, seq_t / mp_t), flush=True)

    th_bad, th_first = compare(seq_out, th_out)
    mp_bad, mp_first = compare(seq_out, mp_out)
    result = dict(
        input_path=args.input_path,
        n=len(picked),
        workers=args.workers,
        symbols=[s[0] for s in picked],
        pass1_seconds=round(pass1, 1),
        sequential_seconds=round(seq_t, 2),
        sequential_per_symbol=round(seq_t / len(picked), 3),
        threading_seconds=round(th_t, 2),
        threading_speedup=round(seq_t / th_t, 2),
        multiprocessing_seconds=round(mp_t, 2),
        multiprocessing_speedup=round(seq_t / mp_t, 2),
        threading_mismatch=th_bad,
        threading_first_diff=th_first,
        multiprocessing_mismatch=mp_bad,
        multiprocessing_first_diff=mp_first,
        records_per_symbol={k: len(v) for k, v in seq_out.items()},
    )
    path = os.path.join(args.out, "bench_result.json")
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print("写好：%s" % path, flush=True)
    print("等价核对：threading 不一致 %d 条，multiprocessing 不一致 %d 条"
          % (th_bad, mp_bad), flush=True)


if __name__ == "__main__":
    main()
