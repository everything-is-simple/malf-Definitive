# -*- coding: utf-8 -*-
"""体检脚本：长停牌空档、接缝连续性、极值单根涨跌。只读，不写交付物。"""
import csv
import datetime

ROOT = r'I:\malf-Definitive'
ALLS = ROOT + r'\data\raw\bars_all_2026.csv'


def date_of(s):
    return datetime.date(int(s[:4]), int(s[5:7]), int(s[8:]))


def scan(path, tag, since=None, until=None):
    prev = None
    gaps = 0
    worst = 0
    ws = None
    jumps = []
    for r in csv.DictReader(open(path, encoding='utf-8')):
        s, d, c = r['symbol'], r['date'], float(r['close'])
        if since and d < since:
            continue
        if until and d > until:
            prev = None
            continue
        if prev and prev[0] == s:
            dd = (date_of(d) - date_of(prev[1])).days
            if dd > 10:
                gaps += 1
                if dd > worst:
                    worst, ws = dd, (s, prev[1], d)
            if abs(c / prev[2] - 1) > 0.35:
                jumps.append((s, prev[1], d, round(c / prev[2] - 1, 3)))
        prev = (s, d, c)
    print('{}: 空档>10天 {} 个，最长 {} 天 {}；|单根涨跌|>35% {} 根 {}'
          .format(tag, gaps, worst, ws, len(jumps), jumps[:4]))


if __name__ == '__main__':
    scan(ALLS, 'bars_all_2026 2020-2024 段', until='2024-12-31')
    scan(ALLS, 'bars_all_2026 2025-2026 段', since='2025-01-01')
