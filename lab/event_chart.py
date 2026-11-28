# -*- coding: utf-8 -*-
"""事件窗口图：出生后多久死、击穿后多久重生（rate vs N）。

输入 data/processed/history/event_study/summary.json
输出 docs/media/event_windows.png（+ 本机 data/processed/history/event_study/ 同名）
"""
import json
import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUM = os.path.join(ROOT, 'data', 'processed', 'history', 'event_study', 'summary.json')
OUT_DIR = os.path.join(ROOT, 'data', 'processed', 'history', 'event_study')
DOCS = os.path.join(ROOT, 'docs', 'media')
W, H = 1200, 580
L, R, T, B = 70, 30, 60, 110
HZ = [5, 10, 20, 40, 60, 90, 120, 180, 250]

SERIES = [
    ('小波段出生 → N 根内死', 'small_born', '#d94b3f'),
    ('大波段出生 → N 根内死', 'big_born', '#7b3fa0'),
    ('小波段击穿 → N 根内新生', 'small_break', '#2f6fb0'),
    ('大波段死亡 → N 根内新大波段', 'big_dead', '#1e8449'),
]


def main():
    raw = json.load(open(SUM, encoding='utf-8'))
    s = raw['families']
    win = raw['window']
    pw, ph = W - L - R, H - T - B
    xs = lambda i: L + pw * i / (len(HZ) - 1)
    ys = lambda v: T + ph * (1 - v / 100.0)
    grid = []
    for p in (0, 20, 40, 60, 80, 100):
        y = ys(p)
        grid.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#e8e8e8"/>' % (L, y, W - R, y))
        grid.append('<text x="%d" y="%.1f" font-size="12" fill="#888" text-anchor="end">%d%%</text>'
                    % (L - 8, y + 4, p))
    lines, legend = [], []
    for k, (name, fam, col) in enumerate(SERIES):
        vals = [s[fam][str(h)]['rate'] for h in HZ]
        d = ' '.join('%s%.1f,%.1f' % ('M' if i == 0 else 'L', xs(i), ys(v)) for i, v in enumerate(vals))
        lines.append('<path d="%s" fill="none" stroke="%s" stroke-width="2"/>' % (d, col))
        lx, ly = (L + 12, 524 + k * 22) if k < 2 else (L + 400, 524 + (k - 2) * 22)
        legend.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="2"/>'
                      '<text x="%d" y="%d" font-size="12" fill="#333">%s</text>'
                      % (lx, ly, lx + 26, ly, col, lx + 34, ly + 4, name))
    ticks = ''.join('<text x="%.1f" y="%d" font-size="12" fill="#888" text-anchor="middle">%d</text>'
                    % (xs(i), H - B + 20, h) for i, h in enumerate(HZ))
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Microsoft YaHei, sans-serif">
<rect width="{W}" height="{H}" fill="#fff"/>
<text x="{L}" y="28" font-size="17" font-weight="600" fill="#222">结构事件的窗口读数：多久死、多久重生</text>
<text x="{L}" y="46" font-size="12" fill="#777">{win['universe']:,} 只 · {win['start']} ~ {win['end']} · {win['bars']:,} 根 · 竖轴=命中率</text>
{''.join(grid)}{''.join(lines)}
{ticks}
<text x="{W / 2:.0f}" y="{H - B - 18}" font-size="12" fill="#666" text-anchor="middle">窗口 N（根）</text>
<text x="{L}" y="{H - 62}" font-size="12" fill="#666">图例</text>
{''.join(legend)}
</svg>'''
    png = os.path.join(OUT_DIR, 'event_windows.png')
    svg_path = os.path.join(OUT_DIR, 'event_windows.svg')
    open(svg_path, 'w', encoding='utf-8').write(svg)
    if os.path.exists(png):
        os.remove(png)
    chrome = r'C:\Program Files\Google\Chrome\Application\chrome.exe'
    subprocess.run([chrome, '--headless=new', '--disable-gpu', '--no-first-run',
                    '--user-data-dir=' + tempfile.mkdtemp(), '--window-size=%d,%d' % (W, H),
                    '--force-device-scale-factor=2', '--screenshot=' + png,
                    'file:///' + svg_path.replace('\\', '/')], capture_output=True, timeout=120)
    os.makedirs(DOCS, exist_ok=True)
    for f in (png, svg_path):
        open(os.path.join(DOCS, os.path.basename(f)), 'wb').write(open(f, 'rb').read())
    print('写出', png)


if __name__ == '__main__':
    main()
