# -*- coding: utf-8 -*-
"""E-5 分位池增量：旧死波段 + 续算导出的"本段新死" == 全量重建（逐条同序）。

关联：TASK-LOG（E-5）；lab/dead_pool.py；lab/e5_pool_check.py（完整证据）。
三层覆盖：
1. 合成序列随机切分（两层逐条同序）；
2. 真实标的切点，含回归用例——边界活大波段死在新段第一根时 final_span 曾被错冻成 0；
3. 命令行级端到端——增量建池产出的 delta 与全量重建建池产出的 delta 逐字节相同，
   且都等于全量重跑里 bar_dt > 上轮末根 的那部分；落盘的池 == 对当前 K 线全量重建的池。
"""
import datetime
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lab"))

from malf.service import (build_wave_positions, build_wave_positions_resume,
                          collect_dead_waves)
from build_service_history import group_spans, iter_group_bars
import dead_pool

CSV = os.path.join(ROOT, "data", "raw", "history", "bars_all_history.csv")
BUILD = os.path.join(ROOT, "lab", "build_service_history.py")
INCR = os.path.join(ROOT, "lab", "incr_update.py")


def synth_bars(n, seed):
    """确定性日线（与 tests/test_snapshot_equiv.py 同一生成器）。"""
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


def split_dead(symbol, prefix, bars):
    """对 prefix 建快照，再对完整 bars 续算，返回 (旧死波段, 本段新死)。"""
    _, snapshot = build_wave_positions(symbol, prefix, source_run_id="e5", run_id="e5",
                                       collect_snapshot=True)
    _, _, dead = build_wave_positions_resume(
        symbol, bars, json.loads(json.dumps(snapshot)),
        source_run_id="e5", run_id="e5", collect_dead=True, emit_records=False)
    return collect_dead_waves(symbol, prefix), dead


def assert_pool_equal(test, got, want, label):
    for layer in ("small", "big"):
        test.assertEqual(len(got[layer]), len(want[layer]),
                         "%s %s 条数 %d != %d" % (label, layer, len(got[layer]), len(want[layer])))
        for i, (a, b) in enumerate(zip(got[layer], want[layer])):
            test.assertEqual(a, b, "%s %s 第 %d 条" % (label, layer, i))


def joined(old, dead):
    return dict(small=old["small"] + dead["small"], big=old["big"] + dead["big"])


def _load_symbols(path, symbols):
    """一次扫描取多只（全历史 CSV 扫一遍要几十秒，避免每只各扫一遍）。"""
    want = set(symbols)
    out = {}
    for span in group_spans(path):
        if span[0] in want:
            out[span[0]] = list(iter_group_bars(path, span))
    missing = want - set(out)
    if missing:
        raise KeyError(sorted(missing))
    return out


class TestResumeDeadWavesSynthetic(unittest.TestCase):
    def test_random_splits(self):
        for seed in range(12):
            bars = synth_bars(600, seed)
            full = collect_dead_waves("S%d" % seed, bars)
            for cut in (150, 299, 300, 450, 598, 599):
                old, dead = split_dead("S%d" % seed, bars[:cut], bars)
                assert_pool_equal(self, joined(old, dead), full, "seed=%d cut=%d" % (seed, cut))

    def test_default_behaviour_unchanged(self):
        bars = synth_bars(300, 3)
        _, snapshot = build_wave_positions("S3", bars[:200], source_run_id="e5",
                                           run_id="e5", collect_snapshot=True)
        snapshot = json.loads(json.dumps(snapshot))
        records, _ = build_wave_positions_resume("S3", bars, snapshot,
                                                 source_run_id="e5", run_id="e5")
        self.assertEqual(len(records), 200)            # 默认仍是两返回值，记录照常产出
        empty, _, dead = build_wave_positions_resume(
            "S3", bars, snapshot, source_run_id="e5", run_id="e5",
            collect_dead=True, emit_records=False)
        self.assertEqual(empty, [])
        self.assertEqual(set(dead), {"small", "big"})


