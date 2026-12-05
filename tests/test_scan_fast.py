# -*- coding: utf-8 -*-
"""扫描快路径对照（T-102）：整块扫描与逐行扫描输出逐字段相同。

覆盖：常规 LF / 末行无换行 / CRLF（回退逐行）/ 空行（回退逐行）/ 日期乱序新旧根交错
（回退逐行）/ 新股（上轮无此标的）/ 无新增根 / 有新增根 / 未来日期 / 数据倒退。
做法：对每个用例分别用「快路径」与「强制逐行」跑 scan_input，整个返回值必须相等。
真实全历史 CSV 的对照（5,913 只 hist 哈希对 T-101 逐行版产出的生产指纹）见
lab/e5_pool_check.py 与 TASK-LOG T-102。
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lab"))

import incr_update  # noqa: E402
from build_service_history import group_spans, _group_spans_lines  # noqa: E402

HEADER = "symbol,date,open,high,low,close\n"


def line(symbol, date, price=10.0):
    return "%s,%s,%.2f,%.2f,%.2f,%.2f" % (symbol, date, price, price + 1, price - 1, price)


CASES = {
    "常规 LF": HEADER + "\n".join([
        line("A", "2026-01-05"), line("A", "2026-01-06"), line("A", "2026-01-07"),
        line("B", "2026-01-05"), line("B", "2026-01-06"), line("C", "2026-01-05")]) + "\n",
    "末行无换行": HEADER + "\n".join([
        line("A", "2026-01-05"), line("A", "2026-01-06"), line("B", "2026-01-05")]),
    "CRLF": (HEADER + "\r\n".join([
        line("A", "2026-01-05"), line("A", "2026-01-06"), line("B", "2026-01-05")]) + "\r\n"),
    "含空行": HEADER + line("A", "2026-01-05") + "\n" + line("A", "2026-01-06") + "\n"
            + "\n" + line("B", "2026-01-05") + "\n",
    "日期乱序": HEADER + "\n".join([
        line("A", "2026-01-07"), line("A", "2026-01-05"), line("B", "2026-01-05")]) + "\n",
    "日期格式不符": HEADER + "A,2026-1-5,1,2,0,1\nB,2026-01-05,1,2,0,1\n",
}
# 每个用例配三种上轮状态：A 的上轮末根
PREV = {
    "all": {"A": "2026-01-06", "B": "2026-01-05", "C": "2026-01-05"},   # C 无新增
    "A_stale": {"A": "2026-01-07", "B": "2026-01-04", "C": "2026-01-05"},
    "empty": {},
}
TODAYS = (None, "2026-01-06", "2026-01-31")


class TestScanFast(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "bars.csv")

    def _both(self, content, prev_index, today):
        with open(self.path, "wb") as stream:
            stream.write(content.encode("utf-8"))
        spans = sorted(group_spans(self.path))
        fast = incr_update.scan_input(self.path, spans, prev_index, today=today,
                                      want_fingerprint=True)
        original = incr_update._scan_span_fast
        incr_update._scan_span_fast = lambda data, prev_last, day: None
        try:
            slow = incr_update.scan_input(self.path, spans, prev_index, today=today,
                                          want_fingerprint=True)
        finally:
            incr_update._scan_span_fast = original
        return fast, slow

    def test_fast_equals_slow(self):
        checked = 0
        for name, content in CASES.items():
            for prev_name, prev_index in PREV.items():
                for today in TODAYS:
                    fast, slow = self._both(content, prev_index, today)
                    self.assertEqual(fast, slow, "%s / %s / today=%s" % (name, prev_name, today))
                    checked += 1
        self.assertEqual(checked, len(CASES) * len(PREV) * len(TODAYS))

    def test_which_cases_take_fast_path(self):
        rows = []
        original = incr_update._scan_span_fast
        for name, content in CASES.items():
            hit = []

            def counting(data, prev_last, day, hit=hit):
                row = original(data, prev_last, day)
                if row is not None:
                    hit.append(1)          # 只统计真正走通快路径的段
                return row

            incr_update._scan_span_fast = counting
            try:
                with open(self.path, "wb") as stream:
                    stream.write(content.encode("utf-8"))
                incr_update.scan_input(self.path, sorted(group_spans(self.path)), PREV["all"],
                                       today="2026-01-31", want_fingerprint=True)
            finally:
                incr_update._scan_span_fast = original
            rows.append((name, len(hit)))
        taken = dict(rows)
        self.assertGreater(taken["常规 LF"], 0)
        self.assertGreater(taken["末行无换行"], 0)
        self.assertEqual(taken["CRLF"], 0)          # 回退逐行
        # 空行被 group_spans 切成独立的空名段；A、B 两段本身不含空行，走快路径是对的
        self.assertEqual(taken["含空行"], 2)
        self.assertEqual(taken["日期乱序"], 1)       # A 段回退逐行；B 段正常走快路径
        self.assertEqual(taken["日期格式不符"], 1)   # A 段回退逐行；B 段正常走快路径

    def test_hist_hash_definition(self):
        """hist = 历史段每行（去掉行尾换行）补一个 \\n 后顺序拼接的 SHA256；full = 全部行同法。"""
        content = CASES["常规 LF"]
        with open(self.path, "wb") as stream:
            stream.write(content.encode("utf-8"))
        spans = sorted(group_spans(self.path))
        result = incr_update.scan_input(self.path, spans, PREV["all"], want_fingerprint=True)
        import hashlib
        hist = (line("A", "2026-01-05") + "\n" + line("A", "2026-01-06") + "\n").encode("utf-8")
        full = (hist + (line("A", "2026-01-07") + "\n").encode("utf-8"))
        entry = result["fingerprint"]["symbols"]["A"]
        self.assertEqual(entry["hist_sha256"], hashlib.sha256(hist).hexdigest())
        self.assertEqual(entry["full_sha256"], hashlib.sha256(full).hexdigest())
        self.assertEqual((entry["hist_rows"], entry["full_rows"]), (2, 3))
        self.assertEqual(entry["full_last_bar_dt"], "2026-01-07")

    def test_group_spans_matches_line_version(self):
        cases = {
            "LF": "symbol,date\nA,1\nA,2\nB,1\n",
            "no-trailing-newline": "symbol,date\nA,1\nA,2",
            "CRLF": "symbol,date\r\nA,1\r\nA,2\r\nB,1\r\n",
            "split-symbol": "symbol,date\nA,1\nB,1\nA,2\n",
            "header-only": "symbol,date\n",
            "empty": "",
        }
        for name, content in cases.items():
            with open(self.path, "wb") as stream:
                stream.write(content.encode("utf-8"))
            self.assertEqual(group_spans(self.path), _group_spans_lines(self.path), name)

    def test_group_spans_across_chunk_boundary(self):
        # 每行 22 字节；造 80 万行（> 16MB 块），标的每 3 行一换，段边界会落在块内各处
        with open(self.path, "wb") as stream:
            stream.write(b"symbol,date,open,high,low,close\n")
            for i in range(800000):
                stream.write(b"S%06d,2020-01-01,1,2,0,1\n" % (i // 3))
        self.assertEqual(group_spans(self.path), _group_spans_lines(self.path))


if __name__ == "__main__":
    unittest.main()
