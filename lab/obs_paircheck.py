# -*- coding: utf-8 -*-
"""观察层对拍：旧日更状态表 state_<日期>.csv 对唯一基线（61 键 JSONL）。

用法：
  python lab/obs_paircheck.py \
      --state data/processed/history/daily/state_2026-11-27.csv \
      --prev-run data/processed/o7_v13_e1_20261205 \
      --out data/processed/history/daily/paircheck_state_vs_baseline_2026-11-27.json \
      [--extra-bars data/raw/history/bars_delta.csv] [--spans-cache <json>]

命题（T-105）：三层观察手册与 11-27 截面所用的旧状态表，核心读数 == 唯一基线同一根 K 线的读数。

做法：按 symbol 段读基线每只末根两条（小层、大层），逐格比 phase / direction / new_count /
     no_new_span / wave_age / layer_relation / small_below_big_high / gap_bars；分位用生产池
     （--pools，默认 data/state/snapshots/dead_pools.json）重算，分两种池日期复现：
       own   —— 按该记录自身日期取池（基线口径）
       cross —— 按截面日取池（旧表口径：全部标的用同一个池）
     --extra-bars 给出旧管线多跑的新上市标的的 K 线（date <= 截面日），其死波段加进池后复核。

差异只允许来自四类口径，否则判 FAIL：
  ① 旧表用空串表示「过渡态 / 未初始化」（基线 phase 为 null、direction 仍留值）；
  ② 基线未带 calendar 构建，gap_bars 恒 null（旧表有值属正常）；
  ③ 已停止标的的分位：旧表用截面日池，基线用自身日期池；
  ④ 池成员：旧管线多跑的新上市标的带进过池。
证据等级：E1（实测）。只对拍，不改任何读数；除 --out / --spans-cache 外不写任何文件。
"""
import argparse
import collections
import csv
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lab"), os.path.join(ROOT, "malf")):
    if p not in sys.path:
        sys.path.insert(0, p)

from build_service_history import group_spans  # noqa: E402
from malf.core import small_run, small_waves, big_run, _px  # noqa: E402
from malf.percentile import ExpandingPool, pct  # noqa: E402
import dead_pool  # noqa: E402

TAIL = 1 << 16
FIELDS = [
    ("small_phase", "small", "phase", "text"), ("small_dir", "small", "direction", "text"),
    ("small_n", "small", "new_count", "int"), ("small_nsw", "small", "no_new_span", "int"),
    ("small_age", "small", "wave_age", "int"),
    ("big_phase", "big", "phase", "text"), ("big_dir", "big", "direction", "text"),
    ("big_cnt", "big", "new_count", "int"), ("big_nsw", "big", "no_new_span", "int"),
    ("big_age", "big", "wave_age", "int"),
]
RANKS = [
    ("small_pct_n", "small", "n", "update_rank"),
    ("small_pct_span", "small", "span", "stagnation_rank"),
    ("big_pct_cnt", "big", "n", "update_rank"),
    ("big_pct_span", "big", "span", "stagnation_rank"),
]


def load_last(jsonl, spans):
    """每只标的末根的两条记录（小层、大层）。"""
    last = {}
    with open(jsonl, "rb") as stream:
        for _, start, end in spans:
            stream.seek(max(start, end - TAIL))
            tail = stream.read(end - max(start, end - TAIL)).split(b"\n")
            if start != end - TAIL:
                tail = tail[1:]                      # 丢掉被截断的半行
            recs = [json.loads(line) for line in tail if line.strip()]
            date = recs[-1]["bar_dt"]
            last[recs[-1]["symbol"]] = [r for r in recs if r["bar_dt"] == date]
    return last


