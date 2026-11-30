# -*- coding: utf-8 -*-
"""AQ-11 C3 实测：全库扫描 O=H=L=C 平 bar（pandas 分块版）。

判别（无成交量列，只能靠价格形态）：
- same_price：平 bar 收盘 = 前一根收盘（同标的）→ 高度疑似停牌补平
- diff_price：平 bar 收盘 ≠ 前收 → 疑似涨跌停一字（价位确实变了）
- 连续同价平 bar 段单列

输出：data/processed/flatbar_20261201/{summary.json, flats.csv}
"""
import collections, json, os
import numpy as np
import pandas as pd

BARS = r"I:\malf-Definitive\data\raw\history\bars_all_history.csv"
OUT = r"I:\malf-Definitive\data\processed\flatbar_20261201"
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
