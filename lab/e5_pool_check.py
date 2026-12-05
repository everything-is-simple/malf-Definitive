# -*- coding: utf-8 -*-
"""E-5 分位池增量证据：真实标的截断 → 建池 → 连续两天增量（增量建池 vs 全量重建）。

步骤（脚本内自动执行，全部用真实日线）：
1. 取全历史 CSV 按 symbol 排序的前 N 只，各截断到 90% / 95% / 100%，写三份临时 CSV
   （记作 D0 / D1 / D2，相当于连续三天）；
2. D0 全量建基线（带分位、带快照）→ `dead_pool.py` 建池 → `--manifest-only` 落指纹
   （等价于生产现状：快照与指纹已在、池待建）；
3. 第 1 天：D1 走增量（读旧池，只补新死波段）；
4. 用 D1 重建一份基线（快照、池都停在 D1 末根）→ 第 2 天：D2 走增量
   ——这一步同时验 IN-4 两把哈希（T-101 只存 hist 时第 2 天必被误拦）；
5. 对照甲：第 2 天同一输入、删掉池文件 → 全量重建建池；
6. 对照乙：D2 全量重跑里 bar_dt > 该标的 D1 末根 的部分（逐标的切，不用全局日期）；
7. 增量后的池 == 对 D2 全量重建的池（逐条）。

用法：
    python lab/e5_pool_check.py --symbols 314
产物：data/processed/e5_pool_<YYYYMMDD>_n<N>/（三份 CSV、各 run 目录、报告 json）。
证据等级：E1。
"""
import argparse
import datetime
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lab"))

from e1_e2e_check import CSV, group_spans, run, sha256  # noqa: E402
import dead_pool  # noqa: E402

HEADER = "symbol,date,open,high,low,close\n"
RUN_ID = "e5-pool-delta"


def write_cuts(path, spans, ratio):
    with open(CSV, "rb") as source, open(path, "w", encoding="utf-8", newline="\n") as target:
        target.write(HEADER)
        source.readline()
        for _, start, end in spans:
            source.seek(start)
            block = source.read(end - start).decode("utf-8").splitlines()
            target.write("\n".join(block[:max(2, int(len(block) * ratio))]) + "\n")


def delta_metadata(out):
    with open(os.path.join(out, "delta_metadata.json"), encoding="utf-8") as stream:
        return json.load(stream)


def last_bar_by_symbol(path):
    """逐标的末根日期。真实标的末根不全相同（停牌 / 截断位置不同），
    切全量重跑的尾部必须按标的切，用全局最大日期会漏掉末根较早的标的。"""
    last = {}
    with open(path, encoding="utf-8") as stream:
        next(stream)
        for line in stream:
            fields = line.split(",", 2)
            last[fields[0]] = fields[1]
    return last


