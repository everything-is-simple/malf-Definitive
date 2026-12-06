# -*- coding: utf-8 -*-
"""E-5：已死波段池持久化——每日增量不再全市场重建分位池。

背景（TASK-LOG T-87 / 封账文档 24 号）：分位池 = 全市场已死波段的冻结读数
（malf/percentile.py ExpandingPool），此前每天 pass1 对 5,913 只各跑一遍 Core 重建，约 8 分钟。
61 键里没有死波段的只数，故增量 JSONL 还原不出池条目；改为：
  旧池（盘上） + 本轮新死波段（build_wave_positions_resume(collect_dead=True) 导出）
  == 对当前完整 K 线全市场重建的池           （逐条同序，lab/e5_pool_check.py 实证）

存放：<快照目录>/dead_pools.json（与快照同目录、同一次运行写成，故不加命令行参数）。
每只一条：bar_count / last_bar_dt（该条目对应的 K 线末根）+ small / big 两个紧凑数组。
条目只在「bar_count、last_bar_dt 与该标的快照一致」时才可续用，否则对该标的整只重算；
无新增根的标的条目原样保留——其有效性由 IN-4 闸保证（历史段逐字节未变）。

信任规则（lab/incr_update.py 调用）：只有 IN-4 闸「对着已有指纹校验通过」才读旧池；
首次运行、--rebuild-fingerprint、--no-boundary 一律全量重建。
`--limit` 只读不写（绝不用部分标的覆盖全量池）。

用法（全量重跑后、或首次启用时，一次性建池约 8 分钟）：
    python lab/dead_pool.py data/raw/history/bars_all_history.csv --snapshots data/state/snapshots
"""
import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lab"))

from malf.service import collect_dead_waves
from malf import snapshot as snapshot_mod
from build_service_history import group_spans, iter_group_bars, _write_json_atomic

POOL_NAME = "dead_pools.json"
POOL_FORMAT = "dead-pool-v2"   # v2: small 加 hl 字段（HL/LH 确认次数，对应 P30 hl_count）
LAYERS = ("small", "big")
FIELDS = {"small": ("dir", "dd", "final_span", "n", "hl"),
           "big":  ("dir", "dd", "final_span", "cnt")}


def pool_path(snapshots_dir):
    return os.path.join(snapshots_dir, POOL_NAME)


def pack(dead):
    """dict(small=[{dir,dd,final_span,n}], big=[...]) → 紧凑数组（省一半以上体积）。"""
    return {layer: [[w[name] for name in FIELDS[layer]] for w in dead[layer]]
            for layer in LAYERS}


def unpack(entry):
    return {layer: [dict(zip(FIELDS[layer], row)) for row in entry.get(layer) or []]
            for layer in LAYERS}


def make_entry(dead, bar_count, last_bar_dt):
    packed = pack(dead)
    return dict(bar_count=bar_count, last_bar_dt=last_bar_dt,
                small=packed["small"], big=packed["big"])


def new_store(source_run_id, run_id):
    return dict(pool_format=POOL_FORMAT, versions=snapshot_mod.current_versions(),
                source_run_id=source_run_id, run_id=run_id, symbols={})


def load(snapshots_dir):
    """读旧池；缺失 / 损坏 / 格式或版本不符一律返回 None（调用方全量重建，不猜）。"""
    path = pool_path(snapshots_dir)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as stream:
            store = json.load(stream)
    except (OSError, ValueError):
        return None
    if (not isinstance(store, dict) or store.get("pool_format") != POOL_FORMAT
            or not isinstance(store.get("symbols"), dict)):
        return None
    bad = snapshot_mod.version_mismatches(store)
    if bad:
        return None
    return store


def save(snapshots_dir, store, run_id, source_run_id=None):
    """原子写。先写临时文件再 os.replace，中断不会留下半截池。"""
    store = dict(store)
    store["run_id"] = run_id
    if source_run_id is not None:
        store["source_run_id"] = source_run_id
    store["symbol_count"] = len(store["symbols"])
    store["dead_count"] = {layer: sum(len(e.get(layer) or []) for e in store["symbols"].values())
                           for layer in LAYERS}
    _write_json_atomic(pool_path(snapshots_dir), store)
    return store


