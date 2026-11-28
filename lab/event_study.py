# -*- coding: utf-8 -*-
"""结构事件研究（第 3 步）：出生 / 击穿 / 死亡 / 过渡区结束之后 N 根的结构走向。

口径（全部按定义稿现行规则，逐根因果，不含未来信息）：
- 引擎：malf.core（small_run / small_waves / big_run / big_snaps / big_final_span）
- 事件日：只统计 2005-01-04 之后、且 i0 + 最大窗口仍在数据内的
- 窗口 N：5 / 10 / 20 / 40 / 60 / 90 / 120 / 180 / 250 根
- 结果只说结构：该层还活不活、有没有新生、同向还是反向、只数推进多少、隔了多少根

事件族：
A small_born   小波段出生（分 trans<=1 击穿即反手 / trans>=2 过渡区磨过）
B small_break  小波段守点击穿（= 小波段死亡那根）
C big_born     大波段出生（since 那根，分 by_kill 倒算继承 / 正常）
D big_dead     大波段死亡（守点击穿那根）
E tran_end     过渡区结束 / 重新站队（两层都空 → 至少一层有状态的当根）

输出 data/processed/history/event_study/summary.json（全部读数）
      data/processed/history/event_study/key_table.csv（手册用简表）
"""
import collections
import csv
import json
import os
import statistics
import sys
from array import array

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from malf.core import small_run, small_waves, big_run, big_snaps, big_final_span, _px

BARS = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'data', 'raw', 'history', 'bars_all_history.csv')
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'event_study')
START = '2005-01-04'
HZ = (5, 10, 20, 40, 60, 90, 120, 180, 250)


def med(xs):
    return statistics.median(xs) if xs else None


def rate(a, b):
    return round(100.0 * a / b, 1) if b else None


class Acc:
    """一族事件 × 一个窗口的计数器。"""

    def __init__(self):
        self.n = 0
        self.hit = 0          # 该窗口内发生目标事件（死 / 新生 / 回到过渡区）
        self.gaps = []        # 间隔根数
        self.adv = []         # 只数增量
        self.alive_at = 0     # 窗口末该层仍有状态
        self.same = 0         # 新生同向
        self.other = 0        # 新生反向
        self.life = []        # 死亡时的波段寿命（只数重心之外的根数）

    def add(self, hit=None, gap=None, adv=None, alive_at=None, same=None):
        self.n += 1
        if hit is not None:
            self.hit += int(bool(hit))
        if gap is not None:
            self.gaps.append(gap)
        if adv is not None:
            self.adv.append(adv)
        if alive_at is not None:
            self.alive_at += int(bool(alive_at))
        if same is not None:
            if same:
                self.same += 1
            else:
                self.other += 1

    def out(self):
        return dict(n=self.n,
                    rate=rate(self.hit, self.n),
                    gap_med=med(self.gaps),
                    adv_med=med(self.adv),
                    empty=round(100.0 - 100.0 * self.alive_at / self.n, 1) if self.n else None,
                    same=rate(self.same, self.same + self.other),
                    counter=rate(self.other, self.same + self.other))


