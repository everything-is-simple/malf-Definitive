# -*- coding: utf-8 -*-
"""IN-4 每日更新边界证据：四类破坏 → 三道闸逐类命中；且边界校验不改变任何读数。

步骤（脚本内自动执行）：
1. 取全历史 CSV 前 N 只（默认 20），按 symbol 连续复制成 bars_full.csv；
2. 每只截断到前 90% 根 → bars_base.csv，跑 `build_service_history.py --no-rank --limit N`
   得到上轮 run；再跑一次 `incr_update --manifest-only` 生成指纹基线；
3. 六个场景，各用指纹副本（manifest-only 也会落指纹，副本避免场景间污染）：
   S0 正常完整输入           → 期望通过
   S1 改写某只历史中段一行价格 → 期望 blocked_by 含「历史段被改」（复权口径变更的等价形态）
   S2 删掉某只整段            → 期望 blocked_by 含「整只消失」
   S3 某只尾部截掉 5 根        → 期望 blocked_by 含「数据倒退」
   S4 追加一根 2099-12-31     → 期望 blocked_by 含「未来日期」
   S5 追加一根正常次日根       → 期望通过（证明闸门不误伤正常增量）
4. S0 另跑一遍 `--no-boundary`，两条 delta 逐字节（SHA256）比对 ——
   证明 IN-4 只做判定，不改任何读数。

用法：
    python lab/e_incr_boundary_check.py
    python lab/e_incr_boundary_check.py --symbols 10

产物：data/processed/incr_boundary_<YYYYMMDD>_n<N>/（变体 CSV、各场景 manifest、报告 json）。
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV = os.path.join(ROOT, "data", "raw", "history", "bars_all_history.csv")
HEADER = "symbol,date,open,high,low,close"
FUTURE_DATE = "2099-12-31"


def group_spans(path, limit=None):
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
    spans = sorted(spans)
    return spans[:limit] if limit else spans


def read_blocks(spans):
    """{symbol: [line, ...]}，保留原始行文本。"""
    blocks = {}
    with open(CSV, "rb") as source:
        source.readline()
        for symbol, start, end in spans:
            source.seek(start)
            text = source.read(end - start).decode("utf-8")
            blocks[symbol] = [line for line in text.splitlines() if line.strip()]
    return blocks


def write_blocks(path, order, blocks):
    with open(path, "w", encoding="utf-8", newline="\n") as target:
        target.write(HEADER + "\n")
        for symbol in order:
            rows = blocks.get(symbol)
            if rows:
                target.write("\n".join(rows) + "\n")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(command, expect_ok=True):
    process = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if expect_ok and process.returncode != 0:
        raise RuntimeError("command failed: %s\n%s\n%s" % (
            " ".join(command), process.stdout[-2000:], process.stderr[-4000:]))
    return process


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", type=int, default=20)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    stamp = datetime.date.today().strftime("%Y%m%d")
    out_dir = args.out or os.path.join(
        ROOT, "data", "processed", "incr_boundary_%s_n%d" % (stamp, args.symbols))
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir)

    spans = group_spans(CSV, args.symbols)
    order = [span[0] for span in spans]
    blocks = read_blocks(spans)
    full_csv = os.path.join(out_dir, "bars_full.csv")
    write_blocks(full_csv, order, blocks)
    base_csv = os.path.join(out_dir, "bars_base.csv")
    write_blocks(base_csv, order, {s: blocks[s][:max(2, int(len(blocks[s]) * 0.9))]
                                   for s in order})

    prev_dir = os.path.join(out_dir, "prev_run")
    fp_base = os.path.join(out_dir, "fp_base.json")
    # 不用 --limit：变体 CSV 本身只含前 N 只，spans 自然收窄，
    # 这样 args.limit 为 None，指纹才会落盘（--limit 时有意不落盘，避免局部覆盖全量基线）。
    common = ["--source-run-id", "incr-boundary-bars"]
    log = []

    run([sys.executable, "lab/build_service_history.py", base_csv, prev_dir,
         "--source-run-id", "incr-boundary-bars", "--run-id", "incr-boundary-prev",
         "--no-rank"])
    # 首跑：生成指纹基线（无旧指纹 → 不校验，只落盘）
    run([sys.executable, "lab/incr_update.py", "--prev-run", prev_dir, "--bars", base_csv,
         "--out", os.path.join(out_dir, "bootstrap"), "--run-id", "incr-boundary-bootstrap",
         "--source-run-id", "incr-boundary-bars", "--no-rank", "--manifest-only",
         "--fingerprint", fp_base] + common)
    log.append(dict(step="fingerprint_baseline",
                    symbols=len(json.load(open(fp_base, encoding="utf-8"))["symbols"])))

    # ---- 变体 CSV ----
    probe = order[0]
    probe_rows = blocks[probe]
    mid = len(probe_rows) // 2

    def field(line, index):
        return line.split(",")[index]

    def rebuild(line, index, value):
        parts = line.split(",")
        parts[index] = value
        return ",".join(parts)

    variants = {}

    # S1：改写中段那根的开盘价（末根 OHLC 不动，只看末根会漏）
    s1 = dict(blocks)
    s1[probe] = list(probe_rows)
    old_open = field(probe_rows[mid], 2)
    s1[probe][mid] = rebuild(probe_rows[mid], 2, "%.6f" % (float(old_open) * 1.1))
    variants["S1_history_rewrite"] = s1

    # S2：删掉一只整段
    s2 = dict(blocks)
    s2[order[-1]] = []
    variants["S2_symbol_vanished"] = s2

    # S3：某只截到基线的 85%（必须比 base 的 90% 更短，否则不构成倒退）
    s3 = dict(blocks)
    s3[probe] = probe_rows[:int(len(probe_rows) * 0.85)]
    variants["S3_regression"] = s3

    # S4：追加未来日期
    s4 = dict(blocks)
    s4[probe] = list(probe_rows) + ["%s,%s,1.0,1.0,1.0,1.0" % (probe, FUTURE_DATE)]
    variants["S4_future_date"] = s4

    # S5：追加一根正常次日根（真实末根 + 1 天，取末根收盘价）
    last_row = probe_rows[-1].split(",")
    next_day = _next_business_day(last_row[1])
    s5 = dict(blocks)
    close = last_row[5]
    s5[probe] = list(probe_rows) + ["%s,%s,%s,%s,%s,%s" % (
        probe, next_day, close, close, close, close)]
    variants["S5_normal_append"] = s5

    scenarios = {}
    for name, mutated in variants.items():
        path = os.path.join(out_dir, "%s.csv" % name)
        write_blocks(path, order, mutated)
        fp = os.path.join(out_dir, "%s.fp.json" % name)
        shutil.copyfile(fp_base, fp)
        out = os.path.join(out_dir, "incr_%s" % name)
        process = run([sys.executable, "lab/incr_update.py", "--prev-run", prev_dir,
                       "--bars", path, "--out", out, "--run-id", "incr-boundary-%s" % name,
                       "--source-run-id", "incr-boundary-bars", "--no-rank",
                       "--manifest-only", "--fingerprint", fp] + common, expect_ok=False)
        manifest_path = os.path.join(out, "incr_manifest.json")
        blocked_path = os.path.join(out, "boundary_blocked.json")
        boundary = {}
        if os.path.exists(blocked_path):
            with open(blocked_path, encoding="utf-8") as stream:
                boundary = json.load(stream)
        elif os.path.exists(manifest_path):
            with open(manifest_path, encoding="utf-8") as stream:
                boundary = json.load(stream).get("boundary") or {}
        scenarios[name] = dict(returncode=process.returncode,
                               blocked_by=boundary.get("blocked_by") or [],
                               changed=boundary.get("changed") or [],
                               vanished=boundary.get("vanished") or [],
                               regressed=boundary.get("regressed") or [],
                               future=boundary.get("future") or [],
                               stderr_tail=process.stderr.strip().splitlines()[-1:] or [])

    # ---- 读数不变：S0 带闸 vs --no-boundary 的 delta 逐字节 ----
    fp_s0 = os.path.join(out_dir, "S0.fp.json")
    shutil.copyfile(fp_base, fp_s0)
    guard_out = os.path.join(out_dir, "incr_S0_guard")
    plain_out = os.path.join(out_dir, "incr_S0_plain")
    run([sys.executable, "lab/incr_update.py", "--prev-run", prev_dir, "--bars", full_csv,
         "--out", guard_out, "--run-id", "incr-boundary-S0", "--source-run-id",
         "incr-boundary-bars", "--no-rank", "--fingerprint", fp_s0] + common)
    run([sys.executable, "lab/incr_update.py", "--prev-run", prev_dir, "--bars", full_csv,
         "--out", plain_out, "--run-id", "incr-boundary-S0", "--source-run-id",
         "incr-boundary-bars", "--no-rank", "--no-boundary"] + common)
    guard_file = os.path.join(guard_out, "delta_wave_positions.jsonl")
    plain_file = os.path.join(plain_out, "delta_wave_positions.jsonl")
    guard_hash, plain_hash = sha256(guard_file), sha256(plain_file)

    expectations = {
        "S1_history_rewrite": "历史段被改",
        "S2_symbol_vanished": "整只消失",
        "S3_regression": "数据倒退",
        "S4_future_date": "未来日期",
        "S5_normal_append": None,
    }
    verdicts = {}
    for name, want in expectations.items():
        item = scenarios[name]
        if want is None:
            ok = item["returncode"] == 0 and not item["blocked_by"]
        else:
            ok = item["returncode"] == 2 and any(want in b for b in item["blocked_by"])
        verdicts[name] = ok

    verdicts["S0_readings_unchanged"] = (guard_hash == plain_hash
                                         and os.path.getsize(guard_file) == os.path.getsize(plain_file))
    report = dict(
        run_id="incr_boundary_%s_n%d" % (stamp, args.symbols),
        symbols=args.symbols,
        probe=probe,
        fingerprint_symbols=log[0]["symbols"],
        scenarios=scenarios,
        verdicts=verdicts,
        s0=dict(guard_sha256=guard_hash, plain_sha256=plain_hash,
                guard_bytes=os.path.getsize(guard_file),
                plain_bytes=os.path.getsize(plain_file)),
        verdict="PASS" if all(verdicts.values()) else "FAIL",
    )
    report_path = os.path.join(out_dir, "incr_boundary_report.json")
    with open(report_path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))


def _next_business_day(date_text):
    day = datetime.date.fromisoformat(date_text) + datetime.timedelta(days=1)
    while day.weekday() >= 5:
        day += datetime.timedelta(days=1)
    return day.isoformat()


if __name__ == "__main__":
    main()
