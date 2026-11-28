# -*- coding: utf-8 -*-
"""引擎 golden 测试 + 关键契约测试（v3.1 已签口径，2026-11-26）。

运行（工作台根目录）：python -m unittest discover -s tests -v
覆盖：
- P25 价格比较域：后复权价 ×100 四舍五入 half-up（非银行家）
- P23 同一根 bar：先确认 HL 上移守护，再按新守护判死
- L6/L-T4 临终冻结：击穿那根不再加一（final_span = 前一根 no_new_span）
- P20 盘整出生：停一根即盘整、门禁 = 盘整高值、出生守护 = 盘整低点、born 记第 1 只；边界（TestP20Boundary）：
  内包日、相等价不破、新低那根不算停、V 形不记、作废重来、下跌镜像
- 大波段八步：过前顶守护换到整段回调最低点、+1 加在大波段自己读数上
- P28 倒算继承：继承的读数 = 旧大波段死那根小波段已记的只数（不是最终只数）；快照按时点
- P28 截断重放：数据截到任意一天重跑，那天的大小两层快照 = 全量跑的快照（含 P30 的 hl_count / phase / 两层关系）
- P30 两层各自计数与跨层关系：小、大两层快照都带 HL(m) 与三态；关系只有四格，不打分
- golden 快照：合成序列的事件流签名冻结（tests/golden_engine.json，重建用 GEN=1）
"""
import json
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from malf.core import _px, small_run, small_waves, big_run, big_snaps, big_final_span, layer_relation

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'golden_engine.json')


def sig(ev):
    """事件结构签名（与全市场核对同口径：kind/i/dir/n）。"""
    return [(e['kind'], e['i'], e['dir'], e.get('n')) for e in ev]


class TestPx(unittest.TestCase):
    def test_half_up(self):
        self.assertEqual(_px(12.345), 1235)
        self.assertEqual(_px(12.3449), 1234)
        self.assertEqual(_px(12.3451), 1235)

    def test_float_repr_not_bankers(self):
        # 2.675 的二进制浮点是 2.67499…，str 中转后必须仍按 half-up 进位；
        # 若误用 round()（银行家舍入）会得到 267
        self.assertEqual(_px(2.675), 268)
        self.assertEqual(_px(0.125), 13)   # 银行家舍入会给 12

    def test_int_domain(self):
        self.assertIsInstance(_px(9.99), int)


class TestSameBarP23(unittest.TestCase):
    """P23（同一根 bar 机械按 O2，新守护当根生效）的边界行为。

    定理（E4，2026-11-27 精确化）：设 g_t 为第 t 根处理后守护值。若 g_t > g_{t-1}
    （严格上移），则同根判死不成立。证明：严格上移 ⟹ 分形确认且 g_t = L[t-2]；
    分形比较集含当前根 ⟹ L[t-2] < L[t]；判死要求 L[t] < g_t = L[t-2]，矛盾。
    依赖两个结构要件：更新取极值使新守护恰等于分形值；比较集含当前根给出反向不等式。
    守护未严格变化时新旧同值，判定无差异。故 P23 对当前引擎恒真。
    本组测试钉住边界：确认守护那根必不死、下一根起按新守护判死。
    """

    H = [10, 12, 11, 13, 14, 15, 15, 14]
    L = [ 9, 10, 10.6, 11, 10.5, 12, 11.2, 10.4]

    def test_guard_bar_never_dies(self):
        bars = [('d%d' % i, 0, self.H[i], self.L[i], 0) for i in range(7)]
        ev, _ = small_run(bars)
        g = [e for e in ev if e['kind'] == 'guard']
        self.assertEqual(len(g), 1)
        self.assertEqual((g[0]['i'], g[0]['g']), (6, 1050))
        self.assertNotIn(('dead', 6), [(e['kind'], e['i']) for e in ev])

    def test_death_uses_new_guard_next_bar(self):
        bars = [('d%d' % i, 0, self.H[i], self.L[i], 0) for i in range(8)]
        ev, _ = small_run(bars)
        dead = [e for e in ev if e['kind'] == 'dead']
        self.assertEqual(len(dead), 1)
        self.assertEqual(dead[0]['i'], 7)
        self.assertEqual(dead[0]['guard'], 1050)   # 新守护，不是出生守护 900


