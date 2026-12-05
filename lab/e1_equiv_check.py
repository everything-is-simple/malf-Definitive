# -*- coding: utf-8 -*-
"""E-1 等价性证据：10 只真实标的 × 切点，整跑 vs 前缀快照 + 续算。

命题：对固定标的与切分点，"前缀整跑 + 导出快照 + 恢复 + 续算后缀" 产出的后缀记录、
快照终态与"整只一次跑"完全相同（记录逐字段、快照按读数归一后逐字段）。

做法：
    python lab/e1_equiv_check.py
    python lab/e1_equiv_check.py --symbols 600268.SH,000529 --cuts 20

产物：data/processed/e1_equiv_<YYYYMMDD>/e1_equiv_report.json（逐标的 cuts/fails + 汇总）。
证据等级：E1（本机全历史 CSV 实跑）。
"""
import argparse
import datetime
import json
import os
import random
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf import snapshot as snapshot_mod
from malf.core import small_run_trace
from malf.service import build_wave_positions, build_wave_positions_resume

CSV = os.path.join(ROOT, "data", "raw", "history", "bars_all_history.csv")
SYMBOLS = ["920000.BJ", "600268.SH", "600933.SH", "603381.SH", "688188.SH",
           "000529", "002101", "002694", "300269", "300873"]


def group_spans(path):
    spans, prev, start = [], None, None
    with open(path, "rb") as stream:
        stream.readline()
        offset = stream.tell()
        while True:
            line = stream.readline()
            if not line:
                break
            symbol = line.split(b",", 1)[0].decode("utf-8")
            if prev is None:
                start, prev = offset, symbol
            elif symbol != prev:
                spans.append((prev, start, offset))
                start, prev = offset, symbol
            offset = stream.tell()
    if prev is not None:
        spans.append((prev, start, offset))
    return {span[0]: span for span in spans}


def bars_of(span):
    _, start, end = span
    rows = []
    with open(CSV, "rb") as stream:
        stream.seek(start)
        while stream.tell() < end:
            line = stream.readline()
            if not line:
                break
            fields = line.decode("utf-8").rstrip("\r\n").split(",")
            rows.append((fields[1], float(fields[2]), float(fields[3]),
                         float(fields[4]), float(fields[5])))
    return rows


def dump(records):
    return [json.dumps(r, sort_keys=True, ensure_ascii=False) for r in records]


def norm_snapshot(snapshot):
    data = json.loads(json.dumps(snapshot))
    data.pop("versions", None)
    data["sw"]["k"] = 0
    data["big"]["k"] = 0
    waves = []
    if data["big"]["big"] is not None:
        waves.append(data["big"]["big"])
    waves.extend(data["bigctx"]["dead_tail"])
    for wave in waves:
        wave["sw"] = []
    return json.dumps(data, sort_keys=True)


def check(symbol, bars, cut, full_dump, snap_full):
    prefix = bars[:cut]
    _, snap_cut = build_wave_positions(
        symbol, prefix, source_run_id="e1-equiv", run_id="e1-equiv",
        collect_snapshot=True)
    problem = None
    if snap_cut["bar_count"] != cut or snap_cut["last_bar_dt"] != prefix[-1][0]:
        problem = "snapshot boundary wrong"
    else:
        new, snap_new = build_wave_positions_resume(
            symbol, bars, json.loads(json.dumps(snap_cut)),
            source_run_id="e1-equiv", run_id="e1-equiv")
        if dump(new) != full_dump[2 * cut:]:
            problem = "records differ"
        elif norm_snapshot(snap_new) != norm_snapshot(snap_full):
            problem = "snapshot state differs"
    return problem


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", default=",".join(SYMBOLS))
    parser.add_argument("--cuts", type=int, default=12)
    parser.add_argument("--seed", type=int, default=20261205)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    symbols = [s for s in args.symbols.split(",") if s]
    stamp = datetime.date.today().strftime("%Y%m%d")
    out_dir = args.out or os.path.join(ROOT, "data", "processed", "e1_equiv_" + stamp)
    os.makedirs(out_dir, exist_ok=True)

    spans = group_spans(CSV)
    started = time.time()
    report = dict(run_id="e1_equiv_%s" % stamp, csv=CSV, cuts_per_symbol=args.cuts,
                  seed=args.seed, symbols=[], failures=[])
    for symbol in symbols:
        bars = bars_of(spans[symbol])
        n = len(bars)
        full, snap_full = build_wave_positions(
            symbol, bars, source_run_id="e1-equiv", run_id="e1-equiv",
            collect_snapshot=True)
        events, _, _ = small_run_trace(bars)
        candidates = {n - 1, n // 2, n // 3, 2 * n // 3, 10}
        for event in events:
            candidates.add(event["i"])
            candidates.add(event["i"] + 1)
        candidates = sorted(c for c in candidates if 2 <= c < n)
        rng = random.Random(args.seed)
        if len(candidates) > args.cuts:
            candidates = sorted(rng.sample(candidates, args.cuts))
        fails = 0
        full_dump = dump(full)
        for cut in candidates:
            problem = check(symbol, bars, cut, full_dump, snap_full)
            if problem:
                fails += 1
                report["failures"].append(dict(symbol=symbol, cut=cut,
                                               problem=problem))
        report["symbols"].append(dict(symbol=symbol, bars=n, cuts=len(candidates),
                                      fails=fails))
        print("%s n=%d cuts=%d fails=%d" % (symbol, n, len(candidates), fails),
              flush=True)

    report["total_cuts"] = sum(item["cuts"] for item in report["symbols"])
    report["total_fails"] = sum(item["fails"] for item in report["symbols"])
    report["duration_seconds"] = round(time.time() - started, 1)
    report["versions"] = snapshot_mod.current_versions()
    report_path = os.path.join(out_dir, "e1_equiv_report.json")
    with open(report_path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print("symbols=%d cuts=%d fails=%d duration=%.1fs" % (
        len(report["symbols"]), report["total_cuts"], report["total_fails"],
        report["duration_seconds"]))
    print("report=%s" % report_path)
    return 1 if report["total_fails"] else 0


if __name__ == "__main__":
    sys.exit(main())