def flatten(store, replace):
    """旧池 + 本轮替换条目 → build_rank_pools 要的扁平 dict(small=[...], big=[...])。

    replace: {symbol: entry}，覆盖同 symbol 条目；未出现在 replace 的标的条目原样使用。
    顺序 = 标的升序、标的内波段先后，与 build_pools 全量重建的顺序一致（池本身与顺序无关，
    这里保持同序只是为了让"逐条对照"可以直接做）。
    """
    merged = dict(store["symbols"])
    merged.update(replace or {})
    dead = {layer: [] for layer in LAYERS}
    for symbol in sorted(merged):
        part = unpack(merged[symbol])
        for layer in LAYERS:
            dead[layer].extend(part[layer])
    return dead


def counts(dead):
    return {layer: {d: sum(1 for w in dead[layer] if w["dir"] == d) for d in ("UP", "DN")}
            for layer in LAYERS}


def rebuild(input_path, spans, source_run_id=None, run_id=None, progress=True):
    """全量重建：每只跑一遍 Core 收已死波段，并记下该只的 K 线末根（bar_count / last_bar_dt）。

    与 build_service_history.build_pools 同口径（都是 collect_dead_waves），区别只在
    这里按标的保留条目、那边直接压平。
    """
    store = new_store(source_run_id, run_id)
    t0 = time.time()
    for n, span in enumerate(spans, 1):
        bars = list(iter_group_bars(input_path, span))
        if not bars:
            continue
        dead = collect_dead_waves(span[0], bars)
        store["symbols"][span[0]] = make_entry(dead, len(bars), bars[-1][0])
        if progress and n % 500 == 0:
            print("pool rebuild symbols=%d/%d %.0fs" % (n, len(spans), time.time() - t0),
                  flush=True)
    return store


def audit_against_snapshots(store, snapshots_dir):
    """建池后自查：每只条目的 (bar_count, last_bar_dt) 是否等于盘上快照。返回不一致清单。

    不一致不是错误（增量时会对该标的整只重算），但说明池与快照不是同一次运行写的。
    """
    manifest = snapshot_mod.read_manifest(snapshots_dir)
    entries = (manifest.get("symbols") if manifest else None) or {}
    mismatches = []
    for symbol, entry in store["symbols"].items():
        ref = entries.get(symbol)
        if ref is None:
            continue
        if (ref.get("bar_count"), ref.get("last_bar_dt")) != (entry["bar_count"], entry["last_bar_dt"]):
            mismatches.append(symbol)
    missing = [s for s in entries if s not in store["symbols"]]
    return dict(mismatched=sorted(mismatches), not_in_pool=sorted(missing),
                manifest_symbols=len(entries))


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("input_path")
    parser.add_argument("--snapshots", required=True, help="快照目录（池写在同目录）")
    parser.add_argument("--source-run-id", default=None)
    parser.add_argument("--run-id", default="dead-pool-rebuild")
    parser.add_argument("--limit", type=int, default=None, help="只处理前 N 只（smoke；不落盘）")
    args = parser.parse_args()

    spans = sorted(group_spans(args.input_path))
    if args.limit is not None:
        spans = spans[:args.limit]
    t0 = time.time()
    store = rebuild(args.input_path, spans, args.source_run_id, args.run_id)
    dead_total = {layer: sum(len(entry[layer]) for entry in store["symbols"].values())
                  for layer in LAYERS}
    print("pool rebuilt: symbols=%d dead=%s seconds=%.0f" % (
        len(store["symbols"]), dead_total, time.time() - t0))
    if args.limit is not None:
        print("--limit: 不落盘")
        return
    audit = audit_against_snapshots(store, args.snapshots)
    print("audit: manifest_symbols=%d mismatched=%d not_in_pool=%d" % (
        audit["manifest_symbols"], len(audit["mismatched"]), len(audit["not_in_pool"])))
    store = save(args.snapshots, store, args.run_id, args.source_run_id)
    print("pool: %s (%d symbols, %s)" % (
        pool_path(args.snapshots), store["symbol_count"], store["dead_count"]))


if __name__ == "__main__":
    main()
