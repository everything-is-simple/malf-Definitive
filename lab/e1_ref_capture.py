# -*- coding: utf-8 -*-
"""E-1 引擎状态快照：改动前/后基线参考输出抓取。

对固定 10 只标的，从 data/raw/history/bars_all_history.csv 读全部 bars，
build_wave_positions 全量跑，records 逐行 json.dumps(sort_keys=True) 落盘。
改动前后各跑一次（同一命令），SHA256 逐文件比对必须相同。

用法：
    python lab/e1_ref_capture.py
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf.service import build_wave_positions

SYMBOLS = ["920000.BJ", "600268.SH", "600933.SH", "603381.SH", "688188.SH",
            "000529", "002101", "002694", "300269", "300873"]
CSV = os.path.join(ROOT, "data", "raw", "history", "bars_all_history.csv")
OUT_DIR = os.path.join(ROOT, ".workbuddy", "tmp", "e1_ref")


def group_spans(path):
    """One (symbol, byte_start, byte_end) span per contiguous symbol block."""
    spans = []
    prev = None
    start = None
    with open(path, "rb") as stream:
        stream.readline()
        offset = stream.tell()
        while True:
            line = stream.readline()
            if not line:
                break
            symbol = line.split(b",", 1)[0].decode("utf-8")
            if prev is None:
                start = offset
                prev = symbol
            elif symbol != prev:
                spans.append((prev, start, offset))
                start = offset
                prev = symbol
            offset = stream.tell()
    if prev is not None:
        spans.append((prev, start, offset))
    return spans


def iter_group_bars(path, span):
    _, start, end = span
    with open(path, "rb") as stream:
        stream.seek(start)
        while stream.tell() < end:
            line = stream.readline()
            if not line:
                break
            fields = line.decode("utf-8").rstrip("\r\n").split(",")
            yield (fields[1], float(fields[2]), float(fields[3]),
                   float(fields[4]), float(fields[5]))


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    spans = {s[0]: s for s in group_spans(CSV)}
    for symbol in SYMBOLS:
        span = spans.get(symbol)
        if span is None:
            raise SystemExit("symbol %s not found in %s" % (symbol, CSV))
        bars = list(iter_group_bars(CSV, span))
        records = build_wave_positions(symbol, bars, source_run_id="e1-ref",
                                       run_id="e1-ref")
        out_path = os.path.join(OUT_DIR, "%s.jsonl" % symbol)
        with open(out_path, "w", encoding="utf-8", newline="\n") as stream:
            for record in records:
                stream.write(json.dumps(record, sort_keys=True,
                                         ensure_ascii=False) + "\n")
        print("%s bars=%d records=%d -> %s" %
              (symbol, len(bars), len(records), out_path), flush=True)


if __name__ == "__main__":
    main()
