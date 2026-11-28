# -*- coding: utf-8 -*-
"""全市场宽度图（观察层，不编号、不进定义）：读 data/processed/breadth/breadth_daily.csv，出 SVG。

四个面板共用时间轴（2020-01 – 2024-12，5 日平滑）：
  A 大波段三格   B 小波段三格   C 两层关系四格   D 深度（停≥5 根占比、大波段停滞分位均值）
用法：python lab/breadth_chart.py [breadth_csv] [out_svg]
输出：data/processed/breadth/breadth_2020_2024.svg
"""
import csv, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding='utf-8')

SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'data', 'processed', 'breadth', 'breadth_daily.csv')
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, 'data', 'processed', 'breadth', 'breadth_2020_2024.svg')

rows = list(csv.DictReader(open(SRC, encoding='utf-8')))
dates = [r['date'] for r in rows]
N = len(rows)
MA = 5


def series(key):
    return [float(r[key]) if r[key] not in ('', 'None') else None for r in rows]


def smooth(v, k=MA):
    out, run, buf = [], 0.0, []
    for x in v:
        if x is None:
            buf.append(None)
        else:
            buf.append(x)
        if len(buf) > k:
            buf.pop(0)
        good = [y for y in buf if y is not None]
        out.append(sum(good) / len(good) if good else None)
    return out


W, LEFT, RIGHT, PW = 1300, 96, 206, 1010
PAD_T, PANEL_H, GAP = 96, 150, 40
LEG_H = 0
TOP = PAD_T
H = PAD_T + 4 * (PANEL_H + GAP) + 70
GREEN, RED, GRAY, BLUE, AMBER, INK = '#0B7A3B', '#C31F26', '#8A8A8A', '#2C6FB5', '#C98A00', '#333333'

PANELS = [
    ('A　大波段：涨活 / 跌活 / 两层都空', [
        ('涨活 up_alive', smooth(series('big_up_sh')), GREEN, None),
        ('跌活 down_alive', smooth(series('big_dn_sh')), RED, None),
        ('都空 none', smooth([float(r['big_none']) / float(r['n']) for r in rows]), GRAY, 'dash'),
    ]),
    ('B　小波段：涨活 / 跌活 / 两层都空', [
        ('涨活 up_alive', smooth(series('small_up_sh')), GREEN, None),
        ('跌活 down_alive', smooth(series('small_dn_sh')), RED, None),
        ('都空 none', smooth([float(r['small_none']) / float(r['n']) for r in rows]), GRAY, 'dash'),
    ]),
    ('C　两层关系四格（P30）', [
        ('same 同向', smooth(series('rel_same_sh')), GREEN, None),
        ('counter 小逆大', smooth([float(r['rel_counter']) / float(r['n']) for r in rows]), AMBER, None),
        ('small_gap 小空大在', smooth([float(r['rel_small_gap']) / float(r['n']) for r in rows]), BLUE, None),
        ('none 都空', smooth([float(r['rel_none']) / float(r['n']) for r in rows]), GRAY, 'dash'),
    ]),
    ('D　深度：停 ≥5 根的标的占比、大波段停滞分位均值', [
        ('大波段 停≥5 根占比', smooth(series('big_span_ge5_sh')), INK, None),
        ('大波段 停滞分位均值', smooth(series('big_pct_span_mean')), BLUE, 'dash'),
        ('小波段 停≥5 根占比', smooth(series('small_span_ge5_sh')), GREEN, 'thin'),
    ]),
]


def xpos(i):
    return LEFT + (PW * i / (N - 1 if N > 1 else 1))


def ypos(v, top):
    return top + PANEL_H * (1 - max(0.0, min(1.0, v)))


o = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="100%%" '
     'font-family="Source Han Sans SC, Noto Sans CJK SC, Microsoft YaHei, sans-serif">' % (W, H)]
o.append('<rect width="%d" height="%d" fill="#FFFFFF"/>' % (W, H))
def _nsym():
    """标的数从同名 JSON 的 meta 取，取不到就退回「当日最多有 K 线数」。"""
    import json, os
    p = os.path.join(os.path.dirname(SRC), 'breadth_daily.json')
    try:
        m = json.load(open(p, encoding='utf-8'))
        return int(m['meta']['symbols'])
    except Exception:
        return max(int(r['n']) for r in rows)


