# -*- coding: utf-8 -*-
"""_read_bars 整块读对照（T-104 乙）：与旧版逐行读结果逐根相同。

覆盖：常规 LF / 末行无换行 / CRLF / 只有一只 / 段尾紧接下一只；
真实全历史 CSV 取等距 60 只（含首只、末只、最长的一只）整只对照。
用法：python -m unittest tests.test_read_bars_fast -v
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lab"))

import incr_update  # noqa: E402
from build_service_history import group_spans  # noqa: E402

HEADER = "symbol,date,open,high,low,close"
REAL_CSV = os.path.join(ROOT, "data", "raw", "history", "bars_all_history.csv")


def line(symbol, date, price=10.0):
    return "%s,%s,%.2f,%.2f,%.2f,%.2f" % (symbol, date, price, price + 1, price - 1, price)


class TestReadBarsFast(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "bars.csv")

    def _check(self, content):
        with open(self.path, "wb") as stream:
            stream.write(content.encode("utf-8"))
        spans = sorted(group_spans(self.path))
        for span in spans:
            self.assertEqual(incr_update._read_bars(self.path, span),
                             incr_update._read_bars_lines(self.path, span), span[0])
        return spans

    def test_lf(self):
        spans = self._check("\n".join([HEADER, line("A", "2026-01-05"), line("A", "2026-01-06"),
                                       line("B", "2026-01-05")]) + "\n")
        self.assertEqual([s[0] for s in spans], ["A", "B"])
        self.assertEqual(incr_update._read_bars(self.path, spans[0])[1][0], "2026-01-06")

    def test_no_trailing_newline(self):
        self._check("\n".join([HEADER, line("A", "2026-01-05"), line("B", "2026-01-05")]))

    def test_crlf(self):
        self._check("\r\n".join([HEADER, line("A", "2026-01-05"), line("A", "2026-01-06"),
                                 line("B", "2026-01-05")]) + "\r\n")

    def test_single_symbol(self):
        self._check(HEADER + "\n" + line("A", "2026-01-05") + "\n")

    def test_values_parsed(self):
        self._check(HEADER + "\nA,2026-01-05,1.5,2.5,0.5,1.25\n")
        bars = incr_update._read_bars(self.path, sorted(group_spans(self.path))[0])
        self.assertEqual(bars, [("2026-01-05", 1.5, 2.5, 0.5, 1.25)])

    @unittest.skipUnless(os.path.exists(REAL_CSV), "需要全历史 CSV")
    def test_real_csv_sample(self):
        spans = sorted(group_spans(REAL_CSV))
        step = max(1, len(spans) // 60)
        picked = spans[::step]
        for extra in (spans[-1], max(spans, key=lambda s: s[2] - s[1])):
            if extra not in picked:
                picked.append(extra)
        total = 0
        for span in picked:
            fast = incr_update._read_bars(REAL_CSV, span)
            self.assertEqual(fast, incr_update._read_bars_lines(REAL_CSV, span), span[0])
            total += len(fast)
        self.assertGreater(total, 0)


if __name__ == "__main__":
    unittest.main()
