# -*- coding: utf-8 -*-
"""V-05 双尺子对照图：lab/joint_ruler2.py 的 summary.json -> docs/media/joint_ruler2.png"""
import json
import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'data', 'processed', 'joint_ruler2', 'summary.json')
DOCS = os.path.join(ROOT, 'docs', 'media')
W, H = 1500, 820

CA, CB = '#2b6cb0', '#e07b00'      # 尺A 结局 / 尺B 固定窗
GRP = [('小·尺A', 'small_die', '小波段·结局尺'), ('小·尺B', 'small_win', '小波段·固定窗尺'),
       ('大·尺A', 'big_die', '大波段·结局尺'), ('大·尺B', 'big_win', '大波段·固定窗尺')]
XK = ['1-4', '5-9', '10+']


def main():
    S = json.load(open(SRC, encoding='utf-8'))
    p = ['<rect x="0" y="0" width="%d" height="%d" fill="#ffffff"/>' % (W, H)]
    p.append('<text x="40" y="40" font-size="22" font-weight="bold" fill="#222">'
             '两层“合看”的增量，换一把尺子就换了结论</text>')
    p.append('<text x="40" y="66" font-size="12" fill="#888">'
             '5,913 只全历史｜尺A＝这段停顿的结局（再创新高 / 死）；尺B＝往后固定 10 根（小）/ 20 根（大）内死｜'
             '只算两层同向、且本层处于停顿的日线</text>')

    # ---- A 跨层极差 vs 单层极差 ----
    x0, y0, w, h = 60, 96, 640, 420
    p.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#fafafa" stroke="#e3e3e3"/>' % (x0, y0, w, h))
    p.append('<text x="%d" y="%d" font-size="14" font-weight="bold" fill="#333">A 增量有多大（百分点）</text>'
             % (x0 + 12, y0 + 24))
    p.append('<text x="%d" y="%d" font-size="10.5" fill="#888">深 = 同档里再分外层能挪多少；浅 = 本层换档能挪多少</text>'
             % (x0 + 12, y0 + 42))
    bx, by, bw, bh = x0 + 96, y0 + 78, 500, 250
    for i, (tag, key, lbl) in enumerate(GRP):
        s = S['summary'][tag]
        cross, own = s['cross'], s['own'] or 0
        gy = by + i * 58
        for j, (v, col, lr) in enumerate(((cross, '#1f4e79', '深'), (own, '#9fc0dd', '浅'))):
            ww = bw * v / 26.0
            yy = gy + j * 24
            p.append('<rect x="%d" y="%d" width="%.1f" height="16" fill="%s"/>' % (bx, yy, ww, col))
            p.append('<text x="%.1f" y="%d" font-size="10.5" fill="#333">%.1f</text>' % (bx + ww + 6, yy + 12, v))
        p.append('<text x="%d" y="%d" font-size="11" fill="#333">%s</text>' % (x0 + 14, gy + 20, lbl))

    p.append('<text x="%d" y="%d" font-size="10.5" fill="#c0392b">'
             '尺A：小层增量 6.9 ＜ 单层 18.9（二次）；大层增量 22.9 ≫ 单层 5.7（一次）</text>'
             % (x0 + 12, y0 + h - 44))
    p.append('<text x="%d" y="%d" font-size="10.5" fill="#c0392b">'
             '尺B：小层 12.1 ＞ 单层 8.6；大层 7.0 ＞ 3.2 —— 两层都翻了</text>'
             % (x0 + 12, y0 + h - 24))
    p.append('<rect x="%d" y="%d" width="26" height="12" fill="#1f4e79"/>' % (x0 + 420, y0 + 60))
    p.append('<text x="%d" y="%d" font-size="10" fill="#333">跨层极差</text>' % (x0 + 450, y0 + 70))
    p.append('<rect x="%d" y="%d" width="26" height="12" fill="#9fc0dd"/>' % (x0 + 530, y0 + 60))
    p.append('<text x="%d" y="%d" font-size="10" fill="#333">单层极差</text>' % (x0 + 560, y0 + 70))

    # ---- B 大波段：两把尺子、跨小档的曲线 ----
    x1, y1, w1, h1 = 730, 96, 700, 420
    p.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#fafafa" stroke="#e3e3e3"/>' % (x1, y1, w1, h1))
    p.append('<text x="%d" y="%d" font-size="14" font-weight="bold" fill="#333">B 大波段：本层停同档，小层停多久</text>'
             % (x1 + 12, y1 + 24))
    p.append('<text x="%d" y="%d" font-size="10.5" fill="#888">横轴＝小波段未推进档；每条线＝大波段自己的一个停顿档</text>'
             % (x1 + 12, y1 + 42))
    px, py, pw, ph = x1 + 70, y1 + 90, 560, 240
    for gx, k in enumerate(XK):
        xx = px + 60 + gx * 245
        p.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#ddd"/>' % (xx, py, xx, py + ph))
        p.append('<text x="%d" y="%d" font-size="10" fill="#666" text-anchor="middle">小 %s</text>' % (xx, py + ph + 16, k))
    for k in (0, 50, 100):
        yy = py + ph - ph * k / 100.0
        p.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#eee"/>' % (px + 40, yy, px + pw, yy))
        p.append('<text x="%d" y="%d" font-size="9.5" fill="#999" text-anchor="end">%d</text>' % (px + 36, yy + 3, k))
    COLB = {'1-4': '#2b6cb0', '5-9': '#1a9850', '10+': '#c0392b'}
    for key, dash in (('big_die', ''), ('big_win', ' stroke-dasharray="5,4"')):
        for c in S[key]['cells']:
            lay = c['layer']
            pts = []
            for gx, ov in enumerate(['0'] + XK):
                idx = (['0'] + XK).index(ov)
                v = c['cells'][idx] if idx < len(c['cells']) else None
                if v is None:
                    continue
                pts.append((px + 60 + (idx - 1) * 245, py + ph - ph * v / 100.0))
            for a, b in zip(pts, pts[1:]):
                p.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="2"%s/>'
                         % (a[0], a[1], b[0], b[1], COLB[lay], dash))
            for x_, y_ in pts:
                p.append('<circle cx="%.1f" cy="%.1f" r="4" fill="%s"/>' % (x_, y_, COLB[lay]))
    p.append('<text x="%d" y="%d" font-size="10.5" fill="#333">实线＝尺A（结局）　虚线＝尺B（固定窗）</text>'
             % (px + 40, y1 + 78))
    for i, k in enumerate(XK):
        p.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="6"/>'
                 % (px + 300 + i * 120, y1 + h1 - 34, px + 316 + i * 120, y1 + h1 - 34, COLB[k]))
        p.append('<text x="%d" y="%d" font-size="10" fill="#333">大 %s</text>' % (px + 322 + i * 120, y1 + h1 - 30, k))

    p.append('<text x="60" y="%d" font-size="10.5" fill="#999">'
             '只描述结构；按日线根数计，同一段停顿里的日线共享结局，样本不独立；不含收益、不打分。</text>' % (H - 26))

    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
           'font-family="Microsoft YaHei, sans-serif">%s</svg>' % (W, H, W, H, ''.join(p)))
    sp = os.path.join(DOCS, 'joint_ruler2.svg')
    open(sp, 'w', encoding='utf-8').write(svg)
    png = os.path.join(DOCS, 'joint_ruler2.png')
    if os.path.exists(png):
        os.remove(png)
    chrome = r'C:\Program Files\Google\Chrome\Application\chrome.exe'
    subprocess.run([chrome, '--headless=new', '--disable-gpu', '--no-first-run',
                    '--user-data-dir=' + tempfile.mkdtemp(), '--window-size=%d,%d' % (W, H),
                    '--force-device-scale-factor=2', '--screenshot=' + png,
                    'file:///' + sp.replace('\\', '/')], capture_output=True, timeout=120)
    print('写出', png)


if __name__ == '__main__':
    main()