class TestAmbigP26(unittest.TestCase):
    """P26：同根推进+击穿 → dead 事件 ambig=True（ambiguous_intraday_event，纯审计不改判定）。"""

    def test_new_and_dead_same_bar(self):
        # born i=2 guard=900；i=3 最高 13 刷新极值（推进）且最低 8.5 跌破 900（击穿）→ 同根双事件
        H = [12, 11, 12.5, 13]
        L = [ 9, 9.2, 9.0, 8.5]
        ev, _ = small_run([('d%d' % i, 0, H[i], L[i], 0) for i in range(4)])
        dead = [e for e in ev if e['kind'] == 'dead']
        self.assertEqual(len(dead), 1)
        self.assertTrue(dead[0]['ambig'])
        self.assertEqual(dead[0]['n'], 2)          # 推进已记，再判死
        self.assertEqual(dead[0]['final_span'], 0)  # 推进那根归零，冻结

    def test_plain_death_not_ambig(self):
        bars = [('d%d' % i, 0, h, l, 0) for i, (h, l) in
                enumerate([(12, 9), (11, 9.2), (12.5, 9.0), (12.4, 8.5)])]
        ev, _ = small_run(bars)
        dead = [e for e in ev if e['kind'] == 'dead']
        self.assertEqual(len(dead), 1)
        self.assertFalse(dead[0]['ambig'])


class TestFreezeL6(unittest.TestCase):
    """L6/L-T4：死亡那根不再加一，final_span = 前一根的 no_new_span。"""

    def test_freeze(self):
        # born i=3（guard=11），i=4 新高 n=2，i=5..8 停 4 根，i=9 跌破 11 死。
        H = [10, 12, 11, 13, 14, 13, 13, 13, 13, 12]
        L = [ 9, 10, 10, 11, 12, 12, 12, 12, 12,  8]
        bars = [('d%d' % i, 0, H[i], L[i], 0) for i in range(len(H))]
        ev, snaps = small_run(bars)
        dead = [e for e in ev if e['kind'] == 'dead']
        self.assertEqual(len(dead), 1)
        self.assertEqual(dead[0]['final_span'], 4)   # 不是 5
        self.assertEqual(dead[0]['wave_age'], 5)     # i - birth - 1
        self.assertEqual(snaps[8]['no_new_span'], 4)
        self.assertIsNone(snaps[9])                  # 死亡那根起归过渡区


class TestP20Birth(unittest.TestCase):
    def test_consolidation_birth(self):
        # i=0 低点 9；i=1 H 不高于前一根 → 盘整成立，盘整高值=12、低点=9。
        # i=2 上破 12 → born UP，n=1，guard=900（盘整低点），可以低于任何前顶。
        H = [12, 12, 13]
        L = [ 9, 10, 10]
        bars = [('d%d' % i, 0, H[i], L[i], 0) for i in range(3)]
        ev, snaps = small_run(bars)
        self.assertEqual(sig(ev), [('born', 2, 'UP', None)])   # born 事件不带 n
        self.assertEqual(ev[0]['guard'], 900)
        self.assertEqual(ev[0]['level'], 1200)
        self.assertEqual(snaps[2]['n'], 1)                     # 快照记第 1 只

    def test_stall_one_bar(self):
        # 停一根即盘整（P20），不等确认
        H = [12, 11, 12.5]
        L = [ 9,  9,  9.5]
        ev, _ = small_run([('d%d' % i, 0, H[i], L[i], 0) for i in range(3)])
        self.assertEqual(sig(ev), [('born', 2, 'UP', None)])


