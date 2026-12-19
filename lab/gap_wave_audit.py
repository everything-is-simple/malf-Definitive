# -*- coding: utf-8 -*-
"""AQ-11 第 2 段：跨停牌缺口的波段影响面（不重跑引擎，用既有年度波段表）

输入：
- data/processed/history/yearly/waves_dead_<year>_{big,small}.csv（已死波段，2005–2026）
- data/processed/gap_20261130/gap_segments.csv（第 1 段内部缺口段）
口径：
- 波段区间 = [bd, dd]（出生日到死亡日）；与缺口段 [gap_start, gap_end] 有交集即"跨缺口"
- 缺口天数 = 该波段区间内所有缺口段的长度之和（= 计时器少算的日历天数）
- 只覆盖已死波段与 2005 年及以后死亡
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
import glob, json, os, collections
import numpy as np
import pandas as pd

ROOT = _fx(r"I:\malf-Definitive")
GAP = os.path.join(ROOT, r"data\processed\gap_20261130\gap_segments.csv")
YEARLY = os.path.join(ROOT, r"data\processed\history\yearly")
OUT = os.path.join(ROOT, r"data\processed", "gap_wave_20261130")
os.makedirs(OUT, exist_ok=True)

gap = pd.read_csv(GAP, dtype={"symbol": "str"})
gap["gs"] = gap["gap_start"].astype("int32")
gap["ge"] = gap["gap_end"].astype("int32")
gap_by_sym = {s: (g["gs"].to_numpy(), g["ge"].to_numpy(), g["gap_len"].to_numpy())
              for s, g in gap.groupby("symbol")}
print("gap segments", len(gap), "symbols", len(gap_by_sym))

BUCKETS = ((1, 5, "<=5日"), (6, 20, "6-20日"), (21, 60, "21-60日"), (61, 10**9, ">60日"))
def bucket(k):
    for lo, hi, name in BUCKETS:
        if lo <= k <= hi:
            return name
    return "?"

def audit(level):
    frames = []
    for f in sorted(glob.glob(os.path.join(YEARLY, "waves_dead_*_%s.csv" % level))):
        w = pd.read_csv(f, usecols=["sym", "bd", "dd", "dir"])
        w["year"] = f.split("waves_dead_")[1][:4]
        frames.append(w)
    w = pd.concat(frames, ignore_index=True)
    w["bd_i"] = pd.to_datetime(w["bd"]).dt.strftime("%Y%m%d").astype("int32")
    w["dd_i"] = pd.to_datetime(w["dd"]).dt.strftime("%Y%m%d").astype("int32")
    total = len(w)
    crossed = 0
    days = []
    bucket_c = collections.Counter()
    decade = collections.Counter()
    for sym, g in w.groupby("sym"):
        gs, ge, gl = gap_by_sym.get(sym, (None, None, None))
        if gs is None:
            continue
        bd = g["bd_i"].to_numpy()[:, None]
        dd = g["dd_i"].to_numpy()[:, None]
        mask = (gs[None, :] <= dd) & (ge[None, :] >= bd)
        hit_any = mask.any(axis=1)
        if hit_any.any():
            per = (mask * gl[None, :]).sum(axis=1)
            crossed += int(hit_any.sum())
            days.extend(per[hit_any].tolist())
            for k in per[hit_any]:
                bucket_c[bucket(int(k))] += 1
            for y, h in zip(g["year"].to_numpy(), hit_any):
                if h:
                    decade[y] += 1
    days = pd.Series(days) if days else pd.Series([], dtype=float)
    out = {
        "level": level,
        "waves_total_2005plus_dead": int(total),
        "waves_cross_gap": int(crossed),
        "pct_cross_gap": round(100.0 * crossed / total, 3) if total else None,
        "gap_days_in_wave": {
            "median": float(days.median()) if len(days) else None,
            "p90": float(days.quantile(0.9)) if len(days) else None,
            "max": int(days.max()) if len(days) else None,
        },
        "by_gap_days": dict(bucket_c),
    }
    return out, decade

big, dec_b = audit("big")
small, dec_s = audit("small")

summary = {
    "run": "gap_wave_20261130",
    "coverage": "已死波段，死亡年份 2005–2026；不含活到数据末的波段与 1990–2004",
    "big": big,
    "small": small,
    "cross_gap_by_death_year": {
        "big": dict(sorted(dec_b.items())),
        "small": dict(sorted(dec_s.items())),
    },
}
with open(os.path.join(OUT, "gap_wave_summary.json"), "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
print(json.dumps(summary, ensure_ascii=False, indent=2))
