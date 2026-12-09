# -*- coding: utf-8 -*-
"""L-01 每日产物走势身份与守护价：合成引擎输入 + 隔离输出目录。"""
import csv
import os
import random
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lab"))

import daily_state as daily  # noqa: E402
from malf.core import _px, big_run, big_snaps, small_run, small_waves  # noqa: E402
from malf.service import build_wave_positions  # noqa: E402


def _walk(n=600):
    rg = random.Random(7)
    c, bars = 100.0, []
    day = date(2020, 1, 1)
    for i in range(n):
        o = c
        c = max(5.0, c * (1 + rg.uniform(-0.045, 0.045)))
        bars.append(((day + timedelta(days=i)).isoformat(), o,
                     max(o, c) + rg.uniform(0, 0.6),
                     min(o, c) - rg.uniform(0, 0.6), c))
    return bars


class DailyIdentityTests(unittest.TestCase):
    def test_identity_fields_and_empty_layers(self):
        bars = [("2026-01-01", 1, 2, 0.5, 1),
                ("2026-01-02", 1, 2, 0.5, 1),
                ("2026-01-03", 1, 2, 0.5, 1)]
        small = {"b": 1, "guard": 945}
        big = {"b": 0, "since": 2, "guard": 900}
        out = daily.identity_fields("000001", bars, small, big)
        self.assertEqual(out, {
            "big_id": "000001:big:2026-01-01",
            "big_birth_date": "2026-01-01",
            "big_since_date": "2026-01-03",
            "big_guard": 9.0,
            "small_id": "000001:small:2026-01-02",
            "small_guard": 9.45,
        })
        self.assertEqual(daily.identity_fields("000001", bars, None, None), {
            "big_id": "", "big_birth_date": "", "big_since_date": "", "big_guard": "",
            "small_id": "", "small_guard": "",
        })

    def test_real_engine_identity_is_stable_and_age_consistent(self):
        bars = _walk()
        runs = {}
        for last in range(len(bars)):
            part = bars[:last + 1]
            H = [_px(b[2]) for b in part]
            L = [_px(b[3]) for b in part]
            ev, snaps_s = small_run(part)
            waves = small_waves(ev)
            bigs, alive = big_run(H, L, waves)
            snaps_b = big_snaps(H, L, bigs, alive)
            small = waves[-1] if snaps_s[last] is not None and waves and waves[-1].get("d") is None else None
            big = alive if snaps_b[last] is not None else None
            out = daily.identity_fields("000001", part, small, big)
            if big is not None:
                self.assertEqual(out["big_birth_date"], part[big["b"]][0])
                self.assertEqual(out["big_since_date"], part[big["since"]][0])
                self.assertEqual(out["big_guard"], big["guard"] / 100)
                self.assertEqual(snaps_b[last]["wave_age"], last - big["b"])
                runs[last] = out["big_id"]
        segments = []
        for last in sorted(runs):
            if not segments or runs[last] != runs[segments[-1][-1]]:
                segments.append([])
            segments[-1].append(last)
        self.assertGreater(len(segments), 1)  # 样本内确实换过走势
        self.assertTrue(any(len(seg) >= 3 for seg in segments))  # 同一段连续至少三根时身份不变

    def test_daily_csv_contains_system_state_without_touching_production(self):
        bars = _walk()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td, \
             mock.patch.object(daily, "load_bars", return_value=({"000001": bars}, ["000001"])), \
             mock.patch.object(daily, "read_day", return_value=[]), \
             mock.patch.object(daily, "read_classification", return_value={}), \
             mock.patch.object(sys, "argv", ["daily_state.py", "--no-sync", "--out-dir", td]):
            daily.main()
            files = [name for name in os.listdir(td) if name.startswith("state_")]
            self.assertEqual(len(files), 1)
            with open(os.path.join(td, files[0]), encoding="utf-8-sig", newline="") as fh:
                reader = csv.DictReader(fh)
                row = next(reader)
                fields = reader.fieldnames
            self.assertEqual(len(fields), 34)  # 原 33 列 + system_state
            self.assertIn("system_state", fields)
            for key in ("big_id", "big_birth_date", "big_since_date", "big_guard", "small_id", "small_guard"):
                self.assertIn(key, fields)
            for key in ("big_id", "big_birth_date", "big_since_date", "big_guard"):
                self.assertNotEqual(row[key], "")

            H = [_px(b[2]) for b in bars]
            L = [_px(b[3]) for b in bars]
            ev, snaps_s = small_run(bars)
            waves = small_waves(ev)
            _, alive = big_run(H, L, waves)
            self.assertEqual(row["big_id"], "000001:big:" + bars[alive["b"]][0])
            self.assertEqual(row["big_birth_date"], bars[alive["b"]][0])
            self.assertEqual(row["big_since_date"], bars[alive["since"]][0])
            self.assertEqual(float(row["big_guard"]), alive["guard"] / 100)
            service_big = next(r for r in build_wave_positions(
                "000001", bars, source_run_id="daily-test", run_id="daily-test")
                if r["layer"] == "big" and r["bar_dt"] == bars[-1][0])
            self.assertEqual(row["system_state"], service_big["system_state"])
            if snaps_s[-1] is not None and waves[-1].get("d") is None:
                self.assertEqual(row["small_id"], "000001:small:" + bars[waves[-1]["b"]][0])
                self.assertEqual(float(row["small_guard"]), waves[-1]["guard"] / 100)
            else:
                self.assertEqual((row["small_id"], row["small_guard"]), ("", ""))


    def test_cached_system_state_never_infers_from_directionless_rows(self):
        self.assertEqual(daily._cached_system_state({'sym': 'x', 'big_dir': 'UP', 'date': '2026-12-08'}, None), 'up_alive')
        self.assertEqual(daily._cached_system_state(
            {'sym': 'x', 'big_dir': '', 'date': '2026-12-08'},
            {'last_bar_dt': '2026-11-27', 'big': [['UP', '2020-01-02', 1, 1, 1]]}),
            'transition')
        self.assertEqual(daily._cached_system_state(
            {'sym': 'x', 'big_dir': '', 'date': '2026-11-27'},
            {'last_bar_dt': '2026-11-27', 'big': []}), 'uninitialized')
        self.assertEqual(daily._cached_system_state(
            {'sym': 'x', 'big_dir': '', 'date': '2026-11-26'},
            {'last_bar_dt': '2026-11-27', 'big': [['UP', '2026-11-27', 1, 1]]}),
            'uninitialized')
        self.assertIsNone(daily._cached_system_state(
            {'sym': 'x', 'big_dir': '', 'date': '2026-12-08'},
            {'last_bar_dt': '2026-11-27', 'big': []}))
        self.assertIsNone(daily._cached_system_state(
            {'sym': 'x', 'big_dir': '', 'date': '2026-12-08'}, None))

    def test_repair_system_state_replays_only_uncovered_symbols(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            path = os.path.join(td, 'state_2026-12-08.csv')
            with open(path, 'w', encoding='utf-8', newline='') as fh:
                fh.write('sym,date,big_dir\na,2026-12-08,UP\nb,2026-12-08,\n')
            calls = []
            def loader(targets):
                calls.append(dict(targets))
                bars = _walk(20)
                start = date(2026, 11, 19)
                return {'b': [((start + timedelta(days=i)).isoformat(), *bar[1:])
                              for i, bar in enumerate(bars)]}
            result = daily.repair_system_state_csv(
                path, td, dead_pool_store={'symbols': {
                    'a': {'last_bar_dt': '2026-11-27', 'big': []}}},
                bars_loader=loader)
            self.assertEqual(calls, [{'b': '2026-12-08'}])
            self.assertEqual(result['replayed'], ['b'])
            with open(path, encoding='utf-8-sig', newline='') as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(rows[0]['system_state'], 'up_alive')
            self.assertIn(rows[1]['system_state'], ('up_alive', 'down_alive', 'transition', 'uninitialized'))

if __name__ == "__main__":
    unittest.main()
