# -*- coding: utf-8 -*-
"""多尺度对照图：lab/scale_invariance.py 的 summary.json -> docs/media/scale_invariance.png"""
import json
import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, 'data', 'processed', 'history', 'scale_invariance')
DOCS = os.path.join(ROOT, 'docs', 'media')

MODES = ['k1', 'k2', 'k3', 'k5', 'week']
COL = dict(k1='#1a9850', k2='#2b6cb0', k3='#17a2b8', k5='#e07b00', week='#8e44ad')
LBL = dict(k1='k=1 日线', k2='k=2', k3='k=3', k5='k=5', week='周线')
W, H = 1500, 880


def esc(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def main():
    S = json.load(open(os.path.join(OUT_DIR, 'summary.json'), encoding='utf-8'))
    D = S['modes']
    p = []

    p.append('<rect x="0" y="0" width="%d" height="%d" fill="#ffffff"/>' % (W, H))
    p.append('<text x="40" y="38" font-size="22" font-weight="bold" fill="#222">'
             '同一套规则，换尺子：多尺度不变性（观察实验，不进规则）</text>')
    p.append('<text x="40" y="62" font-size="12" fill="#888">'
             '5,913 只 A 股全历史｜每只股票自身 bar 序列按 k 根聚合（开=首、高=max、低=min、收=末）｜周线=自然周｜'
             '事件窗口按交易日折算 N_k=round(H/k)</text>')

    # ---------- A 小波段只数 CDF ----------
    x0, y0, w, h = 70, 100, 650, 300
    p.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#fafafa" stroke="#e3e3e3"/>' % (x0, y0, w, h))
    p.append('<text x="%d" y="%d" font-size="14" font-weight="bold" fill="#333">A 小波段内只数 CDF（累计占比）</text>'
             % (x0 + 10, y0 + 22))
    p.append('<text x="%d" y="%d" font-size="11" fill="#888">中位 3 只、P90 10 只 —— 五个尺度逐点重合</text>'
             % (x0 + 10, y0 + 40))
    PX, PY, PW, PH = x0 + 48, y0 + 58, w - 70, h - 96

    def ax(v, vmax, x=True):
        if x:
            return PX + (v - 1) / float(vmax - 1) * PW
        return PY + PH - v / 100.0 * PH

    for g in (0, 25, 50, 75, 100):
        p.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#e8e8e8"/>' % (PX, ax(g, 0, False), PX + PW, ax(g, 0, False)))
        p.append('<text x="%d" y="%.1f" font-size="10" fill="#999" text-anchor="end">%d%%</text>'
                 % (PX - 6, ax(g, 0, False) + 3, g))
    for t in (1, 4, 8, 12, 16, 20):
        xx = ax(t, 20)
        p.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="#f0f0f0"/>' % (xx, PY, xx, PY + PH))
        p.append('<text x="%.1f" y="%d" font-size="10" fill="#999" text-anchor="middle">%d</text>' % (xx, PY + PH + 14, t))
    p.append('<text x="%d" y="%d" font-size="10.5" fill="#666">只数</text>' % (PX + PW / 2 - 10, PY + PH + 30))
    for m in MODES:
        cdf = D[m]['small']['cdf']
        pts = ['%.1f,%.1f' % (ax(i + 1, 20), ax(cdf[i], 0, False)) for i in range(len(cdf))]
        p.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="2.4" opacity="0.85"/>'
                 % (' '.join(pts), COL[m]))

    # ---------- B 大波段只数 CDF（UP） ----------
    x0, y0, w, h = 790, 100, 650, 300
    p.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#fafafa" stroke="#e3e3e3"/>' % (x0, y0, w, h))
    p.append('<text x="%d" y="%d" font-size="14" font-weight="bold" fill="#333">B 大波段内只数 CDF（同向 UP）</text>'
             % (x0 + 10, y0 + 22))
    p.append('<text x="%d" y="%d" font-size="11" fill="#888">中位 6→5 只、P90 22→21 只 —— 曲线整体轻微左移，形状不变</text>'
             % (x0 + 10, y0 + 40))
    PX, PY, PW, PH = x0 + 48, y0 + 58, w - 70, h - 96
    for g in (0, 25, 50, 75, 100):
        gy = PY + PH - g / 100.0 * PH
        p.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#e8e8e8"/>' % (PX, gy, PX + PW, gy))
        p.append('<text x="%d" y="%.1f" font-size="10" fill="#999" text-anchor="end">%d%%</text>'
                 % (PX - 6, gy + 3, g))
    for t in (1, 8, 16, 24, 32, 40):
        xx = PX + (t - 1) / 39.0 * PW
        p.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="#f0f0f0"/>' % (xx, PY, xx, PY + PH))
        p.append('<text x="%.1f" y="%d" font-size="10" fill="#999" text-anchor="middle">%d</text>' % (xx, PY + PH + 14, t))
    p.append('<text x="%d" y="%d" font-size="10.5" fill="#666">只数</text>' % (PX + PW / 2 - 10, PY + PH + 30))
    for m in MODES:
        cdf = D[m]['big']['cdf']['UP']
        pts = ['%.1f,%.1f' % (PX + (i) / 39.0 * PW, PY + PH - v / 100.0 * PH) for i, v in enumerate(cdf)]
        p.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="2.4" opacity="0.85"/>'
                 % (' '.join(pts), COL[m]))

    # ---------- C 四格 100% 堆叠 ----------
    x0, y0, w, h = 70, 470, 420, 300
    p.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#fafafa" stroke="#e3e3e3"/>' % (x0, y0, w, h))
    p.append('<text x="%d" y="%d" font-size="14" font-weight="bold" fill="#333">C 四格占比（P30）</text>' % (x0 + 10, y0 + 22))
    p.append('<text x="%d" y="%d" font-size="11" fill="#888">同向 50.95→51.06：最大变化 1.3pp</text>' % (x0 + 10, y0 + 40))
    REL = [('同向', '#4a90d9'), ('小逆大', '#e8a33d'), ('小空大在', '#8c8c8c'), ('都空', '#dcdcdc'), ('小在大空', '#d9534f')]
    BARX, BARW = x0 + 96, w - 120
    for i, m in enumerate(MODES):
        yy = y0 + 62 + i * 44
        p.append('<text x="%d" y="%d" font-size="11.5" fill="#333">%s</text>' % (x0 + 10, yy + 15, LBL[m]))
        left = BARX
        for name, col in REL:
            pc = D[m]['rel'].get(name, [0, 0])[1]
            bw = BARW * pc / 100.0
            if bw > 0.4:
                p.append('<rect x="%.1f" y="%d" width="%.1f" height="19" fill="%s" stroke="#ffffff" stroke-width="0.5"/>'
                         % (left, yy, bw, col))
                if bw > 34:
                    p.append('<text x="%.1f" y="%d" font-size="10" fill="#fff" text-anchor="middle">%.1f</text>'
                             % (left + bw / 2, yy + 13, pc))
            left += bw
    for i, (name, col) in enumerate(REL[:4]):
        p.append('<rect x="%d" y="%d" width="10" height="10" fill="%s"/>' % (x0 + 12 + i * 74, y0 + h - 30, col))
        p.append('<text x="%d" y="%d" font-size="10" fill="#555">%s</text>' % (x0 + 26 + i * 74, y0 + h - 21, name))
    p.append('<text x="%d" y="%d" font-size="10" fill="#b03a2e">小在大空（P30 第五格）：五档全为 0 根</text>'
             % (x0 + 12, y0 + h - 7))

    # ---------- D 事件：大波段死亡 → N 日内新大波段 ----------
    def bars_panel(x0, y0, w, h, title, sub, key, foot, ymax=100):
        p.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#fafafa" stroke="#e3e3e3"/>' % (x0, y0, w, h))
        p.append('<text x="%d" y="%d" font-size="14" font-weight="bold" fill="#333">%s</text>' % (x0 + 10, y0 + 22, title))
        p.append('<text x="%d" y="%d" font-size="11" fill="#888">%s</text>' % (x0 + 10, y0 + 40, sub))
        bx, by, bw, bh = x0 + 40, y0 + 62, w - 60, h - 108
        for g in (0, 50, 100):
            gy = by + bh - g / float(ymax) * bh
            p.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#e8e8e8"/>' % (bx, gy, bx + bw, gy))
            p.append('<text x="%d" y="%.1f" font-size="10" fill="#999" text-anchor="end">%d%%</text>' % (bx - 6, gy + 3, g))
        gw = bw / 4.0
        barw = gw / 5.4
        for gi, hz in enumerate((5, 10, 20, 60)):
            p.append('<text x="%.1f" y="%d" font-size="10.5" fill="#666" text-anchor="middle">%d 日</text>'
                     % (bx + gw * gi + gw / 2, by + bh + 15, hz))
            for mi, m in enumerate(MODES):
                v = D[m]['event']['%s_%d' % (key, hz)]['rate']
                xx = bx + gw * gi + gw / 2 - barw * 5 / 2.0 + mi * barw
                bh2 = bh * v / float(ymax)
                p.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s" opacity="0.9"/>'
                         % (xx, by + bh - bh2, barw - 1.6, bh2, COL[m]))
                p.append('<text x="%.1f" y="%.1f" font-size="9" fill="#555" text-anchor="middle">%.0f</text>'
                         % (xx + barw / 2, by + bh - bh2 - 3 - (4 if mi % 2 else 0), v))
        p.append('<text x="%d" y="%d" font-size="10" fill="#888">%s</text>' % (x0 + 10, y0 + h - 8, foot))

    bars_panel(530, 470, 420, 300, 'D 大波段死亡 → N 交易日内新大波段',
               '77.9% → 41.3%：越粗越少，事件对尺子敏感', 'big_dead',
               '折算根数：日线 5/10/20/60｜k=5 与周线 1/2/4/12')

    bars_panel(1010, 470, 420, 300, 'E 小波段出生 → N 交易日内死',
               '23.9% → 4.3%：同一“5 根”在不同尺度上是不同天数', 'small_born',
               '折算根数：日线 5/10/20/60｜k=5 与周线 1/2/4/12')

    # 图例
    lx, ly = 70, H - 34
    for i, m in enumerate(MODES):
        p.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="8"/>'
                 % (lx + i * 210, ly, lx + i * 210 + 18, ly, COL[m]))
        p.append('<text x="%d" y="%d" font-size="11" fill="#333">%s</text>' % (lx + i * 210 + 26, ly + 4, LBL[m]))
    p.append('<text x="%d" y="%d" font-size="10.5" fill="#999">只描述结构、不含收益、不打分、不判断哪个尺度更好</text>'
             % (lx + 1080, ly + 4))

    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
           'font-family="Microsoft YaHei, sans-serif">%s</svg>' % (W, H, W, H, ''.join(p)))
    svg_path = os.path.join(OUT_DIR, 'scale_invariance.svg')
    open(svg_path, 'w', encoding='utf-8').write(svg)
    png = os.path.join(OUT_DIR, 'scale_invariance.png')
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
