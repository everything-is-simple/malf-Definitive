# -*- coding: utf-8 -*-
"""分位契约测试（4.3.3 已签口径，2026-11-26）。

运行（工作台根目录）：python -m unittest discover -s tests -v
覆盖：
- 严格小于：等于池内最大值 → (N-1)/N；高于全部 → 1.0（不超 1）
- MIN_POOL = 30：29 条返回 None，30 条出值
- 时点纪律（P10/P25）：死亡日期 ≤ 查询日期（含当日）；查询日期递增
- count_key：大波段用 cnt 建池
- ExpandingPool 单调性：同日查询共享同一截止池，不回退
- v1.1 计数器实现 vs 旧排序列表实现：随机流（含双向 seek）逐查询对照
"""
import os
import random
import sys
import unittest
from bisect import bisect_left, bisect_right, insort

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from malf.percentile import pct, ExpandingPool, MIN_POOL


def waves(spec):
    """spec: (dir, dd, n, final_span)"""
    return [dict(dir=d, dd=dd, n=n, final_span=s) for d, dd, n, s in spec]


class TestStrictLessThan(unittest.TestCase):
    def test_below_max(self):
        pool = list(range(1, 31))          # 30 条，1..30
        self.assertEqual(pct(pool, 30), round(29 / 30, 4))

    def test_above_all_is_one(self):
        pool = list(range(1, 31))
        self.assertEqual(pct(pool, 31), 1.0)
        self.assertEqual(pct(pool, 999), 1.0)

    def test_below_all_is_zero(self):
        pool = list(range(10, 40))
        self.assertEqual(pct(pool, 1), 0.0)

    def test_equal_values_not_counted(self):
        pool = [5] * 30
        self.assertEqual(pct(pool, 5), 0.0)   # 严格小于：等于不计
        self.assertEqual(pct(pool, 6), 1.0)


class TestMinPool(unittest.TestCase):
    def test_threshold(self):
        pool29 = list(range(29))
        pool30 = list(range(30))
        self.assertIsNone(pct(pool29, 10))
        self.assertIsNotNone(pct(pool30, 10))
        self.assertEqual(MIN_POOL, 30)


class TestExpandingPool(unittest.TestCase):
    SPEC = [
        ('UP', '2020-02-01', 3, 4),
        ('UP', '2020-03-01', 5, 9),
        ('DN', '2020-02-15', 4, 6),
        ('UP', '2020-01-15', 2, 3),   # 死亡最早但列在后面：构造时须按 dd 排序
    ]

    def test_includes_same_day_death(self):
        p = ExpandingPool(waves(self.SPEC))
        n, sp = p.before('2020-01-31', 'UP')   # 含 01-15 那条
        self.assertEqual(list(n), [2])
        n, sp = p.before('2020-02-01', 'UP')   # 含当日死亡
        self.assertEqual(list(n), [2, 3])

    def test_monotonic_no_shrink(self):
        # 注意：before() 返回内部活列表，快照须立即 list()，否则后续调用会改动它
        p = ExpandingPool(waves(self.SPEC))
        a, _ = p.before('2020-02-01', 'UP')
        a = list(a)
        b, _ = p.before('2020-03-01', 'UP')
        b = list(b)
        c, _ = p.before('2020-03-01', 'UP')    # 同日再查：共享截止池
        self.assertLess(len(a), len(b))
        self.assertEqual(b, list(c))

    def test_dir_separation(self):
        p = ExpandingPool(waves(self.SPEC))
        n_up, _ = p.before('2020-12-31', 'UP')
        n_dn, _ = p.before('2020-12-31', 'DN')
        self.assertNotIn(4, list(n_up))
        self.assertEqual(list(n_dn), [4])

    def test_alive_not_in_pool(self):
        spec = self.SPEC + [('UP', None, 7, 7)]     # 活到数据末：dd=None
        p = ExpandingPool(waves(spec))
        n, _ = p.before('2020-12-31', 'UP')
        self.assertNotIn(7, list(n))

    def test_count_key_cnt(self):
        # 大波段池读 cnt 字段（__main__ 传入的 bigs 同时带 n 与 cnt）
        spec = [dict(dir='UP', dd='2020-01-01', n=3, cnt=10, final_span=4),
                dict(dir='UP', dd='2020-02-01', n=5, cnt=18, final_span=8)]
        p = ExpandingPool(spec, 'cnt')
        n, sp = p.before('2020-12-31', 'UP')
        self.assertEqual(list(n), [10, 18])   # 读的是 cnt 列，不是 n
        self.assertEqual(list(sp), [4, 8])


