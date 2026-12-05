# -*- coding: utf-8 -*-
"""E-1 快照等价性：整跑 vs 前缀快照 + 续算（逐字段/逐字节同口径）。

关联：docs/04-设计/15-E1引擎状态快照设计-2026-12-05.md §六；TASK-LOG（E-1）。
覆盖：
- 合成序列随机切分（含 JSON 往返、盘上原子写/读）
- 边界切点：出生根 / 死亡根 / 守护确认根 / 活波段跨边界 / 只多 1 根
- 版本不符、边界日期不符 → 明确抛错（调用方回退整只回放）
- 真实标的快速抽查（数据文件存在时；完整 10 只 × 12 切点见 lab/e1_equiv_check.py）
"""
import json
import os
import random
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf import snapshot as snapshot_mod
from malf.core import small_run_trace
from malf.service import build_wave_positions, build_wave_positions_resume

CSV = os.path.join(ROOT, "data", "raw", "history", "bars_all_history.csv")


def synth_bars(n, seed):
    """确定性日线（标签 dNNN，与 golden fixture 同格式）。"""
    rng = random.Random(seed)
    price = 10.0
    rows = []
    for i in range(n):
        drift = rng.choice((-1.0, -0.4, 0.0, 0.4, 1.0))
        close = max(1.0, price + drift + rng.uniform(-0.2, 0.2))
        high = max(price, close) + rng.uniform(0.0, 0.35)
        low = min(price, close) - rng.uniform(0.0, 0.35)
        rows.append(("d%04d" % i, price, high, low, close))
        price = close
    return rows


def dump(records):
    return [json.dumps(r, sort_keys=True, ensure_ascii=False) for r in records]


def norm_snapshot(snapshot):
    """快照内部小波段下标随截断列表重编号（设计上不进入读数），比较时归一。"""
    data = json.loads(json.dumps(snapshot))
    data.pop("versions", None)
    data["sw"]["k"] = 0
    data["big"]["k"] = 0
    waves = []
    if data["big"]["big"] is not None:
        waves.append(data["big"]["big"])
    waves.extend(data["bigctx"]["dead_tail"])
    for wave in waves:
        wave["sw"] = []
    return json.dumps(data, sort_keys=True)