class TestP20Boundary(unittest.TestCase):
    """盘整认定的边界（4.6.7 伪代码逐条对应；外审第五轮对账 C25 补）。
    上涨、下跌两张表同时跑：每个用例的预期都把另一张表算在内。"""

    def go(self, H, L):
        ev, _ = small_run([('d%d' % i, 0, H[i], L[i], 0) for i in range(len(H))])
        return ev

    def test_inside_bar_is_a_stall(self):
        # 内包日（最高价更低、最低价更高）：最高价不高于前一根 -> 停一根 -> 盘整成立；下一根上破才出生
        ev = self.go([12, 11, 13], [9, 10, 10])
        self.assertEqual(sig(ev), [('born', 2, 'UP', None)])
        self.assertEqual((ev[0]['zone'], ev[0]['level'], ev[0]['guard'], ev[0]['voids']), ([0, 1], 1200, 900, 0))

    def test_equal_high_does_not_break(self):
        # 相等的最高价：算停一根（≤），但不算上破（严格 >）；拖到第三根才出生
        ev = self.go([12, 12, 12, 13], [9, 10, 10, 10])
        self.assertEqual(sig(ev), [('born', 3, 'UP', None)])
        self.assertEqual(ev[0]['zone'], [0, 1])            # 盘整区到第一根停顿为止，不往后延

    def test_new_low_bar_is_not_a_stall(self):
        # 第 3 根创新低（最低 8.5 < 9.9），虽然最高价也不高于前一根，但当根只挪低点、不算停一根。
        # 若错把它算成停一根，第 4 根（最高 10.6 > 10.5）就会出生；正确结果是全程没有出生。
        self.assertEqual(self.go([10, 12, 11, 10.5, 10.6, 11], [9, 10, 9.9, 8.5, 8.5, 8.5]), [])

    def test_v_shape_rebound_is_not_recorded(self):
        # 低点之后每根最高价都高于前一根（V 形回升）：一次停顿都没有，不出生
        self.assertEqual(self.go([12, 13, 14, 15], [9, 10, 11, 12]), [])

    def test_void_and_rebuild(self):
        # 第 2 根停顿 -> 盘整成立（高值 12）；第 3 根创新低 -> 作废；第 4 根再停 -> 从新低重数，
        # 盘整高值 = 10.5，出生守护点 = 新低 8.5，voids = 1
        ev = self.go([10, 12, 11, 10.5, 10.5, 11], [9, 10, 9.9, 8.5, 8.6, 8.6])
        self.assertEqual(sig(ev), [('born', 5, 'UP', None)])
        self.assertEqual((ev[0]['zone'], ev[0]['level'], ev[0]['guard'], ev[0]['voids']), ([3, 4], 1050, 850, 1))

    def test_down_side_mirror(self):
        # 下跌镜像：第 2 根最低价相等（≥ 前一根）-> 停一根，盘整低值 = 10；第 3 根最低 10 不破（严格 <）；
        # 第 4 根最低 9 破 -> 下跌小波段出生，守护点 = 盘整高点 13
        ev = self.go([12, 13, 13, 12, 11, 11], [9, 10, 10, 10, 9, 9])
        self.assertEqual(sig(ev), [('born', 4, 'DN', None)])
        self.assertEqual((ev[0]['zone'], ev[0]['level'], ev[0]['guard']), ([1, 2], 1000, 1300))


class TestBigEightSteps(unittest.TestCase):
    """八步核心：过前顶那根，守护换到整段回调最低点、+1 加在大波段读数上。

    直接喂手工小波段列表测 big_run（避开小波段引擎的联动约束）：
      小波段① UP b=0 d=4 n=2 guard=900（前顶在 i=3，价 1300）
      小波段② UP b=6 活着   n=3 guard=945（同向 → 大波段延续，pend=①的前顶）
      i=9 最高 1320 过前顶 1300 → 守护换到整段回调最低点 min(L[3..9])，cnt 已 +1
    注：小波段②的出生守护必不低于大波段守护（更低的低点会先击穿大波段），
       所以 UP 大波段的守护「换到整段回调最低点」实际是把守护抬到顶后区间的最低低点。
    """

    H = [12, 11.5, 11.8, 13, 12.4, 12.2, 12.5, 12.7, 12.9, 13.2]
    L = [9.0, 9.3, 9.2, 9.6, 9.5, 9.4, 9.45, 9.5, 9.55, 9.6]
    SW = [dict(dir='UP', b=0, d=4, guard=900, n=2),
          dict(dir='UP', b=6, d=None, guard=945, n=3)]

    def test_guard_move_and_own_count(self):
        H = [_px(x) for x in self.H]
        L = [_px(x) for x in self.L]
        bigs, alive = big_run(H, L, self.SW)
        self.assertEqual(bigs, [])           # 大波段活到数据末
        self.assertIsNotNone(alive)
        mv = alive['moves']
        self.assertEqual(len(mv), 1)
        # 换到整段回调最低点：前顶那根到破位那根之间的最低 low
        top_i = mv[0]['top'][0]
        lo = min(L[top_i:mv[0]['i'] + 1])
        self.assertEqual(mv[0]['g'], lo)
        self.assertEqual(mv[0]['g'], 940)
        # +1 加在大波段自己的读数上：过顶那根 cnt 已有推进
        self.assertEqual(mv[0]['cnt'], 3)


