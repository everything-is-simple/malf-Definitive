# -*- coding: utf-8 -*-
"""lab/rebuild_history.py 的纯函数部分：计划窗口、某日是否需要重建、产物校验、时间预算。

工程测试（不进规则、不进引擎）。登记：TASK-LOG.md T-116。
"""
import datetime as dt
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lab"))

import rebuild_history as rh  # noqa: E402


class TestPlanDays(unittest.TestCase):
    def test_window_is_last_n_trading_days_ending_at_end_desc(self):
        cal = [20260901, 20260902, 20260903, 20260904, 20261203, 20261204, 20261207]
        self.assertEqual(rh.plan_days(cal, "2026-12-04", 3),
                         ["2026-12-04", "2026-12-03", "2026-09-04"])

    def test_days_after_end_are_excluded(self):
        cal = [20261203, 20261204, 20261207, 20261208]
        self.assertEqual(rh.plan_days(cal, "2026-12-04", 2), ["2026-12-04", "2026-12-03"])

    def test_end_not_a_trading_day_uses_the_day_before(self):
        cal = [20261203, 20261204]
        self.assertEqual(rh.plan_days(cal, "2026-12-06", 2), ["2026-12-04", "2026-12-03"])

    def test_too_few_days_is_an_error(self):
        with self.assertRaises(SystemExit):
            rh.plan_days([20261204], "2026-12-04", 60)


class TestClassify(unittest.TestCase):
    D = "2026-12-04"

    def test_missing(self):
        self.assertEqual(rh.classify(False, False, None, self.D), "missing")

    def test_as_run_old_format_is_replaced(self):
        # 现有 6 天：当日实跑、无 asof、27 列
        self.assertEqual(rh.classify(True, False, None, self.D), "replace")

    def test_rebuilt_old_format_is_replaced(self):
        # T-110 重建的 12-02 / 12-03：有 asof 但仍是 27 列
        self.assertEqual(rh.classify(True, False, self.D, self.D), "replace")

    def test_rebuilt_new_format_is_done(self):
        self.assertEqual(rh.classify(True, True, self.D, self.D), "done")

    def test_as_run_new_format_is_left_alone(self):
        # 今晚起的当日实跑：33 列、无 asof —— 不拿重建覆盖实跑
        self.assertEqual(rh.classify(True, True, None, self.D), "as_run_current")

    def test_new_format_with_wrong_asof_is_replaced(self):
        self.assertEqual(rh.classify(True, True, "2026-12-03", self.D), "replace")


class TestCheckOutput(unittest.TestCase):
    D = "2026-12-04"
    HEAD = ["sym", "name", "ind1", "big_id", "big_guard", "small_id", "small_guard"]

    def ok(self, **over):
        s = dict(date=self.D, asof=self.D, stocks=5924, fresh=5577, error_n=0, errors=[])
        s.update(over)
        return rh.check_output(self.HEAD, s, self.D, 5924)

    def test_good_output_has_no_problems(self):
        self.assertEqual(self.ok(), [])

    def test_half_written_base_is_rejected(self):
        # 2026-12-07 下午：底座被别的进程重写，读到写了一半的文件
        self.assertTrue(any("标的数" in p for p in self.ok(stocks=5200, rows=5200)))

    def test_too_short_errors_are_tolerated(self):
        self.assertEqual(self.ok(error_n=3, errors=[["688845.SH", "too_short"]] * 3), [])

    def test_other_errors_and_many_errors_are_rejected(self):
        self.assertTrue(self.ok(error_n=1, errors=[["000001.SZ", "ValueError: x"]]))
        rejected = rh.MAX_ERRORS + 1
        self.assertTrue(self.ok(error_n=rejected, errors=[["x", "too_short"]] * rejected))

    def test_missing_identity_column(self):
        self.assertTrue(rh.check_output(["sym", "name"], dict(date=self.D, asof=self.D, fresh=5577,
                                                             error_n=0, errors=[]), self.D, 5924))

    def test_wrong_day(self):
        s = dict(date="2026-12-03", asof=self.D, fresh=5577, error_n=0, errors=[])
        self.assertTrue(any("末根" in p for p in rh.check_output(self.HEAD, s, self.D, 5923)))
        self.assertTrue(self.ok(asof="2026-12-03"))

    def test_too_few_rows_or_fresh(self):
        self.assertTrue(self.ok(fresh=900))
        self.assertTrue(self.ok(rows=500) if False else rh.check_output(
            self.HEAD, dict(date=self.D, asof=self.D, fresh=5577, error_n=0, errors=[]), self.D, 500))