class TestSnapshotEquivalence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.series = [synth_bars(700, seed) for seed in (1, 2, 3)]

    def _check(self, bars, cut, label=""):
        full, snap_full = build_wave_positions(
            "T.SH", bars, source_run_id="eq", run_id="eq", collect_snapshot=True)
        prefix = bars[:cut]
        _, snap_cut = build_wave_positions(
            "T.SH", prefix, source_run_id="eq", run_id="eq", collect_snapshot=True)
        self.assertEqual(snap_cut["bar_count"], cut)
        self.assertEqual(snap_cut["last_bar_dt"], prefix[-1][0])
        # 走一次 JSON 往返（生产路径是磁盘 JSON）。
        snap_cut = json.loads(json.dumps(snap_cut))
        new, snap_new = build_wave_positions_resume(
            "T.SH", bars, snap_cut, source_run_id="eq", run_id="eq")
        self.assertEqual(dump(new), dump(full[2 * cut:]),
                         "records differ at cut=%d %s" % (cut, label))
        self.assertEqual(norm_snapshot(snap_new), norm_snapshot(snap_full),
                         "snapshot state differs at cut=%d %s" % (cut, label))
        return full, snap_cut

    def test_random_splits(self):
        for bars in self.series:
            rng = random.Random(len(bars))
            n = len(bars)
            cuts = sorted(rng.sample(range(2, n), 6))
            for cut in cuts:
                self._check(bars, cut, "random")

    def test_event_boundary_cuts(self):
        for bars in self.series:
            events, _, _ = small_run_trace(bars)
            picks = set()
            for kind in ("born", "dead", "guard"):
                hit = next((e for e in events if e["kind"] == kind), None)
                if hit is not None:
                    picks.add(hit["i"])
                    picks.add(hit["i"] + 1)
            for cut in sorted(picks):
                if 2 <= cut < len(bars):
                    self._check(bars, cut, "event")

    def test_one_bar_suffix(self):
        bars = self.series[0]
        self._check(bars, len(bars) - 1, "one-bar")

    def test_disk_round_trip(self):
        bars = self.series[1]
        cut = len(bars) // 2
        full, snap_full = build_wave_positions(
            "T.SH", bars, source_run_id="eq", run_id="eq", collect_snapshot=True)
        prefix = bars[:cut]
        _, snap_cut = build_wave_positions(
            "T.SH", prefix, source_run_id="eq", run_id="eq", collect_snapshot=True)
        with tempfile.TemporaryDirectory() as directory:
            snapshot_mod.write_snapshot(directory, snap_cut)
            loaded = snapshot_mod.load_snapshot(directory, "T.SH")
            new, snap_new = build_wave_positions_resume(
                "T.SH", bars, loaded, source_run_id="eq", run_id="eq")
            snapshot_mod.write_snapshot(directory, snap_new)
            snapshot_mod.write_manifest(
                directory, {"T.SH": dict(bar_count=snap_new["bar_count"],
                                         last_bar_dt=snap_new["last_bar_dt"])},
                run_id="eq")
            manifest = snapshot_mod.read_manifest(directory)
            self.assertEqual(manifest["snapshot_count"], 1)
            self.assertEqual(manifest["symbols"]["T.SH"]["bar_count"], len(bars))
        self.assertEqual(dump(new), dump(full[2 * cut:]))

    def test_version_mismatch_raises(self):
        bars = self.series[0]
        cut = len(bars) // 2
        _, snap_cut = build_wave_positions(
            "T.SH", bars[:cut], source_run_id="eq", run_id="eq", collect_snapshot=True)
        snap_cut["versions"]["core_rule_version"] = "malf-core-v0"
        with self.assertRaises(ValueError):
            build_wave_positions_resume(
                "T.SH", bars, snap_cut, source_run_id="eq", run_id="eq")

    def test_boundary_mismatch_raises(self):
        bars = self.series[0]
        cut = len(bars) // 2
        _, snap_cut = build_wave_positions(
            "T.SH", bars[:cut], source_run_id="eq", run_id="eq", collect_snapshot=True)
        snap_cut["last_bar_dt"] = "d9999"
        with self.assertRaises(ValueError):
            build_wave_positions_resume(
                "T.SH", bars, snap_cut, source_run_id="eq", run_id="eq")

    def test_no_new_bars_raises(self):
        bars = self.series[0]
        cut = len(bars) // 2
        _, snap_cut = build_wave_positions(
            "T.SH", bars[:cut], source_run_id="eq", run_id="eq", collect_snapshot=True)
        with self.assertRaises(ValueError):
            build_wave_positions_resume(
                "T.SH", bars[:cut], snap_cut, source_run_id="eq", run_id="eq")


def read_symbol_bars(path, symbol):
    with open(path, "rb") as stream:
        stream.readline()
        while True:
            pos = stream.tell()
            line = stream.readline()
            if not line:
                break
            if line.split(b",", 1)[0].decode("utf-8") == symbol:
                stream.seek(pos)
                rows = []
                while True:
                    pos = stream.tell()
                    line = stream.readline()
                    if not line or line.split(b",", 1)[0].decode("utf-8") != symbol:
                        break
                    fields = line.decode("utf-8").rstrip("\r\n").split(",")
                    rows.append((fields[1], float(fields[2]), float(fields[3]),
                                 float(fields[4]), float(fields[5])))
                return rows
    raise KeyError(symbol)


@unittest.skipUnless(os.path.exists(CSV), "全历史 CSV 不存在，跳过真实数据抽查")
class TestSnapshotRealData(unittest.TestCase):
    """快速抽查；完整 10 只 × 12 切点证据见 lab/e1_equiv_check.py。"""

    SYMBOLS = ("603381.SH", "300873", "920000.BJ")

    def test_real_symbols(self):
        for symbol in self.SYMBOLS:
            bars = read_symbol_bars(CSV, symbol)
            n = len(bars)
            full, snap_full = build_wave_positions(
                symbol, bars, source_run_id="eq", run_id="eq", collect_snapshot=True)
            for cut in (n // 3, n // 2, n - 1):
                prefix = bars[:cut]
                _, snap_cut = build_wave_positions(
                    symbol, prefix, source_run_id="eq", run_id="eq",
                    collect_snapshot=True)
                new, snap_new = build_wave_positions_resume(
                    symbol, bars, json.loads(json.dumps(snap_cut)),
                    source_run_id="eq", run_id="eq")
                self.assertEqual(dump(new), dump(full[2 * cut:]),
                                 "records differ: %s cut=%d" % (symbol, cut))
                self.assertEqual(norm_snapshot(snap_new), norm_snapshot(snap_full),
                                 "snapshot state differs: %s cut=%d" % (symbol, cut))


if __name__ == "__main__":
    unittest.main()