def compare_core(rows, last):
    count, bad = collections.Counter(), []
    for sym, recs in last.items():
        row = rows.get(sym)
        if row is None:
            count["missing_in_state"] += 1
            continue
        by = {r["layer"]: r for r in recs}
        if row["date"] != recs[0]["bar_dt"]:
            count["date_mismatch"] += 1
            bad.append([sym, "date", row["date"], recs[0]["bar_dt"]])
        for col, lay, key, kind in FIELDS:
            a, b = row[col], by[lay][key]
            if b is None and a == "":
                count["blank_vs_null"] += 1            # 口径 ①
                continue
            if key == "direction" and a == "" and by[lay]["phase"] is None:
                count["dir_blank_at_transition"] += 1  # 口径 ①
                continue
            ok = (a == b) if kind == "text" else (a != "" and int(a) == b)
            if ok:
                count["cells_equal"] += 1
            else:
                count["core_mismatch"] += 1
                bad.append([sym, col, a, b])
        a, b = row["rel"], by["small"]["layer_relation"]
        if (a == "" and b is None) or a == b:
            count["cells_equal"] += 1
        elif a == "" and by["small"]["phase"] is None:
            count["rel_blank_at_transition"] += 1  # 口径 ①：旧表小层过渡态时层间关系置空
        else:
            count["core_mismatch"] += 1
            bad.append([sym, "rel", a, b])
        a = row["small_below_big_high"]
        b = by["small"]["small_below_big_high"]
        if (a == "" and b is None) or (a != "" and b is not None and int(a) == int(bool(b))):
            count["cells_equal"] += 1
        else:
            count["core_mismatch"] += 1
            bad.append([sym, "small_below_big_high", a, b])
        for col, lay in (("small_gap_bars", "small"), ("big_gap_bars", "big")):
            a, b = row[col], by[lay]["gap_bars"]
            if b is None:
                count["gap_bars_null_in_baseline"] += 1  # 口径 ②（旧表有值或空均记此）
            elif a != "" and int(a) == b:
                count["cells_equal"] += 1
            else:
                count["core_mismatch"] += 1
                bad.append([sym, col, a, b])
    return dict(count), bad


def extra_dead(path, symbols, cross_date):
    """旧管线多跑的标的：date <= 截面日的 K 线 → 死波段（与 lab/daily_state.py 同一套函数）。"""
    bars = collections.defaultdict(list)
    with open(path, encoding="utf-8") as stream:
        for r in csv.DictReader(stream):
            if r["symbol"] in symbols and r["date"] <= cross_date:
                bars[r["symbol"]].append((r["date"], float(r["open"]), float(r["high"]),
                                          float(r["low"]), float(r["close"])))
    small, big, info = [], [], {}
    for sym in sorted(bars):
        b = sorted(bars[sym])
        ev, _ = small_run(b)
        sw = small_waves(ev)
        s_dead = [dict(dir=w["dir"], dd=b[w["d"]][0], final_span=w["final_span"], n=w["n"])
                  for w in sw if w.get("d") is not None]
        bigs, _ = big_run([_px(x[2]) for x in b], [_px(x[3]) for x in b], sw)
        b_dead = [dict(dir=w["dir"], dd=b[w["d"]][0], final_span=0, cnt=w["cnt"])
                  for w in bigs if w.get("d") is not None]
        small += s_dead
        big += b_dead
        info[sym] = dict(bars=len(b), dead_small=len(s_dead), dead_big=len(b_dead))
    return small, big, info


