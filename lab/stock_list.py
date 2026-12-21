# -*- coding: utf-8 -*-
"""个股结构清单：2026-11-27 收盘后，全市场每只股票的两层状态。

一次全长跑（与 malf 引擎同一套 core 函数，不改引擎输出），产出：
  data/processed/history/stock_list/stock_structure_2026-11-27.csv
  data/processed/history/stock_list/summary.json

口径：
- 分位用扩展窗池在末根（= 死亡日 ≤ 2026-11-27 的同类已死波段），严格小于，池 <30 返回空；
- 大波段：cnt = 第几只新高/新低，nsw = 未推进时长，age = 波段年龄（根）；
- 小波段：n / no_new_span / wave_age；
- 两层关系用 layer_relation（P30）。
清单只描述，不排序成分数，不含任何动作。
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


def _fx_ref(_p):
    """trading-reference 已于 2026-12-21 迁移为 trading-book；J 优先、F 兜底，其余路径走 _fx。"""
    _p = str(_p)
    _m = _shim_re.match(r"^([A-Za-z]):[\\/]+(.*)$", _p)
    if _m:
        _parts = _m.group(2).replace("/", _shim_os.sep).split(_shim_os.sep)
        if _parts and _parts[0] == "trading-reference":
            for _d in ("J:", "F:"):
                _cand = _shim_os.path.join(_d + _shim_os.sep, "trading-book", *_parts[1:])
                if _shim_os.path.exists(_cand):
                    return _cand
    return _fx(_p)


# ==== /PATH-SHIM ====

# _PATH_SHIM_V1_
import collections
import csv
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from malf.core import small_run, small_waves, big_run, big_snaps, big_final_span, _px, layer_relation
from malf.percentile import ExpandingPool, pct

BARS = os.path.join(ROOT, 'data', 'raw', 'history', 'bars_all_history.csv')
XLSX = _fx_ref(r'I:\trading-reference\申万行业分类\申万行业分类2021-当前分类-由官网两份xls生成-截至20261204.xlsx')
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'stock_list')
csv.field_size_limit(1 << 20)


def read_classification():
    """申万最新分类：代码 -> (公司简称, 一级, 二级)。按单元格引用解析，合并单元格向下沿用。"""
    import zipfile
    import xml.etree.ElementTree as ET
    NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    z = zipfile.ZipFile(XLSX)
    shared = [''.join(t.text or '' for t in si.iter(NS + 't'))
              for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall(NS + 'si')]
    sheet = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
    out, cur1, cur2 = {}, '', ''
    for row in sheet.iter(NS + 'row'):
        cells = {}
        for c in row.findall(NS + 'c'):
            col = ''.join(ch for ch in (c.get('r') or '') if ch.isalpha())
            v = c.find(NS + 'v')
            cells[col] = '' if v is None else (shared[int(v.text)] if c.get('t') == 's' else v.text)
        code = cells.get('C', '').strip()
        cur1, cur2 = cells.get('E', '').strip() or cur1, cells.get('F', '').strip() or cur2
        if code.endswith(('.SH', '.SZ', '.BJ')):
            out.setdefault(code, (cells.get('D', '').strip(), cur1, cur2))
    return out


def suffix(sym):
    if '.' in sym:          # 历史库文件名不对称：沪、北带后缀，深不带
        return sym
    if sym.startswith(('60', '68', '69')):
        return sym + '.SH'
    if sym.startswith(('43', '83', '87', '92')):
        return sym + '.BJ'
    return sym + '.SZ'


def main():
    t0 = time.time()
    rows = collections.defaultdict(list)
    for x in csv.DictReader(open(BARS, encoding='utf-8')):
        rows[x['symbol']].append((x['date'], float(x['open']), float(x['high']),
                                  float(x['low']), float(x['close'])))
    print('读入 %d 只、%d 根（%.0fs）' % (len(rows), sum(len(v) for v in rows.values()), time.time() - t0), flush=True)
    for k in rows:
        rows[k].sort(key=lambda t: t[0])

    state, dead_small, dead_big = {}, [], []
    for n, s in enumerate(sorted(rows), 1):
        bars = rows[s]
        H = [_px(b[2]) for b in bars]
        L = [_px(b[3]) for b in bars]
        ev, snaps_s = small_run(bars)
        SW = small_waves(ev)
        for w in SW:
            if w.get('d') is not None:
                w['sym'] = s
                w['dd'] = bars[w['d']][0]
                dead_small.append(w)
        for w in SW:
            if w.get('d') is None:
                w['sym'] = s
                w['dd'] = None
        bigs, alive = big_run(H, L, SW)
        snaps_b = big_snaps(H, L, bigs, alive)
        for w in bigs:
            w['sym'] = s
            w['dd'] = bars[w['d']][0]
            w['final_span'] = big_final_span(w, snaps_b)
            dead_big.append(w)
        if alive is not None:
            alive['sym'] = s
        last = len(bars) - 1
        sn, bn = snaps_s[last], snaps_b[last]
        state[s] = dict(date=bars[last][0], small=sn, big=bn, bars=last + 1,
                        rel=None if (sn is None or bn is None) else layer_relation(sn, bn))
        if n % 500 == 0:
            print('  %d/%d 只（%.0fs）' % (n, len(rows), time.time() - t0), flush=True)

    print('跑完：%d 只，%d 根（%.0fs）；已死小波段 %d、大波段 %d'
          % (len(state), sum(len(v) for v in rows.values()), time.time() - t0,
             len(dead_small), len(dead_big)), flush=True)

    # 末根的分位池：死亡日不晚于末根（= 全部已死）
    last_date = max(v['date'] for v in state.values())
    ps = ExpandingPool(dead_small, 'n')
    pb = ExpandingPool(dead_big, 'cnt')
    pool_s = {d: ps.before(last_date, d) for d in ('UP', 'DN')}
    pool_b = {d: pb.before(last_date, d) for d in ('UP', 'DN')}

    cls = read_classification()
    recs = []
    for s in sorted(state):
        st = state[s]
        sn, bn = st['small'], st['big']
        c = cls.get(suffix(s), ('', '', ''))
        rec = dict(sym=s, name=c[0], ind1=c[1], ind2=c[2], date=st['date'], bars=st['bars'])
        if sn is None:
            rec.update(small_phase='', small_dir='', small_n='', small_nsw='', small_age='',
                       small_pct_n='', small_pct_span='')
        else:
            rec.update(small_phase=sn['phase'], small_dir=sn['dir'], small_n=sn['n'],
                       small_nsw=sn['no_new_span'], small_age=sn.get('wave_age'),
                       small_pct_n=pct(pool_s[sn['dir']][0], sn['n']),
                       small_pct_span=pct(pool_s[sn['dir']][1], sn['no_new_span']))
        if bn is None:
            rec.update(big_phase='', big_dir='', big_cnt='', big_nsw='', big_age='',
                       big_pct_cnt='', big_pct_span='')
        else:
            rec.update(big_phase=bn['phase'], big_dir=bn['dir'], big_cnt=bn['n'],
                       big_nsw=bn['no_new_span'], big_age=bn.get('wave_age'),
                       big_pct_cnt=pct(pool_b[bn['dir']][0], bn['n']),
                       big_pct_span=pct(pool_b[bn['dir']][1], bn['no_new_span']))
        rec.update(
            rel='' if st['rel'] is None else st['rel']['rel'],
            stale=0 if st['date'] == last_date else 1,
            small_below_big_high='' if st['rel'] is None or st['rel']['small_below_big_high'] is None
            else int(st['rel']['small_below_big_high']))
        recs.append(rec)

    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, 'stock_structure_%s.csv' % last_date)
    keys = list(recs[0].keys())
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(recs)

    # 汇总
    # 汇总：只算"末根当天有成交"的股票；已停牌/退市的列出条数，不进统计
    def q(vals, p):
        v = sorted(vals)
        return v[int(p * (len(v) - 1))] if v else None

    fresh = [r for r in recs if r['stale'] == 0]
    ages_b = [r['big_age'] for r in fresh if isinstance(r['big_age'], int)]
    ages_s = [r['small_age'] for r in fresh if isinstance(r['small_age'], int)]
    summary = dict(
        date=last_date, stocks=len(recs), fresh=len(fresh), stale=len(recs) - len(fresh),
        big=dict(alive=len(ages_b),
                 dir=dict(collections.Counter(r['big_dir'] for r in fresh if r['big_dir'])),
                 phase=dict(collections.Counter(r['big_phase'] for r in fresh if r['big_phase'])),
                 age=dict(p25=q(ages_b, .25), median=q(ages_b, .5), p75=q(ages_b, .75),
                          p90=q(ages_b, .9), p99=q(ages_b, .99), max=max(ages_b))),
        small=dict(alive=len(ages_s),
                   phase=dict(collections.Counter(r['small_phase'] for r in fresh if r['small_phase'])),
                   age=dict(median=q(ages_s, .5), p90=q(ages_s, .9), max=max(ages_s))),
        rel=dict(collections.Counter(r['rel'] for r in fresh if r['rel'])),
        pools=dict(small_dead=len(dead_small), big_dead=len(dead_big)),
    )
    json.dump(summary, open(os.path.join(OUT, 'summary.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False)[:900])
    print('->', path)


if __name__ == '__main__':
    main()
