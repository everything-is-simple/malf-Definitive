# -*- coding: utf-8 -*-
"""AQ-11 输入契约 + gap_bars 审计字段：5 只标的前后逐日对比。

用法：
  python lab/gap_bars_verify.py before      # 改动前跑，存 before.json（无 gap_bars）
  python lab/gap_bars_verify.py after       # 改动后跑，存 after.json（含 gap_bars）
  python lab/gap_bars_verify.py diff        # 对比 before/after + 独立日历核算 gap_bars
"""
import csv, json, os, sys, struct

ROOT = r"I:\malf-Definitive"
BARS = os.path.join(ROOT, r"data\raw\history\bars_all_history.csv")
CAL = r"D:\new_tdx64\vipdoc\sh\lday\sh000001.day"
OUT = os.path.join(ROOT, r"data\processed\gap_bars_20261130")
TARGETS = ["000001", "600519.SH", "300750", "601318.SH", "688981.SH"]
os.makedirs(OUT, exist_ok=True)

sys.path.insert(0, ROOT)
from malf.core import (small_run, small_waves, big_run, big_snaps, layer_relation, _px,
                       cum_gap as core_cum_gap, attach_gap_bars)  # noqa


def load_cal():
    dates = []
    with open(CAL, "rb") as f:
        while True:
            b = f.read(32)
            if len(b) < 32:
                break
            d = struct.unpack("<I", b[:4])[0]
            dates.append(d)
    return dates


def load_bars():
    rows = {s: [] for s in TARGETS}
    with open(BARS, encoding="utf-8") as f:
        for x in csv.DictReader(f):
            s = x["symbol"]
            if s in rows:
                rows[s].append((x["date"], float(x["open"]), float(x["high"]),
                                float(x["low"]), float(x["close"])))
    for s in rows:
        rows[s].sort(key=lambda t: t[0])
    return rows


def cum_gap(dates, cal, strict=False):
    """独立实现（与 malf.core.cum_gap 同口径，交叉核对用）：日历覆盖外/有洞均断开不判别。"""
    idx = {d: k for k, d in enumerate(cal)}
    out = [0] * len(dates)
    acc = 0
    prev = None
    for i, s in enumerate(dates):
        d = int(s.replace("-", ""))
        k = idx.get(d)
        if k is None:
            if strict:
                raise ValueError("date %s 不在交易日历内" % d)
            out[i] = acc
            prev = None
            continue
        if prev is not None and k - prev - 1 > 0:
            acc += k - prev - 1
        out[i] = acc
        prev = k
    return out


def run(sym, bars, with_gap):
    ev, sm = small_run(bars)
    H = [_px(b[2]) for b in bars]
    L = [_px(b[3]) for b in bars]
    bigs, alive = big_run(H, L, small_waves(ev))
    bs = big_snaps(H, L, bigs, alive)
    rec = {"symbol": sym, "bars": len(bars),
           "first": bars[0][0], "last": bars[-1][0],
           "small": [], "big": [], "rel": []}
    for i in range(len(bars)):
        s = sm[i]
        rec["small"].append(None if s is None else
                            [s["dir"], s["n"], s["no_new_span"], s["wave_age"], s["hl_count"], s["phase"]])
        b = bs[i]
        rec["big"].append(None if b is None else
                          [b["dir"], b["n"], b["no_new_span"], b["wave_age"], b["hl_count"], b["phase"]])
        r = layer_relation(s, b) if (s is not None and b is not None) else None
        rec["rel"].append(None if r is None else [r["rel"], r["small_below_big_high"]])
    if with_gap:
        dates = [x[0] for x in bars]
        g = cum_gap(dates, CAL_DATES)            # 独立实现（本脚本自算，交叉核对用）
        cg = core_cum_gap(dates, CAL_DATES)      # 引擎实现（待验证对象）
        if g != cg:
            raise AssertionError('%s: 引擎 cum_gap 与独立实现不一致' % sym)
        attach_gap_bars(sm, cg)
        attach_gap_bars(bs, cg)
        rec["cum_gap"] = g
        rec["small_gap"] = [None if s is None else s["gap_bars"] for s in sm]
        rec["big_gap"] = [None if s is None else s["gap_bars"] for s in bs]
    return rec


mode = sys.argv[1] if len(sys.argv) > 1 else "before"

if mode == "diff":
    pb = os.path.join(OUT, "before.json")
    pa = os.path.join(OUT, "after.json")
    b = json.load(open(pb, encoding="utf-8"))
    a = json.load(open(pa, encoding="utf-8"))
    ok = True
    print("%-10s %6s %6s %8s %8s %8s" % ("symbol", "bars", "same", "gap_nz", "gap_max", "big_gap"))
    for s in TARGETS:
        rb, ra = b[s], a[s]
        same = (rb["small"] == ra["small"] and rb["big"] == ra["big"] and rb["rel"] == ra["rel"])
        if not same:
            ok = False
        gz = [g for g in ra["big_gap"] if g is not None]
        nz = sum(1 for g in gz if g > 0)
        mx = max(gz) if gz else 0
        bg = ra["big_gap"][-1] if ra["big_gap"] and ra["big_gap"][-1] is not None else None
        print("%-10s %6d %6s %8d %8d %8s" % (s, ra["bars"], same, nz, mx, bg))
    print("\n结构字段逐日一致:", "全部一致" if ok else "存在差异（失败）")
    sys.exit(0 if ok else 1)

if mode == "godiff":
    # Go 降配对拍：只比结构字段（small/big/rel），不比 pct（Go 侧未建全市场分位池）
    pb = os.path.join(OUT, "before.json")
    pg = os.path.join(OUT, "go_after.json")
    b = json.load(open(pb, encoding="utf-8"))
    g = {r["symbol"]: r for r in json.load(open(pg, encoding="utf-8"))}
    ok = True
    print("%-10s %6s %6s %6s %6s %6s" % ("symbol", "bars", "small", "big", "rel", "all"))
    for s in TARGETS:
        rb, rg = b[s], g[s]
        if rb["bars"] != rg["bars"]:
            ok = False
            print("%-10s %6d 长度不一致 Go=%d" % (s, rb["bars"], rg["bars"]))
            continue
        cs = rb["small"] == rg["small"]
        cb = rb["big"] == rg["big"]
        cr = rb["rel"] == rg["rel"]
        ok = ok and cs and cb and cr
        print("%-10s %6d %6s %6s %6s %6s" % (s, rb["bars"], cs, cb, cr, cs and cb and cr))
    print("\nGo/Python 结构字段逐日一致:", "全部一致" if ok else "存在差异（失败）")
    sys.exit(0 if ok else 1)

CAL_DATES = load_cal()
rows = load_bars()
out = {s: run(s, rows[s], mode == "after") for s in TARGETS}
p = os.path.join(OUT, mode + ".json")
with open(p, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False)
print(mode, "->", p)
for s in TARGETS:
    n = out[s]["bars"]
    ns = sum(1 for x in out[s]["small"] if x is not None)
    nb = sum(1 for x in out[s]["big"] if x is not None)
    print("  %-10s bars=%4d small=%4d big=%4d" % (s, n, ns, nb))
