# -*- coding: utf-8 -*-
"""倒算继承敏感度图：只数 CDF（UP / DN）+ 四格占比 + 死亡后 N 根内新生。

输入 data/processed/history/inherit_sensitivity/summary.json
输出 data/processed/history/inherit_sensitivity/inherit_sensitivity.png（+ docs/media 副本）
"""
import json
import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUM = os.path.join(ROOT, 'data', 'processed', 'history', 'inherit_sensitivity', 'summary.json')
OUT_DIR = os.path.dirname(SUM)
DOCS = os.path.join(ROOT, 'docs', 'media')
W, H = 1320, 760
MODES = ['A', 'B', 'C']
COL = {'A': '#1e8449', 'B': '#2f6fb0', 'C': '#d94b3f'}
LBL = {'A': 'A 现行（继承读数）', 'B': 'B 接管从 1 起', 'C': 'C 不接管'}


def panel(x0, y0, w, h, title, sub=None):
    s = ['<text x="%d" y="%d" font-size="14" font-weight="600" fill="#222">%s</text>'
         % (x0, y0 - 26, title)]
    if sub:
        s.append('<text x="%d" y="%d" font-size="11" fill="#888">%s</text>' % (x0, y0 - 9, sub))
    return s


def main():
    raw = json.load(open(SUM, encoding='utf-8'))
    M = raw['modes']
    win = raw['window']
    pa_w, pa_h = 560, 230
    parts = []
    parts.append('<rect width="%d" height="%d" fill="#fff"/>' % (W, H))
    parts.append('<text x="24" y="30" font-size="18" font-weight="600" fill="#111">'
                 '倒算继承的敏感度：拿掉这根拐杖，大波段层还剩什么</text>')
    parts.append('<text x="24" y="50" font-size="11.5" fill="#777">%d 只 · %s ~ %s · %s 根 · 小波段层三档同源，只换大波段的继承开关；只作频率报告</text>'
                 % (win['universe'], win['start'], win['end'], format(win['bars'], ',')))

    # ---- 上左 / 上右：只数 CDF ----
    for k, d in ((0, 'UP'), (1, 'DN')):
        x0, y0 = 60 + k * 620, 150
        w, h = pa_w, pa_h
        v8 = {m: M[m]['cdf'][d][7] for m in MODES}
        parts += panel(x0, y0, w, h, '大波段只数 CDF · %s' % ('向上' if d == 'UP' else '向下'),
                       '横轴=只数，纵轴=已死波段的累计占比；只数 8 处：A %.0f%% / B %.0f%% / C %.0f%%（A 比 C 低 %.0f 个百分点）'
                       % (v8['A'], v8['B'], v8['C'], abs(v8['A'] - v8['C'])))
        for p in (0, 25, 50, 75, 100):
            y = y0 + h * (1 - p / 100.0)
            parts.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#eee"/>' % (x0, y, x0 + w, y))
            parts.append('<text x="%d" y="%.1f" font-size="10" fill="#999" text-anchor="end">%d%%</text>'
                         % (x0 - 6, y + 3, p))
        xs = lambda i: x0 + w * (i - 1) / 39.0
        ys = lambda v: y0 + h * (1 - v / 100.0)
        for m in MODES:
            c = M[m]['cdf'][d]
            dd = ' '.join('%s%.1f,%.1f' % ('M' if i == 0 else 'L', xs(i + 1), ys(c[i])) for i in range(40))
            parts.append('<path d="%s" fill="none" stroke="%s" stroke-width="2"/>' % (dd, COL[m]))
        for x in (1, 5, 10, 20, 30, 40):
            parts.append('<text x="%.1f" y="%d" font-size="10" fill="#999" text-anchor="middle">%d</text>'
                         % (xs(x), y0 + h + 16, x))

    # ---- 下左：四格占比（100% 堆叠条） ----
    x0, y0, w, h = 60, 460, 560, 200
    parts += panel(x0, y0, w, h, '两层关系四格（占全部日线根）',
                   '自检：小在大空 结构上应为 0 根 —— C 档把它撑开了')
    keys = ['同向', '小逆大', '小空大在', '都空', '小在大空']
    kc = {'同向': '#1e8449', '小逆大': '#6aa84f', '小空大在': '#2f6fb0', '都空': '#999999', '小在大空': '#d94b3f'}
    bw, gap = 470, 0
    for r, m in enumerate(MODES):
        yy = y0 + 30 + r * 46
        left = x0
        parts.append('<text x="%d" y="%d" font-size="11" fill="#333">%s</text>' % (x0 - 0, yy - 6, LBL[m]))
        yy += 6
        for k in keys:
            v = M[m]['rel'][k][1] or 0
            ww = bw * v / 100.0
            if ww <= 0:
                continue
            parts.append('<rect x="%.1f" y="%d" width="%.1f" height="16" fill="%s"/>' % (left, yy, ww, kc[k]))
            if ww > 34:
                parts.append('<text x="%.1f" y="%d" font-size="10" fill="#fff" text-anchor="middle">%.1f%%</text>'
                             % (left + ww / 2, yy + 12, v))
            left += ww

    # ---- 下右：死亡后 N 根内出现新大波段 ----
    x0, y0, w, h = 680, 460, 560, 200
    parts += panel(x0, y0, w, h, '大波段死亡后 N 根内出现新大波段',
                   'A/B 边界相同故完全重合；C 靠"等下一条小波段出生"，所以慢一档')
    HZ = [str(h_) for h_ in win['horizons']]
    for p in (0, 25, 50, 75, 100):
        y = y0 + 30 + 150 * (1 - p / 100.0)
        parts.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#eee"/>' % (x0, y, x0 + w, y))
        parts.append('<text x="%d" y="%.1f" font-size="10" fill="#999" text-anchor="end">%d%%</text>'
                     % (x0 - 6, y + 3, p))
    gw = w / len(HZ)
    bwid = gw * 0.22
    for gi, h_ in enumerate(HZ):
        for mi, m in enumerate(MODES):
            v = M[m]['event'][h_]['rate'] or 0
            xx = x0 + gi * gw + gw * 0.14 + mi * (bwid + 2)
            hh = 150 * v / 100.0
            parts.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s"/>'
                         % (xx, y0 + 30 + 150 - hh, bwid, hh, COL[m]))
            parts.append('<text x="%.1f" y="%.1f" font-size="9.5" fill="#555" text-anchor="middle">%.0f</text>'
                         % (xx + bwid / 2, y0 + 30 + 150 - hh - 4, v))
        parts.append('<text x="%.1f" y="%d" font-size="10" fill="#999" text-anchor="middle">%s 根</text>'
                     % (x0 + gi * gw + gw / 2, y0 + 30 + 150 + 16, h_))

    # ---- 图例 ----
    lx, ly = 60, H - 30
    for i, m in enumerate(MODES):
        parts.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="8"/>'
                     % (lx + i * 250, ly, lx + i * 250 + 18, ly, COL[m]))
        parts.append('<text x="%d" y="%d" font-size="11" fill="#333">%s</text>'
                     % (lx + i * 250 + 26, ly + 4, LBL[m]))
    parts.append('<text x="%d" y="%d" font-size="10.5" fill="#999">%s</text>'
                 % (lx + 760, ly + 4, '只描述结构，不含收益、不打分'))

    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
           'font-family="Microsoft YaHei, sans-serif">%s</svg>' % (W, H, W, H, ''.join(parts)))
    svg_path = os.path.join(OUT_DIR, 'inherit_sensitivity.svg')
    png = os.path.join(OUT_DIR, 'inherit_sensitivity.png')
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
