# -*- coding: utf-8 -*-
"""日报展示层（T-108）：元数据覆盖披露、代码格式说明、04 瘦身、阈值筛选标题。

全部用合成行 + 临时目录，不读不写生产 state / reports。
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lab"))

import malf_report_builder as b  # noqa: E402


def _row(sym, **kw):
    r = dict(sym=sym, name="名" + sym, ind1="银行",
             big_dir="UP", big_phase="advance", big_cnt="3", big_nsw="1", big_age="5",
             big_pct_cnt="0.50", big_pct_span="0.20",
             small_dir="UP", small_phase="wait", small_n="2", small_nsw="0", small_age="3",
             small_pct_n="", small_pct_span="", rel="same", stale="0", processed="1")
    r.update(kw)
    return r


def _miss(sym):
    return _row(sym, name="", ind1="")


# 4 只有名称行业 + 北交所 1 + 深市 2 + 沪市 1 缺
ROWS = [_row("000001"), _row("300001"), _row("600000.SH"), _row("688001.SH"),
        _miss("920001.BJ"), _miss("301001"), _miss("001001"), _miss("603001.SH")]


def _series(n=3):
    out = []
    for i in range(n):
        d = f"2026-11-{27 + i:02d}"
        out.append(dict(date=d, big_dir="UP", big_phase="advance", big_cnt=str(3 + i),
                        big_nsw="1", big_age=str(5 + i), big_pct_cnt="0.50", big_pct_span="0.20",
                        small_dir="UP", small_phase="wait", small_n="2", small_nsw="0",
                        small_age="3", small_pct_n="", small_pct_span=""))
    return out


class MetaDisclosureTests(unittest.TestCase):
    def test_meta_stats_breakdown(self):
        st = b._meta_stats(ROWS)
        self.assertEqual(st["total"], 8)
        self.assertEqual(st["missing"], 4)
        self.assertEqual(st["by"][".BJ"], 1)
        self.assertEqual(st["by"]["SZ"], 2)
        self.assertEqual(st["by"][".SH"], 1)
        self.assertEqual(b._meta_parts(st), "北交所 1 + 深市 2 + 沪市 1")

    def test_market_header_has_both_lines(self):
        bh = [{"date": "2026-12-01", "big_up_sh": "0.5"}]
        with mock.patch.object(b, "freshness_banner", return_value="> 鲜度\n\n"):
            txt = b.render_market("2026-12-01", ROWS, bh)
        head = txt.split("## 一、", 1)[0]
        self.assertIn("**元数据覆盖**：4/8 只（50.0%）", head)
        self.assertIn("4 只（50.0%）名称为空", head)
        self.assertIn("北交所 1 + 深市 2 + 沪市 1", head)
        self.assertIn("申万行业分类2021-当前分类-由官网两份xls生成-截至20261204.xlsx", head)
        self.assertIn("**代码格式**", head)
        self.assertIn("沪市带 `.SH`、北交所带 `.BJ`、深市为 6 位裸码（不带 `.SZ`）", head)

    def test_market_header_no_gap(self):
        bh = [{"date": "2026-12-01", "big_up_sh": "0.5"}]
        with mock.patch.object(b, "freshness_banner", return_value="> 鲜度\n\n"):
            txt = b.render_market("2026-12-01", ROWS[:4], bh)
        head = txt.split("## 一、", 1)[0]
        self.assertIn("4/4 只（100.0%）", head)
        self.assertIn("0 只（0.0%）名称为空、行业计入「（未分类）」。", head)  # 缺口为 0 不出「构成」

    def test_industry_note(self):
        txt = b.render_industry("2026-12-01", ROWS, "big")
        self.assertIn("| （未分类） | 4 |", txt)
        self.assertIn("**说明**：「（未分类）」4 只（占有成交 50.0%）= 北交所 1 + 深市 2 + 沪市 1", txt)
        self.assertIn("已计入上面「有成交（只）」列", txt)


class CompactModeTests(unittest.TestCase):
    def test_full_keeps_series(self):
        txt = b.render_time_series_table("600000.SH", "名", _series(), None, "full")
        self.assertIn("*今昨对比快照", txt)
        self.assertIn("*大波段（big_ 字段）*", txt)
        self.assertIn("*小波段（small_ 字段）*", txt)
        self.assertEqual(txt.count("| 2026-11-27 "), 2)  # 两张序列表各一行

    def test_compact_drops_series_keeps_snapshot(self):
        txt = b.render_time_series_table("600000.SH", "名", _series(), None, "compact")
        self.assertIn("*今昨对比快照", txt)
        self.assertNotIn("*大波段（big_ 字段）*", txt)
        self.assertNotIn("*小波段（small_ 字段）*", txt)
        self.assertIn("| 大波段方向（big_dir） | 向上 | 向上 |", txt)

    def test_compact_freq_table_still_renders(self):
        freq = {"ok": True,
                "big": {"UP": {"n": {1: 10, 2: 20, 3: 70}}, "DN": {"n": {}}},
                "small": {"UP": {"n": {1: 5, 2: 5}, "hl": {}}, "DN": {"n": {}, "hl": {}}}}
        txt = b.render_time_series_table("600000.SH", "名", _series(), freq, "compact")
        self.assertIn("历史频次位置", txt)
        self.assertIn("| 大波段 HH | HH(5) |", txt)   # 末根 big_cnt = 3+2 = 5 不在池里，当前值照记
        self.assertNotIn("历史频次分布", txt)          # 全量分布不在个股块里出


class MotionTitleTests(unittest.TestCase):
    def test_title_and_subheadings(self):
        hi = _row("600000.SH", big_pct_cnt="0.95", big_pct_span="0.95")
        with mock.patch.object(b, "available_state_dates",
                               return_value=["2026-11-30", "2026-12-01"]), \
             mock.patch.object(b, "_get_time_series", return_value=_series()):
            txt = b.render_motion("2026-12-01", [hi], [], pool_freq=None)
        self.assertTrue(txt.startswith("# 阈值筛选个股竖切面（非排序） · 2026-12-01\n"))
        self.assertIn("不是按分位高低取前 N 名", txt)
        self.assertIn("完整序列看 05 按需报告", txt)
        self.assertNotIn("竖切序列覆盖范围", txt)
        # 推进分位高位：命中 1 只
        self.assertIn("（1 只｜阈值筛，代码升序）", txt)
        # 换向转 DN：0 只，标题同样带说明
        self.assertIn("（0 只｜阈值筛，代码升序）", txt)
        self.assertNotIn("今日无此类异动", txt)

    def test_truncation_note_says_code_order(self):
        rows = [_row(f"{600000 + i:06d}.SH", big_pct_cnt="0.95", big_pct_span="0.95")
                for i in range(60)]
        with mock.patch.object(b, "available_state_dates", return_value=[]), \
             mock.patch.object(b, "_get_time_series", return_value=[]):
            txt = b.render_motion("2026-12-01", rows, [], pool_freq=None)
        self.assertIn("（60 只｜阈值筛，代码升序，按代码升序只列前 50 只）", txt)
        self.assertIn("不是按分位高低取名次", txt)
        # 个股块数 = 换向转UP 60（昨日无记录，prev big_dir != UP 且今 UP）+ 推进 50 + 停顿 50 = 160
        self.assertEqual(txt.count("**6"), 160)


class OutRootTests(unittest.TestCase):
    def test_report_dir_out_root(self):
        with tempfile.TemporaryDirectory() as td:
            p = b.report_dir("2026-12-01", out_root=td)
            self.assertEqual(p, b.Path(td) / "2026" / "12" / "W49" / "2026-12-01")
            self.assertTrue(p.is_dir())

    def test_build_daily_out_root_does_not_touch_reports(self):
        prod = b.ROOT / "reports" / "2026" / "12" / "W49" / "2026-12-01" / "00_全市场横切.md"
        before = (prod.stat().st_mtime_ns, prod.stat().st_size) if prod.exists() else None
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(b, "load_state", return_value=ROWS), \
             mock.patch.object(b, "load_breadth_history", return_value=[]), \
             mock.patch.object(b, "load_dead_pool_freq", return_value={"ok": False}), \
             mock.patch.object(b, "load_index_state", return_value=[]), \
             mock.patch.object(b, "available_state_dates", return_value=["2026-11-30", "2026-12-01"]), \
             mock.patch.object(b, "_get_time_series", return_value=[]):
            self.assertEqual(b.main(["--date", "2026-12-01", "--out", td]), 0)
            out = b.Path(td) / "2026" / "12" / "W49" / "2026-12-01"
            names = sorted(x.name for x in out.glob("*.md"))
            self.assertEqual(names, ["00_全市场横切.md", "01_大波段_行业.md", "02_小波段_行业.md",
                                      "03_指数.md", "04_异动个股_竖切.md"])
            after = (prod.stat().st_mtime_ns, prod.stat().st_size) if prod.exists() else None
            self.assertEqual(before, after)  # 生产 reports/ 一字未动


if __name__ == "__main__":
    unittest.main()