def full_run_tail(full_run, last_by_symbol):
    """全量 run 里 bar_dt > 该标的上轮末根 的记录，按文件原样返回文本。"""
    with open(os.path.join(full_run, "wave_positions.jsonl"), encoding="utf-8") as stream:
        return "".join(line for line in stream
                       if json.loads(line)["bar_dt"] > last_by_symbol[json.loads(line)["symbol"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--symbols", type=int, default=314)
    parser.add_argument("--offset", type=int, default=0,
                        help="从按 symbol 排序的第几只开始取（取样段；默认从头取）")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    stamp = datetime.date.today().strftime("%Y%m%d")
    out_dir = args.out or os.path.join(
        ROOT, "data", "processed", "e5_pool_%s_n%d%s" % (
            stamp, args.symbols, "" if not args.offset else "_o%d" % args.offset))
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir)
    t_start = time.time()
    spans = sorted(group_spans(CSV))[args.offset:args.offset + args.symbols]
    csv = {}
    for name, ratio in (("d0", 0.90), ("d1", 0.95), ("d2", 1.0)):
        csv[name] = os.path.join(out_dir, "bars_%s.csv" % name)
        write_cuts(csv[name], spans, ratio)

    snaps = os.path.join(out_dir, "snapshots")
    fp = os.path.join(out_dir, "input_fingerprint.json")
    base0 = os.path.join(out_dir, "prev_d0")
    base1 = os.path.join(out_dir, "prev_d1")
    snaps_bare = os.path.join(out_dir, "snapshots_bare")
    base1_bare = os.path.join(out_dir, "prev_d1_bare")
    day1 = os.path.join(out_dir, "incr_day1")
    day2 = os.path.join(out_dir, "incr_day2")
    day2_rebuild = os.path.join(out_dir, "incr_day2_rebuild")
    full2 = os.path.join(out_dir, "full_d2")
    log = []

    def step(name, command):
        line, seconds = run(command)
        log.append(dict(step=name, seconds=round(seconds, 1), last_line=line))
        print("%-28s %7.1fs  %s" % (name, seconds, line), flush=True)
        return line

    py = sys.executable
    # 1. D0 基线 + 建池 + 指纹（生产现状的等价物）
    step("build_d0", [py, "lab/build_service_history.py", csv["d0"], base0,
                      "--source-run-id", "e5-pool-bars", "--run-id", "e5-pool-prev",
                      "--snapshots", snaps])
    step("pool_bootstrap", [py, "lab/dead_pool.py", csv["d0"], "--snapshots", snaps,
                            "--source-run-id", "e5-pool-bars", "--run-id", "e5-pool-bootstrap"])
    step("fingerprint_bootstrap", [py, "lab/incr_update.py", "--prev-run", base0,
                                   "--bars", csv["d0"], "--out", os.path.join(out_dir, "manifest_d0"),
                                   "--run-id", "e5-pool-manifest", "--source-run-id", "e5-pool-bars",
                                   "--snapshots", snaps, "--fingerprint", fp, "--manifest-only"])

    def incr(name, bars, prev, out, snapshots):
        return step(name, [py, "lab/incr_update.py", "--prev-run", prev, "--bars", bars,
                           "--out", out, "--run-id", RUN_ID, "--source-run-id", "e5-pool-bars",
                           "--snapshots", snapshots, "--fingerprint", fp])

    # 2. 第 1 天：读旧池
    incr("incr_day1", csv["d1"], base0, day1, snaps)
    # 3. 第 2 天：先重建 D1 基线（快照与池同停在 D1 末根），再增量
    step("build_d1", [py, "lab/build_service_history.py", csv["d1"], base1,
                      "--source-run-id", "e5-pool-bars", "--run-id", "e5-pool-prev",
                      "--snapshots", snaps])
    incr("incr_day2", csv["d2"], base1, day2, snaps)
    # 4. 对照甲：无池 → 全量重建
    step("build_d1_bare", [py, "lab/build_service_history.py", csv["d1"], base1_bare,
                           "--source-run-id", "e5-pool-bars", "--run-id", "e5-pool-prev",
                           "--snapshots", snaps_bare])
    incr("incr_day2_rebuild", csv["d2"], base1_bare, day2_rebuild, snaps_bare)
    # 5. 对照乙：D2 全量重跑
    step("build_d2_full", [py, "lab/build_service_history.py", csv["d2"], full2,
                           "--source-run-id", "e5-pool-bars", "--run-id", RUN_ID])

    meta1 = delta_metadata(day1)
    meta2 = delta_metadata(day2)
    meta2r = delta_metadata(day2_rebuild)
    path2 = os.path.join(day2, "delta_wave_positions.jsonl")
    path2r = os.path.join(day2_rebuild, "delta_wave_positions.jsonl")
    sha2, sha2r = sha256(path2), sha256(path2r)
    with open(path2, encoding="utf-8") as stream:
        text2 = stream.read()
    tail_full = full_run_tail(full2, last_bar_by_symbol(csv["d1"]))
    ranks = [json.loads(line) for line in text2.splitlines()]
    small_rank = [r["update_rank"] for r in ranks if r["layer"] == "small"]
    big_rank = [r["update_rank"] for r in ranks if r["layer"] == "big"]

    # 6. 池逐条对照
    store = dead_pool.load(snaps)
    fresh = dead_pool.rebuild(csv["d2"], sorted(group_spans(csv["d2"])), progress=False)
    pool_equal = store["symbols"] == fresh["symbols"]
    pool_diff = [s for s in fresh["symbols"] if store["symbols"].get(s) != fresh["symbols"][s]]

    checks = [
        ("day1 池来源 = incremental", meta1["rank_pool_source"]["source"] == "incremental"),
        ("day1 全部续算（recomputed=0）", meta1["rank_pool_source"]["recomputed"] == 0),
        ("day2 池来源 = incremental", meta2["rank_pool_source"]["source"] == "incremental"),
        ("day2 全部续算（recomputed=0）", meta2["rank_pool_source"]["recomputed"] == 0),
        ("对照甲 池来源 = rebuild", meta2r["rank_pool_source"]["source"] == "rebuild"),
        ("day2 delta：增量建池 == 重建建池（SHA256）", sha2 == sha2r),
        ("day2 delta == D2 全量重跑的尾部（逐字节）", text2 == tail_full),
        ("小层分位非空条数 > 0", any(v is not None for v in small_rank)),
        ("大层分位非空条数 > 0", any(v is not None for v in big_rank)),
        ("增量后的池 == 全量重建的池（逐条）", pool_equal),
        ("快照回退 = 0（day1 / day2）",
         not any(meta1.get("snapshot_fallback", {}).values())
         and not any(meta2.get("snapshot_fallback", {}).values())),
    ]
    report = dict(
        run_id="e5_pool_%s" % stamp, symbols=args.symbols, offset=args.offset,
        first_symbol=spans[0][0] if spans else None,
        last_symbol=spans[-1][0] if spans else None,
        csv=CSV, out_dir=out_dir, total_seconds=round(time.time() - t_start, 1),
        steps=log,
        day1=dict(records=meta1["record_count"], engine_seconds=meta1["engine_seconds"],
                  rank_pool_source=meta1["rank_pool_source"],
                  fallback=meta1.get("snapshot_fallback")),
        day2=dict(records=meta2["record_count"], engine_seconds=meta2["engine_seconds"],
                  rank_pool_source=meta2["rank_pool_source"],
                  fallback=meta2.get("snapshot_fallback"),
                  rank_nonnull=dict(small=sum(v is not None for v in small_rank),
                                    big=sum(v is not None for v in big_rank))),
        day2_rebuild=dict(engine_seconds=meta2r["engine_seconds"],
                          rank_pool_source=meta2r["rank_pool_source"]),
        delta_sha256=dict(incremental=sha2, rebuild=sha2r, bytes=len(text2.encode("utf-8"))),
        pool=dict(symbols=len(fresh["symbols"]), equal=pool_equal, differ=pool_diff[:20],
                  dead={layer: sum(len(e[layer]) for e in fresh["symbols"].values())
                        for layer in dead_pool.LAYERS}),
        checks=[dict(name=n, ok=bool(ok)) for n, ok in checks],
    )
    report["verdict"] = "PASS" if all(c["ok"] for c in report["checks"]) else "FAIL"
    with open(os.path.join(out_dir, "e5_pool_report.json"), "w", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    print("")
    for check in report["checks"]:
        print("[%s] %s" % ("OK" if check["ok"] else "FAIL", check["name"]))
    print("VERDICT=%s  total=%.0fs" % (report["verdict"], report["total_seconds"]))
    print("report: %s" % os.path.join(out_dir, "e5_pool_report.json"))


if __name__ == "__main__":
    main()
