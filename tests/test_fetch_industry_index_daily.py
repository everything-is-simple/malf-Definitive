# -*- coding: utf-8 -*-
"""行业指数日更模式（fetch_industry_index.py --daily）：窗口起点、拼接、重叠核对、跳过逻辑。

全部用合成批次 + 临时目录，替换模块里的路径常量；不调用 hithink CLI，不读写生产文件。
"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lab"))

import fetch_industry_index as f  # noqa: E402


def _row(sym, date, px=100.0):
    return (sym, date, px, px + 1.0, px - 1.0, px + 0.5)


def _srow(sym, date, px=100.0):
    """CSV 读回的形态：价格是字符串。"""
    return (sym, date) + tuple(repr(v) for v in _row(sym, date, px)[2:])


class TestHelpers(unittest.TestCase):
    def test_daily_start_is_today_minus_5y_plus_margin(self):
        self.assertEqual(f.daily_start(dt.date(2026, 12, 6)), dt.date(2021, 12, 21))

    def test_daily_start_leap_day(self):
        self.assertEqual(f.daily_start(dt.date(2028, 2, 29)), dt.date(2023, 3, 15))
        self.assertEqual(f.daily_start(), f.daily_start(dt.date.today()))

    def test_stitch_keeps_old_head_and_drops_replaced_tail(self):
        prev = [_row("A", "2023-12-29"), _row("A", "2024-01-02", 99.0), _row("B", "2023-12-29")]
        new = [_row("A", "2024-01-02", 101.0), _row("B", "2024-01-02")]
        rows, st = f.stitch(prev, new)
        self.assertEqual([r[:2] for r in rows],
                         [("A", "2023-12-29"), ("A", "2024-01-02"), ("B", "2023-12-29"), ("B", "2024-01-02")])
        self.assertEqual(rows[1], new[0])                 # 同日以新取数据为准
        self.assertEqual(st, dict(head_rows=2, first_new="2024-01-02"))

    def test_stitch_empty_new_raises(self):
        with self.assertRaises(ValueError):
            f.stitch([_row("A", "2024-01-02")], [])

    def test_compare_overlap(self):
        prev = [_row("A", "2024-01-02", 100.0), _row("A", "2024-01-03", 100.0)]
        new = [_row("A", "2024-01-02", 100.0), _row("A", "2024-01-03", 100.2), _row("A", "2024-01-04")]
        got = f.compare_overlap(prev, new)
        self.assertEqual(got, dict(compared=2, revised=1, max_abs_diff=0.2, only_new=1))


class TestDailyMode(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        t = self._tmp.name
        self.ext = os.path.join(t, "ext")
        self.outdir = os.path.join(t, "raw")
        os.makedirs(self.ext)
        os.makedirs(self.outdir)
        self.legacy = os.path.join(self.outdir, "bars_industry_881.csv")
        self.current = os.path.join(self.outdir, "bars_industry_881_current.csv")
        self.meta = os.path.join(self.outdir, "meta_current.json")
        # 首次建库文件（种子）：两天
        f.write_rows(self.legacy, [_row("881001", "2023-12-28"), _row("881001", "2023-12-29")])
        catalog = os.path.join(self.ext, "cat.json")
        with open(catalog, "w", encoding="utf-8") as fh:
            json.dump({"data": {"item": [{"thscode": "881001", "name": "测试行业"}]}}, fh)
        for k, v in (("EXT", self.ext), ("CAT", catalog), ("OUTDIR", self.outdir),
                     ("CSV_OUT", self.legacy), ("DAILY_CSV", self.current), ("DAILY_META", self.meta)):
            p = mock.patch.object(f, k, v)
            p.start()
            self.addCleanup(p.stop)
        self.calls = []
        self.bars = {}                                 # 日期 -> 价格，由各测试决定

    def _fake_cli(self, args):
        self.calls.append(args)
        out = args[args.index("--output") + 1]
        codes = args[args.index("--thscodes") + 1].split(",")
        items = []
        for c in codes:
            bars = [{"date_ms": int(dt.datetime.strptime(d, "%Y-%m-%d").replace(
                tzinfo=dt.timezone(dt.timedelta(hours=8))).timestamp() * 1000),
                "open_price": px, "high_price": px + 1, "low_price": px - 1, "close_price": px + 0.5}
                for d, px in sorted(self.bars.items())]
            items.append({"thscode": c, "item": bars})
        with open(out, "w", encoding="utf-8") as fh:
            json.dump({"data": {"item": items}}, fh)
        return mock.Mock(returncode=0, stdout="", stderr="")

    def test_first_run_seeds_head_from_legacy_and_writes_current(self):
        self.bars = {"2023-12-29": 50.0, "2024-01-02": 51.0}
        with mock.patch.object(f, "cli", self._fake_cli):
            rc = f.main(["--daily", "--start", "2023-12-29", "--end", "2024-01-02"])
        self.assertEqual(rc, 0)
        rows = f.read_rows(self.current)
        self.assertEqual([r[:2] for r in rows],
                         [("881001", "2023-12-28"), ("881001", "2023-12-29"), ("881001", "2024-01-02")])
        self.assertEqual(rows[0], _srow("881001", "2023-12-28"))     # 头部原样来自种子
        self.assertEqual(rows[1], _srow("881001", "2023-12-29", 50.0))
        m = json.load(open(self.meta, encoding="utf-8"))
        self.assertEqual(m["stitched"], dict(head_rows=1, first_new="2023-12-29",
                                             seed="bars_industry_881.csv"))
        self.assertEqual(m["overlap"], dict(compared=1, revised=1, max_abs_diff=50.0, only_new=1))
        self.assertEqual(m["bars_per_code"], {"881001": 3})

    def test_expect_date_reached_skips_fetch(self):
        f.write_rows(self.current, [_row("881001", "2024-01-02")])
        with mock.patch.object(f, "cli", self._fake_cli):
            self.assertEqual(f.main(["--daily", "--expect-date", "2024-01-02"]), 0)
            self.assertEqual(f.main(["--daily", "--expect-date", "2024-01-01"]), 0)
        self.assertEqual(self.calls, [])                           # 两种期待日都不取数
        self.assertFalse(os.path.exists(self.meta))

    def test_second_run_keeps_growing_head_and_reports_revisions(self):
        self.bars = {"2023-12-29": 50.0, "2024-01-02": 51.0}
        with mock.patch.object(f, "cli", self._fake_cli):
            f.main(["--daily", "--start", "2023-12-29", "--end", "2024-01-02"])
            # 窗口下移一天（12-29 退出窗口）+ 多出 01-03；01-02 取回值不变
            self.bars = {"2024-01-02": 51.0, "2024-01-03": 52.0}
            f.main(["--daily", "--start", "2024-01-02", "--end", "2024-01-03", "--expect-date", "2024-01-04"])
        rows = f.read_rows(self.current)
        self.assertEqual([r[1] for r in rows], ["2023-12-28", "2023-12-29", "2024-01-02", "2024-01-03"])
        self.assertEqual(rows[1], _srow("881001", "2023-12-29", 50.0))   # 退出窗口的行被冻结在头部
        m = json.load(open(self.meta, encoding="utf-8"))
        self.assertEqual(m["stitched"], dict(head_rows=2, first_new="2024-01-02",
                                             seed="bars_industry_881_current.csv"))
        self.assertEqual(m["overlap"], dict(compared=1, revised=0, max_abs_diff=0.0, only_new=1))
        self.assertEqual(m["window"], ["2023-12-28", "2024-01-03"])

    def test_batch_failure_exits_before_writing(self):
        self.bars = {"2024-01-02": 51.0}
        with mock.patch.object(f, "cli", mock.Mock(return_value=mock.Mock(returncode=1, stdout="x", stderr="boom"))):
            with self.assertRaises(SystemExit):
                f.main(["--daily", "--start", "2023-12-29", "--end", "2024-01-02"])
        self.assertFalse(os.path.exists(self.current))

    def test_plain_mode_keeps_old_defaults_and_does_not_stitch(self):
        self.bars = {"2024-01-02": 51.0}
        out = os.path.join(self.outdir, "plain.csv")
        with mock.patch.object(f, "cli", self._fake_cli):
            f.main(["--start", "2024-01-02", "--end", "2024-01-02", "--out-csv", out,
                    "--out-meta", out + ".json"])
        self.assertEqual(f.read_rows(out), [_srow("881001", "2024-01-02", 51.0)])
        self.assertNotIn("stitched", json.load(open(out + ".json", encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
