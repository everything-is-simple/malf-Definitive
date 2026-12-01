# -*- coding: utf-8 -*-
"""O7 WavePosition Service contract tests."""
import json
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from malf.service import (
    CANDIDATE_FIELDS,
    SERVICE_VERSION,
    WAVE_POSITION_KEYS,
    build_rank_pools,
    build_wave_positions,
    collect_dead_waves,
    validate_wave_position,
    validate_wave_positions,
    write_run_metadata,
    write_wave_positions,
)
from tests.test_engine import TestGoldenSnapshot


SYMBOL = "600000.SH"
SOURCE_RUN = "source-test-20261201"
RUN = "service-test-001"


def walk(seed=1, n=180):
    rng = random.Random(seed)
    close = 100.0
    bars = []
    for i in range(n):
        opening = close
        close = max(5.0, close * (1 + rng.uniform(-0.045, 0.045)))
        bars.append(("2026-%03d" % (i + 1), opening,
                     max(opening, close) + rng.uniform(0, 0.6),
                     min(opening, close) - rng.uniform(0, 0.6), close))
    return bars


class TestServiceAssembly(unittest.TestCase):
    def build(self, bars):
        return build_wave_positions(SYMBOL, bars, source_run_id=SOURCE_RUN, run_id=RUN)

    def by(self, records, layer, date):
        return next(r for r in records if r["layer"] == layer and r["bar_dt"] == date)

    def test_prebirth_has_two_identifiable_records_and_provenance(self):
        bars = [("2026-01-01", 10, 10.2, 9.8, 10),
                ("2026-01-02", 10, 10.1, 9.9, 10)]
        records = self.build(bars)
        self.assertEqual(len(records), 4)
        for record in records:
            self.assertEqual(record["system_state"], "uninitialized")
            self.assertIsNone(record["wave_id"])
            self.assertIn(record["layer"], ("small", "big"))
            self.assertEqual(record["source_run_id"], SOURCE_RUN)
            self.assertEqual(record["run_id"], RUN)
            self.assertEqual(record["service_version"], SERVICE_VERSION)
            self.assertEqual(set(record), set(WAVE_POSITION_KEYS))

    def test_initial_birth_and_transition_trace(self):
        records = self.build(TestGoldenSnapshot._fixture())
        small = [r for r in records if r["layer"] == "small"]
        born = next(r for r in small if r["birth_type"] == "initial")
        self.assertEqual(born["wave_id"], "%s:D1:small:2" % SYMBOL)
        self.assertEqual(born["consolidation_span"], 2)
        self.assertEqual(born["void_count"], 0)
        self.assertEqual(born["confirmed_wave_id"], born["wave_id"])
        self.assertEqual(born["new_count"], 1)
        self.assertEqual(born["wave_core_state"], "alive")
        transition = next(r for r in small if r["system_state"] == "transition")
        self.assertEqual(transition["old_wave_id"], "%s:D1:small:2" % SYMBOL)
        self.assertEqual(transition["old_direction"], "UP")
        self.assertIsNotNone(transition["broken_guard_pivot_id"])
        self.assertIsNotNone(transition["old_final_progress_extreme_pivot_id"])
        self.assertIsNotNone(transition["old_final_progress_extreme_price"])
        self.assertIsNotNone(transition["transition_boundary_high"])
        self.assertIsNotNone(transition["transition_boundary_low"])
        self.assertIsNone(transition["wave_id"])
        self.assertIsNone(transition["confirmed_wave_id"])

    def test_birth_types_and_old_wave_linkage(self):
        records = self.build(walk())
        births = [r for r in records if r["layer"] == "small" and r["birth_type"]]
        self.assertEqual(births[0]["birth_type"], "initial")
        self.assertIn("same_direction_after_break", [r["birth_type"] for r in births])
        self.assertIn("opposite_direction_after_break", [r["birth_type"] for r in births])
        for record in births[1:]:
            self.assertTrue(record["old_wave_id"].endswith(":%s" % record["old_wave_id"].rsplit(":", 1)[-1]))
            self.assertNotEqual(record["old_wave_id"], record["wave_id"])
            self.assertEqual(record["confirmed_wave_id"], record["wave_id"])

        big = [r for r in build_wave_positions(
            SYMBOL, walk(seed=2, n=600), source_run_id=SOURCE_RUN, run_id=RUN)
                if r["layer"] == "big" and r["birth_type"]]
        self.assertEqual(big[0]["birth_type"], "initial")
        self.assertTrue(all(r["birth_type"] != "initial" for r in big[1:]))
        self.assertTrue(all(r["old_wave_id"] for r in big[1:]))
        self.assertTrue(any(r["birth_type"] == "same_direction_after_break" for r in big[1:]))
        self.assertTrue(any(r["birth_type"] == "opposite_direction_after_break" for r in big[1:]))
    def test_calendar_audit_does_not_change_structure(self):
        source = TestGoldenSnapshot._fixture()
        dates = []
        day = 1
        for i in range(len(source)):
            if i == 3:
                day += 2
            dates.append("2026-01-%02d" % day)
            day += 1
        bars = [(dates[i], row[1], row[2], row[3], row[4]) for i, row in enumerate(source)]
        calendar = [int("202601%02d" % day) for day in range(1, 27)]
        plain = self.build(bars)
        audited = build_wave_positions(SYMBOL, bars, source_run_id=SOURCE_RUN,
                                        run_id=RUN, calendar=calendar)
        fields = ("direction", "new_count", "no_new_span", "wave_age", "phase")
        for left, right in zip(plain, audited):
            self.assertEqual(tuple(left[field] for field in fields),
                             tuple(right[field] for field in fields))
        self.assertTrue(any(r["gap_bars"] == 2 for r in audited))
        self.assertTrue(all(r["gap_bars"] is None for r in plain))
    def test_big_p28_since_and_plain_transition_semantics(self):
        records = build_wave_positions(SYMBOL, walk(seed=2, n=600),
                                       source_run_id=SOURCE_RUN, run_id=RUN)
        big = [r for r in records if r["layer"] == "big"]
        inherited = next(r for r in big if r["birth_type"] == "opposite_direction_after_break")
        since_index = int(inherited["birth_bar_id"].rsplit(":", 1)[-1])
        self.assertEqual(inherited["wave_age"],
                         since_index - int(inherited["wave_id"].rsplit(":", 1)[-1]))
        self.assertEqual(inherited["confirmed_wave_id"], inherited["wave_id"])
        current_bar = next(r for r in big if r["bar_dt"] == "2026-%03d" % (since_index + 1))
        self.assertEqual(current_bar["wave_id"], inherited["wave_id"])
        previous_bar = next(r for r in big if r["bar_dt"] == "2026-%03d" % since_index)
        self.assertNotEqual(previous_bar["wave_id"], inherited["wave_id"])
        transition = next(r for r in big if r["system_state"] == "transition")
        self.assertIsNone(transition["wave_id"])
        self.assertIsNone(transition["confirmed_wave_id"])
        self.assertIsNone(transition["wave_core_state"])



