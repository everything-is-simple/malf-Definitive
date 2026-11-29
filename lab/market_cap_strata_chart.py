# -*- coding: utf-8 -*-
"""V-04b 市值分层对照图：
data/processed/history/market_cap_strata/summary.json -> docs/media/market_cap_strata.png
"""
import json
import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'data', 'processed', 'history', 'market_cap_strata', 'summary.json')
DOCS = os.path.join(ROOT, 'docs', 'media')
W, H = 1500, 900

T = ['1', '2', '3', 'all', 'full']
LBL = {'1': '大市值', '2': '中市值', '3': '小市值', 'all': '样本池', 'full': '全市场'}
COL = {'1': '#c0392b', '2': '#1a9850', '3': '#2b6cb0', 'all': '#9aa5b1', 'full': '#d9d9d9'}


def bar(p, x, y, w, h, v, vmax, col, lab, lw=26):
    hh = h * v / vmax
    p.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s"/>' % (x, y + h - hh, lw, hh, col))
    p.append('<text x="%.1f" y="%.1f" font-size="10" fill="#333" text-anchor="middle">%s</text>'
             % (x + lw / 2, y + h - hh - 4, lab))


def main():
    S = json.load(open(SRC, encoding='utf-8'))
    D = dict(S['tiers'])
    D['full'] = S['baseline_full']
    R = S.get('random') or []

    p = ['<rect x="0" y="0" width="%d" height="%d" fill="#ffffff"/>' % (W, H)]
    p.append('<text x="40" y="40" font-size="22" font-weight="bold" fill="#222">'
             '按“当前总市值”三分建池：四格不动，只有大波段上涨段的“段数尾部”明显分层</text>')
    p.append('<text x="40" y="66" font-size="12" fill="#888">'
             '抽样 500 只（市值区间分 5 段各 100 条，通达信口径 2026.11.27），按当前总市值在样本内三分；'
             '只对这 500 只重跑引擎，每条波段按“该票所属层”归档</text>')

    groups = [('小只数 P90（黑点=P50）', lambda d: (d['small']['p90'], d['small']['p50']), 12),
              ('大只数 P90（UP）', lambda d: (d['big']['up']['p90'], d['big']['up']['med']), 32),
              ('四格 同向（%）', lambda d: (d['rel']['same'], None), 60),
              ('接管占比（%）', lambda d: (d['big']['by_kill'], None), 50),
              ('大死→5 根新生（%）', lambda d: (d['event']['big_dead_5']['rate'], None), 90),
              ('小生→5 根死（%）', lambda d: (d['event']['small_born_5']['rate'], None), 30)]
    x0, y0, gwd = 56, 100, 238
    for gi, (title, fn, vmax) in enumerate(groups):
        gx = x0 + gi * gwd
        p.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#fafafa" stroke="#e3e3e3"/>'
                 % (gx, y0, gwd - 16, 386))
        p.append('<text x="%d" y="%d" font-size="12" font-weight="bold" fill="#333">%s</text>'
                 % (gx + 8, y0 + 22, title))
        bx, by, bh = gx + 10, y0 + 54, 286
        for j, t in enumerate(T):
            v, v2 = fn(D[t])
            x = bx + j * 44
            bar(p, x, by, 0, bh, v, vmax, COL[t], '%.0f' % v)
            p.append('<text x="%.1f" y="%d" font-size="9" fill="#666" text-anchor="middle">%s</text>'
                     % (x + 13, by + bh + 16, LBL[t]))
            if v2 is not None:
                p.append('<circle cx="%.1f" cy="%.1f" r="3" fill="#222"/>' % (x + 13, by + bh - bh * v2 / vmax))

    # 下半：噪声底对撞
    yb = 520
    p.append('<text x="40" y="%d" font-size="15" font-weight="bold" fill="#222">'
             '关键对照：同一批 500 只打乱后再三分（随机对照），量出“抽样噪声底”</text>' % (yb + 6))
    panels = [('大波段 UP 只数 P90 层间极差', 31.8, 4.0, '%'),
              ('四格 同向 层间极差', 0.97, 0.53, 'pp'),
              ('接管占比 层间极差', 2.5, 2.3, 'pp')]
    pw = 300
    for i, (title, a, b, unit) in enumerate(panels):
        px = 56 + i * (pw + 60)
        p.append('<text x="%d" y="%d" font-size="11.5" fill="#333">%s</text>' % (px, yb + 36, title))
        vmax = max(a, b) * 1.25
        for j, (val, lab, col) in enumerate(((a, '市值层', '#c0392b'), (b, '随机对照', '#999'))):
            x = px + j * 70
            p.append('<rect x="%d" y="%d" width="52" height="%.1f" fill="%s"/>'
                     % (x, yb + 150 - 110 * val / vmax, 110 * val / vmax, col))
            p.append('<text x="%d" y="%d" font-size="11" fill="#333" text-anchor="middle">%s%s</text>'
                     % (x + 26, yb + 150 - 110 * val / vmax - 6, val, unit))
            p.append('<text x="%d" y="%d" font-size="10" fill="#666" text-anchor="middle">%s</text>'
                     % (x + 26, yb + 168, lab))

    p.append('<text x="40" y="%d" font-size="12.5" fill="#c0392b">'
             '判据（沿用 V-04）：只数 P90 相对差 ≤10%%，四格 ≤3pp。'
             '四格、寿命、接管、事件全过；大波段 UP 段的 P90 破线：大市值 29 / 小市值 22（±12~16%%）。</text>' % (H - 108))
    p.append('<text x="40" y="%d" font-size="11.5" fill="#333">'
             '层间极差 31.8%% 远高于随机对照 4.0%% —— 这是真结构差异，不是抽样抖动：'
             '大票的上涨段被切得更碎（段数更多），小票的上涨段更“整”。</text>' % (H - 84))
    p.append('<text x="40" y="%d" font-size="10.5" fill="#888">'
             '两条限制：① 用“今日市值”给“全历史”分层 → 前视偏差（早年小票不许变成今日上证 50）；'
             '② 样本池本身对大 UP P90 就有 +13.6%% 偏差（25 vs 全市场 22），绝对值不可当全市场读数。</text>' % (H - 58))
    p.append('<text x="40" y="%d" font-size="10.5" fill="#999">只描述结构，不含收益、不打分。</text>' % (H - 32))

    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
           'font-family="Microsoft YaHei, sans-serif">%s</svg>' % (W, H, W, H, ''.join(p)))
    os.makedirs(DOCS, exist_ok=True)
    sp = os.path.join(DOCS, 'market_cap_strata.svg')
    open(sp, 'w', encoding='utf-8').write(svg)
    png = os.path.join(DOCS, 'market_cap_strata.png')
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
