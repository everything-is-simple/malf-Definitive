# -*- coding: utf-8 -*-
"""参数敏感度对照图：lab/param_sensitivity.py 的 summary.json -> docs/media/param_sensitivity.png"""
import json
import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, 'data', 'processed', 'history', 'param_sensitivity')
DOCS = os.path.join(ROOT, 'docs', 'media')

MODES = ['base', 'park2', 'park3', 'frk1', 'frk3']
COL = dict(base='#1a9850', park2='#e07b00', park3='#c0392b', frk1='#2b6cb0', frk3='#8e44ad')
LBL = dict(base='基准（现行规则）', park2='盘整 ≥2 根', park3='盘整 ≥3 根', frk1='分形 k=1', frk3='分形 k=3')
W, H = 1500, 900


def main():
    S = json.load(open(os.path.join(OUT_DIR, 'summary.json'), encoding='utf-8'))
    D = S['modes']
    b = D['base']
    p = []
    p.append('<rect x="0" y="0" width="%d" height="%d" fill="#ffffff"/>' % (W, H))
    p.append('<text x="40" y="38" font-size="22" font-weight="bold" fill="#222">'
             '把两个规则参数各挪一格，读数漂多少（观察实验，规则不动）</text>')
    p.append('<text x="40" y="62" font-size="12" fill="#888">'
             '5,913 只全历史｜只改一处：P20 盘整“至少一根” park_min，或 P1 极值确认分形 k｜'
             'base 档与现行基线逐项相同（880,963 / 225,830 / 四格 50.95-21.27-23.32-4.46）</text>')

    # ---- A 条数与只数中位 ----
    x0, y0, w, h = 70, 100, 430, 320
    p.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#fafafa" stroke="#e3e3e3"/>' % (x0, y0, w, h))
    p.append('<text x="%d" y="%d" font-size="14" font-weight="bold" fill="#333">A 波段条数（相对基准，%%）</text>'
             % (x0 + 10, y0 + 22))
    p.append('<text x="%d" y="%d" font-size="11" fill="#888">盘整要求多一根，小波段少 22%%，大波段少 24%%</text>'
             % (x0 + 10, y0 + 40))
    bx, bw, zero = x0 + 96, 250, 0
    for i, m in enumerate(MODES):
        yy = y0 + 66 + i * 48
        ds = (D[m]['small']['dead'] / b['small']['dead'] - 1) * 100
        db = (D[m]['big']['dead'] / b['big']['dead'] - 1) * 100
        p.append('<text x="%d" y="%d" font-size="11" fill="#333">%s</text>' % (x0 + 10, yy + 14, LBL[m]))
        for j, (v, lab) in enumerate(((ds, '小'), (db, '大'))):
            L = abs(v) / 60.0 * bw / 2
            xx = bx + bw / 2
            if v < 0:
                p.append('<rect x="%.1f" y="%d" width="%.1f" height="12" fill="%s" opacity="0.9"/>'
                         % (xx - L, yy + j * 18, L, COL[m]))
            else:
                p.append('<rect x="%.1f" y="%d" width="%.1f" height="12" fill="%s" opacity="0.5"/>'
                         % (xx, yy + j * 18, L, COL[m]))
            sx = (xx - L - 4) if v < 0 else (xx + L + 4)
            anchor = 'end' if v < 0 else 'start'
            p.append('<text x="%.1f" y="%d" font-size="9.5" fill="#444" text-anchor="%s">%s %.1f%%</text>'
                     % (sx, yy + j * 18 + 10, anchor, lab, v))
    p.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="#bbb"/>' % (bx + bw / 2, y0 + 60, bx + bw / 2, y0 + 300))
    for t in (-40, -20, 20, 40):
        xx = bx + bw / 2 + t / 60.0 * bw / 2
        p.append('<text x="%.1f" y="%d" font-size="9" fill="#aaa" text-anchor="middle">%d%%</text>' % (xx, y0 + 312, t))

    # ---- B 四格 ----
    x0, y0, w, h = 540, 100, 430, 320
    p.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#fafafa" stroke="#e3e3e3"/>' % (x0, y0, w, h))
    p.append('<text x="%d" y="%d" font-size="14" font-weight="bold" fill="#333">B 四格占比（P30）</text>' % (x0 + 10, y0 + 22))
    p.append('<text x="%d" y="%d" font-size="11" fill="#b03a2e">同向 50.95 → 30.1：盘整 ≥3 根把“同向”砍掉 21pp</text>'
             % (x0 + 10, y0 + 40))
    REL = [('同向', '#4a90d9'), ('小逆大', '#e8a33d'), ('小空大在', '#8c8c8c'), ('都空', '#dcdcdc')]
    BARX, BARW = x0 + 100, w - 120
    for i, m in enumerate(MODES):
        yy = y0 + 64 + i * 46
        p.append('<text x="%d" y="%d" font-size="11" fill="#333">%s</text>' % (x0 + 8, yy + 14, LBL[m]))
        left = BARX
        for name, col in REL:
            pc = D[m]['rel'].get(name, [0, 0])[1]
            bw2 = BARW * pc / 100.0
            if bw2 > 0.4:
                p.append('<rect x="%.1f" y="%d" width="%.1f" height="18" fill="%s"/>' % (left, yy, bw2, col))
                if bw2 > 36:
                    p.append('<text x="%.1f" y="%d" font-size="9.5" fill="#fff" text-anchor="middle">%.1f</text>'
                             % (left + bw2 / 2, yy + 12, pc))
            left += bw2
    for i, (name, col) in enumerate(REL):
        p.append('<rect x="%d" y="%d" width="10" height="10" fill="%s"/>' % (x0 + 12 + i * 82, y0 + h - 26, col))
        p.append('<text x="%d" y="%d" font-size="10" fill="#555">%s</text>' % (x0 + 26 + i * 82, y0 + h - 17, name))
    p.append('<text x="%d" y="%d" font-size="9.5" fill="#999">小在大空五档全为 0 根</text>' % (x0 + 12, y0 + h - 4))

    # ---- C 只数中位 / P90 ----
    x0, y0, w, h = 1010, 100, 430, 320
    p.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#fafafa" stroke="#e3e3e3"/>' % (x0, y0, w, h))
    p.append('<text x="%d" y="%d" font-size="14" font-weight="bold" fill="#333">C 大波段只数 中位 / P90（UP）</text>'
             % (x0 + 10, y0 + 22))
    p.append('<text x="%d" y="%d" font-size="11" fill="#888">中位 6→7、P90 22→24：改参数不改“一只波段有多大”的量级</text>'
             % (x0 + 10, y0 + 40))
    bx, by, bw, bh = x0 + 44, y0 + 66, w - 60, h - 116
    ymax = 30
    for g in (0, 10, 20, 30):
        gy = by + bh - g / float(ymax) * bh
        p.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#ececec"/>' % (bx, gy, bx + bw, gy))
        p.append('<text x="%d" y="%.1f" font-size="9" fill="#aaa" text-anchor="end">%d</text>' % (bx - 4, gy + 3, g))
    gw = bw / len(MODES)
    for i, m in enumerate(MODES):
        for j, (k, op) in enumerate((('med', 0.95), ('p90', 0.45))):
            v = D[m]['big']['up'][k]
            hh = bh * v / float(ymax)
            xx = bx + gw * i + gw * (0.22 + j * 0.36)
            p.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s" opacity="%.2f"/>'
                     % (xx, by + bh - hh, gw * 0.30, hh, COL[m], op))
            p.append('<text x="%.1f" y="%.1f" font-size="9" fill="#555" text-anchor="middle">%s</text>'
                     % (xx + gw * 0.15, by + bh - hh - 3, v))
        p.append('<text x="%.1f" y="%d" font-size="9" fill="#888" text-anchor="middle">%s</text>'
                 % (bx + gw * i + gw / 2, by + bh + 14, LBL[m].replace('（现行规则）', '')))

    # ---- D 事件率 ----
    x0, y0, w, h = 70, 460, 1370, 330
    p.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#fafafa" stroke="#e3e3e3"/>' % (x0, y0, w, h))
    p.append('<text x="%d" y="%d" font-size="14" font-weight="bold" fill="#333">'
             'D 事件率：大波段死亡后 N 根内新大波段 / 小波段出生后 N 根内死（%%）</text>' % (x0 + 10, y0 + 22))
    p.append('<text x="%d" y="%d" font-size="11" fill="#888">'
             '两条事件族都随参数一起动：盘整要求越严，死亡后越快重生（5 根内 77.9→39.6）</text>' % (x0 + 10, y0 + 40))
    bx, by, bw, bh = x0 + 50, y0 + 66, w - 80, h - 110
    for g in (0, 25, 50, 75, 100):
        gy = by + bh - g / 100.0 * bh
        p.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#ececec"/>' % (bx, gy, bx + bw, gy))
        p.append('<text x="%d" y="%.1f" font-size="9.5" fill="#aaa" text-anchor="end">%d%%</text>' % (bx - 6, gy + 3, g))
    groups = [('big_dead', 5), ('big_dead', 10), ('big_dead', 20), ('big_dead', 60),
              ('small_born', 5), ('small_born', 20)]
    gw = bw / len(groups)
    bwid = gw / 6.6
    for gi, (fam, hz) in enumerate(groups):
        p.append('<text x="%.1f" y="%d" font-size="10" fill="#666" text-anchor="middle">%s %d 根</text>'
                 % (bx + gw * gi + gw / 2, by + bh + 15, '大死→新' if fam == 'big_dead' else '小生→死', hz))
        for mi, m in enumerate(MODES):
            v = D[m]['event']['%s_%d' % (fam, hz)]['rate']
            xx = bx + gw * gi + gw / 2 - bwid * 5 / 2 + mi * bwid
            hh = bh * v / 100.0
            p.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s" opacity="0.9"/>'
                     % (xx, by + bh - hh, bwid - 1.4, hh, COL[m]))
            p.append('<text x="%.1f" y="%.1f" font-size="8.5" fill="#444" text-anchor="middle">%.0f</text>'
                     % (xx + bwid / 2, by + bh - hh - 3, v))

    lx, ly = 70, H - 34
    for i, m in enumerate(MODES):
        p.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="8"/>'
                 % (lx + i * 230, ly, lx + i * 230 + 18, ly, COL[m]))
        p.append('<text x="%d" y="%d" font-size="11" fill="#333">%s</text>' % (lx + i * 230 + 26, ly + 4, LBL[m]))
    p.append('<text x="%d" y="%d" font-size="10.5" fill="#999">只描述结构漂移，不含收益、不打分、不判断哪个参数更好</text>'
             % (lx + 1180, ly + 4))

    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
           'font-family="Microsoft YaHei, sans-serif">%s</svg>' % (W, H, W, H, ''.join(p)))
    svg_path = os.path.join(OUT_DIR, 'param_sensitivity.svg')
    open(svg_path, 'w', encoding='utf-8').write(svg)
    png = os.path.join(OUT_DIR, 'param_sensitivity.png')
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