class TestServiceValidationAndIO(unittest.TestCase):
    def test_rejects_invalid_contracts(self):
        record = build_wave_positions(
            SYMBOL, [("2026-01-01", 10, 10.2, 9.8, 10)],
            source_run_id=SOURCE_RUN, run_id=RUN)[0]
        with self.assertRaises(ValueError):
            validate_wave_position(dict(record, buy=False))
        missing = dict(record)
        missing.pop("source_run_id")
        with self.assertRaises(ValueError):
            validate_wave_position(missing)
        invalid = dict(record, layer="middle")
        with self.assertRaises(ValueError):
            validate_wave_position(invalid)
        with self.assertRaises(ValueError):
            validate_wave_positions([record, dict(record)])
        with self.assertRaises(ValueError):
            build_wave_positions(SYMBOL, [], source_run_id="", run_id=RUN)
        with self.assertRaises(ValueError):
            build_wave_positions(SYMBOL, [], source_run_id=SOURCE_RUN, run_id="")

    def test_jsonl_and_metadata_round_trip(self):
        records = build_wave_positions(
            SYMBOL, TestGoldenSnapshot._fixture(), source_run_id=SOURCE_RUN, run_id=RUN)
        with tempfile.TemporaryDirectory() as directory:
            jsonl = os.path.join(directory, "positions.jsonl")
            metadata_path = os.path.join(directory, "run.json")
            write_wave_positions(records, jsonl)
            write_run_metadata(metadata_path, source_run_id=SOURCE_RUN, run_id=RUN,
                               input_path="data/raw/test.csv", record_count=len(records),
                               symbol_count=1, first_bar_dt=records[0]["bar_dt"],
                               last_bar_dt=records[-1]["bar_dt"])
            with open(jsonl, encoding="utf-8") as stream:
                first = json.loads(stream.readline())
            with open(metadata_path, encoding="utf-8") as stream:
                metadata = json.load(stream)
            self.assertEqual(first["source_run_id"], SOURCE_RUN)
            self.assertEqual(first["service_version"], SERVICE_VERSION)
            self.assertEqual(metadata["record_count"], len(records))
            self.assertEqual(metadata["schema_version"], first["schema_version"])
            self.assertEqual(metadata["input_path"], "data/raw/test.csv")
    def test_writer_default_and_ordered_contracts(self):
        records = build_wave_positions(
            SYMBOL, [("2026-01-01", 10, 10.2, 9.8, 10)],
            source_run_id=SOURCE_RUN, run_id=RUN)
        small, big = records
        with tempfile.TemporaryDirectory() as directory:
            default_path = os.path.join(directory, "default.jsonl")
            write_wave_positions([big, small], default_path)
            with open(default_path, encoding="utf-8") as stream:
                self.assertEqual([json.loads(line)["layer"] for line in stream], ["big", "small"])

            with self.assertRaises(ValueError):
                write_wave_positions([small, dict(small)], default_path)

            ordered_path = os.path.join(directory, "ordered.jsonl")
            write_wave_positions([small, big], ordered_path, ordered=True)
            with open(ordered_path, encoding="utf-8") as stream:
                self.assertEqual([json.loads(line)["layer"] for line in stream], ["small", "big"])
            with self.assertRaises(ValueError):
                write_wave_positions([big, small], ordered_path, ordered=True)


