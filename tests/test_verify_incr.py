# -*- coding: utf-8 -*-
"""增量后校验（IN-5）回归：干净增量全通过，篡改后必须报错。

关联：TODO IN-5；TASK-LOG T-88。
用法：python -m unittest tests.test_verify_incr -v
依赖：Python 3.13 标准库；调用 lab/build_service_history.py、lab/incr_update.py、lab/verify_incr.py。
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
VERIFY = os.path.join(ROOT, "lab", "verify_incr.py")
HEADER = "symbol,date,open,high,low,close\n"


def _rows(symbol, n):
    rows, previous = [], 10.0
    start = datetime.date(2020, 1, 1)
    for i in range(n):
        close = 10.0 + math.sin(i / 7.0) * 2.0 + i * 0.01
        rows.append("%s,%s,%.4f,%.4f,%.4f,%.4f" % (
            symbol, (start + datetime.timedelta(days=i)).isoformat(), previous,
            max(previous, close) + 1.0, min(previous, close) - 1.0, close))
        previous = close
    return rows


def _write(path, lines):
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(HEADER)
        stream.write("\n".join(lines) + "\n")


def _read_lines(path):
    with open(path, encoding="utf-8") as stream:
        return stream.read().splitlines()


class TestVerifyIncr(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = self.temp.name
        self.symbols = ("000001.SZ", "600000.SH")
        self.base_csv = os.path.join(self.dir, "base.csv")
        self.full_csv = os.path.join(self.dir, "full.csv")
        _write(self.base_csv, [r for s in self.symbols for r in _rows(s, 60)])
        _write(self.full_csv, [r for s in self.symbols for r in _rows(s, 64)])
        self.base_run = os.path.join(self.dir, "base_run")
        self.incr_run = os.path.join(self.dir, "incr_run")
        subprocess.run([sys.executable, BUILD, self.base_csv, self.base_run,
                        "--source-run-id", "src-test", "--run-id", "base-test",
                        "--no-rank"], cwd=ROOT, check=True, capture_output=True, text=True)
        subprocess.run([sys.executable, INCR, "--prev-run", self.base_run,
                        "--bars", self.full_csv, "--out", self.incr_run,
                        "--run-id", "incr-test", "--source-run-id", "src-test",
                        "--no-rank",
                        # IN-4：指纹指向本测试目录，不碰生产 data/state/input_fingerprint.json
                        "--fingerprint", os.path.join(self.dir, "input_fingerprint.json")],
                       cwd=ROOT, check=True, capture_output=True, text=True)

    def tearDown(self):
        self.temp.cleanup()

    def _verify(self, *extra):
        return subprocess.run(
            [sys.executable, VERIFY, "--prev-run", self.base_run,
             "--incr-run", self.incr_run] + list(extra),
            cwd=ROOT, capture_output=True, text=True)

    def _report(self):
        with open(os.path.join(self.incr_run, "verification_incr.json"), encoding="utf-8") as s:
            return json.load(s)

    def _delta_path(self):
        return os.path.join(self.incr_run, "delta_wave_positions.jsonl")

    def test_clean_delta_passes_with_pivot_audit(self):
        result = self._verify("--bars", self.full_csv)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = self._report()
        self.assertTrue(report["passed"])
        self.assertEqual(report["delta_records"], 16)              # 2 只 × 4 根 × 2 层
        self.assertIsNotNone(report["pivot_audit"])

    def test_duplicate_record_is_rejected(self):
        lines = _read_lines(self._delta_path())
        with open(self._delta_path(), "w", encoding="utf-8", newline="\n") as s:
            s.write("\n".join(lines + [lines[-1]]) + "\n")
        result = self._verify()
        self.assertEqual(result.returncode, 1)
        self.assertIn("自然键唯一", self._report()["failed"])

    def test_missing_record_is_rejected(self):
        lines = _read_lines(self._delta_path())
        with open(self._delta_path(), "w", encoding="utf-8", newline="\n") as s:
            s.write("\n".join(lines[:-1]) + "\n")
        result = self._verify()
        self.assertEqual(result.returncode, 1)
        self.assertIn("条数对账", self._report()["failed"])

    def test_overlapping_date_is_rejected(self):
        # 把一条增量记录的 bar_dt 改成上轮末根 -> 触发"无重叠"检查
        with open(self._delta_path(), encoding="utf-8") as s:
            records = [json.loads(line) for line in s if line.strip()]
        with open(os.path.join(self.base_run, "run_metadata.json"), encoding="utf-8") as s:
            prev_last = json.load(s)["last_bar_dt"]
        records[0]["bar_dt"] = prev_last
        with open(self._delta_path(), "w", encoding="utf-8", newline="\n") as s:
            for record in records:
                s.write(json.dumps(record, ensure_ascii=False) + "\n")
        result = self._verify()
        self.assertEqual(result.returncode, 1)
        self.assertIn("无重叠（修订数 0）", self._report()["failed"])

    def test_manifest_row_count_mismatch_is_rejected(self):
        path = os.path.join(self.incr_run, "incr_manifest.json")
        with open(path, encoding="utf-8") as s:
            manifest = json.load(s)
        manifest["delta"]["new_rows"] += 1
        with open(path, "w", encoding="utf-8", newline="\n") as s:
            json.dump(manifest, s, ensure_ascii=False)
        result = self._verify()
        self.assertEqual(result.returncode, 1)
        self.assertIn("条数对账", self._report()["failed"])


if __name__ == "__main__":
    unittest.main()
