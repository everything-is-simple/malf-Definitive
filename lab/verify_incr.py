# -*- coding: utf-8 -*-
"""增量后校验：60 键 + 自然键唯一 + 覆盖对账 + 条数对账 + 大层枢轴核对。

关联：TODO §三·补-2 IN-5；TASK-LOG T-88。
用法：
    python lab/verify_incr.py --prev-run data/processed/incr_base_trunc_20261214 \
        --incr-run data/processed/incr_delta_20261214 --bars data/raw/bars.csv
    退出码 0 = 全部通过；非 0 = 有违例，明细写 <incr-run>/verification_incr.{json,md}

依赖：Python 3.13 标准库，无第三方；复用 malf/service.py 校验器与 lab/check_big_guard_pivot.py。

判定口径：
- 校验：每条增量记录过 validate_wave_position（v1.2 为 60 键），违例计 0。
- 唯一：自然键 (symbol, timeframe, bar_dt, layer) 不得重复。
- 有序：(symbol, timeframe, bar_dt, layer_order, service_version) 严格递增。
- 覆盖：每个"有新增根"的标的，增量里不同 bar_dt 数 == 清单里的新增根数；
        且全部 bar_dt 严格大于该标的上轮末根。
- 条数：增量记录数 == 新增根数 × 2（每根 small + big 各一条）；
        first/last bar_dt 与清单、delta_metadata 三方一致。
- 枢轴（给了 --bars 才做）：调用 check_big_guard_pivot.py，位置错计 0。
"""
import argparse
import json
import math
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lab"))

from malf.service import SERVICE_VERSION, WAVE_POSITION_KEYS, validate_wave_position
from build_service_history import group_spans
from incr_update import _parse_line_symbol_date


def _read_json(path):
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)


