# -*- coding: utf-8 -*-
"""按日全市场宽度：MALF 的**下游观察层**，不是 MALF 原生输出（不排序、不打分、不产生动作）。

用法（工作台根目录）：
    python lab/breadth_daily.py [bars_csv] [out_dir]
默认 data/raw/bars_all.csv -> data/processed/breadth/

产出：
    breadth_daily.csv   逐日宽度（一天一行）
    breadth_daily.json  同上，带 meta 口径说明

横截面口径：
- 分母 n = 当日有 K 线的标的数（停牌当日不计入，5.3）。
- 大/小两层各自报「活着的方向占比」，绝不合成一个分（4.6.8）。
- 四格关系用 layer_relation（P30）；same 里再分「小波段过没过大波段前高」。
- 三态只统计活着的日线（4.6.8 定义）；停在 ≥5 根的比例另给一列（结构描述，不是阈值）。
- 分位均值用 4.3.3 同一公式：严格小于、终止不晚于当日、池不足 30 条为 None；
  大波段临终未推进按裁决甲（同根推进+击穿冻 0，P31，malf/core.py big_final_span）。
- 同日死亡扎堆：系统性下跌日一天死一大批，序列宜看变化，不宜当独立样本（4.3.2 已登记）。

编码：数组用 array('i') 铺平存储，避免 550 万条 dict 占满内存。
"""
import bisect
import collections
import csv
import json
import os
import sys
from array import array

sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf.core import small_run, small_waves, big_run, big_snaps, big_final_span, _px, layer_relation

BARS = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'data', 'raw', 'bars_all.csv')
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, 'data', 'processed', 'breadth')
POOL_MIN = 30                                   # 4.3.3：池内不足 30 条返回 None
D_UP, D_DN, D_NONE = 1, -1, 0
PH = {'advance': 0, 'raised': 1, 'wait': 2}     # 三态编码
REL = {'none': 0, 'same': 1, 'counter': 2, 'small_gap': 3, 'small_only': 4}

# ---------------------------------------------------------------- 读数据
rows = collections.defaultdict(list)
with open(BARS, encoding='utf-8') as fh:
    for x in csv.DictReader(fh):
        rows[x['symbol']].append((x['date'], float(x['open']), float(x['high']),
                                  float(x['low']), float(x['close'])))
for k in rows:
    rows[k].sort(key=lambda t: t[0])
print('读入 %s：%d 只，%d 根日线' % (os.path.basename(BARS), len(rows), sum(len(v) for v in rows.values())))


# ---------------------------------------------------------------- 逐日桶（横截面容器）
BUCKETS = {}


def bucket(date):
    b = BUCKETS.get(date)
    if b is None:
        b = BUCKETS[date] = {
            's_dir': array('i'), 's_n': array('i'), 's_span': array('i'), 's_ph': array('i'),
            'rel': array('i'), 'sbh': array('b'),
            'b_dir': array('i'), 'b_n': array('i'), 'b_span': array('i'), 'b_ph': array('i'),
        }
    return b


# ---------------------------------------------------------------- 分位池（与 ExpandingPool 同口径，自带，避免跨版本签名差异）
class Pool:
    """严格小于的扩展窗池：按死亡日推进，池 = 终止时间不晚于当日的已死波段（P25）。"""

    def __init__(self, waves, key):
        self.q = sorted(((w['dd'], w['dir'], w[key], w['final_span']) for w in waves),
                        key=lambda t: t[0])
        self.k = 0
        self.last = None
        self.n = {'UP': [], 'DN': []}
        self.s = {'UP': [], 'DN': []}

    def before(self, date, d):
        if self.last is not None and date < self.last:
            raise ValueError('池只能按日期前进：%s < %s' % (date, self.last))
        q = self.q
        while self.k < len(q) and q[self.k][0] <= date:
            _, dd, vn, vsp = q[self.k]
            bisect.insort(self.n[dd], vn)
            bisect.insort(self.s[dd], vsp)
            self.k += 1
        self.last = date
        return self.n[d], self.s[d]


def rank(vals, x):
    """4.3.3：严格小于；池不足 30 条返回 None。"""
    if len(vals) < POOL_MIN:
        return None
    return bisect.bisect_left(vals, x) / len(vals)


