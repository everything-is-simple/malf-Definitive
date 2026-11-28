# -*- coding: utf-8 -*-
"""可行性与覆盖探针：本机通达信 .day 全历史能回溯到哪一年、能覆盖多少只 A 股（含已退市）。

只读，不产出交付物。
"""
import glob
import os
import struct

VIP = r'D:\new_tdx64\vipdoc'
PFX = {'sh': ('600', '601', '603', '605', '688', '689'),
       'sz': ('000', '001', '002', '003', '300', '301'),
       'bj': ('430', '830', '870', '920', '831', '832', '833', '834', '835', '836', '837', '838', '839')}


def first_last(path):
    b = open(path, 'rb').read()
    n = len(b) // 32
    if not n:
        return None
    d0 = struct.unpack('<i', b[0:4])[0]
    d1 = struct.unpack('<i', b[(n - 1) * 32:(n - 1) * 32 + 4])[0]
    return d0, d1, n


def main():
    stats = {}
    tot = 0
    earliest = 99999999
    live = dead = 0
    for mkt, pfxs in PFX.items():
        files = glob.glob(os.path.join(VIP, mkt, 'lday', mkt + '*.day'))
        keep = []
        for p in files:
            code = os.path.basename(p)[2:-4]
            if not code.startswith(pfxs):
                continue
            info = first_last(p)
            if not info or info[2] < 30:
                continue
            keep.append((code, info))
        stats[mkt] = len(keep)
        for code, (d0, d1, n) in keep:
            tot += 1
            earliest = min(earliest, d0)
            if d1 >= 20261000:
                live += 1
            else:
                dead += 1
    print('A 股候选文件：', stats, '合计', tot)
    print('最早一根日期：', earliest)
    print('仍在交易（末根 ≥ 2026-10）：', live, ' 已停止（含退市）：', dead)


if __name__ == '__main__':
    main()
