# -*- coding: utf-8 -*-
"""申万行业分类表（由官网两份 xls 生成）的读取门禁。

换表日：2026-12-07（T-115）。旧表文件日期 2025-10-10、不含北交所；新表由官网公开的
StockClassifyUse_stock.xls（行业变更历史，截至 2026-12-04）与 SwClassCode_2021.xls 生成，
生成脚本是 lab/build_sw_classification.py。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lab import daily_state, industry_snapshot, stock_list  # noqa: E402

LEVEL1 = {'农林牧渔', '基础化工', '钢铁', '有色金属', '电子', '家用电器', '食品饮料', '纺织服饰', '轻工制造',
          '医药生物', '公用事业', '交通运输', '房地产', '商贸零售', '社会服务', '综合', '建筑材料', '建筑装饰',
          '电力设备', '国防军工', '计算机', '传媒', '通信', '银行', '非银金融', '汽车', '机械设备', '煤炭',
          '石油石化', '环保', '美容护理'}


class SwClassificationTests(unittest.TestCase):
    def test_three_readers_point_to_the_same_existing_table(self):
        paths = {daily_state.XLSX, industry_snapshot.XLSX, stock_list.XLSX}
        self.assertEqual(len(paths), 1)
        path = paths.pop()
        self.assertTrue(os.path.exists(path), path)
        self.assertNotIn('截至7月末', path)

    def test_table_covers_bj_and_new_listing_codes_with_legal_level1(self):
        cls = daily_state.read_classification()
        self.assertGreater(len(cls), 5500)
        bj = [k for k in cls if k.endswith('.BJ')]
        cy = [k for k in cls if k.startswith('30')]
        self.assertGreater(len(bj), 300)
        self.assertGreater(len(cy), 1400)
        bad = {k: v for k, v in cls.items() if not v[1] or v[1] not in LEVEL1 or not v[2]}
        self.assertEqual(bad, {})
        self.assertIn('000001.SZ', cls)
        self.assertEqual(cls['000001.SZ'][1], '银行')

    def test_stock_list_reader_reads_the_same_keys(self):
        a = set(daily_state.read_classification())
        b = set(stock_list.read_classification())
        self.assertEqual(a, b)


if __name__ == '__main__':
    unittest.main()
