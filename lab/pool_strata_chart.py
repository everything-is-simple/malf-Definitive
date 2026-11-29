# -*- coding: utf-8 -*-
"""V-04 分层对照图：data/processed/history/pool_strata/summary.json -> docs/media/pool_strata.png"""
import json
import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'data', 'processed', 'history', 'pool_strata', 'summary.json')
DOCS = os.path.join(ROOT, 'docs', 'media')
W, H = 1500, 640

T = ['all', '1', '2', '3']
LBL = {'all': '全池', '1': '低波', '2': '中波', '3': '高波'}
COL = {'all': '#9aa5b1', '1': '#2b6cb0', '2': '#1a9850', '3': '#c0392b'}


def bar(p, x, y, w, h, v, vmax, col, lab, lw=10):
    hh = h * v / vmax
    p.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s"/>' % (x, y + h - hh, lw, hh, col))
    p.append('<text x="%.1f" y="%.1f" font-size="9" fill="#333" text-anchor="middle">%s</text>' % (x + lw / 2, y + h - hh - 3, lab))


def main():
    S = json.load(open(SRC, encoding='utf-8'))
    D = S['tiers']
    p = ['<rect x="0" y="0" width="%d" height="%d" fill="#ffffff"/>' % (W, H)]
    p.append('<text x="40" y="40" font-size="22" font-weight="bold" fill="#222">'
             '按当年波动率三分建池：读数几乎不动</text>')
    p.append('<text x="40" y="66" font-size="12" fill="#888">'
             '5,913 只全历史；每年按年化波动（日对数收益标准差 × √252，年内≥120 根）三分，'
             '票每年归一次层；把每条波段按出生年的层归档</text>')

    groups = [('小只数 P90', lambda d: (d['small']['p90'], d['small']['p50']), 12),
              ('大只数 P90（UP）', lambda d: (d['big']['up']['p90'], None), 26),
              ('四格 同向（%）', lambda d: (d['rel']['same'], None), 60),
              ('接管占比（%）', lambda d: (d['big']['by_kill'], None), 50),
              ('大死→5 根新（%）', lambda d: (d['event']['big_dead_5']['rate'], None), 90),
              ('小生→5 根死（%）', lambda d: (d['event']['small_born_5']['rate'], None), 30)]
    x0, y0, gwd = 60, 100, 235
    for gi, (title, fn, vmax) in enumerate(groups):
        gx = x0 + gi * gwd
        p.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#fafafa" stroke="#e3e3e3"/>'
                 % (gx, y0, gwd - 16, 400))
        p.append('<text x="%d" y="%d" font-size="12" font-weight="bold" fill="#333">%s</text>' % (gx + 8, y0 + 22, title))
        bx, by, bh = gx + 14, y0 + 54, 300
        for j, t in enumerate(T):
            v, v2 = fn(D[t])
            x = bx + j * 52
            bar(p, x, by, bspace(0), bh, v, vmax, COL[t], ('%.0f' % v))
            p.append('<text x="%.1f" y="%d" font-size="9.5" fill="#666" text-anchor="middle">%s</text>'
                     % (x + 5, by + bh + 16, LBL[t]))
            if v2 is not None:
                p.append('<circle cx="%.1f" cy="%.1f" r="3" fill="#333"/>' % (x + 5, by + bh - bh * v2 / vmax))
        p.append('<text x="%d" y="%d" font-size="9" fill="#999">黑点 = 另一分位（小只数格为 P50）</text>' % (bx, by + bh + 32))

    p.append('<text x="60" y="%d" font-size="11" fill="#c0392b">'
             '判据（跑前定死）：只数 P90 相对差 ≤10%%、四格 ≤3pp。实测 P90 差 −4.5%% ~ +4.5%%、同向极差 0.94pp —— 全部通过。</text>'
             % (H - 74))
    p.append('<text x="60" y="%d" font-size="10.5" fill="#666">'
             '边界：这是"逐年三分、票会移动"的分层，不是固定成分池；波动率不等于市值，市值层（V-04b）因本机无股本序列未做。</text>'
             % (H - 50))
    p.append('<text x="60" y="%d" font-size="10.5" fill="#999">只描述结构，不含收益、不打分。</text>' % (H - 28))

    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
           'font-family="Microsoft YaHei, sans-serif">%s</svg>' % (W, H, W, H, ''.join(p)))
    sp = os.path.join(DOCS, 'pool_strata.svg')
    open(sp, 'w', encoding='utf-8').write(svg)
    png = os.path.join(DOCS, 'pool_strata.png')
    if os.path.exists(png):
        os.remove(png)
    chrome = r'C:\Program Files\Google\Chrome\Application\chrome.exe'
    subprocess.run([chrome, '--headless=new', '--disable-gpu', '--no-first-run',
                    '--user-data-dir=' + tempfile.mkdtemp(), '--window-size=%d,%d' % (W, H),
                    '--force-device-scale-factor=2', '--screenshot=' + png,
                    'file:///' + sp.replace('\\', '/')], capture_output=True, timeout=120)
    print('写出', png)


def bspace(x):
    return 34


if __name__ == '__main__':
    main()