@unittest.skipUnless(os.path.exists(CSV), "全历史 CSV 不存在，跳过真实数据")
class TestResumeDeadWavesReal(unittest.TestCase):
    # 回归用例：T-102 实测这两个切点都是"边界活大波段死在新段第一根"（修复前 final_span 错冻成 0）
    REGRESSION = (("000002", 8485), ("300750", 1953))
    SCAN = ("000002", "600000.SH")

    @classmethod
    def setUpClass(cls):
        cls.bars = _load_symbols(CSV, {s for s, _ in cls.REGRESSION} | set(cls.SCAN))

    def test_boundary_death_regression(self):
        for symbol, cut in self.REGRESSION:
            bars = self.bars[symbol]
            # 只续算一根：这一根上边界活大波段死亡，且没有同根推进
            old, dead = split_dead(symbol, bars[:cut], bars[:cut + 1])
            full = collect_dead_waves(symbol, bars[:cut + 1])
            self.assertEqual(len(full["big"]), len(old["big"]) + 1,
                             "%s cut=%d 已不是边界死亡用例，数据变了需重选切点" % (symbol, cut))
            self.assertEqual(len(dead["big"]), 1)
            self.assertNotEqual(dead["big"][0]["final_span"], 0)   # 修复前被错冻成 0
            assert_pool_equal(self, joined(old, dead), full, "%s cut=%d" % (symbol, cut))
            # 续算到数据末尾，同样逐条等于全量
            old, dead = split_dead(symbol, bars[:cut], bars)
            assert_pool_equal(self, joined(old, dead), collect_dead_waves(symbol, bars),
                              "%s cut=%d → 末尾" % (symbol, cut))

    def test_tail_cuts(self):
        for symbol in self.SCAN:
            bars = self.bars[symbol]
            full = collect_dead_waves(symbol, bars)
            hits = 0
            for cut in range(len(bars) - 100, len(bars), 10):
                old, dead = split_dead(symbol, bars[:cut], bars)
                assert_pool_equal(self, joined(old, dead), full, "%s cut=%d" % (symbol, cut))
                if dead["small"] or dead["big"]:
                    hits += 1
            self.assertGreater(hits, 0, "%s 尾部 10 个切点没有任何新死波段，用例无效" % symbol)


