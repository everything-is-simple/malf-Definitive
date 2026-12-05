# -*- coding: utf-8 -*-
"""E-1 全市场增量计时（合成次日一根）。

口径与偏差（必读）：
- 输入 = 全历史 CSV 每只标的追加一根合成日线（日期 2026-11-30，O=H=L=C=该股末根收盘）。
  合成根只用于**性能计时**，其读数没有市场含义。
- 上轮 = 全市场快照生产 run（末根 2026-11-27），快照目录由该 run 产出。
- 计时段 = `incr_update.py` 的 engine_seconds（只含快照加载/续算/快照写回，不含 pass1 建池与输入扫描）；
  本脚本以 --no-rank 运行，pass1 不执行。
- 对照口径：同一次全市场生产跑的 pass2 墙钟（4 worker）与 T-87/T-94 的单只全量回放实测。

用法：
    python lab/e1_incr_timing.py --prev-run data/processed/o7_v13_e1_20261205 \
        --snapshots data/state/snapshots [--bars data/raw/history/bars_all_history.csv]

产物：data/processed/e1_incr_timing_<YYYYMMDD>/{bars_nextday.csv, incr/, report.json}
证据等级：E1（计时）；读数无市场含义（合成根）。
"""
import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEADER = "symbol,date,open,high,low,close"


def add_one_bar(source, target, extra_date):
    """流式复制 CSV，并在每个 symbol 段末尾追加一根合成日线。"""
    started = time.time()
    with open(source, "rb") as reader, open(target, "w", encoding="utf-8",
                                            newline="\n") as writer:
        writer.write(HEADER + "\n")
        reader.readline()
        previous = None
        last = None
        for raw in reader:
            line = raw.decode("utf-8").rstrip("\r\n")
            fields = line.split(",")
            symbol = fields[0]
            if symbol != previous and previous is not None:
                writer.write("%s,%s,%s,%s,%s,%s\n" % (
                    previous, extra_date, last[0], last[1], last[2], last[3]))
            previous = symbol
            last = fields[2:6]
            writer.write(line + "\n")
        if previous is not None:
            writer.write("%s,%s,%s,%s,%s,%s\n" % (
                previous, extra_date, last[0], last[1], last[2], last[3]))
    return time.time() - started


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prev-run", required=True)
    parser.add_argument("--snapshots", required=True)
    parser.add_argument("--bars", default=os.path.join(ROOT, "data", "raw", "history",
                                                       "bars_all_history.csv"))
    parser.add_argument("--extra-date", default="2026-11-30")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    stamp = datetime.date.today().strftime("%Y%m%d")
    out_dir = args.out or os.path.join(ROOT, "data", "processed", "e1_incr_timing_" + stamp)
    os.makedirs(out_dir, exist_ok=True)
    nextday = os.path.join(out_dir, "bars_nextday.csv")
    delta_dir = os.path.join(out_dir, "incr")
    # 计时会推进快照到合成日期；复制一份，避免污染生产快照（生产仍是 2026-11-27）。
    timing_snapshots = os.path.join(out_dir, "snapshots")
    if os.path.isdir(timing_snapshots):
        shutil.rmtree(timing_snapshots)
    shutil.copytree(args.snapshots, timing_snapshots)

    copy_seconds = add_one_bar(args.bars, nextday, args.extra_date)
    command = [sys.executable, "lab/incr_update.py", "--prev-run", args.prev_run,
               "--bars", nextday, "--out", delta_dir, "--run-id",
               "e1-incr-timing-%s" % stamp, "--source-run-id", "e1-incr-timing",
               "--no-rank", "--snapshots", timing_snapshots,
               # IN-4：指纹落在本 run 目录，避免污染生产 data/state/input_fingerprint.json
               "--fingerprint", os.path.join(out_dir, "input_fingerprint.json")]
    started = time.time()
    process = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    wall = time.time() - started
    if process.returncode != 0:
        raise SystemExit(process.stdout[-3000:] + "\n" + process.stderr[-3000:])
    metadata = json.load(open(os.path.join(delta_dir, "delta_metadata.json"),
                              encoding="utf-8"))
    manifest = json.load(open(os.path.join(delta_dir, "incr_manifest.json"),
                              encoding="utf-8"))
    report = dict(
        run_id="e1_incr_timing_%s" % stamp,
        extra_bar_date=args.extra_date,
        prev_run=args.prev_run,
        snapshots=args.snapshots,
        timing_snapshots=timing_snapshots,
        input_rows=manifest["input"]["symbol_count"],
        delta_new_rows=manifest["delta"]["new_rows"],
        delta_symbols=manifest["delta"]["extended"] and len(manifest["delta"]["extended"]),
        delta_records=metadata["record_count"],
        engine_seconds=metadata.get("engine_seconds"),
        wall_seconds=round(wall, 1),
        copy_seconds=round(copy_seconds, 1),
        snapshot_fallback=metadata.get("snapshot_fallback"),
        rank_injected=metadata.get("rank_injected"),
        reproduce=" ".join(command),
    )
    path = os.path.join(out_dir, "report.json")
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("report=%s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