class TestTimeGuards(unittest.TestCase):
    def test_budget(self):
        self.assertTrue(rh.fits(0, 900, 240 * 60))
        self.assertTrue(rh.fits(236 * 60, 240, 240 * 60))
        self.assertFalse(rh.fits(236 * 60, 900, 240 * 60))
        self.assertTrue(rh.fits(10 * 3600, 900, 0))            # 0 = 不限

    def test_avoid_window(self):
        av = rh.parse_avoid("19:00-21:30")
        t = lambda h, m: dt.time(h, m)
        self.assertFalse(rh.hits_avoid(t(14, 0), 15 * 60, av))
        self.assertFalse(rh.hits_avoid(t(18, 20), 15 * 60, av))     # 18:20 + 22.5 分 = 18:42，仍在窗口前
        self.assertTrue(rh.hits_avoid(t(18, 45), 15 * 60, av))      # 预计 19:07 结束，撞上 19:00
        self.assertTrue(rh.hits_avoid(t(20, 0), 15 * 60, av))
        self.assertTrue(rh.hits_avoid(t(21, 20), 15 * 60, av))
        self.assertFalse(rh.hits_avoid(t(21, 31), 15 * 60, av))
        self.assertIsNone(rh.parse_avoid(None))
        with self.assertRaises(SystemExit):
            rh.parse_avoid("7pm")

    def test_base_must_be_quiet_and_failures_do_not_spin(self):
        now = 10 ** 6
        self.assertTrue(rh.base_quiet(now - 600, now))
        self.assertFalse(rh.base_quiet(now - 599, now))            # 刚被改过：不开工
        self.assertFalse(rh.stop_after_failures(0))
        self.assertFalse(rh.stop_after_failures(2))
        self.assertTrue(rh.stop_after_failures(3))


class TestEstimate(unittest.TestCase):
    def test_first_guess_then_worst_recent(self):
        self.assertEqual(rh.estimate([]), 1200)
        self.assertEqual(rh.estimate([750, 1000]), 1250)           # 1000 × 1.25
        self.assertEqual(rh.estimate([600, 900, 750]), 1125)


class TestParallel(unittest.TestCase):
    """2026-12-07 傍晚加 3 并行（用户裁决）：预算按在跑天数计、暂存目录按天隔离。"""

    def test_fits_parallel_counts_in_flight_days(self):
        # 已耗 600 s，在跑 2 天各预计 600 s，再发一天 600 s，预算 2400 s 正好用满
        self.assertTrue(rh.fits_parallel(600, 600, 2, 2400))
        self.assertFalse(rh.fits_parallel(700, 600, 2, 2400))
        self.assertTrue(rh.fits_parallel(600, 600, 0, 1800))

    def test_no_budget_always_fits(self):
        self.assertTrue(rh.fits_parallel(10 ** 7, 600, 5, 0))

    def test_stage_dir_is_isolated_per_day(self):
        a, b = rh.stage_dir("2026-11-20"), rh.stage_dir("2026-11-19")
        self.assertNotEqual(a, b)
        self.assertTrue(a.replace("/", os.sep).endswith(
            os.path.join("rebuild_stage", "2026-11-20")))
        self.assertTrue(b.replace("/", os.sep).endswith(
            os.path.join("rebuild_stage", "2026-11-19")))

    def test_default_workers_is_three(self):
        import argparse
        # 驱动的 --workers 缺省 3（用户 2026-12-07 裁决），1 退回串行
        self.assertEqual(rh.WORKERS_DEFAULT, 3)
        self.assertTrue(rh.WORKERS_DEFAULT >= 1)


class TestAccounting(unittest.TestCase):
    """2026-12-07 晚修：已建成的日期被同时记进 done 和 skipped，进度打出 82 / 60。

    两个账本各记一天会让分子翻倍，且「待做」被少算。约定：
      done     = 有当日产物且已是新格式（本驱动建成或此前就存在）；
      skipped  = 不需要重建的外部产物（当日实跑保留）。
    同一天只能在一个账本里。
    """

    def _prog(self, done, skipped, failed=None):
        days = ["2026-09-04", "2026-09-07", "2026-09-08", "2026-09-09"]
        return dict(plan=dict(days=days), done={d: {} for d in done},
                    skipped={d: "done" for d in skipped}, failed=failed or {})

    def test_progress_never_exceeds_plan_size(self):
        # 旧账形态：2 天建成、其中 1 天在 skipped 里也留了一份，进度应是 2 / 4
        prog = self._prog(["2026-09-04", "2026-09-07"], ["2026-09-07"])
        self.assertIn("进度 2 / 4", rh._summary_line(prog))

    def test_mark_settled_puts_built_day_in_done_only(self):
        prog = self._prog([], [])
        rh.mark_settled(prog, "2026-09-04", "done")
        self.assertIn("2026-09-04", prog["done"])
        self.assertNotIn("2026-09-04", prog["skipped"])

    def test_mark_settled_clears_stale_skipped_entry(self):
        # 旧进度文件里同一天两本账都有，重新记账时应把 skipped 那份擦掉
        prog = self._prog(["2026-09-04"], ["2026-09-04"])
        rh.mark_settled(prog, "2026-09-04", "done")
        self.assertNotIn("2026-09-04", prog["skipped"])

    def test_mark_settled_keeps_live_run_in_skipped(self):
        prog = self._prog([], [])
        rh.mark_settled(prog, "2026-09-07", "as_run_current")
        self.assertIn("2026-09-07", prog["skipped"])
        self.assertNotIn("2026-09-07", prog["done"])


if __name__ == "__main__":
    unittest.main()