# ---------------------------------------------------------------- 逐标的跑引擎，铺进桶
dead_s, dead_b = [], []
for s in sorted(rows):
    bars = rows[s]
    dates = [b[0] for b in bars]
    H = [_px(b[2]) for b in bars]
    L = [_px(b[3]) for b in bars]
    ev, ss = small_run(bars)
    SW = small_waves(ev)
    bigs, alive = big_run(H, L, SW)
    bs = big_snaps(H, L, bigs, alive)

    for w in SW:
        if w['d'] is not None:
            dead_s.append(dict(dd=dates[w['d']], dir=w['dir'], n=w['n'], final_span=w['final_span']))
    for w in bigs:
        dead_b.append(dict(dd=dates[w['d']], dir=w['dir'], cnt=w['cnt'],
                           final_span=big_final_span(w, bs)))

    for i, date in enumerate(dates):
        sn, bn = ss[i], bs[i]
        r = layer_relation(sn, bn)
        b = bucket(date)
        if sn is None:
            b['s_dir'].append(D_NONE); b['s_n'].append(-1); b['s_span'].append(-1); b['s_ph'].append(-1)
        else:
            b['s_dir'].append(D_UP if sn['dir'] == 'UP' else D_DN)
            b['s_n'].append(sn['n']); b['s_span'].append(sn['no_new_span']); b['s_ph'].append(PH[sn['phase']])
        b['rel'].append(REL[r['rel']])
        b['sbh'].append(-1 if r['small_below_big_high'] is None else (1 if r['small_below_big_high'] else 0))
        if bn is None:
            b['b_dir'].append(D_NONE); b['b_n'].append(-1); b['b_span'].append(-1); b['b_ph'].append(-1)
        else:
            b['b_dir'].append(D_UP if bn['dir'] == 'UP' else D_DN)
            b['b_n'].append(bn['n']); b['b_span'].append(bn['no_new_span']); b['b_ph'].append(PH[bn['phase']])

print('铺进桶：%d 个交易日，%d 条标的日' % (len(BUCKETS), sum(len(b['s_dir']) for b in BUCKETS.values())))
print('已死波段池：小波段 %d 条、大波段 %d 条' % (len(dead_s), len(dead_b)))

pool_s = Pool(dead_s, 'n')
pool_b = Pool(dead_b, 'cnt')

# ---------------------------------------------------------------- 逐日汇总
DAILY = []
for date in sorted(BUCKETS):
    b = BUCKETS[date]
    s_dir, s_n, s_span, s_ph = b['s_dir'], b['s_n'], b['s_span'], b['s_ph']
    rel, sbh = b['rel'], b['sbh']
    b_dir, b_n, b_span, b_ph = b['b_dir'], b['b_n'], b['b_span'], b['b_ph']
    n = len(s_dir)

    c_s = collections.Counter(s_dir)
    c_b = collections.Counter(b_dir)
    c_rel = collections.Counter(rel)
    c_sp = collections.Counter(p for d, p in zip(s_dir, s_ph) if d != D_NONE)
    c_bp = collections.Counter(p for d, p in zip(b_dir, b_ph) if d != D_NONE)
    same_total = c_rel[REL['same']]
    same_up = sum(1 for r, x in zip(rel, sbh) if r == REL['same'] and x == 0)
    same_below = sum(1 for r, x in zip(rel, sbh) if r == REL['same'] and x == 1)

    sn_sum = sn_cnt = sspan_sum = sspan_cnt = 0
    bn_sum = bn_cnt = bspan_sum = bspan_cnt = 0
    s_ge5 = b_ge5 = 0
    spn_sum = spn_cnt = sps_sum = sps_cnt = 0
    bpn_sum = bpn_cnt = bps_sum = bps_cnt = 0
    pool_sn = {d: pool_s.before(date, d) for d in ('UP', 'DN')}
    pool_bn = {d: pool_b.before(date, d) for d in ('UP', 'DN')}

    for i in range(n):
        sd, sn_, ssp = s_dir[i], s_n[i], s_span[i]
        if sd != D_NONE:
            sn_sum += sn_; sn_cnt += 1
            sspan_sum += ssp; sspan_cnt += 1
            if ssp >= 5:
                s_ge5 += 1
            vals_n, vals_s = pool_sn['UP' if sd == D_UP else 'DN']
            v = rank(vals_n, sn_)
            if v is not None:
                spn_sum += v; spn_cnt += 1
            v = rank(vals_s, ssp)
            if v is not None:
                sps_sum += v; sps_cnt += 1
        bd, bn_, bsp = b_dir[i], b_n[i], b_span[i]
        if bd != D_NONE:
            bn_sum += bn_; bn_cnt += 1
            bspan_sum += bsp; bspan_cnt += 1
            if bsp >= 5:
                b_ge5 += 1
            vals_n, vals_s = pool_bn['UP' if bd == D_UP else 'DN']
            v = rank(vals_n, bn_)
            if v is not None:
                bpn_sum += v; bpn_cnt += 1
            v = rank(vals_s, bsp)
            if v is not None:
                bps_sum += v; bps_cnt += 1

    def sh(num, den=n):
        return round(num / den, 4) if den else None

    def mean(tot, cnt):
        return round(tot / cnt, 4) if cnt else None

    DAILY.append(dict(
        date=date, n=n,
        big_up=c_b[D_UP], big_dn=c_b[D_DN], big_none=c_b[D_NONE],
        big_up_sh=sh(c_b[D_UP]), big_dn_sh=sh(c_b[D_DN]),
        small_up=c_s[D_UP], small_dn=c_s[D_DN], small_none=c_s[D_NONE],
        small_up_sh=sh(c_s[D_UP]), small_dn_sh=sh(c_s[D_DN]),
        rel_same=c_rel[REL['same']], rel_counter=c_rel[REL['counter']],
        rel_small_gap=c_rel[REL['small_gap']], rel_none=c_rel[REL['none']],
        rel_small_only=c_rel[REL['small_only']],
        rel_same_sh=sh(c_rel[REL['same']]),
        same_over=same_up, same_below=same_below, same_below_sh=sh(same_below, same_total or 1),
        small_adv_sh=sh(c_sp[0], sum(c_sp.values()) or 1),
        small_raised_sh=sh(c_sp[1], sum(c_sp.values()) or 1),
        small_wait_sh=sh(c_sp[2], sum(c_sp.values()) or 1),
        big_adv_sh=sh(c_bp[0], sum(c_bp.values()) or 1),
        big_raised_sh=sh(c_bp[1], sum(c_bp.values()) or 1),
        big_wait_sh=sh(c_bp[2], sum(c_bp.values()) or 1),
        small_n_mean=mean(sn_sum, sn_cnt), small_span_mean=mean(sspan_sum, sspan_cnt),
        big_n_mean=mean(bn_sum, bn_cnt), big_span_mean=mean(bspan_sum, bspan_cnt),
        small_span_ge5_sh=sh(s_ge5, sn_cnt), big_span_ge5_sh=sh(b_ge5, bn_cnt),
        small_pct_n_mean=mean(spn_sum, spn_cnt), small_pct_span_mean=mean(sps_sum, sps_cnt),
        big_pct_n_mean=mean(bpn_sum, bpn_cnt), big_pct_span_mean=mean(bps_sum, bps_cnt),
    ))

