# -*- coding: utf-8 -*-
"""年际漂移图：lab/decade_drift.py 的 yearly.json -> docs/media/decade_drift.png"""
import json
import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, 'data', 'processed', 'history', 'decade_drift')
DOCS = os.path.join(ROOT, 'docs', 'media')
W, H = 1400, 820


def main():
    D = json.load(open(os.path.join(OUT_DIR, 'yearly.json'), encoding='utf-8'))
    ser = {int(k): v for k, v in D['series'].items()}
    S = json.load(open(os.path.join(OUT_DIR, 'summary.json'), encoding='utf-8'))
    ys = sorted(ser)
    p = []
    p.append('<rect x="0" y="0" width="%d" height="%d" fill="#fff"/>' % (W, H))
    p.append('<text x="36" y="36" font-size="21" font-weight="bold" fill="#222">'
             '前十年 vs 后十年：结构读数有没有漂（观察，不进规则）</text>')
    p.append('<text x="36" y="58" font-size="11.5" fill="#888">'
             '同一次全量跑，按年份归档｜前段 2005–2015 / 后段 2016–2026｜5,913 只、18,371,534 根</text>')

    def panel(x0, y0, w, h, title, sub):
        p.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#fafafa" stroke="#e3e3e3"/>' % (x0, y0, w, h))
        p.append('<text x="%d" y="%d" font-size="14" font-weight="bold" fill="#333">%s</text>' % (x0 + 10, y0 + 22, title))
        p.append('<text x="%d" y="%d" font-size="11" fill="#888">%s</text>' % (x0 + 10, y0 + 40, sub))
        return x0 + 52, y0 + 58, w - 74, h - 96

    def xmap(bx, bw, y):
        return bx + (y - ys[0]) / float(ys[-1] - ys[0]) * bw

    def yline(bx, bw, by, bh, val, vmin, vmax):
        return by + bh - (val - vmin) / float(vmax - vmin) * bh

    # ---- A 同向占比 ----
    bx, by, bw, bh = panel(60, 80, 640, 320, 'A 四格“同向”占比（%）',
                           '52.6 → 49.9（−2.7pp，落在 3pp 阈值内）：比例量十年尺度上基本不漂')
    vmin, vmax = 0, 70
    for g in (40, 50, 60, 70):
        gy = yline(bx, bw, by, bh, g, vmin, vmax)
        p.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#ececec"/>' % (bx, gy, bx + bw, gy))
        p.append('<text x="%d" y="%.1f" font-size="9" fill="#aaa" text-anchor="end">%d</text>' % (bx - 4, gy + 3, g))
    gy = yline(bx, bw, by, bh, 50, vmin, vmax)
    p.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#999" stroke-dasharray="4 3"/>' % (bx, gy, bx + bw, gy))
    pts = []
    for y in ys:
        v = ser[y]['rel']['同向']
        if v is None:
            continue
        pts.append('%.1f,%.1f' % (xmap(bx, bw, y), yline(bx, bw, by, bh, v, vmin, vmax)))
    p.append('<polyline points="%s" fill="none" stroke="#2b6cb0" stroke-width="2.2"/>' % ' '.join(pts))
    for y in ys:
        if y % 3 == 0 or y == ys[-1]:
            p.append('<text x="%.1f" y="%d" font-size="9" fill="#999" text-anchor="middle">%s</text>'
                     % (xmap(bx, bw, y), by + bh + 14, str(y)[2:]))
    p.append('<text x="%d" y="%d" font-size="10" fill="#666">前段均值 %s％｜后段均值 %s%%</text>'
             % (bx, by + bh + 30, S['front']['same_share'], S['back']['same_share']))

    # ---- B 大波段只数中位 / P90 ----
    bx, by, bw, bh = panel(720, 80, 620, 320, 'B 大波段只数 中位 / P90（UP）',
                           '中位 9 → 6、P90 26 → 18：这是唯一漂过阈值的一档（后段次新股多）')
    vmin, vmax = 0, 50
    for g in (0, 10, 20, 30, 40, 50):
        gy = yline(bx, bw, by, bh, g, vmin, vmax)
        p.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#ececec"/>' % (bx, gy, bx + bw, gy))
        p.append('<text x="%d" y="%.1f" font-size="9" fill="#aaa" text-anchor="end">%d</text>' % (bx - 4, gy + 3, g))
    for key, col, lab in (('big_cnt_med', '#c0392b', '中位'), ('big_cnt_p90', '#e07b00', 'P90')):
        pts = []
        for y in ys:
            v = ser[y][key]
            if v is None:
                continue
            pts.append('%.1f,%.1f' % (xmap(bx, bw, y), yline(bx, bw, by, bh, v, vmin, vmax)))
        p.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="2.2"/>' % (' '.join(pts), col))
        p.append('<text x="%d" y="%d" font-size="10" fill="%s">%s</text>' % (bx + 14, by + 18 + (18 if key.endswith('p90') else 0), col, lab))
    for y in ys:
        if y % 3 == 0 or y == ys[-1]:
            p.append('<text x="%.1f" y="%d" font-size="9" fill="#999" text-anchor="middle">%s</text>'
                     % (xmap(bx, bw, y), by + bh + 14, str(y)[2:]))

    # ---- C 每年已死条数 ----
    bx, by, bw, bh = panel(60, 440, 640, 300, 'C 每年已死条数（小 / 大）',
                           '池在长大：小波段 232,830 → 548,078 条，条数差主要来自标的数，不是规则')
    vmax = max(ser[y]['small_dead'] for y in ys)
    gw = bw / len(ys)
    for y in ys:
        s = ser[y]
        xx = xmap(bx, bw, y) - gw / 2 + 4
        hs = bh * s['small_dead'] / float(vmax)
        hb = bh * s['big_dead'] / float(vmax)
        p.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#4a90d9" opacity="0.85"/>'
                 % (xx, by + bh - hs, gw * 0.44, hs))
        p.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#e8a33d" opacity="0.9"/>'
                 % (xx + gw * 0.46, by + bh - hb, gw * 0.44, hb))
        if y % 3 == 0 or y == ys[-1]:
            p.append('<text x="%.1f" y="%d" font-size="9" fill="#999" text-anchor="middle">%s</text>'
                     % (xx + gw * 0.45, by + bh + 14, str(y)[2:]))
    p.append('<text x="%d" y="%d" font-size="10" fill="#4a90d9">小波段</text>' % (bx + 14, by + 18))
    p.append('<text x="%d" y="%d" font-size="10" fill="#e8a33d">大波段</text>' % (bx + 70, by + 18))

    # ---- D 事件率 ----
    bx, by, bw, bh = panel(720, 440, 620, 300, 'D 事件率（%）：大死→5 根内新生 / 小生→5 根内死',
                           '80.1 → 77.0、23.8 → 23.9：事件族十年尺度上稳定（≤3.1pp）')
    vmin, vmax = 0, 100
    for g in (0, 50, 100):
        gy = yline(bx, bw, by, bh, g, vmin, vmax)
        p.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#ececec"/>' % (bx, gy, bx + bw, gy))
        p.append('<text x="%d" y="%.1f" font-size="9" fill="#aaa" text-anchor="end">%d</text>' % (bx - 4, gy + 3, g))
    for key, col, lab in (('ev_big_5', '#1a9850', '大死→5'), ('ev_small_5', '#8e44ad', '小生→5')):
        pts = []
        for y in ys:
            v = ser[y][key]
            if v is None:
                continue
            pts.append('%.1f,%.1f' % (xmap(bx, bw, y), yline(bx, bw, by, bh, v, vmin, vmax)))
        p.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="2.2"/>' % (' '.join(pts), col))
        p.append('<text x="%d" y="%d" font-size="10" fill="%s">%s</text>'
                 % (bx + 14, by + 18 + (16 if key == 'ev_small_5' else 0), col, lab))
    for y in ys:
        if y % 3 == 0 or y == ys[-1]:
            p.append('<text x="%.1f" y="%d" font-size="9" fill="#999" text-anchor="middle">%s</text>'
                     % (xmap(bx, bw, y), by + bh + 14, str(y)[2:]))

    p.append('<text x="36" y="%d" font-size="10.5" fill="#999">'
             '两段差异全部来自同一套规则在不同年代的市场结构上运行；只描述，不含收益、不打分、不判断哪个年代更好</text>'
             % (H - 22))
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
           'font-family="Microsoft YaHei, sans-serif">%s</svg>' % (W, H, W, H, ''.join(p)))
    svg_path = os.path.join(OUT_DIR, 'decade_drift.svg')
    open(svg_path, 'w', encoding='utf-8').write(svg)
    png = os.path.join(OUT_DIR, 'decade_drift.png')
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
