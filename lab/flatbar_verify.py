# -*- coding: utf-8 -*-
"""C3 复核：把 same_price 平 bar（394 根）回查 vipdoc 原始 .day 的成交量，
区分"真平盘成交"（vol>0）与"疑似补平价"（vol==0 或缺行）。"""
import csv, collections, json, os, struct

FLATS = r"I:\malf-Definitive\data\processed\flatbar_20261201\flats.csv"
OUT = r"I:\malf-Definitive\data\processed\flatbar_20261201"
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