class TestStrictHL(unittest.TestCase):
    """2026-11-28 勘误（4.2.2A / L2）：分形低点等于守护点 → 不抬守护、hl_count 不加 1、不发 guard 事件；
    严格高于才进守护序列。分形确认本身仍记 last_frac（三态用）。"""

    def test_equal_fractal_low_does_not_raise(self):
        # born i=2 UP guard=900；i=6 确认 i=4 是分形低点，最低价 9.0 恰等于守护点 → 不进序列
        H = [12, 11, 13, 14, 13.5, 13.6, 13.7]
        L = [9, 9.5, 9.2, 9.6, 9.0, 9.4, 9.5]
        ev, snaps = small_run([('d%d' % i, 0, H[i], L[i], 0) for i in range(len(H))])
        self.assertEqual([e for e in ev if e['kind'] == 'guard'], [])
        self.assertEqual(snaps[6]['hl_count'], 1)
        self.assertEqual(small_waves(ev)[0]['hl'], 1)
        self.assertIsNotNone(snaps[6])                 # 等于不击穿（O3），波段还活着

    def test_strictly_higher_fractal_low_raises(self):
        # 同上，但 i=4 最低价 9.1 严格高于守护点 9.0 → 抬守护 + hl_count=2
        H = [12, 11, 13, 14, 13.5, 13.6, 13.7]
        L = [9, 9.5, 9.2, 9.6, 9.1, 9.4, 9.5]
        ev, snaps = small_run([('d%d' % i, 0, H[i], L[i], 0) for i in range(len(H))])
        g = [e for e in ev if e['kind'] == 'guard']
        self.assertEqual([(e['i'], e['g'], e['at']) for e in g], [(6, 910, 4)])
        self.assertEqual(snaps[6]['hl_count'], 2)


class TestBigFreezeZero(unittest.TestCase):
    """2026-11-28 裁决甲（L6/L-T4）：大波段同根推进+击穿 → final_span 冻 0（与小波段一致）；
    普通死亡仍取前一根快照的未推进时长（P24）。"""

    # TestBigEightSteps 的延续：i=9 过前顶换守护到 940；i=10、11 停 2 根；
    # i=12 最高 13.5 刷新极值（推进）且最低 9.3 跌破 940（击穿）→ 同根双事件
    H = [12, 11.5, 11.8, 13, 12.4, 12.2, 12.5, 12.7, 12.9, 13.2, 13.0, 13.1, 13.5]
    L = [9.0, 9.3, 9.2, 9.6, 9.5, 9.4, 9.45, 9.5, 9.55, 9.6, 9.6, 9.55, 9.3]
    SW = [dict(dir='UP', b=0, d=4, guard=900, n=2),
          dict(dir='UP', b=6, d=None, guard=945, n=3)]

    def test_advance_and_kill_freezes_zero(self):
        H = [_px(x) for x in self.H]
        L = [_px(x) for x in self.L]
        bigs, alive = big_run(H, L, self.SW)
        self.assertIsNone(alive)
        self.assertEqual(len(bigs), 1)
        w = bigs[0]
        self.assertEqual(w['d'], 12)
        self.assertIn(12, w['newbars'])                       # 同根推进+击穿（P26）
        snaps = big_snaps(H, L, bigs, alive)
        self.assertEqual(snaps[11]['no_new_span'], 2)          # 旧口径会冻 2
        self.assertEqual(big_final_span(w, snaps), 0)          # 裁决甲：冻 0

    def test_plain_death_still_takes_prev(self):
        # 同一序列，最后一根不创新高（13.15 < 13.2）只击穿 → 仍取前一根 = 2
        H = self.H[:-1] + [13.15]
        Hq = [_px(x) for x in H]
        Lq = [_px(x) for x in self.L]
        bigs, alive = big_run(Hq, Lq, self.SW)
        w = bigs[0]
        self.assertEqual(w['d'], 12)
        self.assertNotIn(12, w['newbars'])
        self.assertEqual(big_final_span(w, big_snaps(Hq, Lq, bigs, alive)), 2)


