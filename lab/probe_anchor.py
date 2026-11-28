# -*- coding: utf-8 -*-
"""锚点不变性检查：同一批股票、同一区间（2020-01-02 ~ 2024-12-31），
用「锚在上市首根」的新序列重算宽度，与旧 bars_all.csv（外部锚点）的读数逐日对比。

若两者逐日一致，说明 MALF 对「全体乘一个常数」不敏感，换锚不影响结构结论。
"""
import csv
import os

ROOT = r'I:\malf-Definitive'
HIST = os.path.join(ROOT, 'data', 'raw', 'history', 'bars_all_history.csv')
OLD = os.path.join(ROOT, 'data', 'raw', 'bars_all.csv')
SUB = os.path.join(ROOT, 'data', 'raw', '_anchor_check_2020_2024.csv')


def main():
    syms = set()
    for r in csv.DictReader(open(OLD, encoding='utf-8')):
        syms.add(r['symbol'])
    print('旧数据集标的：%d' % len(syms), flush=True)
    n = 0
    with open(SUB, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['symbol', 'date', 'open', 'high', 'low', 'close'])
        for r in csv.DictReader(open(HIST, encoding='utf-8')):
            if r['symbol'] in syms and '2020-01-02' <= r['date'] <= '2024-12-31':
                w.writerow([r['symbol'], r['date'], r['open'], r['high'], r['low'], r['close']])
                n += 1
    print('写出 %d 根 -> %s' % (n, SUB), flush=True)


if __name__ == '__main__':
    main()
