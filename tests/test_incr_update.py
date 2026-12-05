# -*- coding: utf-8 -*-
"""每日增量回归：清单可复算、增量不重复、失败不动旧快照。

关联：TODO IN-1 / IN-3；TASK-LOG T-87。
做法：先跑一次全量建基线，再用"基线 + 追加两根"的输入跑增量，比对：
  1. 清单计数（新增根 / 有新增标的 / 新股 / 无新增）与真值一致；
  2. 增量记录 = 全量重跑里 bar_dt 大于上轮末根的那部分（逐条相同）；
  3. 同一输入跑两次，增量文件逐字节相同（幂等）；
  4. 失败时不替换正式增量文件（旧快照仍在）。
用法：python -m unittest tests.test_incr_update -v
依赖：Python 3.13 标准库；调用 lab/build_service_history.py 与 lab/incr_update.py。
"""
import datetime
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "lab", "build_service_history.py")
INCR = os.path.join(ROOT, "lab", "incr_update.py")
HEADER = "symbol,date,open,high,low,close\n"


def _rows(symbol, n, start=datetime.date(2020, 1, 1), offset=0):
    rows = []
    previous = 10.0
    for i in range(n):
        close = 10.0 + math.sin((i + offset) / 7.0) * 2.0 + (i + offset) * 0.01
        open_price = previous
        rows.append("%s,%s,%.4f,%.4f,%.4f,%.4f" % (
            symbol, (start + datetime.timedelta(days=i)).isoformat(),
            open_price, max(open_price, close) + 1.0, min(open_price, close) - 1.0, close))
        previous = close
    return rows


def _write_csv(path, blocks):
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(HEADER)
        for symbol, rows in blocks:
            stream.write("\n".join(rows) + "\n")


def _read_bytes(path):
    with open(path, "rb") as stream:
        return stream.read()


