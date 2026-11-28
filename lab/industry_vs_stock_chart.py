# -*- coding: utf-8 -*-
"""同窗对照图：行业指数宽度 vs 个股宽度（2021-11-28 ~ 2026-11-26）。

输出 data/processed/history/industry_index/industry_vs_stock.svg/.png
"""
import csv
import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IND = os.path.join(ROOT, 'data', 'processed', 'history', 'industry_index', 'breadth_industry_daily.csv')
STK = os.path.join(ROOT, 'data', 'processed', 'history', 'breadth', 'breadth_daily.csv')
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'industry_index')

W, H = 1200, 520
L, R, T, B = 70, 30, 60, 70


def load():
    ind = [(r['date'], float(r['up_sh'])) for r in csv.DictReader(open(IND, encoding='utf-8'))]
    stk = {r['date']: float(r['big_up_sh']) for r in csv.DictReader(open(STK, encoding='utf-8'))}
    rows = [(d, v, stk.get(d)) for d, v in ind if stk.get(d) is not None]
    return rows


def smooth(vals, k=5):
    out, s = [], 0.0
    for i, v in enumerate(vals):
        s += v
        if i >= k:
            s -= vals[i - k]
        out.append(s / min(i + 1, k))
    return out


def main():
    rows = load()
    WARM = 10
    dates = [r[0] for r in rows][WARM:]
    iv = smooth([r[1] for r in rows])[WARM:]
    sv = smooth([r[2] for r in rows])[WARM:]
    n = len(dates)
    pw, ph = W - L - R, H - T - B
    xs = lambda i: L + pw * i / (n - 1)
    ys = lambda v: T + ph * (1 - v)

    def path(vals):
        return ' '.join('%s%.1f,%.1f' % ('M' if i == 0 else 'L', xs(i), ys(v)) for i, v in enumerate(vals))

    grid = []
    for p in (0, 0.2, 0.4, 0.6, 0.8, 1.0):
        y = ys(p)
        grid.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#e8e8e8"/>' % (L, y, W - R, y))
        grid.append('<text x="%d" y="%.1f" font-size="12" fill="#888" text-anchor="end">%d%%</text>'
                    % (L - 8, y + 4, int(p * 100)))
    ticks = []
    for k in range(0, 6):
        i = min(n - 1, int(k * (n - 1) / 5))
        ticks.append('<text x="%.1f" y="%d" font-size="12" fill="#888" text-anchor="middle">%s</text>'
                     % (xs(i), H - B + 20, dates[i][:7]))

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Microsoft YaHei, sans-serif">
<rect width="{W}" height="{H}" fill="#fff"/>
<text x="{L}" y="28" font-size="17" font-weight="600" fill="#222">行业指数宽度 vs 个股宽度（5 日平滑）</text>
<text x="{L}" y="46" font-size="12" fill="#777">90 个同花顺一级行业指数 · 5,913 只个股 · 2021-11-29 ~ {rows[-1][0]}（前 10 根预热，未画）</text>
{''.join(grid)}
<path d="{path(iv)}" fill="none" stroke="#d94b3f" stroke-width="1.8"/>
<path d="{path(sv)}" fill="none" stroke="#2f6fb0" stroke-width="1.8"/>
{''.join(ticks)}
<rect x="{W - R - 240}" y="8" width="240" height="44" fill="#fff" stroke="#e0e0e0"/>
<line x1="{W - R - 226}" y1="24" x2="{W - R - 194}" y2="24" stroke="#d94b3f" stroke-width="2"/>
<text x="{W - R - 186}" y="28" font-size="12" fill="#333">行业指数（90 个，一篮子）</text>
<line x1="{W - R - 226}" y1="42" x2="{W - R - 194}" y2="42" stroke="#2f6fb0" stroke-width="2"/>
<text x="{W - R - 186}" y="46" font-size="12" fill="#333">个股（5,913 只，等权）</text>
<text x="{L}" y="{H - 18}" font-size="11" fill="#999">竖轴：当根活大波段里方向向上的占比；行业层分母 = 90 个指数（含 4 个无活大波段），个股层分母 = 当日有 K 线的全部股票。</text>
</svg>'''
    svg_path = os.path.join(OUT, 'industry_vs_stock.svg')
    open(svg_path, 'w', encoding='utf-8').write(svg)

    chrome = r'C:\Program Files\Google\Chrome\Application\chrome.exe'
    png = os.path.join(OUT, 'industry_vs_stock.png')
    if os.path.exists(png):
        os.remove(png)
    ud = tempfile.mkdtemp()
    subprocess.run([chrome, '--headless=new', '--disable-gpu', '--no-first-run',
                    '--user-data-dir=' + ud, '--window-size=%d,%d' % (W, H),
                    '--force-device-scale-factor=2', '--screenshot=' + png,
                    'file:///' + svg_path.replace('\\', '/')], capture_output=True, timeout=120)
    print('写出 %s（%d 日）' % (png, n))


if __name__ == '__main__':
    main()
