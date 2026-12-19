# -*- coding: utf-8 -*-
"""把一次性全长跑出来的 MALF 结果与宽度日序，按年切成「可读、可查」的年度加工件。

设计原则：**引擎只跑一次（全长连续），年度切分只是存储与阅读视图**——
按年独立重跑会切断跨年波段，那是错的。

输入：
  <engine_json>    malf 输出的 percentile_first.json（小/大波段表）
  <breadth_csv>    breadth_daily.py 输出的宽度日序
输出（默认 data/processed/history/yearly/）：
  breadth_YYYY.csv          当年宽度日序
  waves_dead_YYYY.csv       当年死亡的波段（含出生日、根数、跨度）
  malf_YYYY_summary.json    当年汇总（出生/死亡/存活、方向分布、跨度分位）
  yearly_index.json         全局索引与总表（供观察文件引用）

用法：python lab/yearly_slices.py <engine_json> <breadth_csv> [outdir]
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
import sys

YEAR_FROM, YEAR_TO = 2005, 2026


def load_engine(path):
    m = json.load(open(path, encoding='utf-8'))
    return m.get('small', []), m.get('big', []), m.get('alive_big', [])


def key_of(w):
    for k in ('final_span', 'span', 'n'):
        if k in w:
            return k
    return None


def main():
    eng = sys.argv[1]
    breadth = sys.argv[2]
    outdir = sys.argv[3] if len(sys.argv) > 3 else _fx(r'I:\malf-Definitive\data\processed\history\yearly')
    os.makedirs(outdir, exist_ok=True)

    small, big, alive = load_engine(eng)
    brows = list(csv.DictReader(open(breadth, encoding='utf-8')))
    bby = {}
    for r in brows:
        bby.setdefault(int(r['date'][:4]), []).append(r)

    index = {'years': {}, 'source': {'engine': os.path.basename(eng), 'breadth': os.path.basename(breadth)}}
    for y in range(YEAR_FROM, YEAR_TO + 1):
        yr = [r for r in brows if r['date'][:4] == str(y)]
        if yr:
            with open(os.path.join(outdir, 'breadth_%d.csv' % y), 'w', encoding='utf-8', newline='') as fh:
                w = csv.DictWriter(fh, fieldnames=list(yr[0].keys()))
                w.writeheader()
                w.writerows(yr)

        died = [x for x in small if str(x.get('dd', ''))[:4] == str(y)]
        bdied = [x for x in big if str(x.get('dd', ''))[:4] == str(y)]
        born_s = [x for x in small if str(x.get('bd', ''))[:4] == str(y)]
        born_b = [x for x in big if str(x.get('bd', ''))[:4] == str(y)]

        for tag, rows in (('small', died), ('big', bdied)):
            if not rows:
                continue
            fn = os.path.join(outdir, 'waves_dead_%d_%s.csv' % (y, tag))
            keys = sorted(rows[0].keys())
            with open(fn, 'w', encoding='utf-8', newline='') as fh:
                w = csv.DictWriter(fh, fieldnames=keys, extrasaction='ignore')
                w.writeheader()
                w.writerows(rows)

        def dist(rows, field):
            vals = [x.get(field) for x in rows if isinstance(x.get(field), (int, float))]
            if not vals:
                return None
            s = sorted(vals)
            return {'n': len(vals), 'median': round(statistics.median(s), 2),
                    'p90': s[int(0.9 * (len(s) - 1))], 'max': s[-1]}

        summ = {
            'year': y,
            'breadth': ({'days': len(yr), 'first': yr[0]['date'], 'last': yr[-1]['date'],
                         'n_mean': round(statistics.mean(float(r['n']) for r in yr), 0),
                         'big_up_sh_mean': round(statistics.mean(float(r['big_up_sh']) for r in yr), 4),
                         'big_dn_sh_mean': round(statistics.mean(float(r['big_dn_sh']) for r in yr), 4),
                         'small_up_sh_mean': round(statistics.mean(float(r['small_up_sh']) for r in yr), 4),
                         'rel_same_sh_mean': round(statistics.mean(float(r['rel_same_sh']) for r in yr), 4),
                         'big_up_sh_max': round(max(float(r['big_up_sh']) for r in yr), 4),
                         'big_up_sh_min': round(min(float(r['big_up_sh']) for r in yr), 4),
                         } if yr else None),
            'died_small': len(died), 'died_big': len(bdied),
            'born_small': len(born_s), 'born_big': len(born_b),
            'small_bars_dist': dist(died, 'd'), 'big_bars_dist': dist(bdied, 'd'),
            'small_final_span_dist': dist(died, 'final_span'),
            'big_final_span_dist': dist(bdied, 'final_span'),
        }
        index['years'][str(y)] = summ
        json.dump(summ, open(os.path.join(outdir, 'malf_%d_summary.json' % y), 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=1)
        print('%d：宽度 %d 日  死亡小 %d / 大 %d  出生小 %d / 大 %d'
              % (y, len(yr), len(died), len(bdied), len(born_s), len(born_b)), flush=True)

    json.dump(index, open(os.path.join(outdir, 'yearly_index.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print('->', os.path.join(outdir, 'yearly_index.json'))


if __name__ == '__main__':
    main()
