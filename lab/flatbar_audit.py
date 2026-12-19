# -*- coding: utf-8 -*-
"""AQ-11 C3 实测：全库扫描 O=H=L=C 平 bar（pandas 分块版）。

判别（无成交量列，只能靠价格形态）：
- same_price：平 bar 收盘 = 前一根收盘（同标的）→ 高度疑似停牌补平
- diff_price：平 bar 收盘 ≠ 前收 → 疑似涨跌停一字（价位确实变了）
- 连续同价平 bar 段单列

输出：data/processed/flatbar_20261201/{summary.json, flats.csv}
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
import collections, json, os
import numpy as np
import pandas as pd

BARS = _fx(r"I:\malf-Definitive\data\raw\history\bars_all_history.csv")
OUT = _fx(r"I:\malf-Definitive\data\processed\flatbar_20261201")
os.makedirs(OUT, exist_ok=True)

kw = dict(chunksize=1_000_000, dtype={"symbol": "str", "date": "str"},
          usecols=["symbol", "date", "open", "high", "low", "close"])
n_bars = 0
syms = set()
sym_flat = set()
cls = collections.Counter()
decade = collections.Counter()
det = []          # (symbol, date, price, kind)
prev_sym = None
prev_close = None

for ch in pd.read_csv(BARS, **kw):
    n_bars += len(ch)
    syms.update(ch["symbol"].unique())
    flat = (ch["open"] == ch["high"]) & (ch["high"] == ch["low"]) & (ch["low"] == ch["close"])
    if not flat.any():
        prev_sym, prev_close = ch["symbol"].iloc[-1], ch["close"].iloc[-1]
        continue
    pc = ch["close"].shift(1)
    ps = ch["symbol"].shift(1)
    if prev_sym is not None and ch["symbol"].iloc[0] == prev_sym:
        pc.iloc[0] = prev_close
        ps.iloc[0] = prev_sym
    same = (ch["close"] == pc) & (ch["symbol"] == ps)
    for i in np.flatnonzero(flat):
        s = ch["symbol"].iat[i]
        d = ch["date"].iat[i]
        c = float(ch["close"].iat[i])
        k = "same_price" if bool(same.iat[i]) else "diff_price"
        cls[k] += 1
        decade[d[:3] + "0s"] += 1
        sym_flat.add(s)
        det.append((s, d, c, k))
    prev_sym, prev_close = ch["symbol"].iloc[-1], ch["close"].iloc[-1]

flats = pd.DataFrame(det, columns=["symbol", "date", "price", "kind"])
flats.to_csv(os.path.join(OUT, "flats.csv"), index=False, encoding="utf-8-sig")

# 连续同价段：按 symbol+price 分组看相邻索引是否连续（日期隔 1 个 bar 无法判，用同价连续行数近似）
runs = collections.Counter()
if len(flats):
    for (s, p), g in flats.groupby(["symbol", "price"]):
        runs[len(g)] += 1
    top = (flats.groupby("symbol").size().sort_values(ascending=False).head(30)
           .reset_index(name="flat_bars"))
    top_list = [[r["symbol"], int(r["flat_bars"])] for _, r in top.iterrows()]
else:
    top_list = []

summary = dict(
    run="flatbar_20261201",
    bars=n_bars, symbols=len(syms),
    flat_bars=len(flats), symbols_with_flat=len(sym_flat),
    pct_of_bars=round(100.0 * len(flats) / max(n_bars, 1), 6),
    by_kind=dict(cls),
    by_decade=dict(sorted(decade.items())),
    same_price_run_len=dict(sorted(runs.items())),
    top_symbols=top_list,
    note="判别仅靠价格形态；主库无成交量列，真一字板与补平价的最终区分需成交量/停牌记录",
)
with open(os.path.join(OUT, "summary.json"), "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
print(json.dumps(summary, ensure_ascii=False, indent=2))
