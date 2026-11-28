# -*- coding: utf-8 -*-
"""事件研究第二层：条件分组（方向 / 发生时两层关系 / 板块 / 年份）。

不改第一层（lab/event_study.py）的口径与读数，只把同一个事件再按四个维度拆开。
事件与窗口定义同 lab/event_study.py：
A small_born  小波段出生（该波段 N 根内是否死）
B small_break 小波段守护点击穿（N 根内是否新生、新生同向/反向）
C big_born    大波段出生（N 根内是否死）
D big_dead    大波段死亡（N 根内是否出现新大波段、同向/反向）

分组维度：
dir    UP / DN
rel    事件那根上"小波段 vs 大波段"的关系：same / counter / small_gap（小空大在）/ none / small_only
board  主板 / 创业板 / 科创板 / 北交所
year   2005 … 2026（只统计事件年）

输出 data/processed/history/event_study2/summary.json
用法：python lab/event_study2.py [bars.csv]
"""
import bisect
import collections
import csv
import json
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from malf.core import small_run, small_waves, big_run, big_snaps, big_final_span, _px, layer_relation

BARS = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'data', 'raw', 'history', 'bars_all_history.csv')
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'event_study2')
START = '2005-01-04'
HZ = (5, 10, 20, 40, 60, 90, 120, 180, 250)
FAMS = ('small_born', 'small_break', 'big_born', 'big_dead')
DIMS = ('dir', 'rel', 'cross', 'board', 'year')


def med(xs):
    return statistics.median(xs) if xs else None


class Cell:
    __slots__ = ('n', 'hit', 'same', 'other', 'adv', 'alive')

    def __init__(self):
        self.n = self.hit = self.same = self.other = self.alive = 0
        self.adv = []

    def add(self, hit=None, same=None, adv=None, alive=None):
        self.n += 1
        if hit is not None:
            self.hit += int(bool(hit))
        if same is not None:
            if same:
                self.same += 1
            else:
                self.other += 1
        if adv is not None:
            self.adv.append(adv)
        if alive is not None:
            self.alive += int(bool(alive))

    def out(self):
        return dict(n=self.n,
                    rate=round(100.0 * self.hit / self.n, 1) if self.n else None,
                    same=round(100.0 * self.same / (self.same + self.other), 1) if (self.same + self.other) else None,
                    counter=round(100.0 * self.other / (self.same + self.other), 1) if (self.same + self.other) else None,
                    adv_med=med(self.adv),
                    empty=round(100.0 - 100.0 * self.alive / self.n, 1) if self.n else None)


def board_of(sym):
    code = sym.split('.')[0]
    if code[:3] in ('688', '689'):
        return '科创板'
    if code[:3] in ('300', '301'):
        return '创业板'
    if code[0] in ('4', '8') or code[:2] == '92':
        return '北交所'
    return '主板'


def rel_at(sn, bn):
    try:
        return layer_relation(sn, bn)['rel']
    except KeyError:
        return 'none'


C = collections.defaultdict(Cell)      # (fam, dim, value, horizon) -> Cell


def put(fam, keys, h, **kw):
    for dim, val in keys:
        C[(fam, dim, val, h)].add(**kw)


