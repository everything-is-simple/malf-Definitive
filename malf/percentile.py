# -*- coding: utf-8 -*-
"""分位：扩展窗历史池（P10 时点纪律 + P24/P25 契约，2026-11-26 签署对齐）。

口径（与当前稿 4.3.3 一致）：
- 历史库 = 已死的同类波段的冻结读数；级别（小/大）与方向各建一个池；全市场不分层（P7）。
- 时点纪律：某根 bar 上的分位，用**死亡日期不晚于该 bar 日期**的波段（含当日，跨股同日
  死亡的波段可用；扩展窗，无未来函数）。
- 比较方向：严格小于 count(x_i < x) / N，分位取值 [0, 1]；当前值高于全部历史样本时可为 1。
- 门槛：池内不足 MIN_POOL 条样本返回 None，不 fallback、不补零、不扩大范围。
- 两个分位的历史样本：
    pct_n     当前新高第几只 n  在池内"最终只数 final_n"里的排位
    pct_span  当前未推进时长     在池内"临终未推进 final_span"（死亡那根收盘时的冻结读数，
              不是全程最大）里的排位
用法：
    pool = ExpandingPool(waves)            # waves: 可迭代 dict(dir, dd=死亡日期str或None,
                                           #       final_span)，读数字段默认 n，大波段用
                                           #       ExpandingPool(waves, 'cnt')
    sorted_n, sorted_span = pool.before(date, 'UP')
    p = pct(sorted_n, x)

性能（v1.1，2026-12-01）：全历史池达百万级，逐条 insort 维护大列表是 O(N) 挪位，
全量跑实测慢约 600 倍（43.8s/只 vs 0.07s/只，见 07-证据/16）。改为**小值域计数器**：
- 池状态 = 当前前缀内各取值的计数（值域很小：n / span / cnt 都是小整数）；
- 查询 #(v < x) = 对计数表按值求和，与对同内容升序列表 bisect_left 逐元素等价
  （tests 含两实现随机流逐查询对照 + 314 只 smoke 逐字节对照）；
- seek 双向增量：标的间起始日前跳逐条加入、后跳逐条移除，不再整池重排。
对外 API 不变：before() 返回带 __len__ / count_less 的视图，pct() 同时接受列表与视图。
"""
from bisect import bisect_left, bisect_right, insort

MIN_POOL = 30          # 4.3.3：不足 30 条样本返回 None


def pct(sorted_vals, x):
    """严格小于：返回 #(v < x) / N；不足 MIN_POOL 条返回 None。

    sorted_vals 接受两种形态：
    - 升序列表（旧用法，bisect_left 计数）；
    - ExpandingPool.before() 返回的 _PoolView（count_less 计数）。
    两形态对同一池状态给出同一结果（tests 对照覆盖）。
    """
    count_less = getattr(sorted_vals, "count_less", None)
    if count_less is not None:
        n = len(sorted_vals)
        if n < MIN_POOL:
            return None
        return round(count_less(x) / n, 4)
    if len(sorted_vals) < MIN_POOL:
        return None
    return round(bisect_left(sorted_vals, x) / len(sorted_vals), 4)


class _PoolView(object):
    """池当前前缀一个键（读数或未推进时长）的只读视图。

    __len__ = 前缀波段条数 N；count_less(x) = 前缀内取值严格小于 x 的条数。
    与「同样条的升序列表 + bisect_left」逐查询等价。
    迭代 / 判等按展开后的升序列表语义（与旧版返回的内部排序列表一致）；
    全历史池上请勿展开（O(N)），仅小池测试使用。
    """

    __slots__ = ("_vals", "_cnts", "_n")

    def __init__(self, vals, cnts, n):
        self._vals = vals
        self._cnts = cnts
        self._n = n

    def __len__(self):
        return self._n

    def count_less(self, x):
        i = bisect_left(self._vals, x)
        cnts = self._cnts
        vals = self._vals
        total = 0
        for j in range(i):
            total += cnts[vals[j]]
        return total

    def _expand(self):
        out = []
        for v in self._vals:
            out.extend([v] * self._cnts[v])
        return out

    def __iter__(self):
        return iter(self._expand())

    def __getitem__(self, idx):
        return self._expand()[idx]

    def __eq__(self, other):
        if isinstance(other, _PoolView):
            return (self._n == other._n and self._vals == other._vals
                    and self._cnts == other._cnts)
        if isinstance(other, list):
            return self._expand() == other
        return NotImplemented


class ExpandingPool:
    """按死亡日期扩展历史池。调用方须按查询日期递增；同日查询共享同一截止池。

    内部状态（v1.1）：每个方向维护当前前缀下标 i 与两个键（count_key / final_span）
    的「取值 -> 条数」计数表 + 升序取值表。值域小，插拔一条 O(值域)；查询 O(值域)。
    """

    def __init__(self, waves, count_key='n'):
        self._ck = count_key
        self._deaths = {}
        self._dd = {}
        self._cur = {}
        for d in ('UP', 'DN'):
            self._deaths[d] = sorted((w for w in waves if w['dir'] == d and w.get('dd') is not None),
                                     key=lambda w: w['dd'])
            self._dd[d] = [w['dd'] for w in self._deaths[d]]
            self._cur[d] = dict(i=0, vals_n=[], cnts_n={}, vals_s=[], cnts_s={})

    def _apply(self, d, w, sign):
        c = self._cur[d]
        for vals_key, cnts_key, key in (('vals_n', 'cnts_n', self._ck),
                                        ('vals_s', 'cnts_s', 'final_span')):
            vals = c[vals_key]
            cnts = c[cnts_key]
            v = w[key]
            if sign > 0:
                if v not in cnts:
                    insort(vals, v)
                cnts[v] = cnts.get(v, 0) + 1
            else:
                cnts[v] -= 1
                if cnts[v] == 0:
                    del cnts[v]
                    vals.remove(v)

    def seek(self, date):
        """把池重置到「死亡日 <= date」的前缀（v1.1：逐标的顺序查询时，每只标的起始日调用一次）。

        双向增量：前跳逐条加入，后跳逐条移除；结果与从起点用 before() 逐日推进到 date
        的池逐元素相同（tests 截断重放 + 两实现随机流对照覆盖）。
        """
        for d in ('UP', 'DN'):
            k = bisect_right(self._dd[d], date)
            c = self._cur[d]
            deaths = self._deaths[d]
            while c['i'] < k:
                self._apply(d, deaths[c['i']], +1)
                c['i'] += 1
            while c['i'] > k:
                c['i'] -= 1
                self._apply(d, deaths[c['i']], -1)

    def before(self, date, d):
        c = self._cur[d]
        deaths = self._deaths[d]
        while c['i'] < len(deaths) and deaths[c['i']]['dd'] <= date:
            self._apply(d, deaths[c['i']], +1)
            c['i'] += 1
        # 每次调用重建视图（视图持有实时 N；缓存会在池前进后给出过期 N）
        return (_PoolView(c['vals_n'], c['cnts_n'], c['i']),
                _PoolView(c['vals_s'], c['cnts_s'], c['i']))
