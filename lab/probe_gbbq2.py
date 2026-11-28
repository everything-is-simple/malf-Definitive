# -*- coding: utf-8 -*-
"""临时探针 2：核对 bars_all.csv 的复权台阶与 gbbq 事件是否一一对应，
并标定「复权乘子」公式（分红/送股/配股 各自的口径与单位）。

只读，不产出交付物。
"""
import struct, csv, sys, bisect

sys.path.insert(0, r'C:\Users\Administrator\AppData\Local\DoubaoWork\User Data\sandbox_runtime\bases\fa694f517e5995233c80a9a8db5212c2\python\Lib\site-packages')
from pytdx.reader.gbbq_reader import GbbqReader

GBBQ = r'D:\new_tdx64\T0002\hq_cache\gbbq'
VIP = r'D:\new_tdx64\vipdoc'


def load_day(code, mkt):
    b = open(r'%s\%s\lday\%s%s.day' % (VIP, mkt, mkt, code), 'rb').read()
    rows = []
    for i in range(len(b) // 32):
        d, o, h, l, c, amt, v, _ = struct.unpack('<iiiiifii', b[i * 32:(i + 1) * 32])
        rows.append((d, o / 100, h / 100, l / 100, c / 100))
    return rows


def load_bars(sym):
    out = {}
    for r in csv.DictReader(open(r'I:\malf-Definitive\data\raw\bars_all.csv', encoding='utf-8')):
        if r['symbol'] == sym:
            out[int(r['date'].replace('-', ''))] = float(r['close'])
    return out


def main():
    g = GbbqReader().get_df(GBBQ)
    cases = [('000001', 'sz', '000001'), ('600000', 'sh', '600000.SH')]
    for code, mkt, sym in cases:
        raw = load_day(code, mkt)
        rawc = {d: c for d, _o, _h, _l, c in raw}
        dates = [d for d, _o, _h, _l, _c in raw]
        ba = load_bars(sym)
        ev = g[(g['code'] == code) & (g['category'] == 1)].sort_values('datetime')
        print('\n=== %s  复权台阶 vs gbbq 事件 ===' % code)
        print('%-9s %10s %10s %8s %8s %8s' % ('exdate', 'r_before', 'r_after', 'jump', 'm_form', 'P_prev'))
        for _, e in ev.iterrows():
            d = int(e['datetime'])
            if not (20200101 <= d <= 20241231):
                continue
            i = bisect.bisect_left(dates, d)
            if i <= 0 or i >= len(dates):
                continue
            p_prev = rawc[dates[i - 1]]
            r_b = ba.get(dates[i - 1])
            r_a = ba.get(d)
            if not r_b or not r_a:
                continue
            rb, ra = r_b / p_prev, r_a / rawc[d]
            h, p, s, k = (float(e['hongli_panqianliutong']), float(e['peigujia_qianzongguben']),
                          float(e['songgu_qianzongguben']), float(e['peigu_houzongguben']))
            m = p_prev * (10 + s + k) / (10 * p_prev - h + p * k) if (10 * p_prev - h + p * k) else float('nan')
            print('%-9d %10.5f %10.5f %8.4f %8.4f %8.2f  h=%.2f p=%.2f s=%.2f k=%.2f'
                  % (d, rb, ra, ra / rb, m, p_prev, h, p, s, k))


if __name__ == '__main__':
    main()
