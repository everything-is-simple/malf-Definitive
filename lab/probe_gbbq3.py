# -*- coding: utf-8 -*-
"""临时探针 3：把 bars_all 的复权比 f(t) 逐日拆成台阶，和 gbbq 事件逐条对齐，
定位偏差点（多算/漏算/单位错）。只读。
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
import csv, os, struct, sys

sys.path.insert(0, os.path.join(sys.prefix, 'Lib', 'site-packages'))
from pytdx.reader.gbbq_reader import GbbqReader

VIP = r'D:\new_tdx64\vipdoc'
GBBQ = r'D:\new_tdx64\T0002\hq_cache\gbbq'


def read_day(mkt, code):
    p = os.path.join(VIP, mkt, 'lday', '%s%s.day' % (mkt, code))
    if not os.path.exists(p):
        return None
    b = open(p, 'rb').read()
    out = []
    for i in range(len(b) // 32):
        d, o, h, l, c, _a, _v, _ = struct.unpack('<iiiiifii', b[i * 32:(i + 1) * 32])
        if d >= 19900101 and c > 0:
            out.append((d, c / 100.0))
    return out


def main(sym, mkt, code):
    raw = dict(read_day(mkt, code) or [])
    ba = {}
    for r in csv.DictReader(open(_fx(r'I:\malf-Definitive\data\raw\bars_all.csv'), encoding='utf-8')):
        if r['symbol'] == sym:
            ba[int(r['date'].replace('-', ''))] = float(r['close'])
    ds = sorted(d for d in ba if d in raw)
    print('%s  共同交易日 %d  %s..%s' % (sym, len(ds), ds[0], ds[-1]))
    f = [(d, ba[d] / raw[d]) for d in ds]
    print('--- 复权比出现台阶的日期 ---')
    for i in range(1, len(f)):
        if abs(f[i][1] / f[i - 1][1] - 1) > 1e-4:
            print('  %d  f_before=%.5f f_after=%.5f  jump=%.4f'
                  % (f[i][0], f[i - 1][1], f[i][1], f[i][1] / f[i - 1][1]))
    g = GbbqReader().get_df(GBBQ)
    ev = g[(g['code'] == code) & (g['category'] == 1)].sort_values('datetime')
    print('--- gbbq 除权事件 ---')
    for _, e in ev.iterrows():
        d = int(e['datetime'])
        if 20180101 <= d <= 20260101:
            print('  %d  h=%.2f p=%.2f s=%.2f k=%.2f' % (d,
                  float(e['hongli_panqianliutong']), float(e['peigujia_qianzongguben']),
                  float(e['songgu_qianzongguben']), float(e['peigu_houzongguben'])))
    # 指定日期直接对账
    for d in [int(x) for x in (sys.argv[4:] or [])]:
        if d in raw and d in ba:
            print('  对账 %d  raw=%.4f  bars_all=%.6f  f=%.6f' % (d, raw[d], ba[d], ba[d] / raw[d]))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3])