class TestGoldenSnapshot(unittest.TestCase):
    """合成多波段序列的事件流签名快照（防第三处改岔）。重建：GEN=1 python -m unittest tests.test_engine"""

    def test_golden(self):
        bars = self._fixture()
        ev, snaps = small_run(bars)
        got = dict(sig=sig(ev),
                   dead=[(e['i'], e['final_span']) for e in ev if e['kind'] == 'dead'],
                   born=[(e['i'], e['dir'], e['guard'], e['level']) for e in ev if e['kind'] == 'born'])
        if os.environ.get('GEN'):
            json.dump(got, open(GOLDEN, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            self.skipTest('golden regenerated')
        want = json.load(open(GOLDEN, encoding='utf-8'))
        self.assertEqual(json.loads(json.dumps(got)), want)   # JSON 往返规范化元组/列表

    @staticmethod
    def _fixture():
        # 合成 24 根：一条上涨小波段走完全程（出生→推进→守护上移→死亡），
        # 过渡后第二条上涨小波段活到数据末
        seq = [
            (12, 9), (12, 10), (13, 11),      # i0-2  盘整
            (14, 11.5), (13, 12), (15, 12.5), # i3-5  born i3 UP
            (16, 13), (15, 12), (14, 11.4),   # i6-8  i8 跌破 11 死
            (13, 10), (12.5, 10.5), (12, 10.8),  # i9-11 盘整（DN 侧）
            (11, 10.2), (10.5, 9),            # i12-13 born i12 DN
            (11, 9.5), (12, 9.2),             # i14-15
            (12, 10), (11.5, 10.5), (12, 10.4),  # i16-18 停 → i19 破？不破（10.4<11?）
            (13, 10.6), (14, 11),             # i19-20 新高
            (13.5, 11.2), (13, 11.5),         # i21-22 停
            (13.2, 11.1),                     # i23 仍活
        ]
        return [('d%02d' % i, 0, h, l, 0) for i, (h, l) in enumerate(seq)]


class TestBigInheritP28(unittest.TestCase):
    """P28（2026-11-27）：倒算继承的读数与快照时点。

    手造（价格均为日线原价，进引擎前 ×100）：旧大波段 UP 从 i=0 起（守护 900）；
    一条下跌小波段 i=4 出生，i=9 这根跌破 900，
    旧大波段死，新大波段 DN 倒算继承（b=4, since=9）。小波段的 n 故意写成 99，
    表示"最终只数"——引擎不得用它。
      小波段自己的本子：i=4 第 1 只，i=6 第 2 只，i=8 第 3 只，i=9 第 4 只；i=11 第 5 只。
    """

    H = [1200, 1190, 1180, 1175, 1160, 1170, 1150, 1165, 1140, 1100, 1110, 1090, 1085]
    L = [950, 960, 955, 940, 1000, 1010, 990, 995, 980, 895, 990, 890, 892]
    SW = [dict(dir='UP', b=0, d=None, guard=90000, n=3),
          dict(dir='DN', b=4, d=None, guard=200000, n=99)]

    def _run(self, n=13):
        H = [_px(x) for x in self.H[:n]]
        L = [_px(x) for x in self.L[:n]]
        bigs, alive = big_run(H, L, self.SW)
        return H, L, bigs, alive, big_snaps(H, L, bigs, alive)

    def test_inherit_count_is_count_at_kill(self):
        _, _, bigs, alive, _ = self._run()
        self.assertEqual(len(bigs), 1)                 # 旧大波段在 i=9 死
        self.assertEqual((bigs[0]['d'], alive['by_kill']), (9, True))
        self.assertEqual((alive['b'], alive['since']), (4, 9))
        self.assertEqual(alive['cnt0'], 4)             # 死那根小波段已记 4 只，不是 99
        self.assertEqual(alive['cnt'], 5)              # 之后 i=11 再记一只

    def test_snaps_are_as_of(self):
        _, _, _, _, snaps = self._run()
        for i in range(4, 9):                          # 旧大波段死之前：仍是旧大波段
            self.assertEqual(snaps[i]['dir'], 'UP')
        # P30：大波段快照带 hl_count（守护序列）与 phase（三态）；这条大波段没换过守护点
        self.assertEqual(snaps[9], dict(dir='DN', n=4, no_new_span=0, wave_age=5, hl_count=1, phase='advance'))
        self.assertEqual(snaps[10], dict(dir='DN', n=4, no_new_span=1, wave_age=6, hl_count=1, phase='wait'))
        self.assertEqual(snaps[11], dict(dir='DN', n=5, no_new_span=0, wave_age=7, hl_count=1, phase='advance'))
        self.assertEqual(snaps[12], dict(dir='DN', n=5, no_new_span=1, wave_age=8, hl_count=1, phase='wait'))

    @staticmethod
    def _walk(seed=7, n=600):
        """固定种子的随机游走日线（seed 7：约 27 条小波段、10 条大波段，其中 5 条倒算继承）。"""
        rg = random.Random(seed)
        c, bars = 100.0, []
        for i in range(n):
            o = c
            c = max(5.0, c * (1 + rg.uniform(-0.045, 0.045)))
            bars.append(('d%03d' % i, o, max(o, c) + rg.uniform(0, 0.6), min(o, c) - rg.uniform(0, 0.6), c))
        return bars

    def test_truncated_replay_equals_full(self):
        """截断重放：截到任意一天重跑，那天的快照 = 全量跑的快照（大小两层）。"""
        bars = self._walk()
        n = len(bars)
        H = [_px(b[2]) for b in bars]
        L = [_px(b[3]) for b in bars]
        ev, ss = small_run(bars)
        bigs, alive = big_run(H, L, small_waves(ev))
        bs = big_snaps(H, L, bigs, alive)
        self.assertGreaterEqual(sum(1 for w in bigs + [alive] if w and w['by_kill']), 3)   # 走到多条倒算继承
        for T in range(n):
            ev2, ss2 = small_run(bars[:T + 1])
            bigs2, alive2 = big_run(H[:T + 1], L[:T + 1], small_waves(ev2))
            self.assertEqual(ss2[T], ss[T], '小波段快照 T=%d' % T)
            b2 = big_snaps(H[:T + 1], L[:T + 1], bigs2, alive2)[T]
            self.assertEqual(b2, bs[T], '大波段快照 T=%d' % T)
            self.assertEqual(layer_relation(ss2[T], b2), layer_relation(ss[T], bs[T]), '两层关系 T=%d' % T)

    def test_death_bar_is_blank(self):
        """死亡那根不报（与小波段一致）：没有新波段当场接管的死亡那根为空；有接管时是新波段的第一根。"""
        bars = self._walk()
        H = [_px(b[2]) for b in bars]
        L = [_px(b[3]) for b in bars]
        ev, _ = small_run(bars)
        bigs, alive = big_run(H, L, small_waves(ev))
        bs = big_snaps(H, L, bigs, alive)
        plain = taken = 0
        for k, w in enumerate(bigs):
            nxt = bigs[k + 1] if k + 1 < len(bigs) else alive
            if nxt is not None and nxt['by_kill'] and nxt['since'] == w['d']:
                self.assertEqual((bs[w['d']]['dir'], bs[w['d']]['n']), (nxt['dir'], nxt['cnt0']))   # 新波段第一根
                taken += 1
            else:
                self.assertIsNone(bs[w['d']])                                                   # 清掉，不报
                self.assertEqual(bs[w['d'] - 1]['n'], w['cnt'])                                  # 前一天读数还在
                plain += 1
        self.assertGreater(plain, 0)
        self.assertGreater(taken, 0)


class TestPhaseAndRelationP30(unittest.TestCase):
    """P30（2026-11-27 裁决乙）：两层各自补齐 HL(m) / LH(m) 与同层三态，跨层只对关系、不打分。"""

    def test_small_phase_and_hl(self):
        # i=3 出生 UP；i=4、i=5 新高；i=6 停顿，i=4 的低点被确认为 HL(2)（晚 2 根），但它早于最近一次新高 → wait
        # i=7 新高（HL(2) 那根已过去）；i=8 起回落；i=10 确认 i=8 的低点为 HL(3)，晚于最近一次新高 → raised
        H = [10, 12, 11, 13, 14, 15, 15, 16, 15.5, 15.6, 15.7]
        L = [9, 10, 10.6, 11, 10.5, 12, 11.2, 11.3, 11.0, 11.4, 11.6]
        ev, snaps = small_run([('d%d' % i, 0, H[i], L[i], 0) for i in range(len(H))])
        self.assertEqual([(e['kind'], e['i'], e.get('g')) for e in ev if e['kind'] == 'guard'],
                         [('guard', 6, 1050), ('guard', 10, 1100)])
        self.assertEqual((snaps[5]['phase'], snaps[5]['hl_count']), ('advance', 1))
        self.assertEqual((snaps[6]['phase'], snaps[6]['hl_count'], snaps[6]['no_new_span']), ('wait', 2, 1))
        self.assertEqual((snaps[7]['phase'], snaps[7]['n']), ('advance', 4))
        self.assertEqual((snaps[9]['phase'], snaps[9]['no_new_span']), ('wait', 2))
        self.assertEqual((snaps[10]['phase'], snaps[10]['hl_count'], snaps[10]['no_new_span']), ('raised', 3, 3))
        self.assertEqual(small_waves(ev)[0]['hl'], 3)

    def test_big_hl_count_and_phase(self):
        T = TestBigEightSteps
        H = [_px(x) for x in T.H]
        L = [_px(x) for x in T.L]
        bigs, alive = big_run(H, L, T.SW)
        snaps = big_snaps(H, L, bigs, alive)
        for i in (5, 6, 7, 8):                      # 大波段停在 i=3 的高点，守护点没换过
            self.assertEqual((snaps[i]['hl_count'], snaps[i]['phase'], snaps[i]['no_new_span']), (1, 'wait', i - 3))
        self.assertEqual((snaps[9]['hl_count'], snaps[9]['phase']), (2, 'advance'))   # i=9 过前顶，换位 + 推进

    def test_relation_rules(self):
        s = dict(dir='UP', n=2, no_new_span=0, wave_age=3, hl_count=1, phase='advance')
        b = dict(dir='UP', n=9, no_new_span=10, wave_age=40, hl_count=2, phase='wait')
        self.assertEqual(layer_relation(None, None), dict(rel='none', small_below_big_high=None))
        self.assertEqual(layer_relation(s, None), dict(rel='small_only', small_below_big_high=None))
        self.assertEqual(layer_relation(None, b), dict(rel='small_gap', small_below_big_high=None))
        self.assertEqual(layer_relation(dict(s, dir='DN'), b), dict(rel='counter', small_below_big_high=None))
        # 小波段出生 3 根，大波段 10 根没刷新 → 这条小波段没过大波段前高
        self.assertEqual(layer_relation(s, b), dict(rel='same', small_below_big_high=True))
        # 大波段 2 根前刷新过（在这条小波段出生之后）→ 已经超过
        self.assertEqual(layer_relation(s, dict(b, no_new_span=2)), dict(rel='same', small_below_big_high=False))
        self.assertEqual(layer_relation(s, dict(b, no_new_span=3)), dict(rel='same', small_below_big_high=False))

    def test_walk_covers_all_states_and_relation_is_consistent(self):
        bars = TestBigInheritP28._walk()
        H = [_px(b[2]) for b in bars]
        L = [_px(b[3]) for b in bars]
        ev, ss = small_run(bars)
        bigs, alive = big_run(H, L, small_waves(ev))
        bs = big_snaps(H, L, bigs, alive)
        allb = bigs + [alive]
        seen = {'small': set(), 'big': set()}
        rels = set()
        for i in range(len(bars)):
            r = layer_relation(ss[i], bs[i])
            rels.add(r['rel'])
            self.assertNotEqual(r['rel'], 'small_only')          # 结构上不出现：小波段活着，大波段必然活着
            for L_, sn in (('small', ss[i]), ('big', bs[i])):
                if sn is None:
                    continue
                seen[L_].add(sn['phase'])
                self.assertEqual(sn['phase'] == 'advance', sn['no_new_span'] == 0)   # 进 = 本根创新高
            if r['rel'] != 'same':
                continue
            # 独立复算：大波段最近一次刷新（出生那根也算一次）早于这条小波段的出生 → 小波段没过大波段前高
            cur = next(w for w in allb if w['since'] <= i and (w.get('d') is None or i < w['d']))
            birth = i - ss[i]['wave_age']
            last_refresh = max([cur['b']] + [t for t in cur['newbars'] if t <= i])
            self.assertEqual(r['small_below_big_high'], last_refresh < birth, 'i=%d' % i)
        self.assertEqual(seen['small'], {'advance', 'raised', 'wait'})
        self.assertEqual(seen['big'], {'advance', 'raised', 'wait'})
        self.assertEqual(rels, {'none', 'small_gap', 'same', 'counter'})
        # 大波段快照里的 hl_count 与本子的换位记录一致
        for w in allb:
            end = w['d'] if w.get('d') is not None else len(bars) - 1
            for i in range(w['since'], end + (0 if w.get('d') is not None else 1)):
                self.assertEqual(bs[i]['hl_count'], 1 + sum(1 for m in w['moves'] if m['i'] <= i))


if __name__ == '__main__':
    unittest.main()
