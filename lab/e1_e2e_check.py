# -*- coding: utf-8 -*-
"""E-1 端到端证据：截断输入 → 快照 → 增量（快照路径 vs 传统整只回放）delta 逐字节比对。

步骤（脚本内自动执行）：
1. 取全历史 CSV 按 symbol 排序的前 N 只，逐只截断到前 90% 根，写临时 CSV；
2. `build_service_history.py` 跑截断输入（--no-rank --snapshots），得到上轮 JSONL 与快照；
3. `incr_update.py --snapshots` 跑完整输入 → delta 快照路径；
4. `incr_update.py`（无快照）跑完整输入 → delta 传统路径；
5. 两条 delta JSONL 逐字节（SHA256）比对。

用法：
    python lab/e1_e2e_check.py
    python lab/e1_e2e_check.py --symbols 20

产物：data/processed/e1_e2e_<YYYYMMDD>/（prev run、两条 delta、报告 json）。
证据等级：E1。
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV = os.path.join(ROOT, "data", "raw", "history", "bars_all_history.csv")
HEADER = "symbol,date,open,high,low,close"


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
    return sorted(spans)


def write_truncated(path, spans):
    with open(CSV, "rb") as source, open(path, "w", encoding="utf-8", newline="\n") as target:
        target.write(HEADER + "\n")
        source.readline()
        for _, start, end in spans:
            source.seek(start)
            block = source.read(end - start).decode("utf-8").splitlines()
            keep = max(2, int(len(block) * 0.9))
            target.write("\n".join(block[:keep]) + "\n")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(command):
    started = time.time()
    process = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if process.returncode != 0:
        raise RuntimeError("command failed: %s\n%s\n%s" % (
            " ".join(command), process.stdout[-2000:], process.stderr[-4000:]))
    return process.stdout.strip().splitlines()[-1] if process.stdout.strip() else "", time.time() - started


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", type=int, default=20)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    stamp = datetime.date.today().strftime("%Y%m%d")
    out_dir = args.out or os.path.join(ROOT, "data", "processed",
                                       "e1_e2e_%s_n%d" % (stamp, args.symbols))
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir)
    trunc = os.path.join(out_dir, "bars_truncated.csv")
    snapshot_dir = os.path.join(out_dir, "snapshots")
    prev_dir = os.path.join(out_dir, "prev_run")
    snap_out = os.path.join(out_dir, "incr_snapshot")
    trad_out = os.path.join(out_dir, "incr_traditional")
    # IN-4：指纹落在本 run 目录，避免污染生产 data/state/input_fingerprint.json
    fp_path = os.path.join(out_dir, "input_fingerprint.json")

    spans = group_spans(CSV)[:args.symbols]
    write_truncated(trunc, spans)
    symbols = [span[0] for span in spans]

    common = ["--source-run-id", "e1-e2e-bars", "--no-rank", "--limit", str(args.symbols)]
    log = []
    line, seconds = run([sys.executable, "lab/build_service_history.py", trunc, prev_dir,
                         "--source-run-id", "e1-e2e-bars", "--run-id", "e1-e2e-prev",
                         "--no-rank", "--snapshots", snapshot_dir, "--limit", str(args.symbols)])
    log.append(dict(step="prev_run_truncated", last_line=line, seconds=round(seconds, 1)))

    line, seconds = run([sys.executable, "lab/incr_update.py", "--prev-run", prev_dir,
                         "--bars", CSV, "--out", snap_out, "--run-id", "e1-e2e-delta",
                         "--source-run-id", "e1-e2e-bars", "--no-rank",
                         "--snapshots", snapshot_dir, "--limit", str(args.symbols),
                         "--fingerprint", fp_path])
    log.append(dict(step="incr_snapshot_path", last_line=line, seconds=round(seconds, 1)))

    line, seconds = run([sys.executable, "lab/incr_update.py", "--prev-run", prev_dir,
                         "--bars", CSV, "--out", trad_out, "--run-id", "e1-e2e-delta",
                         "--source-run-id", "e1-e2e-bars", "--no-rank",
                         "--limit", str(args.symbols), "--fingerprint", fp_path])
    log.append(dict(step="incr_traditional_path", last_line=line, seconds=round(seconds, 1)))

    snap_file = os.path.join(snap_out, "delta_wave_positions.jsonl")
    trad_file = os.path.join(trad_out, "delta_wave_positions.jsonl")
    snap_hash, trad_hash = sha256(snap_file), sha256(trad_file)
    snap_size, trad_size = os.path.getsize(snap_file), os.path.getsize(trad_file)
    snapshot_stats = json.load(open(os.path.join(snap_out, "delta_metadata.json"),
                                    encoding="utf-8"))
    traditional_stats = json.load(open(os.path.join(trad_out, "delta_metadata.json"),
                                       encoding="utf-8"))
    snap_engine = snapshot_stats.get("engine_seconds")
    trad_engine = traditional_stats.get("engine_seconds")
    report = dict(
        run_id="e1_e2e_%s" % stamp, csv=CSV, truncated_csv=trunc,
        symbols=len(symbols), symbol_sample=symbols[:5],
        steps=log,
        snapshot_path=dict(sha256=snap_hash, bytes=snap_size, engine_seconds=snap_engine),
        traditional_path=dict(sha256=trad_hash, bytes=trad_size, engine_seconds=trad_engine),
        identical=(snap_hash == trad_hash),
        engine_speedup=(round(trad_engine / snap_engine, 2)
                        if snap_engine and trad_engine else None),
        snapshot_fallback=snapshot_stats.get("snapshot_fallback"),
    )
    report_path = os.path.join(out_dir, "e1_e2e_report.json")
    with open(report_path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("report=%s" % report_path)
    return 0 if report["identical"] else 1


if __name__ == "__main__":
    sys.exit(main())