def main():
    os.makedirs(OUT, exist_ok=True)
    # 结构按族预置：族 -> 窗口 -> Acc（另加 trans<=1 / >=2 两档 born）
    fams = ['small_born', 'small_born_fast', 'small_born_slow',
            'small_break', 'big_born', 'big_born_kill', 'big_dead', 'tran_end']
    C = {f: {h: Acc() for h in HZ} for f in fams}
    uni = set()
    bars_all = 0
    dates_seen = set()

    f = open(BARS, encoding='utf-8')
    rd = csv.DictReader(f)
    cur_sym, cur = None, []

    def run_symbol(sym, bars):
        nonlocal bars_all
        if len(bars) < 60:
            return
        uni.add(sym)
        bars_all += len(bars)
        H = [_px(b[2]) for b in bars]
        L = [_px(b[3]) for b in bars]
        dates_seen.update(b[0] for b in bars)
        ev, snaps_s = small_run(bars)
        SW = small_waves(ev)
        bigs, alive = big_run(H, L, SW)
        snaps_b = big_snaps(H, L, bigs, alive)
        n = len(bars)
        borns = [e for e in ev if e['kind'] == 'born']
        deaths = [e for e in ev if e['kind'] == 'dead']
        big_all = bigs + ([alive] if alive is not None else [])
        # since 升序才能 bisect；P28 倒算继承的 since = 死亡那根，所以必须先排序
        big_all.sort(key=lambda w: w['since'])
        for w in big_all:
            if w.get('d') is not None:
                w['final_span'] = w.get('final_span') or big_final_span(w, snaps_b)

        # 预先算好各层的出生 / 死亡顺序表，用于"之后第一个"查找
        sb = [w['b'] for w in SW]
        bb = [w['since'] for w in big_all]
        import bisect

        def next_after(lst, i0, left=False):
            j = bisect.bisect_left(lst, i0) if left else bisect.bisect_right(lst, i0)
            return j if j < len(lst) else None

        # A 小波段出生
        for k, w in enumerate(SW):
            i0 = w['b']
            if bars[i0][0] < START:
                continue
            e = borns[k]
            quick = e['trans'] <= 3
            d0 = w['d']
            nxt = next_after(sb, i0)
            for h in HZ:
                if i0 + h >= n:
                    continue
                hit = d0 is not None and d0 - i0 <= h
                adv = (w['n'] - 1) if hit else (snaps_s[i0 + h]['n'] - 1)
                alive_now = snaps_s[i0 + h] is not None
                for fam in ('small_born', 'small_born_fast' if quick else 'small_born_slow'):
                    C[fam][h].add(hit=hit, adv=adv, alive_at=alive_now)

        # B 小波段守点击穿
        for k, w in enumerate(SW):
            if w['d'] is None:
                continue
            i0 = w['d']
            if bars[i0][0] < START:
                continue
            for h in HZ:
                if i0 + h >= n:
                    continue
                nxt = next_after(sb, i0)
                hit = nxt is not None and sb[nxt] - i0 <= h
                gap = (sb[nxt] - i0) if hit else None
                same = (SW[nxt]['dir'] == w['dir']) if hit else None
                C['small_break'][h].add(hit=hit, gap=gap, same=same,
                                        alive_at=snaps_s[i0 + h] is not None)

        # C 大波段出生
        for w in big_all:
            i0 = w['since']
            if i0 >= n or bars[i0][0] < START:
                continue
            by_kill = w.get('by_kill', False)
            for h in HZ:
                if i0 + h >= n:
                    continue
                hit = w.get('d') is not None and w['d'] - i0 <= h
                snp = snaps_b[i0 + h]
                adv = (snp['n'] - w.get('cnt0', 1)) if (snp is not None and not hit) else (w['cnt'] - w.get('cnt0', 1))
                alive_now = snp is not None
                for fam in ('big_born', 'big_born_kill' if by_kill else 'big_born'):
                    C[fam][h].add(hit=hit, adv=adv, alive_at=alive_now)

        # D 大波段死亡
        for w in bigs:
            i0 = w['d']
            if bars[i0][0] < START:
                continue
            for h in HZ:
                if i0 + h >= n:
                    continue
                # bisect_left：把 P28 当根倒算继承的新大波段算进来（gap 可为 0）
                nxt = next_after(bb, i0, left=True)
                hit = nxt is not None and bb[nxt] - i0 <= h
                gap = (bb[nxt] - i0) if hit else None
                same = (big_all[nxt]['dir'] == w['dir']) if hit else None
                C['big_dead'][h].add(hit=hit, gap=gap, same=same,
                                     alive_at=snaps_b[i0 + h] is not None)

        # E 过渡区结束 / 重新站队
        empty = [(snaps_s[i] is None and snaps_b[i] is None) for i in range(n)]
        for i in range(1, n):
            if empty[i] or not empty[i - 1]:
                continue
            if bars[i][0] < START:
                continue
            # 上一段过渡区长度
            j = i - 1
            while j >= 0 and empty[j]:
                j -= 1
            tlen = i - 1 - j
            for h in HZ:
                if i + h >= n:
                    continue
                back = any(empty[i + t] for t in range(1, h + 1))
                C['tran_end'][h].add(hit=back, gap=tlen, alive_at=snaps_b[i] is not None)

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

    summary = dict(window=dict(start=START, end=max(dates_seen), universe=len(uni), bars=bars_all,
                               days=len(dates_seen), horizons=list(HZ)),
                   families={fam: {str(h): C[fam][h].out() for h in HZ} for fam in fams})
    json.dump(summary, open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    with open(os.path.join(OUT, 'key_table.csv'), 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['family', 'N', 'n', 'rate', 'gap_med', 'adv_med', 'empty', 'same', 'counter'])
        for fam in fams:
            for h in HZ:
                o = C[fam][h].out()
                w.writerow([fam, h, o['n'], o['rate'], o['gap_med'], o['adv_med'], o['empty'],
                            o['same'], o['counter']])
    print(json.dumps(summary['window'], ensure_ascii=False))
    for fam in fams:
        cells = ['%s根 %s%%' % (h, C[fam][h].out()['rate']) for h in (20, 60, 120)]
        print('%-16s %s' % (fam, ' | '.join(cells)))


if __name__ == '__main__':
    main()
