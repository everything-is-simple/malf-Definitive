# -*- coding: utf-8 -*-
"""临时探针 2：核对 bars_all.csv 的复权台阶与 gbbq 事件是否一一对应，
并标定「复权乘子」公式（分红/送股/配股 各自的口径与单位）。

只读，不产出交付物。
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
import struct, csv, sys, bisect

sys.path.insert(0, r'C:\Users\Administrator\AppData\Local\DoubaoWork\User Data\sandbox_runtime\bases\fa694f517e5995233c80a9a8db5212c2\python\Lib\site-packages')
from pytdx.reader.gbbq_reader import GbbqReader

GBBQ = r'D:\new_tdx64\T0002\hq_cache\gbbq'
VIP = r'D:\new_tdx64\vipdoc'


def load_day(code, mkt):
    b = open(r'%s\%s\lday\%s%s.day' % (VIP, mkt, mkt, code), 'rb').read()
    rows = []
    for i in range(len(b) // 32):
        d, o, h, l, c, amt, v, _ = struct.unpack('<iiiiifii', b[i * 32:(i + 1) * 32])
        rows.append((d, o / 100, h / 100, l / 100, c / 100))
    return rows


def load_bars(sym):
    out = {}
    for r in csv.DictReader(open(_fx(r'I:\malf-Definitive\data\raw\bars_all.csv'), encoding='utf-8')):
        if r['symbol'] == sym:
            out[int(r['date'].replace('-', ''))] = float(r['close'])
    return out


def main():
    g = GbbqReader().get_df(GBBQ)
    cases = [('000001', 'sz', '000001'), ('600000', 'sh', '600000.SH')]
    for code, mkt, sym in cases:
        raw = load_day(code, mkt)
        rawc = {d: c for d, _o, _h, _l, c in raw}
        dates = [d for d, _o, _h, _l, _c in raw]
        ba = load_bars(sym)
        ev = g[(g['code'] == code) & (g['category'] == 1)].sort_values('datetime')
        print('\n=== %s  复权台阶 vs gbbq 事件 ===' % code)
        print('%-9s %10s %10s %8s %8s %8s' % ('exdate', 'r_before', 'r_after', 'jump', 'm_form', 'P_prev'))
        for _, e in ev.iterrows():
            d = int(e['datetime'])
            if not (20200101 <= d <= 20241231):
                continue
            i = bisect.bisect_left(dates, d)
            if i <= 0 or i >= len(dates):
                continue
            p_prev = rawc[dates[i - 1]]
            r_b = ba.get(dates[i - 1])
            r_a = ba.get(d)
            if not r_b or not r_a:
                continue
            rb, ra = r_b / p_prev, r_a / rawc[d]
            h, p, s, k = (float(e['hongli_panqianliutong']), float(e['peigujia_qianzongguben']),
                          float(e['songgu_qianzongguben']), float(e['peigu_houzongguben']))
            m = p_prev * (10 + s + k) / (10 * p_prev - h + p * k) if (10 * p_prev - h + p * k) else float('nan')
            print('%-9d %10.5f %10.5f %8.4f %8.4f %8.2f  h=%.2f p=%.2f s=%.2f k=%.2f'
                  % (d, rb, ra, ra / rb, m, p_prev, h, p, s, k))


if __name__ == '__main__':
    main()
