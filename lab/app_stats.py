# -*- coding: utf-8 -*-
"""观察手册用的统计：全市场宽度的状态分布、状态转移、个股层波段寿命。

全部从已生成的数据算，不另做假设；口径写进输出，供文档引用。

输入：
  data/processed/history/breadth/breadth_daily.csv
  data/processed/_diag_history/percentile_first.json（只取波段表，不全量统计）
输出：
  data/processed/history/app_stats.json
"""

# ==== PATH-SHIM (auto, drive-independent) ====
# 说明：本段由 fix-paths.py 注入。作用是把历史遗留的 X:\绝对路径
# 在运行时映射到「项目所在盘/工作区」下的相对位置，换盘符无需改代码。
# 需要强制指定工作区时，设置环境变量 MALF_WORKSPACE=<工作区根目录>。
import os as _shim_os
import re as _shim_re


def _shim_project_root():
    p = _shim_os.path.dirname(_shim_os.path.abspath(__file__))
    cur = p
    for _ in range(6):
        if _shim_os.path.isdir(_shim_os.path.join(cur, ".git")):
            return cur
        nxt = _shim_os.path.dirname(cur)
        if nxt == cur:
            break
        cur = nxt
    return p


def _shim_workspace():
    env = _shim_os.environ.get("MALF_WORKSPACE")
    if env:
        return env
    proj = _shim_project_root()
    ws = _shim_os.path.dirname(proj)
    probe = proj
    for _ in range(3):
        probe = _shim_os.path.dirname(probe)
        if probe and _shim_os.path.isdir(_shim_os.path.join(probe, "malf-Definitive")):
            ws = probe
            break
    return ws


_SHIM_WS = _shim_workspace()
_SHIM_BASE = _shim_project_root()
_SHIM_CACHE = {}


def _shim_deep_lookup(top):
    """在 工作区/工作区下一层 里找同名目录，兜住“项目被放进子文件夹”的情况。"""
    if top in _SHIM_CACHE:
        return _SHIM_CACHE[top]
    found = None
    roots = [_SHIM_WS]
    try:
        for name in _shim_os.listdir(_SHIM_WS):
            sub = _shim_os.path.join(_SHIM_WS, name)
            if _shim_os.path.isdir(sub):
                roots.append(sub)
    except OSError:
        pass
    for r in roots:
        cand = _shim_os.path.join(r, top)
        if _shim_os.path.isdir(cand):
            found = cand
            break
    _SHIM_CACHE[top] = found
    return found


def _shim_available_roots():
    roots = []
    for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        _r = _c + ":" + _shim_os.sep
        if _shim_os.path.isdir(_r):
            roots.append(_r)
    return roots


def _fx(_p):
    """把 X:\a\b / Y:/a/b 映射成 <工作区>/a/b（按存在性择优）。"""
    _p = str(_p)
    _m = _shim_re.match(r"^([A-Za-z]):[\\/]+(.*)$", _p)
    if not _m:
        return _p
    rel = _m.group(2).replace("/", _shim_os.sep)
    cands = []
    base = _SHIM_BASE
    for _ in range(4):
        base = _shim_os.path.dirname(base)
        if not base:
            break
        cands.append(_shim_os.path.join(base, rel))
    cands.append(_shim_os.path.join(_SHIM_WS, rel))
    for c in cands:
        if _shim_os.path.exists(c):
            return c
    top = rel.split(_shim_os.sep)[0]
    deep = _shim_deep_lookup(top)
    if deep:
        cand = _shim_os.path.join(deep, *rel.split(_shim_os.sep)[1:])
        if _shim_os.path.exists(cand):
            return cand
        if len(rel.split(_shim_os.sep)) == 1:
            return deep
    for _root in _shim_available_roots():
        cand = _shim_os.path.join(_root, rel)
        if _shim_os.path.exists(cand):
            return cand
    return cands[0]


# ==== /PATH-SHIM ====

# _PATH_SHIM_V1_
import csv
import json
import os
import statistics

