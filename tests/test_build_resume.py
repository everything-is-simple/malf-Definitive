# -*- coding: utf-8 -*-
"""Regression for the resumable Service history builder.

The test runs the real CLI twice: first one symbol, then a synthetic
interruption (partial trailing line + checkpoint), then --resume for the
remaining symbols.  It checks that resume truncates the partial line and
appends the remaining ordered records without duplicates.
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
SCRIPT = os.path.join(ROOT, "lab", "build_service_history.py")
HEADER = "symbol,date,open,high,low,close\n"


def _block(symbol, n=160):
    rows = []
    previous = 10.0
    start = datetime.date(2020, 1, 1)
    for i in range(n):
        close = 10.0 + math.sin(i / 7.0) * 2.0 + i * 0.01
        open_price = previous
        high = max(open_price, close) + 1.0
        low = min(open_price, close) - 1.0
        rows.append("%s,%s,%.4f,%.4f,%.4f,%.4f" % (
            symbol, (start + datetime.timedelta(days=i)).isoformat(),
            open_price, high, low, close))
        previous = close
    return "\n".join(rows) + "\n"


class TestBuildResume(unittest.TestCase):
    def test_resume_truncates_partial_line_and_appends_remaining_symbols(self):
        with tempfile.TemporaryDirectory() as temp:
            csv_path = os.path.join(temp, "bars.csv")
            out_dir = os.path.join(temp, "run")
            with open(csv_path, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(HEADER)
                for symbol in ("000001.SZ", "600000.SH", "600519.SH"):
                    stream.write(_block(symbol))
            base = [sys.executable, SCRIPT, csv_path, out_dir,
                    "--source-run-id", "src-test", "--run-id", "run-test",
                    "--no-rank"]
            subprocess.run(base + ["--limit", "1"], cwd=ROOT, check=True,
                           capture_output=True, text=True)
            jsonl = os.path.join(out_dir, "wave_positions.jsonl")
            with open(os.path.join(out_dir, "run_metadata.json"),
                      encoding="utf-8") as stream:
                metadata = json.load(stream)
            size = os.path.getsize(jsonl)
            with open(jsonl, encoding="utf-8") as stream:
                last = json.loads(stream.read().splitlines()[-1])
            order_key = [last["symbol"], last["timeframe"], last["bar_dt"],
                         0 if last["layer"] == "small" else 1,
                         last["service_version"]]
            temp_jsonl = jsonl + ".tmp"
            os.replace(jsonl, temp_jsonl)
            with open(temp_jsonl, "ab") as stream:
                stream.write(b'{"symbol":"BROKEN"\n')
            checkpoint = dict(
                run_id="run-test", input_path=csv_path, no_rank=True, limit=3,
                next_index=1, bytes=size, last_order_key=order_key,
                stats={key: metadata[key] for key in
                       ("record_count", "symbol_count", "first_bar_dt", "last_bar_dt")})
            with open(os.path.join(out_dir, "pass2_checkpoint.json"), "w",
                      encoding="utf-8", newline="\n") as stream:
                json.dump(checkpoint, stream, ensure_ascii=False)
            subprocess.run(base + ["--limit", "3", "--resume"], cwd=ROOT,
                           check=True, capture_output=True, text=True)
            self.assertFalse(os.path.exists(temp_jsonl))
            self.assertFalse(os.path.exists(os.path.join(out_dir, "pass2_checkpoint.json")))
            with open(jsonl, encoding="utf-8") as stream:
                records = [json.loads(line) for line in stream if line.strip()]
            self.assertEqual({r["symbol"] for r in records},
                             {"000001.SZ", "600000.SH", "600519.SH"})
            self.assertNotIn("BROKEN", json.dumps(records))
            keys = [(r["symbol"], r["timeframe"], r["bar_dt"], r["layer"])
                    for r in records]
            self.assertEqual(len(keys), len(set(keys)))
            with open(os.path.join(out_dir, "run_metadata.json"),
                      encoding="utf-8") as stream:
                final = json.load(stream)
            self.assertEqual(final["record_count"], len(records))
            self.assertEqual(final["symbol_count"], 3)
            self.assertTrue(final["resumed"])


if __name__ == "__main__":
    unittest.main()
