# -*- coding: utf-8 -*-
"""临时探针 3：把 bars_all 的复权比 f(t) 逐日拆成台阶，和 gbbq 事件逐条对齐，
定位偏差点（多算/漏算/单位错）。只读。
"""
import csv, os, struct, sys

sys.path.insert(0, os.path.join(sys.prefix, 'Lib', 'site-packages'))
from pytdx.reader.gbbq_reader import GbbqReader

VIP = r'D:\new_tdx64\vipdoc'
GBBQ = r'D:\new_tdx64\T0002\hq_cache\gbbq'


def read_day(mkt, code):
    p = os.path.join(VIP, mkt, 'lday', '%s%s.day' % (mkt, code))
    if not os.path.exists(p):
        return None
    b = open(p, 'rb').read()
    out = []
    for i in range(len(b) // 32):
        d, o, h, l, c, _a, _v, _ = struct.unpack('<iiiiifii', b[i * 32:(i + 1) * 32])
        if d >= 19900101 and c > 0:
            out.append((d, c / 100.0))
    return out


def main(sym, mkt, code):
    raw = dict(read_day(mkt, code) or [])
    ba = {}
    for r in csv.DictReader(open(r'I:\malf-Definitive\data\raw\bars_all.csv', encoding='utf-8')):
        if r['symbol'] == sym:
            ba[int(r['date'].replace('-', ''))] = float(r['close'])
    ds = sorted(d for d in ba if d in raw)
    print('%s  共同交易日 %d  %s..%s' % (sym, len(ds), ds[0], ds[-1]))
    f = [(d, ba[d] / raw[d]) for d in ds]
    print('--- 复权比出现台阶的日期 ---')
    for i in range(1, len(f)):
        if abs(f[i][1] / f[i - 1][1] - 1) > 1e-4:
            print('  %d  f_before=%.5f f_after=%.5f  jump=%.4f'
                  % (f[i][0], f[i - 1][1], f[i][1], f[i][1] / f[i - 1][1]))
    g = GbbqReader().get_df(GBBQ)
    ev = g[(g['code'] == code) & (g['category'] == 1)].sort_values('datetime')
    print('--- gbbq 除权事件 ---')
    for _, e in ev.iterrows():
        d = int(e['datetime'])
        if 20180101 <= d <= 20260101:
            print('  %d  h=%.2f p=%.2f s=%.2f k=%.2f' % (d,
                  float(e['hongli_panqianliutong']), float(e['peigujia_qianzongguben']),
                  float(e['songgu_qianzongguben']), float(e['peigu_houzongguben'])))
    # 指定日期直接对账
    for d in [int(x) for x in (sys.argv[4:] or [])]:
        if d in raw and d in ba:
            print('  对账 %d  raw=%.4f  bars_all=%.6f  f=%.6f' % (d, raw[d], ba[d], ba[d] / raw[d]))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3])