def rank_check(rows, last, small, big, cross_date):
    """分位复现：own = 记录自身日期池；cross = 截面日池。

    池指针只能单向前进才快，故走三遍、每遍方向单一：
      第一遍 旧表值 对 截面日池（指针只 seek 一次）；
      第二遍 基线值 对 自身日期池（按末根日期升序，指针只前跳）；
      第三遍 旧表值 与 基线值 的差（不碰池）。
    """
    ps, pb = ExpandingPool(small, "n"), ExpandingPool(big, "cnt")
    count, bad = collections.Counter(), []
    order = sorted(last, key=lambda s: last[s][0]["bar_dt"])

    def cells(sym, tally_skips=False):
        row, recs = rows.get(sym), last[sym]
        if row is None:
            return
        by = {r["layer"]: r for r in recs}
        group = "active" if recs[0]["bar_dt"] == cross_date else "stopped"
        for col, lay, key, rk in RANKS:
            a = row[col]
            rec = by[lay]
            x = rec["new_count"] if key == "n" else rec["no_new_span"]
            if a == "" or x is None:                    # 无活波段可比（过渡态等）
                if tally_skips:                          # 两遍都会走到这里，只在第一遍计数
                    count[(group, "rank_skipped")] += 1
                continue
            yield group, col, lay, key, rk, float(a), rec, x

    ps.seek(cross_date)
    pb.seek(cross_date)
    for sym in order:
        for group, col, lay, key, rk, old, rec, x in cells(sym, True):
            view = (ps if lay == "small" else pb).before(cross_date, rec["direction"])[0 if key == "n" else 1]
            v_cross = pct(view, x)
            if (v_cross is None and old is None) or (v_cross is not None and abs(v_cross - old) < 1e-9):
                count[(group, "old_eq_cross")] += 1
            else:
                count[(group, "old_unexplained")] += 1
                bad.append([sym, col, "old", old, v_cross])

    for sym in order:
        own = last[sym][0]["bar_dt"]
        ps.seek(own)
        pb.seek(own)
        for group, col, lay, key, rk, old, rec, x in cells(sym):
            base = rec[rk]
            view = (ps if lay == "small" else pb).before(own, rec["direction"])[0 if key == "n" else 1]
            v_own = pct(view, x)
            if (v_own is None and base is None) or (v_own is not None and base is not None
                                                    and abs(v_own - base) < 1e-9):
                count[(group, "base_eq_own")] += 1
            else:
                count[(group, "base_ne_own")] += 1
                bad.append([sym, col, "base", base, v_own])
            if base is None:
                continue
            count[(group, "old_vs_base_max_abs_diff")] = max(
                count[(group, "old_vs_base_max_abs_diff")], abs(old - base))
            if abs(old - base) >= 1e-9:
                count[(group, "old_ne_base")] += 1
                if abs(old - base) <= 1e-4 + 1e-12:
                    count[(group, "old_ne_base_by_last_digit")] += 1   # 只差第 4 位小数
    return dict(("%s/%s" % k, v) for k, v in count.items()), bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", required=True)
    ap.add_argument("--prev-run", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--pools", default=os.path.join(ROOT, "data", "state", "snapshots", "dead_pools.json"))
    ap.add_argument("--extra-bars", default=None)
    ap.add_argument("--spans-cache", default=None)
    a = ap.parse_args()

    t0 = time.time()
    rows = {r["sym"]: r for r in csv.DictReader(open(a.state, encoding="utf-8-sig"))}
    cross_date = max(r["date"] for r in rows.values())
    jsonl = os.path.join(a.prev_run, "wave_positions.jsonl")
    spans = None
    if a.spans_cache and os.path.exists(a.spans_cache):
        spans = json.load(open(a.spans_cache))
    if not spans:
        spans = sorted(group_spans(jsonl))
        if a.spans_cache:
            json.dump(spans, open(a.spans_cache, "w"))
    last = load_last(jsonl, spans)
    print("state rows=%d  baseline symbols=%d  cross_date=%s  spans %.0fs" % (
        len(rows), len(last), cross_date, time.time() - t0), flush=True)

    core, bad_core = compare_core(rows, last)
    flat = dead_pool.flatten(json.load(open(a.pools, encoding="utf-8")), {})
    rank0, bad0 = rank_check(rows, last, flat["small"], flat["big"], cross_date)
    extra = sorted(set(rows) - set(last))
    report = dict(
        state=a.state, prev_run=a.prev_run, pools=a.pools, cross_date=cross_date,
        state_rows=len(rows), baseline_symbols=len(last), symbols_only_in_state=extra,
        core=core, rank_pool_5913=rank0, rank_pool_5913_bad=bad0[:20],
        rank_pool_with_extras=None, extra_symbols=None, core_bad=bad_core[:20])
    rank_bad, info = bad0, None
    if a.extra_bars:
        s_dead, b_dead, info = extra_dead(a.extra_bars, set(extra), cross_date)
        rank1, bad1 = rank_check(rows, last, flat["small"] + s_dead, flat["big"] + b_dead, cross_date)
        report["rank_pool_with_extras"] = rank1
        report["rank_pool_with_extras_bad"] = bad1[:20]
        report["extra_symbols"] = info
        rank_bad = bad1

    # 判定：核心读数 0 不一致；旧表每个分位都被「截面日池」精确复现（含 --extra-bars 带进的成员）；
    # 基线每个分位都被「自身日期池」精确复现（只用 5,913 只的池——基线本就不含新上市标的）。
    verdict = "PASS"
    if core.get("core_mismatch") or core.get("date_mismatch") or core.get("missing_in_state"):
        verdict = "FAIL"
    # 旧表值未被复现（以带 extras 的池为准）；基线值未被复现（以 5,913 只的池为准）
    rank_old_bad = [b for b in rank_bad if b[2] == "old"]
    rank_base_bad = [b for b in bad0 if b[2] == "base"]
    if rank_old_bad or rank_base_bad:
        verdict = "FAIL"
    report["rank_old_unexplained"] = rank_old_bad
    report["rank_base_unexplained"] = rank_base_bad
    report["verdict"] = verdict
    json.dump(report, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
    print("core:", core)
    print("rank (pool 5,913):", rank0)
    if report["rank_pool_with_extras"] is not None:
        print("rank (pool + extras):", rank1, "extras:", info)
    print("VERDICT=%s  report=%s  %.0fs" % (verdict, a.out, time.time() - t0))


if __name__ == "__main__":
    main()
