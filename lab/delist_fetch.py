"""T-57 第 1 步：拉交易所退市名单（免费源，akshare 封装）。

来源：
  上交所  stock_info_sh_delist()  —— 上交所官网「终止上市公司」栏目
  深交所  stock_info_sz_delist(symbol="终止上市公司") —— 深交所官网同名栏目
产物（data/raw 只进不改，按日建目录）：
  data/raw/delist_20261201/sh_delist.csv
  data/raw/delist_20261201/sz_delist.csv
  data/raw/delist_20261201/manifest.json

验证要点（E1）：行数、列名、样本抽查打印。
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
import json
import os
import sys
import time

import akshare as ak

OUT = _fx(r'I:\malf-Definitive\data\raw\delist_20261201')
os.makedirs(OUT, exist_ok=True)

result = {}
for tag, fn, kw in [
    ('sh', ak.stock_info_sh_delist, {}),
    ('sz', ak.stock_info_sz_delist, {'symbol': '终止上市公司'}),
]:
    t0 = time.time()
    try:
        df = fn(**kw)
    except Exception as e:
        result[tag] = {'ok': False, 'error': '%s: %s' % (type(e).__name__, e)}
        print(tag, 'FAIL', result[tag]['error'], flush=True)
        continue
    p = os.path.join(OUT, '%s_delist.csv' % tag)
    df.to_csv(p, index=False, encoding='utf-8-sig')
    result[tag] = {'ok': True, 'rows': len(df), 'cols': list(df.columns),
                   'seconds': round(time.time() - t0, 1), 'file': p}
    print(tag, 'OK rows=%d cols=%s' % (len(df), list(df.columns)), flush=True)
    print(df.head(5).to_string(), flush=True)

with open(os.path.join(OUT, 'manifest.json'), 'w', encoding='utf-8') as fh:
    json.dump({'fetched': time.strftime('%Y-%m-%d %H:%M'),
               'akshare': ak.__version__, 'result': result}, fh, ensure_ascii=False, indent=2)
print('manifest ->', OUT)
