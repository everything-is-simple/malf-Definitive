# -*- coding: utf-8 -*-
"""IN-4 每日更新边界：指纹与三道闸的单元测试（T-101）。

覆盖：
- 指纹只覆盖历史段（date <= 上轮末根），纯追加不改哈希；
- 闸一 历史段被改（复权口径变更的等价形态：改写已存在那根的价格）；
- 闸二 数据倒退（本轮末根早于上轮末根）；
- 闸三 未来日期；
- 新股 / 整只消失的归类；
- 首跑（无指纹文件）不阻断，生成基线；
- 指纹 save/load 往返与版本不符视为首跑；
- 输入不满足「按 symbol 连续」时拒绝（否则后段会覆盖前段指纹）。

注意：夹具必须按 symbol 连续、段内日期升序——这是 CSV 的输入契约，
追加行要落在各自 symbol 段内，不能堆在文件末尾。
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lab"))

from build_service_history import group_spans  # noqa: E402
import incr_update  # noqa: E402
import input_fingerprint  # noqa: E402

HEADER = "symbol,date,open,high,low,close\n"
SYMBOLS = ("AAA", "BBB", "CCC")
DATES = ("2026-01-05", "2026-01-06", "2026-01-07")


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(HEADER)
        for row in rows:
            stream.write(",".join(str(x) for x in row) + "\n")


def base_rows(extra_dates=(), drop=(), price_override=None):
    """按 symbol 连续、段内日期升序构造。extra_dates 追加到各 symbol 段末尾。"""
    rows = []
    for symbol in SYMBOLS:
        if symbol in drop:
            continue
        for i, date in enumerate(DATES):
            rows.append((symbol, date, "%.2f" % (10 + i), "%.2f" % (10.5 + i),
                         "%.2f" % (9.5 + i), "%.2f" % (10.2 + i)))
        for date in extra_dates:
            rows.append((symbol, date, "13.00", "13.50", "12.50", "13.20"))
    if price_override:
        rows = [price_override(r) for r in rows]
    return rows


def scan(path, prev_index, **kwargs):
    spans = sorted(group_spans(path))
    return incr_update.scan_input(path, spans, prev_index, want_fingerprint=True, **kwargs)


def prev_index_all(last="2026-01-07"):
    return {symbol: last for symbol in SYMBOLS}


class TestFingerprint(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "bars.csv")

    def test_pure_append_keeps_hash(self):
        write_csv(self.path, base_rows())
        first = scan(self.path, prev_index_all())
        write_csv(self.path, base_rows(extra_dates=("2026-01-08",)))
        second = scan(self.path, prev_index_all())
        report = input_fingerprint.guard(first["fingerprint"], second["fingerprint"],
                                        prev_index_all())
        self.assertTrue(report["ok"], report["message"])
        self.assertEqual(report["changed"], [])
        self.assertEqual(second["new_rows"], 3)
        self.assertEqual(second["delta_last_bar_dt"], "2026-01-08")
        self.assertEqual(second["fingerprint"]["symbols"]["AAA"]["hist_rows"], 3)

    def test_history_rewrite_blocks(self):
        """复权口径变更的等价形态：已存在那根的价格被改写，末根不变。"""
        write_csv(self.path, base_rows())
        first = scan(self.path, prev_index_all())

        def rewrite(row):
            if row[0] == "AAA" and row[1] == "2026-01-05":
                return ("AAA", "2026-01-05", "20.00", "20.50", "19.50", "20.20")
            return row

        write_csv(self.path, base_rows(price_override=rewrite))
        second = scan(self.path, prev_index_all())
        report = input_fingerprint.guard(first["fingerprint"], second["fingerprint"],
                                        prev_index_all())
        self.assertFalse(report["ok"])
        self.assertEqual(report["changed"], ["AAA"])
        self.assertIn("历史段被改", report["message"])
        self.assertIn("build_service_history.py", report["message"])

    def test_history_rewrite_invisible_to_last_bar(self):
        """只看末根会漏：改写中间那根，末根 OHLC 完全不动。"""
        write_csv(self.path, base_rows())
        first = scan(self.path, prev_index_all())

        def rewrite(row):
            if row[0] == "AAA" and row[1] == "2026-01-06":
                return ("AAA", "2026-01-06", "10.00", "10.50", "9.50", "10.20")
            return row

        write_csv(self.path, base_rows(price_override=rewrite))
        second = scan(self.path, prev_index_all())
        report = input_fingerprint.guard(first["fingerprint"], second["fingerprint"],
                                        prev_index_all())
        self.assertEqual(report["changed"], ["AAA"])
        self.assertFalse(report["ok"])

    def test_regression_blocks(self):
        write_csv(self.path, base_rows())
        first = scan(self.path, prev_index_all())
        rows = [r for r in base_rows() if r[1] != "2026-01-07"]
        write_csv(self.path, rows)
        second = scan(self.path, prev_index_all())
        report = input_fingerprint.guard(first["fingerprint"], second["fingerprint"],
                                        prev_index_all())
        self.assertFalse(report["ok"])
        self.assertEqual(report["regressed"], list(SYMBOLS))
        self.assertIn("数据倒退", report["message"])

    def test_future_date_blocks(self):
        rows = []
        for symbol in SYMBOLS:
            for i, date in enumerate(DATES):
                rows.append((symbol, date, "10", "11", "9", "10.5"))
            if symbol == "AAA":
                rows.append((symbol, "2099-12-31", "1", "1", "1", "1"))
        write_csv(self.path, rows)
        result = scan(self.path, prev_index_all(), today="2026-12-05")
        report = input_fingerprint.guard(None, result["fingerprint"], prev_index_all(),
                                        today="2026-12-05")
        self.assertFalse(report["ok"])
        self.assertEqual(report["future"], ["AAA"])
        self.assertIn("未来日期", report["message"])

    def test_new_symbol_is_not_a_block(self):
        write_csv(self.path, base_rows())
        first = scan(self.path, prev_index_all())
        rows = base_rows() + [("DDD", d, "5", "6", "4", "5.5") for d in DATES]
        write_csv(self.path, rows)
        second = scan(self.path, prev_index_all())
        report = input_fingerprint.guard(first["fingerprint"], second["fingerprint"],
                                        prev_index_all())
        self.assertTrue(report["ok"], report["message"])
        self.assertEqual(report["appeared"], ["DDD"])
        self.assertEqual(second["new_symbols"], ["DDD"])

    def test_vanished_symbol_blocks(self):
        write_csv(self.path, base_rows())
        first = scan(self.path, prev_index_all())
        write_csv(self.path, base_rows(drop=("CCC",)))
        second = scan(self.path, prev_index_all())
        report = input_fingerprint.guard(first["fingerprint"], second["fingerprint"],
                                        prev_index_all())
        self.assertFalse(report["ok"])
        self.assertEqual(report["vanished"], ["CCC"])
        self.assertIn("整只消失", report["message"])

    def test_first_run_does_not_block(self):
        write_csv(self.path, base_rows())
        result = scan(self.path, prev_index_all())
        report = input_fingerprint.guard(None, result["fingerprint"], prev_index_all())
        self.assertTrue(report["ok"])
        self.assertTrue(report["first_run"])
        self.assertIn("首跑", input_fingerprint.summary_line(report))

    def test_save_load_round_trip(self):
        write_csv(self.path, base_rows())
        result = scan(self.path, prev_index_all())
        path = os.path.join(self.tmp.name, "fp.json")
        input_fingerprint.save(path, result["fingerprint"], run_id="r1")
        loaded = input_fingerprint.load(path)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["symbol_count"], len(SYMBOLS))
        self.assertEqual(loaded["symbols"]["AAA"]["hist_rows"], 3)
        self.assertEqual(loaded["run_id"], "r1")

    def test_missing_or_stale_file_treated_as_first_run(self):
        path = os.path.join(self.tmp.name, "nope.json")
        self.assertIsNone(input_fingerprint.load(path))
        with open(path, "w", encoding="utf-8") as stream:
            stream.write('{"format":"input-fp-v0","symbols":{}}')
        self.assertIsNone(input_fingerprint.load(path))

    def test_hist_rows_zero_for_brand_new_symbol(self):
        rows = [("NEW", d, "5", "6", "4", "5.5") for d in DATES]
        write_csv(self.path, rows)
        result = scan(self.path, {})
        entry = result["fingerprint"]["symbols"]["NEW"]
        self.assertEqual(entry["hist_rows"], 0)
        self.assertIsNone(entry["prev_last_bar_dt"])
        self.assertEqual(result["new_rows"], 3)

    def test_non_contiguous_symbol_rejected(self):
        """同一 symbol 出现多个段时拒绝——否则后段指纹会覆盖前段。"""
        rows = [("AAA", d, "10", "11", "9", "10.5") for d in DATES]
        rows += [("BBB", d, "10", "11", "9", "10.5") for d in DATES]
        rows += [("AAA", "2026-01-08", "10", "11", "9", "10.5")]
        write_csv(self.path, rows)
        with self.assertRaises(SystemExit):
            scan(self.path, prev_index_all())


class TestFingerprintTwoHash(unittest.TestCase):
    """两把哈希（T-102 修订）：连续第二天不能把"纯追加"误判成"历史段被改"。

    T-101 只存 hist（<= 上轮末根）。增量成功后引擎已处理到本轮末根，下一天上轮末根前移，
    hist 必然不同 → 全部标的被拦。E-5 的两轮端到端测试撞出，故每只加存 full（本轮全部行）。
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "bars.csv")

    def test_next_day_matches_previous_full(self):
        """第一天存 full；第二天 hist 覆盖到第一天末根，应等于第一天的 full。"""
        write_csv(self.path, base_rows(extra_dates=("2026-01-08",)))
        day1 = scan(self.path, prev_index_all())            # 上轮末根 01-07，新增 01-08
        self.assertEqual(day1["fingerprint"]["symbols"]["AAA"]["hist_rows"], 3)
        self.assertEqual(day1["fingerprint"]["symbols"]["AAA"]["full_rows"], 4)
        next_index = prev_index_all("2026-01-08")           # 第二天：上轮末根前移到 01-08
        write_csv(self.path, base_rows(extra_dates=("2026-01-08", "2026-01-09")))
        day2 = scan(self.path, next_index)
        report = input_fingerprint.guard(day1["fingerprint"], day2["fingerprint"], next_index)
        self.assertTrue(report["ok"], report["message"])
        self.assertEqual(report["changed"], [])

    def test_same_prev_rerun_matches_previous_hist(self):
        """同一上轮重跑（幂等重发）：当前 hist 等于上轮 hist，不得被拦。"""
        write_csv(self.path, base_rows(extra_dates=("2026-01-08",)))
        first = scan(self.path, prev_index_all())
        second = scan(self.path, prev_index_all())
        report = input_fingerprint.guard(first["fingerprint"], second["fingerprint"],
                                         prev_index_all())
        self.assertTrue(report["ok"], report["message"])

    def test_rewrite_still_blocks_on_next_day(self):
        """加了 full 之后，闸一仍要拦真改写：第二天历史段里改掉一根。"""
        write_csv(self.path, base_rows(extra_dates=("2026-01-08",)))
        day1 = scan(self.path, prev_index_all())
        next_index = prev_index_all("2026-01-08")

        def rewrite(row):
            if row[0] == "BBB" and row[1] == "2026-01-06":
                return ("BBB", "2026-01-06", "10.00", "10.50", "9.50", "10.20")
            return row

        write_csv(self.path, base_rows(extra_dates=("2026-01-08", "2026-01-09"),
                                       price_override=rewrite))
        day2 = scan(self.path, next_index)
        report = input_fingerprint.guard(day1["fingerprint"], day2["fingerprint"], next_index)
        self.assertFalse(report["ok"])
        self.assertEqual(report["changed"], ["BBB"])

    def test_manifest_only_does_not_advance_full(self):
        """--manifest-only 没跑引擎：存盘时 full 压成 hist，不把没处理过的新根算成已处理。"""
        write_csv(self.path, base_rows(extra_dates=("2026-01-08",)))
        result = scan(self.path, prev_index_all())
        path = os.path.join(self.tmp.name, "fp.json")
        input_fingerprint.save(path, result["fingerprint"], run_id="m", processed=False)
        entry = input_fingerprint.load(path)["symbols"]["AAA"]
        self.assertEqual(entry["full_sha256"], entry["hist_sha256"])
        self.assertEqual(entry["full_rows"], 3)

    def test_old_single_hash_fingerprint_still_readable(self):
        """T-101 生产的旧指纹（只有 hist）仍可比对，不因缺 full 而报错或误拦。"""
        write_csv(self.path, base_rows())
        current = scan(self.path, prev_index_all())
        old = dict(format="input-fp-v1", symbols={
            s: dict(hist_sha256=e["hist_sha256"], hist_rows=e["hist_rows"],
                    prev_last_bar_dt=e["prev_last_bar_dt"])
            for s, e in current["fingerprint"]["symbols"].items()})
        report = input_fingerprint.guard(old, current["fingerprint"], prev_index_all())
        self.assertTrue(report["ok"], report["message"])


if __name__ == "__main__":
    unittest.main()
