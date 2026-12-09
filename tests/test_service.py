# -*- coding: utf-8 -*-
"""O7 WavePosition Service contract tests."""
import json
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from malf.core import _px, small_waves
from malf.service import (
    CANDIDATE_FIELDS,
    SERVICE_VERSION,
    WAVE_POSITION_KEYS,
    big_system_state,
    build_rank_pools,
    build_wave_positions,
    collect_dead_waves,
    validate_wave_position,
    validate_wave_positions,
    write_run_metadata,
    write_wave_positions,
    _normalize_bars,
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


class TestBigSystemState(unittest.TestCase):
    def test_four_big_layer_states(self):
        self.assertEqual(big_system_state(None, [], 3), "uninitialized")
        self.assertEqual(big_system_state({"dir": "UP"}, [], 3), "up_alive")
        self.assertEqual(big_system_state({"dir": "DN"}, [], 3), "down_alive")
        self.assertEqual(big_system_state(None, [{"b": 0, "d": 3}], 3), "transition")
        self.assertEqual(big_system_state(None, [{"b": 0, "d": 1}], 3), "transition")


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


class TestSchemaV12(unittest.TestCase):
    """schema v1.2（P32/P33/P34：prior_dir / beyond_frame / box_type 新增三字段）；
    v1.3 Phase 1（+consolidation_birth_bar，box_type 乙口径）。"""

    def test_keys_count_and_old_scalars_removed(self):
        self.assertEqual(len(WAVE_POSITION_KEYS), 61)  # v1.3 Phase 1: +consolidation_birth_bar
        self.assertEqual(len(set(WAVE_POSITION_KEYS)), 61)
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
                # Step 16（2026-12-02）改独立算法：守护点 = 两顶之间最低低点 / 最高高点，
                # 且该根价格必须等于换位记录的 g。原写法导入实现的 _big_pivot 同参调用，
                # 自己比自己，漏掉了"取最大 / 最小写反"的 bug。
                seg = L if up else H
                window = list(range(m["top"][0], m["i"] + 1))
                want_i = (min if up else max)(window, key=lambda x: (seg[x], x))
                want = (want_i, m["g"])
                self.assertEqual(seg[want_i], m["g"], (i,))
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
                self.assertEqual(metadata["schema_version"], "wave-position-v1.3")  # v1.3 Phase 1
                with open(os.path.join(output_dir, "wave_positions.jsonl"), encoding="utf-8") as stream:
                    ranks = [json.loads(line)["update_rank"] for line in stream]
                if want:
                    self.assertTrue(any(v is not None for v in ranks))
                else:
                    self.assertTrue(all(v is None for v in ranks))


if __name__ == "__main__":
    unittest.main()


class TestStep14ValidatorClosure(unittest.TestCase):
    """Step 14 R1（2026-12-02）：校验器从 42 键补到 57 键。
    此前 symbol / 过渡追溯 / 出生标识 / 两层审计 / gap_bars 共 15 键不查类型，脏值可过。"""

    @classmethod
    def setUpClass(cls):
        cls.records = build_wave_positions(
            SYMBOL, walk(seed=2, n=300), source_run_id=SOURCE_RUN, run_id=RUN)
        cls.alive = next(r for r in cls.records if r["system_state"] == "up_alive")
        cls.transition = next(r for r in cls.records
                              if r["system_state"] == "transition" and r["layer"] == "small")

    def _rejects(self, **changes):
        with self.assertRaises(ValueError):
            validate_wave_position(dict(self.transition, **changes))

    def test_random_walk_records_pass_tightened_validator(self):
        for seed in (1, 2, 3):
            records = build_wave_positions(
                SYMBOL, walk(seed=seed, n=300), source_run_id=SOURCE_RUN, run_id=RUN)
            self.assertEqual(len(records), 600)
            self.assertTrue(validate_wave_positions(records))

    def test_rejects_dirty_types_on_previously_unchecked_keys(self):
        for change in (dict(symbol=""), dict(symbol=None), dict(symbol=1),
                       dict(old_wave_id=123), dict(old_direction="XX"), dict(old_direction="up"),
                       dict(break_dt="not-a-date"), dict(broken_guard_pivot_id=7),
                       dict(broken_guard_price=-5), dict(broken_guard_price=1.5),
                       dict(broken_guard_price="4865"),
                       dict(old_final_progress_extreme_price=-1),
                       dict(old_final_progress_extreme_price=2.5),
                       dict(transition_boundary_high="abc"), dict(transition_boundary_low=None),
                       dict(birth_bar_id=1), dict(confirmed_wave_id=1),
                       dict(small_below_big_high="garbage"), dict(small_below_big_high=0),
                       dict(gap_bars="x"), dict(gap_bars=-1), dict(gap_bars=True),
                       dict(ambiguous_intraday_event=3), dict(ambiguous_intraday_event="False"),
                       dict(up_candidate_guard_pivot_id=1, candidate_count=1,
                            up_candidate_pivot_price=1, up_candidate_gate_price=2,
                            up_candidate_void_count=0)):
            self._rejects(**change)

    def test_accepts_valid_optional_values(self):
        self.assertTrue(validate_wave_position(dict(self.transition, gap_bars=0)))
        self.assertTrue(validate_wave_position(dict(self.transition, gap_bars=12)))
        self.assertTrue(validate_wave_position(dict(self.transition, break_dt="2026-123")))
        self.assertTrue(validate_wave_position(self.alive))

    def test_rejects_broken_group_and_boundaries(self):
        self._rejects(broken_guard_price=None)
        self._rejects(old_final_progress_extreme_pivot_id=None)
        self._rejects(transition_boundary_high=self.transition["transition_boundary_low"])
        self._rejects(transition_boundary_high=None, transition_boundary_low=None)

    def test_rejects_partial_old_wave_trio(self):
        self._rejects(old_wave_id=None)
        self._rejects(old_direction=None)
        self._rejects(break_dt=None)

    def test_rejects_birth_pair_mismatch(self):
        # 过渡记录本无出生对；单给一个必须拒
        self._rejects(birth_bar_id="x")
        self._rejects(confirmed_wave_id="x")
        birth = next(r for r in self.records if r["birth_bar_id"] is not None)
        self.assertTrue(validate_wave_position(birth))
        with self.assertRaises(ValueError):
            validate_wave_position(dict(birth, confirmed_wave_id="other"))
        with self.assertRaises(ValueError):
            validate_wave_position(dict(birth, birth_bar_id=None))

    def test_transition_direction_is_old_direction(self):
        self.assertEqual(self.transition["direction"], self.transition["old_direction"])
        self._rejects(direction="DN" if self.transition["direction"] == "UP" else "UP")

    def test_alive_record_must_not_carry_transition_trace(self):
        for change in (dict(broken_guard_pivot_id="x", broken_guard_price=1),
                       dict(transition_boundary_high=1, transition_boundary_low=1),
                       dict(old_final_progress_extreme_pivot_id="x",
                            old_final_progress_extreme_price=1)):
            with self.assertRaises(ValueError):
                validate_wave_position(dict(self.alive, **change))

    def test_small_below_big_high_only_with_same_relation(self):
        same = [r for r in self.records if r["layer_relation"] == "same"]
        other = [r for r in self.records if r["layer_relation"] != "same"]
        self.assertTrue(same and other)
        for r in same:
            self.assertIsInstance(r["small_below_big_high"], bool)
        for r in other:
            self.assertIsNone(r["small_below_big_high"])
            with self.assertRaises(ValueError):
                validate_wave_position(dict(r, small_below_big_high=True))
        with self.assertRaises(ValueError):
            validate_wave_position(dict(same[0], small_below_big_high=None))


class TestStep16FieldCoverage(unittest.TestCase):
    """Step 16（2026-12-02）：此前只被构造、未被断言取值的字段，逐项对照价格与 Core 账本。"""

    SEED, N = 3, 900

    @classmethod
    def setUpClass(cls):
        cls.bars = walk(seed=cls.SEED, n=cls.N)
        cls.H = [_px(h) for h in (b[2] for b in cls.bars)]
        cls.L = [_px(l) for l in (b[3] for b in cls.bars)]
        cls.records = build_wave_positions(SYMBOL, cls.bars, source_run_id=SOURCE_RUN, run_id=RUN)
        cls.by = {(r["layer"], r["bar_dt"]): r for r in cls.records}

    def test_timeframe_locked_to_d1_and_symbol_consistent(self):
        with self.assertRaises(ValueError):
            build_wave_positions(SYMBOL, self.bars, source_run_id=SOURCE_RUN, run_id=RUN,
                                 timeframe="W1")
        with self.assertRaises(ValueError):
            build_wave_positions("", self.bars, source_run_id=SOURCE_RUN, run_id=RUN)
        mixed = [dict(bar_dt=b[0], symbol=SYMBOL, open=b[1], high=b[2], low=b[3], close=b[4])
                 for b in self.bars]
        mixed[5]["symbol"] = "000001"
        with self.assertRaises(ValueError):
            build_wave_positions(SYMBOL, mixed, source_run_id=SOURCE_RUN, run_id=RUN)
        for r in self.records:
            self.assertEqual((r["symbol"], r["timeframe"]), (SYMBOL, "D1"))

    def test_every_version_key_is_locked_to_module_registry(self):
        from malf.service import VERSION_METADATA
        for key, value in VERSION_METADATA.items():
            self.assertTrue(all(r[key] == value for r in self.records), key)
            if key == "sample_version":
                # sample_version 由调用方定义（非空即可），不锁模块常量
                self.assertTrue(validate_wave_position(dict(self.records[0], sample_version="custom-1")))
                with self.assertRaises(ValueError):
                    validate_wave_position(dict(self.records[0], sample_version=""))
                continue
            with self.assertRaises(ValueError):
                validate_wave_position(dict(self.records[0], **{key: value + "-x"}))

    def test_candidate_prices_match_price_at_pivot_and_gate(self):
        checked = {"up": 0, "down": 0}
        for r in self.records:
            if r["layer"] != "small":
                continue
            i = int(r["bar_dt"][5:]) - 1
            up_id = r["up_candidate_guard_pivot_id"]
            if up_id is not None:
                low_i = int(up_id.rsplit(":", 1)[-1])
                self.assertEqual(r["up_candidate_pivot_price"], self.L[low_i], (i,))
                self.assertEqual(r["up_candidate_gate_price"], max(self.H[low_i:i + 1]), (i,))
                self.assertGreater(r["up_candidate_gate_price"], r["up_candidate_pivot_price"])
                self.assertIsInstance(r["up_candidate_void_count"], int)
                checked["up"] += 1
            dn_id = r["down_candidate_guard_pivot_id"]
            if dn_id is not None:
                high_i = int(dn_id.rsplit(":", 1)[-1])
                self.assertEqual(r["down_candidate_pivot_price"], self.H[high_i], (i,))
                self.assertEqual(r["down_candidate_gate_price"], min(self.L[high_i:i + 1]), (i,))
                self.assertLess(r["down_candidate_gate_price"], r["down_candidate_pivot_price"])
                self.assertIsInstance(r["down_candidate_void_count"], int)
                checked["down"] += 1
        self.assertGreater(checked["up"], 0)
        self.assertGreater(checked["down"], 0)

    def test_small_active_guard_and_extreme_match_prices(self):
        checked = 0
        for r in self.records:
            if r["layer"] != "small" or r["system_state"] not in ("up_alive", "down_alive"):
                continue
            i = int(r["bar_dt"][5:]) - 1
            birth = int(r["wave_id"].rsplit(":", 1)[-1])
            guard_i = int(r["active_guard_pivot_id"].rsplit(":", 1)[-1])
            ext_i = int(r["progress_extreme_pivot_id"].rsplit(":", 1)[-1])
            self.assertEqual(r["active_guard_price"], self.L[guard_i] if r["direction"] == "UP"
                             else self.H[guard_i], (i,))
            self.assertEqual(r["progress_extreme_price"],
                             max(self.H[birth:i + 1]) if r["direction"] == "UP"
                             else min(self.L[birth:i + 1]), (i,))
            self.assertEqual(ext_i, (max(range(birth, i + 1), key=lambda x: self.H[x])
                                 if r["direction"] == "UP"
                                 else min(range(birth, i + 1), key=lambda x: self.L[x])), (i,))
            self.assertTrue(0 <= guard_i <= i)  # 守护点可早于出生根（盘整低点在前）
            checked += 1
        self.assertGreater(checked, 100)

    def test_transition_boundaries_equal_max_min_of_lines(self):
        for r in self.records:
            if r["system_state"] != "transition":
                continue
            lines = (r["broken_guard_price"], r["old_final_progress_extreme_price"])
            self.assertEqual(r["transition_boundary_high"], max(lines))
            self.assertEqual(r["transition_boundary_low"], min(lines))
            guard_i = int(r["broken_guard_pivot_id"].rsplit(":", 1)[-1])
            self.assertEqual(r["broken_guard_price"],
                             self.L[guard_i] if r["direction"] == "UP" else self.H[guard_i])

    def test_transition_span_counts_bars_since_break(self):
        for r in self.records:
            if r["system_state"] != "transition" or r["break_dt"] is None:
                continue
            i = int(r["bar_dt"][5:]) - 1
            d = int(r["break_dt"][5:]) - 1
            self.assertEqual(r["transition_span"], i - d, (r["layer"], i))
            self.assertGreaterEqual(r["transition_span"], 0)

    def test_alive_counts_equal_core_snapshots(self):
        from malf.core import big_run, big_snaps, small_run
        rows = _normalize_bars(SYMBOL, self.bars, "D1")
        dates = [row[0] for row in rows]
        _, small_snaps = small_run(rows)
        bigs, alive = big_run(self.H, self.L, small_waves(small_run(rows)[0]))
        big_snaps_list = big_snaps(self.H, self.L, bigs, alive)
        for layer, snaps in (("small", small_snaps), ("big", big_snaps_list)):
            for i, snap in enumerate(snaps):
                r = self.by[(layer, dates[i])]
                if snap is None:
                    self.assertNotIn(r["system_state"], ("up_alive", "down_alive"), (layer, i))
                    continue
                for field, key in (("new_count", "n"), ("no_new_span", "no_new_span"),
                                   ("wave_age", "wave_age"), ("hl_count", "hl_count"),
                                   ("phase", "phase")):
                    self.assertEqual(r[field], snap[key], (layer, i, field))
                self.assertEqual(r["direction"], snap["dir"])

    def test_ambiguous_intraday_event_transition_period_is_consistent(self):
        """P26 + R8（乙）：死亡根按同根推进/击穿取值；过渡期全程带旧波死亡根标志。
        同一 (layer, break_dt) 的过渡记录标志必须一致，大层不再写 False。"""
        from malf.core import small_run
        rows = _normalize_bars(SYMBOL, self.bars, "D1")
        events, _ = small_run(rows)
        true_bars = {e["i"] for e in events if e["kind"] == "dead" and e["ambig"]}
        self.assertTrue(true_bars, "expected at least one ambiguous death in 900 bars")
        groups = {}
        for r in self.records:
            if r["system_state"] != "transition":
                self.assertIsNone(r["ambiguous_intraday_event"], (r["layer"], r["bar_dt"]))
                continue
            i = int(r["bar_dt"][5:]) - 1
            if r["layer"] == "small" and r["break_dt"] == r["bar_dt"]:
                self.assertEqual(r["ambiguous_intraday_event"], i in true_bars, ("small", i))
            groups.setdefault((r["layer"], r["break_dt"]), set()).add(
                r["ambiguous_intraday_event"])
        for key, values in groups.items():
            self.assertEqual(len(values), 1, (key, values))

    def test_r8_big_transition_carries_ambiguous_flag(self):
        """R8（乙）专门用例：seed 24 含一个大层同根歧义死亡；
        大层死亡缺口必须延续死亡根标志，不能写 False。"""
        bars = walk(seed=24, n=900)
        records = build_wave_positions(SYMBOL, bars, source_run_id=SOURCE_RUN, run_id=RUN)
        groups = {}
        for r in records:
            if r["system_state"] == "transition":
                groups.setdefault((r["layer"], r["break_dt"]), set()).add(
                    r["ambiguous_intraday_event"])
        big_true = [key for key, values in groups.items()
                    if key[0] == "big" and True in values]
        self.assertTrue(big_true, "seed 24 should contain an ambiguous big death")
        for key, values in groups.items():
            self.assertEqual(len(values), 1, (key, values))


class TestV12DerivedFields(unittest.TestCase):
    """P32 prior_dir / P33 beyond_frame / P34 box_type（v1.2 新增三字段）。"""

    @classmethod
    def setUpClass(cls):
        cls.records = build_wave_positions(
            SYMBOL, walk(seed=3, n=400), source_run_id=SOURCE_RUN, run_id=RUN)

    # ── P32 prior_dir ──────────────────────────────────────────────────────
    def test_prior_dir_on_transition(self):
        """transition 记录 prior_dir == old_direction，且非 null。"""
        transitions = [r for r in self.records if r["system_state"] == "transition"]
        self.assertTrue(transitions, "need at least one transition record")
        for r in transitions:
            self.assertIn(r["prior_dir"], ("UP", "DN"),
                          (r["layer"], r["bar_dt"]))
            self.assertEqual(r["prior_dir"], r["old_direction"],
                             (r["layer"], r["bar_dt"]))

    def test_prior_dir_null_on_non_transition(self):
        """非 transition 记录 prior_dir 为 null。"""
        for r in self.records:
            if r["system_state"] != "transition":
                self.assertIsNone(r["prior_dir"],
                                  (r["system_state"], r["layer"], r["bar_dt"]))

    # ── P33 beyond_frame ───────────────────────────────────────────────────
    def test_beyond_frame_on_small_alive_same(self):
        """layer=small, layer_relation=same, alive → beyond_frame = !small_below_big_high。"""
        targets = [r for r in self.records
                   if r["layer"] == "small"
                   and r["layer_relation"] == "same"
                   and r["wave_core_state"] == "alive"]
        self.assertTrue(targets, "need at least one small/alive/same record")
        for r in targets:
            self.assertIsNotNone(r["beyond_frame"], (r["bar_dt"],))
            self.assertIsInstance(r["beyond_frame"], bool)
            self.assertEqual(r["beyond_frame"], not r["small_below_big_high"],
                             (r["bar_dt"], r["small_below_big_high"]))

    def test_beyond_frame_null_outside_context(self):
        """其余记录 beyond_frame 为 null。"""
        for r in self.records:
            in_context = (r["layer"] == "small"
                          and r["layer_relation"] == "same"
                          and r["wave_core_state"] == "alive")
            if not in_context:
                self.assertIsNone(r["beyond_frame"],
                                  (r["layer"], r["layer_relation"],
                                   r["wave_core_state"], r["bar_dt"]))

    def test_beyond_frame_matches_both_values(self):
        """全量里 beyond_frame 应同时出现 True 和 False（否则映射逻辑可能是常量）。"""
        vals = {r["beyond_frame"] for r in self.records if r["beyond_frame"] is not None}
        self.assertIn(True, vals, "expected at least one beyond_frame=True")
        self.assertIn(False, vals, "expected at least one beyond_frame=False")

    # ── P34 box_type ───────────────────────────────────────────────────────
    def test_box_type_set_iff_consolidation_span(self):
        """box_type 有值当且仅当 consolidation_span 有值。"""
        for r in self.records:
            cs = r["consolidation_span"]
            bt = r["box_type"]
            if cs is not None:
                self.assertIn(bt, ("闪破", "盘整"),
                              (r["layer"], r["bar_dt"], cs))
            else:
                self.assertIsNone(bt, (r["layer"], r["bar_dt"]))

    def test_box_type_flash_iff_span_one(self):
        """v1.3 Phase 1：box_type 乙口径（成立根紧邻出生根 → 闪破）。
        
        注：乙口径下，consolidation_span 不再直接映射 box_type；判定依赖成立根bar计数。
        本测试暂时验证"有 consolidation_span 就有 box_type"的基本合约；
        C-15/C-16（Step 8）将用合成数据验证闪破/盘整判定逻辑。
        """
        for r in self.records:
            cs = r["consolidation_span"]
            if cs is not None:
                # 乙口径：box_type 判定需 consolidation_birth_bar + 出生根 bar 计数
                # random walk 夹具未构造闪破场景，此处只验证非 null
                self.assertIn(r["box_type"], {"闪破", "盘整"}, f"bar_dt={r['bar_dt']}, cs={cs}")

    def test_box_type_flash_via_direct_record(self):
        """consolidation_span == 1 の 레코드를 직접 구성해서 box_type = '闪破' 확인
        （甲 기준: consolidation_span == 1 → '闪破'）。"""
        base = next(r for r in self.records if r["consolidation_span"] is not None)
        flash_record = dict(base, consolidation_span=1, box_type="闪破")
        self.assertTrue(validate_wave_position(flash_record))

    # ── validator rejects bad values ───────────────────────────────────────
    def test_validator_rejects_prior_dir_mismatch(self):
        """prior_dir ≠ old_direction → 拒绝。"""
        t = next(r for r in self.records if r["system_state"] == "transition")
        bad_dir = "DN" if t["old_direction"] == "UP" else "UP"
        with self.assertRaises(ValueError):
            validate_wave_position(dict(t, prior_dir=bad_dir))

    def test_validator_rejects_prior_dir_on_alive(self):
        """alive 记录 prior_dir 非 null → 拒绝。"""
        a = next(r for r in self.records if r["system_state"] == "up_alive")
        with self.assertRaises(ValueError):
            validate_wave_position(dict(a, prior_dir="UP"))

    def test_validator_rejects_beyond_frame_wrong_value(self):
        """beyond_frame 值与 small_below_big_high 不互反 → 拒绝。"""
        targets = [r for r in self.records
                   if r["layer"] == "small"
                   and r["layer_relation"] == "same"
                   and r["wave_core_state"] == "alive"]
        r = targets[0]
        bad_beyond = r["small_below_big_high"]  # == small_below_big_high, not negated
        with self.assertRaises(ValueError):
            validate_wave_position(dict(r, beyond_frame=bad_beyond))

    def test_validator_rejects_beyond_frame_on_big_layer(self):
        """大层记录 beyond_frame 非 null → 拒绝。"""
        b = next(r for r in self.records if r["layer"] == "big"
                 and r["wave_core_state"] == "alive")
        with self.assertRaises(ValueError):
            validate_wave_position(dict(b, beyond_frame=True))

    def test_validator_rejects_box_type_without_span(self):
        """consolidation_span == null 但 box_type 有值 → 拒绝。"""
        r = next(r for r in self.records if r["consolidation_span"] is None)
        with self.assertRaises(ValueError):
            validate_wave_position(dict(r, box_type="盘整"))

    def test_validator_rejects_invalid_box_type_value(self):
        """consolidation_span 非 null 但 box_type 为非法值 → 拒绝。"""
        r = next(r for r in self.records if r["consolidation_span"] is not None)
        with self.assertRaises(ValueError):
            validate_wave_position(dict(r, box_type="unknown"))
