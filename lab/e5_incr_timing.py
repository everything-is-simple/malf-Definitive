# -*- coding: utf-8 -*-
"""E-5 全市场每日增量计时（带分位）：增量建池 vs 全量重建建池，同机同输入前后对照。

口径与偏差（必读）：
- 输入 = 全历史 CSV，**只给仍在交易的标的**（末根 == 2026-11-27）各追加一根合成日线
  （O=H=L=C=该股末根收盘，日期 2026-11-30）。合成根只用于**性能计时**，读数没有市场含义。
  不给已停止交易的标的追加：退市股真实世界里永远不会有新根（详见 add_one_bar_active）。
- 两条路径跑同一输入、同一上轮，只有"快照目录里有没有 dead_pools.json"不同：
    A 增量建池：读旧池，只补本轮新死波段（E-5 之后的每日路径）；
    B 全量重建：删掉池文件，pass1 对 5,913 只各跑一遍 Core（E-5 之前的每日路径）。
- 快照目录与指纹都先复制到本 run 目录再跑：既不污染生产状态，又让 A 走"可信旧池"分支
  （指纹已存在且历史段未变）。上轮末根索引缓存在 data/state/prev_index_cache.json。
  注意（T-103 → T-104）：T-103 时缓存是单条目，计时前跑过 tests 会被测试样本覆盖，先跑的 A 要重扫
  64GB 基线（约 217s）；T-104 改多条目后 A 也直接命中（<1s）。看 delta_metadata.stage_seconds.prev_index 可辨。
- A 先跑、B 后跑：B 更可能吃到操作系统文件缓存，若有偏向也是对 A 不利，速比只会被低估。

用法：
    python lab/e5_incr_timing.py --prev-run data/processed/o7_v13_e1_20261205 \
        --snapshots data/state/snapshots

产物：data/processed/e5_incr_timing_<YYYYMMDD>/{bars_nextday_active.csv, incr_pool/, incr_rebuild/, report.json}
    输出目录已存在时不覆盖、不删除，须用 --out 另指新目录（第一轮报告留在 e5_incr_timing_20261205/）。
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
sys.path.insert(0, os.path.join(ROOT, "lab"))

HEADER = "symbol,date,open,high,low,close"

import dead_pool  # noqa: E402
import input_fingerprint  # noqa: E402


def run_delta(name, nextday, prev_run, out_dir, snapshots, fingerprint, stamp):
    command = [sys.executable, "lab/incr_update.py", "--prev-run", prev_run,
               "--bars", nextday, "--out", out_dir, "--run-id",
               "e5-incr-timing-%s" % stamp, "--source-run-id", "e5-incr-timing",
               "--snapshots", snapshots, "--fingerprint", fingerprint]
    started = time.time()
    process = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    wall = time.time() - started
    if process.returncode != 0:
        raise SystemExit("%s failed:\n%s\n%s" % (name, process.stdout[-3000:], process.stderr[-3000:]))
    with open(os.path.join(out_dir, "delta_metadata.json"), encoding="utf-8") as stream:
        metadata = json.load(stream)
    return dict(wall_seconds=round(wall, 1),
                engine_seconds=metadata.get("engine_seconds"),
                rank_pool_source=metadata.get("rank_pool_source"),
                record_count=metadata.get("record_count"),
                snapshot_fallback=metadata.get("snapshot_fallback"),
                reproduce=" ".join(command))


def add_one_bar_active(source, target, extra_date, active_date):
    """流式复制 CSV，只给"末根 == active_date（仍在交易）"的标的追加一根合成日线。

    与 lab/e1_incr_timing.py 的 add_one_bar 的区别：那里给每一只都追加，早已停止交易的标的
    （退市 / 长期停牌）会被凭空续上一根、中间隔数年。带分位时这不是无所谓的事：
    分位池前缀要为这类标的先退回几年前再跳回来（T-102 实测每只约 0.5 秒、全市场约 350 秒），
    而真实日更里退市股永远不会有新根。故计时用"只追加给在交易标的"的输入。
    """
    started = time.time()
    appended = 0
    with open(source, "rb") as reader, open(target, "w", encoding="utf-8",
                                            newline="\n") as writer:
        writer.write(HEADER + "\n")
        reader.readline()
        previous = None
        last = None
        last_date = None

        def flush(symbol):
            nonlocal appended
            if symbol is not None and last_date == active_date:
                writer.write("%s,%s,%s,%s,%s,%s\n" % (
                    symbol, extra_date, last[0], last[1], last[2], last[3]))
                appended += 1

        for raw in reader:
            line = raw.decode("utf-8").rstrip("\r\n")
            fields = line.split(",")
            symbol = fields[0]
            if symbol != previous:
                flush(previous)
                previous = symbol
            last = fields[2:6]
            last_date = fields[1]
            writer.write(line + "\n")
        flush(previous)
    return time.time() - started, appended


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--prev-run", required=True)
    parser.add_argument("--snapshots", required=True)
    parser.add_argument("--bars", default=os.path.join(ROOT, "data", "raw", "history",
                                                       "bars_all_history.csv"))
    parser.add_argument("--bars-nextday", default=None,
                        help="已有的“次日一根”CSV；缺省则按“只追加给在交易标的”现生成")
    parser.add_argument("--fingerprint", default=None,
                        help="生产指纹路径（复制一份供计时用）；缺省 data/state/input_fingerprint.json")
    parser.add_argument("--extra-date", default="2026-11-30")
    parser.add_argument("--active-date", default="2026-11-27",
                        help="仍视为在交易的标的的末根日期")
    parser.add_argument("--out", default=None,
                        help="输出目录（已存在则拒绝覆盖；同日第二轮须另指）")
    args = parser.parse_args()

    stamp = datetime.date.today().strftime("%Y%m%d")
    out_dir = args.out or os.path.join(ROOT, "data", "processed", "e5_incr_timing_" + stamp)
    for name in ("incr_pool", "incr_rebuild"):
        if os.path.exists(os.path.join(out_dir, "snapshots_" + name)):
            raise SystemExit("输出目录已有快照副本：%s；请用 --out 另指新目录" % out_dir)
    os.makedirs(out_dir, exist_ok=True)
    if not dead_pool.load(args.snapshots):
        raise SystemExit("快照目录里没有可用的 dead_pools.json，先跑 lab/dead_pool.py 建池")

    production_fp = args.fingerprint or input_fingerprint.default_path(ROOT)
    if not os.path.exists(production_fp):
        raise SystemExit("没有生产指纹 %s；计时需要它来走“可信旧池”分支" % production_fp)

    copy_seconds = 0.0
    appended = None
    if args.bars_nextday:
        nextday = args.bars_nextday
    else:
        nextday = os.path.join(out_dir, "bars_nextday_active.csv")
        copy_seconds, appended = add_one_bar_active(args.bars, nextday, args.extra_date,
                                                     args.active_date)

    results = {}
    for name in ("incr_pool", "incr_rebuild"):
        snapshots = os.path.join(out_dir, "snapshots_" + name)
        if os.path.isdir(snapshots):
            # 不删旧目录（生产快照的副本也按只增不删处理）：要重跑就换一个 --out
            raise SystemExit("已存在 %s；请用 --out 指定一个新目录" % snapshots)
        shutil.copytree(args.snapshots, snapshots)
        if name == "incr_rebuild":
            os.remove(dead_pool.pool_path(snapshots))
        fingerprint = os.path.join(out_dir, "input_fingerprint_%s.json" % name)
        shutil.copyfile(production_fp, fingerprint)
        print("running %s ..." % name, flush=True)
        results[name] = run_delta(name, nextday, args.prev_run,
                                  os.path.join(out_dir, name), snapshots, fingerprint, stamp)
        print("  wall=%.1fs pool=%s engine=%.1fs" % (
            results[name]["wall_seconds"],
            results[name]["rank_pool_source"]["source"],
            results[name]["engine_seconds"] or 0), flush=True)

    a, b = results["incr_pool"], results["incr_rebuild"]
    pool_a = a["rank_pool_source"]["seconds"]
    pool_b = b["rank_pool_source"]["seconds"]
    report = dict(
        run_id="e5_incr_timing_%s" % stamp,
        extra_bar_date=args.extra_date, bars_nextday=nextday,
        prev_run=args.prev_run, snapshots=args.snapshots,
        pool_build_seconds=dict(incremental=pool_a, rebuild=pool_b,
                                speedup=round(pool_b / pool_a, 2) if pool_a else None),
        wall_seconds=dict(incremental=a["wall_seconds"], rebuild=b["wall_seconds"],
                          speedup=round(b["wall_seconds"] / a["wall_seconds"], 2)),
        results=results, copy_seconds=round(copy_seconds, 1),
        appended_symbols=appended, active_date=args.active_date,
    )
    path = os.path.join(out_dir, "report.json")
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps(dict(pool_build_seconds=report["pool_build_seconds"],
                          wall_seconds=report["wall_seconds"]), ensure_ascii=False, indent=2))
    print("report=%s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
