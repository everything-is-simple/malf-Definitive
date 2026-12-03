#!/usr/bin/env python3
"""独立核对（2026-12-02，Step 16）：Service 产物里大层守护枢轴位置上的价格是否等于守护价格。

不 import 任何 Service / Core 的定位逻辑，只用原始 K 线：
    上涨波段守护点 = 两顶之间最低的低点 → L[pivot] == guard_price
    下跌波段守护点 = 两顶之间最高的高点 → H[pivot] == guard_price
用法：python lab/check_big_guard_pivot.py <bars.csv> <wave_positions.jsonl>
"""
import collections
import csv
import json
import sys
from decimal import Decimal, ROUND_HALF_UP

PAIRS = (("active_guard_pivot_id", "active_guard_price"),
         ("broken_guard_pivot_id", "broken_guard_price"))


def px(text):
    return int((Decimal(text) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def main(bars_path, jsonl_path):
    highs, lows, dates = {}, {}, {}
    with open(bars_path, encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            s = row["symbol"]
            highs.setdefault(s, []).append(px(row["high"]))
            lows.setdefault(s, []).append(px(row["low"]))
            dates.setdefault(s, []).append(row["date"])
    index = {s: {d: i for i, d in enumerate(v)} for s, v in dates.items()}
    count = collections.Counter()
    examples = []
    with open(jsonl_path, encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            if r["layer"] != "big":
                continue
            i = index[r["symbol"]][r["bar_dt"]]
            for id_field, price_field in PAIRS:
                if r[price_field] is None:
                    continue
                pivot = int(r[id_field].rsplit(":", 1)[-1])
                prices = lows if r["direction"] == "UP" else highs
                at_pivot = prices[r["symbol"]][pivot]
                kind = id_field.split("_pivot_id")[0]
                count[kind + "_total"] += 1
                if at_pivot != r[price_field]:
                    count[kind + "_wrong"] += 1
                    if len(examples) < 3:
                        examples.append((r["symbol"], r["bar_dt"], r["direction"], pivot,
                                         r[price_field], at_pivot))
                if pivot > i:
                    count[kind + "_pivot_after_bar"] += 1
    out = dict(jsonl=jsonl_path, counts=dict(count), examples_wrong=examples)
    for kind in ("active_guard", "broken_guard"):
        total, wrong = count[kind + "_total"], count[kind + "_wrong"]
        out[kind + "_wrong_share"] = round(wrong / total * 100, 2) if total else None
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