def scan_delta(jsonl_path):
    """逐行读增量：60 键校验、自然键唯一、严格有序、按标的聚合。"""
    violations = []
    duplicates = 0
    order_breaks = 0
    symbols = {}
    previous = None
    total = 0
    first = last = None
    with open(jsonl_path, encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            total = number
            record = json.loads(line)
            try:
                validate_wave_position(record)
            except ValueError as exc:
                if len(violations) < 5:
                    violations.append("line %d: %s" % (number, exc))
            key = (record["symbol"], record["timeframe"], record["bar_dt"], record["layer"])
            order_key = (record["symbol"], record["timeframe"], record["bar_dt"],
                         0 if record["layer"] == "small" else 1, record["service_version"])
            if previous is not None and order_key <= previous:
                if order_key == previous:
                    duplicates += 1
                else:
                    order_breaks += 1
            previous = order_key
            entry = symbols.setdefault(record["symbol"], dict(dates=set(), records=0))
            entry["dates"].add(record["bar_dt"])
            entry["records"] += 1
            date = record["bar_dt"]
            first = date if first is None else min(first, date)
            last = date if last is None else max(last, date)
    return dict(total=total, violations=violations, duplicates=duplicates,
                order_breaks=order_breaks, symbols=symbols, first_bar_dt=first,
                last_bar_dt=last)


def count_input_rows(bars_path, wanted):
    """只统计 wanted 里的标的行数（新股对账用），按 span 定位，不全表重读。"""
    counts = {}
    for symbol, start, end in group_spans(bars_path):
        if symbol not in wanted:
            continue
        count = 0
        with open(bars_path, "rb") as stream:
            stream.seek(start)
            while stream.tell() < end:
                if not stream.readline():
                    break
                count += 1
        counts[symbol] = count
    return counts


def audit_pivot(bars_path, jsonl_path):
    script = os.path.join(ROOT, "lab", "check_big_guard_pivot.py")
    result = subprocess.run([sys.executable, script, bars_path, jsonl_path],
                            capture_output=True, text=True)
    if result.returncode != 0:
        return dict(error=result.stderr.strip()[-400:])
    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prev-run", required=True)
    parser.add_argument("--incr-run", required=True)
    parser.add_argument("--bars", default=None, help="给定时额外做大层守护枢轴核对")
    args = parser.parse_args()

    manifest = _read_json(os.path.join(args.incr_run, "incr_manifest.json"))
    delta_meta = _read_json(os.path.join(args.incr_run, "delta_metadata.json"))
    delta_path = os.path.join(args.incr_run, "delta_wave_positions.jsonl")
    scan = scan_delta(delta_path)
    delta = manifest["delta"]

    checks = []

    def check(name, ok, detail):
        checks.append(dict(check=name, passed=bool(ok), detail=detail))

    check("60 键校验", not scan["violations"],
          "违例 %d 例%s" % (len(scan["violations"]),
                        "" if not scan["violations"] else "：" + scan["violations"][0]))
    check("自然键唯一", scan["duplicates"] == 0, "重复 %d 条" % scan["duplicates"])
    check("严格有序", scan["order_breaks"] == 0, "乱序 %d 处" % scan["order_breaks"])
    check("版本一致", delta_meta.get("service_version") == SERVICE_VERSION,
          "delta=%s，当前=%s" % (delta_meta.get("service_version"), SERVICE_VERSION))

    expected_records = delta["new_rows"] * 2
    check("条数对账", scan["total"] == expected_records == delta_meta["record_count"],
          "增量 %d 条；新增根 %d × 2 = %d；metadata %d" % (
              scan["total"], delta["new_rows"], expected_records, delta_meta["record_count"]))

    prev_last = {row["symbol"]: row["prev_last_bar_dt"] for row in delta["extended"]}
    stale_dates = [s for s, entry in scan["symbols"].items()
                   if s in prev_last and min(entry["dates"]) <= prev_last[s]]
    check("无重叠（修订数 0）", not stale_dates,
          "出现 ≤ 上轮末根的标的 %d 个" % len(stale_dates))

    mismatched = [(row["symbol"], row["new_rows"], len(scan["symbols"].get(row["symbol"], {}).get("dates", ())))
                  for row in delta["extended"]
                  if len(scan["symbols"].get(row["symbol"], {}).get("dates", ())) != row["new_rows"]]
    check("有新增标的覆盖", not mismatched,
          "不符 %d 个%s" % (len(mismatched), "" if not mismatched else "：" + str(mismatched[:3])))

    fresh = delta["new_symbols"]
    if fresh:
        counts = count_input_rows(args.bars, set(fresh)) if args.bars else {}
        fresh_mismatch = [(s, counts.get(s), len(scan["symbols"].get(s, {}).get("dates", ())))
                          for s in fresh
                          if args.bars and len(scan["symbols"].get(s, {}).get("dates", ())) != counts.get(s)]
        check("新股覆盖（全历史建）", not fresh_mismatch,
              "新股 %d 只；不符 %d 只%s" % (len(fresh), len(fresh_mismatch),
                                        "" if not fresh_mismatch else "：" + str(fresh_mismatch[:3])))
    else:
        check("新股覆盖（全历史建）", True, "本轮无新股")

    check("日期区间三方一致",
          scan["first_bar_dt"] == delta["delta_first_bar_dt"] == delta_meta["first_bar_dt"]
          and scan["last_bar_dt"] == delta["delta_last_bar_dt"] == delta_meta["last_bar_dt"],
          "增量 %s..%s / 清单 %s..%s / metadata %s..%s" % (
              scan["first_bar_dt"], scan["last_bar_dt"],
              delta["delta_first_bar_dt"], delta["delta_last_bar_dt"],
              delta_meta["first_bar_dt"], delta_meta["last_bar_dt"]))

    symbol_count_ok = len(scan["symbols"]) == delta_meta["symbol_count"] == (
        len(delta["extended"]) + len(delta["new_symbols"]))
    check("标的数对账", symbol_count_ok,
          "增量 %d / metadata %d / 清单 %d" % (
              len(scan["symbols"]), delta_meta["symbol_count"],
              len(delta["extended"]) + len(delta["new_symbols"])))

    pivot = None
    if args.bars:
        pivot = audit_pivot(args.bars, delta_path)
        if "error" in pivot:
            check("大层守护枢轴", False, "核对脚本失败：%s" % pivot["error"])
        else:
            wrong = sum(pivot["counts"].get(k, 0) for k in
                        ("active_guard_wrong", "broken_guard_wrong"))
            check("大层守护枢轴", wrong == 0,
                  "检查点 %d 个，位置错 %d 个" % (
                      sum(pivot["counts"].get(k, 0) for k in
                          ("active_guard_total", "broken_guard_total")), wrong))

    failed = [row for row in checks if not row["passed"]]
    report = dict(run_id=manifest["run_id"], prev_run=manifest["prev_run"],
                  delta_records=scan["total"], checks=checks,
                  failed=[row["check"] for row in failed],
                  passed=not failed, pivot_audit=pivot)
    with open(os.path.join(args.incr_run, "verification_incr.json"), "w",
              encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    lines = ["# 增量后校验 %s" % report["run_id"], "", "| 检查 | 结果 | 明细 |", "|---|---|---|"]
    for row in checks:
        lines.append("| %s | %s | %s |" % (row["check"], "✅" if row["passed"] else "❌", row["detail"]))
    lines += ["", "结论：**%s**" % ("全部通过" if report["passed"] else
                                 "未通过 —— " + "、".join(report["failed"])), ""]
    with open(os.path.join(args.incr_run, "verification_incr.md"), "w",
              encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines))
    for row in checks:
        print("%s %s：%s" % ("PASS" if row["passed"] else "FAIL", row["check"], row["detail"]))
    sys.exit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
