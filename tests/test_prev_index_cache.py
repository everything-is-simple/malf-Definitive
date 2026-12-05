# -*- coding: utf-8 -*-
"""上轮末根索引缓存多条目（T-104 甲）：按上轮 run 的 JSONL 路径各存一份，互不挤占。

背景（T-103）：此前单条目；tests 用小样本跑 incr_update 会把生产那条覆盖掉，
下一次真实增量未命中、重扫 64GB 多付约 217s。
做法：全部用临时目录里的小 JSONL，直接调 incr_update.prev_last_bar。
用法：python -m unittest tests.test_prev_index_cache -v
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lab"))

import incr_update  # noqa: E402


def _record(symbol, date):
    return json.dumps({"symbol": symbol, "timeframe": "D1", "bar_dt": date, "layer": "small"})


def _write_run(directory, blocks):
    """blocks: [(symbol, [dates])]；每只连续、日期升序，两层各一条，模拟真实 JSONL。"""
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, "wave_positions.jsonl")
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        for symbol, dates in blocks:
            for date in dates:
                stream.write(_record(symbol, date) + "\n")
                stream.write(json.dumps({"symbol": symbol, "bar_dt": date, "layer": "big"}) + "\n")
    return path


class TestPrevIndexCache(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = os.path.join(self.tmp.name, "state", "prev_index_cache.json")
        os.makedirs(os.path.dirname(self.cache))

    def _run(self, name, blocks):
        directory = os.path.join(self.tmp.name, name)
        _write_run(directory, blocks)
        return directory

    def _assert_hit(self, run, expected):
        """让"逐行解析"一调用就炸：仍返回正确结果 = 根本没扫文件，走的是缓存。"""
        original = incr_update._parse_line_symbol_date
        incr_update._parse_line_symbol_date = lambda line: (_ for _ in ()).throw(
            AssertionError("cache miss: rescanned %s" % run))
        try:
            self.assertEqual(incr_update.prev_last_bar(run, self.cache), expected)
        finally:
            incr_update._parse_line_symbol_date = original

    def _entries(self):
        with open(self.cache, encoding="utf-8") as stream:
            return json.load(stream)["entries"]

    def test_scan_then_hit(self):
        run = self._run("a", [("A", ["2026-01-05", "2026-01-06"]), ("B", ["2026-01-05"])])
        self.assertEqual(incr_update.prev_last_bar(run, self.cache),
                         {"A": "2026-01-06", "B": "2026-01-05"})
        self._assert_hit(run, {"A": "2026-01-06", "B": "2026-01-05"})

    def test_second_run_does_not_evict_first(self):
        first = self._run("first", [("A", ["2026-01-05"])])
        second = self._run("second", [("X", ["2025-01-05"]), ("Y", ["2025-01-05"])])
        incr_update.prev_last_bar(first, self.cache)
        incr_update.prev_last_bar(second, self.cache)
        self.assertEqual(len(self._entries()), 2)
        self._assert_hit(first, {"A": "2026-01-05"})

    def test_changed_jsonl_is_rescanned(self):
        run = self._run("a", [("A", ["2026-01-05"])])
        self.assertEqual(incr_update.prev_last_bar(run, self.cache), {"A": "2026-01-05"})
        _write_run(run, [("A", ["2026-01-05", "2026-01-07"])])
        self.assertEqual(incr_update.prev_last_bar(run, self.cache), {"A": "2026-01-07"})

    def test_old_single_entry_file_is_kept(self):
        old = self._run("old", [("A", ["2026-01-05"])])
        path = os.path.abspath(os.path.join(old, "wave_positions.jsonl"))
        stat = os.stat(path)
        with open(self.cache, "w", encoding="utf-8") as stream:      # T-101 的旧格式
            json.dump({"stamp": dict(path=path, size=stat.st_size, mtime_ns=stat.st_mtime_ns),
                       "index": {"A": "2026-01-05"}}, stream)
        self._assert_hit(old, {"A": "2026-01-05"})      # 旧格式也必须直接命中
        other = self._run("other", [("B", ["2026-01-05"])])
        incr_update.prev_last_bar(other, self.cache)                   # 落盘时把旧格式升级
        self.assertEqual(len(self._entries()), 2)
        with open(self.cache, encoding="utf-8") as stream:
            self.assertEqual(json.load(stream)["format"], "prev-index-v2")

    def test_vanished_runs_are_dropped_and_cap_is_kept(self):
        for i in range(incr_update._CACHE_MAX_ENTRIES + 2):
            gone = self._run("gone%d" % i, [("G%d" % i, ["2026-01-05"])])
            incr_update.prev_last_bar(gone, self.cache)
            shutil.rmtree(gone)                 # tests 的临时目录跑完即删
        keep = self._run("keep", [("K", ["2026-01-05"])])
        incr_update.prev_last_bar(keep, self.cache)
        entries = self._entries()
        self.assertLessEqual(len(entries), incr_update._CACHE_MAX_ENTRIES)
        self.assertTrue(all(os.path.exists(e["stamp"]["path"]) for e in entries.values()))
        self._assert_hit(keep, {"K": "2026-01-05"})

    def test_corrupt_cache_is_ignored(self):
        run = self._run("a", [("A", ["2026-01-05"])])
        with open(self.cache, "w", encoding="utf-8") as stream:
            stream.write("{not json")
        self.assertEqual(incr_update.prev_last_bar(run, self.cache), {"A": "2026-01-05"})


if __name__ == "__main__":
    unittest.main()