class TestIncrUpdate(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = self.temp.name
        self.full_csv = os.path.join(self.dir, "bars_full.csv")
        self.base_csv = os.path.join(self.dir, "bars_base.csv")
        self.base_run = os.path.join(self.dir, "base_run")
        self.incr_run = os.path.join(self.dir, "incr_run")
        self.symbols = ("000001.SZ", "600000.SH", "600519.SH")
        full = [(s, _rows(s, 120)) for s in self.symbols]
        base = [(s, _rows(s, 118)) for s in self.symbols]
        # 600519.SH 在基线里缺 2 根，制造"无新增根"标的（停牌或退市）
        base[2] = ("600519.SH", _rows("600519.SH", 118))
        _write_csv(self.full_csv, full)
        _write_csv(self.base_csv, base)

    def tearDown(self):
        self.temp.cleanup()

    def _base(self):
        subprocess.run([sys.executable, BUILD, self.base_csv, self.base_run,
                        "--source-run-id", "src-test", "--run-id", "base-test",
                        "--no-rank"], cwd=ROOT, check=True, capture_output=True, text=True)

    def _incr(self, extra=()):
        # IN-4：指纹指向本测试目录，不碰生产 data/state/input_fingerprint.json
        return subprocess.run(
            [sys.executable, INCR, "--prev-run", self.base_run, "--bars", self.full_csv,
             "--out", self.incr_run, "--run-id", "incr-test",
             "--source-run-id", "src-test", "--no-rank",
             "--fingerprint", os.path.join(self.dir, "input_fingerprint.json")] + list(extra),
            cwd=ROOT, check=True, capture_output=True, text=True)

    def test_manifest_counts_and_delta_match_full_rebuild(self):
        self._base()
        self._incr()
        with open(os.path.join(self.incr_run, "incr_manifest.json"), encoding="utf-8") as s:
            manifest = json.load(s)
        self.assertEqual(manifest["delta"]["new_rows"], 6)          # 3 只 × 2 根
        self.assertEqual(len(manifest["delta"]["extended"]), 3)
        self.assertEqual(manifest["delta"]["new_symbols"], [])
        self.assertEqual(manifest["delta"]["no_new_bars"], [])
        self.assertEqual(manifest["delta"]["delta_first_bar_dt"], "2020-04-28")
        self.assertEqual(manifest["delta"]["delta_last_bar_dt"], "2020-04-29")

        # 增量 = 全量重跑中 bar_dt > 基线末根 的部分
        full_run = os.path.join(self.dir, "full_run")
        subprocess.run([sys.executable, BUILD, self.full_csv, full_run,
                        "--source-run-id", "src-test", "--run-id", "full-test",
                        "--no-rank"], cwd=ROOT, check=True, capture_output=True, text=True)
        with open(os.path.join(full_run, "wave_positions.jsonl"), encoding="utf-8") as s:
            full = [json.loads(line) for line in s if line.strip()]
        with open(os.path.join(self.incr_run, "delta_wave_positions.jsonl"),
                  encoding="utf-8") as s:
            delta = [json.loads(line) for line in s if line.strip()]
        expected = [r for r in full if r["bar_dt"] > "2020-04-27"]
        strip = lambda rows: [{k: v for k, v in r.items() if k != "run_id"} for r in rows]
        self.assertEqual(len(delta), len(expected))
        self.assertEqual(strip(delta), strip(expected))
        keys = [(r["symbol"], r["bar_dt"], r["layer"]) for r in delta]
        self.assertEqual(len(keys), len(set(keys)))

    def test_rerun_is_byte_identical(self):
        self._base()
        self._incr()
        jsonl = os.path.join(self.incr_run, "delta_wave_positions.jsonl")
        manifest = os.path.join(self.incr_run, "incr_manifest.json")
        first = (_read_bytes(jsonl), _read_bytes(manifest))
        self._incr()
        second = (_read_bytes(jsonl), _read_bytes(manifest))
        self.assertEqual(first, second)

    def test_new_symbol_gets_full_history(self):
        self._base()
        blocks = [(s, _rows(s, 120)) for s in self.symbols] + [("688981.SH", _rows("688981.SH", 30))]
        _write_csv(self.full_csv, blocks)
        self._incr()
        with open(os.path.join(self.incr_run, "incr_manifest.json"), encoding="utf-8") as s:
            manifest = json.load(s)
        self.assertEqual(manifest["delta"]["new_symbols"], ["688981.SH"])
        with open(os.path.join(self.incr_run, "delta_wave_positions.jsonl"),
                  encoding="utf-8") as s:
            delta = [json.loads(line) for line in s if line.strip()]
        new_rows = [r for r in delta if r["symbol"] == "688981.SH"]
        self.assertEqual(len(new_rows), 60)                        # 30 根 × 两层

    def test_manifest_only_does_not_touch_delta(self):
        self._base()
        self._incr()
        jsonl = os.path.join(self.incr_run, "delta_wave_positions.jsonl")
        before = _read_bytes(jsonl)
        self._incr(extra=("--manifest-only",))
        self.assertEqual(_read_bytes(jsonl), before)

    def test_failure_keeps_previous_delta(self):
        self._base()
        self._incr()
        jsonl = os.path.join(self.incr_run, "delta_wave_positions.jsonl")
        before = _read_bytes(jsonl)
        broken = os.path.join(self.dir, "broken.csv")
        _write_csv(broken, [(s, _rows(s, 120)) for s in self.symbols])
        # 上轮 run 换成不存在的目录 -> 非零退出，正式增量文件保持原样
        result = subprocess.run(
            [sys.executable, INCR, "--prev-run", os.path.join(self.dir, "missing"),
             "--bars", broken, "--out", self.incr_run, "--run-id", "incr-broken",
             "--source-run-id", "src-test", "--no-rank"],
            cwd=ROOT, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(_read_bytes(jsonl), before)


if __name__ == "__main__":
    unittest.main()
