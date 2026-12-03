# -*- coding: utf-8 -*-
"""600519（贵州茅台）2015-2026 每年一张 MALF 波段生死图。

数据：data/raw/history/yearly/bars_*.csv（后复权，O7 run 同源）
规则：malf/core.py（v3.1 已签规则，新高计数法 = 新值记录法）
输出：lab/figs/wave_life_600519/wave_life_600519_YYYY.png
"""
import csv
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf.core import small_run, small_waves, big_run, big_snaps, _px  # noqa: E402

SYMBOL = "600519.SH"
YEARS = range(2015, 2027)
OUT = os.path.join(ROOT, "lab", "figs", "wave_life_600519")

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

UP_C, DN_C = "#d62728", "#2ca02c"   # 涨红跌绿（A股惯例）


def load_bars():
    rows = []
    for y in YEARS:
        with open(os.path.join(ROOT, "data", "raw", "history", "yearly",
                               "bars_%d.csv" % y), encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["symbol"] == SYMBOL:
                    rows.append([r["date"], float(r["open"]), float(r["high"]),
                                 float(r["low"]), float(r["close"])])
    rows.sort(key=lambda x: x[0])
    return rows


def main():
    os.makedirs(OUT, exist_ok=True)
    bars = load_bars()
    n = len(bars)
    dates = [date(*map(int, b[0].split("-"))) for b in bars]
    H = [_px(b[2]) for b in bars]
    L = [_px(b[3]) for b in bars]
    C = [b[4] for b in bars]

    rows5 = [(b[0], b[1], b[2], b[3], b[4]) for b in bars]
    ev, ssnaps = small_run(rows5)
    sw = small_waves(ev)
    bigs, alive = big_run(H, L, sw)
    if alive is not None:
        bigs = bigs + [alive]
    bsnaps = big_snaps(H, L, bigs)

    # 汇总表
    summary = []
    for k, w in enumerate(bigs, 1):
        summary.append(dict(
            id="B%02d" % k, layer="big", dir=w["dir"],
            birth=bars[w["b"]][0], death=bars[w["d"]][0] if w.get("d") is not None else "未死",
            since_offset="继承" if w["since"] != w["b"] else "",
            new_count=w["cnt"], n_small=len(w["sw"])))
    for k, w in enumerate(sw, 1):
        summary.append(dict(
            id="S%03d" % k, layer="small", dir=w["dir"],
            birth=bars[w["b"]][0], death=bars[w["d"]][0] if w.get("d") is not None else "未死",
            since_offset="", new_count=w["n"], n_small=""))
    with open(os.path.join(OUT, "waves_600519_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)

    print("bars=%d small=%d big=%d" % (n, len(sw), len(bigs)))

    for y in YEARS:
        idx = [i for i, d in enumerate(dates) if d.year == y]
        if not idx:
            continue
        i0, i1 = idx[0], idx[-1]
        x = list(range(i0, i1 + 1))

        fig = plt.figure(figsize=(16, 9))
        ax1 = fig.add_axes([0.06, 0.34, 0.90, 0.58])
        ax2 = fig.add_axes([0.06, 0.06, 0.90, 0.22], sharex=ax1)

        # --- 上格：价格 + 大波段生死区间 ---
        ax1.plot(x, C[i0:i1 + 1], color="#555555", lw=1.2, zorder=3)
        labels = []

        def seg(w):
            b = max(w["b"], i0)
            d = (w["d"] if w.get("d") is not None else n - 1)
            d = min(d, i1)
            return b, d

        for w in bigs:
            b, d = seg(w)
            if d < i0 or b > i1:
                continue
            col = UP_C if w["dir"] == "UP" else DN_C
            up = w["dir"] == "UP"
            labels.append(dict(b=b, d=d, col=col, up=up, w=w))
            ax1.axvspan(b, d, color=col, alpha=0.10, zorder=0)
            ax1.axvline(b, color=col, lw=0.8, ls=":", alpha=0.6, zorder=1)
            ax1.plot([b], [C[b]], marker="o" if not w["by_kill"] else "s",
                     ms=7, mfc="none", mec=col, mew=1.6, zorder=4)
            if w.get("d") is not None and i0 <= w["d"] <= i1:
                ax1.plot([w["d"]], [C[w["d"]]], marker="x", ms=9,
                         color=col, mew=2.2, zorder=5)
                gi = b
                guard_px = w["guard"] / 100.0  # guard 存的是价格（_px 整数）
                ax1.hlines(guard_px, gi, w["d"], color=col, lw=1.0,
                           ls="--", alpha=0.65, zorder=2)
                ax1.annotate("守护 %.0f" % guard_px, (w["d"], guard_px),
                             xytext=(4, -12 if up else 10),
                             textcoords="offset points", fontsize=8, color=col)

        # 标注按峰位排序、三条一循环错开高度，减少重叠
        labels.sort(key=lambda r: r["b"])
        for slot, r in enumerate(labels):
            w, up, col, b, d = r["w"], r["up"], r["col"], r["b"], r["d"]
            peak_i = b + max(range(d - b + 1),
                             key=lambda t: C[t] if up else -C[t])
            top_px = (max(H[b:d + 1]) if up else min(L[b:d + 1])) / 100.0
            tag = "↑" if up else "↓"
            life = "%s～%s" % (bars[b][0][2:],
                               bars[w["d"]][0][2:] if w.get("d") is not None else "至今")
            note = "%s %s\n%s%d只" % (tag, life,
                                      "新高" if up else "新低", w["cnt"])
            if w["by_kill"]:
                note += "（继承）"
            off = (18 + (slot % 3) * 22) * (1 if up else -1)
            ax1.annotate(note, (peak_i, top_px),
                         xytext=(0, off if up else off - 16),
                         textcoords="offset points", ha="center",
                         fontsize=8.5, color=col, zorder=6)

        ax1.set_ylim(min(L[i0:i1 + 1]) / 100.0 * 0.995,
                     max(H[i0:i1 + 1]) / 100.0 * 1.12)
        ax1.set_xlim(i0 - 1, i1 + 1)
        ax1.set_ylabel("价格（后复权）")
        ax1.grid(axis="y", alpha=0.25)
        ndead = sum(1 for w in bigs if w.get("d") is not None and i0 <= w["d"] <= i1)
        ax1.set_title("%s（贵州茅台）%d 年 MALF v3.1 波段生死图　"
                      "大波段：%d 个在年内　●出生 ×击穿守护点死亡　虚线=守护点"
                      % (SYMBOL, y, ndead + sum(1 for w in bigs if w["b"] <= i1 and
                         (w.get("d") is None or w["d"] >= i0))),
                      fontsize=12)

        # --- 下格：新高第几只（新值记录法）阶梯线 ---
        sc = [ssnaps[i]["n"] if ssnaps[i] is not None else 0 for i in x]
        bc = [bsnaps[i]["n"] if bsnaps[i] is not None else 0 for i in x]
        ax2.step(x, sc, where="post", color="#1f77b4", lw=1.0, label="小波段 新高/新低第几只")
        ax2.step(x, bc, where="post", color="#ff7f0e", lw=1.6, label="大波段 新高第几只")
        ax2.set_ylabel("只数")
        ax2.set_ylim(0, max(max(sc), max(bc), 5) + 2)
        ax2.grid(axis="y", alpha=0.25)
        ax2.legend(loc="upper left", fontsize=9, framealpha=0.9)
        # x 轴是 bar 下标，手工放月份刻度（1/3/5/7/9/11 月首根）
        tick_pos, tick_lab = [], []
        for m in (1, 3, 5, 7, 9, 11):
            for i in x:
                if dates[i].month == m and dates[i].day == 1 or (
                        dates[i].month == m and (i == i0 or dates[i - 1].month != m)):
                    tick_pos.append(i)
                    tick_lab.append("%02d月" % m)
                    break
        ax2.set_xticks(tick_pos)
        ax2.set_xticklabels(tick_lab)
        for lbl in ax1.get_xticklabels():
            lbl.set_visible(False)

        fig.savefig(os.path.join(OUT, "wave_life_600519_%d.png" % y), dpi=130)
        plt.close(fig)
        print("saved", y)

    print("done ->", OUT)


if __name__ == "__main__":
    main()
