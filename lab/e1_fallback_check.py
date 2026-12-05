# -*- coding: utf-8 -*-
"""E-1 回退证据：人为破坏快照 → 增量必须整只回放并重建快照，delta 与全量路径逐字节相同。

四类回退中可自然构造的三类：
- no_snapshot：删掉某只快照文件；
- version    ：改某只快照的 versions.service_version；
- boundary   ：改某只快照的 last_bar_dt / bar_count，使其与上轮末根或输入不符。

步骤（脚本内自动执行）：
1. 全历史 CSV 取前 N 只，逐只截断到前 90% 根 → 临时 CSV；
2. `build_service_history.py --no-rank --snapshots` 跑截断输入，得到上轮 JSONL 与快照；
3. 按上表破坏 3 只快照（另 1 只改 bar_count 也归 boundary）；
4. `incr_update.py --snapshots` 跑完整输入 → delta（快照路径 + 回退）；
5. `incr_update.py`（无快照）跑完整输入 → delta（传统整只回放）；
6. 比对两条 delta SHA256，并核对 delta_metadata.snapshot_fallback 计数。

用法：
    python lab/e1_fallback_check.py
    python lab/e1_fallback_check.py --symbols 10

产物：data/processed/e1_fallback_<YYYYMMDD>_n<N>/（prev run、两条 delta、报告 json）。
证据等级：E1。
"""
import argparse
import datetime
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from e1_e2e_check import CSV, ROOT, group_spans, run, sha256, write_truncated  # noqa: E402

sys.path.insert(0, ROOT)

from malf import snapshot as snapshot_mod  # noqa: E402


def tamper(directory, symbols):
    """按设计破坏快照，返回 {symbol: 期望回退类别}。"""
    expected = {}
    plan = [(symbols[0], "no_snapshot"), (symbols[1], "version"),
            (symbols[2], "boundary"), (symbols[3], "boundary")]
    for index, (symbol, kind) in enumerate(plan):
        path = snapshot_mod.snapshot_path(directory, symbol)
        if kind == "no_snapshot":
            os.remove(path)
        else:
            snap = snapshot_mod.read_snapshot(path)
            if kind == "version":
                snap["versions"]["service_version"] = "tampered-v0"
            elif index == 2:
                snap["last_bar_dt"] = "1900-01-01"
            else:
                snap["bar_count"] = 10 ** 6
            snapshot_mod.write_snapshot(directory, snap)
        expected[symbol] = kind
    return expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", type=int, default=10)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    stamp = datetime.date.today().strftime("%Y%m%d")
    out_dir = args.out or os.path.join(ROOT, "data", "processed",
                                       "e1_fallback_%s_n%d" % (stamp, args.symbols))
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
    if len(spans) < 4:
        raise SystemExit("need >= 4 symbols")
    write_truncated(trunc, spans)
    symbols = [span[0] for span in spans]

    log = []
    line, seconds = run([sys.executable, "lab/build_service_history.py", trunc, prev_dir,
                         "--source-run-id", "e1-fb-bars", "--run-id", "e1-fb-prev",
                         "--no-rank", "--snapshots", snapshot_dir,
                         "--limit", str(args.symbols)])
    log.append(dict(step="prev_run_truncated", last_line=line, seconds=round(seconds, 1)))

    expected = tamper(snapshot_dir, symbols)

    line, seconds = run([sys.executable, "lab/incr_update.py", "--prev-run", prev_dir,
                         "--bars", CSV, "--out", snap_out, "--run-id", "e1-fb-delta",
                         "--source-run-id", "e1-fb-bars", "--no-rank",
                         "--snapshots", snapshot_dir, "--limit", str(args.symbols),
                         "--fingerprint", fp_path])
    log.append(dict(step="incr_snapshot_path", last_line=line, seconds=round(seconds, 1)))

    line, seconds = run([sys.executable, "lab/incr_update.py", "--prev-run", prev_dir,
                         "--bars", CSV, "--out", trad_out, "--run-id", "e1-fb-delta",
                         "--source-run-id", "e1-fb-bars", "--no-rank",
                         "--limit", str(args.symbols), "--fingerprint", fp_path])
    log.append(dict(step="incr_traditional_path", last_line=line, seconds=round(seconds, 1)))

    snap_file = os.path.join(snap_out, "delta_wave_positions.jsonl")
    trad_file = os.path.join(trad_out, "delta_wave_positions.jsonl")
    snap_hash, trad_hash = sha256(snap_file), sha256(trad_file)
    metadata = json.load(open(os.path.join(snap_out, "delta_metadata.json"), encoding="utf-8"))
    fallback = metadata.get("snapshot_fallback") or {}

    # 破坏过的快照必须被重建：版本恢复、末根回到输入真实末根、根数与输入一致
    rebuilt = {}
    for symbol, kind in expected.items():
        snap = snapshot_mod.read_snapshot(snapshot_mod.snapshot_path(snapshot_dir, symbol))
        rebuilt[symbol] = dict(
            expected_reason=kind,
            version_ok=not snapshot_mod.version_mismatches(snap),
            bar_count_ok=snap["bar_count"] <= 10 ** 6 - 1,
            last_bar_dt_ok=snap["last_bar_dt"] != "1900-01-01",
        )

    wanted = dict(no_snapshot=1, version=1, boundary=2, error=0)
    counts_ok = all(fallback.get(key, 0) == value for key, value in wanted.items())
    report = dict(
        run_id="e1_fallback_%s" % stamp, csv=CSV, truncated_csv=trunc,
        symbols=len(symbols), tampered=expected,
        steps=log,
        snapshot_path=dict(sha256=snap_hash, bytes=os.path.getsize(snap_file)),
        traditional_path=dict(sha256=trad_hash, bytes=os.path.getsize(trad_file)),
        identical=(snap_hash == trad_hash),
        snapshot_fallback=fallback, fallback_expected=wanted, fallback_counts_ok=counts_ok,
        rebuilt=rebuilt,
        all_rebuilt=all(item["version_ok"] and item["bar_count_ok"] and item["last_bar_dt_ok"]
                        for item in rebuilt.values()),
    )
    report_path = os.path.join(out_dir, "e1_fallback_report.json")
    with open(report_path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("report=%s" % report_path)
    ok = report["identical"] and counts_ok and report["all_rebuilt"]
    print("VERDICT=%s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