os.makedirs(OUT, exist_ok=True)
COLS = list(DAILY[0].keys())
with open(os.path.join(OUT, 'breadth_daily.csv'), 'w', encoding='utf-8', newline='') as fh:
    w = csv.DictWriter(fh, fieldnames=COLS)
    w.writeheader()
    w.writerows(DAILY)

meta = dict(
    source=os.path.basename(BARS), symbols=len(rows),
    bars=sum(len(v) for v in rows.values()),
    date_from=DAILY[0]['date'], date_to=DAILY[-1]['date'], days=len(DAILY),
    dead_small=len(dead_s), dead_big=len(dead_b),
    pool_min=POOL_MIN, price_compare_policy='hfq_x100_halfup_v1',
    note='MALF 下游观察层：分母=当日有 K 线的标的数；两层各自统计、不合成；'
         '分位=严格小于扩展池（终止不晚于当日，池<30 为 None）；'
         '大波段临终未推进按 P31 裁决甲（同根推进+击穿冻 0）；不排序、不打分、不产生动作。',
)
with open(os.path.join(OUT, 'breadth_daily.json'), 'w', encoding='utf-8') as fh:
    json.dump(dict(meta=meta, daily=DAILY), fh, ensure_ascii=False)

print('-> %s' % os.path.join(OUT, 'breadth_daily.csv'))
print('-> %s' % os.path.join(OUT, 'breadth_daily.json'))
print('日期 %s ~ %s，%d 个交易日' % (meta['date_from'], meta['date_to'], meta['days']))
first, last = DAILY[0], DAILY[-1]
print('首日：大波段 涨 %.1f%% / 跌 %.1f%%；小波段 涨 %.1f%% / 跌 %.1f%%；同向 %.1f%%' % (
    100 * first['big_up_sh'], 100 * first['big_dn_sh'],
    100 * first['small_up_sh'], 100 * first['small_dn_sh'], 100 * first['rel_same_sh']))
print('末日：大波段 涨 %.1f%% / 跌 %.1f%%；小波段 涨 %.1f%% / 跌 %.1f%%；同向 %.1f%%' % (
    100 * last['big_up_sh'], 100 * last['big_dn_sh'],
    100 * last['small_up_sh'], 100 * last['small_dn_sh'], 100 * last['rel_same_sh']))