def main():
    os.makedirs(OUT, exist_ok=True)
    uni, bars_all, dates = set(), 0, set()
    f = open(BARS, encoding='utf-8')
    rd = csv.DictReader(f)
    cur_sym, cur = None, []

    def run_symbol(sym, bars):
        nonlocal bars_all
        if len(bars) < 60:
            return
        uni.add(sym)
        bars_all += len(bars)
        dates.update(b[0] for b in bars)
        H = [_px(b[2]) for b in bars]
        L = [_px(b[3]) for b in bars]
        ev, snaps_s = small_run(bars)
        SW = small_waves(ev)
        bigs, alive = big_run(H, L, SW)
        snaps_b = big_snaps(H, L, bigs, alive)
        n = len(bars)
        board = board_of(sym)
        borns = [e for e in ev if e['kind'] == 'born']
        big_all = bigs + ([alive] if alive is not None else [])
        # since 序列必须升序才能用 bisect（倒算继承的 since 是死亡那根，与条数顺序不一定一致）
        big_all.sort(key=lambda w: w['since'])
        for w in big_all:
            if w.get('d') is not None:
                w['final_span'] = w.get('final_span') or big_final_span(w, snaps_b)
        sb = [w['b'] for w in SW]
        bb = [w['since'] for w in big_all]
        keys_of = lambda i0, dr, fam: (('dir', dr), ('rel', rel_at(snaps_s[i0], snaps_b[i0])),
                                       ('cross', cross_val(fam, i0, dr)),
                                       ('board', board), ('year', bars[i0][0][:4]))

        def cross_val(fam, i0, dr):
            """事件那根上'另一层'的方向：同向 / 反向 / 空仓。"""
            if fam in ('small_born', 'small_break'):
                sn = snaps_b[i0]
                pre = 'big'
            elif fam == 'big_born':
                sn = snaps_s[i0]
                pre = 'small'
            else:                       # big_dead：看死亡那根小波段层的状态（决定是否同根倒算继承）
                sn = snaps_s[i0]
                pre = 'small'
            if sn is None:
                return pre + '_none'
            return pre + ('_same' if sn['dir'] == dr else '_counter')

        # A 小波段出生
        for k, w in enumerate(SW):
            i0 = w['b']
            if bars[i0][0] < START:
                continue
            keys, d0 = keys_of(i0, w['dir'], 'small_born'), w['d']
            for h in HZ:
                if i0 + h >= n:
                    continue
                hit = d0 is not None and d0 - i0 <= h
                adv = (w['n'] - 1) if hit else (snaps_s[i0 + h]['n'] - 1)
                put('small_born', keys, h, hit=hit, adv=adv, alive=snaps_s[i0 + h] is not None)

        # B 小波段击穿
        for w in SW:
            if w['d'] is None:
                continue
            i0 = w['d']
            if bars[i0][0] < START:
                continue
            keys = keys_of(i0, w['dir'], 'small_break')
            nxt = bisect.bisect_right(sb, i0)
            for h in HZ:
                if i0 + h >= n:
                    continue
                hit = nxt < len(sb) and sb[nxt] - i0 <= h
                same = (SW[nxt]['dir'] == w['dir']) if hit else None
                put('small_break', keys, h, hit=hit, same=same,
                    alive=snaps_s[i0 + h] is not None)

        # C 大波段出生
        for w in big_all:
            i0 = w['since']
            if i0 >= n or bars[i0][0] < START:
                continue
            keys = keys_of(i0, w['dir'], 'big_born')
            d0 = w.get('d')
            for h in HZ:
                if i0 + h >= n:
                    continue
                hit = d0 is not None and d0 - i0 <= h
                snp = snaps_b[i0 + h]
                adv = (snp['n'] - w.get('cnt0', 1)) if (snp is not None and not hit) else (w['cnt'] - w.get('cnt0', 1))
                put('big_born', keys, h, hit=hit, adv=adv, alive=snp is not None)

        # D 大波段死亡
        for w in bigs:
            i0 = w['d']
            if bars[i0][0] < START:
                continue
            keys = keys_of(i0, w['dir'], 'big_dead')
            # 用 bisect_left：P28 倒算继承的新大波段 since 就是死亡那根，必须算进来
            nxt = bisect.bisect_left(bb, i0)
            for h in HZ:
                if i0 + h >= n:
                    continue
                hit = nxt < len(bb) and bb[nxt] - i0 <= h
                same = (big_all[nxt]['dir'] == w['dir']) if hit else None
                put('big_dead', keys, h, hit=hit, same=same,
                    alive=snaps_b[i0 + h] is not None)

    for row in rd:
        s = row['symbol']
        if s != cur_sym:
            if cur_sym is not None:
                run_symbol(cur_sym, cur)
            cur_sym, cur = s, []
        cur.append((row['date'], float(row['open']), float(row['high']),
                    float(row['low']), float(row['close'])))
    if cur_sym is not None:
        run_symbol(cur_sym, cur)
    f.close()

    by = {dim: collections.defaultdict(dict) for dim in DIMS}
    for (fam, dim, val, h), cell in C.items():
        by[dim].setdefault(val, {}).setdefault(fam, {})[str(h)] = cell.out()

    summary = dict(window=dict(start=START, end=max(dates), universe=len(uni), bars=bars_all,
                               days=len(dates), horizons=list(HZ)),
                   by={d: dict(by[d]) for d in DIMS})
    json.dump(summary, open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)

    # 控制台摘要：只打要进文档的几组
    def show(dim, fam, h, vals=None):
        src = by[dim]
        for v in (vals or sorted(src)):
            o = src.get(v, {}).get(fam, {}).get(str(h))
            if o:
                print('%-6s %-12s %-8s %3s根 n=%-7d rate=%-6s same=%-6s counter=%-6s' %
                      (dim, str(v), fam, h, o['n'], o['rate'], o['same'], o['counter']))

    print('== 击穿后 20 根：按事件那根的两层关系')
    show('rel', 'small_break', 20)
    print('== 击穿后 20 根：按事件那根大波段的方向')
    show('cross', 'small_break', 20)
    print('== 击穿后 60 根：按事件那根大波段的方向')
    show('cross', 'small_break', 60)
    print('== 大波段出生 20 根：按事件那根小波段的方向')
    show('cross', 'big_born', 20)
    print('== 大波段死亡 60 根：按事件那根小波段的方向')
    show('cross', 'big_dead', 60)
    print('== 击穿后 20 根：按方向')
    show('dir', 'small_break', 20)
    print('== 大波段出生：按方向（20 / 60 根内死）')
    show('dir', 'big_born', 20)
    show('dir', 'big_born', 60)
    print('== 大波段出生：按出生时两层关系（20 根）')
    show('rel', 'big_born', 20)
    print('== 大波段死亡后 60 根：按方向')
    show('dir', 'big_dead', 60)
    print('== 按板块（20 根内死 / 新生）')
    for fam in ('small_born', 'big_born', 'small_break', 'big_dead'):
        show('board', fam, 20)
    print('== 按年份：小波段出生 20 根内死率')
    show('year', 'small_born', 20)


if __name__ == '__main__':
    main()
