# -*- coding: utf-8 -*-
"""C3 复核：把 same_price 平 bar（394 根）回查 vipdoc 原始 .day 的成交量，
区分"真平盘成交"（vol>0）与"疑似补平价"（vol==0 或缺行）。"""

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
import csv, collections, json, os, struct

FLATS = _fx(r"I:\malf-Definitive\data\processed\flatbar_20261201\flats.csv")
OUT = _fx(r"I:\malf-Definitive\data\processed\flatbar_20261201")
VIP = r"D:\new_tdx64\vipdoc"

def market(sym):
    if sym.endswith(".SH"): return "sh"
    if sym.endswith(".SZ"): return "sz"
    if sym.endswith(".BJ"): return "bj"
    if sym.startswith(("60", "68", "69")): return "sh"
    if sym.startswith(("43", "83", "87", "92")): return "bj"
    return "sz"

def code(sym):
    return sym.split(".")[0]

cache = {}
def dayvol(mkt, c):
    key = (mkt, c)
    if key in cache:
        return cache[key]
    p = os.path.join(VIP, mkt, "lday", "%s%s.day" % (mkt, c))
    d = {}
    if os.path.exists(p):
        b = open(p, "rb").read()
        for i in range(len(b) // 32):
            row = struct.unpack("<iiiiifii", b[i * 32:(i + 1) * 32])
            d[row[0]] = row[6]
    cache[key] = d
    return d

rows = list(csv.DictReader(open(FLATS, encoding="utf-8-sig")))
same = [r for r in rows if r["kind"] == "same_price"]
stat = collections.Counter()
detail = []
for r in same:
    mkt, c = market(r["symbol"]), code(r["symbol"])
    d = dayvol(mkt, c)
    k = int(r["date"].replace("-", ""))
    v = d.get(k)
    if v is None:
        cat = "no_row_in_vipdoc"
    elif v == 0:
        cat = "vol_zero"
    else:
        cat = "vol_positive"
    stat[cat] += 1
    detail.append([r["symbol"], r["date"], r["price"], cat, v])

with open(os.path.join(OUT, "same_price_vol.csv"), "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["symbol", "date", "price", "category", "vol"])
    w.writerows(detail)

print("same_price 合计", len(same), dict(stat))
print("按只 top10:", collections.Counter(r[0] for r in detail).most_common(10))
for r in detail[:8]:
    print(r)
