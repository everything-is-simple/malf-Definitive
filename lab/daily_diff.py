# -*- coding: utf-8 -*-
"""每日状态迁移 diff：拿今天和上一份 state_<日期>.csv 逐只比对，出"今天谁变了"。

只比对"状态的迁移"，不比对读数增量（只数 +1 是推进账本，不是状态变化）。
比对字段：
  big_dir   大波段换向 / 进出（UP / DN / 空）
  big_phase 大波段三态（进 / 守已抬 / 等）
  small_dir 小波段换向 / 进出
  small_phase 小波段三态
  rel       两层关系四格
输出：
  data/processed/history/daily/diff_<日期>.csv   long 格式：一只一个字段一行
  data/processed/history/daily/diff_<日期>.json  汇总（各字段变化只数、换向明细）
  data/processed/history/daily/last_diff.json    最近一次
用法：
  python lab\\daily_diff.py [当日 state csv]       # 单独跑
  daily_state.py 出表后自动调用 write_diff()
"""
import collections
import csv
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FIELDS = [
    ('big_dir', '大波段换向'),
    ('big_phase', '大波段三态'),
    ('small_dir', '小波段换向'),
    ('small_phase', '小波段三态'),
    ('rel', '两层关系'),
]
DIR = {'UP': 'UP', 'DN': 'DN', '': '空'}


def _read(path):
    with open(path, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def _prev_path(cur_path):
    d = os.path.dirname(cur_path)
    cur = os.path.basename(cur_path)[len('state_'):-len('.csv')]
    dates = sorted(f[len('state_'):-len('.csv')] for f in os.listdir(d)
                   if f.startswith('state_') and f.endswith('.csv'))
    older = [x for x in dates if x < cur]
    return os.path.join(d, 'state_%s.csv' % older[-1]) if older else None


def write_diff(cur_csv, out_dir=None, verbose=True):
    """返回汇总 dict（无上一份则返回 None）。"""
    out_dir = out_dir or os.path.dirname(cur_csv)
    prev = _prev_path(cur_csv)
    if prev is None:
        if verbose:
            print('   diff：没有上一份 state_*.csv，跳过')
        return None
    cur_date = os.path.basename(cur_csv)[len('state_'):-len('.csv')]
    prev_date = os.path.basename(prev)[len('state_'):-len('.csv')]
    cur = {r['sym']: r for r in _read(cur_csv)}
    old = {r['sym']: r for r in _read(prev)}

    rows = collections.Counter()
    by_field = collections.Counter()
    turns = collections.Counter()          # DN→UP / UP→DN
    rel_move = collections.Counter()       # 前→后
    both = 0
    skip_stale = 0
    for s, c in cur.items():
        o = old.get(s)
        if o is None:                      # 新出现在表里（新上市）
            continue
        if c.get('stale') != '0' or o.get('stale') != '0':
            skip_stale += 1                # 任一日停牌：两天的状态不是同一件东西
            continue
        both += 1
        for f, _label in FIELDS:
            a, b = o.get(f, ''), c.get(f, '')
            if a == b:
                continue
            if a == '' and b == '':
                continue
            rows[(s, f)] = (a, b)
            by_field[f] += 1
            if f == 'big_dir':
                turns['%s→%s' % (DIR.get(a, a or '空'), DIR.get(b, b or '空'))] += 1
            if f == 'rel':
                rel_move['%s→%s' % (a or '空', b or '空')] += 1

    # long 格式落盘（按代码、字段序）
    path = os.path.join(out_dir, 'diff_%s.csv' % cur_date)
    with open(path, 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['sym', 'name', 'ind1', 'field', 'before', 'after', 'note'])
        for s in sorted({k[0] for k in rows}):
            c = cur[s]
            for f, label in FIELDS:
                if (s, f) not in rows:
                    continue
                a, b = rows[(s, f)]
                note = label
                if f in ('big_dir', 'small_dir'):
                    age = c.get('big_age' if f == 'big_dir' else 'small_age', '')
                    kind = '换向' if (a and b) else ('新生' if b else '死亡（无接管）')
                    note = '%s · %s%s' % (label, kind, ' · 今日年龄 %s 根' % age if age else '')
                if f == 'big_phase':
                    cnt = c.get('big_cnt', '')
                    note = '%s%s' % (label, ' · 只数 %s' % cnt if cnt else ' · 今日无大波段')
                w.writerow([s, c.get('name', ''), c.get('ind1', ''), label, a or '空', b or '空', note])

    stat = dict(cur=cur_date, prev=prev_date, compared=both, skipped_stale=skip_stale,
                changed_symbols=len({k[0] for k in rows}),
                by_field={dict(FIELDS)[f]: by_field[f] for f, _ in FIELDS},
                big_dir_turns=dict(turns.most_common()),
                rel_moves=dict(rel_move.most_common()))
    with open(os.path.join(out_dir, 'diff_%s.json' % cur_date), 'w', encoding='utf-8') as f:
        json.dump(stat, f, ensure_ascii=False, indent=1)
    with open(os.path.join(out_dir, 'last_diff.json'), 'w', encoding='utf-8') as f:
        json.dump(stat, f, ensure_ascii=False, indent=1)
    if verbose:
        print('   diff %s → %s：可比 %d 只（停牌跳过 %d），有变化 %d 只'
              % (prev_date, cur_date, both, skip_stale, stat['changed_symbols']))
        print('   ' + '，'.join('%s %d 只' % (k, v) for k, v in stat['by_field'].items()))
        if turns:
            print('   大波段换向：' + '，'.join('%s %d 只' % (k, v) for k, v in turns.items()))
    return stat


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    p = sys.argv[1] if len(sys.argv) > 1 else None
    if p is None:
        d = os.path.join(ROOT, 'data', 'processed', 'history', 'daily')
        p = _prev_path(os.path.join(d, 'state_9999-99-99.csv'))
        cur = sorted(f for f in os.listdir(d) if f.startswith('state_') and f.endswith('.csv'))[-1]
        p = os.path.join(d, cur)
    write_diff(p)


if __name__ == '__main__':
    main()