ROOT = _fx(r'I:\malf-Definitive')
BREADTH = os.path.join(ROOT, 'data', 'processed', 'history', 'breadth', 'breadth_daily.csv')
ENGINE = os.path.join(ROOT, 'data', 'processed', '_diag_history', 'percentile_first.json')
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'app_stats.json')

DEEP, MID, STRONG = 0.15, 0.50, 0.70
COOLDOWN = 20          # 去抖：同一状态 20 个交易日内再次进入，不算新事件


def pct(x, n=1):
    return round(100.0 * x / n, 1) if n else None


def main():
    rows = [r for r in csv.DictReader(open(BREADTH, encoding='utf-8')) if r['date'] >= '2005-01-01']
    dates = [r['date'] for r in rows]
    up = [float(r['big_up_sh']) for r in rows]
    dn = [float(r['big_dn_sh']) for r in rows]
    same = [float(r['rel_same_sh']) for r in rows]
    n = len(rows)

    # A 状态占比
    tiers = {'deep(<15%)': [0, 0], 'mid(15-50%)': [0, 0], 'mid2(50-70%)': [0, 0], 'strong(≥70%)': [0, 0]}
    for v in up:
        key = ('deep(<15%)' if v < DEEP else 'mid(15-50%)' if v < MID else
               'mid2(50-70%)' if v < STRONG else 'strong(≥70%)')
        tiers[key][0] += 1
        tiers[key][1] += 1
    tier_share = {k: {'days': v[0], 'share_pct': pct(v[0], n)} for k, v in tiers.items()}

    # 连续段长度
    def runs(cond):
        out, cur = [], 0
        for v in cond:
            if v:
                cur += 1
            elif cur:
                out.append(cur)
                cur = 0
        if cur:
            out.append(cur)
        return out

    strong_runs = runs([v >= STRONG for v in up])
    deep_runs = runs([v < DEEP for v in up])

    # B 事件（首次进入 + 冷却去抖）
    def events(cond):
        ev, last = [], -10 ** 9
        for i, v in enumerate(cond):
            if v and i - last > COOLDOWN:
                ev.append(i)
                last = i
        return ev

    deep_ev = events([v < DEEP for v in up])
    strong_ev = events([v >= STRONG for v in up])

    def reach(start, target, horizon, direction='up'):
        for j in range(start + 1, min(start + horizon + 1, n)):
            if (direction == 'up' and up[j] >= target) or (direction == 'down' and up[j] <= target):
                return j - start
        return None

    rec50 = [reach(i, MID, 120) for i in deep_ev]
    rec50_hits = [x for x in rec50 if x]
    new_low = [reach(i, DEEP, 120, direction='down') for i in strong_ev]
    new_low_hits = [x for x in new_low if x]

    # 强势→深跌 的间隔（每次强势事件之后最近一次深跌）
    spans, same_year = [], 0
    for i in strong_ev:
        nxt = next((j for j in deep_ev if j > i), None)
        if nxt is None:
            continue
        spans.append(nxt - i)
        if dates[i][:4] == dates[nxt][:4]:
            same_year += 1

    # C 同向占比的偏离
    same_dev = [abs(v - 0.5) for v in same]

    # D 个股层：波段寿命
    m = json.load(open(ENGINE, encoding='utf-8'))
    small = [w['d'] - w['b'] for w in m['small'] if isinstance(w.get('d'), int) and isinstance(w.get('b'), int)]
    big = [w['d'] - w['b'] for w in m['big'] if isinstance(w.get('d'), int) and isinstance(w.get('b'), int)]

    def dist(vals):
        s = sorted(vals)
        return {'n': len(s), 'median': statistics.median(s), 'p25': s[int(0.25 * (len(s) - 1))],
                'p75': s[int(0.75 * (len(s) - 1))], 'p90': s[int(0.90 * (len(s) - 1))],
                'p99': s[int(0.99 * (len(s) - 1))], 'max': s[-1]}

    res = {
        'window': {'from': dates[0], 'to': dates[-1], 'days': n},
        'policy': {'deep': DEEP, 'mid': MID, 'strong': STRONG, 'cooldown_bars': COOLDOWN,
                   'target': '大波段涨活占比 big_up_sh'},
        'tiers': tier_share,
        'runs': {'strong': {'n': len(strong_runs), 'median': statistics.median(strong_runs),
                            'p90': sorted(strong_runs)[int(0.9 * (len(strong_runs) - 1))],
                            'max': max(strong_runs)},
                 'deep': {'n': len(deep_runs), 'median': statistics.median(deep_runs),
                          'p90': sorted(deep_runs)[int(0.9 * (len(deep_runs) - 1))],
                          'max': max(deep_runs)}},
        'events': {
            'deep_n': len(deep_ev),
            'deep_to_50_within120_n': len(rec50_hits),
            'deep_to_50_median_bars': statistics.median(rec50_hits) if rec50_hits else None,
            'deep_to_50_rate_pct': pct(len(rec50_hits), len(deep_ev)),
            'strong_n': len(strong_ev),
            'strong_to_deep_within120_n': len(new_low_hits),
            'strong_to_deep_median_bars': statistics.median(new_low_hits) if new_low_hits else None,
            'strong_to_deep_rate_pct': pct(len(new_low_hits), len(strong_ev)),
        },
        'strong_to_deep_span': {'n': len(spans), 'median': statistics.median(spans) if spans else None,
                                'p25': sorted(spans)[int(0.25 * (len(spans) - 1))] if spans else None,
                                'p75': sorted(spans)[int(0.75 * (len(spans) - 1))] if spans else None,
                                'same_year_pct': pct(same_year, len(spans)),
                                'max': max(spans) if spans else None},
        'same_dev': {'mean_abs_dev': round(statistics.mean(same_dev), 4),
                     'p90_abs_dev': round(sorted(same_dev)[int(0.9 * (len(same_dev) - 1))], 4)},
        'wave_life': {'small': dist(small), 'big': dist(big)},
    }
    json.dump(res, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    print('窗口 %s ~ %s（%d 日）' % (dates[0], dates[-1], n))
    print('分档占比：' + '，'.join('%s %.1f%%（%d 日）' % (k, v['share_pct'], v['days']) for k, v in tier_share.items()))
    print('连续段：强势 中位 %s 根（%d 段，最长 %s）；深跌 中位 %s 根（%d 段，最长 %s）'
          % (res['runs']['strong']['median'], len(strong_runs), max(strong_runs),
             res['runs']['deep']['median'], len(deep_runs), max(deep_runs)))
    print('深跌事件 %d 次；120 根内回到 50%% 的 %d 次（%.1f%%），中位 %s 根'
          % (len(deep_ev), len(rec50_hits), pct(len(rec50_hits), len(deep_ev)),
             res['events']['deep_to_50_median_bars']))
    print('强势事件 %d 次；120 根内跌破 15%% 的 %d 次（%.1f%%），中位 %s 根'
          % (len(strong_ev), len(new_low_hits), pct(len(new_low_hits), len(strong_ev)),
             res['events']['strong_to_deep_median_bars']))
    print('强势→深跌：%d 段，间隔中位 %s 根（P25 %s / P75 %s），同年内完成 %.1f%%'
          % (len(spans), res['strong_to_deep_span']['median'],
             res['strong_to_deep_span']['p25'], res['strong_to_deep_span']['p75'],
             res['strong_to_deep_span']['same_year_pct']))
    print('同向占比偏离 50%%：平均 %.1fpp，P90 %.1fpp' % (100 * res['same_dev']['mean_abs_dev'],
                                                     100 * res['same_dev']['p90_abs_dev']))
    print('小波段寿命（根）：中位 %s / P90 %s / 最大 %s'
          % (res['wave_life']['small']['median'], res['wave_life']['small']['p90'],
             res['wave_life']['small']['max']))
    print('大波段寿命（根）：中位 %s / P90 %s / 最大 %s'
          % (res['wave_life']['big']['median'], res['wave_life']['big']['p90'],
             res['wave_life']['big']['max']))


if __name__ == '__main__':
    main()