class TestDeadPoolEndToEnd(unittest.TestCase):
    """建基线 → 增量①（首次：全量重建并落池）→ 增量②（读旧池，只补本轮新死波段）。"""

    SYMBOLS = ["S%02d" % i for i in range(8)]
    N = 1500          # 实测 8 只 × 1500 根：每方向小层约 300 条、大层约 97 条死波段（门槛 30）
    EXTRA = 2

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = self.temp.name
        self.snaps = os.path.join(self.dir, "snapshots")
        self.fp = os.path.join(self.dir, "input_fingerprint.json")
        start = datetime.date(2010, 1, 1)
        self.blocks = {}
        for seed, symbol in enumerate(self.SYMBOLS):
            rows = []
            for i, (label, o, h, low, c) in enumerate(synth_bars(self.N + 2 * self.EXTRA, seed)):
                rows.append("%s,%s,%.2f,%.2f,%.2f,%.2f" % (
                    symbol, (start + datetime.timedelta(days=i)).isoformat(), o, h, low, c))
            self.blocks[symbol] = rows
        self.csv = {}
        for name, n in (("base", self.N), ("r1", self.N + self.EXTRA),
                        ("r2", self.N + 2 * self.EXTRA)):
            path = os.path.join(self.dir, "bars_%s.csv" % name)
            with open(path, "w", encoding="utf-8", newline="\n") as stream:
                stream.write("symbol,date,open,high,low,close\n")
                for symbol in self.SYMBOLS:
                    stream.write("\n".join(self.blocks[symbol][:n]) + "\n")
            self.csv[name] = path

    def tearDown(self):
        self.temp.cleanup()

    def _build(self, csv, out, run_id, snapshots):
        command = [sys.executable, BUILD, csv, out, "--source-run-id", "src-e5", "--run-id", run_id]
        if snapshots:
            command += ["--snapshots", snapshots]
        subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True)

    def _incr(self, csv, prev, out, snapshots):
        return subprocess.run(
            [sys.executable, INCR, "--prev-run", prev, "--bars", csv, "--out", out,
             "--run-id", "incr-e5", "--source-run-id", "src-e5",
             "--snapshots", snapshots, "--fingerprint", self.fp],
            cwd=ROOT, check=True, capture_output=True, text=True)

    def _source(self, out):
        with open(os.path.join(out, "delta_metadata.json"), encoding="utf-8") as stream:
            return json.load(stream)["rank_pool_source"]

    def _delta_text(self, out):
        with open(os.path.join(out, "delta_wave_positions.jsonl"), encoding="utf-8") as stream:
            return stream.read()

    def test_incremental_pool_matches_rebuild(self):
        base = os.path.join(self.dir, "base_run")
        self._build(self.csv["base"], base, "base-e5", self.snaps)

        # 增量①：没有指纹 → 首次 → 全量重建并落池
        r1 = os.path.join(self.dir, "incr_r1")
        self._incr(self.csv["r1"], base, r1, self.snaps)
        self.assertEqual(self._source(r1)["source"], "rebuild")
        self.assertTrue(os.path.exists(dead_pool.pool_path(self.snaps)), "首次增量后应落池")

        # 两条对照线共用同一份 r1 末根的基线；快照各自一份（一份带池、一份不带）
        base2 = os.path.join(self.dir, "base_run2")
        self._build(self.csv["r1"], base2, "base2-e5", self.snaps)
        snaps_bare = os.path.join(self.dir, "snapshots_bare")
        base_bare = os.path.join(self.dir, "base_run_bare")
        self._build(self.csv["r1"], base_bare, "base-bare-e5", snaps_bare)
        self.assertFalse(os.path.exists(dead_pool.pool_path(snaps_bare)))

        # 增量② 甲：指纹已在、历史段未变 → 读旧池，只补本轮新死波段
        r2 = os.path.join(self.dir, "incr_r2")
        self._incr(self.csv["r2"], base2, r2, self.snaps)
        source = self._source(r2)
        self.assertEqual(source["source"], "incremental")
        self.assertEqual(source["resume"], len(self.SYMBOLS))
        self.assertEqual(source["recomputed"], 0)

        # 增量② 乙：同一输入、无池文件 → 全量重建建池
        r2b = os.path.join(self.dir, "incr_r2_rebuild")
        self._incr(self.csv["r2"], base_bare, r2b, snaps_bare)
        self.assertEqual(self._source(r2b)["source"], "rebuild")
        self.assertEqual(self._delta_text(r2), self._delta_text(r2b),
                         "增量建池与全量重建的 delta 不同")

        # 对照丙：全量重跑里 bar_dt > 上轮末根（r1 末根）的那部分
        full = os.path.join(self.dir, "full_run")
        self._build(self.csv["r2"], full, "incr-e5", None)
        last_r1 = self.blocks["S00"][self.N + self.EXTRA - 1].split(",")[1]
        with open(os.path.join(full, "wave_positions.jsonl"), encoding="utf-8") as stream:
            expected = [line for line in stream if json.loads(line)["bar_dt"] > last_r1]
        self.assertEqual(self._delta_text(r2), "".join(expected))

        # 分位确实被填了（否则本用例没测到池）
        small_ranks = [json.loads(line)["update_rank"] for line in expected
                       if json.loads(line)["layer"] == "small"]
        big_ranks = [json.loads(line)["update_rank"] for line in expected
                     if json.loads(line)["layer"] == "big"]
        self.assertTrue(any(v is not None for v in small_ranks), "小层分位全空，用例无效")
        self.assertTrue(any(v is not None for v in big_ranks), "大层分位全空，用例无效")

        # 落盘的池 == 对当前 K 线全量重建的池
        store = dead_pool.load(self.snaps)
        fresh = dead_pool.rebuild(self.csv["r2"], sorted(group_spans(self.csv["r2"])),
                                  progress=False)
        self.assertEqual(store["symbols"], fresh["symbols"])


if __name__ == "__main__":
    unittest.main()
