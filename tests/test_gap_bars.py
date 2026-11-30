# -*- coding: utf-8 -*-
"""AQ-11 v1 审计字段测试：cum_gap / attach_gap_bars（只标注，不改判定）。

运行：python -m unittest tests.test_gap_bars -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from malf.core import cum_gap, attach_gap_bars, small_run, small_waves, big_run, big_snaps


class TestCumGap(unittest.TestCase):
    CAL = [20260105, 20260106, 20260107, 20260108, 20260109, 20260112, 20260113]

    def test_basic(self):
        # 缺 0106、0108：各计 1 天；0109→0112 日历相邻，不再加
        dates = ['2026-01-05', '2026-01-07', '2026-01-09', '2026-01-12']
        self.assertEqual(cum_gap(dates, self.CAL), [0, 1, 2, 2])

    def test_no_gap(self):
        self.assertEqual(cum_gap(['20260105', '20260106'], self.CAL), [0, 0])

    def test_dict_input(self):
        idx = {d: k for k, d in enumerate(self.CAL)}
        self.assertEqual(cum_gap(['2026-01-05', '2026-01-07'], idx), [0, 1])

    def test_date_outside_calendar(self):
        # 宽容模式：覆盖外 / 日历有洞 → 断开不判别；strict 模式 → 抛错
        self.assertEqual(cum_gap(['2020-01-02'], self.CAL), [0])
        self.assertEqual(cum_gap(['2027-01-04'], self.CAL), [0])
        self.assertEqual(cum_gap(['2026-01-05', '2026-01-07'], [20260105, 20260106, 20260108]), [0, 0])
        with self.assertRaises(ValueError):
            cum_gap(['2026-01-05', '2026-01-07'], [20260105, 20260106, 20260108], strict=True)


class TestAttachGapBars(unittest.TestCase):
    def test_skip_none_and_base_zero(self):
        snaps = [dict(wave_age=0), None, dict(wave_age=2)]
        cg = [0, 1, 2, 3]
        attach_gap_bars(snaps, cg)
        self.assertEqual(snaps[0]['gap_bars'], 0)
        self.assertIsNone(snaps[1])
        self.assertEqual(snaps[2]['gap_bars'], cg[2] - cg[0])

    def test_judgement_fields_untouched(self):
        snaps = [None, None, None, None,
                 dict(dir='UP', n=1, no_new_span=2, wave_age=3, hl_count=1, phase='wait')]
        cg = [0, 1, 5, 6, 7]
        attach_gap_bars(snaps, cg)
        self.assertEqual(snaps[4]['dir'], 'UP')
        self.assertEqual(snaps[4]['no_new_span'], 2)
        self.assertEqual(snaps[4]['wave_age'], 3)
        self.assertEqual(snaps[4]['phase'], 'wait')
        self.assertEqual(snaps[4]['gap_bars'], cg[4] - cg[1])


class TestGapBarsOnEngine(unittest.TestCase):
    """真 bar 序列：缺口落在波段年龄内时，gap_bars 等于累计缺失天数。"""

    def test_small_and_big(self):
        # 7 个交易日，bar 缺第 3、4 天（共 2 天）
        cal = [20260105, 20260106, 20260107, 20260108, 20260109, 20260112, 20260113]
        dates = ['2026-01-05', '2026-01-06', '2026-01-09', '2026-01-12', '2026-01-13']
        bars = [(d, 10.0, 10.5 + i * 0.1, 9.8, 10.2 + i * 0.1) for i, d in enumerate(dates)]
        ev, sm = small_run(bars)
        cg = cum_gap(dates, cal)
        attach_gap_bars(sm, cg)
        self.assertEqual(cg, [0, 0, 2, 2, 2])
        for i, s in enumerate(sm):
            if s is not None:
                self.assertGreaterEqual(s['gap_bars'], 0)
                self.assertEqual(s['gap_bars'], cg[i] - cg[i - s['wave_age']])
        H = [b[2] for b in bars]
        L = [b[3] for b in bars]
        bigs, alive = big_run(H, L, small_waves(ev))
        bs = big_snaps(H, L, bigs, alive)
        attach_gap_bars(bs, cg)
        for i, s in enumerate(bs):
            if s is not None:
                self.assertEqual(s['gap_bars'], cg[i] - cg[i - s['wave_age']])


if __name__ == '__main__':
    unittest.main()