class TestTightenedValidation(unittest.TestCase):
    """A2 regression: validator must reject the four dirty-record classes."""

    def setUp(self):
        self.valid = build_wave_positions(
            SYMBOL, [("2026-01-01", 10, 10.2, 9.8, 10),
                     ("2026-01-02", 10, 10.1, 9.9, 10)],
            source_run_id=SOURCE_RUN, run_id=RUN)[0]

    def test_valid_record_passes(self):
        self.assertTrue(validate_wave_position(self.valid))

    def test_rejects_unregistered_core_version(self):
        with self.assertRaises(ValueError):
            validate_wave_position(dict(self.valid, core_rule_version="not-registered"))

    def test_rejects_negative_counts(self):
        for field in ("new_count", "no_new_span", "wave_age", "hl_count",
                      "consolidation_span", "void_count", "transition_span"):
            with self.assertRaises(ValueError):
                validate_wave_position(dict(self.valid, **{field: -1}))

    def test_rejects_alive_without_direction_or_wave(self):
        with self.assertRaises(ValueError):
            validate_wave_position(dict(self.valid, system_state="up_alive",
                                        direction=None, wave_id=None))

    def test_rejects_non_iso_bar_dt(self):
        with self.assertRaises(ValueError):
            validate_wave_position(dict(self.valid, bar_dt="not-a-date"))
        with self.assertRaises(ValueError):
            validate_wave_position(dict(self.valid, bar_dt=""))

    def test_accepts_synthetic_fixture_bar_dt(self):
        self.assertTrue(validate_wave_position(dict(self.valid, bar_dt="2026-004")))
        self.assertTrue(validate_wave_position(dict(self.valid, bar_dt="d07")))


