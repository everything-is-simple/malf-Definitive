# -*- coding: utf-8 -*-
"""临时探针：解析本地通达信 gbbq，验证复权口径能否复原 bars_all.csv。

只跑 000001 / 600000 两只，打印 2020-2024 的 复权比 r = bars_all/raw 的台阶。
不产出交付物。
"""
import struct, csv, sys
sys.path.insert(0, r'C:\Users\Administrator\AppData\Local\DoubaoWork\User Data\sandbox_runtime\bases\fa694f517e5995233c80a9a8db5212c2\python\Lib\site-packages')

from pytdx.reader.gbbq_reader import GbbqReader

GBBQ = r'D:\new_tdx64\T0002\hq_cache\gbbq'
VIP = r'D:\new_tdx64\vipdoc'


def load_day(code, mkt):
    b = open(r'%s\%s\lday\%s%s.day' % (VIP, mkt, mkt, code), 'rb').read()
    out = []
    for i in range(len(b) // 32):
        d, o, h, l, c, amt, v, _ = struct.unpack('<iiiiifii', b[i * 32:(i + 1) * 32])
        out.append((d, o / 100, h / 100, l / 100, c / 100))
    return out


def main():
    g = GbbqReader().get_df(GBBQ)
    print('gbbq rows', len(g), 'categories', g['category'].value_counts().to_dict())
    for code in ('000001', '600000'):
        ev = g[g['code'] == code].sort_values('datetime')
        print('\n=== %s events (%d) ===' % (code, len(ev)))
        print(ev.tail(10).to_string(index=False))


if __name__ == '__main__':
    main()
