# -*- coding: utf-8 -*-
"""AQ-11 / G-03 停牌缺口影响面审计（第 1 段：只读，不跑引擎）

口径：
- 交易日历 = 通达信 sh000001 上证指数日线（1990-12-19 ~ 2026-11-27，逐日真实交易日）
- 内部缺口 = 该股首根与末根之间、日历上有而该股无 bar 的交易日
- 尾部缺口 = 该股末根之后到日历末日（含退市/仍在停牌，单列不计入内部段）
- 分母 = 每只股票在其 [首根, 末根] 内的日历交易日数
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
import struct, json, os, collections
import numpy as np
import pandas as pd

ROOT = _fx(r"I:\malf-Definitive")
CAL_DAY = r"D:\new_tdx64\vipdoc\sh\lday\sh000001.day"
BARS = os.path.join(ROOT, r"data\raw\history\bars_all_history.csv")
RUN = "gap_20261130"
OUT = os.path.join(ROOT, r"data\processed", RUN)
os.makedirs(OUT, exist_ok=True)

# ---------- 交易日历 ----------
with open(CAL_DAY, "rb") as f:
    raw = f.read()
n = len(raw) // 32
dates = [struct.unpack("<I", raw[i * 32:i * 32 + 4])[0] for i in range(n)]
cal = np.array(sorted(set(dates)), dtype=np.int64)
print("calendar", len(cal), cal[0], cal[-1])

# ---------- 行情 ----------
df = pd.read_csv(BARS, usecols=["symbol", "date"], dtype={"symbol": "category", "date": "str"})
df["d"] = df["date"].str.replace("-", "", regex=False).astype("int32")
df.drop(columns=["date"], inplace=True)
print("bars", len(df), "symbols", df["symbol"].nunique())

BUCKETS = [(1, 1, "1日"), (2, 5, "2-5日"), (6, 20, "6-20日"), (21, 60, "21-60日"), (61, 10**9, ">60日")]
def bucket(k):
    for lo, hi, name in BUCKETS:
        if lo <= k <= hi:
            return name
    return "?"

segs = []          # 内部缺口段
stat = {"symbols": 0, "with_gap": 0, "seg_total": 0, "seg_bucket": collections.Counter(),
        "expected_days": 0, "missing_days": 0, "decade": collections.Counter(),
        "tail_symbols": 0, "tail_days": 0, "tail_note": collections.Counter()}
CAL_LAST = int(cal[-1])

for sym, g in df.groupby("symbol", observed=True):
    arr = g["d"].to_numpy()
    arr.sort()
    first, last = int(arr[0]), int(arr[-1])
    window = cal[(cal >= first) & (cal <= last)]
    stat["symbols"] += 1
    stat["expected_days"] += len(window)
    missing = np.setdiff1d(window, arr, assume_unique=False)
    if len(missing):
        stat["with_gap"] += 1
        stat["missing_days"] += len(missing)
    # 连续缺失 → 段（按日历位置判断连续，不能按日期数值差）
    if len(missing):
        pos = np.searchsorted(cal, missing)
        brk = np.where(np.diff(pos) > 1)[0]
        starts = np.concatenate(([0], brk + 1))
        ends = np.concatenate((brk, [len(missing) - 1]))
        for s, e in zip(starts, ends):
            k = int(e - s + 1)
            segs.append((str(sym), int(missing[s]), int(missing[e]), k))
            stat["seg_total"] += 1
            stat["seg_bucket"][bucket(k)] += 1
            stat["decade"]["%ds" % (int(str(int(missing[s]))[:4]) // 10 * 10)] += 1
    if last < CAL_LAST:
        stat["tail_symbols"] += 1
        stat["tail_days"] += int((cal > last).sum())
        stat["tail_note"]["last_lt_cal"] += 1

# ---------- 汇总 ----------
exp_days = stat["expected_days"]
summary = {
    "run": RUN, "as_of_calendar": {"first": int(cal[0]), "last": CAL_LAST, "days": int(len(cal))},
    "universe": {"symbols": stat["symbols"], "with_internal_gap": stat["with_gap"],
                 "pct_with_gap": round(100.0 * stat["with_gap"] / stat["symbols"], 2)},
    "internal_gap": {
        "segments": stat["seg_total"],
        "missing_days": stat["missing_days"],
        "expected_days": exp_days,
        "missing_pct": round(100.0 * stat["missing_days"] / exp_days, 3),
        "seg_by_len": dict(stat["seg_bucket"]),
        "seg_by_decade": dict(stat["decade"]),
    },
    "tail_gap": {"symbols_last_before_cal_last": stat["tail_symbols"],
                 "days_after_last_bar": stat["tail_days"],
                 "note": "含已退市与仍在停牌，未拆分"},
}
with open(os.path.join(OUT, "gap_summary.json"), "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)

segdf = pd.DataFrame(segs, columns=["symbol", "gap_start", "gap_end", "gap_len"])
segdf.to_csv(os.path.join(OUT, "gap_segments.csv"), index=False, encoding="utf-8-sig")
segdf.nlargest(30, "gap_len").to_csv(os.path.join(OUT, "gap_top30.csv"), index=False, encoding="utf-8-sig")

print(json.dumps(summary, ensure_ascii=False, indent=2))
print("segments file rows:", len(segdf))