class TestBigDeathGapTransition(unittest.TestCase):
    """A1 regression: after the first big wave, a dead big layer must report
    transition (with old-wave info) until rebirth — never uninitialized."""

    def test_no_uninitialized_after_first_big_wave_and_gap_carries_old_info(self):
        records = build_wave_positions(
            SYMBOL, walk(seed=9, n=500), source_run_id=SOURCE_RUN, run_id=RUN)
        big = [r for r in records if r["layer"] == "big"]
        seen_wave = False
        gap_records = []
        for record in big:
            if record["system_state"] == "uninitialized":
                self.assertFalse(seen_wave, "uninitialized reappears after first big wave")
            else:
                seen_wave = True
                if record["system_state"] == "transition":
                    gap_records.append(record)
        self.assertTrue(gap_records, "expected at least one big death-gap in 500 bars")
        for record in gap_records:
            self.assertEqual(record["direction"], record["old_direction"])
            self.assertIsNotNone(record["old_wave_id"])
            self.assertIsNotNone(record["break_dt"])
            self.assertIsNotNone(record["broken_guard_pivot_id"])
            self.assertIsNone(record["wave_core_state"])


class TestRunMetadataStreamingMinMax(unittest.TestCase):
    """B4/B5 regression: first/last_bar_dt must be the global min/max even when
    the input rows are not globally sorted by date, and symbol blocks may appear
    in any file order (runner emits them sorted)."""

    def test_unsorted_dates_and_symbol_block_order(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        import subprocess
        with tempfile.TemporaryDirectory() as directory:
            input_path = os.path.join(directory, "in.csv")
            with open(input_path, "w", encoding="utf-8", newline="") as stream:
                stream.write("symbol,date,open,high,low,close\n")
                stream.write("B,2024-01-02,10,11,9,10\n")
                stream.write("B,2026-01-02,10,11,9,10\n")
                stream.write("A,2020-01-02,10,11,9,10\n")
                stream.write("A,2025-01-02,10,11,9,10\n")
            output_dir = os.path.join(directory, "run")
            subprocess.run(
                [sys.executable, os.path.join(root, "lab", "build_service_history.py"),
                 input_path, output_dir, "--source-run-id", SOURCE_RUN, "--run-id", RUN],
                check=True, capture_output=True)
            with open(os.path.join(output_dir, "run_metadata.json"), encoding="utf-8") as stream:
                metadata = json.load(stream)
            self.assertEqual(metadata["first_bar_dt"], "2020-01-02")
            self.assertEqual(metadata["last_bar_dt"], "2026-01-02")
            self.assertEqual(metadata["symbol_count"], 2)
            with open(os.path.join(output_dir, "wave_positions.jsonl"), encoding="utf-8") as stream:
                symbols = []
                for line in stream:
                    symbol = json.loads(line)["symbol"]
                    if not symbols or symbols[-1] != symbol:
                        symbols.append(symbol)
            self.assertEqual(symbols, ["A", "B"])


class TestSchemaV11(unittest.TestCase):
    """schema v1.1（2026-12-01 裁决：B1 正名四字段、B3 双候选平铺、rank 注入）。"""

    def test_keys_count_and_old_scalars_removed(self):
        self.assertEqual(len(WAVE_POSITION_KEYS), 57)
        self.assertEqual(len(set(WAVE_POSITION_KEYS)), 57)
        for old in ("active_candidate_guard_pivot_id", "active_candidate_direction"):
            self.assertNotIn(old, WAVE_POSITION_KEYS)
        for new in ("active_guard_pivot_id", "active_guard_price",
                    "progress_extreme_pivot_id", "progress_extreme_price", "candidate_count",
                    "up_candidate_guard_pivot_id", "up_candidate_pivot_price",
                    "up_candidate_gate_price", "up_candidate_void_count",
                    "down_candidate_guard_pivot_id", "down_candidate_pivot_price",
                    "down_candidate_gate_price", "down_candidate_void_count"):
            self.assertIn(new, WAVE_POSITION_KEYS)

    def test_alive_records_carry_active_guard_and_progress_extreme(self):
        records = build_wave_positions(SYMBOL, walk(seed=2, n=600),
                                       source_run_id=SOURCE_RUN, run_id=RUN)
        alive = 0
        for r in records:
            own = ("active_guard_pivot_id", "active_guard_price",
                   "progress_extreme_pivot_id", "progress_extreme_price")
            if r["system_state"] in ("up_alive", "down_alive"):
                alive += 1
                self.assertTrue(all(r[f] is not None for f in own))
                self.assertIsInstance(r["active_guard_price"], int)
                self.assertIsInstance(r["progress_extreme_price"], int)
                layer = r["layer"]
                self.assertEqual(r["active_guard_pivot_id"].split(":")[2], layer)
            else:
                self.assertTrue(all(r[f] is None for f in own))
        self.assertGreater(alive, 0)

    def test_candidates_published_both_ways_and_count_matches(self):
        records = build_wave_positions(SYMBOL, walk(seed=3, n=900),
                                       source_run_id=SOURCE_RUN, run_id=RUN)
        seen = {0: 0, 1: 0, 2: 0}
        for r in records:
            count = r["candidate_count"]
            seen[count] += 1
            up = r["up_candidate_guard_pivot_id"] is not None
            down = r["down_candidate_guard_pivot_id"] is not None
            self.assertEqual(count, int(up) + int(down))
            for prefix, present in (("up", up), ("down", down)):
                for field in CANDIDATE_FIELDS:
                    self.assertEqual(r[prefix + "_candidate_" + field] is not None, present,
                                     (prefix, field, r["bar_dt"]))
            if r["system_state"] in ("up_alive", "down_alive"):
                self.assertEqual(count, 0)
        self.assertGreater(seen[2], 0, "expected dual-candidate bars")
        self.assertGreater(seen[1], 0)

    def test_big_candidates_mirror_small_on_non_alive_big_records(self):
        records = build_wave_positions(SYMBOL, walk(seed=3, n=900),
                                       source_run_id=SOURCE_RUN, run_id=RUN)
        small = {r["bar_dt"]: r for r in records if r["layer"] == "small"}
        keys = ("candidate_count", "up_candidate_guard_pivot_id", "up_candidate_pivot_price",
                "up_candidate_gate_price", "up_candidate_void_count",
                "down_candidate_guard_pivot_id", "down_candidate_pivot_price",
                "down_candidate_gate_price", "down_candidate_void_count")
        non_alive = 0
        for r in records:
            if r["layer"] != "big" or r["system_state"] in ("up_alive", "down_alive"):
                continue
            non_alive += 1
            self.assertEqual(tuple(r[k] for k in keys), tuple(small[r["bar_dt"]][k] for k in keys))
        self.assertGreater(non_alive, 0)

    def test_big_active_guard_is_as_of_bar(self):
        """A3：大层守护点必须按换位记录取「当根」值，不能用波段最终守护价回找。"""
        from malf.core import _px, big_run, big_snaps, small_run_trace, small_waves
        from malf.service import _big_pivot, _big_wave_at
        bars = walk(seed=5, n=700)
        rows = [(b[0], float(b[1]), float(b[2]), float(b[3]), float(b[4])) for b in bars]
        H = [_px(r[2]) for r in rows]
        L = [_px(r[3]) for r in rows]
        ev, _, _ = small_run_trace(rows)
        bigs, alive = big_run(H, L, small_waves(ev))
        waves = bigs + ([alive] if alive is not None else [])
        bs = big_snaps(H, L, bigs, alive)
        born = {e["i"]: e["zone"][0] for e in ev if e["kind"] == "born"}
        records = [r for r in build_wave_positions(SYMBOL, bars, source_run_id=SOURCE_RUN, run_id=RUN)
                   if r["layer"] == "big"]
        checked = 0
        for i, sn in enumerate(bs):
            if sn is None:
                continue
            w = _big_wave_at(waves, i)
            up = w["dir"] == "UP"
            moves = [m for m in w["moves"] if m["i"] <= i]
            if moves:
                m = moves[-1]
                want = (_big_pivot(L if up else H, m["top"][0], m["i"], up), m["g"])
            else:
                first = born[w["b"]]
                want = (first, (L if up else H)[first])
            r = records[i]
            self.assertEqual(int(r["active_guard_pivot_id"].rsplit(":", 1)[-1]), want[0], (i,))
            self.assertEqual(r["active_guard_price"], want[1], (i,))
            ext = _big_pivot(H if up else L, w["b"], i, up)
            self.assertEqual(int(r["progress_extreme_pivot_id"].rsplit(":", 1)[-1]), ext)
            self.assertEqual(r["progress_extreme_price"], (H if up else L)[ext])
            checked += 1
        self.assertGreater(checked, 0)

    def test_validator_rejects_v11_dirty_records(self):
        alive = next(r for r in build_wave_positions(
            SYMBOL, walk(seed=2, n=300), source_run_id=SOURCE_RUN, run_id=RUN)
            if r["system_state"] == "up_alive")
        self.assertTrue(validate_wave_position(alive))
        with self.assertRaises(ValueError):
            validate_wave_position(dict(alive, candidate_count=1))
        with self.assertRaises(ValueError):
            validate_wave_position(dict(alive, active_guard_price=None))
        with self.assertRaises(ValueError):
            validate_wave_position(dict(alive, active_guard_price=-5))
        with self.assertRaises(ValueError):
            validate_wave_position(dict(alive, update_rank=1.5))
        with self.assertRaises(ValueError):
            validate_wave_position(dict(alive, up_candidate_guard_pivot_id="x"))
        idle = build_wave_positions(
            SYMBOL, [("2026-01-01", 10, 10.2, 9.8, 10)], source_run_id=SOURCE_RUN, run_id=RUN)[0]
        with self.assertRaises(ValueError):
            validate_wave_position(dict(idle, active_guard_pivot_id="x", active_guard_price=1,
                                        progress_extreme_pivot_id="y", progress_extreme_price=1))
        with self.assertRaises(ValueError):
            validate_wave_position(dict(idle, candidate_count=3))


def _pool_waves():
    waves = []
    for k in range(80):
        waves.append(dict(dir="UP" if k % 2 else "DN", dd="2026-%03d" % (k + 1),
                          final_span=k % 7, n=1 + k % 9, cnt=1 + k % 5))
    return waves


class TestRankInjection(unittest.TestCase):
    """rank 注入：ExpandingPool.seek 与逐日推进等价；4.3.3 时点纪律（截断重放）；池不足 30 为 None。"""

    def test_seek_equals_incremental_advance(self):
        from malf.percentile import ExpandingPool
        waves = _pool_waves()
        dates = ["2026-010", "2026-040", "2026-075", "2026-020", "2026-099"]
        pool = ExpandingPool(waves)
        for date in dates:
            pool.seek(date)
            fresh = ExpandingPool([w for w in waves if w["dd"] <= date])
            for d in ("UP", "DN"):
                self.assertEqual(pool.before(date, d), fresh.before("2026-999", d), (date, d))

    def test_pool_below_min_is_none(self):
        from malf.percentile import ExpandingPool, pct
        few = [w for w in _pool_waves() if w["dir"] == "UP"][:29]
        pool = ExpandingPool(few)
        n, span = pool.before("2026-999", "UP")
        self.assertEqual(len(n), 29)
        self.assertIsNone(pct(n, 3))
        big = ExpandingPool(few, "cnt")
        cn, _ = big.before("2026-999", "UP")
        self.assertIsNone(pct(cn, 2))
        enough = [w for w in _pool_waves() if w["dir"] == "UP"][:30]
        self.assertIsNotNone(pct(ExpandingPool(enough).before("2026-999", "UP")[0], 3))

    def _records_with_pool(self, bars_by_symbol, target):
        dead = dict(small=[], big=[])
        for symbol, bars in bars_by_symbol.items():
            part = collect_dead_waves(symbol, bars)
            dead["small"].extend(part["small"])
            dead["big"].extend(part["big"])
        pools = build_rank_pools(dead)
        return build_wave_positions(target, bars_by_symbol[target], source_run_id=SOURCE_RUN,
                                    run_id=RUN, rank_pools=pools), pools

    def test_truncation_replay_ranks_identical(self):
        symbols = {"A": 21, "B": 22, "C": 23, "D": 24}
        bars = {s: [(("2026-%03d" % (i + 1)),) + b[1:]
                    for i, b in enumerate(walk(seed=seed, n=600))] for s, seed in symbols.items()}
        full, _ = self._records_with_pool(bars, "A")
        cut = 400
        truncated_bars = {s: b[:cut] for s, b in bars.items()}
        part, _ = self._records_with_pool(truncated_bars, "A")
        full_by_date = {(r["bar_dt"], r["layer"]): r for r in full}
        filled = 0
        for r in part:
            f = full_by_date[(r["bar_dt"], r["layer"])]
            self.assertEqual((r["update_rank"], r["stagnation_rank"]),
                             (f["update_rank"], f["stagnation_rank"]), r["bar_dt"])
            self.assertEqual(r["new_count"], f["new_count"])
            if r["update_rank"] is not None:
                filled += 1
        self.assertGreater(filled, 0, "expected some non-null ranks")

    def test_rank_matches_independent_4333_formula(self):
        from malf.core import small_run, small_waves
        from malf.percentile import pct
        bars = walk(seed=11, n=900)
        universe = {"X": bars, "Y": walk(seed=12, n=900), "Z": walk(seed=13, n=900)}
        records, _ = self._records_with_pool(universe, "X")
        dead = []
        for s_bars in universe.values():
            rows = [(b[0], float(b[1]), float(b[2]), float(b[3]), float(b[4])) for b in s_bars]
            dead += [dict(w, dd=rows[w["d"]][0]) for w in small_waves(small_run(rows)[0]) if w["d"] is not None]
        checked = 0
        for r in records:
            if r["layer"] != "small" or r["system_state"] not in ("up_alive", "down_alive"):
                continue
            d = "UP" if r["system_state"] == "up_alive" else "DN"
            pool = [w for w in dead if w["dir"] == d and w["dd"] <= r["bar_dt"]]
            want_n = pct(sorted(w["n"] for w in pool), r["new_count"])
            want_s = pct(sorted(w["final_span"] for w in pool), r["no_new_span"])
            self.assertEqual((r["update_rank"], r["stagnation_rank"]), (want_n, want_s), r["bar_dt"])
            checked += 1
        self.assertGreater(checked, 100)

    def test_runner_injects_rank_and_records_metadata(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        import subprocess
        with tempfile.TemporaryDirectory() as directory:
            input_path = os.path.join(directory, "in.csv")
            with open(input_path, "w", encoding="utf-8", newline="") as stream:
                stream.write("symbol,date,open,high,low,close\n")
                for seed, s in enumerate(("A", "B", "C", "D", "E", "F")):
                    for b in walk(seed=seed + 3, n=600):
                        stream.write("%s,%s,%r,%r,%r,%r\n" % ((s,) + tuple(b)))
            for extra_args, want in (([], True), (["--no-rank"], False)):
                output_dir = os.path.join(directory, "run%d" % len(extra_args))
                subprocess.run(
                    [sys.executable, os.path.join(root, "lab", "build_service_history.py"),
                     input_path, output_dir, "--source-run-id", SOURCE_RUN, "--run-id", RUN] + extra_args,
                    check=True, capture_output=True)
                with open(os.path.join(output_dir, "run_metadata.json"), encoding="utf-8") as stream:
                    metadata = json.load(stream)
                self.assertEqual(metadata["rank_injected"], want)
                self.assertEqual(metadata["schema_version"], "wave-position-v1.1")
                with open(os.path.join(output_dir, "wave_positions.jsonl"), encoding="utf-8") as stream:
                    ranks = [json.loads(line)["update_rank"] for line in stream]
                if want:
                    self.assertTrue(any(v is not None for v in ranks))
                else:
                    self.assertTrue(all(v is None for v in ranks))


if __name__ == "__main__":
    unittest.main()