class _RefPool:
    """旧实现参照（逐条 insort 维护升序列表，seek 整池重排）——仅测试对照用。"""

    def __init__(self, ws, count_key='n'):
        self._ck = count_key
        self._deaths = {}
        self._cur = {}
        for d in ('UP', 'DN'):
            self._deaths[d] = sorted((w for w in ws if w['dir'] == d and w.get('dd') is not None),
                                     key=lambda w: w['dd'])
            self._cur[d] = dict(n=[], span=[], i=0)

    def seek(self, date):
        for d in ('UP', 'DN'):
            k = bisect_right([w['dd'] for w in self._deaths[d]], date)
            c = self._cur[d]
            c['n'] = sorted(w[self._ck] for w in self._deaths[d][:k])
            c['span'] = sorted(w['final_span'] for w in self._deaths[d][:k])
            c['i'] = k

    def before(self, date, d):
        c = self._cur[d]
        deaths = self._deaths[d]
        while c['i'] < len(deaths) and deaths[c['i']]['dd'] <= date:
            w = deaths[c['i']]
            insort(c['n'], w[self._ck])
            insort(c['span'], w['final_span'])
            c['i'] += 1
        return c['n'], c['span']


class TestCounterEquivalence(unittest.TestCase):
    """v1.1 计数器实现必须与旧排序列表实现逐查询等价（含双向 seek）。"""

    def _random_waves(self, rng, n_waves):
        ws = []
        for _ in range(n_waves):
            d = rng.choice(('UP', 'DN'))
            dd = '20%02d-%02d-%02d' % (rng.randint(0, 26), rng.randint(1, 12), rng.randint(1, 28))
            ws.append(dict(dir=d, dd=dd, n=rng.randint(1, 40),
                           final_span=rng.randint(0, 60), cnt=rng.randint(1, 80)))
        return ws

    def test_random_stream_with_bidirectional_seek(self):
        for seed in (7, 42, 2026):
            rng = random.Random(seed)
            ws = self._random_waves(rng, 400)
            new = ExpandingPool(ws, 'n')
            ref = _RefPool(ws, 'n')
            dates = ['20%02d-%02d-%02d' % (rng.randint(0, 26), rng.randint(1, 12), rng.randint(1, 28))
                     for _ in range(30)]
            for _ in range(120):
                op = rng.random()
                date = rng.choice(dates)
                d = rng.choice(('UP', 'DN'))
                if op < 0.35:
                    new.seek(date)
                    ref.seek(date)
                else:
                    a_n, a_s = new.before(date, d)
                    b_n, b_s = ref.before(date, d)
                    self.assertEqual(list(a_n), list(b_n), 'seed=%d' % seed)
                    self.assertEqual(list(a_s), list(b_s), 'seed=%d' % seed)
                    for x in range(0, 45):
                        self.assertEqual(pct(a_n, x), pct(b_n, x), 'seed=%d x=%d' % (seed, x))
                    for x in range(0, 65):
                        self.assertEqual(pct(a_s, x), pct(b_s, x), 'seed=%d x=%d' % (seed, x))
            # 末态全量对照（两方向两键）
            for d in ('UP', 'DN'):
                a_n, a_s = new.before('2099-12-31', d)
                b_n, b_s = ref.before('2099-12-31', d)
                self.assertEqual(list(a_n), list(b_n))
                self.assertEqual(list(a_s), list(b_s))

    def test_seek_backward_then_forward(self):
        rng = random.Random(99)
        ws = self._random_waves(rng, 200)
        new = ExpandingPool(ws, 'n')
        ref = _RefPool(ws, 'n')
        for date in ('2026-01-01', '2010-06-15', '2018-03-03', '2003-01-01', '2026-12-31'):
            new.seek(date)
            ref.seek(date)
            for d in ('UP', 'DN'):
                a_n, a_s = new.before(date, d)
                b_n, b_s = ref.before(date, d)
                self.assertEqual(list(a_n), sorted(b_n))
                self.assertEqual(list(a_s), sorted(b_s))
                self.assertEqual(len(a_n), len(b_n))
                self.assertEqual(len(a_s), len(b_s))


if __name__ == '__main__':
    unittest.main()