o.append('<text x="%d" y="42" font-size="21" font-weight="700" fill="#1A1A1A">全市场宽度：MALF 结构状态（%d 只，%s – %s）</text>'
         % (LEFT, _nsym(), rows[0]['date'], rows[-1]['date']))
o.append('<text x="%d" y="68" font-size="12.5" fill="#555">下游观察层，不是 MALF 原生输出：分母 = 当日有 K 线的标的数；两层各自统计、不合成；5 日平滑；不排序、不打分、不产生动作。</text>'
         % LEFT)

for pi, (title, lines) in enumerate(PANELS):
    top = TOP + pi * (PANEL_H + GAP)
    o.append('<text x="%d" y="%d" font-size="14.5" font-weight="700" fill="#1A1A1A">%s</text>'
             % (LEFT, top - 10, title))
    # 网格与刻度
    for g in (0, 0.25, 0.5, 0.75, 1.0):
        yy = ypos(g, top)
        o.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#E3E3E3" stroke-width="1"/>'
                 % (LEFT, yy, LEFT + PW, yy))
        o.append('<text x="%d" y="%.1f" font-size="10.5" fill="#999" text-anchor="end">%d%%</text>'
                 % (LEFT - 8, yy + 3.5, int(g * 100)))
    # 年份刻度
    seen = set()
    for i, d in enumerate(dates):
        y = d[:4]
        if y not in seen:
            seen.add(y)
            xx = xpos(i)
            o.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="#EEEEEE" stroke-width="1"/>'
                     % (xx, top, xx, top + PANEL_H))
            o.append('<text x="%.1f" y="%d" font-size="10.5" fill="#888" text-anchor="middle">%s</text>'
                     % (xx, top + PANEL_H + 14, y))
    # 折线
    for li, (name, vals, color, style) in enumerate(lines):
        seg, cur = [], []
        for i, v in enumerate(vals):
            if v is None:
                if cur:
                    seg.append(cur)
                    cur = []
                continue
            cur.append((xpos(i), ypos(v, top)))
        if cur:
            seg.append(cur)
        dash = {'dash': ' stroke-dasharray="5 3"', 'thin': ' stroke-width="1.4"'}.get(style, ' stroke-width="2.0"')
        for s in seg:
            pts = ' '.join('%.1f,%.1f' % p for p in s)
            o.append('<polyline points="%s" fill="none" stroke="%s"%s/>' % (pts, color, dash))
        # 图例放右侧留白，避免压线
        o.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="2.4"%s/>'
                 % (LEFT + PW + 12, top + 10 + li * 16, LEFT + PW + 32, top + 10 + li * 16,
                    color, ' stroke-dasharray="4 3"' if style == 'dash' else ''))
        o.append('<text x="%d" y="%d" font-size="11" fill="#444">%s</text>'
                 % (LEFT + PW + 38, top + 14 + li * 16, name))

o.append(('<text x="%d" y="%d" font-size="11" fill="#777">读法：A/B 看两层方向占比（三格之和 = 100%%）；'
          'C 看四格（实测「小在大空」结构上为 0）；D 看深度与历史位置。'
          '宽度只描述结构，不预测涨跌。数据：%s</text>')
         % (LEFT, H - 26, os.path.relpath(SRC, ROOT).replace('\\', '/')))
o.append('</svg>')

open(OUT, 'w', encoding='utf-8').write('\n'.join(o))
print('->', OUT)

# 打印几个极值日，便于人工核对
for key, label in (('big_up_sh', '大波段涨活占比最高'), ('big_dn_sh', '大波段跌活占比最高')):
    v = series(key)
    ok = [(val, dates[i]) for i, val in enumerate(v) if val is not None]
    lo = sorted(ok)[:3]
    hi = sorted(ok)[-3:]
    print('%s：最高 %s；最低 %s' % (label, [(d, round(x, 3)) for x, d in reversed(hi)],
                                  [(d, round(x, 3)) for x, d in lo]))
