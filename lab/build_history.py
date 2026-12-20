# -*- coding: utf-8 -*-
"""把本机通达信全历史日线整理成 MALF 输入（1990–2026，历史覆盖依赖本地留版）。

宇宙：vipdoc 里全部 A 股代码（沪 600/601/603/605/688/689、深 000/001/002/003/300/301、
      北 43/83/87/92 系），包含已退市/长期停牌标的（不剔除，避免存活偏差）。

复权：后复权，锚在每只股票的上市首根（F=1），向前累乘除权乘子
      m = P×(10+送股+配股)/(10P − 分红 + 配股价×配股)，与 2020–2024 段
      与 bars_all.csv 实测一致的口径同源。

输出：
  data/raw/history/bars_all_history.csv      全历史（引擎输入，按 symbol、date 升序）
  data/raw/history/yearly/bars_YYYY.csv      按年切分（2005–2026，存储/阅读用）
  data/raw/history/manifest.json             覆盖情况与口径

用法：python lab/build_history.py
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
import glob
import json
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))

GBBQ = r'F:\new_tdx64\T0002\hq_cache\gbbq'  # 2026-12-14：D盘故障迁移，通达信现位于 F 盘
VIP = r'F:\new_tdx64\vipdoc'
ROOT = _fx(r'I:\malf-Definitive')
OUT_DIR = os.path.join(ROOT, 'data', 'raw', 'history')
OUT_ALL = os.path.join(OUT_DIR, 'bars_all_history.csv')
YEARLY_DIR = os.path.join(OUT_DIR, 'yearly')
MANIFEST = os.path.join(OUT_DIR, 'manifest.json')

PFX = {'sh': ('600', '601', '603', '605', '688', '689'),
       'sz': ('000', '001', '002', '003', '300', '301'),
       'bj': ('430', '831', '832', '833', '834', '835', '836', '837', '838', '839',
              '870', '920')}

YEAR_FROM, YEAR_TO = 2005, 2026
START_DATE = 19900101


def load_gbbq():
    try:
        from pytdx.reader.gbbq_reader import GbbqReader
    except ImportError:
        sys.path.insert(0, os.path.join(sys.prefix, 'Lib', 'site-packages'))
        from pytdx.reader.gbbq_reader import GbbqReader
    df = GbbqReader().get_df(GBBQ)
    ev = {}
    for _, r in df[df['category'] == 1].iterrows():
        code = str(r['code']).zfill(6)
        d = int(r['datetime'])
        if d < 19900101:
            continue
        ev.setdefault(code, []).append((d, float(r['hongli_panqianliutong']),
                                        float(r['peigujia_qianzongguben']),
                                        float(r['songgu_qianzongguben']),
                                        float(r['peigu_houzongguben'])))
    for c in ev:
        ev[c].sort()
    return ev


def read_day(mkt, code):
    path = os.path.join(VIP, mkt, 'lday', '%s%s.day' % (mkt, code))
    if not os.path.exists(path):
        return None
    b = open(path, 'rb').read()
    rows = []
    for i in range(len(b) // 32):
        d, o, h, l, c, _amt, _v, _ = struct.unpack('<iiiiifii', b[i * 32:(i + 1) * 32])
        if d < START_DATE or c <= 0:
            continue
        rows.append((d, o / 100.0, h / 100.0, l / 100.0, c / 100.0))
    return rows or None


def mult(p_prev, h, p, s, k):
    den = 10.0 * p_prev - h + p * k
    if den <= 0 or p_prev <= 0:
        return 1.0
    return p_prev * (10.0 + s + k) / den


def adj_series(rows, events):
    """后复权：F=1 在首根，向前累乘。返回与 rows 等长的乘子序列。"""
    dates = [r[0] for r in rows]
    closes = [r[4] for r in rows]
    f = [1.0] * len(rows)
    cur = 1.0
    j = 0
    for i in range(len(rows)):
        while j < len(events) and events[j][0] <= dates[i]:
            e = events[j]
            p_prev = closes[i - 1] if i > 0 else closes[0]
            cur *= mult(p_prev, e[1], e[2], e[3], e[4])
            j += 1
        f[i] = cur
    return f


def sym_of(mkt, code):
    return code + '.SH' if mkt == 'sh' else (code + '.BJ' if mkt == 'bj' else code)


def main():
    os.makedirs(YEARLY_DIR, exist_ok=True)
    gb = load_gbbq()
    print('除权事件覆盖股票：%d' % len(gb), flush=True)

    universe = []
    for mkt, pfxs in PFX.items():
        for p in glob.glob(os.path.join(VIP, mkt, 'lday', mkt + '*.day')):
            code = os.path.basename(p)[2:-4]
            if code.startswith(pfxs):
                universe.append((mkt, code))
    universe.sort()
    print('宇宙候选：%d 只' % len(universe), flush=True)

    year_files = {}
    for y in range(YEAR_FROM, YEAR_TO + 1):
        fh = open(os.path.join(YEARLY_DIR, 'bars_%d.csv' % y), 'w', encoding='utf-8', newline='')
        w = csv.writer(fh)
        w.writerow(['symbol', 'date', 'open', 'high', 'low', 'close'])
        year_files[y] = (fh, w)

    fh_all = open(OUT_ALL, 'w', encoding='utf-8', newline='')
    wall = csv.writer(fh_all)
    wall.writerow(['symbol', 'date', 'open', 'high', 'low', 'close'])

    per_year = {y: {'bars': 0, 'symbols': 0} for y in year_files}
    stat = {'codes': 0, 'skipped_short': 0, 'bars': 0, 'live': 0, 'dead': 0,
            'first_date': '9999', 'last_date': '0000', 'no_local': 0}

    for mkt, code in universe:
        rows = read_day(mkt, code)
        # P4: a new listing's first bars must not depend on its eventual history length.
        if not rows:
            stat['skipped_short'] += 1
            continue
        sym = sym_of(mkt, code)
        f = adj_series(rows, gb.get(code, []))
        stat['codes'] += 1
        stat['bars'] += len(rows)
        last_d = rows[-1][0]
        if last_d >= 20261000:
            stat['live'] += 1
        else:
            stat['dead'] += 1
        yseen = set()
        for (d, o, h, l, c), m in zip(rows, f):
            ds = '%04d-%02d-%02d' % (d // 10000, (d // 100) % 100, d % 100)
            vals = [repr(round(o * m, 6)), repr(round(h * m, 6)),
                    repr(round(l * m, 6)), repr(round(c * m, 6))]
            wall.writerow([sym, ds] + vals)
            y = d // 10000
            if y in year_files:
                year_files[y][1].writerow([sym, ds] + vals)
                per_year[y]['bars'] += 1
                yseen.add(y)
            if ds < stat['first_date']:
                stat['first_date'] = ds
            if ds > stat['last_date']:
                stat['last_date'] = ds
        for y in yseen:
            per_year[y]['symbols'] += 1

    for y, (fh, _w) in year_files.items():
        fh.close()
    fh_all.close()

    stat['years'] = {str(y): per_year[y] for y in sorted(per_year)}
    stat['policy'] = ('后复权锚在上市首根；含已退市；停牌日无记录；保留短历史，skipped_short 仅计无有效行；'
                      '价格为 round(...,6) 浮点')
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(MANIFEST, 'w', encoding='utf-8') as manifest:
        json.dump(stat, manifest, ensure_ascii=False, indent=1)
    print('完成：%d 只、%d 根、%s ~ %s；在市 %d / 已停 %d'
          % (stat['codes'], stat['bars'], stat['first_date'], stat['last_date'],
             stat['live'], stat['dead']), flush=True)
    for y in sorted(per_year):
        print('  %d：%d 只、%d 根' % (y, per_year[y]['symbols'], per_year[y]['bars']), flush=True)


if __name__ == '__main__':
    main()
